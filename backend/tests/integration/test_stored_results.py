"""What a scripted run stores under every rule that was measured, pinned in tests/snapshots/stored-results.json.

The fixture stand-ins answer the same way every time, so a run of the real graph on them (agent loop, question
gate, validation, conversion to the contract, planner) stores the same analyses, requirements, keeps, plan,
questions and facts, and exchanges the same messages and tool results. A change of shared code (core/workflow/graph.py,
core/contracts, the planner, the report) that leaves this test green leaves what the measured rules store as it
was. tests/integration/test_model_inputs.py pins what the model is sent; this pins what comes out the other end.

The snapshot was written before rules m1 (design 35) touched any code. A rule that is measured later is added with
PRIVFRAME_UPDATE_SNAPSHOTS=1 uv run --no-sync pytest tests/integration/test_stored_results.py; an existing entry is not
rewritten on purpose."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest
from tests.conftest import manager_for

SNAPSHOT = Path(__file__).parents[1] / "snapshots" / "stored-results.json"
UPDATE = os.environ.get("PRIVFRAME_UPDATE_SNAPSHOTS") == "1"

SINGLE = {"analyst.structure": "single"}
RUNS: dict[str, dict[str, str]] = {
    **{f"single-{rules}": {**SINGLE, "analyst.rules": rules} for rules in ("r1", "r2", "r3", "r4", "r5", "r5n", "r5p", "r6", "r7")},
    "single-r2-intake": {**SINGLE, "analyst.rules": "r2", "analyst.intake": "people-v1"},
    "single-r5p-intake": {**SINGLE, "analyst.rules": "r5p", "analyst.intake": "people-v1"},  # its note about the cards differs
    "delegated": {"analyst.structure": "delegated"},
    "baseline": {"analyst.structure": "baseline", "rag.results": "excerpt-v0", "vlm.prompts": "v0"},
}
STATE = ("targets", "intake", "questions", "facts", "evidence", "analyses", "requirements", "keeps", "unresolved", "plan")
ANSWERS = {"identity": "visitor", "consent": "not_given"}  # the people check's two cards; every other question: its first option


def digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def stored(manager, clip, overrides: dict[str, str]) -> dict[str, str]:
    """One scripted case up to the review, and a digest of each thing it stored."""
    case = manager.create(clip, "clip.mp4", overrides=overrides)
    status = manager.wait(case, 120)
    for _ in range(4):
        if status != "AWAITING_ANSWERS":
            break
        pending = [q for q in case.detail["questions"] if q["status"] == "pending"]
        manager.resume(case, "questions", {q["id"]: ANSWERS.get(q["factKey"].rpartition(".")[2], q["options"][0]["value"]) for q in pending}, "고정 답")
        status = manager.wait(case, 120)
    assert status == "AWAITING_REVIEW", (status, case.detail.get("error"))
    state = manager.state(case)
    out = {key: digest(state.get(key)) for key in STATE}
    told = [(e["kind"], e.get("role") or e.get("tool"), e.get("text") if e["kind"] != "tool.call" else e.get("args")) for e in case.events if e["kind"] in ("message", "tool.call", "tool.result")]
    out["transcript"] = digest(told)
    out["validator"] = digest([(e.get("node"), e.get("ok"), e.get("issues")) for e in case.events if e["kind"] == "validator"])
    return out


@pytest.mark.parametrize("name", sorted(RUNS))
def test_a_scripted_run_stores_what_it_stored_before_rules_m1(name, workspace):
    settings, clip = workspace
    manager = manager_for(settings)
    try:
        now = stored(manager, clip, {"vlm.prompts": "cues-v1", "analyst.rules": "r2", "review.guide": "rule", **RUNS[name]})  # r2 unless the run names its rules; the rule guide the runs were measured with (the default is v10 since design 42)
    finally:
        manager.close()
    saved = json.loads(SNAPSHOT.read_text(encoding="utf-8")) if SNAPSHOT.exists() else {}
    if UPDATE and name not in saved:  # a new entry only: what is pinned stays pinned
        saved[name] = now
        SNAPSHOT.parent.mkdir(exist_ok=True)
        SNAPSHOT.write_text(json.dumps(dict(sorted(saved.items())), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return
    assert name in saved, f"{name}: 스냅숏에 없습니다 (새로 잰 규칙은 PRIVFRAME_UPDATE_SNAPSHOTS=1로 더합니다)"
    moved = sorted(key for key in set(now) | set(saved[name]) if now.get(key) != saved[name].get(key))
    assert not moved, f"{name}: 저장 결과가 달라졌습니다: {moved}. 측정한 규칙의 경로는 그대로 두고 새 규칙은 제 경로로 가게 하세요."


def test_the_snapshot_holds_exactly_the_runs_named_here():
    assert sorted(json.loads(SNAPSHOT.read_text(encoding="utf-8"))) == sorted(RUNS)
