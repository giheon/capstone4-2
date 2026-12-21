"""The casework structure of the Legal Analyst (core/analyst/agents/casework.py; design 21 §4–7): nothing given in advance,
no fixed order, and the conditions a submission must meet whatever the order was."""
import privframe.core.analyst.observations as observations
from types import SimpleNamespace

from tests.conftest import PIPELINE, make_clip, manager_for  # noqa: F401

from privframe.core.video.observations import understanding as views
from privframe.core.analyst.agents import analyst, casework
from privframe.core.analyst.agents.casework import ElementIn, ImpactIn, OptionIn, QuestionIn, QuestionInR2
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve

from tests.workflow.test_core_planner import seen, targets  # noqa: F401 - the made-up understanding: person-1 (face and body), a name tag, a plate

LAW = {"id": "pipa#제17조", "doc_id": "pipa", "unit_id": "제17조", "label": "개인정보 보호법 제17조", "kind": "law", "authority": 1, "text": "…", "at": None}
GUIDE = {"id": "guide#p12", "doc_id": "guide", "unit_id": "p12", "label": "안내서 12쪽", "kind": "guideline", "authority": 3, "text": "…", "at": None}
CASE = {"id": "prec-1#판례내용@40", "doc_id": "prec-1", "unit_id": "판례내용", "label": "대법원 2020다1 이유 2.", "kind": "prec", "authority": 2, "text": "…", "at": 40}
PARAGRAPH = "원심은 촬영이 위법하지 않다고 보았다. 그러나 공개된 장소라는 사정만으로 촬영이 정당화되지 않는다."


def deps_for(seen, targets, *, search=True, questions=True, rounds=3, rules="r2"):  # noqa: F811
    chosen = resolve(load_catalog(PIPELINE), load_profile(PIPELINE, "baseline-v2"), {"agent.questions": "enabled" if questions else "disabled", "analyst.rules": rules})
    index = SimpleNamespace(chunk_at=lambda doc, unit, at: SimpleNamespace(lead="", text=PARAGRAPH) if doc == "prec-1" else None)
    services = SimpleNamespace(param=lambda name, default: {"analyst.max_question_rounds": rounds}.get(name, default), part=chosen.part, index=lambda: index, store=SimpleNamespace(load_document=lambda doc: None))
    return analyst.AnalystDeps(services=services, understanding=seen, asset=None, vision=None, targets=targets, times=[0.0], search=search)


def question(key: str, effects: dict[str, list[tuple[str, str]]], *, cited=(), targets_=("person-1",)) -> QuestionIn:
    return QuestionIn(
        fact_key=key, fact_label_ko=key, prompt_ko=f"{key}?", why_ko="이유", evidence_ids=list(cited), targets=list(targets_),
        options=[OptionIn(value=v, label=v) for v in effects if v != "unknown"],
        impact=[ImpactIn(option=v, requirements=[ElementIn(target=t, scope=s) for t, s in elements], effect_ko=v) for v, elements in effects.items()],
    )  # fmt: skip


def test_the_instructions_name_no_fixed_order_and_nothing_that_was_given_in_advance():
    grounded = casework.system_prompt(search=True, question_rounds=3)
    for gone in ("시드", "checklist", "참고 패턴", "권장 순서", "사실 키"):
        assert gone not in grounded
    assert "질문 묶음은 3번까지" in grounded and "첫 묶음에서만 4개까지" in grounded and "[판결 · 결정을 근거로 쓸 때]" in grounded
    # without retrieval nothing is said about evidence ids or reading judgments, instead of saying it and taking it back in a note
    bare = casework.system_prompt(search=False, question_rounds=3)
    assert "이 실행에는 검색과 열람이 없습니다" in bare and "받은 자료뿐" not in bare and "판결 · 결정을 근거로" not in bare
    assert len(grounded) < 2700  # about the length of the instructions it replaces (2,391)


def test_a_question_reaches_the_user_only_when_its_answers_lead_to_different_requirements(seen, targets):  # noqa: F811
    deps = deps_for(seen, targets)
    state = {"evidence": {LAW["id"]: LAW}, "questions": []}
    asked = [
        question("person-1.consent", {"yes": [], "no": [("person-1", "face")]}),  # who is covered changes
        question("person-1.known_to_viewers", {"yes": [("person-1", "body")], "no": [("person-1", "face")]}),  # covered either way: the range changes
        question("upload.title", {"a": [("person-1", "face")], "b": [("person-1", "face")]}),  # nothing changes
        question("person-1.role", {"staff": [], "guest": [("person-9", "face")]}),  # an effect on a target that does not exist
        question("plate-1.owner", {"company": []}),  # one option
        question("person-1.consent", {"yes": [], "no": [("person-1", "face")]}),  # asked twice
    ]
    keep, removed = casework.gate(asked, state, deps)
    assert [q.fact_key for q in keep] == ["person-1.consent", "person-1.known_to_viewers"]
    assert keep[1].impact[0].elements == [{"target": "person-1", "scope": "body", "ranges": []}]
    reasons = {q.fact_key: q.removed_reason for q in removed}
    assert "요건(대상 · 범위 · 구간)이 같습니다" in reasons["upload.title"] and "맞지 않습니다" in reasons["person-1.role"] and "둘 이상" in reasons["plate-1.owner"]
    assert removed[-1].removed_reason == "이미 물은 질문입니다."


def test_questions_without_an_authority_are_for_the_first_batch_only_and_four_at_most(seen, targets):  # noqa: F811
    deps = deps_for(seen, targets)
    effects = {"yes": [], "no": [("person-1", "face")]}
    first = [question(f"f{i}", effects) for i in range(5)] + [question("cited", effects, cited=[LAW["id"]])]
    keep, removed = casework.gate(first, {"evidence": {LAW["id"]: LAW}, "questions": []}, deps)
    assert [q.fact_key for q in keep] == ["f0", "f1", "f2", "f3", "cited"] and "4개까지" in removed[0].removed_reason
    earlier = [q.wire() for q in keep]
    later, dropped = casework.gate([question("late", effects), question("late.cited", effects, cited=[LAW["id"]])], {"evidence": {LAW["id"]: LAW}, "questions": earlier}, deps)
    assert [q.fact_key for q in later] == ["late.cited"] and later[0].round == 2 and "근거(evidence_ids)가 있어야" in dropped[0].removed_reason
    third = [{**q.wire(), "round": 3} for q in later]
    assert casework.gate([question("more", effects, cited=[LAW["id"]])], {"evidence": {LAW["id"]: LAW}, "questions": [*earlier, *third]}, deps)[0] == []  # three batches


def context(key: str, effects: dict[str, str], **extra) -> QuestionInR2:
    """A question about the context every judgment rests on (rules r2): no option changes the requirement."""
    return QuestionInR2(
        fact_key=key, fact_label_ko=key, prompt_ko=f"{key}?", why_ko="이유", options=[OptionIn(value=v, label=v) for v in effects],
        impact=[ImpactIn(option=v, requirements=[], effect_ko=effect) for v, effect in effects.items()], context_only=True, **extra,
    )  # fmt: skip


def test_one_context_question_of_the_first_batch_reaches_the_user_under_rules_r2(seen, targets):  # noqa: F811
    purpose = {"post": "게시라면 찍힌 사람마다 동의를 따진다", "deliver": "특정인에게 준다면 받는 사람이 누구인지 따진다"}
    asked = [
        context("purpose.use", purpose),
        context("purpose.recorder", {"me": "직접 찍었다면 촬영 목적을 따진다", "other": "남이 찍었다면 받은 경위를 따진다"}),  # a second one
        context("purpose.audience", {"a": "같은 말", "b": "같은 말"}),  # says no difference at all
        question("upload.title", {"a": [("person-1", "face")], "b": [("person-1", "face")]}),  # not marked: still a question with nothing to decide
    ]
    keep, removed = casework.gate(asked, {"evidence": {}, "questions": [], "facts": []}, deps_for(seen, targets))
    assert [(q.fact_key, q.context_only) for q in keep] == [("purpose.use", True)]
    reasons = {q.fact_key: q.removed_reason for q in removed}
    assert reasons == {
        "purpose.recorder": "요건이 같은 맥락 질문은 첫 묶음에서 하나만 할 수 있습니다.",
        "purpose.audience": "요건이 같은 맥락 질문은 첫 묶음에서 하나만 할 수 있습니다.",
        "upload.title": "어느 답이든 요건(대상 · 범위 · 구간)이 같습니다.",
    }
    # not in a later batch, never for a fact already answered, and a marked question that does change the requirement is an ordinary one
    later = {"evidence": {}, "questions": [{"factKey": "x", "status": "answered", "round": 1}], "facts": []}
    assert casework.gate([context("purpose.use", purpose)], later, deps_for(seen, targets))[1][0].removed_reason == "요건이 같은 맥락 질문은 첫 묶음에서 하나만 할 수 있습니다."
    answered = {"evidence": {}, "questions": [], "facts": [{"key": "purpose.use", "value": "post"}]}
    assert casework.gate([context("purpose.use", purpose)], answered, deps_for(seen, targets))[1][0].removed_reason == "이미 답을 받은 사실입니다."
    effects = [ImpactIn(option="yes", requirements=[], effect_ko="남긴다"), ImpactIn(option="no", requirements=[ElementIn(target="person-1", scope="face")], effect_ko="가린다")]
    real = QuestionInR2(fact_key="person-1.consent", fact_label_ko="동의", prompt_ko="?", why_ko="이유", options=[OptionIn(value="yes", label="예"), OptionIn(value="no", label="아니오")], impact=effects, context_only=True)
    assert [(q.fact_key, q.context_only) for q in casework.gate([real, context("purpose.use", purpose)], {"evidence": {}, "questions": []}, deps_for(seen, targets))[0]] == [("person-1.consent", False), ("purpose.use", True)]


def test_rules_r1_stay_as_measured(seen, targets):  # noqa: F811
    deps = deps_for(seen, targets, rules="r1")
    keep, removed = casework.gate([context("purpose.use", {"post": "게시", "deliver": "전달"})], {"evidence": {}, "questions": []}, deps)
    assert keep == [] and removed[0].removed_reason == "어느 답이든 요건(대상 · 범위 · 구간)이 같습니다."
    from langchain_core.utils.function_calling import convert_to_openai_tool

    def asking(d):
        return str(convert_to_openai_tool(next(t for t in casework.build_tools(d) if t.name == "ask_user")))

    assert "context_only" not in asking(deps) and "context_only" in asking(deps_for(seen, targets))
    r1, r2 = (casework.system_prompt(search=True, question_rounds=3, rules=rules) for rules in ("r1", "r2"))
    assert "[답을 받은 뒤]" not in r1 and "[답을 받은 뒤]" in r2 and "검출이 맞는지 불확실" in r2 and "어떤 순서" not in r2


def test_answers_followed_by_no_search_are_mentioned_once_and_only_under_rules_r2(seen, targets):  # noqa: F811
    from langchain_core.messages import AIMessage, ToolMessage

    questions = [{"id": "Q1", "status": "answered", "answer": "yes", "round": 1, "impact": []}, {"id": "Q2", "status": "answered", "answer": "no", "round": 2, "impact": []}]
    answers = ToolMessage(casework.prompts.SINGLE_R2_ANSWERS.format(lines="- Q2 …"), name="ask_user", tool_call_id="c2")
    then = [AIMessage("", tool_calls=[{"name": "search_law", "args": {}, "id": "s1"}]), ToolMessage("사용자 답변:\n- Q1 …", name="ask_user", tool_call_id="c1"), AIMessage("", tool_calls=[{"name": "ask_user", "args": {}, "id": "c2"}]), answers]
    handled = submission(analyses=[{**submission()["analyses"][0], "depends_on_questions": ["Q1", "Q2"]}, submission()["analyses"][1]])
    state = {"evidence": {}, "questions": questions, "messages": then}
    said = casework.notices(handled, state, deps_for(seen, targets))
    assert said == ["마지막 답(Q2)을 받은 뒤 다시 찾거나 열어 본 근거가 없습니다. 그 답이 쟁점이나 판단의 전제를 바꾸지 않았다면 그대로 제출해도 됩니다. 바꿨다면 바뀐 쟁점으로 찾아 읽은 뒤 판단하세요."]
    read = {**state, "messages": [*then, AIMessage("", tool_calls=[{"name": "get_document", "args": {}, "id": "g1"}])]}
    assert casework.notices(handled, read, deps_for(seen, targets)) == []
    assert casework.notices(handled, state, deps_for(seen, targets, rules="r1")) == []
    assert casework.notices(handled, state, deps_for(seen, targets, search=False)) == []


def test_a_context_question_is_not_held_to_a_requirement_it_did_not_declare():
    questions = [{"id": "Q1", "status": "answered", "answer": "post", "contextOnly": True, "impact": [{"option": "post", "elements": []}, {"option": "deliver", "elements": []}]}]
    assert casework.consistency(questions, [{"targets": ["person-1"], "scope": "face"}]) == []


def submission(**changes):
    base = {
        "analyses": [
            {"id": "A-1", "question_of_law": "동의 없는 제3자의 얼굴", "applicability": "applies", "reasoning_ko": "동의가 없다.", "authorities": [{"evidence_id": LAW["id"], "use": "supports", "note_ko": ""}],
             "affected_targets": ["person-1", "text-1"], "depends_on_questions": [], "conservative_assumption": None},
            {"id": "A-2", "question_of_law": "번호판", "applicability": "not_applies", "reasoning_ko": "법인 차량이다.", "authorities": [{"evidence_id": LAW["id"], "use": "supports", "note_ko": ""}],
             "affected_targets": ["plate-1"], "depends_on_questions": [], "conservative_assumption": None},
        ],
        "requirements": [
            {"id": "REQ-1", "statement_ko": "얼굴을 가린다", "targets": ["person-1"], "scope": "face", "time_ranges": None, "derived_from_analysis_ids": ["A-1"], "cues": [], "evidence_ids": []},
            {"id": "REQ-2", "statement_ko": "명찰을 가린다", "targets": ["text-1"], "scope": "text", "time_ranges": None, "derived_from_analysis_ids": ["A-1"], "cues": [], "evidence_ids": []},
        ],
        "unresolved": [],
    }  # fmt: skip
    return {**base, **changes}


def test_a_submission_must_account_for_every_target_and_rest_on_a_norm(seen, targets):  # noqa: F811
    deps = deps_for(seen, targets)
    state = {"evidence": {LAW["id"]: LAW, GUIDE["id"]: GUIDE}, "messages": [], "questions": []}
    assert casework.validate(submission(), state, deps) == []
    # a target nothing accounts for (the plate), a conclusion resting on a guide alone, an id that was never received
    gaps = submission(analyses=[{**submission()["analyses"][0], "authorities": [{"evidence_id": GUIDE["id"], "use": "supports"}, {"evidence_id": "pipa#제99조", "use": "supports"}]}])
    issues = casework.validate(gaps, state, deps)
    assert any("다뤄지지 않은 대상" in i and "plate-1" in i for i in issues) and any("규범(법령 · 고시) 근거가 하나 이상" in i for i in issues) and any("받지 않은 근거 ID ['pipa#제99조']" in i for i in issues)
    # a contrary authority is not what a conclusion rests on
    contrary = submission(analyses=[{**submission()["analyses"][0], "authorities": [{"evidence_id": LAW["id"], "use": "contrary"}]}, submission()["analyses"][1]])
    assert any("규범" in i for i in casework.validate(contrary, state, deps))
    # "uncertain" does not leave a person as they are: without a requirement or a not_applies analysis the target is open
    # (measured runs left five people uncovered under "uncertain, assumed internal use")
    unsure = {**submission()["analyses"][0], "applicability": "uncertain", "conservative_assumption": "내부용으로만 쓴다고 가정"}
    open_ = casework.validate(submission(analyses=[unsure, submission()["analyses"][1]], requirements=[]), state, deps)
    assert any("가리는 요건도, 그대로 두는 분석(not_applies)도 없는 대상" in i and "person-1, text-1" in i for i in open_) and not any("다뤄지지 않은" in i for i in open_)
    assert casework.validate(submission(analyses=[unsure, submission()["analyses"][1]]), state, deps) == []  # uncertain with requirements: the conservative way
    # a requirement about a target its analysis does not cover
    stray = submission(requirements=[{**submission()["requirements"][0], "targets": ["plate-1"], "scope": "plate"}])
    assert any("affected_targets에 없습니다" in i for i in casework.validate(stray, state, deps))
    # without retrieval there is nothing to cite
    assert casework.validate(submission(analyses=[{**a, "authorities": []} for a in submission()["analyses"]]), state, deps_for(seen, targets, search=False)) == []


def test_covering_a_visible_face_whole_needs_a_cue_or_an_authority(seen, targets):  # noqa: F811
    deps = deps_for(seen, targets)
    state = {"evidence": {LAW["id"]: LAW}, "messages": [], "questions": []}
    whole = lambda **more: submission(requirements=[{**submission()["requirements"][0], "scope": "body", **more}, submission()["requirements"][1]])  # noqa: E731
    assert any("몸 전체로 가리려면" in i for i in casework.validate(whole(), state, deps))
    assert casework.validate(whole(cues=["팔의 문신"]), state, deps) == [] and casework.validate(whole(evidence_ids=[LAW["id"]]), state, deps) == []


def test_a_judgment_is_used_with_a_comparison_a_quote_that_is_there_and_after_it_was_opened(seen, targets):  # noqa: F811
    from langchain_core.messages import ToolMessage

    deps = deps_for(seen, targets)
    evidence = {LAW["id"]: LAW, CASE["id"]: CASE}
    comparison = {"issue_ko": "공개된 장소의 촬영", "holding_ko": "정당화되지 않는다", "material_facts_ko": "동의 없는 촬영", "same_ko": "동의 없음", "different_ko": "촬영 목적", "quote": "공개된 장소라는 사정만으로 촬영이 정당화되지 않는다"}
    with_case = lambda **authority: submission(analyses=[{**submission()["analyses"][0], "authorities": [{"evidence_id": LAW["id"], "use": "supports"}, {"evidence_id": CASE["id"], "use": "supports", **authority}]}, submission()["analyses"][1]])  # noqa: E731
    closed = {"evidence": evidence, "messages": [], "questions": []}
    opened = {**closed, "messages": [ToolMessage("…", name="get_document", tool_call_id="t1", additional_kwargs={"doc": "prec-1"})]}
    assert any("비교 기록" in i for i in casework.validate(with_case(), opened, deps))
    assert any("인용문이 그 단락에 없습니다" in i for i in casework.validate(with_case(comparison={**comparison, "quote": "촬영은 언제나 정당화된다"}), opened, deps))
    assert any("먼저 그 단락을 열어" in i for i in casework.validate(with_case(comparison=comparison), closed, deps))
    assert casework.validate(with_case(comparison=comparison), opened, deps) == []
    # distinguished: still compared and quoted, but it need not have been opened to be set aside
    assert casework.validate(with_case(use="distinguished", comparison=comparison), closed, deps) == []
    assert casework.quoted("공개된  장소라는\n사정만으로", "공개된 장소라는 사정만으로") and not casework.quoted(PARAGRAPH, "정당화")  # spacing is ignored; a word is not a quote


def test_what_a_question_said_and_what_the_conclusion_does_are_compared_per_target():
    questions = [
        {"id": "Q1", "status": "answered", "answer": "no", "impact": [{"option": "yes", "elements": []}, {"option": "no", "elements": [{"target": "person-1", "scope": "face"}]}]},
        {"id": "Q2", "status": "answered", "answer": "yes", "impact": [{"option": "yes", "elements": [{"target": "person-2", "scope": "body"}]}, {"option": "no", "elements": [{"target": "person-2", "scope": "face"}]}]},
        {"id": "Q3", "status": "answered", "answer": "unknown", "impact": [{"option": "a", "elements": []}, {"option": "b", "elements": [{"target": "person-3", "scope": "face"}]}]},  # "모름" was not given an effect
        {"id": "Q4", "status": "removed", "answer": None, "impact": [{"option": "a", "elements": []}]},
        {"id": "Q5", "status": "answered", "answer": "public", "impact": [{"option": "public", "effect": "가린다"}]},  # the baseline's questions say it in words only
    ]
    rows = casework.consistency(questions, [{"targets": ["person-1"], "scope": "face"}, {"targets": ["person-2"], "scope": "face"}])
    assert rows == [
        {"question": "Q1", "target": "person-1", "expected": ["face"], "actual": ["face"], "match": True},
        {"question": "Q2", "target": "person-2", "expected": ["body"], "actual": ["face"], "match": False},
    ]


def test_notices_are_about_what_the_run_has_in_front_of_it_and_are_said_once(seen, targets):  # noqa: F811
    marked = [{**t, "cueItems": [{"kind": "mark", "description": "왼팔의 큰 문신", "distinctive": "yes", "source": "vlm", "cover": "body"}]} if t["id"] == "person-1" else t for t in targets]
    seen.segments = [SimpleNamespace(description={"minors_present": True})]
    deps = deps_for(seen, marked)
    questions = [{"id": "Q1", "status": "answered", "answer": "no", "impact": [{"option": "no", "elements": [{"target": "person-1", "scope": "body"}]}, {"option": "yes", "elements": []}]}]
    said = casework.notices(submission(), {"evidence": {}, "questions": questions}, deps)
    assert len(said) == 4 and "미성년자" in said[0] and "왼팔의 큰 문신" in said[1] and "Q1" in said[2] and "'몸 전체'" in said[3] and "'얼굴'" in said[3]
    handled = submission(analyses=[{**submission()["analyses"][0], "reasoning_ko": "미성년자로 보이는 사람이 있고, 왼팔의 큰 문신은 얼굴을 가려도 남는다.", "depends_on_questions": ["Q1"]}, submission()["analyses"][1]],
                         requirements=[{**submission()["requirements"][0], "scope": "body", "cues": ["왼팔의 큰 문신"]}, submission()["requirements"][1]])  # fmt: skip
    assert casework.notices(handled, {"evidence": {}, "questions": questions}, deps) == []


def test_a_submission_that_could_not_be_fixed_is_made_safe(seen, targets):  # noqa: F811
    deps = deps_for(seen, targets)
    broken = submission(analyses=[{**submission()["analyses"][0], "authorities": [{"evidence_id": "nowhere#1", "use": "supports"}], "affected_targets": ["person-1"]}], requirements=[submission()["requirements"][0]])
    safe = casework.sanitize(broken, {"evidence": {LAW["id"]: LAW}}, deps, ["고치지 못한 문제"])
    assert safe["analyses"][0]["applicability"] == "uncertain" and safe["analyses"][0]["authorities"] == []
    # the name tag and the plate, which nothing accounted for, are covered and marked as uncertain
    assert [(r["targets"], r["scope"]) for r in safe["requirements"]] == [(["person-1"], "face"), (["text-1"], "text"), (["plate-1"], "plate")]
    assert safe["analyses"][-1]["id"] == "A-0" and safe["unresolved"][-1]["item"].startswith("검증에서 고치지 못한 사항")
    # a target an uncertain analysis mentions without covering it is covered too
    unsure = casework.sanitize(submission(analyses=[{**submission()["analyses"][0], "applicability": "uncertain", "conservative_assumption": "가정"}, submission()["analyses"][1]], requirements=[]), {"evidence": {LAW["id"]: LAW}}, deps, [])
    assert [(r["targets"], r["scope"]) for r in unsure["requirements"]] == [(["person-1"], "face"), (["text-1"], "text")]


def test_the_observation_says_what_was_measured_what_was_estimated_and_how_each_cue_can_be_covered(seen):  # noqa: F811
    person = seen.persons[0]
    person.attributes = {
        "depiction": "present", "age_band": "adult", "position_ko": "화면 왼쪽, 계산대 바깥쪽에 서 있다", "description_ko": "흰 티셔츠를 입은 사람",
        "appearance": [{"kind": "clothing", "description": "흰 티셔츠", "distinctive": "no"}, {"kind": "mark", "description": "왼팔의 큰 문신", "distinctive": "yes"}], "role_cues": ["장바구니를 들고 있음"],
    }  # fmt: skip
    wires = [t.wire() for t in views.build_targets(seen)]
    first = wires[0]
    assert first["cues"] == ["몸의 표시: 왼팔의 큰 문신"]  # what is listed as a cue is what may stand out
    assert [(i["description"], i["source"], i["cover"]) for i in first["cueItems"]] == [("흰 티셔츠", "vlm", "body"), ("왼팔의 큰 문신", "vlm", "body"), ('"김민지"', "ocr", "text-1")]
    text = observations.observation_text_v1(seen, wires, 10.0)
    assert text.startswith("[관찰] 측정 = 검출 · 추적 결과, 추정 = 영상 모델의 설명")
    assert "측정: 얼굴이 보이는 구간 00:00.0–00:10.0" in text and "추정: 그 자리에 있는 사람 · 성인으로 보임 · 흰 티셔츠를 입은 사람 · 화면 왼쪽, 계산대 바깥쪽에 서 있다" in text
    assert '몸의 표시 왼팔의 큰 문신(눈에 띔: 예)' in text and '글자 "김민지"(눈에 띔: 불확실, 가리는 방법: text-1)' in text and "역할 단서: 장바구니를 들고 있음" in text
    assert "가릴 수 있는 방법: 얼굴 · 몸 전체" in text and "가릴 수 있는 방법: 없음(추적된 영역이 없다)" in text  # person-2 was grouped but never tracked
    assert "검출 신뢰도 0.90" in text


def test_a_case_runs_in_the_casework_structure_from_the_question_to_the_plan(workspace):
    settings, clip = workspace
    manager = manager_for(settings)
    case = manager.create(clip, "clip.mp4", overrides={"analyst.structure": "single", "analyst.rules": "r2"})
    assert manager.wait(case, 120) == "AWAITING_ANSWERS"
    asked = next(q for q in case.detail["questions"] if q["status"] == "pending")
    assert asked["impact"][0]["elements"] == [{"target": "person-1", "scope": "face", "ranges": []}] and asked["impact"][1]["elements"] == []
    told = [e for e in case.events if e["kind"] == "message"]
    system = next(e for e in told if e["role"] == "system")["text"]
    assert system.startswith("당신은 영상 비식별화 서비스의 법률 분석가입니다.") and "시드" not in system
    assert not any(e["kind"] == "state" and e.get("channel") == "seed_bundle" for e in case.events)  # nothing is loaded in advance
    manager.resume(case, "questions", {asked["id"]: "public"}, "Q1=public")
    assert manager.wait(case, 120) == "AWAITING_REVIEW"
    detail = case.detail
    assert [(a["applicability"], a["dependsOn"], a["dependsOnQuestions"]) for a in detail["analyses"]] == [("applies", ["purpose.publication_scope"], ["Q1"])]
    assert all(c["use"] == "supports" and c["id"].startswith("pipa#") for a in detail["analyses"] for c in a["citations"])
    assert {r["scope"] for r in detail["requirements"]} == {"face", "text"}
    assert casework.consistency(detail["questions"], detail["requirements"]) == [{"question": "Q1", "target": "person-1", "expected": ["face"], "actual": ["face"], "match": True}]
    tools = {e["tool"] for e in case.events if e["kind"] == "tool.call"}
    assert tools == {"search_law", "ask_user", "finalize"}


def test_the_baseline_structure_still_runs_as_it_was_measured(workspace):
    """The structure and the result format the baseline was measured with stay selectable (configs/eval/conditions.yaml),
    so the same condition can be run again whatever the profiles' defaults become."""
    settings, clip = workspace
    manager = manager_for(settings)
    case = manager.create(clip, "clip.mp4", overrides={"analyst.structure": "baseline", "analyst.rules": "r2", "rag.results": "excerpt-v0", "vlm.prompts": "v0"})
    assert manager.wait(case, 120) == "AWAITING_ANSWERS"
    system = next(e for e in case.events if e["kind"] == "message" and e["role"] == "system")["text"]
    assert system == analyst.system_prompt("excerpt-v0") and "search_law(query, kinds)" in system and "finalize 작성 규칙" in system
    brief = next(e["text"] for e in case.events if e["kind"] == "message" and e["role"] == "user")
    assert "[사실 키 참고 어휘]" in brief and "[시드 문서]" in brief and "검색 12회" in brief and not brief.startswith("[관찰]")
    assert any(e["kind"] == "state" and e.get("channel") == "seed_bundle" for e in case.events)
    asked = next(q for q in case.detail["questions"] if q["status"] == "pending")
    assert "elements" not in asked["impact"][0]


def test_the_measured_conditions_name_every_part_and_resolve_to_what_was_measured():
    import yaml

    from privframe.core.rag.retrieval import RetrievalSpec
    from privframe.harness.evalset import CONDITIONS, load_condition

    catalog = load_catalog(PIPELINE)
    names = list(yaml.safe_load(CONDITIONS.read_text(encoding="utf-8"))["conditions"])
    assert {"base-seed", "base-noseed", "base-norag", "evid-noseed"} <= set(names)
    for name in names:
        condition = load_condition(name)
        assert set(condition["selections"]) == {slot.id for slot in catalog.slots}, name  # no part is left to a profile's default
        assert all(catalog.slot(slot).candidate(choice) is not None for slot, choice in condition["selections"].items()), name
    base = resolve(catalog, load_profile(PIPELINE, "claude-api"), load_condition("base-seed")["selections"], load_condition("base-seed")["params"])
    spec = RetrievalSpec.from_profile(base)
    assert (spec.corpus, spec.chunking, base.part("rag.results").candidate.id, base.part("analyst.structure").candidate.id, base.part("vlm.prompts").candidate.id, base.params["analyst.max_question_rounds"]) == ("first-13", "article-prefix", "excerpt-v0", "baseline", "v0", 2)
    wide = resolve(catalog, load_profile(PIPELINE, "claude-api"), load_condition("evid-noseed")["selections"])
    assert (RetrievalSpec.from_profile(wide).corpus, wide.part("rag.results").candidate.id, wide.part("analyst.structure").candidate.id, wide.part("rag.seed").candidate.id) == ("service-v1", "structured", "baseline", "disabled")



# ---------- rules r3: the two layers (design 26) ----------


def r3_submission(**changes):
    """Analyses that answer legal questions of the case, the conclusion per target apart: the person and the tag are
    covered, the plate is kept on the strength of an analysis that answers "no" to "is this plate personal data"."""
    base = {
        "analyses": [
            {"id": "A-1", "question_of_law": "촬영 자체가 허용되는가", "applicability": "applies", "reasoning_ko": "촬영 사실을 표시했다.", "authorities": [{"evidence_id": LAW["id"], "use": "supports", "note_ko": ""}],
             "affected_targets": [], "depends_on_questions": [], "conservative_assumption": None},
            {"id": "A-2", "question_of_law": "안내문을 보고 거부하지 않은 것이 게시 동의인가", "applicability": "not_applies", "reasoning_ko": "침묵은 동의가 아니다.", "authorities": [{"evidence_id": LAW["id"], "use": "supports", "note_ko": ""}],
             "affected_targets": ["person-1", "text-1"], "depends_on_questions": [], "conservative_assumption": None},
            {"id": "A-3", "question_of_law": "이 번호판이 개인정보인가", "applicability": "not_applies", "reasoning_ko": "법인 차량이다.", "authorities": [{"evidence_id": LAW["id"], "use": "supports", "note_ko": ""}],
             "affected_targets": ["plate-1"], "depends_on_questions": [], "conservative_assumption": None},
        ],
        "requirements": [
            {"id": "REQ-1", "statement_ko": "동의가 없어 얼굴을 가린다", "targets": ["person-1"], "scope": "face", "time_ranges": None, "derived_from_analysis_ids": ["A-2"], "cues": [], "evidence_ids": []},
            {"id": "REQ-2", "statement_ko": "명찰을 가린다", "targets": ["text-1"], "scope": "text", "time_ranges": None, "derived_from_analysis_ids": ["A-2"], "cues": [], "evidence_ids": []},
        ],
        "keeps": [{"target": "plate-1", "analysis_ids": ["A-3"], "reason_ko": "법인 차량의 번호판이라 그대로 둔다."}],
        "unresolved": [],
    }  # fmt: skip
    return {**base, **changes}


def test_rules_r3_check_the_issue_layer_and_the_application_layer_apart(seen, targets):  # noqa: F811
    deps = deps_for(seen, targets, rules="r3")
    state = {"evidence": {LAW["id"]: LAW}, "messages": [], "questions": []}
    # an analysis about no target, a requirement resting on a not_applies answer ("silence is not consent"): both fine under r3
    assert casework.validate(r3_submission(), state, deps) == []
    assert any("not_applies 분석만으로는" in i for i in casework.validate(r3_submission(), state, deps_for(seen, targets, rules="r2")))  # r2 reads not_applies as "leave as it is"
    first, second, third = r3_submission()["analyses"]
    # the plate is in no requirement and no keep
    assert any("가리는 요건도, 그대로 두는 keeps도 없는 대상" in i and "plate-1" in i for i in casework.validate(r3_submission(keeps=[]), state, deps))
    # a keep resting on an analysis that does not name the target, on an unknown one, on uncertain ones only, without a reason
    stray = casework.validate(r3_submission(keeps=[{"target": "plate-1", "analysis_ids": ["A-1"], "reason_ko": "이유"}]), state, deps)
    assert any("affected_targets에 없습니다" in i for i in stray)
    assert any("없는 분석을 가리킵니다" in i for i in casework.validate(r3_submission(keeps=[{"target": "plate-1", "analysis_ids": ["A-9"], "reason_ko": "이유"}]), state, deps))
    unsure = {**third, "applicability": "uncertain", "conservative_assumption": "모름"}
    assert any("불확실(uncertain)한 분석만으로는" in i for i in casework.validate(r3_submission(analyses=[first, second, unsure]), state, deps))
    assert any("reason_ko" in i for i in casework.validate(r3_submission(keeps=[{"target": "plate-1", "analysis_ids": ["A-3"], "reason_ko": " "}]), state, deps))
    # a target both covered and kept, a keep of an unknown target
    both = r3_submission(keeps=[*r3_submission()["keeps"], {"target": "person-1", "analysis_ids": ["A-2"], "reason_ko": "이유"}])
    assert any("요건으로 가리면서 keeps에도 둔 대상" in i and "person-1" in i for i in casework.validate(both, state, deps))
    assert any("없는 대상 ID 'person-9'" in i for i in casework.validate(r3_submission(keeps=[*r3_submission()["keeps"], {"target": "person-9", "analysis_ids": ["A-2"], "reason_ko": "이유"}]), state, deps))
    # what stays: an answer needs a norm, a requirement's target must be its analysis's
    assert any("규범(법령 · 고시) 근거" in i for i in casework.validate(r3_submission(analyses=[{**first, "authorities": []}, second, third]), state, deps))
    assert any("affected_targets에 없습니다" in i for i in casework.validate(r3_submission(requirements=[{**r3_submission()["requirements"][0], "derived_from_analysis_ids": ["A-1"]}, r3_submission()["requirements"][1]]), state, deps))


def test_rules_r3_tools_take_keeps_and_an_issue_and_the_instructions_say_so(seen, targets):  # noqa: F811
    from privframe.core.analyst import prompts

    tools = {t.name: t for t in casework.build_tools(deps_for(seen, targets, rules="r3"))}
    assert "keeps" in tools["finalize"].args and "issue" in tools["search_law"].args and "queries" in tools["search_law"].args
    from langchain_core.utils.function_calling import convert_to_openai_tool

    given = convert_to_openai_tool(tools["finalize"])["function"]["parameters"]["properties"]  # what the model receives
    assert given["analyses"]["items"]["properties"]["affected_targets"]["description"].startswith("이 분석의 결론이 닿는 대상 ID")
    keeps = next(v for v in given["keeps"].get("anyOf", [given["keeps"]]) if v.get("type") == "array")  # optional: an array or null
    assert set(keeps["items"]["properties"]) == {"target", "analysis_ids", "reason_ko"}
    r2_tools = {t.name: t for t in casework.build_tools(deps_for(seen, targets, rules="r2"))}
    assert "keeps" not in r2_tools["finalize"].args and "issue" not in r2_tools["search_law"].args  # r2 as measured
    r3 = prompts.single_system_prompt(search=True, question_rounds=3, free_questions=4, rules="r3")
    r2 = prompts.single_system_prompt(search=True, question_rounds=3, free_questions=4, rules="r2")
    assert "[분석의 단위]" in r3 and "유지(keeps)" in r3 and "[분석의 단위]" not in r2
    assert casework.AnalysisInR3.model_fields["applicability"].description.startswith("그 질문에 대한 이 사안의 답")
    assert casework.rules_of(deps_for(seen, targets, rules="r3")) == "r3"


def test_rules_r3_a_submission_that_could_not_be_fixed_keeps_only_the_keeps_that_stand(seen, targets):  # noqa: F811
    deps = deps_for(seen, targets, rules="r3")
    weak = r3_submission(keeps=[{"target": "plate-1", "analysis_ids": ["A-1"], "reason_ko": "이유"}])  # A-1 does not name the plate
    safe = casework.sanitize(weak, {"evidence": {LAW["id"]: LAW}}, deps, ["고치지 못한 문제"])
    assert safe["keeps"] == [] and [(r["targets"], r["scope"]) for r in safe["requirements"]][-1] == (["plate-1"], "plate")
    good = casework.sanitize(r3_submission(), {"evidence": {LAW["id"]: LAW}}, deps, [])
    assert [k["target"] for k in good["keeps"]] == ["plate-1"] and not any(r["id"].startswith("REQ-U") for r in good["requirements"])
    assert "keeps" not in casework.sanitize(submission(), {"evidence": {LAW["id"]: LAW}}, deps_for(seen, targets), [])  # r2 has none


def test_a_case_runs_under_rules_r3_with_keeps_an_issue_per_search_and_the_rule_plan(workspace):
    settings, clip = workspace
    manager = manager_for(settings)
    case = manager.create(clip, "clip.mp4", overrides={"analyst.structure": "single", "analyst.rules": "r3"})
    assert manager.wait(case, 120) == "AWAITING_ANSWERS"
    searched = next(e for e in case.events if e["kind"] == "tool.call" and e["tool"] == "search_law")
    args = searched["args"] if isinstance(searched["args"], dict) else __import__("json").loads(searched["args"])
    assert args["issue"] and args["queries"]
    asked = next(q for q in case.detail["questions"] if q["status"] == "pending")
    manager.resume(case, "questions", {asked["id"]: "private"}, "Q1=private")  # kept: nothing to cover
    assert manager.wait(case, 120) == "AWAITING_REVIEW"
    detail = case.detail
    assert detail["requirements"] == [] and {k["target"] for k in detail["keeps"]} >= {"person-1"} and all(k["analyses"] == ["A-1"] for k in detail["keeps"])
    kept = {d["targetId"]: d for d in detail["plan"]["decisions"]}
    assert kept["person-1"]["method"] == "keep" and kept["person-1"]["rationale"].startswith("공개하지 않고 보관하므로")
    state = manager.state(case)
    assert all("issues" in e for e in (state.get("evidence") or {}).values())  # each piece of evidence says what it was searched for
    assert not any(e["kind"] == "llm" and e.get("node") == "plan" for e in case.events)  # the rule plan calls no model


def test_rules_r4_are_r3_with_a_reasoning_strategy_and_name_no_case_of_the_evaluation_sets(seen, targets):  # noqa: F811
    """r4 (design 26, stage 4) changes the text only: the tools, fields and checks are r3's, so r3 → r4 measures the
    prompt. What it adds is general (user instruction 2026-11-27): no instruction or example that answers a case,
    an answer or a failure pattern of an evaluation set, no article or case number."""
    import difflib
    import re

    from privframe.core.analyst import prompts

    r3, r4 = prompts.SINGLE_R3_PROMPT_BODY.splitlines(), prompts.SINGLE_R4_PROMPT_BODY.splitlines()
    added = [line[1:] for line in difflib.unified_diff(r3, r4, lineterm="", n=0) if line.startswith("+") and not line.startswith("+++")]
    removed = [line[1:] for line in difflib.unified_diff(r3, r4, lineterm="", n=0) if line.startswith("-") and not line.startswith("---")]
    assert [line for line in removed] == [next(line for line in r3 if line.startswith("- 무엇을 하려는 영상인지 물을 때는"))]  # the one line replaced
    assert {"[쟁점 세우기]", "[근거 쓰기]"} <= set(added)
    cases = ("안내문", "침묵", "거부", "연구", "가명", "통계", "학습", "데이터셋", "번호판", "차량", "자동차", "손님", "점원", "판매원", "직원", "연구원", "협력사",
             "렌터카", "법인", "포스터", "CCTV", "블랙박스", "인스타그램", "SNS", "홍보", "열람", "게시", "판결", "판례")  # fmt: skip
    text = "\n".join(added)
    assert not [word for word in cases if word in text], [word for word in cases if word in text]
    assert not re.search(r"제\s*\d+\s*조|\d{4}\s*[가-힣]{1,2}\s*\d+", text)  # no article, no case number
    r4_tools = {t.name: t for t in casework.build_tools(deps_for(seen, targets, rules="r4"))}
    r3_tools = {t.name: t for t in casework.build_tools(deps_for(seen, targets, rules="r3"))}
    assert {n: t.args for n, t in r4_tools.items()} == {n: t.args for n, t in r3_tools.items()} and r4_tools["finalize"].description == r3_tools["finalize"].description
    assert casework.rules_of(deps_for(seen, targets, rules="r4")) in casework.TWO_LAYERS
    assert "[쟁점 세우기]" in prompts.single_system_prompt(search=True, question_rounds=3, free_questions=4, rules="r4")


def test_a_single_query_sent_as_a_string_is_searched_not_rejected(seen, targets):  # noqa: F811
    """Under r3 the model sent `queries` as one string in about two searches of five and each was rejected before
    it ran (design 26 §26.6). The tool takes it as one query; the schema the model reads stays a list of strings."""
    from langchain_core.utils.function_calling import convert_to_openai_tool

    for rules in ("r2", "r3", "r4", "r5", "r5n", "r6", "r7"):
        tool = {t.name: t for t in casework.build_tools(deps_for(seen, targets, rules=rules))}["search_law"]
        given = {"issue": "쟁점", "queries": "한 질의"} if rules not in ("r2", "r5n") else {"queries": "한 질의"}
        assert tool.tool_call_schema.model_validate(given).queries == ["한 질의"]  # what the model's call is checked against
        assert tool.tool_call_schema.model_validate({**given, "kinds": "law"}).kinds == ["law"]  # r6 sent one kind as a string too (design 27 §27.6)
        parameters = convert_to_openai_tool(tool)["function"]["parameters"]["properties"]
        assert parameters["queries"]["type"] == "array" and "array" in str(parameters["kinds"])


# ---------- rules r5 · r6: the end of the work, and analyses that name no target (design 27) ----------

CASE_WORDS = ("안내문", "침묵", "거부", "연구", "가명", "통계", "학습", "데이터셋", "번호판", "차량", "자동차", "손님", "점원", "판매원", "직원", "연구원", "협력사",
              "렌터카", "법인", "포스터", "CCTV", "블랙박스", "인스타그램", "SNS", "홍보", "열람", "게시", "판결", "판례")  # fmt: skip


def added_lines(before: str, after: str) -> list[str]:
    import difflib

    return [line[1:] for line in difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=0) if line.startswith("+") and not line.startswith("+++")]


def names_no_case(text: str) -> None:
    import re

    assert not [word for word in CASE_WORDS if word in text], [word for word in CASE_WORDS if word in text]
    assert not re.search(r"제\s*\d+\s*조|\d{4}\s*[가-힣]{1,2}\s*\d+", text)  # no article, no case number


def test_rules_r5_change_the_end_of_the_work_in_the_text_and_keep_r4s_tools(seen, targets):  # noqa: F811
    """r5 is r4's code: r4 → r5 measures the text that says the work ends with the decisions and the explanation.
    What it adds is general (no case, answer or failure pattern of an evaluation set)."""
    from privframe.core.analyst import prompts

    r4_tools = {t.name: t for t in casework.build_tools(deps_for(seen, targets, rules="r4"))}
    r5_tools = {t.name: t for t in casework.build_tools(deps_for(seen, targets, rules="r5"))}
    assert {n: t.args for n, t in r5_tools.items()} == {n: t.args for n, t in r4_tools.items()} and r5_tools["finalize"].description == r4_tools["finalize"].description
    r4 = prompts.single_system_prompt(search=True, question_rounds=3, free_questions=4, rules="r4")
    r5 = prompts.single_system_prompt(search=True, question_rounds=3, free_questions=4, rules="r5")
    assert r5.startswith(prompts.SINGLE_R5_PROMPT_HEAD) and "[이 일의 끝]" in r5 and "[이 일의 끝]" not in r4
    assert "분석은 결정에 필요한 최소한으로 줄이지 않습니다" in r5 and "보고서에 쟁점마다 한 절로 실립니다" in r5
    # the lines that read as leave to stop once the decisions stood are gone; nothing else of r4's body
    removed = [line[1:] for line in __import__("difflib").unified_diff(prompts.SINGLE_R4_PROMPT_BODY.splitlines(), prompts.SINGLE_R5_PROMPT_BODY.splitlines(), lineterm="", n=0) if line.startswith("-") and not line.startswith("---")]
    assert [line.split(".")[0] for line in removed] == ["- 판단에 실제로 쓴 자료만 듭니다", "- 바꾸지 않는다면 이미 찾은 근거로 판단해도 됩니다"]
    names_no_case("\n".join([*added_lines(prompts.SINGLE_PROMPT_HEAD, prompts.SINGLE_R5_PROMPT_HEAD), *added_lines(prompts.SINGLE_R4_PROMPT_BODY, prompts.SINGLE_R5_PROMPT_BODY), prompts.SINGLE_R5_GATE_SAME]))
    assert casework.rules_of(deps_for(seen, targets, rules="r5")) in casework.TWO_LAYERS and "r5" not in casework.TARGETLESS


def test_from_rules_r5_a_question_the_gate_drops_says_the_issue_behind_it_is_still_analysed(seen, targets):  # noqa: F811
    """The gate drops the same questions as before; only the reason the analyst reads changes. Up to r4 it said
    "the requirement is the same", which repeated during the run that the decision is what counts."""
    same = question("upload.title", {"a": [("person-1", "face")], "b": [("person-1", "face")]})
    state = {"evidence": {}, "questions": [], "facts": []}
    for rules, reason in (("r4", "어느 답이든 요건(대상 · 범위 · 구간)이 같습니다."), ("r5", None), ("r6", None)):
        keep, removed = casework.gate([same], state, deps_for(seen, targets, rules=rules))
        assert keep == [] and removed[0].removed_reason == (reason or casework.prompts.SINGLE_R5_GATE_SAME)


def r6_submission(**changes):
    """r3_submission with analyses that name no target."""
    base = r3_submission()
    return {**base, "analyses": [{k: v for k, v in a.items() if k != "affected_targets"} for a in base["analyses"]], **changes}


def test_rules_r6_analyses_name_no_target_and_the_application_layer_alone_applies_them(seen, targets):  # noqa: F811
    from langchain_core.utils.function_calling import convert_to_openai_tool

    from privframe.core.analyst import prompts

    deps, r5 = deps_for(seen, targets, rules="r6"), deps_for(seen, targets, rules="r5")
    tools = {t.name: t for t in casework.build_tools(deps)}
    given = convert_to_openai_tool(tools["finalize"])["function"]["parameters"]["properties"]
    assert "affected_targets" not in given["analyses"]["items"]["properties"]
    keeps = next(v for v in given["keeps"].get("anyOf", [given["keeps"]]) if v.get("type") == "array")
    assert set(keeps["items"]["properties"]) == {"target", "analysis_ids", "reason_ko"} and "affected_targets" not in keeps["items"]["properties"]["analysis_ids"]["description"]
    assert "요건과 유지가 가리키는 분석에 그 대상이 있는가" not in tools["finalize"].description
    assert {"issue", "queries"} <= set(tools["search_law"].args)  # the search is r3's
    assert prompts.SINGLE_R6_PROMPT_BODY != prompts.SINGLE_R5_PROMPT_BODY and "분석에는 대상 ID를 적지 않습니다" in prompts.SINGLE_R6_PROMPT_BODY
    names_no_case("\n".join(added_lines(prompts.SINGLE_R5_PROMPT_BODY, prompts.SINGLE_R6_PROMPT_BODY)))
    state = {"evidence": {LAW["id"]: LAW}, "messages": [], "questions": []}
    # no target in any analysis: nothing to match under r6, while r1–r5 still hold a requirement and a keep to their analyses
    assert casework.validate(r6_submission(), state, deps) == []
    assert sum("affected_targets에 없습니다" in i for i in casework.validate(r6_submission(), state, r5)) == 3  # two requirements and the keep
    # what stays: every personal target accounted for, a keep not on uncertain analyses alone, with a reason, a known analysis
    first, second, third = r6_submission()["analyses"]
    assert any("가리는 요건도, 그대로 두는 keeps도 없는 대상" in i for i in casework.validate(r6_submission(keeps=[]), state, deps))
    assert any("불확실(uncertain)한 분석만으로는" in i for i in casework.validate(r6_submission(analyses=[first, second, {**third, "applicability": "uncertain", "conservative_assumption": "모름"}]), state, deps))
    assert any("reason_ko" in i for i in casework.validate(r6_submission(keeps=[{"target": "plate-1", "analysis_ids": ["A-3"], "reason_ko": ""}]), state, deps))
    assert any("없는 분석을 가리킵니다" in i for i in casework.validate(r6_submission(keeps=[{"target": "plate-1", "analysis_ids": ["A-9"], "reason_ko": "이유"}]), state, deps))


def test_rules_r6_record_the_targets_on_the_final_references_and_keep_what_stands(seen, targets):  # noqa: F811
    deps = deps_for(seen, targets, rules="r6")
    evidence = {"evidence": {LAW["id"]: LAW}}
    safe = casework.sanitize(r6_submission(), evidence, deps, [])
    assert [k["target"] for k in safe["keeps"]] == ["plate-1"] and not any(r["id"].startswith("REQ-U") for r in safe["requirements"])  # the keep stands: not masked
    recorded = {a["id"]: a["affected_targets"] for a in casework.record_targets(safe)["analyses"]}
    assert recorded == {"A-1": [], "A-2": ["person-1", "text-1"], "A-3": ["plate-1"]}  # A-1 rests no decision: a section of the report
    # a keep that could not stand is dropped by sanitize and recorded nowhere: the plate is covered, by the conservative requirement
    first, second, third = r6_submission()["analyses"]
    weak = casework.sanitize(r6_submission(analyses=[first, second, {**third, "applicability": "uncertain", "conservative_assumption": "모름"}]), evidence, deps, ["고치지 못한 문제"])
    record = {a["id"]: a["affected_targets"] for a in casework.record_targets(weak)["analyses"]}
    assert weak["keeps"] == [] and record["A-3"] == [] and record["A-0"] == ["plate-1"]


def test_a_case_runs_under_rules_r6_and_its_analyses_record_whom_they_were_applied_to(workspace):
    settings, clip = workspace
    manager = manager_for(settings)
    case = manager.create(clip, "clip.mp4", overrides={"analyst.structure": "single", "analyst.rules": "r6"})
    assert manager.wait(case, 120) == "AWAITING_ANSWERS"
    asked = next(q for q in case.detail["questions"] if q["status"] == "pending")
    manager.resume(case, "questions", {asked["id"]: "private"}, "Q1=private")  # kept: nothing to cover
    assert manager.wait(case, 120) == "AWAITING_REVIEW"
    submitted = [e for e in case.events if e["kind"] == "tool.call" and e["tool"] == "finalize"]
    assert submitted and all("affected_targets" not in str(e["args"]) for e in submitted)  # the model wrote no target in an analysis
    detail = case.detail
    kept = {k["target"] for k in detail["keeps"]}
    assert kept >= {"person-1"} and detail["requirements"] == []
    assert set(detail["analyses"][0]["targets"]) == kept  # recorded from the keeps that rest on it
    assert {d["targetId"]: d["method"] for d in detail["plan"]["decisions"]}["person-1"] == "keep"


# ---------- rules r7: r6 with the search tool's queries first (design 27 §27.8) ----------


def test_rules_r7_are_r6_with_only_the_order_of_the_search_arguments_changed(seen, targets):  # noqa: F811
    """r6 → r7 measures one thing: the order the model reads the search tool's arguments in. Since r3 put `issue`
    first a call carried about one query (r2, with `queries` alone, 3.0). The text, the other tools, the field
    descriptions and the checks are r6's."""
    from langchain_core.utils.function_calling import convert_to_openai_tool

    from privframe.core.analyst import prompts

    r6 = {t.name: t for t in casework.build_tools(deps_for(seen, targets, rules="r6"))}
    r7 = {t.name: t for t in casework.build_tools(deps_for(seen, targets, rules="r7"))}
    schema = {name: convert_to_openai_tool(tool)["function"] for name, tool in r7.items()}
    before = {name: convert_to_openai_tool(tool)["function"] for name, tool in r6.items()}
    assert list(schema["search_law"]["parameters"]["properties"]) == ["queries", "issue", "kinds"]
    assert list(before["search_law"]["parameters"]["properties"]) == ["issue", "queries", "kinds"]
    # everything else as r6: the search's description, its properties and required fields, the other tools
    assert schema["search_law"]["description"] == before["search_law"]["description"]
    assert dict(schema["search_law"]["parameters"]["properties"]) == dict(before["search_law"]["parameters"]["properties"])
    assert sorted(schema["search_law"]["parameters"]["required"]) == sorted(before["search_law"]["parameters"]["required"])
    assert {n: s for n, s in schema.items() if n != "search_law"} == {n: s for n, s in before.items() if n != "search_law"}
    for rounds in (2, 3):
        assert prompts.single_system_prompt(search=True, question_rounds=rounds, free_questions=4, rules="r7") == prompts.single_system_prompt(search=True, question_rounds=rounds, free_questions=4, rules="r6")
    assert all("r7" in group for group in (casework.LATER, casework.TWO_LAYERS, casework.EXPLAINED, casework.TARGETLESS)) and casework.QUERIES_FIRST == ("r7",)
    state = {"evidence": {LAW["id"]: LAW}, "messages": [], "questions": []}
    assert casework.validate(r6_submission(), state, deps_for(seen, targets, rules="r7")) == []  # r6's checks


def test_a_case_runs_under_rules_r7(workspace):
    settings, clip = workspace
    manager = manager_for(settings)
    case = manager.create(clip, "clip.mp4", overrides={"analyst.structure": "single", "analyst.rules": "r7"})
    assert manager.wait(case, 120) == "AWAITING_ANSWERS"
    asked = next(q for q in case.detail["questions"] if q["status"] == "pending")
    manager.resume(case, "questions", {asked["id"]: "private"}, "Q1=private")
    assert manager.wait(case, 120) == "AWAITING_REVIEW"
    searched = [e for e in case.events if e["kind"] == "tool.call" and e["tool"] == "search_law"]
    assert searched and all(str(e.get("ok", True)) != "False" for e in case.events if e["kind"] == "tool.result" and e["tool"] == "search_law")
    assert {k["target"] for k in case.detail["keeps"]} >= {"person-1"}


# ---------- rules r5n: r5 without the search's issue (design 27 §27.10) ----------


def test_rules_r5n_are_r5_without_the_search_issue_and_nothing_else(seen, targets):  # noqa: F811
    """r5 → r5n measures one bundle: the issue field of the search and the two lines that ask for it. The search is
    the common one (r2's tool and description, which is r3's description without the issue line); the text, the other
    tools and the checks are r5's."""
    from langchain_core.utils.function_calling import convert_to_openai_tool

    from privframe.core.analyst import prompts

    def schemas(rules: str) -> dict:
        return {t.name: convert_to_openai_tool(t)["function"] for t in casework.build_tools(deps_for(seen, targets, rules=rules))}

    r2, r5, r5n = schemas("r2"), schemas("r5"), schemas("r5n")
    assert set(r5n["search_law"]["parameters"]["properties"]) == {"queries", "kinds"} and r5n["search_law"] == r2["search_law"]
    issue_line = "    issue: 이 검색으로 따지려는 쟁점 한 줄. 같은 쟁점을 다시 찾으면 같은 말로 적습니다.\n"
    assert prompts.SINGLE_R3_TOOLS["search_law"].replace(issue_line, "") == prompts.SHARED_TOOLS["search_law"]
    assert {n: s for n, s in r5n.items() if n != "search_law"} == {n: s for n, s in r5.items() if n != "search_law"}
    before = prompts.single_system_prompt(search=True, question_rounds=3, free_questions=4, rules="r5")
    after = prompts.single_system_prompt(search=True, question_rounds=3, free_questions=4, rules="r5n")
    import difflib

    changed = [line for line in difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=0) if line[:1] in "+-" and line[:3] not in ("+++", "---")]
    assert changed[0] == "-- 검색할 때는 그 검색으로 따지려는 쟁점을 한 줄로 적습니다."
    assert [line[1:] for line in changed[1:]] == [line[1:].replace("검색의 issue에 그 쟁점을 적고, ", "") if line.startswith("+") else line[1:] for line in changed[1:]]
    assert len(changed) == 3 and "issue" not in after and "쟁점마다 찾는 편이 근거를 덜 놓칩니다" in after
    assert all("r5n" in group for group in (casework.LATER, casework.TWO_LAYERS, casework.EXPLAINED, casework.NO_ISSUE)) and "r5n" not in casework.TARGETLESS + casework.QUERIES_FIRST
    state = {"evidence": {LAW["id"]: LAW}, "messages": [], "questions": []}
    deps = deps_for(seen, targets, rules="r5n")
    assert casework.validate(r3_submission(), state, deps) == casework.validate(r3_submission(), state, deps_for(seen, targets, rules="r5")) == []


# ---------- rules r5p: r5n with the analyst's texts changed at four places (design 32) ----------


def test_rules_r5p_are_r5n_with_four_text_changes_and_the_same_code(seen, targets):  # noqa: F811
    """r5n → r5p measures the analyst's texts only (design 32): the people-check note, the meaning of applicability
    and the keep rule (two field descriptions, the submit tool's list of checks, the keep line, the submission line and
    the keep rejection), the person-by-person check of a conclusion, and asking a fact that changes the requirements.
    The tools' behaviour, the schemas' shape, the checks and the gate are r5n's; the new text names no case."""
    import difflib
    import json
    import re

    from langchain_core.utils.function_calling import convert_to_openai_tool

    from privframe.core.analyst import execution as graph
    from privframe.core.analyst import intake
    from privframe.core.analyst import prompts

    def schemas(rules: str) -> dict:
        return {t.name: convert_to_openai_tool(t)["function"] for t in casework.build_tools(deps_for(seen, targets, rules=rules))}

    r5n, r5p = schemas("r5n"), schemas("r5p")
    assert {n: s for n, s in r5p.items() if n != "finalize"} == {n: s for n, s in r5n.items() if n != "finalize"}
    told = "유지가 정하지 못한(uncertain) 분석에만 기대지 않는가, "
    assert r5p["finalize"]["description"].replace(told, "") == r5n["finalize"]["description"] and told in r5p["finalize"]["description"]
    swaps = {prompts.SINGLE_R5P_FIELDS["AnalysisIn"]["applicability"]: prompts.SINGLE_R3_FIELDS["AnalysisIn"]["applicability"], prompts.SINGLE_R5P_FIELDS["KeepIn"]["analysis_ids"]: prompts.SINGLE_R3_FIELDS["KeepIn"]["analysis_ids"]}
    text = json.dumps(r5p["finalize"]["parameters"], ensure_ascii=False)
    for new, old in swaps.items():
        assert text.count(json.dumps(new, ensure_ascii=False)[1:-1]) == 1
        text = text.replace(json.dumps(new, ensure_ascii=False)[1:-1], json.dumps(old, ensure_ascii=False)[1:-1])
    assert json.loads(text) == r5n["finalize"]["parameters"]  # the same shape and names; two descriptions differ

    before = prompts.single_system_prompt(search=True, question_rounds=3, free_questions=4, rules="r5n")
    after = prompts.single_system_prompt(search=True, question_rounds=3, free_questions=4, rules="r5p")
    diff = [line for line in difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=0) if line[:1] in "+-" and line[:3] not in ("+++", "---")]
    removed, added = [line[1:] for line in diff if line[0] == "-"], [line[1:] for line in diff if line[0] == "+"]
    starts = ("- 사람, 명찰, 번호판처럼", "- 대상마다의 결론은 이 쟁점들의 답을", "- 묻지 않는 것과 따지지 않는 것은", "- 남은 질문이 있으면", "결과는 제출 도구로 냅니다.")
    assert len(removed) == len(added) == 5 and sorted(s for s in starts if any(r.startswith(s) for r in removed)) == sorted(starts)
    for old in removed:  # each line keeps what it said, apart from E2 whose search-only ending is rewritten
        new = next(a for a in added if a[:12] == old[:12] or (old.startswith("- 남은 질문") and a.startswith("- 남은 쟁점")))
        assert len(new) > len(old)
    note = graph._intake_note({"questions": [{"id": "Q1", "group": "intake.consent", "status": "answered"}], "intake": {"detail": {"others": []}}}, "r5p")
    assert intake.CONSENT_PROMPT in note and intake.CONSENT_PROMPT not in graph._intake_note({"questions": [{"id": "Q1", "group": "intake.consent", "status": "answered"}], "intake": {"detail": {"others": []}}}, "r5n")
    new_text = "\n".join([*added, note, prompts.SINGLE_R5P_KEEPS_UNCERTAIN, *prompts.SINGLE_R5P_FIELDS["AnalysisIn"].values(), *prompts.SINGLE_R5P_FIELDS["KeepIn"].values(), told])
    cases = ("안내문", "침묵", "거부", "연구", "가명", "통계", "학습", "데이터셋", "번호판", "차량", "자동차", "손님", "점원", "판매원", "직원", "연구원", "협력사",
             "렌터카", "법인", "포스터", "CCTV", "블랙박스", "인스타그램", "SNS", "홍보", "열람", "게시", "판결", "판례", "내부", "철회")  # fmt: skip
    fresh = "\n".join(line.replace("사람, 명찰, 번호판처럼", "") for line in new_text.splitlines())  # r1's words kept in the keep line
    assert not [word for word in cases if word in fresh], [word for word in cases if word in fresh]
    assert not re.search(r"제\s*\d+\s*조|\d{4}\s*[가-힣]{1,2}\s*\d+", fresh)
    assert all("r5p" in group for group in (casework.LATER, casework.TWO_LAYERS, casework.EXPLAINED, casework.NO_ISSUE, casework.TOLD)) and "r5p" not in casework.TARGETLESS + casework.QUERIES_FIRST

    state = {"evidence": {LAW["id"]: LAW}, "messages": [], "questions": []}
    assert casework.validate(r3_submission(), state, deps_for(seen, targets, rules="r5p")) == []
    unsure = r3_submission()
    unsure["analyses"][2] = {**unsure["analyses"][2], "applicability": "uncertain", "conservative_assumption": "개인정보로 본다"}
    said = {rules: casework.validate(unsure, state, deps_for(seen, targets, rules=rules)) for rules in ("r5n", "r5p")}
    assert len(said["r5n"]) == len(said["r5p"]) == 1 and said["r5p"] == [prompts.SINGLE_R5P_KEEPS_UNCERTAIN.format(target="plate-1")]
    assert said["r5n"][0].startswith("keeps plate-1: 불확실(uncertain)한 분석만으로는")


def test_a_case_runs_under_rules_r5p(workspace):
    settings, clip = workspace
    manager = manager_for(settings)
    case = manager.create(clip, "clip.mp4", overrides={"analyst.structure": "single", "analyst.rules": "r5p"})
    assert manager.wait(case, 120) == "AWAITING_ANSWERS"
    asked = next(q for q in case.detail["questions"] if q["status"] == "pending")
    manager.resume(case, "questions", {asked["id"]: "private"}, "Q1=private")
    assert manager.wait(case, 120) == "AWAITING_REVIEW"
    system = next(e["text"] for e in case.events if e["kind"] == "message" and e.get("role") == "system")
    assert "찾은 근거가 요구하는 사실이 영상으로 확인되지 않고" in system
    searched = [e for e in case.events if e["kind"] == "tool.call" and e["tool"] == "search_law"]
    assert searched and all("issue" not in str(e["args"]) for e in searched)
    assert {k["target"] for k in case.detail["keeps"]} >= {"person-1"}


def test_a_case_runs_under_rules_r5n_and_searches_without_an_issue(workspace):
    settings, clip = workspace
    manager = manager_for(settings)
    case = manager.create(clip, "clip.mp4", overrides={"analyst.structure": "single", "analyst.rules": "r5n"})
    assert manager.wait(case, 120) == "AWAITING_ANSWERS"
    asked = next(q for q in case.detail["questions"] if q["status"] == "pending")
    manager.resume(case, "questions", {asked["id"]: "private"}, "Q1=private")
    assert manager.wait(case, 120) == "AWAITING_REVIEW"
    searched = [e for e in case.events if e["kind"] == "tool.call" and e["tool"] == "search_law"]
    assert searched and all("issue" not in str(e["args"]) for e in searched)
    assert all(str(e.get("ok", True)) != "False" for e in case.events if e["kind"] == "tool.result" and e["tool"] == "search_law")
    assert {k["target"] for k in case.detail["keeps"]} >= {"person-1"}
