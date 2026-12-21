"""Stage 4 of design 26 read out: the ladder r2 → r3 → r4 on one evaluation set, from the recorded runs and their
scoring 2.2 reports (free). Usage: python ladder.py <set> <label> [<label> ...]  → analysis/ladder.<set>.<labels>.json

Per condition, over the base runs: issues raised (all · deciding a target · the report's), where the required
authorities stopped (①②③), the judge's judgment of raised issues (reference: its agreement with hand labels was low),
analyses matching no answer issue; the results (all-right runs, exposure, over-redaction, over-range), the misused
authorities, the cost and time, and how the analyst searched (calls, queries, distinct issues it named). Over the
variant runs: the fact reflection (changed / unchanged targets judged right)."""
from __future__ import annotations

import json
import statistics
import sys
from collections import Counter, defaultdict

from paths import CASES, SETS


def events(case: str) -> list[dict]:
    path = CASES / case / "events.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path.exists() else []


def args_of(event: dict) -> dict:
    a = event.get("args")
    try:
        return json.loads(a) if isinstance(a, str) else (a or {})
    except ValueError:
        return {}


def right(score: dict) -> bool | None:
    """All answer targets judged as the answers say (table A: nothing exposed, nothing over-redacted)."""
    summary = (score.get("targets") or {}).get("summary") or {}
    if summary.get("exposure") is None and summary.get("over") is None:
        return None
    return (summary.get("exposed") or 0) == 0 and (summary.get("overdone") or 0) == 0


def condition(set_name: str, label: str) -> dict:
    path = SETS / set_name / "runs" / f"{label}.jsonl"
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    base = [r for r in records if not r.get("variant")]
    variants = [r for r in records if r.get("variant")]
    out: dict = {"runs": len(records), "base": len(base), "variants": len(variants)}
    raised = needed = dec_raised = dec_needed = 0
    judged, causes, per_issue, unmatched = Counter(), Counter(), defaultdict(lambda: [0, 0]), 0
    cited = need_a = 0
    rights, exposure, over, misuse, searches, queries, issues_named, costs, secs = [], [], [], 0, [], [], [], [], []
    rejected: list[int] = []
    by_item = defaultdict(list)
    judged_runs = 0
    for r in base:
        score_path = CASES / r["case"] / "score.json"
        score = json.loads(score_path.read_text(encoding="utf-8")) if score_path.exists() else {}
        sources = score.get("sources") or {}
        issues = sources.get("issues") or {}
        if issues.get("judged"):
            judged_runs += 1
            raised += issues["raised"]
            needed += issues["needed"]
            dec_raised += issues["decisive"]["raised"]
            dec_needed += issues["decisive"]["needed"]
            judged.update(issues["judgment"])
            unmatched += len(issues.get("unmatched") or [])
            for row in issues["rows"]:
                key = f"{score['item']} {row['id']}" + ("" if row["decisive"] else " (보고서)")
                per_issue[key][0] += bool(row["raised"])
                per_issue[key][1] += 1
        for row in sources.get("rows") or []:
            need_a += 1
            cited += bool(row.get("cited"))
            causes[str(row.get("cause") or ("인용됨" if row.get("cited") else row.get("stopped") or "?")).split(" (")[0]] += 1
        ok = right(score)
        rights.append(ok)
        by_item[score.get("item")].append(ok)
        summary = (score.get("targets") or {}).get("summary") or {}
        if summary.get("exposure") is not None:
            exposure.append(summary["exposure"])
        if summary.get("over") is not None:
            over.append(summary["over"])
        misuse += int(((score.get("authorityUse") or {}).get("count")) or 0)
        evs = events(r["case"])
        calls = [e for e in evs if e.get("kind") == "tool.call" and e.get("tool") == "search_law" and e.get("agent") in ("legal_analyst", "legal_analyst/tools")]
        refused = {e.get("call") for e in evs if e.get("kind") == "tool.result" and e.get("tool") == "search_law" and str(e.get("ok")) == "False"}
        searches.append(len(calls))
        rejected.append(sum(1 for e in calls if e.get("call") in refused))
        ran = [e for e in calls if e.get("call") not in refused]  # a refused or blocked call searched nothing (design 27 §27.11)
        queries.append(sum(1 if isinstance(q := args_of(e).get("queries"), str) else len(q or []) for e in ran))  # one string = one query
        issues_named.append(len({str(args_of(e).get("issue") or "") for e in ran if args_of(e).get("issue")}))
        costs.append(float(r.get("costUsd") or 0))
        secs.append(float(r.get("seconds") or r.get("elapsedS") or 0))
    out["issues"] = {"judgedRuns": judged_runs, "raised": f"{raised}/{needed}", "deciding": f"{dec_raised}/{dec_needed}", "report": f"{raised - dec_raised}/{needed - dec_needed}",
                     "judgment": dict(judged), "unmatched": unmatched, "perIssue": {k: f"{a}/{b}" for k, (a, b) in sorted(per_issue.items())}}  # fmt: skip
    out["authorities"] = {"cited": f"{cited}/{need_a}", "causes": dict(causes)}
    out["results"] = {"allRight": f"{sum(1 for x in rights if x)}/{len(rights)}", "byItem": {k: f"{sum(1 for x in v if x)}/{len(v)}" for k, v in sorted(by_item.items())},
                      "exposure": round(statistics.mean(exposure), 3) if exposure else None, "over": round(statistics.mean(over), 3) if over else None, "misused": misuse}  # fmt: skip
    out["search"] = {"callsPerRun": round(statistics.mean(searches), 2) if searches else None, "rejected": f"{sum(rejected)}/{sum(searches)}",
                     "runSearchesPerRun": round(statistics.mean([a - b for a, b in zip(searches, rejected)]), 2) if searches else None,
                     "queriesPerRun": round(statistics.mean(queries), 2) if queries else None,
                     "issuesNamedPerRun": round(statistics.mean(issues_named), 2) if issues_named else None}  # fmt: skip
    out["cost"] = {"perRunUsd": round(statistics.mean(costs), 3) if costs else None, "baseUsd": round(sum(costs), 2)}
    changed = unchanged = changed_n = unchanged_n = 0
    for r in variants:
        score_path = CASES / r["case"] / "score.json"
        refl = (json.loads(score_path.read_text(encoding="utf-8")) if score_path.exists() else {}).get("reflection") or {}
        if refl:
            changed += refl["changed"]["right"]
            changed_n += refl["changed"]["targets"]
            unchanged += refl["unchanged"]["right"]
            unchanged_n += refl["unchanged"]["targets"]
    if variants:
        out["reflection"] = {"changed": f"{changed:g}/{changed_n}", "unchanged": f"{unchanged:g}/{unchanged_n}", "variantsAllRight": f"{sum(1 for r in variants if right(json.loads((CASES / r['case'] / 'score.json').read_text(encoding='utf-8'))) )}/{len(variants)}"}
    out["costAllUsd"] = round(sum(float(r.get("costUsd") or 0) for r in records), 2)
    return out


def main() -> None:
    set_name, labels = sys.argv[1], sys.argv[2:]
    result = {label: condition(set_name, label) for label in labels}
    target = SETS / set_name / "analysis" / f"ladder.{set_name}.{'+'.join(labels)}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=1))
    print("→", target)


if __name__ == "__main__":
    main()
