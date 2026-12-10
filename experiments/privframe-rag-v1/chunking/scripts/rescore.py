"""Design 40 §10.3: rescoring from the ledgers alone (free: no replay, no API, no corpus, no GPU).

Inputs: the replay ledgers (replay/<set>/<condition>/), the live-run ledgers (runs/<label>/), the chunk position tables
(setup/chunk-positions) and a span table version.
Options (each changes the post-hoc value only; §10.4):
  --spans <file>        another span table version (setup/key-spans.v2.yaml …); v1 is checked against its pin
  --kinds statute,…     only bundles of these kinds (statute · guide · precedent)
  --merge <file.yaml>   bundles taken as one: [{item: R01, groups: ["PIPA-22-1", "PIPA-25의2-1"]}, …]; the merged bundle
                        is delivered when any alternative of its members is
  --min-ratio 0.8       a bundle counts as delivered when its best alternative's covered ratio reaches this (default 1:
                        wholly covered)
  --sets record-eval,fixed,new,live · --conditions <chunker>,…
Writes analysis/rescore-<name>/summary.json: a header (span table version and sha256, options, reason, date) and, for
each value, the pre-registered one (v1, default options) beside the new one; and the new verdict tables under it.
--check: with v1 and the default options the values must equal the main results exactly (analysis/offline/<step4>.json,
cross/<step6>.json, analysis/live/<step5>.json; a file not yet written is skipped and named). Exit 1 on a difference.
Usage (repository root):
  uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/rescore.py --check
  uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/rescore.py --kinds statute --name statute-only --reason "…"
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

import span_cover as sc  # noqa: E402
from cross import kept_runs  # noqa: E402
from offline import CHUNKERS  # noqa: E402

RECORDS = sc.RECORDS
SETTING = "w20-s25"
LIVE_LABELS = {"structured": "m40b-structured", "article-prefix": "m40b-unit", "fixed-600": "m40b-fixed-600", "fixed-1200": "m40b-fixed-1200"}
REPLAY_VIEWS = ("budget", "service", "budget@0.5", "budget@2")
LIVE_VIEWS = {"received": ("search", "read"), "search": ("search",), "supports": ("supports",)}
MAIN = {"record-eval": RECORDS / "analysis" / "offline" / "step4-w20-s25.json", "new": RECORDS / "cross" / "step6-w20-s25.json", "live": RECORDS / "analysis" / "live" / "step5.json"}


class Options:
    def __init__(self, kinds: list[str] | None = None, merge: list[dict[str, Any]] | None = None, min_ratio: float = 1.0):
        self.kinds, self.merge, self.min_ratio = kinds, merge or [], min_ratio

    @property
    def default(self) -> bool:
        return not self.kinds and not self.merge and self.min_ratio >= 1.0

    def as_json(self) -> dict[str, Any]:
        return {"kinds": self.kinds, "merge": self.merge, "minRatio": self.min_ratio}

    def table(self, table: sc.Table) -> sc.Table:
        bundles = list(table.bundles)
        for rule in self.merge:
            members = [b for b in bundles if b.item == rule["item"] and b.id in rule["groups"]]
            if len(members) != len(rule["groups"]):
                raise SystemExit(f"--merge: {rule['item']}에 없는 묶음이 있습니다 {rule['groups']}")
            merged = sc.Bundle(rule["item"], tuple(g for b in members for g in b.group), members[0].kind, tuple(a for b in members for a in b.alternatives))
            bundles = [b for b in bundles if b not in members] + [merged]
        if self.kinds:
            bundles = [b for b in bundles if b.kind_group in self.kinds]
        return replace(table, bundles=bundles)

    def judged(self, judgements: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if self.min_ratio >= 1.0:
            return judgements
        return [{**j, "delivered": j["delivered"] or j["ratio"] >= self.min_ratio - 1e-12} for j in judgements]


def tally_json(judgements: list[dict[str, Any]]) -> dict[str, Any]:
    t = sc.tally(judgements)
    return {"M": round(t.m, 4), "delivered": t.delivered, "total": t.total, "byKind": t.as_json()["byKind"]}


def live_runs(label: str, chunker: str) -> list[dict[str, Any]]:
    path = RECORDS / "runs" / label / "runs.jsonl"
    out = []
    for record in (json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()):
        item = record["item"].partition("/")[2]
        key = f"{item}{'@' + record['variant'] if record.get('variant') else ''}-t{record['turn']}"
        out.append({"run": f"{label}/{key}", "item": item, "variant": record.get("variant"), "turn": int(record["turn"]), "status": record["status"], "error": record.get("error"), "sourceChunker": chunker})
    return out


def mapped(item: str, names: list[str], table: sc.Table) -> list[str]:
    """A fixed query's relevant bundles under the rescoring table: a merged member becomes the merged bundle, a bundle
    left out by --kinds is dropped."""
    out: list[str] = []
    for name in names:
        wanted = set(name.split("|"))
        bundle = next((b for b in table.of_item(item) if b.id == name), None) or next((b for b in table.of_item(item) if wanted <= set(b.group)), None)
        if bundle is not None and bundle.id not in out:
            out.append(bundle.id)
    return out


def score(table: sc.Table, options: Options, sets: list[str], chunkers: list[str]) -> tuple[dict[str, Any], dict[str, list[dict[str, Any]]]]:
    """Every value the main results report from ledgers, under one span table and one set of options."""
    table = options.table(table)
    values: dict[str, Any] = {}
    judged_all: dict[str, list[dict[str, Any]]] = {}
    present = [c for c in chunkers if (RECORDS / "replay" / "record-eval" / f"{c}-{SETTING}").exists()]
    if "record-eval" in sets:
        runs = sc.runs_of("record-eval")
        for chunker in present:
            rows, _ = sc.condition_rows("record-eval", f"{chunker}-{SETTING}")
            for view in REPLAY_VIEWS:
                j = options.judged(sc.judge_runs(runs, rows, view, table))
                judged_all[f"record-eval/{chunker}-{SETTING}.{view}"] = j
                values[f"record-eval/{chunker}/delivery[{view}]"] = tally_json(j)
    if "fixed" in sets:
        calls = [json.loads(x) for x in (sc.SETUP / "calls-fixed.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
        relevant = [{**q, "bundles": mapped(q["item"], q["bundles"], table)} for q in sc.relevance()]
        for chunker in [c for c in chunkers if (RECORDS / "replay" / "fixed" / f"{c}-{SETTING}").exists()]:
            rows, meta = sc.condition_rows("fixed", f"{chunker}-{SETTING}")
            for view in ("budget", "service"):
                f = sc.fixed_scores(rows, view, table, calls, relevant)
                values[f"fixed/{chunker}/fixed[{view}]"] = {"recall": None if f["recall"] is None else round(f["recall"], 4), "precision": None if f["precision"] is None else round(f["precision"], 4), "queries": f["queries"]}
            info = next(v for v in json.loads((sc.SETUP / "chunk-positions" / "meta.json").read_text(encoding="utf-8"))["chunkers"].values() if v["fingerprint"] == meta["index"])
            kept = sc.preserved(table, sc.read_gz(sc.SETUP / "chunk-positions" / info["file"]))
            values[f"fixed/{chunker}/preservation"] = {"preserved": kept["preserved"], "spans": kept["spans"], "rate": round(kept["rate"], 4)}
    if "new" in sets and (sc.SETUP / "calls-new.runs.jsonl").exists():
        kept, _ = kept_runs(sc.runs_of("new"))
        for chunker in [c for c in chunkers if (RECORDS / "replay" / "new" / f"{c}-{SETTING}").exists()]:
            rows, _ = sc.condition_rows("new", f"{chunker}-{SETTING}")
            for view in REPLAY_VIEWS:
                j = options.judged(sc.judge_runs(kept, rows, view, table))
                judged_all[f"new/{chunker}-{SETTING}.{view}"] = j
                values[f"new/{chunker}/delivery[{view}]"] = tally_json(j)
    if "live" in sets:
        everyone = {c: live_runs(LIVE_LABELS[c], c) for c in chunkers if (RECORDS / "runs" / LIVE_LABELS[c] / "runs.jsonl").exists()}
        incomplete = {(r["item"], r["variant"] or "", r["turn"]) for rs in everyone.values() for r in rs if sc.technical_failure(r)}
        for chunker, runs in everyone.items():
            ledger = sc.read_gz(RECORDS / "runs" / LIVE_LABELS[chunker] / "ledger.jsonl.gz")
            for set_name, chosen in (("all", runs), ("paired", [r for r in runs if (r["item"], r["variant"] or "", r["turn"]) not in incomplete])):
                names = {r["run"] for r in chosen}
                for view, parts in LIVE_VIEWS.items():
                    rows = [{**r, "view": view} for r in ledger if r["view"] in parts and r["run"] in names]
                    j = options.judged(sc.judge_runs(chosen, rows, view, table))
                    judged_all[f"live/{chunker}.{set_name}.{view}"] = j
                    values[f"live/{chunker}/{set_name}/{view}"] = tally_json(j)
    for prefix in ("record-eval", "new"):
        for view in ("budget", "service"):
            base = judged_all.get(f"{prefix}/structured-{SETTING}.{view}")
            for chunker in chunkers:
                new = judged_all.get(f"{prefix}/{chunker}-{SETTING}.{view}")
                if chunker != "structured" and base is not None and new is not None:
                    d = sc.decide(sc.tally(base), sc.tally(new))
                    values[f"{prefix}/{chunker}/vsStructured[{view}]"] = {"verdict": d["verdict"], **{k: d["newOverBase"][k] for k in ("mGainPp", "pairsRose", "pairsFell", "kindNet")}}
    return values, judged_all


def main_values(sets: list[str]) -> dict[str, Any]:
    """The same keys read from the main result files."""
    out: dict[str, Any] = {}
    skipped = []
    if MAIN["record-eval"].exists():
        data = json.loads(MAIN["record-eval"].read_text(encoding="utf-8"))
        for chunker, e in data["chunkers"].items():
            for view in REPLAY_VIEWS:
                if "record-eval" in sets:
                    d = e[f"delivery[{view}]"]
                    out[f"record-eval/{chunker}/delivery[{view}]"] = {"M": d["M"], "delivered": d["delivered"], "total": d["total"], "byKind": d["byKind"]}
            if "fixed" in sets:
                for view in ("budget", "service"):
                    f = e[f"fixed[{view}]"]
                    out[f"fixed/{chunker}/fixed[{view}]"] = {"recall": f["recall"], "precision": f["precision"], "queries": f["queries"]}
                p = e["preservation"]
                out[f"fixed/{chunker}/preservation"] = {"preserved": p["preserved"], "spans": p["spans"], "rate": p["rate"]}
            for view in ("budget", "service"):
                v = e.get(f"vsStructured[{view}]")
                if v and "record-eval" in sets:
                    out[f"record-eval/{chunker}/vsStructured[{view}]"] = {"verdict": v["verdict"], **{k: v[k] for k in ("mGainPp", "pairsRose", "pairsFell", "kindNet")}}
    else:
        skipped.append(str(MAIN["record-eval"].relative_to(RECORDS)))
    if MAIN["new"].exists() and "new" in sets:
        data = json.loads(MAIN["new"].read_text(encoding="utf-8"))
        for chunker, e in data["chunkers"].items():
            for view in REPLAY_VIEWS:
                d = e[f"delivery[{view}]"]
                out[f"new/{chunker}/delivery[{view}]"] = {"M": d["M"], "delivered": d["delivered"], "total": d["total"], "byKind": d["byKind"]}
            for view in ("budget", "service"):
                v = e.get(f"vsStructured[{view}]")
                if v:
                    out[f"new/{chunker}/vsStructured[{view}]"] = {"verdict": v["verdict"], **{k: v[k] for k in ("mGainPp", "pairsRose", "pairsFell", "kindNet")}}
    elif "new" in sets:
        skipped.append(str(MAIN["new"].relative_to(RECORDS)))
    if MAIN["live"].exists() and "live" in sets:
        data = json.loads(MAIN["live"].read_text(encoding="utf-8"))
        for set_name, entry in data["sets"].items():
            for chunker, e in entry["chunkers"].items():
                for view in LIVE_VIEWS:
                    d = e["delivery"][view]
                    out[f"live/{chunker}/{set_name}/{view}"] = {"M": d["M"], "delivered": d["delivered"], "total": d["total"], "byKind": d["byKind"]}
    elif "live" in sets:
        skipped.append(str(MAIN["live"].relative_to(RECORDS)))
    out["_skipped"] = skipped
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--spans", default=str(sc.SPANS_V1))
    parser.add_argument("--kinds")
    parser.add_argument("--merge")
    parser.add_argument("--min-ratio", type=float, default=1.0)
    parser.add_argument("--sets", default="record-eval,fixed,new,live")
    parser.add_argument("--conditions", default=",".join(CHUNKERS))
    parser.add_argument("--name")
    parser.add_argument("--reason", default="")
    parser.add_argument("--check", action="store_true", help="v1 · 기본 옵션이 본 결과와 완전히 같은지")
    parser.add_argument("--main", action="append", default=[], help="--check의 본 결과 파일을 바꾼다: <세트>=<경로> (예: record-eval=analysis/offline/x.json)")
    args = parser.parse_args()
    for item in args.main:
        key, _, value = item.partition("=")
        MAIN[key] = RECORDS / value
    sets, chunkers = args.sets.split(","), args.conditions.split(",")
    v1 = sc.load_table()
    base, _ = score(v1, Options(), sets, chunkers)
    if args.check:
        main = main_values(sets)
        skipped = main.pop("_skipped")
        compared = [k for k in main if k in base]
        differs = {k: {"main": main[k], "rescore": base[k]} for k in compared if main[k] != base[k]}
        missing = [k for k in main if k not in base]
        _, judged = score(v1, Options(), sets, chunkers)
        tables_same, tables_differ = 0, []
        for key, j in judged.items():  # §8: the verdict tables made again from the ledgers are the same files
            set_name, _, rest = key.partition("/")
            condition, _, view = rest.rpartition(".")
            path = RECORDS / "verdicts" / set_name / f"{condition}.{view}.csv"
            if set_name == "live" or not path.exists():
                continue
            if path.read_bytes() == sc.verdict_csv(set_name, condition, view, j):
                tables_same += 1
            else:
                tables_differ.append(str(path.relative_to(RECORDS)))
        print(f"비교 {len(compared)} · 다름 {len(differs)} · 재채점에 없음 {len(missing)} · 아직 없는 본 결과 {skipped} · 판정표 같음 {tables_same} · 다름 {tables_differ}")
        for k, v in list(differs.items())[:10]:
            print("  다름", k, json.dumps(v, ensure_ascii=False)[:300])
        return 1 if differs or missing or tables_differ else 0
    if not args.name:
        raise SystemExit("--name이 필요합니다 (결과 폴더 analysis/rescore-<이름>)")
    spans_path = Path(args.spans)
    table = sc.load_table(spans_path, sc.PIN_V1 if spans_path.name == sc.SPANS_V1.name else None)
    options = Options(args.kinds.split(",") if args.kinds else None, yaml.safe_load(Path(args.merge).read_text(encoding="utf-8")) if args.merge else None, args.min_ratio)
    new, judged = score(table, options, sets, chunkers)
    folder = RECORDS / "analysis" / f"rescore-{args.name}"
    if folder.exists():
        raise SystemExit(f"{folder.name}가 이미 있습니다. 결과는 덮어쓰지 않습니다(§10.1).")
    summary = {"design": "40 §10.3 사후 재채점", "label": "사후 재채점", "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "reason": args.reason,
               "spans": {"file": spans_path.name, "version": table.version, "sha256": table.sha256}, "options": options.as_json(), "sets": sets, "conditions": chunkers,
               "note": "7단계 채택 판정은 사전 등록 값으로만 한다. 사후 기준으로 채택하려면 사용자가 결정한다 (§10.4).",
               "values": {k: {"preRegistered": base.get(k), "rescored": new[k]} for k in new}}  # fmt: skip
    for key, j in judged.items():
        set_name, _, rest = key.partition("/")
        condition, _, view = rest.rpartition(".")
        sc.write_once(folder / "verdicts" / set_name / f"{condition}.{view}.csv", sc.verdict_csv(set_name, condition, view, j))
    sc.write_once(folder / "summary.json", (json.dumps(summary, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    print(f"기록: {folder.relative_to(RECORDS)}")
    for k, v in summary["values"].items():
        if k.endswith("delivery[budget]") or k.endswith("/paired/received") or "vsStructured[budget]" in k:
            pre, now = v["preRegistered"], v["rescored"]
            print(k, "|", (pre or {}).get("M", (pre or {}).get("verdict")), "→", now.get("M", now.get("verdict")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
