"""Rules m1 (design 35): the candidate goes to code that knows it and runs as nothing else, the parts it cannot run
with stop the run, its tool inputs carry the confirmed descriptions, and the scripted stand-in speaks its form."""
from __future__ import annotations

import privframe.core.analyst.observations as observations
import privframe.core.video.geometry as geometry
from types import SimpleNamespace

import pytest
from tests.conftest import PIPELINE
from langchain_core.messages import HumanMessage, ToolMessage
from langchain_core.tools import StructuredTool

from privframe.core.analyst import prompts as P
from privframe.core.analyst.agents import analyst, casework, casework_m1
from privframe.core.contracts import Analysis, Decision, Question, QuestionOption, Requirement
from privframe.core.infra.fixture import FixtureAnalyst
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve


def services(**selections: str) -> SimpleNamespace:
    chosen = resolve(load_catalog(PIPELINE), load_profile(PIPELINE, "claude-api"), {slot.replace("_", "."): value for slot, value in selections.items()})
    return SimpleNamespace(part=chosen.part, param=lambda name, default: default, index=lambda: None, store=None)


def deps(**selections: str) -> analyst.AnalystDeps:
    return analyst.AnalystDeps(services=services(**selections), understanding=None, asset=None, vision=None, targets=[], times=[0.0], search=True)


# ---------- the candidate and its dispatch ----------


def test_every_rules_candidate_of_the_catalog_goes_to_code_that_knows_it():
    """A candidate the catalog has and the code does not know used to run as r1 without a word (design 35 §5.1)."""
    slot = next(s for s in load_catalog(PIPELINE).slots if s.id == "analyst.rules")
    ids = [c.id for c in slot.candidates]
    assert sorted(ids) == sorted([*casework.RULES, *casework_m1.FAMILY]) and slot.default == "r2"  # m2a · m2b: design 37
    for rules in casework.RULES:
        assert casework.rules_of(deps(analyst_structure="single", analyst_rules=rules)) == rules
        assert P.single_system_prompt(search=True, question_rounds=3, free_questions=4, rules=rules)


def test_rules_the_single_agent_does_not_know_stop_instead_of_running_as_r1():
    with pytest.raises(ValueError, match="m1"):
        casework.rules_of(deps(analyst_structure="single", analyst_rules="m1"))
    for unknown in ("m1", "r9"):
        with pytest.raises(ValueError, match=unknown):
            P.single_system_prompt(search=True, question_rounds=3, free_questions=4, rules=unknown)
    # the delegated structure is written on r2 and runs with it whatever the part says: as before
    assert casework.rules_of(deps(analyst_structure="delegated", analyst_rules="r5")) == "r2"


@pytest.mark.parametrize(
    ("selections", "named"),
    [
        ({"analyst_structure": "delegated"}, "analyst.structure = delegated"),
        ({"analyst_structure": "baseline"}, "analyst.structure = baseline"),
        ({"analyst_structure": "single", "analyst_verifier": "claims-v1"}, "analyst.verifier = claims-v1"),
        ({"analyst_structure": "single", "rag_retrieval": "none"}, "rag.retrieval = none"),
        ({"analyst_structure": "single", "planner_method": "model"}, "planner.method = model"),
    ],
)
def test_rules_m1_stop_with_a_part_they_are_not_written_for(selections, named):
    with pytest.raises(casework_m1.Unsupported, match=named):
        casework_m1.check_supported(services(analyst_rules="m1", **selections))


def test_rules_m1_run_with_the_single_agent_retrieval_and_no_verification_agent():
    casework_m1.check_supported(services(analyst_rules="m1", analyst_structure="single"))
    casework_m1.check_supported(services(analyst_rules="m1", analyst_structure="single", analyst_intake="people-v1"))


# ---------- the contract: new fields say nothing under the other rules ----------


def test_the_fields_added_for_rules_m1_are_absent_from_what_the_other_rules_store():
    """A new field with a value by default would appear in every stored result of the measured rules."""
    analysis = Analysis(id="A-1", question="q", applicability="applies", reasoning="r").wire()
    requirement = Requirement(id="REQ-1", statement="s", targets=["person-1"]).wire()
    decision = Decision(id="D-1", target_id="person-1", target_label="인물 1", scope="face", method="mosaic", ranges=[(0.0, 1.0)], rationale="r").wire()
    question = Question(id="Q1", fact_key="k", round=1, prompt="p", options=[QuestionOption(value="a", label="A")], basis="b").wire()
    assert "conclusion" not in analysis and "necessity" not in requirement and "necessity" not in decision and "answerText" not in question
    assert Analysis(id="A-1", question="q", applicability="settled", reasoning="r", conclusion="c").wire()["conclusion"] == "c"
    assert Requirement(id="REQ-1", statement="s", targets=["person-1"], necessity="recommended").wire()["necessity"] == "recommended"


# ---------- the scripted stand-in (FR-13) speaks the form of rules m1 ----------

BRIEF = "\n".join([P.M1_OBSERVATION["head"], P.M1_OBSERVATION["targets"], "- person-1 (인물 1)", "    처리 가능 범위: 얼굴(face) · 전신(body)", "- text-1 (명찰): 김민지 · 등장 구간 0.0~2.0초 · 처리 가능 범위: 글자(text)"])


def m1_tools() -> list[StructuredTool]:
    noop = lambda **kwargs: ""  # noqa: E731
    return [
        StructuredTool.from_function(noop, name="search_law", description=P.M1_TOOLS["search_law"]),
        StructuredTool.from_function(noop, name="ask_user", description=P.M1_TOOLS["ask_user"], args_schema=casework_m1.AskIn),
        StructuredTool.from_function(noop, name="finalize", description=P.M1_TOOLS["finalize"], args_schema=casework_m1.FinalizeIn),
    ]


def call_of(model: FixtureAnalyst, messages: list) -> dict:
    return model._generate(messages).generations[0].message.tool_calls[0]


def test_the_stand_in_searches_asks_per_person_and_submits_in_the_form_of_rules_m1():
    model = FixtureAnalyst().bind_tools(m1_tools())
    assert model.mission
    messages: list = [HumanMessage(BRIEF)]
    search = call_of(model, messages)
    assert (search["name"], list(search["args"])) == ("search_law", ["queries"])
    messages.append(ToolMessage("규범 1 — 1건\n\n[규범]\n[pipa#제17조] 개인정보 보호법 제17조", name="search_law", tool_call_id=search["id"]))

    ask = call_of(model, messages)
    asked = casework_m1.AskIn.model_validate(ask["args"]).questions
    assert ask["name"] == "ask_user" and [(q.fact_key, q.targets) for q in asked] == [("purpose.publication_scope", []), ("consent.this_use", ["person-1"])]
    answers = [
        P.M1_ANSWER.format(question="Q1", key="purpose.publication_scope", target="", prompt=asked[0].prompt_ko, answer="불특정 다수에게 공개"),
        P.M1_ANSWER.format(question="Q2", key="consent.this_use", target=P.M1_ANSWER_TARGET.format(target="person-1"), prompt=asked[1].prompt_ko, answer=P.M1_ANSWER_UNKNOWN),
    ]
    messages.append(ToolMessage(P.M1_ANSWERS.format(lines="\n".join(answers)), name="ask_user", tool_call_id=ask["id"]))

    final = call_of(model, messages)
    submitted = casework_m1.FinalizeIn.model_validate(final["args"])
    assert final["name"] == "finalize" and submitted.limits == []
    assert [(a.id, [x.evidence_id for x in a.authorities], a.affected_targets, a.question_ids) for a in submitted.analyses] == [("A-1", ["pipa#제17조"], ["person-1", "text-1"], ["Q1", "Q2"])]
    assert [(d.targets, d.treatment, [(m.scope, m.necessity) for m in d.masks]) for d in submitted.decisions] == [(["person-1"], "mask", [("face", "required")]), (["text-1"], "mask", [("text", "required")])]


def test_the_stand_in_keeps_everything_when_the_video_stays_private_and_states_what_it_could_not_settle():
    model = FixtureAnalyst(ask=False).bind_tools(m1_tools())
    held = [HumanMessage(BRIEF + "\n\n" + P.M1_BRIEF_ANSWERS.format(lines=P.M1_ANSWER.format(question="Q1", key="purpose.publication_scope", target="", prompt="…", answer="공개하지 않고 보관(다른 사람에게 보여 주지 않음)"))), ToolMessage("검색 결과가 없음(질의 1개).", name="search_law", tool_call_id="fx-1")]  # fmt: skip
    kept = casework_m1.FinalizeIn.model_validate(call_of(model, held)["args"])
    assert [(d.treatment, d.masks) for d in kept.decisions] == [("keep", []), ("keep", [])]
    assert [(limit.kind, limit.about_analyses) for limit in kept.limits] == [("uncertainty", ["A-1"])] and kept.analyses[0].authorities == []  # no authority: said as an uncertainty linked to the analysis
    unanswered = casework_m1.FinalizeIn.model_validate(call_of(model, [HumanMessage(BRIEF), held[1]])["args"])
    assert [d.treatment for d in unanswered.decisions] == ["mask", "mask"] and len(unanswered.limits) == 2


def test_the_stand_in_can_send_a_first_submission_that_cites_an_unknown_id():
    model = FixtureAnalyst(ask=False, bad_first_submission=True).bind_tools(m1_tools())
    found = ToolMessage("[pipa#제17조] 개인정보 보호법 제17조", name="search_law", tool_call_id="fx-1")
    first = call_of(model, [HumanMessage(BRIEF), found])
    assert first["args"]["analyses"][0]["authorities"][0]["evidence_id"] == "unknown#없는근거"
    again = call_of(model, [HumanMessage(BRIEF), found, ToolMessage(P.M1_RETURNED.format(issues="- …", left=2), name="finalize", tool_call_id=first["id"])])
    assert again["args"]["analyses"][0]["authorities"][0]["evidence_id"] == "pipa#제17조"


# =====================================================================================================================
# Stage 2 (design 35): the analysis path. What the analyst reads, what reaches the user, what a submission is
# checked for, how a run ends, and what the rest of the case is handed.
# =====================================================================================================================

import json  # noqa: E402

from tests.conftest import manager_for  # noqa: E402
from tests.workflow.test_core_planner import TIMELINE, seen, targets  # noqa: E402, F401 - person-1 (face and body), person-2 (never tracked), a name tag, a plate

from privframe.core.infra.fixture import Fixture  # noqa: E402

LAW = {"id": "pipa#제17조", "doc_id": "pipa", "unit_id": "제17조", "label": "개인정보 보호법 제17조", "kind": "law", "authority": 1, "text": "…", "at": None}
CASE = {"id": "prec1#판단@0", "doc_id": "prec1", "unit_id": "판단", "label": "대법원 2021다0000 판단", "kind": "prec", "authority": 2, "text": "…", "at": 0}
PARAGRAPH = "피고가 원고의 동의 없이 얼굴이 드러난 영상을 불특정 다수에게 공개한 것은 초상권 침해에 해당한다."
CARD = {"id": "Q1", "factKey": "person-1.consent", "round": 0, "prompt": "이번에 하려는 이 영상의 이용에 이 사람이 동의했나요?", "options": [{"value": "given", "label": "받음"}, {"value": "not_given", "label": "받지 않음"}], "basis": "…", "status": "answered", "answer": "given", "targets": ["person-1"], "group": "intake.consent"}  # fmt: skip


def run_deps(seen, targets, *, questions: bool = True, **selections: str) -> analyst.AnalystDeps:  # noqa: F811
    given = services(analyst_rules="m1", analyst_structure="single", **selections)
    given.index = lambda: SimpleNamespace(chunk_at=lambda doc, unit, at: SimpleNamespace(lead="", text=PARAGRAPH))
    return analyst.AnalystDeps(services=given, understanding=seen, asset=SimpleNamespace(meta=SimpleNamespace(duration_s=10.0)), vision=None, targets=targets, times=[0.0, 10.0], allow_questions=questions, search=True)


def asked(key: str = "consent", targets: tuple[str, ...] = (), options: tuple[str, ...] = ("yes", "no"), prompt: str = "동의했나요?") -> casework_m1.QuestionIn:  # noqa: F811
    return casework_m1.QuestionIn(fact_key=key, fact_label_ko="동의", prompt_ko=prompt, options=[{"value": v, "label": v.upper()} for v in options], purpose_ko="처리 범위를 정하려고", targets=list(targets))


# ---------- what the analyst reads ----------


def test_the_observation_says_what_v1_says_in_the_confirmed_terms_and_in_seconds(seen, targets):  # noqa: F811
    text = observations.observation_text_m1(seen, targets, 10.0)
    lines = text.splitlines()
    assert lines[0] == P.M1_OBSERVATION["head"] and lines[1].startswith("[영상 정보] 길이 10.0초 · 장면 0개 · 인물 2명 · 글자 1개 · 번호판 1개")
    assert "- person-1 (인물 1)\n    등장 구간(측정): 얼굴 0.0~10.0초 · 전신 0.0~10.0초" in text and "    처리 가능 범위: 얼굴(face) · 전신(body)" in text
    assert "- person-2 (인물 2)\n    등장 구간(측정): 얼굴 없음 · 전신 없음" in text and "    처리 가능 범위: 없음(추적된 영역 없음)" in text  # a person the detectors never tracked is still a target
    assert "person-1에 부착" in text and "처리 가능 범위: 글자(text)" in text and "처리 가능 범위: 번호판(plate)" in text
    for old in ("겉모습", "가릴 수 있는", "몸 전체", "보이는 구간", "요건", "00:"):  # the words and the clock times of the measured observation
        assert old not in text, old
    assert [line.split(" ")[1] for line in lines if line.startswith("- ") and "(" in line] == [t["id"] for t in targets]  # every target, in order


def test_an_answer_reads_the_same_in_the_first_message_and_in_the_result_of_ask_user():
    row = {**CARD, "status": "answered"}
    assert casework_m1.key_and_target(row) == ("consent", "person-1")  # the card's key is the analyst's key for that person
    assert casework_m1.answer_line(row, casework_m1.said(row)) == f'- Q1 · consent · 대상 person-1: "{CARD["prompt"]}" → 받음'
    detailed = {**row, "options": [{"value": "given", "label": "받음", "detail": "서면으로"}]}
    assert casework_m1.said(detailed) == "받음(서면으로)"
    assert casework_m1.said({**row, "answer": "unknown"}) == "모름" and casework_m1.said({**row, "status": "deferred"}) == "나중에(이번 실행에서는 답변하지 않음)"
    assert casework_m1.said({**row, "answer": "other", "answerText": "회사가 장기 대여한 차"}) == '기타: "회사가 장기 대여한 차"'
    assert casework_m1.said({**row, "status": "pending"}) is None
    whole = {"id": "Q5", "factKey": "use.audience", "prompt": "누가 보나요?", "options": [{"value": "staff", "label": "직원"}], "status": "answered", "answer": "staff", "targets": []}
    assert casework_m1.answer_line(whole, casework_m1.said(whole)) == '- Q5 · use.audience: "누가 보나요?" → 직원'


def test_the_first_message_gives_the_answers_the_people_left_out_and_the_limits(seen, targets):  # noqa: F811
    state = {"targets": targets, "questions": [CARD, {**CARD, "id": "Q2", "factKey": "person-1.identity", "status": "deferred", "answer": None, "group": "intake.identity"}], "intake": {"detail": {"others": [{"target": "person-2"}]}}}
    text = casework_m1.brief(state, seen, services(analyst_rules="m1", analyst_structure="single"), 10.0, asking=True)
    parts = text.split("\n\n")
    assert parts[0].startswith("[관찰 정보]") and parts[1] == f'[사용자 답변]\n- Q1 · consent · 대상 person-1: "{CARD["prompt"]}" → 받음\n- Q2 · identity · 대상 person-1: "{CARD["prompt"]}" → 나중에(이번 실행에서는 답변하지 않음)'
    assert parts[2] == "[분석 전 사용자 확인에 포함되지 않은 인물] person-2"
    assert parts[3] == "[실행 제약]\n- 법률 검색: 질의 합계 12개, 반환 청크 합계 60개까지.\n- 사용자 질문(ask_user): 최대 3회. 호출당 질문 6개, 질문당 대상 8개까지.\n- 도구 호출: finalize를 제외하고 최대 24회.\n- 재제출: 제출 검증 결과가 반환된 경우 최대 2회. 이후에도 접수되지 않으면 분석 실패로 처리됨."
    nothing = casework_m1.brief({"targets": targets, "questions": []}, seen, services(analyst_rules="m1", analyst_structure="single"), 10.0, asking=False)
    assert "[사용자 답변]\n- 없음" in nothing and "- 사용자 질문(ask_user): 이번 실행에서는 사용할 수 없음." in nothing and "포함되지 않은 인물" not in nothing


def test_a_re_evaluation_is_shown_what_changed_and_the_earlier_submission_whole(seen, targets):  # noqa: F811
    state = {"targets": targets, "questions": [{**CARD, "answer": "not_given"}], "reeval": {"reason": "답변 수정", "changed": [{"id": "Q1", "status": "answered", "answer": "given", "answerText": None}]}}
    earlier = {"analyses": [{"id": "A-1", "grounds_ko": "이전 이유"}], "decisions": [], "limits": []}
    text = casework_m1.brief(state, seen, services(analyst_rules="m1", analyst_structure="single"), 10.0, asking=False, previous=earlier)
    block = text.split("\n\n[재평가]\n")[1]
    assert block.startswith(f'사용자 검토 과정에서 변경된 답변:\n- Q1 · consent · 대상 person-1: "{CARD["prompt"]}": 받음 → 받지 않음\n\n이전 분석 결과:\n')
    assert json.dumps(earlier, ensure_ascii=False, indent=1) in block and block.endswith("이번 실행의 분석 결과는 이전 분석 결과를 대체함. 이전 실행에서 근거로 등록된 ID는 인용할 수 있으며, 열람 기록은 유지됨.")


# ---------- the question gate ----------


def test_a_question_with_targets_becomes_a_row_for_each_and_only_format_and_limits_stop_a_row(seen, targets):  # noqa: F811
    keep, removed, notes = casework_m1.gate([asked(targets=("person-1", "person-2", "person-9")), asked("use.audience")], {"questions": [CARD]}, run_deps(seen, targets))
    assert [(q.id, q.fact_key, q.targets, q.round, q.group, q.other_limit) for q in keep] == [("Q3", "person-2.consent", ["person-2"], 1, "ask.1.1", 200), ("Q5", "use.audience", [], 1, None, 200)]
    assert notes == [
        ("consent", "person-1", f'이미 질문한 사실관계임: Q1 "{CARD["prompt"]}" → 받음.'),  # the card asked it: the same fact for the same person, whatever the answer was
        ("consent", "person-9", "존재하지 않는 대상 ID임(person-9)."),
    ]
    assert [(q.id, q.status) for q in removed] == [("Q2", "removed"), ("Q4", "removed")]
    assert keep[0].basis == "처리 범위를 정하려고" and keep[0].frame_at is None and all(q.impact == [] and q.citations == [] for q in keep)  # no predicted effect, no authority asked for


def test_the_reasons_a_row_is_not_delivered(seen, targets):  # noqa: F811
    deps_ = run_deps(seen, targets)
    reason = lambda *questions, state=None, given=deps_: [why for _, _, why in casework_m1.gate(list(questions), state or {"questions": []}, given)[2]]  # noqa: E731
    assert reason(asked(options=("yes",))) == ["선택지가 2개 미만임."]
    assert reason(asked(options=("yes", "other"))) == ["선택지 value가 중복되거나 사용할 수 없는 값임(other)."] and reason(asked(options=("a", "a"))) == ["선택지 value가 중복되거나 사용할 수 없는 값임(a)."]
    assert reason(asked(prompt=" ")) == ["prompt_ko가 비어 있음."]
    assert reason(asked(targets=tuple(f"person-{i}" for i in range(1, 10))))[0] == "질문당 대상 수(8개)를 초과함."
    assert reason(*[asked(f"k{i}") for i in range(7)]) == ["호출당 질문 수(6개)를 초과함."]
    spent = {"questions": [{**CARD, "id": f"Q{n}", "factKey": f"k{n}", "round": n} for n in (1, 2, 3)]}
    assert reason(asked(), state=spent) == ["ask_user 호출 횟수(3회)를 모두 사용함."]
    assert reason(asked(), given=run_deps(seen, targets, questions=False)) == ["이번 실행에서는 ask_user를 사용할 수 없음."]
    assert reason(asked(), asked()) == []  # the same row twice in one call is asked once


# ---------- the format check ----------


def good() -> dict:
    return casework_m1.FinalizeIn.model_validate({
        "analyses": [
            {"id": "A-1", "issue_ko": "쟁점", "conclusion_ko": "판단", "grounds_ko": "이유", "authorities": [{"evidence_id": LAW["id"], "use": "supports"}], "affected_targets": ["person-1", "person-2", "text-1"], "question_ids": ["Q1"]},
            {"id": "A-2", "issue_ko": "쟁점 2", "conclusion_ko": "판단 2", "grounds_ko": "이유 2", "affected_targets": ["plate-1"]},
        ],
        "decisions": [
            {"targets": ["person-1", "person-2"], "treatment": "mask", "masks": [{"scope": "face", "necessity": "required"}, {"scope": "body", "necessity": "recommended", "time_ranges": [[1.0, 4.0]]}], "reason_ko": "이유", "analysis_ids": ["A-1"]},
            {"targets": ["text-1"], "treatment": "keep", "reason_ko": "이유", "analysis_ids": ["A-1"]},
            {"targets": ["plate-1"], "treatment": "keep", "reason_ko": "이유", "analysis_ids": ["A-2"]},
        ],
        "limits": [{"kind": "uncertainty", "statement_ko": "근거를 찾지 못함", "why_ko": "검색 결과에 없음", "about_analyses": ["A-2"]}],
    }).model_dump()  # fmt: skip


def checked(seen, targets, change) -> list[str]:  # noqa: F811
    submission = good()
    change(submission)
    state = {"evidence": {LAW["id"]: LAW, CASE["id"]: CASE}, "questions": [CARD]}
    return casework_m1.validate(submission, state, run_deps(seen, targets))


def test_a_submission_in_good_form_is_accepted_whatever_it_decides(seen, targets):  # noqa: F811
    assert checked(seen, targets, lambda s: None) == []
    # a person the detectors never tracked may be given a mask: the judgment is recorded and the planner says it could not be applied (appendix B.8 나)
    assert seen.visible["person-2:body"] == []

    def keep_everything(s):
        s["decisions"] = [{"targets": [t], "treatment": "keep", "masks": [], "reason_ko": "이유", "analysis_ids": ["A-2" if t == "plate-1" else "A-1"], "cues": []} for t in ("person-1", "person-2", "text-1", "plate-1")]

    assert checked(seen, targets, keep_everything) == []  # nothing here turns an uncertain judgment into a mask


@pytest.mark.parametrize(
    ("change", "sentence"),
    [
        (lambda s: s.update(analyses=[]), "analyses: 비어 있음."),
        (lambda s: s["analyses"][1].update(id="A-1"), "analyses: id가 중복됨(A-1)."),
        (lambda s: s["analyses"][0]["authorities"][0].update(evidence_id="x#y"), "A-1: 근거로 등록되지 않은 ID임(x#y)."),
        (lambda s: s["analyses"][0].update(authorities=[]), "A-1: supports 근거가 없음."),
        (lambda s: s["analyses"][0]["authorities"].append({"evidence_id": CASE["id"], "use": "contrary", "comparison": None}), f"A-1: {CASE['id']}에 comparison이 없음."),
        (lambda s: s["analyses"][0]["authorities"].append({"evidence_id": CASE["id"], "use": "distinguished", "comparison": {"quote": "원문에 없는 문장입니다"}}), f"A-1: {CASE['id']}의 quote가 해당 근거 ID로 등록된 원문에 없거나 8자 미만임."),
        (lambda s: s["analyses"][0]["authorities"].append({"evidence_id": CASE["id"], "use": "supports", "comparison": {"quote": "초상권 침해에 해당한다"}}), f"A-1: {CASE['id']}는 열람 기록이 없는 판례·헌법재판소 결정인데 supports로 사용됨."),
        (lambda s: s["decisions"].pop(), "decisions: 어느 항목에도 포함되지 않은 대상이 있음(plate-1)."),
        (lambda s: s["decisions"][1]["targets"].append("person-1"), "decisions: 둘 이상의 항목에 포함된 대상이 있음(person-1)."),
        (lambda s: s["decisions"][1]["targets"].append("person-1"), "decisions의 text-1 항목: 종류가 다른 대상이 함께 지정됨(person-1: 인물)."),
        (lambda s: s["analyses"][0]["affected_targets"].append("person-7"), "A-1의 affected_targets: 존재하지 않는 ID임(person-7)."),
        (lambda s: s["decisions"][0].update(masks=[]), "decisions의 person-1 항목: treatment가 mask인데 masks가 비어 있음."),
        (lambda s: s["decisions"][1].update(masks=[{"scope": "text", "necessity": "required", "time_ranges": None}]), "decisions의 text-1 항목: treatment가 keep인데 masks가 있음."),
        (lambda s: s["decisions"][0]["masks"][0].update(scope="plate"), "decisions의 person-1 항목: plate는 인물 대상에 사용할 수 없음."),
        (lambda s: s["decisions"][0]["masks"][1].update(time_ranges=[(4.0, 1.0)]), "decisions의 person-1 항목: 구간 [4, 1]의 시작이 종료보다 작지 않음."),
        (lambda s: s["decisions"][0]["masks"][1].update(time_ranges=[(1.0, 99.0)]), "decisions의 person-1 항목: 구간 [1, 99]이 영상 길이(0~10.0초)를 벗어남."),
        (lambda s: (s["decisions"][1].update(treatment="mask", masks=[{"scope": "text", "necessity": "required", "time_ranges": [(8.0, 9.0)]}])), "decisions의 text-1 항목: 구간 [8, 9]이 text-1의 등장 구간과 겹치지 않음."),
        (lambda s: s["decisions"][2].update(analysis_ids=["A-1"]), "decisions의 plate-1 항목: analysis_ids 중 affected_targets에 plate-1를 포함하는 법적 분석이 없음."),
        (lambda s: s["decisions"][0].update(reason_ko=" "), "decisions의 person-1 항목: reason_ko가 비어 있음."),
        (lambda s: s["limits"][0].update(about_analyses=[]), "limits의 1번째 항목: about_analyses와 about_targets가 모두 비어 있음."),
    ],
)
def test_what_is_wrong_with_the_form_comes_back_in_the_confirmed_sentence(seen, targets, change, sentence):  # noqa: F811
    assert sentence in checked(seen, targets, change)


def test_every_sentence_the_check_returns_is_a_confirmed_one(seen, targets):  # noqa: F811
    """Whatever the check finds, it says with one of the twenty sentences and names no judgment or next tool."""
    import re

    def broken(s):
        s["analyses"][0].update(authorities=[{"evidence_id": "x#y", "use": "supports", "comparison": None}], question_ids=["Q9"], grounds_ko="")
        s["decisions"][0].update(targets=["person-1", "text-1", "person-8"], masks=[{"scope": "plate", "necessity": "required", "time_ranges": [(5.0, 2.0), (0.0, 50.0)]}], analysis_ids=["A-9"])
        s["decisions"].append({"targets": [], "treatment": "keep", "masks": [], "reason_ko": "", "analysis_ids": [], "cues": []})
        s["limits"].append({"kind": "other", "statement_ko": "", "why_ko": "", "about_analyses": ["A-9"], "about_targets": ["x"], "question_ids": ["Q9"]})

    patterns = [re.compile("^" + re.sub(r"\\\{[a-z]+\\\}", ".+", re.escape(text)) + "$") for text in P.M1_INVALID.values()]
    found = checked(seen, targets, broken)
    assert len(found) >= 12 and all(any(p.match(sentence) for p in patterns) for sentence in found), found
    assert not any(word in sentence for sentence in found for word in ("하세요", "모자이크로", "유지로", "ask_user", "search_law", "get_document", "inspect_visual", "uncertainty로"))


def test_a_judgment_of_a_court_supports_once_it_was_opened_and_quoted_as_written(seen, targets):  # noqa: F811
    def cite(s):
        s["analyses"][0]["authorities"].append({"evidence_id": CASE["id"], "use": "supports", "comparison": {"issue_ko": "a", "holding_ko": "b", "material_facts_ko": "c", "same_ko": "d", "different_ko": "없음", "quote": "초상권 침해에 해당한다"}})

    submission = good()
    cite(submission)
    opened = {"evidence": {LAW["id"]: LAW, CASE["id"]: {**CASE, "opened": True}}, "questions": [CARD]}
    assert casework_m1.validate(submission, opened, run_deps(seen, targets)) == []


# ---------- what the rest of the case is handed ----------


def test_a_submission_becomes_analyses_requirements_keeps_and_linked_limits(seen, targets):  # noqa: F811
    timeline = geometry.Timeline.build([i / 30 for i in range(300)], 10.0, seen.sample_interval, [])
    analyses, requirements, keeps, unresolved = casework_m1.to_contract(good(), {LAW["id"]: LAW}, seen, timeline, [CARD])
    assert [(a["id"], a["applicability"], a["conclusion"], a["question"], a["dependsOn"], a["dependsOnQuestions"]) for a in analyses] == [("A-1", "settled", "판단", "쟁점", ["person-1.consent"], ["Q1"]), ("A-2", "uncertain", "판단 2", "쟁점 2", [], [])]
    assert [c["use"] for c in analyses[0]["citations"]] == ["supports"]
    assert [(r["id"], r["scope"], r["necessity"], r["targets"], r["derivedFrom"]) for r in requirements] == [("REQ-1", "face", "required", ["person-1", "person-2"], ["A-1"]), ("REQ-2", "body", "recommended", ["person-1", "person-2"], ["A-1"])]
    assert requirements[0]["ranges"] == seen.visible["person-1:face"] and requirements[1]["ranges"] and requirements[1]["ranges"][0][0] >= 1.0 and requirements[1]["ranges"][-1][1] <= 4.1
    assert keeps == [{"target": "text-1", "analyses": ["A-1"], "reason": "이유"}, {"target": "plate-1", "analyses": ["A-2"], "reason": "이유"}]
    assert unresolved == [{"item": "근거를 찾지 못함", "assumption": "검색 결과에 없음", "kind": "uncertainty", "aboutAnalyses": ["A-2"], "aboutTargets": [], "questionIds": []}]


# ---------- the whole path on the scripted stand-ins ----------


def to_questions(workspace, fixture=None, **overrides):
    settings, clip = workspace
    manager = manager_for(settings, fixture=fixture)
    case = manager.create(clip, "clip.mp4", overrides={"analyst.structure": "single", "analyst.rules": "m1", **overrides})
    return manager, case


def said_to(case, role: str) -> list[str]:
    return [e["text"] for e in case.events if e["kind"] == "message" and e.get("role") == role]


def checks_of(case) -> list[bool]:
    """Whether each submission passed the format check, in order (the planner's own check is another node's)."""
    return [e["ok"] for e in case.events if e["kind"] == "validator" and e.get("node") == "legal_analyst/validate"]


def results_of(case, name: str) -> list[str]:
    return [e["text"] for e in case.events if e["kind"] == "tool.result" and e["tool"] == name]


def test_a_case_under_rules_m1_asks_per_person_takes_a_typed_answer_and_reaches_the_review(workspace):
    manager, case = to_questions(workspace, **{"vlm.prompts": "cues-v1"})
    assert manager.wait(case, 120) == "AWAITING_ANSWERS", case.detail.get("error")
    rows = [q for q in case.detail["questions"] if q["status"] == "pending"]
    assert [(q["id"], q["factKey"], q["targets"], q.get("group"), q["otherLimit"]) for q in rows] == [("Q1", "purpose.publication_scope", [], None, 200), ("Q2", "person-1.consent.this_use", ["person-1"], "ask.1.2", 200)]
    assert all("impact" not in q or q["impact"] == [] for q in rows)
    manager.resume(case, "questions", {"Q1": "public", "Q2": {"value": "other", "text": "행사 때  구두로 동의함"}}, "답")
    assert manager.wait(case, 120) == "AWAITING_REVIEW", case.detail.get("error")
    detail = case.detail
    assert said_to(case, "system") == [P.M1_SYSTEM_PROMPT]
    first = said_to(case, "user")[0]
    assert first.startswith("[관찰 정보]") and "[사용자 답변]\n- 없음" in first and "[실행 제약]\n- 법률 검색: 질의 합계 12개" in first
    assert results_of(case, "ask_user") == ['사용자 답변:\n- Q1 · purpose.publication_scope: "이 영상을 어디까지 공개할 예정인가요?" → 불특정 다수에게 공개\n- Q2 · consent.this_use · 대상 person-1: "이 인물이 이번 이용에 동의했나요?" → 기타: "행사 때 구두로 동의함"']
    assert [(f["key"], f["value"], f["valueLabel"]) for f in detail["facts"]] == [("purpose.publication_scope", "public", "불특정 다수에게 공개"), ("person-1.consent.this_use", "other", "행사 때 구두로 동의함")]
    assert [(a["applicability"], a["conclusion"], a["dependsOnQuestions"]) for a in detail["analyses"]] == [("settled", "불특정 다수에게 공개한다면 처리해야 함 (고정 응답)", ["Q1", "Q2"])]
    assert [(r["scope"], r["necessity"], r["targets"]) for r in detail["requirements"]] == [("face", "required", ["person-1"]), ("text", "required", ["text-1"])] and detail["keeps"] == []
    assert {d["targetId"]: d["method"] for d in detail["plan"]["decisions"]} == {"person-1": "mosaic", "text-1": "mosaic"}
    kept = json.loads((case.dir / "analyst" / "m1-submissions.json").read_text(encoding="utf-8"))  # every accepted submission, as it was submitted
    assert len(kept) == 1 and set(kept[0]) == {"analyses", "decisions", "limits"} and kept[0]["analyses"][0]["conclusion_ko"].startswith("불특정 다수에게 공개한다면")
    assert checks_of(case) == [True]
    manager.close()


def test_a_submission_in_bad_form_comes_back_as_the_result_of_finalize_and_the_next_one_passes(workspace):
    manager, case = to_questions(workspace, fixture=Fixture(ask=False, bad_first_submission=True))
    assert manager.wait(case, 120) == "AWAITING_REVIEW", case.detail.get("error")
    returned, accepted = results_of(case, "finalize")
    assert returned == "제출이 접수되지 않음.\n\n입력 필드에 정의된 형식에 대한 검증 결과임. 법적 판단의 타당성은 검증 대상이 아님.\n\n- A-1: 근거로 등록되지 않은 ID임(unknown#없는근거).\n\n남은 재제출 횟수: 2회."  # no sentence about a missing support: the scripted run linked an uncertainty to the analysis
    assert accepted == "제출이 접수됨." and checks_of(case) == [False, True]
    assert len(said_to(case, "user")) == 1  # the check's result is a tool result, not another message
    manager.close()


def test_a_run_whose_submission_never_passes_fails_and_nothing_is_masked_in_its_place(workspace, monkeypatch):
    monkeypatch.setattr(casework_m1, "validate", lambda submission, state, deps: ["A-1: supports 근거가 없음."])
    manager, case = to_questions(workspace, fixture=Fixture(ask=False))
    assert manager.wait(case, 120) == "FAILED"
    assert "AnalysisFailed" in case.detail["error"] and "3번 통과하지 못했습니다" in case.detail["error"]
    assert not case.detail.get("requirements") and not (case.detail.get("plan") or {}).get("decisions")
    assert [text.splitlines()[-1] for text in results_of(case, "finalize")] == ["남은 재제출 횟수: 2회.", "남은 재제출 횟수: 1회.", "제출이 접수되지 않음."]
    manager.close()


def test_an_answer_changed_in_the_review_is_analysed_again_with_the_earlier_submission_in_view(workspace):
    manager, case = to_questions(workspace)
    assert manager.wait(case, 120) == "AWAITING_ANSWERS"
    manager.resume(case, "questions", {"Q1": "public", "Q2": "given"}, "답")
    assert manager.wait(case, 120) == "AWAITING_REVIEW"
    manager.resume(case, "review", {"action": "answers", "answers": {"Q1": "private"}}, "답변 수정")
    assert manager.wait(case, 120) == "AWAITING_REVIEW", case.detail.get("error")
    again = said_to(case, "user")[-1]
    assert '[재평가]\n사용자 검토 과정에서 변경된 답변:\n- Q1 · purpose.publication_scope: "이 영상을 어디까지 공개할 예정인가요?": 불특정 다수에게 공개 → 공개하지 않고 보관(다른 사람에게 보여 주지 않음)' in again
    assert '"conclusion_ko": "불특정 다수에게 공개한다면 처리해야 함 (고정 응답)"' in again and "- 사용자 질문(ask_user): 이번 실행에서는 사용할 수 없음." in again
    assert case.detail["requirements"] == [] and [k["target"] for k in case.detail["keeps"]] == ["person-1", "text-1"]  # the scripted judgement keeps everything in a video that stays private
    manager.close()


def test_the_cards_asked_before_the_analysis_reach_rules_m1_as_answers_with_their_key_and_person(workspace):
    manager, case = to_questions(workspace, **{"analyst.intake": "people-v1"})
    assert manager.wait(case, 120) == "AWAITING_ANSWERS"
    manager.resume(case, "questions", {"Q1": "visitor", "Q2": "not_given"}, "사람 확인")
    assert manager.wait(case, 120) == "AWAITING_ANSWERS", case.detail.get("error")
    first = said_to(case, "user")[0]
    assert '[사용자 답변]\n- Q1 · identity · 대상 person-1: "이 사람은 누구인가요?" → 함께 찍힌 손님 · 방문객\n- Q2 · consent · 대상 person-1: "이번에 하려는 이 영상의 이용에 이 사람이 동의했나요?" → 받지 않음' in first
    assert "동의는 사용자가 아는 사실일 뿐" not in first and "포함되지 않은 인물" not in first  # no note about the cards, and nobody was left out
    manager.close()
