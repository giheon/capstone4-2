"""Legal Analyst: a tool-using agent that derives protection requirements with cited evidence (design §5.2 · §5.3).

Built with LangChain `create_agent`. The model decides what to search, read, look at again or ask; everything
that must be reliable is deterministic code around it:

- tools register every piece of evidence they return, and a submission may cite only those ids;
- a middleware enforces the budgets (tool calls, searches, question rounds, repeated queries);
- `finalize` hands the result to a validator, which sends problems back to the model (at most `max_retries`
  times) and asks one coverage question about reference patterns the analysis seems to have skipped;
- `ask_user` passes the questions through a gate before interrupting the run for the user's answers.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Any, Literal, NotRequired

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware, AgentState, ExtendedModelResponse, hook_config
from langchain.agents.middleware.types import PrivateStateAttr
from langchain.tools import ToolRuntime, tool
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.types import Command, interrupt
from pydantic import BaseModel, BeforeValidator, Field

from privframe.core.analyst import knowledge, prompts
from privframe.core.analyst.prompts import BASELINE_FIELDS, BASELINE_TOOLS, SHARED_TOOLS
from privframe.core.contracts import (
    Fact,
    Impact,
    Question,
    QuestionOption,
    VideoAsset,
    VideoUnderstanding,
    facts_of,
)
from privframe.core.infra.prompt_tools import tool_text
from privframe.core.rag.api import RetrievalError, parse_evidence_id
from privframe.core.rag.api import get_document as read_document
from privframe.core.infra.runtime import BudgetExceeded, CaseContext, ModelCallError, Services, emit
from privframe.core.video.api import Vision, inspection_frames

AGENT = "legal_analyst"
KINDS = Literal["law", "admrul", "prec", "detc", "expc", "ppc", "guideline", "mediation"]


def _one_or_many(value: Any) -> Any:
    """A single query sent as a string is one query, not an error: under rules r3 the model sent `queries` as one
    string in about two searches of five (design 26 §26.6), and each was rejected before it ran. The schema the model
    reads stays a list of strings."""
    return [value] if isinstance(value, str) else value


QUERIES = Annotated[list[str], BeforeValidator(_one_or_many)]
# the same for the document kinds: under r6 the model sent `kinds` as one string ("law") and the search was rejected
# (design 27 §27.6). The schema the model reads stays a list
KIND_LIST = Annotated[list[KINDS], BeforeValidator(_one_or_many)]
SCOPES_BY_KIND = {"person": {"face", "body"}, "text": {"text"}, "plate": {"plate"}, "region": {"region"}}
MAX_QUERIES = 4  # wordings of an issue in one search call


EXCERPTS = "excerpt-v0"  # rag.results: one query, the first 320 characters of each chunk, up to three units on reading
SYSTEM_PROMPT = prompts.BASELINE_SYSTEM_PROMPT  # the text and the rest of what this structure says: core/analyst/prompts.py


def system_prompt(results: str) -> str:
    """The baseline structure's instructions, with the tool lines of the result format in use."""
    return prompts.baseline_system_prompt(results == EXCERPTS)


# ---------- tool input schemas (what each field means: core/analyst/prompts.py BASELINE_FIELDS) ----------


class OptionIn(BaseModel):
    value: str = Field(description=BASELINE_FIELDS["OptionIn"]["value"])
    label: str = Field(description=BASELINE_FIELDS["OptionIn"]["label"])
    detail: str | None = Field(default=None, description=BASELINE_FIELDS["OptionIn"]["detail"])


class ImpactIn(BaseModel):
    option: str = Field(description=BASELINE_FIELDS["ImpactIn"]["option"])
    effect_ko: str = Field(description=BASELINE_FIELDS["ImpactIn"]["effect_ko"])


class QuestionIn(BaseModel):
    fact_key: str = Field(description=BASELINE_FIELDS["QuestionIn"]["fact_key"])
    fact_label_ko: str = Field(description=BASELINE_FIELDS["QuestionIn"]["fact_label_ko"])
    prompt_ko: str = Field(description=BASELINE_FIELDS["QuestionIn"]["prompt_ko"])
    options: list[OptionIn]
    why_ko: str = Field(description=BASELINE_FIELDS["QuestionIn"]["why_ko"])
    evidence_ids: list[str] = Field(default_factory=list)
    impact: list[ImpactIn] = Field(description=BASELINE_FIELDS["QuestionIn"]["impact"])
    targets: list[str] = Field(default_factory=list, description=BASELINE_FIELDS["QuestionIn"]["targets"])


class AnalysisIn(BaseModel):
    id: str
    question_of_law: str
    applicability: Literal["applies", "not_applies", "uncertain"]
    reasoning_ko: str
    evidence_ids: list[str] = Field(default_factory=list)
    affected_targets: list[str] = Field(default_factory=list)
    depends_on_facts: list[str] = Field(default_factory=list)
    conservative_assumption: str | None = None
    pattern_ref: str | None = None
    confidence: float = 0.5


class RequirementIn(BaseModel):
    id: str
    statement_ko: str
    targets: list[str]
    scope: Literal["face", "body", "text", "plate"]
    time_ranges: list[tuple[float, float]] | None = None
    derived_from_analysis_ids: list[str]
    evidence_ids: list[str] = Field(default_factory=list)


class UnresolvedIn(BaseModel):
    item: str
    assumption: str


# ---------- agent state ----------


def _merge_dict(left: dict | None, right: dict | None) -> dict:
    return {**(left or {}), **(right or {})}


def _merge_by(key: str):
    def merge(left: list | None, right: list | None) -> list:
        merged = {item[key]: item for item in left or []}
        merged.update({item[key]: item for item in right or []})
        return list(merged.values())

    return merge


class AnalystState(AgentState):
    # The checkpointer carries only the call pointer across a question or process restart.
    local_dispatch: NotRequired[Annotated[dict[str, str] | None, PrivateStateAttr]]
    evidence: Annotated[dict[str, dict[str, Any]], _merge_dict]
    facts: Annotated[list[dict[str, Any]], _merge_by("key")]
    questions: Annotated[list[dict[str, Any]], _merge_by("id")]
    submission: NotRequired[dict[str, Any] | None]
    result: NotRequired[dict[str, Any] | None]
    retries: NotRequired[int]
    coverage_asked: NotRequired[bool]
    nudges: NotRequired[int]
    issues: NotRequired[list[str]]


@dataclass
class AnalystDeps:
    services: Services
    understanding: VideoUnderstanding
    asset: VideoAsset
    vision: Vision
    targets: list[dict[str, Any]]
    times: list[float]
    allow_questions: bool = True
    search: bool = True  # False = the "without RAG" condition: no search, no document reading, no evidence to cite

    record_first_request: Callable[[Any], None] | None = None

    def limit(self, name: str, default: int) -> int:
        return int(self.services.param(name, default))


# ---------- question gate ----------


def gate_questions(asked: list[QuestionIn], state: dict[str, Any], deps: AnalystDeps) -> tuple[list[Question], list[Question]]:
    """Decide which of the agent's questions reach the user (design §5.3). Returns (to ask, removed)."""
    evidence = state.get("evidence") or {}
    previous = state.get("questions") or []
    asked_keys = {q["factKey"] for q in previous if q["status"] != "removed"}
    rounds = max((q["round"] for q in previous if q["status"] != "removed"), default=0)
    this_round = rounds + 1
    max_rounds, per_round = deps.limit("analyst.max_question_rounds", 2), deps.limit("analyst.max_questions", 6)
    enabled = deps.allow_questions and deps.services.part("agent.questions").candidate.id != "disabled"
    keep: list[Question] = []
    removed: list[Question] = []
    number = len(previous)
    seen: set[str] = set()
    for item in asked:
        number += 1
        effects = {" ".join(i.effect_ko.split()) for i in item.impact}
        reason = None
        if not enabled:
            reason = "이 실행은 사용자 질문을 쓰지 않아 보수적 가정으로 진행합니다."
        elif this_round > max_rounds:
            reason = f"질문 라운드 상한 {max_rounds}회를 넘었습니다."
        elif item.fact_key in asked_keys or item.fact_key in seen:
            reason = "이미 물은 질문입니다."
        elif len(item.options) < 2:
            reason = "선택지가 둘 이상이어야 합니다."
        elif len(effects) < 2:
            reason = "어느 답이든 처리가 달라지지 않습니다."
        elif len(keep) >= per_round:
            reason = f"한 번에 묻는 질문은 {per_round}개까지입니다."
        seen.add(item.fact_key)
        first_target = next((t for t in deps.targets if t["id"] in item.targets and t["ranges"]), None)
        question = Question(
            id=f"Q{number}",
            fact_key=item.fact_key,
            round=this_round,
            prompt=item.prompt_ko,
            note=item.fact_label_ko,
            options=[QuestionOption(value=o.value, label=o.label, detail=o.detail) for o in item.options],
            basis=item.why_ko,
            citations=knowledge.citations_for(item.evidence_ids, evidence),
            impact=[Impact(option=i.option, effect=i.effect_ko) for i in item.impact],
            status="removed" if reason else "pending",
            removed_reason=reason,
            targets=[t for t in item.targets if any(x["id"] == t for x in deps.targets)],
            frame_at=first_target["ranges"][0][0] if first_target else None,
        )
        (removed if reason else keep).append(question)
    return keep, removed


def apply_answers(questions: list[Question], answers: dict[str, Any]) -> tuple[list[Question], list[Fact]]:
    """Record the user's answers on the questions; the facts are what the answered ones say. "later" defers a
    question not answered yet and leaves an answered one as it is; "unknown" is an answer (not known). An answer
    typed instead of chosen (rules m1: a question that takes one has `other_limit`) comes as
    {"value": "other", "text": …}; every other answer is the option's value, as before."""
    for question in questions:
        value = answers.get(question.id, "later")
        text = None
        if isinstance(value, dict):
            value, text = str(value.get("value") or "later"), value.get("text")
        if value == "later":
            if question.status != "answered":
                question.status = "deferred"
            continue
        question.status, question.answer = "answered", value
        if question.other_limit is not None:  # only a question that takes typed answers keeps or clears one
            question.answer_text = " ".join(str(text).split())[: question.other_limit] or None if value == "other" and text else None
    return questions, facts_of(questions)


# ---------- validator ----------


def validate_submission(submission: dict[str, Any], evidence: dict[str, dict[str, Any]], targets: list[dict[str, Any]], today: date | None = None, *, grounded: bool = True) -> list[str]:
    """Deterministic checks on a finalize submission (design §5.2). Returns the problems in Korean. `grounded` is
    False when the run has no evidence to cite (retrieval turned off): a judgement then needs no citation."""
    issues: list[str] = []
    target_kind = {t["id"]: t["kind"] for t in targets}
    analyses = submission.get("analyses") or []
    ids = [a["id"] for a in analyses]
    if not analyses:
        issues.append("analyses가 비어 있습니다. 적어도 하나의 분석이 필요합니다.")
    if len(set(ids)) != len(ids):
        issues.append("analysis id가 겹칩니다.")
    for analysis in analyses:
        unknown = [e for e in analysis.get("evidence_ids", []) if e not in evidence]
        if unknown:
            issues.append(f"{analysis['id']}: 검색·열람 결과에 없는 근거 ID {unknown}. 도구 결과의 [대괄호] ID만 쓸 수 있습니다.")
        cited = [evidence[e] for e in analysis.get("evidence_ids", []) if e in evidence]
        if grounded and analysis["applicability"] != "uncertain" and not cited:
            issues.append(f"{analysis['id']}: 근거 인용이 없습니다. 근거를 찾거나 uncertain으로 두고 보수적 가정을 적으세요.")
        if analysis["applicability"] == "applies" and cited and all(e["authority"] == 3 for e in cited):
            issues.append(f"{analysis['id']}: 참고(3) 자료만으로 적용을 단정했습니다. 규범(1)이나 해석(2) 근거를 더하거나 uncertain으로 두세요.")
        if analysis["applicability"] == "uncertain" and not (analysis.get("conservative_assumption") or "").strip():
            issues.append(f"{analysis['id']}: uncertain이면 conservative_assumption을 적어야 합니다.")
        missing = [t for t in analysis.get("affected_targets", []) if t not in target_kind]
        if missing:
            issues.append(f"{analysis['id']}: 없는 대상 ID {missing}.")
    by_id = {a["id"]: a for a in analyses}
    requirement_ids = [r["id"] for r in submission.get("requirements") or []]
    if len(set(requirement_ids)) != len(requirement_ids):
        issues.append("requirement id가 겹칩니다.")
    for requirement in submission.get("requirements") or []:
        sources = [by_id.get(a) for a in requirement.get("derived_from_analysis_ids", [])]
        if not sources or any(s is None for s in sources):
            issues.append(f"{requirement['id']}: derived_from_analysis_ids가 비었거나 없는 분석을 가리킵니다.")
        elif all(s["applicability"] == "not_applies" for s in sources if s):
            issues.append(f"{requirement['id']}: not_applies 분석만으로는 요건을 만들 수 없습니다.")
        unknown = [e for e in requirement.get("evidence_ids", []) if e not in evidence]
        if unknown:
            issues.append(f"{requirement['id']}: 검색·열람 결과에 없는 근거 ID {unknown}.")
        if not requirement.get("targets"):
            issues.append(f"{requirement['id']}: targets가 비어 있습니다.")
        for target in requirement.get("targets", []):
            if target not in target_kind:
                issues.append(f"{requirement['id']}: 없는 대상 ID '{target}'.")
            elif requirement["scope"] not in SCOPES_BY_KIND.get(target_kind[target], set()):
                allowed = " · ".join(sorted(SCOPES_BY_KIND.get(target_kind[target], set())))
                issues.append(f"{requirement['id']}: 대상 {target}에는 scope '{requirement['scope']}'를 쓸 수 없습니다 ({allowed}).")
        for start, end in requirement.get("time_ranges") or []:
            if end <= start or start < 0:
                issues.append(f"{requirement['id']}: 잘못된 구간 [{start}, {end}].")
    return issues


def sanitize(submission: dict[str, Any], evidence: dict[str, dict[str, Any]], targets: list[dict[str, Any]], issues: list[str]) -> dict[str, Any]:
    """Make an unfixed submission safe to use: drop what cannot be verified and keep the result conservative."""
    known = {t["id"]: t["kind"] for t in targets}
    analyses = []
    for analysis in submission.get("analyses") or []:
        analysis = {**analysis, "evidence_ids": [e for e in analysis.get("evidence_ids", []) if e in evidence], "affected_targets": [t for t in analysis.get("affected_targets", []) if t in known]}
        if analysis["applicability"] != "uncertain" and not analysis["evidence_ids"]:
            analysis.update(applicability="uncertain", conservative_assumption=analysis.get("conservative_assumption") or "근거를 확인하지 못해 보수적으로 적용되는 것으로 가정")
        analyses.append(analysis)
    ids = {a["id"] for a in analyses}
    requirements = []
    for requirement in submission.get("requirements") or []:
        requirement = {**requirement, "evidence_ids": [e for e in requirement.get("evidence_ids", []) if e in evidence]}
        requirement["targets"] = [t for t in requirement.get("targets", []) if t in known and requirement["scope"] in SCOPES_BY_KIND.get(known[t], set())]
        requirement["derived_from_analysis_ids"] = [a for a in requirement.get("derived_from_analysis_ids", []) if a in ids]
        requirement["time_ranges"] = [r for r in requirement.get("time_ranges") or [] if r[1] > r[0] >= 0] or None
        if requirement["targets"]:
            requirements.append(requirement)
    unresolved = list(submission.get("unresolved") or []) + [{"item": f"검증에서 고치지 못한 사항: {issue}", "assumption": "검증할 수 없는 인용과 대상은 빼고 보수적으로 진행"} for issue in issues]
    return {"analyses": analyses, "requirements": requirements, "unresolved": unresolved}


# ---------- middleware: budgets, validator, nudges ----------


def _executed(messages: list[Any], name: str | None = None) -> int:
    return sum(1 for m in messages if isinstance(m, ToolMessage) and not m.additional_kwargs.get("blocked") and (name is None or m.name == name))


def _queries(args: dict[str, Any]) -> list[str]:
    """The queries of a search call, spaces normalized (one `query` is read as a list of one). The budget reads the
    model's raw arguments, so `queries` sent as one string is one query here too, as it is for the tool: before,
    each character counted, and one string spent up to four of the run's queries (design 27 §27.8)."""
    given = _one_or_many(args.get("queries")) or ([args["query"]] if args.get("query") else [])
    return [q for q in dict.fromkeys(" ".join(str(q).split()) for q in given) if q][:MAX_QUERIES]


def _searched_before(messages: list[Any], last_ai: Any, position: int) -> list[str]:
    """The queries of the earlier search calls that ran, for the budget and the same-query check. A call that did not
    run (refused because its arguments did not fit the tool, blocked by a budget, or failed) spent nothing: counted,
    it made a corrected call look like a repeat of a search that never happened (design 27 §27.11)."""
    failed = {m.tool_call_id for m in messages if isinstance(m, ToolMessage) and m.status == "error"}
    turns = [m for m in messages if isinstance(m, AIMessage)]
    return [q for message in turns for c in (message.tool_calls if message is not last_ai else message.tool_calls[:position]) if c["name"] == "search_law" and c["id"] not in failed for q in _queries(c["args"])]


def _blocked(request: Any, text: str) -> ToolMessage:
    call = request.tool_call
    return ToolMessage(text, tool_call_id=call["id"], name=call["name"], status="error", additional_kwargs={"blocked": True})


def _cached(message: Any) -> Any:
    """A copy of the message whose last content block is a cache breakpoint (everything up to it is cached)."""
    content = message.content
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else [dict(b) if isinstance(b, dict) else {"type": "text", "text": str(b)} for b in content]
    if not blocks or isinstance(message, AIMessage):
        return message
    blocks[-1] = {**blocks[-1], "cache_control": {"type": "ephemeral"}}
    return message.model_copy(update={"content": blocks})


class AnalystControl(AgentMiddleware):
    state_schema = AnalystState
    lead_model = True

    def __init__(self, deps: AnalystDeps):
        super().__init__()
        from privframe.core.infra.call_records import Conversation
        self._conversation = Conversation() if getattr(deps.services, "records_dir", None) else None
        self.deps = deps
        self.max_tools = deps.limit("analyst.max_tool_calls", 25)
        self.max_searches = deps.limit("analyst.max_searches", 12)  # search queries
        self.max_chunks = deps.limit("analyst.max_chunks", 60)  # chunks the searches may return in all
        self.excerpts = deps.services.part("rag.results").candidate.id == EXCERPTS  # the first result format had no chunk budget
        self.prompt = system_prompt(deps.services.part("rag.results").candidate.id)
        self.max_retries = deps.limit("analyst.max_retries", 2)
        # Claude caches a prompt only when the request marks it; other providers cache implicitly. The Anthropic
        # API takes one request-level marker (it caches up to the last block); through OpenRouter the marker
        # has to sit on a content block.
        part = deps.services.part("llm.analyst")
        self.cache = "request" if part.candidate.adapter == "anthropic" else "blocks" if part.vendor == "anthropic" else None

    @property
    def name(self) -> str:
        return "validate"

    def before_agent(self, state: AnalystState, runtime: Any) -> dict[str, Any] | None:
        """Runs once per analysis (not again when a question resumes), so the opening events are not repeated."""
        seeded = list((state.get("evidence") or {}).values())
        emit("activity", text="법령과 판례를 찾아 보호 요건을 정리하고 있습니다.", tone="info")
        emit("message", agent=AGENT, role="system", text=self.prompt)  # whole: the Lab shows what the agent was told
        if state.get("facts"):  # a run that starts with answers: a re-evaluation, or one continued past the questions
            emit("state", channel="facts", writer=AGENT, summary=f"사용자가 답한 사실 {len(state['facts'])}건")
        if seeded:
            emit("state", channel="seed_bundle", writer=AGENT, summary=f"핵심 문서 {len(seeded)}건 사전 로딩: " + " · ".join(e["label"] for e in seeded[:9]))
        for key, used, limit in (("tool_calls", 0, self.max_tools), ("searches", 0, self.max_searches), ("question_rounds", 0, self.deps.limit("analyst.max_question_rounds", 2)), ("retries", 0, self.max_retries)):
            emit("budget", agent=AGENT, key=key, used=used, limit=limit)
        return None

    # -- budgets --

    def wrap_model_call(self, request: Any, handler: Any) -> Any:
        """Stop at the case's cost cap, and mark the prompt for caching: the loop resends a growing history
        every turn, and without cache breakpoints Claude bills all of it at the full rate each time
        (measured in M4: 122k uncached input tokens in six turns)."""
        self.deps.services.check_budget()
        if self.cache == "request":
            request = request.override(model_settings={**(request.model_settings or {}), "cache_control": {"type": "ephemeral"}})
        elif self.cache == "blocks" and request.messages:
            system = request.system_message
            request = request.override(system_message=_cached(system) if system is not None else None, messages=[*request.messages[:-1], _cached(request.messages[-1])])
        if self.lead_model and self.deps.record_first_request and len(request.messages) == 1 and isinstance(request.messages[0], HumanMessage):
            self.deps.record_first_request(request)
            self.deps.record_first_request = None
        from privframe.core.infra.call_records import conversation
        checkpoint = request.state.get("local_dispatch")
        session = self._conversation
        if session:
            root = self.deps.services.records_dir / "local-calls"
            session.resume(root, checkpoint)
        token = conversation.set(session)
        try:
            response = handler(request)
        finally:
            conversation.reset(token)
        pointer = session.checkpoint(root, response.result) if session else None
        if pointer or checkpoint:
            return ExtendedModelResponse(response, Command(update={"local_dispatch": pointer}))
        return response

    def wrap_tool_call(self, request: Any, handler: Any) -> Any:
        call = request.tool_call
        done = self.deps.services.tool_results
        key = f"{call['id']}:{json.dumps(call['args'], sort_keys=True, ensure_ascii=False, default=str)}"
        if key in done:
            # When ask_user interrupts, LangGraph runs the other tool calls of the same turn again on resume.
            # Their results are kept so a search or a visual inspection is not paid for twice.
            return done[key]
        repeated = done.get(f"started:{key}", False)  # ask_user itself, running again with the user's answer
        done[f"started:{key}"] = True
        messages = request.state["messages"]
        last_ai = next((m for m in reversed(messages) if isinstance(m, AIMessage)), None)
        position = next((i for i, c in enumerate(last_ai.tool_calls) if c["id"] == call["id"]), 0) if last_ai else 0
        used = _executed(messages) + position + 1
        name = call["name"]
        if name != "finalize" and used > self.max_tools - 1:  # the last call is kept for finalize
            emit("budget", agent=AGENT, key="tool_calls", used=self.max_tools, limit=self.max_tools)
            return _blocked(request, prompts.BUDGET_TOOLS_SPENT.format(limit=self.max_tools))
        if name == "search_law":
            asked = _queries(call["args"])
            earlier = _searched_before(messages, last_ai, position)
            if asked and all(q in earlier for q in asked):
                return _blocked(request, prompts.BUDGET_SAME_QUERY)
            searches = len(earlier) + len(asked)
            if searches > self.max_searches:
                return _blocked(request, prompts.BUDGET_SEARCHES_SPENT.format(limit=self.max_searches))
            chunks = sum(int(m.additional_kwargs.get("chunks", 0)) for m in messages if isinstance(m, ToolMessage) and m.name == "search_law")
            if chunks >= self.max_chunks and not self.excerpts:
                return _blocked(request, prompts.BUDGET_CHUNKS_SPENT.format(limit=self.max_chunks))
            emit("budget", agent=AGENT, key="searches", used=searches, limit=self.max_searches)
        if not repeated:
            emit("budget", agent=AGENT, key="tool_calls", used=min(used, self.max_tools), limit=self.max_tools)
        done[key] = result = handler(request)
        return result

    # -- validator (runs before every model turn; acts only when a submission is waiting) --

    @hook_config(can_jump_to=["end"])
    def before_model(self, state: AnalystState, runtime: Any) -> dict[str, Any] | None:
        submission = state.get("submission")
        if not submission:
            turns = sum(1 for m in state["messages"] if isinstance(m, AIMessage))
            if turns > self.max_tools + 8:  # the model keeps going without submitting
                emit("activity", text="분석이 예산 안에 끝나지 않아 보수적 가정으로 마칩니다.", tone="warn")
                return {"result": {"analyses": [], "requirements": [], "unresolved": [], "forced": True}, "jump_to": "end"}
            return None
        node = f"{AGENT}/validate"
        task = f"validate#{state.get('retries', 0)}-{int(bool(state.get('coverage_asked')))}-{len(state['messages'])}"
        emit("edge", edge=f"{AGENT}/finalize->{node}", dir="fwd")
        emit("node.start", node=node, task=task)
        evidence = state.get("evidence") or {}
        issues = validate_submission(submission, evidence, self.deps.targets, grounded=self.deps.search)
        retries = state.get("retries", 0)
        update: dict[str, Any]
        if issues and retries < self.max_retries:
            emit("validator", node=node, ok=False, issues=issues)
            emit("budget", agent=AGENT, key="retries", used=retries + 1, limit=self.max_retries)
            feedback = prompts.BASELINE_RETURNED.format(issues="\n".join(f"- {i}" for i in issues))
            update = {"submission": None, "retries": retries + 1, "messages": [HumanMessage(feedback)]}
            emit("edge", edge=f"{node}->{AGENT}/model", dir="fwd")
        elif issues:
            emit("validator", node=node, ok=False, issues=[*issues, "재시도 상한에 닿아 미해결로 기록합니다."])
            emit("activity", text=f"인용 검증에서 {len(issues)}건을 고치지 못해 미해결로 남겼습니다.", tone="warn")
            update = {"result": sanitize(submission, evidence, self.deps.targets, issues), "issues": issues, "submission": None, "jump_to": "end"}
        else:
            uncovered = [] if state.get("coverage_asked") else knowledge.uncovered_patterns(self.deps.understanding, submission.get("analyses") or [])
            if uncovered:
                names = ", ".join(f"{p['id']} {p['name']}" for p in uncovered)
                emit("validator", node=node, ok=False, issues=[f"커버리지 점검: 관찰에 있는 '{p['name']}' 패턴이 검토되지 않은 것 같습니다 (질문으로 1회 되돌림)" for p in uncovered])
                emit("edge", edge=f"{node}->{AGENT}/model", dir="fwd")
                question = prompts.BASELINE_COVERAGE.format(names=names)
                update = {"submission": None, "coverage_asked": True, "messages": [HumanMessage(question)]}
            else:
                emit("validator", node=node, ok=True, issues=[])
                update = {"result": submission, "submission": None, "jump_to": "end"}
        emit("node.end", node=node, task=task, result="ok", costUsd=0, writes=["validation"])
        return update

    @hook_config(can_jump_to=["model", "end"])
    def after_model(self, state: AnalystState, runtime: Any) -> dict[str, Any] | None:
        last = state["messages"][-1]
        if isinstance(last, AIMessage) and not last.tool_calls and not state.get("result"):
            nudges = state.get("nudges", 0)
            if nudges >= 2:
                emit("activity", text="분석 모델이 결과를 제출하지 않아 보수적 가정으로 마칩니다.", tone="warn")
                return {"result": {"analyses": [], "requirements": [], "unresolved": [], "forced": True}, "jump_to": "end"}
            return {"nudges": nudges + 1, "messages": [HumanMessage(prompts.NUDGE_FINALIZE)], "jump_to": "model"}
        return None


# ---------- tools ----------


def search(deps: AnalystDeps, queries: list[str], runtime: ToolRuntime[CaseContext, AnalystState], kinds: list[str] | None = None, issue: str | None = None) -> Command:
    """One call of the search tool: several queries at once, the hits as evidence and as the text the analyst reads.
    With `issue` (rules r3) each piece of evidence keeps the issues it was searched for, added to those of earlier
    searches that returned it; nothing is enforced with it, it is the record of what was looked for (design 26)."""
    services = deps.services
    asked = [q for q in dict.fromkeys(" ".join(str(q).split()) for q in queries) if q][:MAX_QUERIES]
    try:
        found = services.search_many(asked, k=deps.limit("rag.top_k", 8), kinds=list(kinds) if kinds else None)
    except RetrievalError as error:
        return Command(update={"messages": [ToolMessage(f"검색 실패: {error}", name="search_law", tool_call_id=runtime.tool_call_id, status="error")]})
    known = (runtime.state.get("evidence") or {}) if issue else {}
    named = " ".join(str(issue or "").split())
    items: dict[str, dict[str, Any]] = {}
    for hit in found:
        item = knowledge.make_evidence(hit.doc_id, hit.unit_id, hit.citation, hit.label, hit.kind, hit.authority, hit.text, ref=hit.evidence_id or None, at=hit.start, path=hit.path)
        if named:
            item["issues"] = list(dict.fromkeys([*(known.get(item["id"]) or {}).get("issues", []), *(items.get(item["id"]) or {}).get("issues", []), named]))
        items.setdefault(item["id"], item)
    text = knowledge.format_hits(found, lambda hit: services.linked(hit.text, hit.kind), queries=len(asked))
    message = ToolMessage(text, name="search_law", tool_call_id=runtime.tool_call_id, additional_kwargs={"chunks": len(found), "queries": len(asked), **({"issue": named} if named else {})})
    return Command(update={"evidence": items, "messages": [message]})


def outline_text(page: dict[str, Any]) -> str:
    """A document's contents as the agent reads them when it opens the document without naming a paragraph."""
    head = f"{page['citation']} · {knowledge.AUTHORITY_LABEL[page['authority'] if page['authority'] in (1, 2, 3) else 3]}"
    return f"{head} — 차례 (단락을 읽으려면 대괄호의 ID로 다시 여세요)\n" + "\n".join(page["outline"])


def build_tools(deps: AnalystDeps) -> list[Any]:
    services = deps.services
    top_k = deps.limit("rag.top_k", 8)

    @tool("search_law", description=tool_text(SHARED_TOOLS["search_law"]))
    def search_law(queries: QUERIES, runtime: ToolRuntime[CaseContext, AnalystState], kinds: KIND_LIST | None = None) -> Command:
        return search(deps, queries, runtime, kinds)

    @tool("get_document", description=tool_text(SHARED_TOOLS["get_document"]))
    def get_document(ref: str, runtime: ToolRuntime[CaseContext, AnalystState], unit: str | None = None) -> Command:
        try:
            page = services.read(ref, unit)
        except RetrievalError as error:
            return Command(update={"messages": [ToolMessage(f"열람 실패: {error}", name="get_document", tool_call_id=runtime.tool_call_id, status="error")]})
        if page["mode"] == "outline":
            return Command(update={"messages": [ToolMessage(outline_text(page), name="get_document", tool_call_id=runtime.tool_call_id)]})
        items: dict[str, dict[str, Any]] = {}
        for item in page["items"] if page["citable"] else []:
            at = parse_evidence_id(item["evidence_id"])[2]
            made = knowledge.make_evidence(page["doc_id"], item["unit_id"], page["citation"], item["label"], page["kind"], page["authority"], item["text"], ref=item["evidence_id"], at=at, path=item["path"])
            items[made["id"]] = made
        # which document was opened is kept on the message: the casework structure asks that a court's judgment be opened before it supports a conclusion
        return Command(update={"evidence": items, "messages": [ToolMessage(knowledge.format_page(page), name="get_document", tool_call_id=runtime.tool_call_id, additional_kwargs={"doc": page["doc_id"]})]})

    @tool("search_law", description=tool_text(BASELINE_TOOLS["search_law_v0"]))
    def search_law_v0(query: str, runtime: ToolRuntime[CaseContext, AnalystState], kinds: list[KINDS] | None = None) -> Command:
        try:
            found = services.search(query, k=top_k, kinds=list(kinds) if kinds else None)
        except RetrievalError as error:
            return Command(update={"messages": [ToolMessage(f"검색 실패: {error}", name="search_law", tool_call_id=runtime.tool_call_id, status="error")]})
        items: dict[str, dict[str, Any]] = {}
        for hit in found:
            item = knowledge.make_evidence(hit.doc_id, hit.unit_id, hit.citation, hit.label, hit.kind, hit.authority, hit.text)
            items.setdefault(item["id"], item)
        lines = [f"{knowledge.distribution(list(items.values()))} — {len(items)}건"]
        lines += [f"[{e['id']}] {e['label']} · {knowledge.AUTHORITY_LABEL[e['authority']]}\n  {e['text']}" for e in items.values()]
        if not items:
            lines.append("검색 결과가 없습니다. 질의를 바꾸거나 근거 부족(uncertain)으로 기록하세요.")
        return Command(update={"evidence": items, "messages": [ToolMessage("\n".join(lines), name="search_law", tool_call_id=runtime.tool_call_id)]})

    @tool("get_document", description=tool_text(BASELINE_TOOLS["get_document_v0"]))
    def get_document_v0(ref: str, runtime: ToolRuntime[CaseContext, AnalystState], unit: str | None = None) -> Command:
        doc_ref, _, from_id = ref.partition("#")
        unit_id = unit or from_id or None
        try:
            document = read_document(services.store, doc_ref, unit_id)
        except RetrievalError as error:
            return Command(update={"messages": [ToolMessage(f"열람 실패: {error}", name="get_document", tool_call_id=runtime.tool_call_id, status="error")]})
        units = document["units"]
        if unit_id is None and len(units) > 3:
            listing = ", ".join(f"{u['unit_id']}" for u in units[:60])
            text = f"{document['citation']} — 단위 {len(units)}개. unit을 지정해 다시 여세요: {listing}{' …' if len(units) > 60 else ''}"
            return Command(update={"messages": [ToolMessage(text, name="get_document", tool_call_id=runtime.tool_call_id)]})
        items: dict[str, dict[str, Any]] = {}
        parts = []
        for u in units[:3]:
            item = knowledge.make_evidence(document["doc_id"], u["unit_id"], document["citation"], u["label"], document["kind"], document["authority"], u["text"])
            items[item["id"]] = item
            body = u["text"] if len(u["text"]) <= 3200 else u["text"][:3200] + " …(이하 생략)"
            parts.append(f"[{item['id']}] {item['label']} · {knowledge.AUTHORITY_LABEL[item['authority']]}\n{body}")
        return Command(update={"evidence": items, "messages": [ToolMessage("\n\n".join(parts), name="get_document", tool_call_id=runtime.tool_call_id)]})

    @tool("inspect_visual", description=tool_text(BASELINE_TOOLS["inspect_visual"]))
    def inspect_visual(question: str, target: str | None = None, start: float | None = None, end: float | None = None) -> str:
        frames = _inspection_frames(deps, target, start, end)
        try:
            answer = deps.vision.inspect(question, frames=frames, node=f"{AGENT}/inspect_visual", agent=AGENT)
        except ModelCallError as error:  # the model can go on without this look; a tool error must not end the case
            return prompts.BASELINE_INSPECT_FAILED.format(error=error)
        return prompts.BASELINE_INSPECT_ANSWER.format(answer=answer.get("answer", ""), verdict=answer.get("verdict", "unclear"), confidence=float(answer.get("confidence") or 0))

    @tool("checklist", description=tool_text(BASELINE_TOOLS["checklist"]))
    def checklist() -> str:
        return knowledge.checklist_text(deps.understanding)

    @tool("ask_user", description=tool_text(BASELINE_TOOLS["ask_user"]))
    def ask_user(questions: list[QuestionIn], runtime: ToolRuntime[CaseContext, AnalystState]) -> Command:
        state = runtime.state
        keep, removed = gate_questions(questions, state, deps)
        if not keep:
            reasons = "; ".join(f"{q.fact_key}: {q.removed_reason}" for q in removed) or "질문이 없습니다"
            emit("state", channel="questions", writer="질문 게이트", summary=f"생성 {len(questions)} → 질문 0 ({reasons})")
            text = prompts.BASELINE_ASK_NONE.format(reasons=reasons)
            return Command(update={"questions": [q.wire() for q in removed], "messages": [ToolMessage(text, name="ask_user", tool_call_id=runtime.tool_call_id)]})
        round_number, max_rounds = keep[0].round, deps.limit("analyst.max_question_rounds", 2)
        emit("state", channel="questions", writer="질문 게이트", summary=f"생성 {len(questions)} → 제거 {len(removed)} → 질문 {len(keep)}")
        emit("budget", agent=AGENT, key="question_rounds", used=round_number, limit=max_rounds)
        answers = interrupt(
            {
                "payload": "questions",
                "summary": f"질문 {len(keep)}건 (라운드 {round_number}/{max_rounds})",
                "questions": [q.wire() for q in keep],
                "removed": [q.wire() for q in removed],
            }
        )
        answered, facts = apply_answers(keep, dict(answers or {}))
        # the record says which facts the answers established (the node that took the answers writes them)
        emit("state", channel="facts", writer="await_answers", summary=" · ".join(f"{f.key}={f.value}" for f in facts) or "새 사실 없음 (모두 나중에)")
        lines = []
        for question in answered:
            if question.status == "deferred":
                lines.append(prompts.BASELINE_ANSWER_DEFERRED.format(key=question.fact_key))
            elif question.answer == "unknown":
                lines.append(prompts.BASELINE_ANSWER_UNKNOWN.format(key=question.fact_key))
            else:
                label = next((o.label for o in question.options if o.value == question.answer), question.answer)
                lines.append(prompts.BASELINE_ANSWER.format(key=question.fact_key, answer=question.answer, label=label))
        text = prompts.BASELINE_ANSWERS.format(lines="\n".join(lines))
        return Command(
            update={
                "questions": [q.wire() for q in [*answered, *removed]],
                "facts": [f.wire() for f in facts],
                "messages": [ToolMessage(text, name="ask_user", tool_call_id=runtime.tool_call_id)],
            }
        )

    @tool("finalize", description=tool_text(BASELINE_TOOLS["finalize"]))
    def finalize(analyses: list[AnalysisIn], requirements: list[RequirementIn], runtime: ToolRuntime[CaseContext, AnalystState], unresolved: list[UnresolvedIn] | None = None) -> Command:
        submission = {
            "analyses": [a.model_dump() for a in analyses],
            "requirements": [r.model_dump() for r in requirements],
            "unresolved": [u.model_dump() for u in unresolved or []],
        }
        text = f"제출됨: 분석 {len(analyses)}건 · 요건 {len(requirements)}건 · 미해결 {len(unresolved or [])}건 → 인용 검증기"
        return Command(update={"submission": submission, "messages": [ToolMessage(text, name="finalize", tool_call_id=runtime.tool_call_id)]})

    if not deps.search:  # without RAG: nothing from the corpus and nothing from the knowledge files
        return [inspect_visual, ask_user, finalize]
    if services.part("rag.results").candidate.id == EXCERPTS:
        return [search_law_v0, get_document_v0, inspect_visual, checklist, ask_user, finalize]
    return [search_law, get_document, inspect_visual, checklist, ask_user, finalize]


def _inspection_frames(deps: AnalystDeps, target: str | None, start: float | None, end: float | None) -> list[tuple[int, Any]]:
    return inspection_frames(deps.understanding, deps.targets, deps.times, target, start, end)




def build_analyst(deps: AnalystDeps) -> Any:
    model = deps.services.chat("llm.analyst", max_tokens=6000, effort="medium")  # multi-step tool use: medium is the recommended start
    prompt = system_prompt(deps.services.part("rag.results").candidate.id)
    return create_agent(model, tools=build_tools(deps), system_prompt=prompt, middleware=[AnalystControl(deps)], context_schema=CaseContext, name=AGENT)


__all__ = ["AGENT", "AnalystDeps", "AnalystState", "BudgetExceeded", "build_analyst", "gate_questions", "apply_answers", "validate_submission", "sanitize"]
