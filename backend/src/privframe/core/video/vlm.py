"""Vision-language calls: scene description, person attributes and on-demand visual inspection (design §7.3 · §7.4).

Frames are sent as they are, downscaled (proxy size): nothing is blurred before a model sees them.

Frames are sent outside LangChain so that images never reach LangSmith traces (design §11.4); only token
counts and the parsed answer are reported. Two routes, by the candidate's adapter: OpenRouter (plain HTTP) and
the Anthropic API (its SDK, with the answer constrained to a JSON schema).
"""
from __future__ import annotations

import base64
import json
import time
from pathlib import Path
from typing import Any

import httpx
import numpy as np
from pydantic import ValidationError

from privframe.core.contracts import Box, PersonGroup, SegmentInfo, Track, VideoAsset
from privframe.core.infra.llm import (
    CLAUDE_MAX_TOKENS,
    MissingCredential,
    anthropic_key,
    provider_preferences,
    refusal_fallback,
)
from privframe.core.infra.runtime import BudgetExceeded, ModelCallError, Services, activity
from privframe.core.infra.settings import secret
from privframe.core.video import vlm_v2
from privframe.core.video.vlm_v2_evidence import Evidence
from privframe.core.video.io import VideoError, encode_jpeg, read_frame
from privframe.core.video.prompts import (
    CANDIDATE_CHECK_PROMPT,
    CANDIDATE_WHAT,
    INSPECT_CONTEXT_DEFAULT,
    INSPECT_PROMPT,
    INSPECT_PROMPT_V1,
    PERSON_PROMPT,
    PERSON_PROMPT_V1,
    PERSON_PROMPT_V2,
    SCENE_NOTE_V1,
    SCENE_PROMPT,
    SCENE_PROMPT_V2,
)

OPENROUTER_CHAT = "https://openrouter.ai/api/v1/chat/completions"


# The instructions are in core/prompts.py (§1 장면 · 인물, §2.3 시각 재확인). vlm.prompts picks the set: v0 or
# cues-v1, the second set (design 25 §25.3)
CUES = "cues-v1"


def box_at(track: Track, frame: int, tolerance: int = 6) -> Box | None:
    """The track's box at the sample nearest to `frame`, if one is close enough."""
    best = min(track.points, key=lambda p: abs(p.f - frame), default=None)
    return best.box if best is not None and abs(best.f - frame) <= tolerance else None


class Vision:
    """VLM access for one case."""

    def __init__(self, services: Services, asset: VideoAsset, *, evidence_dir: Path | None = None):
        self.services = services
        self.asset = asset
        selected = services.part("vlm.prompts").candidate.id
        self.linked = selected == vlm_v2.CANDIDATE
        self.cues = selected in (CUES, vlm_v2.CANDIDATE)  # linked-v2 keeps the V1 inspect instructions
        self.evidence_dir = evidence_dir
        self.last_evidence_path: Path | None = None

    def boxed(self, index: int, box: Box) -> np.ndarray:
        """The whole proxy frame with a red box drawn around `box` (original display pixels): where the person stands in the scene."""
        import cv2

        image = self.frame(index).copy()
        scale = self.asset.proxy.scale
        x, y, w, h = (int(round(v * scale)) for v in box)
        cv2.rectangle(image, (x, y), (x + w, y + h), (0, 0, 255), max(2, image.shape[0] // 240))
        return image

    # ---------- frames ----------

    def frame(self, index: int, crop: Box | None = None, source: str = "proxy") -> np.ndarray:
        """A proxy frame as it is, optionally cropped (crop in original display pixels). `source="original"` crops
        the full-resolution frame instead, for things too small to read on the proxy (a distant plate)."""
        image = read_frame(self.asset, index, source)
        scale = self.asset.proxy.scale if source == "proxy" else 1.0
        if crop is not None:
            x, y, w, h = (v * scale for v in crop)
            pad_x, pad_y = w * 0.15, h * 0.15
            x0, y0 = int(max(0, x - pad_x)), int(max(0, y - pad_y))
            x1, y1 = int(min(image.shape[1], x + w + pad_x)), int(min(image.shape[0], y + h + pad_y))
            if x1 - x0 >= 8 and y1 - y0 >= 8:
                image = image[y0:y1, x0:x1]
        return image

    # ---------- calls ----------

    def describe_segment(self, segment: SegmentInfo) -> dict[str, Any]:
        """A scene description, or {} when the model could not give one: the analyst can still look at the
        scene itself with inspect_visual, so one failed description must not end the case."""
        if self.linked:
            return self._linked_description("scene", segment, [], {})
        if self.services.is_fixture("vlm.scene"):
            return self.services.fixture.scene(segment)
        images = [self.frame(index) for index in segment.keyframes[:8]]
        prompt = f"{SCENE_PROMPT}\n{SCENE_NOTE_V1}" if self.cues else SCENE_PROMPT
        try:
            return self._ask("vlm.scene", prompt, images, node="perceive/describe_segments", agent="perceive")
        except ModelCallError as error:
            activity(f"장면 {segment.id}의 설명을 받지 못했습니다. 설명 없이 진행합니다. ({error})", "warn")
            return {}

    def describe_person(self, person: PersonGroup, tracks: list[Track], *,
                        scene_descriptions: dict[str, dict] | None = None) -> dict[str, Any]:
        if self.linked:
            return self._linked_description("person", person, tracks, scene_descriptions or {})
        if self.services.is_fixture("vlm.person"):
            return self.services.fixture.person(person)
        wanted = set(person.body_tracks or person.face_tracks)
        own = [t for t in tracks if t.id in wanted]
        if self.cues:
            return self._describe_person_v1(person, own)
        points = sorted((p for t in own for p in t.points), key=lambda p: -(p.box[2] * p.box[3]))
        picks = points[:1] + points[len(points) // 2 : len(points) // 2 + 1] if len(points) > 1 else points
        images = []
        for point in picks[:2]:
            crop = point.box if person.body_tracks else _around_face(point.box, self.asset)
            images.append(self.frame(point.f, crop))
        if not images:
            return {}
        try:
            return self._ask("vlm.person", PERSON_PROMPT, images, node="perceive/describe_persons", agent="perceive")
        except ModelCallError as error:
            activity(f"{person.id}의 속성 설명을 받지 못했습니다. 설명 없이 진행합니다. ({error})", "warn")
            return {}

    def _linked_description(self, kind, target, tracks, scene_descriptions):
        slot = f"vlm.{kind}"
        schema = slot + ".v2"
        record = Evidence(self.evidence_dir, kind, target.id)
        self.last_evidence_path = record.path
        candidate = self.services.part(slot).candidate
        try:
            if kind == "scene":
                plan = vlm_v2.scene_image_plan(target, self.asset)
                eligible = [target.id]
                node, instructions = "perceive/describe_segments", SCENE_PROMPT_V2
            else:
                plan = vlm_v2.person_image_plan(target, tracks, self.asset)
                own = set(target.body_tracks) | set(target.face_tracks)
                eligible = sorted({t.segment for t in tracks if t.id in own and t.segment and any(p.score > 0 for p in t.points)})
                node, instructions = "perceive/describe_persons", PERSON_PROMPT_V2
            represented = {row["segment_id"] for row in plan}
            related = {key: scene_descriptions[key] for key in sorted(represented) if key in scene_descriptions}
            context = dict(target_id=target.id, images=plan)
            if kind == "person":
                context["scene_descriptions"] = related
            prompt = instructions + "\n\n[이번 입력의 이미지 순서 및 관찰 자료]\n" + vlm_v2.canonical(context)
            images = vlm_v2.materialize(self, plan)
            encoded = [base64.b64encode(encode_jpeg(image, quality=80, max_side=768)).decode("ascii") for image in images]
            record.inputs(prompt=prompt, encoded=encoded, plan=plan, descriptions=related, eligible_segments=eligible,
                          schema=schema, answer_schema=ANSWER_SCHEMAS[schema], model=candidate.ref, adapter=candidate.adapter)
            if not images:
                raise ModelCallError("관찰에 사용할 유효한 직접 검출 이미지가 없습니다." if kind == "person" else "장면 키프레임이 없습니다.")
            if self.services.is_fixture(slot):
                mock = vlm_v2.fixture_answer(schema, self.services.fixture, target)
                result = vlm_v2.ANSWERS[schema].model_validate(mock).model_dump()
                status = "fixture"
            else:
                result = self._ask_encoded(slot, prompt, encoded, node=node, agent="perceive", schema=schema, evidence=record)
                status = "ok"
            record.write("result.json", dict(status=status, result=result))
            return result
        except BudgetExceeded as error:
            record.write("result.json", dict(status="paused", error_type="BudgetExceeded", error=str(error)))
            raise
        except (ModelCallError, VideoError, ValueError, IndexError, OSError) as error:
            record.write("result.json", dict(status="failed", error_type=type(error).__name__, error=str(error)))
            activity(f"{target.id}의 V2 설명을 받지 못했습니다. ({type(error).__name__})", "warn")
            return {}

    def _describe_person_v1(self, person: PersonGroup, own: list[Track]) -> dict[str, Any]:
        """One frame with the person boxed (where they stand, next to what) and up to three crops spread over the
        time they are on screen (a mark seen only at one moment is not missed by two crops of the same moment)."""
        points = sorted((p for t in own for p in t.points), key=lambda p: p.f)
        if not points:
            return {}
        thirds = [points[i * len(points) // 3 : (i + 1) * len(points) // 3] or points for i in range(3)]
        picks = list({p.f: p for p in (max(part, key=lambda p: p.box[2] * p.box[3]) for part in thirds)}.values())
        largest = max(points, key=lambda p: p.box[2] * p.box[3])
        whole = (lambda box: box) if person.body_tracks else (lambda box: _around_face(box, self.asset))
        images = [self.boxed(largest.f, whole(largest.box)), *[self.frame(p.f, whole(p.box)) for p in picks]]
        try:
            return self._ask("vlm.person", PERSON_PROMPT_V1, images, node="perceive/describe_persons", agent="perceive", schema="vlm.person.v1")
        except ModelCallError as error:
            activity(f"{person.id}의 속성 설명을 받지 못했습니다. 설명 없이 진행합니다. ({error})", "warn")
            return {}

    def inspect(self, question: str, *, frames: list[tuple[int, Box | None]], node: str, agent: str, context: str = "") -> dict[str, Any]:
        """`context` says what the pictures are (crops around one target at given times, or whole frames of a span);
        the second instructions put it before the question and ask for what is seen before the verdict."""
        if self.services.is_fixture("vlm.inspect"):
            return self.services.fixture.inspect(question)
        images = [self.frame(index, crop) for index, crop in frames[:4]]
        if not images:
            return {"answer": "볼 수 있는 프레임이 없습니다.", "verdict": "unclear", "confidence": 0.0}
        if self.cues:
            return self._ask("vlm.inspect", INSPECT_PROMPT_V1.format(context=context or INSPECT_CONTEXT_DEFAULT, question=question), images, node=node, agent=agent, schema="vlm.inspect.v1")
        return self._ask("vlm.inspect", INSPECT_PROMPT.format(question=question), images, node=node, agent=agent)

    def check_candidate(self, kind: str, boxed: tuple[int, Box], crops: list[tuple[int, Box]]) -> dict[str, Any]:
        """Whether a licence plate or text the detectors found is really one (core/perception/candidates.py,
        part perception.candidate_check): the whole frame with the candidate boxed, then crops of its surroundings
        at other moments, cut from the original frames. Asked of the vision model of vlm.inspect."""
        if self.services.is_fixture("vlm.inspect"):
            return self.services.fixture.check(kind)
        images = [self.boxed(*boxed), *[self.frame(index, crop, "original") for index, crop in crops]]
        prompt = CANDIDATE_CHECK_PROMPT.format(what=CANDIDATE_WHAT[kind])
        return self._ask("vlm.inspect", prompt, images, node="perceive/check_candidates", agent="perceive", schema="vlm.check")

    def _ask(self, slot: str, prompt: str, images: list[np.ndarray], *, node: str, agent: str, schema: str | None = None) -> dict[str, Any]:
        return self._ask_encoded(slot, prompt, None, node=node, agent=agent, schema=schema, images=images)

    def _ask_encoded(self, slot, prompt, encoded, *, node, agent, schema=None, evidence=None, images=None):
        services = self.services
        part = services.part(slot)
        route = {"openrouter": self._openrouter, "anthropic": self._claude}.get(part.candidate.adapter)
        if route is None:
            raise ModelCallError(f"{part.slot.label}의 '{part.candidate.label}'({part.candidate.adapter}) 어댑터는 아직 구현되지 않았습니다.")
        services.check_budget()
        if encoded is None:
            encoded = [base64.b64encode(encode_jpeg(image, quality=80, max_side=768)).decode() for image in images]
        last_error = ""
        length_limited_replies = 0
        for attempt in range(3):
            if evidence and attempt:
                services.check_budget()
            started = time.perf_counter()
            route_options = {"evidence": evidence} if evidence else {}
            if evidence and part.candidate.adapter == "openrouter" and attempt == 2 and length_limited_replies == 2:
                route_options["max_tokens"] = 16000
            try:
                reply = route(part.candidate.ref or "", schema or slot, prompt, encoded, attempt, **route_options)
            except _Retry as error:
                last_error = str(error)
                if evidence:
                    evidence.attempt(attempt, "provider_error", error=last_error)
                continue
            except ModelCallError as error:
                if evidence:
                    evidence.attempt(attempt, "provider_error", error=str(error))
                raise
            services.charge(node, agent, slot, reply.tokens_in, reply.tokens_out, ms=(time.perf_counter() - started) * 1000, usd=reply.usd)
            if evidence:
                details = dict(text=reply.text, finish=reply.finish, tokens_in=reply.tokens_in, tokens_out=reply.tokens_out, usd=reply.usd)
                if reply.finish in {"refusal", "content_filter"}:
                    evidence.attempt(attempt, "refused", **details)
                    raise ModelCallError("모델이 이 프레임에 대한 응답을 거절했습니다.")
                try:
                    result = vlm_v2.ANSWERS[schema].model_validate_json(reply.text).model_dump()
                except ValidationError as error:
                    if reply.finish == "length":
                        length_limited_replies += 1
                    last_error = f"{schema} 출력 형식 오류 {error.error_count()}건"
                    evidence.attempt(attempt, "invalid_response", **details, validation_errors=error.errors(include_url=False, include_input=False))
                    continue
                evidence.attempt(attempt, "accepted", **details)
                return result
            try:
                start, end = reply.text.find("{"), reply.text.rfind("}")
                parsed = json.loads(reply.text[start : end + 1])
                if isinstance(parsed, dict):
                    return parsed
            except Exception:  # noqa: BLE001
                pass
            last_error = f"JSON으로 읽을 수 없는 응답 (finish_reason={reply.finish}, {len(reply.text)}자)"
        raise ModelCallError(f"{part.candidate.label} 호출 실패 ({attempt + 1}회 시도): {last_error}")

    def _openrouter(self, model: str, slot: str, prompt: str, images: list[str], attempt: int, *, evidence: Evidence | None = None, max_tokens: int | None = None) -> _Reply:
        key = secret(self.services.settings.openrouter_api_key)
        if not key:
            raise ModelCallError("OPENROUTER_API_KEY가 없습니다. 저장소 루트의 .env에 넣으세요.")
        content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        content += [{"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}"}} for data in images]
        body = {
            "model": model,
            "messages": [{"role": "user", "content": content}],
            "response_format": {"type": "json_object"},
            "provider": provider_preferences(self.services.settings),
            # a reasoning VLM can spend a small budget on thinking and return nothing (M3 smoke): low effort, and
            # more room once an attempt ran out of it before the answer
            "reasoning": {"effort": "low"},
            "max_tokens": 1500 if attempt == 0 else 3000,
            "usage": {"include": True},
        }
        if evidence:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": slot.replace(".", "_"),
                    "strict": True,
                    "schema": ANSWER_SCHEMAS[slot],
                },
            }
            body["max_tokens"] = max_tokens or (4000 if attempt == 0 else 8000)
            evidence.request(attempt, endpoint=OPENROUTER_CHAT, body=body)
        try:
            response = httpx.post(OPENROUTER_CHAT, json=body, headers={"Authorization": f"Bearer {key}", "X-Title": "PrivFrame"}, timeout=120)
            if evidence:
                evidence.write(f"response-{attempt + 1:02d}.json", dict(http_status=response.status_code, text=response.text))
            data = response.json()
        except Exception as error:  # noqa: BLE001
            raise _Retry(f"{type(error).__name__}: {error}") from error
        try:
            if response.status_code != 200 or data.get("error"):
                raise _Retry(str((data.get("error") or {}).get("message") or response.status_code))
            usage = data.get("usage") or {}
            choice = (data.get("choices") or [{}])[0]
            return _Reply((choice.get("message") or {}).get("content") or "", str(choice.get("finish_reason")), int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0)), usage.get("cost"))
        except (AttributeError, IndexError, KeyError, TypeError, ValueError) as error:
            if evidence:
                raise _Retry(f"OpenRouter 응답 본문 형식 오류: {type(error).__name__}") from error
            raise

    def _claude(self, model: str, slot: str, prompt: str, images: list[str], attempt: int, *, evidence: Evidence | None = None) -> _Reply:
        import anthropic

        try:
            client = anthropic.Anthropic(api_key=anthropic_key(self.services.settings), timeout=120.0, max_retries=0 if evidence else 2)
        except MissingCredential as error:
            raise ModelCallError(str(error)) from error
        content: list[dict[str, Any]] = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}} for data in images]
        content.append({"type": "text", "text": prompt})
        request: dict[str, Any] = {
            "model": model,
            "max_tokens": CLAUDE_MAX_TOKENS,
            "messages": [{"role": "user", "content": content}],
            # describing what is visible needs little deliberation; the schema makes the answer valid JSON
            "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": ANSWER_SCHEMAS[slot]}},
        }
        extras = refusal_fallback(model)
        if evidence:
            header = {"anthropic-beta": ",".join(extras["betas"])} if extras else {}
            body = {**request, **{k: v for k, v in extras.items() if k != "betas"}}
            evidence.request(attempt, endpoint="anthropic.beta.messages" if extras else "anthropic.messages", body=body, headers=header)
        try:
            # the refusal fallback is a beta field, so requests that carry it go to the beta endpoint
            messages = client.beta.messages if extras else client.messages
            if evidence:
                raw = messages.with_raw_response.create(**request, **extras)
                evidence.http_response(attempt, raw.http_response)
                response = raw.parse()
            else:
                response = messages.create(**request, **extras)
        except (anthropic.BadRequestError, anthropic.AuthenticationError, anthropic.PermissionDeniedError, anthropic.NotFoundError) as error:
            if evidence:
                evidence.http_response(attempt, error.response)
            raise ModelCallError(f"Anthropic API가 요청을 받지 않았습니다: {error.message}") from error
        except anthropic.RateLimitError as error:
            if evidence:
                evidence.http_response(attempt, error.response)
            raise _Retry(f"요청 한도 초과: {error.message}") from error
        except anthropic.APIStatusError as error:
            if evidence:
                evidence.http_response(attempt, error.response)
            raise _Retry(f"Anthropic API 오류 {error.status_code}: {error.message}") from error
        except anthropic.APIConnectionError as error:
            raise _Retry(f"Anthropic API에 연결하지 못했습니다: {error}") from error
        except (anthropic.APIResponseValidationError, ValueError) as error:
            if evidence:
                raise _Retry(f"Anthropic 응답 본문 형식 오류: {type(error).__name__}") from error
            raise
        if response.stop_reason == "refusal" and not evidence:
            raise ModelCallError("모델이 이 프레임에 대한 응답을 거절했습니다.")
        text = next((block.text for block in response.content if block.type == "text"), "")
        usage = response.usage
        tokens_in = (usage.input_tokens or 0) + (usage.cache_read_input_tokens or 0) + (usage.cache_creation_input_tokens or 0)
        return _Reply(text, str(response.stop_reason), tokens_in, usage.output_tokens or 0, None)


class _Retry(Exception):
    """One attempt failed in a way another attempt may not."""


class _Reply:
    __slots__ = ("text", "finish", "tokens_in", "tokens_out", "usd")

    def __init__(self, text: str, finish: str, tokens_in: int, tokens_out: int, usd: float | None):
        self.text, self.finish, self.tokens_in, self.tokens_out, self.usd = text, finish, tokens_in, tokens_out, usd


def _object(**properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


_TEXT, _NUMBER = {"type": "string"}, {"type": "number"}
_TEXTS = {"type": "array", "items": {"type": "string"}}
# The answers the three prompts above ask for, as JSON schemas for routes that can enforce one.
ANSWER_SCHEMAS: dict[str, dict[str, Any]] = {
    **{name: cls.model_json_schema() for name, cls in vlm_v2.ANSWERS.items()},
    "vlm.scene": _object(
        label_ko=_TEXT,
        place_type={"type": "string", "enum": ["cafe", "restaurant", "store", "office", "school", "hospital", "street", "park", "transport", "vehicle", "home", "restroom", "event", "outdoor", "other"]},
        setting=_TEXT,
        activity=_TEXT,
        people_count={"type": "integer"},
        minors_present={"anyOf": [{"type": "boolean"}, {"type": "null"}]},
        sensitivity_flags=_TEXTS,
        camera_awareness={"type": "string", "enum": ["aware", "unaware", "mixed", "unknown"]},
        visible_text_summary=_TEXT,
        summary_ko=_TEXT,
        confidence=_NUMBER,
    ),
    "vlm.person": _object(
        age_band={"type": "string", "enum": ["child", "teen", "adult", "senior", "unknown"]},
        role_cues=_TEXTS,
        identifiability_cues=_TEXTS,
        description_ko=_TEXT,
        confidence=_NUMBER,
    ),
    "vlm.inspect": _object(answer=_TEXT, verdict={"type": "string", "enum": ["yes", "no", "unclear"]}, confidence=_NUMBER),
    "vlm.person.v1": _object(
        depiction={"type": "string", "enum": ["present", "printed_or_screen", "unclear"]},
        age_band={"type": "string", "enum": ["child", "teen", "adult", "senior", "unknown"]},
        position_ko=_TEXT,
        appearance={"type": "array", "items": _object(
            kind={"type": "string", "enum": ["hair", "clothing", "belonging", "mark", "text", "build", "other"]},
            description=_TEXT,
            distinctive={"type": "string", "enum": ["yes", "no", "unsure"]},
        )},
        role_cues=_TEXTS,
        description_ko=_TEXT,
        confidence=_NUMBER,
    ),
    "vlm.inspect.v1": _object(observed=_TEXT, verdict={"type": "string", "enum": ["yes", "no", "unclear"]}, answer=_TEXT, confidence=_NUMBER),
    "vlm.check": _object(observed=_TEXT, verdict={"type": "string", "enum": ["yes", "no", "unclear"]}, confidence=_NUMBER),
}


def _around_face(face: Box, asset: VideoAsset) -> Box:
    """An upper-body area guessed from a face box, for people without a body track."""
    x, y, w, h = face
    x0, y0 = max(0.0, x - w * 1.2), max(0.0, y - h * 0.6)
    x1, y1 = min(float(asset.meta.display_width), x + w * 2.2), min(float(asset.meta.display_height), y + h * 4.0)
    return (x0, y0, x1 - x0, y1 - y0)
