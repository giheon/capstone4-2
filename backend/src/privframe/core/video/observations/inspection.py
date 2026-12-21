"""Frame and crop selection for an on-demand visual inspection."""
from __future__ import annotations

from typing import Any

from privframe.core.contracts import VideoUnderstanding

from privframe.core.video.io import index_at
from privframe.core.video.tracking.common import PART_TRACKER
from privframe.core.video.vlm import box_at


def inspection_frames(understanding: VideoUnderstanding, targets: list[dict[str, Any]], times: list[float], target: str | None, start: float | None, end: float | None) -> list[tuple[int, Any]]:
    """Up to four (frame index, crop) pairs for a visual inspection."""
    if target:
        kind = next((t["kind"] for t in targets if t["id"] == target), None)
        tracks = understanding.tracks_for(target, "body" if kind == "person" else "text")
        points = sorted((p for t in tracks for p in t.points), key=lambda p: p.f)
        if start is not None or end is not None:
            lo, hi = start or 0.0, end if end is not None else times[-1]
            points = [p for p in points if lo <= p.t <= hi] or points
        if points:
            step = max(1, len(points) // 3)
            picks = points[::step][:3]
            return [(p.f, _union(understanding, target, p.f) or p.box) for p in picks]
    lo = start or 0.0
    hi = end if end is not None else times[-1]
    count = 4 if hi - lo > 2 else 2
    return [(index_at(times, lo + (hi - lo) * (i + 0.5) / count), None) for i in range(count)]

def _union(understanding: VideoUnderstanding, target: str, frame: int) -> Any:
    """Body box of a person at a frame when there is one (so the crop shows clothing and nearby text)."""
    for track in understanding.tracks_for(target, "body"):
        if understanding.provenance.get("perception.tracker") == PART_TRACKER and track.frame_limits:
            if not track.frame_limits[0] <= frame <= track.frame_limits[1]:
                continue
        box = box_at(track, frame)
        if box is not None:
            return box
    return None
