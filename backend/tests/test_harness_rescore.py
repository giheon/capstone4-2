"""Rescoring recorded runs (privframe-eval rescore): records are measurements, so nothing is rewritten unless the
labels are named (or --all with --yes), and a run scored under other rules keeps its score unless --upgrade-rules."""
from __future__ import annotations

import argparse
import json
from types import SimpleNamespace

import pytest

from privframe.harness import evalset
from privframe.service import goldset
from privframe.service import runner as runner_module

SET = "privframe-rag-v1"


@pytest.fixture
def records(tmp_path, monkeypatch):
    """Two labels: `old` holds a run scored under rules 2.1, `new` one scored under the current rules."""
    current = str(goldset.load_rules(evalset._set_dir(SET)).get("version"))
    runs = tmp_path / "evalruns" / SET / "runs"
    runs.mkdir(parents=True)
    for label, version in (("old", "2.1"), ("new", current)):
        case = tmp_path / "cases" / f"case-{label}"
        case.mkdir(parents=True)
        (case / "score.json").write_text(json.dumps({"rulesVersion": version, "mark": "before"}), encoding="utf-8")
        (runs / f"{label}.jsonl").write_text(json.dumps({"item": f"{SET}/R01", "case": f"case-{label}", "lines": {"x": 0}}) + "\n", encoding="utf-8")
    monkeypatch.setattr(evalset, "CoreSettings", lambda: SimpleNamespace(data_dir=tmp_path))

    class Manager:
        def __init__(self, *_, **__):
            pass

        def get(self, case_id):
            return SimpleNamespace(dir=tmp_path / "cases" / case_id)

        def state(self, case):
            return {}

        def close(self):
            pass

    def score_into(record, gold, directory, state, settings):
        (directory / "score.json").write_text(json.dumps({"rulesVersion": current, "mark": "after"}), encoding="utf-8")
        record["lines"] = {"x": 1}
        return {}

    monkeypatch.setattr(runner_module, "RunManager", Manager)
    monkeypatch.setattr(evalset, "_score_into", score_into)
    monkeypatch.setattr(goldset, "load", lambda *a, **k: None)
    return tmp_path, runs


def args(**given) -> argparse.Namespace:
    return argparse.Namespace(**{"set_name": SET, "label": None, "all": False, "yes": False, "upgrade_rules": False, "missing": False, **given})


def marks(root) -> dict[str, str]:
    return {label: json.loads((root / "cases" / f"case-{label}" / "score.json").read_text())["mark"] for label in ("old", "new")}


def test_a_rescore_without_labels_is_refused_and_writes_nothing(records):
    root, runs = records
    before = {p.name: p.read_bytes() for p in runs.iterdir()}
    assert evalset.rescore(args()) == 2
    assert evalset.rescore(args(all=True)) == 2  # every label needs the confirmation as well
    assert evalset.rescore(args(label=["nowhere"])) == 2
    assert marks(root) == {"old": "before", "new": "before"} and {p.name: p.read_bytes() for p in runs.iterdir()} == before


def test_a_run_scored_under_other_rules_keeps_its_score_unless_the_upgrade_is_asked_for(records):
    root, runs = records
    old_line = (runs / "old.jsonl").read_bytes()
    assert evalset.rescore(args(label=["old", "new"])) == 0
    assert marks(root) == {"old": "before", "new": "after"} and (runs / "old.jsonl").read_bytes() == old_line
    assert evalset.rescore(args(all=True, yes=True)) == 0
    assert marks(root)["old"] == "before"  # --all does not move other rules either
    assert evalset.rescore(args(label=["old"], upgrade_rules=True)) == 0
    assert marks(root)["old"] == "after" and json.loads((runs / "old.jsonl").read_text())["lines"] == {"x": 1}


def test_a_check_scores_again_compares_with_what_is_kept_and_writes_nothing(records, monkeypatch):
    """rescore --check (design 35 §6): free proof that a change of shared code leaves the kept scores as they are."""
    root, runs = records
    current = str(goldset.load_rules(evalset._set_dir(SET)).get("version"))
    report = {"rulesVersion": current, "mark": "kept"}
    kept = root / "cases" / "case-new" / "score.json"
    kept.write_text(evalset._report_text(report), encoding="utf-8")
    (runs / "new.jsonl").write_text(json.dumps({"item": f"{SET}/R01", "case": "case-new", "lines": {"x": 1}}) + "\n", encoding="utf-8")
    monkeypatch.setattr(evalset, "_lines_of", lambda report: {"x": 1})
    before = {p: p.read_bytes() for p in [*runs.iterdir(), kept, root / "cases" / "case-old" / "score.json"]}

    monkeypatch.setattr(evalset, "_scored", lambda *a, **k: dict(report))
    assert evalset.rescore(args(all=True, check=True)) == 0  # the same report: nothing moved, and --all needs no --yes to read
    monkeypatch.setattr(evalset, "_scored", lambda *a, **k: {**report, "mark": "moved"})
    assert evalset.rescore(args(label=["new"], check=True)) == 1  # the scorer would now write something else
    assert evalset.rescore(args(label=["old"], check=True)) == 0  # kept under other rules: left out, as when rescoring
    assert {p: p.read_bytes() for p in before} == before
