"""vlm.prompts independent-v3-boxed-crops: the user's field revision of 2026-12-09. The scene answer has no
privacy_contexts, the person answer no description_ko and no kind on its appearance items; the images are those of
independent-v2-boxed-crops, and the V2 texts and answers stay as they were measured. No credentials, no network."""

import hashlib
import json
import re

import pytest
from pydantic import ValidationError

from privframe.core.analyst import knowledge
from privframe.core.analyst.linked_observations import project
from privframe.core.contracts import PersonGroup, SegmentInfo, VideoUnderstanding
from privframe.core.contracts.video import INDEPENDENT_PROMPTS, INDEPENDENT_V3_BOXED_CROPS
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
from privframe.core.video.analysis.person import prompts as person_prompts
from privframe.core.video.analysis.scene import prompts as scene_prompts
from privframe.core.video.fixture import VideoFixture
from privframe.core.video.observations.understanding import build_targets
from privframe.core.video.vlm import client as vlm, linked as vlm_v2
from tests.conftest import PIPELINE
from tests.video.test_vlm_boxed_crops_and_repair import _route
from tests.video.test_vlm_v2 import graph_inputs, load, track

# The texts as the user gave them on 2026-12-09 (not measured yet). A change to them is a new candidate.
V3 = {"PERSON_PROMPT_V3_BOXED_CROPS": "d6a89f070b20257b", "SCENE_PROMPT_V3": "51b46a4fab19ca9a"}


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def test_the_v3_texts_are_the_ones_the_user_gave():
    assert digest(person_prompts.PERSON_PROMPT_V3_BOXED_CROPS) == V3["PERSON_PROMPT_V3_BOXED_CROPS"]
    assert digest(scene_prompts.SCENE_PROMPT_V3) == V3["SCENE_PROMPT_V3"]


@pytest.mark.parametrize(("text", "answer"), [
    (person_prompts.PERSON_PROMPT_V3_BOXED_CROPS, vlm_v2.PersonObservationV3),
    (scene_prompts.SCENE_PROMPT_V3, vlm_v2.SceneAnswerV3),
])
def test_the_v3_texts_ask_for_exactly_the_fields_their_answers_take(text, answer):
    assert re.findall(r'^  "(\w+)":', text, flags=re.M) == list(answer.model_fields)


def test_the_removed_fields_are_gone_from_the_texts_and_the_images_are_still_boxed_crops():
    person, scene = person_prompts.PERSON_PROMPT_V3_BOXED_CROPS, scene_prompts.SCENE_PROMPT_V3
    assert "description_ko" not in person and '"kind"' not in person
    assert "privacy_contexts" not in scene
    assert person.startswith(person_prompts._V2_IMAGES_BOXED_CROPS + "\n\n")
    assert list(vlm_v2.AppearanceV3.model_fields) == ["description", "body_region", "visual_salience"]


def test_the_v3_answers_reject_the_removed_fields():
    fixture = VideoFixture()
    segment = SegmentInfo(id="S1", start=0, end=1, start_frame=0, end_frame=10)
    scene = vlm_v2.fixture_answer("vlm.scene.v3", fixture, segment)
    assert vlm_v2.SceneAnswerV3.model_validate(scene).model_dump() == scene
    with pytest.raises(ValidationError):
        vlm_v2.SceneAnswerV3.model_validate({**scene, "privacy_contexts": []})
    person = vlm_v2.fixture_answer("vlm.person.v3.independent", fixture, PersonGroup(id="P1"))
    item = {"description": "검은 모자", "body_region": "머리", "visual_salience": "high"}
    vlm_v2.PersonObservationV3.model_validate({**person, "appearance": [item]})
    for wrong in ({**person, "description_ko": "성인"}, {**person, "appearance": [{**item, "kind": "hair"}]}):
        with pytest.raises(ValidationError):
            vlm_v2.PersonObservationV3.model_validate(wrong)
    # the V2 answers are as they were
    assert "privacy_contexts" in vlm_v2.SceneAnswer.model_fields and "description_ko" in vlm_v2.PersonObservation.model_fields


def test_v3_sends_its_own_texts_and_schemas_with_the_same_boxed_crops(tmp_path, monkeypatch):
    vision, scene, _ = graph_inputs(tmp_path, "openrouter")
    vision.services.part("vlm.prompts").candidate.id = INDEPENDENT_V3_BOXED_CROPS
    v3 = vlm.Vision(vision.services, vision.asset, evidence_dir=tmp_path / "v3")
    v3.frame = vision.frame
    assert v3.v2 and v3.boxed_crops and INDEPENDENT_V3_BOXED_CROPS in INDEPENDENT_PROMPTS

    answer = vlm_v2.fixture_answer("vlm.scene.v3", VideoFixture(), scene)
    sent = _route(monkeypatch, [(json.dumps(answer, ensure_ascii=False), "stop")])
    assert v3.describe_segment(scene) == answer
    assert sent[0]["messages"][0]["content"][0]["text"].startswith(scene_prompts.SCENE_PROMPT_V3 + "\n\n[이번 입력의 이미지 순서 및 관찰 자료]\n")
    assert sent[0]["response_format"]["json_schema"]["name"] == "vlm_scene_v3"

    person = PersonGroup(id="P1", body_tracks=["B1"])
    tracks = [track("B1", "person", "S1", [(1, (4, 4, 14, 16), 0.9), (3, (6, 5, 14, 16), 0.8), (5, (8, 6, 14, 16), 0.7)])]
    answer = vlm_v2.fixture_answer("vlm.person.v3.independent", VideoFixture(), person)
    sent = _route(monkeypatch, [(json.dumps(answer, ensure_ascii=False), "stop")])
    assert v3.describe_person(person, tracks) == answer
    assert sent[0]["messages"][0]["content"][0]["text"].startswith(person_prompts.PERSON_PROMPT_V3_BOXED_CROPS + "\n\n[이번 입력의 이미지 순서 및 관찰 자료]\n")
    assert sent[0]["response_format"]["json_schema"]["name"] == "vlm_person_v3_independent"
    assert [i["role"] for i in load(v3.last_evidence_path / "input.json")["images"]] == ["crop"] * 3


def test_v3_observations_reach_the_targets_and_the_analyst_without_the_removed_fields():
    attributes = {"depiction": "present", "age_band": "adult", "position_ko": "접수대 왼쪽 끝",
                  "appearance": [{"description": "노란 우비", "body_region": "상체", "visual_salience": "high"}],
                  "role_cues": [], "observed_actions": ["번호표를 받음"], "privacy_contexts": ["진료 접수표를 들고 있음"],
                  "linked_cues": [], "uncertainties": []}
    description = {"label_ko": "접수 창구", "place_type": "hospital", "setting": "병원 접수 창구", "scene_description": "줄을 선다",
                   "contextual_cues": ["창구 번호 3"], "recording_context": "천장 높이의 고정 시점", "person_descriptions": [], "uncertainties": []}
    u = VideoUnderstanding(segments=[SegmentInfo(id="S1", start=0, end=1, start_frame=0, end_frame=10, description=description)],
                           persons=[PersonGroup(id="person-1", attributes=attributes)],
                           provenance={"vlm.prompts": INDEPENDENT_V3_BOXED_CROPS}, linked_observations={})
    target = build_targets(u)[0]
    assert target.cues == ["노란 우비"]  # no kind label in front of it
    assert target.cue_items[0]["kind"] == "" and target.cue_items[0]["visual_salience"] == "high"
    assert target.detail == "성인으로 보임 · 얼굴은 검출되지 않음" and target.position == "접수대 왼쪽 끝"
    assert "sensitive" in knowledge.observation_signals(u)  # from the person's privacy_contexts alone
    text = project(u, [], 1).text
    assert "[관찰 · V2]" in text and "  사생활 맥락·관찰 근거 | " in text and "  촬영 상황 | " in text
    assert "인물 설명 | " not in text


def test_v7_is_v6_with_only_the_v3_fields():
    catalog = load_catalog(PIPELINE)
    v6, v7 = (resolve(catalog, load_profile(PIPELINE, p)) for p in ("service-yolo-plate-fusion-v6", "service-yolo-plate-fusion-v7"))
    assert {s for s in v6.parts if v6.part(s).candidate.id != v7.part(s).candidate.id} == {"vlm.prompts"}
    assert v7.part("vlm.prompts").candidate.id == INDEPENDENT_V3_BOXED_CROPS and v6.params == v7.params
