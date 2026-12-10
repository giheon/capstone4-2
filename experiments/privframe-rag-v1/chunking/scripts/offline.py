"""Design 40 §6 step 4: the offline chunker comparison (free; ledgers + position tables + span table only).

For each chunker's condition (`<chunker>-<setting>`) on the record-eval set and the fixed queries:
- presentation (§5.3): Recall@B and Precision@B (fixed queries), required-evidence delivery @B (record-eval, by
  kind too), preservation (index);
- judgement (§5.4): the service-setting delivery by kind, delivered characters · tokens · budget use, header
  characters, statute chunks and distinct articles, chunk count and length;
- robustness (§5.5): delivery at 0.5B · 1B · 2B, the first key text's position in reading order, leaving one
  scenario out, a run-level bootstrap 95 % interval of the difference to structured (reference only);
- the §6 rule of each chunker against structured, @B and at the service setting (step 7 (b) reads it).
Writes 40-records/analysis/offline/<name>.json and verdict tables under verdicts/<set>/. A file that exists is
never overwritten (a new name gets the time).
Usage (repository root):
  uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/offline.py --setting w20-s25 --name step4-w20-s25
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import span_cover as sc  # noqa: E402

RECORDS = sc.RECORDS
CHUNKERS = ("structured", "article-prefix", "fixed-600", "fixed-1200")
SCENARIOS = ("R01", "R02", "R03", "R04")
BOOTSTRAP = 2000
SEED = 40


def calls_summary(set_name: str, condition: str) -> list[dict[str, Any]]:
    return sc.read_gz(RECORDS / "replay" / set_name / condition / "calls.jsonl.gz")


def mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def reading_order(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The order the analyst reads one call's list in: grouped 규범 · 해석 · 참고 (knowledge.format_hits), rank within."""
    return sorted(rows, key=lambda r: ((r.get("authority") if r.get("authority") in (1, 2, 3) else 3), r["rank"]))


def first_key_position(rows: list[dict[str, Any]], view: str, run_bundles: dict[str, list[sc.Bundle]], table: sc.Table) -> list[int]:
    """Per (run, bundle) reached in that view: the rendered characters read before the first chunk that holds any of
    the bundle's key characters, calls in order, each call's chunks in reading order (header lines between groups
    left out: an approximation within a few dozen characters)."""
    by_run: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for row in rows:
        if row["view"] == view:
            by_run.setdefault(row["run"], {}).setdefault(row["call"], []).append(row)
    out = []
    for run, calls in by_run.items():
        for bundle in run_bundles.get(run, []):
            spans = [table.spans[s] for a in bundle.alternatives for s in a.spans]
            read = 0
            found = None
            for call in calls:  # calls in the ledger's order (the set's order)
                for row in reading_order(calls[call]):
                    union = sc.Union.of(sc.pieces_of(row))
                    if any(union.cover(span)[0] for span in spans):
                        found = read
                        break
                    read += int(row["renderedChars"]) + 1
                if found is not None:
                    break
            if found is not None:
                out.append(found)
    return out


def bootstrap(base: list[dict[str, Any]], new: list[dict[str, Any]]) -> dict[str, float]:
    """Run-level resampling of the difference in delivery (new − base), 95 % percentile interval. Reference only."""
    by_run_b: dict[str, list[int]] = {}
    by_run_n: dict[str, list[int]] = {}
    for j in base:
        by_run_b.setdefault(j["run"]["run"], []).append(int(j["delivered"]))
    for j in new:
        by_run_n.setdefault(j["run"]["run"], []).append(int(j["delivered"]))
    runs = sorted(by_run_b)
    rng = random.Random(SEED)
    diffs = []
    for _ in range(BOOTSTRAP):
        pick = [runs[rng.randrange(len(runs))] for _ in runs]
        total = sum(len(by_run_b[r]) for r in pick)
        diffs.append((sum(sum(by_run_n[r]) for r in pick) - sum(sum(by_run_b[r]) for r in pick)) / total if total else 0.0)
    diffs.sort()
    return {"low": round(diffs[int(0.025 * BOOTSTRAP)], 4), "high": round(diffs[int(0.975 * BOOTSTRAP) - 1], 4), "resamples": BOOTSTRAP, "seed": SEED}


STAGES = ("first", "rerankInput", "perQuery", "final")


def funnel(set_name: str, condition: str, meta: dict[str, Any], runs: list[dict[str, Any]], table: sc.Table) -> dict[str, Any]:
    """§5.4 stage losses at the service setting, from the replay trace: per run, the union over its calls (general and
    statute searches together) of the chunks each stage held: first = dense ∪ BM25 candidates, rerankInput = the RRF
    top (what the reranker read), perQuery = each search's returned list, final = the composed list (the service view).
    Each stage is judged like delivery (wholly covered alternatives), so the four M fall from left to right."""
    import hashlib

    path = RECORDS / "replay" / set_name / condition / "trace.jsonl.gz"
    if hashlib.sha256(path.read_bytes()).hexdigest() != meta["files"]["trace.jsonl.gz"]["sha256"]:
        raise SystemExit(f"{condition} trace의 sha256이 meta.json과 다릅니다")
    positions = sc.positions_of(meta["index"])
    run_of = {}
    for call in calls_summary(set_name, condition):
        run_of[call["call"]] = call.get("run")
    stage_ids: dict[str, dict[str, set[str]]] = {s: {} for s in STAGES}
    for line in sc.read_gz(path):
        run = run_of.get(line["call"]) or line["call"].rpartition("#")[0]
        for step in line["steps"]:
            if step.get("step") == "search":
                stage_ids["first"].setdefault(run, set()).update(step.get("dense") or [], step.get("bm25") or [])
                stage_ids["rerankInput"].setdefault(run, set()).update(c for c, _ in step.get("fused") or [])
                stage_ids["perQuery"].setdefault(run, set()).update(step.get("result") or [])
            elif step.get("step") == "many":
                stage_ids["final"].setdefault(run, set()).update(step.get("result") or [])
    out = {}
    for stage in STAGES:
        rows = [{**positions[c], "view": stage, "run": run, "call": None, "rank": None, "path": None} for run, ids in stage_ids[stage].items() for c in sorted(ids)]
        t = sc.tally(sc.judge_runs(runs, rows, stage, table))
        out[stage] = {"M": round(t.m, 4), "delivered": t.delivered, "total": t.total, "byKind": {k: v["delivered"] for k, v in t.as_json()["byKind"].items()}}
    return out


def kinds_returned(rows: list[dict[str, Any]], view: str) -> dict[str, Any]:
    """§5.4 per document kind in that view: chunks returned per call and their mean rank."""
    calls = {r["call"] for r in rows if r["view"] == view}
    by_kind: dict[str, list[int]] = {}
    for r in rows:
        if r["view"] == view:
            by_kind.setdefault(r["kind"], []).append(int(r["rank"]))
    return {k: {"perCall": round(len(v) / len(calls), 3) if calls else None, "meanRank": round(mean(v), 2)} for k, v in sorted(by_kind.items())}


def item_scenario(run: dict[str, Any]) -> str:
    return run["item"][:3]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--setting", default="w20-s25")
    parser.add_argument("--chunkers", nargs="+", default=list(CHUNKERS))
    parser.add_argument("--name", required=True)
    args = parser.parse_args()
    table = sc.load_table()
    relevant = sc.relevance()
    fixed_calls = [json.loads(line) for line in (sc.SETUP / "calls-fixed.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    runs = sc.runs_of("record-eval")
    run_bundles = {r["run"]: table.of_item(sc.item_key(r)) for r in runs}
    positions_meta = json.loads((sc.SETUP / "chunk-positions" / "meta.json").read_text(encoding="utf-8"))
    out: dict[str, Any] = {"design": "40 §6 4단계", "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "setting": args.setting,
                           "spans": {"file": sc.SPANS_V1.name, "sha256": table.sha256}, "chunkers": {}}  # fmt: skip
    judged: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for chunker in args.chunkers:
        condition = f"{chunker}-{args.setting}"
        rows_r, meta_r = sc.condition_rows("record-eval", condition)
        rows_f, meta_f = sc.condition_rows("fixed", condition)
        entry: dict[str, Any] = {"condition": condition, "index": meta_r["index"], "ledgers": {"record-eval": meta_r["files"]["ledger.jsonl.gz"]["sha256"], "fixed": meta_f["files"]["ledger.jsonl.gz"]["sha256"]},
                                 "ledgerFormat": meta_r.get("ledgerFormat", 1)}  # fmt: skip
        judged[chunker] = {}
        for view in ("service", "budget", "budget@0.5", "budget@2"):
            j = sc.judge_runs(runs, rows_r, view, table)
            judged[chunker][view] = j
            if view in ("service", "budget"):
                data = sc.verdict_csv("record-eval", condition, view, j)
                sc.write_once(RECORDS / "verdicts" / "record-eval" / f"{condition}.{view}.csv", data)
            t = sc.tally(j)
            entry[f"delivery[{view}]"] = {"M": round(t.m, 4), "delivered": t.delivered, "total": t.total, "byKind": t.as_json()["byKind"]}
        for view in ("budget", "service"):
            f = sc.fixed_scores(rows_f, view, table, fixed_calls, relevant)
            entry[f"fixed[{view}]"] = {"recall": round(f["recall"], 4), "precision": round(f["precision"], 4), "queries": f["queries"], "withoutBundles": f["withoutBundles"]}
        info = next(v for v in positions_meta["chunkers"].values() if v["fingerprint"] == meta_r["index"])
        positions = sc.read_gz(sc.SETUP / "chunk-positions" / info["file"])
        kept = sc.preserved(table, positions)
        entry["preservation"] = {"preserved": kept["preserved"], "spans": kept["spans"], "rate": round(kept["rate"], 4), "failed": sorted(s for s, v in kept["perSpan"].items() if not v["preserved"])}
        entry["chunks"] = {"count": len(positions), "meanBody": round(mean([p["bodyChars"] for p in positions]), 1), "meanPrefix": round(mean([p["prefixChars"] for p in positions]), 1)}
        summary = calls_summary("record-eval", condition)
        for view in ("service", "budget"):
            parts = [s[view] for s in summary if view in s]
            entry[f"cost[{view}]"] = {
                "meanRendered": round(mean([p["renderedChars"] for p in parts]), 1), "meanTokens": round(mean([p["tokens"] for p in parts if p.get("tokens") is not None]) or 0, 1),
                "meanChunks": round(mean([p["chunks"] for p in parts]), 2),
                **({"meanUse": round(mean([p["use"] for p in parts if p.get("use") is not None]), 4), "meanHeader": round(mean([p["headerChars"] for p in parts]), 1),
                    "meanN": round(mean([p["N"] for p in parts if p.get("N")]), 2), "empty": sum(1 for p in parts if p.get("empty"))} if view == "budget" else {}),
            }  # fmt: skip
        statute_rows = [r for r in rows_r if r["view"] == "budget" and r["kind"] in ("law", "admrul")]
        entry["statutes[budget]"] = {"chunks": len(statute_rows), "distinctArticles": len({(r["doc"], r["unit"]) for r in statute_rows}), "byStatutePlace": sum(r["path"] == "statute" for r in statute_rows)}
        first = first_key_position(rows_r, "budget", run_bundles, table)
        entry["firstKeyChars[budget]"] = {"reached": len(first), "median": sorted(first)[len(first) // 2] if first else None, "mean": round(mean(first), 1) if first else None}
        entry["funnel[service]"] = funnel("record-eval", condition, meta_r, runs, table)
        entry["kinds[service]"] = kinds_returned(rows_r, "service")
        entry["kinds[budget]"] = kinds_returned(rows_r, "budget")
        entry["leaveOneOut[budget]"] = {s: round(sc.tally([j for j in judged[chunker]["budget"] if item_scenario(j["run"]) != s]).m, 4) for s in SCENARIOS}
        out["chunkers"][chunker] = entry
    if "structured" in judged:
        for chunker in [c for c in args.chunkers if c != "structured"]:
            for view in ("budget", "service"):
                d = sc.decide(sc.tally(judged["structured"][view]), sc.tally(judged[chunker][view]))
                out["chunkers"][chunker][f"vsStructured[{view}]"] = {"verdict": d["verdict"], **d["newOverBase"], "bootstrap": bootstrap(judged["structured"][view], judged[chunker][view])}
    path = RECORDS / "analysis" / "offline" / f"{args.name}.json"
    if path.exists():
        path = path.with_name(f"{path.stem}-{time.strftime('%Y%m%d-%H%M%S')}.json")
    sc.write_once(path, (json.dumps(out, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    print(f"기록: {path.relative_to(RECORDS)}")
    for chunker, e in out["chunkers"].items():
        print(chunker, "| 전달@B", e["delivery[budget]"]["M"], {k: (v["delivered"], v["total"]) for k, v in e["delivery[budget]"]["byKind"].items()},
              "| 서비스", e["delivery[service]"]["M"], "| R@B", e["fixed[budget]"]["recall"], "P@B", e["fixed[budget]"]["precision"], "| 보존", e["preservation"]["rate"],
              "|", {v: e[f"vsStructured[{v}]"]["verdict"] for v in ("budget", "service")} if "vsStructured[budget]" in e else "")  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
