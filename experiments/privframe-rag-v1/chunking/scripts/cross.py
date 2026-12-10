"""Design 40 §6 step 6: the cross replay of the new query set (free; ledgers + position tables + span table only).

verify   The replay tool check, before any metric: every call replayed on its own source chunker at the service setting
         must give the chunk ids, in the same order, that the live run received (calls-new.jsonl `recordedResult`,
         from the run's retrieval trace). Writes cross/verify.json; any difference exits non-zero (§11: stop).
matrix   Per replay chunker: required-evidence delivery @B (the primary, §5.3) and at the service setting, overall and
         by kind, and at 0.5B · 2B; the 4×4 matrix source chunker × replay chunker (§5.5, home advantage); calls and
         queries per source; the §6 rule of each chunker against structured (@B is step 7 (a)) with a run-level
         bootstrap (reference). Pair exclusion (§3): an (item, variant, turn) whose run failed for a technical reason at
         some source is left out at every source (an output check failure is kept, span_cover.technical_failure); the
         share left out is reported (§11: more than 5 % stops).
         Writes cross/<name>.json and verdict tables verdicts/new/<condition>.<view>.csv. Nothing is overwritten.
Usage (repository root):
  uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/cross.py verify
  uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/cross.py matrix --name step6-w20-s25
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
from offline import CHUNKERS, bootstrap  # noqa: E402

RECORDS = sc.RECORDS
OUT = RECORDS / "cross"
SET = "new"
VIEWS = ("budget", "service", "budget@0.5", "budget@2")
EXCLUDE_MAX = 0.05  # §11: pair exclusion above 5 % stops


def calls_of() -> list[dict[str, Any]]:
    return [json.loads(line) for line in (sc.SETUP / f"calls-{SET}.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]


def service_lists(rows: list[dict[str, Any]]) -> dict[str, list[str]]:
    by_call: dict[str, list[tuple[int, str]]] = {}
    for row in rows:
        if row["view"] == "service":
            by_call.setdefault(row["call"], []).append((int(row["rank"]), row["chunk_id"]))
    return {call: [cid for _, cid in sorted(items)] for call, items in by_call.items()}


def verify(setting: str, chunkers: list[str]) -> int:
    calls = calls_of()
    report: dict[str, Any] = {"design": "40 §6 6단계 재생 도구 검증", "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "setting": setting, "chunkers": {}}
    bad = 0
    for chunker in chunkers:
        mine = [c for c in calls if c["sourceChunker"] == chunker]
        rows, meta = sc.condition_rows(SET, f"{chunker}-{setting}")
        replayed = service_lists(rows)
        differs = []
        for call in mine:
            got = replayed.get(call["call"], [])
            if got != list(call.get("recordedResult") or []):
                first = next((i for i, (a, b) in enumerate(zip(got, call.get("recordedResult") or [])) if a != b), min(len(got), len(call.get("recordedResult") or [])))
                differs.append({"call": call["call"], "firstDifferentRank": first + 1, "replayed": got, "recorded": call.get("recordedResult")})
        bad += len(differs)
        report["chunkers"][chunker] = {"index": meta["index"], "calls": len(mine), "same": len(mine) - len(differs), "differs": differs}
        print(f"{chunker}: 호출 {len(mine)} · 같음 {len(mine) - len(differs)} · 다름 {len(differs)}")
    report["verdict"] = "같음" if bad == 0 else "다름"
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / ("verify.json" if list(chunkers) == list(CHUNKERS) else f"verify-{'+'.join(chunkers)}.json")
    if path.exists():
        path = path.with_name(f"{path.stem}-{time.strftime('%Y%m%d-%H%M%S')}.json")
    sc.write_once(path, (json.dumps(report, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    print(f"기록: {path.relative_to(RECORDS)} · {report['verdict']}")
    return 0 if bad == 0 else 1


def kept_runs(runs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    failed = {(r["item"], r.get("variant") or "", r["turn"]) for r in runs if sc.technical_failure(r)}
    kept = [r for r in runs if (r["item"], r.get("variant") or "", r["turn"]) not in failed]
    return kept, sorted(f"{i}{'@' + v if v else ''}-t{t}" for i, v, t in failed)


def matrix(setting: str, name: str) -> int:
    table = sc.load_table()
    runs = sc.runs_of(SET)
    calls = calls_of()
    kept, excluded = kept_runs(runs)
    share = 1 - len(kept) / len(runs) if runs else 0.0
    out: dict[str, Any] = {
        "design": "40 §6 6단계 교차 재생", "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "setting": setting, "spans": {"file": sc.SPANS_V1.name, "sha256": table.sha256},
        "runs": {"all": len(runs), "kept": len(kept), "excludedPairs": excluded, "excludedShare": round(share, 4)},
        "sources": {c: {"runs": sum(r["sourceChunker"] == c for r in kept), "runsWithoutSearch": sum(r["sourceChunker"] == c and not r["calls"] for r in kept),
                        "calls": sum(r["calls"] for r in kept if r["sourceChunker"] == c), "queries": sum(r["queries"] for r in kept if r["sourceChunker"] == c)} for c in CHUNKERS},
        "chunkers": {},
    }  # fmt: skip
    kept_names = {r["run"] for r in kept}
    out["sources"]["callsCheck"] = sum(1 for c in calls if c["run"] in kept_names)
    judged: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for chunker in CHUNKERS:
        condition = f"{chunker}-{setting}"
        rows, meta = sc.condition_rows(SET, condition)
        entry: dict[str, Any] = {"condition": condition, "index": meta["index"], "ledger": meta["files"]["ledger.jsonl.gz"]["sha256"], "ledgerFormat": meta.get("ledgerFormat", 1)}
        judged[chunker] = {}
        for view in VIEWS:
            j = sc.judge_runs(kept, rows, view, table)
            judged[chunker][view] = j
            if view in ("budget", "service"):
                sc.write_once(RECORDS / "verdicts" / SET / f"{condition}.{view}.csv", sc.verdict_csv(SET, condition, view, j))
            t = sc.tally(j)
            entry[f"delivery[{view}]"] = {"M": round(t.m, 4), "delivered": t.delivered, "total": t.total, "byKind": t.as_json()["byKind"]}
            if view in ("budget", "service"):
                entry[f"bySource[{view}]"] = {}
                for source in CHUNKERS:
                    ts = sc.tally([x for x in j if x["run"]["sourceChunker"] == source])
                    entry[f"bySource[{view}]"][source] = {"M": round(ts.m, 4), "delivered": ts.delivered, "total": ts.total}
        out["chunkers"][chunker] = entry
    for chunker in [c for c in CHUNKERS if c != "structured"]:
        for view in ("budget", "service"):
            d = sc.decide(sc.tally(judged["structured"][view]), sc.tally(judged[chunker][view]))
            out["chunkers"][chunker][f"vsStructured[{view}]"] = {"verdict": d["verdict"], **d["newOverBase"], "bootstrap": bootstrap(judged["structured"][view], judged[chunker][view])}
    for view in ("budget", "service"):  # rows = source chunker (where the queries came from), columns = replay chunker
        out[f"matrix[{view}]"] = {source: {chunker: out["chunkers"][chunker][f"bySource[{view}]"][source]["M"] for chunker in CHUNKERS} for source in CHUNKERS}
    path = OUT / f"{name}.json"
    if path.exists():
        path = path.with_name(f"{path.stem}-{time.strftime('%Y%m%d-%H%M%S')}.json")
    sc.write_once(path, (json.dumps(out, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    print(f"기록: {path.relative_to(RECORDS)} · 실행 {len(kept)}/{len(runs)} (짝 제외 {share:.1%})")
    for chunker, e in out["chunkers"].items():
        print(chunker, "| 전달@B", e["delivery[budget]"]["M"], {k: (v["delivered"], v["total"]) for k, v in e["delivery[budget]"]["byKind"].items()},
              "| 서비스", e["delivery[service]"]["M"], "|", {v: e[f"vsStructured[{v}]"]["verdict"] for v in ("budget", "service")} if "vsStructured[budget]" in e else "")  # fmt: skip
    if share > EXCLUDE_MAX:
        print(f"짝 제외 {share:.1%} > 5 % (§11)")
        return 2
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("verify", "matrix"))
    parser.add_argument("--setting", default="w20-s25")
    parser.add_argument("--name", default="step6-w20-s25")
    parser.add_argument("--chunkers", nargs="+", default=list(CHUNKERS), help="verify: 이 청커가 출처인 호출만 (재생이 끝난 청커부터 바로 검증)")
    args = parser.parse_args()
    return verify(args.setting, args.chunkers) if args.command == "verify" else matrix(args.setting, args.name)


if __name__ == "__main__":
    sys.exit(main())
