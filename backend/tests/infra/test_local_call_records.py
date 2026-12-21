"""No credentials or provider traffic. Compare requests received by HTTP with the local archive."""

import asyncio
import json
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading

import pytest
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage

from privframe.core.infra import call_records as archive
from privframe.core.infra.llm import chat_model
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
from privframe.core.infra.settings import CoreSettings
from privframe.service.inspector import dispatch_detail
from tests.conftest import PIPELINE, SERVICE_DEFAULT


@contextmanager
def endpoint(adapter, *, retry_once=False, broken_stream=False, empty_stream=False, structured=None, overlap=False):
    received = []
    overlap_started = threading.Barrier(2) if overlap else None

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append(body)
            n = len(received)
            mid = f"msg-{n}"
            if overlap_started and n in (2, 3):
                overlap_started.wait(timeout=10)
            if retry_once and n == 1:
                self.send_response(503)
                self.send_header("Retry-After", "0")
                self.end_headers()
                return
            if body.get("stream"):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                if empty_stream:
                    self.wfile.write(b"data: [DONE]\n\n")
                    return
                part = dict(
                    id=mid,
                    object="chat.completion.chunk",
                    created=1,
                    model=body["model"],
                    choices=[
                        dict(index=0, delta={"role": "assistant", "content": "부분 응답"}, finish_reason=None)
                    ],
                )
                self.wfile.write(b"data: " + json.dumps(part).encode() + b"\n\n")
                self.wfile.write(b"data: invalid\n\n" if broken_stream else b"data: [DONE]\n\n")
                return
            if adapter == "anthropic":
                payload = dict(
                    id=mid,
                    type="message",
                    role="assistant",
                    model=body["model"],
                    content=[
                        {"type": "tool_use", "id": "tool-1", "name": "lookup", "input": {"term": "사과"}}
                    ]
                    if n == 1
                    else [{"type": "text", "text": "확인"}],
                    stop_reason="tool_use" if n == 1 else "end_turn",
                    usage={"input_tokens": 4, "output_tokens": 2},
                )
            else:
                msg = dict(role="assistant", content="확인" if n > 1 else "")
                if n == 1:
                    msg["tool_calls"] = [
                        dict(
                            id="tool-1",
                            type="function",
                            function=dict(name="lookup", arguments='{"term":"사과"}'),
                        )
                    ]
                if structured is not None:
                    msg = {"role": "assistant", "content": json.dumps(structured)}
                payload = dict(
                    id=mid,
                    object="chat.completion",
                    created=1,
                    model=body["model"],
                    provider="local",
                    system_fingerprint="test",
                    choices=[dict(index=0, message=msg, finish_reason="tool_calls" if "tool_calls" in msg else "stop")],
                    usage=dict(prompt_tokens=4, completion_tokens=2, total_tokens=6),
                )
            data = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", received
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@pytest.mark.parametrize("adapter", ["openrouter", "anthropic", "openai"])
def test_wire_capture_matches_received_json(adapter, tmp_path, monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "false")
    settings = CoreSettings(
        _env_file=None, openai_api_key="test", openrouter_api_key="test", anthropic_api_key="test"
    )
    overrides = {"llm.analyst": "claude-sonnet-5-5-api"} if adapter == "anthropic" else {}
    profile = resolve(
        load_catalog(PIPELINE),
        load_profile(PIPELINE, SERVICE_DEFAULT if adapter == "openai" else "baseline-v2"),
        overrides,
    )
    part = profile.part("llm.planner" if adapter == "openai" else "llm.analyst")
    assert part.candidate.adapter == adapter
    with endpoint(adapter) as (url, received):
        for env in ["OPENAI_API_BASE", "ANTHROPIC_BASE_URL", "OPENROUTER_API_BASE"]:
            monkeypatch.setenv(env, url)

        def lookup(term: str) -> str:
            """Find a term."""
            return term

        model = chat_model(part, settings, records_dir=tmp_path).bind_tools([lookup])
        messages = [SystemMessage("운영 지침"), HumanMessage("질문")]
        token = archive.conversation.set(archive.Conversation())
        try:
            one = model.invoke(messages)
            two = model.invoke([*messages, one, ToolMessage("검색 결과", tool_call_id="tool-1")])
        finally:
            archive.conversation.reset(token)
    files = list((tmp_path / "local-calls/calls").glob("*.json"))
    calls = {c["message"]: dispatch_detail(f, c) for f in files for c in [json.loads(f.read_bytes())]}
    assert len(received) == len(calls) == 2
    assert calls[one.id]["attempts"][0]["request"] == received[0]
    second = calls[two.id]
    assert second["attempts"][0]["request"] == received[1]
    assert second["baseline"] == "previous" and second["attempts"][0]["changes"]
    assert second["output"][0]["content"] == two.model_dump(mode="json")["content"]
    assert calls[one.id]["toolIds"] == ["tool-1"]
    assert second["attempts"][0]["inputToolIds"] == ["tool-1"]
    stored = [json.loads(f.read_bytes())["attempts"][0]["body"] for f in files]
    assert stored[0]["tools"] == stored[1]["tools"]
    assert not list((tmp_path / "local-calls").rglob("*.tmp"))


def test_redaction_diff_and_loss(tmp_path):
    omissions = []
    body = archive.cleaned(
        {
            "messages": [
                {"image_url": "data:image/jpeg;base64,xyz"},
                {"source": {"type": "base64", "data": "xyz"}},
            ],
            "api_key": "secret",
            "tools": [],
        },
        omissions,
    )
    assert "xyz" not in str(body) and "secret" not in str(body) and len(omissions) == 3
    stored = archive.pack(tmp_path, {"messages": ["a", "a", "b"]})
    assert len(set(stored["messages"]["list"])) == 2
    assert archive.unpack(tmp_path, stored) == {"messages": ["a", "a", "b"]}
    assert {
        v["operation"]
        for v in archive.diff(
            {"messages": ["a", "a", "b"], "tools": ["x"]}, {"messages": ["b", "a"], "system": "new"}
        )
    } >= {"insert", "delete"}
    (tmp_path / "parts" / stored["messages"]["list"][0]).unlink()
    with pytest.raises(OSError):
        archive.unpack(tmp_path, stored)


def openai_model(url, root, monkeypatch):
    monkeypatch.setenv("OPENAI_API_BASE", url)
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "false")
    profile = resolve(load_catalog(PIPELINE), load_profile(PIPELINE, SERVICE_DEFAULT), {})
    return chat_model(
        profile.part("llm.planner"), CoreSettings(_env_file=None, openai_api_key="test"), records_dir=root
    )


def single_record(root):
    (file,) = (root / "local-calls/calls").glob("*.json")
    return dispatch_detail(file, json.loads(file.read_bytes()))


def test_async_retry_is_one_call(tmp_path, monkeypatch):
    with endpoint("openai", retry_once=True) as (url, received):
        model = openai_model(url, tmp_path, monkeypatch)
        answer = asyncio.run(model.ainvoke("재시도"))
    record = single_record(tmp_path)
    assert [a["httpStatus"] for a in record["attempts"]] == [503, 200]
    assert [a["request"] for a in record["attempts"]] == received
    assert record["output"][0]["content"] == answer.content


@pytest.mark.parametrize("broken", [False, True])
def test_public_stream_preserves_partial_output(tmp_path, monkeypatch, broken):
    with endpoint("openai", broken_stream=broken) as (url, received):
        stream = openai_model(url, tmp_path, monkeypatch).stream("스트리밍")
        if broken:
            with pytest.raises(ValueError):
                list(stream)
        else:
            assert "부분 응답" in "".join(str(m.content) for m in stream)
    record = single_record(tmp_path)
    assert record["status"] == ("partial" if broken else "complete")
    assert record["attempts"][0]["request"] == received[0]
    assert record["output"][0]["content"] == "부분 응답"


def test_recording_failure_and_off_have_identical_requests(tmp_path, monkeypatch):
    blocked = tmp_path / "file"
    blocked.write_text("not a directory")
    with endpoint("openai") as (url, received):
        on = openai_model(url, blocked, monkeypatch).invoke("질문")
    with endpoint("openai") as (url, off_requests):
        off = openai_model(url, None, monkeypatch).invoke("질문")
    assert on.content == off.content and on.tool_calls == off.tool_calls
    assert received == off_requests
    assert list(tmp_path.iterdir()) == [blocked]


def test_compaction_compares_actual_calls_without_retained_assistant_id(tmp_path, monkeypatch):
    token = archive.conversation.set(archive.Conversation())
    try:
        with endpoint("openai") as (url, received):
            model = openai_model(url, tmp_path, monkeypatch)
            model.invoke([SystemMessage("원래 지침"), HumanMessage("첫 질문")])
            summary = model.invoke([SystemMessage("변경된 지침"), HumanMessage("압축된 대화")])
    finally:
        archive.conversation.reset(token)
    (record,) = [
        dispatch_detail(f, m)
        for f in (tmp_path / "local-calls/calls").glob("*.json")
        if (m := json.loads(f.read_bytes())).get("message") == summary.id
    ]
    assert record["baseline"] == "previous"
    (attempt,) = record["attempts"]
    assert attempt["request"] == received[1]
    assert any(c["field"] == "messages" and c["operation"] == "replace" for c in attempt["changes"])
