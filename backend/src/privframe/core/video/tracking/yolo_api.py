"""Send sampled proxy frames to the three YOLO APIs and build tracks with the selected local or server tracker."""
from __future__ import annotations

import base64
import hashlib
import json
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable, Sequence
from contextlib import ExitStack, closing
from itertools import batched, islice, pairwise
from pathlib import Path
from uuid import uuid4

import numpy as np

from privframe.core.contracts import Box, SegmentInfo, Track, VideoAsset
from privframe.core.infra.pipeline import ResolvedProfile
from privframe.core.infra.settings import CoreSettings
from privframe.core.video import geometry, io
from privframe.core.video.tracking import detection as tracking
from privframe.core.video.tracking.common import PART_TRACKER, PerceptionCancelled, PerceptionError, Progress, tell
from privframe.core.video.tracking.yolo_client import YoloClient, encode_frames

# Eight lossless proxy frames per batch, as in Vision Lab's capstone mode.
BATCH_SIZE = 8
SessionTrack = tuple[str, str, int]


def _signature(client: YoloClient, kinds: Sequence[str] = tracking.KINDS) -> dict:
    return {
        "adapter_version": 2,
        "endpoint_sha256": client.endpoint_sha256,
        "models": {kind: client.model(kind) for kind in kinds},
        "encoding": "png-lossless",
        "workers": 1,
        "batch_size": BATCH_SIZE,
        "min_score": tracking.MIN_SCORE,
        "start_score": tracking.START_SCORE,
        "solo_score": tracking.SOLO_SCORE,
        "plate_min_aspect": tracking.PLATE_MIN_ASPECT,
        "bridge_s": geometry.BRIDGE_S,
    }


def cache_signature(settings: CoreSettings | None = None, *, kinds: Sequence[str] = tracking.KINDS) -> dict:
    with YoloClient.from_env(settings) as client:
        return _signature(client, kinds)


def detect_frame(
    kind: str, image: np.ndarray, min_score: float | None = None, *, settings: CoreSettings | None = None,
) -> list[tuple[Box, float]]:
    """Stateless whole-image verification. Coordinates refer to the caller's image."""
    with YoloClient.from_env(settings) as client:
        detections = client.detect(kind, encode_frames([(0, image)]), min_score=min_score)[0]
    return [(d.box, d.score) for d in detections]


def _eligible(kind: str, sample: tracking.Sample) -> bool:
    _, _, w, h = sample.box
    side = 4 if kind == "face" else 2
    return (sample.score >= tracking.MIN_SCORE[kind] and w >= side and h >= side
            and (kind != "plate" or w >= tracking.PLATE_MIN_ASPECT * h))


def _runs(samples: list[tracking.Sample], collision_frames: list[int]):
    start = 0
    for i, (a, b) in enumerate(pairwise(samples), 1):
        if b.t - a.t > geometry.BRIDGE_S + geometry.TOLERANCE_S or bisect_right(collision_frames, a.f) != bisect_right(collision_frames, b.f):
            yield samples[start:i]
            start = i
    if samples:
        yield samples[start:]


def _tracks(observations: dict[SessionTrack, list[tracking.Sample]], sessions, sampled, times, asset,
            conflicts: dict[SessionTrack, list[tuple[tracking.Sample, int]]] | None = None):
    accepted, rejected = [], []
    conflicts = conflicts or {}
    for key in dict.fromkeys([*observations, *conflicts]):
        segment, kind, number = key
        samples = observations.get(key, [])
        source = dict(segment=segment, kind=kind, server_session=sessions[segment, kind], server_track_id=number)
        kept = set()
        ambiguous = conflicts.get(key, [])
        barriers = sorted({s.f for s, _ in ambiguous})
        for run in _runs([s for s in samples if _eligible(kind, s)], barriers):
            if tracking.keep_track(run, kind):
                kept.update(s.f for s in run)
                points = tracking.fill_gaps(run, sampled[segment], times)
                record = dict(**source, observed_frames=[s.f for s in run], rejected_frames=[],
                              interpolated_frames=[s.f for s in points if s.score == 0])
                if barriers:
                    before = bisect_right(barriers, run[0].f)
                    record["frame_limits"] = [barriers[before - 1] + 1 if before else 0,
                                              barriers[before] - 1 if before < len(barriers) else len(times) - 1]
                accepted.append(((segment, kind, points), record))
        discarded = [s.f for s in samples if s.f not in kept]
        if discarded:
            rejected.append(dict(**source, track_id=None, observed_frames=[], rejected_frames=discarded,
                                 interpolated_frames=[]))
        for sample, raw_index in ambiguous:
            record = dict(**source, status="ambiguous_server_id", raw_detection_index=raw_index,
                          reason="distinct_boxes_share_server_id", interpolated_frames=[])
            if _eligible(kind, sample):
                record.update(observed_frames=[sample.f], rejected_frames=[])
                accepted.append(((segment, kind, [sample]), record))
            else:
                rejected.append(dict(**record, track_id=None, observed_frames=[], rejected_frames=[sample.f],
                                     rejected_by="detection_filter"))
    # build_tracks numbers T1.. by this order. Use the same order to retain each T-ID's server evidence.
    accepted.sort(key=lambda row: (row[0][2][0].f, tracking.KINDS.index(row[0][1]), row[0][2][0].box))
    # ffmpeg rounds each proxy dimension to an even pixel. Compensate for that rounding
    # before build_tracks applies the existing uniform proxy scale and original-frame clipping.
    x_scale = asset.meta.display_width / asset.proxy.width * asset.proxy.scale
    y_scale = asset.meta.display_height / asset.proxy.height * asset.proxy.scale
    scaled = []
    for (segment, kind, samples), _ in accepted:
        points = []
        for sample in samples:
            x, y, w, h = sample.box
            points.append(sample._replace(box=(x * x_scale, y * y_scale, w * x_scale, h * y_scale)))
        scaled.append((segment, kind, points))
    tracks = tracking.build_tracks(scaled, asset)
    mapping = []
    for (_, record), track in zip(accepted, tracks, strict=True):
        if record.get("status") == "ambiguous_server_id":
            track.observed_only = True
        if "frame_limits" in record:
            track.frame_limits = tuple(record["frame_limits"])
        mapping.append(dict(**record, track_id=track.id))
    return tracks, mapping + rejected


def _check_stop(should_stop: Callable[[], bool] | None) -> None:
    if should_stop and should_stop():
        raise PerceptionCancelled("YOLO 검출이 중단되었습니다.")


def _select(asset: VideoAsset, times: list[float], segments: Sequence[SegmentInfo], fps: float):
    pts = json.loads(Path(asset.pts_path).read_text(encoding="utf-8"))
    if (not pts or not asset.proxy.pts_identical or len(pts) != asset.proxy.frame_count
            or len(pts) != asset.meta.frame_count or times != io.frame_times(pts, asset.meta.time_base)
            or any(a >= b for a, b in pairwise(pts))):
        raise PerceptionError("YOLO 분석에 필요한 원본·프록시 프레임 및 PTS 대응을 확인할 수 없습니다.")
    sampled = {}
    first = 0
    for s in segments:
        if s.id in sampled or s.start_frame != first or not first <= s.end_frame < len(pts):
            raise PerceptionError("YOLO 장면의 원본 프레임 범위가 겹치거나 누락되었습니다.")
        sampled[s.id] = io.sample_indices(times, fps, first, s.end_frame)
        first = s.end_frame + 1
    if first != len(pts):
        raise PerceptionError("YOLO 장면에 포함되지 않은 원본 프레임이 있습니다.")
    return pts, sampled


def _line(stream, obj) -> None:
    stream.write(json.dumps(obj, ensure_ascii=False, allow_nan=False) + "\n")


def _save(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def detect_and_track(
    asset: VideoAsset, times: list[float], segments: list[SegmentInfo], profile: ResolvedProfile, *,
    progress: Progress | None = None, should_stop: Callable[[], bool] | None = None,
    evidence_dir: Path | None = None, expected_signature: dict | None = None,
    settings: CoreSettings | None = None, local: bool = False,
) -> list[Track]:
    pts, sampled = _select(asset, times, segments, float(profile.params["perception.analysis_fps"]))
    local_trackers = {}
    if local:
        from privframe.core.video.tracking import local_tracking
        tracker_id = profile.part("perception.tracker").candidate.id
    order = [f for frames in sampled.values() for f in frames]
    run_id = uuid4().hex
    sessions = {} if local else {(s.id, kind): f"pf-{run_id}-{s.id}-{kind}" for s in segments for kind in tracking.KINDS}
    observations: dict[SessionTrack, list[tracking.Sample]] = defaultdict(list)
    conflicts: dict[SessionTrack, list[tuple[tracking.Sample, int]]] = defaultdict(list)
    done = 0
    with ExitStack() as stack:
        _check_stop(should_stop)
        client = stack.enter_context(YoloClient.from_env(settings))
        signature = _signature(client)
        if expected_signature is not None and signature != expected_signature:
            raise PerceptionError("YOLO 모델 구성이 캐시 키를 계산한 이후 바뀌었습니다. 다시 실행하세요.")
        frames = stack.enter_context(closing(io.iter_proxy(asset, order, should_stop)))
        if evidence_dir is not None:
            evidence_dir.mkdir(parents=True, exist_ok=True)
            _save(evidence_dir / "models.json", signature["models"])
            sample_file = stack.enter_context((evidence_dir / "samples.jsonl").open("w", encoding="utf-8"))
            batch_file = stack.enter_context((evidence_dir / "batches.jsonl").open("w", encoding="utf-8"))
        for segment, indices in sampled.items():
            if local:
                for kind in tracking.KINDS:
                    local_trackers[segment, kind] = local_tracking.MotionTracker(kind, preserve_overlap=tracker_id == PART_TRACKER)
            for batch in batched(indices, BATCH_SIZE):
                images = list(islice(frames, len(batch)))
                _check_stop(should_stop)
                if (tuple(f for f, _ in images) != batch
                        or any(image.shape[:2] != (asset.proxy.height, asset.proxy.width) for _, image in images)):
                    raise PerceptionError("디코딩한 프록시 프레임 번호·크기가 원본과 대응하지 않습니다.")
                encoded = encode_frames(images)
                for kind in tracking.KINDS:
                    _check_stop(should_stop)
                    rows = client.detect(kind, encoded, min_score=tracking.MIN_SCORE[kind],
                                         imgsz=signature["models"][kind]["defaults"]["imgsz"],
                                         track_session=sessions.get((segment, kind)))
                    for f, image in images:
                        if local:
                            vehicles = local_tracking.plate_vehicles(client.last_raw[kind][f]) if kind == "plate" else None
                            local_trackers[segment, kind].feed(
                                f, times[f], [(d.box, d.score) for d in rows[f]], image, vehicles)
                            continue
                        for det in rows[f]:
                            key = (segment, kind, det.track_id)
                            sample = tracking.Sample(f, times[f], det.box, det.score)
                            if det.ambiguous_index is None:
                                observations[key].append(sample)
                            else:
                                conflicts[key].append((sample, det.ambiguous_index))
                    if evidence_dir is not None:
                        for request in client.batches:
                            _line(batch_file, dict(segment=segment, kind=kind, **request))
                if evidence_dir is not None:
                    for image in encoded[0]:
                        f = image["frame"]
                        _line(sample_file, dict(frame_index=f, pts=pts[f], time_s=times[f], segment=segment,
                                                id=image["id"], width=asset.proxy.width, height=asset.proxy.height,
                                                png_sha256=hashlib.sha256(base64.b64decode(image["data"])).hexdigest(),
                                                raw={k: client.last_raw[k][f] for k in tracking.KINDS}))
                done += len(batch)
                label = "YOLO 검출 · 로컬 추적" if local else "YOLO 서버 검출·추적"
                tell(progress, f"{label} {done}/{len(order)}", done / len(order))
    _check_stop(should_stop)
    if local:
        tracks = local_tracking.finish(local_trackers, sampled, times, asset, part_context=tracker_id == PART_TRACKER)
        mapping = [dict(track_id=t.id, tracker=tracker_id, segment=t.segment, kind=t.kind,
                        **({"frame_limits": t.frame_limits} if t.frame_limits is not None else {}),
                        observed_frames=[p.f for p in t.points if p.score > 0],
                        interpolated_frames=[p.f for p in t.points if p.score == 0]) for t in tracks]
    else:
        tracks, mapping = _tracks(observations, sessions, sampled, times, asset, conflicts)
    if evidence_dir is not None:
        _save(evidence_dir / "track-map.json", mapping)
    tell(progress, f"트랙 {len(tracks)}개", 1.0)
    return tracks
