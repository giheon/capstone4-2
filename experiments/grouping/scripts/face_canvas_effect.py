"""Stage 1 follow-up (README §18): does the fixed landmark canvas (pad, sface-canvas-v1) cost person recognition?
The face tracks that keep a feature with sface but lose it with pad: what did their feature do in the grouping
(pairs of one real person it joined, pairs of two it joined)? And the grouping as a whole: right pairs (same real
person, same group), wrong pairs, split persons, the identity questions (about one real person or two), and the
first six person slots the person VLM is given (repeats, distinct persons).

sface is run twice (a second pass after one landmark call on a crop of another size) because its features depend on
what YuNet saw before; pad once (it does not). Registered videos and MOT17 calibration only; held-out is not read.
Vectors stay in memory; only counts are written.

    uv run python experiments/grouping/scripts/face_canvas_effect.py [R01 MOT17-02 ...]   # result in stage1/canvas/effect/
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from itertools import combinations
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import causes  # noqa: E402
import metrics  # noqa: E402
from face_canvas import REGISTERED, chosen, disturb  # noqa: E402
from privframe.core.video.analysis.person import identity  # noqa: E402

OUT = causes.ROOT / "experiments/grouping/stage1/canvas/effect"  # run 1 (sface, pad) is kept in effect/run1-pad/
RUNS = (("sface-a", "sface"), ("sface-b", "sface"), ("pad", "sface-canvas-v1"), ("fit", "sface-canvas-fit-v1"), ("fit-b", "sface-canvas-fit-v1"))


def owner(group, truth) -> str | None:
    votes = Counter(truth[t] for t in group if truth.get(t) is not None)
    return min(votes, key=lambda k: (-votes[k], k)) if votes else None


def pairs_of(track: str, group, truth) -> tuple[int, int]:
    """(same real person, another real person) among the labelled tracks grouped with `track`."""
    if truth.get(track) is None:
        return 0, 0
    others = [truth[t] for t in group if t != track and truth.get(t) is not None]
    return sum(o == truth[track] for o in others), sum(o != truth[track] for o in others)


def grouped(asset, tracks, profile, features, truth) -> dict:
    embed = lambda _asset, fs: {t.id: features[t.id] for t in fs if t.id in features}  # noqa: E731
    persons, questions = identity.group_identities(asset, tracks, profile, embed=embed)
    persons = sorted(persons, key=lambda p: -p.prominence)
    groups = [frozenset(p.face_tracks + p.body_tracks) for p in persons]
    by_id = {p.id: g for p, g in zip(persons, groups, strict=True)}
    kinds = Counter()
    for q in questions:
        a, b = owner(by_id[q.a], truth), owner(by_id[q.b], truth)
        kinds["unknown" if a is None or b is None else "one_person" if a == b else "two_people"] += 1
    right = sum(1 for g in groups for x, y in combinations(sorted(t for t in g if truth.get(t) is not None), 2) if truth[x] == truth[y])
    return {"groups": groups, "state": metrics.state(groups, truth), "right_pairs": right, "questions": len(questions),
            "question_kinds": dict(kinds), "described": metrics.described(groups, truth)}


def study(name: str) -> dict:
    source = causes.registered if name in REGISTERED else causes.public
    asset, tracks, _, (truth, _, _) = source(name)
    faces = [t for t in tracks if t.kind == "face"]
    out: dict = {"video": name, "face_tracks": len(faces)}
    features, results = {}, {}
    for index, (label, candidate) in enumerate(RUNS):
        profile = chosen(candidate)
        if label in ("sface-b", "fit-b"):
            disturb(profile, 7)
        features[label] = identity.embed_faces(asset, faces, profile) if faces else {}
        results[label] = grouped(asset, tracks, profile, features[label], truth)
    for label, result in results.items():
        out[label] = {"with_feature": len(features[label]), **{k: v for k, v in result.items() if k != "groups"}}
    out["fit_repeat_differs"] = sorted(t for t in set(features["fit"]) | set(features["fit-b"]) if t not in features["fit"] or t not in features["fit-b"]
                                       or float(abs(features["fit"][t] - features["fit-b"][t]).max()) > 1e-6)
    for base, canvas in (("sface-a", "pad"), ("sface-b", "pad"), ("sface-a", "fit")):
        lost = sorted(set(features[base]) - set(features[canvas]))
        before = {t: next(g for g in results[base]["groups"] if t in g) for t in lost}
        after = {t: next(g for g in results[canvas]["groups"] if t in g) for t in lost}
        out[f"lost_{canvas}_vs_{base}"] = {
            "tracks": len(lost), "labelled": sum(truth.get(t) is not None for t in lost),
            "pairs_with_feature": [sum(pairs_of(t, before[t], truth)[i] for t in lost) for i in (0, 1)],
            "pairs_without_feature": [sum(pairs_of(t, after[t], truth)[i] for t in lost) for i in (0, 1)],
        }
        out[f"gained_{canvas}_vs_{base}"] = len(set(features[canvas]) - set(features[base]))
    for store in features.values():
        store.clear()
    return out


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name in sys.argv[1:] or (*REGISTERED, *causes.CALIBRATION):
        result = study(name)
        (OUT / f"{name}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
        print(name, {r: (result[r]["with_feature"], result[r]["right_pairs"], result[r]["state"]["wrong_pairs"], result[r]["questions"]) for r, _ in RUNS},
              "fit repeat", len(result["fit_repeat_differs"]), flush=True)
