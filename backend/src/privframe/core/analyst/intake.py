"""The people check before the analysis (part analyst.intake; design 21 §12.6, ADR-0019).

Two measurements in a row (design 21 §12.4 · §12.5) put most wrong runs down to the questions the analyst wrote,
not to what it searched: several people asked about in one answer ("did all five agree?"), identity and consent in
one question, an evaluation asked for instead of a fact, a conclusion drawn from the purpose alone. So the two facts
every decision about a person rests on are asked by code, in a fixed form, before the analysis:

    who is this person?                                   one row per person, on one card
    did this person agree to what you are doing with it?  one row per person, on a second card

Who is asked: the people present. A person the vision model took for a face on a poster or a screen is not asked
(the analyst still sees them and decides); a person it did not describe is not asked. When more than ASK_ALL are
present, a model picks the main people from the scene descriptions, the people's descriptions and the measured
values; a person it cannot place is asked. A person not asked keeps no answer, which the analysis treats as unknown.

The answers are facts (ADR-0017): one row, one question, one fact under `person-N.identity` or `person-N.consent`.
They are not legal conclusions: whether the consent covers this use, and whether something else allows it, is the
analyst's to decide from the authorities it reads. Nothing about the law is written here.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from privframe.core.analyst.linked_observations import uses_linked_observations
from privframe.core.infra.runtime import CaseContext
from privframe.core.infra.util import write_json
from privframe.core.contracts import Question, QuestionOption, VideoAsset, VideoUnderstanding, merge_ranges
from privframe.core.video.api import seen

ASK_ALL = 4  # this many people present or fewer: everyone is asked, no model call
MAX_ROWS = 6  # people on one card at most

# what the user is asked: facts the user knows, in words a user uses (no legal terms)
IDENTITY_PROMPT = "이 사람은 누구인가요?"
IDENTITY_NOTE = "누구인지"
IDENTITY_BASIS = "분석 전에 화면 속 사람마다 확인합니다. 누구인지에 따라 따져야 할 것이 달라집니다."
IDENTITY = (
    ("uploader", "올리는 본인"),
    ("filming_side", "촬영한 쪽 사람 (직원 · 동료 · 가족)"),
    ("recipient", "영상을 받을 사람 · 영상을 요청한 사람"),
    ("visitor", "함께 찍힌 손님 · 방문객"),
    # found missing in the R03 pilot (2026-11-21): partner-company staff at a meeting fitted no option and became "unknown"
    ("other_known", "다른 회사 · 기관 사람이나 그 밖에 아는 사람 (협력사 · 거래처 · 지인)"),
    ("stranger", "모르는 사람"),
)
CONSENT_PROMPT = "이번에 하려는 이 영상의 이용에 이 사람이 동의했나요?"
CONSENT_NOTE = "이번 이용에 대한 동의"
CONSENT_BASIS = "동의했는지는 사용자만 아는 사실입니다. 그 동의로 무엇을 가릴지는 분석에서 근거로 판단합니다."
CONSENT = (
    ("given", "받음"),
    ("not_given", "받지 않음"),
    ("refused", "거부함 · 철회함"),
    ("not_applicable", "해당 없음 (올리는 본인)"),
)
GROUPS = ("intake.identity", "intake.consent")

WHY_NOT = {"printed": "포스터 · 화면 속 사람으로 보임", "undescribed": "영상 모델의 설명이 없는 덜 두드러진 사람", "passerby": "행인으로 봄", "over": f"한 카드에 {MAX_ROWS}명까지"}
DEPICTION = {"present": "그 자리에 있는 사람", "unclear": "그 자리에 있는 사람인지 불확실", None: "설명에 표시 없음"}


class Pick(BaseModel):
    id: str = Field(description="person-N")
    role: Literal["main", "passerby", "unsure"]
    reason: str = Field(description="한 줄 이유")


class Picks(BaseModel):
    people: list[Pick]


def people(understanding: VideoUnderstanding, asset: VideoAsset) -> list[dict[str, Any]]:
    """Every person on screen, most prominent first, with what deciding whom to ask reads: the vision model's
    description (an estimate) and values measured from the tracks."""
    duration = max(asset.meta.duration_s, 0.001)
    height = max(asset.meta.display_height, 1)
    out = []
    ledger = understanding.linked_observations or {}
    for person in sorted(understanding.persons, key=lambda p: -p.prominence):
        face, body = seen(understanding, person.id, "face"), seen(understanding, person.id, "body")
        shown = merge_ranges([*face, *body])
        if not shown:
            continue  # never on screen: nothing to ask about
        own = set(person.face_tracks) | set(person.body_tracks)
        faces = [t for t in understanding.tracks if t.id in set(person.face_tracks)]
        a = person.attributes or {}
        out.append({
            "id": person.id, "described": bool(a), "depiction": a.get("depiction"), "description": a.get("description_ko"),
            "position": a.get("position_ko"), "roleCues": [str(c) for c in a.get("role_cues") or []],
            "shown": round(sum(b - s for s, b in shown) / duration, 3), "faceSeconds": round(sum(b - s for s, b in face), 1),
            "maxFace": round(max((p.box[3] for t in faces for p in t.points), default=0.0) / height, 3),
            "segments": len({t.segment for t in understanding.tracks if t.id in own}), "first": round(shown[0][0], 2),
        })  # fmt: skip
        if uses_linked_observations(understanding):
            sources = [row for row in ledger.get("people") or [] if row.get("person_id") == person.id]
            profile = out[-1]
            profile["observed_actions"] = a.get("observed_actions") or []
            profile["uncertainties"] = a.get("uncertainties") or []
            if any(row.get("identity_uncertain") for row in sources):
                profile["skip_reason"] = "동일인 여부가 확인되지 않은 처리 그룹으로, 원 인물들의 신원·동의를 한 답으로 기록할 수 없음"
            elif not a:
                profile["skip_reason"] = ("영상 모델의 인물 설명 실패" if any(row.get("status") == "failed" for row in sources)
                                          else "인물 설명 없음")
            else:
                depictions = {(row.get("attributes") or {}).get("depiction") for row in sources}
                if "present" in depictions:
                    profile["depiction"] = "present"
                elif len(depictions) > 1 and not depictions <= {"printed", "screen", "illustration"}:
                    profile["depiction"] = "unclear"
    return out


def askable(found: list[dict[str, Any]], *, linked: bool = False) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(people who may be asked, the rest with the reason). Not asked: a face the vision model took for one on a
    poster or a screen, a person it did not describe."""
    ask, others = [], []
    representations = {"printed": "인쇄물에 나타난 인물", "screen": "화면에 나타난 인물", "illustration": "그림 속 인물"}
    for person in found:
        if linked and person.get("skip_reason"):
            others.append({"target": person["id"], "reason": person["skip_reason"]})
        elif person["depiction"] == "printed_or_screen":
            others.append({"target": person["id"], "reason": WHY_NOT["printed"]})
        elif linked and person["depiction"] in representations:
            others.append({"target": person["id"], "reason": representations[person["depiction"]]})
        elif not person["described"]:
            others.append({"target": person["id"], "reason": WHY_NOT["undescribed"]})
        else:
            ask.append(person)
    return ask, others


def _scene_lines(understanding: VideoUnderstanding) -> str:
    rows = []
    for segment in understanding.segments:
        d = segment.description or {}
        if uses_linked_observations(understanding):
            fields = [d.get("setting"), d.get("scene_description"), d.get("recording_context")]
            if d.get("uncertainties"):
                fields.append("불확실한 부분: " + " · ".join(d["uncertainties"]))
            rows.append(f"- {segment.id} {segment.start:.1f}~{segment.end:.1f}초: " + " · ".join(x for x in fields if x))
            continue
        rows.append(f"- {segment.id} {segment.start:.1f}~{segment.end:.1f}초 \"{segment.label}\": " + " · ".join(str(x) for x in (d.get("setting"), d.get("activity"), d.get("summary_ko")) if x))
    return "\n".join(rows) or "- 장면 설명 없음"


def _person_lines(ask: list[dict[str, Any]], *, linked: bool = False) -> str:
    rows = []
    for p in ask:
        measured = f"화면에 나온 시간 {p['shown'] * 100:.0f}% · 나온 장면 {p['segments']}개 · 얼굴이 보인 시간 {p['faceSeconds']:.1f}초 · 가장 크게 보인 얼굴 높이 화면의 {p['maxFace'] * 100:.0f}%"
        depiction = DEPICTION.get(p["depiction"], DEPICTION[None])
        if linked and p["depiction"] == "reflection":
            depiction = "반사된 모습(현장에 있는지는 불확실)"
        estimate = " · ".join(x for x in (depiction, p["description"], p["position"], ("역할 단서: " + ", ".join(p["roleCues"])) if p["roleCues"] else "") if x)
        if linked:
            for label, key in (("행동", "observed_actions"), ("불확실한 부분", "uncertainties")):
                if p.get(key):
                    estimate += f" · {label}: " + " · ".join(p[key])
        rows.append(f"- {p['id']}\n    측정: {measured}\n    추정: {estimate}")
    return "\n".join(rows)


def select(understanding: VideoUnderstanding, ask: list[dict[str, Any]], services: Any, *, case_context: CaseContext | None = None) -> tuple[list[str], list[dict[str, Any]], dict[str, Any]]:
    """(whom to ask, in order of prominence; the rest with the reason; how it was decided). A model is asked only
    when more than ASK_ALL people may be asked; a person it cannot place is asked, and when the call fails the most
    prominent are asked."""
    if len(ask) <= ASK_ALL:
        return [p["id"] for p in ask], [], {"how": "all"}
    from langchain_core.messages import HumanMessage

    from privframe.core.analyst.prompts import INTAKE_SELECT_PROMPT
    from privframe.core.infra.runtime import ModelCallError, call_json

    text = INTAKE_SELECT_PROMPT.format(scenes=_scene_lines(understanding), people=_person_lines(ask, linked=uses_linked_observations(understanding)))
    first = HumanMessage(text)
    try:
        picks = call_json(services, "llm.analyst", Picks, [first], node="intake", agent="intake", payload={"people": [p["id"] for p in ask]}, max_tokens=1500)
        role = {p.id: p for p in picks.people}
        how: dict[str, Any] = {"how": "model", "picks": [p.model_dump() for p in picks.people]}
    except ModelCallError as error:
        role, how = {}, {"how": "fallback", "error": str(error)[:200]}
    if case_context is not None and uses_linked_observations(understanding):
        part = services.part("llm.analyst").candidate
        write_json(case_context.workdir / "analyst" / "intake-model-input.json", {
            "case_id": case_context.case_id, "node": "intake", "capture_point": "structured_call_input",
            "model": part.id, "adapter": part.adapter, "model_ref": part.ref,
            "human_content": first.content, "human_text": str(first.text), "schema": Picks.model_json_schema(), "result": how,
        })
    chosen, others = [], []
    for p in ask:
        pick = role.get(p["id"])
        if pick is not None and pick.role == "passerby":
            others.append({"target": p["id"], "reason": f"{WHY_NOT['passerby']}: {pick.reason}"})
        else:
            chosen.append(p["id"])  # main, unsure, or not answered for: asked
    for extra in chosen[MAX_ROWS:]:
        others.append({"target": extra, "reason": WHY_NOT["over"]})
    return chosen[:MAX_ROWS], others, how


def questions(chosen: list[str], found: list[dict[str, Any]], start: int) -> list[Question]:
    """The two cards: who each person is, then whether each agreed to this use. Numbered after the questions the
    case already has; round 0, so the analyst's own first batch is still its first."""
    first = {p["id"]: p["first"] for p in found}
    out: list[Question] = []
    for group, key, prompt, note, basis, options in (
        (GROUPS[0], "identity", IDENTITY_PROMPT, IDENTITY_NOTE, IDENTITY_BASIS, IDENTITY),
        (GROUPS[1], "consent", CONSENT_PROMPT, CONSENT_NOTE, CONSENT_BASIS, CONSENT),
    ):
        for person in chosen:
            out.append(
                Question(
                    id=f"Q{start + len(out) + 1}", fact_key=f"{person}.{key}", round=0, prompt=prompt, note=note,
                    options=[QuestionOption(value=v, label=label) for v, label in options], basis=basis,
                    targets=[person], frame_at=first.get(person), group=group,
                )  # fmt: skip
            )
    return out


def prepare(understanding: VideoUnderstanding, asset: VideoAsset, services: Any, start: int, *, case_context: CaseContext | None = None) -> dict[str, Any]:
    """Everything the people check asks and shows: the questions (wire), and for the screen whom it asks and why
    the others are not asked."""
    found = people(understanding, asset)
    ask, others = askable(found, linked=uses_linked_observations(understanding))
    chosen, passed, how = select(understanding, ask, services, case_context=case_context)
    asked = questions(chosen, found, start)
    return {"questions": [q.wire() for q in asked], "detail": {"asked": chosen, "others": [*passed, *others], **how}}


def skipped_note(understanding: VideoUnderstanding, state: dict[str, Any]) -> str:
    """Keep reasons for unasked cards visible even when no one could be asked."""
    if not uses_linked_observations(understanding):
        return ""
    others = ((state.get("intake") or {}).get("detail") or {}).get("others") or []
    if not others:
        return ""
    return "\n\n[신원·동의 카드를 묻지 않은 대상]\n" + "\n".join(f"- {row['target']} · {row['reason']}" for row in others)


def is_intake(question: dict[str, Any]) -> bool:
    return question.get("group") in GROUPS
