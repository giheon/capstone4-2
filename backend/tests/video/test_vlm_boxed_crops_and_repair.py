"""ADR-0025: the person in boxed crops only (vlm.prompts independent-v2-boxed-crops) and the narrow repair of a
reply that is the same JSON object twice or one fenced object. No credentials, no network."""

import json

import httpx
import numpy as np
import pytest

from privframe.core.contracts import PersonGroup
from privframe.core.contracts.video import INDEPENDENT_V2, INDEPENDENT_V2_BOXED_CROPS
from privframe.core.video.analysis.person import prompts as person_prompts
from privframe.core.video.analysis.person.description import box_band, box_crop, crops_only
from privframe.core.video.fixture import VideoFixture
from privframe.core.video.vlm import client as vlm, linked as vlm_v2, replies
from tests.video.test_vlm_v2 import graph_inputs, load, track

A = json.dumps({"k": 1, "l": [1, 2]}, ensure_ascii=False)
B = json.dumps({"l": [1, 2], "k": 1}, indent=1)  # the same value with other spacing and key order


@pytest.mark.parametrize(
    ("text", "want"),
    [
        (A, ("none", A)),
        ("```json\n" + A + "\n```", ("fence", A)),
        ("```\n" + A + "\n```", ("fence", A)),
        (A + "\n" + A, ("duplicate", A)),
        (A + B, ("duplicate", A)),
        (A + "\n" + A + "\n" + A, ("duplicate", A)),
        ("```json\n" + A + "\n" + A + "\n```", ("fence+duplicate", A)),
        (A + json.dumps({"k": 2, "l": [1, 2]}), ("duplicate-different", None)),
        (A + A[:-5], ("repeat-prefix", None)),
        (A + " trailing words", ("trailing-other", None)),
        (A[:-3], ("not-json", None)),
        ("[1, 2]", ("not-json", None)),
        ("text before " + A, ("not-json", None)),
    ],
)
def test_only_a_fence_or_copies_of_the_same_object_are_repaired(text, want):
    assert replies.repair(text) == want


def _route(monkeypatch, contents):
    """OpenRouter answering `contents` in turn, each (text, finish_reason)."""
    sent = []

    def post(url, *, json, headers, timeout):
        text, finish = contents[len(sent)]
        sent.append(json)
        return httpx.Response(200, json={"choices": [{"message": {"content": text}, "finish_reason": finish}],
                                         "usage": {"prompt_tokens": 10, "completion_tokens": 2, "cost": 0.001}})

    monkeypatch.setattr(vlm.httpx, "post", post)
    return sent


def _attempts(path):
    return [json.loads(line) for line in (path / "attempts.jsonl").read_text().splitlines()]


@pytest.mark.parametrize(
    ("first", "kind"),
    [
        (lambda a: a + "\n" + a, "duplicate"),
        (lambda a: a + json.dumps(json.loads(a), indent=2), "duplicate"),
        (lambda a: "```json\n" + a + "\n```", "fence"),
    ],
)
def test_a_repaired_reply_is_accepted_on_the_same_attempt_and_marked(tmp_path, monkeypatch, first, kind):
    vision, scene, charges = graph_inputs(tmp_path, "openrouter")
    answer = vlm_v2.fixture_answer("vlm.scene.v2", VideoFixture(), scene)
    sent = _route(monkeypatch, [(first(json.dumps(answer, ensure_ascii=False)), "stop")])
    assert vision.describe_segment(scene) == answer
    assert len(sent) == len(charges) == 1
    attempts = _attempts(vision.last_evidence_path)
    assert [(a["status"], a.get("recovered")) for a in attempts] == [("accepted", kind)]


def test_an_unbroken_reply_is_accepted_as_before_without_a_mark(tmp_path, monkeypatch):
    vision, scene, _ = graph_inputs(tmp_path, "openrouter")
    answer = vlm_v2.fixture_answer("vlm.scene.v2", VideoFixture(), scene)
    _route(monkeypatch, [(json.dumps(answer), "stop")])
    assert vision.describe_segment(scene) == answer
    assert [(a["status"], "recovered" in a) for a in _attempts(vision.last_evidence_path)] == [("accepted", False)]


def test_two_different_answers_a_cut_reply_and_a_schema_error_still_fail(tmp_path, monkeypatch):
    vision, scene, _ = graph_inputs(tmp_path, "openrouter")
    answer = vlm_v2.fixture_answer("vlm.scene.v2", VideoFixture(), scene)
    text = json.dumps(answer)
    other = json.dumps({**answer, "setting": answer["setting"] + " (다름)"})
    wrong = json.dumps({**answer, "place_type": "bogus"})
    _route(monkeypatch, [
        (text + other, "stop"),  # choosing between two answers is not a repair
        (text + text, "length"),  # a cut reply is never repaired
        ("```json\n" + wrong + "\n```", "stop"),  # the repaired text meets the same schema
    ])
    assert vision.describe_segment(scene) == {}
    attempts = _attempts(vision.last_evidence_path)
    assert [a["status"] for a in attempts] == ["invalid_response"] * 3
    assert not any("recovered" in a for a in attempts)
    assert load(vision.last_evidence_path / "result.json")["status"] == "failed"


def test_a_box_is_drawn_just_outside_the_detection_box_on_the_crop_pixels():
    crop = np.full((21, 19, 3), 25, dtype=np.uint8)
    row = {"box": [4, 4, 14, 16], "crop_box": [1, 1, 19, 21]}
    boxed = box_crop(crop, row, max_side=768)
    band = np.zeros(crop.shape[:2], dtype=bool)
    band[2:20, 2:18] = True  # one pixel outside the box (3..17, 3..19 in crop pixels)
    band[3:19, 3:17] = False
    assert (boxed[band] == (0, 0, 255)).all()
    assert (boxed[~band] == 25).all()  # inside and outside the band the crop is untouched
    assert (crop == 25).all()
    assert box_band(14, 16) == 1 and box_band(60, 200) == 3 and box_band(1, 1) == 1


def test_the_band_keeps_its_width_in_the_sent_image_when_the_crop_is_reduced():
    crop = np.full((1536, 600, 3), 25, dtype=np.uint8)  # reduced by half to 768 when sent
    row = {"box": [100, 100, 400, 1300], "crop_box": [0, 0, 600, 1536]}
    boxed = box_crop(crop, row, max_side=768)
    assert box_band(200, 650) == 3  # in the sent image
    assert (boxed[100, 94:100] == (0, 0, 255)).all() and (boxed[100, 93] == 25).all()  # 6 crop px = 3 sent px


def test_boxed_crops_send_no_whole_frame_and_their_own_first_paragraph(tmp_path, monkeypatch):
    vision, _, _ = graph_inputs(tmp_path, "openrouter")
    vision.services.part("vlm.prompts").candidate.id = INDEPENDENT_V2_BOXED_CROPS
    boxed = vlm.Vision(vision.services, vision.asset, evidence_dir=tmp_path / "boxed")
    boxed.frame = vision.frame
    person = PersonGroup(id="P1", body_tracks=["B1"])
    tracks = [track("B1", "person", "S1", [(1, (4, 4, 14, 16), 0.9), (3, (6, 5, 14, 16), 0.8), (5, (8, 6, 14, 16), 0.7)])]
    answer = vlm_v2.fixture_answer("vlm.person.v2.independent", VideoFixture(), person)
    sent = _route(monkeypatch, [(json.dumps(answer), "stop")])
    assert boxed.describe_person(person, tracks) == answer
    inputs = load(boxed.last_evidence_path / "input.json")
    assert [(i["role"], i["image_index"], i["frame_index"]) for i in inputs["images"]] == [("crop", 1, 1), ("crop", 2, 3), ("crop", 3, 5)]
    prompt = sent[0]["messages"][0]["content"][0]["text"]
    assert prompt.startswith(person_prompts.PERSON_PROMPT_V2_BOXED_CROPS + "\n\n[이번 입력의 이미지 순서 및 관찰 자료]\n")
    assert sent[0]["response_format"]["json_schema"]["name"] == "vlm_person_v2_independent"
    assert len(sent[0]["messages"][0]["content"]) == 1 + 3

    # independent-v2 sends the boxed whole frame first and its own paragraph, unchanged
    vision.services.part("vlm.prompts").candidate.id = INDEPENDENT_V2
    plain = vlm.Vision(vision.services, vision.asset, evidence_dir=tmp_path / "plain")
    plain.frame = vision.frame
    sent = _route(monkeypatch, [(json.dumps(answer), "stop")])
    assert plain.describe_person(person, tracks) == answer
    images = load(plain.last_evidence_path / "input.json")["images"]
    assert [i["role"] for i in images] == ["boxed", "crop", "crop", "crop"]
    assert sent[0]["messages"][0]["content"][0]["text"].startswith(person_prompts.PERSON_PROMPT_V2 + "\n\n")
    assert crops_only(images) == [{**i, "image_index": n} for n, i in enumerate(images[1:], 1)]


def test_the_boxed_crop_prompt_differs_from_v2_only_in_what_the_images_are():
    v2, boxed = person_prompts.PERSON_PROMPT_V2, person_prompts.PERSON_PROMPT_V2_BOXED_CROPS
    head = person_prompts._V2_IMAGES
    assert v2.startswith(head + "\n\n") and boxed.startswith(person_prompts._V2_IMAGES_BOXED_CROPS + "\n\n")
    assert v2[len(head):] == boxed[len(person_prompts._V2_IMAGES_BOXED_CROPS):]
