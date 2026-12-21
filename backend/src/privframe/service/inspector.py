"""Read-only index of retained research records. Identifiers are scoped to a case directory."""

from __future__ import annotations

import hashlib
import json
import re

from privframe.core.infra import call_records
from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime
from functools import lru_cache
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
    ownership: str = "local"
    role: str = ""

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
            ownership=self.ownership,
            **({"role": self.role} if self.role else {}),
            requestGroup=self.request_group,
        )


def inside(root: Path, path: Path) -> bool:
    return path.is_file() and path.resolve().is_relative_to(root.resolve())


def vlm_result_title(path: Path) -> str:
    try:
        data = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return "상태 미확인 결과"
    if isinstance(data, dict):
        if data.get("status") in ("ok", "fixture") and data.get("result") is not None:
            return "채택 결과"
        if data.get("status") == "failed":
            return "실패 결과"
        if data.get("status") == "paused":
            return "중단 결과"
    return "상태 미확인 결과"


def _object(path: Path) -> dict:
    try:
        value = json.loads(path.read_bytes())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _rows(path: Path):
    with path.open("rb") as stream:
        for line in stream:
            try:
                row = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if isinstance(row, dict):
                yield row


def _component(value) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", value))


def _logged_evaluation(root: Path, case: dict, score: dict) -> bool:
    """Older evaluation runs kept the case ID and metrics together in the harness result row."""
    meta = case.get("meta") or {}
    dataset, _, item = str(meta.get("evalItem") or "").partition("/")
    label = meta.get("condition")
    if not (_component(dataset) and _component(label) and item == score.get("item")):
        return False
    data = root.parent.parent
    result = data / "evalruns" / dataset / "runs" / f"{label}.jsonl"
    if not inside(data, result):
        return False
    from privframe.service import scoring

    try:
        created = datetime.fromisoformat(case["detail"]["createdAt"]).timestamp()
        if (root / "score.json").stat().st_mtime < created:
            return False
        metrics = {line["metric"]: line["value"] for line in scoring.lines(score)}
        return bool(metrics) and any(
            row.get("case") == root.name and row.get("item") == meta["evalItem"]
            and row.get("variant") == score.get("variant") and row.get("lines") == metrics
            for row in _rows(result)
        )
    except (OSError, KeyError, TypeError, ValueError):
        return False


def records(root: Path):
    # A legacy fork copied research files alongside its geometry. A matching parent and
    # a copy older than the fork identify inherited files. Unverifiable scores stay visible.
    @lru_cache(maxsize=None)
    def metadata(directory: Path):
        path = directory / "case.json"
        return _object(path) if inside(directory, path) else {}

    @lru_cache(maxsize=None)
    def copied(directory: Path, relative: Path):
        case = metadata(directory)
        detail = case.get("detail") or {}
        parent = detail.get("forkedFrom")
        if not parent or (case.get("meta") or {}).get("localRecordOwnership"):
            return "local", directory.name
        if not isinstance(parent, str) or Path(parent).name != parent or parent in (".", ".."):
            return "unknown", ""
        folder = directory.parent / parent
        path, source = directory / relative, folder / relative
        if folder.is_symlink():
            return "unknown", ""
        try:
            created = datetime.fromisoformat(detail["createdAt"]).timestamp()
            if not inside(folder, source) or path.stat().st_mtime >= created:
                return "unknown", ""
            if path.stat().st_size == source.stat().st_size and path.read_bytes() == source.read_bytes():
                return "inherited", parent
        except (KeyError, TypeError, ValueError, OSError):
            pass
        return "unknown", ""

    @lru_cache(maxsize=None)
    def event_ids(directory: Path):
        messages, tools = Counter(), Counter()
        log = directory / "events.jsonl"
        if inside(directory, log):
            for event in _rows(log):
                if str(event.get("agent", "")).split("/")[0] != "legal_analyst":
                    continue
                if event.get("kind") == "llm" and event.get("messageId"):
                    messages[event["messageId"]] += 1
                if event.get("kind") == "tool.call" and event.get("call"):
                    tools[event["call"]] += 1
        return messages, tools

    def identified(directory: Path, record: Record) -> bool:
        messages, tools = event_ids(directory)
        if record.message and messages.get(record.message) == 1:
            return all(tools.get(call) == 1 for call in record.tool_ids)
        return bool(record.call and tools.get(record.call) == 1)

    for record in _indexed_records(root):
        relative = record.path.relative_to(root)
        if relative.parts[:2] == ("perception", "vlm_v2"):
            origin = record.source_case
            ownership = "local" if origin == root.name else "inherited" if _component(origin) else "unknown"
            yield replace(record, ownership=ownership, source_case=origin if _component(origin) else "")
            continue
        legacy_copy = relative.parts[:2] in {
            ("analyst", "m1-submissions.json"), ("analyst", "retrieval-trace.jsonl"),
            ("analyst", "messages.jsonl"), ("analyst", "inspect"),
        }
        if record.kind != "evaluation" and not legacy_copy:
            yield record
            continue
        ownership, source = copied(root, relative)
        case = metadata(root)
        parent = (case.get("detail") or {}).get("forkedFrom")
        if record.kind == "evaluation":
            score = _object(record.path)
            declared = score.get("provenance")
            if isinstance(declared, dict):
                owner = declared.get("caseId")
                if owner == root.name:
                    yield replace(record, source_case=root.name)
                elif _component(owner):
                    yield replace(record, title="부모 실행 평가" if owner == parent else "다른 실행 평가",
                                  ownership="inherited", source_case=owner)
                else:
                    yield replace(record, title="채점 출처 미확인", ownership="unknown")
                continue
            if parent and (case.get("meta") or {}).get("localRecordOwnership"):
                # The current score writer always identifies its case. An unmarked file
                # subsequently imported here does not acquire that ownership.
                ownership, source = "unknown", ""
            if ownership == "unknown" and _logged_evaluation(root, case, score):
                ownership, source = "local", root.name
        elif ownership == "unknown" and record.kind in {"message", "retrieval"} and identified(root, record):
            # Appending child messages to a legacy copied file changes its mtime. Restore
            # each identifiable row, keeping collisions with the parent's IDs unresolved.
            if _component(parent) and not (root.parent / parent).is_symlink() and not identified(root.parent / parent, record):
                ownership, source = "local", root.name
        if ownership == "inherited":
            seen = {root.name}
            while source not in seen:
                seen.add(source)
                ancestor, name = copied(root.parent / source, relative)
                if ancestor != "inherited":
                    break
                source = name
        title = record.title
        if record.kind == "evaluation":
            if ownership == "inherited":
                title = "부모 실행 평가"
            elif ownership == "unknown":
                title = "채점 출처 미확인"
        elif ownership == "unknown":
            title += " · 실행 출처 미확인"
        yield replace(record, title=title, source_case=source, ownership=ownership)


def _attempt_tool_ids(archive: Path, attempts):
    for attempt in attempts:
        if not isinstance(attempt, dict):
            continue
        indexed = attempt.get("inputToolIds")
        if isinstance(indexed, list):
            yield from (value for value in indexed if isinstance(value, str) and value)
        if "inputToolIdsVersion" in attempt or not isinstance(attempt.get("body"), dict):
            continue
        # The original index covered messages, but skipped Responses API input items.
        # Only archives predating the index need to reopen their chat messages as well.
        for field in ("input",) if isinstance(indexed, list) else ("messages", "input"):
            section = attempt["body"].get(field)
            if not isinstance(section, dict) or not isinstance(section.get("list"), list):
                continue
            for key in section["list"]:
                if not isinstance(key, str):
                    continue
                try:
                    item = call_records.get(archive, key)
                except (OSError, ValueError):
                    continue
                yield from call_records.input_tool_ids({field: [item]})


def _indexed_records(root: Path):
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
            yield Record(
                path,
                "dispatch",
                f"{meta['slot']} · {meta['status']}",
                "모델 호출",
                message=meta.get("message") or "",
                tool_ids=tuple(meta.get("toolIds", [])),
                input_tool_ids=tuple(dict.fromkeys(_attempt_tool_ids(path.parent.parent, meta.get("attempts") or []))),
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
                        role=str(row.get("type") or "") if kind == "message" else "",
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
                            group = row["request_dir"]
                            origin = row.get("source_case_id") or ""
                            if group in origins and origins[group] != origin:
                                origin = ""
                            origins[group] = origin
        except (OSError, ValueError):
            pass
    vlm = root / "perception/vlm_v2"
    for folder in sorted(vlm.glob("*/*/*")):
        if not folder.is_dir() or folder.is_symlink() or not folder.resolve().is_relative_to(root.resolve()):
            continue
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
                "attempts.jsonl": "시도 이력",
            }.get(path.name)
            if path.name == "result.json":
                title = vlm_result_title(path)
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

    for folder in sorted((root / "analyst/inspect").glob("*")):
        if not folder.name.isdecimal() or not folder.is_dir() or not folder.resolve().is_relative_to(root.resolve()):
            continue
        group = f"영상 재확인 {folder.name}"
        scope = folder.relative_to(root).as_posix()
        for path in sorted(folder.iterdir()):
            if not inside(root, path):
                continue
            if path.name in {"request.json", "result.json"}:
                title = "재확인 요청" if path.name == "request.json" else "재확인 응답"
                yield Record(path, "vlm", title, group, request_group=scope)
            elif image := re.fullmatch(r"image-(\d+)\.jpg", path.name):
                yield Record(path, "image", f"이미지 {int(image[1])}", group, request_group=scope)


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
