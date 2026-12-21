"""The research agent of the delegated structure (analyst.structure = delegated; design 21 §8, stage 3).

The lead analyst is the casework agent with one change: instead of searching itself it hands one issue at a time
to a research agent (`research`). The research agent works in its own context with search and reading only and
returns an evidence note: the evidence ids it received, each one's role for the issue, a verbatim quote and, for a
judgment or decision, the comparison with this case. Everything else stays the lead's: when to ask, what to cover,
and the submission with its checks (core/analyst/agents/casework.py).

What the lead gets from a research call besides the note:
- every evidence item the research agent received, so the lead may cite any of them;
- the documents the research agent opened, which count as opened for the check that a court's judgment was
  read before it supports a conclusion;
- the search budget is the run's: queries and returned chunks are counted over all research calls.

The note is checked once before it goes back: ids the research agent did not receive and judgments without a
comparison are returned to it one time; after that such findings are dropped. A quote that is not in its
paragraph is passed on with a remark, not dropped: the lead's own submission check decides.
"""
from __future__ import annotations

from typing import Any, Literal, NotRequired

from langchain.agents import create_agent
from langchain.agents.middleware import hook_config
from langchain.tools import ToolRuntime, tool
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.types import Command
from pydantic import BaseModel, Field

from privframe.core.analyst import prompts
from privframe.core.analyst.agents import analyst
from privframe.core.analyst.agents.analyst import (
    AGENT,
    AnalystControl,
    AnalystDeps,
    AnalystState,
    _blocked,
    _executed,
    _queries,
    _searched_before,
)
from privframe.core.analyst.agents.casework import DECISIONS, ComparisonIn, paragraph_text, quoted
from privframe.core.analyst.prompts import RESEARCH_FIELDS, RESEARCH_TOOLS
from privframe.core.infra.prompt_tools import tool_text
from privframe.core.infra.runtime import CaseContext, emit

RESEARCHER = "researcher"
MAX_TOOLS = 8  # tool calls of one research call (analyst.research_tool_calls)


class FindingIn(BaseModel):
    evidence_id: str = Field(description=RESEARCH_FIELDS["FindingIn"]["evidence_id"])
    role: Literal["rule", "exception", "application", "guidance"] = Field(description=RESEARCH_FIELDS["FindingIn"]["role"])
    relevance_ko: str = Field(description=RESEARCH_FIELDS["FindingIn"]["relevance_ko"])
    quote: str = Field(description=RESEARCH_FIELDS["FindingIn"]["quote"])
    comparison: ComparisonIn | None = Field(default=None, description=RESEARCH_FIELDS["FindingIn"]["comparison"])


class ResearchState(AnalystState):
    note: NotRequired[dict[str, Any] | None]
    returned: NotRequired[int]


def spent(messages: list[Any]) -> tuple[int, int]:
    """(queries, chunks) the run's research calls used so far: what the lead's research results say."""
    queries = chunks = 0
    for message in messages:
        if isinstance(message, ToolMessage) and message.name == "research":
            queries += int(message.additional_kwargs.get("queries", 0))
            chunks += int(message.additional_kwargs.get("chunks", 0))
    return queries, chunks


def opened_by_research(messages: list[Any]) -> set[str]:
    """The documents the research agent opened in this run (they count as opened by the lead)."""
    return {doc for m in messages if isinstance(m, ToolMessage) and m.name == "research" for doc in m.additional_kwargs.get("opened") or []}


def check_note(note: dict[str, Any], evidence: dict[str, dict[str, Any]]) -> list[str]:
    """What sends a note back once: ids not received in this research, judgments without a comparison."""
    issues = []
    for finding in note.get("findings") or []:
        item = evidence.get(finding["evidence_id"])
        if item is None:
            issues.append(f"{finding['evidence_id']}: 이 조사에서 받지 않은 근거 ID입니다. 검색 · 열람 결과의 [대괄호] ID만 쓸 수 있습니다.")
        elif item["kind"] in DECISIONS and not finding.get("comparison"):
            issues.append(f"{finding['evidence_id']}: 판결 · 결정입니다. 단락을 열어 읽고 비교(쟁점, 결론, 중요했던 사실, 같은 점, 다른 점, 인용문)를 적으세요.")
    return issues


class ResearchControl(AnalystControl):
    """Budgets of one research call (what is left of the run's search budget, its own tool calls), the prompt
    cache of the lead, and the check of the note."""

    state_schema = ResearchState
    lead_model = False

    def __init__(self, deps: AnalystDeps, *, queries_left: int, chunks_left: int, used: tuple[int, int]):
        super().__init__(deps)
        self.max_tools = deps.limit("analyst.research_tool_calls", MAX_TOOLS)
        self.max_searches, self.max_chunks, self.used = queries_left, chunks_left, used
        self.prompt = prompts.RESEARCH_PROMPT

    def before_agent(self, state: AnalystState, runtime: Any) -> dict[str, Any] | None:
        emit("message", agent=RESEARCHER, role="system", text=self.prompt)
        return None

    def wrap_tool_call(self, request: Any, handler: Any) -> Any:
        call = request.tool_call
        messages = request.state["messages"]
        last_ai = next((m for m in reversed(messages) if isinstance(m, AIMessage)), None)
        position = next((i for i, c in enumerate(last_ai.tool_calls) if c["id"] == call["id"]), 0) if last_ai else 0
        if call["name"] != "report" and _executed(messages) + position + 1 > self.max_tools - 1:  # the last call is kept for the note
            return _blocked(request, prompts.BUDGET_TOOLS_SPENT.format(limit=self.max_tools).replace("finalize", "report"))
        if call["name"] == "search_law":
            asked = _queries(call["args"])
            earlier = _searched_before(messages, last_ai, position)
            if asked and all(q in earlier for q in asked):
                return _blocked(request, prompts.BUDGET_SAME_QUERY)
            chunks = sum(int(m.additional_kwargs.get("chunks", 0)) for m in messages if isinstance(m, ToolMessage) and m.name == "search_law")
            if len(earlier) + len(asked) > self.max_searches or chunks >= self.max_chunks:
                return _blocked(request, prompts.RESEARCH_BUDGET_SPENT.format(queries=self.used[0] + self.max_searches, chunks=self.used[1] + self.max_chunks))
            # the run's budget, as the lead's budget line shows it
            emit("budget", agent=AGENT, key="searches", used=self.used[0] + len(earlier) + len(asked), limit=self.used[0] + self.max_searches)
        return handler(request)

    @hook_config(can_jump_to=["end"])
    def before_model(self, state: AnalystState, runtime: Any) -> dict[str, Any] | None:
        note = state.get("note")
        if not note:
            if sum(1 for m in state["messages"] if isinstance(m, AIMessage)) > self.max_tools + 4:
                return {"result": {"failed": "도구 예산 안에 노트를 내지 않음"}, "jump_to": "end"}
            return None
        evidence = state.get("evidence") or {}
        issues = check_note(note, evidence)
        if issues and not state.get("returned"):
            emit("validator", node=f"{AGENT}/research", ok=False, issues=issues)
            return {"note": None, "returned": 1, "messages": [HumanMessage(prompts.RESEARCH_RETURNED.format(issues="\n".join(f"- {i}" for i in issues)))]}
        kept = [f for f in note.get("findings") or [] if not any(i.startswith(f"{f['evidence_id']}:") for i in issues)]
        emit("validator", node=f"{AGENT}/research", ok=not issues, issues=[*issues, "고치지 않은 항목은 노트에서 뺍니다."] if issues else [])
        return {"result": {**note, "findings": kept}, "jump_to": "end"}

    @hook_config(can_jump_to=["model", "end"])
    def after_model(self, state: AnalystState, runtime: Any) -> dict[str, Any] | None:
        last = state["messages"][-1]
        if isinstance(last, AIMessage) and not last.tool_calls and not state.get("result"):
            nudges = state.get("nudges", 0)
            if nudges >= 2:
                return {"result": {"failed": "노트를 report로 내지 않음"}, "jump_to": "end"}
            return {"nudges": nudges + 1, "messages": [HumanMessage(prompts.RESEARCH_NUDGE)], "jump_to": "model"}
        return None


def note_text(issue: str, result: dict[str, Any], evidence: dict[str, dict[str, Any]], deps: AnalystDeps, *, used: dict[str, int], left: tuple[int, int]) -> str:
    """The note as the lead reads it."""
    lines = []
    for finding in result.get("findings") or []:
        item = evidence[finding["evidence_id"]]
        unchecked = "" if quoted(paragraph_text(deps, item), finding.get("quote", "")) else prompts.RESEARCH_NOTE_UNCHECKED
        line = prompts.RESEARCH_NOTE_LINE.format(id=finding["evidence_id"], label=item.get("label") or item.get("citation") or "", role=prompts.RESEARCH_ROLE.get(finding["role"], finding["role"]), relevance=finding["relevance_ko"], quote=finding.get("quote", ""), unchecked=unchecked)
        comparison = finding.get("comparison")
        if comparison:
            line += prompts.RESEARCH_NOTE_COMPARISON.format(issue=comparison.get("issue_ko", ""), holding=comparison.get("holding_ko", ""), facts=comparison.get("material_facts_ko", ""), same=comparison.get("same_ko", ""), different=comparison.get("different_ko", ""))
        lines.append(line)
    return prompts.RESEARCH_NOTE.format(
        issue=issue, summary=result.get("summary_ko") or "", lines="\n".join(lines) or prompts.RESEARCH_NOTE_NONE, gaps=result.get("gaps_ko") or "없음",
        queries=used["queries"], chunks=used["chunks"], opened=used["opened"], queries_left=left[0], chunks_left=left[1],
    )  # fmt: skip


def build_tools(deps: AnalystDeps) -> list[Any]:
    """The research agent's tools: the run's search and reading, and the note."""
    shared = {t.name: t for t in analyst.build_tools(deps)}

    @tool("report", description=tool_text(RESEARCH_TOOLS["report"]))
    def report(summary_ko: str, findings: list[FindingIn], runtime: ToolRuntime[CaseContext, ResearchState], gaps_ko: str | None = None) -> Command:
        note = {"summary_ko": summary_ko, "findings": [f.model_dump() for f in findings], "gaps_ko": gaps_ko or ""}
        return Command(update={"note": note, "messages": [ToolMessage(prompts.RESEARCH_RECEIVED, name="report", tool_call_id=runtime.tool_call_id)]})

    return [shared["search_law"], shared["get_document"], report]


def research_tool(deps: AnalystDeps) -> Any:
    """The lead's `research` tool: one issue to a research agent in its own context; its note comes back, its
    evidence joins the run's."""

    @tool("research", description=tool_text(prompts.DELEGATED_TOOLS["research"]))
    def research(issue: str, find: str, facts: str, runtime: ToolRuntime[CaseContext, AnalystState]) -> Command:
        messages = runtime.state["messages"]
        max_queries, max_chunks = deps.limit("analyst.max_searches", 12), deps.limit("analyst.max_chunks", 60)
        used = spent(messages)
        left = (max_queries - used[0], max_chunks - used[1])
        if left[0] <= 0 or left[1] <= 0:
            text = prompts.RESEARCH_BUDGET_SPENT.format(queries=max_queries, chunks=max_chunks)
            return Command(update={"messages": [ToolMessage(text, name="research", tool_call_id=runtime.tool_call_id, status="error", additional_kwargs={"queries": 0, "chunks": 0, "opened": []})]})
        brief = next((str(m.content) for m in messages if isinstance(m, HumanMessage)), "")
        case = brief.split("\n\n[예산]")[0]
        tools = deps.limit("analyst.research_tool_calls", MAX_TOOLS)
        control = ResearchControl(deps, queries_left=left[0], chunks_left=left[1], used=used)
        agent = create_agent(deps.services.chat("llm.analyst", max_tokens=6000, effort="medium"), tools=build_tools(deps), system_prompt=control.prompt, middleware=[control], context_schema=CaseContext, name=RESEARCHER)
        text = prompts.RESEARCH_BRIEF.format(issue=issue, find=find, facts=facts or "없음", case=case, queries=left[0], chunks=left[1], tools=tools)
        emit("message", agent=RESEARCHER, role="user", text=text)
        result = agent.invoke({"messages": [HumanMessage(text)], "evidence": {}}, {"recursion_limit": 4 * tools + 20})
        inner = result.get("messages") or []
        searched = [m for m in inner if isinstance(m, ToolMessage) and m.name == "search_law" and not m.additional_kwargs.get("blocked")]
        queries, chunks = sum(int(m.additional_kwargs.get("queries", 0)) for m in searched), sum(int(m.additional_kwargs.get("chunks", 0)) for m in searched)
        opened = sorted({m.additional_kwargs["doc"] for m in inner if isinstance(m, ToolMessage) and m.name == "get_document" and m.additional_kwargs.get("doc")})
        evidence = result.get("evidence") or {}
        outcome = result.get("result") or {"failed": "노트 없음"}
        counts = {"queries": queries, "chunks": chunks, "opened": len(opened)}
        if outcome.get("failed"):
            text = prompts.RESEARCH_FAILED.format(reason=outcome["failed"])
        else:
            text = note_text(issue, outcome, evidence, deps, used=counts, left=(left[0] - queries, left[1] - chunks))
        emit("state", channel="research", writer=f"{AGENT}/research", summary=f"{issue} · 근거 {len(outcome.get('findings') or [])}건 · 질의 {queries} · 조각 {chunks} · 연 문서 {len(opened)}")
        message = ToolMessage(text, name="research", tool_call_id=runtime.tool_call_id, additional_kwargs={"queries": queries, "chunks": chunks, "opened": opened, "findings": [f["evidence_id"] for f in outcome.get("findings") or []]})
        return Command(update={"evidence": evidence, "messages": [message]})

    return research


__all__ = ["RESEARCHER", "check_note", "opened_by_research", "research_tool", "spent"]
