"""Design 27 §27.8, free: where each required authority stopped, read straight from the records (approved
2026-11-27). Diagnostic only: the formal measures of scoring 2.2 stay as they are.

Per required authority (table B row) of every base run:
  searched   the issue judge's `searched` for the issues the authority belongs to, read from issue-judge.json (not
             "30 − ①": ① and ② use it only for authorities that were not delivered)
  delivered  among the evidence the analyst was given (scoring 2.2), split by how: a search result, or only by
             opening a document
  opened     a get_document call that reached it (doc level for a case, a guide or a decision; article level for a
             provision), before the first submission or after a validator return
  cited      cited in the final result (scoring 2.2)
Per run, from the event log: search calls (accepted, refused by the schema, blocked by a budget), queries per
accepted call, queries run, and whether the run sent `queries` or `kinds` as one string (what the tool defects
fixed in 57782fb and §27.8 acted on: before them such a run did not run under the fixed tools).

Usage (from repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/scripts/funnel.py <label> ...
→ analysis/funnel.<labels>.json"""
from __future__ import annotations

import json
import re
import statistics
import sys
from collections import Counter
from pathlib import Path

from privframe.core.infra.settings import CoreSettings
from privframe.harness.evalset import _corpus_of, _set_dir
from privframe.service import goldset, scoring
from privframe.service.runner import RunManager

from paths import EVAL, OUT, RUNS

ANALYST = ("legal_analyst", "legal_analyst/tools")
ID_LINE = re.compile(r"^\[([^\]\s]+)\]", re.M)
# the search tool as each label ran: T0 every defect (a string `queries` refused; the budget counts a string per
# character), T1 queries fixed (6b06033) but a string `kinds` refused and the budget still per character, T2 all fixed
TOOLS = {"single-intake": "T0", "single-r3": "T0", "single-r4": "T0", "single-r3-fix": "T1", "single-r4-fix": "T1", "single-r5": "T1", "single-r6": "T1"}


def args_of(event: dict) -> dict:
    a = event.get("args")
    try:
        return json.loads(a) if isinstance(a, str) else (a or {})
    except ValueError:
        return {}


def doc_level(group: list[str], rules: dict) -> bool:
    """A case, a guide or a decision cited by its number is reached by opening the document; a provision (of a
    statute or of a guideline) by its article."""
    sources = rules.get("sources") or {}
    for gid in group:
        kind = gid.partition("-")[0]
        if kind in scoring.STATUTE_NAME or (kind != "GUIDE" and kind != "PREC" and (sources.get(kind) or {}).get("article")):
            return False
    return True


def run_rows(manager: RunManager, settings: CoreSettings, set_dir: Path, record: dict) -> dict:
    case = manager.get(record["case"])
    directory = case.dir
    state = manager.state(case)
    item = record["item"].partition("/")[2]
    gold = goldset.load(set_dir / item, goldset.load_rules(set_dir), None)
    rules = gold.rules
    corpus = scoring.Corpus.from_store(settings.data_dir / "corpus", _corpus_of(settings, record.get("profile"), record.get("overrides") or {}))
    score = json.loads((directory / "score.json").read_text(encoding="utf-8"))
    judge_path = directory / "issue-judge.json"
    judged = (json.loads(judge_path.read_text(encoding="utf-8")).get("issues") or {}) if judge_path.exists() else {}
    evidence = state.get("evidence") or {}
    events = [json.loads(line) for line in (directory / "events.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    calls = {e["call"]: e for e in events if e.get("kind") == "tool.call" and e.get("agent") in ANALYST}
    results = {e["call"]: e for e in events if e.get("kind") == "tool.result" and e.get("agent") in ANALYST}
    first_submit = min((int(e["seq"]) for e in calls.values() if e.get("tool") == "finalize"), default=10**9)

    searches, readings, found = [], [], set()
    for call_id, call in calls.items():
        result = results.get(call_id) or {}
        ok = str(result.get("ok")) != "False"
        text = str(result.get("text") or "")
        a = args_of(call)
        if call.get("tool") == "search_law":
            raw = a.get("queries")
            queries = [raw] if isinstance(raw, str) else list(raw or [])
            why = None if ok else "budget" if "예산" in text else "schema"
            returned = {i for i in ID_LINE.findall(text) if i in evidence} if ok else set()
            found |= returned
            searches.append({"seq": int(call["seq"]), "ok": ok, "why": why, "queries": len(queries), "issue": a.get("issue"),
                             "stringQueries": isinstance(raw, str), "stringKinds": isinstance(a.get("kinds"), str), "returned": len(returned)})  # fmt: skip
        elif call.get("tool") == "get_document":
            returned = {i for i in ID_LINE.findall(text) if i in evidence} if ok else set()
            readings.append({"seq": int(call["seq"]), "ok": ok, "doc": str(a.get("ref") or "").partition("#")[0], "returned": returned})
    by_search = [evidence[i] for i in found]

    rows = []
    for row in (score.get("sources") or {}).get("rows") or []:
        group, belongs = row["needed"], row.get("issues") or []
        verdicts = [judged[i] for i in belongs if i in judged]
        matching = [e for e in evidence.values() if any(scoring.delivered(g, [e], rules) for g in group)]
        docs = {e.get("doc_id") for e in matching} | {d for d in (scoring._corpus_doc(g, corpus, rules) for g in group) if d}
        whole = doc_level(group, rules)
        reached = [r for r in readings if r["ok"] and ((whole and r["doc"] in docs) or any(evidence[i] in matching for i in r["returned"]))]
        hit = any(scoring.delivered(g, by_search, rules) for g in group)
        rows.append({
            "needed": group, "kind": row.get("kind"), "issues": belongs,
            "searched": any(v.get("searched") for v in verdicts) if verdicts else None,
            "raised": any(v.get("raised") for v in verdicts) if verdicts else None,
            "delivered": bool(row.get("delivered")), "bySearchResult": hit, "onlyByOpening": bool(row.get("delivered")) and not hit,
            "opened": bool(reached), "openedBeforeSubmit": any(r["seq"] < first_submit for r in reached), "openedAfterReturn": any(r["seq"] > first_submit for r in reached),
            "cited": bool(row.get("cited")), "cause": row.get("cause"),
        })  # fmt: skip
    issues = [{"id": i, "raised": v.get("raised"), "searched": v.get("searched")} for i, v in judged.items()]
    accepted = [s for s in searches if s["ok"]]
    return {
        "item": item, "case": record["case"], "rows": rows, "issues": issues,
        "searches": {"calls": len(searches), "accepted": len(accepted), "schemaRefused": sum(s["why"] == "schema" for s in searches),
                     "budgetBlocked": sum(s["why"] == "budget" for s in searches), "queriesPerAccepted": [s["queries"] for s in accepted],
                     "queriesRun": sum(s["queries"] for s in accepted), "stringSent": any(s["stringQueries"] or s["stringKinds"] for s in searches)},
        "unplaced": len(set(evidence) - found - {i for r in readings for i in r["returned"]}),  # evidence the log does not place (check: 0)
    }  # fmt: skip


def ratio(part: int, whole: int) -> str:
    return f"{part}/{whole}" + (f" ({round(100 * part / whole)}%)" if whole else "")


def summary(runs: list[dict], tools: str) -> dict:
    rows = [r for run in runs for r in run["rows"]]
    known = [r for r in rows if r["searched"] is not None]
    s, d = [r for r in known if r["searched"]], [r for r in rows if r["delivered"]]
    per_call = [q for run in runs for q in run["searches"]["queriesPerAccepted"]]
    by_kind = {}
    for kind, name in (("statute", "조문"), ("other", "해석 · 판결 · 안내")):
        mine = [r for r in d if r["kind"] == kind]
        by_kind[name] = {"delivered": len(mine), "opened": sum(r["opened"] for r in mine), "openedBeforeSubmit": sum(r["openedBeforeSubmit"] for r in mine),
                         "openedAfterReturn": sum(r["openedAfterReturn"] for r in mine), "cited": sum(r["cited"] for r in mine)}  # fmt: skip
    issues = [i for run in runs for i in run["issues"]]
    return {
        "tools": tools, "runs": len(runs), "runsSendingAString": sum(run["searches"]["stringSent"] for run in runs),
        "outcome": {"delivered": ratio(len(d), len(rows)), "cited": ratio(sum(r["cited"] for r in rows), len(rows))},
        "issues": {"raised": ratio(sum(bool(i["raised"]) for i in issues), len(issues)), "searched": ratio(sum(bool(i["searched"]) for i in issues), len(issues))},
        "authorityBySearchedVerdict": {
            "judged": f"{len(known)}/{len(rows)}",
            "searched": len(s),
            "searched·delivered": sum(r["delivered"] for r in s),
            "searched·notDelivered (②)": sum(not r["delivered"] for r in s),
            "notSearched·delivered": sum(r["delivered"] for r in known if not r["searched"]),
            "notSearched·notDelivered (①)": sum(not r["delivered"] for r in known if not r["searched"]),
        },
        "rates": {
            "deliveredWhenSearched": ratio(sum(r["delivered"] for r in s), len(s)),
            "deliveredWhenNotSearched": ratio(sum(r["delivered"] for r in known if not r["searched"]), len(known) - len(s)),
            "deliveredBy": {"searchResult": sum(r["bySearchResult"] for r in d), "onlyOpening": sum(r["onlyByOpening"] for r in d)},
            "openedWhenDelivered": ratio(sum(r["opened"] for r in d), len(d)),
            "citedWhenDelivered": ratio(sum(r["cited"] for r in d), len(d)),
            "citedWhenOpened": ratio(sum(r["cited"] for r in d if r["opened"]), sum(r["opened"] for r in d)),
            "citedWhenNotOpened": ratio(sum(r["cited"] for r in d if not r["opened"]), sum(not r["opened"] for r in d)),
            "byKind": by_kind,
        },
        "search": {"callsPerRun": round(statistics.mean(run["searches"]["calls"] for run in runs), 2),
                   "acceptedPerRun": round(statistics.mean(run["searches"]["accepted"] for run in runs), 2),
                   "schemaRefused": sum(run["searches"]["schemaRefused"] for run in runs), "budgetBlocked": sum(run["searches"]["budgetBlocked"] for run in runs),
                   "queriesPerAcceptedCall": round(statistics.mean(per_call), 2) if per_call else None, "queriesPerCallCount": dict(sorted(Counter(per_call).items())),
                   "queriesRunPerRun": round(statistics.mean(run["searches"]["queriesRun"] for run in runs), 2)},  # fmt: skip
        "unplacedEvidence": sum(run["unplaced"] for run in runs),
    }


def main() -> None:
    labels = sys.argv[1:]
    settings = CoreSettings()
    set_dir = _set_dir(EVAL.name)
    manager = RunManager(settings, recover=False)  # reads only
    out: dict = {}
    try:
        for label in labels:
            records = [json.loads(line) for line in (RUNS / f"{label}.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
            runs = [run_rows(manager, settings, set_dir, r) for r in records if not r.get("variant")]
            out[label] = {"summary": summary(runs, TOOLS.get(label, "T2")), "runs": runs}
    finally:
        manager.close()
    target = OUT / f"funnel.{'+'.join(labels)}.json"
    target.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=sorted), encoding="utf-8")
    for label, v in out.items():
        print(label, json.dumps(v["summary"], ensure_ascii=False))
    print("→", target)


if __name__ == "__main__":
    main()
