"""Vision-language calls: scene description, person attributes and on-demand visual inspection (design §7.3 · §7.4).

Frames are sent as they are, downscaled (proxy size): nothing is blurred before a model sees them.

Frames are sent outside LangChain so that images never reach LangSmith traces (design §11.4); only token
counts and the parsed answer are reported. Two routes, by the candidate's adapter: OpenRouter (plain HTTP) and
the Anthropic API (its SDK, with the answer constrained to a JSON schema).
"""
from __future__ import annotations

import base64
import json
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import numpy as np
from pydantic import ValidationError

from privframe.core.contracts import Box, PersonGroup, SegmentInfo, Track, VideoAsset
from privframe.core.contracts.video import BOXED_CROPS_PROMPTS, INDEPENDENT_V3_BOXED_CROPS, LINKED_V2, V2_PROMPTS
from privframe.core.infra.llm import (
    CLAUDE_MAX_TOKENS,
    MissingCredential,
    anthropic_key,
    provider_preferences,
    refusal_fallback,
)
from privframe.core.infra.runtime import BudgetExceeded, ModelCallError, Services, activity
from privframe.core.infra.settings import secret
from privframe.core.video.analysis.person.prompts import (
    PERSON_PROMPT_LINKED_V2,
    PERSON_PROMPT_V2,
    PERSON_PROMPT_V2_BOXED_CROPS,
    PERSON_PROMPT_V3_BOXED_CROPS,
)
from privframe.core.video.analysis.scene.prompts import SCENE_PROMPT_LINKED_V2, SCENE_PROMPT_V2, SCENE_PROMPT_V3
from privframe.core.video.io import VideoError, encode_jpeg, read_frame
from privframe.core.video.vlm import linked as vlm_v2
from privframe.core.video.vlm import replies
from privframe.core.video.vlm.evidence import Evidence
from privframe.core.video.vlm.frames import materialize
from privframe.core.video.vlm.prompts import INSPECT_CONTEXT_DEFAULT, INSPECT_PROMPT, INSPECT_PROMPT_V1

OPENROUTER_CHAT = "https://openrouter.ai/api/v1/chat/completions"


# The vlm.prompts profile part selects the instructions for each visual task (design 25 §25.3).
CUES = "cues-v1"
# Every image a vision model receives is a JPEG of this quality, its long side reduced to at most this many pixels.
JPEG_QUALITY, MAX_SIDE = 80, 768
# Output tokens per attempt (thinking included) for the analyst's re-look. Its short questions about small or blurry
# regions often think past the 1,500 / 3,000 other plain calls keep: in the person-input stage-4 runs 58 of 93 first
# attempts and 39 of 85 retries stopped at the limit with an empty reply, and 12 of 93 re-looks got no answer
# (experiments/vlm-person-input/stage4 §9). It takes the evidence path's first two budgets, without its 16,000 third try.
INSPECT_MAX_TOKENS = (4000, 8000, 8000)


def box_at(track: Track, frame: int, tolerance: int = 6) -> Box | None:
    """The track's box at the sample nearest to `frame`, if one is close enough."""
    best = min(track.points, key=lambda p: abs(p.f - frame), default=None)
    return best.box if best is not None and abs(best.f - frame) <= tolerance else None


_KEPT = threading.local()  # the raw replies of the re-look running on this thread (full records only)

class Vision:
    """VLM access for one case."""

    def __init__(self, services: Services, asset: VideoAsset, *, evidence_dir: Path | None = None):
        self.services = services
        self.asset = asset
        selected = services.part("vlm.prompts").candidate.id
        self.v2 = selected in V2_PROMPTS
        self.matches_scene_people = selected == LINKED_V2
        self.boxed_crops = selected in BOXED_CROPS_PROMPTS  # a person in boxed crops only (ADR-0025)
        self.fields = "v3" if selected == INDEPENDENT_V3_BOXED_CROPS else "v2"  # which fields the answers carry
        self.cues = selected == CUES or self.v2  # V2 keeps the V1 inspect instructions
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
        from privframe.core.video.analysis.scene.description import describe_segment

        return describe_segment(self, segment)

    def describe_person(self, person: PersonGroup, tracks: list[Track], *,
                        scene_descriptions: dict[str, dict] | None = None) -> dict[str, Any]:
        from privframe.core.video.analysis.person.description import describe_person

        return describe_person(self, person, tracks, scene_descriptions=scene_descriptions)

    def _describe_v2(self, kind, target, tracks, scene_descriptions):
        slot = f"vlm.{kind}"
        v3 = self.fields == "v3"
        schema = f"{slot}.{self.fields}"
        record = Evidence(self.evidence_dir, kind, target.id)
        self.last_evidence_path = record.path
        candidate = self.services.part(slot).candidate
        try:
            if kind == "scene":
                from privframe.core.video.analysis.scene.description import scene_image_plan

                plan = scene_image_plan(target, self.asset)
                eligible = [target.id]
                node = "perceive/describe_segments"
                instructions = SCENE_PROMPT_V3 if v3 else SCENE_PROMPT_LINKED_V2 if self.matches_scene_people else SCENE_PROMPT_V2
            else:
                from privframe.core.video.analysis.person.description import crops_only, person_image_plan

                plan = person_image_plan(target, tracks, self.asset)
                own = set(target.body_tracks) | set(target.face_tracks)
                eligible = sorted({t.segment for t in tracks if t.id in own and t.segment and any(p.score > 0 for p in t.points)})
                node = "perceive/describe_persons"
                instructions = PERSON_PROMPT_LINKED_V2 if self.matches_scene_people else PERSON_PROMPT_V2
                if self.boxed_crops:
                    plan, instructions = crops_only(plan), PERSON_PROMPT_V3_BOXED_CROPS if v3 else PERSON_PROMPT_V2_BOXED_CROPS
                if not self.matches_scene_people:
                    schema = f"vlm.person.{self.fields}.independent"
            context = dict(target_id=target.id, images=plan)
            related = {} if self.matches_scene_people else None
            if kind == "person" and self.matches_scene_people:
                represented = {row["segment_id"] for row in plan}
                related = {key: scene_descriptions[key] for key in sorted(represented) if key in scene_descriptions}
                context["scene_descriptions"] = related
            prompt = instructions + "\n\n[이번 입력의 이미지 순서 및 관찰 자료]\n" + vlm_v2.canonical(context)
            images = materialize(self, plan)
            if kind == "person" and self.boxed_crops:
                from privframe.core.video.analysis.person.description import box_crop

                images = [box_crop(image, row, max_side=MAX_SIDE) if row["role"] == "crop" else image for image, row in zip(images, plan, strict=True)]
            encoded = [base64.b64encode(encode_jpeg(image, quality=JPEG_QUALITY, max_side=MAX_SIDE)).decode("ascii") for image in images]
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

    def inspect(self, question: str, *, frames: list[tuple[int, Box | None]], node: str, agent: str, context: str = "") -> dict[str, Any]:
        """`context` says what the pictures are (crops around one target at given times, or whole frames of a span);
        the second instructions put it before the question and ask for what is seen before the verdict."""
        if self.services.is_fixture("vlm.inspect"):
            return self.services.fixture.inspect(question)
        images = [self.frame(index, crop) for index, crop in frames[:4]]
        if not images:
            return {"answer": "볼 수 있는 프레임이 없습니다.", "verdict": "unclear", "confidence": 0.0}
        if self.cues:
            prompt = INSPECT_PROMPT_V1.format(context=context or INSPECT_CONTEXT_DEFAULT, question=question)
            asked = dict(schema="vlm.inspect.v1", budgets=INSPECT_MAX_TOKENS)
        else:
            prompt, asked = INSPECT_PROMPT.format(question=question), {}  # measured plain profiles keep their budgets
        folder = self._inspect_record(prompt, frames[:4], images)
        if folder is None:
            return self._ask("vlm.inspect", prompt, images, node=node, agent=agent, **asked)
        _KEPT.replies = kept = []  # per thread: the analyst may re-look at several things at once
        try:
            answer = self._ask("vlm.inspect", prompt, images, node=node, agent=agent, **asked)
        except Exception as error:
            (folder / "result.json").write_text(json.dumps({"status": "failed", "error": str(error), "replies": kept}, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
            raise
        finally:
            _KEPT.replies = None
        (folder / "result.json").write_text(json.dumps({"status": "ok", "parsed": answer, "replies": kept}, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        return answer

    def _inspect_record(self, prompt: str, frames: list[tuple[int, Box | None]], images: list[np.ndarray]) -> Path | None:
        """With full records on (design 38 §6.3), one folder per re-look: the pictures as sent, the prompt and the frames
        they come from. The model's raw replies are added when it answers (`result.json`). Nothing else changes."""
        records = getattr(self.services, "records_dir", None)
        if records is None:
            return None
        root = records / "inspect"
        root.mkdir(parents=True, exist_ok=True)
        n = len(list(root.iterdir())) + 1
        while True:  # two re-looks at once: mkdir is the claim
            folder = root / f"{n:03d}"
            try:
                folder.mkdir()
                break
            except FileExistsError:
                n += 1
        for n, image in enumerate(images, 1):
            (folder / f"image-{n}.jpg").write_bytes(encode_jpeg(image, quality=JPEG_QUALITY, max_side=MAX_SIDE))
        meta = {"prompt": prompt, "frames": [[index, list(crop) if crop is not None else None] for index, crop in frames], "jpegQuality": JPEG_QUALITY, "maxSide": MAX_SIDE}
        (folder / "request.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        return folder

    def check_candidate(self, kind: str, boxed: tuple[int, Box], crops: list[tuple[int, Box]]) -> dict[str, Any]:
        from privframe.core.video.analysis.text_plate.candidates import check_candidate

        return check_candidate(self, kind, boxed, crops)

    def _ask(self, slot: str, prompt: str, images: list[np.ndarray], *, node: str, agent: str, schema: str | None = None, budgets: tuple[int, int, int] | None = None) -> dict[str, Any]:
        return self._ask_encoded(slot, prompt, None, node=node, agent=agent, schema=schema, images=images, budgets=budgets)

    def _ask_encoded(self, slot, prompt, encoded, *, node, agent, schema=None, evidence=None, images=None, budgets=None):
        """`budgets` sets an OpenRouter call's output limit for each of the three attempts."""
        services = self.services
        part = services.part(slot)
        route = {"openrouter": self._openrouter, "anthropic": self._claude}.get(part.candidate.adapter)
        if route is None:
            raise ModelCallError(f"{part.slot.label}의 '{part.candidate.label}'({part.candidate.adapter}) 어댑터는 아직 구현되지 않았습니다.")
        services.check_budget()
        if encoded is None:
            encoded = [base64.b64encode(encode_jpeg(image, quality=JPEG_QUALITY, max_side=MAX_SIDE)).decode() for image in images]
        last_error = ""
        length_limited_replies = 0
        for attempt in range(3):
            if evidence and attempt:
                services.check_budget()
            started = time.perf_counter()
            route_options = {"evidence": evidence} if evidence else {}
            if evidence and part.candidate.adapter == "openrouter" and attempt == 2 and length_limited_replies == 2:
                route_options["max_tokens"] = 16000
            elif budgets and part.candidate.adapter == "openrouter":
                route_options["max_tokens"] = budgets[attempt]
            observed_at = time.time_ns()
            observer = getattr(services, "observation", None)
            try:
                reply = route(part.candidate.ref or "", schema or slot, prompt, encoded, attempt, **route_options)
            except _Retry as error:
                if observer:
                    observer.span(node+".retry", "CHAIN", observed_at, time.time_ns(), meta={"attempt": attempt+1}, error=True)
                last_error = str(error)
                if evidence:
                    evidence.attempt(attempt, "provider_error", error=last_error)
                continue
            except ModelCallError as error:
                if evidence:
                    evidence.attempt(attempt, "provider_error", error=str(error))
                raise
            if observer and observer.detail:
                observer.span(slot+".text", "MODEL_TEXT", observed_at, time.time_ns(), meta={"attempt": attempt+1}, inp=prompt, out=reply.text, detail_only=True)
            services.charge(node, agent, slot, reply.tokens_in, reply.tokens_out, ms=(time.perf_counter() - started) * 1000, usd=reply.usd)
            if getattr(_KEPT, "replies", None) is not None:  # a re-look with full records: keep what the model wrote
                _KEPT.replies.append({"attempt": attempt, "text": reply.text, "finish": reply.finish, "tokensIn": reply.tokens_in, "tokensOut": reply.tokens_out, "usd": reply.usd})
            if evidence:
                details = dict(text=reply.text, finish=reply.finish, tokens_in=reply.tokens_in, tokens_out=reply.tokens_out, usd=reply.usd)
                if reply.finish in {"refusal", "content_filter"}:
                    evidence.attempt(attempt, "refused", **details)
                    raise ModelCallError("모델이 이 프레임에 대한 응답을 거절했습니다.")
                recovered = None
                try:
                    result = vlm_v2.ANSWERS[schema].model_validate_json(reply.text).model_dump()
                except ValidationError as error:
                    result, recovered = _repaired(schema, reply, error)
                    if result is None:
                        if reply.finish == "length":
                            length_limited_replies += 1
                        last_error = f"{schema} 출력 형식 오류 {error.error_count()}건"
                        evidence.attempt(attempt, "invalid_response", **details, validation_errors=error.errors(include_url=False, include_input=False))
                        continue
                evidence.attempt(attempt, "accepted", **details, **({"recovered": recovered} if recovered else {}))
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
            "max_tokens": max_tokens or (1500 if attempt == 0 else 3000),
            "usage": {"include": True},
        }
        claude = model.startswith("anthropic/claude-")
        if evidence or claude:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": slot.replace(".", "_"),
                    "strict": True,
                    "schema": ANSWER_SCHEMAS[slot],
                },
            }
            body["max_tokens"] = max_tokens or (4000 if attempt == 0 else 8000)
        if claude:
            body["max_tokens"] = max(body["max_tokens"], CLAUDE_MAX_TOKENS)
        if evidence:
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


def _repaired(schema: str, reply: _Reply, error: ValidationError) -> tuple[dict[str, Any] | None, str | None]:
    """The answer of a reply that failed only as JSON text and ended by itself, after the narrow repair of
    vlm/replies.py and the same schema validation; (None, None) otherwise (ADR-0025)."""
    if reply.finish != "stop" or not any(e["type"] == "json_invalid" for e in error.errors(include_url=False, include_input=False)):
        return None, None
    kind, text = replies.repair(reply.text)
    if text is None or kind == "none":  # only the two repairs; a text the strict parser refused as it is stays refused
        return None, None
    try:
        return vlm_v2.ANSWERS[schema].model_validate_json(text).model_dump(), kind
    except ValidationError:
        return None, None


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
