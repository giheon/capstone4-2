"""Licence plate and text candidates, checked before the legal analysis (part perception.candidate_check, design 21 §12.5).

The detectors give one candidate per track: a parked object the tracker loses for a second becomes several
plates, and the characters of a plate become a separate text. Seen in the stage 2 runs: a shopping basket taken for
a plate in five pieces, a sweet wrapper on a counter, the ground under a car, and a plate whose characters came as
two more targets. The analyst then had to reason about objects that are not there.

What this does, in order:
1. put together the candidates of one object: plate tracks that end and start again at the same place within a
   short gap, and a text whose readings lie inside a plate (the plate's own characters);
2. keep without asking what the detectors' own evidence supports: a plate with a number-like reading inside it, a
   text read with enough confidence;
3. ask the vision model (the one of vlm.inspect) about the rest, on the original frame with the candidate boxed and
   on crops of its surroundings at other moments: is there really a plate (text) in the box?
4. leave out a candidate the model says is not one, with the reason; pass on one it cannot tell as uncertain.
   The look at a plate says only whether it is a plate: a text that was put together with a plate the model rules
   out is split off again and judged as a text (a name tag the plate detector took for a plate stays a text).

Every track stays in the video understanding (the detection record), and every candidate gets a CandidateCheck
saying what it was made of and why it was kept, marked or left out. Only the visual validity of a detection is
judged here: whether a plate or a text is personal, and whether to cover it, is the analyst's.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable

from privframe.core.contracts import Box, CandidateCheck, Plate, TextItem, TextValue, Track
from privframe.core.video.analysis.text_plate.ocr import normalize
from privframe.core.video.analysis.text_plate.prompts import (
    CANDIDATE_CHECK_PROMPT,
    CANDIDATE_WHAT,
    PLATE_LETTERING_PROMPT,
)
from privframe.core.video.tracking.common import box_at, centre, contains, iou

PLATE_GAP_S = 2.0  # pieces of one plate track: the next starts at most this long after the previous ends
PIECE_IOU = 0.5  # ... at the place the previous one ended
TEXT_INSIDE = 0.5  # a text is a plate's characters when this share of its readings lies inside the plate
TEXT_SURE = 0.6  # a text read at least this sure needs no look
EXCLUDE_SURE = 0.7  # a "no" from the vision model leaves a candidate out only when it is at least this sure
CROP_CONTEXT = 3.0  # crops show the candidate's box enlarged this many times around its centre
VERSION = 2  # part of the stored step's key: raise when what the check decides changes (2: texts split off a ruled-out plate)


@dataclass
class Candidate:
    """One plate or text as it goes to the analysis (or is left out)."""

    kind: str  # plate · text
    plate_tracks: list[Track] = field(default_factory=list)
    texts: list[TextItem] = field(default_factory=list)
    text_tracks: list[Track] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)  # ids without the check: plate-N (by plate track), text-N
    status: str = "kept"
    basis: str = "reading"
    reason: str = ""
    verdict: str | None = None
    confidence: float | None = None
    outline: list[Track] = field(default_factory=list)
    supplemental: list[Track] = field(default_factory=list)
    fusion: dict[str, Any] = field(default_factory=dict)

    @property
    def tracks(self) -> list[Track]:
        return [*self.plate_tracks, *self.text_tracks]

    @property
    def shown(self) -> list[Track]:
        """The tracks that say where the candidate is: a plate's own boxes, else its text's."""
        return self.plate_tracks or self.text_tracks

    @property
    def reading(self) -> str | None:
        if self.fusion and self.kind == "plate" and self.texts:
            support = {track.id: sum(p.score > 0 for p in track.points) for track in self.text_tracks}
            ranked = sorted((t for t in self.texts if t.text), key=lambda t: (
                -sum(support.get(i, 0) for i in t.tracks) * t.confidence, -t.confidence, t.id))
            return ranked[0].text if ranked else None
        if self.kind == "text" and len(self.texts) > 1:
            return merge_texts(self.texts, self.text_tracks).text or None
        readings = [t.text for t in sorted(self.texts, key=lambda t: -t.confidence) if t.text]
        return readings[0] if readings else None

    @property
    def start(self) -> float:
        return min(t.start for t in self.tracks)

    @property
    def end(self) -> float:
        return max(t.end for t in self.tracks)


def plate_like(text: str | None) -> bool:
    """A reading that looks like a registration number: two digits or more, four letters or digits or more."""
    if not text:
        return False
    compact = re.sub(r"\s+", "", text)
    return sum(c.isdigit() for c in compact) >= 2 and sum(c.isalnum() for c in compact) >= 4


def _pieces_of_one(first: Track, second: Track) -> bool:
    """Two plate tracks that are one object the tracker lost for a moment: the second starts where the first ended,
    shortly after it, in the same scene."""
    if first.segment != second.segment:
        return False
    gap = second.start - first.end
    return -0.25 <= gap <= PLATE_GAP_S and iou(first.points[-1].box, second.points[0].box) >= PIECE_IOU


def _inside_share(text_tracks: list[Track], plates: list[Track]) -> float:
    """The share of a text's readings whose centre lies inside one of the plate's boxes at that frame (widened a
    quarter), over the readings made while the plate was tracked."""
    inside = total = 0
    for track in text_tracks:
        for point in track.points:
            if point.score <= 0:  # an interpolated point, not a reading
                continue
            boxes = [b for b in (box_at(p, point.f) for p in plates) if b is not None]
            if not boxes:
                continue
            total += 1
            x, y = centre(point.box)
            inside += any(contains((b[0] - b[2] * 0.25, b[1] - b[3] * 0.25, b[2] * 1.5, b[3] * 1.5), (x, y)) for b in boxes)
    return inside / total if total else 0.0


def consolidate(tracks: list[Track], text_tracks: list[Track], texts: list[TextItem]) -> list[Candidate]:
    """The candidates of the detectors put together by object (steps 1 and 2 above)."""
    plates = sorted((t for t in tracks if t.kind == "plate"), key=lambda t: (t.start, t.id))
    number = {t.id: f"plate-{i}" for i, t in enumerate(plates, start=1)}  # the ids the analysis gave them without the check
    groups: list[list[Track]] = []
    for track in plates:
        home = next((g for g in groups if _pieces_of_one(g[-1], track)), None)
        if home is None:
            groups.append([track])
        else:
            home.append(track)
    candidates = [Candidate(kind="plate", plate_tracks=g, sources=[number[t.id] for t in g]) for g in groups]
    by_id = {t.id: t for t in text_tracks}
    for text in texts:
        own = [by_id[i] for i in text.tracks if i in by_id]
        shares = [(_inside_share(own, c.plate_tracks), n) for n, c in enumerate(candidates) if c.kind == "plate"]
        best = max(shares, default=(0.0, None))
        if best[1] is not None and best[0] >= TEXT_INSIDE and text.attached_person is None:
            home = candidates[best[1]]
            home.texts.append(text)
            home.text_tracks += own
            home.sources.append(text.id)
        else:
            candidates.append(Candidate(kind="text", texts=[text], text_tracks=own, sources=[text.id]))
    for candidate in candidates:
        _by_reading(candidate)
    return candidates


def _by_reading(candidate: Candidate) -> None:
    """Step 2: keep what the detectors' own evidence supports, or leave it for the vision model."""
    if candidate.kind == "plate" and plate_like(candidate.reading):
        candidate.status, candidate.basis, candidate.reason = "kept", "reading", f'번호판 안에서 번호처럼 읽히는 글자 "{candidate.reading}"'
    elif candidate.kind == "text" and (sure := max(candidate.texts, key=lambda t: t.confidence)).confidence >= TEXT_SURE and sum(c.isalnum() for c in sure.text) >= 2:
        candidate.status, candidate.basis, candidate.reason = "kept", "reading", f"글자 인식 신뢰도 {sure.confidence:.2f}"  # a line: its surest piece
    else:
        candidate.status, candidate.basis, candidate.reason = "uncertain", "vlm", "확인 전"


def split_texts(plate: Candidate) -> list[Candidate]:
    """The texts of a plate the vision model ruled out, as text candidates of their own; the plate keeps its own
    tracks. A ruled-out plate is not a plate, but what was read inside it is still a text on screen."""
    out = []
    for text in plate.texts:
        own = [t for t in plate.text_tracks if t.id in set(text.tracks)]
        candidate = Candidate(kind="text", texts=[text], text_tracks=own, sources=[text.id])
        _by_reading(candidate)
        out.append(candidate)
    if plate.plate_tracks:
        plate.sources = [s for s in plate.sources if s not in {t.id for t in plate.texts}]
        plate.texts, plate.text_tracks = [], []
    # An OCR-only plate hypothesis has no other evidence. Keep its source on the excluded audit record.
    return out


def merge_texts(items: list[TextItem], text_tracks: list[Track]) -> TextItem:
    """One text line from the text items joined into it (lines.py): every track; every value in time order, each
    stretch as it was read; as its text the value read most often, as it was read (never put together or corrected);
    the surest piece's confidence. Stretches of one value from different pieces become one only where they overlap
    in time (two pieces read at once): the time between pieces was not seen, so a value is never said to have been
    there, as the line is not covered there either (contracts.video, no bridge between pieces)."""
    by_id = {t.id: t for t in text_tracks}
    pieces: list[TextValue] = []
    for item in items:
        if item.readings:
            pieces += item.readings
            continue
        read = [p for i in item.tracks if i in by_id for p in by_id[i].points if p.score > 0]
        start, end = (min(p.t for p in read), max(p.t for p in read)) if read else (0.0, 0.0)
        pieces.append(TextValue(text=item.text, start=round(start, 3), end=round(end, 3), count=max(1, len(read)), confidence=item.confidence))
    merged: list[TextValue] = []
    for value in sorted(pieces, key=lambda v: (v.start, v.end, v.text)):
        same = next((i for i in range(len(merged) - 1, -1, -1) if normalize(merged[i].text) == normalize(value.text)), None)
        if same is not None and value.start <= merged[same].end:
            last = merged[same]
            count = last.count + value.count
            merged[same] = TextValue(text=max((last, value), key=lambda v: (v.confidence, v.text)).text, start=last.start, end=max(last.end, value.end),
                                   count=count, confidence=round((last.confidence * last.count + value.confidence * value.count) / count, 3))
        else:
            merged.append(value)
    support: dict[str, int] = {}
    for value in merged:
        support[normalize(value.text)] = support.get(normalize(value.text), 0) + value.count
    best = min(merged, key=lambda v: (-support[normalize(v.text)], -v.count, -v.confidence, v.start)) if merged else None
    return items[0].model_copy(update={
        "text": best.text if best else items[0].text, "tracks": [i for item in items for i in item.tracks],
        "confidence": max(item.confidence for item in items),
        "readings": merged if len({normalize(v.text) for v in merged}) > 1 else [],
    })  # fmt: skip


def rest_of_line(candidate: Candidate) -> Candidate | None:
    """A text line joined from several pieces, without the piece whose largest box the first look was shown
    (`views`); None for a single piece."""
    if candidate.kind != "text" or len(candidate.texts) < 2:
        return None
    points = [(p, t.id) for t in candidate.text_tracks for p in t.points if p.score > 0] or [(p, t.id) for t in candidate.text_tracks for p in t.points]
    points.sort(key=lambda pair: pair[0].f)  # as `views` orders them, so ties pick the same box
    if not points:
        return None
    shown = max(points, key=lambda pair: pair[0].box[2] * pair[0].box[3])[1]
    others = [text for text in candidate.texts if shown not in text.tracks]
    if not others:
        return None
    ids = {i for text in others for i in text.tracks}
    return Candidate(kind="text", texts=others, text_tracks=[t for t in candidate.text_tracks if t.id in ids], sources=[t.id for t in others])


LINES_MODE = "plate-ocr-fusion-lines"  # perception.candidate_check: plate-ocr-fusion, then text lines (experiments/grouping/plan.md §5.2)


def join_lines(
    found: list[Candidate], *, tracks: list[Track], times: list[float], segments: list, scale: float,
    frames: Callable[[list[int]], dict], analysis_fps: float,
) -> tuple[list[Candidate], list[dict[str, Any]]]:
    """The text candidates that are pieces of one text line, put together (lines.py): after the plates were looked
    at (a ruled-out plate's texts are among them) and before the texts are. A plate's own characters are not text
    candidates and are never joined. Returns the candidates (plates as they were, a joined line as one text
    candidate decided again by its readings) and every pair considered, for perception/text-lines.json.
    `tracks`: the tracked faces, bodies and plates (original pixels); `frames`: grey analysis frames; `scale`:
    analysis pixels per original pixel."""
    from privframe.core.video import registration as reg
    from privframe.core.video.analysis.text_plate import lines
    from privframe.core.video.io import sample_indices

    def scaled(box: Box) -> Box:
        return (box[0] * scale, box[1] * scale, box[2] * scale, box[3] * scale)

    pieces = [c for c in found if c.kind == "text" and any(p.score > 0 for t in c.text_tracks for p in t.points)]
    if len(pieces) < 2:
        return found, []
    bodies = {t.id: t.model_copy(update={"points": [p.model_copy(update={"box": scaled(p.box)}) for p in t.points]}) for t in tracks if t.kind == "person"}
    fragments = []
    for c in pieces:
        read = sorted(((p.f, p.t, scaled(p.box)) for t in c.text_tracks for p in t.points if p.score > 0), key=lambda r: (r[0], r[1]))
        fragment = lines.Fragment(c.sources[0], c.text_tracks[0].segment, read)
        fragment.body = lines.on_body(fragment, list(bodies.values()))
        fragments.append(fragment)

    def tracked(f: int) -> list[Box]:
        return [scaled(seen) for t in tracks if (seen := box_at(t, f)) is not None]

    class Masks(dict):  # the camera leaves tracked things out; worked out only for the frames it registers
        def get(self, f, default=None):
            if f not in self:
                self[f] = tracked(f)
            return self[f]

    (whole,) = reg.grid_frames(times, [(0, len(times) - 1)])
    grid = [[f for f in whole if s.start_frame <= f <= s.end_frame] for s in segments]
    analysis = {s.id: sample_indices(times, analysis_fps, s.start_frame, s.end_frame) for s in segments}
    found_links = lines.evidence(fragments, frames=frames, grid=grid, analysis=analysis, times=times, tracked=tracked, masks=Masks(), bodies=bodies)
    groups, decided = lines.join(fragments, found_links)
    line_of = {i: n for n, group in enumerate(groups) for i in group}
    joined: dict[int, Candidate] = {}
    for group in groups:
        if len(group) == 1:
            continue
        members = [pieces[i] for i in group]
        line = Candidate(kind="text", texts=[t for c in members for t in c.texts], text_tracks=[t for c in members for t in c.text_tracks],
                         sources=[s for c in members for s in c.sources])
        _by_reading(line)
        joined[id(members[0])] = line
    dropped = {id(pieces[i]) for group in groups if len(group) > 1 for i in group[1:]}
    out = [joined.get(id(c), c) for c in found if id(c) not in dropped]
    record = [{"pieces": [fragments[k.a].id, fragments[k.b].id], "kind": k.kind, "gap_s": k.gap_s, "result": k.result, **k.detail,
               "one_line": line_of[k.a] == line_of[k.b]} for k in decided]
    return out, record


def needs_look(candidate: Candidate) -> bool:
    return candidate.basis == "vlm" and candidate.verdict is None


def views(candidate: Candidate, width: int, height: int) -> tuple[tuple[int, Box], list[tuple[int, Box]]]:
    """(the frame to box the candidate on: where it is largest, two crops of its surroundings at other moments)."""
    points = sorted((p for t in candidate.shown for p in t.points if p.score > 0), key=lambda p: p.f) or sorted((p for t in candidate.shown for p in t.points), key=lambda p: p.f)
    largest = max(points, key=lambda p: p.box[2] * p.box[3])
    picks = [points[len(points) // 4], points[(3 * len(points)) // 4]] if len(points) >= 4 else points[:2]
    crops = []
    for point in picks:
        if point.f == largest.f and len(points) > 1:
            continue
        x, y, w, h = point.box
        cw, ch = max(w * CROP_CONTEXT, 96.0), max(h * CROP_CONTEXT, 96.0)
        x0, y0 = max(0.0, x + w / 2 - cw / 2), max(0.0, y + h / 2 - ch / 2)
        crops.append((point.f, (x0, y0, min(cw, width - x0), min(ch, height - y0))))
    return (largest.f, largest.box), crops[:2]


def judge(candidate: Candidate, answer: dict[str, Any] | None, error: str | None = None) -> None:
    """Steps 3 and 4: what the vision model's look decides. A failed look never leaves a candidate out."""
    if answer is None:
        candidate.status, candidate.basis, candidate.reason = "uncertain", "failed", f"시각 확인 실패: {error or '응답 없음'}"
        return
    verdict = str(answer.get("verdict") or "unclear")
    sure = float(answer.get("confidence") or 0.0)
    observed = str(answer.get("observed") or "").strip()
    candidate.verdict, candidate.confidence, candidate.basis = verdict, round(sure, 2), "vlm"
    if verdict == "yes":
        candidate.status, candidate.reason = "kept", observed or "영상 모델이 확인함"
    elif verdict == "no" and sure >= EXCLUDE_SURE:
        candidate.status, candidate.reason = "excluded", observed or "영상 모델이 아니라고 봄"
    else:
        candidate.status, candidate.reason = "uncertain", observed or "영상 모델이 판단하지 못함"


def check(candidates: list[Candidate], look: Callable[[Candidate], dict[str, Any]], *, only: str | None = None) -> int:
    """Look at every candidate that needs it (in place; texts split off a ruled-out plate are added to the list and
    looked at in turn); returns how many looks failed (a stored result keeps none). `only`: look at candidates of
    this kind alone (the split-off texts are still added, for the caller to look at later).

    A text line joined from several pieces (lines.py) is left out only when two looks say no: the second one sees
    the line through its other pieces (`rest_of_line`), so one doubtful picture cannot take the whole line away."""
    failed = 0
    n = 0
    while n < len(candidates):
        candidate = candidates[n]
        n += 1
        if not needs_look(candidate) or (only is not None and candidate.kind != only):
            continue
        try:
            judge(candidate, look(candidate))
        except Exception as error:  # noqa: BLE001 - one failed look must not lose the others; the candidate stays, marked
            judge(candidate, None, str(error)[:120])
            failed += 1
        if candidate.status == "excluded" and candidate.kind == "text" and (rest := rest_of_line(candidate)) is not None:
            first = f"1차: {candidate.reason} ({candidate.confidence:.2f})"
            try:
                judge(candidate, look(rest))
            except Exception as error:  # noqa: BLE001 - as above: a failed second look keeps the line, marked
                judge(candidate, None, str(error)[:120])
                failed += 1
            candidate.reason = f"{first} · 2차: {candidate.reason}"
        if candidate.status == "excluded" and candidate.kind == "plate" and candidate.texts:
            candidates += split_texts(candidate)
    return failed


def assemble(candidates: list[Candidate]) -> tuple[list[Plate], list[TextItem], list[CandidateCheck]]:
    """The plates and texts that go to the analysis (kept and uncertain ones, numbered again in order of first
    appearance) and the record of every candidate, the ones left out included."""
    ordered = sorted(candidates, key=lambda c: (c.start, c.kind, c.sources))
    plates: list[Plate] = []
    kept_texts: list[TextItem] = []
    checks: list[CandidateCheck] = []
    for candidate in ordered:
        target = None
        if candidate.status != "excluded":
            if candidate.kind == "plate":
                target = f"plate-{len(plates) + 1}"
                plates.append(Plate(id=target, tracks=[t.id for t in candidate.tracks], text=candidate.reading, outline=candidate.outline))
            else:
                target = f"text-{len(kept_texts) + 1}"
                original = candidate.texts[0] if len(candidate.texts) == 1 else merge_texts(candidate.texts, candidate.text_tracks)
                kept_texts.append(original.model_copy(update={"id": target}))
        checks.append(
            CandidateCheck(
                kind=candidate.kind, status=candidate.status, basis=candidate.basis, reason=candidate.reason, target=target, sources=candidate.sources,
                tracks=[t.id for t in candidate.tracks], start=round(candidate.start, 3), end=round(candidate.end, 3), text=candidate.reading,
                verdict=candidate.verdict, confidence=candidate.confidence,
            )  # fmt: skip
        )
    return plates, kept_texts, checks


def to_json(candidates: list[Candidate]) -> list[dict[str, Any]]:
    """What the stored step keeps: enough to put the candidates back together from the tracks and texts."""
    return [
        {"kind": c.kind, "plateTracks": [t.id for t in c.plate_tracks], "texts": [t.id for t in c.texts], "sources": c.sources, "status": c.status, "basis": c.basis, "reason": c.reason, "verdict": c.verdict, "confidence": c.confidence,
         **({"fusion": c.fusion, "outline": [t.model_dump() for t in c.outline], "supplemental": [t.model_dump() for t in c.supplemental]} if c.fusion else {})}
        for c in candidates
    ]


def from_json(rows: list[dict[str, Any]], tracks: list[Track], text_tracks: list[Track], texts: list[TextItem]) -> list[Candidate]:
    by_track = {t.id: t for t in [*tracks, *text_tracks]}
    by_text = {t.id: t for t in texts}
    out = []
    for row in rows:
        own_texts = [by_text[i] for i in row["texts"] if i in by_text]
        supplemental = [Track.model_validate(t) for t in row.get("supplemental", [])]
        by_track.update((t.id, t) for t in supplemental)
        out.append(
            Candidate(
                kind=row["kind"], plate_tracks=[by_track[i] for i in row["plateTracks"] if i in by_track], texts=own_texts,
                text_tracks=[by_track[i] for text in own_texts for i in text.tracks if i in by_track], sources=list(row["sources"]),
                status=row["status"], basis=row["basis"], reason=row["reason"], verdict=row.get("verdict"), confidence=row.get("confidence"),
                fusion=row.get("fusion", {}), supplemental=supplemental, outline=[Track.model_validate(t) for t in row.get("outline", [])],
            )  # fmt: skip
        )
    return out


def check_candidate(vision, kind: str, boxed: tuple[int, Box], crops: list[tuple[int, Box]]) -> dict[str, Any]:
    """Whether a licence plate or text the detectors found is really one (part perception.candidate_check): the whole frame with the candidate boxed, then crops of its surroundings
    at other moments, cut from the original frames. Asked of the vision model of vlm.inspect."""
    if vision.services.is_fixture("vlm.inspect"):
        return vision.services.fixture.check(kind)
    images = [vision.boxed(*boxed), *[vision.frame(index, crop, "original") for index, crop in crops]]
    prompt = PLATE_LETTERING_PROMPT if kind == "plate_lettering" else CANDIDATE_CHECK_PROMPT.format(what=CANDIDATE_WHAT[kind])
    return vision._ask("vlm.inspect", prompt, images, node="perceive/check_candidates", agent="perceive", schema="vlm.check")
