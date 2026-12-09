"""The verification agent (part analyst.verifier = claims-v1; design 21 §8, stage 3): it reads the paragraphs a
submission cites, and a use it finds wrong sends the submission back once."""
from types import SimpleNamespace

from tests.conftest import manager_for

from privframe.core.analyst import prompts
from privframe.core.analyst.agents import verifier

EVIDENCE = {
    "pipa#제17조": {"id": "pipa#제17조", "kind": "law", "label": "개인정보 보호법 제17조"},
    "prec-1#판례내용@10": {"id": "prec-1#판례내용@10", "kind": "prec", "label": "대법원 2010다1 판결"},
    "guide#p3": {"id": "guide#p3", "kind": "guideline", "label": "안내서 3쪽"},
}
SUBMISSION = {"analyses": [
    {"id": "A-1", "question_of_law": "손님 얼굴 공개", "applicability": "applies", "reasoning_ko": "동의가 없다",
     "authorities": [{"evidence_id": "guide#p3", "use": "contrary", "note_ko": "참고"}, {"evidence_id": "pipa#제17조", "use": "supports", "note_ko": "제공 동의"},
                     {"evidence_id": "prec-1#판례내용@10", "use": "supports", "note_ko": "초상권", "comparison": {"issue_ko": "초상권", "holding_ko": "침해", "material_facts_ko": "무단 촬영", "same_ko": "동의 없음", "different_ko": "방송", "quote": "초상권을 침해한다"}},
                     {"evidence_id": "pipa#제99조", "use": "supports", "note_ko": "받지 않은 것"}]},
]}  # fmt: skip


def text_of(item):
    return f"{item['label']} 원문", "주문: 상고를 기각한다." if item["kind"] == "prec" else ""


def test_the_paragraphs_read_are_the_cited_ones_judgments_first():
    checks = verifier.checks_of(verifier.from_submission(SUBMISSION), EVIDENCE, text_of)
    assert [c["authority"]["evidence_id"] for c in checks] == ["prec-1#판례내용@10", "pipa#제17조", "guide#p3"]  # judgments, then what a conclusion rests on; an id not received is not read
    text = verifier.material("[관찰] 손님 한 명", checks)
    assert "원문 단락: 대법원 2010다1 판결 원문\n  주문: 상고를 기각한다." in text and "쓰임: 반대 (결론과 반대되는 근거로 밝힘)" in text and "비교: 쟁점 초상권" in text
    many = {"analyses": [{**SUBMISSION["analyses"][0], "id": f"A-{n}"} for n in range(1, 7)]}
    assert len(verifier.checks_of(verifier.from_submission(many), EVIDENCE, text_of)) == verifier.MAX_CHECKS


def test_a_run_s_final_analyses_are_read_in_the_same_form():
    contract = [{"id": "A-1", "question": "q", "applicability": "applies", "reasoning": "r", "citations": [{"id": "prec-1#판례내용@10", "use": "supports", "note": "n", "comparison": {"issue": "i", "holding": "h", "facts": "f", "same": "s", "different": "d", "quote": "q"}}]}]
    (analysis,) = verifier.from_contract(contract)
    assert analysis["authorities"][0]["comparison"] == {"issue_ko": "i", "holding_ko": "h", "material_facts_ko": "f", "same_ko": "s", "different_ko": "d", "quote": "q"}


def services(verdicts):
    def answer(slot, schema, payload):
        rows = [{"analysis_id": a, "evidence_id": e, "verdict": verdicts.get(e, "ok"), "quote": "원문 문장", "why_ko": "이유"} for a, e in payload["checks"]]
        return schema.model_validate({"checks": [*rows, {"analysis_id": "A-9", "evidence_id": "x#y", "verdict": "reversed", "quote": "", "why_ko": ""}]})

    return SimpleNamespace(is_fixture=lambda slot: True, fixture=SimpleNamespace(json=answer), check_budget=lambda: None, charge=lambda *a, **k: None)


def test_only_wrong_uses_of_what_was_read_come_back():
    checks = verifier.checks_of(verifier.from_submission(SUBMISSION), EVIDENCE, text_of)
    flagged = verifier.verify(services({"prec-1#판례내용@10": "reversed"}), "사안", checks, node="n", agent="verifier")
    assert [(f["evidence_id"], f["verdict"]) for f in flagged] == [("prec-1#판례내용@10", "reversed")]  # a verdict on something not read is ignored
    assert "A-1의 prec-1#판례내용@10: 원문과 반대 방향 — 이유" in verifier.returned_text(flagged)
    broken = SimpleNamespace(is_fixture=lambda slot: (_ for _ in ()).throw(RuntimeError("키 없음")), check_budget=lambda: None)
    assert verifier.verify(broken, "사안", checks, node="n", agent="verifier") == []  # a check that cannot run finds nothing


def test_a_flagged_submission_is_sent_back_once_and_the_lead_decides(workspace, monkeypatch):
    settings, clip = workspace
    calls = []

    def flag(services, case, checks, *, node, agent):
        calls.append((case, [c["authority"]["evidence_id"] for c in checks]))
        return [{"analysis_id": "A-1", "evidence_id": checks[0]["authority"]["evidence_id"], "verdict": "facts_differ", "quote": "원문", "why_ko": "사실이 다름"}]

    monkeypatch.setattr(verifier, "verify", flag)
    manager = manager_for(settings)
    case = manager.create(clip, "clip.mp4", overrides={"analyst.structure": "single", "analyst.rules": "r2", "analyst.verifier": "claims-v1"})
    assert manager.wait(case, 120) == "AWAITING_ANSWERS"
    question = next(q for q in case.detail["questions"] if q["status"] == "pending")
    manager.resume(case, "questions", {question["id"]: "public"}, "공개")
    assert manager.wait(case, 120) == "AWAITING_REVIEW", case.detail.get("error")
    assert len(calls) == 1 and calls[0][1] and "[사용자가 답한 사실]\n- purpose.publication_scope = public" in calls[0][0]  # once, with the answers given so far
    returned = [e for e in case.events if e["kind"] == "validator" and any("검증 에이전트" in i for i in e.get("issues") or [])]
    assert len(returned) == 1
    sent = [e["text"] for e in case.events if e["kind"] == "message" and e.get("role") == "user" and str(e.get("text", "")).startswith(prompts.VERIFY_RETURNED.split("\n")[0])]
    assert len(sent) == 1 and "사실이 다름" in sent[0]
    manager.close()
