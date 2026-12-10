"""Shared analysis data. Field names, defaults and wire serialization are compatibility contracts."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from privframe.core.contracts.common import Applicability, Contract, Necessity, QuestionOption, Range, Scope
from privframe.core.contracts.evidence import Citation


class Fact(Contract):
    """Something the video alone cannot show, which the Legal Analyst asked the user and the user answered.
    What the video does show stays in the VideoUnderstanding and is never restated as a fact."""

    key: str
    label: str
    value: str
    value_label: str
    question_id: str


class Impact(Contract):
    option: str
    effect: str
    # the requirement this answer leads to, when the question says it: [{target, scope, ranges}] ([] = nothing to cover)
    elements: list[dict[str, Any]] | None = None


class Question(Contract):
    id: str
    fact_key: str
    round: int
    prompt: str
    note: str | None = None
    options: list[QuestionOption]
    basis: str
    citations: list[Citation] = Field(default_factory=list)
    impact: list[Impact] = Field(default_factory=list)
    status: Literal["pending", "answered", "deferred", "removed"] = "pending"
    answer: str | None = None
    removed_reason: str | None = None
    # rules m1 (design 35): the question also takes an answer the user types when no option fits (answer = "other"),
    # up to this many characters; `answer_text` is what was typed. None under the other rules
    other_limit: int | None = None
    answer_text: str | None = None
    targets: list[str] = Field(default_factory=list)
    frame_at: float | None = None
    # analyst.rules = r2: a first-batch question about the context every judgment rests on (what the video is for),
    # let through without differing requirements; it states no effect, so it is left out of the consistency count
    context_only: bool = False
    # asked by the people check before the analysis (part analyst.intake): "intake.identity" or "intake.consent".
    # A card on the screen; one row, one answer, one fact per person. None for the analyst's own questions
    group: str | None = None

    def fact(self) -> Fact | None:
        """The fact this question's answer establishes. "unknown" is an answer too: it records that the user does not know."""
        if self.status != "answered" or self.answer is None:
            return None
        chosen = next((o.label for o in self.options if o.value == self.answer), self.answer)
        if self.other_limit is not None and self.answer == "other" and self.answer_text:
            chosen = self.answer_text  # what the user typed is the fact (rules m1)
        return Fact(key=self.fact_key, label=self.note or self.fact_key, value=self.answer, value_label="모름" if self.answer == "unknown" else chosen, question_id=self.id)


def facts_of(questions: list[Question]) -> list[Fact]:
    """The facts a case knows: one for each answered question, and nothing else."""
    return [fact for question in questions if (fact := question.fact())]


class Analysis(Contract):
    id: str
    question: str
    applicability: Applicability | None = None  # rules m2b (design 37): left empty, nothing is classified as uncertain
    reasoning: str
    citations: list[Citation] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)
    targets: list[str] = Field(default_factory=list)
    depends_on_questions: list[str] = Field(default_factory=list)  # question ids, where the structure records them
    conclusion: str | None = None  # rules m1: the judgment on the issue in a sentence, with its conditions (design 35)


class Requirement(Contract):
    id: str
    statement: str
    targets: list[str]
    ranges: list[Range] = Field(default_factory=list)
    derived_from: list[str] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    # which part of each target must be unidentifiable; the planner turns this into decisions
    scope: Scope = "face"
    cues: list[str] = Field(default_factory=list)  # the appearance cues behind the range, when it is wider than the face
    necessity: Necessity | None = None  # rules m1 only; None under the other rules, whose requirements are all of one kind


class Keep(Contract):
    """A target the analyst leaves as it is, and the analyses that conclusion rests on (rules r3: the conclusion
    per target is written apart from the analyses, which answer legal questions; design 26)."""

    target: str
    analyses: list[str] = Field(default_factory=list)
    reason: str = ""
    cues: list[str] | None = None  # rules m1: the identifying cues the analyst weighed for this target (design 42); None under the other rules
