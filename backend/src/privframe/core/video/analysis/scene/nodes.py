"""Describe scenes from their keyframes and record the evidence."""
from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from privframe.core.contracts.state import STEP_VERSION, CaseState
from privframe.core.infra import artifacts
from privframe.core.infra.runtime import CaseContext, note
from privframe.core.infra.steps import _inputs, _step, _write
from privframe.core.video.api import asset_from_state as _asset
from privframe.core.video.observations import linked_observations as linked
from privframe.core.video.observations.access import _segments
from privframe.core.video.observations.linked_observations import enabled as _linked
from privframe.core.video.vlm import Vision


def describe_segments(state: CaseState, runtime: Runtime[CaseContext]) -> dict[str, Any]:
    ctx, asset = runtime.context, _asset(state)
    key = artifacts.key(STEP_VERSION, "describe_segments", state["perception"]["detect"]["key"], _inputs(ctx, "perceive/describe_segments"))
    if _linked(ctx):
        base = ctx.workdir / "perception"
        version = linked.prompt_version(ctx)
        vision = Vision(ctx.services, asset, evidence_dir=base / "vlm_v2")
        descriptions, records = {}, {}
        for segment in _segments(ctx):
            result = vision.describe_segment(segment)
            descriptions[segment.id] = result
            records[segment.id] = linked.capture(ctx.workdir, vision.last_evidence_path, result, version=version)
        _write(base / "segment_descriptions.json", descriptions)
        _write(base / "linked_scenes.json", records)
        key = artifacts.key(key, {sid: record["request_key"] for sid, record in records.items()})
        failed = sum(record["status"] == "failed" for record in records.values())
        note("segments", "perceive/describe_segments", f"장면 관찰 {len(records) - failed}개 · 실패 {failed}개")
        return {"perception": {"segments": {"attempted": len(records), "described": len(records) - failed, "failed": failed, "key": key}}}

    def compute() -> dict[str, Any]:
        vision = Vision(ctx.services, asset)
        descriptions = {segment.id: vision.describe_segment(segment) for segment in _segments(ctx)}
        _write(ctx.workdir / "perception" / "segment_descriptions.json", descriptions)
        return {"described": len(descriptions), "missing": sum(1 for value in descriptions.values() if not value)}

    told = _step(ctx, "describe_segments", key, ["perception/segment_descriptions.json"], compute, keep=lambda update: not update["missing"])
    note("segments", "perceive/describe_segments", f"장면 {told['described']} 설명")
    return {"perception": {"segments": {"described": told["described"]}}}
