"""Legal Analyst, the casework structure (analyst.structure = single; design 21 §4–7, design 25 §25.4).

One agent with the same tools as the baseline, and nothing given in advance: no seed articles, no issue
patterns, no list of fact keys. When to search, to ask and to conclude is the agent's to decide; what must hold
whatever the order is checked by code here, and a submission that breaks it is sent back:

- an evidence id is one this run received; an applies / not_applies conclusion rests on at least one norm;
- every target that can identify a person is covered by a requirement or by an analysis that keeps it;
- a question changes an element of the requirement (target, scope, time range) between its options; a question
  without a cited authority is allowed in the first batch only. Rules r2 (part analyst.rules) let one question of
  the first batch through without that, when it asks for the context every other judgment rests on;
- a judgment or decision used in support carries a comparison with this case and a quote that is in that
  paragraph, and a court's judgment has been opened (its order and holding seen) before it supports anything;
- a person whose face is visible is covered whole only with a cue or an authority behind that range.

Rules r3 (design 26) split the submission in two layers: the analyses answer legal questions of the case (an analysis
need not be about one target, or any), and the conclusion for each target is written apart, as a requirement (cover)
or a keep (leave as it is) resting on analyses. Every personal target is then covered by a requirement or a keep.

What is only said once and never enforced: observation signals and standing-out cues no analysis mentions, an
answer no analysis rests on, a conclusion that differs from what a question said its answer would lead to, and
(r2) answers after which nothing was searched or read again: whether an answer changes the issues is the agent's
to judge, so this is a reminder, never a condition.
"""
from __future__ import annotations

from typing import Any, Literal, NotRequired

from langchain.agents import create_agent
from langchain.agents.middleware import hook_config
from langchain.tools import ToolRuntime, tool
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.types import Command, interrupt
from pydantic import BaseModel, ConfigDict, Field

from privframe.core.analyst.linked_observations import uses_linked_observations
from privframe.core.analyst import knowledge, prompts
from privframe.core.analyst.agents import analyst
from privframe.core.analyst.agents.analyst import (
    AGENT,
    SCOPES_BY_KIND,
    AnalystControl,
    AnalystDeps,
    AnalystState,
    apply_answers,
)
from privframe.core.analyst.prompts import (
    SINGLE_FIELDS,
    SINGLE_R2_FIELDS,
    SINGLE_R2_TOOLS,
    SINGLE_R3_FIELDS,
    SINGLE_R3_TOOLS,
    SINGLE_R5P_FIELDS,
    SINGLE_R5P_TOOLS,
    SINGLE_R6_FIELDS,
    SINGLE_R6_TOOLS,
    SINGLE_TOOLS,
)
from privframe.core.contracts import Impact, Question, QuestionOption
from privframe.core.infra.prompt_tools import tool_text
from privframe.core.rag import api as casetext
from privframe.core.infra.runtime import CaseContext, ModelCallError, emit
from privframe.core.video.api import seen

SINGLE = "single"
DELEGATED = "delegated"  # the lead hands research to a research agent (core/analyst/agents/research.py)
STRUCTURES = (SINGLE, DELEGATED)
FREE_QUESTIONS = 4  # questions without a cited authority, first batch only
DECISIONS = ("prec", "detc", "ppc", "expc")  # documents that decide one case on its facts
COURTS = ("prec", "detc")  # opened (order and holding seen) before one of their paragraphs supports a conclusion
SCOPE_KO = {"face": "얼굴", "body": "몸 전체", "text": "글자", "plate": "번호판"}
ANSWERS_HEAD = prompts.SINGLE_R2_ANSWERS.split("{lines}")[0]  # how the tool result that carries answers begins
LATER = ("r2", "r2o", "r3", "r4", "r5", "r5n", "r5p", "r6", "r7")  # the rules written after stage 2: answers re-examined, one context question (r3 adds the two layers)
TWO_LAYERS = ("r3", "r4", "r5", "r5n", "r5p", "r6", "r7")  # the submission in two layers (design 26); r4 is r3 with a reasoning strategy in its text, the same code
EXPLAINED = ("r5", "r5n", "r5p", "r6", "r7")  # the work ends with the decisions and the explanation (design 27): r5 is r4's code with that text
NO_ISSUE = ("r5n", "r5p")  # r5 without the search's issue: the common search_law (queries, kinds) and no line asking for an issue (design 27 §27.10)
TOLD = ("r5p",)  # r5n's code with the analyst's texts changed at four places (design 32): the people-check note quotes the card, the meaning of applicability and the keep rule are told up front, a conclusion is checked person by person, an unknown fact that changes the requirements is asked
TARGETLESS = ("r6", "r7")  # analyses name no target; requirements and keeps alone apply them to targets (design 27)
QUERIES_FIRST = ("r7",)  # search_law(queries, issue, kinds): r6 with only the order of the search tool's arguments changed (design 27 §27.8)
RULES = ("r1", "r2", "r2o", "r3", "r4", "r5", "r5n", "r5p", "r6", "r7")  # every rules id this module runs. Another one never runs here as r1 (m1 has its own module: casework_m1.py, design 35)
R2O_OTHER_LIMIT = 200  # same typed-answer wire contract as m1
R2O_RESERVED_VALUES = {"other", "unknown", "later"}


def system_prompt(*, search: bool, question_rounds: int, free_questions: int = FREE_QUESTIONS, rules: str = "r1", has_plate: bool = False) -> str:
    """The instructions for one run (the text is in core/analyst/prompts.py)."""
    return prompts.single_system_prompt(search=search, question_rounds=question_rounds, free_questions=free_questions, rules=rules, has_plate=has_plate)


def rules_of(deps: AnalystDeps) -> str:
    """The working rules of this run (part analyst.rules): r1 as measured in stage 2, r2 since (design 21 §12.5), r3
    with the two-layer submission (design 26). The delegated structure is written on r2 and always runs with it."""
    chosen = "r2" if delegated(deps) else deps.services.part("analyst.rules").candidate.id
    if chosen not in RULES:  # a candidate the catalog has and this module does not know used to run as r1 without a word
        raise ValueError(f"analyst.rules = {chosen}: core/analyst/agents/casework.py가 모르는 작업 규칙입니다 (아는 규칙: {', '.join(RULES)})")
    return chosen


def delegated(deps: AnalystDeps) -> bool:
    """Whether the lead hands research to a research agent (analyst.structure = delegated) instead of searching.
    Without retrieval there is nothing to hand over, and the structure is the single agent's."""
    return deps.search and deps.services.part("analyst.structure").candidate.id == DELEGATED


# ---------- tool input schemas (what each field means: core/analyst/prompts.py SINGLE_FIELDS) ----------


class OptionIn(BaseModel):
    value: str = Field(description=SINGLE_FIELDS["OptionIn"]["value"])
    label: str = Field(description=SINGLE_FIELDS["OptionIn"]["label"])
    detail: str | None = Field(default=None, description=SINGLE_FIELDS["OptionIn"]["detail"])


class ElementIn(BaseModel):
    target: str = Field(description=SINGLE_FIELDS["ElementIn"]["target"])
    scope: Literal["face", "body", "text", "plate"] = Field(description=SINGLE_FIELDS["ElementIn"]["scope"])
    time_ranges: list[tuple[float, float]] | None = Field(default=None, description=SINGLE_FIELDS["ElementIn"]["time_ranges"])


class ImpactIn(BaseModel):
    option: str = Field(description=SINGLE_FIELDS["ImpactIn"]["option"])
    requirements: list[ElementIn] = Field(default_factory=list, description=SINGLE_FIELDS["ImpactIn"]["requirements"])
    effect_ko: str = Field(description=SINGLE_FIELDS["ImpactIn"]["effect_ko"])


class QuestionIn(BaseModel):
    fact_key: str = Field(description=SINGLE_FIELDS["QuestionIn"]["fact_key"])
    fact_label_ko: str = Field(description=SINGLE_FIELDS["QuestionIn"]["fact_label_ko"])
    prompt_ko: str = Field(description=SINGLE_FIELDS["QuestionIn"]["prompt_ko"])
    options: list[OptionIn] = Field(description=SINGLE_FIELDS["QuestionIn"]["options"])
    why_ko: str = Field(description=SINGLE_FIELDS["QuestionIn"]["why_ko"])
    evidence_ids: list[str] = Field(default_factory=list, description=SINGLE_FIELDS["QuestionIn"]["evidence_ids"])
    impact: list[ImpactIn] = Field(description=SINGLE_FIELDS["QuestionIn"]["impact"])
    targets: list[str] = Field(default_factory=list, description=SINGLE_FIELDS["QuestionIn"]["targets"])


class QuestionInR2(QuestionIn):
    """A question under rules r2: may be marked as the one context question of the first batch."""

    context_only: bool = Field(default=False, description=SINGLE_R2_FIELDS["QuestionIn"]["context_only"])


class ComparisonIn(BaseModel):
    issue_ko: str = Field(description=SINGLE_FIELDS["ComparisonIn"]["issue_ko"])
    holding_ko: str = Field(description=SINGLE_FIELDS["ComparisonIn"]["holding_ko"])
    material_facts_ko: str = Field(description=SINGLE_FIELDS["ComparisonIn"]["material_facts_ko"])
    same_ko: str = Field(description=SINGLE_FIELDS["ComparisonIn"]["same_ko"])
    different_ko: str = Field(description=SINGLE_FIELDS["ComparisonIn"]["different_ko"])
    quote: str = Field(description=SINGLE_FIELDS["ComparisonIn"]["quote"])


class AuthorityIn(BaseModel):
    evidence_id: str
    use: Literal["supports", "contrary", "distinguished"] = Field(description=SINGLE_FIELDS["AuthorityIn"]["use"])
    note_ko: str = Field(default="", description=SINGLE_FIELDS["AuthorityIn"]["note_ko"])
    comparison: ComparisonIn | None = Field(default=None, description=SINGLE_FIELDS["AuthorityIn"]["comparison"])


class AnalysisIn(BaseModel):
    id: str = Field(description=SINGLE_FIELDS["AnalysisIn"]["id"])
    question_of_law: str = Field(description=SINGLE_FIELDS["AnalysisIn"]["question_of_law"])
    applicability: Literal["applies", "not_applies", "uncertain"] = Field(description=SINGLE_FIELDS["AnalysisIn"]["applicability"])
    reasoning_ko: str = Field(description=SINGLE_FIELDS["AnalysisIn"]["reasoning_ko"])
    authorities: list[AuthorityIn] = Field(default_factory=list, description=SINGLE_FIELDS["AnalysisIn"]["authorities"])
    affected_targets: list[str] = Field(default_factory=list, description=SINGLE_FIELDS["AnalysisIn"]["affected_targets"])
    depends_on_questions: list[str] = Field(default_factory=list, description=SINGLE_FIELDS["AnalysisIn"]["depends_on_questions"])
    conservative_assumption: str | None = Field(default=None, description=SINGLE_FIELDS["AnalysisIn"]["conservative_assumption"])


class AnalysisInR3(AnalysisIn):
    """An analysis under rules r3: one legal question of this case and its answer, not a target's protection."""

    question_of_law: str = Field(description=SINGLE_R3_FIELDS["AnalysisIn"]["question_of_law"])
    applicability: Literal["applies", "not_applies", "uncertain"] = Field(description=SINGLE_R3_FIELDS["AnalysisIn"]["applicability"])
    affected_targets: list[str] = Field(default_factory=list, description=SINGLE_R3_FIELDS["AnalysisIn"]["affected_targets"])


class KeepIn(BaseModel):
    """A target left as it is (rules r3), and the analyses that conclusion rests on."""

    target: str = Field(description=SINGLE_R3_FIELDS["KeepIn"]["target"])
    analysis_ids: list[str] = Field(description=SINGLE_R3_FIELDS["KeepIn"]["analysis_ids"])
    reason_ko: str = Field(description=SINGLE_R3_FIELDS["KeepIn"]["reason_ko"])


class AnalysisInR5P(AnalysisInR3):
    """An analysis under rules r3: one legal question of this case and its answer, not a target's protection."""

    model_config = ConfigDict(title="AnalysisInR3")  # r5p changes a description only; the schema keeps r5n's names

    applicability: Literal["applies", "not_applies", "uncertain"] = Field(description=SINGLE_R5P_FIELDS["AnalysisIn"]["applicability"])


class KeepInR5P(KeepIn):
    """A target left as it is (rules r3), and the analyses that conclusion rests on."""

    model_config = ConfigDict(title="KeepIn")

    analysis_ids: list[str] = Field(description=SINGLE_R5P_FIELDS["KeepIn"]["analysis_ids"])


class AnalysisInR6(BaseModel):
    """An analysis under rules r6: one legal question of this case and its answer, naming no target. Which targets
    it applies to is said by the requirements and keeps that rest on it."""

    id: str = Field(description=SINGLE_FIELDS["AnalysisIn"]["id"])
    question_of_law: str = Field(description=SINGLE_R6_FIELDS["AnalysisIn"]["question_of_law"])
    applicability: Literal["applies", "not_applies", "uncertain"] = Field(description=SINGLE_R3_FIELDS["AnalysisIn"]["applicability"])
    reasoning_ko: str = Field(description=SINGLE_R6_FIELDS["AnalysisIn"]["reasoning_ko"])
    authorities: list[AuthorityIn] = Field(default_factory=list, description=SINGLE_FIELDS["AnalysisIn"]["authorities"])
    depends_on_questions: list[str] = Field(default_factory=list, description=SINGLE_FIELDS["AnalysisIn"]["depends_on_questions"])
    conservative_assumption: str | None = Field(default=None, description=SINGLE_FIELDS["AnalysisIn"]["conservative_assumption"])


class KeepInR6(BaseModel):
    """A target left as it is (rules r6): the analyses it rests on name no target."""

    target: str = Field(description=SINGLE_R3_FIELDS["KeepIn"]["target"])
    analysis_ids: list[str] = Field(description=SINGLE_R6_FIELDS["KeepIn"]["analysis_ids"])
    reason_ko: str = Field(description=SINGLE_R3_FIELDS["KeepIn"]["reason_ko"])


class RequirementIn(BaseModel):
    id: str = Field(description=SINGLE_FIELDS["RequirementIn"]["id"])
    statement_ko: str = Field(description=SINGLE_FIELDS["RequirementIn"]["statement_ko"])
    targets: list[str] = Field(description=SINGLE_FIELDS["RequirementIn"]["targets"])
    scope: Literal["face", "body", "text", "plate"] = Field(description=SINGLE_FIELDS["RequirementIn"]["scope"])
    time_ranges: list[tuple[float, float]] | None = Field(default=None, description=SINGLE_FIELDS["RequirementIn"]["time_ranges"])
    derived_from_analysis_ids: list[str] = Field(description=SINGLE_FIELDS["RequirementIn"]["derived_from_analysis_ids"])
    cues: list[str] = Field(default_factory=list, description=SINGLE_FIELDS["RequirementIn"]["cues"])
    evidence_ids: list[str] = Field(default_factory=list, description=SINGLE_FIELDS["RequirementIn"]["evidence_ids"])


class UnresolvedIn(BaseModel):
    item: str = Field(description=SINGLE_FIELDS["UnresolvedIn"]["item"])
    assumption: str = Field(description=SINGLE_FIELDS["UnresolvedIn"]["assumption"])


# ---------- the question gate ----------


def _elements(impact: ImpactIn) -> frozenset[tuple[str, str, Any]]:
    """What an answer leads to, in a form two answers can be compared in: who is covered, how far, when
    (times rounded to half a second; no time = the whole time the target is on screen)."""
    return frozenset((e.target, e.scope, tuple((round(a * 2) / 2, round(b * 2) / 2) for a, b in e.time_ranges) if e.time_ranges else "all") for e in impact.requirements)


def gate(asked: list[QuestionIn], state: dict[str, Any], deps: AnalystDeps) -> tuple[list[Question], list[Question]]:
    """Which of the agent's questions reach the user (design 21 §5). Returns (to ask, removed)."""
    evidence = state.get("evidence") or {}
    previous = state.get("questions") or []
    asked_keys = {q["factKey"] for q in previous if q["status"] != "removed"}
    this_round = max((q["round"] for q in previous if q["status"] != "removed"), default=0) + 1
    max_rounds, per_round = deps.limit("analyst.max_question_rounds", 3), deps.limit("analyst.max_questions", 6)
    enabled = deps.allow_questions and deps.services.part("agent.questions").candidate.id != "disabled"
    kinds = {t["id"]: t["kind"] for t in deps.targets}
    known = {f["key"] for f in state.get("facts") or []}
    context_open = rules_of(deps) in LATER and this_round == 1  # the context exception: r2 (and r3), first batch, one question
    other_enabled = rules_of(deps) == "r2o"
    keep: list[Question] = []
    removed: list[Question] = []
    number, free, seen_keys = len(previous), 0, set()
    for item in asked:
        number += 1
        by_option = {i.option: i for i in item.impact}
        values = [o.value for o in item.options]
        cited = [e for e in item.evidence_ids if e in evidence]
        wrong = [f"{e.target}({e.scope})" for i in item.impact for e in i.requirements if e.target not in kinds or e.scope not in SCOPES_BY_KIND.get(kinds[e.target], set())]
        context = bool(getattr(item, "context_only", False))
        same = len({_elements(by_option[v]) for v in values if v in by_option}) < 2
        reason = None
        if not enabled:
            reason = "이 실행은 사용자 질문을 쓰지 않아 보수적 가정으로 진행합니다."
        elif this_round > max_rounds:
            reason = f"질문 묶음 상한 {max_rounds}번을 넘었습니다."
        elif item.fact_key in asked_keys or item.fact_key in seen_keys:
            reason = "이미 물은 질문입니다."
        elif item.fact_key in known:
            reason = "이미 답을 받은 사실입니다."
        elif len(values) < 2:
            reason = "선택지가 둘 이상이어야 합니다."
        elif other_enabled and any(v.strip().casefold() in R2O_RESERVED_VALUES for v in values):
            reason = "예약어(other, unknown, later)는 일반 선택지 값으로 쓸 수 없습니다."
        elif other_enabled and len({v.strip().casefold() for v in values}) != len(values):
            reason = "선택지 값이 중복되었습니다."
        elif other_enabled and len({o.label.strip().casefold() for o in item.options}) != len(values):
            reason = "선택지 표시 문구가 중복되었습니다."
        elif other_enabled and len(by_option) != len(item.impact):
            reason = "선택지의 impact가 중복되었습니다."
        elif other_enabled and any(i.option.strip().casefold() in {"other", "later"} for i in item.impact):
            reason = "기타와 나중에의 impact는 미리 정할 수 없습니다."
        elif any(v not in by_option for v in values):
            reason = "선택지마다 그 답일 때의 요건(impact)을 적어야 합니다."
        elif wrong:
            reason = f"impact의 대상이나 범위가 맞지 않습니다: {', '.join(wrong)}."
        elif same and not context:
            # the same decision; from r5 the reason also says the issue behind it is still analysed (design 27)
            reason = prompts.SINGLE_R5_GATE_SAME if rules_of(deps) in EXPLAINED else "어느 답이든 요건(대상 · 범위 · 구간)이 같습니다."
        elif same and not context_open:
            reason = "요건이 같은 맥락 질문은 첫 묶음에서 하나만 할 수 있습니다." if rules_of(deps) in LATER else "어느 답이든 요건(대상 · 범위 · 구간)이 같습니다."
        elif same and len({by_option[v].effect_ko.strip() for v in values}) < 2:
            reason = "맥락 질문도 선택지마다 무엇이 달라지는지(effect_ko)를 다르게 적어야 합니다."
        elif not cited and this_round > 1:
            reason = "첫 묶음이 아닌 질문에는 그 질문이 필요한 이유가 된 근거(evidence_ids)가 있어야 합니다."
        elif not cited and free >= FREE_QUESTIONS:
            reason = f"근거를 들지 않은 질문은 첫 묶음에서 {FREE_QUESTIONS}개까지입니다."
        elif len(keep) >= per_round:
            reason = f"한 번에 묻는 질문은 {per_round}개까지입니다."
        seen_keys.add(item.fact_key)
        if reason is None and not cited:
            free += 1
        if reason is None and same:
            context_open = False  # the one context question of this batch is taken
        first_target = next((t for t in deps.targets if t["id"] in item.targets and t["ranges"]), None)
        question = Question(
            id=f"Q{number}", fact_key=item.fact_key, round=this_round, prompt=item.prompt_ko, note=item.fact_label_ko,
            options=[QuestionOption(value=o.value, label=o.label, detail=o.detail) for o in item.options],
            basis=item.why_ko, citations=knowledge.citations_for(item.evidence_ids, evidence),
            impact=[Impact(option=i.option, effect=i.effect_ko, elements=[{"target": e.target, "scope": e.scope, "ranges": [list(r) for r in e.time_ranges or []]} for e in i.requirements]) for i in item.impact],
            status="removed" if reason else "pending", removed_reason=reason,
            targets=[t for t in item.targets if t in kinds], frame_at=first_target["ranges"][0][0] if first_target else None,
            context_only=context and same,
            other_limit=R2O_OTHER_LIMIT if other_enabled and reason is None else None,
        )  # fmt: skip
        (removed if reason else keep).append(question)
    return keep, removed


def _elements_text(elements: list[dict[str, Any]] | None) -> str:
    if not elements:
        return "가릴 것 없음"
    return ", ".join(f"{e['target']} {SCOPE_KO.get(e['scope'], e['scope'])}" + (f" {e['ranges']}" if e.get("ranges") else "") for e in elements)


def _answer_line(question: Question, *, other_enabled: bool = False) -> str:
    """Render the user's answer for the model, preserving the r2 format."""
    if question.status == "deferred":
        return prompts.SINGLE_ANSWER_DEFERRED.format(question=question.id, key=question.fact_key)
    label = prompts.SINGLE_ANSWER_UNKNOWN if question.answer == "unknown" else next((o.label for o in question.options if o.value == question.answer), question.answer)
    said = next((i for i in question.impact if i.option == question.answer), None)
    declared = prompts.SINGLE_ANSWER_DECLARED.format(elements=_elements_text(said.elements)) if said is not None else prompts.SINGLE_ANSWER_UNDECLARED if question.answer == "unknown" else ""
    if other_enabled and question.answer == "other":
        label = question.answer_text or prompts.SINGLE_ANSWER_UNKNOWN
        declared = prompts.SINGLE_R2O_OTHER_ANSWER
    return prompts.SINGLE_ANSWER.format(question=question.id, key=question.fact_key, answer=question.answer, label=label, declared=declared)


def consistency(questions: list[dict[str, Any]], requirements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """For every answered question that said what each answer leads to: does the conclusion do, for each target
    the question was about, what the given answer was said to lead to? One row per (question, target). This says
    whether the run did as it declared, not that the answer was the cause (design 21 §6)."""
    covered: dict[str, set[str]] = {}
    for requirement in requirements:
        for target in requirement.get("targets") or []:
            covered.setdefault(target, set()).add(requirement["scope"])
    rows = []
    for question in questions:
        impacts = {i["option"]: i for i in question.get("impact") or [] if i.get("elements") is not None}
        if question.get("status") != "answered" or not impacts or question.get("contextOnly"):
            continue  # a context question (r2) declared no difference in the requirement, so there is nothing to hold it to
        chosen = impacts.get(str(question.get("answer")))
        if chosen is None:
            continue  # the question did not say what this answer leads to ("모름" without an entry)
        involved = sorted({e["target"] for i in impacts.values() for e in i["elements"]})
        for target in involved:
            expected = {e["scope"] for e in chosen["elements"] if e["target"] == target}
            actual = covered.get(target, set())
            rows.append({"question": question["id"], "target": target, "expected": sorted(expected), "actual": sorted(actual), "match": expected == actual})
    return rows


# ---------- the checks on a submission ----------


def paragraph_text(deps: AnalystDeps, item: dict[str, Any]) -> str:
    """The text of the paragraph an evidence id stands for (the chunk at its position, or the whole unit)."""
    try:
        chunk = deps.services.index().chunk_at(item["doc_id"], item["unit_id"], item.get("at"))
        if chunk is not None:
            return f"{chunk.lead}{chunk.text}"
        document = deps.services.store.load_document(item["doc_id"])
        unit = document.unit(item["unit_id"]) if document else None
        return unit.text if unit else ""
    except Exception:  # noqa: BLE001 - a quote that cannot be looked up is reported as not found, not as a crash
        return ""


def quoted(text: str, quote: str) -> bool:
    """Is the quote in the text as written? Spacing and line breaks are ignored, nothing else."""
    wanted = casetext.squeeze(quote or "").strip("\"'“”‘’.")
    return len(wanted) >= 8 and wanted in casetext.squeeze(text)


def validate(submission: dict[str, Any], state: dict[str, Any], deps: AnalystDeps) -> list[str]:
    """The conditions a submission must meet (design 21 §4.2 · §4.3). Returns the problems in Korean."""
    evidence = state.get("evidence") or {}
    opened = {m.additional_kwargs.get("doc") for m in state.get("messages") or [] if isinstance(m, ToolMessage) and m.name == "get_document" and m.additional_kwargs.get("doc")}
    opened |= {doc for m in state.get("messages") or [] if isinstance(m, ToolMessage) and m.name == "research" for doc in m.additional_kwargs.get("opened") or []}  # opened by the research agent
    grounded = deps.search
    two_layers = rules_of(deps) in TWO_LAYERS
    targetless = rules_of(deps) in TARGETLESS  # analyses name no target: no check that a requirement's targets are in them
    kinds = {t["id"]: t["kind"] for t in deps.targets}
    issues: list[str] = []
    analyses = submission.get("analyses") or []
    ids = [a["id"] for a in analyses]
    if not analyses:
        issues.append("analyses가 비어 있습니다. 적어도 하나의 분석이 필요합니다.")
    if len(set(ids)) != len(ids):
        issues.append("analysis id가 겹칩니다.")
    for analysis in analyses:
        authorities = analysis.get("authorities") or []
        unknown = [a["evidence_id"] for a in authorities if a["evidence_id"] not in evidence]
        if unknown:
            issues.append(f"{analysis['id']}: 이 실행에서 받지 않은 근거 ID {unknown}. 검색 · 열람 결과의 [대괄호] ID만 쓸 수 있습니다.")
        known = [(a, evidence[a["evidence_id"]]) for a in authorities if a["evidence_id"] in evidence]
        supports = [(a, e) for a, e in known if a["use"] == "supports"]
        if grounded and analysis["applicability"] != "uncertain" and not any(e["authority"] == 1 for _, e in supports):
            issues.append(f"{analysis['id']}: 적용 · 비적용 결론에는 뒷받침하는 규범(법령 · 고시) 근거가 하나 이상 있어야 합니다. 조문을 찾아 더하거나 uncertain으로 두고 보수적 가정을 적으세요.")
        if analysis["applicability"] == "uncertain" and not (analysis.get("conservative_assumption") or "").strip():
            issues.append(f"{analysis['id']}: uncertain이면 conservative_assumption을 적어야 합니다.")
        missing = [t for t in analysis.get("affected_targets", []) if t not in kinds]
        if missing:
            issues.append(f"{analysis['id']}: 없는 대상 ID {missing}.")
        for authority, item in known:
            if item["kind"] not in DECISIONS:
                continue
            comparison = authority.get("comparison")
            if not comparison:
                issues.append(f"{analysis['id']}: {authority['evidence_id']}은(는) 판결 · 결정입니다. 비교 기록(comparison: 쟁점, 결론, 중요했던 사실, 같은 점, 다른 점, 인용문)을 적으세요.")
                continue
            if not quoted(paragraph_text(deps, item), comparison.get("quote", "")):
                issues.append(f"{analysis['id']}: {authority['evidence_id']}의 인용문이 그 단락에 없습니다. 그 단락의 문장을 그대로 옮기거나, 문장이 있는 단락의 ID로 바꾸세요.")
            if authority["use"] == "supports" and item["kind"] in COURTS and item["doc_id"] not in opened:
                issues.append(f"{analysis['id']}: {authority['evidence_id']}을(를) 뒷받침으로 쓰려면 먼저 그 단락을 열어(get_document) 주문과 판시사항을 확인하세요.")
    by_id = {a["id"]: a for a in analyses}
    requirements = submission.get("requirements") or []
    if len({r["id"] for r in requirements}) != len(requirements):
        issues.append("requirement id가 겹칩니다.")
    for requirement in requirements:
        sources = [by_id.get(a) for a in requirement.get("derived_from_analysis_ids", [])]
        if not sources or any(s is None for s in sources):
            issues.append(f"{requirement['id']}: derived_from_analysis_ids가 비었거나 없는 분석을 가리킵니다.")
            sources = [s for s in sources if s]
        elif not two_layers and all(s["applicability"] == "not_applies" for s in sources if s):  # r3: not_applies answers a question, it does not clear a target
            issues.append(f"{requirement['id']}: not_applies 분석만으로는 요건을 만들 수 없습니다.")
        unknown = [e for e in requirement.get("evidence_ids", []) if e not in evidence]
        if unknown:
            issues.append(f"{requirement['id']}: 이 실행에서 받지 않은 근거 ID {unknown}.")
        if not requirement.get("targets"):
            issues.append(f"{requirement['id']}: targets가 비어 있습니다.")
        analysed = {t for s in sources if s for t in s.get("affected_targets", [])}
        for target in requirement.get("targets", []):
            if target not in kinds:
                issues.append(f"{requirement['id']}: 없는 대상 ID '{target}'.")
                continue
            if requirement["scope"] not in SCOPES_BY_KIND.get(kinds[target], set()):
                issues.append(f"{requirement['id']}: 대상 {target}에는 scope '{requirement['scope']}'를 쓸 수 없습니다 ({' · '.join(sorted(SCOPES_BY_KIND.get(kinds[target], set())))}).")
            elif sources and not targetless and target not in analysed:
                issues.append(f"{requirement['id']}: 대상 {target}이(가) 이 요건이 나온 분석의 affected_targets에 없습니다.")
            elif requirement["scope"] == "body" and seen(deps.understanding, target, "face") and not requirement.get("cues") and not requirement.get("evidence_ids"):
                issues.append(f"{requirement['id']}: {target}은(는) 얼굴이 보이는 사람입니다. 몸 전체로 가리려면 그 이유가 된 단서(cues)나 근거(evidence_ids)를 적으세요. 얼굴이면 충분하면 face로 두세요.")
        for start, end in requirement.get("time_ranges") or []:
            if end <= start or start < 0:
                issues.append(f"{requirement['id']}: 잘못된 구간 [{start}, {end}].")
    if two_layers:
        return issues + _keeps_problems(submission, by_id, requirements, kinds, deps)
    # every personal target is either covered by a requirement or left as it is by an analysis that says so
    # (not_applies). An analysis that is uncertain, or that applies, does not leave a target as it is: measured
    # runs left people uncovered under "uncertain, assumed internal use" (design 21 §12.4)
    covered, cleared = _accounted(analyses, requirements)
    mentioned = {t for a in analyses for t in a.get("affected_targets", [])}
    personal = [t["id"] for t in deps.targets if t.get("personal") and t.get("ranges")]
    left = [t for t in personal if t not in covered and t not in cleared and t not in mentioned]
    if left:
        issues.append(f"다뤄지지 않은 대상이 있습니다: {', '.join(left)}. 가려야 하면 요건으로, 그대로 두어도 되면 그 이유를 분석(not_applies)으로 남기세요. 사람이나 번호판이 아닌 것으로 보이면 영상을 다시 확인하고 그렇게 적으세요.")
    open_ = [t for t in personal if t not in covered and t not in cleared and t in mentioned]
    if open_:
        issues.append(f"가리는 요건도, 그대로 두는 분석(not_applies)도 없는 대상이 있습니다: {', '.join(open_)}. 판단을 내리지 못했으면(uncertain) 알아볼 수 없게 하는 요건을 두고 가정을 적으세요. 그대로 두려면 근거를 든 not_applies 분석으로 남기세요.")
    return issues


def _keeps_problems(submission: dict[str, Any], analyses: dict[str, dict[str, Any]], requirements: list[dict[str, Any]], kinds: dict[str, str], deps: AnalystDeps) -> list[str]:
    """(r3) The application layer: every personal target is in a requirement or a keep, not both; a keep rests on
    analyses that name its target, not on uncertain ones alone (the measured lesson of design 21 §12.4), and says why."""
    issues: list[str] = []
    kept: dict[str, dict[str, Any]] = {}
    targetless = rules_of(deps) in TARGETLESS  # (r6) the analyses name no target, so a keep is not checked against them
    for keep in submission.get("keeps") or []:
        target = keep.get("target")
        if target not in kinds:
            issues.append(f"keeps: 없는 대상 ID '{target}'.")
            continue
        if target in kept:
            issues.append(f"keeps: 대상 {target}이(가) 두 번 있습니다.")
            continue
        kept[target] = keep
        sources = [analyses.get(a) for a in keep.get("analysis_ids") or []]
        if not sources or any(s is None for s in sources):
            issues.append(f"keeps {target}: analysis_ids가 비었거나 없는 분석을 가리킵니다.")
        sources = [s for s in sources if s]
        if sources and not targetless and not any(target in s.get("affected_targets", []) for s in sources):
            issues.append(f"keeps {target}: 이 대상이 analysis_ids의 분석들의 affected_targets에 없습니다.")
        elif sources and all(s["applicability"] == "uncertain" for s in sources):
            told = rules_of(deps) in TOLD  # the same check; r5p's text says what to do instead of relabelling (design 32)
            issues.append(prompts.SINGLE_R5P_KEEPS_UNCERTAIN.format(target=target) if told else f"keeps {target}: 불확실(uncertain)한 분석만으로는 그대로 둘 수 없습니다. 판단을 내리지 못했으면 알아볼 수 없게 하는 요건을 두고 가정을 적으세요.")
        if not str(keep.get("reason_ko") or "").strip():
            issues.append(f"keeps {target}: 그대로 두는 이유(reason_ko)를 적으세요.")
    covered = {t for r in requirements for t in r.get("targets", [])}
    both = sorted(covered & set(kept))
    if both:
        issues.append(f"요건으로 가리면서 keeps에도 둔 대상이 있습니다: {', '.join(both)}. 가릴지 그대로 둘지 하나로 정하세요.")
    left = [t["id"] for t in deps.targets if t.get("personal") and t.get("ranges") and t["id"] not in covered and t["id"] not in kept]
    if left:
        issues.append(f"가리는 요건도, 그대로 두는 keeps도 없는 대상이 있습니다: {', '.join(left)}. 가려야 하면 요건으로, 그대로 두어도 되면 keeps에 이유와 기대는 분석을 적으세요. 판단을 내리지 못했으면 알아볼 수 없게 하는 요건을 두고 가정을 적으세요. 사람이나 번호판이 아닌 것으로 보이면 영상을 다시 확인하고 그렇게 적으세요.")
    return issues


def record_targets(result: dict[str, Any]) -> dict[str, Any]:
    """(r6) The analyses name no target. Once the result is final (accepted, or made safe by `sanitize`), each
    analysis records the targets of the requirements and keeps that rest on it, for the screens, the scoring and the
    issue judge; none for an analysis no decision rests on. It is a record of the final references and checks nothing."""
    owners: dict[str, list[str]] = {}
    for requirement in result.get("requirements") or []:
        for analysis_id in requirement.get("derived_from_analysis_ids") or []:
            owners.setdefault(analysis_id, []).extend(requirement.get("targets") or [])
    for keep in result.get("keeps") or []:
        for analysis_id in keep.get("analysis_ids") or []:
            owners.setdefault(analysis_id, []).append(keep["target"])
    return {**result, "analyses": [{**a, "affected_targets": list(dict.fromkeys(owners.get(a["id"], [])))} for a in result.get("analyses") or []]}


def _accounted(analyses: list[dict[str, Any]], requirements: list[dict[str, Any]], keeps: list[dict[str, Any]] | None = None) -> tuple[set[str], set[str]]:
    """(targets a requirement covers, targets left as they are): by the keeps under rules r3, otherwise by an
    analysis that leaves them (not_applies)."""
    covered = {t for r in requirements for t in r.get("targets", [])}
    if keeps is not None:
        return covered, {k["target"] for k in keeps}
    return covered, {t for a in analyses if a.get("applicability") == "not_applies" for t in a.get("affected_targets", [])}


SIGNALS = {
    "minor": ("미성년자로 보이는 사람", ("미성년", "아동", "청소년", "어린이")),
    "sensitive": ("민감한 맥락(건강 · 종교 · 정치 등)", ("민감", "건강", "종교", "정치", "노동조합", "범죄", "성적")),
    "private_space": ("사적인 공간", ("사적", "사생활", "주거", "화장실", "탈의")),
}


def notices(submission: dict[str, Any], state: dict[str, Any], deps: AnalystDeps) -> list[str]:
    """What is worth saying once and is not a condition: things this run has in front of it (an observation
    signal, a cue estimated to stand out, an answer, its own declared effect) that the submission passes over."""
    analyses, requirements = submission.get("analyses") or [], submission.get("requirements") or []
    text = " ".join([*(f"{a.get('question_of_law', '')} {a.get('reasoning_ko', '')}" for a in analyses), *(f"{r.get('statement_ko', '')} {' '.join(r.get('cues') or [])}" for r in requirements), *(str(k.get("reason_ko") or "") for k in submission.get("keeps") or []), *(f"{u.get('item', '')} {u.get('assumption', '')}" for u in submission.get("unresolved") or [])])
    out = []
    linked = uses_linked_observations(deps.understanding)
    for signal in sorted(knowledge.observation_signals(deps.understanding) & set(SIGNALS)):
        label, words = SIGNALS[signal]
        if linked and signal == "sensitive":
            label, words = "영상 모델이 보고한 사생활 맥락과 그 근거", (*words, "사생활")
        if not any(word in text for word in words):
            out.append(f"관찰에 {label}이(가) 있는데 어느 분석에서도 다뤄지지 않았습니다.")
    whole = {t for r in requirements if r["scope"] == "body" for t in r.get("targets", [])}
    for target in deps.targets:
        if linked:
            salient = [i["description"] for i in target.get("cueItems") or [] if i.get("source") == "vlm" and i.get("visual_salience") == "high"]
            if salient and target["id"] not in whole and not any(cue[:6] in text for cue in salient):
                out.append(f"{target['id']}의 시각적으로 두드러진 관찰({', '.join(salient[:3])})을 확인하세요. 실제 식별 가능성은 맥락과 다른 근거를 함께 보고 판단하세요.")
            continue
        standing = [i["description"] for i in target.get("cueItems") or [] if i.get("source") == "vlm" and i.get("distinctive") == "yes"]
        if standing and target["id"] not in whole and not any(cue[:6] in text for cue in standing):
            out.append(f"{target['id']}에 눈에 띄는 것으로 추정된 단서({', '.join(standing[:3])})가 있는데 다뤄지지 않았습니다. 얼굴만 가려도 되는 이유를 적거나, 영상을 다시 확인하세요.")
    used = {q for a in analyses for q in a.get("depends_on_questions", [])}
    loose = [q["id"] for q in state.get("questions") or [] if q.get("status") == "answered" and q["id"] not in used]
    if loose:
        out.append(f"답을 받은 질문 {', '.join(loose)}이(가) 어느 분석의 depends_on_questions에도 없습니다.")
    for row in consistency(state.get("questions") or [], [{"targets": r.get("targets", []), "scope": r["scope"]} for r in requirements]):
        if not row["match"]:
            said = " · ".join(SCOPE_KO.get(s, s) for s in row["expected"]) or "가리지 않음"
            did = " · ".join(SCOPE_KO.get(s, s) for s in row["actual"]) or "가리지 않음"
            out.append(f"질문 {row['question']}에서는 받은 답이면 {row['target']}을(를) '{said}'(이)라고 했는데 결론은 '{did}'입니다. 달라진 이유가 있으면 이유를 적어 두세요.")
    if rules_of(deps) in LATER and deps.search:
        out += _unread_after_answers(state)
    return out


READING = ("search_law", "get_document", "research")


def _unread_after_answers(state: dict[str, Any]) -> list[str]:
    """(r2) The last answers were followed by no search and no reading. Only a reminder: an answer that changes
    neither the issues nor what the judgment rests on needs nothing new (design 21 §12.5)."""
    messages = state.get("messages") or []
    answered_at = max((n for n, m in enumerate(messages) if isinstance(m, ToolMessage) and m.name == "ask_user" and str(m.content).startswith(ANSWERS_HEAD)), default=None)
    if answered_at is None:
        return []
    for message in messages[answered_at + 1 :]:
        if isinstance(message, AIMessage) and any(call.get("name") in READING for call in message.tool_calls or []):
            return []
    last_round = max((q.get("round", 0) for q in state.get("questions") or [] if q.get("status") == "answered"), default=0)
    ids = [q["id"] for q in state.get("questions") or [] if q.get("status") == "answered" and q.get("round") == last_round]
    if not ids:
        return []
    return [f"마지막 답({', '.join(ids)})을 받은 뒤 다시 찾거나 열어 본 근거가 없습니다. 그 답이 쟁점이나 판단의 전제를 바꾸지 않았다면 그대로 제출해도 됩니다. 바꿨다면 바뀐 쟁점으로 찾아 읽은 뒤 판단하세요."]


def sanitize(submission: dict[str, Any], state: dict[str, Any], deps: AnalystDeps, issues: list[str]) -> dict[str, Any]:
    """Make a submission that could not be fixed safe to use: drop what cannot be verified, and cover every
    personal target nothing accounts for, marked as uncertain."""
    evidence = state.get("evidence") or {}
    kinds = {t["id"]: t["kind"] for t in deps.targets}
    analyses = []
    for analysis in submission.get("analyses") or []:
        authorities = [a for a in analysis.get("authorities") or [] if a["evidence_id"] in evidence]
        analysis = {**analysis, "authorities": authorities, "affected_targets": [t for t in analysis.get("affected_targets", []) if t in kinds]}
        if deps.search and analysis["applicability"] != "uncertain" and not any(evidence[a["evidence_id"]]["authority"] == 1 and a["use"] == "supports" for a in authorities):
            analysis.update(applicability="uncertain", conservative_assumption=analysis.get("conservative_assumption") or "규범 근거를 확인하지 못해 보수적으로 적용되는 것으로 가정")
        analyses.append(analysis)
    ids = {a["id"] for a in analyses}
    requirements = []
    for requirement in submission.get("requirements") or []:
        requirement = {**requirement, "evidence_ids": [e for e in requirement.get("evidence_ids", []) if e in evidence]}
        requirement["targets"] = [t for t in requirement.get("targets", []) if t in kinds and requirement["scope"] in SCOPES_BY_KIND.get(kinds[t], set())]
        requirement["derived_from_analysis_ids"] = [a for a in requirement.get("derived_from_analysis_ids", []) if a in ids]
        requirement["time_ranges"] = [r for r in requirement.get("time_ranges") or [] if r[1] > r[0] >= 0] or None
        if requirement["targets"]:
            requirements.append(requirement)
    by_id = {a["id"]: a for a in analyses}
    keeps = None
    if rules_of(deps) in TWO_LAYERS:  # a keep that names a target and rests on a known, not merely uncertain, analysis stands
        targetless = rules_of(deps) in TARGETLESS  # r6: the analyses name no target, so a keep is not held to them
        keeps = [k for k in submission.get("keeps") or [] if k.get("target") in kinds and k["target"] not in {t for r in requirements for t in r["targets"]}
                 and any(by_id.get(a) and (targetless or k["target"] in by_id[a].get("affected_targets", [])) and by_id[a]["applicability"] != "uncertain" for a in k.get("analysis_ids") or [])]  # fmt: skip
        keeps = [{**k, "analysis_ids": [a for a in k.get("analysis_ids") or [] if a in by_id]} for k in {k["target"]: k for k in reversed(keeps)}.values()]
    covered, cleared = _accounted(analyses, requirements, keeps)
    left = [t for t in deps.targets if t.get("personal") and t.get("ranges") and t["id"] not in covered and t["id"] not in cleared]
    unresolved = list(submission.get("unresolved") or []) + [{"item": f"검증에서 고치지 못한 사항: {issue}", "assumption": "검증할 수 없는 인용과 대상은 빼고 보수적으로 진행"} for issue in issues]
    if left:
        analyses.append({"id": "A-0", "question_of_law": "가릴지 그대로 둘지 정해지지 않은 대상의 보수적 처리", "applicability": "uncertain", "reasoning_ko": "분석이 이 대상을 가리는 요건도, 그대로 두는 판단도 남기지 않았습니다.", "authorities": [], "affected_targets": [t["id"] for t in left], "depends_on_questions": [], "conservative_assumption": "개인을 알아볼 수 있는 대상이므로 식별할 수 없게 처리"})
        scope_of = {"text": "text", "plate": "plate"}
        for number, target in enumerate(left, start=1):
            scope = scope_of.get(target["kind"]) or ("face" if seen(deps.understanding, target["id"], "face") else "body")
            requirements.append({"id": f"REQ-U{number}", "statement_ko": f"가릴지 그대로 둘지 정해지지 않은 {target['label']}을(를) 보수적으로 식별할 수 없게 처리 (불확실)", "targets": [target["id"]], "scope": scope, "time_ranges": None, "derived_from_analysis_ids": ["A-0"], "cues": [], "evidence_ids": []})
    return {"analyses": analyses, "requirements": requirements, "unresolved": unresolved, **({"keeps": keeps} if keeps is not None else {})}


# ---------- middleware ----------


class CaseworkState(AnalystState):
    noticed: NotRequired[bool]
    verified: NotRequired[bool]  # the verification agent (analyst.verifier) has read this run's submission once


class CaseworkControl(AnalystControl):
    """The baseline's budgets, with this structure's checks in place of the citation validator and the pattern
    coverage question."""

    state_schema = CaseworkState

    def __init__(self, deps: AnalystDeps):
        super().__init__(deps)
        self.excerpts = False
        self.verifier = deps.search and deps.services.part("analyst.verifier").candidate.id != "off"
        rounds = deps.limit("analyst.max_question_rounds", 3)
        if delegated(deps):
            self.prompt = prompts.delegated_system_prompt(question_rounds=rounds, free_questions=FREE_QUESTIONS)
        else:
            self.prompt = system_prompt(
                search=deps.search,
                question_rounds=rounds,
                rules=rules_of(deps),
                has_plate=any(target["kind"] == "plate" for target in deps.targets),
            )

    @hook_config(can_jump_to=["end"])
    def before_model(self, state: AnalystState, runtime: Any) -> dict[str, Any] | None:
        submission = state.get("submission")
        if not submission:
            turns = sum(1 for m in state["messages"] if isinstance(m, AIMessage))
            if turns > self.max_tools + 8:
                emit("activity", text="분석이 예산 안에 끝나지 않아 보수적 가정으로 마칩니다.", tone="warn")
                return {"result": {"analyses": [], "requirements": [], "unresolved": [], "forced": True}, "jump_to": "end"}
            return None
        node = f"{AGENT}/validate"
        task = f"validate#{state.get('retries', 0)}-{int(bool(state.get('noticed')))}-{len(state['messages'])}"
        emit("edge", edge=f"{AGENT}/finalize->{node}", dir="fwd")
        emit("node.start", node=node, task=task)
        issues = validate(submission, state, self.deps)
        retries = state.get("retries", 0)
        update: dict[str, Any]
        if issues and retries < self.max_retries:
            emit("validator", node=node, ok=False, issues=issues)
            emit("budget", agent=AGENT, key="retries", used=retries + 1, limit=self.max_retries)
            feedback = prompts.SINGLE_RETURNED.format(issues="\n".join(f"- {i}" for i in issues))
            update = {"submission": None, "retries": retries + 1, "messages": [HumanMessage(feedback)]}
            emit("edge", edge=f"{node}->{AGENT}/model", dir="fwd")
        elif issues:
            emit("validator", node=node, ok=False, issues=[*issues, "재시도 상한에 닿아 미해결로 기록합니다."])
            emit("activity", text=f"제출 검증에서 {len(issues)}건을 고치지 못해 미해결로 남겼습니다.", tone="warn")
            update = {"result": self._final(sanitize(submission, state, self.deps, issues)), "issues": issues, "submission": None, "jump_to": "end"}
        else:
            said = [] if state.get("noticed") else notices(submission, state, self.deps)
            if said:
                emit("validator", node=node, ok=False, issues=[f"알림(한 번만): {s}" for s in said])
                emit("edge", edge=f"{node}->{AGENT}/model", dir="fwd")
                text = prompts.SINGLE_NOTICED.format(notices="\n".join(f"- {s}" for s in said))
                update = {"submission": None, "noticed": True, "messages": [HumanMessage(text)]}
            else:
                flagged = self._verify(submission, state) if not state.get("verified") and self.verifier else []
                if flagged:
                    emit("validator", node=node, ok=False, issues=[f"검증 에이전트(한 번만): {f['analysis_id']} {f['evidence_id']} {f['verdict']} — {f['why_ko']}" for f in flagged])
                    emit("edge", edge=f"{node}->{AGENT}/model", dir="fwd")
                    from privframe.core.analyst.agents.verifier import returned_text

                    update = {"submission": None, "verified": True, "messages": [HumanMessage(returned_text(flagged))]}
                else:
                    emit("validator", node=node, ok=True, issues=[])
                    update = {"result": self._final(submission), "submission": None, "jump_to": "end"}
        emit("node.end", node=node, task=task, result="ok", costUsd=0, writes=["validation"])
        return update

    def _final(self, result: dict[str, Any]) -> dict[str, Any]:
        """The result as it leaves the analyst: under rules r6 its analyses record the targets resting on them."""
        return record_targets(result) if rules_of(self.deps) in TARGETLESS else result

    def _verify(self, submission: dict[str, Any], state: dict[str, Any]) -> list[dict[str, Any]]:
        """The verification agent's reading of the cited paragraphs (part analyst.verifier), once per analysis."""
        from privframe.core.analyst.agents import verifier

        services = self.deps.services
        evidence = state.get("evidence") or {}

        def text_of(item: dict[str, Any]) -> tuple[str, str]:
            order = ""
            if item["kind"] in verifier.DECISIONS:
                try:
                    order = next((line for line in services.read(item["id"])["header"] if line.startswith("주문:")), "")
                except Exception:  # noqa: BLE001 - the order is context, not required
                    order = ""
            return paragraph_text(self.deps, item), order

        brief = next((str(m.content) for m in state.get("messages") or [] if isinstance(m, HumanMessage)), "")
        facts = "\n".join(f"- {f['key']} = {f['value']} ({f.get('valueLabel') or f.get('label') or ''})" for f in state.get("facts") or [])
        case = brief.split("\n\n[사용자가 답한 사실]")[0] + "\n\n[사용자가 답한 사실]\n" + (facts or "- 없음")
        checks = verifier.checks_of(verifier.from_submission(submission), evidence, text_of)
        node = f"{AGENT}/verify"
        emit("node.start", node=node, task=f"verify#{len(state['messages'])}")
        flagged = verifier.verify(services, case, checks, node=node, agent="verifier")
        emit("state", channel="verification", writer=node, summary=f"근거 {len(checks)}건을 읽음 · 문제 {len(flagged)}건")
        emit("node.end", node=node, task=f"verify#{len(state['messages'])}", result="ok", costUsd=0, writes=["verification"])
        return flagged


# ---------- tools ----------


def build_tools(deps: AnalystDeps) -> list[Any]:
    shared = {t.name: t for t in analyst.build_tools(deps)}  # search and reading are the baseline's, in the result format of the run

    @tool("inspect_visual", description=tool_text(SINGLE_TOOLS["inspect_visual"]))
    def inspect_visual(question: str, target: str | None = None, start: float | None = None, end: float | None = None) -> str:
        frames = analyst._inspection_frames(deps, target, start, end)
        times = ", ".join(f"{deps.times[min(index, len(deps.times) - 1)]:.1f}초" for index, _ in frames[:4])
        cropped = any(crop is not None for _, crop in frames)
        count = min(len(frames), 4)
        context = prompts.SINGLE_INSPECT_CONTEXT_TARGET.format(target=target, count=count, times=times) if target and cropped else prompts.SINGLE_INSPECT_CONTEXT_SPAN.format(count=count, times=times)
        try:
            answer = deps.vision.inspect(question, frames=frames, node=f"{AGENT}/inspect_visual", agent=AGENT, context=context)
        except ModelCallError as error:
            return prompts.SINGLE_INSPECT_FAILED.format(error=error)
        observed = prompts.SINGLE_INSPECT_OBSERVED.format(observed=answer["observed"]) if answer.get("observed") else ""
        return prompts.SINGLE_INSPECT_ANSWER.format(observed=observed, answer=answer.get("answer", ""), verdict=answer.get("verdict", "unclear"), confidence=float(answer.get("confidence") or 0))

    r2 = rules_of(deps) in LATER  # r3 asks as r2 does
    other_enabled = rules_of(deps) == "r2o"
    two_layers = rules_of(deps) in TWO_LAYERS

    def ask(questions: list[QuestionIn], runtime: ToolRuntime[CaseContext, AnalystState]) -> Command:
        state = runtime.state
        keep, removed = gate(questions, state, deps)
        if not keep:
            reasons = "; ".join(f"{q.fact_key}: {q.removed_reason}" for q in removed) or "질문이 없습니다"
            emit("state", channel="questions", writer="질문 게이트", summary=f"생성 {len(questions)} → 질문 0 ({reasons})")
            text = prompts.SINGLE_ASK_NONE.format(reasons=reasons)
            return Command(update={"questions": [q.wire() for q in removed], "messages": [ToolMessage(text, name="ask_user", tool_call_id=runtime.tool_call_id)]})
        round_number, max_rounds = keep[0].round, deps.limit("analyst.max_question_rounds", 3)
        emit("state", channel="questions", writer="질문 게이트", summary=f"생성 {len(questions)} → 제거 {len(removed)} → 질문 {len(keep)}")
        emit("budget", agent=AGENT, key="question_rounds", used=round_number, limit=max_rounds)
        answers = interrupt({"payload": "questions", "summary": f"질문 {len(keep)}건 (묶음 {round_number}/{max_rounds})", "questions": [q.wire() for q in keep], "removed": [q.wire() for q in removed]})
        answered, facts = apply_answers(keep, dict(answers or {}))
        emit("state", channel="facts", writer="await_answers", summary=" · ".join(f"{f.key}={f.value}" for f in facts) or "새 사실 없음 (모두 나중에)")
        lines = [_answer_line(question, other_enabled=other_enabled) for question in answered]
        skipped = [prompts.SINGLE_QUESTION_SKIPPED.format(key=q.fact_key, reason=q.removed_reason) for q in removed]
        text = (prompts.SINGLE_R2_ANSWERS if r2 else prompts.SINGLE_ANSWERS).format(lines="\n".join([*lines, *skipped]))
        return Command(update={"questions": [q.wire() for q in [*answered, *removed]], "facts": [f.wire() for f in facts], "messages": [ToolMessage(text, name="ask_user", tool_call_id=runtime.tool_call_id)]})

    if r2:

        @tool("ask_user", description=tool_text(SINGLE_R2_TOOLS["ask_user"]))
        def ask_user(questions: list[QuestionInR2], runtime: ToolRuntime[CaseContext, AnalystState]) -> Command:
            return ask(questions, runtime)

    else:

        @tool("ask_user", description=tool_text(SINGLE_TOOLS["ask_user"]))
        def ask_user(questions: list[QuestionIn], runtime: ToolRuntime[CaseContext, AnalystState]) -> Command:
            return ask(questions, runtime)

    if rules_of(deps) in TARGETLESS:

        @tool("finalize", description=tool_text(SINGLE_R6_TOOLS["finalize"]))
        def finalize(analyses: list[AnalysisInR6], requirements: list[RequirementIn], runtime: ToolRuntime[CaseContext, AnalystState], keeps: list[KeepInR6] | None = None, unresolved: list[UnresolvedIn] | None = None) -> Command:
            submission = {"analyses": [a.model_dump() for a in analyses], "requirements": [r.model_dump() for r in requirements], "keeps": [k.model_dump() for k in keeps or []], "unresolved": [u.model_dump() for u in unresolved or []]}
            text = f"제출됨: 분석 {len(analyses)}건 · 요건 {len(requirements)}건 · 유지 {len(keeps or [])}건 · 미해결 {len(unresolved or [])}건 → 검증"
            return Command(update={"submission": submission, "messages": [ToolMessage(text, name="finalize", tool_call_id=runtime.tool_call_id)]})

    elif rules_of(deps) in TOLD:  # r5n's submission with the label meaning and the keep rule told in the descriptions

        @tool("finalize", description=tool_text(SINGLE_R5P_TOOLS["finalize"]))
        def finalize(analyses: list[AnalysisInR5P], requirements: list[RequirementIn], runtime: ToolRuntime[CaseContext, AnalystState], keeps: list[KeepInR5P] | None = None, unresolved: list[UnresolvedIn] | None = None) -> Command:
            submission = {"analyses": [a.model_dump() for a in analyses], "requirements": [r.model_dump() for r in requirements], "keeps": [k.model_dump() for k in keeps or []], "unresolved": [u.model_dump() for u in unresolved or []]}
            text = f"제출됨: 분석 {len(analyses)}건 · 요건 {len(requirements)}건 · 유지 {len(keeps or [])}건 · 미해결 {len(unresolved or [])}건 → 검증"
            return Command(update={"submission": submission, "messages": [ToolMessage(text, name="finalize", tool_call_id=runtime.tool_call_id)]})

    elif two_layers:

        @tool("finalize", description=tool_text(SINGLE_R3_TOOLS["finalize"]))
        def finalize(analyses: list[AnalysisInR3], requirements: list[RequirementIn], runtime: ToolRuntime[CaseContext, AnalystState], keeps: list[KeepIn] | None = None, unresolved: list[UnresolvedIn] | None = None) -> Command:
            submission = {"analyses": [a.model_dump() for a in analyses], "requirements": [r.model_dump() for r in requirements], "keeps": [k.model_dump() for k in keeps or []], "unresolved": [u.model_dump() for u in unresolved or []]}
            text = f"제출됨: 분석 {len(analyses)}건 · 요건 {len(requirements)}건 · 유지 {len(keeps or [])}건 · 미해결 {len(unresolved or [])}건 → 검증"
            return Command(update={"submission": submission, "messages": [ToolMessage(text, name="finalize", tool_call_id=runtime.tool_call_id)]})

    else:

        @tool("finalize", description=tool_text(SINGLE_TOOLS["finalize"]))
        def finalize(analyses: list[AnalysisIn], requirements: list[RequirementIn], runtime: ToolRuntime[CaseContext, AnalystState], unresolved: list[UnresolvedIn] | None = None) -> Command:
            submission = {"analyses": [a.model_dump() for a in analyses], "requirements": [r.model_dump() for r in requirements], "unresolved": [u.model_dump() for u in unresolved or []]}
            text = f"제출됨: 분석 {len(analyses)}건 · 요건 {len(requirements)}건 · 미해결 {len(unresolved or [])}건 → 검증"
            return Command(update={"submission": submission, "messages": [ToolMessage(text, name="finalize", tool_call_id=runtime.tool_call_id)]})

    if delegated(deps):
        from privframe.core.analyst.agents.research import research_tool

        reading = [research_tool(deps), shared["get_document"]]  # research is handed over; reading the original stays the lead's
    elif two_layers and deps.search and rules_of(deps) in QUERIES_FIRST:
        # r7: the same tool and text with the queries first. Since r3 put `issue` first, a call carried about one
        # query (r2 3.0); the model writes the arguments in the schema's order (design 27 §27.8)

        @tool("search_law", description=tool_text(SINGLE_R3_TOOLS["search_law"]))
        def search_law(queries: analyst.QUERIES, issue: str, runtime: ToolRuntime[CaseContext, AnalystState], kinds: analyst.KIND_LIST | None = None) -> Command:
            return analyst.search(deps, queries, runtime, kinds, issue=issue)

        reading = [search_law, shared["get_document"]]
    elif two_layers and deps.search and rules_of(deps) not in NO_ISSUE:  # r5n takes the common search below, as r2 does

        @tool("search_law", description=tool_text(SINGLE_R3_TOOLS["search_law"]))
        def search_law(issue: str, queries: analyst.QUERIES, runtime: ToolRuntime[CaseContext, AnalystState], kinds: analyst.KIND_LIST | None = None) -> Command:
            return analyst.search(deps, queries, runtime, kinds, issue=issue)

        reading = [search_law, shared["get_document"]]
    else:
        reading = [shared[name] for name in ("search_law", "get_document") if name in shared] if deps.search else []
    return [*reading, inspect_visual, ask_user, finalize]


def build_analyst(deps: AnalystDeps) -> Any:
    # Claude models get at least 16,000 output tokens on either route (llm.CLAUDE_MAX_TOKENS). OpenRouter wrote
    # 110–215 tokens a second in stage 4, so a reply that long can take over the default 120 s
    model = deps.services.chat("llm.analyst", max_tokens=6000, effort="medium", timeout_s=300)
    control = CaseworkControl(deps)
    return create_agent(model, tools=build_tools(deps), system_prompt=control.prompt, middleware=[control], context_schema=CaseContext, name=AGENT)


__all__ = ["DELEGATED", "EXPLAINED", "LATER", "NO_ISSUE", "QUERIES_FIRST", "RULES", "SINGLE", "TARGETLESS", "TOLD", "TWO_LAYERS", "STRUCTURES", "build_analyst", "delegated", "consistency", "gate", "notices", "record_targets", "rules_of", "sanitize", "system_prompt", "validate"]
