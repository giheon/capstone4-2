"""Views of a VideoUnderstanding for the rest of the case: redaction targets, the text the agents read,
and the identity confirmation question (design §7.2 · §5.7). What was observed is read from here by whoever
needs it; it is not copied into the case's facts, which hold only what the user answered."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from privframe.core.contracts import (
    IdentityCandidate,
    IdentityQuestion,
    QuestionOption,
    Target,
    VideoAsset,
    VideoUnderstanding,
    merge_ranges,
)
from privframe.core.infra.util import write_atomic
from privframe.core.video.geometry import Timeline, cover_parts, seen, visible_ranges
from privframe.core.video.io import load_times

AGE_LABEL = {"child": "아동으로 보임", "teen": "청소년으로 보임", "adult": "성인으로 보임", "senior": "노년으로 보임"}

TEXT_KIND_LABEL = {"nametag": "명찰", "sign": "간판", "caption": "자막", "document": "문서", "screen": "화면", "other": "글자"}

# OCR candidates that keep every reading (catalog option `readings: true`, analysis/text_plate/ocr.py). Only with them
# is a text's single value everything it was read as, so only then does the analyst's list show texts by their readings
# (analyst.linked_observations). tests/video/test_text_line_candidates.py keeps this set equal to the catalog.
READING_OCR = frozenset({"rapidocr-spatial-adaptive-readings"})


def keeps_readings(understanding: VideoUnderstanding) -> bool:
    return understanding.provenance.get("perception.ocr") in READING_OCR

def save(understanding: VideoUnderstanding, path: Path) -> None:
    """Replace the file rather than write into it: a forked case may share it with the case it came from."""
    write_atomic(path, understanding.model_dump_json())

def load(path: str | Path) -> VideoUnderstanding:
    return VideoUnderstanding.model_validate_json(Path(path).read_text(encoding="utf-8"))

def timeline(asset: VideoAsset, understanding: VideoUnderstanding) -> Timeline:
    """The original's frame times with this analysis' sampling interval and scene cuts."""
    return Timeline.build(load_times(asset), asset.meta.duration_s, understanding.sample_interval, [(s.start_frame, s.end_frame) for s in understanding.segments])

def with_coverage(understanding: VideoUnderstanding, asset: VideoAsset) -> VideoUnderstanding:
    """Fill in `visible` (which frames redacting each target covers). Call after the tracks or the grouping change."""
    understanding.visible = visible_ranges(understanding, timeline(asset, understanding))
    return understanding


def body_track_ranges(understanding: VideoUnderstanding, asset: VideoAsset) -> dict[str, list[tuple[float, float]]]:
    """Body box coverage on the rendering timeline, without the face tracks used by the body action."""
    clock = timeline(asset, understanding)
    by_id = {track.id: track for track in understanding.tracks}

    def bodies(person) -> list[list]:  # per joined part (one list when nothing was joined)
        parts = [set(part) for part in person.parts] or [set(person.body_tracks)]
        return [chosen for part in parts if (chosen := [by_id[tid] for tid in person.body_tracks if tid in by_id and tid in part])]

    return {
        person.id: clock.ranges(cover_parts(bodies(person), clock))
        for person in understanding.persons if person.body_tracks
    }

def timecode(seconds: float) -> str:
    return f"{int(seconds // 60):02d}:{seconds % 60:04.1f}"

def person_number(person_id: str) -> str:
    return person_id.rsplit("-", 1)[-1]

def value_stretches(values: list[Any]) -> dict[str, list[str]]:
    """Every value a text was recognised as, in the order first recognised, each with every stretch of time it was
    read for (first to last reading of a run; a gap between pieces is never inside one, candidates.merge_texts).
    Nothing is left out or summarised: a value read once among many (a name on a board of notices) may be the one
    that matters. They are what the recognizer read, not checked. Times in seconds, written as the line's 처리 구간
    (analyst.linked_observations); a value read once has one time."""
    stretches: dict[str, list[str]] = {}
    for v in sorted(values, key=lambda v: (v.start, v.end)):
        stretches.setdefault(v.text, []).append(f"{v.start:g}" + (f"~{v.end:g}" if v.end > v.start else ""))
    return stretches


def values_text(values: list[Any]) -> str:
    """The values of `value_stretches` as the target's detail adds them. Empty when it read one way."""
    if not values:
        return ""
    stretches = value_stretches(values)
    shown = "; ".join(f'"{text}" {", ".join(when)}' for text, when in stretches.items())
    return f" · 인식된 값 {len(stretches)}개(문자 인식 결과로 오인식이 포함될 수 있음, 처음 인식된 순): {shown}"


def build_targets(understanding: VideoUnderstanding) -> list[Target]:
    """Everything a decision can act on: each person, each recognised text, each licence plate. A plate or text
    the candidate check (analysis/text_plate/candidates.py) could not confirm carries `verification="uncertain"`."""
    targets: list[Target] = []
    checked = {c.target: c for c in understanding.checks if c.target}
    for person in understanding.persons:
        tracks = [t for t in understanding.tracks if t.id in set(person.face_tracks) | set(person.body_tracks)]
        attributes = person.attributes or {}
        details = [d for d in [AGE_LABEL.get(str(attributes.get("age_band", ""))), attributes.get("description_ko")] if d]
        if not person.face_tracks:
            details.append("얼굴은 검출되지 않음")
        cues = [*person.cues, *[str(c) for c in attributes.get("identifiability_cues") or []]]
        items = cue_items(person, understanding)
        if items:  # the second instructions: only what may stand out is listed as a cue, the rest stays in the items
            cues = [*person.cues, *[f"{CUE_KIND.get(i['kind'], '그 밖')}: {i['description']}" if i["kind"] else i["description"]
                                    for i in items if i["source"] == "vlm" and i["distinctive"] != "no"]]
        targets.append(
            Target(
                id=person.id,
                kind="person",
                label=f"인물 {person_number(person.id)}",
                detail=" · ".join(details) or "인물",
                ranges=merge_ranges([*seen(understanding, person.id, "face"), *seen(understanding, person.id, "body")]),
                cues=cues,
                tracks=[t.id for t in tracks],
                personal=True,
                cue_items=items,
                role_cues=[str(c) for c in attributes.get("role_cues") or []] if items or attributes.get("depiction") else [],
                depiction=attributes.get("depiction"),
                position=attributes.get("position_ko"),
            )
        )
    for text in understanding.texts:
        tracks = [t for t in understanding.tracks if t.id in set(text.tracks)]
        attached = text.attached_person
        targets.append(
            Target(
                id=text.id,
                kind="text",
                label=f'{TEXT_KIND_LABEL.get(text.kind, "글자")} "{text.text}"',
                detail=(f"인물 {person_number(attached)}에 붙은 글자" if attached else "화면 속 글자") + f" · 인식 신뢰도 {text.confidence:.2f}" + values_text(text.readings),
                confidence=round(text.confidence, 2),
                ranges=seen(understanding, text.id, "text"),
                cues=[],
                attached_to=attached,
                tracks=[t.id for t in tracks],
                personal=attached is not None or text.kind in ("nametag", "caption"),
                values=list(text.readings),
                **_verification(checked.get(text.id)),
            )
        )
    for plate in understanding.plates:
        tracks = [t for t in understanding.tracks if t.id in set(plate.tracks)]
        uncertain = bool(plate.outline and checked.get(plate.id) and checked[plate.id].status == "uncertain")
        targets.append(
            Target(
                id=plate.id,
                kind="plate",
                label=("번호판 여부 확인 " if uncertain else "번호판 ") + plate.id.rsplit("-", 1)[-1],
                detail=("번호판 후보" if uncertain else "차량 번호판") + (f' "{plate.text}"' if plate.text else ""),
                confidence=_mean_score([t for t in tracks if t.kind == "plate"] or tracks),
                ranges=seen(understanding, plate.id, "plate"),
                tracks=[t.id for t in tracks],
                personal=True,
                **_verification(checked.get(plate.id)),
            )
        )
    return targets

def _verification(check: Any) -> dict[str, Any]:
    if check is None:
        return {}
    return {"verification": check.status, "verification_note": check.reason or None}

CUE_KIND = {"hair": "머리", "clothing": "옷", "belonging": "소지품", "mark": "몸의 표시", "text": "글자", "build": "체형", "other": "그 밖"}

def _mean_score(tracks: list[Any]) -> float | None:
    scores = [p.score for t in tracks for p in t.points]
    return round(sum(scores) / len(scores), 2) if scores else None

def cue_items(person: Any, understanding: VideoUnderstanding) -> list[dict[str, Any]]:
    """A person's appearance cues from the second vision instructions, each with where it comes from and how it
    can be covered: a recognised text by its own text target, anything else only by covering the whole body
    (there is no way to cover a tattoo or a bag alone), nothing when the person has no body track."""
    appearance = (person.attributes or {}).get("appearance")
    if not isinstance(appearance, list):
        return []
    body = "body" if person.body_tracks else "none"
    items = []
    for cue in appearance:
        if not isinstance(cue, dict) or not str(cue.get("description") or "").strip():
            continue
        # V3 answers have no kind (vlm.prompts independent-v3-boxed-crops): the item keeps an empty one, not "other"
        item = {"kind": str(cue.get("kind") or "other") if "kind" in cue else "", "description": str(cue["description"]).strip(),
                "distinctive": str(cue.get("distinctive") or "unsure"), "source": "vlm", "cover": body}
        if understanding.linked_observations is not None:
            # Visual prominence is not an estimate of identifiability.
            item.update(body_region=cue.get("body_region", ""), visual_salience=cue.get("visual_salience", "unclear"))
        items.append(item)
    for text in understanding.texts:
        if text.attached_person == person.id:
            items.append({"kind": "text", "description": f'"{text.text}"', "distinctive": "unsure", "source": "ocr", "cover": text.id})
    return items

def identity_question(understanding: VideoUnderstanding) -> IdentityQuestion | None:
    """Ask about the first pair of person groups the grouping step could not decide (one question at a time)."""
    if not understanding.ambiguities:
        return None
    item = understanding.ambiguities[0]
    number_a, number_b = person_number(item.a), person_number(item.b)
    return IdentityQuestion(
        id=item.id,
        prompt=f"{timecode(item.at_a)}의 인물 {number_a}과(와) {timecode(item.at_b)}의 인물 {number_b}은(는) 같은 사람인가요?",
        detail=f"얼굴이 비슷하지만 확신할 수 없습니다 (유사도 {item.similarity:.2f}). 같은 사람이면 한 사람으로 묶어 같은 처리를 적용합니다.",
        candidates=[
            IdentityCandidate(label=f"인물 {number_a}", at=round(item.at_a, 2), target=item.a, note="첫 번째 후보"),
            IdentityCandidate(label=f"인물 {number_b}", at=round(item.at_b, 2), target=item.b, note="두 번째 후보"),
        ],
        options=[
            QuestionOption(value="same", label="같은 사람", detail="한 사람으로 묶습니다"),
            QuestionOption(value="different", label="다른 사람", detail="따로 판단합니다"),
            QuestionOption(value="unknown", label="모르겠음", detail="보수적으로 같은 사람처럼 처리합니다"),
        ],
    )

def perception_summary(understanding: VideoUnderstanding) -> dict[str, int]:
    return {"scenes": len(understanding.segments), "people": len(understanding.persons), "plates": len(understanding.plates), "texts": len(understanding.texts), "tracks": len(understanding.tracks)}
