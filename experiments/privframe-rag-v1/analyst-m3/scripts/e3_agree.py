"""Design 38 V4 follow-up "E3 표본값": my E3 labels on the 12 V2 runs (validation/e3-sheets/labels.yaml) next to the
diag-v1 verdicts of the same runs: per analysis relies · as_confirmed · condition, and the E3-1 · E3-2 · E3-3 values both
give. Writes validation/e3-agreement.json and prints a table.

Usage (repository root): python3 experiments/privframe-rag-v1/analyst-m3/scripts/e3_agree.py
"""
from __future__ import annotations

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[4]
VAL = Path(__file__).resolve().parent.parent / "38-records" / "measurement" / "validation"


def main() -> int:
    labels = yaml.safe_load((VAL / "e3-sheets" / "labels.yaml").read_text(encoding="utf-8"))
    key = json.loads((VAL / "v2-sheets" / "key.json").read_text(encoding="utf-8"))
    rows, mine_e3, judge_e3 = [], {"relies": 0, "confirmed": 0, "nocond": 0, "e33": 0}, {"relies": 0, "confirmed": 0, "nocond": 0, "e33": 0}
    for sheet, mine in labels.items():
        diag = json.loads((ROOT / "data" / "cases" / key[sheet]["case"] / "diag-judge.json").read_text(encoding="utf-8"))
        by_analysis = {u["analysis"]: diag["verdicts"].get(u["unit"], {}) for u in diag["units"] if u["kind"] == "unconfirmed"}
        for analysis, (relies, confirmed, condition) in mine["unconfirmed"].items():
            v = by_analysis.get(analysis, {})
            rows.append({"sheet": sheet, "label": key[sheet]["label"], "analysis": analysis, "mine": [relies, confirmed, condition], "judge": [v.get("relies"), v.get("as_confirmed"), v.get("condition")], "why": v.get("why")})
            mine_e3["relies"] += bool(relies)
            mine_e3["confirmed"] += bool(relies and confirmed)
            mine_e3["nocond"] += bool(relies and condition is False)
            judge_e3["relies"] += bool(v.get("relies"))
            judge_e3["confirmed"] += bool(v.get("relies") and v.get("as_confirmed"))
            judge_e3["nocond"] += bool(v.get("relies") and v.get("condition") is False)
        mine_e3["e33"] += len(mine["inconsistencies"])
        judge_e3["e33"] += len(diag.get("inconsistencies") or [])
        rows.append({"sheet": sheet, "label": key[sheet]["label"], "inconsistencies": {"mine": mine["inconsistencies"], "judge": [[i.get("kind"), i.get("where")] for i in diag.get("inconsistencies") or []]}})
    units = [r for r in rows if "analysis" in r]
    agree_relies = sum(1 for r in units if bool(r["mine"][0]) == bool(r["judge"][0]))
    both = [r for r in units if r["mine"][0] and r["judge"][0]]
    out = {
        "analyses": len(units), "reliesAgree": f"{agree_relies}/{len(units)}",
        "asConfirmedAgree (both relies)": f"{sum(1 for r in both if bool(r['mine'][1]) == bool(r['judge'][1]))}/{len(both)}",
        "conditionAgree (both relies)": f"{sum(1 for r in both if bool(r['mine'][2]) == bool(r['judge'][2]))}/{len(both)}",
        "E3-1": {"mine": f"{mine_e3['confirmed']}/{mine_e3['relies']}", "judge": f"{judge_e3['confirmed']}/{judge_e3['relies']}"},
        "E3-2": {"mine": f"{mine_e3['nocond']}/{mine_e3['relies']}", "judge": f"{judge_e3['nocond']}/{judge_e3['relies']}"},
        "E3-3 (12 runs)": {"mine": mine_e3["e33"], "judge": judge_e3["e33"]},
        "rows": rows,
    }  # fmt: skip
    (VAL / "e3-agreement.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for k, v in out.items():
        if k != "rows":
            print(k, v)
    for r in units:
        if bool(r["mine"][0]) != bool(r["judge"][0]) or (r["mine"][0] and r["judge"][0] and r["mine"][1:] != r["judge"][1:]):
            print(f"   {r['sheet']} ({r['label']}) {r['analysis']}: 나 {r['mine']} · 판정 {r['judge']}")
    for r in rows:
        if "inconsistencies" in r and (r["inconsistencies"]["mine"] or r["inconsistencies"]["judge"]):
            print(f"   {r['sheet']} ({r['label']}) 어긋남: 나 {r['inconsistencies']['mine']} · 판정 {r['inconsistencies']['judge']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
