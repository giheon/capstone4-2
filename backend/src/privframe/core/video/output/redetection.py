"""Checks around redaction, where a missed face matters most.

- `face_finder`: low-threshold face boxes, for the whole-frame scan of the output.
- `output_checker`: output verification (design §6.4): on every frame of the rendered video, outside the
  redacted areas, does a face of a person who was to be redacted, or a text that was to be redacted, show in the
  clear? It does not use the tracks or the analysis sampling grid, so it also catches what tracking missed.
  Whether something under a mosaic can still be identified is not checked (removed 2026-11-21, ADR-0021): the
  mosaic's block size is fixed by the target's size (ADR-0007).
- `redetector`: the plain "is anything detected inside a region" count, kept for comparison.

Face features computed here are compared and dropped with the checker; nothing is written to disk.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence

import cv2
import numpy as np

from privframe.core.contracts import Box, Decision, Track, VideoAsset, VideoUnderstanding
from privframe.core.infra.pipeline import ResolvedProfile
from privframe.core.video import io as video
from privframe.core.video.geometry import Region, Timeline, applied_ranges, seen
from privframe.core.video.tracking.common import PerceptionError, centre, iou
from privframe.core.video.analysis.person.identity import MERGE_SIMILARITY
from privframe.core.video.models import (
    FaceDetector,
    FaceEmbedder,
    TextReader,
    face_detector,
    face_embedder,
    landmark_detector,
    plate_detector,
    text_reader,
)
from privframe.core.video.analysis.text_plate.ocr import MIN_TEXT_SCORE, normalize, similarity
from privframe.core.video.output.verify import Leak

# Recall first: these uses must notice a face or plate the analysis thresholds (0.5 · 0.3) would skip.
LOW_FACE_SCORE = 0.3
LOW_PLATE_SCORE = 0.25
# A face seen outside the regions is a redacted person's when its feature is as close to theirs as the grouping
# step needs to call two tracks the same person (same person 0.82–0.99, a mosaicked face ≤ 0.37, measured in M4).
IDENTIFIABLE_SIMILARITY = MERGE_SIMILARITY
EXPOSED_SIMILARITY = 0.8  # a text read elsewhere on the frame counts as the redacted one only when it is nearly the same
REFERENCE_FACES = 5  # original faces per redacted person the whole-frame scan compares against
TEXT_SCAN_FRAMES = 24  # frames read in full for redacted text: the frames around every range first, then an even spread

Finder = Callable[[np.ndarray], list[Box]]  # boxes in pixels of the image it is given


def in_region(point: tuple[float, float], region: Region) -> bool:
    if region.w <= 0 or region.h <= 0:
        return False
    dx, dy = point[0] - (region.x + region.w / 2), point[1] - (region.y + region.h / 2)
    if region.shape == "ellipse":
        return (dx / (region.w / 2)) ** 2 + (dy / (region.h / 2)) ** 2 <= 1.0
    return abs(dx) <= region.w / 2 and abs(dy) <= region.h / 2


def count_inside(boxes: Iterable[Box], regions: Sequence[Region]) -> int:
    """How many boxes have their centre inside at least one region."""
    return sum(1 for box in boxes if any(in_region(centre(box), region) for region in regions))


def _reduced(frame: np.ndarray, ratio: float) -> np.ndarray:
    if ratio >= 1.0:
        return frame
    return cv2.resize(frame, (round(frame.shape[1] * ratio), round(frame.shape[0] * ratio)), interpolation=cv2.INTER_AREA)


def face_finder(profile: ResolvedProfile, *, detector: FaceDetector | None = None) -> Finder:
    """`find(image)` returns the faces of a BGR image as `(x, y, w, h)` in that image's own pixels, at a low
    threshold. The returned function may be
    called from several threads and with images of different sizes: the shared detector sets its input size
    and runs under one lock per call. `detector` replaces the profile's face detector (tests)."""
    faces = detector or face_detector(profile)
    return lambda image: [box for box, _ in faces.detect(image, LOW_FACE_SCORE)]


def redetector(profile: ResolvedProfile, *, finders: Sequence[Finder] | None = None) -> Callable[[np.ndarray, int, Sequence[Region]], int]:
    """`check(frame, frame_index, regions)` returns how many faces (and plates, when the profile detects
    them) are still *detected* with their centre inside a redacted region of a rendered frame.

    A mosaic rarely brings this to zero (a mosaicked face often still looks like a face to a detector); use
    `output_checker` to decide whether a render passes. The frame is the upright output at original size; it is reduced to the
    analysis proxy size first. `finders` replaces the profile's detectors (tests).
    """
    short_side = float(profile.params.get("perception.proxy_short_side", 640))
    if finders is None:
        plates = plate_detector(profile)
        finders = [face_finder(profile)]
        if plates is not None:
            finders.append(lambda image: [box for box, _ in plates.detect(image, LOW_PLATE_SCORE)])

    def check(frame: np.ndarray, frame_index: int, regions: Sequence[Region]) -> int:
        if not regions:
            return 0
        ratio = min(1.0, short_side / min(frame.shape[:2]))
        found = [(x / ratio, y / ratio, w / ratio, h / ratio) for find in finders for x, y, w, h in find(_reduced(frame, ratio))]
        return count_inside(found, regions)

    return check


# ---------- does a redacted thing show elsewhere? ----------


def _face_rows(frame: np.ndarray, faces: FaceDetector, ratio: float) -> list[np.ndarray]:
    """Low-threshold YuNet rows (box, landmarks, score) in pixels of `frame`, detected at proxy size."""
    out = []
    for row in faces.rows(_reduced(frame, ratio), LOW_FACE_SCORE):
        row = np.array(row, dtype=np.float32)
        row[:14] /= ratio
        out.append(row)
    return out


def face_references(asset: VideoAsset, tracks: Sequence[Track], faces: FaceDetector, embedder: FaceEmbedder, short_side: float = 640.0, count: int = REFERENCE_FACES) -> list[np.ndarray]:
    """Features of a person's face taken from the original: the largest samples, at least half a second apart."""
    points = sorted((p for track in tracks for p in track.points), key=lambda p: -(p.box[2] * p.box[3]))
    chosen: list[float] = []
    out: list[np.ndarray] = []
    for point in points[: 6 * count]:
        if len(out) >= count:
            break
        if any(abs(point.t - t) < 0.5 for t in chosen):
            continue
        frame = video.read_frame(asset, point.f, "original")
        ratio = min(1.0, short_side / min(frame.shape[:2]))
        rows = _face_rows(frame, faces, ratio)
        best = max(rows, key=lambda row: iou(point.box, tuple(float(v) for v in row[:4])), default=None)
        if best is None or iou(point.box, tuple(float(v) for v in best[:4])) < 0.3:
            continue
        try:
            out.append(embedder.feature(frame, best))
            chosen.append(point.t)
        except (PerceptionError, cv2.error):
            continue
    return out


def output_checker(
    profile: ResolvedProfile,
    asset: VideoAsset,
    understanding: VideoUnderstanding,
    decisions: Sequence[Decision],
    timeline: Timeline,
    *,
    faces: FaceDetector | None = None,
    embedder: FaceEmbedder | None = None,
    reader: TextReader | None = None,
) -> OutputChecker:
    """The checker for one rendered case: what the plan redacts is what must not be recognisable.

    Uses the profile's face detector, face embedding and OCR (the arguments replace them in tests); raises
    PerceptionError when the profile names a part this backend cannot run.
    """
    faces, embedder, reader = faces or landmark_detector(profile), embedder or face_embedder(profile), reader or text_reader(profile)
    short_side = float(profile.params.get("perception.proxy_short_side", 640))
    references: dict[str, tuple[str, list[np.ndarray]]] = {}
    texts: dict[str, tuple[str, str | list[str]]] = {}
    around: set[int] = set()
    allowed: dict[str, set[int]] = {}
    for decision in decisions:
        if decision.method != "mosaic":
            continue
        # frames where the target is known to be visible and the plan does not redact it (a requirement limited
        # in time, a range the reviewer shortened): seeing it there is what was decided, not a leak
        shown = set(timeline.frames(seen(understanding, decision.target_id, decision.scope))) - set(timeline.frames(applied_ranges(decision, understanding, timeline)))
        if shown:
            allowed[decision.id] = shown
        if decision.scope in ("face", "body"):
            person = next((p for p in understanding.persons if p.id == decision.target_id), None)
            tracks = [t for t in understanding.tracks if person is not None and t.id in set(person.face_tracks)]
            features = face_references(asset, tracks, faces, embedder, short_side) if tracks else []
            if features:
                references[decision.id] = (decision.target_label, features)
            continue
        item = next((t for t in understanding.texts if t.id == decision.target_id), None)
        # a line whose value changed is redacted in every value it showed: each one must stay unreadable
        values = [item.text, *(v.text for v in item.readings)] if item is not None else [next((p.text for p in understanding.plates if p.id == decision.target_id), None)]
        wanted = list(dict.fromkeys(v for v in values if v and len(normalize(v)) >= 2))
        if wanted:
            texts[decision.id] = (decision.target_label, wanted[0] if len(wanted) == 1 else wanted)
            for start, end in applied_ranges(decision, understanding, timeline):
                inside = timeline.frames([(start, end)])
                if inside:
                    around.update(f for f in (inside[0] - 1, inside[0], inside[-1], inside[-1] + 1) if 0 <= f < timeline.count)
    text_frames: list[int] = []
    if texts and timeline.count:
        spread = TEXT_SCAN_FRAMES - min(len(around), TEXT_SCAN_FRAMES // 2)
        even = {round(k * (timeline.count - 1) / max(1, spread - 1)) for k in range(spread)}
        text_frames = sorted(set(sorted(around)[: TEXT_SCAN_FRAMES // 2]) | even)
    return OutputChecker(faces, embedder, reader, short_side, references=references, texts=texts, text_frames=text_frames, frame_count=timeline.count, allowed=allowed)


class OutputChecker:
    """See `output_checker`. `scan` is called frame by frame by core/verify.py; `leaks` and the highest
    similarity seen are read afterwards."""

    def __init__(self, faces: FaceDetector, embedder: FaceEmbedder, reader: TextReader, short_side: float = 640.0, *,
                 references: dict[str, tuple[str, list[np.ndarray]]] | None = None, texts: dict[str, tuple[str, str | list[str]]] | None = None,
                 text_frames: Sequence[int] = (), frame_count: int = 0, allowed: dict[str, set[int]] | None = None):  # fmt: skip
        self.faces, self.embedder, self.reader, self.short_side = faces, embedder, reader, short_side
        self.references = references or {}  # decision id → (target label, original face features)
        self.texts = texts or {}  # decision id → (target label, the text, or every value of a line whose value changed)
        self.allowed = allowed or {}  # decision id → frames on which the plan leaves its target visible
        self.text_frames = sorted(text_frames)
        self.frame_count = frame_count
        self.leaks: list[Leak] = []
        self.worst_seen: float | None = None  # anywhere else, against the redacted persons' reference faces
        self.texts_read = 0

    def scan(self, frame: int, small: np.ndarray, scale: float, full: Callable[[], tuple[np.ndarray, np.ndarray]], regions: Sequence[Region]) -> None:
        """Look at a whole output frame, outside the regions, for a redacted person's face (every frame) and
        for a redacted text (the frames in `text_frames`). `small` is the frame reduced for detection and
        `scale` turns its pixels into original pixels; `full()` gives the full-size output and original."""
        if self.references:
            rows = [np.array(row, dtype=np.float32) for row in self.faces.rows(small, LOW_FACE_SCORE)]
            output = full()[0] if rows else None
            for row in rows:
                row[:14] *= scale
                box = tuple(float(v) for v in row[:4])
                if any(in_region(centre(box), region) for region in regions):
                    continue  # a mosaic that still looks like a face
                try:
                    feature = self.embedder.feature(output, row)
                except (PerceptionError, cv2.error):
                    continue
                for ref, (label, vectors) in self.references.items():
                    if frame in self.allowed.get(ref, ()):
                        continue
                    value = max(float(feature @ vector) for vector in vectors)
                    self.worst_seen = max(value, self.worst_seen if self.worst_seen is not None else -1.0)
                    if value >= IDENTIFIABLE_SIMILARITY:
                        self.leaks.append(Leak(frame, ref, box, f"{label} 얼굴 (유사도 {value:.2f})", (frame, frame)))
        if self.texts and frame in self.text_frames:
            self.texts_read += 1
            at = self.text_frames.index(frame)
            span = (self.text_frames[at - 1] + 1 if at else 0, self.text_frames[at + 1] - 1 if at + 1 < len(self.text_frames) else max(frame, self.frame_count - 1))
            for found, text, score in self.reader.read(small):
                if score < MIN_TEXT_SCORE or len(normalize(text)) < 2:
                    continue
                box = (found[0] * scale, found[1] * scale, found[2] * scale, found[3] * scale)
                if any(in_region(centre(box), region) for region in regions):
                    continue
                for ref, (label, wanted) in self.texts.items():
                    if frame in self.allowed.get(ref, ()):
                        continue
                    if any(similarity(text, value) >= EXPOSED_SIMILARITY or normalize(value) in normalize(text) for value in ([wanted] if isinstance(wanted, str) else wanted)):
                        self.leaks.append(Leak(frame, ref, box, f"{label} 판독됨", span))

    def summary(self) -> str:
        """The note for the verification row of the whole-frame scan."""
        seen = []
        if self.references:
            closest = f" · 영역 밖 얼굴과의 최대 유사도 {self.worst_seen:.2f} (기준 {IDENTIFIABLE_SIMILARITY:.2f} 미만)" if self.worst_seen is not None else ""
            seen.append(f"가린 인물 {len(self.references)}명의 원본 얼굴과 모든 프레임의 얼굴을 대조{closest}")
        if self.texts:
            seen.append(f"가린 글자 {len(self.texts)}건을 {self.texts_read}개 프레임 전체에서 판독")
        if not self.references and not self.texts:
            seen.append("대조할 얼굴 · 글자가 없음")
        return " · ".join(seen)
