import json

import httpx

from privframe.core.infra import call_records
from privframe.service import inspector


def request(body):
    return httpx.Request("POST", "http://localhost/responses", json=body)


def output(call_id):
    return {"type": "function_call_output", "call_id": call_id, "output": "[law#17] saved tool result"}


def test_recorder_indexes_responses_tool_outputs_only(tmp_path):
    body = {"input": [
        {"type": "function_call", "call_id": "request-only", "name": "lookup", "arguments": "{}"},
        {"role": "user", "content": "function_call_output and call_id are mentioned here"},
        output("returned"), output("returned"), {"type": "function_call_output", "call_id": 7, "output": ""},
    ]}
    call = call_records.Call(tmp_path, "analyst", [])
    call.request(request(body))
    attempt = json.loads(call.path.read_text())["attempts"][0]
    assert attempt["inputToolIds"] == ["returned"]
    assert call_records.unpack(tmp_path, attempt["body"]) == body


def test_inspector_lists_ids_from_all_attempts_in_recorded_order(tmp_path):
    folder = tmp_path / "analyst/local-calls"
    call = call_records.Call(folder, "analyst", [])
    for ids in (["only-first", "shared"], ["shared", "only-second"], []):
        call.request(request({"messages": [{"role": "tool", "tool_call_id": i, "content": "result"} for i in ids]}))
    record, = inspector.records(tmp_path)
    assert record.describe(tmp_path)["inputToolIds"] == ("only-first", "shared", "only-second")
    assert not record.tool_ids


def test_legacy_empty_index_reads_only_retained_responses_outputs_without_writing(tmp_path):
    folder = tmp_path / "analyst/local-calls"
    call = call_records.Call(folder, "analyst", [])
    for inputs in ([output("legacy")],
                   [{"type": "function_call", "call_id": "request-only", "name": "tool", "arguments": "{}"}],
                   "function_call_output with a call_id",
                   [output("unreadable")]):
        call.request(request({"input": inputs}))
    # Exactly the index produced before Responses API support, including true empty inputs.
    for attempt in call.data["attempts"]:
        attempt["inputToolIds"] = []
        attempt.pop("inputToolIdsVersion", None)
    (folder / "parts" / call.data["attempts"][-1]["body"]["input"]["list"][0]).unlink()
    call.save()
    before = call.path.read_bytes()
    record, = inspector.records(tmp_path)
    assert record.input_tool_ids == ("legacy",)
    assert call.path.read_bytes() == before
