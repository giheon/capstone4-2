"""The service candidates of README §19 against the experiment copies they came from, on the 11 videos (MOT17
calibration 02/05/10/13 and the registered videos):
  sface-canvas-fit-veto-v1               == mixing_fix.py's V1a (groups and identity questions)
  sface-canvas-fit-veto-consolidated-v1  == stay.py --features fit --grouping v1a at its chosen setting (rest 0.20,
                                            floor 0.60): the V1a groups joined by the merges stay-fit-v1a recorded
The service runs its own path (its own face features, its own frame reading); the copies get the fit features.
Held-out is not read. Vectors stay in memory; only track ids and counts are written.

    uv run python experiments/grouping/scripts/veto_parity.py [S01 ...]   # result in stage1/mixing/service-parity.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import causes  # noqa: E402
import mixing  # noqa: E402
import mixing_fix  # noqa: E402
from face_canvas import chosen  # noqa: E402
from privframe.core.video.analysis.person import identity  # noqa: E402

STAY = causes.ROOT / "experiments/grouping/stage1/stay-fit-v1a"
SETTING = Path("rest-0.20/floor-0.60")
VETO, BOTH = "sface-canvas-fit-veto-v1", "sface-canvas-fit-veto-consolidated-v1"
OUT = mixing.OUT / "service-parity.json"


def grouping(asset, tracks, profile, features=None):
    """Groups and identity questions (as pairs of groups); with `features` the face step is skipped."""
    embed = None if features is None else (lambda _asset, faces: {t.id: features[t.id] for t in faces if t.id in features})
    persons, questions = identity.group_identities(asset, tracks, profile, embed=embed)
    by_id = {p.id: frozenset(p.face_tracks + p.body_tracks) for p in persons}
    return set(by_id.values()), {frozenset((by_id[q.a], by_id[q.b])) for q in questions}


def joined(before: set[frozenset[str]], merges: list[dict]) -> set[frozenset[str]]:
    """`before` with each recorded merge applied (a merge names tracks of the two groups it joined)."""
    out = [set(g) for g in before]
    for merge in merges:
        a = next(g for g in out if merge["a"][0] in g)
        b = next(g for g in out if merge["b"][0] in g)
        if a is not b:
            a |= b
            out = [g for g in out if g is not b]
    return {frozenset(g) for g in out}


def difference(x: set[frozenset[str]], y: set[frozenset[str]]) -> dict:
    return {"only_service": sorted(sorted(g) for g in x - y), "only_copy": sorted(sorted(g) for g in y - x)}


def check(name: str) -> dict:
    source = mixing.load(name)
    faces = [t for t in source.tracks if t.kind == "face"]
    features = identity.embed_faces(source.asset, faces, chosen(mixing.FIT)) if faces else {}
    try:
        mixing_fix.use("anchor", False)
        copy_groups, copy_questions = grouping(source.asset, source.tracks, chosen(mixing.FIT), features)
    finally:
        mixing_fix.use(None, None)
        features.clear()
    veto_groups, veto_questions = grouping(source.asset, source.tracks, chosen(VETO))
    both_groups, _ = grouping(source.asset, source.tracks, chosen(BOTH))
    stored = json.loads((STAY / ("public" if name in causes.CALIBRATION else "registered") / SETTING / f"{name}.json").read_text())
    expected = joined(copy_groups, stored["merges"])
    return {
        "video": name,
        "veto": {"groups": len(veto_groups), "same_groups": veto_groups == copy_groups, "same_questions": veto_questions == copy_questions,
                 **({} if veto_groups == copy_groups else difference(veto_groups, copy_groups))},
        "consolidated": {"groups": len(both_groups), "stored_groups": stored["groups"], "same_groups": both_groups == expected,
                         "stored_before_matches_copy": stored["groups"][0] == len(copy_groups),
                         **({} if both_groups == expected else difference(both_groups, expected))},
    }


if __name__ == "__main__":
    rows = [check(name) for name in sys.argv[1:] or (*causes.CALIBRATION, *mixing.REGISTERED)]
    for row in rows:
        print(row["video"], {k: {x: v for x, v in row[k].items() if not x.startswith("only")} for k in ("veto", "consolidated")}, flush=True)
    OUT.write_text(json.dumps({"all_same": all(r["veto"]["same_groups"] and r["veto"]["same_questions"] and r["consolidated"]["same_groups"] for r in rows),
                               "videos": rows}, ensure_ascii=False, indent=1) + "\n")
