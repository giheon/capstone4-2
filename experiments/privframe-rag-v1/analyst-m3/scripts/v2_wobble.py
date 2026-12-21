"""Design 38 §6.2 V2: fact-judge wobble. The 24 runs of validation/sample.json `v2_fact_rejudge` were judged a second
time into fact-judge.v2.json; this compares the two readings: the status of every pair the judge chose (pairs settled
by code left out), the question-form errors of every unit, and the explanation level of every pair not secured in both.
Writes 38-records/measurement/validation/v2-wobble.json and prints a table.

Usage (repository root): python3 experiments/privframe-rag-v1/analyst-m3/scripts/v2_wobble.py
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
CASES = ROOT / "data" / "cases"
RUNS = ROOT / "data" / "evalruns" / "privframe-rag-v1" / "runs"
VAL = Path(__file__).resolve().parent.parent / "38-records" / "measurement" / "validation"
ARMS = ["m3-m2a", "m3-p1", "m3-p2", "m3-p3", "m3-p4", "m3-p5"]


def main() -> int:
    sample = json.loads((VAL / "sample.json").read_text(encoding="utf-8"))["v2_fact_rejudge"]
    arm_of = {json.loads(line)["case"]: arm for arm in ARMS for line in (RUNS / f"{arm}.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()}
    status, errors, levels = [], [], []
    for case in sample:
        a = json.loads((CASES / case / "fact-judge.json").read_text(encoding="utf-8"))
        b = json.loads((CASES / case / "fact-judge.v2.json").read_text(encoding="utf-8"))
        for number, (x, y) in enumerate(zip(a["facts"], b["facts"], strict=True), start=1):
            if x["byCode"]:
                continue
            status.append((arm_of[case], case, f"K{number}", x["fact"], x["status"], y["status"]))
        for x, y in zip(a["questions"], b["questions"], strict=True):
            errors.append((arm_of[case], case, x["unit"], sorted(x["errors"] or []), sorted(y["errors"] or [])))
        lx = {(e["fact"], e["person"]): e["level"] for e in a["explanations"]}
        ly = {(e["fact"], e["person"]): e["level"] for e in b["explanations"]}
        for key in sorted(set(lx) & set(ly)):
            levels.append((arm_of[case], case, f"{key[0]} {key[1] or '사안'}", lx[key], ly[key]))

    def part(rows: list[tuple]) -> dict:
        off = [f"{r[0]} {r[1][-4:]} {' '.join(str(v) for v in r[2:-2])}: {r[-2]} → {r[-1]}" for r in rows if r[-2] != r[-1]]
        return {"agree": len(rows) - len(off), "of": len(rows), "rate": round((len(rows) - len(off)) / len(rows), 4) if rows else None, "off": off}

    result = {"runs": len(sample), "status": part(status), "questionErrors": part(errors), "explanation": part(levels),
              "statusCounts": {"first": dict(Counter(r[4] for r in status)), "second": dict(Counter(r[5] for r in status))}}  # fmt: skip
    (VAL / "v2-wobble.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    for key in ("status", "questionErrors", "explanation"):
        print(f"{key}: {result[key]['agree']}/{result[key]['of']} ({result[key]['rate']})")
        for line in result[key]["off"]:
            print(f"   {line}")
    print(result["statusCounts"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
