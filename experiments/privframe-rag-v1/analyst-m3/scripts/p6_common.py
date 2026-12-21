"""Design 39: what the P6 scripts share. The key-chunk table (fixed, hash checked), the index chunks by both ids, the
evidence record a chunk becomes when the analyst is given it, and the run's timeline: every model call and every tool
result in the order they happened, with the evidence each result delivered (read from the result text and checked
against the run's evidence), the questions and answers and every finalize input (rejected ones included).

Free: reads the case folders, the corpus index file and the answers only. The thinking blocks are kept in the timeline
for the transcript but no metric and no judge reads them (§5 common rule)."""
from __future__ import annotations

import hashlib
import json
import re
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
from paths import CASES, DATA, RUNS  # noqa: E402

R39 = HERE.parent / "39-records"
R38 = HERE.parent / "38-records"
INDEX = DATA / "corpus" / "index" / "83c60240f7fd" / "chunks.jsonl"
KEY_SHA = "95d4b249d1ad944f"  # 39-records/setup/key-chunks.sha256, fixed 2026-12-09 before any F metric was computed
ID_LINE = re.compile(r"^\[([^\]\s]+#[^\]\s]+)\]", re.M)  # an evidence block starts its line with its id; "↳ … [pipa#제15조]" links do not
ARMS_38 = ["m3-m2a", "m3-p1", "m3-p2", "m3-p3", "m3-p4", "m3-p5"]
ARMS_39 = ["m3-p6a", "m3-p6b", "m3-p6c"]
NAMES = {"m3-m2a": "M2a", "m3-p1": "P1", "m3-p2": "P2", "m3-p3": "P3", "m3-p4": "P4", "m3-p5": "P5", "m3-p6a": "P6a", "m3-p6b": "P6b", "m3-p6c": "P6c"}


def key_table() -> dict[str, Any]:
    import yaml

    text = (R39 / "setup" / "key-chunks.yaml").read_text(encoding="utf-8")
    digest = hashlib.sha256(text.encode()).hexdigest()
    if not digest.startswith(KEY_SHA):
        raise SystemExit(f"핵심 청크표 해시가 고정값과 다름: {digest[:16]} ≠ {KEY_SHA}")
    return yaml.safe_load(text)


def eid(c: dict[str, Any]) -> str:
    return f"{c['doc_id']}#{c['unit_id']}" if c.get("whole") else f"{c['doc_id']}#{c['unit_id']}@{c['start']}"


@lru_cache(maxsize=1)
def chunks() -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """The index chunks by evidence id, and chunk id (`doc::unit::start`, the trace's) → evidence id."""
    by_eid: dict[str, dict[str, Any]] = {}
    to_eid: dict[str, str] = {}
    for line in INDEX.read_text(encoding="utf-8").splitlines():
        if line.strip():
            c = json.loads(line)
            by_eid[eid(c)] = c
            to_eid[c["chunk_id"]] = eid(c)
    return by_eid, to_eid


def as_record(c: dict[str, Any]) -> dict[str, Any]:
    """The evidence record the search tool makes of a chunk (knowledge.make_evidence, as miss_causes.as_evidence)."""
    from privframe.core.rag import knowledge

    authority = int(c["authority"]) if str(c.get("authority") or "").isdigit() else None
    return knowledge.make_evidence(c["doc_id"], c["unit_id"], c.get("citation") or "", c.get("label") or "", c["kind"], authority, c["text"], ref=eid(c), at=c.get("start"), path=c.get("path") or "")


_members: dict[tuple[str, ...], set[str]] = {}


def members(group: list[str], rules: dict[str, Any]) -> set[str]:
    """Every index chunk that, given to the analyst, counts as delivering the group (scoring.delivered, the official
    rule): the chunks the search would have to return. Evidence ids."""
    from privframe.service import scoring

    key = tuple(group)
    if key not in _members:
        by_eid, _ = chunks()
        _members[key] = {e for e, c in by_eid.items() if any(scoring.delivered(g, [as_record(c)], rules) for g in group)}
    return _members[key]


def records(label: str) -> list[dict[str, Any]]:
    out = []
    for line in (RUNS / f"{label}.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            r["label"] = label
            r["name"] = r["item"].partition("/")[2] + (f"@{r['variant']}" if r.get("variant") else "")
            out.append(r)
    return out


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path.exists() else []


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content or [])


def finalize_status(content: str) -> str:
    first = content.strip().splitlines()[0] if content.strip() else ""
    return "accepted" if first.startswith("제출이 접수됨") else "rejected" if "접수되지 않음" in first else "other"


def timeline(case_id: str, evidence: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The run in the order it happened. `evidence` is the run's state evidence (everything the analyst was given):
    a tool result's delivered ids are the ids that start a block of its text and are in it."""
    folder = CASES / case_id
    if not (folder / "analyst" / "messages.jsonl").exists():  # a design-39 run gets it from p6_records.py: run that first
        raise SystemExit(f"{case_id}: analyst/messages.jsonl 없음 — p6_records.py를 먼저 돌린다")
    messages = _jsonl(folder / "analyst" / "messages.jsonl")
    events = _jsonl(folder / "events.jsonl")
    llm = {e["messageId"]: e for e in events if e.get("kind") == "llm" and e.get("node") == "legal_analyst/model"}
    results = {e["call"]: e for e in events if e.get("kind") == "tool.result" and str(e.get("agent") or "").startswith("legal_analyst")}
    entries: list[dict[str, Any]] = []
    seen: set[str] = set()
    model_calls = 0
    for message in messages:
        kind = message["type"]
        if kind == "human":
            text = _text(message["content"])
            entries.append({"kind": "observation", "chars": len(text), "sha": hashlib.sha256(text.encode()).hexdigest()[:16]})
        elif kind == "ai":
            model_calls += 1
            blocks = message["content"] if isinstance(message["content"], list) else [{"type": "text", "text": message["content"]}]
            event = llm.get(message["id"]) or {}
            entries.append({
                "kind": "model", "call": model_calls, "seq": int(event["seq"]) if event.get("seq") is not None else None,
                "text": "".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"),
                "thinking": "".join(b.get("thinking", "") for b in blocks if isinstance(b, dict) and b.get("type") == "thinking"),
                "redactedThinking": sum(1 for b in blocks if isinstance(b, dict) and b.get("type") == "redacted_thinking"),
                "toolCalls": [{"id": t["id"], "name": t["name"], "args": t["args"]} for t in message.get("toolCalls") or []],
                "tokensIn": int(event.get("tokensIn") or 0) + int(event.get("cachedIn") or 0), "tokensOut": int(event.get("tokensOut") or 0),
                "stop": event.get("stop") or message.get("stop"),
            })  # fmt: skip
        elif kind == "tool":
            content = _text(message["content"])
            ids = list(dict.fromkeys(i for i in ID_LINE.findall(content) if i in evidence))
            new = [i for i in ids if i not in seen]
            seen.update(ids)
            event = results.get(message.get("toolCallId")) or {}
            entries.append({
                "kind": "tool", "call": message.get("toolCallId"), "name": message.get("name"), "seq": int(event["seq"]) if event.get("seq") is not None else None,
                "afterModelCall": model_calls, "status": message.get("status"), "content": content, "delivered": ids, "new": new,
                "finalize": finalize_status(content) if message.get("name") == "finalize" else None,
            })  # fmt: skip
    # a tool result is read by the next model call: that call is where each id first entered the analyst's input
    first_input: dict[str, int | None] = {}
    for n, entry in enumerate(entries):
        if entry["kind"] == "tool":
            nxt = next((e["call"] for e in entries[n + 1 :] if e["kind"] == "model"), None)
            for i in entry["new"]:
                first_input[i] = nxt
    return {"case": case_id, "entries": entries, "unplaced": sorted(set(evidence) - seen), "firstInput": first_input, "modelCalls": model_calls}


def call_of(entries: list[dict[str, Any]], call_id: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """The model entry that made a tool call and the call itself."""
    for e in entries:
        if e["kind"] == "model":
            for t in e["toolCalls"]:
                if t["id"] == call_id:
                    return e, t
    return None, None


def finalizes(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every finalize the analyst sent, in order: the input as sent, the model call, the result and its status."""
    out = []
    for e in entries:
        if e["kind"] == "tool" and e["name"] == "finalize":
            model, call = call_of(entries, e["call"])
            out.append({"call": e["call"], "modelCall": model["call"] if model else None, "seq": e["seq"], "status": e["finalize"], "result": e["content"], "input": (call or {}).get("args") or {}})
    return out


def asks(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every ask_user call: the questions as written and the answer text the analyst got back."""
    out = []
    for e in entries:
        if e["kind"] == "tool" and e["name"] == "ask_user":
            model, call = call_of(entries, e["call"])
            out.append({"call": e["call"], "modelCall": model["call"] if model else None, "seq": e["seq"], "input": (call or {}).get("args") or {}, "result": e["content"], "ids": re.findall(r"^- (Q\d+) ·", e["content"], re.M)})
    return out
