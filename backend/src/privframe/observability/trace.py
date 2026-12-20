"""One observed execution segment. Local cost events are the sole accounting source."""
import json
import threading
import time
import uuid

from langchain_core.callbacks import BaseCallbackHandler

from .policy import Recording


def stable(*parts):
    return uuid.uuid5(uuid.NAMESPACE_URL, json.dumps(parts, ensure_ascii=False)).hex


def message(msg):
    out = {"role": getattr(msg, "type", None), "content": getattr(msg, "content", None)}
    for key in ("tool_calls", "tool_call_id", "name"):
        if value := getattr(msg, key, None):
            out[key] = value
    return out


class Segment(BaseCallbackHandler):
    run_inline = True

    def __init__(self, hub, case, policy: Recording):
        self.hub, self.policy = hub, policy
        self.id = uuid.uuid4().hex
        self.case = case.id
        self.tags = {k: v for k in ("profileId", "configHash", "experiment", "labRun", "variantId", "datasetItem", "forkedFrom")
                     if (v := case.meta.get(k) or case.detail.get(k))}
        self.tags["caseId"] = case.id
        self.tags["components"] = {s: p.candidate.id for s, p in case.services.profile.parts.items()} if case.services else {}
        self.started = time.time_ns()
        self.rows = []
        self.pending = {}
        self.bytes = 0
        self.dropped = 0
        self.lock = threading.RLock()
        self.detail = policy.level == "detail"

    def span(self, name, kind, start, end, *, key=None, parent=None, meta=None, inp=None, out=None, error=False, detail_only=False):
        try:
            row = dict(id=key or uuid.uuid4().hex, parent=parent, name=name, kind=kind, start=start, end=end,
                       meta=meta or {}, error=error, detailOnly=detail_only)
            if self.detail:
                for label, val in (("input", inp), ("output", out)):
                    if val is not None:
                        row[label] = self.hub.text.clean(val)
            size = len(json.dumps(row, ensure_ascii=False).encode())
            with self.lock:
                if self.bytes + size > self.hub.settings.queue_bytes // 2:
                    self.dropped += 1
                    return
                self.rows.append(row)
                self.bytes += size
        except Exception:
            self.dropped += 1

    def event(self, e):
        now = time.time_ns()
        kind = e["kind"]
        key = e.get("task")
        with self.lock:
            if kind == "node.start":
                self.pending[key] = now
            elif kind == "node.end":
                start = self.pending.pop(key, None)
                if start is not None:
                    self.span(e["node"], "CHAIN", start, now, key=key, error=e.get("result") == "error")
            elif kind == "llm":
                usage = {k: e[k] for k in ("model", "tokensIn", "tokensOut", "cachedIn", "costUsd", "ms") if k in e}
                self.span(e.get("node") or "model", "LLM", now-int(1e6*e.get("ms", 0)), now, meta=usage)
            elif kind in {"interrupt", "resume", "error", "retry", "run.end"}:
                self.span(kind, "CHAIN", now, now, meta={"node": e.get("node", "")}, out=e.get("summary"), error=kind=="error")

    def _begin(self, run_id, name, kind, inp, parent_run_id):
        with self.lock:
            self.pending[str(run_id)] = (time.time_ns(), name, kind, self.hub.text.clean(inp) if self.detail else None,
                                        str(parent_run_id) if parent_run_id else None)

    def _end(self, run_id, out, error=False):
        with self.lock:
            part = self.pending.pop(str(run_id), None)
            if part:
                start, name, kind, inp, parent = part
                self.span(name, kind, start, time.time_ns(), key=str(run_id), parent=parent, inp=inp, out=out,
                          error=error, detail_only=kind=="MODEL_TEXT")

    def on_chain_start(self, serialized, inputs, *, run_id, parent_run_id=None, name=None, **kwargs):
        self._begin(run_id, name or "chain", "CHAIN", None, parent_run_id)

    def on_chain_end(self, outputs, *, run_id, **kwargs):
        self._end(run_id, None)

    def on_chain_error(self, error, *, run_id, **kwargs):
        self._end(run_id, type(error).__name__, True)

    def on_chat_model_start(self, serialized, messages, *, run_id, parent_run_id=None, **kwargs):
        if self.detail:
            self._begin(run_id, "model.messages", "MODEL_TEXT", [[message(m) for m in batch] for batch in messages], parent_run_id)

    def on_llm_end(self, response, *, run_id, **kwargs):
        if self.detail:
            self._end(run_id, [[message(g.message) if hasattr(g, "message") else g.text for g in batch] for batch in response.generations])

    on_llm_error = on_chain_error

    def on_tool_start(self, serialized, input_str, *, run_id, parent_run_id=None, inputs=None, **kwargs):
        self._begin(run_id, (serialized or {}).get("name") or "tool", "TOOL", inputs if inputs is not None else input_str, parent_run_id)

    def on_tool_end(self, output, *, run_id, **kwargs):
        self._end(run_id, message(output) if hasattr(output, "content") else output)

    on_tool_error = on_chain_error

    def finish(self, status):
        self.hub.submit(self.id, self.case, self.policy, self.tags, self.started, time.time_ns(), self.rows, status, self.dropped)
