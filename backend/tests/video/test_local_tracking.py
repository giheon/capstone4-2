import json

import numpy as np
import pytest

from privframe.core.video import io
from privframe.core.video.analysis.text_plate import ocr as text
from privframe.core.video.tracking import detection as tracking, yolo_api
from privframe.core.video.tracking.local_tracking import MotionTracker, dense_points, plate_vehicles
from privframe.core.video.preprocess.segments import segments_from_cuts
from privframe.core.video.tracking.detection import Sample
from privframe.core.video.tracking.yolo_client import YoloClient
from tests.video.test_core_perception import asset as fake_asset
from tests.video.test_yolo_api import Server, make_client


def test_tentative_track_uses_two_weak_observations_but_expires_a_single_weak_hit():
    tr = MotionTracker("face")
    for frame, t, x in ((0, 0, 10), (2, 0.09, 12), (50, 2, 150)):
        tr.feed(frame, t, [((x, 10.0, 10.0, 10.0), 0.56)])
    assert [[p.f for p in s] for s in tr.result()] == [[0, 2]]


def test_vehicle_indices_are_frame_local_and_two_plates_on_a_car_stay_distinct():
    tr = MotionTracker("plate")
    for f, dx in enumerate((0, 32, 64)):
        car = [dx, 20.0, 150.0, 70.0]
        cars = [dict(box=car), dict(box=[300.0, 0.0, 80.0, 40.0])]
        if f % 2:
            cars.reverse()
        row = dict(
            width=450,
            height=125,
            vehicles=cars,
            detections=[dict(vehicle_index=f % 2), dict(vehicle_index=f % 2)],
        )
        boxes = [((dx + pos, 60.0, 10.0, 4.0), 0.48) for pos in (55.0, 95.0)]
        tr.feed(f, f / 12, boxes if f != 1 else boxes[::-1], vehicles=plate_vehicles(row))
    tracks = tr.result()
    assert [[p.f for p in chain] for chain in tracks] == [[0, 1, 2], [0, 1, 2]]
    assert [[p.box[0] - p.f * 32 for p in chain] for chain in tracks] == [[55.0] * 3, [95.0] * 3]
    row["detections"] = [dict(vehicle_index=-1), {}, dict(vehicle_index="0")]
    assert plate_vehicles(row) == [None] * 3


def test_duplicate_ocr_labels_follow_geometry_when_reader_reverses_order():
    def line(x):
        return ((x, 12.0, 80.0, 12.0), "출입구", 0.9)

    samples = [(0, 0.0, [line(10.0), line(24.0)]), (5, 0.5, [line(25.0), line(11.0)])]
    chains = text.link_spatial(samples, (400, 300))
    assert [[p.box[0] for p in chain] for chain in chains] == [[10.0, 11.0], [24.0, 25.0]]
    changed = samples + [(10, 1.0, [((11.0, 12.0, 80.0, 12.0), "폐점안내", 0.9)])]
    assert len(text.link_spatial(changed, (400, 300))) == 3


def test_timestamp_interpolation_including_vfr_and_unobserved_endpoints():
    times = [0.0, 0.02, 0.17, 0.2, 0.22]
    observed = [Sample(0, 0.0, (0, 0, 20, 10), 0.7), Sample(3, 0.2, (100, 0, 20, 10), 0.8)]
    filled = dense_points(observed, list(range(5)), times)
    assert [s.f for s in filled] == [0, 1, 2, 3]
    assert [s.box[0] for s in filled] == pytest.approx([0, 10, 85, 100])
    assert [s.score for s in filled] == [0.7, 0.0, 0.0, 0.8]


def test_stateless_batch_tracks_across_requests_and_resets_at_scene_cut(tmp_path, monkeypatch):
    from tests.video.test_yolo_service import profile

    asset = fake_asset(width=101, height=50, duration=1.5)
    pts = [1000 + f * 90 for f in range(15)]
    asset.proxy.width, asset.proxy.height, asset.proxy.scale = 50, 24, 24 / 50
    asset.pts_path = str(tmp_path / "pts.json")
    (tmp_path / "pts.json").write_text(json.dumps(pts))
    times = io.frame_times(pts, asset.meta.time_base)
    segments = segments_from_cuts([10], times, 1.5)
    server = Server()
    monkeypatch.setattr(YoloClient, "from_env", lambda settings=None: make_client(server))
    monkeypatch.setattr(
        io, "iter_proxy", lambda a, indices, stop: ((f, np.full((24, 50, 3), f, np.uint8)) for f in indices)
    )
    dest = tmp_path / "evidence"
    tracks = tracking.detect_and_track(
        asset, times, segments, profile("service-yolo-local-v2"), evidence_dir=dest
    )
    assert len(tracks) == 6 and all("track" not in body for body in server.batches)
    assert {tr.kind for tr in tracks} == {"face", "plate", "person"}
    assert [tr.segment for tr in tracks] == ["S1"] * 3 + ["S2"] * 3
    for tr in tracks[:3]:
        assert (tr.points[0].f, tr.points[-1].f) == (0, 9)
        assert tr.points[4].score == 0 and tr.points[4].box == pytest.approx((10.1, 2.1, 12.1, 8.3))
    assert all("server_track_id" not in row for row in json.loads((dest / "track-map.json").read_text()))
    assert yolo_api.BATCH_SIZE < len([p for p in tracks[0].points])


def test_near_identical_weak_body_boxes_do_not_take_over_a_stable_id():
    tr = MotionTracker("person")
    for f, found in enumerate(
        (
            [((10.0, 10.0, 40.0, 80.0), 0.93)],
            [((10.7, 10.0, 40.0, 80.0), 0.40), ((10.5, 10.0, 40.0, 80.0), 0.52)],
            [((11.0, 10.0, 40.0, 80.0), 0.94)],
        )
    ):
        tr.feed(f, f / 12, found)
    assert [[s.score for s in chain] for chain in tr.result()] == [[0.93, 0.52, 0.94]]


def test_local_groups_follow_direct_head_observations_and_veto_separate_visible_bodies():
    from privframe.core.contracts import Track, TrackPoint
    from privframe.core.video.analysis.person.identity import group_identities
    from tests.video.test_yolo_service import profile

    def track(tid, kind, box, frames):
        return Track(
            id=tid,
            kind=kind,
            segment="S1",
            points=[TrackPoint(f=f, t=f / 12, box=box, score=0.9) for f in frames],
        )

    tracks = [
        track("A", "person", (0, 0, 50, 120), range(12)),
        track("B", "person", (100, 0, 50, 120), range(12)),
        track("F1", "face", (17, 5, 16, 20), range(3)),
        track("F2", "face", (17, 5, 16, 20), range(4, 7)),
        track("F3", "face", (117, 5, 16, 20), range(8, 12)),
    ]
    # Deliberately identical embeddings for people whose bodies are visibly separate.
    people, uncertain = group_identities(
        fake_asset(),
        tracks,
        profile("service-yolo-local-v2"),
        embed=lambda _, fs: {t.id: np.array([1.0, 0.0]) for t in fs},
    )
    assert {frozenset(p.face_tracks + p.body_tracks) for p in people} == {
        frozenset(["A", "F1", "F2"]),
        frozenset(["B", "F3"]),
    }
    assert not uncertain


def test_unknown_answer_does_not_create_a_transitive_link_between_separately_visible_bodies():
    from privframe.core.contracts import VideoUnderstanding
    from privframe.core.video.analysis.person.identity import apply_identity_answer

    def question(qid, a, b):
        return dict(id=qid, a=a, b=b, similarity=0.4, at_a=0.0, at_b=0.0)

    def body(tid, x):
        return dict(
            id=tid,
            kind="person",
            segment="S1",
            points=[dict(f=f, t=f / 12, box=[x, 0.0, 30.0, 90.0], score=0.8) for f in (0, 1)],
        )

    u = VideoUnderstanding.model_validate(
        dict(
            tracks=[body("T1", 0.0), body("T2", 100.0)],
            persons=[dict(id="A", body_tracks=["T1"]), dict(id="B"), dict(id="C", body_tracks=["T2"])],
            ambiguities=[question("first", "A", "B"), question("second", "B", "C")],
            provenance={"perception.tracker": "local-motion-v2"},
        )
    )
    merged = apply_identity_answer(u, "first", "unknown")
    assert not merged.ambiguities and [p.id for p in merged.persons] == ["A", "C"]
    u.provenance = {"perception.tracker": "botsort"}
    assert apply_identity_answer(u, "first", "unknown").ambiguities[0].b == "C"
