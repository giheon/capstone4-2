"""Read a recorded agent conversation without reconstructing a provider request."""

import sqlite3
from contextlib import closing
from pathlib import Path

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from privframe.core.infra.events import _messages_sha
from privframe.service.errors import ServiceError


def _message(message):
    roles = {"human": "user", "ai": "assistant", "tool": "tool", "system": "system"}
    content = message.content
    omitted = 0
    if isinstance(content, list):
        text = []
        tool_ids = {c.get("id") for c in getattr(message, "tool_calls", []) if c.get("id")}
        for block in content:
            if isinstance(block, str):
                text.append(block)
            elif (
                isinstance(block, dict)
                and block.get("type") in ("text", "input_text", "output_text")
                and isinstance(block.get("text"), str)
            ):
                text.append(block["text"])
            elif not (
                isinstance(block, dict) and block.get("type") == "tool_use" and block.get("id") in tool_ids
            ):
                omitted += 1
        content = "\n".join(text)
    return {
        "role": roles.get(message.type, message.type),
        "content": content,
        "omittedBlocks": omitted,
        "calls": [{k: c.get(k) for k in ("id", "name", "args")} for c in getattr(message, "tool_calls", [])],
        "toolCallId": getattr(message, "tool_call_id", None),
    }


def _context_events(events, previous, current):
    """Related records in the preceding call window. Sequence alone does not prove dispatch."""
    rows = []
    for e in events:
        if not previous <= e["seq"] < current or e["kind"] not in ("message", "tool.call", "tool.result"):
            continue
        # Retain both source sequences without printing identical result and tool-message text twice.
        if (
            e["kind"] == "message"
            and e.get("role") == "tool"
            and rows
            and rows[-1]["kind"] == "tool.result"
            and e.get("tool") == rows[-1].get("tool")
            and e.get("text")
            and e["text"] == rows[-1].get("text")
        ):
            rows[-1]["messageSeq"] = e["seq"]
        else:
            rows.append(
                {k: e[k] for k in ("seq", "kind", "tool", "role", "args", "text", "summary") if k in e}
            )
    return rows


def model_history(database: Path, case_id: str, events: list[dict], seq: int, *, detailed: bool):
    current = next((e for e in events if e["seq"] == seq and e["kind"] == "llm"), None)
    if current is None:
        raise ServiceError(404, "모델 호출을 찾을 수 없습니다.")
    agent = current.get("agent")
    namespace = current.get("checkpointNamespace")
    agent_events = [e for e in events if agent and e.get("agent") == agent]
    # Old events carry only an agent name. Once a call identifies its instance,
    # unscoped contemporaneous messages cannot establish that they belong to it.
    scoped = [e for e in agent_events if not namespace or e.get("checkpointNamespace") == namespace]
    previous = next(
        (
            e
            for e in reversed(scoped)
            if e["seq"] < seq
            and e["kind"] == "llm"
            and e.get("node") == current.get("node")
        ),
        {},
    )
    result = {
        "messages": [],
        "reply": None,
        "priorCount": None,
        "related": [],
        "status": "available",
        "inputAmbiguous": False,
        "replyAmbiguous": False,
    }
    if agent:
        result["related"] = _context_events(scoped, previous.get("seq", 0), seq)
    if not detailed:
        result["status"] = "disabled"
        return result
    # Only this graph node records the pre-middleware analyst message state.
    if agent != "legal_analyst" or current.get("node") != "legal_analyst/model":
        return result
    fingerprint, count, reply_id = (current.get(k) for k in ("inputSha", "messagesIn", "messageId"))
    if (
        reply_id
        and sum(
            e["kind"] == "llm" and e.get("messageId") == reply_id
            for e in agent_events
            if not namespace or e.get("checkpointNamespace") in (None, namespace)
        )
        != 1
    ):
        reply_id = None
        result["replyAmbiguous"] = True
    if not (fingerprint or reply_id) or not database.is_file():
        return result
    input_sources, reply_sources = set(), set()
    serde = JsonPlusSerializer()
    try:
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            for scope, typ, blob in db.execute(
                "SELECT checkpoint_ns, type, checkpoint FROM checkpoints WHERE thread_id=? AND checkpoint_ns GLOB 'legal_analyst:*' "
                "AND instr(checkpoint_ns, '|')=0",
                (case_id,),
            ):
                if namespace and scope != namespace:
                    continue
                values = serde.loads_typed((typ, blob))["channel_values"]
                history = values.get("messages", [])
                if fingerprint and len(history) == count and _messages_sha(history) == fingerprint:
                    input_sources.add(scope)
                    rendered = [_message(m) for m in history]
                    if result["messages"] and rendered != result["messages"]:
                        result["inputAmbiguous"] = True
                    result["messages"] = rendered
                    n = previous.get("messagesIn")
                    if (
                        isinstance(n, int)
                        and 0 <= n < len(history)
                        and previous.get("messageId")
                        and history[n].id == previous["messageId"]
                        and _messages_sha(history[:n]) == previous.get("inputSha")
                    ):
                        result["priorCount"] = n
                if reply_id:
                    for m in history:
                        if m.type == "ai" and m.id == reply_id:
                            reply_sources.add(scope)
                            candidate = _message(m)
                            if result["reply"] is not None and candidate != result["reply"]:
                                result["replyAmbiguous"] = True
                            result["reply"] = candidate
    except (sqlite3.Error, ValueError, KeyError, TypeError, AttributeError):
        # A partial scan cannot establish uniqueness. Event history is still available.
        result.update(messages=[], reply=None, priorCount=None, status="unavailable")
    if reply_sources and input_sources and not input_sources.intersection(reply_sources):
        result["inputAmbiguous"] = True
    if result["inputAmbiguous"]:
        result.update(messages=[], priorCount=None)
    if result["replyAmbiguous"]:
        result["reply"] = None
    if result["messages"]:
        result["related"] = []
    return result
