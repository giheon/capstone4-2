"""Shared plan data. Field names, defaults and wire serialization are compatibility contracts."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from privframe.core.contracts.common import Contract, Method, Necessity, Range, Scope, Shape
from privframe.core.contracts.evidence import Citation


class Decision(Contract):
    id: str
    target_id: str
    target_label: str
    scope: Scope
    method: Method
    shape: Shape | None = None
    ranges: list[Range]
    satisfies: list[str] = Field(default_factory=list)
    analysis_id: str | None = None
    rationale: str
    citations: list[Citation] = Field(default_factory=list)
    similar_cases: list[Citation] = Field(default_factory=list)
    risk_if_changed: str = ""
    risk: Literal["high", "medium", "low", "uncertain"] = "medium"
    source: Literal["planner", "user", "auditor"] = "planner"
    edited: bool = False
    necessity: Necessity | None = None  # rules m1: whether the requirements this redaction meets are required or recommended
    analysis_ids: list[str] | None = None  # rules m1: every analysis a keep rests on (the other rules' plans hold the first, `analysis_id`)


class Unsatisfied(Contract):
    requirement_id: str
    reason: str


class Plan(Contract):
    version: int = 1
    decisions: list[Decision] = Field(default_factory=list)
    unsatisfied: list[Unsatisfied] = Field(default_factory=list)
    # design 42: what the review guide wrote beside the decisions (judgment cards, case summary, what it was written
    # from), and the decisions as first recommended, kept so the report can set them beside the final ones. The review
    # and the audit overwrite the decisions; these two are written by the review guide only
    guide: dict[str, Any] | None = None
    recommended: dict[str, Any] | None = None


class Finding(Contract):
    id: str
    type: Literal["residual_identifier", "requirement_unmet", "over_redaction", "inconsistency"]
    severity: Literal["high", "medium", "low"]
    title: str
    detail: str
    target_id: str
    target_label: str
    ranges: list[Range] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    recommendation: str
    status: Literal["open", "applied", "rejected"] = "open"
    reject_reason: str | None = None
    # what applying the recommendation does to the plan (not part of the web contract)
    fix: dict[str, Any] | None = Field(default=None, exclude=True)


class ScriptRow(Contract):
    start: float
    end: float
    scene: str
    target: str
    treatment: str
    basis: str
