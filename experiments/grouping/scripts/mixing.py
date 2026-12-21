"""Where do mixed person groups come from? (stage 1 follow-up before deciding how to handle S01, README §19)

The service's grouping step (`identity.group_identities`, local trackers, fit feature `sface-canvas-fit-v1`, frozen v3
tracks, no consolidation) joins tracks in four places, in this order:
  anchor      `cluster_faces` pre-merge: two faces each seen repeatedly at the head of one body (`_body_anchors`)
  similarity  `cluster_faces` average-link merge: mean face similarity of two groups >= MERGE_SIMILARITY
  owner       `_direct_owners`: a body given to the face group seen most at its head
  join        `join_bodies`: a body the tracker cut in two (`same_body`) taking the owner of its other piece
This replays those joins on a union-find (checked against the service's own result) and records, for every two real
people that end up in one group, the join that first put them together. Every wrong pair (two tracks of different
real people in one group) is attributed to that join. For each such link it also keeps what the group itself could
have told: the face similarities between the two people's tracks, whether a track that made the link is itself mixed
(its matched boxes show more than one person), and for owner/join links how the body was voted or joined.

Calibration (MOT17 02, 05, 10, 13) and the registered videos (diagnosis only: no number is chosen on them). Held-out
sequences are not read. Face vectors stay in memory; only counts and similarity values are written.

    uv run python experiments/grouping/scripts/mixing.py [S01 MOT17-02 ...]   # result in stage1/mixing/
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
import stay  # noqa: E402
from face_canvas import chosen  # noqa: E402
from privframe.core.video.analysis.person import identity  # noqa: E402
from privframe.core.video.tracking.common import PART_TRACKER  # noqa: E402

OUT = causes.ROOT / "experiments/grouping/stage1/mixing"
REGISTERED = ("R01", "R02", "R03", "S01", "S02", "S04", "S05")  # R04 has no person
FIT = "sface-canvas-fit-v1"
MIXED_TRACK = 0.8  # a track whose main person holds less than this share of its matched boxes is "mixed" (stage 0)


def load(name: str):
    stay._similarities = lambda asset, tracks, persons: ({}, persons)  # truth and tracks only; features are made below
    return stay.registered(name) if name in REGISTERED else stay.public(name)


def share(votes: dict[str, int]) -> float | None:
    return round(max(votes.values()) / sum(votes.values()), 3) if votes else None


class Sets:
    """Union-find over tracks that remembers, per set, which real people it holds and the join that first linked each
    two of them."""

    def __init__(self, ids: list[str], truth: dict[str, str | None]) -> None:
        self.parent = {i: i for i in ids}
        self.people = {i: ({truth[i]} if truth.get(i) is not None else set()) for i in ids}
        self.links: dict[str, dict[frozenset[str], dict]] = {i: {} for i in ids}

    def root(self, i: str) -> str:
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def join(self, a: str, b: str, event: dict) -> None:
        ra, rb = self.root(a), self.root(b)
        if ra == rb:
            return
        links = {**self.links[ra], **self.links[rb]}
        for x in self.people[ra]:
            for y in self.people[rb]:
                pair = frozenset((x, y))
                if x != y and pair not in links:
                    links[pair] = {**event, "tracks": [a, b]}
        self.parent[rb] = ra
        self.people[ra] |= self.people.pop(rb)
        self.links[ra] = links
        del self.links[rb]

    def groups(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for i in self.parent:
            out.setdefault(self.root(i), []).append(i)
        return out


def replay(asset, tracks, profile, features, truth, votes) -> dict:
    faces = [t for t in tracks if t.kind == "face"]
    bodies = [t for t in tracks if t.kind == "person"]
    by_id = {t.id: t for t in tracks}
    part = profile.part("perception.tracker").candidate.id == PART_TRACKER
    anchors, apart, face_votes = identity._body_anchors(faces, bodies, part_context=part)
    ids = [t.id for t in faces]
    seen = {t.id: {p.f for p in t.points if p.score > 0} for t in faces}
    merge = identity.MERGE_SIMILARITY
    identity.MERGE_SIMILARITY = float("inf")  # only the pre-merge (shared anchor body) runs
    try:
        pre, _ = identity.cluster_faces(ids, features, seen, anchors=anchors, apart=apart)
    finally:
        identity.MERGE_SIMILARITY = merge
    groups, _ = identity.cluster_faces(ids, features, seen, anchors=anchors, apart=apart)
    direct = identity._direct_owners(groups, face_votes, apart)
    owner = dict(direct)
    joined = identity.join_bodies(bodies, owner, apart=apart)
    sets = Sets([t.id for t in faces + bodies], truth)
    mixed = lambda t: (share(votes.get(t, {})) or 1.0) < MIXED_TRACK  # noqa: E731

    for members in pre:  # anchor: in cluster_faces' order, a face joins each later face it shares an anchor body with
        for x, y in combinations(members, 2):
            shared = sorted(anchors.get(x, set()) & anchors.get(y, set()))
            if shared:
                sets.join(x, y, {"by": "anchor", "bodies": [{"id": b, "who": truth.get(b), "share": share(votes.get(b, {}))} for b in shared]})
        for x in members[1:]:  # chained through a third face: still the pre-merge
            sets.join(members[0], x, {"by": "anchor", "bodies": "chain"})
    part_of = {face: n for n, members in enumerate(pre) for face in members}
    for members in groups:  # similarity: the pre-merge parts of one final face group
        parts = sorted({part_of[f] for f in members})
        for p in parts[1:]:
            sets.join(pre[parts[0]][0], pre[p][0], {"by": "similarity"})
    for body, group in sorted(direct.items(), key=lambda kv: kv[0]):
        voters = Counter()
        for face in groups[group]:
            n = face_votes.get(face, {}).get(body, 0)
            if n:
                voters[truth.get(face)] += n
        known = {k: v for k, v in voters.items() if k is not None}
        voted = min(known, key=lambda k: (-known[k], k)) if known else None
        sets.join(groups[group][0], body, {"by": "owner", "body": body, "body_who": truth.get(body), "voted_by": voted,
                                           "voters": {str(k): v for k, v in voters.items()}, "body_share": share(votes.get(body, {}))})
    for members in joined:
        for other in members[1:]:
            a, b = by_id[members[0]], by_id[other]
            sets.join(members[0], other, {"by": "join", "cut_siblings": causes.sibling(a, b) or causes.sibling(b, a),
                                          "shares": [share(votes.get(t, {})) for t in (members[0], other)]})

    service = {frozenset(p.face_tracks + p.body_tracks) for p in identity.group_identities(
        asset, tracks, profile, embed=lambda _a, fs: {t.id: features[t.id] for t in fs if t.id in features})[0]}
    final = sets.groups()
    assert {frozenset(g) for g in final.values()} == service, "replay differs from the service's grouping"

    rows, wrong = [], Counter()
    for root, members in final.items():
        labelled = sorted(t for t in members if truth.get(t) is not None)
        people = sorted({truth[t] for t in labelled})
        if len(people) < 2:
            continue
        for x, y in combinations(people, 2):
            link = sets.links[root][frozenset((x, y))]
            pairs = [(a, b) for a in labelled for b in labelled if truth[a] == x and truth[b] == y]
            kinds = Counter("-".join(sorted((by_id[a].kind, by_id[b].kind))) for a, b in pairs)
            similar = sorted(round(float(features[a] @ features[b]), 3) for a, b in pairs if a in features and b in features)
            label = link["by"]
            if label == "owner":
                label = "owner:no-labelled-voter" if link["voted_by"] is None else "owner:carried" if link["voted_by"] == link["body_who"] else "owner:wrong-body"
            wrong[label] += len(pairs)
            rows.append({
                "people": [x, y], "pairs": len(pairs), "kinds": dict(kinds), "cause": label, "link": link,
                "group_size": len(members), "face_similarity": similar,
                "below_split": sum(v < identity.SPLIT_SIMILARITY for v in similar),
                "mixed_tracks_in_link": [t for t in link["tracks"] if mixed(t)],
            })
    groups_final = [frozenset(g) for g in final.values()]
    state = metrics.state(groups_final, truth)
    assert sum(wrong.values()) == state["wrong_pairs"]
    return {"state": state, "wrong_pairs_by_cause": dict(wrong), "links": rows,
            "mixed_tracks": sum(mixed(t) for t in votes if truth.get(t) is not None), "labelled_tracks": sum(truth.get(t) is not None for t in votes)}


def study(name: str) -> dict:
    source = load(name)
    profile = chosen(FIT)
    faces = [t for t in source.tracks if t.kind == "face"]
    features = identity.embed_faces(source.asset, faces, profile) if faces else {}
    try:
        out = replay(source.asset, source.tracks, profile, features, source.truth, source.votes)
    finally:
        features.clear()
    return {"video": name, "feature": FIT, **out}


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name in sys.argv[1:] or (*causes.CALIBRATION, *REGISTERED):
        result = study(name)
        (OUT / f"{name}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
        print(name, result["state"]["wrong_pairs"], result["wrong_pairs_by_cause"], flush=True)
