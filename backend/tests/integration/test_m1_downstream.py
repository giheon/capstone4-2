"""Rules m1 (design 35, stage 3): what the steps after the analysis do with a submission that says required or
recommended and links its limits, and the evaluation tools that read such a run. Under the other rules every one of
these steps does what it did (tests/integration/test_stored_results.py)."""
from __future__ import annotations

from types import SimpleNamespace

from tests.conftest import manager_for
from tests.workflow.test_core_planner import requirement, seen, targets  # noqa: F401 - person-1 (face and body), person-2 (never tracked), a name tag, a plate

from privframe.harness import prompts as P
from privframe.core.workflow import report
from privframe.core.workflow.planner import finish_plan, rule_plan
from privframe.core.infra.fixture import Fixture, FixtureAnalyst
from privframe.harness import issuejudge
from privframe.service import responder

M1 = {"analyst.structure": "single", "analyst.rules": "m1", "review.guide": "rule"}  # the rule sentences, which the model guide falls back to (the default is v10 since design 42)


# ---------- the plan ----------


def test_a_required_and_a_recommended_mask_of_the_same_scope_stay_two_redactions(seen):  # noqa: F811
    """Merged, the review could not release the recommended stretch without releasing the required one."""
    needed = {**requirement("REQ-1", "person-1", "face", [(0.0, 3.0)]), "necessity": "required"}
    advised = {**requirement("REQ-2", "person-1", "face", [(5.0, 8.0)]), "necessity": "recommended"}
    decisions, unsatisfied = rule_plan([needed, advised], seen)
    assert [(d["targetId"], d["scope"], d["necessity"], d["satisfies"]) for d in decisions] == [("person-1", "face", "required", ["REQ-1"]), ("person-1", "face", "recommended", ["REQ-2"])] and unsatisfied == []
    plain = [requirement("REQ-1", "person-1", "face", [(0.0, 3.0)]), requirement("REQ-2", "person-1", "face", [(5.0, 8.0)])]
    merged, _ = rule_plan(plain, seen)
    assert [(d["satisfies"], "necessity" in d) for d in merged] == [(["REQ-1", "REQ-2"], False)]  # the other rules: one redaction, as before


def test_a_mask_of_a_scope_that_was_never_tracked_is_recorded_as_not_met(seen):  # noqa: F811
    body = {**requirement("REQ-1", "person-2", "body"), "necessity": "required"}  # person-2 has no track at all
    decisions, unsatisfied = rule_plan([body], seen)
    assert decisions == [] and unsatisfied == [{"requirementId": "REQ-1", "reason": "person-2의 처리할 영역을 추적하지 못했습니다."}]


def test_a_keep_of_rules_m1_holds_every_analysis_it_rests_on(seen, targets):  # noqa: F811
    """The other rules' plans hold the first analysis only, as they were stored."""
    keeps = [{"target": "text-1", "analyses": ["A-1", "A-2"], "reason": "유지 이유"}]
    kept = next(d for d in finish_plan([], [], [], [], targets, 1, keeps, mission=True).decisions if d.target_id == "text-1")
    assert (kept.method, kept.analysis_id, kept.analysis_ids) == ("keep", "A-1", ["A-1", "A-2"])
    before = next(d for d in finish_plan([], [], [], [], targets, 1, keeps).decisions if d.target_id == "text-1")
    assert before.analysis_ids is None and "analysisIds" not in before.wire() and "necessity" not in before.wire()


# ---------- the report ----------


def test_the_report_of_rules_m1_gives_the_judgment_its_limits_and_whether_a_mask_was_required():
    analyses = [{"id": "A-1", "question": "쟁점", "applicability": "uncertain", "reasoning": "이유", "conclusion": "판단", "dependsOnQuestions": ["Q1"], "citations": []}]
    unresolved = [{"item": "동의 여부", "assumption": "사용자가 모른다고 답함", "kind": "uncertainty", "aboutAnalyses": ["A-1"], "aboutTargets": [], "questionIds": ["Q1"]}, {"item": "가정", "assumption": "이유", "kind": "assumption", "aboutAnalyses": [], "aboutTargets": ["person-1"], "questionIds": []}]
    questions = [{"id": "Q1", "prompt": "동의했나요?", "status": "answered", "answer": "other", "answerText": "구두로만", "options": [{"value": "yes", "label": "예"}]}, {"id": "Q2", "prompt": "누구인가요?", "status": "answered", "answer": "unknown", "options": []}, {"id": "Q3", "prompt": "어디에 쓰나요?", "status": "deferred", "options": []}]
    plan = {"decisions": [{"id": "D-1", "targetLabel": "인물 1", "scope": "face", "method": "mosaic", "shape": "ellipse", "ranges": [(0.0, 2.0)], "satisfies": ["REQ-1"], "rationale": "", "necessity": "recommended"}], "unsatisfied": [{"requirementId": "REQ-2", "reason": "person-2의 처리할 영역을 추적하지 못했습니다."}]}
    requirements = [{"id": "REQ-1", "statement": "권고 이유", "derivedFrom": ["A-1"], "necessity": "recommended"}, {"id": "REQ-2", "statement": "필요 이유", "derivedFrom": ["A-1"], "necessity": "required"}]
    issue = report.build_issues(analyses, requirements, plan, questions, unresolved)[0]
    assert (issue["conclusion"], issue["limits"], issue["facts"]) == ("판단", [{"kind": "uncertainty", "item": "동의 여부", "why": "사용자가 모른다고 답함"}], ["동의했나요? → 기타: 구두로만"])
    assert [row.treatment for row in report.build_script(plan, requirements, [])] == ["얼굴 모자이크 · 타원 · 권고"]
    assert report.build_history(questions, None, [], [], mission=True) == ["Q1 동의했나요? → 기타: 구두로만", "Q2 누구인가요? → 모름", "Q3 어디에 쓰나요? → 미답"]
    notices = report.build_notices(unresolved, questions, plan, False, requirements=requirements, mission=True)
    assert notices[:4] == [
        "해소하지 못한 불확실성: 동의 여부 (이유: 사용자가 모른다고 답함)", "판단에 사용한 가정: 가정 (이유: 이유)",
        "적용하지 못한 처리(법적으로 필요) REQ-2: person-2의 처리할 영역을 추적하지 못했습니다. 출력 영상에는 이 처리가 없습니다.", "답하지 않은 질문(Q3)은 확인되지 않은 사실로 분석에 전달했습니다.",
    ]  # fmt: skip
    assert not any("보수적" in line for line in [*notices, *report.build_history(questions, None, [], [], mission=True)])  # nothing was assumed in the user's place
    # the other rules' report is worded as it was
    assert report.build_history(questions[1:], None, [], []) == ["Q2 누구인가요? → 모름 (보수적 가정 적용)", "Q3 어디에 쓰나요? → 미답 (보수적 가정 적용)"]
    assert report.build_history(questions[:1], None, [], []) == ["Q1 동의했나요? → 기타: 구두로만"]  # rules r2o: an answer the user typed is recorded as typed, not as "other"
    assert "conclusion" not in report.build_issues([{k: v for k, v in analyses[0].items() if k != "conclusion"}], requirements, plan, questions)[0]


# ---------- the whole case: review guide, audit, report ----------


def to_review(workspace, fixture=None, answers=None):
    settings, clip = workspace
    manager = manager_for(settings, fixture=fixture)
    case = manager.create(clip, "clip.mp4", overrides=M1)
    status = manager.wait(case, 120)
    if status == "AWAITING_IDENTITY":
        manager.resume(case, "identity", "different", "다른 사람")
        status = manager.wait(case, 120)
    if status == "AWAITING_ANSWERS":
        pending = [q["id"] for q in case.detail["questions"] if q["status"] == "pending"]
        manager.resume(case, "questions", {**{q: "unknown" for q in pending}, **(answers or {})}, "답")
        status = manager.wait(case, 120)
    assert status == "AWAITING_REVIEW", (status, case.detail.get("error"))
    return manager, case


def test_a_case_under_rules_m1_is_planned_guided_rendered_and_reported(workspace):
    manager, case = to_review(workspace, answers={"Q1": "public"})
    decisions = case.detail["plan"]["decisions"]
    assert [(d["targetId"], d["method"], d["necessity"]) for d in decisions] == [("person-1", "mosaic", "required"), ("text-1", "mosaic", "required")]
    assert all(d["riskIfChanged"].startswith("이 처리를 풀거나 구간을 줄이면 다음 요건을 충족하지 못합니다") for d in decisions)  # a required mask: said as before
    manager.resume(case, "review", {"action": "approve", "decisions": []}, "수정 없음")
    assert manager.wait(case, 300) == "COMPLETED", case.detail.get("error")
    built = case.detail["report"]
    assert [(i["answer"], i["conclusion"], i["limits"]) for i in built["issues"]] == [("settled", "불특정 다수에게 공개한다면 처리해야 함 (고정 응답)", [])]
    assert {row["treatment"] for row in built["script"]} == {"얼굴 모자이크 · 타원 · 법적으로 필요", "글자 모자이크 · 사각형 · 법적으로 필요"}
    assert "Q2 이 인물이 이번 이용에 동의했나요? → 모름" in built["history"] and not any("보수적" in line for line in [*built["history"], *built["notices"]])
    assert "<strong>판단: 불특정 다수에게 공개한다면 처리해야 함 (고정 응답)</strong>" in (case.dir / "report.html").read_text(encoding="utf-8")
    manager.close()


def test_the_guide_of_a_kept_target_claims_nothing_the_analysis_did_not_judge(workspace):
    manager, case = to_review(workspace, answers={"Q1": "private"})
    kept = case.detail["plan"]["decisions"]
    assert [(d["method"], d.get("necessity")) for d in kept] == [("keep", None), ("keep", None)]
    assert all(d["riskIfChanged"] == "분석은 이 대상을 유지로 판단했습니다. 모자이크를 추가하는 처리안은 분석에서 판단하지 않았습니다. 모자이크한 만큼 영상의 쓸모는 줄어듭니다." for d in kept)
    manager.close()


def with_masks(monkeypatch, masks):
    """The scripted judgement with the persons' masks replaced."""
    scripted = FixtureAnalyst._mission

    def changed(self, brief, results, ids, finalized):
        submission = scripted(self, brief, results, ids, finalized)
        for decision in submission["decisions"]:
            if decision["targets"][0].startswith("person-") and decision["treatment"] == "mask":
                decision["masks"] = masks
        return submission

    monkeypatch.setattr(FixtureAnalyst, "_mission", changed)


def test_a_required_mask_that_cannot_be_applied_is_accepted_planned_as_not_met_and_said_by_the_audit_and_the_report(workspace, monkeypatch):
    """Appendix B.8 나: the legal judgment is recorded as judged, and every later step says the output does not meet it."""
    with_masks(monkeypatch, [{"scope": "face", "necessity": "required", "time_ranges": [[1.5, 2.0]]}])
    manager, case = to_review(workspace, fixture=Fixture(ask=False, ambiguity=True))  # person-1's face is tracked up to 1.1 s only, person-2's from 0.8 s
    detail = case.detail
    assert [(r["targets"], r["scope"], r["necessity"], r["ranges"]) for r in detail["requirements"]][0] == (["person-1", "person-2"], "face", "required", [(1.5, 2.0)])
    assert detail["plan"]["unsatisfied"] == [{"requirementId": "REQ-1", "reason": "person-1의 처리할 영역을 추적하지 못했습니다."}]
    assert [(d["targetId"], d["scope"], d["method"]) for d in detail["plan"]["decisions"] if d["satisfies"] == ["REQ-1"]] == [("person-2", "face", "mosaic")]  # applied where it can be
    manager.resume(case, "review", {"action": "approve", "decisions": []}, "수정 없음")
    assert manager.wait(case, 120) == "AWAITING_AUDIT_CONFIRM", case.detail.get("error")
    finding = case.detail["findings"][0]
    assert (finding["type"], finding["severity"], finding["targetId"], finding["title"]) == ("requirement_unmet", "high", "person-1", "법적으로 필요하다고 판단한 처리(REQ-1)를 적용할 수 없습니다")
    assert len(case.detail["findings"]) == 1  # person-2, whose mask is applied, is not reported
    manager.resume(case, "audit", {"resolutions": []}, "확인")
    assert manager.wait(case, 300) == "COMPLETED", case.detail.get("error")
    assert case.detail["findings"][0]["status"] == "rejected" and "적용할 수 있는 처리가 없어" in case.detail["findings"][0]["rejectReason"]  # nothing to apply: going on is taking the risk, and the record says so
    assert "적용하지 못한 처리(법적으로 필요) REQ-1: 인물 1의 처리할 영역을 추적하지 못했습니다. 출력 영상에는 이 처리가 없습니다." in case.detail["report"]["notices"]  # the report names the target (design 42 stage 3)
    manager.close()


def test_releasing_a_recommended_mask_in_the_review_is_not_a_requirement_left_unmet(workspace, monkeypatch):
    with_masks(monkeypatch, [{"scope": "face", "necessity": "required"}, {"scope": "body", "necessity": "recommended"}])
    manager, case = to_review(workspace, fixture=Fixture(ask=False))
    decisions = case.detail["plan"]["decisions"]
    assert sorted((d["scope"], d["necessity"]) for d in decisions if d["targetId"] == "person-1") == [("body", "recommended"), ("face", "required")]
    body = next(d for d in decisions if d["scope"] == "body")
    assert body["riskIfChanged"].startswith("권고하는 처리입니다. 법적으로 필요한 처리로 판단한 것은 아닙니다.")
    manager.resume(case, "review", {"action": "approve", "decisions": [{**body, "method": "keep"}]}, "전신 모자이크 해제")
    assert manager.wait(case, 300) == "COMPLETED", case.detail.get("error")  # no audit finding: the face mask the law requires is still there
    assert case.detail["findings"] == [] and {(d["scope"], d["method"]) for d in case.detail["plan"]["decisions"] if d["targetId"] == "person-1"} >= {("face", "mosaic")}
    manager.close()


# ---------- the evaluation tools ----------


GOLD = SimpleNamespace(id="R00", variant=None, card={"situation": "회사 행사 영상", "system_input": {"facts": {"use": "사내 교육 자료로만 쓴다", "consent": "인물 A는 동의했다"}}}, required_facts=lambda: [{"fact": "consent"}])
TYPED = {"id": "Q3", "factKey": "use.audience", "prompt": "누가 보나요?", "basis": "…", "targets": [], "options": [{"value": "public", "label": "누구나"}, {"value": "friends", "label": "지인"}], "otherLimit": 200}
CARD = {"id": "Q1", "factKey": "person-1.consent", "prompt": "동의했나요?", "basis": "…", "targets": ["person-1"], "options": [{"value": "given", "label": "받음"}, {"value": "not_given", "label": "받지 않음"}]}


def test_the_responder_types_what_the_card_says_only_when_the_question_takes_it_and_no_option_fits(tmp_path):
    """The people check's cards and every question of the measured rules are answered with the measured instructions, as before."""
    seen_instructions: list[tuple[str, list[str]]] = []

    def chooser(instructions, material):
        asked = [q for q in ("Q1", "Q3") if f'"id": "{q}"' in material]
        seen_instructions.append((instructions, asked))
        replies = {"Q1": {"id": "Q1", "answer": "given", "on_card": True, "option_fits": True, "facts": ["consent"]}, "Q3": {"id": "Q3", "answer": "other", "on_card": True, "option_fits": False, "facts": ["use"], "text": "사내 교육  자료로만 쓴다"}}
        return [replies[q] for q in asked]

    answerer = responder.CardResponder(GOLD, chooser, directory=tmp_path, typed_chooser=chooser)
    answers, shown = answerer.questions([CARD, TYPED], {})
    assert answers == {"Q1": "given", "Q3": {"value": "other", "text": "사내 교육 자료로만 쓴다"}} and shown == "Q1=given · Q3=other"
    assert seen_instructions == [(P.RESPONDER_INSTRUCTIONS, ["Q1"]), (P.RESPONDER_INSTRUCTIONS_TYPED, ["Q3"])]
    rows = {row["id"]: row for row in __import__("json").loads((tmp_path / "answers.json").read_text(encoding="utf-8"))["questions"]}
    assert (rows["Q3"]["answer"], rows["Q3"]["text"], rows["Q3"]["typed"], rows["Q3"]["noOption"]) == ("other", "사내 교육 자료로만 쓴다", True, False) and "typed" not in rows["Q1"]
    # without a typed chooser, and for a question that takes no typed answer, "no option fits" is "모름" as it always was
    plain = responder.CardResponder(GOLD, lambda i, m: [{"id": "Q3", "answer": "other", "on_card": True, "option_fits": False, "facts": [], "text": "…"}])
    assert plain.questions([TYPED], {})[0] == {"Q3": "unknown"}
    hidden = responder.CardResponder(GOLD, chooser, hidden=("consent",), typed_chooser=lambda i, m: [{"id": "Q3", "answer": "other", "on_card": True, "option_fits": False, "facts": ["consent"], "text": "동의했다"}])
    assert hidden.questions([TYPED], {})[0] == {"Q3": "unknown"}  # a fact this run hides is not typed either


def test_the_typed_instructions_are_the_measured_ones_changed_at_three_places():
    kept = [line for line in P.RESPONDER_INSTRUCTIONS.splitlines() if line in P.RESPONDER_INSTRUCTIONS_TYPED.splitlines()]
    assert len(P.RESPONDER_INSTRUCTIONS.splitlines()) - len(kept) == 3 and '"other"' in P.RESPONDER_INSTRUCTIONS_TYPED and '"other"' not in P.RESPONDER_INSTRUCTIONS


def test_the_issue_judge_reads_the_judgment_of_an_analysis_of_rules_m1():
    gold = SimpleNamespace(legal={"issues": [{"id": "L01", "question": "쟁점", "note": "판단"}]})
    m1 = {"analyses": [{"id": "A-1", "applicability": "settled", "targets": ["person-1"], "question": "쟁점", "reasoning": "이유", "conclusion": "처리해야 함"}], "requirements": [], "keeps": [], "unresolved": []}
    old = {"analyses": [{"id": "A-1", "applicability": "applies", "targets": ["person-1"], "question": "쟁점", "reasoning": "이유"}], "requirements": [], "keeps": [], "unresolved": []}
    assert "- A-1 [settled] 대상 person-1\n  질문: 쟁점\n  결론: 처리해야 함\n  이유: 이유" in issuejudge.judge_input(gold, issuejudge.material(m1, []))
    assert "- A-1 [applies] 대상 person-1\n  질문: 쟁점\n  이유: 이유" in issuejudge.judge_input(gold, issuejudge.material(old, []))
    assert "conclusion" not in issuejudge.material(old, [])["analyses"][0]


def test_the_diagnostics_of_a_run_count_how_it_asked_searched_submitted_and_decided(workspace):
    """analysis/privframe-rag-v1/m1_diagnostics.py: free, from the records. None of it is a pass criterion."""
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("m1_diagnostics", Path(__file__).parents[3] / "experiments" / "privframe-rag-v1" / "scripts" / "m1_diagnostics.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    manager, case = to_review(workspace, fixture=Fixture(bad_first_submission=True), answers={"Q1": {"value": "other", "text": "사내에서만"}})
    row = module.diagnose(manager.state(case), case.events, status=case.status)
    manager.close()
    expected = {
        "failed": False, "returned": 1, "returnedWith": {"evidence": 1, "no_support": 1}, "noToolReplies": 0, "askCalls": 1, "cards": 2, "rows": 2, "undelivered": {}, "typed": 1, "unknown": 1, "deferred": 0,
        "searchCalls": 1, "queries": 1, "opened": 0, "submissions": 2, "analyses": 1, "uncertainAnalyses": 0, "referenceOnly": 0, "unsupported": 0, "limits": {}, "masks": {"required": 2},
        "maskedTargets": 2, "keptTargets": 0, "unapplied": {}, "requiredWithoutStatute": 0, "keptWithoutConfirmedAnswer": 0,
    }  # fmt: skip
    assert {key: row[key] for key in expected} == expected
    assert module.totals([row, row])["rows"] == 4 and module.totals([row])["runsWithoutAnalystQuestion"] == 0
