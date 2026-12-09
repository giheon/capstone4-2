"""Design 38 §6.2 V3: issue-judge wobble. The 24 base runs of turn 1 were judged a second time into issue-judge.v3.json;
this compares the two readings per (run, issue) on raised, searched, and judgment (over pairs both readings call raised),
and the per-arm raised rate both readings give (the half-sample value the W of §7 would take from the judge).
Writes 38-records/measurement/validation/v3-wobble.json and prints a table.

Usage (repository root): python3 experiments/privframe-rag-v1/analyst-m3/scripts/v3_wobble.py
"""
from __future__ import annotations

import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
CASES = ROOT / "data" / "cases"
RUNS = ROOT / "data" / "evalruns" / "privframe-rag-v1" / "runs"
VAL = Path(__file__).resolve().parent.parent / "38-records" / "measurement" / "validation"
ARMS = ["m3-m2a", "m3-p1", "m3-p2", "m3-p3", "m3-p4", "m3-p5"]


def main() -> int:
    sample = json.loads((VAL / "sample.json").read_text(encoding="utf-8"))["v3_issue_rejudge"]
    arm_of = {json.loads(line)["case"]: arm for arm in ARMS for line in (RUNS / f"{arm}.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()}
    pairs, off = [], []
    per_arm: dict[str, list[list[int]]] = {arm: [[0, 0], [0, 0]] for arm in ARMS}  # [first, second] x [raised, issues]
    for case in sample:
        first = json.loads((CASES / case / "issue-judge.json").read_text(encoding="utf-8"))["issues"]
        second = json.loads((CASES / case / "issue-judge.v3.json").read_text(encoding="utf-8"))["issues"]
        for issue in sorted(set(first) | set(second)):
            a, b = first.get(issue), second.get(issue)
            if not a or not b:
                off.append({"case": case, "issue": issue, "what": "한쪽에만 있음"})
                continue
            pairs.append((case, issue, a, b))
            for k, verdict in enumerate((a, b)):
                per_arm[arm_of[case]][k][0] += int(bool(verdict["raised"]))
                per_arm[arm_of[case]][k][1] += 1
    result: dict = {"runs": len(sample), "pairs": len(pairs)}
    for key in ("raised", "searched"):
        diff = [(c, i, a[key], b[key]) for c, i, a, b in pairs if a[key] != b[key]]
        result[key] = {"agree": len(pairs) - len(diff), "of": len(pairs), "off": [f"{arm_of[c]} {c[-4:]} {i}: {x} → {y}" for c, i, x, y in diff]}
    both = [(c, i, a, b) for c, i, a, b in pairs if a["raised"] and b["raised"]]
    diff = [(c, i, a["judgment"], b["judgment"]) for c, i, a, b in both if a["judgment"] != b["judgment"]]
    result["judgment"] = {"agree": len(both) - len(diff), "of": len(both), "off": [f"{arm_of[c]} {c[-4:]} {i}: {x} → {y}" for c, i, x, y in diff]}
    rates = {arm: [round(v[0] / v[1], 4) if v[1] else None for v in per_arm[arm]] for arm in ARMS}
    d = [r[0] - r[1] for r in rates.values() if None not in r]
    result["raisedRateByArm"] = rates
    result["raisedRate_s"] = round(math.sqrt(sum(x * x for x in d) / len(d)), 4) if d else None
    result["note"] = "s = √(평균 d²), d = 같은 실행·같은 조건의 첫 판정 비율 − 둘째 판정 비율 (판정만의 흔들림, 12회 반쪽이 아니라 4회 표본)"
    result["missing"] = off
    (VAL / "v3-wobble.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    for key in ("raised", "searched", "judgment"):
        print(f"{key}: {result[key]['agree']}/{result[key]['of']}")
        for line in result[key]["off"]:
            print(f"   {line}")
    print("조건별 제기율 (첫 · 둘째):", rates, "s =", result["raisedRate_s"], "한쪽만:", off)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
