"""Regression cases for call boundaries that cross a human answer, replay or recorder setting."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableLambda
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel

from privframe.core.analyst.agents.analyst import AnalystControl, AnalystDeps, AnalystState
from privframe.core.infra import call_records as archive, runtime
from privframe.core.infra.events import RunEventNormalizer
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
from privframe.core.infra.settings import CoreSettings
from privframe.observability.policy import Recording
from privframe.observability.trace import Segment
from privframe.service.inspector import dispatch_detail
from tests.conftest import PIPELINE, SERVICE_DEFAULT
from tests.infra.test_local_call_records import endpoint, openai_model, single_record


def services(root):
    return runtime.Services(
        CoreSettings(_env_file=None, openai_api_key="test"),
        resolve(load_catalog(PIPELINE), load_profile(PIPELINE, SERVICE_DEFAULT), {}),
        runtime.CostMeter(10),
        records_dir=root,
    )


def test_rebuilt_analyst_after_checkpoint_resume_compares_both_wire_requests(tmp_path, monkeypatch):
    @tool
    def lookup(term: str) -> str:
        """Ask the user how to interpret the term."""
        return interrupt(term)

    # A legal_analyst graph node rebuilds its agent on each invocation, including resume.
    class CaptureOnly(AgentMiddleware):
        state_schema = AnalystState

        def __init__(self, deps):
            self.control = AnalystControl(deps)

        def wrap_model_call(self, request, handler):
            return self.control.wrap_model_call(request, handler)

    with endpoint("openai") as (url, received):
        model = openai_model(url, tmp_path, monkeypatch)

        def legal_analyst(state):
            deps = AnalystDeps(services(tmp_path), None, None, None, [], [])
            agent = create_agent(model, tools=[lookup], middleware=[CaptureOnly(deps)])
            return agent.invoke(state)

        graph = StateGraph(MessagesState)
        graph.add_node(legal_analyst)
        graph.add_edge(START, "legal_analyst")
        graph.add_edge("legal_analyst", END)
        app = graph.compile(checkpointer=InMemorySaver())
        config = {"configurable": {"thread_id": "case-1"}}
        paused = app.invoke({"messages": [HumanMessage("질문")]}, config)
        assert paused["__interrupt__"] and len(received) == 1
        done = app.invoke(Command(resume="사용자 답변"), config)
    assert len(received) == 2
    records = {
        d["message"]: dispatch_detail(f, d)
        for f in (tmp_path / "local-calls/calls").glob("*.json")
        if (d := json.loads(f.read_bytes()))
    }
    first, second = [records[m.id] for m in done["messages"] if isinstance(m, AIMessage)]
    assert first["baseline"] == "first"
    assert first["attempts"][0]["request"] == received[0]
    assert second["attempts"][0]["request"] == received[1]
    assert second["baseline"] == "previous" and second["previousCall"] == first["id"]
    assert "사용자 답변" in str(second["attempts"][0]["changes"])
    assert "사용자 답변" not in str(received[0])


def test_overlap_keeps_a_retained_message_separate_from_the_previous_request(tmp_path):
    # Start two overlapping calls, after a known serial call. Then a later
    # input refers back to its response, skipping both overlapping calls.
    token = archive.conversation.set(archive.Conversation())
    try:

        def call(messages):
            c = archive.Call(tmp_path, "llm.analyst", messages)
            c.data["attempts"] = [
                {"body": archive.pack(tmp_path, {"messages": [m.content for m in messages]})}
            ]
            return c

        def complete(c, message):
            c.data.update(status="complete", message=message)
            c.save()
            c.close()

        old = call([HumanMessage("root")])
        complete(old, "origin")
        referring = [AIMessage("old text", id="origin")]
        left = call(referring)
        right = call(referring)
        complete(left, "left")
        complete(right, "right")
        after = call(referring)
        complete(after, "after")
        for c in [right, after]:
            detail = dispatch_detail(c.path, c.data)
            assert detail["baseline"] == "unknown" and "changes" not in detail["attempts"][0]
            assert detail["referencedCall"] == old.id
        assert dispatch_detail(left.path, left.data)["previousCall"] == old.id
        serial = call(referring)
        complete(serial, "serial")
        detail = dispatch_detail(serial.path, serial.data)
        assert detail["baseline"] == "previous" and detail["previousCall"] == after.id
        assert detail["referencedCall"] == old.id
        # No candidate from another conversation/slot can supply a reference.
        for key, value in [("conversation", "different"), ("slot", "llm.planner")]:
            detail = dispatch_detail(after.path, {**after.data, key: value})
            assert detail["baseline"] == "unknown" and not detail.get("referencedCall")
    finally:
        archive.conversation.reset(token)


def test_parallel_sdk_responses_do_not_become_a_serial_baseline(tmp_path, monkeypatch):
    token = archive.conversation.set(archive.Conversation())
    try:
        with endpoint("openai", overlap=True) as (url, received):
            model = openai_model(url, tmp_path, monkeypatch)
            start = [HumanMessage("시작")]
            origin = model.invoke(start)
            messages = [*start, origin, ToolMessage("사과 검색 결과", tool_call_id="tool-1")]
            model.batch([messages, messages])
            final = model.invoke([*messages, HumanMessage("병렬 호출 후 질문")])
    finally:
        archive.conversation.reset(token)
    calls = {
        d["message"]: dispatch_detail(f, d)
        for f in (tmp_path / "local-calls/calls").glob("*.json")
        if (d := json.loads(f.read_bytes()))
    }
    actual = calls[final.id]
    assert actual["baseline"] == "unknown"
    assert actual["referencedCall"] == calls[origin.id]["id"]
    assert actual["attempts"][0]["request"] == received[3]
    assert "changes" not in actual["attempts"][0]


class Answer(BaseModel):
    text: str


def test_structured_call_keeps_native_cost_parent_and_timestamps_with_recording_off(tmp_path, monkeypatch):
    runs = []
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "false")
    for enabled in [True, False]:
        svc = services(tmp_path / "on" if enabled else None)
        hub = SimpleNamespace(settings=SimpleNamespace(queue_bytes=2**20), submit=lambda *args: None)
        case = SimpleNamespace(id="case", meta={}, detail={}, services=svc)
        segment = Segment(hub, case, Recording(level="basic"))
        monkeypatch.setattr(runtime, "emit", lambda kind, **row: segment.event(dict(kind=kind, **row)))
        with endpoint("openai", structured={"text": "답"}) as (url, wire):
            monkeypatch.setenv("OPENAI_API_BASE", url)
            chain = RunnableLambda(
                lambda _: runtime.call_json(
                    svc, "llm.planner", Answer, [HumanMessage("질문")], node="plan", agent="planner"
                )
            )
            result = chain.invoke({}, config={"callbacks": [segment]})
        segment.finish("ok")
        (row,) = [s for s in segment.rows if s["kind"] == "LLM"]
        (native,) = segment.model_runs.values()
        assert (row["id"], row["start"], row["end"], row["parent"]) == native
        assert any(s["id"] == row["parent"] for s in segment.rows)
        assert "input" not in row and "output" not in row
        runs.append((wire, result, row["meta"]["costUsd"], svc.cost.spent))
    assert runs[0] == runs[1]
    assert [p.name for p in tmp_path.iterdir()] == ["on"]


def test_same_tool_call_preserves_changed_result_and_scopes_exact_replays():
    norm = RunEventNormalizer()

    def send(text, *, agent="lead", name="lookup", status="success", blocked=False, call="shared", mid=None):
        message = ToolMessage(
            text, name=name, status=status, tool_call_id=call, id=mid, additional_kwargs={"blocked": blocked}
        )
        norm.feed((agent + ":task",), "updates", {"tools": {"messages": [message]}})

    send("실패", status="error")
    send("성공", mid="first")
    send("성공", mid="replayed")
    send("성공", status="error")
    send("성공", status="error", blocked=True)
    send("성공", agent="researcher")
    send("성공", name="ask_user")
    send("익명", call="")
    send("익명", call="")
    rows = [r for r in norm.events if r["kind"] == "tool.result"]
    assert [(r["agent"], r["tool"], r["text"], r["ok"], bool(r.get("blocked"))) for r in rows] == [
        ("lead", "lookup", "실패", False, False),
        ("lead", "lookup", "성공", True, False),
        ("lead", "lookup", "성공", False, False),
        ("lead", "lookup", "성공", False, True),
        ("researcher", "lookup", "성공", True, False),
        ("lead", "ask_user", "성공", True, False),
        ("lead", "lookup", "익명", True, False),
        ("lead", "lookup", "익명", True, False),
    ]
    assert [r["text"] for r in norm.events if r["kind"] == "message"] == [r["text"] for r in rows]


@pytest.mark.parametrize("asynchronous", [False, True])
def test_empty_public_stream_finishes_with_caller_error(tmp_path, monkeypatch, asynchronous):
    async def read(model):
        return [m async for m in model.astream("empty")]

    errors = []
    for root in [None, tmp_path]:
        with endpoint("openai", empty_stream=True) as (url, wire):
            model = openai_model(url, root, monkeypatch)
            with pytest.raises(ValueError) as err:
                asyncio.run(read(model)) if asynchronous else list(model.stream("empty"))
            errors.append(str(err.value))
    record = single_record(tmp_path)
    assert errors[0] == errors[1]
    assert record["attempts"][0]["request"] == wire[0]
    assert record["status"] == "error" and record["error"] == "ValueError"
    assert "output" not in record


def test_partial_stream_records_where_output_media_was_excluded(tmp_path):
    from langchain_core.messages import AIMessageChunk

    call = archive.Call(tmp_path, "llm.analyst", [HumanMessage("test")])
    call.chunks.append(
        AIMessageChunk(
            content=[
                {"type": "text", "text": "prefix"},
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,hidden"}},
            ]
        )
    )
    call.failed(ValueError("broken"))
    detail = dispatch_detail(call.path, call.data)
    assert detail["status"] == "partial"
    assert detail["outputOmissions"] == ["/0/content/1/image_url/url"]
    assert "hidden" not in str(detail["output"])


def test_transcript_index_identifies_tool_and_assistant_messages_independently(tmp_path):
    from privframe.service.inspector import records

    folder = tmp_path / "analyst"
    folder.mkdir()
    rows = [{"id": "shared", "type": role, "content": role} for role in ("ai", "tool")]
    (folder / "messages.jsonl").write_text("\n".join(json.dumps(row) for row in rows))
    indexed = [record.describe(tmp_path) for record in records(tmp_path)]
    assert [(r["message"], r["role"]) for r in indexed] == [("shared", "ai"), ("shared", "tool")]
