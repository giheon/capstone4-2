"""Scripted stand-ins for every model and detector, selected by the `fixture` candidates of a profile (FR-13).

With the fixture profile the whole case graph — agent loop, validator, question interrupt, planner, render,
verification, report — runs without API keys, network or model downloads, and gives the same result every
time. The stand-ins are deliberately simple: they exercise the real control flow, not legal reasoning.
"""
from __future__ import annotations

from typing import Any

from langchain_core.language_models import BaseChatModel
from pydantic import BaseModel

from privframe.core.analyst.fixture import EVIDENCE_ID as EVIDENCE_ID
from privframe.core.analyst.fixture import TARGET_ID as TARGET_ID
from privframe.core.analyst.fixture import FixtureAnalyst as FixtureAnalyst
from privframe.core.rag.retrieval import HashEmbedder
from privframe.core.video.fixture import ScriptedChecker as ScriptedChecker
from privframe.core.video.fixture import VideoFixture


class Fixture(VideoFixture):
    def __init__(self, *, ask: bool = True, bad_first_submission: bool = False, ambiguity: bool = False, ask_with_other_tools: bool = False, leak_rounds: int = 0):
        self.ask = ask
        self.bad_first_submission = bad_first_submission
        self.ask_with_other_tools = ask_with_other_tools
        super().__init__(ambiguity=ambiguity, leak_rounds=leak_rounds)

    # ---------- models ----------

    def embedder(self) -> HashEmbedder:
        return HashEmbedder()

    def chat(self, slot: str) -> BaseChatModel:
        if slot != "llm.analyst":
            raise ValueError(f"fixture has no chat model for {slot}")
        return FixtureAnalyst(ask=self.ask, bad_first_submission=self.bad_first_submission, ask_with_other_tools=self.ask_with_other_tools)

    def json(self, slot: str, schema: type[BaseModel], payload: dict[str, Any]) -> Any:
        if schema.__name__ == "VerifierOut":  # the verification agent finds every use fine
            return schema.model_validate({"checks": [{"analysis_id": a, "evidence_id": e, "verdict": "ok", "quote": "", "why_ko": "고정 응답"} for a, e in payload.get("checks") or []]})
        if schema.__name__ == "PlanOut":
            decisions = [
                {"target_id": target, "scope": r["scope"], "method": "mosaic", "satisfies": [r["id"]], "analysis_id": None, "rationale_ko": r["statement"], "risk": "medium"}
                for r in payload.get("requirements", [])
                for target in r["targets"]
            ]
            return schema.model_validate({"decisions": decisions, "unsatisfied": []})
        if schema.__name__ == "Picks":  # the people check: everyone it is shown is a main person
            return schema.model_validate({"people": [{"id": person, "role": "main", "reason": "고정 응답"} for person in payload.get("people", [])]})
        raise ValueError(f"fixture has no structured answer for {schema.__name__}")


FIXTURE_SLOTS = ("perception.face_detector", "perception.object_detector", "perception.face_embedding", "perception.ocr", "vlm.scene", "vlm.person", "vlm.inspect", "rag.embedding", "llm.analyst", "llm.planner", "llm.review_guide", "llm.report")
OFF_SLOTS = ("perception.plate_detector", "perception.segmenter", "rag.reranker")


def as_fixture(profile: Any) -> Any:
    """A copy of a resolved profile whose models and detectors are the scripted stand-ins. Used when the
    catalog's `fixture` profile is not wanted, e.g. to run any profile's budgets and options offline."""
    from dataclasses import replace

    from privframe.core.infra.pipeline import Candidate, Part, config_hash

    parts = dict(profile.parts)
    for slot in FIXTURE_SLOTS:
        # the stand-in remembers which candidate it replaces (ref), so two profiles that differ in this part
        # still count as different inputs to the steps that use it
        parts[slot] = Part(slot=parts[slot].slot, candidate=Candidate(id="fixture", label="고정 응답", adapter="fixture", short="fixture", ref=parts[slot].candidate.id), kind="builtin")
    for slot in OFF_SLOTS:
        parts[slot] = Part(slot=parts[slot].slot, candidate=Candidate(id="none", label="사용 안 함", adapter="none", short="없음"), kind="option")
    digest = config_hash({k: v.candidate.id for k, v in parts.items()}, profile.params)
    return replace(profile, name=f"{profile.name} (fixture)", parts=parts, config_hash=digest)
