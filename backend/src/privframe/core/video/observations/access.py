"""Load a case's video assets and observations with their original frame coverage."""
from __future__ import annotations

from pathlib import Path

from privframe.core.contracts import SegmentInfo, Track, VideoAsset, VideoUnderstanding
from privframe.core.contracts.state import CaseState
from privframe.core.infra.runtime import CaseContext
from privframe.core.infra.steps import _read
from privframe.core.video.observations import understanding as views


def _asset(state: CaseState) -> VideoAsset:
    return VideoAsset.model_validate(state["video"])


def _understanding(state: CaseState) -> VideoUnderstanding:
    """The case's video understanding with its coverage filled in (an artifact written before coverage was
    stored gets it here, once)."""
    path = Path(state["understanding"]["path"])
    understanding = views.load(path)
    if not understanding.visible and understanding.tracks:
        views.save(views.with_coverage(understanding, _asset(state)), path)
    return understanding


def _tracks(ctx: CaseContext) -> list[Track]:
    return [Track.model_validate(t) for t in _read(ctx.workdir / "perception" / "tracks.json")]


def _segments(ctx: CaseContext) -> list[SegmentInfo]:
    return [SegmentInfo.model_validate(s) for s in _read(ctx.workdir / "perception" / "segments.json")]
