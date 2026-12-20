"""One observed execution segment. Local cost events are the sole accounting source."""

import hashlib
import json
from functools import lru_cache
from pathlib import Path
import threading
import time
import uuid

from langchain_core.callbacks import BaseCallbackHandler

from .policy import Recording


@lru_cache(maxsize=1)
def source_versions():
    """Fingerprint the installed Python sources and the prompt modules once per process."""
    root = Path(__file__).resolve().parents[1]
    harness = hashlib.sha256()
    prompts = hashlib.sha256()
    for file in sorted(root.rglob("*.py")):
        name = file.relative_to(root).as_posix()
        if name.startswith("observability/"):
            continue
        content = name.encode() + bytes([0]) + file.read_bytes()
        harness.update(content)
        if "prompt" in name:
            prompts.update(content)
    return {"harnessVersion": harness.hexdigest()[:16], "promptSourceVersion": prompts.hexdigest()[:16]}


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
        self.tags = {
            k: v
            for k in (
                "profileId",
                "configHash",
                "experiment",
                "labRun",
                "variantId",
                "datasetItem",
                "forkedFrom",
            )
            if (v := case.meta.get(k) or case.detail.get(k))
        }
        self.tags.update(source_versions())
        self.tags["caseId"] = case.id
        if case.services:
            self.tags["configuredModels"] = {
                k: p.candidate.ref
                for k, p in case.services.profile.parts.items()
                if k.startswith(("llm.", "vlm.")) and p.candidate.ref
            }
        self.tags["components"] = (
            {s: p.candidate.id for s, p in case.services.profile.parts.items()} if case.services else {}
        )
        self.started = time.time_ns()
        self.rows = []
        self.pending = {}
        self.model_runs = {}
        self.bytes = 0
        self.dropped = 0
        self.lock = threading.RLock()
        self.detail = policy.level == "detail"

    def span(
        self,
        name,
        kind,
        start,
        end,
        *,
        key=None,
        parent=None,
        meta=None,
        inp=None,
        out=None,
        error=False,
        detail_only=False,
    ):
        try:
            row = dict(
                id=key or uuid.uuid4().hex,
                parent=parent,
                name=name,
                kind=kind,
                start=start,
                end=end,
                meta=meta or {},
                error=error,
                detailOnly=detail_only,
            )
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
        with self.lock:
            if kind == "llm":
                usage = {
                    k: e[k]
                    for k in ("model", "tokensIn", "tokensOut", "cachedIn", "costUsd", "ms", "messageId")
                    if k in e
                }
                self.span(e.get("node") or "model", "LLM", now - int(1e6 * e.get("ms", 0)), now, meta=usage)
            elif kind in {"interrupt", "resume", "error", "retry", "run.end"}:
                self.span(
                    kind,
                    "CHAIN",
                    now,
                    now,
                    meta={"node": e.get("node", "")},
                    out=e.get("summary"),
                    error=kind == "error",
                )

    def retrieval(self, start, end, row):
        parent = uuid.uuid4().hex
        self.span(
            "rag.search",
            "RETRIEVER",
            start,
            end,
            key=parent,
            meta={"queryCount": len(row["queries"]), "resultCount": len(row["result"])},
            inp={"queries": row["queries"], "k": row["k"], "kinds": row["kinds"]},
            out=row,
        )
        if not self.detail:
            return
        for step in row["steps"]:
            for stage in ("dense", "bm25", "fused", "reranked"):
                ranking = step.get(stage)
                if ranking is not None:
                    # Rankings are captured by the index at search completion; individual stage timers do not exist.
                    self.span(
                        "rag." + stage,
                        "RERANKER" if stage == "reranked" else "RETRIEVER",
                        end,
                        end,
                        parent=parent,
                        inp=step.get("query"),
                        out={
                            "ranking": ranking,
                            "result": [v if isinstance(v, str) else v[0] for v in ranking],
                        },
                        detail_only=True,
                    )

    def _begin(self, run_id, name, kind, inp, parent_run_id):
        with self.lock:
            self.pending[str(run_id)] = (
                time.time_ns(),
                name,
                kind,
                self.hub.text.clean(inp) if self.detail else None,
                str(parent_run_id) if parent_run_id else None,
            )

    def _end(self, run_id, out, error=False):
        with self.lock:
            part = self.pending.pop(str(run_id), None)
            if part:
                start, name, kind, inp, parent = part
                self.span(
                    name,
                    kind,
                    start,
                    time.time_ns(),
                    key=str(run_id),
                    parent=parent,
                    inp=inp,
                    out=out,
                    error=error,
                    detail_only=kind == "MODEL_TEXT",
                )

    def on_chain_start(self, serialized, inputs, *, run_id, parent_run_id=None, name=None, **kwargs):
        self._begin(run_id, name or "chain", "CHAIN", None, parent_run_id)

    def on_chain_end(self, outputs, *, run_id, **kwargs):
        self._end(run_id, None)

    def on_chain_error(self, error, *, run_id, **kwargs):
        from langgraph.errors import GraphBubbleUp

        self._end(run_id, type(error).__name__, not isinstance(error, GraphBubbleUp))

    def on_chat_model_start(self, serialized, messages, *, run_id, parent_run_id=None, **kwargs):
        payload = None
        if self.detail:
            payload = {
                "messages": [[message(m) for m in batch] for batch in messages],
                "tools": (kwargs.get("invocation_params") or {}).get("tools", []),
            }
        self._begin(run_id, "model.messages", "MODEL_TEXT", payload, parent_run_id)

    def on_llm_end(self, response, *, run_id, **kwargs):
        with self.lock:
            part = self.pending.get(str(run_id))
            if part:
                for batch in response.generations:
                    for g in batch:
                        if mid := getattr(getattr(g, "message", None), "id", None):
                            self.model_runs[mid] = (str(run_id), part[0], time.time_ns(), part[4])
            if self.detail:
                self._end(
                    run_id,
                    [
                        [message(g.message) if hasattr(g, "message") else g.text for g in batch]
                        for batch in response.generations
                    ],
                )
            else:
                self.pending.pop(str(run_id), None)

    def on_llm_error(self, error, *, run_id, **kwargs):
        with self.lock:
            part = self.pending.pop(str(run_id), None)
            if part:
                self.span(
                    "model.error",
                    "CHAIN",
                    part[0],
                    time.time_ns(),
                    key=str(run_id),
                    parent=part[4],
                    inp=part[3],
                    out=type(error).__name__,
                    error=True,
                )

    def on_tool_start(self, serialized, input_str, *, run_id, parent_run_id=None, inputs=None, **kwargs):
        self._begin(
            run_id,
            (serialized or {}).get("name") or "tool",
            "TOOL",
            inputs if inputs is not None else input_str,
            parent_run_id,
        )

    def on_tool_end(self, output, *, run_id, **kwargs):
        self._end(run_id, message(output) if hasattr(output, "content") else output)

    on_tool_error = on_chain_error

    def finish(self, status):
        # Usage is emitted by the existing billing code. Join the native callback only on an exact message ID.
        for row in self.rows:
            if row["kind"] == "LLM":
                mid = row["meta"].pop("messageId", None)
                if matched := self.model_runs.get(mid):
                    row["id"], row["start"], row["end"], row["parent"] = matched
        self.hub.submit(
            self.id,
            self.case,
            self.policy,
            self.tags,
            self.started,
            time.time_ns(),
            self.rows,
            status,
            self.dropped,
        )
