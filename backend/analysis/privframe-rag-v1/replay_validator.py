"""Free replay: would the fixed coverage rule (covered by a requirement, or kept by a not_applies analysis) have
returned the final submission of each stage-2 run (runs/single.jsonl)?"""
import json

from paths import DATA as ROOT

rows = [json.loads(line) for line in (ROOT / "evalruns/privframe-rag-v1/runs/single.jsonl").open()]
hit = []
for row in rows:
    case = ROOT / "cases" / row["case"]
    events = [json.loads(line) for line in (case / "events.jsonl").open()]
    finals = [json.loads(e["args"]) for e in events if e["kind"] == "tool.call" and e.get("tool") == "finalize"]
    oks = [e for e in events if e["kind"] == "validator"]
    if not finals:
        print(row["item"], row.get("variant"), row["case"], "no finalize")
        continue
    last = finals[-1]
    detail = json.loads((case / "case.json").read_text())
    targets = detail.get("targets") or detail.get("detail", {}).get("targets") or []
    personal = [t["id"] for t in targets if t.get("personal") and t.get("ranges")]
    covered = {t for r in last.get("requirements") or [] for t in r.get("targets", [])}
    cleared = {t for a in last.get("analyses") or [] if a.get("applicability") == "not_applies" for t in a.get("affected_targets", [])}
    left = [t for t in personal if t not in covered and t not in cleared]
    passed = oks[-1].get("ok") if oks else None
    print(f"{row['item']:<22} {row.get('variant') or '-':4} {row['case']}  last validator ok={passed}  personal={len(personal)} left_uncovered={left}")
    if left:
        hit.append((row["item"], row.get("variant"), row["case"], left))
print(f"\nruns {len(rows)} · would be returned by the fixed rule: {len(hit)}")
for h in hit:
    print("  ", h)
