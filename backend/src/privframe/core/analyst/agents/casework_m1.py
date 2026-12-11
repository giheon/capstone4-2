"""Legal Analyst under rules m1 (analyst.rules = m1; design 35): the user's mission-style prompt, and its variants
m2a and m2b (design 37), which change a few texts and two behaviours on the same code path.

The prompt gives the mission, the principles and the completion criteria and leaves the strategy to the agent, so
the code around it says and enforces less than under r1–r7:

- what the agent is sent is facts only: tool results, the calls that did not run and why, what a format check
  found, and that a reply without a tool call is not a submission. No sentence names a judgment or a next tool;
- a question is checked for its format and the run's limits, never for whether its answer would change a mask;
- a submission is checked for its format and its links (ids that exist, a supporting authority or a linked
  uncertainty, a comparison and a real quote for a decided case, one decision for every target). Whether a
  judgment is right is not checked, and an uncertain judgment is not turned into a mask;
- a run whose analysis does not finish fails. Nothing is masked in its place.

The texts are in core/analyst/prompts.py (copies of design 35 appendix A and B, which are the confirmed texts) and
§2.1.3 (m2a · m2b: copies of design 37 §2). What differs between the three (`Rules`):
- m2a: one more sentence in the system prompt (facts that differ per target are asked per target), four question
  field descriptions, and an option value that clashes with the answers every question offers (unknown · later ·
  other) or with another option is renamed and the question delivered instead of refused;
- m2b: m2a, and the submission has no limits: what stays unresolved is written in the grounds and reasons, an
  analysis without a supporting authority is accepted (and counted by the diagnostics), and `applicability` is left
  empty instead of being derived from the limits.
The rules r1–r7 keep their own module (casework.py) and none of this code is on their path.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Annotated, Any, Literal, NotRequired

from langchain.agents import create_agent
from langchain.agents.middleware import hook_config
from langchain.tools import ToolRuntime, tool
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

from privframe.core.analyst import knowledge, prompts
from privframe.core.analyst.agents import analyst, controls
from privframe.core.analyst.agents.analyst import (
    AGENT,
    SCOPES_BY_KIND,
    AnalystControl,
    AnalystDeps,
    AnalystState,
    apply_answers,
)
from privframe.core.analyst.agents.casework import COURTS, DECISIONS, paragraph_text, quoted
from privframe.core.contracts import (
    Analysis,
    Keep,
    Question,
    QuestionOption,
    Requirement,
    VideoAsset,
    VideoUnderstanding,
    clip_ranges,
    merge_ranges,
)
from privframe.core.rag.api import OFF as RETRIEVAL_OFF
from privframe.core.rag.api import RetrievalError, parse_evidence_id
from privframe.core.infra.runtime import CaseContext, ModelCallError, emit
from privframe.core.video.api import seen

RULES = "m1"
FAMILY = ("m1", "m2a", "m2b", "m2a-p1", "m2a-p2", "m2a-p3", "m2a-p4", "m2a-p5", "m2a-p6a", "m2a-p6b", "m2a-p6c")  # every rules id this module runs (design 35, 37, 38, 39)
# The limits of a run that are new with these rules. They are constants, not parameters of a profile: a new
# parameter would change the configuration hash and the model-input snapshot of every measured condition.
QUESTIONS_PER_CALL = 6
TARGETS_PER_QUESTION = 8
RESUBMISSIONS = 2  # how many times a submission may come back from the format check; after that the run fails
OTHER_TEXT_LIMIT = 200  # characters of an answer the user types instead of choosing an option
RESERVED_VALUES = ("unknown", "later", "other")  # the answers every question offers besides its options
MAX_OUTPUT_TOKENS = 32_000  # r1–r7 run with 16,000 (thinking included); the largest recorded output was 12,600
TIMEOUT_S = 300.0
LENGTH_SLACK_S = 0.5  # a range may end this far past the video's length (the observation rounds to a tenth)
NO_TOOL_REPLIES = 2  # replies without a tool call that are answered with the notice; the next one ends the run


@dataclass(frozen=True)
class Rules:
    """What differs between the rules of this module (design 37 §2)."""

    id: str
    prompt: str
    fields: dict[str, dict[str, str]]
    rename: bool  # an option value that clashes is renamed and the question delivered (m2a, m2b) instead of refused (m1)
    limits: bool  # the submission has limits and an analysis without support needs a linked uncertainty (m1, m2a)
    searching: bool = True  # False: the run without retrieval (design 43), whose analyst names authorities by citation


RULESETS = {
    "m1": Rules("m1", prompts.M1_SYSTEM_PROMPT, prompts.M1_FIELDS, rename=False, limits=True),
    "m2a": Rules("m2a", prompts.M2_SYSTEM_PROMPT, prompts.M2A_FIELDS, rename=True, limits=True),
    "m2b": Rules("m2b", prompts.M2_SYSTEM_PROMPT, prompts.M2B_FIELDS, rename=True, limits=False),
    # design 38: the user's prompt candidates on m2a; only the prompt and the field descriptions differ from m2a
    **{f"m2a-p{n}": Rules(f"m2a-p{n}", getattr(prompts, f"M2A_P{n}_SYSTEM_PROMPT"), getattr(prompts, f"M2A_P{n}_FIELDS"), rename=True, limits=True) for n in range(1, 6)},
    # design 39: P6a · P6b · P6c on m2a; again only the prompt and the field descriptions differ from m2a
    **{f"m2a-p6{x}": Rules(f"m2a-p6{x}", getattr(prompts, f"M2A_P6{x.upper()}_SYSTEM_PROMPT"), getattr(prompts, f"M2A_P6{x.upper()}_FIELDS"), rename=True, limits=True) for x in "abc"},
}


# The rules written for a run without retrieval (design 43: m2a only; the others stop at check_supported).
UNSEARCHED = {"m2a": Rules("m2a", prompts.M2A_NO_SEARCH_SYSTEM_PROMPT, prompts.M2A_NO_SEARCH_FIELDS, rename=True, limits=True, searching=False)}


def rules_of(services: Any) -> Rules:
    """The rules a run uses, when they are of this module; m1 otherwise (the unit tests build deps without them).
    With retrieval off, the rules written for that run (design 43)."""
    chosen = services.part("analyst.rules").candidate.id
    if chosen in UNSEARCHED and services.part("rag.retrieval").candidate.id == RETRIEVAL_OFF:
        return UNSEARCHED[chosen]
    return RULESETS.get(chosen, RULESETS[RULES])


def is_mission(rules_id: str) -> bool:
    return rules_id in FAMILY


class Unsupported(ValueError):
    """Rules m1 chosen together with a part they are not written for."""


def check_supported(services: Any) -> None:
    """Rules m1 run the single agent with retrieval, without the verification agent, and with the planner that
    works by rule (it carries required · recommended into the plan; the model planner's output has no place for
    it). Any other combination stops here instead of running as something else (an unknown rules id used to run
    as r1 without a word)."""
    chosen = {slot: services.part(slot).candidate.id for slot in ("analyst.structure", "analyst.verifier", "rag.retrieval", "planner.method")}
    problems = []
    if chosen["analyst.structure"] != "single":
        problems.append(f"analyst.structure = {chosen['analyst.structure']} (single만 지원)")
    if chosen["analyst.verifier"] != "off":
        problems.append(f"analyst.verifier = {chosen['analyst.verifier']} (off만 지원)")
    if chosen["rag.retrieval"] == RETRIEVAL_OFF and services.part("analyst.rules").candidate.id not in UNSEARCHED:
        problems.append(f"rag.retrieval = none (검색 없는 실행의 글은 {', '.join(UNSEARCHED)}에만 있다: 설계 43)")
    if chosen["planner.method"] != "rule":
        problems.append(f"planner.method = {chosen['planner.method']} (rule만 지원: 모자이크의 필요 · 권고가 계획에 실려야 한다)")
    harness = {"controls": "off", "grader": "off", **(services.part("analyst.harness").candidate.options or {})}
    rules = rules_of(services)
    if harness["controls"] not in controls.CONTROLS or harness["grader"] not in controls.GRADERS:
        problems.append(f"analyst.harness = {services.part('analyst.harness').candidate.id} (controls는 {', '.join(controls.CONTROLS)}, grader는 {', '.join(controls.GRADERS)}만 지원)")
    if (harness["controls"] != "off" or harness["grader"] != "off") and not (rules.limits and rules.searching):
        problems.append(f"analyst.harness = {services.part('analyst.harness').candidate.id} (완료 검사 · 감독 채점은 limits가 있고 검색하는 규칙에만: 설계 44)")
    if problems:
        raise Unsupported(f"analyst.rules = {services.part('analyst.rules').candidate.id}과 함께 쓸 수 없는 부품: " + "; ".join(problems))


# ---------- tool input schemas (what each field means: core/analyst/prompts.py M1_FIELDS, design 35 appendix B.1 · B.3) ----------
# The schemas say the shape and the allowed values. What the format check returns in the confirmed sentences
# (an empty list, too few options, an id that does not exist) is left to that check, so the agent reads those
# sentences and not a parser's.


def _schemas(fields: dict[str, dict[str, str]], limits: bool) -> SimpleNamespace:
    """The input models of ask_user and finalize with one rules id's field descriptions. The models keep their
    names, so the schema the agent reads is the same shape for every rules id; m2b's finalize has no limits."""

    def _said(model: str, field: str, **kwargs: Any) -> Any:
        return Field(description=fields[model][field], **kwargs)

    class OptionIn(BaseModel):
        value: str = _said("OptionIn", "value")
        label: str = _said("OptionIn", "label")
        detail: str | None = _said("OptionIn", "detail", default=None)

    class QuestionIn(BaseModel):
        fact_key: str = _said("QuestionIn", "fact_key")
        fact_label_ko: str = _said("QuestionIn", "fact_label_ko")
        prompt_ko: str = _said("QuestionIn", "prompt_ko")
        options: list[OptionIn] = _said("QuestionIn", "options")
        purpose_ko: str = _said("QuestionIn", "purpose_ko")
        targets: list[str] = _said("QuestionIn", "targets", default_factory=list)

    class AskIn(BaseModel):
        questions: list[QuestionIn] = _said("AskIn", "questions")

    class ComparisonIn(BaseModel):
        issue_ko: str = _said("ComparisonIn", "issue_ko")
        holding_ko: str = _said("ComparisonIn", "holding_ko")
        material_facts_ko: str = _said("ComparisonIn", "material_facts_ko")
        same_ko: str = _said("ComparisonIn", "same_ko")
        different_ko: str = _said("ComparisonIn", "different_ko")
        quote: str = _said("ComparisonIn", "quote")

    class AuthorityIn(BaseModel):
        evidence_id: str = _said("AuthorityIn", "evidence_id")
        use: Literal["supports", "contrary", "distinguished"] = _said("AuthorityIn", "use")
        application_ko: str | None = _said("AuthorityIn", "application_ko", default=None)
        comparison: ComparisonIn | None = _said("AuthorityIn", "comparison", default=None)

    class AnalysisIn(BaseModel):
        id: str = _said("AnalysisIn", "id")
        issue_ko: str = _said("AnalysisIn", "issue_ko")
        conclusion_ko: str = _said("AnalysisIn", "conclusion_ko")
        grounds_ko: str = _said("AnalysisIn", "grounds_ko")
        authorities: list[AuthorityIn] = _said("AnalysisIn", "authorities", default_factory=list)
        affected_targets: list[str] = _said("AnalysisIn", "affected_targets", default_factory=list)
        question_ids: list[str] = _said("AnalysisIn", "question_ids", default_factory=list)

    class MaskIn(BaseModel):
        scope: Literal["face", "body", "text", "plate"] = _said("MaskIn", "scope")
        time_ranges: list[tuple[float, float]] | None = _said("MaskIn", "time_ranges", default=None)
        necessity: Literal["required", "recommended"] = _said("MaskIn", "necessity")

    class DecisionIn(BaseModel):
        targets: list[str] = _said("DecisionIn", "targets")
        treatment: Literal["mask", "keep"] = _said("DecisionIn", "treatment")
        masks: list[MaskIn] = _said("DecisionIn", "masks", default_factory=list)
        reason_ko: str = _said("DecisionIn", "reason_ko")
        analysis_ids: list[str] = _said("DecisionIn", "analysis_ids")
        cues: list[str] = _said("DecisionIn", "cues", default_factory=list)

    out = SimpleNamespace(OptionIn=OptionIn, QuestionIn=QuestionIn, AskIn=AskIn, ComparisonIn=ComparisonIn, AuthorityIn=AuthorityIn, AnalysisIn=AnalysisIn, MaskIn=MaskIn, DecisionIn=DecisionIn, fields=fields)
    if not limits:
        class FinalizeIn(BaseModel):
            analyses: list[AnalysisIn] = _said("FinalizeIn", "analyses")
            decisions: list[DecisionIn] = _said("FinalizeIn", "decisions")

        out.FinalizeIn = FinalizeIn
        return out

    class LimitIn(BaseModel):
        kind: Literal["uncertainty", "assumption", "other"] = _said("LimitIn", "kind")
        statement_ko: str = _said("LimitIn", "statement_ko")
        why_ko: str = _said("LimitIn", "why_ko")
        about_analyses: list[str] = _said("LimitIn", "about_analyses", default_factory=list)
        about_targets: list[str] = _said("LimitIn", "about_targets", default_factory=list)
        question_ids: list[str] = _said("LimitIn", "question_ids", default_factory=list)

    class FinalizeIn(BaseModel):  # type: ignore[no-redef]
        analyses: list[AnalysisIn] = _said("FinalizeIn", "analyses")
        decisions: list[DecisionIn] = _said("FinalizeIn", "decisions")
        limits: list[LimitIn] = _said("FinalizeIn", "limits", default_factory=list)

    out.LimitIn, out.FinalizeIn = LimitIn, FinalizeIn
    return out


SCHEMAS = {rules.id: _schemas(rules.fields, rules.limits) for rules in RULESETS.values()}
SCHEMAS_UNSEARCHED = {rules.id: _schemas(rules.fields, rules.limits) for rules in UNSEARCHED.values()}
# m1's models under their names, as tests and readers of this module knew them
_M1 = SCHEMAS[RULES]
OptionIn, QuestionIn, AskIn, ComparisonIn, AuthorityIn = _M1.OptionIn, _M1.QuestionIn, _M1.AskIn, _M1.ComparisonIn, _M1.AuthorityIn
AnalysisIn, MaskIn, DecisionIn, LimitIn, FinalizeIn = _M1.AnalysisIn, _M1.MaskIn, _M1.DecisionIn, _M1.LimitIn, _M1.FinalizeIn


# ---------- what the analyst reads about the answers (design 35 appendix B.2 · B.5) ----------


def key_and_target(question: dict[str, Any]) -> tuple[str, str | None]:
    """A stored question's fact key as the analyst names it, and the target its row is about. A row about one
    target is stored under "<target>.<fact_key>", the shape the people check has always used (person-2.consent),
    so a fact the cards asked and a fact the analyst asks are the same key for the same target."""
    targets = question.get("targets") or []
    key = question["factKey"]
    if len(targets) == 1 and key.startswith(f"{targets[0]}."):
        return key[len(targets[0]) + 1 :], targets[0]
    return key, None


def said(question: dict[str, Any]) -> str | None:
    """The answer a stored question has, as the analyst reads it; None while it has none."""
    if question["status"] == "deferred":
        return prompts.M1_ANSWER_LATER
    if question["status"] != "answered":
        return None
    answer = question.get("answer")
    if answer == "unknown":
        return prompts.M1_ANSWER_UNKNOWN
    if answer == "other" and question.get("answerText"):
        return prompts.M1_ANSWER_OTHER.format(text=question["answerText"])
    option = next((o for o in question.get("options") or [] if o["value"] == answer), None)
    if option is None:
        return str(answer)
    return prompts.M1_ANSWER_DETAIL.format(label=option["label"], detail=option["detail"]) if option.get("detail") else option["label"]


def _about(target: str | None) -> str:
    return prompts.M1_ANSWER_TARGET.format(target=target) if target else ""


def answer_line(question: dict[str, Any], answer: str) -> str:
    """One answer as a line. The first message and the result of ask_user are written by this one function."""
    key, target = key_and_target(question)
    return prompts.M1_ANSWER.format(question=question["id"], key=key, target=_about(target), prompt=question["prompt"], answer=answer)


def brief(state: dict[str, Any], understanding: VideoUnderstanding, services: Any, duration: float, *, asking: bool, previous: dict[str, Any] | None = None, asset: VideoAsset | None = None) -> str:
    """The first message: the observation, every answer the user has given so far, the people the check before the
    analysis left out, and the limits of this run. A re-evaluation adds what changed and the earlier submission
    whole, in the form it was submitted in."""
    from privframe.core.analyst import observations as views
    from privframe.core.analyst.intake import is_intake, skipped_note

    questions = state.get("questions") or []
    answers = [answer_line(q, text) for q in questions if (text := said(q)) is not None]
    parts = [views.observation_text_m1(understanding, state["targets"], duration, asset=asset), prompts.M1_BRIEF_ANSWERS.format(lines="\n".join(answers) or prompts.M1_BRIEF_NO_ANSWERS)]
    others = ((state.get("intake") or {}).get("detail") or {}).get("others") or []
    if others and any(is_intake(q) and q.get("status") == "answered" for q in questions):
        parts.append(prompts.M1_BRIEF_UNASKED.format(people=", ".join(o["target"] for o in others)))
    limit = lambda name, default: int(services.param(f"analyst.{name}", default))  # noqa: E731
    parts.append(prompts.M1_BRIEF_LIMITS.format(lines="\n".join([
        *([prompts.M1_BRIEF_SEARCH.format(queries=limit("max_searches", 12), chunks=limit("max_chunks", 60))] if rules_of(services).searching else []),
        prompts.M1_BRIEF_ASK.format(calls=limit("max_question_rounds", 3), questions=QUESTIONS_PER_CALL, targets=TARGETS_PER_QUESTION) if asking else prompts.M1_BRIEF_ASK_OFF,
        prompts.M1_BRIEF_TOOLS.format(tools=limit("max_tool_calls", 25) - 1),
        prompts.M1_BRIEF_RESUBMIT.format(resubmissions=limit("max_retries", RESUBMISSIONS)),
    ])))  # fmt: skip
    reeval = state.get("reeval")
    if reeval:
        by_id = {q["id"]: q for q in questions}
        changed = []
        for before in reeval.get("changed") or []:
            question = by_id.get(before["id"])
            if question is None:
                continue
            key, target = key_and_target(question)
            was = said({**question, "status": before.get("status"), "answer": before.get("answer"), "answerText": before.get("answerText")}) or prompts.M1_ANSWER_LATER
            changed.append(prompts.M1_BRIEF_CHANGED.format(question=question["id"], key=key, target=_about(target), prompt=question["prompt"], before=was, after=said(question) or prompts.M1_ANSWER_LATER))
        earlier = json.dumps(previous, ensure_ascii=False, indent=1) if previous else prompts.M1_BRIEF_NO_ANSWERS
        parts.append(prompts.M1_BRIEF_REEVAL.format(changed="\n".join(changed) or prompts.M1_BRIEF_NO_ANSWERS, previous=earlier))
    return "\n\n".join(parts) + skipped_note(understanding, state)


# ---------- the question gate: format and limits only ----------


def renamed_values(values: list[str]) -> list[str]:
    """Option values with those that clash renamed (design 37 ③): a value that is one of the answers every question
    offers, or that an earlier option of the question already has, becomes "<value>_<n>" with the first n from 2
    that the question does not use. The analyst reads the answers by their labels, so it never sees the new value."""
    out: list[str] = []
    for value in values:
        new = value
        if value in RESERVED_VALUES or value in out:
            n = 2
            while f"{value}_{n}" in values or f"{value}_{n}" in out:
                n += 1
            new = f"{value}_{n}"
        out.append(new)
    return out


def gate(asked: list[Any], state: dict[str, Any], deps: AnalystDeps) -> tuple[list[Question], list[Question], list[tuple[str, str | None, str]]]:
    """Which rows reach the user. A question with targets becomes one row per target, each with its own answer.
    Returns (rows to ask, rows not delivered, and for each of those its fact key, target and reason). Nothing
    here asks whether an answer would change a mask: what to ask is the analyst's to judge (design 35 §5.3).
    Under m2a · m2b an option value that clashes is renamed instead of the question being refused (design 37 ③)."""
    gates = prompts.M1_GATE
    rename = rules_of(deps.services).rename
    previous = state.get("questions") or []
    known = {q["factKey"]: q for q in previous if q["status"] != "removed"}
    this_call = max((q["round"] for q in previous if q["status"] != "removed"), default=0) + 1
    calls = deps.limit("analyst.max_question_rounds", 3)
    enabled = deps.allow_questions and deps.services.part("agent.questions").candidate.id != "disabled"
    whole = gates["unavailable"] if not enabled else gates["calls"].format(limit=calls) if this_call > calls else None
    targets = {t["id"]: t for t in deps.targets}
    keep: list[Question] = []
    removed: list[Question] = []
    notes: list[tuple[str, str | None, str]] = []
    number, mine = len(previous), set()
    for index, item in enumerate(asked, start=1):
        values = [o.value for o in item.options]
        if rename:
            given, values, bad = values, renamed_values(values), None
            if values != given:
                emit("renamed", agent=AGENT, call=this_call, factKey=item.fact_key, values={a: b for a, b in zip(given, values) if a != b})  # sent again when ask_user runs again on resume: counted once per (call, fact key)
        else:
            bad = next((v for v in values if v in RESERVED_VALUES or values.count(v) > 1), None)
        reason = whole
        if reason is None:
            if index > QUESTIONS_PER_CALL:
                reason = gates["questions"].format(limit=QUESTIONS_PER_CALL)
            elif not item.prompt_ko.strip():
                reason = gates["empty"]
            elif len(item.options) < 2:
                reason = gates["few_options"]
            elif bad is not None:
                reason = gates["option_value"].format(value=bad)
            elif len(set(item.targets)) > TARGETS_PER_QUESTION:
                reason = gates["targets"].format(limit=TARGETS_PER_QUESTION)
        for target in list(dict.fromkeys(item.targets)) or [None]:
            key = f"{target}.{item.fact_key}" if target else item.fact_key
            if key in mine:
                continue  # the same row twice in one call: asked once
            mine.add(key)
            why = reason
            if why is None and target is not None and target not in targets:
                why = gates["target"].format(target=target)
            if why is None and key in known:
                why = gates["asked"].format(question=known[key]["id"], prompt=known[key]["prompt"], answer=said(known[key]) or prompts.M1_ANSWER_LATER)
            number += 1
            ranges = (targets.get(target) or {}).get("ranges") or []
            row = Question(
                id=f"Q{number}", fact_key=key, round=this_call, prompt=item.prompt_ko, note=item.fact_label_ko, options=[QuestionOption(value=v, label=o.label, detail=o.detail) for v, o in zip(values, item.options)], basis=item.purpose_ko,
                status="removed" if why else "pending", removed_reason=why, targets=[target] if target in targets else [], frame_at=ranges[0][0] if ranges else None,
                group=f"ask.{this_call}.{index}" if item.targets else None, other_limit=OTHER_TEXT_LIMIT,
            )  # fmt: skip
            if why:
                removed.append(row)
                notes.append((item.fact_key, target, why))
            else:
                keep.append(row)
    return keep, removed, notes


# ---------- the format check of a submission ----------


def validate(submission: dict[str, Any], state: dict[str, Any], deps: AnalystDeps) -> list[str]:
    """What is wrong with the form of a submission, in the confirmed sentences (design 35 appendix B.4): ids that
    exist, a supporting authority or a linked uncertainty, a comparison and a real quote for a decided case, a court's
    judgment opened before it supports, one decision for every target, ranges inside the video and the target's
    appearance. Whether a judgment is right is not looked at, and no sentence says which way to decide. Under m2b
    there are no limits, and an analysis without a supporting authority is accepted (design 37 §2.4)."""
    said_ = prompts.M1_INVALID
    with_limits = rules_of(deps.services).limits
    searching = rules_of(deps.services).searching
    issues: list[str] = []
    evidence = state.get("evidence") or {}
    opened = {item["doc_id"] for item in evidence.values() if item.get("opened")}
    targets = {t["id"]: t for t in deps.targets}
    asked = {q["id"] for q in state.get("questions") or [] if q["status"] != "removed"}
    analyses, decisions, limits = submission.get("analyses") or [], submission.get("decisions") or [], submission.get("limits") or []
    duration = float(deps.asset.meta.duration_s)

    def unknown(where: str, given: list[str], valid: Any) -> None:
        issues.extend(said_["unknown_id"].format(where=where, id=value) for value in given if value not in valid)

    def empty(where: str, item: dict[str, Any], fields: tuple[str, ...]) -> None:
        issues.extend(said_["empty"].format(where=where, field=field) for field in fields if not (item.get(field) if isinstance(item.get(field), list) else str(item.get(field) or "").strip()))

    if not analyses:
        issues.append(said_["no_analyses"])
    ids = [a["id"] for a in analyses]
    issues.extend(said_["analysis_id"].format(analysis=value) for value in dict.fromkeys(ids) if value and ids.count(value) > 1)
    known = set(ids)
    uncertain = {a for limit in limits if limit["kind"] == "uncertainty" for a in limit.get("about_analyses") or []}
    for number, analysis in enumerate(analyses, start=1):
        name = analysis["id"].strip() or f"analyses의 {number}번째 항목"
        empty(name, analysis, ("id", "issue_ko", "conclusion_ko", "grounds_ko"))
        supports = 0
        for authority in (analysis.get("authorities") or []) if searching else []:
            item = evidence.get(authority["evidence_id"])
            if item is None:
                issues.append(said_["evidence"].format(analysis=name, evidence=authority["evidence_id"]))
                continue
            supports += authority["use"] == "supports"
            if item["kind"] not in DECISIONS:
                continue
            comparison = authority.get("comparison")
            if not comparison:
                issues.append(said_["no_comparison"].format(analysis=name, evidence=authority["evidence_id"]))
            elif not quoted(paragraph_text(deps, item), comparison.get("quote", "")):
                issues.append(said_["quote"].format(analysis=name, evidence=authority["evidence_id"]))
            if authority["use"] == "supports" and item["kind"] in COURTS and item["doc_id"] not in opened:
                issues.append(said_["unopened"].format(analysis=name, evidence=authority["evidence_id"]))
        if not searching:  # design 43: an authority is a citation the analyst wrote; there is nothing registered or opened to check it against
            for authority in analysis.get("authorities") or []:
                empty(name, authority, ("evidence_id",))
                supports += authority["use"] == "supports"
        if with_limits and not supports and analysis["id"] not in uncertain:
            issues.append(said_["no_support"].format(analysis=name))
        unknown(f"{name}의 affected_targets", analysis.get("affected_targets") or [], targets)
        unknown(f"{name}의 question_ids", analysis.get("question_ids") or [], asked)
    about = {a["id"]: set(a.get("affected_targets") or []) for a in analyses}
    decided: Counter[str] = Counter()
    for number, decision in enumerate(decisions, start=1):
        group = list(dict.fromkeys(decision.get("targets") or []))
        if not group:
            issues.append(said_["empty"].format(where=f"decisions의 {number}번째 항목", field="targets"))
            continue
        item = group[0]
        where = f"decisions의 {item} 항목"
        unknown(f"{where}의 targets", group, targets)
        real = [t for t in group if t in targets]
        decided.update(real)
        issues.extend(said_["mixed"].format(item=item, target=t, kind=prompts.M1_KIND.get(targets[t]["kind"], targets[t]["kind"])) for t in real[1:] if targets[t]["kind"] != targets[real[0]]["kind"])
        masks = decision.get("masks") or []
        if decision["treatment"] == "mask" and not masks:
            issues.append(said_["mask_empty"].format(item=item))
        if decision["treatment"] == "keep" and masks:
            issues.append(said_["keep_masks"].format(item=item))
        for mask in masks:
            for kind in dict.fromkeys(targets[t]["kind"] for t in real):
                if mask["scope"] not in SCOPES_BY_KIND.get(kind, set()):
                    issues.append(said_["scope_kind"].format(item=item, scope=mask["scope"], kind=prompts.M1_KIND.get(kind, kind)))
            for start, end in mask.get("time_ranges") or []:
                shown = {"item": item, "start": f"{start:g}", "end": f"{end:g}"}
                if not start < end:
                    issues.append(said_["range_order"].format(**shown))
                elif start < 0 or end > duration + LENGTH_SLACK_S:
                    issues.append(said_["range_length"].format(**shown, length=f"{duration:.1f}"))
                else:  # a target that was never tracked has no appearance to compare with
                    issues.extend(said_["range_absent"].format(**shown, target=t) for t in real if targets[t]["ranges"] and not any(a < end and start < b for a, b in targets[t]["ranges"]))
        empty(where, decision, ("reason_ko", "analysis_ids"))
        unknown(f"{where}의 analysis_ids", decision.get("analysis_ids") or [], known)
        if decision.get("analysis_ids"):
            issues.extend(said_["no_analysis"].format(item=item, target=t) for t in real if not any(t in about.get(a, ()) for a in decision["analysis_ids"]))
    missing = [t for t in targets if t not in decided]
    if missing:
        issues.append(said_["undecided"].format(target=", ".join(missing)))
    twice = [t for t, count in decided.items() if count > 1]
    if twice:
        issues.append(said_["twice"].format(target=", ".join(twice)))
    for number, limit in enumerate(limits, start=1):
        where = f"limits의 {number}번째 항목"
        empty(where, limit, ("statement_ko", "why_ko"))
        if not (limit.get("about_analyses") or limit.get("about_targets")):
            issues.append(said_["unlinked"].format(n=number))
        unknown(f"{where}의 about_analyses", limit.get("about_analyses") or [], known)
        unknown(f"{where}의 about_targets", limit.get("about_targets") or [], targets)
        unknown(f"{where}의 question_ids", limit.get("question_ids") or [], asked)
    return list(dict.fromkeys(issues))


# ---------- control: the limits of a run, and how it ends ----------


class AnalysisFailed(RuntimeError):
    """The analysis did not finish (no submission, or one that never passed the format check). The run fails:
    nothing is masked in its place and nothing is rewritten for it (design 35 §5.5)."""


class MissionState(AnalystState):
    checks_returned: NotRequired[int]  # design 44: submissions the completion checks sent back (one at most)
    completion_gaps: NotRequired[list[dict[str, Any]]]  # design 44: what the checks and the last grading found on the accepted submission
    grades: NotRequired[list[dict[str, Any]]]  # design 44 D: the gradings of this run (two at most: the first, the re-grade)


class MissionControl(AnalystControl):
    """The budgets of the other rules, counted the way the first message tells them: finalize is not a tool call
    of the budget, and what a refused call gets back says what happened and nothing else."""

    state_schema = MissionState

    def __init__(self, deps: AnalystDeps):
        super().__init__(deps)
        self.excerpts = False
        self.prompt = rules_of(deps.services).prompt
        self.max_tools = deps.limit("analyst.max_tool_calls", 25) - 1  # the calls other than finalize
        self.max_retries = deps.limit("analyst.max_retries", RESUBMISSIONS)
        self.harness = harness_options(deps)
        self.controls = self.harness["controls"] != "off"  # design 44 B: K checks and the status notice
        self.grader = self.harness["grader"] != "off"  # design 44 D: the completion grader
        self.extra_turns = int(self.controls) + int(self.grader)  # a submission sent back is one more reply

    def wrap_tool_call(self, request: Any, handler: Any) -> Any:
        call = request.tool_call
        done = self.deps.services.tool_results
        key = f"{call['id']}:{json.dumps(call['args'], sort_keys=True, ensure_ascii=False, default=str)}"
        if key in done:  # a call of the turn ask_user interrupted, run again on resume: its result is kept
            return done[key]
        repeated = done.get(f"started:{key}", False)
        done[f"started:{key}"] = True
        name = call["name"]
        if name != "finalize":
            messages = request.state["messages"]
            last_ai = next((m for m in reversed(messages) if isinstance(m, AIMessage)), None)
            position = next((i for i, c in enumerate(last_ai.tool_calls) if c["id"] == call["id"]), 0) if last_ai else 0
            before = sum(1 for c in last_ai.tool_calls[:position] if c["name"] != "finalize") if last_ai else 0
            used = analyst._executed(messages) - analyst._executed(messages, "finalize") + before + 1
            if used > self.max_tools:
                emit("budget", agent=AGENT, key="tool_calls", used=self.max_tools, limit=self.max_tools)
                return analyst._blocked(request, prompts.M1_TOOLS_SPENT.format(limit=self.max_tools))
            if name == "search_law":
                asked = analyst._queries(call["args"])
                earlier = analyst._searched_before(messages, last_ai, position)
                if asked and all(q in earlier for q in asked):
                    return analyst._blocked(request, prompts.M1_SEARCH_SAME)
                searches = len(earlier) + len(asked)
                if searches > self.max_searches:
                    return analyst._blocked(request, prompts.M1_SEARCH_SPENT.format(limit=self.max_searches))
                chunks = sum(int(m.additional_kwargs.get("chunks", 0)) for m in messages if isinstance(m, ToolMessage) and m.name == "search_law")
                if chunks >= self.max_chunks:
                    return analyst._blocked(request, prompts.M1_CHUNKS_SPENT.format(limit=self.max_chunks))
                emit("budget", agent=AGENT, key="searches", used=searches, limit=self.max_searches)
            if not repeated:
                emit("budget", agent=AGENT, key="tool_calls", used=min(used, self.max_tools), limit=self.max_tools)
        done[key] = result = handler(request)
        return result

    @hook_config(can_jump_to=["end"])
    def before_model(self, state: AnalystState, runtime: Any) -> dict[str, Any] | None:
        if state.get("result"):  # finalize accepted the submission, or the run has failed: nothing more to ask the model
            return {"jump_to": "end"}
        turns = sum(1 for m in state["messages"] if isinstance(m, AIMessage))
        if turns > self.max_tools + self.max_retries + self.extra_turns + 9:  # the model keeps going without a submission that passes
            return {"result": {"failed": f"모델 응답 {turns}회 안에 접수된 제출이 없습니다."}, "jump_to": "end"}
        if self.controls:
            note = self.status_note(state)
            if note is not None:
                return {"messages": [note]}
        return None

    def status_note(self, state: AnalystState) -> SystemMessage | None:
        """Design 44: after a question round, once, the notice of what the code knows (controls.status_note). It is
        appended after every tool result of the turn, as a system message (stage 0: Sonnet 5.5 reads it in place)."""
        messages = state["messages"]
        noted = {m.additional_kwargs.get("status_note") for m in messages if isinstance(m, SystemMessage)}
        rounds = [m.additional_kwargs.get("round") for m in messages if isinstance(m, ToolMessage) and m.name == "ask_user" and m.additional_kwargs.get("round") is not None]
        if not rounds or rounds[-1] in noted:
            return None
        number = int(rounds[-1])
        record = controls.record_from_messages(messages, state.get("questions") or [], state.get("evidence") or {})
        searches = [m for m in messages if isinstance(m, ToolMessage) and m.name == "search_law" and not m.additional_kwargs.get("blocked")]
        left = {
            "tools": self.max_tools - (analyst._executed(messages) - analyst._executed(messages, "finalize")),
            "queries": self.max_searches - sum(int(m.additional_kwargs.get("queries", 0)) for m in searches),
            "chunks": self.max_chunks - sum(int(m.additional_kwargs.get("chunks", 0)) for m in searches),
            "rounds": self.deps.limit("analyst.max_question_rounds", 3) - number,
        }  # fmt: skip
        text = controls.status_note(record, number, left, lambda q, state_: prompts.M44_STATUS_ANSWER.format(question=q["id"], key=key_and_target(q)[0], target=_about(key_and_target(q)[1]), state=state_))
        emit("state", channel="status_note", writer="완료 검사", summary=f"질문 {number}회차 뒤 실행 상태 알림", round=number)
        return SystemMessage(text, additional_kwargs={"status_note": number})

    @hook_config(can_jump_to=["model", "end"])
    def after_model(self, state: AnalystState, runtime: Any) -> dict[str, Any] | None:
        last = state["messages"][-1]
        if isinstance(last, AIMessage) and not last.tool_calls and not state.get("result"):
            nudges = state.get("nudges", 0)
            if nudges >= NO_TOOL_REPLIES:
                stopped = (last.response_metadata or {}).get("stop_reason") or "알 수 없음"
                return {"result": {"failed": f"도구 호출이 없는 응답이 {nudges + 1}번 이어져 제출이 없습니다 (마지막 응답의 종료 사유: {stopped})."}, "jump_to": "end"}
            return {"nudges": nudges + 1, "messages": [HumanMessage(prompts.M1_NO_TOOL_CALL)], "jump_to": "model"}
        return None


# ---------- tools ----------


def build_tools(deps: AnalystDeps) -> list[Any]:
    """The five tools with the confirmed descriptions (design 35 appendix A). Search and reading do what the common
    tools do and return the same text; what differs is what they say when nothing ran or nothing was found."""
    services = deps.services

    @tool("search_law", description=prompts.M1_TOOLS["search_law"])
    def search_law(queries: analyst.QUERIES, runtime: ToolRuntime[CaseContext, MissionState], kinds: analyst.KIND_LIST | None = None) -> Command:
        asked = [q for q in dict.fromkeys(" ".join(str(q).split()) for q in queries) if q][: analyst.MAX_QUERIES]
        try:
            found = services.search_many(asked, k=deps.limit("rag.top_k", 8), kinds=list(kinds) if kinds else None, call=runtime.tool_call_id)
        except RetrievalError as error:
            return Command(update={"messages": [ToolMessage(prompts.M1_SEARCH_FAILED.format(error=str(error).rstrip(".")), name="search_law", tool_call_id=runtime.tool_call_id, status="error")]})
        known = runtime.state.get("evidence") or {}
        items: dict[str, dict[str, Any]] = {}
        for hit in found:
            item = knowledge.make_evidence(hit.doc_id, hit.unit_id, hit.citation, hit.label, hit.kind, hit.authority, hit.text, ref=hit.evidence_id or None, at=hit.start, path=hit.path)
            if (known.get(item["id"]) or {}).get("opened"):
                item["opened"] = True  # found again after it was opened: still opened
            items.setdefault(item["id"], item)
        text = knowledge.format_hits(found, lambda hit: services.linked(hit.text, hit.kind), queries=len(asked)) if found else prompts.M1_SEARCH_NONE.format(queries=len(asked))
        return Command(update={"evidence": items, "messages": [ToolMessage(text, name="search_law", tool_call_id=runtime.tool_call_id, additional_kwargs={"chunks": len(found), "queries": len(asked)})]})

    @tool("get_document", description=prompts.M1_TOOLS["get_document"])
    def get_document(ref: str, runtime: ToolRuntime[CaseContext, MissionState], unit: str | None = None) -> Command:
        try:
            page = services.read(ref, unit)
        except RetrievalError as error:
            return Command(update={"messages": [ToolMessage(prompts.M1_READ_FAILED.format(error=str(error).rstrip(".")), name="get_document", tool_call_id=runtime.tool_call_id, status="error")]})
        if page["mode"] == "outline":
            return Command(update={"messages": [ToolMessage(analyst.outline_text(page), name="get_document", tool_call_id=runtime.tool_call_id)]})
        items: dict[str, dict[str, Any]] = {}
        for item in page["items"] if page["citable"] else []:
            at = parse_evidence_id(item["evidence_id"])[2]
            made = knowledge.make_evidence(page["doc_id"], item["unit_id"], page["citation"], item["label"], page["kind"], page["authority"], item["text"], ref=item["evidence_id"], at=at, path=item["path"])
            items[made["id"]] = {**made, "opened": True}  # kept on the evidence, so a re-evaluation still knows what was read
        return Command(update={"evidence": items, "messages": [ToolMessage(knowledge.format_page(page), name="get_document", tool_call_id=runtime.tool_call_id, additional_kwargs={"doc": page["doc_id"]})]})

    @tool("inspect_visual", description=prompts.M1_TOOLS["inspect_visual"])
    def inspect_visual(question: str, target: str | None = None, start: float | None = None, end: float | None = None) -> str:
        frames = analyst._inspection_frames(deps, target, start, end)[:4]
        stamps = [deps.times[min(index, len(deps.times) - 1)] for index, _ in frames]
        cropped = any(crop is not None for _, crop in frames)
        times = ", ".join(f"{t:.1f}초" for t in stamps)
        context = prompts.SINGLE_INSPECT_CONTEXT_TARGET.format(target=target, count=len(frames), times=times) if target and cropped else prompts.SINGLE_INSPECT_CONTEXT_SPAN.format(count=len(frames), times=times)  # what the vision model is told the pictures are: its own text, unchanged
        try:
            answer = deps.vision.inspect(question, frames=frames, node=f"{AGENT}/inspect_visual", agent=AGENT, context=context)
        except ModelCallError as error:
            return prompts.M1_INSPECT_FAILED.format(error=str(error).rstrip("."))
        lo, hi = start or 0.0, end if end is not None else deps.times[-1]
        moved = bool(target and cropped and (start is not None or end is not None) and not any(lo <= t <= hi for t in stamps))
        lines = [prompts.M1_INSPECT_FRAMES.format(times=", ".join(f"{t:.1f}" for t in stamps)) + (prompts.M1_INSPECT_AROUND.format(target=target) if target and cropped else "")]
        if moved:
            lines.append(prompts.M1_INSPECT_MOVED)
        result = prompts.M1_INSPECT_RESULT.format(observed=answer.get("observed") or "", answer=answer.get("answer", ""), verdict=answer.get("verdict", "unclear"), confidence=float(answer.get("confidence") or 0))
        lines.append(result if answer.get("observed") else result.split("\n", 1)[1])  # the vision model's first instructions return no observation
        return "\n".join(lines)

    rules = rules_of(services)
    harness = harness_options(deps)
    schemas = (SCHEMAS if rules.searching else SCHEMAS_UNSEARCHED)[rules.id]
    fields = schemas.fields

    def ask_user(questions: list[Any], runtime: ToolRuntime[CaseContext, MissionState]) -> Command:
        state = runtime.state
        keep, removed, notes = gate(questions, state, deps)
        undelivered = "\n\n" + prompts.M1_UNDELIVERED.format(lines="\n".join(prompts.M1_UNDELIVERED_LINE.format(key=key, target=_about(target), reason=reason) for key, target, reason in notes)) if notes else ""
        if not keep:
            emit("state", channel="questions", writer="질문 게이트", summary=f"질문 {len(questions)}개 → 전달 0행 (전달되지 않음 {len(removed)}행)")
            return Command(update={"questions": [q.wire() for q in removed], "messages": [ToolMessage(prompts.M1_ANSWERS_NONE + undelivered, name="ask_user", tool_call_id=runtime.tool_call_id)]})
        call, calls = keep[0].round, deps.limit("analyst.max_question_rounds", 3)
        emit("state", channel="questions", writer="질문 게이트", summary=f"질문 {len(questions)}개 → 전달 {len(keep)}행 (전달되지 않음 {len(removed)}행)")
        emit("budget", agent=AGENT, key="question_rounds", used=call, limit=calls)
        answers = interrupt({"payload": "questions", "summary": f"질문 {len(keep)}건 (호출 {call}/{calls})", "questions": [q.wire() for q in keep], "removed": [q.wire() for q in removed]})
        answered, facts = apply_answers(keep, dict(answers or {}))
        emit("state", channel="facts", writer="await_answers", summary=" · ".join(f"{f.key}={f.value}" for f in facts) or "새 사실 없음 (모두 나중에)")
        lines = [answer_line(wire, said(wire) or prompts.M1_ANSWER_LATER) for wire in (q.wire() for q in answered)]
        text = prompts.M1_ANSWERS.format(lines="\n".join(lines)) + undelivered
        return Command(update={"questions": [q.wire() for q in [*answered, *removed]], "facts": [f.wire() for f in facts], "messages": [ToolMessage(text, name="ask_user", tool_call_id=runtime.tool_call_id, additional_kwargs={"round": call})]})

    def submit(runtime: ToolRuntime[CaseContext, MissionState], submission: dict[str, Any]) -> Command:
        state = runtime.state
        node = f"{AGENT}/validate"
        issues = validate(submission, state, deps)
        returned, allowed = state.get("retries", 0), deps.limit("analyst.max_retries", RESUBMISSIONS)
        if not issues:
            emit("validator", node=node, ok=True, issues=[])
            accepted: dict[str, Any] = {}
            gaps: list[dict[str, Any]] = []
            if harness["controls"] != "off":  # design 44 B: the completion checks, once per run, apart from the resubmissions
                record = controls.record_from_messages(state["messages"], state.get("questions") or [], state.get("evidence") or {})
                found = controls.check(submission, record, skip=controls.CONTROLS[harness["controls"]])  # B′ (design 45) leaves out K2
                if found and not state.get("checks_returned"):
                    emit("validator", node=f"{AGENT}/checks", ok=False, issues=[g.text for g in found], gaps=[g.wire() for g in found])
                    return Command(update={"checks_returned": 1, "messages": [ToolMessage(controls.returned_text(found), name="finalize", tool_call_id=runtime.tool_call_id)]})
                if not found:
                    emit("validator", node=f"{AGENT}/checks", ok=True, issues=[])
                gaps.extend(g.wire() for g in found)
            if harness["grader"] != "off":  # design 44 D: grade, send back once, re-grade without sending back
                grades = list(state.get("grades") or [])
                if len(grades) < 2:
                    grade = grade_submission(deps, state, submission, len(grades) + 1)
                    grades.append(grade.wire())
                    emit("state", channel="grade", writer="감독 채점", summary=f"채점 {grade.round}차: {'빈 곳 ' + str(len(grade.gaps)) + '개' if grade.steer else '빈 곳 없음'}", **grade.wire())
                    accepted["grades"] = grades
                    if grade.round == 1:
                        emit("validator", node=f"{AGENT}/grader", ok=not grade.steer, issues=[g["what"] for g in grade.gaps])
                        if grade.steer:
                            text = controls.evidence_returned_text(grade) if grade.rubric == controls.EVIDENCE_RUBRIC_ID else controls.grader_returned_text(grade)
                            return Command(update={"grades": grades, "messages": [ToolMessage(text, name="finalize", tool_call_id=runtime.tool_call_id)]})
                last = grades[-1] if grades else None
                gaps.extend({"check": "grader", **g} for g in (last or {}).get("gaps") or [])
            if harness["controls"] != "off" or harness["grader"] != "off":
                emit("state", channel="completion_gaps", writer="완료 검사", summary=f"남은 빈 곳 {len(gaps)}개", count=len(gaps), gaps=gaps)
                accepted["completion_gaps"] = gaps
            return Command(update={"result": submission, **accepted, "messages": [ToolMessage("제출이 접수됨.", name="finalize", tool_call_id=runtime.tool_call_id)]})  # the run ends here: the model is not called again and does not read this
        if returned >= allowed:
            emit("validator", node=node, ok=False, issues=[*issues, "재제출 횟수를 모두 써 분석 실패로 끝납니다."])
            failed = {"failed": f"제출이 형식 검증을 {returned + 1}번 통과하지 못했습니다: " + " / ".join(issues[:5])}
            return Command(update={"result": failed, "messages": [ToolMessage("제출이 접수되지 않음.", name="finalize", tool_call_id=runtime.tool_call_id)]})
        emit("validator", node=node, ok=False, issues=issues)
        emit("budget", agent=AGENT, key="retries", used=returned + 1, limit=allowed)
        text = prompts.M1_RETURNED.format(issues="\n".join(prompts.M1_ISSUE.format(issue=issue) for issue in issues), left=allowed - returned)
        return Command(update={"retries": returned + 1, "messages": [ToolMessage(text, name="finalize", tool_call_id=runtime.tool_call_id)]})

    if rules.limits:
        def finalize(analyses: list[Any], decisions: list[Any], runtime: ToolRuntime[CaseContext, MissionState], limits: list[Any] | None = None) -> Command:
            return submit(runtime, {"analyses": [a.model_dump() for a in analyses], "decisions": [d.model_dump() for d in decisions], "limits": [limit.model_dump() for limit in limits or []]})
    else:
        def finalize(analyses: list[Any], decisions: list[Any], runtime: ToolRuntime[CaseContext, MissionState]) -> Command:  # type: ignore[misc]
            return submit(runtime, {"analyses": [a.model_dump() for a in analyses], "decisions": [d.model_dump() for d in decisions]})

    # the parameters' types are the rules' own models: set as objects, since a model built for one rules id has no
    # name in this module for the decorator to resolve
    ask_user.__annotations__ = {"questions": Annotated[list[schemas.QuestionIn], Field(description=fields["AskIn"]["questions"])], "runtime": ToolRuntime[CaseContext, MissionState], "return": Command}
    typed = {"analyses": Annotated[list[schemas.AnalysisIn], Field(description=fields["FinalizeIn"]["analyses"])], "decisions": Annotated[list[schemas.DecisionIn], Field(description=fields["FinalizeIn"]["decisions"])], "runtime": ToolRuntime[CaseContext, MissionState]}
    if rules.limits:
        typed["limits"] = Annotated[list[schemas.LimitIn] | None, Field(description=fields["FinalizeIn"]["limits"])]
    finalize.__annotations__ = {**typed, "return": Command}
    ask_user = tool("ask_user", description=prompts.M1_TOOLS["ask_user"])(ask_user)
    finalize = tool("finalize", description=prompts.M1_TOOLS["finalize"])(finalize)

    if not rules.searching:  # design 43: the run without retrieval has neither tool
        return [inspect_visual, ask_user, finalize]
    return [search_law, get_document, inspect_visual, ask_user, finalize]


def questions_text(state: dict[str, Any]) -> str:
    """Every question of the run for the grader's packet (design 44 D): what was asked of whom, with the options and
    the purpose, and the answer as the analyst read it, or why the question was not delivered."""
    lines = []
    for question in state.get("questions") or []:
        key, target = key_and_target(question)
        options = " / ".join(o["label"] + (f"({o['detail']})" if o.get("detail") else "") for o in question.get("options") or [])
        head = f'- {question["id"]} · {key}{_about(target)}: "{question.get("prompt")}" (선택지: {options}; 목적: {question.get("basis") or ""})'
        if question.get("status") == "removed":
            lines.append(f"{head} → 전달되지 않음: {question.get('removedReason') or question.get('removed_reason') or ''}")
        else:
            lines.append(f"{head} → {said(question) or prompts.M1_ANSWER_LATER}")
    return "\n".join(lines)


def grade_submission(deps: AnalystDeps, state: dict[str, Any], submission: dict[str, Any], round_: int) -> controls.Grade:
    """One grading of a submission (design 44 D) on llm.grader at effort low. A call that fails is recorded and the
    submission goes on as if graded clean: the grader never makes a run fail. With grader m2a-evidence-v1 (design 45
    D′) the first grading is the evidence supervisor's and the second only checks the first gaps."""
    from privframe.core.infra.runtime import call_json

    messages = state["messages"]
    brief_text = next((str(m.content) for m in messages if isinstance(m, HumanMessage)), "")
    evidence_supervisor = harness_options(deps)["grader"] == controls.EVIDENCE_RUBRIC_ID
    built = controls.packet(brief_text, questions_text(state), messages, state.get("evidence") or {}, submission, text_of=lambda item: paragraph_text(deps, item), rubric_texts=prompts.M45_RUBRIC if evidence_supervisor else None)
    if evidence_supervisor:
        return evidence_grade(deps, built, round_, list(((state.get("grades") or [{}])[0]).get("gaps") or []) if round_ > 1 else [])
    try:
        answer = call_json(
            deps.services, "llm.grader", controls.GradeOut, [SystemMessage(prompts.M44_GRADER_SYSTEM), HumanMessage(built.text)],
            node=f"{controls.GRADER_AGENT}/grade", agent=controls.GRADER_AGENT, payload={"round": round_, "targets": [t["id"] for t in deps.targets]},
            max_tokens=GRADER_MAX_TOKENS, effort="low", timeout_s=TIMEOUT_S,
        )  # fmt: skip
    except ModelCallError as error:
        return controls.Grade(round_, [], [], [], built.stats, failed=str(error))
    return controls.read_grade(answer, round_, built.stats)


GRADER_MAX_TOKENS = 8_000


def evidence_grade(deps: AnalystDeps, built: controls.Packet, round_: int, first: list[dict[str, Any]]) -> controls.Grade:
    """The evidence supervisor (design 45 D′): the first grading on rubric m2a-evidence-v1; the re-grade asks only
    about the first gaps. A failed call is recorded and the submission goes on, as with the design 44 grader."""
    from privframe.core.infra.runtime import call_json

    payload = {"round": round_, "targets": [t["id"] for t in deps.targets], "gaps": len(first)}
    try:
        if round_ == 1:
            answer = call_json(
                deps.services, "llm.grader", controls.EvidenceGradeOut, [SystemMessage(prompts.M45_GRADER_SYSTEM), HumanMessage(built.text)],
                node=f"{controls.GRADER_AGENT}/grade", agent=controls.GRADER_AGENT, payload=payload, max_tokens=GRADER_MAX_TOKENS, effort="low", timeout_s=TIMEOUT_S,
            )  # fmt: skip
            return controls.read_evidence_grade(answer, round_, built.stats)
        if not first:
            return controls.Grade(round_, [], [], [], built.stats, rubric=controls.EVIDENCE_RUBRIC_ID)
        answer = call_json(
            deps.services, "llm.grader", controls.RegradeOut, [SystemMessage(prompts.M45_REGRADE_SYSTEM), HumanMessage(controls.regrade_text(built.text, first))],
            node=f"{controls.GRADER_AGENT}/regrade", agent=controls.GRADER_AGENT, payload=payload, max_tokens=GRADER_MAX_TOKENS, effort="low", timeout_s=TIMEOUT_S,
        )  # fmt: skip
        return controls.read_regrade(answer, round_, built.stats, first)
    except ModelCallError as error:
        return controls.Grade(round_, [], [], [], built.stats, failed=str(error), rubric=controls.EVIDENCE_RUBRIC_ID)


def harness_options(deps: AnalystDeps) -> dict[str, Any]:
    """The analyst harness's settings (design 44, catalog slot analyst.harness): the model's effort, the completion
    checks and the grader. A profile written before the slot resolves to its default, which is the harness as it
    was: effort medium, both off."""
    return {"effort": "medium", "controls": "off", "grader": "off", **(deps.services.part("analyst.harness").candidate.options or {})}


def build_analyst(deps: AnalystDeps) -> Any:
    model = deps.services.chat("llm.analyst", max_tokens=MAX_OUTPUT_TOKENS, effort=str(harness_options(deps)["effort"]), timeout_s=TIMEOUT_S)
    control = MissionControl(deps)
    return create_agent(model, tools=build_tools(deps), system_prompt=control.prompt, middleware=[control], context_schema=CaseContext, name=AGENT)


# ---------- the submission in the shape the rest of the case reads ----------

RECALLED_PREFIX = "recalled:"  # the id of an authority the analyst wrote from memory (design 43): its citation, as written


RECALLED_KINDS = (  # read in order: the first pattern found in the citation names its kind (design 43)
    ("detc", re.compile(r"헌법재판소|헌재|\d+헌[가-힣]")),
    ("prec", re.compile(r"법원|(?<![제\d])\d{2,4}(?![조항호])[가-힣]{1,3}\d{2,}")),  # a case number, not an article (제17조제1항)
    ("mediation", re.compile(r"분쟁\s?조정")),
    ("guideline", re.compile(r"가이드라인|안내서|해설서|가이드|지침서|사례집")),
    ("admrul", re.compile(r"고시|훈령|예규|지침")),
    ("ppc", re.compile(r"개인정보\s?보호\s?위원회|개인정보위|의결|결정")),
    ("expc", re.compile(r"해석")),
)
RECALLED_GRADE = {"law": 1, "admrul": 1, "guideline": 3, "mediation": 3}  # the corpus's grades by kind; the rest 2


def recalled(text: str) -> dict[str, Any]:
    """An authority the analyst named without retrieval (design 43), in the shape of an evidence item: its id is the
    citation as written, its kind is read from the words (RECALLED_KINDS, otherwise a law) and its grade is the
    corpus's grade for that kind. Nothing says the citation exists or says what the analyst wrote; the scorer
    matches it against the corpus afterwards."""
    words = " ".join(str(text).split())
    kind = next((name for name, pattern in RECALLED_KINDS if pattern.search(words)), "law")
    return {"id": f"{RECALLED_PREFIX}{words}", "label": words, "kind": kind, "authority": RECALLED_GRADE.get(kind, 2)}


def to_contract(submission: dict[str, Any], evidence: dict[str, dict[str, Any]], understanding: VideoUnderstanding, timeline: Any, questions: list[dict[str, Any]], *, limits_used: bool = True, searched: bool = True) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Analyses, requirements, keeps and unresolved items, as the planner, the audit, the report and the scorer read
    them (design 35 §5.6). Every mask is one requirement and carries whether it is required or recommended; a
    kept target is a keep; a limit is an unresolved item that also says its kind and what it is linked to.
    `applicability` is filled for the readers that expect it: uncertain when an unresolved uncertainty is linked
    to the analysis, settled otherwise. A mask whose scope cannot be tracked gets no range here, and the planner
    records its requirement as not met instead of the submission being sent back for it (appendix B.8 나).
    Under m2b (`limits_used` False) nothing is classified as uncertain: `applicability` is left empty, not set to
    settled, and there are no unresolved items (design 37 §2.4)."""
    key_of = {q["id"]: q["factKey"] for q in questions}
    limits = submission.get("limits") or []
    uncertain = {a for limit in limits if limit["kind"] == "uncertainty" for a in limit.get("about_analyses") or []}

    def cite(authority: dict[str, Any]) -> dict[str, Any] | None:
        item = evidence.get(authority["evidence_id"]) if searched else recalled(authority["evidence_id"])
        if item is None:
            return None
        comparison = authority.get("comparison")
        if comparison:
            comparison = {"issue": comparison.get("issue_ko", ""), "holding": comparison.get("holding_ko", ""), "facts": comparison.get("material_facts_ko", ""), "same": comparison.get("same_ko", ""), "different": comparison.get("different_ko", ""), "quote": comparison.get("quote", "")}
        return knowledge.citation_of(item).model_copy(update={"use": authority["use"], "note": authority.get("application_ko") or None, "comparison": comparison or None}).wire()

    analyses = []
    for item in submission["analyses"]:
        asked = [q for q in item.get("question_ids") or [] if q in key_of]
        wire = Analysis(
            id=item["id"], question=item["issue_ko"], applicability=("uncertain" if item["id"] in uncertain else "settled") if limits_used else None, reasoning=item["grounds_ko"], conclusion=item["conclusion_ko"],
            depends_on=[key_of[q] for q in asked], targets=item.get("affected_targets") or [], depends_on_questions=asked,
        ).wire()  # fmt: skip
        analyses.append({**wire, "citations": [c for c in (cite(a) for a in item.get("authorities") or []) if c]})
    by_id = {a["id"]: a for a in submission["analyses"]}
    requirements: list[dict[str, Any]] = []
    keeps: list[dict[str, Any]] = []
    for decision in submission["decisions"]:
        sources = [a for a in decision.get("analysis_ids") or [] if a in by_id]
        if decision["treatment"] == "keep":
            cues = [str(c) for c in decision.get("cues") or []] or None  # kept for the review guide (design 42), as a mask keeps them on its requirement
            keeps.extend(Keep(target=target, analyses=sources, reason=decision.get("reason_ko") or "", cues=cues).wire() for target in dict.fromkeys(decision["targets"]))
            continue
        cited = list(dict.fromkeys(a["evidence_id"] for source in sources for a in by_id[source].get("authorities") or [] if a["use"] == "supports"))
        known = evidence if searched else {text: recalled(text) for text in cited}
        citations = [c.model_copy(update={"use": "supports"}).wire() for c in knowledge.citations_for(cited, known)]
        for mask in decision.get("masks") or []:
            visible = merge_ranges([r for target in decision["targets"] for r in seen(understanding, target, mask["scope"])])
            stated = [(float(a), float(b)) for a, b in mask.get("time_ranges") or []]
            ranges = clip_ranges(timeline.snap(stated, visible), visible) if stated else visible
            if stated and not ranges:
                ranges = stated  # nothing of this scope is tracked in the stated range: kept as stated, so the planner records a mask that could not be applied instead of applying it to another stretch
            wire = Requirement(
                id=f"REQ-{len(requirements) + 1}", statement=decision.get("reason_ko") or "", targets=list(dict.fromkeys(decision["targets"])), ranges=ranges, derived_from=sources, scope=mask["scope"],
                cues=[str(c) for c in decision.get("cues") or []], necessity=mask["necessity"],
            ).wire()  # fmt: skip
            requirements.append({**wire, "citations": citations})
    unresolved = [
        {"item": limit["statement_ko"], "assumption": limit["why_ko"], "kind": limit["kind"], "aboutAnalyses": limit.get("about_analyses") or [], "aboutTargets": limit.get("about_targets") or [], "questionIds": limit.get("question_ids") or []}
        for limit in limits
    ]
    return analyses, requirements, keeps, unresolved


__all__ = ["FAMILY", "RULES", "RULESETS", "AnalysisFailed", "AskIn", "FinalizeIn", "MissionControl", "Unsupported", "answer_line", "brief", "build_analyst", "build_tools", "check_supported", "gate", "is_mission", "key_and_target", "renamed_values", "rules_of", "said", "to_contract", "validate"]
