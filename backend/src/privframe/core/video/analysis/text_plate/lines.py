"""Text lines: the text fragments of one line put together before the text check (experiments/grouping/plan.md §5).

The OCR links its readings of a line into a fragment only while the reading stays alike and close; a value that
changes (a speed display), a gap of a few seconds, or a camera that moves away and back starts a new fragment. A line
is one line of text at one place of one frame of reference: the screen (an overlay), the scene (a sign), a moving
object (the side of a bus), or a person (a name tag). Its value may change; the values are kept (`TextItem.readings`).

Two fragments, the second starting after the first ends in the same shot, are one line when one of these holds:
  together  they were read in the same frames, always at the same place (`same_place`).
  screen    each stays put in the picture, they are at the same place of the picture, and while each of them (read
            more than once) stayed put, the background moved at least MOVED text heights: the text is on the screen,
            not in the scene. Stillness and movement are seen together, inside a fragment; the gap is not looked at.
  scene     each stays put in the scene (carried over the camera's movement), they are at the same place of the scene,
            and the surroundings of that place (the box enlarged BAND times, the box itself left out, since the value
            may change) look like both ends at every sample of the gap (`band_likeness` >= FLOOR), uncovered.
  person    both lie on the same body track, at the same place of its box.
  followed  the surroundings of the first, followed frame by frame (Lucas-Kanade, points kept only when they come
            back to where they were), arrive where the second starts, and the second's, followed back, arrive where
            the first ended. Gaps up to FOLLOW_S. Off unless FOLLOW: on calibration data it joined different lines
            where a pattern repeats (rows of a table, cans side by side) and spread lines the OCR had already mixed
            (experiments/grouping/stage3 README §14). Kept for experiments.
A fragment read only once cannot show that it stays put: it joins by screen or scene only a fragment that can. A box
cut by the edge of the picture shows nothing about where its text stays (a text sliding out keeps its box at the edge).
Anything that cannot be checked (camera not registered, place off the picture or covered, points lost) gives no link.

Fragments are never one line when two of them were read in the same frame at different places, are in different
shots, or lie on different body tracks (or one on a body and one not); checked for the joined line as a whole. A
fragment with links to two lines that cannot be one gives up all its links. Links are applied in the order above,
shortest gap first. The text read is never used to decide: a value may change, and one name may be on two signs.

Nothing here reads a model or a file: frames come from the caller. Boxes are in analysis (proxy) pixels.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import combinations

import cv2
import numpy as np

from privframe.core.contracts import Box, Track
from privframe.core.video import registration as reg
from privframe.core.video.tracking.common import box_at, share_inside

ROW = 0.3  # same place: vertical centres within this share of the smaller height (0.5 let two tightly stacked rows
#            pass; measured on boxes read in one frame, which are never one line: experiments/grouping/stage3 README),
HEIGHTS = 1.5  # heights within this ratio,
OVERLAP = 0.8  # and the horizontal overlap at least this share of the narrower box (a part of a line, a shorter value)
BAND = 3.0  # the surroundings: the box enlarged this many times, the box itself left out
BAND_SIDE = 96  # long side of the compared surroundings
MIN_BAND = 0.5  # share of the surroundings that must lie in the picture
SEARCH = 0.25  # look this far (share of the box) around the expected place
FLOOR = 0.6  # least likeness of the surroundings at a gap sample to both ends (to be chosen on calibration data)
MOVED = 1.0  # screen: the background moved at least this many text heights between the two fragments
FOLLOW_S = 3.0  # followed: the longest gap
FB_PX = 1.0  # followed: a point is kept when, followed back, it returns within this many pixels
MIN_POINTS = 8  # followed: points needed at every step
COVERED = 0.5  # a sample is covered when this share of the surroundings lies inside another tracked box
EDGE = 2.0  # a box this close (analysis pixels) to the edge of the picture is cut by it: it does not show where the text is
ON_BODY = 0.6  # a text lies on a body when this share of it is inside the body box widened BODY_MARGIN each side
BODY_MARGIN = 0.2
MAX_DRIFT = 0.25  # person: the place within the body box may differ this much
ORDER = ("together", "screen", "scene", "person", "followed")
FOLLOW = False  # whether `followed` evidence is looked for (see above)
VERSION = 4  # part of the stored candidate check's key: raise when what the evidence or the joining decides changes

Frames = Callable[[list[int]], dict[int, np.ndarray]]  # frame indices -> grey analysis images
Reading = tuple[int, float, Box]  # frame, time, box


@dataclass
class Fragment:
    id: str
    shot: str
    readings: list[Reading]  # in time order
    body: str | None = None  # the body track it lies on, if any

    @property
    def first(self) -> Reading:
        return self.readings[0]

    @property
    def last(self) -> Reading:
        return self.readings[-1]


@dataclass
class Link:
    """One pair considered: `a` the fragment that ends first, `b` the other (indices)."""

    a: int
    b: int
    kind: str
    gap_s: float
    result: str  # "linked", "joined" (applied), or why not
    detail: dict = field(default_factory=dict)


# ---------- places ----------


def same_place(a: Box, b: Box) -> bool:
    """One line: on one row, of about one height, and overlapping across most of the narrower box."""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    low, high = min(ah, bh), max(ah, bh)
    if low <= 0 or min(aw, bw) <= 0 or high / low > HEIGHTS or abs((ay + ah / 2) - (by + bh / 2)) > ROW * low:
        return False
    return min(ax + aw, bx + bw) - max(ax, bx) >= OVERLAP * min(aw, bw)


def apart(x: Fragment, y: Fragment) -> bool:
    """Read in one frame at different places: two lines."""
    boxes = {f: box for f, _, box in y.readings}
    return any(f in boxes and not same_place(box, boxes[f]) for f, _, box in x.readings)


def whole(fragment: Fragment, size: tuple[int, int] | None) -> list[Reading]:
    """The readings whose box is not cut by the edge of a picture of `size` (height, width); all when no size."""
    if size is None:
        return list(fragment.readings)
    height, width = size
    return [r for r in fragment.readings if r[2][0] > EDGE and r[2][1] > EDGE and r[2][0] + r[2][2] < width - EDGE and r[2][1] + r[2][3] < height - EDGE]


def stays(fragment: Fragment, carry: Callable[[int, int], np.ndarray | None] | None, size: tuple[int, int] | None = None) -> bool | None:
    """Whether every reading is at the place of the middle one (carried to its frame by `carry`, or in the picture
    when `carry` is None). Readings cut by the edge of the picture (`size`) are left out: a text sliding out of the
    picture keeps its cut box at the edge. None when it cannot be told: fewer than two whole readings, or the camera
    not registered."""
    readings = whole(fragment, size)
    if len(readings) < 2:
        return None
    mf, _, mbox = readings[len(readings) // 2]
    for f, _, box in readings:
        if carry is not None and f != mf:
            matrix = carry(f, mf)
            if matrix is None:
                return None
            box = reg.move_box(matrix, box)
        if not same_place(box, mbox):
            return False
    return True


def on_body(fragment: Fragment, bodies: list[Track]) -> str | None:
    """The body track the text lies on at most of its readings (and at more than half of them), if any."""
    votes: dict[str, int] = {}
    for f, _, box in fragment.readings:
        hits = []
        for body in bodies:
            seen = box_at(body, f)
            if seen is None or seen[2] <= 0:
                continue
            reach = (seen[0] - BODY_MARGIN * seen[2], seen[1], seen[2] * (1 + 2 * BODY_MARGIN), seen[3])
            if share_inside(box, reach) >= ON_BODY:
                hits.append((seen[2] * seen[3], body.id))
        if hits:
            best = min(hits)[1]  # overlapping people: the smallest body is the most specific
            votes[best] = votes.get(best, 0) + 1
    if not votes:
        return None
    body, n = max(votes.items(), key=lambda kv: (kv[1], kv[0]))
    return body if 2 * n > len(fragment.readings) else None


# ---------- surroundings ----------


def band(image: np.ndarray, box: Box) -> tuple[np.ndarray, np.ndarray, Box] | None:
    """The surroundings of `box` in `image`: (pixels scaled to BAND_SIDE, mask leaving the box out, the window).
    The window is clipped to the picture; None when less than MIN_BAND of it is there, or it has no texture."""
    x, y, w, h = box
    if w < 2 or h < 2:
        return None
    full = (x + w / 2 - BAND * w / 2, y + h / 2 - BAND * h / 2, BAND * w, BAND * h)
    x0, y0 = max(0.0, full[0]), max(0.0, full[1])
    x1, y1 = min(float(image.shape[1]), full[0] + full[2]), min(float(image.shape[0]), full[1] + full[3])
    if x1 - x0 < 4 or y1 - y0 < 4 or (x1 - x0) * (y1 - y0) < MIN_BAND * full[2] * full[3]:
        return None
    window = (x0, y0, x1 - x0, y1 - y0)
    scale = BAND_SIDE / max(window[2], window[3])
    size = (max(4, round(window[2] * scale)), max(4, round(window[3] * scale)))
    ix0, iy0, ix1, iy1 = int(round(x0)), int(round(y0)), int(round(x1)), int(round(y1))
    pixels = cv2.resize(image[iy0:iy1, ix0:ix1], size, interpolation=cv2.INTER_AREA).astype(np.float32)
    mask = np.ones((size[1], size[0]), bool)
    bx0, by0 = int((x - x0) * scale), int((y - y0) * scale)
    mask[max(0, by0) : max(0, int(np.ceil((y + h - y0) * scale))), max(0, bx0) : max(0, int(np.ceil((x + w - x0) * scale)))] = False
    if mask.sum() < 16 or float(pixels[mask].std()) < 2.0:
        return None  # flat surroundings match anything
    return pixels, mask, window


def band_likeness(image: np.ndarray, window: Box, reference: tuple[np.ndarray, np.ndarray, Box]) -> float | None:
    """Best masked normalised correlation of `reference` (a `band`) within SEARCH of `window` (the reference's window
    where it is expected in `image`). None when the searched area leaves the picture."""
    template, mask, ref_window = reference
    x, y, w, h = window
    pad_x, pad_y = SEARCH * w / BAND, SEARCH * h / BAND  # a quarter of the box, not of the window
    area = (x - pad_x, y - pad_y, w + 2 * pad_x, h + 2 * pad_y)
    if not reg.inside(image, area):
        return None
    th, tw = template.shape
    scale = tw / w if w >= h else th / h
    ax, ay = int(round(area[0])), int(round(area[1]))
    aw, ah = int(round(area[2])), int(round(area[3]))
    region = cv2.resize(image[ay : ay + ah, ax : ax + aw], (max(tw, round(aw * scale)), max(th, round(ah * scale))), interpolation=cv2.INTER_AREA).astype(np.float32)
    views = np.lib.stride_tricks.sliding_window_view(region, (th, tw))  # (oy, ox, th, tw)
    t = template[mask] - template[mask].mean()
    cand = views[:, :, mask]  # (oy, ox, n)
    cand = cand - cand.mean(axis=2, keepdims=True)
    denominator = np.sqrt((cand**2).sum(axis=2) * float((t**2).sum()))
    with np.errstate(invalid="ignore", divide="ignore"):
        scores = np.where(denominator > 1e-6, (cand * t).sum(axis=2) / denominator, -1.0)
    return float(scores.max())


# ---------- following ----------


def follow(images: dict[int, np.ndarray], frames: list[int], box: Box) -> list[Box | None]:
    """The box carried through `frames` (in order; the box is at frames[0]) by the movement of its surroundings:
    corner points of the surroundings (the box itself left out) followed by Lucas-Kanade, kept only when followed back
    they return within FB_PX; the box moves with the similarity they agree on. None from the frame where too few
    points remain or the movement cannot be found."""
    out: list[Box | None] = [box]
    current = box
    for f, g in zip(frames, frames[1:]):
        a, b = images[f], images[g]
        x, y, w, h = current
        full = (x + w / 2 - BAND * w / 2, y + h / 2 - BAND * h / 2, BAND * w, BAND * h)
        mask = np.zeros(a.shape, np.uint8)
        x0, y0 = max(0, int(full[0])), max(0, int(full[1]))
        x1, y1 = min(a.shape[1], int(full[0] + full[2])), min(a.shape[0], int(full[1] + full[3]))
        if x1 - x0 < 4 or y1 - y0 < 4:
            break
        mask[y0:y1, x0:x1] = 255
        mask[max(0, int(y)) : max(0, int(y + h)), max(0, int(x)) : max(0, int(x + w))] = 0
        points = cv2.goodFeaturesToTrack(a, 60, 0.01, 3, mask=mask)
        if points is None or len(points) < MIN_POINTS:
            break
        ahead, status, _ = cv2.calcOpticalFlowPyrLK(a, b, points, None, winSize=(15, 15), maxLevel=2)
        back, status_back, _ = cv2.calcOpticalFlowPyrLK(b, a, ahead, None, winSize=(15, 15), maxLevel=2)
        good = (status.ravel() == 1) & (status_back.ravel() == 1) & (np.linalg.norm((back - points).reshape(-1, 2), axis=1) <= FB_PX)
        if good.sum() < MIN_POINTS:
            break
        matrix, inliers = cv2.estimateAffinePartial2D(points[good], ahead[good], method=cv2.RANSAC, ransacReprojThreshold=reg.REPROJECTION_PX)
        if matrix is None or inliers is None or int(inliers.sum()) < MIN_POINTS:
            break
        current = reg.move_box(matrix, current)
        out.append(current)
    return out + [None] * (len(frames) - len(out))


# ---------- evidence ----------


def _taken(x: Fragment, y: Fragment, fragments: list[Fragment], place: Callable[[Reading], Box | None]) -> str | None:
    """Another fragment read at the place between the two: the line goes through it, not straight from x to y."""
    for z in fragments:
        if z is x or z is y or z.shot != x.shot:
            continue
        for reading in z.readings:
            if x.last[1] < reading[1] < y.first[1]:
                where = place(reading)
                if where is not None and same_place(where, reading[2]):
                    return z.id
    return None


def _scene(x: Fragment, y: Fragment, camera: reg.Camera, images: dict[int, np.ndarray], tracked: Callable[[int], list[Box]]) -> tuple[str, dict]:
    """The `scene` evidence of x -> y, without its threshold: the least likeness over the gap."""
    (fx, _, bx), (fy, _, by) = x.last, y.first
    carried = camera.between(fx, fy)
    if carried is None:
        return "unverifiable:camera", {}
    if not same_place(reg.move_box(carried, bx), by):
        return "moved", {}
    ref_x, ref_y = band(images[fx], bx), band(images[fy], by)
    if ref_x is None or ref_y is None:
        return "unverifiable:edge", {}
    least, at = float("inf"), None
    for f in [*reg.gap_samples(fx, fy, camera.grid), fy]:
        from_x, from_y = camera.between(fx, f), camera.between(fy, f)
        if from_x is None or from_y is None:
            return "unverifiable:camera", {}
        win_x, win_y = reg.move_box(from_x, ref_x[2]), reg.move_box(from_y, ref_y[2])
        if f != fy and any(share_inside(win_x, other) >= COVERED for other in tracked(f)):
            return "unverifiable:covered", {"at": f}
        alike = [band_likeness(images[f], win_x, ref_x)] + ([band_likeness(images[f], win_y, ref_y)] if f != fy else [])
        if any(v is None for v in alike):
            return "unverifiable:edge", {"at": f}
        if min(alike) < least:
            least, at = min(alike), f
    return "measured", {"least": round(least, 3), "least_at": at}


def evidence(
    fragments: list[Fragment], *, frames: Frames, grid: list[list[int]], analysis: dict[str, list[int]], times: list[float],
    tracked: Callable[[int], list[Box]], masks: dict[int, list[Box]] | None = None, bodies: dict[str, Track] | None = None,
) -> list[Link]:
    """Every pair considered, with what was measured (`decide` turns it into a result under given numbers).
    `grid`: the camera chain per shot (`registration.grid_frames`); `analysis`: each shot's analysis frames (followed
    frame by frame); `tracked(f)`: boxes of other tracked things at f (faces, bodies, plates); `masks`: boxes left out
    of the camera's registration per frame."""
    order = sorted(range(len(fragments)), key=lambda i: (fragments[i].first[1], fragments[i].id))
    links = [Link(i, j, "together", 0.0, "linked", {}) for i, j in combinations(order, 2) if _together(fragments[i], fragments[j])]
    pairs = [(i, j) for i in order for j in order
             if fragments[j].shot == fragments[i].shot and fragments[j].first[1] > fragments[i].last[1] and not apart(fragments[i], fragments[j])]
    if not pairs:
        return links
    chain = sorted({f for shot in grid for f in shot})
    want = set(chain) | {f for x in fragments for f, _, _ in x.readings}
    for i, j in pairs:
        want |= set(reg.gap_samples(fragments[i].last[0], fragments[j].first[0], chain))
    follow_frames: dict[int, list[int]] = {i: [] for i in order}
    for i in order if FOLLOW else []:
        x = fragments[i]
        follow_frames[i] = [f for f in analysis.get(x.shot, []) if f >= x.last[0] and times[f] - x.last[1] <= FOLLOW_S]
        want |= set(follow_frames[i])
    images = frames(sorted(want))
    camera = reg.Camera(images, masks or {}, grid)
    size = next(iter(images.values())).shape[:2] if images else None
    image_still = {i: stays(fragments[i], None, size) for i in order}
    on_screen = {i: _on_screen(fragments[i], image_still[i], camera, size) for i in order}
    scene_still = {i: stays(fragments[i], camera.between, size) for i in order}
    ahead: dict[int, dict[int, Box | None]] = {}

    def followed(i: int) -> dict[int, Box | None]:
        if i not in ahead:
            ahead[i] = dict(zip(follow_frames[i], follow(images, follow_frames[i], fragments[i].last[2])))
        return ahead[i]

    for i, j in pairs:
        x, y = fragments[i], fragments[j]
        gap = round(y.first[1] - x.last[1], 3)
        (fx, _, bx), (fy, _, by) = x.last, y.first
        carried = camera.between(fx, fy)
        if same_place(bx, by):  # screen
            link = Link(i, j, "screen", gap, "", {})
            proven = [on_screen[i], on_screen[j]]
            if any(p is False for p in proven):  # not `False in`: a background that did not move is 0.0 == False
                link.result = "moves"
            elif all(p is None for p in proven):
                link.result = "unverifiable:read-once" if image_still[i] is None and image_still[j] is None else "unverifiable:camera"
            elif taken := _taken(x, y, fragments, lambda reading, bx=bx: bx):
                link.result = f"taken:{taken}"
            else:
                link.result, link.detail["background_moved"] = "measured", round(min(p for p in proven if p is not None), 3)
            links.append(link)
        if carried is not None and same_place(reg.move_box(carried, bx), by):  # scene
            link = Link(i, j, "scene", gap, "", {})
            proven = (scene_still[i], scene_still[j])

            def carried_place(reading: Reading, fx: int = fx, bx: Box = bx) -> Box | None:
                matrix = camera.between(fx, reading[0])
                return None if matrix is None else reg.move_box(matrix, bx)

            if False in proven:
                link.result = "moves"
            elif True not in proven:
                link.result = "unverifiable:read-once"
            elif taken := _taken(x, y, fragments, carried_place):
                link.result = f"taken:{taken}"
            else:
                link.result, link.detail = _scene(x, y, camera, images, tracked)
            links.append(link)
        if x.body is not None and x.body == y.body and bodies and x.body in bodies:  # person
            places = [_on(bodies[x.body], fx, bx), _on(bodies[y.body], fy, by)]
            drift = None if None in places else max(abs(places[0][k] - places[1][k]) for k in (0, 1))
            links.append(Link(i, j, "person", gap, "unverifiable:body" if drift is None else ("measured" if drift <= MAX_DRIFT else "moved"),
                              {} if drift is None else {"drift": round(drift, 3)}))
        if FOLLOW and gap <= FOLLOW_S and fy in follow_frames[i]:  # followed
            link = Link(i, j, "followed", gap, "", {})
            there = followed(i)[fy]
            if there is None:
                link.result = "unverifiable:lost"
            elif not same_place(there, by):
                link.result = "elsewhere"
            else:
                back = follow(images, [f for f in follow_frames[i] if f <= fy][::-1], by)[-1]
                link.result = "unverifiable:lost" if back is None else ("measured" if same_place(back, bx) else "elsewhere-back")
            links.append(link)
    return links


def _on_screen(fragment: Fragment, still: bool | None, camera: reg.Camera, size: tuple[int, int] | None = None) -> float | bool | None:
    """How far (text heights) the background moved, at most, while the fragment's box stayed put in the picture,
    measured from its first whole reading to each later one. False when the box moved; None when it cannot be told
    (fewer than two whole readings, camera not registered)."""
    if still is not True:
        return still
    readings = whole(fragment, size)
    f0, _, b0 = readings[0]
    cx, cy = b0[0] + b0[2] / 2, b0[1] + b0[3] / 2
    height = max(box[3] for _, _, box in readings)
    most = 0.0
    for f, _, _ in readings[1:]:
        matrix = camera.between(f0, f)
        if matrix is None:
            return None
        mx, my = matrix @ np.array([cx, cy, 1.0])
        most = max(most, float(np.hypot(mx - cx, my - cy)) / height)
    return most


def _on(body: Track, f: int, box: Box) -> tuple[float, float] | None:
    """The centre of `box` relative to the body box at f (0..1 inside it)."""
    seen = box_at(body, f)
    if seen is None or seen[2] <= 0 or seen[3] <= 0:
        return None
    return ((box[0] + box[2] / 2 - seen[0]) / seen[2], (box[1] + box[3] / 2 - seen[1]) / seen[3])


def _together(x: Fragment, y: Fragment) -> bool:
    boxes = {f: box for f, _, box in y.readings}
    shared = [(box, boxes[f]) for f, _, box in x.readings if f in boxes]
    return x.shot == y.shot and bool(shared) and all(same_place(a, b) for a, b in shared)


def decide(link: Link, *, floor: float = FLOOR, moved: float = MOVED) -> str:
    """The result of a measured link under the given numbers."""
    if link.result != "measured":
        return link.result
    if link.kind == "screen":
        return "linked" if link.detail["background_moved"] >= moved else "unverifiable:background-still"
    if link.kind == "scene":
        return "linked" if link.detail["least"] >= floor else "changed"
    return "linked"  # person, followed: no number to choose


# ---------- joining ----------


def never(xs: set[int], ys: set[int], fragments: list[Fragment]) -> bool:
    for i in xs:
        for j in ys:
            x, y = fragments[i], fragments[j]
            if x.shot != y.shot or x.body != y.body or apart(x, y):
                return True
    return False


def join(fragments: list[Fragment], links: list[Link], *, floor: float = FLOOR, moved: float = MOVED) -> tuple[list[list[int]], list[Link]]:
    """The lines (lists of fragment indices, in order of first reading) and the links with their final result:
    "joined", "contested", "never:<why>" or the evidence's own result."""
    out = [Link(k.a, k.b, k.kind, k.gap_s, decide(k, floor=floor, moved=moved), dict(k.detail)) for k in links]
    live = [k for k in out if k.result == "linked"]
    neighbours: dict[int, set[int]] = {}
    for k in live:
        neighbours.setdefault(k.a, set()).add(k.b)
        neighbours.setdefault(k.b, set()).add(k.a)
    contested = {i for i, near in neighbours.items() if any(never({p}, {q}, fragments) for p, q in combinations(sorted(near), 2))}
    group = {i: {i} for i in range(len(fragments))}
    for k in sorted(live, key=lambda k: (ORDER.index(k.kind), k.gap_s, fragments[k.a].id, fragments[k.b].id)):
        if k.a in contested or k.b in contested:
            k.result = "contested"
            continue
        a, b = group[k.a], group[k.b]
        if a is b:
            k.result = "joined"
            continue
        if never(a, b, fragments):
            k.result = "never"
            continue
        united = a | b
        for i in united:
            group[i] = united
        k.result = "joined"
    lines = {id(g): sorted(g, key=lambda i: (fragments[i].first[1], fragments[i].id)) for g in group.values()}
    return sorted(lines.values(), key=lambda g: (fragments[g[0]].first[1], fragments[g[0]].id)), out
