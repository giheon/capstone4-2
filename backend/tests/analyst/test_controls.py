"""Design 44 B: the completion checks K1–K3 and the status notice of the analyst harness (core/analyst/agents/controls.py),
on records built by hand and on a whole case run by the fixture analyst."""
from __future__ import annotations

import json

from langchain_core.messages import AIMessage, ToolMessage

from tests.conftest import manager_for

from privframe.core.analyst import prompts as P
from privframe.core.analyst.agents import controls
from privframe.core.analyst.agents.controls import Record, Step

LAW = {"id": "pipa#제17조", "doc_id": "pipa", "citation": "개인정보 보호법", "opened": False}
OPENED = {"id": "pipa#제15조", "doc_id": "pipa", "citation": "개인정보 보호법", "opened": True}
GUIDE = {"id": "guide#p12", "doc_id": "guide", "citation": "가이드", "opened": False}


def question(qid: str, round_: int, status: str = "answered", answer: str | None = "yes") -> dict:
    return {"id": qid, "factKey": f"person-1.k{qid}", "round": round_, "status": status, "answer": answer, "targets": ["person-1"], "prompt": "?"}


def submission(*, cites: list[str], qids: list[str] = (), limits: list[dict] = ()) -> dict:
    return {"analyses": [{"id": "A-1", "authorities": [{"evidence_id": e, "use": "supports"} for e in cites], "question_ids": list(qids)}], "decisions": [], "limits": list(limits)}


# ---------- K1: research after the last answered round ----------


def test_k1_counts_only_a_search_that_returned_chunks_or_a_page_read_after_the_answers():
    asked = [question("Q1", 1)]
    nothing = Record([Step("search_law", True), Step("ask_user", True, 1), Step("search_law", False)], asked)
    assert [g.check for g in controls.k1(nothing)] == ["K1"] and controls.k1(nothing)[0].about == {"round": 1, "questions": ["Q1"]}
    assert controls.k1(Record([Step("ask_user", True, 1), Step("search_law", True)], asked)) == []
    assert controls.k1(Record([Step("ask_user", True, 1), Step("get_document", True)], asked)) == []
    assert controls.k1(Record([Step("ask_user", True, 1), Step("get_document", False), Step("inspect_visual", True)], asked)) != []


def test_k1_reads_the_last_round_with_an_answer_and_skips_a_round_only_deferred():
    asked = [question("Q1", 1), question("Q2", 2, status="deferred", answer=None)]
    record = Record([Step("ask_user", True, 1), Step("search_law", True), Step("ask_user", True, 2)], asked)
    assert controls.k1(record) == []  # round 2 has no answer: research after round 1 is what counts
    assert controls.k1(Record([Step("search_law", True)], [])) == []  # no question asked: nothing to check
    unknown = [question("Q1", 1, answer="unknown")]
    assert [g.check for g in controls.k1(Record([Step("ask_user", True, 1)], unknown))] == ["K1"]  # 모름 is an answer


# ---------- K2: an opened document behind every analysis that cites ----------


def test_k2_needs_one_cited_authority_from_an_opened_document_per_analysis():
    evidence = {e["id"]: e for e in (LAW, OPENED, GUIDE)}
    record = Record([], [], evidence)
    assert controls.k2(submission(cites=["pipa#제17조"]), record) == []  # the same document was opened by another unit
    gap = controls.k2(submission(cites=["guide#p12"]), record)
    assert [g.about for g in gap] == [{"analysis": "A-1", "evidence": ["guide#p12"]}] and "열람한 문헌의 근거 ID가 없음" in gap[0].text
    assert controls.k2(submission(cites=[]), record) == []  # no authority: the format check's linked uncertainty covers it


# ---------- K3: unconfirmed answers linked by question id ----------


def test_k3_finds_an_unconfirmed_answer_left_unlinked_and_an_analysis_without_its_limit():
    asked = [question("Q1", 1), question("Q2", 1, answer="unknown"), question("Q3", 1, status="deferred", answer=None), question("Q4", 1, status="removed", answer=None)]
    record = Record([], asked)
    gaps = controls.k3(submission(cites=[], qids=["Q1", "Q2"]), record)
    assert [(g.about["question"], g.about["kind"]) for g in gaps] == [("Q2", "no_limit"), ("Q3", "unlinked")]
    linked = [{"kind": "assumption", "about_analyses": ["A-1"], "question_ids": ["Q2"]}, {"kind": "uncertainty", "about_targets": ["person-1"], "question_ids": ["Q3"]}]
    assert controls.k3(submission(cites=[], qids=["Q1", "Q2"], limits=linked), record) == []
    elsewhere = [{"kind": "assumption", "about_analyses": ["A-9"], "question_ids": ["Q2", "Q3"]}]
    assert [(g.about["question"], g.about["kind"]) for g in controls.k3(submission(cites=[], qids=["Q2"], limits=elsewhere), record)] == [("Q2", "no_limit")]


def test_the_checks_are_recomputed_from_what_each_submission_says():
    asked = [question("Q1", 1, answer="unknown")]
    record = Record([Step("ask_user", True, 1), Step("search_law", True)], asked, {OPENED["id"]: OPENED})
    first = submission(cites=["pipa#제15조"], qids=["Q1"])
    second = submission(cites=["pipa#제15조"], qids=["Q1"], limits=[{"kind": "assumption", "about_analyses": ["A-1"], "question_ids": ["Q1"]}])
    assert [g.check for g in controls.check(first, record)] == ["K3"] and controls.check(second, record) == []


# ---------- the record from a run's messages ----------


def test_the_record_of_a_live_run_counts_blocked_empty_and_outline_results_as_not_run():
    messages = [
        AIMessage(content="", tool_calls=[{"name": "search_law", "args": {}, "id": "a"}]),
        ToolMessage("…", name="search_law", tool_call_id="a", additional_kwargs={"chunks": 3, "queries": 1}),
        ToolMessage("검색 결과가 없음(질의 1개).", name="search_law", tool_call_id="b", additional_kwargs={"chunks": 0, "queries": 1}),
        ToolMessage("한도", name="search_law", tool_call_id="c", status="error", additional_kwargs={"blocked": True}),
        ToolMessage("차례", name="get_document", tool_call_id="d"),
        ToolMessage("원문", name="get_document", tool_call_id="e", additional_kwargs={"doc": "pipa"}),
        ToolMessage("사용자 답변:", name="ask_user", tool_call_id="f", additional_kwargs={"round": 1}),
        ToolMessage(P.M1_ANSWERS_NONE, name="ask_user", tool_call_id="g"),
    ]
    record = controls.record_from_messages(messages, [], {})
    assert [(s.tool, s.ok, s.round) for s in record.steps] == [("search_law", True, None), ("search_law", False, None), ("search_law", False, None), ("get_document", False, None), ("get_document", True, None), ("ask_user", True, 1), ("ask_user", False, None)]


def test_the_record_of_a_saved_case_reads_the_same_from_the_events():
    events = [
        {"kind": "tool.result", "agent": "legal_analyst", "tool": "search_law", "ok": "True", "call": "a", "text": "규범 1 — 3건 (질의 1개)\n…"},
        {"kind": "tool.result", "agent": "legal_analyst", "tool": "search_law", "ok": "True", "call": "b", "text": "검색 결과가 없음(질의 1개)."},
        {"kind": "tool.result", "agent": "legal_analyst", "tool": "ask_user", "ok": "True", "call": "c", "text": "사용자 답변:\n- Q1 …"},
        {"kind": "tool.result", "agent": "legal_analyst", "tool": "get_document", "ok": "True", "call": "d", "text": "개인정보 보호법 · 규범 — 차례 (단락을 읽으려면 …)"},
        {"kind": "tool.result", "agent": "legal_analyst", "tool": "finalize", "ok": "True", "call": "e", "text": "제출이 접수됨."},
    ]
    record = controls.record_from_events(events, [], {}, until="e")
    assert [(s.tool, s.ok, s.round) for s in record.steps] == [("search_law", True, None), ("search_law", False, None), ("ask_user", True, 1), ("get_document", False, None)]


# ---------- the status notice ----------


def test_the_status_notice_states_facts_only():
    asked = [question("Q1", 1), question("Q2", 1, answer="unknown"), question("Q3", 1, status="deferred", answer=None), question("Q9", 2)]
    record = Record([], asked, {OPENED["id"]: OPENED, GUIDE["id"]: GUIDE})
    text = controls.status_note(record, 1, {"tools": 20, "queries": 9, "chunks": 40, "rounds": 1}, lambda q, s: f"- {q['id']}: {s}")
    assert text.splitlines() == [
        "[사용자 답변 뒤 실행 상태]",
        "- Q1: 사용자 답변으로 확인됨",
        "- Q2: 확인되지 않음(모름)",
        "- Q3: 확인되지 않음(나중에(이번 실행에서는 답변하지 않음))",
        "열람한 문헌: 개인정보 보호법",
        "등록된 근거 ID: 2개",
        "남은 실행 제약: 도구 호출 20회 · 법률 검색 질의 9개 · 반환 청크 40개 · 사용자 질문 1회",
    ]
    for word in ("해야", "필요", "미완료", "권고", "쟁점", "search_law", "get_document", "finalize", "되돌림", "예산", "조각"):
        assert word not in text, word


def test_the_returned_text_and_the_checks_use_the_confirmed_terms():
    texts = json.dumps([P.M44_STATUS, P.M44_CHECKS_RETURNED, P.M44_CHECK, P.M44_STATUS_CONFIRMED, P.M44_STATUS_UNCONFIRMED], ensure_ascii=False)
    for word in ("되돌림", "예산", "조각", "해야", "하세요", "필요"):
        assert word not in texts, word
    assert "재제출 횟수에 포함되지 않음" in P.M44_CHECKS_RETURNED and "법적 판단의 타당성은 검사 대상이 아님" in P.M44_CHECKS_RETURNED


# ---------- a whole case ----------


def run_case(workspace, harness: str | None):
    settings, clip = workspace
    manager = manager_for(settings)
    overrides = {"analyst.structure": "single", "analyst.rules": "m2a", **({"analyst.harness": harness} if harness else {})}
    case = manager.create(clip, "clip.mp4", overrides=overrides)
    assert manager.wait(case, 120) == "AWAITING_ANSWERS", case.detail.get("error")
    pending = [q["id"] for q in case.detail["questions"] if q["status"] == "pending"]
    manager.resume(case, "questions", {**{q: "unknown" for q in pending}, "Q1": "public"}, "답")
    assert manager.wait(case, 120) == "AWAITING_REVIEW", case.detail.get("error")
    return manager, case


def test_with_the_checks_a_submission_comes_back_once_and_the_next_is_accepted_with_its_gaps(workspace):
    manager, case = run_case(workspace, "langchain-v1-controls")
    checks = [e for e in case.events if e["kind"] == "validator" and e.get("node") == "legal_analyst/checks"]
    assert [e["ok"] for e in checks] == [False]  # sent back once; the scripted analyst submits the same again and it is accepted
    assert {g["check"] for g in checks[0]["gaps"]} == {"K1", "K2", "K3"}
    gaps = [e for e in case.events if e["kind"] == "state" and e.get("channel") == "completion_gaps"]
    assert len(gaps) == 1 and gaps[0]["count"] == len(checks[0]["gaps"])
    assert all(e["used"] == 0 for e in case.events if e["kind"] == "budget" and e.get("key") == "retries")  # the format check's resubmissions are untouched
    notes = [e for e in case.events if e["kind"] == "state" and e.get("channel") == "status_note"]
    assert {e["round"] for e in notes} == {1}
    systems = [e["text"] for e in case.events if e["kind"] == "message" and e.get("role") == "system"]
    assert systems[0] == P.M2_SYSTEM_PROMPT and sum(t.startswith("[사용자 답변 뒤 실행 상태]") for t in systems) == 1
    kept = json.loads((case.dir / "analyst" / "m1-submissions.json").read_text(encoding="utf-8"))
    assert len(kept) == 1  # the file keeps the accepted submission only
    manager.close()


def test_without_the_checks_nothing_changes(workspace):
    manager, case = run_case(workspace, None)
    assert not [e for e in case.events if e.get("node") == "legal_analyst/checks" or e.get("channel") in ("completion_gaps", "status_note")]
    assert [e["text"] for e in case.events if e["kind"] == "message" and e.get("role") == "system"] == [P.M2_SYSTEM_PROMPT]
    manager.close()


# ---------- D: the completion grader ----------


def test_a_gap_that_names_a_treatment_or_a_conclusion_is_held_back():
    assert controls.directive("person-1은 모자이크해야 함.")
    assert controls.directive("A-1의 결론을 바꿔야 함.")
    assert controls.directive("이 대상은 유지하는 것이 바람직함.")
    assert not controls.directive("Q3의 사용자 답변(동의서 있음)이 person-2의 처리 판단 이유에 반영되지 않음.")
    assert not controls.directive("A-2가 인용한 pipa#제17조 원문의 예외(제2항)가 검토되지 않음.")


def test_the_packet_has_the_six_parts_the_originals_within_their_caps_and_nothing_else():
    long_text = "가" * 2000
    evidence = {
        "pipa#제17조": {"id": "pipa#제17조", "label": "개인정보 보호법 제17조", "text": long_text, "opened": True},
        "pipa#제18조": {"id": "pipa#제18조", "label": "개인정보 보호법 제18조", "text": long_text, "opened": True},
        "guide#p1": {"id": "guide#p1", "label": "가이드 1쪽", "text": "검색으로만 본 청크", "opened": False},
    }
    sub = submission(cites=["pipa#제17조"])
    messages = [
        AIMessage(content="생각은 묶음에 들어가지 않음", tool_calls=[{"name": "search_law", "args": {"queries": ["동의 없는 공개"]}, "id": "s1"}, {"name": "get_document", "args": {"ref": "pipa#제17조"}, "id": "g1"}]),
        ToolMessage("규범 1 — 2건 (질의 1개)\n\n[규범]\n[pipa#제17조] 개인정보 보호법 제17조\n  …\n[guide#p1] 가이드\n  …", name="search_law", tool_call_id="s1", additional_kwargs={"chunks": 2, "queries": 1}),
        ToolMessage("개인정보 보호법 · 규범\n…", name="get_document", tool_call_id="g1", additional_kwargs={"doc": "pipa"}),
    ]
    built = controls.packet("[관찰] 첫 메시지", "- Q1 · consent: \"동의했나요?\" → 모름", messages, evidence, sub)
    heads = [line for line in built.text.splitlines() if line.startswith("[") and line[1].isdigit()]
    assert heads == ["[1. 분석가가 받은 첫 메시지]", "[2. 사용자 질문 · 답변]", "[3. 조사 기록]", "[4. 근거 원문]", "[5. 제출]", "[6. 채점 기준]"]
    assert '- 검색 ["동의 없는 공개"] → 근거 ID 2개: pipa#제17조, guide#p1' in built.text and "- 열람 pipa#제17조 → 개인정보 보호법 · 규범" in built.text
    assert long_text in built.text  # the cited unit whole
    assert "[pipa#제18조] 개인정보 보호법 제18조 · 열람함, 인용하지 않음\n" + "가" * 1500 + "…(이하 500자 생략)" in built.text
    assert "검색으로만 본 청크" not in built.text and "생각은 묶음에 들어가지 않음" not in built.text
    assert all(f"- {cid} " in built.text for cid in P.M44_RUBRIC)
    assert built.stats["cited"] == 1 and built.stats["uncitedOpened"] == 1 and built.stats["clipped"] == 1 and built.stats["leftOut"] == []


def test_the_originals_stop_at_the_packet_cap_and_say_what_was_left_out():
    evidence = {f"law#{n}": {"id": f"law#{n}", "label": f"조문 {n}", "text": "나" * 15_000, "opened": True} for n in range(4)}
    text, stats = controls.evidence_text(submission(cites=[f"law#{n}" for n in range(4)]), evidence)
    assert stats["leftOut"] == ["law#2", "law#3"] and "(근거 원문 상한 40000자에 닿아 이하 2개 단위 생략: law#2, law#3)" in text


def test_the_grader_texts_use_the_confirmed_terms_and_the_rubric_names_its_sources():
    texts = json.dumps([P.M44_GRADER_RETURNED, P.M44_GRADER_ISSUE, P.M44_PACKET], ensure_ascii=False)
    for word in ("되돌림", "예산", "조각", "하세요"):
        assert word not in texts, word
    assert set(P.M44_RUBRIC) == set(P.M44_RUBRIC_NAMES) == {f"C{n}" for n in range(1, 8)}
    assert all("[" in text and "]" in text and "빈 곳:" in text for text in P.M44_RUBRIC.values())  # each criterion names the m2a section it comes from
    assert "처리 방식(모자이크 · 유지)이나 법적 결론이 무엇이어야 하는지 쓰지 않는다" in P.M44_GRADER_SYSTEM and "검색하지 않는다" in P.M44_GRADER_SYSTEM


def test_with_the_grader_a_submission_comes_back_once_is_graded_again_and_is_accepted(workspace):
    manager, case = run_case(workspace, "langchain-v1-grader")
    returns = [e for e in case.events if e["kind"] == "validator" and e.get("node") == "legal_analyst/grader"]
    assert [e["ok"] for e in returns] == [False]
    grades = [e for e in case.events if e["kind"] == "state" and e.get("channel") == "grade"]
    assert [(e["round"], e["verdict"], len(e["gaps"]), len(e["held"])) for e in grades] == [(1, "Steer", 1, 1), (2, "AllGood", 0, 0)]
    assert grades[0]["packet"]["chars"] > 0 and grades[0]["rubric"] == "m2a-rubric-v1"
    returned = [e for e in case.events if e["kind"] == "tool.result" and e.get("tool") == "finalize"]
    text = str(returned[0].get("text") or returned[0].get("summary"))
    assert "[사실관계 확보] 고정 응답: 대상별로 확인하지 않은 사실이 있음." in text and "모자이크해야" not in text
    gaps = [e for e in case.events if e["kind"] == "state" and e.get("channel") == "completion_gaps"]
    assert [e["count"] for e in gaps] == [0]
    assert any(e["kind"] == "llm" and e.get("agent") == "completion_grader" for e in case.events)
    manager.close()


def test_the_grader_is_a_scripted_stand_in_in_the_tests():
    """A model slot missing from the fixture list is called for real in the tests (design 44: the first grader test did)."""
    from privframe.core.infra.fixture import FIXTURE_SLOTS
    from privframe.core.infra.pipeline import load_catalog

    from tests.conftest import PIPELINE

    used = {slot.id for slot in load_catalog(PIPELINE).slots if {"anthropic", "openrouter"} & set(slot.adapters)}  # the slots that call a model API
    assert {"llm.grader", "llm.analyst", "llm.review_guide"} <= set(FIXTURE_SLOTS)
    assert used - set(FIXTURE_SLOTS) <= {"llm.auditor"}, used - set(FIXTURE_SLOTS)  # the auditor runs in the evaluation only


def test_the_originals_are_read_from_the_corpus_not_from_the_register_excerpt():
    """The evidence register keeps a 320-character excerpt; the grader reads the unit the analyst saw (design 44 §3.3)."""
    evidence = {"pipa#제17조": {"id": "pipa#제17조", "label": "개인정보 보호법 제17조", "text": "발췌", "opened": False}}
    text, _ = controls.evidence_text(submission(cites=["pipa#제17조"]), evidence, text_of=lambda item: "조문 전체 " + item["id"])
    assert "조문 전체 pipa#제17조" in text and "발췌" not in text
    fallback, _ = controls.evidence_text(submission(cites=["pipa#제17조"]), evidence, text_of=lambda item: "")
    assert "발췌" in fallback


# ---------- design 45: B′ (no K2) and D′ (the evidence supervisor) ----------


def test_b_prime_leaves_out_k2_and_keeps_k1_and_k3():
    asked = [question("Q1", 1, status="answered", answer="unknown")]
    record = Record([Step("search_law", True), Step("ask_user", True, 1)], asked, {"pipa#제17조": LAW})
    sub = submission(cites=["pipa#제17조"])
    assert {g.check for g in controls.check(sub, record)} == {"K1", "K2", "K3"}
    assert {g.check for g in controls.check(sub, record, skip=controls.CONTROLS["k1-k3-no-k2"])} == {"K1", "K3"}
    only_k2 = Record([Step("ask_user", True, 1), Step("search_law", True)], [question("Q1", 1)], {"pipa#제17조": LAW})
    assert [g.check for g in controls.check(sub, only_k2)] == ["K2"] and controls.check(sub, only_k2, skip=("K2",)) == []
    assert controls.CONTROLS["k1-k3"] == () and controls.CONTROLS["off"] == ()


def evidence_answer(c4: str, c5: str, c4_gaps: list[dict] = (), c5_gaps: list[dict] = ()) -> controls.EvidenceGradeOut:
    return controls.EvidenceGradeOut.model_validate({"criteria": [
        {"criterion_id": "C4", "state": c4, "basis_ko": "b4", "unverifiable_ko": "", "gaps": list(c4_gaps)},
        {"criterion_id": "C5", "state": c5, "basis_ko": "b5", "unverifiable_ko": "u5" if c5 == "확인 불가" else "", "gaps": list(c5_gaps)},
        {"criterion_id": "C1", "state": "미충족", "basis_ko": "기준 밖", "unverifiable_ko": "", "gaps": [{"what_ko": "기준 밖 빈 곳", "analyses": [], "evidence": [], "quote_ko": ""}]},
    ]})


def gap(what: str, quote: str = "", analyses: list[str] = ("A-1",), evidence: list[str] = ("pipa#제17조",)) -> dict:
    return {"what_ko": what, "analyses": list(analyses), "evidence": list(evidence), "quote_ko": quote}


def test_the_evidence_supervisor_sends_back_only_a_concrete_unmet_gap():
    sent = gap("A-1이 인용한 pipa#제17조 원문의 예외(제2항)가 검토되지 않음.", quote="정보주체의 동의를 받은 경우")
    grade = controls.read_evidence_grade(evidence_answer("미충족", "확인 불가", [sent, gap("person-1은 모자이크해야 함."), gap("사용자에게 동의 여부를 다시 물어봐야 함.")], [gap("C5 상태와 어긋나는 빈 곳")]), 1, {"chars": 10})
    assert grade.rubric == "m2a-evidence-v1" and grade.steer and [g["what"] for g in grade.gaps] == [sent["what_ko"]]
    assert [h["heldFor"] for h in grade.held] == ["directive", "asks_or_limits", "state"]
    assert [(c["id"], c["state"], c["met"]) for c in grade.criteria] == [("C4", "미충족", False), ("C5", "확인 불가", False)]  # C1 is outside the rubric
    assert grade.criteria[1]["unverifiable"] == "u5" and grade.wire()["verdict"] == "Steer"
    clean = controls.read_evidence_grade(evidence_answer("충족", "확인 불가"), 1, {})
    assert not clean.steer and clean.wire()["verdict"] == "AllGood"  # 확인 불가 alone never sends back


def test_a_gap_about_questions_or_what_is_left_is_held():
    for text in ("사용자 질문 횟수가 남아 있었음.", "추가 질문으로 확인할 수 있었음.", "질문 3회 중 1회만 씀.", "남은 검색 한도로 더 찾을 수 있었음."):
        assert controls.asks_or_limits(text), text
    for text in ("A-2가 인용한 근거가 주장을 지지하지 않음.", "Q2의 답(공개된 장소)이 적용 설명에 반영되지 않음."):
        assert not controls.asks_or_limits(text), text


def test_the_evidence_returned_text_frames_issues_to_verify_with_the_quote():
    grade = controls.read_evidence_grade(evidence_answer("미충족", "충족", [gap("예외 단서가 검토되지 않음.", quote="다만  다음 각 호의\n경우")]), 1, {})
    text = controls.evidence_returned_text(grade)
    assert text.startswith("제출이 접수되지 않음.") and "지시가 아니라 검토할 사항임" in text and "고치지 말고 그 이유를" in text
    assert "변경을 정당화하는 법적 근거와 이유" in text and "불필요한 질문 최소화는 그대로 적용됨" in text
    assert "예외 단서가 검토되지 않음." in text and "A-1, pipa#제17조" in text and '인용: "다만 다음 각 호의 경우"' in text


def test_the_re_grade_asks_only_about_the_first_gaps_and_keeps_what_is_left():
    first = [{"criterion": "C4", "what": "빈 곳 하나", "analyses": ["A-1"], "evidence": [], "quote": ""}, {"criterion": "C5", "what": "빈 곳 둘", "analyses": [], "evidence": ["pipa#제15조"], "quote": ""}, {"criterion": "C4", "what": "빈 곳 셋", "analyses": [], "evidence": [], "quote": ""}]
    text = controls.regrade_text("[묶음]", first)
    assert text.startswith("[묶음]") and "[7. 앞선 점검에서 보낸 빈 곳]" in text and "1. [" in text and "(관련 ID: A-1)" in text and "3. [" in text
    answer = controls.RegradeOut.model_validate({"items": [{"gap_no": 1, "state": "해소", "basis_ko": "b"}, {"gap_no": 2, "state": "미해소", "basis_ko": "b"}]})
    grade = controls.read_regrade(answer, 2, {}, first)
    assert [c["state"] for c in grade.criteria] == ["해소", "미해소", "답 없음"]
    assert [(g["what"], g["regrade"]) for g in grade.gaps] == [("빈 곳 둘", "미해소"), ("빈 곳 셋", "답 없음")] and grade.held == []


def test_the_evidence_texts_use_the_confirmed_terms_and_the_packet_takes_its_rubric():
    texts = json.dumps([P.M45_GRADER_SYSTEM, P.M45_GRADER_RETURNED, P.M45_GRADER_ISSUE, P.M45_REGRADE_SYSTEM, P.M45_REGRADE_GAPS], ensure_ascii=False)
    for word in ("되돌림", "예산", "조각", "하세요"):
        assert word not in texts, word
    assert set(P.M45_RUBRIC) == {"C4", "C5"} and all("미충족:" in t and "빈 곳:" not in t for t in P.M45_RUBRIC.values())
    assert P.M45_STATES == ("충족", "확인 불가", "미충족") and P.M45_REGRADE_STATES == ("해소", "미해소", "확인 불가")
    built = controls.packet("[관찰]", "- 없음", [], {}, submission(cites=[]), rubric_texts=P.M45_RUBRIC)
    assert all(f"- {cid} " in built.text for cid in P.M45_RUBRIC) and "- C1 " not in built.text and "- C7 " not in built.text


def test_with_b_prime_the_checks_send_back_k1_and_k3_only(workspace):
    manager, case = run_case(workspace, "langchain-v1-effort-high-controls-no-k2")
    checks = [e for e in case.events if e["kind"] == "validator" and e.get("node") == "legal_analyst/checks"]
    assert [e["ok"] for e in checks] == [False] and {g["check"] for g in checks[0]["gaps"]} == {"K1", "K3"}
    assert "K2" not in json.dumps([e for e in case.events if e["kind"] == "tool.result" and e.get("tool") == "finalize"], ensure_ascii=False)
    gaps = [e for e in case.events if e["kind"] == "state" and e.get("channel") == "completion_gaps"]
    assert len(gaps) == 1 and {g["check"] for g in gaps[0]["gaps"]} <= {"K1", "K3"}
    manager.close()


def test_with_the_evidence_supervisor_a_submission_comes_back_once_with_issues_and_is_re_graded(workspace):
    manager, case = run_case(workspace, "langchain-v1-effort-high-controls-evidence")
    grades = [e for e in case.events if e["kind"] == "state" and e.get("channel") == "grade"]
    assert [(e["round"], e["rubric"], e["verdict"], len(e["gaps"]), [h["heldFor"] for h in e["held"]]) for e in grades] == [(1, "m2a-evidence-v1", "Steer", 1, ["asks_or_limits"]), (2, "m2a-evidence-v1", "AllGood", 0, [])]
    assert [(c["id"], c["state"]) for c in grades[0]["criteria"]] == [("C4", "미충족"), ("C5", "확인 불가")] and grades[1]["criteria"][0]["state"] == "해소"
    returns = [e for e in case.events if e["kind"] == "validator" and e.get("node") == "legal_analyst/grader"]
    assert [e["ok"] for e in returns] == [False]  # sent back once by the supervisor (and once before by the checks)
    finals = [str(e.get("text") or e.get("summary")) for e in case.events if e["kind"] == "tool.result" and e.get("tool") == "finalize"]
    sent = [t for t in finals if "근거 감독" in t]
    assert len(sent) == 1 and "예외 단서가 검토되지 않음" in sent[0] and '인용: "고정 인용"' in sent[0] and "질문 횟수" not in sent[0]
    nodes = [e.get("node") for e in case.events if e["kind"] == "llm" and e.get("agent") == "completion_grader"]
    assert nodes == ["completion_grader/grade", "completion_grader/regrade"]
    gaps = [e for e in case.events if e["kind"] == "state" and e.get("channel") == "completion_gaps"]
    assert len(gaps) == 1 and not [g for g in gaps[0]["gaps"] if g["check"] == "grader"]
    manager.close()


def test_an_unknown_harness_option_is_refused():
    from dataclasses import replace
    from types import SimpleNamespace

    import pytest

    from privframe.core.analyst.agents import casework_m1
    from privframe.core.infra.pipeline import load_catalog, load_profile, resolve

    from tests.conftest import PIPELINE

    chosen = resolve(load_catalog(PIPELINE), load_profile(PIPELINE, "service-yolo-plate-fusion-v10-high-checks-no-k2"))

    def services(**options: str) -> SimpleNamespace:
        def part(slot: str):
            found = chosen.part(slot)
            if slot != "analyst.harness":
                return found
            return replace(found, candidate=replace(found.candidate, options={**found.candidate.options, **options}))
        return SimpleNamespace(part=part)

    casework_m1.check_supported(services())  # B′ as registered
    casework_m1.check_supported(services(grader="m2a-evidence-v1"))
    for options in ({"controls": "k2-only"}, {"grader": "m2a-rubric-v2"}):
        with pytest.raises(casework_m1.Unsupported, match="analyst.harness"):
            casework_m1.check_supported(services(**options))
