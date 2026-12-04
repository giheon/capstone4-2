"""Exercise the same PNG, HTTP and Track conversion paths used by real video jobs."""
import base64
import json
from copy import deepcopy
from types import SimpleNamespace

import cv2
import httpx
import numpy as np
import pytest

from privframe.core.video import io
from privframe.core.video.perception import yolo_api
from privframe.core.video.perception.common import PerceptionError
from privframe.core.video.perception.segments import segments_from_cuts
from privframe.core.video.perception.yolo_client import YoloClient, encode_frames
from .test_core_perception import asset as fake_asset


class Server:
    def __init__(self, modify=None):
        self.modify = modify
        self.requests = []
        self.batches = []

    def __call__(self, request):
        path = request.url.path
        kind = "face" if "/faces/" in path else "person" if "/bodies/" in path else "plate"
        label = "License_Plate" if kind == "plate" else kind
        self.requests.append(request)
        model = {"id": kind, "weights_sha256": "1" * 64, "imgsz": 640}
        if request.method == "GET":
            return httpx.Response(200, json={**model, "defaults": {"imgsz": 640}, "classes": {"0": label}})
        body = json.loads(request.content)
        self.batches.append(body)
        results = []
        for row in body["images"]:
            f = row["frame"]
            image = cv2.imdecode(np.frombuffer(base64.b64decode(row["data"]), np.uint8), cv2.IMREAD_COLOR)
            assert np.all(image == f)  # each supplied frame contains its own source index in every pixel
            h, w = image.shape[:2]
            detection = {"box": [1 + f, 1, 6, 4], "score": 0.96, "class_name": label, "class_id": 0}
            if "track" in body:
                detection["track_id"] = 1
            results.append(dict(id=row["id"], frame=f, width=w, height=h, detections=[] if f == 4 else [detection]))
        obj = {"model": model, "results": list(reversed(results))}
        if "track" in body:
            obj["track"] = {"session": body["track"]["session"], "first_frame": results[0]["frame"],
                            "last_frame": results[-1]["frame"], "next_track_id": 2}
        if self.modify:
            self.modify(obj)
        return httpx.Response(200, json=obj)


def make_client(server):
    return YoloClient("http://localhost:8889", "test-key", transport=httpx.MockTransport(server))


def encoded(*indices):
    return encode_frames([(i, np.full((24, 48, 3), i, np.uint8)) for i in indices])


def test_end_to_end_server_contract(tmp_path, monkeypatch):
    asset = fake_asset(width=101, height=50, duration=1.5)
    asset.proxy.width, asset.proxy.height = 50, 24
    asset.proxy.scale = 24 / 50
    # A nonzero first PTS, a variable cadence, a missed detection and an independently reset scene.
    pts = [1100, 1152, 1202, 1280, 1355, 1455, 1530, 1600, 1680, 1755, 1810, 1890, 1970, 2010, 2090]
    asset.pts_path = str(tmp_path / "pts.json")
    (tmp_path / "pts.json").write_text(json.dumps(pts))
    times = io.frame_times(pts, asset.meta.time_base)
    segments = segments_from_cuts([10], times, 1.1)
    profile = SimpleNamespace(params={"perception.analysis_fps": 25})
    server = Server()
    monkeypatch.setattr(YoloClient, "from_env", lambda settings=None: make_client(server))
    monkeypatch.setattr(io, "iter_proxy", lambda a, indices, stop: (
        (f, np.full((24, 50, 3), f, np.uint8)) for f in indices))
    dest = tmp_path / "evidence"
    tracks = yolo_api.detect_and_track(asset, times, segments, profile, evidence_dir=dest)
    assert [t.kind for t in tracks] == ["face", "person", "plate"] * 2
    assert all(p.t == times[p.f] for t in tracks for p in t.points)
    assert all("observed_only" not in t.model_dump() and "frame_limits" not in t.model_dump() for t in tracks)
    assert tracks[0].points[4].score == 0.0
    assert tracks[0].points[4].box == (10.1, 2.1, 12.1, 8.3)
    assert tracks[3].points[0].f == 10
    rows = [json.loads(row) for row in (dest / "samples.jsonl").read_text().splitlines()]
    assert [row["pts"] for row in rows] == pts
    assert rows[4]["raw"]["person"]["detections"] == []
    mapping = json.loads((dest / "track-map.json").read_text())
    assert [row["track_id"] for row in mapping] == [f"T{i}" for i in range(1, 7)]
    assert all(row["server_track_id"] == 1 for row in mapping)
    assert mapping[0]["interpolated_frames"] == [4]
    assert len({row["server_session"] for row in mapping}) == 6
    batches = [json.loads(row) for row in (dest / "batches.jsonl").read_text().splitlines()]
    assert len(batches) == 9
    assert [row["tracking_request"]["reset"] for row in batches] == [True] * 3 + [False] * 3 + [True] * 3
    assert "test-key" not in "".join(p.read_text() for p in dest.iterdir())


@pytest.mark.parametrize("corrupt", [
    lambda obj: obj["results"].pop(),
    lambda obj: obj["results"].append(deepcopy(obj["results"][0])),
    lambda obj: obj["results"][0].update(frame=999),
    lambda obj: obj["results"][0].update(width=999),
    lambda obj: obj["results"][0]["detections"][0].update(class_name="person"),
    lambda obj: obj["results"][0]["detections"][0].update(box=[-3, 1, 5, 3]),
    lambda obj: obj["results"][0]["detections"][0].pop("track_id"),
    lambda obj: obj["track"].update(last_frame=999),
    lambda obj: obj["track"].update(session="other"),
    lambda obj: obj["model"].update(weights_sha256="2" * 64),
])
def test_malformed_stateful_responses_fail_without_partial_tracks(corrupt):
    with make_client(Server(modify=corrupt)) as client, pytest.raises(PerceptionError):
        client.detect("face", encoded(0, 3), track_session="video")


def test_duplicate_server_id_retains_raw_rows_and_marks_only_distinct_boxes():
    def duplicate(obj):
        rows = obj["results"][0]["detections"]
        rows.extend([{**rows[0], "box": [1.01, 1., 6., 4.], "score": .97},
                     {**rows[0], "box": [25., 16., 6., 4.], "score": .35}])

    with make_client(Server(modify=duplicate)) as client:
        rows = client.detect("face", encoded(0), track_session="case")
        assert [det.ambiguous_index for det in rows[0]] == [1, 2]
        assert len(client.last_raw["face"][0]["detections"]) == 3
        event, = client.batches[0]["id_collisions"]
        assert (event["status"], event["clusters"], event["retained_indices"], event["removed_count"]) == (
            "ambiguous_server_id", [[0, 1], [2]], [1, 2], 1)

    def clone(obj):
        rows = obj["results"][0]["detections"]
        rows.append(deepcopy(rows[0]))

    with make_client(Server(modify=clone)) as client:
        rows = client.detect("face", encoded(0), track_session="case")
        assert len(rows[0]) == 1 and rows[0][0].ambiguous_index is None
        assert client.batches[0]["id_collisions"][0]["status"] == "same_box"
        assert len(client.last_raw["face"][0]["detections"]) == 2


def test_conflicting_sample_stops_interpolation_and_is_visible_only_on_observed_frame():
    from privframe.core.contracts import Decision, Plate, VideoUnderstanding
    from privframe.core.video.geometry import Timeline, build_regions, cover

    asset = fake_asset(duration=1.0)
    times = [i / 10 for i in range(10)]
    sample = yolo_api.tracking.Sample
    box = (0., 1., 20., 8.)
    key = ("S1", "plate", 2)
    clean = {key: [sample(f, times[f], box, .95) for f in (0, 1, 5, 7)]}
    ambiguous = {key: [(sample(3, times[3], b, .35), i) for i, b in enumerate((box, (0., 76., 20., 8.), (2., 2., 1., 1.)))]}
    tracks, mapping = yolo_api._tracks(clean, {("S1", "plate"): "case"}, {"S1": list(range(10))}, times, asset, ambiguous)
    assert [[p.f for p in track.points] for track in tracks] == [[0, 1], [3], [3], [5, 6, 7]]
    assert [track.observed_only for track in tracks] == [False, True, True, False]
    assert [r["raw_detection_index"] for r in mapping if r.get("status")] == [0, 1, 2]
    assert mapping[-1]["rejected_frames"] == [3] and mapping[-1]["track_id"] is None
    timeline = Timeline.build(times, 1., .1, [(0, 9)])
    assert tracks[0].frame_limits == (0, 2) and tracks[-1].frame_limits == (4, 9)
    decision = Decision(id="id", target_id="plate-1", scope="plate", method="mosaic", ranges=[(0., 1.)],
                        target_label="번호판", rationale="검수")
    for track in tracks[1:3]:
        assert track.model_dump()["observed_only"] is True
        observation = VideoUnderstanding(tracks=[track], plates=[Plate(id="plate-1", tracks=[track.id])])
        assert cover(observation, "plate-1", "plate", timeline) == {3: [track.points[0].box]}
        assert set(build_regions(observation, [decision], timeline, width=1000, height=500)) == {3}
    for track in (tracks[0], tracks[-1]):
        observation = VideoUnderstanding(tracks=[track], plates=[Plate(id="plate-1", tracks=[track.id])])
        assert 3 not in build_regions(observation, [decision], timeline, width=1000, height=500)


def test_interrupted_stateful_batch_never_replayed(monkeypatch):
    server = Server()
    posts = []

    def transport(request):
        if request.method == "POST":
            posts.append(request)
            raise httpx.ReadTimeout("the server may already have processed the frames")
        return server(request)

    with make_client(transport) as client, pytest.raises(PerceptionError, match="처리 상태"):
        client.detect("person", encoded(5), track_session="fresh")
    assert len(posts) == 1


def test_payload_splitting_preserves_tracker_continuity():
    server = Server()

    def transport(request):
        if request.method == "POST" and len(json.loads(request.content)["images"]) > 1:
            return httpx.Response(413)
        return server(request)

    with make_client(transport) as client:
        results = client.detect("face", encoded(1, 5, 8), track_session="fresh")
        assert list(results) == [1, 5, 8]
        assert [b["tracking_request"]["reset"] for b in client.batches] == [True, False, False]
        with pytest.raises(PerceptionError, match="이미 처리"):
            client.detect("face", encoded(7), track_session="fresh")


def test_server_identity_long_absence_and_filtered_box():
    asset = fake_asset()
    times = [0.0, .1, .2, 3, 3.1]
    box = (1., 2., 10., 5.)
    samples = [yolo_api.tracking.Sample(f, times[f], box, .96) for f in (0, 1, 3, 4)]
    samples.insert(2, yolo_api.tracking.Sample(2, times[2], (1., 1., 1., 1.), .96))
    tracks, mapping = yolo_api._tracks({("S1", "plate", 7): samples}, {("S1", "plate"): "cam"},
                                       {"S1": list(range(5))}, times, asset)
    assert [[p.f for p in t.points] for t in tracks] == [[0, 1], [3, 4]]
    assert mapping[-1]["track_id"] is None and mapping[-1]["rejected_frames"] == [2]


def test_stateless_frame_has_no_tracking_request(monkeypatch):
    server = Server()
    monkeypatch.setattr(YoloClient, "from_env", lambda settings=None: make_client(server))
    assert yolo_api.detect_frame("face", np.zeros((24, 48, 3), np.uint8), .1) == [((1, 1, 6, 4), .96)]
    assert "track" not in server.batches[0]
    assert server.batches[0]["options"]["min_score"] == .1


def test_proxy_clock_or_wrong_source_cannot_reach_network(tmp_path, monkeypatch):
    asset = fake_asset(duration=.3)
    asset.pts_path = str(tmp_path / "pts.json")
    pts = [100, 160, 235]
    (tmp_path / "pts.json").write_text(json.dumps(pts))
    times = io.frame_times(pts, asset.meta.time_base)
    scenes = segments_from_cuts([], times, .22)
    profile = SimpleNamespace(params={"perception.analysis_fps": 12})
    monkeypatch.setattr(YoloClient, "from_env", lambda settings=None: pytest.fail("network reached before validation"))
    asset.proxy.pts_identical = False
    with pytest.raises(PerceptionError, match="PTS"):
        yolo_api.detect_and_track(asset, times, scenes, profile)
    asset.proxy.pts_identical = True
    with pytest.raises(PerceptionError, match="PTS"):
        yolo_api.detect_and_track(asset, [0., .03, .06], scenes, profile)
    scenes[0].start_frame = 1
    with pytest.raises(PerceptionError, match="장면"):
        yolo_api.detect_and_track(asset, times, scenes, profile)


def test_restarted_tracker_is_rejected():
    server = Server()
    with make_client(server) as client:
        client.detect("face", encoded(0, 3), track_session="video")
        server.modify = lambda obj: obj["track"].update(next_track_id=1)
        with pytest.raises(PerceptionError, match="세션"):
            client.detect("face", encoded(4), track_session="video")


def test_cancellation_between_endpoints_stops_remaining_requests(tmp_path, monkeypatch):
    asset = fake_asset(width=48, height=24, duration=.2, scale=1)
    asset.pts_path = str(tmp_path / "pts.json")
    (tmp_path / "pts.json").write_text("[0, 50]")
    times = [0, .05]
    server = Server()
    monkeypatch.setattr(YoloClient, "from_env", lambda settings=None: make_client(server))
    monkeypatch.setattr(io, "iter_proxy", lambda a, indices, stop: (
        (f, np.full((24, 48, 3), f, np.uint8)) for f in indices))
    with pytest.raises(yolo_api.PerceptionCancelled):
        yolo_api.detect_and_track(asset, times, segments_from_cuts([], times, .1),
                                  SimpleNamespace(params={"perception.analysis_fps": 12}),
                                  should_stop=lambda: bool(server.batches))
    assert len(server.batches) == 1
