import json

from fastapi.testclient import TestClient

from privframe.observability.policy import ExportText
from privframe.service import inspector
from privframe.service.app import create_app
from tests.conftest import manager_for


def test_retained_records_preserve_occurrences_and_search_only_visible_values(tmp_path):
    folder = tmp_path / "analyst"
    folder.mkdir()
    transcript = folder / "messages.jsonl"
    transcript.write_text(
        "\n".join(json.dumps({"id": str(i), "content": "source text", "api_key": "hidden"}) for i in range(3))
    )
    (folder / "first-model-input.json").write_text(
        json.dumps({"headers": {"token": "hidden"}, "prompt": "source text"})
    )
    clean = ExportText(())
    docs = list(inspector.records(tmp_path))
    assert len({r.identifier(tmp_path) for r in docs}) == 4
    assert inspector.content(docs[0], clean) == {"prompt": "source text"}
    chunk = inspector.search(tmp_path, "source", 0, clean, 2)
    tail = inspector.search(tmp_path, "source", chunk["next"], clean, 2)
    assert tail["next"] is None
    assert len({h["id"] for h in chunk["hits"] + tail["hits"]}) == 4
    assert not inspector.search(tmp_path, "hidden", 0, clean)["hits"]
    one = {docs[0].identifier(tmp_path)}
    assert {h["id"] for h in inspector.search(tmp_path, "source", 0, clean, allowed=one)["hits"]} == one
    assert not inspector.search(tmp_path, "source", 0, clean, allowed=set())["hits"]


def test_inspector_requires_team_independently_of_destinations(workspace, tmp_path, monkeypatch):
    core, _ = workspace
    cfg = tmp_path / "obs.json"
    cfg.write_text(json.dumps({"team_token": "team-test-48", "targets": {}}))
    monkeypatch.setenv("PRIVFRAME_OBSERVABILITY_CONFIG", str(cfg))
    manager = manager_for(core)
    try:
        with TestClient(create_app(core, manager)) as client:
            url = "/api/lab/runs/unknown/records"
            assert client.get(url).status_code == 403
            assert client.get(url + "/example").status_code == 403
            assert client.post("/api/lab/runs/unknown/record-search", json={"query": "source"}).status_code == 403
            for suffix in ("/frame-data?mode=render", "/observation-coverage?group=example"):
                assert client.get("/api/lab/runs/unknown" + suffix).status_code == 403
            headers = {"X-PrivFrame-Team": "team-test-48"}
            assert client.get("/api/observability", headers=headers).json()["inspector"]
            assert client.get(url, headers=headers).status_code == 404
    finally:
        manager.close()


def test_explicit_local_recording_is_independent_of_export_and_process_default(monkeypatch):
    from privframe.service.app import LaunchRequest
    from privframe.service.runner import full_records

    monkeypatch.setenv("PRIVFRAME_FULL_RECORDS", "1")
    for value in (True, False):
        opts = LaunchRequest.model_validate({"fullRecords": value}).launch()
        assert full_records(opts) is value
        assert "observability" not in opts
    assert full_records(LaunchRequest().launch())
    monkeypatch.delenv("PRIVFRAME_FULL_RECORDS")
    assert not full_records(LaunchRequest().launch())
