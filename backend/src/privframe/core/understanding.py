"""Views of a VideoUnderstanding for the rest of the case: redaction targets, the text the agents read,
and the identity confirmation question (design §7.2 · §5.7). What was observed is read from here by whoever
needs it; it is not copied into the case's facts, which hold only what the user answered."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from . import prompts
from .util import write_atomic
from .domain import IdentityCandidate, IdentityQuestion, QuestionOption, Target, VideoAsset, VideoUnderstanding, merge_ranges
from .geometry import Timeline, seen, visible_ranges
from .video import load_times

AGE_LABEL = {"child": "아동으로 보임", "teen": "청소년으로 보임", "adult": "성인으로 보임", "senior": "노년으로 보임"}
TEXT_KIND_LABEL = {"nametag": "명찰", "sign": "간판", "caption": "자막", "document": "문서", "screen": "화면", "other": "글자"}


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


def timecode(seconds: float) -> str:
    return f"{int(seconds // 60):02d}:{seconds % 60:04.1f}"


def _ranges_text(ranges: list[tuple[float, float]]) -> str:
    return ", ".join(f"{timecode(a)}–{timecode(b)}" for a, b in ranges) or "구간 없음"


def person_number(person_id: str) -> str:
    return person_id.rsplit("-", 1)[-1]


def build_targets(understanding: VideoUnderstanding) -> list[Target]:
    """Everything a decision can act on: each person, each recognised text, each licence plate. A plate or text
    the candidate check (core/perception/candidates.py) could not confirm carries `verification="uncertain"`."""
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
            cues = [*person.cues, *[f"{CUE_KIND.get(i['kind'], '그 밖')}: {i['description']}" for i in items if i["source"] == "vlm" and i["distinctive"] != "no"]]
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
                detail=(f"인물 {person_number(attached)}에 붙은 글자" if attached else "화면 속 글자") + f" · 인식 신뢰도 {text.confidence:.2f}",
                confidence=round(text.confidence, 2),
                ranges=seen(understanding, text.id, "text"),
                cues=[],
                attached_to=attached,
                tracks=[t.id for t in tracks],
                personal=attached is not None or text.kind in ("nametag", "caption"),
                **_verification(checked.get(text.id)),
            )
        )
    for plate in understanding.plates:
        tracks = [t for t in understanding.tracks if t.id in set(plate.tracks)]
        targets.append(
            Target(
                id=plate.id,
                kind="plate",
                label=f"번호판 {plate.id.rsplit('-', 1)[-1]}",
                detail="차량 번호판" + (f' "{plate.text}"' if plate.text else ""),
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


VERIFIED = {"kept": "", "uncertain": "검출이 맞는지 불확실"}
CANDIDATE_KIND = {"plate": "번호판", "text": "글자"}


def _verified(target: dict[str, Any]) -> str:
    """What the candidate check said about a plate or text, for the observation text: only when it is in doubt."""
    if target.get("verification") != "uncertain":
        return ""
    note = target.get("verificationNote")
    return f" · {VERIFIED['uncertain']}" + (f"({note})" if note else "")


def excluded_lines(understanding: VideoUnderstanding) -> list[str]:
    """The candidates the check left out, with the reason: the analyst sees what was detected and why it is not a
    target (it cannot be used in a requirement). Empty when nothing was checked or nothing left out."""
    gone = [c for c in understanding.checks if c.status == "excluded"]
    if not gone:
        return []
    lines = ["[제외한 후보] 검출됐지만 영상 모델이 아니라고 본 것. 대상이 아니므로 요건에 쓸 수 없다"]
    for check in gone:
        reading = f' 읽힌 글자 "{check.text}"' if check.text else ""
        lines.append(f"- {CANDIDATE_KIND[check.kind]} 후보 {timecode(check.start)}–{timecode(check.end)}{reading}: {check.reason}")
    return lines


CUE_KIND = {"hair": "머리", "clothing": "옷", "belonging": "소지품", "mark": "몸의 표시", "text": "글자", "build": "체형", "other": "그 밖"}
DISTINCTIVE = {"yes": "예", "no": "아니오", "unsure": "불확실"}
DEPICTION = {"present": "그 자리에 있는 사람", "printed_or_screen": "인쇄물 · 화면 속에 찍힌 사람", "unclear": "그 자리에 있는 사람인지 불확실"}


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
    items = [{"kind": str(a.get("kind") or "other"), "description": str(a.get("description") or "").strip(), "distinctive": str(a.get("distinctive") or "unsure"), "source": "vlm", "cover": body} for a in appearance if isinstance(a, dict) and str(a.get("description") or "").strip()]
    for text in understanding.texts:
        if text.attached_person == person.id:
            items.append({"kind": "text", "description": f'"{text.text}"', "distinctive": "unsure", "source": "ocr", "cover": text.id})
    return items


def observation_text_v1(understanding: VideoUnderstanding, targets: list[dict[str, Any]], duration: float) -> str:
    """The observation as the casework structure reads it (design 25 §25.4.2): what was measured apart from what a
    vision model estimated, every person's cues with their source and the way each can be covered, and how sure
    the detectors were, so that the reader knows what to look at again before relying on it."""
    lines = ["[관찰] 측정 = 검출 · 추적 결과, 추정 = 영상 모델의 설명. 둘 다 틀릴 수 있다."]
    lines.append(f"[영상] 길이 {timecode(duration)} · 장면 {len(understanding.segments)}개 · 인물 {len(understanding.persons)}명 · 글자 {len(understanding.texts)}곳 · 번호판 {len(understanding.plates)}개")
    lines.append("[장면] (추정)")
    for segment in understanding.segments:
        d = segment.description or {}
        if not d:
            lines.append(f"- {segment.id} {timecode(segment.start)}–{timecode(segment.end)}: 장면 설명 없음")
            continue
        flags = ", ".join(d.get("sensitivity_flags") or []) or "없음"
        minors = {True: "있음", False: "없음"}.get(d.get("minors_present"), "판단 불가")
        lines.append(
            f"- {segment.id} {timecode(segment.start)}–{timecode(segment.end)} \"{segment.label or d.get('label_ko', '')}\": 장소 {d.get('place_type', '?')} · {d.get('setting', '')} · 활동: {d.get('activity', '')} · "
            f"사람 {d.get('people_count', '?')}명 · 미성년자 {minors} · 민감 맥락 {flags} · 촬영을 아는지 {d.get('camera_awareness', 'unknown')} · 글자: {d.get('visible_text_summary') or '없음'}"
        )
    lines.append("[대상] (요건과 질문에는 아래 ID를 쓴다)")
    for target in targets:
        kind = target.get("kind")
        if kind == "person":
            face, body = seen(understanding, target["id"], "face"), seen(understanding, target["id"], "body")
            lines.append(f"- {target['id']} ({target['label']})")
            lines.append(f"    측정: 얼굴이 보이는 구간 {_ranges_text(face) if face else '없음'} · 몸이 보이는 구간 {_ranges_text(body) if body else '없음'}")
            estimate = [DEPICTION.get(str(target.get("depiction")), ""), target.get("detail") or "", target.get("position") or ""]
            lines.append("    추정: " + " · ".join(x for x in estimate if x))
            items = target.get("cueItems") or []
            if items:
                lines.append("    겉모습 단서: " + " · ".join(f"{CUE_KIND.get(i['kind'], '그 밖')} {i['description']}(눈에 띔: {DISTINCTIVE.get(i['distinctive'], '불확실')}{', 가리는 방법: ' + i['cover'] if i['cover'] not in ('body', 'none') else ''})" for i in items))
            elif target.get("cues"):
                lines.append("    겉모습 단서: " + ", ".join(target["cues"]))
            if target.get("roleCues"):
                lines.append("    역할 단서: " + ", ".join(target["roleCues"]))
            cover = [name for name, has in (("얼굴", bool(face)), ("몸 전체", bool(body))) if has]
            lines.append("    가릴 수 있는 방법: " + (" · ".join(cover) if cover else "없음(추적된 영역이 없다)"))
        else:
            attached = f" · {target['attachedTo']}에 부착" if target.get("attachedTo") else ""
            sure = f" · 검출 신뢰도 {target['confidence']:.2f}" if kind == "plate" and target.get("confidence") is not None else ""
            lines.append(f"- {target['id']} ({target['label']}): {target['detail']}{attached}{sure}{_verified(target)} · 보이는 구간 {_ranges_text(target['ranges'])} · 가릴 수 있는 방법: 이 대상")
    if not targets:
        lines.append("- 검출된 대상이 없습니다.")
    lines += excluded_lines(understanding)
    return "\n".join(lines)


def observation_text_m1(understanding: VideoUnderstanding, targets: list[dict[str, Any]], duration: float) -> str:
    """The observation as rules m1 read it (design 35 appendix B.5): what observation_text_v1 says, in the same
    order, under the names the confirmed prompt gives these things (관찰 정보 · 대상 정보 · 등장 구간 · 식별 가능
    단서 · 처리 가능 범위) and with every time in seconds, the unit the analyst writes its ranges in. One thing v1
    says is left out because the confirmed layout has no place for it: which text target covers a cue that is a
    recognised text (the text target's own line says whom it is attached to)."""
    o = prompts.M1_OBSERVATION

    def spans(ranges: list[tuple[float, float]]) -> str:
        return ", ".join(f"{a:.1f}~{b:.1f}초" for a, b in ranges) or "없음"

    lines = [o["head"], o["video"].format(length=f"{duration:.1f}", scenes=len(understanding.segments), persons=len(understanding.persons), texts=len(understanding.texts), plates=len(understanding.plates)), o["scenes"]]
    for segment in understanding.segments:
        d = segment.description or {}
        if not d:
            lines.append(f"- {segment.id} {segment.start:.1f}~{segment.end:.1f}초: 장면 설명 없음")
            continue
        lines.append(o["scene"].format(
            id=segment.id, start=f"{segment.start:.1f}", end=f"{segment.end:.1f}", label=segment.label or d.get("label_ko", ""), place=f"{d.get('place_type', '?')} · {d.get('setting', '')}", activity=d.get("activity", ""),
            people=d.get("people_count", "?"), minors={True: "있음", False: "없음"}.get(d.get("minors_present"), "판단 불가"), flags=", ".join(d.get("sensitivity_flags") or []) or "없음",
            awareness=d.get("camera_awareness", "unknown"), text=d.get("visible_text_summary") or "없음",
        ))  # fmt: skip
    lines.append(o["targets"])
    for target in targets:
        kind = target.get("kind")
        if kind == "person":
            face, body = seen(understanding, target["id"], "face"), seen(understanding, target["id"], "body")
            lines.append(o["person"].format(id=target["id"], label=target["label"]))
            lines.append(o["person_spans"].format(face=spans(face), body=spans(body)))
            look = [prompts.M1_DEPICTION.get(str(target.get("depiction")), ""), target.get("detail") or "", target.get("position") or ""]
            if any(look):
                lines.append(o["person_look"].format(look=" · ".join(x for x in look if x)))
            items = target.get("cueItems") or []
            if items:
                lines.append(o["person_cues"].format(cues=" · ".join(o["cue"].format(kind=CUE_KIND.get(i["kind"], "그 밖"), description=i["description"], distinctive=DISTINCTIVE.get(i["distinctive"], "불확실")) for i in items)))
            elif target.get("cues"):
                lines.append(o["person_cues"].format(cues=", ".join(target["cues"])))
            if target.get("roleCues"):
                lines.append(o["person_roles"].format(roles=", ".join(target["roleCues"])))
            lines.append(o["person_scopes"].format(scopes=" · ".join(prompts.M1_SCOPES[scope] for scope, has in (("face", bool(face)), ("body", bool(body))) if has) or prompts.M1_NO_SCOPE))
        else:
            said = [target["detail"]]
            if target.get("attachedTo"):
                said.append(o["attached"].format(person=target["attachedTo"]))
            if kind == "plate" and target.get("confidence") is not None:
                said.append(o["confidence"].format(confidence=target["confidence"]))
            said[-1] += _verified(target)
            lines.append(o["other"].format(id=target["id"], label=target["label"], detail=" · ".join(said), spans=spans(target["ranges"]), scope=prompts.M1_SCOPES[kind] if target["ranges"] else prompts.M1_NO_SCOPE))
    if not targets:
        lines.append("- 검출된 대상 없음.")
    gone = [c for c in understanding.checks if c.status == "excluded"]
    if gone:
        lines.append(o["excluded"])
        for check in gone:
            lines.append(o["candidate"].format(kind=CANDIDATE_KIND[check.kind], start=f"{check.start:.1f}", end=f"{check.end:.1f}", text=f'읽힌 글자 "{check.text}"' if check.text else "", reason=check.reason).replace("초 :", "초:"))
    return "\n".join(lines)


def observation_text(understanding: VideoUnderstanding, targets: list[dict[str, Any]], duration: float) -> str:
    """The observation summary the agents read. Plain text, with the ids they must use."""
    lines = [f"[영상] 길이 {timecode(duration)} · 장면 {len(understanding.segments)}개 · 인물 {len(understanding.persons)}명 · 글자 {len(understanding.texts)}곳 · 번호판 {len(understanding.plates)}개"]
    lines.append("[장면]")
    for segment in understanding.segments:
        d = segment.description or {}
        if d:
            flags = ", ".join(d.get("sensitivity_flags") or []) or "없음"
            minors = {True: "있음", False: "없음"}.get(d.get("minors_present"), "판단 불가")
            lines.append(
                f"- {segment.id} {timecode(segment.start)}–{timecode(segment.end)} \"{segment.label or d.get('label_ko', '')}\": 장소 {d.get('place_type', '?')} · {d.get('setting', '')} · 활동: {d.get('activity', '')} · "
                f"사람 {d.get('people_count', '?')}명 · 미성년자 {minors} · 민감 맥락 {flags} · 카메라 인지 {d.get('camera_awareness', 'unknown')} · 글자: {d.get('visible_text_summary') or '없음'} (신뢰도 {float(d.get('confidence') or 0):.2f})"
            )
        else:
            lines.append(f"- {segment.id} {timecode(segment.start)}–{timecode(segment.end)}: 장면 설명 없음")
    lines.append("[대상] (요건과 질문에는 아래 ID를 쓴다)")
    for target in targets:
        cues = f" · 식별 단서: {', '.join(target['cues'])}" if target.get("cues") else ""
        attached = f" · {target['attachedTo']}에 부착" if target.get("attachedTo") else ""
        shown = f"보이는 구간 {_ranges_text(target['ranges'])}"
        if target.get("kind") == "person":  # one person, two parts that can be covered: say when each is on screen
            face, body = seen(understanding, target["id"], "face"), seen(understanding, target["id"], "body")
            shown = f"얼굴이 보이는 구간 {_ranges_text(face) if face else '없음'} · 몸이 보이는 구간 {_ranges_text(body) if body else '없음'}"
        lines.append(f"- {target['id']} ({target['label']}): {target['detail']}{attached}{_verified(target)} · {shown}{cues}")
    if not targets:
        lines.append("- 검출된 대상이 없습니다.")
    lines += excluded_lines(understanding)
    return "\n".join(lines)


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

