"""Evaluation runs (privframe-eval run): one record per run, in order by default, several at once with --parallel."""
from __future__ import annotations

import argparse
import json
import shutil
import threading
import time

import pytest
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

from tests.conftest import manager_for  # noqa: F401

from privframe.harness import evalset
from privframe.observability.export import otlp
from privframe.observability.policy import Recording
from privframe.observability.trace import stable
from privframe.service import runner as runner_module


SET_ID = "privframe-rag-v1"
ITEM_ID = "R01"


def answers(instructions, text):  # the card responder's stand-in: the one question the scripted analyst asks
    return [{"id": "Q1", "answer": "public", "on_card": True, "option_fits": True, "facts": ["publication_scope"], "reason": "카드"}]


def run_with(workspace, monkeypatch, parallel: int, repeat: int, *, items=(ITEM_ID,), default_recording=None, **more) -> tuple[list[dict], list[tuple[str, float]], dict]:
    settings, clip = workspace
    videos = settings.data_dir / "datasets" / SET_ID / "videos"
    videos.mkdir(parents=True)
    for item in items:
        shutil.copy(clip, videos / f"{item}.mp4")
    monkeypatch.setattr(evalset, "CoreSettings", lambda: settings)
    log: list[tuple[str, float]] = []
    seen: dict = {}
    lock = threading.Lock()

    def made(given_settings, max_parallel: int = 2, **_):
        manager = manager_for(settings, max_parallel=max_parallel)
        manager.chooser = answers
        seen["max_parallel"] = max_parallel
        if default_recording is not None:
            # Keep the real runner, with an in-memory policy and no configured network targets.
            monkeypatch.setattr(manager.observer, "policy", lambda config=None: Recording.model_validate(config) if config is not None else default_recording)
        create, wait = manager.create, manager.wait

        def timed_create(*a, **k):
            case = create(*a, **k)
            with lock:
                log.append(("start", time.monotonic()))
                seen.setdefault("cases", []).append(case.meta.copy())
            return case

        def timed_wait(*a, **k):
            status = wait(*a, **k)
            with lock:
                log.append(("end", time.monotonic()))
            return status

        manager.create, manager.wait = timed_create, timed_wait
        return manager

    monkeypatch.setattr(runner_module, "RunManager", made)
    args = argparse.Namespace(items=[f"{SET_ID}/{item}" for item in items], profile="baseline-v2", set=None, condition=None, repeat=repeat, label="par-test", max_usd=None, hide=None, timeout=120, yes=True, parallel=parallel, **more)
    assert evalset.run(args) == 0
    records = [json.loads(line) for line in (settings.data_dir / "evalruns" / SET_ID / "runs" / "par-test.jsonl").read_text(encoding="utf-8").splitlines()]
    return records, log, seen


def test_runs_in_parallel_start_before_any_ends_and_keep_one_record_each(workspace, monkeypatch):
    records, log, seen = run_with(workspace, monkeypatch, parallel=3, repeat=3)
    assert seen["max_parallel"] == 3
    assert len(records) == 3 and len({r["case"] for r in records}) == 3 and sorted(r["turn"] for r in records) == [1, 2, 3]
    assert all(r["status"] == "COMPLETED" and r["label"] == "par-test" for r in records)
    starts, ends = [t for kind, t in log if kind == "start"], [t for kind, t in log if kind == "end"]
    assert max(starts) < min(ends)  # all three were running at once


def test_a_label_run_in_blocks_numbers_its_turns_from_where_the_block_starts(workspace, monkeypatch):
    """Design 37 §3: the conditions are interleaved, so one label is run in two blocks; the second starts at turn 2."""
    records, _, _ = run_with(workspace, monkeypatch, parallel=1, repeat=1, turn_from=2)
    assert [r["turn"] for r in records] == [2]


def test_runs_without_the_option_go_one_after_another_as_before(workspace, monkeypatch):
    records, log, seen = run_with(workspace, monkeypatch, parallel=1, repeat=2)
    assert seen["max_parallel"] == 1 and [r["turn"] for r in records] == [1, 2]
    assert [kind for kind, _ in log] == ["start", "end", "start", "end"]

@pytest.mark.parametrize("explicit", [False, True])
def test_cli_batch_preserves_dataset_identity_across_items(workspace, monkeypatch, explicit):
    options = {"record_level": "basic", "record_to": []} if explicit else {}
    _, _, seen = run_with(
        workspace, monkeypatch, parallel=1, repeat=1, items=("R01", "R02"),
        default_recording=Recording(level="basic", destinations=["langfuse"]), **options,
    )
    cases = seen["cases"]
    assert [case["datasetItem"] for case in cases] == [f"{SET_ID}/R01", f"{SET_ID}/R02"]
    assert cases[0]["experiment"] and cases[0]["experiment"] == cases[1]["experiment"]
    assert len({case["labRun"] for case in cases}) == 2
    assert [case["variantId"] for case in cases] == ["par-test", "par-test"]

    native = []
    for case in cases:
        tags = {key: case[key] for key in ("experiment", "labRun", "datasetItem", "variantId")}
        root = dict(id="root", parent=None, kind="CHAIN", name="PrivFrame", start=1, end=2, meta={"status": "COMPLETED"})
        document = dict(trace=stable(case["id"]), case=case["id"], rows=[root], tier="basic", tags=tags)
        wire = ExportTraceServiceRequest.FromString(otlp(document, "langfuse", "test"))
        span = wire.resource_spans[0].scope_spans[0].spans[0]
        native.append({attr.key: attr.value.string_value for attr in span.attributes})
    assert {row["langfuse.experiment.dataset.id"] for row in native} == {SET_ID}
    assert len({row["langfuse.experiment.id"] for row in native}) == 1
    assert len({row["langfuse.experiment.item.id"] for row in native}) == 2
