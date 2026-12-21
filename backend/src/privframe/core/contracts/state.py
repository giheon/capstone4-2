"""Persisted graph channels. Keep node/state identities stable across module moves."""
from __future__ import annotations

from typing import Annotated, Any, TypedDict


def _merge_dict(left: dict | None, right: dict | None) -> dict:
    return {**(left or {}), **(right or {})}

class CaseState(TypedDict, total=False):
    upload: dict[str, Any]  # path, filename: the video is all the user gives
    video: dict[str, Any]  # VideoMeta, then VideoAsset once the proxy exists
    perception: Annotated[dict[str, Any], _merge_dict]  # per-step summaries of the perceive subgraph
    understanding: dict[str, Any]  # path and counts of the VideoUnderstanding artifact
    segments: list[dict[str, Any]]
    targets: list[dict[str, Any]]
    identity: dict[str, Any] | None
    intake: dict[str, Any] | None  # the people check before the analysis: its questions and whom it did not ask
    facts: list[dict[str, Any]]
    questions: list[dict[str, Any]]
    last_submission: dict[str, Any]  # accepted M1 submission for a later re-evaluation, including after a fork
    evidence: dict[str, dict[str, Any]]
    analyses: list[dict[str, Any]]
    requirements: list[dict[str, Any]]
    keeps: list[dict[str, Any]] | None  # rules r3: the targets the analyst leaves as they are, and why; None under other rules
    unresolved: list[dict[str, Any]]
    reeval: dict[str, Any] | None  # set when the user changed a fact during review
    plan: dict[str, Any]
    findings: list[dict[str, Any]]
    finding_fixes: dict[str, Any]
    audit_rounds: int
    edits: list[str]
    output: dict[str, Any]
    verification: list[dict[str, Any]]
    repairs: dict[str, list[list[Any]]]  # frame → extra regions the output check asked for
    repair_rounds: int
    report: dict[str, Any]

STEP_VERSION = 3  # raise when a step's output format or meaning changes, so stored results are not reused

STATE_VERSION = 5  # raise when what a checkpoint holds changes, so a run is not continued from an older run's state (4: the people check, 5: keeps)
