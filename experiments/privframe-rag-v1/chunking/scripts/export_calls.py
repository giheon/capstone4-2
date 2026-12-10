"""Design 40 §3: the search calls each query set replays (free).

Writes, under 40-records/setup/:
- calls-<set>.jsonl: one line per search tool call: the run it came from (arm, item, variant, turn, case, source
  chunker), its place in the run, the queries, k and kinds as the analyst sent them, and the chunk ids the run
  received (for checks only: those came from the index the run used).
- calls-<set>.runs.jsonl: one line per run, also the runs that never searched (they stay in the denominator, §3).
- calls-<set>.meta.json: where it came from (commit, source files and their sha256), counts.

Sets:
- selection: design 38 P2–P5 (38-records/measurement/runs.jsonl arms m3-p2..m3-p5), traces from the transfer bundle
  data/transfer/40/38-runs/<case>/analyst/retrieval-trace.jsonl
- record-eval: design 39 records in git, 39-records/runs/{m3-m2a, m3-p1, m3-p6a, m3-p6b, m3-p6c}/<item>-t<n>/
  (m3s-* are smoke runs and left out). Not opened for any metric before the common setting is fixed (§3).
- fixed: the 32 fixed queries (evalsets/<set>/R0n/retrieval_queries.yaml), one call each.
- new (step 5): the design 40 live runs as kept in git by export_runs.py (40-records/runs/<label>/runs.jsonl and each
  run's retrieval-trace.jsonl); the source chunker is the run's own (its rag.chunking override).
Usage (repository root): uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/export_calls.py selection record-eval fixed
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[4]
HERE = Path(__file__).resolve().parents[1]
OUT = HERE / "40-records" / "setup"
M3 = ROOT / "experiments" / "privframe-rag-v1" / "analyst-m3"
SET_ID = "privframe-rag-v1"
SELECTION_ARMS = ("m3-p2", "m3-p3", "m3-p4", "m3-p5")
RECORD_EVAL_ARMS = ("m3-m2a", "m3-p1", "m3-p6a", "m3-p6b", "m3-p6c")
SOURCE_CHUNKER = "structured"  # every design 38 · 39 run searched the structured index (with KURE-v1)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_key(item: str, variant: str | None, turn: int) -> str:
    return f"{item}{'@' + variant if variant else ''}-t{turn}"


def calls_of(trace: Path) -> list[dict[str, Any]]:
    if not trace.exists():
        return []
    return [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines() if line.strip()]


def selection() -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, str]]:
    runs_file = M3 / "38-records" / "measurement" / "runs.jsonl"
    rows = [json.loads(line) for line in runs_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    rows = [r for r in rows if r["arm"] in SELECTION_ARMS]
    sources = {str(runs_file.relative_to(ROOT)): sha256(runs_file)}
    return _collect(rows, lambda r: ROOT / "data" / "transfer" / "40" / "38-runs" / r["case"] / "analyst" / "retrieval-trace.jsonl", sources)


def record_eval() -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, str]]:
    index_file = M3 / "39-records" / "runs" / "index.json"
    index = json.loads(index_file.read_text(encoding="utf-8"))
    rows = []
    for key, entry in index.items():
        arm, run = key.split("/", 1)
        if arm not in RECORD_EVAL_ARMS:
            continue
        name, _, turn = run.rpartition("-t")
        item, _, variant = name.partition("@")
        rows.append({"arm": arm, "item": item, "variant": variant or None, "turn": int(turn), "case": entry["case"], "status": "COMPLETED"})
    sources = {str(index_file.relative_to(ROOT)): sha256(index_file)}
    return _collect(rows, lambda r: M3 / "39-records" / "runs" / r["arm"] / run_key(r["item"], r["variant"], r["turn"]) / "retrieval-trace.jsonl", sources)


def _collect(rows: list[dict[str, Any]], trace_of, sources: dict[str, str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, str]]:
    calls, runs = [], []
    for r in sorted(rows, key=lambda r: (r["arm"], r["item"], r["variant"] or "", r["turn"])):
        trace = trace_of(r)
        found = calls_of(trace)
        if trace.exists():
            sources[str(trace.relative_to(ROOT)).replace("\\", "/")] = sha256(trace)
        run = {"run": f"{r['arm']}/{run_key(r['item'], r['variant'], r['turn'])}", "arm": r["arm"], "item": r["item"], "variant": r["variant"], "turn": r["turn"],
               "case": r["case"], "status": r.get("status"), "sourceChunker": SOURCE_CHUNKER, "calls": len(found), "queries": sum(len(c["queries"]) for c in found)}  # fmt: skip
        runs.append(run)
        for number, call in enumerate(found, 1):
            calls.append({
                "call": f"{run['run']}#{number}", "run": run["run"], "arm": r["arm"], "item": r["item"], "variant": r["variant"], "turn": r["turn"], "case": r["case"],
                "sourceChunker": SOURCE_CHUNKER, "number": number, "toolCall": call.get("call"), "queries": call["queries"], "k": call.get("k"), "kinds": call.get("kinds"),
                "recordedResult": call.get("result"),
            })  # fmt: skip
    return calls, runs, sources


def fixed() -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, str]]:
    calls, runs, sources = [], [], {}
    for item in ("R01", "R02", "R03", "R04"):
        path = ROOT / "evalsets" / SET_ID / item / "retrieval_queries.yaml"
        sources[str(path.relative_to(ROOT)).replace("\\", "/")] = sha256(path)
        for number, query in enumerate(yaml.safe_load(path.read_text(encoding="utf-8"))["queries"], 1):
            calls.append({"call": f"fixed/{item}#{number}", "run": f"fixed/{item}#{number}", "item": item, "variant": None, "number": number, "queries": [query], "k": 8, "kinds": None})
            runs.append({"run": f"fixed/{item}#{number}", "item": item, "variant": None, "calls": 1, "queries": 1})
    return calls, runs, sources


NEW_LABELS = ("m40b-structured", "m40b-unit", "m40b-fixed-600", "m40b-fixed-1200")


def new() -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, str]]:
    runs_dir = HERE / "40-records" / "runs"
    calls, runs, sources = [], [], {}
    for label in NEW_LABELS:
        path = runs_dir / label / "runs.jsonl"
        sources[str(path.relative_to(ROOT)).replace("\\", "/")] = sha256(path)
        for record in (json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()):
            item = record["item"].partition("/")[2]
            key = run_key(item, record.get("variant"), int(record["turn"]))
            trace = runs_dir / label / key / "retrieval-trace.jsonl"
            found = calls_of(trace)
            if trace.exists():
                sources[str(trace.relative_to(ROOT)).replace("\\", "/")] = sha256(trace)
            source = str((record.get("overrides") or {}).get("rag.chunking") or "structured")
            run = {"run": f"{label}/{key}", "arm": label, "item": item, "variant": record.get("variant"), "turn": int(record["turn"]), "case": record["case"],
                   "status": record.get("status"), "error": record.get("error"), "sourceChunker": source, "calls": len(found), "queries": sum(len(c["queries"]) for c in found)}  # fmt: skip
            runs.append(run)
            for number, call in enumerate(found, 1):
                calls.append({
                    "call": f"{run['run']}#{number}", "run": run["run"], "arm": label, "item": item, "variant": record.get("variant"), "turn": int(record["turn"]),
                    "case": record["case"], "sourceChunker": source, "number": number, "toolCall": call.get("call"), "queries": call["queries"], "k": call.get("k"),
                    "kinds": call.get("kinds"), "recordedResult": call.get("result"),
                })  # fmt: skip
    return calls, runs, sources


SETS = {"selection": selection, "record-eval": record_eval, "fixed": fixed, "new": new}


def main(names: list[str]) -> int:
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    for name in names or ["selection", "record-eval", "fixed"]:
        calls, runs, sources = SETS[name]()
        target = OUT / f"calls-{name}.jsonl"
        if target.exists():
            old = target.read_bytes()
            new = "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in calls).encode("utf-8")
            if old != new:
                raise SystemExit(f"{target.name}이(가) 이미 있고 내용이 다릅니다. 결과 파일은 덮어쓰지 않습니다(계획서 §10.1).")
        target.write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in calls), encoding="utf-8")
        (OUT / f"calls-{name}.runs.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in runs), encoding="utf-8")
        meta = {"set": name, "commit": commit, "runs": len(runs), "runsWithoutSearch": sum(1 for r in runs if not r["calls"]), "calls": len(calls),
                "queries": sum(len(c["queries"]) for c in calls), "callsSha256": sha256(target), "sources": sources}  # fmt: skip
        (OUT / f"calls-{name}.meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"{name}: 실행 {meta['runs']} (검색 안 함 {meta['runsWithoutSearch']}) · 호출 {meta['calls']} · 질의 {meta['queries']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
