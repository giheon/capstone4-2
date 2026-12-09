"""Design 38 §6.2 V2/V3: the runs judged again (judge wobble) and the runs I label blind, fixed before any of them is read.

V3 (issues): the 24 base runs of turn 1 (4 items x 6 arms).
V2 (facts): 4 runs per arm drawn with seed 38 from the arm's 24 runs (any item, variant, turn); the first 2 of each draw
are also labelled by hand on sheets that hide the arm (12 runs).
Writes 38-records/measurement/validation/sample.json.

Usage (repository root): python3 experiments/privframe-rag-v1/analyst-m3/scripts/v2_sample.py
"""
from __future__ import annotations

import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
RUNS = ROOT / "data" / "evalruns" / "privframe-rag-v1" / "runs"
OUT = Path(__file__).resolve().parent.parent / "38-records" / "measurement" / "validation" / "sample.json"
ARMS = ["m3-m2a", "m3-p1", "m3-p2", "m3-p3", "m3-p4", "m3-p5"]
SEED = 38


def main() -> int:
    rng = random.Random(SEED)
    v3, v2, label = [], [], []
    for arm in ARMS:
        rows = [json.loads(line) for line in (RUNS / f"{arm}.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        rows.sort(key=lambda r: (r["item"], r["variant"] or "", r["turn"]))  # the file order is the finishing order
        v3 += [r["case"] for r in rows if r["turn"] == 1 and r["variant"] is None]
        drawn = rng.sample(rows, 4)
        v2 += [r["case"] for r in drawn]
        label += [r["case"] for r in drawn[:2]]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"seed": SEED, "v3_issue_rejudge": v3, "v2_fact_rejudge": v2, "v2_blind_labels": label}, indent=1), encoding="utf-8")
    print(f"V3 {len(v3)} · V2 {len(v2)} · 라벨 {len(label)} → {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
