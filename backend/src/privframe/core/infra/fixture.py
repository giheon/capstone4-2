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
        if schema.__name__ == "GuideCardOut":  # the review guide (design 42): sentences that pass the checks, from the card's own material
            decisions = [d["id"] for d in payload.get("decisions") or []]
            why = [{"text": f"고정 응답: {a['conclusion'][:150]}", "refs": [a["id"]]} for a in payload.get("analyses") or [] if a.get("conclusion")]
            return schema.model_validate({
                "why": why or [{"text": "고정 응답: 이 처리 판단에 연결된 쟁점별 법적 분석이 없습니다.", "refs": decisions}],
                "exceptions": [], "residual": [], "alternatives": [],
                "if_changed": [{"text": "고정 응답: 처리안을 바꾸면 감사 단계에서 다시 확인합니다.", "refs": decisions}],
                "check": [{"text": f"고정 응답: {u['kind']} 항목을 확인하세요.", "refs": [u["id"]]} for u in payload.get("limits") or []],
            })  # fmt: skip
        if schema.__name__ == "GuideSummaryOut":
            analyses, decisions = [a["id"] for a in payload.get("analyses") or []], [d["id"] for d in payload.get("decisions") or []]
            return schema.model_validate({"summary": [{"text": f"고정 응답: 법적 쟁점 {len(analyses)}건을 다뤘습니다.", "refs": analyses or decisions}, {"text": f"고정 응답: 처리 판단 {len(decisions)}건이 있습니다.", "refs": decisions or analyses}]})
        if schema.__name__ == "GradeOut":  # the completion grader (design 44 D): two gaps on the first grading (one names a treatment), none on the re-grade
            first = payload.get("round") == 1
            target = (payload.get("targets") or ["person-1"])[0]
            gaps = [{"what_ko": "고정 응답: 대상별로 확인하지 않은 사실이 있음.", "analyses": ["A-1"], "targets": [target], "evidence": [], "questions": []}, {"what_ko": f"고정 응답: {target}는 모자이크해야 함.", "analyses": [], "targets": [target], "evidence": [], "questions": []}] if first else []
            return schema.model_validate({"criteria": [{"criterion_id": c, "met": not (first and c == "C2"), "basis_ko": "고정 응답", "gaps": gaps if c == "C2" else []} for c in ("C1", "C2", "C3", "C4", "C5", "C6", "C7")]})
        if schema.__name__ == "EvidenceGradeOut":  # the evidence supervisor (design 45 D′): C4 미충족 with one gap sent, one gap about questions held, C5 확인 불가
            gaps = [{"what_ko": "고정 응답: A-1이 인용한 근거 원문의 예외 단서가 검토되지 않음.", "analyses": ["A-1"], "evidence": [], "quote_ko": "고정 인용"}, {"what_ko": "고정 응답: 사용자 질문 횟수가 남아 있었음.", "analyses": ["A-1"], "evidence": [], "quote_ko": ""}]
            return schema.model_validate({"criteria": [{"criterion_id": "C4", "state": "미충족", "basis_ko": "고정 응답", "unverifiable_ko": "", "gaps": gaps}, {"criterion_id": "C5", "state": "확인 불가", "basis_ko": "고정 응답", "unverifiable_ko": "고정 응답: 적용 설명을 판단할 수 없음", "gaps": []}]})
        if schema.__name__ == "RegradeOut":  # its re-grade: every first gap resolved
            return schema.model_validate({"items": [{"gap_no": i, "state": "해소", "basis_ko": "고정 응답"} for i in range(1, int(payload.get("gaps") or 0) + 1)]})
        if schema.__name__ == "Picks":  # the people check: everyone it is shown is a main person
            return schema.model_validate({"people": [{"id": person, "role": "main", "reason": "고정 응답"} for person in payload.get("people", [])]})
        raise ValueError(f"fixture has no structured answer for {schema.__name__}")


FIXTURE_SLOTS = ("perception.face_detector", "perception.object_detector", "perception.face_embedding", "perception.ocr", "vlm.scene", "vlm.person", "vlm.inspect", "rag.embedding", "llm.analyst", "llm.planner", "llm.review_guide", "llm.report", "llm.grader")  # llm.grader: design 44 D
OFF_SLOTS = ("perception.plate_detector", "perception.segmenter", "rag.reranker")


def as_fixture(profile: Any) -> Any:
    """A copy of a resolved profile whose models and detectors are the scripted stand-ins. Used when the
    catalog's `fixture` profile is not wanted, e.g. to run any profile's budgets and options offline."""
    from dataclasses import replace

    from privframe.core.infra.pipeline import Candidate, Part, parts_hash

    parts = dict(profile.parts)
    for slot in FIXTURE_SLOTS:
        # the stand-in remembers which candidate it replaces (ref), so two profiles that differ in this part
        # still count as different inputs to the steps that use it
        parts[slot] = Part(slot=parts[slot].slot, candidate=Candidate(id="fixture", label="고정 응답", adapter="fixture", short="fixture", ref=parts[slot].candidate.id), kind="builtin")
    for slot in OFF_SLOTS:
        parts[slot] = Part(slot=parts[slot].slot, candidate=Candidate(id="none", label="사용 안 함", adapter="none", short="없음"), kind="option")
    digest = parts_hash(parts, profile.params)
    return replace(profile, name=f"{profile.name} (fixture)", parts=parts, config_hash=digest)
