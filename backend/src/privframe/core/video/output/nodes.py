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
    # Draw exactly what regions.json records (coordinates to 0.1 px): the output check reads the file and draws the
    # mosaic again, and a size or edge one rounding step apart is a different mosaic (design 41, stage 2: 140.01 wide
    # rounded to 140.0 turned 26-pixel blocks into 24-pixel ones, and the region was judged left out).
    regions = regions_from_json(regions_to_json(regions))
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
    """Check the output. What the checks find decides where the case goes:

    - something redacted is recognisable again (profile `verify.reidentify: repair`, up to MAX_REPAIRS rounds):
      back to the renderer with more cover;
    - the image quality outside the regions is under the minimums: one more render here, in this node, and the
      better of the two outputs is kept (design 41; the stripes seen on record did not come back on a re-render).
      A local defect that stays is a warning, not a failure (verify.Thresholds);
    - otherwise on to the report.
    """
    from privframe.core.video.output.verify import SCAN_OFF, measure, passed, warnings

    ctx, asset = runtime.context, _asset(state)
    understanding = _understanding(state)
    decisions = _decisions(state)
    timeline = views.timeline(asset, understanding)
    regions = regions_from_json(_read(ctx.workdir / "regions.json"))
    expected = expected_frames(understanding, decisions, timeline)
    rounds = state.get("repair_rounds", 0)
    reidentify = _reidentify(ctx)

    def check(path: Path) -> Any:
        checker = _checker(ctx, rounds, asset, understanding, decisions, timeline) if reidentify else None
        return measure(asset.meta, path, regions, expected=expected, checker=checker, unchecked="측정 안 함" if reidentify else SCAN_OFF)

    output = dict(state["output"])
    result = check(Path(output["path"]))
    note("verification", "verify_output", " · ".join(f"{r.check}: {r.verdict}" for r in result.rows))
    if result.leaks and rounds < MAX_REPAIRS:
        repairs = _repairs(result.leaks, decisions, timeline, asset, state.get("repairs") or {})
        frames = len({leak.frame for leak in result.leaks})
        activity(f"출력의 {frames}개 프레임에서 가려야 할 대상이 보여, 그 자리를 더 가려 다시 렌더합니다.", "warn")
        note("repairs", "verify_output", f"노출 {len(result.leaks)}곳 · {frames}프레임 → 보정 {rounds + 1}회차")
        patch(renderSteps=_steps(1))
        return Command(update={"verification": [r.wire() for r in result.rows], "repairs": repairs, "repair_rounds": rounds + 1}, goto="render_original")
    update: dict[str, Any] = {}
    if result.quality.verdict != "pass" and result.comparable:
        result, rendered = _render_again(ctx, asset, regions, Path(output["path"]), result, check)
        if rendered is not None:
            update["output"] = {**output, **rendered}
    rows = result.rows
    warned = warnings(rows)
    judged = sum(1 for r in rows if r.verdict == "pass" or r.verdict == "info")
    patch(renderSteps=_steps(4, f"{judged} / {len(rows)} 통과" + (f" · 경고 {len(warned)}" if warned else "")))
    if not passed(rows):
        activity("출력 검증에 실패한 항목이 있습니다: " + ", ".join(r.check for r in rows if r.verdict == "fail"), "warn")
    elif warned:
        activity(f"출력 검증을 마쳤습니다. 경고 {len(warned)}항목이 있습니다: " + ", ".join(warned), "warn")
    else:
        activity(f"출력 검증 {len(rows)}항목을 모두 통과했습니다.", "done")
    return Command(update={"verification": [r.wire() for r in rows], **update}, goto="report")


def _reidentify(ctx: CaseContext) -> bool:
    """Whether the profile looks for redacted things in the output (`verify.reidentify`; on unless turned off)."""
    part = ctx.services.profile.parts.get("verify.reidentify")
    return part is None or part.candidate.id != "off"


def _checker(ctx: CaseContext, rounds: int, asset: VideoAsset, understanding: Any, decisions: list[Decision], timeline: Any) -> Any:
    if ctx.services.is_fixture("perception.face_detector"):
        return ctx.services.fixture.checker(rounds, decisions, asset.meta.display_width, asset.meta.display_height)
    from privframe.core.video import perception

    return perception.output_checker(ctx.services.profile, asset, understanding, decisions, timeline)


def _render_again(ctx: CaseContext, asset: VideoAsset, regions: dict[int, list[Region]], output: Path, first: Any, check: Any) -> tuple[Any, dict[str, Any] | None]:
    """Render the same regions once more beside the first output and keep the better of the two (verify.Verification
    .preference: other rows, quality grade, defective frames, damaged area). Returns the kept verification and, when
    the new render was kept, the output facts that changed. Any error keeps the first output and its verification."""
    from privframe.core.video.output.render import encoder_for, render
    from privframe.core.video.output.verify import QUALITY_CHECK

    def facts(v: Any) -> str:
        return f"{v.quality.verdict} · 미달 {len(v.defects)}프레임 · 훼손 면적 합 {sum(a for _, a in v.defects):.2%}"

    retry = output.with_name(f"{output.stem}.retry{output.suffix}")
    activity("처리 영역 밖 화질이 기준에 못 미친 프레임이 있어, 같은 결정으로 한 번 더 렌더해 비교합니다.", "warn")
    patch(renderSteps=_steps(1))
    try:
        encoder = encoder_for(ctx.services.part("render.encoder").candidate.id, asset.meta)
        rendered = render(asset.meta, retry, regions, encoder)
        patch(renderSteps=_steps(3))
        second = check(retry)
    except Exception as error:  # noqa: BLE001 - the first output stands whatever went wrong with the second
        retry.unlink(missing_ok=True)
        note("verification_retry", "verify_output", f"다시 렌더하지 못해 첫 출력을 씀: {error}")
        patch(renderSteps=_steps(3))
        return first, None
    keep_new = second.preference() < first.preference()
    note("verification_retry", "verify_output", f"첫 출력 {facts(first)} · 다시 렌더 {facts(second)} → {'다시 렌더한 출력' if keep_new else '첫 출력'}을 씀")
    kept = second if keep_new else first
    said = f"다시 렌더해 비교함: 첫 출력 {facts(first)} · 다시 렌더 {facts(second)} → {'다시 렌더한 출력' if keep_new else '첫 출력'}을 씀"
    kept.rows[:] = [r.model_copy(update={"note": f"{r.note} · {said}" if r.note else said}) if r.check == QUALITY_CHECK else r for r in kept.rows]
    if not keep_new:
        retry.unlink(missing_ok=True)
        return kept, None
    retry.replace(output)
    return kept, {"sizeBytes": rendered.size_bytes, "frames": rendered.frames, "modifiedFrames": rendered.modified_frames, "seconds": round(rendered.seconds, 1)}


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
