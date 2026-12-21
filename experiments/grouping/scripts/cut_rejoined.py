"""Does the existing grouping put back together what the v3 tracker cut on purpose? (stage 1, diagnosis only)

For every pair of tracks the v3 tracker cut on purpose (`causes.sibling`: one chain cut right after the other, same
kind, same shot, gap <= MAX_GAP_S), whether the stored person grouping (before any consolidation) holds both in one
group, which step could have done it (face similarity for faces, `same_body` handover for bodies), and whether the
two tracks are the same object by the truth (registered: gold one-to-one matches; public: the dataset's identities).

Reads only stored outputs: frozen v3 groups of the registered videos and the MOT17 calibration captures. Held-out
captures are not read.

    uv run python experiments/grouping/scripts/cut_rejoined.py
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())
sys.path.insert(0, str(Path(__file__).parent))

import causes  # noqa: E402
from privframe.core.video.analysis.person import identity  # noqa: E402

OUT = ROOT / "experiments/grouping/stage1/cut-rejoined.json"
REGISTERED = ("R01", "R02", "R03", "R04", "S01", "S02", "S04", "S05")


def study(name: str, source) -> dict:
    _, tracks, saved, (truth, _, _) = source(name)
    group_of = {t: g["id"] for g in saved["persons"] for t in g["face_tracks"] + g["body_tracks"]}
    by_id = {t.id: t for t in tracks}
    rows = []
    for a in tracks:
        for b in tracks:
            if a.id == b.id or not causes.sibling(a, b):
                continue
            together = group_of.get(a.id) is not None and group_of.get(a.id) == group_of.get(b.id)
            same = None if truth.get(a.id) is None or truth.get(b.id) is None else truth[a.id] == truth[b.id]
            rows.append({
                "kind": a.kind, "tracks": [a.id, b.id], "gap_s": round(b.points[0].t - a.points[-1].t, 3),
                "one_group": together, "same_object": same,
                "same_body_rule": a.kind == "person" and identity.same_body(by_id[a.id], by_id[b.id]),
            })
    count = Counter((r["kind"], "one group" if r["one_group"] else "apart",
                     {True: "same", False: "different", None: "unknown"}[r["same_object"]]) for r in rows)
    return {"video": name, "pairs": len(rows), "count": {" / ".join(k): n for k, n in sorted(count.items())}, "rows": rows}


def main() -> None:
    results = [study(n, causes.registered) for n in REGISTERED]
    results += [study(n, causes.public) for n in causes.CALIBRATION]
    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=1) + "\n")
    total: Counter = Counter()
    for r in results:
        total.update(r["count"])
        print(r["video"], r["pairs"], r["count"])
    print("all", dict(sorted(total.items())))


if __name__ == "__main__":
    main()
