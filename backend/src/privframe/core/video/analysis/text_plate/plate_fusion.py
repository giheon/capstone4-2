"""Resolve licence plates and OCR before assigning review IDs. All positions are upright original pixels."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations, pairwise
from pathlib import Path
from statistics import median

from privframe.core.contracts import Track, TrackPoint
from privframe.core.video import io
from privframe.core.video.geometry import BRIDGE_S, MIN_PAD_S
from privframe.core.video.analysis.text_plate import candidates as checks
from privframe.core.video.tracking.common import area, centre, iou, lerp, share_inside
from privframe.core.video.models import MODELS_DIR, full_frame_plate_detector
from privframe.core.video.analysis.text_plate.ocr import normalize, similarity

MODE = "plate-ocr-fusion"
VERSION = 3
WEIGHTS = "yolo11x_plate-detect.onnx"


class PathEvidence:
    """Only real observations can corroborate a match. Interpolate by original PTS between nearby observations."""

    def __init__(self, track: Track):
        self.track = track
        self.points = sorted((p for p in track.points if p.score > 0), key=lambda p: p.f)
        self.frames = [p.f for p in self.points]
        self.direct_frames = set(self.frames)
        self.continuous = (
            bool(self.points)
            and not track.observed_only
            and all(self.connected(a, b) for a, b in pairwise(self.points))
        )

    def connected(self, a, b):
        if self.track.observed_only or not 0 < b.t - a.t <= BRIDGE_S + 0.002:
            return False
        if self.track.kind != "text":
            return True
        # A reader can reuse an identical string on another sign. A discontinuous jump cannot bridge two cars.
        ac, bc = centre(a.box), centre(b.box)
        return all(
            abs(ac[i] - bc[i]) <= 2 * max(a.box[i + 2], b.box[i + 2])
            and max(a.box[i + 2], b.box[i + 2]) <= 2.5 * max(1, min(a.box[i + 2], b.box[i + 2]))
            for i in (0, 1)
        )

    def at(self, frame, time):
        at = bisect_left(self.frames, frame)
        if at < len(self.frames) and self.frames[at] == frame:
            return self.points[at].box
        if 0 < at < len(self.frames):
            a, b = self.points[at - 1 : at + 1]
            if self.connected(a, b):
                return lerp(a.box, b.box, (time - a.t) / (b.t - a.t))
        return None


def fits(text, plate):
    # Both relative size and containment matter. A subtitle crossing a bumper is not generally its lettering.
    return iou(text, plate) >= 0.30 and share_inside(text, plate) >= 0.60


def plausible(text):
    compact = normalize(text)
    return (
        4 <= len(compact) <= 10
        and any(c.isdigit() for c in compact)
        and all(c.isalnum() or c.isspace() or c == "-" for c in text)
    )


@dataclass
class Contact:
    plate: PathEvidence
    # Frame, OCR box, plate box. At least one of the two detectors observed each frame directly.
    anchors: list
    compared: int


def contact(text, plate, times):
    if (
        not text.continuous
        or not plate.points
        or text.track.segment != plate.track.segment
        or plate.track.observed_only
        or plate.track.frame_limits is not None
    ):
        return None
    start, end = max(text.frames[0], plate.frames[0]), min(text.frames[-1], plate.frames[-1])
    if end < start:
        return None
    frames = set()
    for path in (plate, text):
        frames.update(path.frames[bisect_left(path.frames, start) : bisect_right(path.frames, end)])
    anchors, compared = [], 0
    for f in sorted(frames):
        tb, pb = text.at(f, times[f]), plate.at(f, times[f])
        if tb is not None and pb is not None:
            compared += 1
            if fits(tb, pb):
                anchors.append((f, tb, pb))
    if anchors and len(anchors) >= 0.8 * compared:
        return Contact(plate, anchors, compared)
    return None


def concurrent(a, b):
    return a.track.segment == b.track.segment and max(a.frames[0], b.frames[0]) <= min(
        a.frames[-1], b.frames[-1]
    )


def independent_readings(text, contacts, times):
    # Count different OCR observations supporting anchors, not the number of interpolated boxes.
    supported = set()
    for c in contacts:
        for frame, _, _ in c.anchors:
            i = bisect_left(text.frames, frame)
            candidates = text.frames[max(0, i - 1) : i + 1]
            supported.add(min(candidates, key=lambda f: abs(times[f] - times[frame])))
    return len(supported)


@lru_cache(maxsize=4)
def _weight_hash(path: Path, size: int, modified: int):
    return io.sha256_file(path)


def weight_hash():
    path = MODELS_DIR / WEIGHTS
    if not path.is_file():
        return "unavailable"
    st = path.stat()
    return _weight_hash(path, st.st_size, st.st_mtime_ns)


class FullFramePlates:
    """Recheck only ambiguous OCR on a few whole proxy frames, independent of vehicle detection."""

    def __init__(self, asset):
        self.asset = asset
        self.cache = {}
        self.errors = {}

    def __call__(self, frame):
        if frame not in self.cache:
            try:
                image = io.read_frame(self.asset, frame)
                sx = self.asset.meta.display_width / image.shape[1]
                sy = self.asset.meta.display_height / image.shape[0]
                found = full_frame_plate_detector(WEIGHTS, 1024).detect(image, 0.4)
                self.cache[frame] = [
                    ((x * sx, y * sy, w * sx, h * sy), score) for (x, y, w, h), score in found
                ]
            except Exception as exc:  # The auxiliary decoder/inference backend can fail without losing the two primary sources.
                self.errors[frame] = str(exc)[:240]
                self.cache[frame] = []
        return self.cache[frame]


def _supplement(entries, originals, times, recheck):
    requests = {}
    if recheck:
        for item, path in entries:
            if not path or not path.continuous or not plausible(item.text):
                continue
            links = [c for p in originals if (c := contact(path, p, times))]
            if independent_readings(path, links, times) >= 2:
                continue
            for point in (path.points[0], path.points[len(path.points) // 2], path.points[-1]):
                requests.setdefault((path.track.segment, point.f), []).append(point.box)
    out = []
    for (seg, f), reading_boxes in sorted(requests.items()):
        existing = [b for p in originals if p.track.segment == seg and (b := p.at(f, times[f])) is not None]
        for i, (box, score) in enumerate(sorted(recheck(f)), 1):
            if any(fits(t, box) for t in reading_boxes) and not any(iou(b, box) >= 0.40 for b in existing):
                name = f"PF-{f}-{i}"
                pt = TrackPoint(f=f, t=times[f], box=box, score=score)
                out.append(
                    PathEvidence(Track(id=name, kind="plate", segment=seg, points=[pt], quality=score))
                )
    return out


def _margins(anchors):
    # Additional extent beyond the lettering on each side, in units of that reading's width/height.
    values = []
    for _, (x, y, w, h), (px, py, pw, ph) in anchors:
        values.append(((x - px) / w, (y - py) / h, (px + pw - x - w) / w, (py + ph - y - h) / h))
    return tuple(max(0, median(column)) for column in zip(*values)) if values else (0, 0, 0, 0)


def _expand(box, margins, size):
    x, y, w, h = box
    left, top, right, bottom = margins
    x0, y0 = max(0, x - left * w), max(0, y - top * h)
    return (x0, y0, min(size[0], x + w + right * w) - x0, min(size[1], y + h + bottom * h) - y0)


def _frame_outline(plates, readings, frame, time, size):
    """Prefer plate geometry. Include a corroborating estimate of the same rim if either source clips it."""
    plate_box = next((b for path in plates if (b := path.at(frame, time)) is not None), None)
    options = [(path, margin, b) for path, margin in readings if (b := path.at(frame, time)) is not None]
    if not options:
        return plate_box
    _, margin, text_box = max(
        options, key=lambda o: (frame in o[0].direct_frames, len(o[0].points), o[0].track.id)
    )
    extent = _expand(text_box, margin, size)
    if plate_box is None:
        return extent
    if not fits(text_box, plate_box) or iou(extent, plate_box) < 0.5:
        return plate_box
    x, y = min(plate_box[0], extent[0]), min(plate_box[1], extent[1])
    right = max(plate_box[0] + plate_box[2], extent[0] + extent[2])
    bottom = max(plate_box[1] + plate_box[3], extent[1] + extent[3])
    return x, y, right - x, bottom - y


def make_outline(plates, readings, times, size, name):
    # A canonical outline is derived. Raw plate detections and OCR readings retain their original scores.
    sources = [*plates, *(path for path, _ in readings)]
    frames = [f for path in sources for f in path.frames]
    runs, run = [], []
    for f in range(min(frames), max(frames) + 1):
        t = times[f]
        box = _frame_outline(plates, readings, f, t, size)
        point = TrackPoint(f=f, t=t, box=box, score=0) if box and area(box) else None
        if point is None:
            if run:
                runs.append(run)
                run = []
        else:
            run.append(point)
    if run:
        runs.append(run)
    # Pad only the outer ends. Internal unsupported gaps remain outside every run's permitted frames.
    result = []
    for i, points in enumerate(runs):
        a, b = points[0], points[-1]
        lo = bisect_left(times, a.t - MIN_PAD_S - 0.002) if i == 0 else a.f
        hi = bisect_right(times, b.t + MIN_PAD_S + 0.002) - 1 if i == len(runs) - 1 else b.f
        result.append(
            Track(
                id=f"outline-{name}-{i + 1}",
                kind="plate",
                segment=sources[0].track.segment,
                points=points,
                frame_limits=(lo, hi),
            )
        )
    return result


def _verify_single_contact(path, links, size, verify_link):
    if verify_link is None:
        return {}
    frame, text_box, _ = max((a for link in links for a in link.anchors), key=lambda a: iou(a[1], a[2]))
    picks = {p.f: p for p in (path.points[0], path.points[len(path.points) // 2], path.points[-1])}
    crops = [(f, _expand(p.box, (1, 1, 1, 1), size)) for f, p in picks.items() if f != frame]
    if not crops:
        crops.append((frame, _expand(text_box, (1, 1, 1, 1), size)))
    try:
        answer = verify_link("plate_lettering", (frame, text_box), crops)
        return {"frame": frame, "crop_frames": [f for f, _ in crops], "answer": answer}
    except Exception as error:  # An unavailable model cannot establish ownership of a text.
        return {"frame": frame, "error": str(error)[:240]}


def consolidate(tracks, text_tracks, texts, times, size, *, recheck=None, verify_link=None):
    raw = sorted(
        (p for t in tracks if t.kind == "plate" and (p := PathEvidence(t)).points),
        key=lambda p: (p.track.start, p.track.id),
    )
    by_id = {t.id: t for t in text_tracks}
    entries = []
    for item in texts:
        path = None
        if (
            item.kind not in {"nametag", "caption", "document", "screen"}
            and not item.attached_person
            and len(item.tracks) == 1
            and item.tracks[0] in by_id
        ):
            path = PathEvidence(by_id[item.tracks[0]])
        entries.append((item, path))
    extra = _supplement(entries, raw, times, recheck)
    paths = [*raw, *extra]
    extras = {p.track.id for p in extra}
    groups = {p.track.id: {p.track.id} for p in paths}
    ids = {p.track.id: p for p in paths}
    accepted = {}

    def join(members):
        united = set().union(*(groups[pid] for pid in members))
        if any(concurrent(ids[a], ids[b]) for a, b in combinations(united, 2)):
            return False
        for pid in united:
            groups[pid] = united
        return True

    pending, visual = [], {}
    for item, path in sorted(entries, key=lambda e: (-len(e[1].points) if e[1] else 0, e[0].id)):
        links = [c for p in paths if (c := contact(path, p, times))] if path else []
        members = [c.plate.track.id for c in links]
        compatible_reading = (
            any(
                set(members) & groups[old_links[0].plate.track.id]
                and similarity(item.text, old.text) >= 0.65
                and any(
                    (other := old_path.at(f, times[f])) is not None and iou(other, box) >= 0.5
                    for link in links
                    for f, box, _ in link.anchors
                )
                for old, old_path, old_links in accepted.values()
            )
            if links
            else False
        )
        corroborated = links and (
            compatible_reading or (plausible(item.text) and independent_readings(path, links, times) >= 2)
        )
        if (
            links
            and not corroborated
            and not any(concurrent(a.plate, b.plate) for a, b in combinations(links, 2))
        ):
            visual[item.id] = _verify_single_contact(path, links, size, verify_link)
            answer = visual[item.id].get("answer") or {}
            corroborated = answer.get("verdict") == "yes" and float(answer.get("confidence") or 0) >= 0.7
        if corroborated and join(members):
            accepted[item.id] = (item, path, links)
        else:
            # An inconclusive auxiliary detection still merits one review target for the original text.
            disputed = bool(links) and (
                any(pid not in extras for pid in members)
                or (visual.get(item.id, {}).get("answer") or {}).get("verdict") == "no"
            )
            pending.append((item, path, disputed))

    # Preserve a short same-place restart only with a unique predecessor and successor. OCR can veto it.
    restart = [
        (a, b)
        for a, b in combinations(raw, 2)
        if a.track.end < b.track.start and checks._pieces_of_one(a.track, b.track)
    ]
    for a, b in restart:
        if (
            a.track.observed_only
            or b.track.observed_only
            or a.track.frame_limits
            or b.track.frame_limits
            or sum(x is a for x, _ in restart) != 1
            or sum(y is b for _, y in restart) != 1
        ):
            continue
        ga, gb = groups[a.track.id], groups[b.track.id]
        if ga == gb:
            continue
        readings = {item.id: (item.text, links[0].plate.track.id) for item, _, links in accepted.values()}
        if any(
            similarity(x, y) < 0.65
            for x, p in readings.values()
            for y, q in readings.values()
            if p in ga and q in gb
        ):
            continue
        join([a.track.id, b.track.id])

    number = {p.track.id: f"plate-{i}" for i, p in enumerate(raw, 1)}
    result = []
    for members in sorted(set(tuple(sorted(g)) for g in groups.values())):
        assigned = [
            (item, path, links)
            for item, path, links in accepted.values()
            if links[0].plate.track.id in members
        ]
        owners = [ids[pid] for pid in members]
        # A secondary detector is queried only to corroborate a particular reading.
        if not assigned and all(pid in extras for pid in members):
            continue
        c = checks.Candidate(
            kind="plate",
            plate_tracks=[p.track for p in owners],
            supplemental=[p.track for p in owners if p.track.id in extras],
            sources=[number.get(pid, pid) for pid in members],
        )
        geometry, links_log = [], {}
        for item, path, links in assigned:
            anchors = [a for link in links for a in link.anchors]
            margins = _margins(anchors)
            geometry.append((path, margins))
            links_log[item.id] = {
                "plate_frames": {link.plate.track.id: [a[0] for a in link.anchors] for link in links},
                "margins": margins,
            }
            if visual.get(item.id):
                links_log[item.id]["visual"] = visual[item.id]
            c.texts.append(item)
            c.text_tracks.append(path.track)
            c.sources.append(item.id)
        if geometry:
            c.outline = make_outline(owners, geometry, times, size, members[0])
            c.fusion = {"links": links_log, "method": MODE}
        checks._by_reading(c)
        if all(pid in extras for pid in members) and not any(
            visual.get(item.id, {}).get("answer") for item, _, _ in assigned
        ):
            c.status, c.basis, c.reason = "uncertain", "vlm", "원본에서 번호판인지 확인"
        result.append(c)
    for item, path, contested in pending:
        own = [by_id[i] for i in item.tracks if i in by_id]
        if not own:
            continue
        c = checks.Candidate(kind="text", texts=[item], text_tracks=own, sources=[item.id])
        checks._by_reading(c)
        if visual.get(item.id):
            c.fusion = {"method": MODE, "unassigned": visual[item.id]}
        if path and path.continuous and plausible(item.text) and not contested:
            c.kind, c.status, c.basis, c.reason = (
                "plate",
                "uncertain",
                "vlm",
                "문자 주변의 번호판 외곽과 장착 위치 확인",
            )
            c.outline = make_outline([], [(path, (0, 0, 0, 0))], times, size, path.track.id)
            c.fusion.update({"method": MODE, "ocr_only": True, "links": {}})
        result.append(c)
    return result
