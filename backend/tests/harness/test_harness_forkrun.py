"""Design 38: evaluation runs that start from one fixed observation per video (privframe-eval fork-base / fork-run)."""
from __future__ import annotations

import argparse
import json
import shutil

from tests.conftest import manager_for  # noqa: F401

from privframe.harness import evalset, forkrun
from privframe.service import runner as runner_module

SET_ID = "privframe-rag-v1"


def answers(instructions, text):
    return [{"id": "Q1", "answer": "public", "on_card": True, "option_fits": True, "facts": ["publication_scope"], "reason": "카드"}]


def test_the_schedule_rotates_the_arms_by_item_and_runs_the_second_turn_backwards():
    items = [("s", "R01", None), ("s", "R01", "H1"), ("s", "R02", None)]
    arms = [("a", "m2a"), ("b", "p1"), ("c", "p2")]
    jobs = forkrun.schedule(items, arms, 2)
    first = [(j["item"], j["variant"], j["label"]) for j in jobs if j["turn"] == 1]
    assert first == [("R01", None, "a"), ("R01", None, "b"), ("R01", None, "c"), ("R01", "H1", "b"), ("R01", "H1", "c"), ("R01", "H1", "a"), ("R02", None, "c"), ("R02", None, "a"), ("R02", None, "b")]
    assert [(j["item"], j["variant"], j["label"]) for j in jobs if j["turn"] == 2] == list(reversed(first))
    assert len(jobs) == 18 and all(j["rules"] == dict(arms)[j["label"]] for j in jobs)


def test_runs_fork_from_one_base_per_video_are_answered_scored_and_not_run_twice(workspace, monkeypatch, tmp_path):
    settings, clip = workspace
    videos = settings.data_dir / "datasets" / SET_ID / "videos"
    videos.mkdir(parents=True)
    shutil.copy(clip, videos / "R01.mp4")
    for module in (evalset, forkrun):
        monkeypatch.setattr(module, "CoreSettings", lambda: settings)
    made: list = []

    def manager(given_settings, max_parallel: int = 2, **_):
        m = manager_for(settings, max_parallel=max_parallel)
        m.chooser = answers
        made.append(m)
        return m

    monkeypatch.setattr(runner_module, "RunManager", manager)
    bases = tmp_path / "bases.json"
    assert forkrun.bases(argparse.Namespace(items=[f"{SET_ID}/R01", f"{SET_ID}/R01@H1"], profile="baseline-v2", out=str(bases), timeout=120, yes=True)) == 0
    base = json.loads(bases.read_text(encoding="utf-8"))["bases"]
    assert list(base) == ["R01"] and base["R01"]["status"] == "COMPLETED" and not base["R01"]["askedBeforeAnalysis"]  # one base per video

    args = argparse.Namespace(items=[f"{SET_ID}/R01", f"{SET_ID}/R01@H1"], bases=str(bases), arm=["ft-a=r2", "ft-b=r2"], profile=None, turns=2, parallel=2, run_cap=None,
                              max_usd=100.0, spent_before=0.0, limit=None, timeout=120, log=None, dry=False, yes=True)  # fmt: skip
    assert forkrun.run(args) == 0
    rows = {label: [json.loads(line) for line in (settings.data_dir / "evalruns" / SET_ID / "runs" / f"{label}.jsonl").read_text(encoding="utf-8").splitlines()] for label in ("ft-a", "ft-b")}
    assert all(len(r) == 4 for r in rows.values())
    every = [r for rs in rows.values() for r in rs]
    assert all(r["status"] == "COMPLETED" and r["base"] == base["R01"]["case"] and "lines" in r for r in every)
    assert sorted((r["variant"] or "", r["turn"]) for r in rows["ft-a"]) == [("", 1), ("", 2), ("H1", 1), ("H1", 2)]
    case = made[-1].get(every[0]["case"])
    assert case.meta["forkEntry"] in forkrun.ANALYSIS and case.meta["autopilot"] and case.meta["fullRecords"] and case.meta["m3"]["base"] == base["R01"]["case"]
    assert (case.dir / "answers.json").exists() and (case.dir / "responder-io.jsonl").exists()  # answered from the card, the calls recorded
    # nothing before the analysis ran again: no perception step in the fork's own events
    events = [json.loads(line) for line in (case.dir / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert not any(e.get("kind") == "node.start" and str(e.get("node", "")).startswith("perceive") for e in events)
    # a second call finds every run in the label files and runs nothing
    assert forkrun.run(args) == 0
    assert all(len((settings.data_dir / "evalruns" / SET_ID / "runs" / f"{label}.jsonl").read_text(encoding="utf-8").splitlines()) == 4 for label in ("ft-a", "ft-b"))
