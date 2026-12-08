"""F1/F4: r2o adds typed answers and rejects conflicting choices, without changing r2."""
from hashlib import sha256

import pytest
import yaml

from privframe.core.analyst import prompts
from privframe.core.analyst.agents import analyst, casework
from privframe.core.analyst.agents.casework import OptionIn
from privframe.service import goldset, responder
from tests.analyst.test_core_casework import context, deps_for, question
from tests.conftest import PIPELINE
from tests.workflow.test_core_planner import seen, targets  # noqa: F401


def make_question():
    return question("consent", {"yes": [], "no": [("person-1", "face")]})


def test_other_is_automatic_and_preserved(seen, targets):  # noqa: F811
    for rules in ("r2", "r2o"):
        keep, removed = casework.gate([make_question()], {}, deps_for(seen, targets, rules=rules))
        assert not removed and len(keep) == 1
        q = keep[0]
        assert [o.value for o in q.options] == ["yes", "no"]
        assert q.other_limit == (200 if rules == "r2o" else None)
        if rules == "r2o":
            answered, facts = analyst.apply_answers(keep, {q.id: {"value": "other", "text": "  학교   내부 교육  "}})
            assert answered[0].wire()["answerText"] == "학교 내부 교육"
            assert facts[0].value == "other" and facts[0].value_label == "학교 내부 교육"
            assert "학교 내부 교육" in casework._answer_line(q, other_enabled=True)
            assert casework.consistency([q.wire()], []) == []


@pytest.mark.parametrize("value", ["other", "unknown", "later", " OTHER "])
def test_reserved_option_rejected(seen, targets, value):  # noqa: F811
    item = make_question()
    item.options.append(OptionIn(value=value, label="추가"))
    keep, removed = casework.gate([item], {}, deps_for(seen, targets, rules="r2o"))
    assert not keep and "예약어" in removed[0].removed_reason


@pytest.mark.parametrize("value,label", [("yes", "별도"), (" YES ", "별도"), ("maybe", "yes")])
def test_duplicate_option_rejected(seen, targets, value, label):  # noqa: F811
    item = make_question()
    item.options.append(OptionIn(value=value, label=label))
    keep, removed = casework.gate([item], {}, deps_for(seen, targets, rules="r2o"))
    assert not keep and "중복" in removed[0].removed_reason


def test_r2_gate_is_unchanged_and_r2o_preserves_context(seen, targets):  # noqa: F811
    item = question("role", {"staff": [], "other": [("person-1", "face")]})
    assert casework.gate([item], {}, deps_for(seen, targets, rules="r2"))[0]
    assert not casework.gate([item], {}, deps_for(seen, targets, rules="r2o"))[0]
    asked = context("purpose", {"post": "게시", "deliver": "전달"})
    kept, _ = casework.gate([asked], {}, deps_for(seen, targets, rules="r2o"))
    assert kept[0].context_only and kept[0].other_limit == 200


def test_condition_has_only_one_variable_and_prompt_is_opt_in():
    conditions = yaml.safe_load((PIPELINE.parent / "eval" / "conditions.yaml").read_text(encoding="utf-8"))["conditions"]
    base, new = conditions["single-r2"], conditions["single-r2o"]
    assert new["params"] == base["params"]
    assert new["selections"] == {**base["selections"], "analyst.rules": "r2o"}
    old_prompt = casework.system_prompt(search=True, question_rounds=3, rules="r2")
    new_prompt = casework.system_prompt(search=True, question_rounds=3, rules="r2o")
    assert "[기타 직접 입력]" not in old_prompt and "[기타 직접 입력]" in new_prompt


@pytest.mark.parametrize(
    "search, previous_r2o_digest",
    [
        (False, "5e9bf3898699e38df3396216a25808c706f2d00bc969156ed72534820ae8feff"),
        (True, "e7564e367556334d8a8d25991d8e22e06c9c1a9a71f89c6d4c07413ef89afb23"),
    ],
)
def test_live_prompt_adds_plate_guidance_only_for_r2o_with_a_plate(seen, targets, search, previous_r2o_digest):  # noqa: F811
    non_plate_targets = [target for target in targets if target["kind"] != "plate"]
    no_plate = seen.model_copy(update={"plates": []})
    without = casework.CaseworkControl(deps_for(no_plate, non_plate_targets, search=search, rules="r2o")).prompt
    assert sha256(without.encode("utf-8")).hexdigest() == previous_r2o_digest

    with_plate = casework.CaseworkControl(deps_for(seen, targets, search=search, rules="r2o")).prompt
    assert "이 영상이나 번호판이 특정 개인(차주 또는 고객)과 연결되는지" in with_plate
    assert "대여 여부는 단서로만 쓰세요" in with_plate
    assert with_plate.replace(prompts.SINGLE_R2O_PLATE_QUESTION, "", 1) == without

    r2 = casework.CaseworkControl(deps_for(seen, targets, search=search, rules="r2")).prompt
    assert r2 == casework.system_prompt(search=search, question_rounds=3, rules="r2")


@pytest.mark.parametrize(
    "variant, fact, card_text, selected, judgment",
    [
        (None, "not_rented", "특정 고객의 이용과 관계없는 영상이다", "unlinked", "must_keep"),
        ("V1", "renter_record", "이 고객의 이름 · 연락처 · 주소와 차량 등록번호를 함께 기록해 관리한다", "linked", "must_mask"),
    ],
    ids=["R04", "R04-V1"],
)
def test_plate_link_question_with_mock_card_reply(seen, targets, variant, fact, card_text, selected, judgment):  # noqa: F811
    directory = PIPELINE.parents[1] / "evalsets" / "privframe-rag-v1" / "R04"
    gold = goldset.load(directory, variant=variant)
    item = question("plate.customer_link", {"unlinked": [], "linked": [("plate-1", "plate")]}, targets_=("plate-1",))
    item.prompt_ko = "이 영상이나 번호판이 특정 개인 고객의 이용과 연결되나요? 연결된다면 어떤 정보로 확인할 수 있나요?"
    item.options = [
        OptionIn(value="unlinked", label="특정 개인과 연결되지 않음"),
        OptionIn(value="linked", label="계약서나 고객 기록으로 특정 개인과 연결됨"),
    ]
    kept, removed = casework.gate([item], {}, deps_for(seen, targets, rules="r2o"))
    assert not removed
    (asked,) = kept

    def mock_reply(instructions, material):
        assert instructions == responder.INSTRUCTIONS_TYPED
        assert item.prompt_ko in material and card_text in material
        return [{"id": asked.id, "answer": selected, "on_card": True, "option_fits": True, "facts": [fact]}]

    answerer = responder.CardResponder(gold, mock_reply, typed_chooser=mock_reply)
    answers, _ = answerer.questions([asked.wire()], {"plate-1": "V1"})
    answered, _ = analyst.apply_answers(kept, answers)
    assert answered[0].answer == selected
    assert next(option.label for option in item.options if option.value == selected) in casework._answer_line(
        answered[0], other_enabled=True
    )
    expected_elements = [{"target": "plate-1", "scope": "plate", "ranges": []}] if judgment == "must_mask" else []
    assert next(impact.elements for impact in answered[0].impact if impact.option == selected) == expected_elements
    assert next(decision.label for decision in gold.decisions if decision.target == "V1") == judgment
