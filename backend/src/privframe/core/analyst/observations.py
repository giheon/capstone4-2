"""The analyst's measured views of structured video observations."""
from __future__ import annotations

from typing import Any

from privframe.core.analyst import prompts
from privframe.core.analyst.linked_observations import project, uses_linked_observations
from privframe.core.contracts import VideoAsset, VideoUnderstanding
from privframe.core.video.api import CUE_KIND, seen, timecode


def _ranges_text(ranges: list[tuple[float, float]]) -> str:
    return ", ".join(f"{timecode(a)}–{timecode(b)}" for a, b in ranges) or "구간 없음"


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


VERIFIED = {"kept": "", "uncertain": "검출이 맞는지 불확실"}


CANDIDATE_KIND = {"plate": "번호판", "text": "글자"}


DISTINCTIVE = {"yes": "예", "no": "아니오", "unsure": "불확실"}


DEPICTION = {"present": "그 자리에 있는 사람", "printed_or_screen": "인쇄물 · 화면 속에 찍힌 사람", "unclear": "그 자리에 있는 사람인지 불확실"}


def observation_text(understanding: VideoUnderstanding, targets: list[dict[str, Any]], duration: float, *, asset: VideoAsset | None = None) -> str:
    """The observation summary the agents read. Plain text, with the ids they must use."""
    if uses_linked_observations(understanding):
        return project(understanding, targets, duration, asset=asset).text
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


def observation_text_v1(understanding: VideoUnderstanding, targets: list[dict[str, Any]], duration: float, *, asset: VideoAsset | None = None) -> str:
    """The observation as the casework structure reads it (design 25 §25.4.2): what was measured apart from what a
    vision model estimated, every person's cues with their source and the way each can be covered, and how sure
    the detectors were, so that the reader knows what to look at again before relying on it."""
    if uses_linked_observations(understanding):
        return project(understanding, targets, duration, asset=asset).text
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


def observation_text_m1(understanding: VideoUnderstanding, targets: list[dict[str, Any]], duration: float, *, asset: VideoAsset | None = None) -> str:
    """The observation as rules m1 read it (design 35 appendix B.5): what observation_text_v1 says, in the same
    order, under the names the confirmed prompt gives these things (관찰 정보 · 대상 정보 · 등장 구간 · 식별 가능
    단서 · 처리 가능 범위) and with every time in seconds, the unit the analyst writes its ranges in. One thing v1
    says is left out because the confirmed layout has no place for it: which text target covers a cue that is a
    recognised text (the text target's own line says whom it is attached to)."""
    if uses_linked_observations(understanding):
        return project(understanding, targets, duration, asset=asset).text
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
