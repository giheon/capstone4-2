"""Where a box of one frame lies in another frame of the same shot, and whether it still shows the same thing.

Used to tell an object that stayed in place while the detector missed it from one that left (grouping, plan
docs: experiments/grouping/plan.md §8). Images are grey frames of the analysis proxy; boxes are `(x, y, w, h)` in
the pixels of those images.

- `register(a, b)`: the camera's movement from frame a to frame b as a similarity (shift, rotation, one scale),
  found from SIFT points of the background. Points inside `masks` (boxes of tracked, possibly moving things) are not
  used. When too few points agree, the answer is "unverifiable", never a guess.
- `likeness(image, box, reference)`: how much the place `box` of `image` looks like `reference` (normalised cross
  correlation, best position within a quarter of the box around it).
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from privframe.core.contracts import Box

RATIO = 0.75  # nearest / second-nearest descriptor distance (Lowe's test)
REPROJECTION_PX = 3.0
MIN_INLIERS = 12
MIN_INLIER_SHARE = 0.30  # of the matches that passed the ratio test
PATCH_SIDE = 64  # long side of the patches compared by `likeness`
SEARCH = 0.25  # `likeness` looks this far (share of the box) around the expected place


@dataclass(frozen=True)
class Registration:
    """`matrix` (2 x 3) maps points of the first frame to the second; None when it could not be verified."""

    matrix: np.ndarray | None
    matches: int
    inliers: int
    reason: str = ""

    @property
    def valid(self) -> bool:
        return self.matrix is not None


IDENTITY = np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])


Features = tuple[list, np.ndarray | None]


def features(image: np.ndarray, masks: list[Box] = ()) -> Features:
    """SIFT points of a grey frame, leaving out the boxes in `masks`. Kept by callers that register a frame often."""
    keep = np.full(image.shape[:2], 255, np.uint8)
    for x, y, w, h in masks:
        keep[max(0, int(y)) : max(0, int(y + h + 1)), max(0, int(x)) : max(0, int(x + w + 1))] = 0
    return cv2.SIFT_create().detectAndCompute(image, keep)


def register(a: np.ndarray, b: np.ndarray, masks_a: list[Box] = (), masks_b: list[Box] = ()) -> Registration:
    """The similarity that maps frame `a` onto frame `b` (both grey, same size)."""
    return match(features(a, list(masks_a)), features(b, list(masks_b)))


def match(first: Features, second: Features) -> Registration:
    """`register` from features already found."""
    (points_a, described_a), (points_b, described_b) = first, second
    if described_a is None or described_b is None or len(points_a) < 2 or len(points_b) < 2:
        return Registration(None, 0, 0, "few points")
    pairs = cv2.BFMatcher(cv2.NORM_L2).knnMatch(described_a, described_b, k=2)
    good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < RATIO * p[1].distance]
    if len(good) < MIN_INLIERS:
        return Registration(None, len(good), 0, "few matches")
    source = np.float32([points_a[m.queryIdx].pt for m in good])
    target = np.float32([points_b[m.trainIdx].pt for m in good])
    matrix, inliers = cv2.estimateAffinePartial2D(source, target, method=cv2.RANSAC, ransacReprojThreshold=REPROJECTION_PX)
    count = int(inliers.sum()) if inliers is not None else 0
    if matrix is None or count < MIN_INLIERS or count < MIN_INLIER_SHARE * len(good):
        return Registration(None, len(good), count, "few agreeing matches")
    return Registration(matrix, len(good), count)


def compose(first: np.ndarray, then: np.ndarray) -> np.ndarray:
    """The 2 x 3 map of applying `first`, then `then`."""
    return (np.vstack([then, [0, 0, 1]]) @ np.vstack([first, [0, 0, 1]]))[:2]


def move_box(matrix: np.ndarray, box: Box) -> Box:
    """The box after the camera move: its centre is mapped, its sides scaled (the rotation is not drawn into the
    box; at the small rotations of hand-held video it changes the overlap by little)."""
    x, y, w, h = box
    cx, cy = matrix @ np.array([x + w / 2, y + h / 2, 1.0])
    scale = float(np.sqrt(abs(np.linalg.det(matrix[:, :2]))))
    return (float(cx - w * scale / 2), float(cy - h * scale / 2), float(w * scale), float(h * scale))


def inside(image: np.ndarray, box: Box) -> bool:
    x, y, w, h = box
    return x >= 0 and y >= 0 and x + w <= image.shape[1] and y + h <= image.shape[0]


def patch(image: np.ndarray, box: Box) -> tuple[np.ndarray, float] | None:
    """The place `box` of `image`, scaled so its long side is PATCH_SIDE, and the scale used."""
    x, y, w, h = (int(round(v)) for v in box)
    if w < 2 or h < 2 or not inside(image, (x, y, w, h)):
        return None
    scale = PATCH_SIDE / max(w, h)
    piece = cv2.resize(image[y : y + h, x : x + w], (max(2, round(w * scale)), max(2, round(h * scale))), interpolation=cv2.INTER_AREA)
    return piece.astype(np.float32), scale


def likeness(image: np.ndarray, box: Box, reference: tuple[np.ndarray, float]) -> float | None:
    """Best normalised cross correlation of `reference` (a `patch`) within SEARCH of `box` in `image`.
    None when the searched area leaves the image."""
    template, scale = reference
    x, y, w, h = box
    area = (x - SEARCH * w, y - SEARCH * h, w * (1 + 2 * SEARCH), h * (1 + 2 * SEARCH))
    if not inside(image, area):
        return None
    ax, ay, aw, ah = (int(round(v)) for v in area)
    region = cv2.resize(image[ay : ay + ah, ax : ax + aw], (max(2, round(aw * scale)), max(2, round(ah * scale))), interpolation=cv2.INTER_AREA).astype(np.float32)
    if region.shape[0] < template.shape[0] or region.shape[1] < template.shape[1]:
        return None
    if float(template.std()) < 1e-3:
        return None  # a flat patch matches anything
    return float(cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED).max())


# ---------- the camera over a shot ----------


STEP_S = 0.5  # the camera chain (and gap samples) every this long


def grid_frames(times: list[float], shots: list[tuple[int, int]]) -> list[list[int]]:
    """Per shot (first frame, last frame), frames about STEP_S apart: the camera chain. The grid is fixed by the
    video, not by what is looked at, so the same frames are registered whichever pair is asked about."""
    from privframe.core.video.io import sample_indices

    return [sample_indices(times, 1.0 / STEP_S, first, last) for first, last in shots]


def gap_samples(after: int, before: int, grid: list[int]) -> list[int]:
    """Frames strictly between two ends: the chain frames there, the two frames next to the ends, and at least three
    when the gap has them."""
    inside = list(range(after + 1, before))
    chosen = {f for f in grid if after < f < before} | ({inside[0], inside[-1]} if inside else set())
    if len(chosen) < 3 and len(inside) > len(chosen):
        chosen |= {inside[round(i * (len(inside) - 1) / 2)] for i in range(3)}
    return sorted(chosen)


class Camera:
    """Camera movement between any two frames of one shot, chained over frames STEP_S apart."""

    def __init__(self, images: dict[int, np.ndarray], masks: dict[int, list[Box]], grid: list[list[int]]) -> None:
        self._images, self._masks = images, masks
        self._features: dict[int, Features] = {}
        self._to_start: dict[int, tuple[int, np.ndarray]] = {}  # frame -> (chain id, map to the chain's first frame)
        chain = 0
        for frames in grid:
            previous = None
            for f in frames:
                if previous is None:
                    chain += 1
                    self._to_start[f] = (chain, IDENTITY.copy())
                else:
                    step = self._register(f, previous)
                    if step is None:
                        chain += 1
                        self._to_start[f] = (chain, IDENTITY.copy())
                    else:
                        self._to_start[f] = (chain, compose(step, self._to_start[previous][1]))
                previous = f
        self.grid = sorted(self._to_start)

    def _points(self, f: int) -> Features:
        if f not in self._features:
            self._features[f] = features(self._images[f], self._masks.get(f, []))
        return self._features[f]

    def _register(self, f: int, g: int) -> np.ndarray | None:
        found = match(self._points(f), self._points(g))
        return found.matrix if found.valid else None

    def _start_map(self, f: int) -> tuple[int, np.ndarray] | None:
        if f in self._to_start:
            return self._to_start[f]
        nearest = sorted(self.grid, key=lambda g: (abs(g - f), g))[:2]
        for g in nearest:
            step = self._register(f, g)
            if step is not None:
                chain, to_start = self._to_start[g]
                self._to_start[f] = (chain, compose(step, to_start))
                return self._to_start[f]
        return None

    def between(self, f: int, g: int) -> np.ndarray | None:
        """Map from frame `f` to frame `g`, or None when they are not on one registered chain."""
        a, b = self._start_map(f), self._start_map(g)
        if a is None or b is None or a[0] != b[0]:
            return None
        return compose(a[1], cv2.invertAffineTransform(b[1]))
