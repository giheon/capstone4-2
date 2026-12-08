"""Pool stay.py results per source and floor into one table (stage 1, evidence ②).

Reads experiments/grouping/stage1/stay/<source>/sweep/*.json (one row per setting per video) and writes
experiments/grouping/stage1/stay/<source>/summary.json, one row per (at-rest limit, floor):
merges, checked, wrong (by kind and origin), unknown, 95 % upper bound (binomial and per-video resampled, the larger),
strict resolution, groups per split object before -> after, wrong pairs before -> after, person-VLM first-six repeats
and distinct people before -> after, what happened to handovers between fragments of one object (missed chances) and
of different objects, and the least likeness and speed of every right and wrong merge's evidence.

    uv run python experiments/grouping/scripts/stay_summary.py public synthetic registered
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import metrics  # noqa: E402

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())
STAY = ROOT / "experiments/grouping/stage1/stay"


def row(results: list[dict]) -> dict:
    per_video = {r["video"]: (r["wrong_merge_rate"]["wrong"], r["wrong_merge_rate"]["checked"]) for r in results}
    wrong, checked = sum(w for w, _ in per_video.values()), sum(n for _, n in per_video.values())
    total = lambda key: sum(r["wrong_merge_rate"][key] for r in results)  # noqa: E731
    pooled = lambda key: sum(r["split_errors"].get(key, 0) for r in results)  # noqa: E731
    split = [r["resolution"] for r in results]
    likeness = {"right": [], "wrong": [], "unknown": []}
    for r in results:
        for merge in r["merges"]:
            likeness[merge["verdict"].split(":")[0]].append((merge.get("least"), merge.get("speed")))
    upper = max(metrics.binomial_upper(wrong, checked), metrics.resampled_upper(per_video)) if checked else None
    return {
        "videos": len(results), "merges": total("merges"), "checked": checked, "wrong": wrong,
        "wrong_evidence": total("wrong_evidence"), "wrong_mixed": total("wrong_mixed"),
        "wrong_from_grouping": pooled("wrong_grouping"), "wrong_inherited": pooled("wrong_inherited"),
        "unknown": total("unknown"), "observed": round(wrong / checked, 4) if checked else None,
        "upper95": round(upper, 4) if upper is not None else None,
        "by_video": {v: {"wrong": w, "checked": n} for v, (w, n) in sorted(per_video.items()) if n},
        "split_objects": sum(s["split_before"] for s in split), "resolved": sum(s["resolved"] for s in split),
        "groups_of_split_objects": [sum(s["groups_of_split_objects"][0] for s in split), sum(s["groups_of_split_objects"][1] for s in split)],
        "groups": [sum(r["groups"][0] for r in results), sum(r["groups"][1] for r in results)],
        "wrong_pairs": [sum(r["before"]["wrong_pairs"] for r in results), sum(r["after"]["wrong_pairs"] for r in results)],
        "first_six_repeats": [sum(r["described_before"]["repeats"] for r in results), sum(r["described_after"]["repeats"] for r in results)],
        "first_six_distinct": [sum(r["described_before"]["distinct"] for r in results), sum(r["described_after"]["distinct"] for r in results)],
        "same_object_handovers": dict(sum((Counter(r.get("same_object_handovers", {})) for r in results), Counter())),
        "different_object_handovers": dict(sum((Counter(r.get("different_object_handovers", {})) for r in results), Counter())),
        "evidence_least_and_speed": {k: sorted(v, key=lambda x: (x[0] is None, x)) for k, v in likeness.items() if v},
        "seconds": round(sum(r["seconds"] for r in results), 1),
        "peak_rss_gb": max(r.get("peak_rss_gb", 0) for r in results),
    }


def summarise(source: str) -> dict:
    """`source` is public / synthetic / registered, or <folder>/<source> for another picture comparison
    (e.g. stay-dinov2-base/public). One row per (rest, floor) setting, pooled over the videos."""
    base = STAY / source if "/" not in source else STAY.parent / source
    by_setting: dict[str, list[dict]] = {}
    for path in sorted((base / "sweep").glob("*.json")):
        for result in json.loads(path.read_text()):
            rest = "inf" if result["rest"] is None else f"{result['rest']:.2f}"
            by_setting.setdefault(f"rest {rest} floor {result['floor']:.2f}", []).append(result)
    table = {setting: row(results) for setting, results in by_setting.items()}
    (base / "summary.json").write_text(json.dumps(table, ensure_ascii=False, indent=1) + "\n")
    return table

if __name__ == "__main__":
    for name in sys.argv[1:]:
        for setting, r in summarise(name).items():
            print(name, setting, f"merges {r['merges']} checked {r['checked']} wrong {r['wrong']} (grouping {r['wrong_from_grouping']}) unknown {r['unknown']}",
                  f"upper {r['upper95']} resolved {r['resolved']}/{r['split_objects']} groups/split {r['groups_of_split_objects']}",
                  f"wrong pairs {r['wrong_pairs']} repeats {r['first_six_repeats']} distinct {r['first_six_distinct']}")
