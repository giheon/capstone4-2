"""Choose evidence ②'s at-rest limit and picture floor on calibration data only (plan §8, §8.1 rule 3, §9.3 item 3).

Calibration = synthetic people clips + MOT17 calibration videos, pooled (stay_summary.py rows). Registered videos are
never read here.

Rule, fixed before looking at registered results:
  1. a setting is safe when it has 0 wrong merges, and so does its loosest neighbour within 20 % (at-rest limit
     x 1.2, floor x 0.8, rounded outwards to the grid), so the choice does not sit on an edge;
  2. among safe settings, the most strictly resolved objects; then the most right merges; then the stricter
     setting (lower at-rest limit, higher floor).
Prints every setting's pooled numbers and writes experiments/grouping/stage1/stay/<folder>/choice.json.

    uv run python experiments/grouping/scripts/choose.py [stay | stay-dinov2-base | stay-dinov3-base]
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())
STAGE = ROOT / "experiments/grouping/stage1"
SOURCES = ("synthetic", "public")


def parse(setting: str) -> tuple[float, float]:
    _, rest, _, floor = setting.split()
    return (math.inf if rest == "inf" else float(rest)), float(floor)


def main(folder: str = "stay") -> dict:
    tables = {s: json.loads((STAGE / folder / s / "summary.json").read_text()) for s in SOURCES}
    settings = sorted(set.intersection(*(set(t) for t in tables.values())), key=parse)
    pooled = {}
    for setting in settings:
        rows = [tables[s][setting] for s in SOURCES]
        pooled[setting] = {
            "wrong": sum(r["wrong"] for r in rows), "checked": sum(r["checked"] for r in rows), "unknown": sum(r["unknown"] for r in rows),
            "right": sum(r["checked"] - r["wrong"] for r in rows), "resolved": sum(r["resolved"] for r in rows),
            "split_objects": sum(r["split_objects"] for r in rows), "wrong_pairs_added": sum(r["wrong_pairs"][1] - r["wrong_pairs"][0] for r in rows),
            "by_source": {s: {k: tables[s][setting][k] for k in ("merges", "checked", "wrong", "unknown", "resolved", "split_objects")} for s in SOURCES},
        }
    rests = sorted({parse(s)[0] for s in settings})
    floors = sorted({parse(s)[1] for s in settings})

    def name(rest: float, floor: float) -> str:
        return f"rest {'inf' if math.isinf(rest) else f'{rest:.2f}'} floor {floor:.2f}"

    def loosest(rest: float, floor: float) -> str:
        looser_rest = next((r for r in rests if r >= rest * 1.2 - 1e-9), rests[-1]) if not math.isinf(rest) else rest
        looser_floor = max((f for f in floors if f <= floor * 0.8 + 1e-9), default=floors[0])
        return name(looser_rest, looser_floor)

    safe = [s for s in settings if pooled[s]["wrong"] == 0 and pooled[loosest(*parse(s))]["wrong"] == 0]
    ranked = sorted(safe, key=lambda s: (-pooled[s]["resolved"], -pooled[s]["right"], parse(s)[0], -parse(s)[1]))
    choice = {"folder": folder, "rule": __doc__.split("Rule, fixed before looking at registered results:")[1].split("Prints")[0].strip(),
              "chosen": ranked[0] if ranked else None, "safe": ranked, "settings": pooled}
    (STAGE / folder / "choice.json").write_text(json.dumps(choice, ensure_ascii=False, indent=1) + "\n")
    for s in settings:
        p = pooled[s]
        print(f"{s:28s} wrong {p['wrong']:2d}/{p['checked']:3d} unknown {p['unknown']:2d} resolved {p['resolved']:2d}/{p['split_objects']}",
              "safe" if s in safe else "", "<- chosen" if s == choice["chosen"] else "")
    return choice


if __name__ == "__main__":
    main(*sys.argv[1:])
