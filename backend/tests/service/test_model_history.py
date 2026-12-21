import json
import sqlite3

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from privframe.core.infra.events import _messages_sha


def test_checkpoint_lookup_keeps_run_agent_and_call_boundaries(tmp_path):
    from privframe.service.model_history import model_history

    db = tmp_path / "checkpoints.sqlite"
    human = HumanMessage(content="observation")
    prev = AIMessage(
        content="",
        id="model-one",
        tool_calls=[{"id": "search", "name": "search_law", "args": {"query": "law"}}],
    )
    tool = ToolMessage(content="law returned", tool_call_id="search")
    reply = AIMessage(
        content="",
        id="model-two",
        tool_calls=[{"id": "ask", "name": "ask_user", "args": {"question": "purpose?"}}],
    )
    messages = [human, prev, tool]
    with sqlite3.connect(db) as connection:
        connection.execute("create table checkpoints(thread_id, checkpoint_ns, type, checkpoint)")
        for run, ns, seq in [
            ("case", "legal_analyst:a", [human]),
            ("case", "legal_analyst:a", messages),
            ("case", "legal_analyst:a", messages),
            (
                "case",
                "legal_analyst:a",
                messages + [reply, ToolMessage(content="future answer", tool_call_id="ask")],
            ),
            ("parent", "legal_analyst:a", [AIMessage(content="parent secret", id="model-two")]),
            ("case", "planner:b", [AIMessage(content="other agent", id="model-two")]),
        ]:
            connection.execute(
                "insert into checkpoints values(?,?,?,?)",
                (run, ns, *JsonPlusSerializer().dumps_typed({"channel_values": {"messages": seq}})),
            )

    def call(n, history, id):
        return dict(
            seq=n,
            kind="llm",
            agent="legal_analyst",
            node="legal_analyst/model",
            messagesIn=len(history),
            inputSha=_messages_sha(history),
            messageId=id,
        )

    events = [
        call(1, [human], "model-one"),
        dict(seq=2, agent="legal_analyst", kind="tool.call", tool="search_law", args="law"),
        dict(seq=3, agent="legal_analyst", kind="message", role="tool", text="law returned"),
        call(4, messages, "model-two"),
        dict(seq=5, agent="legal_analyst", kind="tool.call", tool="ask_user", args="purpose?"),
        dict(seq=6, agent="legal_analyst", kind="tool.result", text="future answer"),
    ]
    result = model_history(db, "case", events, 4, detailed=True)
    assert [m["role"] for m in result["messages"]] == ["user", "assistant", "tool"]
    assert result["priorCount"] == 1 and result["messages"][2]["content"] == "law returned"
    assert result["reply"]["calls"] == [{"id": "ask", "name": "ask_user", "args": {"question": "purpose?"}}]
    for forbidden in ("future answer", "other agent", "parent secret"):
        assert forbidden not in json.dumps(result)
    reused = [*events, call(8, messages, "model-two")]
    ambiguous = model_history(db, "case", reused, 4, detailed=True)
    assert ambiguous["messages"] and ambiguous["reply"] is None and ambiguous["replyAmbiguous"]
    # Missing identifiers permit chronology, never verified input or a linked response.
    legacy = events.copy()
    legacy[3] = {k: v for k, v in events[3].items() if k not in ("inputSha", "messageId")}
    result = model_history(db, "case", legacy, 4, detailed=True)
    assert not result["messages"] and result["reply"] is None
    assert [e["seq"] for e in result["related"]] == [2, 3]
    assert model_history(db, "case", events, 4, detailed=False)["messages"] == []


def test_archived_r01_second_call_matches_stored_questions_and_only_prior_input():
    from pathlib import Path
    from privframe.service.model_history import model_history

    case = Path("data/cases/eval_1211175750_a417")
    if not case.exists():
        pytest.skip("private archive unavailable")
    events = [json.loads(line) for line in (case / "events.jsonl").read_text().splitlines()]
    result = model_history(case.parent / "checkpoints.sqlite", case.name, events, 35, detailed=True)
    assert len(result["messages"]) == 3 and result["priorCount"] == 1
    assert result["messages"][1]["calls"][0]["name"] == "search_law"
    assert result["messages"][2]["content"] == next(e["text"] for e in events if e["seq"] == 31)
    call = result["reply"]["calls"][0]
    assert call["name"] == "ask_user" and len(call["args"]["questions"]) == 4


def test_read_policy_uses_setting_at_creation_not_current_process(workspace, monkeypatch):
    from tests.conftest import manager_for

    core, clip = workspace
    manager = manager_for(core)
    try:
        monkeypatch.setenv("PRIVFRAME_FULL_RECORDS", "1")
        case = manager.create(clip, "clip.mp4", start=False)
        opted_out = manager.create(clip, "clip.mp4", start=False, notes={"fullRecords": False})
        monkeypatch.delenv("PRIVFRAME_FULL_RECORDS")
        assert case.meta["fullRecords"] is True and opted_out.meta["fullRecords"] is False
    finally:
        manager.close()


def test_interleaved_instances_of_the_same_agent_keep_their_own_model_input():
    from privframe.core.infra.events import RunEventNormalizer

    stream = RunEventNormalizer()
    for instance in ("A", "B"):
        stream.feed(
            ("legal_analyst:" + instance,),
            "tasks",
            {"name": "model", "id": instance, "input": {"messages": [HumanMessage(content=instance)]}},
        )
    for instance in ("A", "B"):
        reply = AIMessage(
            content="answer",
            id="reply-" + instance,
            usage_metadata={"input_tokens": 1, "output_tokens": 1, "total_tokens": 2},
        )
        stream.feed(("legal_analyst:" + instance,), "updates", {"model": {"messages": [reply]}})
    calls = [e for e in stream.events if e["kind"] == "llm"]
    assert [c["inputSha"] for c in calls] == [_messages_sha([HumanMessage(content=i)]) for i in ("A", "B")]
    assert [c["checkpointNamespace"] for c in calls] == ["legal_analyst:A", "legal_analyst:B"]


def test_nontext_blocks_are_counted_without_exposing_payload():
    from privframe.service.model_history import _message

    message = AIMessage(
        content=[{"type": "text", "text": "visible"}, {"type": "private_block", "data": "excluded"}]
    )
    projection = _message(message)
    assert projection["content"] == "visible" and "excluded" not in json.dumps(projection)
    assert projection["omittedBlocks"] == 1


def test_model_message_dedup_stays_inside_its_invocation():
    from privframe.core.infra.events import RunEventNormalizer

    stream = RunEventNormalizer()
    reply = AIMessage(
        content="ok",
        id="provider-reused",
        usage_metadata={"input_tokens": 1, "output_tokens": 1, "total_tokens": 2},
    )
    for ns in ("legal_analyst:1", "legal_analyst:1", "planner:2"):
        stream.feed((ns,), "updates", {"model": {"messages": [reply]}})
    assert [e["agent"] for e in stream.events if e["kind"] == "llm"] == ["legal_analyst", "planner"]
