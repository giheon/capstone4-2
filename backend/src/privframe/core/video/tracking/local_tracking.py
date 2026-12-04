"""Scene-local matching of unnumbered YOLO boxes. Every stored positive point is a detector observation."""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass, field

import cv2
import numpy as np
from scipy.optimize import linear_sum_assignment

from privframe.core.contracts import Box, VideoAsset
from privframe.core.video.tracking.common import LOCAL_TRACKER, PART_TRACKER, centre, iou, lerp
from privframe.core.video.tracking.detection import MIN_SCORE, PLATE_MIN_ASPECT, Sample, build_tracks

# One good observation or two independent observations close in time. Confidence floors remain the API floors.
SINGLE = {"face": 0.82, "person": 0.85, "plate": 0.72}
# Maximum displacements along each box axis, in box sizes, at the nominal 12 fps.
REACH = {"face": (1.25, 1.1), "person": (0.68, 0.48), "plate": (1.8, 2.0)}
MAX_GAP_S = 1.0
CONFIRM_S = 0.34


def policy(tracker=LOCAL_TRACKER):
    """Serializable settings of this local algorithm, separate from the detector API's legacy track policy."""
    options = dict(
        revision=2,
        association="motion, clothing and vehicle-relative position, one-to-one",
        min_score=MIN_SCORE,
        solo_score=SINGLE,
        body_confirmation=0.50,
        reach=REACH,
        confirmation_s=CONFIRM_S,
        max_gap_s=MAX_GAP_S,
        plate_min_aspect=PLATE_MIN_ASPECT,
    )
    if tracker == PART_TRACKER:
        from privframe.core.video.tracking.part_context import MIN_SUPPORT, PART_MARGIN

        options.update(revision=3, overlap="recover from co-observed trajectories",
                       part_margin=PART_MARGIN, part_min_support=MIN_SUPPORT)
    return options


def assignments(rewards: np.ndarray):
    """Maximum total affinity. Zero means a forbidden edge; unmatched rows and columns are allowed."""
    if rewards.size:
        rows, cols = linear_sum_assignment(rewards, maximize=True)
        for row, col in zip(rows, cols, strict=True):
            if rewards[row, col] > 0:
                yield int(row), int(col)


def _clothing(image, box):
    """A small torso colour histogram, used only while tracking this shot."""
    if image is None:
        return None
    x, y, w, h = box
    height, width = image.shape[:2]
    roi = image[
        max(0, int(y + h * 0.19)) : min(height, math.ceil(y + h * 0.60)),
        max(0, int(x + w * 0.25)) : min(width, math.ceil(x + w * 0.75)),
    ]
    if min(roi.shape[:2], default=0) < 3:
        return None
    hsv = cv2.cvtColor(cv2.resize(roi, (12, 20), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1, 2], None, [8, 3, 4], [0, 180, 0, 256, 0, 256]).ravel()
    return np.sqrt(hist / hist.sum())


@dataclass
class Chain:
    points: list[Sample] = field(default_factory=list)
    vehicle: Box | None = None
    appearance: np.ndarray | None = None

    def predicted(self, t):
        last = self.points[-1]
        if len(self.points) == 1:
            return last.box
        # Smooth displacement over a few observations; stop extrapolating after a short occlusion.
        earlier = self.points[-min(4, len(self.points))]
        dt = last.t - earlier.t
        if dt <= 0:
            return last.box
        cx, cy = centre(last.box)
        ax, ay = centre(earlier.box)
        ratio = min(t - last.t, 0.35) / dt
        x, y, w, h = last.box
        return x + (cx - ax) * ratio, y + (cy - ay) * ratio, w, h

    def append(self, sample, vehicle, appearance):
        self.points.append(sample)
        self.vehicle = vehicle
        if appearance is not None:
            if self.appearance is None:
                self.appearance = appearance
            else:
                blended = 0.75 * self.appearance + 0.25 * appearance
                self.appearance = blended / np.linalg.norm(blended)


def _vehicle_support(old_box, new_box, old_car, new_car, dt):
    """Compare the plate's relative position on two observed vehicles. Indices never leave their frame."""
    if old_car is None or new_car is None:
        return 0.0
    ax, ay = centre(old_box)
    bx, by = centre(new_box)
    x, y, w, h = old_car
    u, v, nw, nh = new_car
    shift = math.hypot((ax - x) / w - (bx - u) / nw, (ay - y) / h - (by - v) / nh)
    overlap = iou(old_car, new_car)
    size = min(w / nw, nw / w, h / nh, nh / h)
    if shift > 0.24 or overlap < max(0.10, 0.31 - 0.35 * dt) or size < 0.48:
        return 0.0
    return (0.6 + 0.4 * overlap) * (1 - shift / 0.38)


def _affinity(kind, chain, predicted, t, box, vehicle, appearance):
    last = chain.points[-1]
    dt = t - last.t
    px, py = centre(predicted)
    x, y = centre(box)
    w, h = box[2:]
    lw, lh = last.box[2:]
    size = min(lw / w, w / lw, lh / h, h / lh)
    if size < 0.4:
        return 0.0
    # Bounding-box space works across proxy resolutions. A lost track competes at a discount.
    rx, ry = REACH[kind]
    growth = min(1.9, max(0.8, math.sqrt(dt * 12)))
    distance = math.hypot((x - px) / (rx * max(lw, w)), (y - py) / (ry * max(lh, h))) / growth
    overlap = max(iou(predicted, box), 0.75 * iou(last.box, box))
    car = _vehicle_support(last.box, box, chain.vehicle, vehicle, dt) if kind == "plate" else 0.0
    if distance > 1 and car < 0.45:
        return 0.0
    score = 0.55 * max(0.0, 1 - distance) + 0.32 * overlap + 0.13 * size
    if car:
        score = max(score, 0.78 * car + 0.12 * size + 0.10 * overlap)
    if appearance is not None and chain.appearance is not None:
        colour = float(np.dot(appearance, chain.appearance))
        if colour < 0.38 and overlap < 0.65:
            return 0.0
        score = 0.76 * score + 0.24 * colour
    score *= 1 / (1 + 0.8 * dt)
    return score if score >= 0.27 else 0.0


def _duplicate(kind, box, score, other):
    overlap = iou(box, other)
    if overlap >= 0.92:
        return True
    if kind != "person" or score >= 0.55 or overlap < 0.55:
        return False
    # A second low-score box may cover a wider part of the very same torso. Require the head end to agree.
    cx, _ = centre(box)
    ox, _ = centre(other)
    return abs(cx - ox) <= 0.24 * min(box[2], other[2]) and abs(box[1] - other[1]) <= 0.09 * min(
        box[3], other[3]
    )


def _were_distinct(a, b, t):
    """Two direct, separately detected trajectories existed recently, before this overlap."""
    earlier = {}
    for point in reversed(a.points):
        if t - point.t > MAX_GAP_S:
            break
        earlier[point.f] = point.box
    count = 0
    for point in reversed(b.points):
        if t - point.t > MAX_GAP_S:
            break
        if point.f in earlier and iou(point.box, earlier[point.f]) < 0.92:
            count += 1
            if count == 2:
                return True
    return False


class MotionTracker:
    def __init__(self, kind: str, *, preserve_overlap=False):
        self.kind = kind
        self.preserve_overlap = preserve_overlap and kind == "person"
        self.live: list[Chain] = []
        self.finished: list[list[Sample]] = []

    def _keep(self, chain):
        if len(chain.points) == 1:
            return chain.points[0].score >= SINGLE[self.kind]
        return self.kind != "person" or max(p.score for p in chain.points) >= 0.50

    def feed(self, f, t, detections, image=None, vehicles=None):
        visible = []
        for chain in self.live:
            gap = t - chain.points[-1].t
            if gap <= (MAX_GAP_S if len(chain.points) > 1 else CONFIRM_S) + 1e-6:
                visible.append(chain)
            elif self._keep(chain):
                self.finished.append(chain.points)
        self.live = visible
        observations, alternatives = [], []
        for i, (box, score) in sorted(enumerate(detections), key=lambda item: -item[1][1]):
            w, h = box[2:]
            if min(w, h) <= 0 or score < MIN_SCORE[self.kind]:
                continue
            if self.kind == "plate" and w < PLATE_MIN_ASPECT * h:
                continue
            parent = next((j for j, obs in enumerate(observations) if _duplicate(self.kind, box, score, obs[0].box)), None)
            if parent is not None:
                if self.preserve_overlap and box != observations[parent][0].box:
                    alternatives.append((parent, (Sample(f, t, box, score), None, _clothing(image, box))))
                continue
            appearance = _clothing(image, box) if self.kind == "person" else None
            observations.append((Sample(f, t, box, score), vehicles[i] if vehicles else None, appearance))
        rewards = np.zeros((len(visible), len(observations)))
        for i, chain in enumerate(visible):
            predicted = chain.predicted(t)
            for j, (sample, vehicle, appearance) in enumerate(observations):
                affinity = _affinity(self.kind, chain, predicted, t, sample.box, vehicle, appearance)
                rewards[i, j] = (
                    affinity * (0.94 + 0.06 * sample.score) * (1.0 if len(chain.points) > 1 else 0.94)
                )
        matches = dict(assignments(rewards))
        if alternatives:
            self._recover_overlaps(t, observations, alternatives, matches)
        used = set(matches.values())
        for i, j in matches.items():
            visible[i].append(*observations[j])
        for j, observation in enumerate(observations):
            if j not in used:
                new = Chain()
                new.append(*observation)
                self.live.append(new)

    def _recover_overlaps(self, t, observations, alternatives, matches):
        owner = {j: i for i, j in matches.items()}
        unused = [i for i, chain in enumerate(self.live) if i not in matches and len(chain.points) >= 2]
        rewards = np.zeros((len(unused), len(alternatives)))
        for row, i in enumerate(unused):
            chain = self.live[i]
            predicted = chain.predicted(t)
            for j, (primary, (point, _, appearance)) in enumerate(alternatives):
                if primary in owner and _were_distinct(chain, self.live[owner[primary]], t):
                    rewards[row, j] = _affinity("person", chain, predicted, t, point.box, None, appearance)
        for row, j in assignments(rewards):
            matches[unused[row]] = len(observations)
            observations.append(alternatives[j][1])

    def result(self):
        return self.finished + [chain.points for chain in self.live if self._keep(chain)]


def dense_points(samples, frames, times):
    """Interpolate using actual PTS; stop at the two direct endpoints."""
    result = []
    for a, b in zip(samples, samples[1:]):
        result.append(a)
        for f in frames[bisect_right(frames, a.f) : bisect_left(frames, b.f)]:
            ratio = (times[f] - a.t) / (b.t - a.t)
            result.append(Sample(f, times[f], lerp(a.box, b.box, ratio), 0.0))
    result.append(samples[-1])
    return result


def original_samples(samples, asset):
    # to_points uses a single scale; account for ffmpeg's even-pixel rounding on each axis.
    sx = asset.meta.display_width * asset.proxy.scale / asset.proxy.width
    sy = asset.meta.display_height * asset.proxy.scale / asset.proxy.height
    result = []
    for sample in samples:
        x, y, w, h = sample.box
        result.append(sample._replace(box=(x * sx, y * sy, w * sx, h * sy)))
    return result


def finish(trackers, sampled, times, asset: VideoAsset, *, part_context=False):
    from privframe.core.video.tracking.part_context import shot_cuts

    found, limits = [], []
    shots = defaultdict(dict)
    for (segment, kind), tracker in trackers.items():
        shots[segment][kind] = tracker.result()
    for segment, chains in shots.items():
        indices = range(sampled[segment][0], sampled[segment][-1] + 1) if asset.meta.vfr else sampled[segment]
        cuts = shot_cuts(chains.get("face", []), chains.get("person", [])) if part_context else {}
        for kind, runs in chains.items():
            for n, samples in enumerate(runs):
                divisions = cuts.get((kind, n), [])
                starts = [0, *divisions]
                ends = [*divisions, len(samples)]
                for start, end in zip(starts, ends, strict=True):
                    chunk = samples[start:end]
                    dense = dense_points(chunk, indices, times)
                    found.append((segment, kind, original_samples(dense, asset)))
                    # Keep the renderer's hold/bridge rules on the supported side of an identity break.
                    limits.append((chunk[0].f if start else 0, chunk[-1].f if end < len(samples) else len(times) - 1)
                                  if divisions else None)
    return build_tracks(found, asset, frame_limits=limits)


def plate_vehicles(row):
    """Validated vehicle boxes aligned with detections. Missing optional context falls back to plate motion."""
    cars = row.get("vehicles")
    if not isinstance(cars, list):
        cars = []
    result = []
    for det in row["detections"]:
        idx = det.get("vehicle_index")
        car = cars[idx] if type(idx) is int and 0 <= idx < len(cars) else None
        box = car.get("box") if isinstance(car, dict) else None
        if (
            isinstance(box, list)
            and len(box) == 4
            and all(type(n) in (float, int) and math.isfinite(n) for n in box)
            and 0 <= box[0] < row["width"]
            and 0 <= box[1] < row["height"]
            and 0 < box[2] <= row["width"] - box[0] + 0.011
            and 0 < box[3] <= row["height"] - box[1] + 0.011
        ):
            result.append(tuple(box))
        else:
            result.append(None)
    return result
