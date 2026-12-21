"""Shared video data. Field names, defaults and wire serialization are compatibility contracts."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from privframe.core.contracts.common import Box, Contract, Model, QuestionOption, Range, TargetKind, TrackKind


# Persisted vlm.prompts values carried in VideoUnderstanding.provenance.
LINKED_V2 = "linked-v2"
INDEPENDENT_V2 = "independent-v2"
# independent-v2 with the person shown only in crops, each with a red box around them (no whole frame); the scene
# and everything after the descriptions are the same as independent-v2 (experiments/vlm-person-input B3, ADR-0025)
INDEPENDENT_V2_BOXED_CROPS = "independent-v2-boxed-crops"
# independent-v2-boxed-crops with the user's field revision of 2026-12-09: the same images, the scene without
# privacy_contexts, the person without description_ko and appearance kinds, five writing criteria rewritten
INDEPENDENT_V3_BOXED_CROPS = "independent-v3-boxed-crops"
BOXED_CROPS_PROMPTS = frozenset({INDEPENDENT_V2_BOXED_CROPS, INDEPENDENT_V3_BOXED_CROPS})
INDEPENDENT_PROMPTS = frozenset({INDEPENDENT_V2, *BOXED_CROPS_PROMPTS})
V2_PROMPTS = frozenset({LINKED_V2, *INDEPENDENT_PROMPTS})


class VideoMeta(Model):
    """What ffprobe says about the preserved original (design §6.2)."""

    path: str
    filename: str
    sha256: str
    size_bytes: int
    container: str
    duration_s: float
    frame_count: int
    width: int  # coded size
    height: int
    display_width: int  # upright size after rotation
    display_height: int
    rotation: int = 0  # degrees clockwise needed to display upright (0 · 90 · 180 · 270)
    codec: str
    profile: str = ""
    level: int = 0
    pix_fmt: str = ""
    bit_depth: int = 8
    color: dict[str, str] = Field(default_factory=dict)
    time_base: tuple[int, int]
    avg_frame_rate: str = ""
    vfr: bool = False
    audio: str = "없음"
    stream_count: int = 1
    first_pts: int = 0


class Proxy(Model):
    """Analysis-only copy: same frame count and timestamps, upright, scaled down (design §6.2)."""

    path: str
    width: int
    height: int
    scale: float  # proxy pixels per original display pixel
    frame_count: int
    pts_identical: bool


class VideoAsset(Model):
    meta: VideoMeta
    proxy: Proxy
    pts_path: str  # JSON list of the original frame pts, index = frame number

    def to_original(self, box: Box) -> Box:
        s = 1.0 / self.proxy.scale
        return (box[0] * s, box[1] * s, box[2] * s, box[3] * s)


class TrackPoint(Model):
    f: int  # original frame index
    t: float
    box: Box
    score: float = 1.0


class Track(Model):
    id: str
    kind: TrackKind
    segment: str = ""
    points: list[TrackPoint]
    text: str | None = None  # recognized text of a text track
    quality: float = 1.0
    observed_only: bool = Field(default=False, exclude_if=lambda value: not value)  # ambiguous shared server ID: no padding or interpolation
    frame_limits: tuple[int, int] | None = Field(default=None, exclude_if=lambda value: value is None)  # frames between this ID's known collisions

    @property
    def start(self) -> float:
        return self.points[0].t

    @property
    def end(self) -> float:
        return self.points[-1].t


class PersonGroup(Model):
    id: str
    face_tracks: list[str] = Field(default_factory=list)
    body_tracks: list[str] = Field(default_factory=list)
    # filled by describe_persons (VLM) and by cue propagation from attached text
    attributes: dict[str, Any] = Field(default_factory=dict)
    cues: list[str] = Field(default_factory=list)
    prominence: float = 0.0
    # Groups joined into this one (person consolidation): the tracks of each, face and body. Redaction is worked out
    # per part and added up, so joining never bridges the gap between parts. Empty when nothing was joined.
    parts: list[list[str]] = Field(default_factory=list, exclude_if=lambda value: not value)


class TextValue(Model):
    """One value a text showed, as read: readings in a row that read the same (normalised) give one value."""

    text: str  # the most confident of those readings, as the recognizer gave it
    start: float
    end: float
    count: int
    confidence: float  # their mean recognizer score


class TextItem(Model):
    id: str
    text: str
    kind: Literal["nametag", "sign", "caption", "document", "screen", "other"] = "other"
    tracks: list[str] = Field(default_factory=list)
    attached_person: str | None = None
    confidence: float = 0.0
    # Every value the text showed, in time order, when it showed more than one (a speed display, a clock, or OCR
    # noise). `text` stays the best supported reading. Empty, and absent from the stored file, when it read one way.
    readings: list[TextValue] = Field(default_factory=list, exclude_if=lambda value: not value)


class Plate(Model):
    id: str
    tracks: list[str] = Field(default_factory=list)
    text: str | None = None
    # A fused outline is used by the preview, inspection and renderer. The source IDs above remain auditable.
    outline: list[Track] = Field(default_factory=list, exclude_if=lambda value: not value)


class CandidateCheck(Model):
    """How one licence plate or text candidate was checked before the analysis (core/video/analysis/text_plate/candidates.py,
    part perception.candidate_check). Only whether the detection is visually what it was taken for: whether it
    is personal, and whether it is covered, is the analyst's call."""

    kind: Literal["plate", "text"]
    status: Literal["kept", "uncertain", "excluded"]
    basis: Literal["reading", "vlm", "failed"]  # what decided it: the detectors' own evidence, the vision model, a failed look
    reason: str = ""
    target: str | None = None  # the target it became; None when it was left out
    sources: list[str] = Field(default_factory=list)  # the candidates it was made of, as they were numbered without the check
    tracks: list[str] = Field(default_factory=list)  # every track it was made of (the detection record)
    start: float = 0.0
    end: float = 0.0
    text: str | None = None  # what OCR read in it
    verdict: str | None = None  # the vision model's answer: yes · no · unclear
    confidence: float | None = None


class SegmentInfo(Model):
    id: str
    start: float
    end: float
    start_frame: int
    end_frame: int  # inclusive
    keyframes: list[int] = Field(default_factory=list)
    label: str = ""
    # scene description from the VLM: place_type, setting, activity, people_count, minors_present,
    # sensitivity_flags, camera_awareness, visible_text_summary, summary_ko, confidence
    description: dict[str, Any] = Field(default_factory=dict)


class IdentityAmbiguity(Model):
    """Two person groups the grouping step could not confidently merge or separate (design §5.7 await_identity)."""

    id: str
    a: str
    b: str
    similarity: float
    at_a: float
    at_b: float
    # The two face tracks the question came from, kept when person consolidation ran: an answer "same" about a joined
    # person then joins just the parts holding them, as it would have without the joining. None otherwise.
    tracks: tuple[str, str] | None = Field(default=None, exclude_if=lambda value: value is None)


class VideoUnderstanding(Model):
    """Structured output of the perceive subgraph (design §7.2)."""

    segments: list[SegmentInfo] = Field(default_factory=list)
    tracks: list[Track] = Field(default_factory=list)
    persons: list[PersonGroup] = Field(default_factory=list)
    texts: list[TextItem] = Field(default_factory=list)
    plates: list[Plate] = Field(default_factory=list)
    ambiguities: list[IdentityAmbiguity] = Field(default_factory=list)
    summary_ko: str = ""
    provenance: dict[str, str] = Field(default_factory=dict)
    sample_interval: float = 1 / 12  # seconds between the analysis samples the tracks were made from
    # "<target id>:<scope>" → the time ranges redacting that part of the target covers (geometry.visible_ranges).
    # Derived from the tracks once, so that the plan, the review screen and the renderer agree on every frame.
    visible: dict[str, list[Range]] = Field(default_factory=dict)
    # the plate and text candidates as checked before the analysis; empty when the check is off
    checks: list[CandidateCheck] = Field(default_factory=list)
    # Scene-local claims, their source-person observations and the current identity resolution.
    # Older cases keep their original serialized contract.
    linked_observations: dict[str, Any] | None = Field(default=None, exclude_if=lambda value: value is None)

    def track(self, track_id: str) -> Track | None:
        return next((t for t in self.tracks if t.id == track_id), None)

    def tracks_for(self, target_id: str, scope: str) -> list[Track]:
        """The tracks a decision on `target_id` with `scope` redacts."""
        ids: list[str] = []
        for person in self.persons:
            if person.id == target_id:
                # redacting the body includes the face: where the body was not detected, the face still is covered
                ids = [*person.body_tracks, *person.face_tracks] if scope == "body" else person.face_tracks
        for text in self.texts:
            if text.id == target_id:
                ids = text.tracks
        for plate in self.plates:
            if plate.id == target_id:
                if plate.outline:
                    return plate.outline
                ids = plate.tracks
        wanted = set(ids)
        return [t for t in self.tracks if t.id in wanted]

    def parts_for(self, target_id: str, scope: str) -> list[list[Track]]:
        """`tracks_for`, split into the parts a joined person was made of, or the fragments a text line was joined
        from (one list when nothing was joined)."""
        tracks = self.tracks_for(target_id, scope)
        if len(tracks) > 1 and any(t.id == target_id for t in self.texts):
            return [[t] for t in tracks]  # a line joined from fragments: each covered where it was read, no bridge between
        person = next((p for p in self.persons if p.id == target_id), None)
        if person is None or not person.parts:
            return [tracks] if tracks else []
        out = []
        for part in person.parts:
            ids = set(part)
            if chosen := [t for t in tracks if t.id in ids]:
                out.append(chosen)
        return out


class Target(Contract):
    id: str
    kind: TargetKind
    label: str
    detail: str
    ranges: list[Range]
    cues: list[str] = Field(default_factory=list)
    attached_to: str | None = None
    tracks: list[str] = Field(default_factory=list)
    personal: bool = True
    # what the second vision instructions add (vlm.prompts = cues-v1); all of it is the model's estimate
    cue_items: list[dict[str, Any]] = Field(default_factory=list)  # {kind, description, distinctive, source, cover}
    role_cues: list[str] = Field(default_factory=list)
    depiction: str | None = None  # present · printed_or_screen · unclear
    position: str | None = None
    confidence: float | None = None  # how sure the detector is, for a plate or a recognised text
    # the candidate check (perception.candidate_check): "uncertain" when the vision model could not confirm the detection
    verification: str | None = None
    verification_note: str | None = None
    # a text line whose value changed: every value it showed, in time order (TextItem.readings); absent otherwise
    values: list[TextValue] = Field(default_factory=list, exclude_if=lambda value: not value)


class IdentityCandidate(Contract):
    label: str
    at: float
    target: str
    note: str


class IdentityQuestion(Contract):
    id: str
    prompt: str
    detail: str
    candidates: list[IdentityCandidate]
    options: list[QuestionOption]
    status: Literal["pending", "answered"] = "pending"
    answer: str | None = None


class VerificationRow(Contract):
    check: str
    original: str
    output: str
    verdict: Literal["pass", "warn", "fail", "info"]  # warn: completes with a warning (design 41)
    note: str | None = None
