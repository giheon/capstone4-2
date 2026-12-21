"""Candidate changes to the grouping step against the mixed groups of README §19.2, measured against today's grouping
(fit feature `sface-canvas-fit-v1`, frozen v3 tracks, no consolidation). The choice rule is README §19.3 and was
written before these ran.
  V1a  `cluster_faces`' pre-merge (shared anchor body) does not join two groups holding a face pair below SPLIT_SIMILARITY
  V1b  a face pair below SPLIT_SIMILARITY is a cannot-link everywhere in `cluster_faces` (like two faces in one frame)
  V2   `_direct_owners` gives a body only to a group with a face anchored to it (`_body_anchors`' test)
  V1a+V2, V1b+V2
Each variant is a copy of the service function with one condition added; with the condition off the copy must give
the service's grouping exactly (checked on every video before the variants run).

Truth as in mixing.py / stay.py. Calibration (MOT17 02, 05, 10, 13) chooses; registered videos are diagnosis only.
Held-out is not read. Face vectors stay in memory; only counts are written.

    uv run python experiments/grouping/scripts/mixing_fix.py [S01 MOT17-02 ...]   # result in stage1/mixing/fix/
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))

import causes  # noqa: E402
import mixing  # noqa: E402
from face_canvas import chosen  # noqa: E402
from face_canvas_effect import grouped  # noqa: E402
from privframe.core.video.analysis.person import identity  # noqa: E402

OUT = mixing.OUT / "fix"
VARIANTS = {"now": (None, False), "V1a": ("anchor", False), "V1b": ("all", False), "V2": (None, True),
            "V1a+V2": ("anchor", True), "V1b+V2": ("all", True)}
SERVICE = (identity.cluster_faces, identity._direct_owners, identity._body_anchors)
_last_anchors: dict[str, set[str]] = {}


VETOED: list[tuple[list[str], list[str], float]] = []  # V1a: the pre-merges the veto stopped (both sides' faces, lowest similarity)


def cluster(ids, features, frames, *, anchors=None, apart=None, veto=None):
    """`identity.cluster_faces` with `veto`: None (as the service), "anchor" (V1a) or "all" (V1b)."""
    n = len(ids)
    anchors, apart = anchors or {}, apart or set()
    similarity = np.full((n, n), np.nan)
    blocked = np.zeros((n, n), dtype=bool)
    for i in range(n):
        for j in range(i + 1, n):
            if (frames[ids[i]] & frames[ids[j]]
                    or any(frozenset((a, b)) in apart for a in anchors.get(ids[i], ()) for b in anchors.get(ids[j], ()))):
                blocked[i, j] = blocked[j, i] = True
            elif ids[i] in features and ids[j] in features:
                value = float(np.clip(features[ids[i]] @ features[ids[j]], -1.0, 1.0))
                if veto == "all" and value < identity.SPLIT_SIMILARITY:
                    blocked[i, j] = blocked[j, i] = True
                else:
                    similarity[i, j] = similarity[j, i] = value
    total, count = np.nan_to_num(similarity), (~np.isnan(similarity)).astype(float)
    members = [[i] for i in range(n)]

    def merge(i: int, j: int) -> None:
        for table in (total, count):
            table[i] += table[j]
            table[:, i] += table[:, j]
        blocked[i] |= blocked[j]
        blocked[:, i] |= blocked[:, j]
        blocked[j] = blocked[:, j] = True
        members[i], members[j] = sorted(members[i] + members[j]), []

    def dissimilar(i: int, j: int) -> bool:
        return any(similarity[x, y] < identity.SPLIT_SIMILARITY for x in members[i] for y in members[j])  # nan compares False

    if anchors:
        for i, face in enumerate(ids):
            if not members[i] or face not in anchors:
                continue
            for j in range(i + 1, n):
                if members[j] and not blocked[i, j] and anchors[face].intersection(anchors.get(ids[j], ())):
                    if veto == "anchor" and dissimilar(i, j):
                        low = min(similarity[x, y] for x in members[i] for y in members[j] if not np.isnan(similarity[x, y]))
                        VETOED.append(([ids[m] for m in members[i]], [ids[m] for m in members[j]], round(float(low), 3)))
                        continue
                    merge(i, j)

    def links() -> np.ndarray:
        value = np.full((n, n), -np.inf)
        usable = (count > 0) & ~blocked
        value[usable] = total[usable] / count[usable]
        value[np.tril_indices(n)] = -np.inf
        return value

    while n > 1:
        value = links()
        i, j = divmod(int(np.argmax(value)), n)
        if value[i, j] < identity.MERGE_SIMILARITY:
            break
        merge(i, j)
    live = [i for i in range(n) if members[i]]
    value = links() if n > 1 else np.zeros((n, n))
    uncertain = []
    for a, i in enumerate(live):
        for b, j in enumerate(live[a + 1 :], a + 1):
            if value[i, j] >= identity.SPLIT_SIMILARITY:
                known = [(similarity[x, y], -x, -y) for x in members[i] for y in members[j] if not np.isnan(similarity[x, y])]
                _, x, y = max(known)
                uncertain.append((a, b, float(value[i, j]), ids[-x], ids[-y]))
    return [[ids[m] for m in members[i]] for i in live], uncertain


def owners(groups, votes, apart, *, anchored=False):
    """`identity._direct_owners`; with `anchored` (V2) a body goes only to a group holding a face anchored to it."""
    support = defaultdict(Counter)
    for group, face_ids in enumerate(groups):
        for face in face_ids:
            for body, n in votes.get(face, {}).items():
                support[body][group] += n
    edges = []
    for body, counts in support.items():
        group, count = counts.most_common(1)[0]
        if count >= 2 and count > 0.5 * counts.total():
            if anchored and not any(body in _last_anchors.get(face, ()) for face in groups[group]):
                continue
            edges.append((-count, body, group))
    result = {}
    for _, body, group in sorted(edges):
        if not any(g == group and frozenset((other, body)) in apart for other, g in result.items()):
            result[body] = group
    return result


def body_anchors(*args, **kwargs):
    anchors, apart, votes = SERVICE[2](*args, **kwargs)
    _last_anchors.clear()
    _last_anchors.update(anchors)
    return anchors, apart, votes


def use(veto: str | None, anchored: bool | None) -> None:
    """Point the grouping step at the copies (or, with `anchored` None, back at the service's own functions)."""
    if anchored is None:
        identity.cluster_faces, identity._direct_owners, identity._body_anchors = SERVICE
        return
    # the service's own `veto` (its candidate option anchor_veto, added after these ran) is replaced by the variant's
    identity.cluster_faces = lambda *a, **k: cluster(*a, **{x: v for x, v in k.items() if x != "veto"}, veto=veto)
    identity._direct_owners = lambda *a, **k: owners(*a, **k, anchored=anchored)
    identity._body_anchors = body_anchors


def vetoed(a: list[str], b: list[str], low: float, truth: dict) -> dict:
    """One stopped pre-merge: 'prevented' when the two sides show different people, 'lost' when one person, else unknown."""
    left, right = ({truth[t] for t in side if truth.get(t) is not None} for side in (a, b))
    kind = "unknown" if not left or not right else "lost" if left == right and len(left) == 1 else "prevented" if not left & right else "mixed side"
    return {"a": a, "b": b, "lowest_similarity": low, "who": [sorted(left), sorted(right)], "kind": kind}


def study(name: str) -> dict:
    source = mixing.load(name)
    profile = chosen(mixing.FIT)
    faces = [t for t in source.tracks if t.kind == "face"]
    features = identity.embed_faces(source.asset, faces, profile) if faces else {}
    out: dict = {"video": name, "feature": mixing.FIT}
    try:
        use(None, None)
        service = grouped(source.asset, source.tracks, profile, features, source.truth)
        use(None, False)
        copy = grouped(source.asset, source.tracks, profile, features, source.truth)
        assert set(copy["groups"]) == set(service["groups"]) and copy["questions"] == service["questions"], "copy differs from the service"
        for label, (veto, anchored) in VARIANTS.items():
            use(veto, anchored)
            VETOED.clear()
            result = grouped(source.asset, source.tracks, profile, features, source.truth)
            out[label] = {k: v for k, v in result.items() if k != "groups"}
            if label == "V1a":
                out["V1a"]["vetoed"] = [vetoed(a, b, low, source.truth) for a, b, low in VETOED]
                out["V1a"]["vetoed_kinds"] = dict(Counter(v["kind"] for v in out["V1a"]["vetoed"]))
    finally:
        use(None, None)
        features.clear()
    return out


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name in sys.argv[1:] or (*causes.CALIBRATION, *mixing.REGISTERED):
        result = study(name)
        (OUT / f"{name}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
        print(name, {v: (result[v]["state"]["wrong_pairs"], result[v]["right_pairs"], result[v]["questions"]) for v in VARIANTS}, flush=True)
