"""At-rest speed of evidence ② from every detection in the window, against the first and last only (stage 1 README
§14-3 (다), §18). The service (`consolidation.speed`) carries the window's first box over the camera chain to its last
and divides the move by the time: two boxes, so a face box that jitters by a few pixels at either end becomes speed.

Here every detection in the window (`consolidation.window`'s REST_S) is carried to the window's first frame by a
direct registration of the two frames (SIFT, the same `registration.register`, tracked boxes masked), and a least
squares line through the carried centres over time gives the speed (box heights per second, by the mean carried
height). "ends" is the same direct registration with the first and last detection only, so the two differ by the
fit alone, not by the camera route. Frames that cannot be registered are left out; fewer than two points -> None.
"""

from __future__ import annotations

import numpy as np

from privframe.core.video import registration as reg
from privframe.core.video.analysis.person import consolidation as con
from privframe.core.video.tracking.common import box_at

PASSED = ("linked", "joined", "contested")  # links whose speed decides them: every other check passed


def _near(track, at_end: bool) -> list:
    seen = con._detected(track)
    edge = seen[-1].t if at_end else seen[0].t
    return [p for p in seen if abs(p.t - edge) <= con.REST_S]


def _masks(tracks, f: int, scale: float) -> list:
    out = []
    for track in tracks:
        box = box_at(track, f)
        if box is not None:
            out.append(con._scaled(box, scale))
    return out


def fitted(points: list, tracks, images: dict, scale: float) -> dict:
    """Speeds of one window: {"line", "ends", "points", "dropped"}."""
    reference = points[0].f
    carried = []
    for p in points:
        box = con._scaled(p.box, scale)
        if p.f != reference:
            found = reg.register(images[p.f], images[reference], _masks(tracks, p.f, scale), _masks(tracks, reference, scale))
            if not found.valid:
                continue
            box = reg.move_box(found.matrix, box)
        x, y, w, h = box
        carried.append((p.t, x + w / 2, y + h / 2, h))
    out = {"points": len(carried), "dropped": len(points) - len(carried), "line": None, "ends": None}
    if len(carried) < 2 or carried[-1][0] <= carried[0][0]:
        return out
    t, cx, cy, h = (np.array(v, dtype=float) for v in zip(*carried, strict=True))
    height = float(np.mean(h))
    vx, vy = np.polyfit(t, cx, 1)[0], np.polyfit(t, cy, 1)[0]
    out["line"] = round(float(np.hypot(vx, vy)) / height, 3)
    out["ends"] = round(float(np.hypot(cx[-1] - cx[0], cy[-1] - cy[0])) / ((h[0] + h[-1]) / 2) / (t[-1] - t[0]), 3)
    return out


def refit(links: list, source) -> tuple[list, dict]:
    """Copies of `links` whose speed is the line fit, for the links every other check passed; the rest keep the
    service's speed (it only renames why they were not joined). Also the per-link detail for the record."""
    by_id = {t.id: t for t in source.tracks}
    chosen = [link for link in links if link.result.split(":")[0] in PASSED and link.detail.get("speed") is not None]
    windows = {link.tracks: (_near(by_id[link.tracks[0]], True), _near(by_id[link.tracks[1]], False)) for link in chosen}
    frames = sorted({p.f for pair in windows.values() for side in pair for p in side})
    images = source.images(frames) if frames else {}
    detail, out = {}, []
    for link in links:
        copy = con.Link(link.a, link.b, link.kind, link.tracks, link.gap_s, link.result, dict(link.detail))
        if link.tracks in windows:
            sides = [fitted(points, source.tracks, images, source.scale) for points in windows[link.tracks]]
            line = None if any(s["line"] is None for s in sides) else max(s["line"] for s in sides)
            detail["/".join(link.tracks)] = {"service": link.detail["speed"], "ends_direct": None if any(s["ends"] is None for s in sides) else max(s["ends"] for s in sides),
                                             "line": line, "windows": sides}
            if line is None:
                copy.result, copy.detail = "unverifiable:camera", {}
            else:
                copy.detail["speed"] = line
        out.append(copy)
    return out, detail
