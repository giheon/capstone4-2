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
