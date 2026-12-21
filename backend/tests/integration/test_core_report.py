from privframe.core.workflow.report import build_issues, build_notices, build_script, collect_citations, printable, to_html

SEGMENTS = [{"id": "S1", "start": 0.0, "end": 6.0, "label": "카페"}, {"id": "S2", "start": 6.0, "end": 10.0, "label": "메뉴"}]


def decision(**fields):
    return {"id": "D-1", "targetLabel": "인물 1", "scope": "face", "method": "mosaic", "shape": "ellipse", "ranges": [[0.0, 6.0]], "satisfies": ["REQ-1"], "rationale": "이유", **fields}


def test_script_rows_name_the_scene_a_range_starts_in_and_the_requirement_behind_it():
    plan = {"decisions": [decision(), decision(id="D-2", targetLabel="글자", scope="text", method="keep", ranges=[[6.0, 10.0]], satisfies=[], rationale="개인정보가 아님")]}
    rows = build_script(plan, [{"id": "REQ-1", "statement": "얼굴을 식별할 수 없게 처리"}], SEGMENTS)
    assert [(r.start, r.end, r.scene, r.treatment, r.basis) for r in rows] == [
        (0.0, 6.0, "카페", "얼굴 모자이크 · 타원", "얼굴을 식별할 수 없게 처리"),  # half-open: ends where the next scene starts
        (6.0, 10.0, "메뉴", "유지", "개인정보가 아님"),  # starts exactly on the cut: the second scene
    ]


def test_every_redaction_on_screen_is_a_mosaic_named_by_scope_and_shape():
    plan = {"decisions": [
        decision(id="D-1", scope="body", shape="box", ranges=[[0.0, 2.0], [7.0, 8.0]]),
        decision(id="D-2", targetLabel='명찰 "김민지"', scope="text", shape="box", ranges=[[1.0, 3.0]]),
        decision(id="D-3", targetLabel="번호판 1", scope="plate", shape="outline", ranges=[[6.5, 9.0]], satisfies=["REQ-9"], rationale="번호판 근거"),
    ]}  # fmt: skip
    rows = build_script(plan, [{"id": "REQ-1", "statement": "요건 1"}], SEGMENTS)
    assert [(r.start, r.scene, r.target, r.treatment, r.basis) for r in rows] == [
        (0.0, "카페", "인물 1", "전신 모자이크 · 사각형", "요건 1"),
        (1.0, "카페", '명찰 "김민지"', "글자 모자이크 · 사각형", "요건 1"),
        (6.5, "메뉴", "번호판 1", "번호판 모자이크 · 윤곽", "번호판 근거"),  # no known requirement behind it: the decision's own reason
        (7.0, "메뉴", "인물 1", "전신 모자이크 · 사각형", "요건 1"),
    ]


def test_notices_end_with_the_disclaimer_and_say_that_sound_is_not_processed():
    plan = {"decisions": [], "unsatisfied": []}
    plain = build_notices([], [], plan, has_audio=False)
    assert len(plain) == 1 and plain[0].startswith("이 보고서는 법률 자문이 아닙니다")
    heard = build_notices([], [], plan, has_audio=True)
    assert any("음성은 처리하지 않았습니다" in n for n in heard) and heard[-1] == plain[-1]  # the disclaimer stays last


def cited(id_, use="supports", **fields):
    return {"id": id_, "label": f"문헌 {id_}", "authority": 1 if id_.startswith("PIPA") else 2, "kind": "law" if id_.startswith("PIPA") else "prec", "use": use, **fields}


ANALYSES = [
    {"id": "A-1", "question": "동의 없는 손님의 얼굴을 공개할 수 있는가", "applicability": "not_applies", "reasoning": "공개 동의가 없다.", "dependsOnQuestions": ["Q1"],
     "citations": [cited("PIPA-17-1"), cited("PREC-1", note="공표 동의의 범위")]},
    {"id": "A-2", "question": "점원은 공개에 동의했는가", "applicability": "applies", "reasoning": "게시 동의를 받았다.", "dependsOnQuestions": ["Q2"],
     "citations": [cited("PREC-1", use="distinguished", note="동의가 없던 사안", comparison={"same": "가게 영상", "different": "이 사안은 동의가 있음"})]},
    {"id": "A-3", "question": "가게에서 휴대폰으로 촬영한 것 자체가 허용되는가", "applicability": "applies", "reasoning": "촬영 사실을 알렸다.", "citations": [cited("PIPA-25의2-1")]},
]  # fmt: skip
REQUIREMENTS = [{"id": "REQ-1", "statement": "손님 얼굴을 가린다", "targets": ["person-1"], "derivedFrom": ["A-1"], "citations": [cited("PIPA-17-1"), cited("PIPA-15-1")]}]
PLAN = {"decisions": [
    decision(id="D-1", targetLabel="손님", satisfies=["REQ-1"], citations=[]),
    decision(id="D-2", targetLabel="점원", method="keep", satisfies=[], analysisId="A-2", analysisIds=["A-2"], rationale="게시 동의", citations=[]),
], "unsatisfied": []}  # fmt: skip
QUESTIONS = [
    {"id": "Q1", "prompt": "손님에게 공개 동의를 받았나요?", "status": "answered", "answer": "no", "options": [{"value": "no", "label": "받지 않음"}]},
    {"id": "Q2", "prompt": "점원에게 공개 동의를 받았나요?", "status": "answered", "answer": "unknown", "options": []},
]  # fmt: skip


def test_a_document_used_differently_by_two_analyses_keeps_both_uses_in_the_citation_list():
    """The first copy of a document used to stand for all: a precedent one issue distinguished read as support."""
    merged = {c["id"]: c for c in collect_citations(PLAN, REQUIREMENTS, ANALYSES)}
    assert merged["PREC-1"]["uses"] == [{"by": "A-1", "use": "supports", "note": "공표 동의의 범위"}, {"by": "A-2", "use": "distinguished", "note": "동의가 없던 사안"}]
    assert not {"use", "note", "comparison"} & set(merged["PREC-1"])  # how it was used is not a property of the document
    assert merged["PIPA-17-1"]["uses"] == [{"by": "A-1", "use": "supports"}]  # the requirement citing it again adds nothing
    assert merged["PIPA-15-1"]["uses"] == [{"by": "REQ-1", "use": "supports"}]  # cited by the requirement alone


def test_each_analysis_is_an_issue_section_with_the_facts_and_decisions_resting_on_it():
    issues = {s["id"]: s for s in build_issues(ANALYSES, REQUIREMENTS, PLAN, QUESTIONS)}
    assert issues["A-1"]["decisions"] == [{"decision": "D-1", "target": "손님", "treatment": "얼굴 모자이크"}]  # through REQ-1
    assert issues["A-2"]["decisions"] == [{"decision": "D-2", "target": "점원", "treatment": "유지"}]  # through the keep
    assert issues["A-3"]["decisions"] == []  # no decision rests on it, and it is still in the report
    assert issues["A-1"]["facts"] == ["손님에게 공개 동의를 받았나요? → 받지 않음"] and issues["A-2"]["facts"] == ["점원에게 공개 동의를 받았나요? → 모름"]
    assert issues["A-2"]["citations"][0]["use"] == "distinguished"


def test_the_html_report_shows_every_issue_and_where_each_document_was_used():
    report = {"finishedAt": "2026-11-27", "elapsedSec": 1.0, "costUsd": 0.1, "output": {"filename": "out.mp4", "codec": "h264"}, "script": [], "verification": [], "history": [], "notices": [],
              "citations": collect_citations(PLAN, REQUIREMENTS, ANALYSES), "issues": build_issues(ANALYSES, REQUIREMENTS, PLAN, QUESTIONS)}  # fmt: skip
    page = to_html("가게", report, PLAN, [{**REQUIREMENTS[0], "targets": ["person-1"]}])
    assert "<summary>쟁점별 분석 " in page and "A-3 가게에서 휴대폰으로 촬영한 것 자체가 허용되는가" in page
    assert "답: 아니다" in page and "구별" in page and "다른 점: 이 사안은 동의가 있음" in page
    assert "이 판단에 직접 기댄 결정은 없습니다" in page  # A-3
    assert "A-1 뒷받침 · A-2 구별" in page  # the merged list, per document
    old = to_html("가게", {**report, "issues": []}, PLAN, [])
    assert "<summary>쟁점별 분석" not in old  # a report stored before the sections still renders


def test_a_required_mask_the_review_took_off_is_the_first_thing_the_report_says():
    rows = [
        {"decision": "D-1", "target": "인물 1", "scope": "얼굴", "recommended": "얼굴 모자이크 · 0.0~6.0초 · 법적으로 필요한 처리", "final": "유지", "necessity": "required", "changes": ["처리 모자이크 → 유지"], "by": ["사용자 검토"], "audit": [], "added": False},
        {"decision": "D-2", "target": "인물 2", "scope": "얼굴", "recommended": "유지", "final": "유지", "necessity": None, "changes": [], "by": [], "audit": [], "added": False},
    ]
    targets = [{"id": "G-1", "kind": "mask", "labels": ["인물 1"], "sections": None, "status": None, "evidence": [], "cues": [], "analyses": [], "rows": rows[:1], "reasons": ["동의 없음"], "facts": []},
               {"id": "G-2", "kind": "keep", "labels": ["인물 2"], "sections": None, "status": None, "evidence": [], "cues": [], "analyses": [], "rows": rows[1:], "reasons": ["동의함"], "facts": []}]  # fmt: skip
    plan = {"decisions": [decision(id="D-1", targetId="person-1", targetLabel="인물 1", method="keep", necessity="required"), decision(id="D-2", targetId="person-2", targetLabel="인물 2", method="keep")], "unsatisfied": []}
    report = {"finishedAt": "2026-12-11T00:00:00Z", "elapsedSec": 1.0, "costUsd": 0.1, "output": {"filename": "out.mp4", "codec": "h264"}, "script": [], "verification": [], "history": [], "notices": ["고지"], "citations": [], "targets": targets}  # fmt: skip
    page = to_html("가게", report, plan, [])
    assert "필수 모자이크 해제됨" in page and "법적으로 필요하다고 판단한 모자이크 1건을 사용자가 해제했습니다" in page
    assert page.index("사용자가 해제했습니다") < page.index("<h2>대상별 판단</h2>")  # before any detail
    assert "대상 2개 중 <span class=\"hl\">0개를 모자이크했습니다.</span>" in page and "0 / 1 적용 · 1 해제" in page
    assert "class=\"applied released\"" in page and "seg released" in page  # the card and the timeline mark it too
    assert printable(page).count("<details class=\"ap\" open>") == page.count("<details class=\"ap\">")
