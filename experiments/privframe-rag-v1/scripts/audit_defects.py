"""Design 27 §27.11, free: every recorded run of every evaluation set, read for the defects found so far and for
new ones. Pairs every tool call with its result and records, per run:
- refusals by reason (schema · search budget · same query · chunk budget · tool budget · retrieval · reading · other),
  and for a schema refusal the argument that was refused and the value type that was sent;
- string arguments of search_law (`queries`, `kinds`);
- the search budget as it was counted (a string per character, before 31feb2d) and as it should be counted, and the
  blocks (budget or same query) that the right count would not have made;
- what the issue judge read: whether a string query reached it a character at a time, and whether a search that did
  not run (refused or blocked) reached it as a search.
A run is "execution-affected" when a defect changed what the analyst saw (a defect refusal or a false block),
"evaluation-affected" when only the judge's input was wrong, else clean.
Usage (from repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/scripts/audit_defects.py
→ analysis/audit-defects.json"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict

from privframe.core.analyst import prompts

from paths import CASES, OUT, SETS

JUDGED_AGENTS = ("legal_analyst", "legal_analyst/tools")  # what the issue judge reads
MAX_QUERIES, MAX_SEARCHES = 4, 12
BLOCKS = {
    "searchBudget": prompts.BUDGET_SEARCHES_SPENT.split("{")[0],
    "sameQuery": prompts.BUDGET_SAME_QUERY[:12],
    "chunkBudget": prompts.BUDGET_CHUNKS_SPENT.split("{")[0],
    "toolBudget": prompts.BUDGET_TOOLS_SPENT.split("{")[0],
    "researchBudget": prompts.RESEARCH_BUDGET_SPENT.split("{")[0],
}
REFUSED_ARG = re.compile(r"\n\s*([A-Za-z_][\w.]*)\n\s+(Input should be [^\[\n]+|Field required[^\[\n]*|[^\n\[]+)")


def args_of(event: dict) -> dict:
    a = event.get("args")
    try:
        return json.loads(a) if isinstance(a, str) else (a or {})
    except ValueError:
        return {}


def counted(raw, fixed: bool) -> list[str]:
    """The budget's reading of `queries`: before 31feb2d a string was iterated per character."""
    given = ([raw] if fixed else list(raw)) if isinstance(raw, str) else list(raw or [])
    return [q for q in dict.fromkeys(" ".join(str(q).split()) for q in given) if q][:MAX_QUERIES]


def reason(text: str) -> str:
    for name, head in BLOCKS.items():
        if text.startswith(head):
            return name
    if text.startswith("Error invoking tool"):
        return "schema"
    if text.startswith("검색 실패"):
        return "retrieval"
    if text.startswith("열람 실패"):
        return "reading"
    return "other"


def run_audit(case: str) -> dict | None:
    path = CASES / case / "events.jsonl"
    if not path.exists():
        return None
    events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    results = {e.get("call"): e for e in events if e.get("kind") == "tool.result"}
    calls = [e for e in events if e.get("kind") == "tool.call"]
    out: dict = {"refusals": Counter(), "schemaArgs": Counter(), "stringQueries": 0, "stringKinds": 0, "falseBlocks": [], "judgeSplit": 0, "judgeNotRun": 0, "searches": 0}
    by_agent_old: dict[str, list[str]] = defaultdict(list)
    by_agent_new: dict[str, list[str]] = defaultdict(list)
    for call in calls:
        result = results.get(call.get("call")) or {}
        ok = str(result.get("ok")) != "False"
        text = str(result.get("text") or result.get("summary") or "")
        a = args_of(call)
        tool, agent = call.get("tool"), call.get("agent")
        why = None if ok else reason(text)
        if why:
            out["refusals"][f"{tool}:{why}"] += 1
            if why == "schema":
                for name, msg in REFUSED_ARG.findall(text):
                    sent = a.get(name.split(".")[0])
                    out["schemaArgs"][f"{tool}.{name}: {msg.strip()[:40]} (sent {type(sent).__name__})"] += 1
        if tool != "search_law":
            continue
        out["searches"] += 1
        raw = a.get("queries", a.get("query"))
        out["stringQueries"] += isinstance(a.get("queries"), str)
        out["stringKinds"] += isinstance(a.get("kinds"), str)
        if agent in JUDGED_AGENTS:
            out["judgeSplit"] += isinstance(a.get("queries"), str)
            out["judgeNotRun"] += not ok
        if "queries" not in a:  # search_law_v0 takes one `query`: no list, no per-character reading
            continue
        old, new = counted(raw, False), counted(raw, True)
        prior_old, prior_new = by_agent_old[agent], by_agent_new[agent]
        if why in ("searchBudget", "sameQuery"):
            would_block = (why == "sameQuery" and new and all(q in prior_new for q in new)) or (why == "searchBudget" and len(prior_new) + len(new) > MAX_SEARCHES)
            if not would_block:
                out["falseBlocks"].append({"why": why, "counted": len(prior_old) + len(old), "right": len(prior_new) + len(new)})
        prior_old += old
        prior_new += new
    defect_refusals = sum(n for k, n in out["refusals"].items() if k.startswith("search_law:schema"))
    out["executionAffected"] = bool(defect_refusals or out["falseBlocks"])
    out["evaluationAffected"] = bool(out["judgeSplit"] or out["judgeNotRun"])
    out["refusals"], out["schemaArgs"] = dict(out["refusals"]), dict(out["schemaArgs"])
    return out


def main() -> None:
    report: dict = {}
    for runs in sorted(SETS.glob("*/runs/*.jsonl*")):
        label = f"{runs.parent.parent.name}/{runs.name}"
        records = [json.loads(line) for line in runs.read_text(encoding="utf-8").splitlines() if line.strip()]
        rows = []
        for r in records:
            audit = run_audit(r["case"])
            if audit is None:
                rows.append({"case": r["case"], "missing": True})
                continue
            judged = (CASES / r["case"] / "issue-judge.json").exists()
            rows.append({"case": r["case"], "item": r.get("item"), "variant": r.get("variant"), "judged": judged, **audit})
        present = [x for x in rows if not x.get("missing")]
        refusals, args = Counter(), Counter()
        for x in present:
            refusals.update(x["refusals"])
            args.update(x["schemaArgs"])
        report[label] = {
            "runs": len(rows), "missing": len(rows) - len(present), "judged": sum(x["judged"] for x in present),
            "executionAffected": [f"{x['item']}{'@' + x['variant'] if x['variant'] else ''} {x['case']}" for x in present if x["executionAffected"]],
            "evaluationAffectedJudged": [f"{x['item']}{'@' + x['variant'] if x['variant'] else ''} {x['case']}" for x in present if x["evaluationAffected"] and x["judged"]],
            "stringQueryRuns": sum(bool(x["stringQueries"]) for x in present), "stringKindRuns": sum(bool(x["stringKinds"]) for x in present),
            "falseBlocks": sum(len(x["falseBlocks"]) for x in present), "refusals": dict(refusals), "schemaArgs": dict(args),
            "rows": rows,
        }  # fmt: skip
    target = OUT / "audit-defects.json"
    target.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    for label, v in report.items():
        print(f"{label}: 실행 {v['runs']} (기록 없음 {v['missing']}) · 판정됨 {v['judged']} · 실행 영향 {len(v['executionAffected'])} · 판정 입력 영향(판정된 것) {len(v['evaluationAffectedJudged'])}"
              f" · 문자열 질의 실행 {v['stringQueryRuns']} · 문자열 kinds 실행 {v['stringKindRuns']} · 잘못된 차단 {v['falseBlocks']}")
        if v["refusals"]:
            print("    거절:", v["refusals"])
        if v["schemaArgs"]:
            print("    스키마 거절 인자:", v["schemaArgs"])
    print("→", target)


if __name__ == "__main__":
    main()
