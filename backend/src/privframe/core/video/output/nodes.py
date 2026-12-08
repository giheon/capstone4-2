"""Render reviewed decisions on the original and handle verification or repair."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from langgraph.runtime import Runtime
from langgraph.types import Command

from privframe.core.contracts import Decision, VideoAsset
from privframe.core.contracts.state import CaseState
from privframe.core.infra.runtime import CaseContext, activity, note, patch
from privframe.core.infra.steps import _dir, _read, _write
from privframe.core.video.api import asset_from_state as _asset
from privframe.core.video.api import understanding_from_state as _understanding
from privframe.core.video.geometry import (
    SPATIAL_SCALE,
    STRENGTH,
    Region,
    build_regions,
    expected_frames,
    regions_from_json,
    regions_to_json,
    render_shape,
    scale_box,
)
from privframe.core.video.observations import understanding as views

MAX_REPAIRS = 2  # times the output check may send a case back to the renderer


RENDER_STEPS = ["원본 디코드", "프레임 수정 · 재인코딩", "스트림 복사 · 마무리", "출력 검증"]


def _steps(active: int, detail: str | None = None) -> list[dict[str, Any]]:
    out = []
    for index, label in enumerate(RENDER_STEPS):
        step: dict[str, Any] = {"label": label, "state": "done" if index < active else "running" if index == active else "pending"}
        if detail and index == active - 1:
            step["detail"] = detail
        out.append(step)
    return out


def _decisions(state: CaseState) -> list[Decision]:
    return [Decision.model_validate(d) for d in state["plan"]["decisions"]]


def render_original(state: CaseState, runtime: Runtime[CaseContext]) -> dict[str, Any]:
    from privframe.core.video.output.render import encoder_for, render

    ctx, asset = runtime.context, _asset(state)
    understanding = _understanding(state)
    decisions = _decisions(state)
    regions = build_regions(understanding, decisions, views.timeline(asset, understanding), width=asset.meta.display_width, height=asset.meta.display_height)
    for frame, extra in regions_from_json(state.get("repairs") or {}).items():
        regions.setdefault(frame, []).extend(extra)
    _write(ctx.workdir / "regions.json", regions_to_json(regions))
    source = Path(asset.meta.path)
    stem = Path(asset.meta.filename).stem
    output = _dir(ctx, "output") / f"{stem}.privframe{source.suffix or '.mp4'}"
    encoder = encoder_for(ctx.services.part("render.encoder").candidate.id, asset.meta)
    round_number = state.get("repair_rounds", 0)
    activity("원본 스트림에 처리 결과를 입히고 있습니다." if not round_number else f"검증에서 드러난 자리를 더 가려 다시 렌더합니다 ({round_number}회차).")
    seen = {"step": -1}

    def progress(text: str, fraction: float) -> None:
        step = 0 if fraction < 0.05 else 1 if fraction < 0.95 else 2
        if step != seen["step"]:
            seen["step"] = step
            patch(renderSteps=_steps(step))
            note("render_progress", "render_original", text)

    result = render(asset.meta, output, regions, encoder, progress=progress)
    patch(renderSteps=_steps(3))
    info = {"path": str(output), "filename": output.name, "sizeBytes": result.size_bytes, "codec": f"{asset.meta.codec.upper()} {asset.meta.profile} · {result.codec_label}".strip(), "frames": result.frames, "modifiedFrames": result.modified_frames, "seconds": round(result.seconds, 1)}
    note("output", "render_original", f"{result.frames:,}프레임 중 {result.modified_frames:,}프레임 수정 · {result.codec_label} · {result.seconds:.1f}초")
    return {"output": info}


def verify_output(state: CaseState, runtime: Runtime[CaseContext]) -> Command[Literal["render_original", "report"]]:
    from privframe.core.video.output.verify import passed, verify

    ctx, asset = runtime.context, _asset(state)
    understanding = _understanding(state)
    decisions = _decisions(state)
    timeline = views.timeline(asset, understanding)
    regions = regions_from_json(_read(ctx.workdir / "regions.json"))
    if ctx.services.is_fixture("perception.face_detector"):
        checker = ctx.services.fixture.checker(state.get("repair_rounds", 0), decisions, asset.meta.display_width, asset.meta.display_height)
    else:
        from privframe.core.video import perception

        checker = perception.output_checker(ctx.services.profile, asset, understanding, decisions, timeline)
    rows = verify(asset.meta, Path(state["output"]["path"]), regions, expected=expected_frames(understanding, decisions, timeline), checker=checker)
    wire = [r.wire() for r in rows]
    ok = passed(rows)
    good = sum(1 for r in rows if r.verdict != "fail")
    note("verification", "verify_output", " · ".join(f"{r.check}: {r.verdict}" for r in rows))
    rounds = state.get("repair_rounds", 0)
    leaks = list(checker.leaks) if checker is not None else []
    if leaks and rounds < MAX_REPAIRS:
        repairs = _repairs(leaks, decisions, timeline, asset, state.get("repairs") or {})
        frames = len({leak.frame for leak in leaks})
        activity(f"출력의 {frames}개 프레임에서 가려야 할 대상이 보여, 그 자리를 더 가려 다시 렌더합니다.", "warn")
        note("repairs", "verify_output", f"노출 {len(leaks)}곳 · {frames}프레임 → 보정 {rounds + 1}회차")
        patch(renderSteps=_steps(1))
        return Command(update={"verification": wire, "repairs": repairs, "repair_rounds": rounds + 1}, goto="render_original")
    patch(renderSteps=_steps(4, f"{good} / {len(rows)} 통과"))
    activity(f"출력 검증 {len(rows)}항목을 모두 통과했습니다." if ok else "출력 검증에 실패한 항목이 있습니다: " + ", ".join(r.check for r in rows if r.verdict == "fail"), "done" if ok else "warn")
    return Command(update={"verification": wire}, goto="report")


def _repairs(leaks: list[Any], decisions: list[Decision], timeline: Any, asset: VideoAsset, earlier: dict[str, list[list[Any]]]) -> dict[str, list[list[Any]]]:
    """Regions that cover what the output check still recognised, added to the ones already asked for. Each is
    held for the timeline's padding around the frames it was seen on."""
    by_id = {d.id: d for d in decisions}
    out = regions_from_json(earlier)
    width, height = asset.meta.display_width, asset.meta.display_height
    for leak in leaks:
        decision = by_id.get(leak.ref)
        if decision is None:
            continue
        x, y, w, h = scale_box(leak.box, SPATIAL_SCALE.get(decision.scope, 1.1) * 1.15, width, height)  # a little wider than a tracked box: this one is a single sighting
        region = Region(x, y, w, h, render_shape(decision), decision.id, STRENGTH.get(decision.scope, 1.0))
        first, last = max(0, leak.span[0]), min(timeline.count - 1, leak.span[1])
        while first > 0 and timeline.times[leak.span[0]] - timeline.times[first - 1] <= timeline.pad:
            first -= 1
        while last < timeline.count - 1 and timeline.times[last + 1] - timeline.times[leak.span[1]] <= timeline.pad:
            last += 1
        for frame in range(first, last + 1):
            out.setdefault(frame, []).append(region)
    return regions_to_json(out)
