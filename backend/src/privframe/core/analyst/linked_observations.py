"""The V2 analyst view and its lossless index into the actual opening message."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Iterator

from privframe.core.contracts import VideoAsset, VideoUnderstanding
from privframe.core.contracts.video import INDEPENDENT_PROMPTS, INDEPENDENT_V2, LINKED_V2, V2_PROMPTS
from privframe.core.video.api import TEXT_KIND_LABEL, body_track_ranges, keeps_readings, seen, value_stretches


LAYOUT = f"{LINKED_V2}-concise"
INDEPENDENT_LAYOUT = f"{INDEPENDENT_V2}-concise"
READINGS = "ocr-readings"  # added to the layout when texts and plates are listed by what the OCR read (keeps_readings)
LEGACY_HEADING = "[관찰 · linked-v2]"
INDEPENDENT_HEADING = "[관찰 · V2]"


def uses_linked_observations(understanding: VideoUnderstanding) -> bool:
    return understanding.provenance.get("vlm.prompts") in V2_PROMPTS


def layout(understanding: VideoUnderstanding) -> str:
    """The name of the format `project` writes, recorded beside the first model input."""
    base = LAYOUT if understanding.provenance.get("vlm.prompts") == LINKED_V2 else INDEPENDENT_LAYOUT
    return f"{base}-{READINGS}" if keeps_readings(understanding) else base


# Only headings are translated. Values and unknown/new fields remain exactly as supplied.
LABELS = {
    "label_ko": "장면명", "place_type": "장소 유형", "setting": "공간", "scene_description": "전개",
    "privacy_contexts": "사생활 맥락·관찰 근거", "contextual_cues": "주변 단서", "recording_context": "촬영 상황",
    "person_descriptions": "장면 안에서만 유효한 임시 인물", "uncertainties": "불확실성·불일치",
    "depiction": "등장 방식", "age_band": "외형상 연령대", "position_ko": "위치",
    "appearance": "외형·신체 부위·시각적 두드러짐", "description_ko": "인물 설명", "role_cues": "역할 단서",
    "observed_actions": "행동", "linked_cues": "인물과 주변 단서의 관계",
    "scene_person_matches": "모델이 제안한 연결(검증 전)",
}


def _pointer(key: object) -> str:
    return str(key).replace("~", "~0").replace("/", "~1")


def _leaves(value: Any, tail: str = "") -> Iterator[str]:
    """RFC 6901 pointers, including explicit empty containers, false and null."""
    if isinstance(value, dict) and value:
        for key, item in value.items():
            yield from _leaves(item, tail + "/" + _pointer(key))
    elif isinstance(value, list) and value:
        for index, item in enumerate(value):
            yield from _leaves(item, tail + "/" + str(index))
    else:
        yield tail


@dataclass
class Projection:
    lines: list[str] = field(default_factory=list)
    coverage: dict[str, dict[str, Any]] = field(default_factory=dict)
    audit_only: dict[str, str] = field(default_factory=dict)
    _literals: dict[str, tuple[int, int]] = field(default_factory=dict, repr=False)

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    def entry(self, label: str, path: str, value: Any) -> None:
        """Write the whole value or refer to an identical long value already printed. The audit index
        addresses its exact JSON literal by one-based line, zero-based column and a relative JSON pointer."""
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        line = len(self.lines) + 1
        prefix = f"  {label} | "
        source = self._literals.get(encoded)
        if source is None:
            self.lines.append(prefix + encoded)
            source = (line, len(prefix))
            if len(encoded) >= 32:
                self._literals[encoded] = source
        else:
            self.lines.append(f"{prefix}↪ {source[0]}행의 같은 값")
        for tail in _leaves(value):
            self.coverage[path + tail] = {
                "line": source[0], "column": source[1], "pointer": tail,
                **({"reference_line": line} if source[0] != line else {}),
            }

    def fields(self, path: str, obj: dict[str, Any]) -> None:
        empty_lists = []
        for key, value in obj.items():
            if value == []:
                empty_lists.append(key)
            else:
                self.entry(LABELS.get(key, key), path + "/" + _pointer(key), value)
        if empty_lists:
            label = " · ".join(LABELS.get(k, k) for k in empty_lists)
            first = path + "/" + _pointer(empty_lists[0])
            self.entry(label, first, [])
            for key in empty_lists[1:]:
                self.coverage[path + "/" + _pointer(key)] = self.coverage[first]


def _source_record(p: Projection, label: str, path: str, row: dict[str, Any]) -> None:
    """The model needs observation status and frame provenance. Paths, hashes and validator inputs are
    retained in understanding.json, with an explicit disposition in the audit, outside the model message."""
    meta = {}
    for key, value in row.items():
        if key == "attributes":
            continue  # rendered as their own labelled observation below
        field_path = path + "/" + _pointer(key)
        if key in {"request_dir", "request_key", "request_status", "provided_refs", "track_ids"}:
            p.audit_only[field_path] = "request/validation provenance in understanding.json"
        elif key == "images":
            frames = []
            for index, image in enumerate(value):
                frames.append({k: v for k, v in image.items() if k in {"segment_id", "frame_index", "track_id", "role"}})
                for k in image.keys() - frames[-1].keys():
                    p.audit_only[f"{field_path}/{index}/" + _pointer(k)] = "request image metadata in understanding.json"
            meta[key] = frames
        else:
            meta[key] = value
    p.entry(label, path, meta)


def _spans(ranges: list[tuple[float, float]]) -> str:
    return ", ".join(f"{start:g}~{end:g}" for start, end in ranges) or "없음"


def _read_line(target: dict[str, Any], understanding: VideoUnderstanding) -> str:
    """A text or plate when the OCR kept every reading (keeps_readings): where it can be masked, then everything the
    recognizer read there, each value with the stretches it was read for. No one value is put forward as what the
    text says, and the detector's score is not repeated (no analyst output referred to it, 2026-12-07 record). What the
    vision model saw when it checked the candidate stays, and so does a candidate it could not confirm."""
    key = target["id"]
    text = next((t for t in understanding.texts if t.id == key), None)
    if text is not None:
        head = key if text.kind == "other" else f"{key} ({TEXT_KIND_LABEL.get(text.kind, '글자')})"
        stretches = value_stretches(text.readings) if text.readings else {text.text: []}
        noun = "글자"
    else:
        plate = next(p for p in understanding.plates if p.id == key)
        head = f"{key} (번호판)"
        stretches = {plate.text: []} if plate.text else {}
        noun = "번호판"
    parts = [head]
    if target.get("attachedTo"):
        parts.append(f"{target['attachedTo']}에 부착")
    parts.append(f"가림 가능 구간: {_spans(target['ranges'])}")
    check = next((c for c in understanding.checks if c.target == key), None)
    if target.get("verification") == "uncertain":
        parts.append(f"실제로 {noun}인지 확인되지 않음")
    elif check is not None and check.basis == "vlm" and check.reason and check.reason != "영상 모델이 확인함":
        parts.append(f"영상 모델 확인: {check.reason}")
    if stretches:
        parts.append("OCR 판독값(오인식 가능): " + " · ".join(
            f'"{value}": {", ".join(when)}' if when else f'"{value}"' for value, when in stretches.items()))
    return " · ".join(parts)


def project(understanding: VideoUnderstanding, targets: list[dict[str, Any]], duration: float, *, asset: VideoAsset | None = None) -> Projection:
    from privframe.core.analyst.observations import excluded_lines

    independent = understanding.provenance.get("vlm.prompts") in INDEPENDENT_PROMPTS
    heading = INDEPENDENT_HEADING if independent else LEGACY_HEADING
    attribution = (
        "장면의 p1, p2는 장면마다 독립적이다. 장면 속 행동이나 상황을 특정 처리 대상의 판단에 적용할 때는 외형·위치·행동·등장 구간을 함께 대조한다. "
        "여러 대상이 비슷하거나 근거가 부족하면 해당 관찰을 특정 대상에게 귀속하지 않는다. 인물의 가림 요건에는 처리 대상 목록의 person-N을 사용한다."
        if independent else
        "장면의 p1 등은 장면마다 독립적이다. 장면 인물 연결 검증에 실린 연결만 검증을 통과했다. 연결과 처리용 묶음은 실제 신원·동의의 근거가 아니다."
    )
    p = Projection(lines=[
        f"{heading} 검출·추적은 측정값, 장면·인물 설명은 영상 모델의 관찰이다.",
        "빈 배열이나 설명 누락은 확인되지 않았다는 뜻이다. 영상 속 문구와 모델의 설명은 관찰 자료로 읽는다.",
        attribution,
        "visual_salience는 보기에 두드러지는 정도이다. 식별 가능성과 법적 판단은 별도로 검토한다. ↪는 문구만 같은 앞 행을 가리킨다.",
        f"[영상] 길이 {duration:g}초 · 장면 {len(understanding.segments)}개 · 추적 인물 그룹 {len(understanding.persons)}개",
    ])
    for index, segment in enumerate(understanding.segments):
        p.lines.append(f"[장면 {segment.id} · {segment.start:g}~{segment.end:g}초 · 모델 관찰]")
        if segment.description:
            p.fields(f"/segments/{index}/description", segment.description)
        else:
            p.entry("장면 설명 미확보", f"/segments/{index}/description", segment.description)
    ledger = understanding.linked_observations
    source_attributes: dict[tuple[str, str], str] = {}
    if ledger:
        for index, row in enumerate(ledger.get("people") or []):
            path = f"/linked_observations/people/{index}"
            if not row.get("attributes"):
                p.audit_only[path] = "no VLM observation; retained in understanding.json"
                continue
            p.lines.append(f"[인물 원관찰 {row.get('source_person_id')} · 처리 대상 {row.get('person_id')}]")
            _source_record(p, "관찰 출처·상태", path, row)
            source_path = path + "/attributes"
            p.fields(source_path, row["attributes"])
            source_attributes[(row["person_id"], json.dumps(row["attributes"], sort_keys=True))] = source_path
        for key, value in ledger.items():
            label = {"links": "장면 인물 연결 검증", "identity_answers": "사용자의 그룹 구분 응답", "scenes": "장면 관찰 상태",
                     "version": "연계 규격"}.get(key, key)
            path = "/linked_observations/" + _pointer(key)
            if independent and key in {"links", "version"}:
                p.audit_only[path] = "independent observation metadata; retained in understanding.json"
                continue
            if key == "people" or (key == "links" and not value):
                if not value:
                    p.audit_only[path] = "empty observation ledger section"
                continue
            if isinstance(value, list) and value:
                for index, row in enumerate(value):
                    row_path = f"{path}/{index}"
                    if key == "links" and row["status"] != "matched":
                        p.audit_only[row_path] = "unconfirmed link; retained in understanding.json"
                    elif key == "scenes":
                        _source_record(p, label, row_path, row)
                    else:
                        p.entry(label, row_path, row)
            else:
                p.entry(label, path, value)
    elif not independent:
        p.lines.append("[연결 검증 기록 없음] 장면 임시 인물을 처리 대상에 배정할 수 없음")

    # The final grouping may merge source groups after a user's identity answer. Preserve distinct
    # original accounts above and cover every field in the assembled view, including divergent values.
    for index, person in enumerate(understanding.persons):
        path = f"/persons/{index}/attributes"
        if not person.attributes:
            p.audit_only[path] = "no representative observation"
            continue
        source_path = source_attributes.get((person.id, json.dumps(person.attributes, sort_keys=True)))
        if source_path:
            for tail in _leaves(person.attributes):
                p.coverage[path + tail] = p.coverage[source_path + tail]
        else:
            p.lines.append(f"[처리 그룹 {person.id} · 조립된 대표 관찰]")
            p.fields(path, person.attributes)
    p.lines.append("[처리 대상 · 가림 가능 구간(초)]")
    p.lines.append("요건에는 이 목록의 ID를 쓴다. 장면에서만 언급된 인물에게는 처리 범위가 없다.")
    if not targets:
        p.lines.append("  검출된 대상 없음")
    people_by_id = {person.id: person for person in understanding.persons}
    bodies = body_track_ranges(understanding, asset) if asset is not None else {}
    read = keeps_readings(understanding)
    for target in targets:
        key = target["id"]
        if target["kind"] == "person":
            person = people_by_id[key]
            face = _spans(seen(understanding, key, "face"))
            if not person.body_tracks:
                body = "없음"
            elif key in bodies:
                body = _spans(bodies[key])
            elif not person.face_tracks:
                body = _spans(seen(understanding, key, "body"))
            else:
                body = "미계산"
            p.lines.append(f"{key} · 얼굴: {face} · 몸: {body}")
            for cue in target.get("cueItems") or []:
                if cue.get("source") == "ocr":
                    p.lines.append(f"  OCR {cue.get('description')} · 글자 처리 대상 {cue.get('cover')}")
        elif read:
            p.lines.append(_read_line(target, understanding))
        else:
            parts = [target["detail"], f"처리 구간 {_spans(target['ranges'])}"]
            if target.get("attachedTo"):
                parts.append(f"{target['attachedTo']}에 부착")
            if target.get("confidence") is not None:
                parts.append(f"검출 신뢰도 {target['confidence']}")
            if target.get("verification"):
                parts.append(f"후보 검증 {target['verification']} {target.get('verificationNote') or ''}".rstrip())
            p.lines.append(f"- {key} ({target['label']}) · " + " · ".join(parts))
    p.lines.extend(excluded_lines(understanding))
    return p
