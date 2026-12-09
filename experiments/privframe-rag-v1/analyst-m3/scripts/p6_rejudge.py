"""Design 39 §5.4 · §9: the runs judged a second time (judge wobble), fixed before any of them is read, and the wobble.

sample  Fixes the re-judged runs as (condition, item, turn), seed 39, before the runs end (the cases are looked up
        later, so the draw does not depend on the finishing order):
        - issues-v1: the 4 base items x 2 turns of each new condition (24 runs; design 38 V3 took the base runs too)
        - facts-v4: 8 (item, turn) per new condition from its 24 (24 runs)
        - diag-v2: 5 (item, turn) per judged condition, the two of design 38 included (25 runs; 24 does not split
          evenly over five conditions)
        Writes 39-records/measurement/validation/rejudge-sample.json.
cases   Prints `--case ID` arguments for one judge (issues · facts · diag) once the runs exist.
wobble  Compares the two verdicts: issues per (run, issue) on raised · searched · judgment, the raised rate per condition
        and its s (the judge's share of W, beside design 38 V3's); facts on the status of every pair the judge chose.
        The diag-v2 wobble of each metric is computed where the metric is (p6_metrics.rejudge_s); here the unit-level
        agreement of its decision types. Writes validation/rejudge-wobble.json.

Usage (repository root):
  python3 experiments/privframe-rag-v1/analyst-m3/scripts/p6_rejudge.py sample
  uv run --no-sync python experiments/privframe-rag-v1/analyst-m3/scripts/p6_rejudge.py cases issues|facts|diag
  uv run --no-sync python experiments/privframe-rag-v1/analyst-m3/scripts/p6_rejudge.py wobble
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ARGV = sys.argv[1:]
sys.argv = sys.argv[:1]
sys.path.insert(0, str(HERE))
import p6_common as pc  # noqa: E402

VAL = pc.R39 / "measurement" / "validation"
SAMPLE = VAL / "rejudge-sample.json"
SEED = 39
ITEMS = ["R01", "R02", "R03", "R04", "R01@V1", "R01@H1", "R02@V1", "R02@H1", "R03@V1", "R03@V2", "R03@H1", "R04@V1"]
NEW = ["m3-p6a", "m3-p6b", "m3-p6c"]
JUDGED = ["m3-m2a", "m3-p1", *NEW]
FILES = {"issues": "issue-judge.r39.json", "facts": "fact-judge.r39.json", "diag": "diag-v2-rejudge.json"}


def sample() -> int:
    if SAMPLE.exists():
        raise SystemExit(f"이미 고정됨: {SAMPLE}")
    rng = random.Random(SEED)
    combos = [(item, turn) for item in ITEMS for turn in (1, 2)]
    out = {
        "seed": SEED, "files": FILES,
        "issues": [[arm, item, turn] for arm in NEW for item in ITEMS[:4] for turn in (1, 2)],
        "facts": [[arm, *c] for arm in NEW for c in sorted(rng.sample(combos, 8))],
        "diag": [[arm, *c] for arm in JUDGED for c in sorted(rng.sample(combos, 5))],
    }  # fmt: skip
    VAL.mkdir(parents=True, exist_ok=True)
    SAMPLE.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print({k: len(v) for k, v in out.items() if isinstance(v, list)}, "→", SAMPLE)
    return 0


def resolve(kind: str) -> list[tuple[str, str]]:
    """(condition, case) of the sampled (condition, item, turn)."""
    fixed = json.loads(SAMPLE.read_text(encoding="utf-8"))
    out = []
    for arm, item, turn in fixed[kind]:
        found = [r for r in pc.records(arm) if r["name"] == item and r["turn"] == turn]
        if len(found) != 1:
            raise SystemExit(f"{arm} {item} {turn}회차: 실행 {len(found)}개")
        out.append((arm, found[0]["case"]))
    return out


def issues_wobble() -> dict[str, Any]:
    pairs, off = [], []
    per_arm: dict[str, list[list[int]]] = {arm: [[0, 0], [0, 0]] for arm in NEW}
    for arm, case in resolve("issues"):
        first = json.loads((pc.CASES / case / "issue-judge.json").read_text(encoding="utf-8"))["issues"]
        second = json.loads((pc.CASES / case / FILES["issues"]).read_text(encoding="utf-8"))["issues"]
        for issue in sorted(set(first) | set(second)):
            a, b = first.get(issue), second.get(issue)
            if not a or not b:
                off.append(f"{arm} {case} {issue}: 한쪽에만 있음")
                continue
            pairs.append((arm, case, issue, a, b))
            for k, verdict in enumerate((a, b)):
                per_arm[arm][k][0] += int(bool(verdict["raised"]))
                per_arm[arm][k][1] += 1
    out: dict[str, Any] = {"pairs": len(pairs)}
    for key in ("raised", "searched"):
        diff = [f"{arm} {c[-4:]} {i}: {a[key]} → {b[key]}" for arm, c, i, a, b in pairs if a[key] != b[key]]
        out[key] = {"agree": len(pairs) - len(diff), "of": len(pairs), "off": diff}
    both = [(arm, c, i, a, b) for arm, c, i, a, b in pairs if a["raised"] and b["raised"]]
    diff = [f"{arm} {c[-4:]} {i}: {a['judgment']} → {b['judgment']}" for arm, c, i, a, b in both if a["judgment"] != b["judgment"]]
    out["judgment"] = {"agree": len(both) - len(diff), "of": len(both), "off": diff}
    rates = {arm: [round(v[0] / v[1], 4) if v[1] else None for v in per_arm[arm]] for arm in NEW}
    d = [r[0] - r[1] for r in rates.values() if None not in r]
    out["raisedRateByArm"] = rates
    out["raisedRate_s"] = round(math.sqrt(sum(x * x for x in d) / len(d)), 4) if d else None
    out["missing"] = off
    return out


def facts_wobble() -> dict[str, Any]:
    status = []
    for arm, case in resolve("facts"):
        a = json.loads((pc.CASES / case / "fact-judge.json").read_text(encoding="utf-8"))
        b = json.loads((pc.CASES / case / FILES["facts"]).read_text(encoding="utf-8"))
        for number, (x, y) in enumerate(zip(a["facts"], b["facts"], strict=True), start=1):
            if not x["byCode"]:
                status.append((arm, case, f"K{number}", x["status"], y["status"]))
    off = [f"{arm} {c[-4:]} {k}: {x} → {y}" for arm, c, k, x, y in status if x != y]
    return {"status": {"agree": len(status) - len(off), "of": len(status), "rate": round((len(status) - len(off)) / len(status), 4) if status else None, "off": off}}


def diag_wobble() -> dict[str, Any]:
    from p6_validity import TYPES, judged

    out: dict[str, Any] = {}
    rows = []
    for arm, case in resolve("diag"):
        a = json.loads((pc.CASES / case / "diag-v2.json").read_text(encoding="utf-8"))
        b = json.loads((pc.CASES / case / FILES["diag"]).read_text(encoding="utf-8"))
        for call in ("evidence", "process"):
            given = {u["unit"]: u for u in a[call]["units"]}
            for unit, u in given.items():
                x, y = a[call]["verdicts"].get(unit), b[call]["verdicts"].get(unit)
                if judged(x) and judged(y):
                    rows.append((arm, case, u, x, y))
    for name, (kind, yes) in TYPES.items():
        pairs = [(yes(x, u), yes(y, u)) for _, _, u, x, y in rows if u["kind"] == kind]
        pairs = [(p, q) for p, q in pairs if p is not None and q is not None]
        out[name] = {"agree": sum(1 for p, q in pairs if p == q), "of": len(pairs), "first": sum(1 for p, _ in pairs if p), "second": sum(1 for _, q in pairs if q)}
    out["f3.main"] = dict(Counter(f"{x.get('main')}→{y.get('main')}" for _, _, u, x, y in rows if u["kind"] == "f3"))
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=["sample", "cases", "wobble"])
    parser.add_argument("kind", nargs="?", choices=list(FILES))
    args = parser.parse_args(ARGV)
    if args.step == "sample":
        return sample()
    if args.step == "cases":
        print(" ".join(f"--case {case}" for _, case in resolve(args.kind)))
        return 0
    result = {"issues": issues_wobble(), "facts": facts_wobble(), "diag": diag_wobble()}
    (VAL / "rejudge-wobble.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    i = result["issues"]
    print(f"쟁점: 제기 {i['raised']['agree']}/{i['raised']['of']} · 검색 {i['searched']['agree']}/{i['searched']['of']} · 판단 {i['judgment']['agree']}/{i['judgment']['of']} · 제기율 s {i['raisedRate_s']}")
    print(f"사실: 상태 {result['facts']['status']['agree']}/{result['facts']['status']['of']}")
    for name, r in result["diag"].items():
        if name != "f3.main":
            print(f"diag-v2 {name}: {r['agree']}/{r['of']} (양성 {r['first']} → {r['second']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
