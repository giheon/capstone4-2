"""Read on-screen text at the selected interval, track each line, and attach text worn by a person."""
from __future__ import annotations

import math
import unicodedata
from bisect import bisect_right
from difflib import SequenceMatcher
from typing import NamedTuple

import cv2
import numpy as np

from privframe.core.contracts import Box, PersonGroup, SegmentInfo, TextItem, TextValue, Track, VideoAsset
from privframe.core.infra.pipeline import ResolvedProfile
from privframe.core.video import io as video
from privframe.core.video.tracking.common import (
    Progress,
    area,
    box_at,
    centre,
    contains,
    iou,
    share_inside,
    tell,
)
from privframe.core.video.models import Reading, text_reader
from privframe.core.video.tracking.local_tracking import assignments, dense_points, original_samples
from privframe.core.video.tracking.detection import Sample, fill_gaps, to_points

OCR_INTERVAL_S = 1.0  # design §7.4: OCR on about 1 fps keyframes
MIN_TEXT_SCORE = 0.5  # RapidOCR's own default acceptance score
SOLO_TEXT_SCORE = 0.8  # a text read in a single sample is kept only when the recognizer was this sure
MAX_MISSED = 2  # readings a text may be missed in and still continue its track
NEAR_SIMILARITY = 0.5  # same place: the reading may differ this much (OCR noise on small text)
MOVED_SIMILARITY = 0.8  # different place: only an almost identical reading continues the track
MOVED_DISTANCE = 0.35  # … and only within this share of the frame diagonal per reading interval
INSIDE_SHARE = 0.6  # share of a text box that must lie on a person to count as "on" that person
BODY_MARGIN = 0.2  # … where the person is their body box widened by this share of its width on each side: detector
# boxes are often tighter than the body (the sample clip's name tag is 56% outside the box of the person wearing it)
MAX_DRIFT = 0.25  # text on a person keeps its place within the body box; more drift than this is a sign behind them


class TextSample(NamedTuple):
    f: int
    t: float
    box: Box  # proxy pixels
    text: str
    score: float


def normalize(text: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKC", text).casefold() if ch.isalnum())


def similarity(a: str, b: str) -> float:
    a, b = normalize(a), normalize(b)
    return SequenceMatcher(None, a, b).ratio() if a and b else 0.0


def _match(chain: list[TextSample], box: Box, text: str, reach: float) -> float:
    """How well a new reading continues a chain (0 = it does not). `reach` is how far a text may have moved."""
    last = chain[-1]
    alike = max(similarity(s.text, text) for s in chain[-3:])
    (ax, ay), (bx, by) = centre(last.box), centre(box)
    distance = math.hypot(ax - bx, ay - by)
    if alike >= NEAR_SIMILARITY and (iou(last.box, box) >= 0.3 or distance <= 0.6 * max(last.box[3], box[3])):
        return 1.0 + alike
    if alike >= MOVED_SIMILARITY and distance <= reach:
        return alike
    return 0.0


def link_text(samples: list[tuple[int, float, list[Reading]]], frame_size: tuple[float, float]) -> list[list[TextSample]]:
    """Chains of the same text over the OCR readings of one segment (`samples` in time order).

    A chain gets a sample at every reading where its text is found, so its first and last samples are the
    first and last readings that show it. A reading continues a chain when it is in about the same place and
    reads similarly, or reads almost identically somewhere within reach (moving camera or moving person).
    """
    diagonal = math.hypot(*frame_size)
    chains: list[list[TextSample]] = []
    last_step: list[int] = []
    for step, (f, t, readings) in enumerate(samples):
        open_chains = [n for n, seen in enumerate(last_step) if step - seen <= MAX_MISSED + 1]
        pairs = sorted(
            (
                (_match(chains[n], box, text, MOVED_DISTANCE * diagonal * (step - last_step[n])), n, i)
                for n in open_chains
                for i, (box, text, _) in enumerate(readings)
            ),
            key=lambda p: (-p[0], p[1], p[2]),
        )
        used_chains: set[int] = set()
        used: set[int] = set()
        for score, n, i in pairs:
            if score <= 0:
                break
            if n in used_chains or i in used:
                continue
            used_chains.add(n)
            used.add(i)
            chains[n].append(TextSample(f, t, *readings[i]))
            last_step[n] = step
        for i, reading in enumerate(readings):
            if i not in used:
                chains.append([TextSample(f, t, *reading)])
                last_step.append(step)
    return chains


def best_reading(chain: list[TextSample]) -> tuple[str, float]:
    """The reading with the most support (count × confidence) and its mean confidence."""
    votes: dict[str, list[TextSample]] = {}
    for sample in chain:
        votes.setdefault(normalize(sample.text), []).append(sample)
    winner = max(votes, key=lambda key: (sum(s.score for s in votes[key]), key))
    support = votes[winner]
    return max(support, key=lambda s: (s.score, s.text)).text, sum(s.score for s in support) / len(support)


def _spatial_match(chain, box, text, t, diagonal):
    last = chain[-1]
    dt = t - last.t
    w, h = box[2:]
    lw, lh = last.box[2:]
    if min(w, h, lw, lh) <= 0 or min(w / lw, lw / w, h / lh, lh / h) < 0.42:
        return 0.0
    cx, cy = centre(last.box)
    bx, by = centre(box)
    px, py = cx, cy
    if len(chain) >= 2:
        previous = chain[-2]
        tx, ty = centre(previous.box)
        ratio = min(dt, 0.65) / max(last.t - previous.t, 0.001)
        px, py = cx + (cx - tx) * ratio, cy + (cy - ty) * ratio
    distance = min(math.hypot(px - bx, py - by), math.hypot(cx - bx, cy - by))
    # Separate duplicated signs and adjacent lines even when the recognizer returns identical words.
    row_distance = min(abs(py - by), abs(cy - by)) / max(h, lh)
    reach = max(2.5 * max(h, lh), min(0.18 * diagonal * dt, max(w, lw) * 1.7))
    overlap = iou(last.box, box)
    alike = max(similarity(s.text, text) for s in chain[-3:])
    if alike < 0.48 or (alike < 0.78 and (overlap < 0.27 or row_distance > 0.8)):
        return 0.0
    if distance > reach or (dt > 1.6 and (overlap < 0.55 or alike < 0.8)):
        return 0.0
    return (0.4 * alike + 0.32 * overlap + 0.28 * (1 - distance / reach)) / (1 + 0.18 * dt)


def link_spatial(samples, frame_size):
    """One-to-one global assignment of nearby line readings using text, location and recent motion."""
    diagonal = math.hypot(*frame_size)
    chains: list[list[TextSample]] = []
    live: list[list[TextSample]] = []
    for f, t, readings in samples:
        live = [chain for chain in live if t - chain[-1].t <= 3.0 + 1e-6]
        rewards = np.zeros((len(live), len(readings)))
        for i, chain in enumerate(live):
            for j, (box, text, _) in enumerate(readings):
                rewards[i, j] = _spatial_match(chain, box, text, t, diagonal)
        used = set()
        for i, j in assignments(rewards):
            live[i].append(TextSample(f, t, *readings[j]))
            used.add(j)
        for j, reading in enumerate(readings):
            if j not in used:
                new = [TextSample(f, t, *reading)]
                live.append(new)
                chains.append(new)
    return chains


def ocr_frames(times: list[float], sampled: list[int], *, interval: float = OCR_INTERVAL_S) -> list[int]:
    """Which of a segment's analysis samples to read: the first, then one per OCR interval, and the last, so
    that a text which stays until the cut has a reading there."""
    out: list[int] = []
    for f in sampled:
        if not out or times[f] + 1e-9 >= times[out[-1]] + interval:
            out.append(f)
    if out and times[sampled[-1]] - times[out[-1]] > interval / 4:
        out.append(sampled[-1])
    return out


def _ocr_plan(times, sampled, interval, max_interval):
    normal = ocr_frames(times, sampled, interval=interval)
    if max_interval is None:
        return normal, set(normal)
    anchors = ocr_frames(times, sampled, interval=max_interval)
    optional = []
    for a, b in zip(anchors, anchors[1:]):
        middle = (times[a] + times[b]) / 2
        candidates = normal[bisect_right(normal, a):bisect_right(normal, b - 1)]
        if candidates:
            f = min(candidates, key=lambda i: abs(times[i] - middle))
            if min(times[f] - times[a], times[b] - times[f]) >= interval / 2:
                optional.append(f)
    return sorted(anchors + optional), set(anchors)


def _edge_map(image):
    h, w = image.shape[:2]
    scale = min(1.0, 384 / max(h, w))
    small = cv2.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA)
    return cv2.Canny(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), 45, 100)


def _local_change(before, after):
    # A sign can occupy a tiny part of the picture. Count displaced edges in a local window and
    # tolerate one pixel of jitter. A global mean would mostly measure the background.
    new = cv2.bitwise_and(after, cv2.bitwise_not(cv2.dilate(before, None)))
    lost = cv2.bitwise_and(before, cv2.bitwise_not(cv2.dilate(after, None)))
    change = cv2.boxFilter(new | lost, cv2.CV_32F, (16, 16))
    return float(change.max()) >= 0.08 * 255


def values(chain: list[TextSample]) -> list[TextValue]:
    """The values a chain read, in time order: readings in a row that read the same (normalised) are one value.
    Similar readings are not put together, so a misreading stays as it was read."""
    runs: list[list[TextSample]] = []
    for sample in sorted(chain, key=lambda s: s.t):
        if runs and normalize(runs[-1][-1].text) == normalize(sample.text):
            runs[-1].append(sample)
        else:
            runs.append([sample])
    return [
        TextValue(text=max(run, key=lambda s: (s.score, s.text)).text, start=round(run[0].t, 3), end=round(run[-1].t, 3), count=len(run),
                  confidence=round(sum(s.score for s in run) / len(run), 3))
        for run in runs
    ]


def recognize_text(
    asset: VideoAsset, times: list[float], segments: list[SegmentInfo], profile: ResolvedProfile, *, progress: Progress | None = None
) -> tuple[list[Track], list[TextItem]]:
    """Text tracks (ids TX1..) and one TextItem per track (text-1..). See `read_text`."""
    tracks, items, _ = read_text(asset, times, segments, profile, progress=progress)
    return tracks, items


def read_text(
    asset: VideoAsset, times: list[float], segments: list[SegmentInfo], profile: ResolvedProfile, *, progress: Progress | None = None
) -> tuple[list[Track], list[TextItem], dict[str, list[dict]]]:
    """Text tracks (ids TX1..), one TextItem per track (text-1..), and every reading of each track as read.

    A track has a point with the reading's score at every OCR reading that shows the text, and interpolated
    points (score 0) at the analysis samples in between, so it is as dense as a face track. With the OCR option
    `readings`, a TextItem whose readings showed more than one value lists them (`TextItem.readings`); the readings
    themselves (frame, time, box in original pixels, text, score) come back by track id either way.
    """
    reader = text_reader(profile)
    options = profile.part("perception.ocr").candidate.options
    spatial = options.get("tracking") == "spatial-v2"
    interval = float(options.get("interval_s", OCR_INTERVAL_S))
    adaptive = options.get("sampling") == "local-edges-v1"
    max_interval = float(options["max_interval_s"]) if adaptive else None
    fps = float(profile.params["perception.analysis_fps"])
    sampled = {s.id: video.sample_indices(times, fps, s.start_frame, s.end_frame) for s in segments}
    plan, mandatory = {}, set()
    for segment in segments:
        frames, anchors = _ocr_plan(times, sampled[segment.id], interval, max_interval)
        plan[segment.id] = frames
        mandatory.update(anchors)
    order = sorted({f for frames in plan.values() for f in frames})
    readings: dict[int, list[Reading]] = {}
    previous = None
    for done, (f, image) in enumerate(video.iter_proxy(asset, order)):
        if adaptive:
            edges = _edge_map(image)
            if f not in mandatory and previous is not None and not _local_change(previous, edges):
                continue
            previous = edges  # each shot starts with a mandatory read
        readings[f] = [r for r in reader.read(image) if r[2] >= MIN_TEXT_SCORE and len(normalize(r[1])) >= 2]
        tell(progress, f"글자를 읽는 중 ({times[f]:.0f}초)", done / max(1, len(order)))
    chains: list[tuple[str, list[TextSample]]] = []
    for segment in segments:
        link = link_spatial if spatial else link_text
        linked = link([(f, times[f], readings.get(f, [])) for f in plan[segment.id]], (asset.proxy.width, asset.proxy.height))
        chains += [(segment.id, chain) for chain in linked if len(chain) >= 2 or chain[0].score >= SOLO_TEXT_SCORE]
    chains.sort(key=lambda item: (item[1][0].f, item[1][0].box))
    keep_values = bool(options.get("readings"))
    tracks: list[Track] = []
    items: list[TextItem] = []
    read: dict[str, list[dict]] = {}
    for number, (segment_id, chain) in enumerate(chains, 1):
        text, confidence = best_reading(chain)
        points = [Sample(s.f, s.t, s.box, s.score) for s in chain]
        frames = sampled[segment_id]
        if spatial:
            indices = range(frames[0], frames[-1] + 1) if asset.meta.vfr else frames
            dense = original_samples(dense_points(points, indices, times), asset)
        else:
            dense = fill_gaps(points, frames, times)
        quality = round(sum(s.score for s in chain) / len(chain), 3)
        tracks.append(Track(id=f"TX{number}", kind="text", segment=segment_id, points=to_points(dense, asset), text=text, quality=quality))
        shown = values(chain) if keep_values else []
        items.append(TextItem(id=f"text-{number}", text=text, tracks=[f"TX{number}"], confidence=round(confidence, 3),
                              readings=shown if len({normalize(v.text) for v in shown}) > 1 else []))
        read[f"TX{number}"] = [{"f": p.f, "t": round(p.t, 6), "box": list(p.box), "text": s.text, "score": round(s.score, 3)}
                               for s, p in zip(chain, to_points([Sample(s.f, s.t, s.box, s.score) for s in chain], asset))]
    tell(progress, f"글자 {len(items)}건", 1.0)
    return tracks, items, read


# ---------- text on a person ----------


class _Hit(NamedTuple):
    size: float  # area of the matched body, to prefer the most specific person
    person: str
    torso: bool
    place: tuple[float, float]  # text centre relative to the body box (0..1)


def _on_person(text_box: Box, f: int, person: PersonGroup, by_id: dict[str, Track]) -> _Hit | None:
    """Whether the text lies on this person at frame f."""

    def at(ids: list[str]) -> Box | None:
        return next((box for box in (box_at(by_id[i], f) for i in ids if i in by_id) if box is not None), None)

    body, face = at(person.body_tracks), at(person.face_tracks)
    cx, cy = centre(text_box)
    if body is not None and area(body) > 0:
        reach = (body[0] - BODY_MARGIN * body[2], body[1], body[2] * (1 + 2 * BODY_MARGIN), body[3])
        if share_inside(text_box, reach) < INSIDE_SHARE:
            return None
        if face is not None:  # chest: from the chin down three and a half face heights
            torso = face[1] + face[3] <= cy <= face[1] + 4.5 * face[3]
        else:  # seen from behind or face not found: the upper-middle band of the body box
            torso = 0.15 <= (cy - body[1]) / body[3] <= 0.6
        return _Hit(area(body), person.id, torso, ((cx - body[0]) / body[2], (cy - body[1]) / body[3]))
    if face is not None and area(face) > 0:  # no body track: the area just below the face stands in for the chest
        chest = (face[0] - face[2], face[1] + face[3], 3 * face[2], 3.5 * face[3])
        if share_inside(text_box, chest) >= INSIDE_SHARE and contains(chest, (cx, cy)):
            return _Hit(area(chest), person.id, True, ((cx - chest[0]) / chest[2], (cy - chest[1]) / chest[3]))
    return None


def attach_text(tracks: list[Track], persons: list[PersonGroup], texts: list[TextItem]) -> None:
    """In place: a text that lies on one person at most of its readings gets `attached_person`; on the torso
    it becomes a `nametag`. The reading is added to that person's cues.

    Two guards against signs that merely pass behind someone: the text must keep its place within the body
    box across readings (MAX_DRIFT), and a text read only once is attached only when it is on the torso.
    """
    by_id = {t.id: t for t in tracks}
    people = {p.id: p for p in persons}
    for item in texts:
        points = [p for track_id in item.tracks if track_id in by_id for p in by_id[track_id].points if p.score > 0]
        votes: dict[str, list[_Hit]] = {}
        for point in points:
            hits = [hit for person in persons if (hit := _on_person(point.box, point.f, person, by_id))]
            if hits:
                best = min(hits)  # overlapping people: the smallest body is the most specific
                votes.setdefault(best.person, []).append(best)
        if not votes:
            continue
        person_id, hits = max(votes.items(), key=lambda kv: (len(kv[1]), kv[0]))
        on_torso = sum(h.torso for h in hits) * 2 > len(hits)
        drift = max(max(h.place[axis] for h in hits) - min(h.place[axis] for h in hits) for axis in (0, 1))
        if len(hits) * 2 <= len(points) or drift > MAX_DRIFT or (len(hits) == 1 and not on_torso):
            continue
        item.attached_person = person_id
        if on_torso:
            item.kind = "nametag"
        cue = f'명찰 글자 "{item.text}"' if on_torso else f'몸 위의 글자 "{item.text}"'
        if cue not in people[person_id].cues:
            people[person_id].cues.append(cue)
