"""Design 27 §27.12, free: the issue judge's verdicts before (analysis/pre-27.11, judge input with defects D4 · D5)
and after the re-judging with the fixed input, run by run and issue by issue.

Runs fall in three groups:
- input changed (the fixed judge reads another text): the change mixes the fix and the judge's own variation;
- input unchanged (the same text read again): the change is the judge's variation alone, the baseline;
- first judged (r5 T2 · r5n): nothing to compare.
A fix effect is a flip rate above the baseline, with its direction. Runs whose execution a tool defect changed
(audit-defects.json) are marked, so the comparisons can be held to the runs under normal tools.
Usage (from repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/scripts/rejudge_compare.py
→ analysis/rejudge-compare.json"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from privframe.core.infra.settings import CoreSettings
from privframe.harness import issuejudge as ij
from privframe.service.runner import RunManager

from paths import DATA, EVAL, OUT

ARCHIVE = OUT / "pre-27.11"
LABELS = ["single-r3", "single-r4", "single-r3-fix", "single-r4-fix", "single-r5", "single-r6", "single-r6-t2", "single-r7", "single-r5-t2", "single-r5n"]
TOOLS = {"single-r3": "T0", "single-r4": "T0", "single-r3-fix": "T1", "single-r4-fix": "T1", "single-r5": "T1", "single-r6": "T1"}


def old_searches(events: list[dict]) -> list[dict]:
    """The judge's reading of the searches before §27.11: every call, a string query per character."""
    out = []
    for event in events:
        if event.get("kind") != "tool.call" or event.get("agent") not in ("legal_analyst", ij.RESEARCH_AGENT):
            continue
        args = ij._args(event.get("args"))
        if event.get("tool") == "search_law":
            queries = args.get("queries") or ([args["query"]] if args.get("query") else [])
            out.append({"by": "analyst", "issue": str(args.get("issue") or ""), "queries": [str(q) for q in queries]})
    return out


def verdict(path: Path) -> dict | None:
    return (json.loads(path.read_text(encoding="utf-8")).get("issues") or {}) if path.exists() else None


def cause(path: Path) -> list:
    if not path.exists():
        return []
    rows = (json.loads(path.read_text(encoding="utf-8")).get("sources") or {}).get("rows") or []
    return [str(r.get("cause") or ("인용됨" if r.get("cited") else "?")).split(" (")[0][:1] for r in rows]


def main() -> None:
    audit = json.loads((OUT / "audit-defects.json").read_text(encoding="utf-8"))
    affected = {row["case"] for v in audit.values() for row in v["rows"] if row.get("executionAffected")}
    manager = RunManager(CoreSettings(), recover=False)
    runs = []
    try:
        for label in LABELS:
            for line in (EVAL / "runs" / f"{label}.jsonl").read_text(encoding="utf-8").splitlines():
                record = json.loads(line) if line.strip() else None
                if not record or record.get("variant"):
                    continue
                case = manager.get(record["case"])
                state, events = manager.state(case), list(case.events)
                gold = ij._gold("privframe-rag-v1", record)
                material = ij.material(state, events)
                changed = ij.judge_input(gold, material) != ij.judge_input(gold, {**material, "searches": old_searches(events)})
                before = verdict(ARCHIVE / "cases" / record["case"] / "issue-judge.json")
                after = verdict(DATA / "cases" / record["case"] / "issue-judge.json")
                group = "first" if before is None else "changed" if changed else "same"
                pairs = []
                for issue_id, now in (after or {}).items():
                    then = (before or {}).get(issue_id)
                    if now is None or then is None:
                        continue
                    pairs.append({"issue": issue_id, "raised": (then["raised"], now["raised"]), "searched": (then["searched"], now["searched"]),
                                  "judgment": (then["judgment"], now["judgment"])})  # fmt: skip
                runs.append({"label": label, "tools": TOOLS.get(label, "T2"), "item": record["item"].partition("/")[2], "case": record["case"], "group": group,
                             "executionAffected": record["case"] in affected, "pairs": pairs,
                             "raised": [sum(bool(v and v["raised"]) for v in (x or {}).values()) for x in (before, after)],
                             "searched": [sum(bool(v and v["searched"]) for v in (x or {}).values()) for x in (before, after)], "issues": len(after or {}),
                             "causes": [dict(Counter(cause(ARCHIVE / "cases" / record["case"] / "score.json"))), dict(Counter(cause(DATA / "cases" / record["case"] / "score.json")))]})  # fmt: skip
    finally:
        manager.close()

    def flips(group_runs: list[dict], key: str) -> dict:
        pairs = [p[key] for r in group_runs for p in r["pairs"]]
        if key == "judgment":
            pairs = [p for r in group_runs for p, raised in ((q["judgment"], q["raised"]) for q in r["pairs"]) if raised[0] and raised[1]]
        moved = Counter(f"{a}→{b}" for a, b in pairs if a != b)
        return {"pairs": len(pairs), "flipped": sum(moved.values()), "rate": round(sum(moved.values()) / len(pairs), 3) if pairs else None, "how": dict(moved)}

    groups = {g: [r for r in runs if r["group"] == g] for g in ("changed", "same", "first")}
    noise = {k: {g: flips(groups[g], k) for g in ("changed", "same")} for k in ("raised", "searched", "judgment")}
    per_label = {}
    for label in LABELS:
        mine = [r for r in runs if r["label"] == label]
        causes = [Counter(), Counter()]
        for r in mine:
            causes[0].update(r["causes"][0])
            causes[1].update(r["causes"][1])
        per_label[label] = {
            "tools": TOOLS.get(label, "T2"), "runs": len(mine), "inputChanged": sum(r["group"] == "changed" for r in mine), "executionAffected": sum(r["executionAffected"] for r in mine),
            "raised": [f"{sum(r['raised'][0] for r in mine)}/{sum(r['issues'] for r in mine)}" if mine[0]["group"] != "first" else None, f"{sum(r['raised'][1] for r in mine)}/{sum(r['issues'] for r in mine)}"],
            "searched": [f"{sum(r['searched'][0] for r in mine)}" if mine[0]["group"] != "first" else None, f"{sum(r['searched'][1] for r in mine)}"],
            "causes": [dict(causes[0]), dict(causes[1])],
        }  # fmt: skip
    out = {"noise": noise, "perLabel": per_label, "runs": runs}
    target = OUT / "rejudge-compare.json"
    target.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"groups": {g: len(v) for g, v in groups.items()}, "noise": noise}, ensure_ascii=False, indent=1))
    for label, v in per_label.items():
        print(label, json.dumps(v, ensure_ascii=False))
    print("→", target)


if __name__ == "__main__":
    main()
