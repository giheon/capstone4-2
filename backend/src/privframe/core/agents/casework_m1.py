"""Legal Analyst under rules m1 (analyst.rules = m1; design 35): the user's mission-style prompt.

The prompt gives the mission, the principles and the completion criteria and leaves the strategy to the agent, so
the code around it says and enforces less than under r1–r7:

- what the agent is sent is facts only: tool results, the calls that did not run and why, what a format check
  found, and that a reply without a tool call is not a submission. No sentence names a judgment or a next tool;
- a question is checked for its format and the run's limits, never for whether its answer would change a mask;
- a submission is checked for its format and its links (ids that exist, a supporting authority or a linked
  uncertainty, a comparison and a real quote for a decided case, one decision for every target). Whether a
  judgment is right is not checked, and an uncertain judgment is not turned into a mask;
- a run whose analysis does not finish fails. Nothing is masked in its place.

The texts are in core/prompts.py §2.1.2 (copies of design 35 appendix A and B, which are the confirmed texts).
The rules r1–r7 keep their own module (casework.py) and none of this code is on their path.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from ..prompts import M1_FIELDS
from ..retrieval import OFF as RETRIEVAL_OFF

RULES = "m1"
# The limits of a run that are new with these rules. They are constants, not parameters of a profile: a new
# parameter would change the configuration hash and the model-input snapshot of every measured condition.
QUESTIONS_PER_CALL = 6
TARGETS_PER_QUESTION = 8
RESUBMISSIONS = 2  # how many times a submission may come back from the format check; after that the run fails
OTHER_TEXT_LIMIT = 200  # characters of an answer the user types instead of choosing an option
RESERVED_VALUES = ("unknown", "later", "other")  # the answers every question offers besides its options
MAX_OUTPUT_TOKENS = 32_000  # r1–r7 run with 16,000 (thinking included); the largest recorded output was 12,600
TIMEOUT_S = 300.0
QUOTE_MIN = 8  # characters of a comparison's quote (casework.quoted)


class Unsupported(ValueError):
    """Rules m1 chosen together with a part they are not written for."""


def check_supported(services: Any) -> None:
    """Rules m1 run the single agent with retrieval and without the verification agent. Any other combination
    stops here instead of running as something else (an unknown rules id used to run as r1 without a word)."""
    chosen = {slot: services.part(slot).candidate.id for slot in ("analyst.structure", "analyst.verifier", "rag.retrieval")}
    problems = []
    if chosen["analyst.structure"] != "single":
        problems.append(f"analyst.structure = {chosen['analyst.structure']} (single만 지원)")
    if chosen["analyst.verifier"] != "off":
        problems.append(f"analyst.verifier = {chosen['analyst.verifier']} (off만 지원)")
    if chosen["rag.retrieval"] == RETRIEVAL_OFF:
        problems.append("rag.retrieval = none (검색 없는 실행의 글은 아직 정하지 않았다: 설계 35의 2절)")
    if problems:
        raise Unsupported("analyst.rules = m1과 함께 쓸 수 없는 부품: " + "; ".join(problems))


# ---------- tool input schemas (what each field means: core/prompts.py M1_FIELDS, design 35 appendix B.1 · B.3) ----------
# The schemas say the shape and the allowed values. What the format check returns in the confirmed sentences
# (an empty list, too few options, an id that does not exist) is left to that check, so the agent reads those
# sentences and not a parser's.


def _said(model: str, field: str, **kwargs: Any) -> Any:
    return Field(description=M1_FIELDS[model][field], **kwargs)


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


class LimitIn(BaseModel):
    kind: Literal["uncertainty", "assumption", "other"] = _said("LimitIn", "kind")
    statement_ko: str = _said("LimitIn", "statement_ko")
    why_ko: str = _said("LimitIn", "why_ko")
    about_analyses: list[str] = _said("LimitIn", "about_analyses", default_factory=list)
    about_targets: list[str] = _said("LimitIn", "about_targets", default_factory=list)
    question_ids: list[str] = _said("LimitIn", "question_ids", default_factory=list)


class FinalizeIn(BaseModel):
    analyses: list[AnalysisIn] = _said("FinalizeIn", "analyses")
    decisions: list[DecisionIn] = _said("FinalizeIn", "decisions")
    limits: list[LimitIn] = _said("FinalizeIn", "limits", default_factory=list)


__all__ = ["RULES", "AskIn", "FinalizeIn", "Unsupported", "check_supported"]
