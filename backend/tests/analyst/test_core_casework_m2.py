"""Rules m2a and m2b (design 37): what differs from m1 on the same code path, and that nothing else does.

m2a: the per-target sentence, four question fields, and a clashing option value renamed instead of refused.
m2b: m2a, and a submission without limits; an analysis without support is accepted, applicability is left empty."""
from __future__ import annotations

import privframe.core.video.geometry as geometry
import json
from types import SimpleNamespace

from tests.conftest import manager_for
from tests.analyst.test_core_casework_m1 import CARD, LAW, asked, services
from tests.workflow.test_core_planner import seen, targets  # noqa: F401 - person-1 (face and body), person-2 (never tracked), a name tag, a plate

from privframe.core.analyst import prompts as P
from privframe.core.analyst.agents import analyst, casework_m1


def run_deps(seen, targets, rules: str, *, questions: bool = True) -> analyst.AnalystDeps:  # noqa: F811
    given = services(analyst_rules=rules, analyst_structure="single")
    given.index = lambda: SimpleNamespace(chunk_at=lambda doc, unit, at: SimpleNamespace(lead="", text="…"))
    return analyst.AnalystDeps(services=given, understanding=seen, asset=SimpleNamespace(meta=SimpleNamespace(duration_s=10.0)), vision=None, targets=targets, times=[0.0, 10.0], allow_questions=questions, search=True)


def test_the_three_rules_differ_only_where_design_37_says():
    m1, m2a, m2b = (casework_m1.RULESETS[r] for r in ("m1", "m2a", "m2b"))
    assert (m1.prompt, m1.fields, m1.rename, m1.limits) == (P.M1_SYSTEM_PROMPT, P.M1_FIELDS, False, True)
    assert (m2a.prompt, m2a.fields, m2a.rename, m2a.limits) == (P.M2_SYSTEM_PROMPT, P.M2A_FIELDS, True, True)
    assert (m2b.prompt, m2b.fields, m2b.rename, m2b.limits) == (P.M2_SYSTEM_PROMPT, P.M2B_FIELDS, True, False)
    assert casework_m1.FAMILY == ("m1", "m2a", "m2b", "m2a-p1", "m2a-p2", "m2a-p3", "m2a-p4", "m2a-p5", "m2a-p6a", "m2a-p6b", "m2a-p6c") and all(casework_m1.is_mission(r) for r in casework_m1.FAMILY) and not casework_m1.is_mission("r2")  # m2a-p1..p5: design 38, m2a-p6*: design 39


def test_a_clashing_value_becomes_the_first_free_numbered_one():
    assert casework_m1.renamed_values(["yes", "other"]) == ["yes", "other_2"]
    assert casework_m1.renamed_values(["a", "a", "a"]) == ["a", "a_2", "a_3"]
    assert casework_m1.renamed_values(["other", "other_2", "unknown", "later"]) == ["other_3", "other_2", "unknown_2", "later_2"]
    assert casework_m1.renamed_values(["x", "y"]) == ["x", "y"]


def test_under_m2_a_question_with_a_clashing_value_is_delivered_with_the_value_renamed_and_m1_still_refuses_it(seen, targets):  # noqa: F811
    for rules in ("m2a", "m2b"):
        keep, removed, notes = casework_m1.gate([asked(options=("self", "other"), targets=("person-1",)), asked("k", options=("a", "a"))], {"questions": []}, run_deps(seen, targets, rules))
        assert notes == [] and removed == []
        assert [[o.value for o in q.options] for q in keep] == [["self", "other_2"], ["a", "a_2"]]
        assert [[o.label for o in q.options] for q in keep] == [["SELF", "OTHER"], ["A", "A"]]  # what the user reads is unchanged
    _, _, notes = casework_m1.gate([asked(options=("self", "other"))], {"questions": []}, run_deps(seen, targets, "m1"))
    assert [why for _, _, why in notes] == ["선택지 value가 중복되거나 사용할 수 없는 값임(other)."]


def test_each_rules_id_gives_the_agent_its_own_prompt_and_field_descriptions_and_m2b_no_limits(seen, targets):  # noqa: F811
    for rules in ("m1", "m2a", "m2b"):
        deps_ = run_deps(seen, targets, rules)
        tools = {t.name: t for t in casework_m1.build_tools(deps_)}
        schema = json.dumps({name: t.tool_call_schema.model_json_schema() for name, t in tools.items() if name in ("ask_user", "finalize")}, ensure_ascii=False)
        fields = casework_m1.RULESETS[rules].fields
        assert fields["QuestionIn"]["prompt_ko"] in schema and fields["AnalysisIn"]["grounds_ko"] in schema
        assert ("limits" in tools["finalize"].args) is (rules != "m2b")
        assert ("unknown, later, other는 사용할 수 없음" in schema) is (rules == "m1")
        assert casework_m1.MissionControl(deps_).prompt == casework_m1.RULESETS[rules].prompt


def bare() -> dict:
    """A submission whose second analysis has no supporting authority and nothing linked to it."""
    return {
        "analyses": [
            {"id": "A-1", "issue_ko": "쟁점", "conclusion_ko": "판단", "grounds_ko": "이유", "authorities": [{"evidence_id": LAW["id"], "use": "supports"}], "affected_targets": ["person-1", "person-2", "text-1"], "question_ids": ["Q1"]},
            {"id": "A-2", "issue_ko": "쟁점 2", "conclusion_ko": "판단 2", "grounds_ko": "이유 2. 소유 관계를 확인하지 못해 판단이 달라질 수 있음", "authorities": [], "affected_targets": ["plate-1"], "question_ids": []},
        ],
        "decisions": [
            {"targets": ["person-1", "person-2"], "treatment": "mask", "masks": [{"scope": "face", "necessity": "required"}], "reason_ko": "이유", "analysis_ids": ["A-1"]},
            {"targets": ["text-1"], "treatment": "keep", "masks": [], "reason_ko": "이유", "analysis_ids": ["A-1"]},
            {"targets": ["plate-1"], "treatment": "keep", "masks": [], "reason_ko": "이유", "analysis_ids": ["A-2"]},
        ],
    }  # fmt: skip


def test_an_analysis_without_support_is_accepted_under_m2b_and_still_returned_under_m2a(seen, targets):  # noqa: F811
    state = {"evidence": {LAW["id"]: LAW}, "questions": [CARD]}
    assert casework_m1.validate(bare(), state, run_deps(seen, targets, "m2b")) == []
    assert casework_m1.validate(bare(), state, run_deps(seen, targets, "m2a")) == ["A-2: supports 근거가 없음."]


def test_under_m2b_the_contract_leaves_applicability_empty_and_has_no_unresolved_items(seen, targets):  # noqa: F811
    timeline = geometry.Timeline.build([i / 30 for i in range(300)], 10.0, seen.sample_interval, [])
    analyses, requirements, keeps, unresolved = casework_m1.to_contract(bare(), {LAW["id"]: LAW}, seen, timeline, [CARD], limits_used=False)
    assert [("applicability" in a, a["conclusion"]) for a in analyses] == [(False, "판단"), (False, "판단 2")]
    assert unresolved == [] and [k["target"] for k in keeps] == ["text-1", "plate-1"] and [r["necessity"] for r in requirements] == ["required"]
    with_limits = casework_m1.to_contract({**bare(), "limits": []}, {LAW["id"]: LAW}, seen, timeline, [CARD])[0]
    assert [a["applicability"] for a in with_limits] == ["settled", "settled"]  # m1 · m2a as before


# ---------- the whole path on the scripted stand-ins ----------


def to_review(workspace, rules: str):
    settings, clip = workspace
    manager = manager_for(settings)
    case = manager.create(clip, "clip.mp4", overrides={"analyst.structure": "single", "analyst.rules": rules})
    assert manager.wait(case, 120) == "AWAITING_ANSWERS", case.detail.get("error")
    pending = [q["id"] for q in case.detail["questions"] if q["status"] == "pending"]
    manager.resume(case, "questions", {**{q: "unknown" for q in pending}, "Q1": "public"}, "답")
    assert manager.wait(case, 120) == "AWAITING_REVIEW", case.detail.get("error")
    return manager, case


def test_a_case_under_m2b_is_analysed_without_limits_planned_and_reported(workspace):
    manager, case = to_review(workspace, "m2b")
    assert [e["text"] for e in case.events if e["kind"] == "message" and e.get("role") == "system"] == [P.M2_SYSTEM_PROMPT]
    kept = json.loads((case.dir / "analyst" / "m1-submissions.json").read_text(encoding="utf-8"))
    assert len(kept) == 1 and set(kept[0]) == {"analyses", "decisions"}
    detail = case.detail
    assert ["applicability" in a for a in detail["analyses"]] == [False] and not detail.get("unresolved")
    assert {d["targetId"]: d["method"] for d in detail["plan"]["decisions"]} == {"person-1": "mosaic", "text-1": "mosaic"}
    manager.resume(case, "review", {"action": "approve", "decisions": []}, "수정 없음")
    assert manager.wait(case, 300) == "COMPLETED", case.detail.get("error")
    issue = case.detail["report"]["issues"][0]
    assert issue.get("answer") is None and issue["conclusion"].startswith("불특정 다수에게 공개한다면") and issue["limits"] == []
    assert "<strong>판단: 불특정 다수에게 공개한다면" in (case.dir / "report.html").read_text(encoding="utf-8")
    manager.close()


def test_a_renamed_value_is_written_to_the_event_log(workspace, monkeypatch):
    """The diagnostics count the renamed questions from the event log (design 37 §4, 3 바): the event must reach it."""
    from privframe.core.infra import fixture

    original = fixture.FixtureAnalyst._mission_questions

    def clashing(persons):
        questions = original(persons)
        questions[0]["options"].append({"value": "other", "label": "그 밖"})
        return questions

    monkeypatch.setattr(fixture.FixtureAnalyst, "_mission_questions", staticmethod(clashing))
    manager, case = to_review(workspace, "m2a")
    renamed = [e for e in case.events if e["kind"] == "renamed"]
    assert {(e["call"], e["factKey"], json.dumps(e["values"])) for e in renamed} == {(1, "purpose.publication_scope", json.dumps({"other": "other_2"}))}  # ask_user runs again on resume, so the event may come twice
    assert [o["value"] for o in case.detail["questions"][0]["options"]] == ["public", "private", "other_2"]
    manager.close()


def test_a_case_under_m2a_runs_as_m1_does_with_its_own_prompt(workspace):
    manager, case = to_review(workspace, "m2a")
    assert [e["text"] for e in case.events if e["kind"] == "message" and e.get("role") == "system"] == [P.M2_SYSTEM_PROMPT]
    kept = json.loads((case.dir / "analyst" / "m1-submissions.json").read_text(encoding="utf-8"))
    assert set(kept[0]) == {"analyses", "decisions", "limits"} and [a["applicability"] for a in case.detail["analyses"]] == ["settled"]
    manager.close()
