"""The people check before the analysis (core/intake.py, part analyst.intake; design 21 §12.6, ADR-0019): whom it
asks, the two cards, and a case that goes through it before the analyst."""
from types import SimpleNamespace

import pytest
from tests.conftest import make_clip, manager_for  # noqa: F401

from privframe.core.analyst import intake
from privframe.core.contracts import PersonGroup, SegmentInfo, Track, TrackPoint, VideoUnderstanding
from privframe.core.infra.fixture import Fixture
from privframe.core.video.nodes import describe_more
from privframe.core.infra.runtime import ModelCallError

ASSET = SimpleNamespace(meta=SimpleNamespace(duration_s=10.0, display_height=1000))


def person(number: int, depiction: str | None = "present", *, shown=(0.0, 10.0), prominence: float | None = None, described: bool = True) -> PersonGroup:
    attributes = {"description_ko": f"사람 {number}", "position_ko": "가운데", "role_cues": ["계산대 안쪽"]} if described else {}
    if described and depiction:
        attributes["depiction"] = depiction
    return PersonGroup(id=f"person-{number}", face_tracks=[f"F{number}"], attributes=attributes, prominence=prominence if prominence is not None else 1.0 / number)


def scene(*people: PersonGroup, hidden=()) -> VideoUnderstanding:
    tracks = [Track(id=f"F{p.id.split('-')[1]}", kind="face", segment="S1", points=[TrackPoint(f=0, t=0.0, box=(0, 0, 100, 200))]) for p in people]
    visible = {f"{p.id}:face": ([] if p.id in hidden else [(0.0, 10.0)]) for p in people} | {f"{p.id}:body": [] for p in people}
    return VideoUnderstanding(persons=list(people), tracks=tracks, visible=visible, segments=[SegmentInfo(id="S1", start=0, end=10, start_frame=0, end_frame=119, label="가게 계산대", description={"setting": "작은 가게", "activity": "결제"})])


def services(picks=None, fail=False):
    """The model calls of the check go through the fixture stand-in; `picks` are its answer when given."""

    def answer(slot, schema, payload):
        if fail:
            raise ModelCallError("응답 없음")
        if picks is None:
            return Fixture().json(slot, schema, payload)
        return schema.model_validate({"people": [{"id": i, "role": r, "reason": "이유"} for i, r in picks.items()]})

    return SimpleNamespace(is_fixture=lambda slot: True, fixture=SimpleNamespace(json=answer), check_budget=lambda: None, charge=lambda *a, **k: None)


def test_only_people_present_and_described_are_asked():
    seen = scene(person(1), person(2, "printed_or_screen"), person(3, described=False), person(4, "unclear"), person(5), hidden={"person-5"})
    ask, others = intake.askable(intake.people(seen, ASSET))
    assert [p["id"] for p in ask] == ["person-1", "person-4"]  # an unclear one is asked: a real person left out could not be asked at all
    assert others == [{"target": "person-2", "reason": "포스터 · 화면 속 사람으로 보임"}, {"target": "person-3", "reason": "영상 모델의 설명이 없는 덜 두드러진 사람"}]
    found = intake.people(seen, ASSET)
    assert "person-5" not in {p["id"] for p in found}  # never on screen: nothing to ask about
    assert (found[0]["shown"], found[0]["faceSeconds"], found[0]["maxFace"]) == (1.0, 10.0, 0.2)


def test_up_to_four_people_are_all_asked_without_a_model_call():
    seen = scene(*(person(n) for n in range(1, 5)))
    ask, _ = intake.askable(intake.people(seen, ASSET))
    chosen, others, how = intake.select(seen, ask, services(fail=True))  # a call would fail: none is made
    assert (chosen, others, how) == (["person-1", "person-2", "person-3", "person-4"], [], {"how": "all"})


def test_more_people_are_picked_by_a_model_and_one_it_cannot_place_is_asked():
    seen = scene(*(person(n) for n in range(1, 8)))
    ask, _ = intake.askable(intake.people(seen, ASSET))
    picks = {"person-1": "main", "person-2": "unsure", "person-3": "passerby", "person-4": "main", "person-5": "main", "person-6": "main", "person-7": "main"}
    chosen, others, how = intake.select(seen, ask, services(picks))
    assert chosen == ["person-1", "person-2", "person-4", "person-5", "person-6", "person-7"] and how["how"] == "model"
    assert others == [{"target": "person-3", "reason": "행인으로 봄: 이유"}]
    # eight to ask: six on the card, the rest said so
    seen = scene(*(person(n) for n in range(1, 9)))
    ask, _ = intake.askable(intake.people(seen, ASSET))
    chosen, others, _ = intake.select(seen, ask, services())
    assert len(chosen) == 6 and others == [{"target": "person-7", "reason": "한 카드에 6명까지"}, {"target": "person-8", "reason": "한 카드에 6명까지"}]
    # the call failed: the most prominent are asked, nobody is left out for that reason alone
    chosen, others, how = intake.select(seen, ask, services(fail=True))
    assert chosen == [f"person-{n}" for n in range(1, 7)] and how["how"] == "fallback"


def test_the_model_reads_the_scene_the_descriptions_and_the_measured_values_but_no_looks():
    seen = scene(*(person(n) for n in range(1, 6)))
    seen.persons[0].attributes["appearance"] = [{"kind": "hair", "description": "분홍 리본", "distinctive": "yes"}]
    ask, _ = intake.askable(intake.people(seen, ASSET))
    text = intake._person_lines(ask)
    assert "화면에 나온 시간 100%" in text and "계산대 안쪽" in text and "그 자리에 있는 사람" in text and "분홍 리본" not in text
    assert "결제" in intake._scene_lines(seen)


def test_two_cards_one_row_per_person_numbered_after_the_questions_the_case_has():
    seen = scene(person(1), person(2))
    found = intake.people(seen, ASSET)
    asked = intake.questions(["person-1", "person-2"], found, start=2)
    assert [(q.id, q.fact_key, q.group, q.round, q.targets) for q in asked] == [
        ("Q3", "person-1.identity", "intake.identity", 0, ["person-1"]),
        ("Q4", "person-2.identity", "intake.identity", 0, ["person-2"]),
        ("Q5", "person-1.consent", "intake.consent", 0, ["person-1"]),
        ("Q6", "person-2.consent", "intake.consent", 0, ["person-2"]),
    ]
    assert [o.value for o in asked[0].options] == ["uploader", "filming_side", "recipient", "visitor", "other_known", "stranger"]
    assert [o.value for o in asked[2].options] == ["given", "not_given", "refused", "not_applicable"]
    assert asked[0].frame_at == 0.0 and "동의" not in asked[0].prompt and "누구" not in asked[2].prompt  # one fact per question


def test_people_are_described_until_six_present_ones_when_a_poster_took_a_place():
    persons = [PersonGroup(id=f"person-{n}", prominence=1.0 / n) for n in range(1, 16)]
    first = {f"person-{n}": {"depiction": "printed_or_screen" if n in (2, 3) else "present"} for n in range(1, 7)}
    told = []

    def describe(p):
        told.append(p.id)
        return {"depiction": "printed_or_screen" if p.id == "person-7" else "present"}

    more = describe_more(persons, first, describe)
    assert told == ["person-7", "person-8", "person-9"]  # 4 present among the six, then a poster, then two more present
    assert describe_more(persons, {f"person-{n}": {"depiction": "present"} for n in range(1, 7)}, describe) == {}  # none took a place
    posters = {f"person-{n}": {"depiction": "printed_or_screen"} for n in range(1, 7)}
    assert len(describe_more(persons, posters, lambda p: {"depiction": "printed_or_screen"})) == 6  # twelve in all at most
    assert set(more) == {"person-7", "person-8", "person-9"}


@pytest.fixture
def checked(workspace):
    settings, clip = workspace
    manager = manager_for(settings)
    case = manager.create(clip, "clip.mp4", overrides={"analyst.structure": "single", "analyst.rules": "r2", "analyst.intake": "people-v1"})
    yield manager, case
    manager.close()


def test_a_case_asks_the_two_cards_before_the_analyst_and_the_answers_are_facts(checked):
    manager, case = checked
    assert manager.wait(case, 120) == "AWAITING_ANSWERS"
    cards = [q for q in case.detail["questions"] if q["status"] == "pending"]
    assert [(q["id"], q["factKey"], q["group"], q["round"]) for q in cards] == [("Q1", "person-1.identity", "intake.identity", 0), ("Q2", "person-1.consent", "intake.consent", 0)]
    assert case.detail["intake"] == {"asked": ["person-1"], "others": [], "how": "all"}
    assert not any(e["kind"] == "node.start" and e.get("node") == "legal_analyst" for e in case.events)  # the analyst has not started
    manager.resume(case, "questions", {"Q1": "visitor", "Q2": "not_given"}, "사람 확인")
    assert manager.wait(case, 120) == "AWAITING_ANSWERS"
    facts = {f["key"]: (f["value"], f["questionId"]) for f in case.detail["facts"]}
    assert facts == {"person-1.identity": ("visitor", "Q1"), "person-1.consent": ("not_given", "Q2")}
    asked = next(q for q in case.detail["questions"] if q["status"] == "pending")
    assert (asked["id"], asked["round"], asked.get("group")) == ("Q3", 1, None)  # the analyst's own first batch is still its first
    brief = next(e["text"] for e in case.events if e["kind"] == "message" and e.get("role") == "user")
    assert "Q1 person-1.identity = visitor" in brief and "동의는 사용자가 아는 사실일 뿐입니다" in brief and "묻지 않은 사람" not in brief
    manager.resume(case, "questions", {asked["id"]: "public"}, "Q3=public")
    assert manager.wait(case, 120) == "AWAITING_REVIEW"


def test_a_case_without_the_check_tells_the_analyst_nothing_about_it(workspace):
    settings, clip = workspace
    manager = manager_for(settings)
    case = manager.create(clip, "clip.mp4", overrides={"analyst.structure": "single", "analyst.rules": "r2"})  # the tests' default: no check
    assert manager.wait(case, 120) == "AWAITING_ANSWERS"
    brief = next(e["text"] for e in case.events if e["kind"] == "message" and e.get("role") == "user")
    assert "분석 전에 물은 것" not in brief and not any(q.get("group") for q in case.detail["questions"])
    manager.close()
