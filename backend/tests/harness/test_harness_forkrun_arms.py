"""Design 40 §7–8: fork-run arms that override parts besides the rule set, --set, the arms' indexes in --dry, and
--retry-failed."""
from __future__ import annotations

import argparse
import json
import shutil

import pytest

from tests.conftest import PIPELINE, manager_for  # noqa: F401
from tests.harness.test_harness_forkrun import answers

from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
from privframe.core.rag.corpus import CorpusStore
from privframe.core.rag.retrieval import HashEmbedder, RetrievalSpec, build_index
from privframe.harness import evalset, forkrun
from privframe.service import runner as runner_module

SET_ID = "privframe-rag-v1"
CHUNKER_ARMS = ["m40-structured=m2a,rag.chunking=structured", "m40-unit=m2a,rag.chunking=article-prefix",
                "m40-fixed-600=m2a,rag.chunking=fixed-600", "m40-fixed-1200=m2a,rag.chunking=fixed-1200"]  # fmt: skip


def test_an_arm_without_a_comma_is_the_former_label_and_rules():
    assert forkrun.arm_of("m3-m2a=m2a") == ("m3-m2a", "m2a", {})
    assert forkrun.arm_of("m40-fixed-600=m2a,rag.chunking=fixed-600") == ("m40-fixed-600", "m2a", {"rag.chunking": "fixed-600"})
    with pytest.raises(SystemExit):
        forkrun.arm_of("x=m2a,rag.chunking")
    with pytest.raises(SystemExit):
        forkrun.arm_of("x=m2a,analyst.rules=p1")


def test_a_candidate_the_catalog_does_not_have_is_refused_not_turned_into_the_default():
    forkrun.check_overrides({"analyst.rules": "m2a", "rag.chunking": "fixed-600"}, PIPELINE)
    with pytest.raises(SystemExit, match="fixed-700"):
        forkrun.check_overrides({"rag.chunking": "fixed-700"}, PIPELINE)
    with pytest.raises(SystemExit, match="rag.chunk"):
        forkrun.check_overrides({"rag.chunk": "structured"}, PIPELINE)


def test_four_chunkers_twelve_items_two_turns_finish_turn_one_first_and_meet_every_chunker_in_every_item():
    items = [(SET_ID, f"R0{v}", None if n == 0 else f"H{n}") for n in range(3) for v in range(1, 5)]
    arms = [(label, rules) for label, rules, _ in map(forkrun.arm_of, CHUNKER_ARMS)]
    jobs = forkrun.schedule(items, arms, 2)
    assert len(jobs) == 96
    turns = [j["turn"] for j in jobs]
    assert turns == [1] * 48 + [2] * 48
    for turn in (1, 2):
        for item in items:
            labels = [j["label"] for j in jobs if j["turn"] == turn and (j["set"], j["item"], j["variant"]) == item]
            assert sorted(labels) == sorted(label for label, _ in arms)
    assert [(j["item"], j["label"]) for j in jobs[:4]] == [("R01", "m40-structured"), ("R01", "m40-unit"), ("R01", "m40-fixed-600"), ("R01", "m40-fixed-1200")]  # --limit 4


def _bases(tmp_path, profile="baseline-v2"):
    path = tmp_path / "bases.json"
    path.write_text(json.dumps({"profile": profile, "bases": {"R01": {"case": "eval_base"}}}), encoding="utf-8")
    return path


def _args(bases, **kw):
    return argparse.Namespace(**{"items": [f"{SET_ID}/R01"], "bases": str(bases), "arm": ["ft-a=r2"], "set": None, "retry_failed": False, "profile": None, "turns": 2, "parallel": 1,
                                 "run_cap": None, "max_usd": 100.0, "spent_before": 0.0, "limit": None, "timeout": 120, "log": None, "dry": True, "yes": False, **kw})  # fmt: skip


def test_dry_shows_each_arms_config_hash_and_index_and_whether_it_is_built(workspace, monkeypatch, tmp_path, capsys):
    settings, _ = workspace
    monkeypatch.setattr(forkrun, "CoreSettings", lambda: settings)
    args = _args(_bases(tmp_path), arm=["a=r2,rag.chunking=structured", "b=r2,rag.chunking=fixed-600"], set=["rag.corpus=registry"])  # the workspace's corpus
    assert forkrun.run(args) == 0
    out = capsys.readouterr().out
    profile = resolve(load_catalog(PIPELINE), load_profile(PIPELINE, "baseline-v2"), {"analyst.rules": "r2", "rag.corpus": "registry", "rag.chunking": "fixed-600"})
    spec = RetrievalSpec.from_profile(profile)
    built = build_index(CorpusStore(settings.data_dir / "corpus"), spec, embedder=HashEmbedder())
    assert f"조건 b: 설정 해시 {profile.config_hash} · 색인 {built.fingerprint} (없음: 첫 검색 때 만듦) · 청커 fixed-600 · 검색 설정 기본" in out
    assert forkrun.run(args) == 0
    again = capsys.readouterr().out
    assert f"색인 {built.fingerprint} (있음)" in again and "조건 a: " in again and "청커 structured" in again


def test_retry_failed_schedules_only_the_runs_without_a_completed_record_and_their_cost_still_counts(workspace, monkeypatch, tmp_path, capsys):
    settings, _ = workspace
    monkeypatch.setattr(forkrun, "CoreSettings", lambda: settings)
    runs = settings.data_dir / "evalruns" / SET_ID / "runs"
    runs.mkdir(parents=True)
    rows = [{"item": f"{SET_ID}/R01", "variant": None, "turn": 1, "status": "COMPLETED", "costUsd": 0.2, "responderUsd": 0.01},
            {"item": f"{SET_ID}/R01", "variant": None, "turn": 2, "status": "FAILED", "costUsd": 0.05, "responderUsd": 0.0}]  # fmt: skip
    (runs / "ft-a.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    bases = _bases(tmp_path)
    assert forkrun.run(_args(bases)) == 0
    assert "분기 실행 0회 남음" in capsys.readouterr().out  # without the flag a failed run counts as done
    assert forkrun.run(_args(bases, retry_failed=True)) == 0
    out = capsys.readouterr().out
    assert "분기 실행 1회 남음" in out and "  2 R01 ft-a" in out and "  1 R01 ft-a" not in out
    assert "지금까지 $0.26" in out  # the failed run's cost stays in the total


def test_arm_overrides_and_set_reach_the_fork_and_the_record(workspace, monkeypatch, tmp_path):
    settings, clip = workspace
    videos = settings.data_dir / "datasets" / SET_ID / "videos"
    videos.mkdir(parents=True)
    shutil.copy(clip, videos / "R01.mp4")
    for module in (evalset, forkrun):
        monkeypatch.setattr(module, "CoreSettings", lambda: settings)

    def manager(given_settings, max_parallel: int = 2, **_):
        m = manager_for(settings, max_parallel=max_parallel)
        m.chooser = answers
        return m

    monkeypatch.setattr(runner_module, "RunManager", manager)
    bases = tmp_path / "bases.json"
    assert forkrun.bases(argparse.Namespace(items=[f"{SET_ID}/R01"], profile="baseline-v2", out=str(bases), timeout=120, yes=True)) == 0
    args = _args(bases, arm=["ft-a=r2", "ft-b=r2,rag.chunking=fixed-1200"], set=["rag.results=structured"], turns=1, dry=False, yes=True)
    assert forkrun.run(args) == 0
    rows = {label: json.loads((settings.data_dir / "evalruns" / SET_ID / "runs" / f"{label}.jsonl").read_text(encoding="utf-8").splitlines()[0]) for label in ("ft-a", "ft-b")}
    assert rows["ft-a"]["overrides"] == {"analyst.rules": "r2", "rag.results": "structured"}
    assert rows["ft-b"]["overrides"] == {"analyst.rules": "r2", "rag.results": "structured", "rag.chunking": "fixed-1200"}
    case = json.loads((settings.data_dir / "cases" / rows["ft-b"]["case"] / "case.json").read_text(encoding="utf-8"))["meta"]
    assert case["overrides"] == rows["ft-b"]["overrides"] and rows["ft-a"]["status"] == rows["ft-b"]["status"] == "COMPLETED"
