"""Exercise linked-v2 without credentials or network, including the real Claude SDK serialization."""

import base64
import json
from types import SimpleNamespace

import anthropic
import httpx
import numpy as np
import pytest
from pydantic import SecretStr

from privframe.core.contracts import PersonGroup, SegmentInfo, Track, TrackPoint
from privframe.core.contracts.video import LINKED_V2
from privframe.core.video.analysis.person.description import person_image_plan
from privframe.core.video.vlm import client as vlm, linked as vlm_v2
from privframe.core.video.fixture import VideoFixture


def load(path):
    return json.loads(path.read_text())


def graph_inputs(tmp_path, adapter="fixture"):
    pts = tmp_path / "pts.json"
    pts.write_text("[37,47,70,109,119,201,495]")
    meta = SimpleNamespace(display_width=120, display_height=80, frame_count=7, time_base=(1, 1000))
    asset = SimpleNamespace(pts_path=str(pts), meta=meta, proxy=SimpleNamespace(scale=0.5))
    part = SimpleNamespace(
        candidate=SimpleNamespace(
            id=LINKED_V2,
            adapter=adapter,
            ref="claude-opus-5-5" if adapter == "anthropic" else "test-model",
            label="Test",
        )
    )
    calls = []
    services = SimpleNamespace(
        part=lambda _: part,
        is_fixture=lambda _: adapter == "fixture",
        fixture=VideoFixture(),
        check_budget=lambda: None,
        charge=lambda *args, **kwargs: calls.append((args, kwargs)),
        settings=SimpleNamespace(
            anthropic_api_key=SecretStr("secret-test"),
            openrouter_api_key=SecretStr("secret-test"),
            openrouter_zdr=True,
        ),
    )
    vision = vlm.Vision(services, asset, evidence_dir=tmp_path / "evidence")

    def frame(index, crop=None, source="proxy"):
        shape = (80, 120, 3) if source == "original" else (40, 60, 3)
        return np.full(shape, index * 25, dtype=np.uint8)

    vision.frame = frame
    scene = SegmentInfo(id="S1", start=0, end=0.5, start_frame=0, end_frame=6, keyframes=[3, 1, 1])
    return vision, scene, calls


def track(identifier, kind, segment, rows):
    return Track(
        id=identifier,
        kind=kind,
        segment=segment,
        points=[TrackPoint(f=f, t=0, box=box, score=score) for f, box, score in rows],
    )


def test_direct_detections_per_scene_face_fallback_original_crop_and_pts(tmp_path):
    vision, _, _ = graph_inputs(tmp_path)
    tracks = [
        track("B1", "person", "S1", [(0, (1, 2, 16, 24), 0.8), (1, (1, 2, 14, 18), 0.9)]),
        track("B2", "person", "S2", [(2, (0, 0, 119, 79), 0), (3, (14, 14, 2, 1), 0.7)]),
        track("F1", "face", "S1", [(1, (5, 5, 22, 22), 0.9)]),
        track("F2", "face", "S2", [(5, (4, 3, 8, 9), 0.85)]),
        track("F3", "face", "S3", [(6, (4, 3, 80, 60), 0)]),
    ]
    person = PersonGroup(id="P1", body_tracks=["B1", "B2"], face_tracks=["F1", "F2", "F3"])
    scenes = {key: {"person_descriptions": [{"ref": "p1", "description": key}]} for key in ("S1", "S2", "S3")}
    result = vision.describe_person(person, tracks, scene_descriptions=scenes)
    assert result["scene_person_matches"] == []
    rec = vision.last_evidence_path
    assert load(rec / "result.json")["status"] == "fixture"
    assert not list(rec.glob("request-*.json"))
    inputs = load(rec / "input.json")
    assert inputs["scene_descriptions"] == {key: scenes[key] for key in ("S1", "S2")}
    images = inputs["images"]
    assert [i["track_id"] for i in images] == ["B1", "B1", "B1", "F2"]
    assert [i["source"] for i in images] == ["proxy", "original", "original", "original"]
    assert [(i["pts"], i["time_s"]) for i in images] == [(37, 0), (37, 0), (47, 0.010), (201, 0.164)]
    assert [i["image_index"] for i in images] == [1, 2, 3, 4]
    assert images[-1]["crop_box"] != images[-1]["box"]
    vision.describe_person(person, list(reversed(tracks)), scene_descriptions=scenes)
    assert load(vision.last_evidence_path / "input.json")["request_identity"] == inputs["request_identity"]
    assert rec != vision.last_evidence_path


def test_without_direct_observations_no_model_call(tmp_path):
    vision, _, calls = graph_inputs(tmp_path, "anthropic")
    person = PersonGroup(id="P1", body_tracks=["B1"])
    tracks = [track("B1", "person", "S1", [(0, (2, 3, 100, 40), 0)])]
    assert vision.describe_person(person, tracks) == {}
    assert calls == []
    assert load(vision.last_evidence_path / "input.json")["images"] == []
    assert load(vision.last_evidence_path / "result.json")["status"] == "failed"


def test_openrouter_validation_retries_and_reconstructable_request(tmp_path, monkeypatch):
    vision, scene, charges = graph_inputs(tmp_path, "openrouter")
    expected = vlm_v2.fixture_answer("vlm.scene.v2", VideoFixture(), scene)
    answers = ["{}", json.dumps({**expected, "place_type": "bogus"}), json.dumps(expected)]
    received = []

    def post(url, *, json, headers, timeout):
        received.append(json)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": answers[len(received) - 1]}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 2, "cost": 0.001},
            },
        )

    monkeypatch.setattr(vlm.httpx, "post", post)
    assert vision.describe_segment(scene) == expected
    assert len(charges) == 3
    rec = vision.last_evidence_path
    attempts = [json.loads(line) for line in (rec / "attempts.jsonl").read_text().splitlines()]
    assert [a["status"] for a in attempts] == ["invalid_response", "invalid_response", "accepted"]
    assert attempts[0]["validation_errors"][0]["type"] == "missing"
    inputs = load(rec / "input.json")
    assert [i["frame_index"] for i in inputs["images"]] == [1, 3]
    for i, actual in enumerate(received, 1):
        saved = load(rec / f"request-{i:02}.json")["body"]
        assert actual["response_format"] == {
            "type": "json_schema",
            "json_schema": {
                "name": "vlm_scene_v2",
                "strict": True,
                "schema": vlm_v2.SceneAnswer.model_json_schema(),
            },
        }
        for block in saved["messages"][0]["content"][1:]:
            ref = block["image_url"]["url"]
            jpeg = (rec / ref["$data_url"]).read_bytes()
            assert vlm_v2.digest(jpeg) == ref["sha256"]
            block["image_url"]["url"] = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
        assert saved == actual
        raw = load(rec / f"response-{i:02}.json")
        assert json.loads(raw["text"])["choices"][0]["message"]["content"] == answers[i - 1]
    assert all("secret-test" not in p.read_text() for p in rec.glob("*.json"))


def test_router_strict_person_schema_is_opt_in(tmp_path, monkeypatch):
    vision, _, _ = graph_inputs(tmp_path, "openrouter")
    person = PersonGroup(id="P1", body_tracks=["B1"])
    tracks = [track("B1", "person", "S1", [(1, (4, 4, 14, 16), 0.9)])]
    answer = vlm_v2.fixture_answer("vlm.person.v2", VideoFixture(), person)
    received = []

    def post(url, **kwargs):
        received.append(kwargs["json"])
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(answer)}}]})

    monkeypatch.setattr(vlm.httpx, "post", post)
    assert vision.describe_person(person, tracks) == answer
    assert received[-1]["response_format"] == {
        "type": "json_schema",
        "json_schema": {
            "name": "vlm_person_v2",
            "strict": True,
            "schema": vlm_v2.PersonAnswer.model_json_schema(),
        },
    }
    # Recreate a measured V1 profile at the ordinary entry point.
    vision.services.part("vlm.prompts").candidate.id = vlm.CUES
    original = vlm.Vision(vision.services, vision.asset, evidence_dir=tmp_path / "legacy")
    original.frame = vision.frame
    assert original.describe_person(person, tracks) == answer
    assert received[-1]["response_format"] == {"type": "json_object"}
    assert received[-1]["max_tokens"] == 1500
    assert not (tmp_path / "legacy").exists()


@pytest.mark.parametrize(
    ("results", "limits"),
    [
        (["length", "length", "length"], [4000, 8000, 16000]),
        (["length", "length", "ok"], [4000, 8000, 16000]),
        (["length", "stop", "ok"], [4000, 8000, 8000]),
        (["stop", "length", "ok"], [4000, 8000, 8000]),
        (["length", "provider_error", "ok"], [4000, 8000, 8000]),
        (["provider_error", "length", "ok"], [4000, 8000, 8000]),
        (["length", "ok"], [4000, 8000]),
        (["ok"], [4000]),
    ],
)
def test_openrouter_v2_increases_last_budget_only_after_two_length_limits(
    tmp_path, monkeypatch, results, limits
):
    vision, scene, _ = graph_inputs(tmp_path, "openrouter")
    answer = vlm_v2.fixture_answer("vlm.scene.v2", VideoFixture(), scene)
    requested = []

    def post(url, **kwargs):
        outcome = results[len(requested)]
        requested.append(kwargs["json"]["max_tokens"])
        if outcome == "provider_error":
            return httpx.Response(503, json={"error": {"message": "busy"}})
        block = {"content": json.dumps(answer) if outcome == "ok" else ""}
        return httpx.Response(
            200,
            json={"choices": [{"message": block, "finish_reason": "stop" if outcome == "ok" else outcome}]},
        )

    monkeypatch.setattr(vlm.httpx, "post", post)
    assert vision.describe_segment(scene) == (answer if results[-1] == "ok" else {})
    assert requested == limits
    assert [
        load(p)["body"]["max_tokens"] for p in sorted(vision.last_evidence_path.glob("request-*.json"))
    ] == limits


def test_measured_v1_keeps_its_retry_budgets_after_length_stops(tmp_path, monkeypatch):
    vision, scene, _ = graph_inputs(tmp_path, "openrouter")
    vision.services.part("vlm.prompts").candidate.id = vlm.CUES
    original = vlm.Vision(vision.services, vision.asset)
    original.frame = vision.frame
    requested = []

    def post(url, **kwargs):
        requested.append(kwargs["json"]["max_tokens"])
        return httpx.Response(
            200, json={"choices": [{"message": {"content": ""}, "finish_reason": "length"}]}
        )

    monkeypatch.setattr(vlm.httpx, "post", post)
    assert original.describe_segment(scene) == {}
    assert requested == [1500, 3000, 3000]


@pytest.mark.parametrize(
    ("call", "results", "limits"),
    [
        ("inspect", ["length", "length", "length"], [4000, 8000, 8000]),
        ("inspect", ["length", "ok"], [4000, 8000]),
        ("check", ["length", "length", "length"], [1500, 3000, 3000]),  # same slot, measured budgets
    ],
)
def test_inspect_has_room_to_think_before_it_answers(tmp_path, monkeypatch, call, results, limits):
    vision, _, _ = graph_inputs(tmp_path, "openrouter")
    answer = {"observed": "벽에 붙은 포스터", "verdict": "yes", "answer": "인쇄된 사진이다", "confidence": 0.9}
    requested = []

    def post(url, **kwargs):
        outcome = results[len(requested)]
        requested.append(kwargs["json"]["max_tokens"])
        block = {"content": json.dumps(answer) if outcome == "ok" else ""}
        return httpx.Response(200, json={"choices": [{"message": block, "finish_reason": "stop" if outcome == "ok" else outcome}]})

    def ask():
        if call == "inspect":
            return vision.inspect("포스터인가?", frames=[(1, None)], node="legal_analyst/inspect_visual", agent="legal_analyst")
        return vision._ask("vlm.inspect", "후보인가?", [vision.frame(1)], node="perceive/check_candidates", agent="perceive", schema="vlm.check")

    monkeypatch.setattr(vlm.httpx, "post", post)
    if results[-1] == "ok":
        assert ask() == answer
    else:
        with pytest.raises(vlm.ModelCallError, match="finish_reason=length"):
            ask()
    assert requested == limits


@pytest.mark.parametrize("reason", ["end_turn", "refusal"])
def test_claude_sdk_wire_schema_content_and_raw_response(tmp_path, monkeypatch, reason):
    import httpx2

    vision, scene, _ = graph_inputs(tmp_path, "anthropic")
    answer = vlm_v2.fixture_answer("vlm.scene.v2", VideoFixture(), scene)
    factory = anthropic.Anthropic
    wire = []

    def reply(request):
        wire.append(json.loads(request.content))
        return httpx2.Response(
            200,
            json={
                "id": "msg_fixture",
                "type": "message",
                "role": "assistant",
                "model": "claude-opus-5-5",
                "content": [{"type": "text", "text": json.dumps(answer)}],
                "stop_reason": reason,
                "stop_sequence": None,
                "usage": {"input_tokens": 100, "output_tokens": 30},
            },
        )

    with httpx2.Client(transport=httpx2.MockTransport(reply)) as client:
        monkeypatch.setattr(
            anthropic,
            "Anthropic",
            lambda **kwargs: factory(base_url="https://example.test", http_client=client, **kwargs),
        )
        result = vision.describe_segment(scene)
    assert result == (answer if reason == "end_turn" else {})
    rec = vision.last_evidence_path
    saved = load(rec / "request-01.json")
    assert saved["headers"].keys() == {"anthropic-version", "anthropic-beta"}
    assert "schema" in saved["body"]["output_config"]["format"]
    assert saved["body"]["max_tokens"] == vlm.CLAUDE_MAX_TOKENS
    for block in saved["body"]["messages"][0]["content"][:-1]:
        ref = block["source"]["data"]
        block["source"]["data"] = base64.b64encode((rec / ref["$base64"]).read_bytes()).decode()
    assert [saved["body"]] == wire
    assert json.loads(load(rec / "response-01.json")["text"])["stop_reason"] == reason
    assert load(rec / "result.json")["status"] == ("ok" if reason == "end_turn" else "failed")


def test_scene_limit_and_time_separation_use_actual_pts(tmp_path):
    vision, _, _ = graph_inputs(tmp_path)
    tracks = [track(f"B{i}", "person", f"S{i}", [(i, (10, 10, 10 + i, 20), 0.8)]) for i in range(1, 5)]
    p = PersonGroup(id="P1", body_tracks=[t.id for t in tracks])
    plan = person_image_plan(p, tracks, vision.asset)
    assert [row["segment_id"] for row in plan[1:]] == ["S2", "S3", "S4"]

    tracks = [track("B1", "person", "S1", [(i, (10, 10, 20, 20), 0.8) for i in range(7)])]
    plan = person_image_plan(p, tracks, vision.asset)
    # Source PTS span 37..495; 201 is closest to the middle (frame 5 rather than frame 3).
    assert [row["frame_index"] for row in plan[1:]] == [0, 5, 6]


def test_failed_frame_read_preserves_reason_before_any_http(tmp_path):
    vision, scene, charges = graph_inputs(tmp_path, "openrouter")

    def missing_frame(*args, **kwargs):
        raise vlm.VideoError("fixture frame unavailable")

    vision.frame = missing_frame
    assert vision.describe_segment(scene) == {}
    assert charges == []
    rec = vision.last_evidence_path
    assert not list(rec.glob("request-*.json"))
    assert load(rec / "result.json") == {
        "status": "failed",
        "error_type": "VideoError",
        "error": "fixture frame unavailable",
    }


def test_all_attempts_and_failure_preserved_on_provider_error(tmp_path, monkeypatch):
    vision, scene, charges = graph_inputs(tmp_path, "openrouter")
    monkeypatch.setattr(
        vlm.httpx, "post", lambda *args, **kwargs: httpx.Response(503, json={"error": {"message": "busy"}})
    )
    assert vision.describe_segment(scene) == {}
    rec = vision.last_evidence_path
    assert len(list(rec.glob("request-*.json"))) == len(list(rec.glob("response-*.json"))) == 3
    assert [
        (row["attempt"], row["status"], row["error"])
        for row in map(json.loads, (rec / "attempts.jsonl").read_text().splitlines())
    ] == [(n, "provider_error", "busy") for n in range(1, 4)]
    assert "busy" in load(rec / "result.json")["error"]
    assert charges == []


def test_openrouter_claude_keeps_the_original_image_prompt_and_schema(tmp_path, monkeypatch):
    vision, _, _ = graph_inputs(tmp_path, "openrouter")
    def post(url, *, json, headers, timeout):
        assert url == vlm.OPENROUTER_CHAT
        assert json["model"] == "anthropic/claude-opus-5.5"
        assert json["response_format"]["json_schema"]["schema"] == vlm.ANSWER_SCHEMAS["vlm.scene"]
        assert json["max_tokens"] == vlm.CLAUDE_MAX_TOKENS and json["reasoning"] == {"effort": "low"}
        assert json["messages"][0]["content"] == [
            {"type": "text", "text": "장면을 관찰하세요."},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AA=="}},
        ]
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]})
    monkeypatch.setattr(vlm.httpx, "post", post)
    assert vision._openrouter("anthropic/claude-opus-5.5", "vlm.scene", "장면을 관찰하세요.", ["AA=="], 0).text == "{}"
