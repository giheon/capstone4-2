"""Design 29: variant runs judged on the reviewed variant legal answers (variants_legal.yaml), with the same judge
as the base runs, into a separate verdict file; the official loading and the base runs' path stay as they were."""
from __future__ import annotations

import argparse
import hashlib
import json
from types import SimpleNamespace

import pytest
import yaml

from privframe.harness import prompts
from privframe.harness import issuejudge
from privframe.service import goldset
from privframe.service import runner as runner_module

SET = "privframe-rag-v1"
SET_DIR = goldset.EVALSETS / SET


def test_the_judge_reads_the_text_it_read_when_the_base_runs_were_judged():
    # issues-v1 as of the re-judging of 2026-11-28 (design 27 §27.12, commit 6f9d0f7); the variant runs use the same
    assert prompts.ISSUE_JUDGE_CRITERIA == "issues-v1"
    assert hashlib.sha256(prompts.ISSUE_JUDGE_PROMPT.encode()).hexdigest()[:16] == "4ab4ab7232c1c54c"


def test_a_base_run_is_judged_on_the_official_answers_and_a_variant_on_its_reviewed_legal_answers():
    for item in ("R01", "R02", "R03", "R04"):
        base = issuejudge._gold(SET, {"item": f"{SET}/{item}"})
        assert base.legal == goldset.load(SET_DIR / item, goldset.load_rules(SET_DIR)).legal
        drafted = yaml.safe_load((SET_DIR / item / "variants_legal.yaml").read_text(encoding="utf-8"))
        for spec in drafted["variants"]:
            gold = issuejudge._gold(SET, {"item": f"{SET}/{item}", "variant": spec["id"]})
            assert [i["id"] for i in issuejudge.issues_of(gold)] == [i["id"] for i in spec["issues"]]
            assert gold.variant["id"] == spec["id"]
            assert goldset.load(SET_DIR / item, goldset.load_rules(SET_DIR), spec["id"]).legal["issues"] == []  # the official loading is unchanged


def test_only_a_reviewed_variant_legal_file_is_read(tmp_path):
    for name in ("card.yaml", "gold_decision.yaml", "gold_legal.yaml", "gold_interaction.yaml", "gold_visual.csv", "variants.yaml"):
        (tmp_path / name).write_bytes((SET_DIR / "R01" / name).read_bytes())
    drafted = yaml.safe_load((SET_DIR / "R01" / "variants_legal.yaml").read_text(encoding="utf-8"))
    (tmp_path / "variants_legal.yaml").write_text(yaml.safe_dump({**drafted, "status": "draft"}, allow_unicode=True), encoding="utf-8")
    with pytest.raises(goldset.GoldError):
        goldset.load_with_variant_legal(tmp_path, goldset.load_rules(SET_DIR), "V1")


@pytest.fixture
def variant_records(tmp_path, monkeypatch):
    runs = tmp_path / "evalruns" / SET / "runs"
    runs.mkdir(parents=True)
    (runs / "lab.jsonl").write_text("\n".join(json.dumps({"item": f"{SET}/R01", "variant": v, "case": f"c{i}"}) for i, v in enumerate(["V1", "H1"])) + "\n" + json.dumps({"item": f"{SET}/R01", "case": "base"}) + "\n", encoding="utf-8")
    for case in ("c0", "c1", "base"):
        (tmp_path / "cases" / case).mkdir(parents=True)
    monkeypatch.setattr(issuejudge, "CoreSettings", lambda: SimpleNamespace(data_dir=tmp_path))
    calls = []

    class Manager:
        def __init__(self, *_, **__):
            pass

        def get(self, case_id):
            return SimpleNamespace(dir=tmp_path / "cases" / case_id, events=[])

        def state(self, case):
            return {}

        def close(self):
            pass

    monkeypatch.setattr(runner_module, "RunManager", Manager)
    monkeypatch.setattr("privframe.harness.goldaudit.ask", lambda *a, **k: calls.append(1) or {"issues": []})
    return tmp_path, calls


def args(**given) -> argparse.Namespace:
    return argparse.Namespace(**{"set_name": SET, "label": ["lab"], "model": "m", "repeat": 1, "yes": True, "variants": True, "file": None, **given})


def test_variant_verdicts_never_go_to_the_official_file_nor_over_an_earlier_one(variant_records):
    root, calls = variant_records
    assert issuejudge.judge(args()) == 2 and not calls  # the official file name is refused
    (root / "cases" / "c1" / "issue-judge.29.json").write_text("{}", encoding="utf-8")
    assert issuejudge.judge(args(file="issue-judge.29.json")) == 2 and not calls  # an earlier verdict is kept
    assert (root / "cases" / "c1" / "issue-judge.29.json").read_text(encoding="utf-8") == "{}"


def test_variant_verdicts_say_which_answers_they_were_judged_against(variant_records):
    root, calls = variant_records
    (root / "evalruns" / SET / "analysis").mkdir(parents=True)
    assert issuejudge.judge(args(file="issue-judge.29.json")) == 0 and len(calls) == 2  # the two variant runs, not the base one
    verdict = json.loads((root / "cases" / "c0" / "issue-judge.29.json").read_text(encoding="utf-8"))
    assert verdict["criteria"] == "issues-v1" and verdict["gold"].startswith("variants_legal.yaml (평가셋 0.6.0 · 변형 V1")
    assert not (root / "cases" / "base" / "issue-judge.29.json").exists() and not (root / "cases" / "c0" / "issue-judge.json").exists()
