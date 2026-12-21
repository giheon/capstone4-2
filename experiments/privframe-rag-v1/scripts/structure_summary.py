"""Design 28's tables (free): every metric of the fourteen labels in one file, merged from what the other scripts wrote.
Run after stage2b.py · ladder.py · funnel.py · r4_causes.py (with the labels below) and audit_defects.py.
Usage (from repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/scripts/structure_summary.py
→ analysis/structure-summary.json"""
import json

from paths import CASES, OUT
from paths import EVAL as ROOT

L = ["single", "single-r2", "single-intake", "multi", "single-r3", "single-r4", "single-r3-fix", "single-r4-fix", "single-r5", "single-r5-t2", "single-r5n", "single-r6", "single-r6-t2", "single-r7"]
tag = "+".join(L)
s2 = json.load(open(ROOT / f"stage2-summary-{tag}.json"))
ld = json.load(open(ROOT / "analysis" / f"ladder.privframe-rag-v1.{tag}.json"))
fn = json.load(open(ROOT / "analysis" / f"funnel.{tag}.json"))
rc = json.load(open(ROOT / "analysis" / f"r4-causes.{tag}.json"))
au = json.load(open(ROOT / "analysis" / "audit-defects.json"))
cases = {}
out = {}
for label in L:
    t, lad, f, r = s2[label]["table"], ld[label], fn[label]["summary"], rc[label]
    a = au[f"privframe-rag-v1/{label}.jsonl"]
    base_rows = [x for x in a["rows"] if not x.get("variant")]
    var_rows = [x for x in a["rows"] if x.get("variant")]
    exposed_runs = 0
    for run in fn[label]["runs"]:
        sc = json.load(open(CASES / run["case"] / "score.json"))
        exposed_runs += bool(((sc.get("targets") or {}).get("summary") or {}).get("exposed"))
    out[label] = {
        "base": len(base_rows), "variants": len(var_rows),
        "execAffectedBase": sum(x["executionAffected"] for x in base_rows), "execAffectedVar": sum(x["executionAffected"] for x in var_rows),
        "rules": json.load(open(CASES / fn[label]["runs"][0]["case"] / "score.json")).get("rulesVersion"),
        "raised": lad["issues"]["raised"] if lad["issues"]["judgedRuns"] else None, "report": lad["issues"]["report"] if lad["issues"]["judgedRuns"] else None,
        "judgment": lad["issues"]["judgment"] if lad["issues"]["judgedRuns"] else None, "unmatched": lad["issues"]["unmatched"] if lad["issues"]["judgedRuns"] else None,
        "delivered": f["outcome"]["delivered"], "cited": f["outcome"]["cited"], "citedWhenDelivered": f["rates"]["citedWhenDelivered"],
        "causes": lad["authorities"]["causes"],
        "allRightBase": t["baseRight"], "allRightVar": t["variantRight"],
        "exposedTargets": t["baseExposed"], "overdoneTargets": t["baseOverdone"], "exposureMean": lad["results"]["exposure"], "overMean": lad["results"]["over"], "exposedRuns": exposed_runs, "misused": lad["results"]["misused"],
        "personSecured": t["personSecured"], "otherAsked": t["otherFactsAsked"], "reflectPerson": t["reflectPerson"], "reflectOther": t["reflectOther"],
        "consistency": t["consistency"], "onPoint": t["onPoint"],
        "callsPerRun": f["search"]["callsPerRun"], "acceptedPerRun": f["search"]["acceptedPerRun"], "qPerCall": f["search"]["queriesPerAcceptedCall"], "qPerRun": f["search"]["queriesRunPerRun"],
        "stringRuns": f"{f['runsSendingAString']}/{f['runs']}", "schemaRefused": f["search"]["schemaRefused"], "budgetBlocked": f["search"]["budgetBlocked"],
        "readBeforeSubmit": r["runsReadingBeforeFirstSubmit"], "searchAfterReading": r["runsSearchingAfterReading"], "idInQuestion": r["idInQuestion"],
        "afterFirstAnswer": t["afterFirst"], "costPerRunBase": lad["cost"]["perRunUsd"], "costPerRunAll": t["costPerRun"],
    }
json.dump(out, open(OUT / "structure-summary.json", "w"), ensure_ascii=False, indent=1)
for k, v in out.items():
    print(k, json.dumps(v, ensure_ascii=False))
