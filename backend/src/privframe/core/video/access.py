"""Load a case's video assets and observations with their original frame coverage."""
from __future__ import annotations

from pathlib import Path

from privframe.core.contracts import VideoAsset, VideoUnderstanding
from privframe.core.contracts.state import CaseState

from privframe.core.video import understanding as views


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
