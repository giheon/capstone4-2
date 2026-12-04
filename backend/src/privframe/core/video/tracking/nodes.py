"""Produce scene boundaries and sampled tracks in the existing detection step."""
from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from privframe.core.contracts.state import STEP_VERSION, CaseState
from privframe.core.infra import artifacts
from privframe.core.infra.runtime import CaseContext, activity, note
from privframe.core.infra.steps import _dir, _inputs, _step, _write
from privframe.core.video.api import asset_from_state as _asset
from privframe.core.video.io import load_times
from privframe.core.video.tracking.common import LOCAL_GROUPING, uses_yolo_batches, yolo_detector_kinds


def detect_track(state: CaseState, runtime: Runtime[CaseContext]) -> dict[str, Any]:
    ctx, asset = runtime.context, _asset(state)
    services = ctx.services
    inputs = _inputs(ctx, "perceive/detect_track")
    files = ["perception/segments.json", "perception/tracks.json"]
    fixture = services.is_fixture("perception.face_detector")
    options: dict[str, Any] = {}
    if (tracker := services.part("perception.tracker").candidate.id) in LOCAL_GROUPING:
        from privframe.core.video.tracking.local_tracking import policy

        inputs.append(policy(tracker))
    if not fixture and (remote_kinds := yolo_detector_kinds(services.profile)):
        from privframe.core.video.tracking import yolo_api

        signature = yolo_api.cache_signature(services.settings, kinds=remote_kinds)
        inputs.append(signature)
        options["settings"] = services.settings
        if uses_yolo_batches(services.profile):
            directory = "perception/yolo-api"
            files.extend(f"{directory}/{name}" for name in ("models.json", "samples.jsonl", "batches.jsonl", "track-map.json"))
            options.update(evidence_dir=ctx.workdir / directory, expected_signature=signature)
    key = artifacts.key(STEP_VERSION, "detect_track", state["perception"]["proxy"]["key"], inputs)

    def compute() -> dict[str, Any]:
        times = load_times(asset)
        out = _dir(ctx, "perception")
        if fixture:
            segments, tracks = services.fixture.tracks(asset, times)
        else:
            from privframe.core.video import perception

            segments = perception.find_segments(asset, times, services.profile)
            tracks = perception.detect_and_track(asset, times, segments, services.profile, **options)
        _write(out / "segments.json", [s.model_dump() for s in segments])
        _write(out / "tracks.json", [t.model_dump() for t in tracks])
        counts = {"segments": len(segments), **{kind: sum(1 for t in tracks if t.kind == kind) for kind in ("face", "person", "plate")}}
        isolated = sum(t.observed_only for t in tracks)
        if isolated:
            counts["ambiguous_id_observations"] = isolated
        return counts

    counts = _step(ctx, "detect_track", key, files, compute)
    note("tracks", "perceive/detect_track", f"장면 {counts['segments']} · 얼굴 {counts['face']} · 전신 {counts['person']} · 번호판 {counts['plate']} 트랙")
    activity(f"장면 {counts['segments']}개에서 얼굴 {counts['face']}개, 사람 {counts['person']}명, 번호판 {counts['plate']}개의 움직임을 따라갔습니다.")
    if isolated := counts.get("ambiguous_id_observations"):
        message = f"서버 추적 ID가 한 프레임의 서로 다른 박스에 중복되어 {isolated}개 관찰은 해당 프레임에만 표시합니다."
        note("track_conflicts", "perceive/detect_track", message)
        activity(message)
    return {"perception": {"detect": {**counts, "key": key}}}
