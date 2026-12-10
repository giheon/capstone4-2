"""Design 40 §5.6: the live-run metrics of step 5 (free; the records export_runs.py kept, the span table, no GPT).

Per run (40-records/runs/<label>/…):
- delivery (original text): the bundles whose alternative is wholly covered by the union of everything the analyst
  received (search results and get_document blocks: ledger views "search" + "read"); by kind too;
- citation (original text): the same over the evidence registered with use "supports" (ledger view "supports"), and
  the official D.cited beside it (run line gold.analysis.cited; unfair to fixed lengths, §5.6);
- outcome (score.json, rule scoring): all right (no target exposed, none overdone; base /8 · variants /16), exposure,
  overdone, out of range;
- behaviour: search calls and queries, reads, questions, finalize submissions and rejections, authorities registered;
- cost: analyst and responder dollars, tokens, seconds; failed runs and retries (lines of the label beyond the chosen);
- quote check beside the scorer's: score.json counts "인용문이 그 단락에 없음" against the structured paragraph
  (logs/smoke.md ③); here each decision quote is checked against the chunk of the run's own index as well.
Per chunker: the values over its runs (and per turn), W from the turn difference (design 38 §7.1: d_k = turn 1 − turn 2
of chunker k, s = √(mean d_k²); ratio W = max(0.10, s/√2), sum W = max(2, √2·s), mean per run W = max(0.5, s/√2)),
the difference to structured and its reading (above W better, below −W worse); a safety warning when exposure rises.
Pair exclusion (§3, §11): the values are also given without the (item, variant, turn) that failed for a technical
reason at some chunker; an output check failure is a sample (span_cover.technical_failure, logs/failures.md).
Writes 40-records/analysis/live/<name>.json and run-metrics.<name>.jsonl. Nothing is overwritten.
Usage (repository root): uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/live.py --name step5
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import span_cover as sc  # noqa: E402

RECORDS = sc.RECORDS
RUNS = RECORDS / "runs"
LABELS = {"structured": "m40b-structured", "article-prefix": "m40b-unit", "fixed-600": "m40b-fixed-600", "fixed-1200": "m40b-fixed-1200"}
CONTROL = "structured"
RESCUED = "인용문이 그 단락에 없음"


def jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] if path.exists() else []


def text_of(content: Any) -> str:
    return content if isinstance(content, str) else "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content or [])


def finalize_status(content: str) -> str:
    first = content.strip().splitlines()[0] if content.strip() else ""
    return "accepted" if first.startswith("제출이 접수됨") else "rejected" if "접수되지 않음" in first else "other"


def run_key(record: dict[str, Any]) -> str:
    item = record["item"].partition("/")[2]
    return f"{item}{'@' + record['variant'] if record.get('variant') else ''}-t{record['turn']}"


class QuoteCheck:
    """A decision quote checked against the chunk its evidence id names in the run's own index."""

    def __init__(self) -> None:
        from privframe.core.infra.settings import CoreSettings
        from privframe.core.rag.corpus import CorpusStore

        self.store = CorpusStore(CoreSettings().data_dir / "corpus")
        self.cache: dict[tuple[str, str], list[Any]] = {}

    def text(self, chunker: str, evidence_id: str) -> tuple[str | None, str | None]:
        from privframe.core.rag.chunking import CHUNKERS, parse_evidence_id

        doc, unit, at = parse_evidence_id(evidence_id)
        if (chunker, doc) not in self.cache:
            document = self.store.load_document(doc)
            self.cache[(chunker, doc)] = list(CHUNKERS[chunker](document)) if document is not None else []
        chunks = [c for c in self.cache[(chunker, doc)] if c.unit_id == unit]
        kind = None
        document = self.store.find(doc)
        if document is not None:
            kind = document.kind
        if at is None:
            found = chunks[0] if len(chunks) == 1 else None
            if found is None:
                loaded = self.store.load_document(doc)
                part = loaded.unit(unit) if loaded is not None and unit else None
                return (part.text if part is not None else None), kind
        else:
            found = next((c for c in chunks if c.start == at), None) or next((c for c in chunks if c.start <= at < max(c.end, c.start + 1)), None)
        return (f"{found.lead}{found.text}" if found is not None else None), kind


def behaviour(messages: list[dict[str, Any]]) -> dict[str, int]:
    calls: dict[str, int] = {}
    statuses = {"accepted": 0, "rejected": 0, "other": 0}
    for m in messages:
        if m["type"] == "ai":
            for c in m.get("toolCalls") or []:
                calls[c["name"]] = calls.get(c["name"], 0) + 1
        elif m["type"] == "tool" and m.get("name") == "finalize":
            statuses[finalize_status(text_of(m["content"]))] += 1
    return {"searchCalls": calls.get("search_law", 0), "reads": calls.get("get_document", 0), "asks": calls.get("ask_user", 0), "finalizes": calls.get("finalize", 0),
            "rejected": statuses["rejected"], "modelCalls": sum(1 for m in messages if m["type"] == "ai")}  # fmt: skip


def tokens(events: list[dict[str, Any]]) -> dict[str, int]:
    llm = [e for e in events if e.get("kind") == "llm" and str(e.get("node") or "").startswith("legal_analyst")]
    return {"tokensIn": sum(int(e.get("tokensIn") or 0) for e in llm), "cachedIn": sum(int(e.get("cachedIn") or 0) for e in llm), "tokensOut": sum(int(e.get("tokensOut") or 0) for e in llm)}


def run_row(label: str, chunker: str, record: dict[str, Any], quotes: QuoteCheck, runs_dir: Path = RUNS) -> dict[str, Any]:
    folder = runs_dir / label / run_key(record)
    score = json.loads((folder / "score.json").read_text(encoding="utf-8")) if (folder / "score.json").exists() else {}
    messages = [json.loads(x) for x in gzip.decompress((folder / "messages.jsonl.gz").read_bytes()).decode("utf-8").splitlines() if x]
    trace = jsonl(folder / "retrieval-trace.jsonl")
    events = jsonl(folder / "events.jsonl")
    submissions = json.loads((folder / "m1-submissions.json").read_text(encoding="utf-8")) if (folder / "m1-submissions.json").exists() else []
    final = submissions[-1] if submissions else {}
    authorities = [a for analysis in final.get("analyses") or [] for a in analysis.get("authorities") or []]
    summary = (score.get("targets") or {}).get("summary") or {}
    lines = record.get("lines") or {}
    scorer_quote = sum(1 for r in (score.get("authorityUse") or {}).get("rows") or [] if RESCUED in (r.get("problems") or []))
    own_checked = own_bad = 0
    from privframe.core.analyst.agents.casework import quoted
    from privframe.service.scoring import DECISION_KINDS

    for a in authorities:
        quote = (a.get("comparison") or {}).get("quote")
        text, kind = quotes.text(chunker, a["evidence_id"])
        if kind not in DECISION_KINDS or text is None:
            continue
        own_checked += 1
        own_bad += 0 if (quote and quoted(text, quote)) else 1
    return {
        "run": f"{label}/{run_key(record)}", "label": label, "chunker": chunker, "item": record["item"].partition("/")[2], "variant": record.get("variant"),
        "turn": int(record["turn"]), "case": record["case"], "status": record["status"], "error": record.get("error"), "sourceChunker": chunker,
        "allRight": int((summary.get("exposed") or 0) == 0 and (summary.get("overdone") or 0) == 0) if summary else None,
        "exposedTargets": summary.get("exposed"), "overTargets": summary.get("overdone"), "exposure": lines.get("gold.result.exposure"), "over": lines.get("gold.result.over"),
        "overRange": lines.get("gold.result.overrange"), "officialCited": lines.get("gold.analysis.cited"), "misusedLine": lines.get("gold.analysis.misused"),
        "queries": sum(len(c.get("queries") or []) for c in trace), "traceCalls": len(trace), "questions": (score.get("facts") or {}).get("questions"),
        "authorities": len(authorities), "supports": sum(a.get("use") == "supports" for a in authorities), "citedEvidence": len({a["evidence_id"] for a in authorities}),
        "quoteScorer": scorer_quote, "quoteOwnChecked": own_checked, "quoteOwnBad": own_bad,
        "costUsd": float(record.get("costUsd") or 0), "responderUsd": float(record.get("responderUsd") or 0), "seconds": record.get("seconds"),
        **behaviour(messages), **tokens(events),
    }  # fmt: skip


# metric id → (field or function, kind, base/variants/all, good direction)
METRICS: dict[str, tuple[Any, str, str, str]] = {
    "allRight.base": ("allRight", "ratio", "base", "up"),
    "allRight.variants": ("allRight", "ratio", "variants", "up"),
    "exposedRuns": (lambda r: int(bool(r["exposedTargets"])), "ratio", "all", "down"),
    "exposedTargets": ("exposedTargets", "sum", "all", "down"),
    "overRuns": (lambda r: int(bool(r["overTargets"])), "ratio", "all", "down"),
    "overTargets": ("overTargets", "sum", "all", "down"),
    "officialCited": ("officialCited", "mean", "all", "up"),
    "searchCalls": ("searchCalls", "mean", "all", "none"),
    "queries": ("queries", "mean", "all", "none"),
    "reads": ("reads", "mean", "all", "none"),
    "asks": ("asks", "mean", "all", "none"),
    "rejected": ("rejected", "mean", "all", "down"),
    "authorities": ("authorities", "mean", "all", "none"),
    "costUsd": (lambda r: r["costUsd"] + r["responderUsd"], "mean", "all", "down"),
    "seconds": ("seconds", "mean", "all", "down"),
    "tokensIn": (lambda r: r["tokensIn"] + r["cachedIn"], "mean", "all", "down"),
}


def values(metric: str, rows: list[dict[str, Any]]) -> list[float]:
    getter, _, scope, _ = METRICS[metric]
    rows = [r for r in rows if scope == "all" or (scope == "base") == (r["variant"] is None)]
    get = getter if callable(getter) else (lambda r, g=getter: r.get(g))
    return [float(v) for v in (get(r) for r in rows) if v is not None]


def value(metric: str, rows: list[dict[str, Any]]) -> float | None:
    found = values(metric, rows)
    if not found:
        return None
    return sum(found) if METRICS[metric][1] == "sum" else sum(found) / len(found)


def width(metric: str, by_chunker: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    diffs = {}
    for chunker, rows in by_chunker.items():
        halves = [value(metric, [r for r in rows if r["turn"] == t]) for t in (1, 2)]
        if all(h is not None for h in halves):
            diffs[chunker] = halves[0] - halves[1]
    if not diffs:
        return {"W": None, "s": None, "d": {}}
    s = math.sqrt(sum(x * x for x in diffs.values()) / len(diffs))
    kind = METRICS[metric][1]
    if kind == "sum":
        floor = 2.0
        w = max(floor, math.sqrt(2) * s)
    else:
        floor = 0.10 if kind == "ratio" else 0.5
        w = max(floor, s / math.sqrt(2))
    return {"W": round(w, 4), "s": round(s, 4), "by": "하한" if w == floor else "회차 차이", "d": {k: round(v, 4) for k, v in diffs.items()}}


def reading(metric: str, control: float | None, new: float | None, w: float | None) -> dict[str, Any]:
    direction = METRICS[metric][3]
    if control is None or new is None or w is None or direction == "none":
        return {"diff": None if control is None or new is None else round(new - control, 4), "reading": None}
    good = (new - control) * (1 if direction == "up" else -1)
    return {"diff": round(new - control, 4), "reading": "나음" if good > w else "나빠짐" if good < -w else "판단하기 어려움"}


def delivery(rows_by_label: dict[str, list[dict[str, Any]]], runs: list[dict[str, Any]], table: sc.Table) -> dict[str, Any]:
    out = {}
    for view, parts in (("received", ("search", "read")), ("search", ("search",)), ("supports", ("supports",))):
        rows = [{**r, "view": view} for label_rows in rows_by_label.values() for r in label_rows if r["view"] in parts]
        judged = sc.judge_runs(runs, rows, view, table)
        t = sc.tally(judged)
        out[view] = {"M": round(t.m, 4), "delivered": t.delivered, "total": t.total, "byKind": t.as_json()["byKind"]}
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True)
    parser.add_argument("--runs", help="40-records/runs 대신 (시험용)")
    parser.add_argument("--out", help="analysis/live 대신 (시험용)")
    args = parser.parse_args()
    runs_dir = Path(args.runs) if args.runs else RUNS
    table = sc.load_table()
    quotes = QuoteCheck()
    rows: list[dict[str, Any]] = []
    ledgers: dict[str, list[dict[str, Any]]] = {}
    lines_seen: dict[str, int] = {}
    for chunker, label in LABELS.items():
        records = jsonl(runs_dir / label / "runs.jsonl")
        rows += [run_row(label, chunker, r, quotes, runs_dir) for r in records]
        ledgers[label] = sc.read_gz(runs_dir / label / "ledger.jsonl.gz")
        from privframe.core.infra.settings import CoreSettings

        lines_seen[label] = len(jsonl(CoreSettings().data_dir / "evalruns" / "privframe-rag-v1" / "runs" / f"{label}.jsonl"))
    incomplete = {(r["item"], r["variant"] or "", r["turn"]) for r in rows if sc.technical_failure(r)}
    paired = [r for r in rows if (r["item"], r["variant"] or "", r["turn"]) not in incomplete]
    out: dict[str, Any] = {"design": "40 §5.6 실제 실행", "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "spans": {"file": sc.SPANS_V1.name, "sha256": table.sha256},
                           "runs": len(rows), "pairedRuns": len(paired), "excludedPairs": sorted(f"{i}{'@' + v if v else ''}-t{t}" for i, v, t in incomplete), "sets": {}}  # fmt: skip
    for set_name, chosen in (("all", rows), ("paired", paired)):
        by_chunker = {c: [r for r in chosen if r["chunker"] == c] for c in LABELS}
        entry: dict[str, Any] = {"chunkers": {}}
        for chunker, mine in by_chunker.items():
            label = LABELS[chunker]
            ledger_rows = [r for r in ledgers[label] if r["run"] in {x["run"] for x in mine}]
            e: dict[str, Any] = {"label": label, "runs": len(mine), "completed": sum(r["status"] == "COMPLETED" for r in mine), "failed": sum(r["status"] != "COMPLETED" for r in mine), "outputCheckFailed": sum(r["status"] != "COMPLETED" and not sc.technical_failure(r) for r in mine),
                                 "linesInLabel": lines_seen[label], "delivery": delivery({label: ledger_rows}, mine, table),
                                 "quote": {"scorer": sum(r["quoteScorer"] for r in mine), "ownChecked": sum(r["quoteOwnChecked"] for r in mine), "ownBad": sum(r["quoteOwnBad"] for r in mine)},
                                 "costTotalUsd": round(sum(r["costUsd"] + r["responderUsd"] for r in mine), 4), "metrics": {}}  # fmt: skip
            for metric in METRICS:
                v = value(metric, mine)
                e["metrics"][metric] = {"value": None if v is None else round(v, 4), "n": len(values(metric, mine)),
                                        "turns": {t: (None if (x := value(metric, [r for r in mine if r["turn"] == t])) is None else round(x, 4)) for t in (1, 2)}}  # fmt: skip
            entry["chunkers"][chunker] = e
        entry["widths"] = {metric: width(metric, by_chunker) for metric in METRICS}
        for chunker in [c for c in LABELS if c != CONTROL]:
            e = entry["chunkers"][chunker]
            e["vsStructured"] = {m: reading(m, entry["chunkers"][CONTROL]["metrics"][m]["value"], e["metrics"][m]["value"], entry["widths"][m]["W"]) for m in METRICS}
            exposed = (e["metrics"]["exposedTargets"]["value"] or 0) > (entry["chunkers"][CONTROL]["metrics"]["exposedTargets"]["value"] or 0)
            e["safetyWarning"] = bool(exposed)
        out["sets"][set_name] = entry
    target = Path(args.out) if args.out else RECORDS / "analysis" / "live"
    path = target / f"{args.name}.json"
    if path.exists():
        path = path.with_name(f"{path.stem}-{time.strftime('%Y%m%d-%H%M%S')}.json")
    sc.write_once(path, (json.dumps(out, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    sc.write_once(target / f"run-metrics.{path.stem}.jsonl", "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode("utf-8"))
    print(f"기록: {path} · 실행 {len(rows)} (짝 맞춘 {len(paired)})")
    for chunker, e in out["sets"]["paired"]["chunkers"].items():
        m = e["metrics"]
        print(chunker, "| 전달", e["delivery"]["received"]["M"], "인용", e["delivery"]["supports"]["M"], "| 전부 맞음", m["allRight.base"]["value"], m["allRight.variants"]["value"],
              "| 노출 대상", m["exposedTargets"]["value"], "| 비용", m["costUsd"]["value"], "| 인용문(채점기·자기 색인)", e["quote"]["scorer"], e["quote"]["ownBad"])  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
