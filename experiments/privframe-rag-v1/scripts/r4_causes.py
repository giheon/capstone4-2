"""Stage 4 of design 26, free: why r4 did not move the measures once the search defect was fixed. Reads the recorded
base runs (state, events, score, issue judge) of the given conditions and writes, per condition and per run:
how the analyst searched (calls, queries per call, the issue line), the order of its tools (did a reading lead to a
new search?), the shape of its analyses (target IDs in the question), where each required authority stopped, and
which keep targets were masked and why. Usage (from repository root):
  uv run --no-sync --group models python experiments/privframe-rag-v1/scripts/r4_causes.py <label> ...
→ analysis/r4-causes.<labels>.json"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter

from privframe.core.infra.settings import CoreSettings
from privframe.service.runner import RunManager

from paths import EVAL, OUT, RUNS

SET = EVAL.name
ANALYST = ("legal_analyst", "legal_analyst/tools")
TOOLS = ("search_law", "get_document", "ask_user", "finalize")


def args_of(event: dict) -> dict:
    a = event.get("args")
    try:
        return json.loads(a) if isinstance(a, str) else (a or {})
    except ValueError:
        return {}


def run_view(manager: RunManager, record: dict, ids: set[str]) -> dict:
    case = manager.get(record["case"])
    state = manager.state(case)
    events = list(case.events)
    score = json.loads((manager.settings.data_dir / "cases" / record["case"] / "score.json").read_text(encoding="utf-8"))
    judge_path = manager.settings.data_dir / "cases" / record["case"] / "issue-judge.json"
    judge = json.loads(judge_path.read_text(encoding="utf-8")) if judge_path.exists() else {}
    calls = [e for e in events if e.get("kind") == "tool.call" and e.get("agent") in ANALYST and e.get("tool") in TOOLS]
    refused = {e.get("call") for e in events if e.get("kind") == "tool.result" and str(e.get("ok")) == "False"}
    order, searches = [], []
    for e in calls:
        a = args_of(e)
        ok = e.get("call") not in refused
        order.append(e["tool"] + ("" if ok else "✗"))
        if e["tool"] == "search_law":
            q = a.get("queries")
            q = [q] if isinstance(q, str) else (q or [])
            searches.append({"ok": ok, "issue": a.get("issue"), "queries": q, "kinds": a.get("kinds")})
    after_reading = any(t == "search_law" for i, t in enumerate(order) if "get_document" in order[:i])
    first_submit = next((i for i, t in enumerate(order) if t.startswith("finalize")), len(order))
    read_first = "get_document" in order[:first_submit]
    pattern = TARGET_ID
    analyses = [
        {"id": a.get("id"), "applicability": a.get("applicability"), "targets": a.get("targets") or [], "question": a.get("question") or "",
         "idInQuestion": bool(pattern and pattern.search(a.get("question") or ""))}
        for a in state.get("analyses") or []
    ]
    summary = (score.get("targets") or {}).get("summary") or {}
    overdone = [row for row in (score.get("targets") or {}).get("rows") or [] if row.get("overdone") or row.get("verdict") == "overdone"]
    rows = (score.get("sources") or {}).get("rows") or []
    return {
        "item": record["item"].partition("/")[2], "case": record["case"],
        "right": (summary.get("exposed") or 0) == 0 and (summary.get("overdone") or 0) == 0,
        "exposed": summary.get("exposed"), "overdone": summary.get("overdone"), "keepCauses": summary.get("keepCauses"), "causes": summary.get("causes"),
        "overdoneRows": overdone,
        "order": order, "searchAfterReading": after_reading, "readBeforeFirstSubmit": read_first, "searches": searches,
        "analyses": analyses, "requirements": [{"target": r.get("target"), "scope": r.get("scope"), "analyses": r.get("analyses") or r.get("analysis_ids")} for r in state.get("requirements") or []],
        "keeps": [{"target": k.get("target"), "analyses": k.get("analyses")} for k in state.get("keeps") or []],
        "authorities": [{"id": r.get("id"), "issues": r.get("issues"), "cited": r.get("cited"), "cause": r.get("cause")} for r in rows],
        "issues": {row["id"]: row.get("raised") for row in ((score.get("sources") or {}).get("issues") or {}).get("rows") or []},
        "unmatched": judge.get("unmatched") or [],
    }


TARGET_ID = re.compile(r"\b(?:person|plate|text|region)-\d+")  # the target ids the analyst is given (person-1, plate-1, text-1)


def ids_of(manager: RunManager, case_id: str) -> set[str]:  # kept for the call below; the ids follow one pattern
    return set()


def main() -> None:
    labels = sys.argv[1:]
    settings = CoreSettings()
    manager = RunManager(settings, recover=False)
    out: dict = {}
    try:
        for label in labels:
            records = [json.loads(line) for line in (RUNS / f"{label}.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
            runs = [run_view(manager, r, ids_of(manager, r["case"])) for r in records if not r.get("variant")]
            per_call = Counter(len(s["queries"]) for r in runs for s in r["searches"] if s["ok"])
            shapes = [a["idInQuestion"] for r in runs for a in r["analyses"]]
            stopped = Counter(f"{r['item']} {a['id']}: {str(a['cause'] or ('인용됨' if a['cited'] else '?')).split(' (')[0][:1]}" for r in runs for a in r["authorities"])
            out[label] = {
                "queriesPerCall": dict(sorted(per_call.items())),
                "queriesTotal": sum(len(s["queries"]) for r in runs for s in r["searches"] if s["ok"]),
                "runsSearchingAfterReading": f"{sum(r['searchAfterReading'] for r in runs)}/{len(runs)}",
                "runsReadingBeforeFirstSubmit": f"{sum(r['readBeforeFirstSubmit'] for r in runs)}/{len(runs)}",
                "submitsPerRun": round(sum(sum(t.startswith("finalize") for t in r["order"]) for r in runs) / len(runs), 2),
                "analysesPerRun": round(len(shapes) / len(runs), 2),
                "idInQuestion": f"{sum(shapes)}/{len(shapes)}",
                "notOneTarget": f"{sum(len(a['targets']) != 1 for r in runs for a in r['analyses'])}/{len(shapes)}",
                "authorityStops": dict(sorted(stopped.items())),
                "runs": runs,
            }
    finally:
        manager.close()
    target = OUT / f"r4-causes.{'+'.join(labels)}.json"
    target.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for label, v in out.items():
        print(label, {k: v[k] for k in ("queriesPerCall", "queriesTotal", "runsSearchingAfterReading", "runsReadingBeforeFirstSubmit", "submitsPerRun", "analysesPerRun", "idInQuestion", "notOneTarget")})
    print("→", target)


if __name__ == "__main__":
    main()
