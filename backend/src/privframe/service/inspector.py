"""Read-only index of retained research records. Identifiers are scoped to a case directory."""

from __future__ import annotations

import hashlib
import json
import re

from privframe.core.infra import call_records
from dataclasses import dataclass
from pathlib import Path

from privframe.service.errors import ServiceError
from privframe.observability.policy import ExportText


CALLS_DIR = Path("analyst/local-calls/calls")


def _record_identifier(relative: Path, offset: int | None = None) -> str:
    name = f"{relative.as_posix()}:{offset}"
    return hashlib.sha256(name.encode()).hexdigest()[:24]


@dataclass(frozen=True)
class Record:
    path: Path
    kind: str
    title: str
    group: str
    offset: int | None = None
    call: str = ""
    message: str = ""
    tool_ids: tuple[str, ...] = ()
    source_case: str = ""
    request_group: str = ""
    input_tool_ids: tuple[str, ...] = ()

    def identifier(self, root: Path) -> str:
        return _record_identifier(self.path.relative_to(root), self.offset)

    def describe(self, root: Path) -> dict:
        return dict(
            id=self.identifier(root),
            kind=self.kind,
            title=self.title,
            group=self.group,
            call=self.call,
            message=self.message,
            toolIds=self.tool_ids,
            inputToolIds=self.input_tool_ids,
            sourceCase=self.source_case,
            requestGroup=self.request_group,
        )


def inside(root: Path, path: Path) -> bool:
    return path.is_file() and path.resolve().is_relative_to(root.resolve())


def records(root: Path):
    for path in sorted((root / CALLS_DIR).glob("*.json")):
        if inside(root, path):
            try:
                meta = json.loads(path.read_bytes())
            except (OSError, ValueError):
                continue
            if not isinstance(meta, dict) or not all(
                isinstance(meta.get(k), str) for k in ("slot", "status")
            ):
                continue
            attempts = meta.get("attempts") or [{}]
            yield Record(
                path,
                "dispatch",
                f"{meta['slot']} · {meta['status']}",
                "모델 호출",
                message=meta.get("message") or "",
                tool_ids=tuple(meta.get("toolIds", [])),
                input_tool_ids=tuple(attempts[-1].get("inputToolIds", [])),
            )
    score = root / "score.json"
    if inside(root, score):
        yield Record(score, "evaluation", "자체 채점 결과", "평가")
    for filename, title in (
        ("first-model-input.json", "분석가 첫 요청"),
        ("intake-model-input.json", "사전 질문 입력"),
        ("m1-submissions.json", "분석가 제출 기록"),
    ):
        path = root / "analyst" / filename
        if inside(root, path):
            yield Record(path, "analyst", title, "분석가")
    for path in sorted((root / "analyst/reevaluations").glob("*.json")):
        if inside(root, path):
            yield Record(path, "analyst", "재평가 요청", "분석가")
    for name, kind in (("retrieval-trace.jsonl", "retrieval"), ("messages.jsonl", "message")):
        path = root / "analyst" / name
        if not inside(root, path):
            continue
        with path.open("rb") as stream:
            offset = 0
            for line in stream:
                try:
                    row = json.loads(line)
                except (ValueError, UnicodeError):
                    row = None
                if isinstance(row, dict):
                    title = "검색 순위" if kind == "retrieval" else f"대화 · {row.get('type', '')}"
                    yield Record(
                        path,
                        kind,
                        title,
                        "법률 분석",
                        offset,
                        row.get("call") or row.get("toolCallId") or "",
                        row.get("id") or "",
                        tuple(
                            c["id"]
                            for c in (row.get("toolCalls") or [])
                            if isinstance(c, dict) and isinstance(c.get("id"), str)
                        ),
                    )
                offset += len(line)
    origins = {}
    linked = root / "perception/linked_observations.json"
    if inside(root, linked):
        try:
            observation = json.loads(linked.read_bytes())
            if isinstance(observation, dict):
                for key in ("scenes", "people"):
                    for row in observation.get(key) or []:
                        if isinstance(row, dict) and isinstance(row.get("request_dir"), str):
                            origins[row["request_dir"]] = row.get("source_case_id") or ""
        except (OSError, ValueError):
            pass
    vlm = root / "perception/vlm_v2"
    for src in sorted(vlm.glob("*/*/*/input.json")):
        if not inside(root, src):
            continue
        folder = src.parent
        stage, target, attempt = folder.relative_to(vlm).parts
        if stage not in {"person", "scene"}:
            continue
        group = f"{'장면' if stage == 'scene' else '인물'} {target} · {attempt[:8]}"
        scope = folder.relative_to(root).as_posix()
        for path in sorted(folder.iterdir()):
            if not inside(root, path):
                continue
            title = {
                "input.json": "입력 프롬프트",
                "result.json": "채택 결과",
                "attempts.jsonl": "시도 이력",
            }.get(path.name)
            if re.fullmatch(r"(request|response)-\d+\.json", path.name):
                prefix, number = path.stem.split("-")
                title = f"{'요청' if prefix == 'request' else '원응답'} {int(number)}"
            if title:
                yield Record(
                    path, "vlm", title, group, source_case=origins.get(scope, ""), request_group=scope
                )
        for path in sorted((folder / "images").glob("*.jpg")):
            if inside(root, path) and path.stem.isdecimal():
                yield Record(
                    path,
                    "image",
                    f"이미지 {int(path.stem)}",
                    group,
                    source_case=origins.get(scope, ""),
                    request_group=scope,
                )


def protected_fields(value, cleaner: ExportText):
    # Request envelopes may contain credentials or inline multimodal data; images have a separate team route.
    if isinstance(value, dict):
        return {
            k: protected_fields(v, cleaner)
            for k, v in value.items()
            if not re.search(
                r"^(headers|authorization|proxy-authorization|cookie|set-cookie|api[_-]?key|x-api-key|access_token|refresh_token)$",
                k,
                re.I,
            )
        }
    if isinstance(value, list):
        return [protected_fields(v, cleaner) for v in value]
    if isinstance(value, str) and value.startswith(("data:image/", "data:video/")):
        return "[첨부 미디어]"
    return cleaner.clean(value) if isinstance(value, str) else value


def content(record: Record, cleaner: ExportText):
    if record.kind == "image":
        raise ServiceError(400, "이미지 자료입니다.")
    try:
        with record.path.open("rb") as stream:
            if record.offset is not None:
                stream.seek(record.offset)
                obj = json.loads(stream.readline())
            elif record.path.suffix == ".jsonl":
                obj = [json.loads(line) for line in stream if line.strip()]
            else:
                obj = json.load(stream)
        if record.kind == "dispatch":
            obj = dispatch_detail(record.path, obj)
        return protected_fields(obj, cleaner)
    except (OSError, ValueError, UnicodeError) as exc:
        raise ServiceError(422, "저장된 자료를 읽을 수 없습니다.") from exc


def _related_dispatch(path, meta, *, call_id=None, message_id=None):
    """Resolve one call inside the same archive, conversation and model slot."""
    if not meta.get("conversation") or not (call_id or message_id):
        return None
    if call_id:
        if not isinstance(call_id, str) or not re.fullmatch(r"[0-9a-f]{32}", call_id):
            return None
        candidates = (path.parent / (call_id + ".json"),)
    else:
        candidates = path.parent.glob("*.json")
    found = None
    for candidate in candidates:
        if candidate == path or not inside(path.parent.parent, candidate):
            continue
        try:
            data = json.loads(candidate.read_bytes())
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or data.get("id") != candidate.stem:
            continue
        if data.get("conversation") != meta["conversation"] or data.get("slot") != meta["slot"]:
            continue
        if message_id and (data.get("message") != message_id or data.get("status") != "complete"):
            continue
        if found is not None:
            return None
        found = data
    return found


def dispatch_detail(path, meta):
    root = path.parent.parent
    result = {**meta, "baseline": "unknown" if meta.get("hasHistory") else "first"}
    previous = _related_dispatch(path, meta, call_id=meta.get("previousCall"))
    message = meta.get("previousMessage")
    if message and (not previous or previous.get("message") != message):
        # A retained reply can refer to an older call. Only a serial predecessor is a diff baseline.
        reference = _related_dispatch(path, meta, message_id=message)
        if reference:
            result["referencedCall"] = reference["id"]
            result["referencedRecord"] = _record_identifier(CALLS_DIR / (reference["id"] + ".json"))
    old = None
    if previous and previous.get("attempts"):
        prev = previous["attempts"][-1]
        if "body" in prev and not prev.get("omissions"):
            try:
                old = call_records.unpack(root, prev["body"])
            except (ValueError, OSError):
                pass
    attempts = []
    for attempt in meta["attempts"]:
        item = {k: v for k, v in attempt.items() if k != "body"}
        try:
            item["request"] = call_records.unpack(root, attempt["body"])
        except (ValueError, KeyError, OSError):
            item["incomplete"] = True
        if old is not None and "request" in item and not item.get("omissions"):
            result["baseline"] = "previous"
            item["changes"] = call_records.diff(old, item["request"])
        attempts.append(item)
    result["attempts"] = attempts
    if "output" in meta:
        try:
            result["output"] = call_records.get(root, meta["output"])
        except (OSError, ValueError):
            result["output"] = None
    return result


def find_record(root: Path, rid: str) -> Record:
    for item in records(root):
        if item.identifier(root) == rid:
            return item
    raise ServiceError(404, "저장 자료를 찾을 수 없습니다.")


def fields(value, prefix=""):
    if isinstance(value, dict):
        for key, child in value.items():
            yield from fields(child, f"{prefix}.{key}" if prefix else key)
    elif isinstance(value, list):
        for i, child in enumerate(value):
            yield from fields(child, f"{prefix}[{i}]")
    elif value is not None:
        yield prefix, str(value)


def search(
    root: Path,
    query: str,
    start: int,
    cleaner: ExportText,
    limit: int = 40,
    *,
    allowed: set[str] | None = None,
) -> dict:
    hits = []
    skipped = 0
    needle = query.lower()
    for item in records(root):
        if item.kind == "image" or (allowed is not None and item.identifier(root) not in allowed):
            continue
        try:
            value = content(item, cleaner)
        except ServiceError:
            continue
        for key, text in fields(value):
            idx = text.lower().find(needle)
            if idx == -1 and needle not in key.lower():
                continue
            if skipped < start:
                skipped += 1
                continue
            if len(hits) == limit:
                return dict(hits=hits, next=start + limit)
            idx = max(0, idx)
            hits.append(
                dict(**item.describe(root), field=key, snippet=text[max(0, idx - 48) : idx + len(query) + 96])
            )
    return dict(hits=hits, next=None)
