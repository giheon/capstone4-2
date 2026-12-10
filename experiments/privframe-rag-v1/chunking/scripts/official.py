"""Design 40 §5.4: the official delivery rate of the replays (free; ledgers, the index chunks, the goldset).

The service scorer's own rule (scoring.trace_sources · _delivered): a required group (a provision, an either-or pair,
a required case or guide) is delivered when one piece of evidence the analyst was given names it: a provision by its
article in the unit or label, a case by its number in the label or text, a guide by its name and page. Here the
evidence of a run is every chunk of its calls in one view of a replay ledger, made into evidence as the search tool
makes it (knowledge.make_evidence from the index's chunks.jsonl). It credits a chunk that only names the authority
and does not need its text, so it is unfair to fixed lengths (a window starting mid-article carries no article
label): reported beside the span-based delivery, never decisive.
Live runs: score.json `sources` rows (the scorer ran on each run).
Writes 40-records/analysis/official-<name>.json. Nothing is overwritten.
Usage (repository root): uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/official.py --name w20-s25
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import span_cover as sc  # noqa: E402
from cross import kept_runs  # noqa: E402
from offline import CHUNKERS  # noqa: E402

RECORDS = sc.RECORDS
ROOT = Path(__file__).resolve().parents[4]
SET_DIR = ROOT / "evalsets" / "privframe-rag-v1"
LIVE_LABELS = {"structured": "m40b-structured", "article-prefix": "m40b-unit", "fixed-600": "m40b-fixed-600", "fixed-1200": "m40b-fixed-1200"}


def evidence_of(index: str) -> dict[str, dict[str, Any]]:
    from privframe.core.infra.settings import CoreSettings
    from privframe.core.rag import knowledge

    path = CoreSettings().data_dir / "corpus" / "index" / index / "chunks.jsonl"
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            c = json.loads(line)
            authority = int(c["authority"]) if str(c.get("authority") or "").isdigit() else None
            out[c["chunk_id"]] = knowledge.make_evidence(c["doc_id"], c["unit_id"], c["citation"], c["label"], c["kind"], authority, c["text"], path=c.get("path") or "")
    return out


def groups_of(item: str, variant: str | None, cache: dict[tuple[str, str], Any]) -> tuple[list[list[str]], dict[str, Any]]:
    from privframe.service import goldset, scoring

    key = (item, variant or "")
    if key not in cache:
        rules = goldset.load_rules(SET_DIR)
        gold = goldset.load(SET_DIR / item, rules, variant)
        cache[key] = ([group for group, _ in scoring.required_with_issues(gold)], gold.rules)
    return cache[key]


def official(runs: list[dict[str, Any]], rows: list[dict[str, Any]], view: str, evidence: dict[str, dict[str, Any]], cache: dict[tuple[str, str], Any]) -> dict[str, Any]:
    from privframe.service import scoring

    given: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if row["view"] == view:
            given.setdefault(row["run"], []).append(evidence[row["chunk_id"]])
    delivered = total = 0
    for run in runs:
        groups, rules = groups_of(run["item"], run.get("variant"), cache)
        mine = given.get(run["run"], [])
        for group in groups:
            total += 1
            delivered += any(scoring._delivered(g, mine, rules) for g in group)
    return {"rate": round(delivered / total, 4) if total else None, "delivered": delivered, "total": total}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True)
    parser.add_argument("--setting", default="w20-s25")
    args = parser.parse_args()
    cache: dict[tuple[str, str], Any] = {}
    out: dict[str, Any] = {"design": "40 §5.4 공식 전달률 (고정 길이에 불리, 판정에 쓰지 않음)", "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "setting": args.setting, "sets": {}}
    for set_name in ("record-eval", "new"):
        if not (sc.SETUP / f"calls-{set_name}.runs.jsonl").exists():
            continue
        runs = sc.runs_of(set_name)
        if set_name == "new":
            runs, _ = kept_runs(runs)
        entry = {}
        for chunker in CHUNKERS:
            condition = f"{chunker}-{args.setting}"
            if not (RECORDS / "replay" / set_name / condition).exists():
                continue
            rows, meta = sc.condition_rows(set_name, condition)
            evidence = evidence_of(meta["index"])
            entry[chunker] = {view: official(runs, rows, view, evidence, cache) for view in ("budget", "service")}
        out["sets"][set_name] = entry
    live = {}
    for chunker, label in LIVE_LABELS.items():
        path = RECORDS / "runs" / label / "runs.jsonl"
        if not path.exists():
            continue
        delivered = total = cited = 0
        for record in (json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()):
            item = record["item"].partition("/")[2]
            key = f"{item}{'@' + record['variant'] if record.get('variant') else ''}-t{record['turn']}"
            score_path = RECORDS / "runs" / label / key / "score.json"
            rows_ = (json.loads(score_path.read_text(encoding="utf-8")).get("sources") or {}).get("rows") or [] if score_path.exists() else []
            total += len(rows_)
            delivered += sum(bool(r.get("delivered")) for r in rows_)
            cited += sum(bool(r.get("cited")) for r in rows_)
        live[chunker] = {"delivered": delivered, "cited": cited, "total": total, "deliveredRate": round(delivered / total, 4) if total else None, "citedRate": round(cited / total, 4) if total else None}
    out["live"] = live
    path = RECORDS / "analysis" / f"official-{args.name}.json"
    if path.exists():
        path = path.with_name(f"{path.stem}-{time.strftime('%Y%m%d-%H%M%S')}.json")
    sc.write_once(path, (json.dumps(out, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    print(f"기록: {path.relative_to(RECORDS)}")
    for set_name, entry in out["sets"].items():
        for chunker, v in entry.items():
            print(set_name, chunker, {view: (x["rate"], x["delivered"], x["total"]) for view, x in v.items()})
    for chunker, v in live.items():
        print("live", chunker, v)
    return 0


if __name__ == "__main__":
    sys.exit(main())
