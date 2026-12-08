"""Joining person groups that show one object, before the person VLM (experiments/grouping/plan.md §4).

Evidence ② "stayed in place". A fragment of one group ends and a fragment of the same kind (face-face, body-body)
of another group starts later in the same shot, more than MIN_GAP_S later: shorter gaps are the tracker's own
call (it bridges them itself, and where it did not, it had a reason; re-linking short breaks by position alone is
what the plan rejected). They are one object when
  0. at rest: over REST_S at the first's end and at the second's start, neither moved more than AT_REST box heights
     a second against the background (carried over the camera's movement). An object that was walking is not one
     that stayed: stage 1 found the wrong joins on the calibration videos among such fragments,
  1. place: carried over the camera's movement, the last box of the first is where the second starts
     (IoU >= SAME_BODY_IOU),
  2. persistence: at every sample of the gap (every STEP_S, and the frames next to both ends) that place is inside
     the picture, not covered by another tracked thing, and looks like both ends (`registration.likeness` >= FLOOR),
  3. not taken: no other fragment of the same kind is at that place during the gap.
Any missing answer (camera not registered, place off screen or covered) means "unverifiable": no link.

Groups are never joined when something says they are two objects (§4.3), checked for the joined group as a whole:
two fragments of one kind seen in the same frames at different places, bodies the grouping already holds apart,
fragments the tracker cut on purpose (`frame_limits`: their positions are what it did not trust), or a known face
similarity below SPLIT_SIMILARITY. A group with links to two groups that cannot be one gives up all its links
(§4.4). Links are applied shortest gap first; ties by group order.

Nothing here reads a model or a file: frames come from the caller, so the same inputs give the same result.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from privframe.core.contracts import Box, Track, TrackPoint
from privframe.core.video import registration as reg
from privframe.core.video.registration import STEP_S, Camera, gap_samples, grid_frames  # noqa: F401  (shared with text lines)
from privframe.core.video.tracking.common import box_at, iou, share_inside
from privframe.core.video.tracking.local_tracking import MAX_GAP_S

FLOOR = 0.6  # least likeness of a gap sample to both ends (chosen on calibration data: experiments/grouping/stage1)
MIN_GAP_S = MAX_GAP_S  # the local tracker bridges gaps up to this itself
REST_S = 1.0  # how much of each fragment's end (and the next one's start) shows whether it was at rest
AT_REST = 0.2  # box heights per second against the background (chosen on calibration data: experiments/grouping/stage1)
COVERED = 0.5  # a sample is covered when this share of the place lies inside another tracked box
SAME_PLACE_IOU = 0.5  # SAME_BODY_IOU of identity.py: one place, and one object seen twice
SPLIT_SIMILARITY = 0.30  # identity.py: below this mean face similarity two groups are not one person

Members = list[tuple[list[str], list[str]]]  # per group: face track ids, body track ids
Frames = Callable[[list[int]], dict[int, np.ndarray]]  # frame indices -> grey analysis images


@dataclass
class Link:
    """One pair of groups considered: `a` the group whose fragment ends first, `b` the other (indices of members)."""

    a: int
    b: int
    kind: str
    tracks: tuple[str, str]
    gap_s: float
    result: str  # "linked", "joined" (applied), or why not
    detail: dict = field(default_factory=dict)


# ---------- evidence ② (the camera chain is registration.Camera) ----------


def _detected(track: Track) -> list:
    return [p for p in track.points if p.score > 0] or list(track.points)


def _scaled(box: Box, scale: float) -> Box:
    return (box[0] * scale, box[1] * scale, box[2] * scale, box[3] * scale)


def handovers(members: Members, by_id: dict[str, Track]) -> list[tuple[int, int, str, str, float]]:
    """For every ordered pair of groups and kind, the closest pair of fragments where one ends and the other starts
    later in the same shot: (group a, group b, track of a, track of b, gap in seconds)."""
    out = []
    for a, (faces_a, bodies_a) in enumerate(members):
        for b, (faces_b, bodies_b) in enumerate(members):
            if a == b:
                continue
            for mine, theirs in ((faces_a, faces_b), (bodies_a, bodies_b)):
                best = None
                for x in mine:
                    end = _detected(by_id[x])[-1]
                    for y in theirs:
                        if by_id[y].segment != by_id[x].segment:
                            continue
                        start = _detected(by_id[y])[0]
                        if start.t - end.t > MIN_GAP_S and (best is None or start.t - end.t < best[-1]):
                            best = (x, y, start.t - end.t)
                if best:
                    out.append((a, b, *best))
    return out


def needed_frames(candidates, by_id: dict[str, Track], grid: list[int]) -> set[int]:
    """Frames `stayed_in_place` reads: the camera chain, both ends and the gap samples."""
    wanted: set[int] = set(grid)
    for _, _, x, y, _ in candidates:
        end, start = _detected(by_id[x])[-1], _detected(by_id[y])[0]
        wanted |= {end.f, start.f, *gap_samples(end.f, start.f, grid)}
    return wanted


def window(track: Track, at_end: bool) -> tuple[TrackPoint, TrackPoint] | None:
    """First and last detection within REST_S of the fragment's end (or start); None when fewer than two."""
    seen = _detected(track)
    edge = seen[-1].t if at_end else seen[0].t
    near = [p for p in seen if abs(p.t - edge) <= REST_S]
    return (near[0], near[-1]) if len(near) >= 2 and near[-1].t > near[0].t else None


def speed(span: tuple[TrackPoint, TrackPoint], camera: Camera, scale: float) -> float | None:
    """How fast the thing moved against the background over `span` (a `window`), in box heights per second: the
    first box carried over the camera's movement, then compared with the last. None when the camera could not be
    registered between them."""
    first, last = span
    carried = camera.between(first.f, last.f)
    if carried is None:
        return None
    (x0, y0, w0, h0), (x1, y1, w1, h1) = reg.move_box(carried, _scaled(first.box, scale)), _scaled(last.box, scale)
    moved = float(np.hypot(x1 + w1 / 2 - x0 - w0 / 2, y1 + h1 / 2 - y0 - h0 / 2))
    return moved / ((h0 + h1) / 2) / (last.t - first.t)


def stayed_in_place(
    a: int, b: int, x: str, y: str, gap: float, *, members: Members, by_id: dict[str, Track], tracks: list[Track],
    camera: Camera, images: dict[int, np.ndarray], scale: float, floor: float = FLOOR, rest: float = AT_REST,
) -> Link:
    track_x, track_y = by_id[x], by_id[y]
    end, start = _detected(track_x)[-1], _detected(track_y)[0]
    link = Link(a, b, track_x.kind, (x, y), round(gap, 3), "", {})
    spans = [window(track_x, at_end=True), window(track_y, at_end=False)]
    if None in spans:
        link.result = "unverifiable:short"
        return link
    speeds = [speed(span, camera, scale) for span in spans]
    if None in speeds:
        link.result = "unverifiable:camera"
        return link
    link.detail["speed"] = round(max(speeds), 3)
    if link.detail["speed"] > rest:
        link.result = "moving"
        return link
    box_x, box_y = _scaled(end.box, scale), _scaled(start.box, scale)
    carried = camera.between(end.f, start.f)
    if carried is None:
        link.result = "unverifiable:camera"
        return link
    place_iou = iou(reg.move_box(carried, box_x), box_y)
    link.detail["place_iou"] = round(place_iou, 3)
    if place_iou < SAME_PLACE_IOU:
        link.result = "moved"
        return link
    ref_x, ref_y = reg.patch(images[end.f], box_x), reg.patch(images[start.f], box_y)
    if ref_x is None or ref_y is None:
        link.result = "unverifiable:edge"
        return link
    samples = gap_samples(end.f, start.f, camera.grid)
    ours = set(members[a][0] + members[a][1] + members[b][0] + members[b][1])
    others = [t for t in tracks if t.id not in ours and t.segment == track_x.segment]
    least = 1.0
    for f in samples:
        from_x, from_y = camera.between(end.f, f), camera.between(start.f, f)
        if from_x is None or from_y is None:
            link.result = "unverifiable:camera"
            return link
        place_x, place_y = reg.move_box(from_x, box_x), reg.move_box(from_y, box_y)
        for other in others:
            seen = box_at(other, f)
            if seen is None:
                continue
            seen = _scaled(seen, scale)
            if other.kind == track_x.kind and iou(seen, place_x) >= SAME_PLACE_IOU:
                link.result, link.detail["taken_by"] = "taken", other.id
                return link
            if share_inside(place_x, seen) >= COVERED:
                link.result, link.detail["covered_by"] = "unverifiable:covered", other.id
                return link
        alike = [reg.likeness(images[f], place_x, ref_x), reg.likeness(images[f], place_y, ref_y)]
        if any(v is None for v in alike):
            link.result = "unverifiable:edge"
            return link
        if min(alike) < least:
            least, link.detail["least_at"] = min(alike), f
    link.detail["samples"], link.detail["least"] = len(samples), round(least, 3)
    link.result = "changed" if least < floor else "linked"
    return link


# ---------- groups ----------


def _apart_in_view(xs: list[str], ys: list[str], by_id: dict[str, Track]) -> bool:
    """Two fragments of one kind detected in the same frames, at different places."""
    for x in xs:
        boxes_x = {p.f: p.box for p in by_id[x].points if p.score > 0}
        for y in ys:
            if by_id[y].kind != by_id[x].kind:
                continue
            shared = [f for f in (p.f for p in by_id[y].points if p.score > 0) if f in boxes_x]
            if shared:
                boxes_y = {p.f: p.box for p in by_id[y].points}
                if sum(iou(boxes_x[f], boxes_y[f]) for f in shared) / len(shared) < SAME_PLACE_IOU:
                    return True
    return False


def _cut_siblings(x: Track, y: Track) -> bool:
    if x.kind != y.kind or x.segment != y.segment or x.frame_limits is None or y.frame_limits is None:
        return False
    first, second = (x, y) if x.points[-1].f <= y.points[0].f else (y, x)
    return first.frame_limits[1] == first.points[-1].f and second.frame_limits[0] == second.points[0].f


def different(
    one: tuple[list[str], list[str]], other: tuple[list[str], list[str]], by_id: dict[str, Track],
    apart: set[frozenset[str]], similarity: dict[frozenset[str], float],
) -> str:
    """Why the two groups cannot be one object, or "" when nothing says so."""
    tracks_one, tracks_other = one[0] + one[1], other[0] + other[1]
    if _apart_in_view(tracks_one, tracks_other, by_id):
        return "seen apart"
    if any(frozenset((p, q)) in apart for p in one[1] for q in other[1]):
        return "held apart"
    if any(_cut_siblings(by_id[p], by_id[q]) for p in tracks_one for q in tracks_other):
        return "cut on purpose"
    known = [similarity[frozenset((p, q))] for p in one[0] for q in other[0] if frozenset((p, q)) in similarity]
    if known and sum(known) / len(known) < SPLIT_SIMILARITY:
        return "faces differ"
    return ""


def consolidate(
    members: Members, links: list[Link], by_id: dict[str, Track], *, apart: set[frozenset[str]],
    similarity: dict[frozenset[str], float],
) -> tuple[Members, list[list[int]]]:
    """Apply the links that survive §4.3 and §4.4. Returns the new groups and, for each, the old groups it joins
    (`parts`, in old order). `links` get their final result in place."""
    live = [link for link in links if link.result == "linked"]
    for link in live:
        why = different(members[link.a], members[link.b], by_id, apart, similarity)
        if why:
            link.result = f"blocked:{why}"
    live = [link for link in live if link.result == "linked"]
    neighbours: dict[int, set[int]] = {}
    for link in live:
        neighbours.setdefault(link.a, set()).add(link.b)
        neighbours.setdefault(link.b, set()).add(link.a)
    contested = {g for g, ns in neighbours.items()
                 if any(different(members[p], members[q], by_id, apart, similarity) for p in ns for q in ns if p < q)}
    for link in live:
        if link.a in contested or link.b in contested:
            link.result = "contested"
    parent = list(range(len(members)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    joined = {i: (list(members[i][0]), list(members[i][1])) for i in range(len(members))}
    for link in sorted((x for x in live if x.result == "linked"), key=lambda x: (x.gap_s, min(x.a, x.b), max(x.a, x.b))):
        ra, rb = root(link.a), root(link.b)
        if ra == rb:
            link.result = "joined"
            continue
        why = different(joined[ra], joined[rb], by_id, apart, similarity)
        if why:
            link.result = f"blocked:{why}"
            continue
        keep, gone = min(ra, rb), max(ra, rb)
        parent[gone] = keep
        joined[keep] = (joined[keep][0] + joined[gone][0], joined[keep][1] + joined[gone][1])
        link.result = "joined"
    roots = sorted({root(i) for i in range(len(members))})
    parts = [[i for i in range(len(members)) if root(i) == r] for r in roots]
    merged = [([t for i in group for t in members[i][0]], [t for i in group for t in members[i][1]]) for group in parts]
    return merged, parts


# ---------- the whole step ----------


def join_groups(
    members: Members, tracks: list[Track], *, times: list[float], scale: float, frames: Frames,
    apart: set[frozenset[str]], similarity: dict[frozenset[str], float], floor: float = FLOOR, rest: float = AT_REST,
) -> tuple[Members, list[list[int]], list[Link]]:
    """`check_handovers`, then `consolidate`. Returns the new groups, the old groups each joins, and every link
    considered."""
    links = check_handovers(members, tracks, times=times, scale=scale, frames=frames, floor=floor, rest=rest)
    if not links:
        return members, [[i] for i in range(len(members))], []
    merged, parts = consolidate(members, links, {t.id: t for t in tracks}, apart=apart, similarity=similarity)
    return merged, parts, links


def check_handovers(
    members: Members, tracks: list[Track], *, times: list[float], scale: float, frames: Frames, floor: float = FLOOR,
    rest: float = AT_REST,
) -> list[Link]:
    """Evidence ② for every handover between groups. `frames` reads grey analysis images (`scale` = analysis
    pixels per original pixel). Handovers with a fragment seen once near the gap are settled without reading a
    frame. The camera chain is the video's own STEP_S grid (fixed from its first frame), kept only around the
    handovers left, so which handovers are checked never changes the frames the camera is registered on."""
    by_id = {t.id: t for t in tracks}
    candidates = handovers(members, by_id)
    settled: dict[int, Link] = {}
    for n, (a, b, x, y, gap) in enumerate(candidates):
        if window(by_id[x], at_end=True) is None or window(by_id[y], at_end=False) is None:
            settled[n] = Link(a, b, by_id[x].kind, (x, y), round(gap, 3), "unverifiable:short", {})
    open_ = [c for n, c in enumerate(candidates) if n not in settled]
    if not open_:
        return [settled[n] for n in range(len(candidates))]
    reach: dict[str, list[int]] = {}  # per shot: the frames its tracks cover
    for track in tracks:
        span = reach.setdefault(track.segment, [track.points[0].f, track.points[-1].f])
        span[0], span[1] = min(span[0], track.points[0].f), max(span[1], track.points[-1].f)
    spans: dict[str, list[int]] = {}
    ends: set[int] = set()  # the frames the speed is judged between
    for _, _, x, y, _ in open_:
        (x0, x1), (y0, y1) = window(by_id[x], at_end=True), window(by_id[y], at_end=False)
        ends |= {x0.f, x1.f, y0.f, y1.f}
        span = spans.setdefault(by_id[x].segment, [x0.f, y1.f])
        span[0], span[1] = min(span[0], x0.f), max(span[1], y1.f)
    (whole,) = grid_frames(times, [(0, len(times) - 1)])
    margin = round(STEP_S * len(times) / max(times[-1] - times[0], 1e-9)) if len(times) > 1 else 0
    grid_by_shot = [[f for f in whole if max(lo - margin, reach[shot][0]) <= f <= min(hi + margin, reach[shot][1])] for shot, (lo, hi) in sorted(spans.items())]
    images = frames(sorted(needed_frames(open_, by_id, [f for shot in grid_by_shot for f in shot]) | ends))
    masks: dict[int, list[Box]] = {}
    for f in images:
        for track in tracks:
            seen = box_at(track, f)
            if seen is not None:
                masks.setdefault(f, []).append(_scaled(seen, scale))
    camera = Camera(images, masks, [[f for f in shot if f in images] for shot in grid_by_shot])
    rows = iter([stayed_in_place(a, b, x, y, gap, members=members, by_id=by_id, tracks=tracks, camera=camera, images=images, scale=scale, floor=floor, rest=rest)
                 for a, b, x, y, gap in open_])
    return [settled[n] if n in settled else next(rows) for n in range(len(candidates))]
