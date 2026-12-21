"""Run-level evidence and scene-person validation for the opt-in V2 observations."""
import hashlib
import json
from pathlib import Path
from threading import Event

import pytest

from privframe.core.contracts import IdentityAmbiguity, PersonGroup, SegmentInfo, Track, TrackPoint, VideoUnderstanding
from privframe.core.infra import stages
from privframe.core.infra.runtime import ModelCallError
from privframe.core.video.analysis.person.prompts import PERSON_PROMPT_V2, PERSON_PROMPT_V2_BOXED_CROPS, PERSON_PROMPT_V3_BOXED_CROPS
from privframe.core.video.analysis.scene.prompts import SCENE_PROMPT_V2
from privframe.core.video.observations import linked_observations as linked
from privframe.core.video.nodes import describe_more
from privframe.core.video.analysis.person.identity import apply_identity_answer
from privframe.core.video.observations.understanding import cue_items
from privframe.core.video.vlm import client
from tests.conftest import manager_for


def observed(*, two_claims=True):
    segments = [
        SegmentInfo(id=sid, start=start, end=start + 1, start_frame=frame, end_frame=frame + 9,
                    description={"person_descriptions": [{"ref": ref, "description": ref} for ref in refs]})
        for sid, start, frame, refs in (("S1", 0, 0, ["p1", "p2", "p3", "p3", "p4"]), ("S2", 1, 10, ["p1"]))
    ]
    tracks = [Track(id=f"F{i}", kind="face", segment="S1", points=[TrackPoint(f=1, t=0.1, box=(2, 3, 9, 9))]) for i in range(1, 5)]
    people = [PersonGroup(id=f"person-{i}", face_tracks=[track.id]) for i, track in enumerate(tracks, start=1)]
    u = VideoUnderstanding(segments=segments, tracks=tracks, persons=people,
                           ambiguities=[IdentityAmbiguity(id="amb", a="person-1", b="person-2", similarity=.4, at_a=.1, at_b=.2)])
    scenes = {s.id: {"status": "described"} for s in segments}
    supplied = {p.id: {"status": "described", "segment_ids": ["S1"], "provided_refs": {"S1": ["p1", "p2", "p3"]},
                       "images": [{"segment_id": "S1", "track_id": t.id, "frame_index": 1}]}
                for p, t in zip(people[:3], tracks[:3], strict=True)}
    supplied["person-3"].update(status="failed", reason="provider error")
    def claim(sid, ref):
        return {"segment_id": sid, "ref": ref, "basis": "옷차림과 위치"}
    attrs = {"person-1": {"scene_person_matches": [claim("S1", "p1"), claim("S2", "p1"), claim("S1", "p99"),
                                                    claim("S1", "p4"), claim("S9", "p1")]},
             "person-2": {"scene_person_matches": [claim("S1", "p1")]} if two_claims else {}}
    linked.initialize(u, scenes, supplied, attrs)
    return u


def test_full_scene_ref_inventory_claims_and_unobserved_groups():
    u = observed()
    records = u.linked_observations
    pairs = [(row["status"], row["reason"]) for row in records["links"]]
    assert pairs.count(("ambiguous", "multiple_people_for_ref")) == 2
    assert {reason for status, reason in pairs if status == "invalid"} == {
        "no_same_segment_image", "unknown_scene_ref", "ref_not_in_person_input", "unknown_segment"}
    assert ("ambiguous", "duplicate_scene_ref") in pairs
    assert {r["ref"] for r in records["links"] if r["segment_id"] == "S1" and r["status"] == "unmatched"} == {"p2", "p4"}
    assert [p["status"] for p in records["people"]] == ["described", "described", "failed", "undescribed"]
    # A valid structure from the provider can still duplicate a claim or confuse two people.
    u.linked_observations["people"][0]["attributes"]["scene_person_matches"] += [
        {"segment_id": "S1", "ref": ref, "basis": "구도"} for ref in ("p1", "p2", "p3")]
    linked.validate_links(u)
    reasons = {reason for r in records["links"] if r["status"] == "ambiguous" for reason in r["reason"].split(",")}
    assert {"duplicate_source_claim", "multiple_refs_for_person", "duplicate_scene_ref"} <= reasons


@pytest.mark.parametrize(("answer", "status"), [("same", "matched"), ("unknown", "ambiguous"), ("different", "ambiguous")])
def test_user_identity_answers_revalidate_source_claims_without_overwriting_them(answer, status):
    u = observed()
    result = apply_identity_answer(u, "amb", answer)
    records = result.linked_observations
    entries = [r for r in records["links"] if (r["segment_id"], r["ref"]) == ("S1", "p1")]
    assert {r["status"] for r in entries} == {status}
    assert {r["source_person_id"] for r in entries} == {"person-1", "person-2"}
    assert {r["person_id"] for r in entries} == ({"person-1", "person-2"} if answer == "different" else {"person-1"})
    assert records["identity_answers"] == [{"id": "amb", "a": "person-1", "b": "person-2", "answer": answer}]
    assert u.linked_observations["identity_answers"] == []


def test_face_only_appearance_has_no_body_cover_or_identifiability_verdict():
    u = observed(two_claims=False)
    p = u.persons[0]
    p.attributes = {"appearance": [{"kind": "accessory", "description": "목걸이", "body_region": "목", "visual_salience": "high"}]}
    assert cue_items(p, u) == [{"kind": "accessory", "description": "목걸이", "body_region": "목",
                                "visual_salience": "high", "cover": "none", "source": "vlm", "distinctive": "unsure"}]
    assert "linked_observations" not in VideoUnderstanding().model_dump()
    assert "perceive/describe_persons" in stages.affected_steps(["vlm.scene"], linked_scenes=True)
    assert "perceive/describe_persons" not in stages.affected_steps(["vlm.scene"])


def test_present_six_counts_reflections_as_possibly_present():
    people = [PersonGroup(id=f"P{i}") for i in range(12)]
    first = {p.id: {"depiction": depiction} for p, depiction in zip(people[:6], ["printed", "screen", "illustration", "reflection", "unclear", "present"], strict=True)}
    extra = describe_more(people, first, lambda p: {"depiction": "present"}, linked_v2=True)
    assert list(extra) == ["P6", "P7", "P8"]
    first["P4"] = {}
    assert len(describe_more(people, first, lambda p: {"depiction": "present"}, linked_v2=True)) == 4


def test_normal_graph_keeps_case_specific_inputs_on_repeated_fixture_runs(workspace):
    settings, clip = workspace
    manager = manager_for(settings)
    captures = []
    try:
        for _ in range(2):
            case = manager.create(clip, "clip.mp4", overrides={"vlm.prompts": "linked-v2"}, stop={"after": ["perceive"], "shown": "perceive"})
            assert manager.wait(case, 45) == "COMPLETED", case.detail.get("error")
            u = VideoUnderstanding.model_validate_json((case.dir / "understanding.json").read_text())
            record = u.linked_observations
            assert record == json.loads((case.dir / "perception/linked_observations.json").read_text())
            assert u.provenance["vlm.prompts"] == "linked-v2"
            edges = {event["edge"] for event in case.events if event["kind"] == "edge"}
            assert "perceive/describe_segments->perceive/describe_persons" in edges
            assert "perceive/group_identities->perceive/describe_persons" in edges
            person = record["people"][0]
            assert person["request_status"] == "fixture"
            request = case.dir / person["request_dir"]
            captures.append(Path(person["request_dir"]))
            inputs = json.loads((request / "input.json").read_text())
            result = json.loads((request / "result.json").read_text())
            assert result["result"] == person["attributes"]
            assert inputs["scene_descriptions"] == {s.id: s.description for s in u.segments}
            assert person["segment_ids"] == ["S1"]
            assert all(hashlib.sha256((request / row["file"]).read_bytes()).hexdigest() == row["sha256"] for row in inputs["images"])
            assert not (request / "request-01.json").exists()
        assert captures[0] != captures[1]
    finally:
        manager.close()


@pytest.mark.parametrize(("overrides", "version"), [
    (None, "independent-v3-boxed-crops"),  # the default v9 (2026-12-11): the user's person fields V3, boxed crops only
    ({"vlm.prompts": "independent-v2-boxed-crops"}, "independent-v2-boxed-crops"),  # v8 (ADR-0025): the person in boxed crops only
    ({"vlm.prompts": "independent-v2"}, "independent-v2"),  # the default before it: a boxed whole frame and crops
])
def test_default_runs_person_v2_while_scene_v2_is_still_pending(workspace, monkeypatch, overrides, version):
    settings, clip = workspace
    scene_started, person_started = Event(), Event()
    materialize = client.materialize

    def fail_scene_after_person_starts(vision, plan):
        if plan[0]["role"] == "scene":
            scene_started.set()
            assert person_started.wait(10), "person VLM waited for the scene result"
            raise ModelCallError("test scene VLM failure")
        assert scene_started.wait(10), "scene VLM did not run in parallel"
        person_started.set()
        return materialize(vision, plan)

    monkeypatch.setattr(client, "materialize", fail_scene_after_person_starts)
    manager = manager_for(settings)
    try:
        case = manager.create(clip, "clip.mp4", overrides=overrides, stop={"after": ["perceive"], "shown": "perceive"})
        assert manager.wait(case, 45) == "COMPLETED", case.detail.get("error")
        u = VideoUnderstanding.model_validate_json((case.dir / "understanding.json").read_text())
        ledger = u.linked_observations
        assert ledger["version"] == version
        assert "links" not in ledger and ledger["scenes"][0]["status"] == "failed"
        scene = json.loads((case.dir / ledger["scenes"][0]["request_dir"] / "result.json").read_text())
        assert scene["status"] == "failed" and scene["error"] == "test scene VLM failure"
        row = ledger["people"][0]
        request = case.dir / row["request_dir"]
        data = json.loads((request / "input.json").read_text())
        boxed_crops = version.endswith("boxed-crops")
        prompt = {"independent-v3-boxed-crops": PERSON_PROMPT_V3_BOXED_CROPS, "independent-v2-boxed-crops": PERSON_PROMPT_V2_BOXED_CROPS}.get(version, PERSON_PROMPT_V2)
        assert data["prompt"].startswith(prompt + "\n\n")
        assert "scene_descriptions" not in data
        assert "scene_person_matches" not in data["answer_schema"]["properties"]
        if boxed_crops:
            assert [i["role"] for i in data["images"]] == ["crop"] * len(data["images"]) and data["images"]
            assert [i["image_index"] for i in data["images"]] == list(range(1, len(data["images"]) + 1))
        else:
            assert data["images"][0]["role"] == "boxed" and any(i["role"] == "crop" for i in data["images"])
        assert "provided_refs" not in row
        assert row["status"] == "described" and row["attributes"] == u.persons[0].attributes
        assert "이 장면 안에서 각 인물의 행동과 상호작용" in SCENE_PROMPT_V2
        edges = {event["edge"] for event in case.events if event["kind"] == "edge"}
        assert "perceive/group_identities->perceive/describe_segments" in edges
        assert "perceive/describe_segments->perceive/describe_persons" not in edges
    finally:
        manager.close()


def test_fork_uses_identity_state_before_the_base_answer(workspace):
    from privframe.core.infra.fixture import Fixture

    settings, clip = workspace
    manager = manager_for(settings, Fixture(ambiguity=True))
    overrides = {"vlm.prompts": "linked-v2"}
    try:
        base = manager.create(clip, "clip.mp4", overrides=overrides)
        assert manager.wait(base, 45) == "AWAITING_IDENTITY"
        manager.resume(base, "identity", "unknown", "확인 불가")
        assert manager.wait(base, 45) == "AWAITING_ANSWERS", base.detail.get("error")
        assert base.detail["perception"]["people"] == 1
        (base.dir / "analyst/reevaluations").mkdir(parents=True, exist_ok=True)
        for file in ("first-model-input.json", "intake-model-input.json", "reevaluations/run.json"):
            (base.dir / "analyst" / file).write_text("{}")
        fork = manager.fork(base, "await_identity", profile_id=base.meta["profileId"], overrides=overrides, title="원래 인물 묶음")
        assert fork.detail["perception"]["people"] == 2
        assert not any((fork.dir / "analyst" / f).exists() for f in ("first-model-input.json", "intake-model-input.json", "reevaluations"))
        split = json.loads((fork.dir / "perception/linked_observations.json").read_text())
        assert split["identity_answers"] == []
        assert split["people"][0]["source_case_id"] == base.id
        manager.begin(fork)
        assert manager.wait(fork, 45) == "AWAITING_IDENTITY", fork.detail.get("error")
        manager.resume(fork, "identity", "different", "다른 사람")
        assert manager.wait(fork, 45) == "AWAITING_ANSWERS", fork.detail.get("error")
        for case, expected, size in [(base, "unknown", 1), (fork, "different", 2)]:
            u = VideoUnderstanding.model_validate_json((case.dir / "understanding.json").read_text())
            assert len(u.persons) == size
            assert u.linked_observations["identity_answers"][0]["answer"] == expected
            assert json.loads((case.dir / "perception/linked_observations.json").read_text()) == u.linked_observations
    finally:
        manager.close()
