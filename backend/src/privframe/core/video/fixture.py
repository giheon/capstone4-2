"""Deterministic perception and output-check stand-ins for offline runs."""
from __future__ import annotations

from typing import Any

from privframe.core.contracts import (
    IdentityAmbiguity,
    PersonGroup,
    SegmentInfo,
    TextItem,
    Track,
    TrackPoint,
    VideoAsset,
    VideoUnderstanding,
)
from privframe.core.video.io import sample_indices


class ScriptedChecker:
    """An output checker that reports the leaks it was given (core/verify.py's Checker)."""

    def __init__(self, leaks: list[Any]):
        self.leaks = leaks

    def scan(self, frame: int, small: Any, scale: float, full: Any, regions: Any) -> None:
        return None

    def summary(self) -> str:
        return "고정 응답 검사"


class VideoFixture:
    """Deterministic video adapters, shared by offline cases and domain tests."""

    def __init__(self, *, ambiguity: bool = False, leak_rounds: int = 0):
        self.ambiguity = ambiguity
        self.leak_rounds = leak_rounds

    def scene(self, segment: SegmentInfo) -> dict[str, Any]:
        return {"label_ko": "예시 장면", "place_type": "cafe", "setting": "카페 안 (고정 응답)", "activity": "인터뷰", "people_count": 1, "minors_present": False, "sensitivity_flags": [], "camera_awareness": "aware", "visible_text_summary": "명찰", "summary_ko": "한 사람이 카메라를 보고 이야기한다.", "confidence": 0.9}

    def person(self, person: PersonGroup) -> dict[str, Any]:
        return {"age_band": "adult", "role_cues": ["명찰"], "identifiability_cues": [], "description_ko": "성인 한 명 (고정 응답)", "confidence": 0.9}

    def inspect(self, question: str) -> dict[str, Any]:
        return {"answer": "고정 응답: 확인할 수 없습니다.", "verdict": "unclear", "confidence": 0.5}

    def check(self, kind: str) -> dict[str, Any]:
        """The candidate check (core/video/analysis/text_plate/candidates.py): the fixture's plate or text is what it was taken for."""
        return {"observed": "고정 응답: 상자 안에 있습니다.", "verdict": "yes", "confidence": 0.9}

    def checker(self, round_number: int, decisions: list[Any], width: int, height: int) -> ScriptedChecker | None:
        """The output check of a fixture run: nothing to report, unless the fixture was told to find a leak
        (a face of the first redacted decision at the top-left corner of frame 0) in the first rounds."""
        if round_number >= self.leak_rounds:
            return None
        from privframe.core.video.output.verify import Leak

        redacted = next((d for d in decisions if d.method == "mosaic"), None)
        if redacted is None:
            return None
        return ScriptedChecker([Leak(0, redacted.id, (width * 0.02, height * 0.02, width * 0.1, height * 0.1), f"{redacted.target_label} 얼굴 (고정 응답)", (0, 0))])

    def tracks(self, asset: VideoAsset, times: list[float]) -> tuple[list[SegmentInfo], list[Track]]:
        """One scene and one person: a face in the upper middle and a body box around it, for the whole video."""
        last = len(times) - 1
        frames = sample_indices(times, 6.0)
        keyframes = sorted({frames[round(i * (len(frames) - 1) / 3)] for i in range(4)}) if frames else [0]
        segment = SegmentInfo(id="S1", start=times[0], end=times[-1], start_frame=0, end_frame=last, keyframes=keyframes)
        width, height = asset.meta.display_width, asset.meta.display_height
        face = (width * 0.40, height * 0.18, width * 0.20, height * 0.28)
        body = (width * 0.28, height * 0.12, width * 0.44, height * 0.84)
        tracks = [
            Track(id="T1", kind="face", segment="S1", points=[TrackPoint(f=f, t=times[f], box=face, score=0.99) for f in frames]),
            Track(id="T2", kind="person", segment="S1", points=[TrackPoint(f=f, t=times[f], box=body, score=0.99) for f in frames]),
        ]
        if self.ambiguity and len(frames) >= 4:
            half = len(frames) // 2
            tracks[0].points = tracks[0].points[:half]
            tracks.append(Track(id="T3", kind="face", segment="S1", points=[TrackPoint(f=f, t=times[f], box=face, score=0.9) for f in frames[half:]]))
        return [segment], tracks

    def persons(self, tracks: list[Track]) -> tuple[list[PersonGroup], list[IdentityAmbiguity]]:
        faces = [t for t in tracks if t.kind == "face"]
        bodies = [t.id for t in tracks if t.kind == "person"]
        persons = [PersonGroup(id="person-1", face_tracks=[faces[0].id], body_tracks=bodies, prominence=1.0)]
        ambiguities = []
        if len(faces) > 1:
            persons.append(PersonGroup(id="person-2", face_tracks=[faces[1].id], prominence=0.5))
            ambiguities.append(IdentityAmbiguity(id="amb-1", a="person-1", b="person-2", similarity=0.3, at_a=faces[0].start, at_b=faces[1].start))
        return persons, ambiguities

    def texts(self, asset: VideoAsset, times: list[float]) -> tuple[list[Track], list[TextItem]]:
        frames = sample_indices(times, 6.0)  # as dense as the other tracks, so the whole stretch is redacted
        if frames and frames[-1] != len(times) - 1:
            frames.append(len(times) - 1)
        width, height = asset.meta.display_width, asset.meta.display_height
        box = (width * 0.42, height * 0.56, width * 0.16, height * 0.07)
        track = Track(id="X1", kind="text", segment="S1", text="김민지 바리스타", points=[TrackPoint(f=f, t=times[f], box=box, score=0.9) for f in frames])
        return [track], [TextItem(id="text-1", text="김민지 바리스타", kind="nametag", tracks=["X1"], attached_person="person-1", confidence=0.9)]

    def apply_identity(self, understanding: VideoUnderstanding, ambiguity_id: str, answer: str) -> VideoUnderstanding:
        updated = understanding.model_copy(deep=True)
        item = next(a for a in updated.ambiguities if a.id == ambiguity_id)
        updated.ambiguities = [a for a in updated.ambiguities if a.id != ambiguity_id]
        if answer != "different":
            keep = next(p for p in updated.persons if p.id == item.a)
            gone = next(p for p in updated.persons if p.id == item.b)
            keep.face_tracks += gone.face_tracks
            keep.body_tracks += gone.body_tracks
            updated.persons = [p for p in updated.persons if p.id != item.b]
            for text in updated.texts:
                if text.attached_person == item.b:
                    text.attached_person = item.a
        return updated
