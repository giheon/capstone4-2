"""Ingest the original and prepare its frame-aligned proxy."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from langgraph.runtime import Runtime

from privframe.core.contracts import VideoAsset, VideoMeta
from privframe.core.contracts.state import STEP_VERSION, CaseState
from privframe.core.infra import artifacts
from privframe.core.infra.runtime import CaseContext, activity, note
from privframe.core.infra.steps import _inputs, _read, _step, _write
from privframe.core.video.preprocess.media import make_proxy, probe
from privframe.core.video.tracking.common import yolo_detector_kinds


def ingest(state: CaseState, runtime: Runtime[CaseContext]) -> dict[str, Any]:
    ctx = runtime.context
    upload = state["upload"]
    meta, pts = probe(Path(upload["path"]), upload.get("filename"))
    _write(ctx.workdir / "pts.json", pts)
    activity("원본을 수정하지 않고 보존했고, 영상의 형식을 읽었습니다.")
    rate = "가변 프레임레이트" if meta.vfr else f"{meta.avg_frame_rate} fps"
    note("video", "ingest", f"원본 보존 · {meta.display_width}×{meta.display_height} · {meta.frame_count:,}프레임 · {rate} · {meta.codec} {meta.profile} · 오디오 {meta.audio}")
    return {"video": {"meta": meta.model_dump()}, "facts": []}  # what is known comes from the video and the user's answers


def ingest_probe(state: CaseState, runtime: Runtime[CaseContext]) -> dict[str, Any]:
    ctx = runtime.context
    meta = VideoMeta.model_validate(state["video"]["meta"])
    fps = float(ctx.services.param("perception.analysis_fps", 12))
    samples = max(1, round(meta.duration_s * fps))
    return {"perception": {"probe": {"frames": meta.frame_count, "analysis_fps": fps, "samples": samples, "rotation": meta.rotation}}}


def proxy_step(state: CaseState, runtime: Runtime[CaseContext]) -> dict[str, Any]:
    ctx = runtime.context
    meta = VideoMeta.model_validate(state["video"]["meta"])
    short_side = int(ctx.services.param("perception.proxy_short_side", 640))
    strict_pts = bool(yolo_detector_kinds(ctx.services.profile))
    inputs = _inputs(ctx, "perceive/make_proxy")
    if strict_pts:
        inputs.append("strict-pts-v1")
    key = artifacts.key(STEP_VERSION, "make_proxy", meta.sha256, inputs)

    def compute() -> dict[str, Any]:
        proxy = make_proxy(meta, _read(ctx.workdir / "pts.json"), ctx.workdir / "proxy.mp4", short_side,
                           require_identical_pts=strict_pts)
        return {"proxy": proxy.model_dump()}

    from privframe.core.contracts import Proxy

    proxy = Proxy.model_validate(_step(ctx, "make_proxy", key, ["proxy.mp4"], compute)["proxy"])
    asset = VideoAsset(meta=meta, proxy=proxy, pts_path=str(ctx.workdir / "pts.json"))
    same = "원본과 동일" if proxy.pts_identical else "프레임 순번으로 대응"
    note("pts_map", "perceive/make_proxy", f"프록시 {proxy.width}×{proxy.height} · {proxy.frame_count:,}프레임 · PTS {same}")
    activity("분석용 축소 사본을 만들었습니다. 프레임 수가 원본과 같습니다.")
    return {"video": asset.model_dump(), "perception": {"proxy": {"width": proxy.width, "height": proxy.height, "pts_identical": proxy.pts_identical, "key": key}}}
