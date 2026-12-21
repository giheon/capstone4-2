"""Independent projection policy, native span semantics and retry/retention boundaries."""

import json
import time
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

from privframe.core.infra.settings import CoreSettings
from privframe.observability import export
from privframe.observability.hub import Hub
from privframe.observability.policy import ExportText, Recording, Settings, Target
from privframe.observability.trace import Segment, stable
from privframe.service.app import create_app

from tests.conftest import manager_for


def test_export_preserves_text_and_excludes_credentials_and_image_bytes():
    clean = ExportText(("private-key-47",))
    raw = {
        "messages": [
            {"type": "text", "text": "홍길동 12가3456 private-key-47"},
            {"type": "image_url", "image_url": {"url": "file.jpg"}},
        ],
        "tools": json.dumps({"Authorization": "Basic xyz", "reply": "법 제17조"}, ensure_ascii=False),
        "nested": {"video": b"bytes"},
    }
    out = clean.clean(raw)
    assert out["messages"] == [{"type": "text", "text": "홍길동 12가3456 [credential]"}]
    assert json.loads(out["tools"]) == {"reply": "법 제17조"} and out["nested"] == {}
    assert len(raw["messages"]) == 2
    assert "123456" not in clean.clean("Bearer token123456")


@pytest.fixture
def hub(tmp_path):
    cfg = Settings(
        targets={
            "phoenix": Target(url="http://localhost:6047", basic_project="basic", detail_project="detail")
        }
    )
    h = Hub(CoreSettings(langsmith_api_key=None), tmp_path / "obs", config=cfg)
    h.close()  # drive worker deterministically
    yield h


def segment(hub, level):
    policy = Recording(level=level, destinations=["phoenix"])
    case = SimpleNamespace(
        id="case-a", meta={"observability": policy.model_dump(), "profileId": "v10"}, detail={}, services=None
    )
    return Segment(hub, case, policy)


def queued_projections(hub):
    with hub.db() as db:
        docs = [json.loads(payload) for (payload,) in db.execute("SELECT payload FROM jobs")]
    return {doc["tier"]: doc for doc in docs}


@pytest.mark.parametrize("callbacks,bills", [(1, 1), (1, 2), (2, 1), (2, 2)])
def test_only_one_to_one_message_ids_can_supply_callback_timing(hub, callbacks, bills):
    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatGeneration, LLMResult

    s = segment(hub, "detail")
    mid = "private-provider-id"
    reply = LLMResult(generations=[[ChatGeneration(message=AIMessage(content="reply", id=mid))]])
    for n in range(callbacks):
        parent = f"parent-{n}"
        s.span("chain", "CHAIN", s.started, s.started, key=parent)
        s.on_chat_model_start({}, [], run_id=f"run-{n}", parent_run_id=parent)
        s.on_llm_end(reply, run_id=f"run-{n}")
    for _ in range(bills):
        s.event({"kind": "llm", "messageId": mid, "ms": 23, "tokensIn": 10, "costUsd": 0.01})
    s.finish("COMPLETED")
    docs = queued_projections(hub)
    rows = [row for row in docs["basic"]["rows"] if row["kind"] == "LLM"]
    assert len({row["id"] for row in rows}) == len(rows) == bills
    assert sum(row["meta"]["costUsd"] for row in rows) == pytest.approx(bills * 0.01)
    assert mid not in json.dumps(docs)
    if callbacks == bills == 1:
        assert (rows[0]["id"], rows[0]["parent"]) == ("run-0", "parent-0")
    else:
        assert all(row["parent"] == "root" and not row["id"].startswith("run-") for row in rows)
        assert all(row["end"] - row["start"] == 23_000_000 for row in rows)


@pytest.mark.parametrize("incomplete_start", [True, False])
def test_incomplete_or_batched_callback_cannot_supply_duplicate_call_identity(hub, incomplete_start):
    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatGeneration, LLMResult

    s = segment(hub, "basic")
    answers = [ChatGeneration(message=AIMessage(content="reply", id=mid)) for mid in ("a", "b")]
    for answer in answers:
        s.event({"kind": "llm", "messageId": answer.message.id, "ms": 4, "tokensIn": 10})
    if incomplete_start:
        s.on_chat_model_start({}, [], run_id="known-run", parent_run_id=None)
        s.on_llm_end(LLMResult(generations=[[answers[0]]]), run_id="known-run")
    else:
        s.on_chat_model_start({}, [], run_id="batch-run", parent_run_id=None)
    s.on_llm_end(LLMResult(generations=[answers]), run_id="batch-run")
    s.finish("COMPLETED")

    rows = [r for r in queued_projections(hub)["basic"]["rows"] if r["kind"] == "LLM"]
    assert len({r["id"] for r in rows}) == 2
    assert all(r["end"] - r["start"] == 4_000_000 for r in rows)


@pytest.mark.parametrize("calls", [4, 500])
def test_usage_survives_full_detail_buffer_and_oversized_billing_stream(hub, calls):
    hub.settings.queue_bytes = 65536
    s = segment(hub, "detail")
    for n in range(300):
        s.span("ranking", "RETRIEVER", n, n, out="private result " * 20, detail_only=True)
    for n in range(calls):
        s.event(
            {
                "kind": "llm",
                "model": f"model-{n}",
                "messageId": f"private-id-{n}",
                "tokensIn": 12,
                "tokensOut": 3,
                "cachedIn": 2,
                "costUsd": 0.01,
            }
        )
    s.finish("COMPLETED")
    s.finish("COMPLETED")
    docs = queued_projections(hub)
    rows = [r for r in docs["basic"]["rows"] if r["kind"] == "LLM"]
    assert sum(r["meta"]["tokensIn"] for r in rows) == 12 * calls
    assert sum(r["meta"]["tokensOut"] for r in rows) == 3 * calls
    assert sum(r["meta"]["cachedIn"] for r in rows) == 2 * calls
    assert sum(r["meta"]["costUsd"] for r in rows) == pytest.approx(0.01 * calls)
    assert sum(r["meta"].get("aggregatedCalls", 1) for r in rows) == calls
    if calls == 4:
        assert [r["meta"]["model"] for r in rows] == [f"model-{n}" for n in range(calls)]
    else:
        assert len(rows) < calls
    assert "private" not in json.dumps(docs["basic"])
    assert all(r["kind"] != "LLM" for r in docs["detail"]["rows"])
    assert s.bytes <= hub.settings.queue_bytes // 2


def test_queue_has_distinct_tiers_and_a_single_bill(hub):
    s = segment(hub, "detail")
    s.event(
        {
            "kind": "llm",
            "model": "fixture",
            "tokensIn": 22,
            "tokensOut": 4,
            "costUsd": 0.01,
            "title": "ignore",
        }
    )
    s.retrieval(
        1,
        2,
        {
            "queries": ["보존할 질의"],
            "k": 2,
            "kinds": [],
            "steps": [{"query": "abc", "dense": ["abc-doc"], "reranked": [["xyz-doc", 0.7]]}],
            "result": ["xyz-doc"],
        },
    )
    s.finish("COMPLETED")
    s.finish("COMPLETED")
    with hub.db() as db:
        docs = [json.loads(r[0]) for r in db.execute("SELECT payload FROM jobs")]
    basic, detail = sorted(docs, key=lambda x: x["tier"])
    assert (
        len(docs) == 2
        and basic["trace"] != detail["trace"]
        and "보존할 질의" not in json.dumps(basic, ensure_ascii=False)
    )
    assert sum(row["meta"].get("costUsd", 0) for doc in docs for row in doc["rows"]) == 0.01
    assert next(r for r in detail["rows"] if r["name"] == "rag.dense")["output"]["result"] == ["abc-doc"]
    assert detail["canonical"].endswith(basic["trace"])
    proto = ExportTraceServiceRequest.FromString(export.otlp(detail, "phoenix", "detail"))
    spans = proto.resource_spans[0].scope_spans[0].spans
    assert all(
        not span.parent_span_id or any(p.span_id == span.parent_span_id for p in spans) for span in spans
    )
    assert (
        next(s for s in spans if s.name == "rag.reranked").parent_span_id
        == next(s for s in spans if s.name == "rag.search").span_id
    )


@pytest.mark.parametrize(
    "failure,expected,jobs",
    [(httpx.ReadTimeout("lost receipt"), "unknown", 0), (httpx.ConnectError("offline"), "queued", 1)],
)
def test_response_loss_is_not_replayed(hub, failure, expected, jobs):
    s = segment(hub, "basic")
    s.finish("COMPLETED")

    def fail(request):
        raise failure

    with httpx.Client(transport=httpx.MockTransport(fail)) as client:
        assert hub._next(client)
    assert hub.links("case-a")[0]["status"] == expected
    with hub.db() as db:
        assert db.execute("SELECT count(*) FROM jobs").fetchone()[0] == jobs
        hub.maintain(db, time.time() + 25 * 3600)
        assert db.execute("SELECT count(*) FROM jobs").fetchone()[0] == 0


def test_retention_targets_new_detail_only(hub):
    s = segment(hub, "detail")
    s.finish("COMPLETED")
    with hub.db() as db:
        db.execute("DELETE FROM jobs")
        db.execute("UPDATE traces SET status='sent'")
        hub.maintain(db, time.time() + 31 * 86400)
        assert [json.loads(r[0]) for r in db.execute("SELECT payload FROM jobs")] == [
            {"tier": "detail", "trace": stable(s.id, "detail")}
        ]
        assert db.execute("SELECT status FROM traces WHERE tier='basic'").fetchone()[0] == "sent"


def test_launch_permission_and_hidden_public_links(workspace, tmp_path, monkeypatch):
    core, _ = workspace
    config = tmp_path / "cfg.json"
    config.write_text(
        json.dumps(
            {
                "team_token": "only-team",
                "targets": {
                    "phoenix": {"url": "http://localhost:6047", "basic_project": "a", "detail_project": "b"}
                },
            }
        )
    )
    monkeypatch.setenv("PRIVFRAME_OBSERVABILITY_CONFIG", str(config))
    runs = manager_for(core)
    try:
        with TestClient(create_app(core, runs)) as client:
            assert client.get("/api/observability").json() == {"targets": {}}
            assert client.get("/api/observability/runs/example").status_code == 403
            assert client.get("/api/observability", headers={"X-PrivFrame-Team": "only-team"}).json()[
                "targets"
            ]["phoenix"]["detail"]
            response = client.post(
                "/api/lab/stage-experiments",
                json={
                    "from": "perception",
                    "observability": {"level": "detail", "destinations": ["phoenix"]},
                },
            )
            assert response.status_code == 403
    finally:
        runs.close()


def test_selected_history_uses_recorded_times_and_keeps_cost_out_of_new_model_usage():
    from privframe.observability.archive import archived_measurement

    archived = {"at": "2026-12-01T12:00:00+00:00", "costUsd": 0.33, "lines": {"recall": 0.7}}
    rows, scores, when = archived_measurement({"measurement": archived})
    assert all(r["kind"] != "LLM" and r["start"] == when == r["end"] for r in rows)
    assert {s["metric"]: s["value"] for s in scores} == {"recall": 0.7, "recordedCostUsd": 0.33}
    with pytest.raises(ValueError, match="no original absolute timestamp"):
        archived_measurement({"measurement": {"costUsd": 1}})


def test_langsmith_batch_uses_native_parent_ids_with_no_basic_bodies(hub):
    seg = segment(hub, "basic")
    seg.span("search", "TOOL", 1000000000, 1500000000, inp="private question", out="private result")
    seg.finish("COMPLETED")

    def accept(req):
        assert req.url.path == "/runs/batch"
        rows = json.loads(req.content)["post"]
        assert len(rows) == 2
        assert rows[1]["parent_run_id"] == rows[0]["id"] == rows[1]["trace_id"]
        assert rows[1]["dotted_order"].startswith(rows[0]["dotted_order"] + ".")
        assert rows[1]["run_type"] == "tool" and all(r["inputs"] == r["outputs"] == {} for r in rows)
        return httpx.Response(200, json={})

    with hub.db() as db:
        doc = json.loads(db.execute("SELECT payload FROM jobs").fetchone()[0])
    with httpx.Client(transport=httpx.MockTransport(accept)) as client:
        export.deliver(
            client, "langsmith", Target(url="http://localhost", basic_project="basic"), doc, "trace"
        )


@pytest.mark.parametrize("matching", [True, False])
def test_interrupted_dataset_import_only_expires_its_verified_copy(hub, matching):
    from privframe.observability.archive import expire_one
    from privframe.observability.hub import identity

    key = stable("example")
    target = hub.settings.targets["phoenix"]
    with hub.db() as db:
        db.execute(
            "INSERT INTO imports VALUES(?,?,?,?,?,?,?)",
            (
                key,
                "phoenix",
                identity("phoenix", target, "detail"),
                "detail",
                time.time() - 1,
                "sending",
                "ours",
            ),
        )
    deleted = []

    def remote(req):
        if req.url.path == "/v1/datasets":
            return httpx.Response(200, json={"data": [{"id": "saved", "name": "privframe-archive-" + key}]})
        if req.url.path.endswith("/examples"):
            return httpx.Response(
                200,
                json={"data": {"examples": [{"input": {"importReceipt": "ours" if matching else "other"}}]}},
            )
        assert req.url.path == "/v1/datasets/saved"
        if req.method == "DELETE":
            deleted.append(req.url.path)
            return httpx.Response(204)
        assert req.method == "GET" and deleted
        return httpx.Response(404, json={"error": "not found"})

    with httpx.Client(transport=httpx.MockTransport(remote)) as client:
        expire_one(client, hub)
    with hub.db() as db:
        assert db.execute("SELECT count(*) FROM imports").fetchone()[0] == (0 if matching else 1)
    assert bool(deleted) == matching
