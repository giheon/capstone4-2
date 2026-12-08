"""Stage 1 follow-up (README §17): the face feature with the fixed landmark canvas (candidate sface-canvas-v1) against
the face feature as it is (sface), on the frozen v3 tracks of the registered videos and the MOT17 calibration captures.

Per video and candidate:
  - repeat: the features are computed twice, with a landmark call on a crop of another size in between. Tracks whose
    vector differs between the two passes (or that have a vector in one pass only).
  - similarity: cosine similarity of the face tracks of one real person (same) and of two (different), from the
    truth labels; counted against the grouping thresholds (MERGE_SIMILARITY 0.50, SPLIT_SIMILARITY 0.30).
  - groups: the service's grouping step with those features, scored with the truth (metrics.state).
Held-out sequences are not read. Vectors stay in memory and only aggregates are written.

    uv run python experiments/grouping/scripts/face_canvas.py [R01 MOT17-02 ...]      # result in stage1/canvas/
"""

from __future__ import annotations

import json
import resource
import sys
import time
from itertools import combinations
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))

import causes  # noqa: E402
import metrics  # noqa: E402
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve  # noqa: E402
from privframe.core.video.analysis.person import identity  # noqa: E402
from privframe.core.video.models import landmark_detector  # noqa: E402

OUT = causes.ROOT / "experiments/grouping/stage1/canvas"
REGISTERED = ("R01", "R02", "R03", "R04", "S01", "S02", "S04", "S05")
CANDIDATES = ("sface", "sface-canvas-v1", "sface-canvas-fill-v1")


def chosen(face_embedding: str):
    path = causes.ROOT / "configs/pipeline"
    return resolve(load_catalog(path), load_profile(path, causes.PROFILE), {"perception.face_embedding": face_embedding})


def disturb(profile, seed: int) -> None:
    """One landmark call on a crop of another size, as an unrelated face before the next one would be."""
    rng = np.random.default_rng(seed)
    landmark_detector(profile).rows(rng.integers(0, 255, (int(rng.integers(20, 200)), int(rng.integers(20, 200)), 3), dtype=np.uint8), 0.5)


def similarity(features: dict[str, np.ndarray], truth: dict[str, str]) -> dict:
    same, other = [], []
    for a, b in combinations(sorted(t for t in features if truth.get(t) is not None), 2):
        (same if truth[a] == truth[b] else other).append(float(features[a] @ features[b]))
    summary = lambda xs: {"pairs": len(xs), "mean": round(float(np.mean(xs)), 4) if xs else None}  # noqa: E731
    return {
        "same": {**summary(same), "below_merge": sum(x < identity.MERGE_SIMILARITY for x in same), "below_split": sum(x < identity.SPLIT_SIMILARITY for x in same)},
        "different": {**summary(other), "at_or_above_merge": sum(x >= identity.MERGE_SIMILARITY for x in other),
                      "at_or_above_split": sum(x >= identity.SPLIT_SIMILARITY for x in other)},
    }


def study(name: str) -> dict:
    source = causes.registered if name in REGISTERED else causes.public
    asset, tracks, _, (truth, _, _) = source(name)
    faces = [t for t in tracks if t.kind == "face"]
    out: dict = {"video": name, "face_tracks": len(faces), "labelled_face_tracks": sum(1 for t in faces if truth.get(t.id) is not None)}
    for index, candidate in enumerate(CANDIDATES):
        profile = chosen(candidate)
        tick = time.perf_counter()
        first = identity.embed_faces(asset, faces, profile) if faces else {}
        seconds = time.perf_counter() - tick
        disturb(profile, index)
        second = identity.embed_faces(asset, faces, profile) if faces else {}
        differ = sorted(t for t in set(first) | set(second) if t not in first or t not in second or float(np.max(np.abs(first[t] - second[t]))) > 1e-6)
        embed = lambda _asset, fs, features=first: {t.id: features[t.id] for t in fs if t.id in features}  # noqa: E731
        persons, questions = identity.group_identities(asset, tracks, profile, embed=embed)
        groups = [frozenset(p.face_tracks + p.body_tracks) for p in persons]
        out[candidate] = {
            "with_feature": len(first), "repeat_differs": len(differ), "repeat_differs_tracks": differ,
            "similarity": similarity(first, truth), "groups": metrics.state(groups, truth), "questions": len(questions),
            "partition": sorted(sorted(g) for g in groups), "embed_seconds": round(seconds, 2),
        }
        first.clear()
        second.clear()
    base = set(map(tuple, out["sface"]["partition"]))
    for candidate in CANDIDATES[1:]:
        other = set(map(tuple, out[candidate].pop("partition")))
        out[candidate]["groups_changed_from_sface"] = {"only_sface": len(base - other), "only_this": len(other - base)}
    out["sface"].pop("partition")
    out["peak_rss_gb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e9, 2)
    return out


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name in sys.argv[1:] or (*REGISTERED, *causes.CALIBRATION):
        result = study(name)
        (OUT / f"{name}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
        print(name, {c: (result[c]["repeat_differs"], result[c]["groups"]["wrong_pairs"], result[c]["groups"]["split_objects"]) for c in CANDIDATES},
              flush=True)
