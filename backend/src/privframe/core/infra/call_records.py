"""Local wire requests. One immutable body part can occur many times in an ordered request."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from difflib import SequenceMatcher
from functools import lru_cache
import hashlib
import json
import logging
import os
from threading import Lock
import re
from uuid import uuid4

from langchain_core.language_models.chat_models import generate_from_stream
from langchain_core.outputs import ChatGenerationChunk
from langchain_core.messages import AIMessage
from pydantic import PrivateAttr

log = logging.getLogger(__name__)
_active = ContextVar("privframe_local_call", default=None)
conversation = ContextVar("privframe_agent_conversation", default=None)
_SECRET = re.compile(
    r"^(authorization|proxy-authorization|headers|cookie|set-cookie|api[_-]?key|x-api-key|access_token|refresh_token)$",
    re.I,
)
_SECTIONS = {"system", "messages", "input", "tools", "instructions"}
_TOKEN = re.compile(r"[0-9a-f]{64}")


def safe(function, *args):
    try:
        return function(*args)
    except Exception as error:
        # Error strings can include the original request.
        log.warning("Local call recording unavailable (%s)", type(error).__name__)
        return None


def cleaned(value, omissions, path=""):
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            child = path + "/" + k
            if (
                _SECRET.fullmatch(k)
                or k in {"b64_json", "file_data"}
                or (
                    k == "data"
                    and (
                        value.get("type") == "base64"
                        or "media_type" in value
                        or path.endswith("/input_audio")
                    )
                )
            ):
                omissions.append(child)
            else:
                out[k] = cleaned(v, omissions, child)
        return out
    if isinstance(value, list):
        return [cleaned(v, omissions, f"{path}/{i}") for i, v in enumerate(value)]
    if isinstance(value, str) and value.lower().startswith("data:"):
        omissions.append(path)
        return "[첨부 미디어]"
    return value


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name("." + uuid4().hex)
    try:
        part.write_bytes(data)
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


def put(root, value):
    data = encoded(value)
    key = hashlib.sha256(data).hexdigest()
    path = root / "parts" / key
    if not path.exists():
        atomic(path, data)
    return key


def get(root, key):
    if not _TOKEN.fullmatch(key):
        raise ValueError("invalid part")
    path = root / "parts" / key
    if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink():
        raise ValueError("invalid part location")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != key:
        raise ValueError("incomplete request")
    return json.loads(data)


def pack(root, body):
    """A message list's repeated references preserve both positions and multiplicity."""
    return {
        k: {"list": [put(root, v) for v in val]}
        if k in _SECTIONS and isinstance(val, list)
        else {"ref": put(root, val)}
        for k, val in body.items()
    }


def unpack(root, packed):
    return {
        k: [get(root, x) for x in v["list"]] if "list" in v else get(root, v["ref"])
        for k, v in packed.items()
    }


def input_tool_ids(body):
    """Read tool returns in provider input fields. An assistant tool request has a different role/type."""
    for message in body.get("messages") or []:
        if not isinstance(message, dict):
            continue
        if message.get("role") == "tool" and isinstance(message.get("tool_call_id"), str):
            yield message["tool_call_id"]
        if message.get("role") == "user" and isinstance(message.get("content"), list):
            for block in message["content"]:
                if isinstance(block, dict) and block.get("type") == "tool_result" and isinstance(block.get("tool_use_id"), str):
                    yield block["tool_use_id"]
    inputs = body.get("input")
    if isinstance(inputs, list):
        for item in inputs:
            if isinstance(item, dict) and item.get("type") == "function_call_output" and isinstance(item.get("call_id"), str):
                yield item["call_id"]


def diff(old, new):
    changes = []
    for key in dict.fromkeys([*old, *new]):
        if key in old and key in new and old[key] == new[key]:
            continue
        a, b = old.get(key), new.get(key)
        if isinstance(a, list) and isinstance(b, list):
            matcher = SequenceMatcher(None, list(map(encoded, a)), list(map(encoded, b)), autojunk=False)
            for op, i, j, m, n in matcher.get_opcodes():
                if op != "equal":
                    changes.append(
                        dict(
                            field=key, operation=op, beforeIndex=i, afterIndex=m, before=a[i:j], after=b[m:n]
                        )
                    )
        else:
            op = "insert" if key not in old else "delete" if key not in new else "replace"
            changes.append(dict(field=key, operation=op, before=a, after=b))
    return changes


class Conversation:
    """Serial calls in one live agent loop have an explicit predecessor, even after history compaction."""

    def __init__(self):
        self.id = uuid4().hex
        self.lock = Lock()
        self.previous = {}
        self.active = {}
        self.overlap = set()

    def resume(self, root, checkpoint):
        """Seed a rebuilt middleware from its own saved agent state."""
        if not checkpoint:
            return
        with self.lock:
            if not self.active and not self.previous:
                self.id = checkpoint["conversation"]
                self.previous[(root, checkpoint["slot"])] = (checkpoint["id"], None)

    def checkpoint(self, root, messages):
        replies = {m.id for m in messages if isinstance(m, AIMessage) and m.id}
        with self.lock:
            for key, prior in self.previous.items():
                if key[0] == root and prior and not self.active.get(key) and prior[1] in replies:
                    return {"conversation": self.id, "slot": key[1], "id": prior[0]}
        return None

    def begin(self, key):
        with self.lock:
            active = self.active.get(key, 0)
            if active:
                self.overlap.add(key)
            self.active[key] = active + 1
            prior = self.previous.get(key)
            return prior[0] if prior and not active else None, active > 0 or key in self.previous

    def end(self, key, call_id, message):
        with self.lock:
            self.active[key] -= 1
            if not self.active[key]:
                self.previous[key] = None if key in self.overlap else (call_id, message)
                self.overlap.discard(key)


class Call:
    def __init__(self, root, slot, messages):
        self.root = root
        self.id = uuid4().hex
        self.path = root / "calls" / (self.id + ".json")
        previous = next((m.id for m in reversed(messages) if isinstance(m, AIMessage) and m.id), None)
        self.session = conversation.get()
        prior, seen = self.session.begin((root, slot)) if self.session else (None, False)
        self.data = dict(
            id=self.id,
            slot=slot,
            conversation=self.session.id if self.session else None,
            previousCall=prior,
            previousMessage=previous,
            hasHistory=seen or any(isinstance(m, AIMessage) for m in messages),
            attempts=[],
            status="pending",
        )
        self.chunks = []

    def close(self):
        if self.session:
            self.session.end((self.root, self.data["slot"]), self.id, self.data.get("message"))

    def save(self):
        atomic(self.path, encoded(self.data))

    def request(self, req):
        if req.method != "POST":
            return
        attempt = {"status": "sent", "omissions": []}
        self.data["attempts"].append(attempt)
        body = cleaned(json.loads(req.content), attempt["omissions"])
        attempt["body"] = pack(self.root, body)
        attempt["inputToolIds"] = list(dict.fromkeys(input_tool_ids(body)))
        attempt["inputToolIdsVersion"] = 2
        self.save()

    def response(self, resp):
        if self.data["attempts"]:
            self.data["attempts"][-1]["httpStatus"] = resp.status_code
            self.save()

    def finish(self, result):
        messages = [g.message for g in result.generations]
        self.data["status"] = "complete"
        self.data["message"] = messages[0].id if messages else None
        self.data["toolIds"] = [
            t["id"] for m in messages for t in getattr(m, "tool_calls", []) if t.get("id")
        ]
        self.store_output(messages)
        self.save()

    def store_output(self, messages):
        omissions = []
        self.data["output"] = put(
            self.root, cleaned([m.model_dump(mode="json") for m in messages], omissions)
        )
        self.data["outputOmissions"] = omissions

    def finish_stream(self):
        try:
            result = generate_from_stream(iter(ChatGenerationChunk(message=m) for m in self.chunks))
        except ValueError as error:
            self.failed(error)
        else:
            self.finish(result)

    def failed(self, error):
        self.data.update(status="partial" if self.chunks else "error", error=type(error).__name__)
        if self.chunks:
            self.store_output(self.chunks)
        self.save()


def _request(req):
    if active := _active.get():
        safe(active.request, req)


def _response(resp):
    if active := _active.get():
        safe(active.response, resp)


async def _arequest(req):
    _request(req)


async def _aresponse(resp):
    _response(resp)


def attach(model, adapter, root, slot):
    """Use the SDK's configured clients, preserving headers, timeouts and retry policy."""
    if adapter == "openrouter":
        cfg = model.client.sdk_configuration
        clients = cfg.client, cfg.async_client
    elif adapter == "anthropic":
        clients = model._client._client, model._async_client._client
    else:
        clients = model.root_client._client, model.root_async_client._client
    for client, request, response in zip(clients, (_request, _arequest), (_response, _aresponse)):
        for name, hook in (("request", request), ("response", response)):
            if hook not in client.event_hooks[name]:
                client.event_hooks[name].append(hook)
    model._archive = root, slot


class Captured:
    @contextmanager
    def _capture(self, messages):
        if not self._archive:
            yield None
            return
        root, slot = self._archive
        call = Call(root, slot, messages)
        token = _active.set(call)
        try:
            yield call
        except BaseException as error:
            safe(call.failed, error)
            raise
        finally:
            _active.reset(token)
            call.close()

    def _generate_with_cache(self, messages, *args, **kwargs):
        with self._capture(messages) as call:
            result = super()._generate_with_cache(messages, *args, **kwargs)
            if call:
                safe(call.finish, result)
            return result

    async def _agenerate_with_cache(self, messages, *args, **kwargs):
        with self._capture(messages) as call:
            result = await super()._agenerate_with_cache(messages, *args, **kwargs)
            if call:
                safe(call.finish, result)
            return result

    def _stream(self, messages, *args, **kwargs):
        stream = super()._stream(messages, *args, **kwargs)
        if (call := _active.get()) or not self._archive:
            for chunk in stream:
                if call:
                    call.chunks.append(chunk.message)
                yield chunk
            return
        call = Call(*self._archive, messages)
        try:
            while True:
                token = _active.set(call)
                try:
                    chunk = next(stream)
                except StopIteration:
                    break
                finally:
                    _active.reset(token)
                call.chunks.append(chunk.message)
                yield chunk
            safe(call.finish_stream)
        except BaseException as error:
            safe(call.failed, error)
            raise
        finally:
            call.close()
            stream.close()

    async def _astream(self, messages, *args, **kwargs):
        stream = super()._astream(messages, *args, **kwargs)
        if (call := _active.get()) or not self._archive:
            async for chunk in stream:
                if call:
                    call.chunks.append(chunk.message)
                yield chunk
            return
        call = Call(*self._archive, messages)
        try:
            while True:
                token = _active.set(call)
                try:
                    chunk = await anext(stream)
                except StopAsyncIteration:
                    break
                finally:
                    _active.reset(token)
                call.chunks.append(chunk.message)
                yield chunk
            safe(call.finish_stream)
        except BaseException as error:
            safe(call.failed, error)
            raise
        finally:
            call.close()
            await stream.aclose()


@lru_cache
def captured_class(base):
    class RecordedChat(Captured, base):
        _archive: tuple | None = PrivateAttr(default=None)

    return RecordedChat
