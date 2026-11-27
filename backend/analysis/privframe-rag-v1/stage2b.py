"""Stage 2 follow-up read-out: single (before) vs single-r2 (validator fix + rules r2 + candidate check) and, given as
arguments, other conditions (single-intake: the people check). Same definitions as stage2.py, plus what the follow-up
was about: searching after answers, context questions, plate/text targets; the facts by kind (scoring rules 2.1)."""
from __future__ import annotations

import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from stage2 import CASES, ROOT, RUNS, events, one, right  # noqa: E402

LABELS = sys.argv[1:] or ["single", "single-r2"]


def extra(r: dict) -> dict:
    ev = events(r["case"])
    calls = [e for e in ev if e["kind"] == "tool.call" and e.get("agent") == "legal_analyst"]
    names = ["search_law" if c["tool"] == "research" else c["tool"] for c in calls]  # handing research over counts as searching
    asks = [i for i, n in enumerate(names) if n == "ask_user"]
    after_first = bool(asks) and "search_law" in names[asks[0] + 1 :]
    after_last = bool(asks) and "search_law" in names[asks[-1] + 1 :]
    read_after = bool(asks) and "get_document" in names[asks[0] + 1 :]
    detail = json.loads((CASES / r["case"] / "case.json").read_text(encoding="utf-8")) if (CASES / r["case"] / "case.json").exists() else {}
    questions = detail.get("questions") or detail.get("detail", {}).get("questions") or []
    targets = detail.get("targets") or detail.get("detail", {}).get("targets") or []
    asked_rounds = sorted({q.get("round") for q in questions if q.get("status") != "removed" and not q.get("group")})  # the analyst's own batches
    return {
        "afterFirst": after_first, "afterLast": after_last, "readAfter": read_after, "answered": bool(asks),
        "contextAsked": sum(1 for q in questions if q.get("contextOnly") and q.get("status") != "removed"),
        "contextRemoved": sum(1 for q in questions if q.get("status") == "removed" and "맥락 질문" in str(q.get("removedReason") or "")),
        "rounds": len(asked_rounds), "plates": sum(t.get("kind") == "plate" for t in targets), "texts": sum(t.get("kind") == "text" for t in targets),
        "uncertainTargets": sum(t.get("verification") == "uncertain" for t in targets),
        "unreadNotice": sum(1 for x in r["noticed"] if "다시 찾거나 열어 본 근거가 없습니다" in str(x)),
        "gateRemoved": sum(1 for q in questions if q.get("status") == "removed"),
        "outputStopped": r["status"] != "COMPLETED",
    }


def reflected(refl: list[dict], kind: str) -> dict | None:
    """The variant runs whose changed fact is of one kind: targets judged right on each side."""
    mine = [m for m in refl if m.get("factKind", "other") == kind]
    if not mine:
        return None
    return {"runs": len(mine), "changed": f"{sum(m['changed']['right'] for m in mine):g}/{sum(m['changed']['targets'] for m in mine)}",
            "unchanged": f"{sum(m['unchanged']['right'] for m in mine):g}/{sum(m['unchanged']['targets'] for m in mine)}"}


def table(label: str, runs: list[dict]) -> dict:
    base = [r for r in runs if not r["variant"]]
    var = [r for r in runs if r["variant"]]
    refl = [r["reflection"] for r in runs if r["reflection"]]
    cons = [r["consistency"] for r in runs if r["consistency"]]
    use = [r["use"] for r in runs if r["use"]]
    by_item = defaultdict(list)
    for r in base:
        by_item[r["item"]].append(right(r))
    s = lambda key, rows: sum((x[key] or 0) for x in rows)  # noqa: E731
    return {
        "label": label, "runs": len(runs), "cost": round(sum(r["cost"] for r in runs), 2), "costPerRun": round(statistics.mean(r["cost"] for r in runs), 3),
        "baseRight": f"{sum(1 for r in base if right(r))}/{len(base)}", "perItem": {k: f"{sum(1 for v in vs if v)}/{len(vs)}" for k, vs in sorted(by_item.items())},
        "variantRight": f"{sum(1 for r in var if right(r))}/{len(var)}",
        "baseExposed": f"{s('exposed', base)}/{s('maskTargets', base)}", "baseOverdone": f"{s('overdone', base)}/{s('keepTargets', base)}",
        "evidence": f"{s('delivered', base)} · {s('citedNeeded', base)} / {s('needed', base)}",
        # rules 2.1 (design 21 §12.7): the facts by kind, the same definitions with and without the people check
        "otherFactsAsked": f"{sum(len((r['otherFacts'] or {}).get('asked') or []) for r in base)}/{sum(len((r['otherFacts'] or {}).get('needed') or []) for r in base)}",
        "personSecured": f"{sum(len((r['personFacts'] or {}).get('secured') or []) for r in base)}/{sum(len((r['personFacts'] or {}).get('needed') or []) for r in base)}",
        "personSecuredByCheck": sum(len((r["personFacts"] or {}).get("byCheck") or []) for r in base),
        "personSecuredByAnalystOnly": sum(len((r["personFacts"] or {}).get("byAnalystOnly") or []) for r in base),
        "checkOnCards": (f"{sum(len(((r['personFacts'] or {}).get('check') or {}).get('onCards') or []) for r in base)}/{sum(len(((r['personFacts'] or {}).get('check') or {}).get('people') or []) for r in base)}" if any((r["personFacts"] or {}).get("check") for r in base) else None),
        "checkUnanswerable": (f"{sum(((r['personFacts'] or {}).get('check') or {}).get('unanswerable') or 0 for r in runs)}/{sum(((r['personFacts'] or {}).get('check') or {}).get('rows') or 0 for r in runs)}" if any((r["personFacts"] or {}).get("check") for r in runs) else None),
        "reflectPerson": reflected(refl, "person"), "reflectOther": reflected(refl, "other"),
        "consistency": f"{sum(c['matched'] for c in cons)}/{sum(c['total'] for c in cons)}",
        "onPoint": f"{s('onPoint', runs)}/{s('counted', runs)}",  # the analyst's own questions (rules 2.1)
        "checkQuestions": sum(r["checkQuestions"] for r in runs),
        "useErrors": sum(sum((u.get("errors") or {}).values()) for u in use),
        "searchFirst": sum(1 for r in runs if r["order"] and r["order"][0] in ("검색", "조사")),
        "researchCalls": sum(r.get("researchCalls", 0) for r in runs), "researchCost": round(sum(r["costBy"].get("legal_analyst/tools", 0) for r in runs), 2),
        "analystCost": round(sum(r["costBy"].get("legal_analyst", 0) for r in runs), 2),
        "queriesPerRun": round(statistics.mean(r["searches"] for r in runs), 1), "looks": sum(1 for r in runs if r["looks"]), "opens": sum(1 for r in runs if r["opens"]),
        "afterFirst": f"{sum(1 for r in runs if r['x']['afterFirst'])}/{sum(1 for r in runs if r['x']['answered'])}",
        "afterLast": f"{sum(1 for r in runs if r['x']['afterLast'])}/{sum(1 for r in runs if r['x']['answered'])}",
        "readAfter": f"{sum(1 for r in runs if r['x']['readAfter'])}/{sum(1 for r in runs if r['x']['answered'])}",
        "rounds": {n: sum(1 for r in runs if r["x"]["rounds"] == n) for n in range(0, 4)},
        "contextAsked": sum(r["x"]["contextAsked"] for r in runs), "contextRemoved": sum(r["x"]["contextRemoved"] for r in runs),
        "gateRemoved": sum(r["x"]["gateRemoved"] for r in runs), "unreadNotice": sum(r["x"]["unreadNotice"] for r in runs),
        "returned": sum(len(r["returned"]) for r in runs),
        "targetsPlateText": {r["item"]: (r["x"]["plates"], r["x"]["texts"], r["x"]["uncertainTargets"]) for r in base},
        "stopped": sum(1 for r in runs if r["x"]["outputStopped"]),
        "medianSec": statistics.median([r["elapsed"] for r in runs if r["elapsed"]]) if any(r["elapsed"] for r in runs) else None,
    }


def main() -> None:
    out = {}
    for label in LABELS:
        path = RUNS / f"{label}.jsonl"
        runs = [one(json.loads(line)) for line in path.open(encoding="utf-8") if line.strip()]
        for r in runs:
            r["x"] = extra(r)
        out[label] = {"table": table(label, runs), "runs": runs}
        print(json.dumps(out[label]["table"], ensure_ascii=False, indent=1))
    name = "stage2-r2-summary.json" if LABELS == ["single", "single-r2"] else f"stage2-summary-{'+'.join(LABELS)}.json"
    (ROOT / "data/evalruns/privframe-rag-v1" / name).write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
