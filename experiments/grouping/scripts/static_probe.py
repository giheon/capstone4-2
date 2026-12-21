"""Stage 0 of experiments/grouping/static/design.md (§3): which way of judging "this picture stayed in place while the
detector lost it" could join the split fragments of still printed / on-screen people without wrong joins. Free,
local, diagnosis only: nothing here is a service change and no number chosen here is final (stage 1 chooses them).

`measure` runs, for every handover between groups (consolidation.handovers, same frames and camera chain as the
service's ② in `check_handovers`), each place method and each picture method, and keeps per gap sample what the
service's checks need (other tracks at the place, both ends' likeness). Records go to data/ (no face feature or
face similarity is written; they stay in memory for the run).

  place     P0  similarity over the whole frame, chained every STEP_S (the service's ②: registration.Camera)
            P1  homography over the whole frame, the same chain (SIFT, RANSAC 3 px, the same agreement rules)
            P2  homography of the surroundings only: the box grown to RING times its sides (at least RING_MIN px),
                tracked boxes left out, matched directly between the two frames (SIFT); P1 says where to look
            P3  P2 with ALIKED points and LightGlue (kornia 0.9.2, text_components._lightglue_pairs)
  picture   C0  registration.likeness on the proxy (the service's ②)
            C1  the same on the original frames
            C2  NCC after warping the end frame onto the sample by the place method's transform (original frames,
                ALIGN_SEARCH residual search)
            C3  SSIM of the C2 pair at its best position
            C4  SIFT points of the box (+C4_MARGIN) that agree between the end and the sample (RANSAC similarity);
                "not applicable" when the end box has fewer than C4_MIN_POINTS points
  guards    G1  every gap sample observable: registered, inside the picture, not covered (COVERED) and not taken
                by another track; a missed detection is not a missing observation (same as ② today)
            G2  repetition: the second strongest place of the end picture within REPEAT_REACH box sides (measured
                only: stage-0 data has no repeated print)
            G3  complete link: when two groups join, every measurable pair across them passes place and picture

`select` applies the rule fixed in design.md §3 v2.2: per (P, C) the threshold is just above the largest negative
that reaches the picture test (zero wrong joins), the criterion is how many positives pass, and a combination is
promising only when all four adjacent R02 X2 pairs pass.

    uv run --no-sync --with kornia==0.9.2 python -I experiments/grouping/scripts/static_probe.py measure synthetic ho public opened R02 registered
    uv run --no-sync python -I experiments/grouping/scripts/static_probe.py select
"""

from __future__ import annotations

import argparse
import json
import math
import resource
import sys
import time
from collections import Counter
from pathlib import Path

import cv2
import numpy as np
import yaml

sys.path.insert(0, str(Path(__file__).parent))

import causes  # noqa: E402
import stay  # noqa: E402
from privframe.core.contracts import Box  # noqa: E402
from privframe.core.video import io as video  # noqa: E402
from privframe.core.video import registration as reg  # noqa: E402
from privframe.core.video.analysis.person import consolidation as con  # noqa: E402
from privframe.core.video.tracking.common import box_at, iou, share_inside  # noqa: E402

ROOT = causes.ROOT
OUT = ROOT / "experiments/grouping/static/stage0"
RECORDS = ROOT / "data/experiments/grouping/static/stage0/records"
HO_CLIPS = ROOT / "data/experiments/grouping/heldout-person/clips"
OPENED = ("MOT17-04", "MOT17-09", "MOT17-11")  # MOT17 held-out sequences already opened: diagnosis only
REGISTERED = ("R01", "R03", "S01", "S02", "S04", "S05")  # narrowness / regression only (R02 is measured on its own)
STATIC_CLASSES = (7, 8, 12)  # MOT17: static person, distractor, reflection
X2_ADJACENT = {("T7", "T8"), ("T8", "T9"), ("T9", "T10"), ("T10", "T11")}  # R02 X2 fragments in time order

PLACES = ("P0", "P1", "P2", "P3")
PICTURES = ("C0", "C1", "C2", "C3", "C4")
PREFILTER = 0.2  # P2/P3 and pictures are measured only where P0 or P1 carries the box with IoU >= this
RING, RING_MIN, RING_LOOK = 6.0, 160.0, 1.5  # P2/P3 surroundings; the later frame is searched RING_LOOK times wider
ALIGN_SEARCH = 0.10
C4_SIDE, C4_MARGIN, C4_MIN_POINTS = 128, 0.10, 4
REPEAT_REACH = 2.0


# ---------- sources ----------


class Clip(stay.ClipSource):
    def __init__(self, folder: Path) -> None:
        old, stay.SYNTHETIC = stay.SYNTHETIC, folder.parent
        try:
            super().__init__(folder.name)
        finally:
            stay.SYNTHETIC = old

    def originals(self, frames: list[int]) -> dict[int, np.ndarray]:
        wanted, out = set(frames), {}
        capture = cv2.VideoCapture(str(self.path))
        f = 0
        while wanted - out.keys():
            ok, image = capture.read()
            if not ok:
                break
            if f in wanted:
                out[f] = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            f += 1
        return out


def video_originals(source: stay.VideoSource, frames: list[int]) -> dict[int, np.ndarray]:
    import av

    wanted, out, asset = set(frames), {}, source.asset
    if not wanted:
        return out
    last = max(wanted)
    with av.open(asset.meta.path) as container:
        stream = video.main_video(container)
        stream.thread_type = "AUTO"
        for index, frame in enumerate(container.decode(stream)):
            if index > last:
                break
            if index in wanted:
                out[index] = cv2.cvtColor(video.upright(frame.to_ndarray(format="bgr24"), asset.meta.rotation), cv2.COLOR_BGR2GRAY)
    return out


def static_ids(name: str) -> set[str]:
    out = set()
    for line in (causes.PUBLIC.parent / "source" / name / "gt/gt.txt").read_text().splitlines():
        row = line.split(",")
        if int(float(row[7])) in STATIC_CLASSES:
            out.add(row[1])
    return out


def load(group: str, name: str):
    """(source, role, static identities). Roles: threshold = its negatives set the stage-0 threshold;
    diagnosis = scored with that threshold only."""
    if group == "synthetic":
        return Clip(stay.SYNTHETIC / name), "threshold", set()
    if group == "ho":
        return Clip(HO_CLIPS / name), "threshold", set()
    if group in ("public", "opened"):
        return stay.public(name), "threshold" if group == "public" else "diagnosis", static_ids(name)
    source = stay.registered(name)
    if name == "R02":
        labels = yaml.safe_load((stay.LABELS / "R02.yaml").read_text())["tracks"]
        for track, row in labels.items():
            if row["label"] in ("X1", "X2") and row.get("confidence") == "high":
                source.truth[track] = row["label"]  # the poster people: the labels name them (gold matches may not)
        return source, "threshold", {"X1", "X2"}
    return source, "diagnosis", set()


NAMES = {
    "synthetic": list(stay.PEOPLE_CLIPS),
    "ho": sorted(p.name for p in HO_CLIPS.iterdir() if p.is_dir()) if HO_CLIPS.exists() else [],
    "public": list(causes.CALIBRATION),
    "opened": list(OPENED),
    "R02": ["R02"],
    "registered": list(REGISTERED),
}


# ---------- place methods ----------


def to3(matrix: np.ndarray | None) -> np.ndarray | None:
    if matrix is None:
        return None
    return np.vstack([matrix, [0.0, 0.0, 1.0]]) if matrix.shape == (2, 3) else matrix


def corner_box(matrix: np.ndarray, box: Box) -> Box | None:
    x, y, w, h = box
    points = np.float32([[x, y], [x + w, y], [x + w, y + h], [x, y + h]]).reshape(-1, 1, 2)
    moved = cv2.perspectiveTransform(points, matrix).reshape(-1, 2)
    if not np.all(np.isfinite(moved)) or not cv2.isContourConvex(moved.astype(np.float32)):
        return None
    if not 0.1 <= cv2.contourArea(moved) / max(w * h, 1e-9) <= 10.0:
        return None
    (x0, y0), (x1, y1) = moved.min(0), moved.max(0)
    return (float(x0), float(y0), float(x1 - x0), float(y1 - y0))


def carry(place: str, matrix: np.ndarray | None, box: Box) -> Box | None:
    if matrix is None:
        return None
    return reg.move_box(matrix[:2], box) if place == "P0" else corner_box(matrix, box)


def fit_homography(source: np.ndarray, target: np.ndarray) -> np.ndarray | None:
    if len(source) < reg.MIN_INLIERS:
        return None
    matrix, inliers = cv2.findHomography(source, target, cv2.RANSAC, reg.REPROJECTION_PX)
    if matrix is None or inliers is None:
        return None
    count = int(inliers.sum())
    if count < reg.MIN_INLIERS or count < reg.MIN_INLIER_SHARE * len(source):
        return None
    return matrix


def match_homography(first: reg.Features, second: reg.Features) -> np.ndarray | None:
    (points_a, described_a), (points_b, described_b) = first, second
    if described_a is None or described_b is None or len(points_a) < 4 or len(points_b) < 4:
        return None
    pairs = cv2.BFMatcher(cv2.NORM_L2).knnMatch(described_a, described_b, k=2)
    good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < reg.RATIO * p[1].distance]
    if len(good) < reg.MIN_INLIERS:
        return None
    return fit_homography(np.float32([points_a[m.queryIdx].pt for m in good]), np.float32([points_b[m.trainIdx].pt for m in good]))


class HomographyCamera:
    """registration.Camera with a homography per step (P1). Shares the SIFT points of the similarity camera."""

    def __init__(self, camera: reg.Camera, grid: list[list[int]]) -> None:
        self._points = camera._points
        self._to_start: dict[int, tuple[int, np.ndarray]] = {}
        chain = 0
        for frames in grid:
            previous = None
            for f in frames:
                step = None if previous is None else match_homography(self._points(f), self._points(previous))
                if step is None:
                    chain += 1
                    self._to_start[f] = (chain, np.eye(3))
                else:
                    self._to_start[f] = (chain, self._to_start[previous][1] @ step)
                previous = f
        self.grid = sorted(self._to_start)

    def _start_map(self, f: int):
        if f in self._to_start:
            return self._to_start[f]
        for g in sorted(self.grid, key=lambda g: (abs(g - f), g))[:2]:
            step = match_homography(self._points(f), self._points(g))
            if step is not None:
                chain, to_start = self._to_start[g]
                self._to_start[f] = (chain, to_start @ step)
                return self._to_start[f]
        return None

    def between(self, f: int, g: int) -> np.ndarray | None:
        a, b = self._start_map(f), self._start_map(g)
        if a is None or b is None or a[0] != b[0]:
            return None
        return np.linalg.inv(b[1]) @ a[1]


def grown(box: Box, factor: float, least: float, shape) -> tuple[int, int, int, int] | None:
    x, y, w, h = box
    gw, gh = max(factor * w, least), max(factor * h, least)
    x0, y0 = max(0, int(x + w / 2 - gw / 2)), max(0, int(y + h / 2 - gh / 2))
    x1, y1 = min(shape[1], int(x + w / 2 + gw / 2)), min(shape[0], int(y + h / 2 + gh / 2))
    return (x0, y0, x1 - x0, y1 - y0) if x1 - x0 >= 16 and y1 - y0 >= 16 else None


class Surroundings:
    """P2 / P3: a homography of the surroundings of a box, matched directly between two frames."""

    def __init__(self, images, masks, pairs, guess) -> None:
        self.images, self.masks, self.pairs, self.guess, self.cache = images, masks, pairs, guess, {}

    def _crop(self, f: int, area):
        x, y, w, h = area
        keep = np.full((h, w), 255, np.uint8)
        for bx, by, bw, bh in self.masks.get(f, []):
            keep[max(0, int(by - y)) : max(0, int(by + bh + 1 - y)), max(0, int(bx - x)) : max(0, int(bx + bw + 1 - x))] = 0
        return self.images[f][y : y + h, x : x + w], keep

    def between(self, f: int, g: int, box: Box) -> np.ndarray | None:
        if f == g:
            return np.eye(3)
        key = (f, g, tuple(round(v, 1) for v in box))
        if key not in self.cache:
            self.cache[key] = None
            look = self.guess(f, g, box)
            here = grown(box, RING, RING_MIN, self.images[f].shape)
            there = None if look is None else grown(look, RING * RING_LOOK, RING_MIN * RING_LOOK, self.images[g].shape)
            if here is not None and there is not None:
                (a, mask_a), (b, mask_b) = self._crop(f, here), self._crop(g, there)
                src, dst = self.pairs(a, mask_a, b, mask_b)
                if len(src) >= reg.MIN_INLIERS:
                    self.cache[key] = fit_homography(src + np.float32(here[:2]), dst + np.float32(there[:2]))
        return self.cache[key]


# ---------- picture methods ----------


def ssim(a: np.ndarray, b: np.ndarray) -> float:
    a, b = a.astype(np.float64), b.astype(np.float64)
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    blur = lambda z: cv2.GaussianBlur(z, (7, 7), 1.5)  # noqa: E731
    ma, mb = blur(a), blur(b)
    va, vb, cov = blur(a * a) - ma * ma, blur(b * b) - mb * mb, blur(a * b) - ma * mb
    return float((((2 * ma * mb + c1) * (2 * cov + c2)) / ((ma * ma + mb * mb + c1) * (va + vb + c2))).mean())


def aligned(reference: np.ndarray, matrix: np.ndarray, image: np.ndarray, box: Box) -> tuple[float, float] | None:
    """C2 / C3: the reference frame warped onto `image` by `matrix` (original pixels), compared at `box`."""
    x, y, w, h = box
    area = (x - ALIGN_SEARCH * w, y - ALIGN_SEARCH * h, w * (1 + 2 * ALIGN_SEARCH), h * (1 + 2 * ALIGN_SEARCH))
    if w < 2 or h < 2 or not reg.inside(image, area):
        return None
    ax, ay, aw, ah = (int(round(v)) for v in area)
    shift = np.array([[1.0, 0.0, -ax], [0.0, 1.0, -ay], [0.0, 0.0, 1.0]]) @ matrix
    warped = cv2.warpPerspective(reference, shift, (aw, ah), flags=cv2.INTER_LINEAR)
    valid = cv2.warpPerspective(np.ones_like(reference), shift, (aw, ah), flags=cv2.INTER_NEAREST, borderValue=0)
    s = reg.PATCH_SIDE / max(w, h)
    size = (max(2, round(aw * s)), max(2, round(ah * s)))
    tx, ty, tw, th = round((x - ax) * s), round((y - ay) * s), max(2, round(w * s)), max(2, round(h * s))
    warped, valid = cv2.resize(warped, size, interpolation=cv2.INTER_AREA), cv2.resize(valid, size, interpolation=cv2.INTER_NEAREST)
    region = cv2.resize(image[ay : ay + ah, ax : ax + aw], size, interpolation=cv2.INTER_AREA).astype(np.float32)
    template = warped[ty : ty + th, tx : tx + tw].astype(np.float32)
    if template.shape != (th, tw) or valid[ty : ty + th, tx : tx + tw].min() == 0 or float(template.std()) < 1e-3:
        return None
    if region.shape[0] < th or region.shape[1] < tw:
        return None
    scores = cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)
    _, best, _, (bx, by) = cv2.minMaxLoc(scores)
    return float(best), ssim(template, region[by : by + th, bx : bx + tw])


def _c4_crop(image: np.ndarray, box: Box, margin: float, scale: float):
    x, y, w, h = box
    area = (x - margin * w, y - margin * h, w * (1 + 2 * margin), h * (1 + 2 * margin))
    if not reg.inside(image, area):
        return None
    ax, ay, aw, ah = (int(round(v)) for v in area)
    return cv2.resize(image[ay : ay + ah, ax : ax + aw], (max(2, round(aw * scale)), max(2, round(ah * scale))), interpolation=cv2.INTER_CUBIC)


def c4_reference(image: np.ndarray, box: Box):
    scale = C4_SIDE / max(box[2], box[3], 1e-9)
    crop = _c4_crop(image, box, C4_MARGIN, scale)
    if crop is None:
        return None
    points, described = cv2.SIFT_create().detectAndCompute(crop, None)
    return points, described, scale


def c4_score(reference, image: np.ndarray, box: Box) -> int | None:
    """Agreeing SIFT points; -1 = not applicable (too few points at the end); None = off the picture."""
    if reference is None:
        return None
    points_a, described_a, scale = reference
    if described_a is None or len(points_a) < C4_MIN_POINTS:
        return -1
    crop = _c4_crop(image, box, reg.SEARCH, scale)
    if crop is None:
        return None
    points_b, described_b = cv2.SIFT_create().detectAndCompute(crop, None)
    if described_b is None or len(points_b) < 2:
        return 0
    pairs = cv2.BFMatcher(cv2.NORM_L2).knnMatch(described_a, described_b, k=2)
    good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < reg.RATIO * p[1].distance]
    if len(good) < 3:
        return 0
    _, inliers = cv2.estimateAffinePartial2D(np.float32([points_a[m.queryIdx].pt for m in good]),
                                             np.float32([points_b[m.trainIdx].pt for m in good]), method=cv2.RANSAC, ransacReprojThreshold=3.0)
    return int(inliers.sum()) if inliers is not None else 0


def second_peak(image: np.ndarray, box: Box) -> float | None:
    """G2: the strongest place, other than its own, where the picture of `box` appears within REPEAT_REACH sides."""
    reference = reg.patch(image, box)
    if reference is None:
        return None
    template, scale = reference
    x, y, w, h = box
    x0, y0 = max(0, int(x - REPEAT_REACH * w)), max(0, int(y - REPEAT_REACH * h))
    x1, y1 = min(image.shape[1], int(x + w + REPEAT_REACH * w)), min(image.shape[0], int(y + h + REPEAT_REACH * h))
    region = cv2.resize(image[y0:y1, x0:x1], (max(2, round((x1 - x0) * scale)), max(2, round((y1 - y0) * scale))), interpolation=cv2.INTER_AREA).astype(np.float32)
    if region.shape[0] < template.shape[0] or region.shape[1] < template.shape[1] or float(template.std()) < 1e-3:
        return None
    scores = cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)
    ox, oy = round((x - x0) * scale), round((y - y0) * scale)
    th, tw = template.shape
    scores[max(0, oy - th // 2) : oy + th // 2 + 1, max(0, ox - tw // 2) : ox + tw // 2 + 1] = -1.0
    return float(scores.max()) if scores.size else None


# ---------- measure ----------


def _scaled(box: Box, scale: float) -> Box:
    return (box[0] * scale, box[1] * scale, box[2] * scale, box[3] * scale)


def _to_original(matrix: np.ndarray, scale: float) -> np.ndarray:
    s, inverse = np.diag([scale, scale, 1.0]), np.diag([1 / scale, 1 / scale, 1.0])
    return inverse @ matrix @ s


def _centre_shift(a: Box, b: Box) -> float:
    return float(np.hypot(a[0] + a[2] / 2 - b[0] - b[2] / 2, a[1] + a[3] / 2 - b[1] - b[3] / 2)) / max((a[3] + b[3]) / 2, 1e-9)


def measure(source, static: set[str], pairs_by: dict) -> dict:
    started = time.perf_counter()
    tracks, members, scale = source.tracks, source.members, source.scale
    by_id = {t.id: t for t in tracks}
    candidates = con.handovers(members, by_id)
    short = {n for n, (_, _, x, y, _) in enumerate(candidates) if con.window(by_id[x], True) is None or con.window(by_id[y], False) is None}
    open_ = [c for n, c in enumerate(candidates) if n not in short]
    rows = []
    for n, (a, b, x, y, gap) in enumerate(candidates):
        ix, iy = source.truth.get(x), source.truth.get(y)
        rows.append({"a": a, "b": b, "kind": by_id[x].kind, "tracks": [x, y], "gap_s": round(gap, 3), "ids": [ix, iy],
                     "truth": None if None in (ix, iy) else ("same" if ix == iy else "different"),
                     "static": ix is not None and ix == iy and ix in static,
                     "different": con.different(members[a], members[b], by_id, source.apart, source.similarity),
                     "status": "short" if n in short else "open", "P": {}})
    if not open_:
        return {"rows": rows, "seconds": round(time.perf_counter() - started, 1)}
    # the frames and the camera chain exactly as consolidation.check_handovers builds them
    reach: dict[str, list[int]] = {}
    for track in tracks:
        span = reach.setdefault(track.segment, [track.points[0].f, track.points[-1].f])
        span[0], span[1] = min(span[0], track.points[0].f), max(span[1], track.points[-1].f)
    spans: dict[str, list[int]] = {}
    ends: set[int] = set()
    for _, _, x, y, _ in open_:
        (x0, x1), (y0, y1) = con.window(by_id[x], at_end=True), con.window(by_id[y], at_end=False)
        ends |= {x0.f, x1.f, y0.f, y1.f}
        span = spans.setdefault(by_id[x].segment, [x0.f, y1.f])
        span[0], span[1] = min(span[0], x0.f), max(span[1], y1.f)
    times = source.times
    (whole,) = reg.grid_frames(times, [(0, len(times) - 1)])
    margin = round(reg.STEP_S * len(times) / max(times[-1] - times[0], 1e-9)) if len(times) > 1 else 0
    grid_by_shot = [[f for f in whole if max(lo - margin, reach[shot][0]) <= f <= min(hi + margin, reach[shot][1])] for shot, (lo, hi) in sorted(spans.items())]
    images = source.images(sorted(con.needed_frames(open_, by_id, [f for shot in grid_by_shot for f in shot]) | ends))
    masks: dict[int, list[Box]] = {}
    for f in images:
        for track in tracks:
            seen = box_at(track, f)
            if seen is not None:
                masks.setdefault(f, []).append(_scaled(seen, scale))
    grid = [[f for f in shot if f in images] for shot in grid_by_shot]
    camera = reg.Camera(images, masks, grid)
    homography = HomographyCamera(camera, grid)

    def guess(f: int, g: int, box: Box) -> Box | None:
        return carry("P1", homography.between(f, g), box) or carry("P0", to3(camera.between(f, g)), box)

    local = {p: Surroundings(images, masks, pairs_by[p], guess) for p in ("P2", "P3") if p in pairs_by}

    def move(p: str, f: int, g: int, box: Box) -> np.ndarray | None:
        if p == "P0":
            return to3(camera.between(f, g))
        if p == "P1":
            return homography.between(f, g)
        return local[p].between(f, g, box)

    places = [p for p in PLACES if p in ("P0", "P1") or p in local]
    work: list[tuple[dict, str, list]] = []  # (row, place, samples with transforms) for the picture pass
    for row, (a, b, x, y, gap) in zip((r for r in rows if r["status"] == "open"), open_, strict=True):
        tx, ty = by_id[x], by_id[y]
        end, start = con._detected(tx)[-1], con._detected(ty)[0]
        box_x, box_y = _scaled(end.box, scale), _scaled(start.box, scale)
        spans_xy = [con.window(tx, at_end=True), con.window(ty, at_end=False)]
        ours = set(members[a][0] + members[a][1] + members[b][0] + members[b][1])
        others = [t for t in tracks if t.id not in ours and t.segment == tx.segment]
        samples = reg.gap_samples(end.f, start.f, camera.grid)
        coarse = {}
        for p in ("P0", "P1"):
            carried = carry(p, move(p, end.f, start.f, box_x), box_x)
            coarse[p] = None if carried is None else iou(carried, box_y)
        prefiltered = max((v for v in coarse.values() if v is not None), default=0.0) >= PREFILTER
        for p in places:
            if p in local and not prefiltered:
                continue
            out: dict = {}
            row["P"][p] = out
            speeds = []
            for first, last in spans_xy:
                box0 = _scaled(first.box, scale)
                moved = carry(p, move(p, first.f, last.f, box0), box0)
                if moved is None:
                    speeds.append(None)
                else:
                    shift = _centre_shift(moved, _scaled(last.box, scale)) * ((moved[3] + _scaled(last.box, scale)[3]) / 2)
                    speeds.append(shift / ((moved[3] + _scaled(last.box, scale)[3]) / 2) / (last.t - first.t))
            out["speed"] = None if None in speeds else round(max(speeds), 3)
            carried = carry(p, move(p, end.f, start.f, box_x), box_x)
            if carried is None:
                out["status"] = "unverifiable:camera"
                continue
            out["status"], out["place_iou"] = "ok", round(iou(carried, box_y), 3)
            if out["place_iou"] < con.SAME_PLACE_IOU or not prefiltered:
                continue
            # loop-back (reference): P2/P3 the round trip of two independent fits; P0/P1 the chain against a direct fit
            if p in local:
                back = move(p, start.f, end.f, box_y)
                round_trip = carry(p, back, carried) if back is not None else None
                out["loop"] = None if round_trip is None else round(_centre_shift(round_trip, box_x), 3)
            else:
                direct = (reg.match(camera._points(end.f), camera._points(start.f)).matrix if p == "P0"
                          else match_homography(camera._points(end.f), camera._points(start.f)))
                straight = carry(p, to3(direct), box_x) if direct is not None else None
                out["loop"] = None if straight is None else round(_centre_shift(straight, carried), 3)
            sampled = []
            for f in samples:
                hx, hy = move(p, end.f, f, box_x), move(p, start.f, f, box_y)
                place_x, place_y = carry(p, hx, box_x), carry(p, hy, box_y)
                cell = {"f": f, "cam": place_x is None or place_y is None, "ov": []}
                if not cell["cam"]:
                    for other in others:
                        seen = box_at(other, f)
                        if seen is None:
                            continue
                        seen = _scaled(seen, scale)
                        same_kind, overlap, share = other.kind == tx.kind, iou(seen, place_x), share_inside(place_x, seen)
                        if (same_kind and overlap >= con.SAME_PLACE_IOU) or share >= con.COVERED:
                            cell["ov"].append([other.id, same_kind, round(overlap, 3), round(share, 3)])
                sampled.append((cell, hx, hy, place_x, place_y))
            out["samples"] = [s[0] for s in sampled]
            work.append((row, p, [end.f, start.f, box_x, box_y, sampled]))
    # pictures: original frames only where some place method kept the box
    wanted = sorted({f for _, _, (fe, fs, _, _, sampled) in work for f in [fe, fs] + [s[0]["f"] for s in sampled]})
    originals = source.originals(wanted) if isinstance(source, Clip) else video_originals(source, wanted)
    references: dict = {}
    for row, p, (fe, fs, box_x, box_y, sampled) in work:
        out = row["P"][p]
        ox, oy = _scaled(box_x, 1 / scale), _scaled(box_y, 1 / scale)
        key = tuple(row["tracks"])
        if key not in references:
            references[key] = {"C0": (reg.patch(images[fe], box_x), reg.patch(images[fs], box_y)),
                               "C1": (reg.patch(originals[fe], ox), reg.patch(originals[fs], oy)),
                               "C4": (c4_reference(originals[fe], ox), c4_reference(originals[fs], oy))}
            peaks = [second_peak(originals[fe], ox), second_peak(originals[fs], oy)]
            row["g2"] = None if None in peaks else round(max(peaks), 3)
            row["c4_points"] = [None if r is None or r[1] is None else len(r[0]) for r in references[key]["C4"]]
        refs = references[key]
        out["ref_edge"] = {c: None in refs[c] for c in ("C0", "C1")}
        for cell, hx, hy, place_x, place_y in sampled:
            if cell["cam"]:
                continue
            f = cell["f"]
            px, py = _scaled(place_x, 1 / scale), _scaled(place_y, 1 / scale)
            cell["C0"] = [None if refs["C0"][0] is None else reg.likeness(images[f], place_x, refs["C0"][0]),
                          None if refs["C0"][1] is None else reg.likeness(images[f], place_y, refs["C0"][1])]
            cell["C1"] = [None if refs["C1"][0] is None else reg.likeness(originals[f], px, refs["C1"][0]),
                          None if refs["C1"][1] is None else reg.likeness(originals[f], py, refs["C1"][1])]
            ax, ay = aligned(originals[fe], _to_original(hx, scale), originals[f], px), aligned(originals[fs], _to_original(hy, scale), originals[f], py)
            cell["C2"] = [None if ax is None else ax[0], None if ay is None else ay[0]]
            cell["C3"] = [None if ax is None else ax[1], None if ay is None else ay[1]]
            cell["C4"] = [c4_score(refs["C4"][0], originals[f], px), c4_score(refs["C4"][1], originals[f], py)]
            for c in ("C0", "C1", "C2", "C3"):
                cell[c] = [None if v is None else round(v, 4) for v in cell[c]]
    originals.clear()
    return {"rows": rows, "seconds": round(time.perf_counter() - started, 1), "places": places,
            "members": [[list(f), list(b)] for f, b in members]}


def run_measure(groups: list[str], only: list[str] | None, lightglue: bool) -> None:
    cv2.setNumThreads(1)
    import text_components

    pairs_by = {"P2": text_components._sift_pairs}
    if lightglue:
        pairs_by["P3"] = text_components._lightglue_pairs("aliked")
    RECORDS.mkdir(parents=True, exist_ok=True)
    for group in groups:
        for name in NAMES[group]:
            if only and name not in only:
                continue
            source, role, static = load(group, name)
            result = measure(source, static, pairs_by)
            result.update({"group": group, "name": name, "role": role, "scale": source.scale,
                           "peak_rss_gb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e9, 2)})
            (RECORDS / f"{group}-{name}.json").write_text(json.dumps(result, ensure_ascii=False) + "\n")
            rows = result["rows"]
            print(group, name, role, "handovers", len(rows), "measured", sum(1 for r in rows if "P0" in r["P"] and "samples" in r["P"]["P0"]),
                  f"{result['seconds']}s", flush=True)


# ---------- select ----------


def judge(row: dict, place: str, picture: str, exclude: frozenset[str] = frozenset()) -> tuple[str, float | None]:
    """What the combination says about one handover: ("ok", least picture score) or why not."""
    if row["status"] == "short":
        return "unverifiable:short", None
    out = row["P"].get(place)
    if out is None:
        return "moved", None  # P2/P3 not measured: neither P0 nor P1 put the box near (PREFILTER)
    if out["status"] != "ok":
        return out["status"], None
    if out["place_iou"] < con.SAME_PLACE_IOU:
        return "moved", None
    if "samples" not in out:
        return "moved", None
    if picture in ("C0", "C1") and out.get("ref_edge", {}).get(picture):
        return "unverifiable:edge", None
    least = math.inf
    for cell in out["samples"]:
        if cell["cam"]:
            return "unverifiable:camera", None
        for track, same_kind, overlap, share in cell["ov"]:
            if track in exclude:
                continue
            if same_kind and overlap >= con.SAME_PLACE_IOU:
                return "taken", None
            if share >= con.COVERED:
                return "unverifiable:covered", None
        values = cell.get(picture)
        if values is None or None in values:
            return "unverifiable:edge", None
        if picture == "C4" and -1 in values:
            return "not applicable", None
        least = min(least, min(values))
    return ("ok", least) if least < math.inf else ("unverifiable:edge", None)


def load_records() -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(RECORDS.glob("*.json"))]


def threshold_of(records: list[dict], place: str, picture: str) -> tuple[float, list[dict], int]:
    """Largest picture score of a negative that reaches the picture test (and is not already held apart), and the
    negatives that reach it, highest first."""
    reached = []
    for record in records:
        if record["role"] != "threshold":
            continue
        for row in record["rows"]:
            if row["truth"] != "different" or row["different"]:
                continue
            result, value = judge(row, place, picture)
            if result == "ok":
                reached.append({"source": record["name"], "tracks": row["tracks"], "ids": row["ids"], "gap_s": row["gap_s"],
                                "speed": row["P"][place].get("speed"), "place_iou": row["P"][place]["place_iou"], "value": value})
    reached.sort(key=lambda r: -r["value"])
    return (reached[0]["value"] if reached else -math.inf), reached, len(reached)


_R02: list = []


def _r02():
    """R02 with the poster labels (face similarities recomputed in memory, never written)."""
    if not _R02:
        _R02.append(load("R02", "R02")[0])
    return _R02[0]


def r02_groups(record: dict, place: str, picture: str, threshold: float, complete: bool) -> dict:
    """R02's groups after the combination's links (consolidate's §4.3/§4.4 rules, plus G3 when `complete`)."""
    source = _r02()
    by_id = {t.id: t for t in source.tracks}
    members = source.members
    rows = {(r["a"], r["b"]): r for r in record["rows"]}
    links = []
    for row in record["rows"]:
        result, value = judge(row, place, picture)
        ok = result == "ok" and value > threshold
        links.append(con.Link(row["a"], row["b"], row["kind"], tuple(row["tracks"]), row["gap_s"], "linked" if ok else result))
    for link in links:
        if link.result == "linked":
            why = con.different(members[link.a], members[link.b], by_id, source.apart, source.similarity)
            if why:
                link.result = f"blocked:{why}"
    live = [link for link in links if link.result == "linked"]
    parent = list(range(len(members)))

    def root(i: int) -> int:
        while parent[i] != i:
            i = parent[i]
        return i

    joined = {i: (list(members[i][0]), list(members[i][1])) for i in range(len(members))}
    blocked = []
    for link in sorted(live, key=lambda x: (x.gap_s, min(x.a, x.b), max(x.a, x.b))):
        ra, rb = root(link.a), root(link.b)
        if ra == rb:
            continue
        if con.different(joined[ra], joined[rb], by_id, source.apart, source.similarity):
            blocked.append([link.tracks, "different"])
            continue
        if complete:
            side_a = [i for i in range(len(members)) if root(i) == ra]
            side_b = [i for i in range(len(members)) if root(i) == rb]
            union = frozenset(joined[ra][0] + joined[ra][1] + joined[rb][0] + joined[rb][1])
            broken = None
            for i in side_a:
                for j in side_b:
                    for key in ((i, j), (j, i)):
                        if key not in rows:
                            continue
                        result, value = judge(rows[key], place, picture, union)
                        if result in ("moved", "taken") or (result == "ok" and value <= threshold):
                            broken = [rows[key]["tracks"], result if result != "ok" else f"below {value}"]
            if broken:
                blocked.append([link.tracks, f"G3 {broken}"])
                continue
        keep, gone = min(ra, rb), max(ra, rb)
        parent[gone] = keep
        joined[keep] = (joined[keep][0] + joined[gone][0], joined[keep][1] + joined[gone][1])
    groups = [joined[r][0] + joined[r][1] for r in sorted({root(i) for i in range(len(members))})]
    label = {t: source.truth.get(t) for g in groups for t in g}
    x2 = [g for g in groups if any(label[t] == "X2" for t in g)]
    return {"groups": len(groups), "x2_groups": len(x2), "x1_x2_mixed": any(any(label[t] == "X1" for t in g) for g in x2), "blocked": blocked}


def run_select() -> None:
    records = load_records()
    by_name = {r["name"]: r for r in records}
    r02 = by_name.get("R02")
    available = [p for p in PLACES if any(p in row["P"] for rec in records for row in rec["rows"])]
    combos = []
    for place in available:
        for picture in PICTURES:
            threshold, top, reaching = threshold_of(records, place, picture)
            positives, failures, values = [], Counter(), []
            for record in records:
                if record["role"] != "threshold":
                    continue
                for row in record["rows"]:
                    if not row["static"]:
                        continue
                    result, value = judge(row, place, picture)
                    passed = result == "ok" and value > threshold
                    label = "below threshold" if result == "ok" and not passed else result
                    if result == "ok":
                        values.append(value)
                    adjacent = record["name"] == "R02" and tuple(row["tracks"]) in X2_ADJACENT
                    positives.append({"source": record["name"], "tracks": row["tracks"], "id": row["ids"][0], "adjacent": adjacent,
                                      "result": "pass" if passed else label, "value": value,
                                      "speed": (row["P"].get(place) or {}).get("speed"), "place_iou": (row["P"].get(place) or {}).get("place_iou")})
                    if not passed:
                        failures[label] += 1
            adjacent_pass = sum(1 for p in positives if p["adjacent"] and p["result"] == "pass")
            # reference only (design §3: speed is recorded, not a stage-0 condition): the same rule with ②'s at-rest
            # limit kept, so the effect of dropping it shows
            resting = lambda r: r.get("speed") is not None and r["speed"] <= con.AT_REST  # noqa: E731
            rest_negatives = [r["value"] for r in top if resting(r)]
            rest_threshold = max(rest_negatives, default=-math.inf)
            at_rest = {"threshold": None if rest_threshold == -math.inf else round(rest_threshold, 4),
                       "positives_passed": sum(1 for p in positives if p["value"] is not None and p["result"] in ("pass", "below threshold")
                                               and resting(p) and p["value"] > rest_threshold),
                       "x2_adjacent_passed": sum(1 for p in positives if p["adjacent"] and p["value"] is not None
                                                 and p["result"] in ("pass", "below threshold") and resting(p) and p["value"] > rest_threshold)}
            measured = [v for v in values]
            negatives_all = [judge(row, place, picture)[1] for rec in records if rec["role"] == "threshold" for row in rec["rows"]
                             if row["truth"] == "different" and not row["different"] and judge(row, place, picture)[0] == "ok"]
            span = (max(measured + negatives_all) - min(measured + negatives_all)) if measured + negatives_all else None
            low_pos = min((p["value"] for p in positives if p["result"] in ("pass", "below threshold")), default=None)
            margin = None if low_pos is None or threshold == -math.inf else round(low_pos - threshold, 4)
            diagnosis = {}
            for record in records:
                if record["role"] != "diagnosis":
                    continue
                verdicts = Counter()
                for row in record["rows"]:
                    if row["different"]:
                        continue
                    result, value = judge(row, place, picture)
                    if result == "ok" and value > threshold:
                        verdicts[{"same": "right", "different": "wrong", None: "unknown"}[row["truth"]]] += 1
                        if row["static"]:
                            verdicts["static_right"] += 1
                diagnosis[record["name"]] = dict(verdicts)
            static_diag = {rec["name"]: sum(1 for row in rec["rows"] if row["static"]) for rec in records if rec["role"] == "diagnosis"}
            unmeasured = [rec["name"] for rec in records if rec["role"] == "threshold" and place not in rec.get("places", PLACES)]
            combo = {"place": place, "picture": picture, "threshold": None if threshold == -math.inf else round(threshold, 4),
                     "threshold_set_by": top[0] if top else None, "negatives_top": top[:8], "negatives_reaching_picture": reaching,
                     # sources whose negatives this place was not measured on: the threshold is then a lower bound and
                     # the positives passed an upper bound (only ever in favour of the combination)
                     "unmeasured_sources": unmeasured,
                     "positives": len(positives), "positives_passed": sum(1 for p in positives if p["result"] == "pass"),
                     "x2_adjacent_passed": adjacent_pass, "failures": dict(failures), "at_rest_reference": at_rest,
                     "margin": margin, "margin_share": None if margin is None or not span else round(margin / span, 3),
                     "detail": positives, "diagnosis": diagnosis, "static_in_diagnosis": static_diag}
            if r02 is not None:
                combo["r02"] = {"pairwise": r02_groups(r02, place, picture, threshold, complete=False),
                                "complete": r02_groups(r02, place, picture, threshold, complete=True)}
            combos.append(combo)
            print(place, picture, "thr", combo["threshold"], "reach", reaching, "pos", combo["positives_passed"], "/", len(positives),
                  "X2adj", adjacent_pass, "/4", dict(failures), combo.get("r02", {}).get("complete", {}).get("x2_groups"), flush=True)
    order = {p: i for i, p in enumerate(PLACES)} | {c: i for i, c in enumerate(PICTURES)}
    promising = sorted((c for c in combos if c["x2_adjacent_passed"] == 4),
                       key=lambda c: (-c["positives_passed"], order[c["place"]], order[c["picture"]]))[:3]
    # what each place method does on its own (no picture threshold): place IoU and speed of the positives, and how many
    # negatives each lets through to the picture test
    places = {}
    for place in available:
        rows = [(rec["name"], row) for rec in records for row in rec["rows"] if rec["role"] == "threshold"]
        ok = lambda row: row["status"] == "open" and (row["P"].get(place) or {}).get("status") == "ok" and row["P"][place]["place_iou"] >= con.SAME_PLACE_IOU  # noqa: E731
        places[place] = {
            "x2": {"-".join(row["tracks"]): {k: (row["P"].get(place) or {}).get(k) for k in ("place_iou", "speed", "loop")}
                   for name, row in rows if name == "R02" and row["static"]},
            "static_place_pass": sum(1 for _, row in rows if row["static"] and ok(row)),
            "negatives_place_pass": sum(1 for _, row in rows if row["truth"] == "different" and not row["different"] and ok(row)),
            "loop_median_negatives": _median([row["P"][place].get("loop") for _, row in rows if row["truth"] == "different" and ok(row)]),
            "loop_median_static": _median([row["P"][place].get("loop") for _, row in rows if row["static"] and ok(row)]),
        }
    g2 = {"static": sorted(row["g2"] for rec in records if rec["role"] == "threshold" for row in rec["rows"] if row["static"] and row.get("g2") is not None),
          "negatives_max": max((row["g2"] for rec in records if rec["role"] == "threshold" for row in rec["rows"]
                                if row["truth"] == "different" and row.get("g2") is not None), default=None)}
    c4_points = {"-".join(row["tracks"]): row.get("c4_points") for rec in records if rec["name"] == "R02" for row in rec["rows"] if row["static"]}
    sources = {rec["name"]: {"group": rec["group"], "role": rec["role"], "handovers": len(rec["rows"]),
                             "different": sum(1 for r in rec["rows"] if r["truth"] == "different"),
                             "static": sum(1 for r in rec["rows"] if r["static"]), "seconds": rec["seconds"]} for rec in records}
    result = {"rule": "design.md §3 v2.2", "sources": sources, "places": places, "g2": g2, "c4_points_r02": c4_points,
              "combos": combos, "promising": [f"{c['place']}+{c['picture']}" for c in promising]}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
    print("promising", result["promising"])


def _median(values):
    values = sorted(v for v in values if v is not None)
    return None if not values else round(values[len(values) // 2], 3)


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = cli.add_subparsers(dest="command", required=True)
    m = sub.add_parser("measure")
    m.add_argument("groups", nargs="+", choices=list(NAMES))
    m.add_argument("--only", nargs="+")
    m.add_argument("--no-lightglue", action="store_true", help="skip P3 (needs kornia)")
    sub.add_parser("select")
    args = cli.parse_args()
    if args.command == "measure":
        run_measure(args.groups, args.only, not args.no_lightglue)
    else:
        run_select()


if __name__ == "__main__":
    main()
