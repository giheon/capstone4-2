"""Recognize text and verify text and plate review candidates."""
from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from privframe.core.contracts import TextItem, Track
from privframe.core.contracts.state import STEP_VERSION, CaseState
from privframe.core.infra import artifacts
from privframe.core.infra.runtime import CaseContext, activity, note
from privframe.core.infra.steps import _inputs, _read, _step, _write
from privframe.core.video.api import asset_from_state as _asset
from privframe.core.video.io import load_times
from privframe.core.video.observations.access import _segments, _tracks
from privframe.core.video.vlm import Vision


def ocr(state: CaseState, runtime: Runtime[CaseContext]) -> dict[str, Any]:
    ctx, asset = runtime.context, _asset(state)
    services = ctx.services
    inputs = _inputs(ctx, "perceive/ocr")
    if options := services.part("perception.ocr").candidate.options:
        inputs.append(options)
    key = artifacts.key(STEP_VERSION, "ocr", state["perception"]["detect"]["key"], inputs)
    keep_readings = bool(options and options.get("readings"))

    def compute() -> dict[str, Any]:
        times = load_times(asset)
        readings: dict[str, list[dict]] = {}
        if services.is_fixture("perception.ocr"):
            text_tracks, texts = services.fixture.texts(asset, times)
        else:
            from privframe.core.video import perception

            text_tracks, texts, readings = perception.read_text(asset, times, _segments(ctx), services.profile)
        _write(ctx.workdir / "perception" / "texts.json", {"tracks": [t.model_dump() for t in text_tracks], "texts": [t.model_dump() for t in texts]})
        if keep_readings:  # every reading of every text track, as read (experiments/grouping/plan.md §5.7)
            _write(ctx.workdir / "perception" / "ocr_readings.json", {"tracks": readings})
        return {"count": len(texts), "shown": " · ".join(f'"{t.text}" {t.confidence:.2f}' for t in texts[:4])}

    files = ["perception/texts.json"] + (["perception/ocr_readings.json"] if keep_readings else [])
    read = _step(ctx, "ocr", key, files, compute)
    note("text_items", "perceive/ocr", f"글자 {read['count']}곳" + (f" · {read['shown']}" if read["shown"] else ""))
    return {"perception": {"texts": {"count": read["count"], "key": key}}}


def _checking(ctx: CaseContext) -> bool:
    return ctx.services.part("perception.candidate_check").candidate.id != "off"


def check_candidates(state: CaseState, runtime: Runtime[CaseContext]) -> dict[str, Any]:
    """Plate and text candidates put together by object, and the doubtful ones looked at again, before the analysis
    (part perception.candidate_check). Off: every track is a target, as measured
    up to stage 2."""
    ctx, asset = runtime.context, _asset(state)
    if not _checking(ctx):
        return {"perception": {"candidates": {"checked": False}}}
    from privframe.core.video.analysis.text_plate import candidates, plate_fusion

    mode = ctx.services.part("perception.candidate_check").candidate.id
    joining = mode == candidates.LINES_MODE  # plate-ocr-fusion, then the pieces of one text line put together
    fusion = mode == plate_fusion.MODE or joining
    version = (plate_fusion.MODE, plate_fusion.VERSION, plate_fusion.weight_hash()) if fusion else candidates.VERSION
    if joining:
        from privframe.core.video.analysis.text_plate import lines

        version = (*version, candidates.LINES_MODE, lines.VERSION, lines.FLOOR, lines.MOVED, ctx.services.profile.params.get("perception.analysis_fps", 12))
    key = artifacts.key(STEP_VERSION, "check_candidates", version, state["perception"]["detect"]["key"], state["perception"]["texts"]["key"], _inputs(ctx, "perceive/check_candidates"))

    def compute() -> dict[str, Any]:
        base = ctx.workdir / "perception"
        text_data = _read(base / "texts.json")
        text_tracks = [Track.model_validate(t) for t in text_data["tracks"]]
        texts = [TextItem.model_validate(t) for t in text_data["texts"]]
        vision, width, height = Vision(ctx.services, asset), asset.meta.display_width, asset.meta.display_height
        recheck = None
        looked = 0

        def inspect(kind, boxed, crops):
            nonlocal looked
            looked += 1
            return vision.check_candidate(kind, boxed, crops)

        if fusion:
            if not ctx.services.is_fixture("vlm.inspect"):
                recheck = plate_fusion.FullFramePlates(asset)
            found = plate_fusion.consolidate(_tracks(ctx), text_tracks, texts, load_times(asset),
                                             (width, height), recheck=recheck, verify_link=inspect)
        else:
            found = candidates.consolidate(_tracks(ctx), text_tracks, texts)
        initial_looks = sum(candidates.needs_look(c) for c in found)

        def look(c):
            return inspect(c.kind, *candidates.views(c, width, height))

        line_record: list[dict] = []
        if joining:  # plates first (a ruled-out plate's texts become text candidates), then lines, then texts
            import cv2

            from privframe.core.video.io import iter_proxy

            failed = candidates.check(found, look, only="plate")
            found, line_record = candidates.join_lines(
                found, tracks=_tracks(ctx), times=load_times(asset), segments=_segments(ctx), scale=asset.proxy.scale,
                frames=lambda indices: {f: cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) for f, image in iter_proxy(asset, indices)},
                analysis_fps=float(ctx.services.profile.params.get("perception.analysis_fps", 12)),
            )  # fmt: skip
            failed += candidates.check(found, look)
        else:
            failed = candidates.check(found, look)
        if not fusion:
            looked = initial_looks
        _write(base / "candidates.json", candidates.to_json(found))
        if joining:  # every pair of text pieces considered, what was found and whether they became one line
            _write(base / "text-lines.json", {"floor": lines.FLOOR, "moved": lines.MOVED, "pairs": line_record})
        if fusion:
            _write(base / "plate-recheck.json", {"model_sha256": version[2], "frames": recheck.cache if recheck else {},
                                                 "errors": recheck.errors if recheck else {}})
            failed += len(recheck.errors) if recheck else 0
            failed += sum("error" in c.fusion.get("unassigned", {}) for c in found)
        counts = {status: sum(c.status == status for c in found) for status in ("kept", "uncertain", "excluded")}
        pieces = sum(len(c.plate_tracks) + len(c.texts) for c in found)
        return {"candidates": len(found), "pieces": pieces, "looked": looked, "failed": failed, **counts}

    files = ["perception/candidates.json"] + (["perception/plate-recheck.json"] if fusion else []) + (["perception/text-lines.json"] if joining else [])
    done = _step(ctx, "check_candidates", key, files, compute, keep=lambda update: not update["failed"])
    note("candidates", "perceive/check_candidates", f"후보 {done['pieces']} → {done['candidates']} (같은 대상 통합) · 영상 모델 확인 {done['looked']} · 유지 {done['kept']} · 불확실 {done['uncertain']} · 제외 {done['excluded']}" + (f" · 확인 실패 {done['failed']}" if done["failed"] else ""))
    if done["looked"] or done["pieces"] != done["candidates"]:
        activity(f"번호판 · 글자 후보 {done['pieces']}개를 같은 대상끼리 묶어 {done['candidates']}개로 정리했고, 의심스러운 {done['looked']}개를 영상 모델로 다시 봤습니다 (제외 {done['excluded']} · 불확실 {done['uncertain']}).")
    return {"perception": {"candidates": {**done, "checked": True}}}
