"""Design 42: the review guide a model writes from the analyst's material, its checks and stand-ins, and the
report that carries it. Under `review.guide: rule` nothing of this runs (tests/integration/test_stored_results.py)."""
from __future__ import annotations

import re
import time
from types import SimpleNamespace

import pytest
from tests.conftest import manager_for

from privframe.core.workflow import explain, report

CITE_LAW = {"id": "pipa#제15조", "label": "개인정보 보호법 제15조(개인정보의 수집ㆍ이용)", "authority": 1, "kind": "법령", "use": "supports"}
CITE_CASE = {"id": "prec-1#요지", "label": "대법원 2021다219116 판결요지", "authority": 2, "kind": "판례", "use": "distinguished", "comparison": {"different": "상업 계약 사안"}}
TARGETS = [{"id": "person-1", "label": "인물 1", "kind": "person"}, {"id": "person-2", "label": "인물 2", "kind": "person"}, {"id": "person-3", "label": "인물 3", "kind": "person"}, {"id": "text-1", "label": "글자 1", "kind": "text"}]
ANALYSES = [
    {"id": "A-1", "question": "동의 없는 인물을 공개할 수 있는가", "reasoning": "개인정보 보호법 제15조는 동의를 요구한다.", "conclusion": "인물 1의 얼굴은 모자이크가 필요함", "targets": ["person-1"], "dependsOnQuestions": ["Q2"], "citations": [CITE_LAW, CITE_CASE]},
    {"id": "A-2", "question": "동의한 인물을 유지할 수 있는가", "reasoning": "동의를 받았다.", "conclusion": "인물 2, 3은 유지 가능함", "targets": ["person-2", "person-3"], "dependsOnQuestions": [], "citations": [CITE_LAW]},
]  # fmt: skip
REQUIREMENTS = [
    {"id": "REQ-1", "statement": "동의 없음. 곱슬머리로 식별 가능", "targets": ["person-1"], "derivedFrom": ["A-1"], "scope": "face", "cues": ["곱슬머리"], "necessity": "required", "citations": [CITE_LAW]},
    {"id": "REQ-2", "statement": "전신 권고 수준", "targets": ["person-1"], "derivedFrom": ["A-1"], "scope": "body", "cues": ["곱슬머리", "니트"], "necessity": "recommended", "citations": [CITE_LAW]},
]  # fmt: skip
KEEPS = [{"target": "person-2", "analyses": ["A-2"], "reason": "동의함"}, {"target": "person-3", "analyses": ["A-2"], "reason": "동의함"}]


def decision(id_, target, label, scope, method, **fields):
    return {"id": id_, "targetId": target, "targetLabel": label, "scope": scope, "method": method, "shape": "ellipse" if method != "keep" else None, "ranges": [[0.0, 4.0]], "satisfies": [], "rationale": "", "risk": "medium", **fields}


PLAN = {"version": 2, "unsatisfied": [], "decisions": [
    decision("D-1", "person-1", "인물 1", "face", "mosaic", satisfies=["REQ-1"], necessity="required", rationale="동의 없음. 곱슬머리로 식별 가능"),
    decision("D-2", "person-1", "인물 1", "body", "mosaic", satisfies=["REQ-2"], necessity="recommended", rationale="전신 권고 수준"),
    decision("D-3", "person-2", "인물 2", "face", "keep", analysisId="A-2", analysisIds=["A-2"], rationale="동의함"),
    decision("D-4", "person-3", "인물 3", "face", "keep", analysisId="A-2", analysisIds=["A-2"], rationale="동의함"),
    decision("D-5", "text-1", "글자 1", "text", "keep", rationale="요건 없음"),
]}  # fmt: skip
QUESTIONS = [
    {"id": "Q1", "prompt": "어떻게 공개하나요?", "status": "answered", "answer": "public", "options": [{"value": "public", "label": "누구나"}], "targets": []},
    {"id": "Q2", "prompt": "동의했나요?", "status": "answered", "answer": "not_given", "options": [{"value": "not_given", "label": "받지 않음"}], "targets": ["person-1"]},
    {"id": "Q3", "prompt": "동의했나요?", "status": "answered", "answer": "given", "options": [{"value": "given", "label": "받음"}], "targets": ["person-2"]},
    {"id": "Q4", "prompt": "동의했나요?", "status": "answered", "answer": "unknown", "options": [], "targets": ["person-3"]},
]  # fmt: skip
UNRESOLVED = [
    {"item": "person-3의 동의 여부를 확인하지 못함", "assumption": "사용자가 모름이라고 답함", "kind": "uncertainty", "aboutAnalyses": ["A-2"], "aboutTargets": ["person-3"]},
    {"item": "영상 전체에 대한 가정", "assumption": "관찰 정보만 봄", "kind": "assumption", "aboutAnalyses": [], "aboutTargets": []},
]  # fmt: skip


def state(**changes):
    return {"targets": TARGETS, "analyses": ANALYSES, "requirements": REQUIREMENTS, "keeps": KEEPS, "questions": QUESTIONS, "unresolved": UNRESOLVED, "plan": PLAN, "segments": [], "edits": [], "findings": [], **changes}


def services(deadline: float = 5.0):
    candidate = SimpleNamespace(id="claude-sonnet-5-5-api", ref="claude-sonnet-5-5", label="Claude Sonnet 5.5 · Anthropic API", adapter="anthropic", options={})
    part = SimpleNamespace(candidate=SimpleNamespace(id="model-v1", options={"deadline_s": deadline}))
    store = SimpleNamespace(records=lambda: [SimpleNamespace(doc_id="pipa", dates={"effective_from": "2026-03-17"})])
    return SimpleNamespace(profile=SimpleNamespace(parts={"review.guide": part}), part=lambda slot: SimpleNamespace(candidate=candidate), store=store)


def good(bundle):
    """Sentences that pass every check, made from the card's own material."""
    first = [a["id"] for a in bundle["analyses"]][:1] or [d["id"] for d in bundle["decisions"]]
    return {
        "why": [{"text": "분석은 사용자 답변과 법적 근거를 바탕으로 이 처리 판단을 내렸습니다.", "refs": first}],
        "exceptions": [], "residual": [], "alternatives": [],
        "if_changed": [{"text": "처리안을 바꾸면 감사 단계에서 다시 확인합니다.", "refs": [d["id"] for d in bundle["decisions"]]}],
        "check": [{"text": "확인하지 못한 사항을 보고 답변을 고칠 수 있습니다.", "refs": [u["id"]]} for u in bundle["limits"]],
    }  # fmt: skip


def scripted(monkeypatch, card=good, calls=None, delay=None):
    """call_json answering from the payload; `card` makes a card's sentences, `delay` stalls the masked card."""

    def fake(services, slot, schema, messages, *, payload, **options):
        if calls is not None:
            calls.append(schema.__name__)
        if schema is explain.GuideSummaryOut:
            return schema.model_validate({"summary": [{"text": "분석은 법적 쟁점을 다뤘습니다.", "refs": [payload["analyses"][0]["id"]]}, {"text": "처리 판단은 아래 카드와 같습니다.", "refs": [payload["decisions"][0]["id"]]}]})
        if delay and payload["kind"] == "mask":
            time.sleep(delay)
        return schema.model_validate(card(payload))

    monkeypatch.setattr(explain, "call_json", fake)


# ---------- the cards and what each may be explained from ----------


def test_a_masked_target_is_one_card_and_kept_targets_share_one_when_their_grounds_are_the_same():
    cards = explain.Material(state()).cards()
    assert [(c["kind"], [d["id"] for d in c["decisions"]]) for c in cards] == [("mask", ["D-1", "D-2"]), ("keep", ["D-3", "D-4"]), ("keep", ["D-5"])]
    mask = cards[0]["bundle"]
    assert [a["id"] for a in mask["analyses"]] == ["A-1"] and [d["necessity"] for d in mask["decisions"]] == ["법적으로 필요한 처리", "권고하는 처리"]
    assert {f["id"]: f["relied"] for f in mask["facts"]} == {"Q1": False, "Q2": True}  # a case-wide answer belongs to every card; only Q2 is one the analysis rested on
    assert [x["ref"] for x in mask["analyses"][0]["authorities"]] == ["E1", "E2"]
    kept = cards[1]["bundle"]
    assert [u["id"] for u in kept["limits"]] == ["L1"] and next(f for f in kept["facts"] if f["id"] == "Q4")["open"]
    assert cards[2]["bundle"]["analyses"] == []  # nothing linked and no analysis names the target


def test_the_material_shows_the_structured_fields_and_the_names_the_user_reads():
    text = explain.render(explain.Material(state()).cards()[0]["bundle"])
    assert "D-2 · 인물 1 · 전신 모자이크 · 권고하는 처리" in text and "분석가가 고려한 식별 가능 단서: 곱슬머리, 니트" in text
    assert "- person-1 = 인물 1" in text and "판단에 사용한 사용자 답변: Q2" in text and "판례 비교: 다른 점 상업 계약 사안" in text


# ---------- the checks catch what they promise ----------


def card_out(**sections):
    bundle = explain.Material(state()).cards()[0]["bundle"]
    return explain.GuideCardOut.model_validate({**good(bundle), **sections}), bundle


def test_sentences_made_from_the_material_pass():
    out, bundle = card_out()
    assert explain.check_card(out, bundle) == []


@pytest.mark.parametrize(
    ("section", "line", "found"),
    [
        ("why", {"text": "분석은 판단했습니다.", "refs": ["A-9"]}, "주어지지 않은 ID"),
        ("why", {"text": "분석은 판단했습니다.", "refs": []}, "refs가 비어"),
        ("why", {"text": "A-1에서 판단했습니다.", "refs": ["A-1"]}, "문장 안에 ID"),
        ("why", {"text": "person-1은 동의하지 않았습니다.", "refs": ["A-1"]}, "대상을 ID로"),
        ("why", {"text": "개인정보 보호법 제17조에 따라 판단했습니다.", "refs": ["A-1"]}, "재료에 없는 '제17조'"),
        ("why", {"text": "대법원 2019다12345 판결과 같습니다.", "refs": ["A-1"]}, "재료에 없는"),
        ("why", {"text": "동의가 없다고 분석이 판단했습니다.", "refs": ["A-1", "Q1"]}, "판단에 사용하지 않은 사용자 답변"),
        ("exceptions", {"text": "반대 근거는 없습니다.", "refs": ["A-1"]}, "반대 근거가 없다는 단정"),
        ("if_changed", {"text": "풀면 요건을 충족하지 못합니다.", "refs": ["D-1", "D-2"]}, "충족하지 못한다는 단정"),
        ("residual", {"text": "곱슬머리로 식별할 수 있습니다.", "refs": ["D-1"]}, "식별할 수 있다고 단정"),
        ("why", {"text": "얼굴 모자이크는 권고하는 처리입니다.", "refs": ["D-1"]}, "권고라고 적음"),  # the prose said 권고; the structure says required
        ("why", {"text": "분석은 얼굴 모자이크를 권고했습니다.", "refs": ["D-1"]}, "권고라고 적음"),
        ("why", {"text": "전신 모자이크는 법적으로 필요한 처리입니다.", "refs": ["D-2"]}, "법적으로 필요하다고 적음"),
        ("why", {"text": "가" * 230, "refs": ["A-1"]}, "230자"),
        ("if_changed", {"text": "얼굴 모자이크를 풀면 감사에서 다시 봅니다.", "refs": ["D-1"]}, "처리 판단 ['D-2']를 참조하지 않음"),
    ],
)
def test_the_checks_catch_a_planted_defect(section, line, found):
    out, bundle = card_out(**{section: [line]})
    issues = explain.check_card(out, bundle)
    assert any(found in issue for issue in issues), issues


def test_a_negated_necessity_word_is_not_an_assertion():
    out, bundle = card_out(why=[{"text": "전신 모자이크는 법적으로 필요한 처리로 판단하지 않은 권고하는 처리입니다.", "refs": ["D-2"]}])
    assert explain.check_card(out, bundle) == []


def test_a_necessity_word_followed_by_a_negation_is_not_an_assertion():
    # stage 2: "법적으로 필요한 처리가 아닌 권고하는 처리" pushed a correct card to the rule stand-in
    out, bundle = card_out(why=[{"text": "전신 모자이크는 법적으로 필요한 처리가 아닌 권고하는 처리로 판단했습니다.", "refs": ["D-2"]}])
    assert explain.check_card(out, bundle) == []
    # stage 3: R04's kept plate was written as "법적으로 필요한 모자이크 없이 / 없는 것으로" twice and fell to the rule stand-in
    for text in ["그래서 번호판 1은 법적으로 필요한 모자이크 없이 유지합니다.", "그래서 번호판 1은 법적으로 필요한 모자이크가 없는 것으로 보아 유지합니다."]:
        out, bundle = card_out(why=[{"text": text, "refs": ["D-2"]}])
        assert explain.check_card(out, bundle) == [], text


def test_advice_to_the_user_is_not_a_necessity_word():
    # stage 2: "재검토를 권고" beside a required decision pushed two real cards to the rule stand-in
    out, bundle = card_out(check=[{"text": "얼굴 모자이크를 풀기 전에 답변의 재검토를 권고합니다.", "refs": ["D-1"]}])
    assert explain.check_card(out, bundle) == []


# ---------- stand-ins ----------


def test_a_card_that_fails_twice_is_made_by_rule_and_one_that_is_fixed_is_marked_rewritten(monkeypatch):
    bundle = explain.Material(state()).cards()[0]["bundle"]
    scripted(monkeypatch, card=lambda b: {**good(b), "why": [{"text": "반대 근거는 없습니다.", "refs": ["A-1"]}]})
    made = explain.write_card(services(), bundle)
    assert made["status"] == "rule" and made["issues"] and made["sections"]["why"] == [{"text": "인물 1의 얼굴은 모자이크가 필요함", "refs": ["A-1"]}]
    assert "분석이 법적으로 필요하다고 판단한 처리" in made["sections"]["ifChanged"][0]["text"] and "권고하는 처리" in made["sections"]["ifChanged"][1]["text"]
    answers = iter([{**good(bundle), "why": [{"text": "A-1 판단", "refs": ["A-1"]}]}, good(bundle)])
    scripted(monkeypatch, card=lambda b: next(answers))
    assert explain.write_card(services(), bundle)["status"] == "rewritten"


def test_a_failed_call_and_a_card_past_the_time_limit_stand_in_by_rule_without_holding_the_review(monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("연결 끊김")

    monkeypatch.setattr(explain, "call_json", broken)
    made = explain.write_card(services(), explain.Material(state()).cards()[0]["bundle"])
    assert made["status"] == "rule" and "호출 실패" in made["issues"][-1]
    scripted(monkeypatch, delay=1.5)
    started = time.monotonic()
    guide = explain.write_guide(state(), services(deadline=0.3), None)
    assert time.monotonic() - started < 1.2
    statuses = {c["id"]: c["status"] for c in guide["cards"]}
    assert statuses == {"G-1": "rule", "G-2": "model", "G-3": "model"} and "시간 상한" in guide["cards"][0]["issues"][0]


def test_a_re_analysis_writes_only_the_cards_whose_material_changed(monkeypatch, tmp_path):
    calls: list[str] = []
    scripted(monkeypatch, calls=calls)
    first = explain.write_guide(state(), services(), tmp_path)
    assert sorted(calls) == ["GuideCardOut"] * 3 + ["GuideSummaryOut"] and first["counts"] == {"cards": 3, "model": 3, "rule": 0, "reused": 0}
    calls.clear()
    again = explain.write_guide(state(), services(), tmp_path)
    assert calls == [] and again["counts"]["reused"] == 3 and again["summary"]["reused"]
    changed = [ANALYSES[0], {**ANALYSES[1], "conclusion": "인물 2, 3은 유지 가능함(동의 범위 안)"}]
    later = explain.write_guide(state(analyses=changed), services(), tmp_path)
    assert sorted(calls) == ["GuideCardOut", "GuideSummaryOut"]  # the kept persons' card and the summary
    assert [c.get("reused", False) for c in later["cards"]] == [True, False, True] and later["basis"]["analysisHash"] != first["basis"]["analysisHash"]


def test_the_guide_says_what_each_id_stands_for_and_what_to_look_at_first(monkeypatch):
    scripted(monkeypatch)
    guide = explain.write_guide(state(), services(), None)
    assert guide["refs"]["E1"] == {"kind": "evidence", "label": CITE_LAW["label"], "evidenceId": "pipa#제15조", "authority": 1, "type": "법령", "dates": "시행 2026-03-17"}
    assert guide["refs"]["L1"]["label"].startswith("해소하지 못한 불확실성")
    assert [x["refs"] for x in guide["first"]] == [["L1"], ["L2"]]  # L2 is about no card: added in the analyst's words
    assert guide["first"][1]["text"] == "판단에 사용한 가정: 영상 전체에 대한 가정"


def test_the_priority_list_puts_a_models_sentence_first_and_leaves_follow_ups_on_their_card(monkeypatch):
    material = explain.Material(state())
    model = {"id": "G-1", "status": "model", "sections": {"check": [{"text": "이 가정이 맞는지 확인해 주세요.", "refs": ["L1"]}, {"text": "이름이 보이면 다시 검토가 필요합니다.", "refs": ["D-1"]}]}}
    rule = {"id": "G-2", "status": "rule", "sections": {"check": [{"text": "판단에 사용한 가정: 영상 전체에 대한 가정", "refs": ["L2"]}]}}
    first = explain.first_checks([rule, model], material)
    assert [x["refs"] for x in first] == [["L1"], ["L2"]] and all("raw" not in x for x in first)


# ---------- the report ----------


def guided_state(monkeypatch, **changes):
    scripted(monkeypatch)
    base = state(**changes)
    plan = {**PLAN, "recommended": explain.recommended(PLAN)}
    plan["guide"] = explain.write_guide({**base, "plan": plan}, services(), None)
    return {**base, "plan": plan}


def assembled(case_state, **kwargs):
    return report.assemble(state=case_state, elapsed_sec=1.0, cost_usd=0.1, output={"filename": "out.mp4", "sizeBytes": 1, "codec": "h264"}, verification=[{"check": "모자이크한 대상의 노출 (전체 프레임 · 화면 전체)", "original": "—", "output": "실시 안 함 (이 설정에서 끔)", "verdict": "info"}], has_audio=False, mission=True, **kwargs).wire()


def test_the_report_sets_the_first_recommendation_beside_the_review_and_the_audit(monkeypatch):
    case_state = guided_state(monkeypatch)
    final = [dict(d) for d in PLAN["decisions"]]
    final[1].update(method="keep", source="user", edited=True)
    final[0].update(ranges=[[0.0, 6.0]], source="auditor", edited=True)
    finding = {"id": "F-1", "targetId": "person-1", "targetLabel": "인물 1", "title": "요건 REQ-1을(를) 충족하지 못합니다", "status": "applied", "recommendation": "필요한 구간 전체를 처리합니다."}
    case_state = {**case_state, "plan": {**case_state["plan"], "decisions": final}, "edits": ["검토 변경 D-2 인물 1: 처리 모자이크→유지"], "findings": [finding]}
    built = assembled(case_state, dates={"pipa": {"effective_from": "2026-03-17"}})
    rows = {r["decision"]: r for r in built["targets"][0]["rows"]}
    assert rows["D-2"]["recommended"] == "전신 모자이크 · 0.0~4.0초 · 권고하는 처리" and rows["D-2"]["final"] == "유지" and rows["D-2"]["changes"] == ["처리 모자이크 → 유지"] and rows["D-2"]["by"] == ["사용자 검토"]
    assert rows["D-1"]["changes"] == ["구간 0.0~4.0초 → 0.0~6.0초"] and rows["D-1"]["by"] == ["감사"] and rows["D-1"]["audit"] == ["감사 F-1 적용: 요건 REQ-1을(를) 충족하지 못합니다"]
    # the lists keep the first recommendation and say what became of it; the script says a row is not the first recommendation
    assert built["measures"] == {"required": ["인물 1 얼굴 모자이크 · 0.0~4.0초 — 감사에서 바꿈, 최종: 얼굴 모자이크 · 0.0~6.0초"], "recommended": ["인물 1 전신 모자이크 · 0.0~4.0초 — 사용자 검토에서 바꿈, 최종: 유지"]}
    assert any(r["treatment"] == "유지" and r["basis"].startswith("최초 권고 전신 모자이크 · 0.0~4.0초 · 권고하는 처리에서 바꿈. 최초 권고의 이유: ") for r in built["script"])
    assert all(not r["basis"].startswith("최초 권고") for r in built["script"] if r["target"] != "인물 1")
    assert built["targets"][0]["sections"]["why"] and built["guide"]["summary"]["status"] == "model"
    assert any("실시하지 않았습니다" in line for line in built["residual"]) and "인물 1: 분석가가 고려한 식별 가능 단서 — 곱슬머리, 니트" in built["residual"]
    assert built["limits"][0]["item"] == "인물 3의 동의 여부를 확인하지 못함"  # the analyst's ids read as names
    # stage 3: reference titles and notices showed "person-1", "text-1" on the screen and in the report
    leaked = re.compile(r"(?<![A-Za-z0-9])(?:person|text)-\d")
    assert explain.Material(case_state).refs()["L1"]["label"] == "해소하지 못한 불확실성: 인물 3의 동의 여부를 확인하지 못함"
    stored = {**case_state, "plan": {**case_state["plan"], "guide": {**case_state["plan"]["guide"], "refs": {"L1": {"kind": "limit", "label": "해소하지 못한 불확실성: person-3의 동의 여부"}}}}}
    assert assembled(stored)["guide"]["refs"]["L1"]["label"] == "해소하지 못한 불확실성: 인물 3의 동의 여부"  # a guide stored before the names
    assert not [x for x in [*built["notices"], *(v["label"] for v in built["guide"]["refs"].values())] if leaked.search(x)]
    assert next(c for c in built["citations"] if c["id"] == "pipa#제15조")[ "dates"] == "시행 2026-03-17"
    assert built["notices"][-1].startswith("이 보고서는 법률 자문이 아닙니다.") and "설명 글은 AI가 분석 결과를 바탕으로 작성했으며" in built["notices"][-1]
    page = report.to_html("가게", built, case_state["plan"], REQUIREMENTS)
    for part in ("<h2>처리 결론</h2>", "<h4>요약</h4>", "우선 확인 사항", "<h2>대상별 판단</h2>", "<dt>판단 이유</dt>", "<dt>반대 · 예외 사정</dt>", "분석에서 반대 근거나 예외 사정을 기록하지 않았습니다.", "<h2>법적으로 필요한 처리 · 권고하는 처리</h2>", "id=\"ref-E1\"", "href=\"#ref-E1\"", "시행 2026-03-17", "처리 모자이크 → 유지"):
        assert part in page, part
    assert page.rindex("이 보고서는 법률 자문이 아닙니다") > page.rindex("<h2>인용</h2>")  # the disclaimer stays last


def test_a_guide_written_from_another_analysis_is_not_reported(monkeypatch):
    case_state = guided_state(monkeypatch)
    moved = {**case_state, "analyses": [{**ANALYSES[0], "conclusion": "바뀐 결론"}, ANALYSES[1]]}
    assert report.guide_of(case_state) is not None and report.guide_of(moved) is None
    built = assembled(moved)
    assert built.get("guide") is None and all(t["sections"] is None for t in built["targets"]) and "법적 분석은 AI가 작성했으며" in built["notices"][-1]


# ---------- the whole case on the scripted stand-ins ----------


def test_a_case_with_the_model_guide_shows_cards_on_review_and_carries_them_into_the_report(workspace):
    settings, clip = workspace
    manager = manager_for(settings)
    case = manager.create(clip, "clip.mp4", overrides={"analyst.structure": "single", "analyst.rules": "m1", "review.guide": "model-v1"})
    status = manager.wait(case, 120)
    if status == "AWAITING_ANSWERS":
        manager.resume(case, "questions", {q["id"]: "public" if q["factKey"].endswith("audience") or q["id"] == "Q1" else "unknown" for q in case.detail["questions"] if q["status"] == "pending"}, "답")
        status = manager.wait(case, 120)
    assert status == "AWAITING_REVIEW", (status, case.detail.get("error"))
    plan = case.detail["plan"]
    assert plan["guide"]["cards"] and {c["status"] for c in plan["guide"]["cards"]} == {"model"} and plan["guide"]["summary"]["status"] == "model"
    assert [d["id"] for d in plan["recommended"]["decisions"]] == [d["id"] for d in plan["decisions"]]
    masked = [d for d in plan["decisions"] if d["method"] != "keep"]
    assert all("감사 단계에서" in d["riskIfChanged"] and "충족하지 못합니다" not in d["riskIfChanged"] for d in masked)
    # the guide written again from in front of review_guide: the video's parts stay (the preview needs them), the plan is made again
    again = manager.fork(case, "review_guide", profile_id=case.meta["profileId"], overrides=case.meta.get("overrides") or {}, title="검토 안내 다시 쓰기")
    assert again.detail["perception"] is not None and again.detail["plan"] is None
    manager.begin(again)
    assert manager.wait(again, 120) == "AWAITING_REVIEW", again.detail.get("error")
    assert again.detail["plan"]["guide"]["cards"] and again.detail["perception"] is not None
    manager.resume(case, "review", {"action": "approve", "decisions": []}, "수정 없음")
    assert manager.wait(case, 300) == "COMPLETED", case.detail.get("error")
    built = case.detail["report"]
    assert built["guide"]["basis"]["analysisHash"] == plan["guide"]["basis"]["analysisHash"] and built["targets"][0]["sections"]["why"][0]["text"].startswith("고정 응답")
    page = (case.dir / "report.html").read_text(encoding="utf-8")
    assert "<h2>대상별 판단</h2>" in page and "설명은 AI가 분석 결과를 바탕으로 작성했습니다." in page
    manager.close()
