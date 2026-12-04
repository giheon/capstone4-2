"""Score each visibility annotation, then enforce one prediction per identity for continuity metrics."""

from __future__ import annotations

from collections import Counter, defaultdict
from itertools import combinations, pairwise

import numpy as np
from scipy.optimize import linear_sum_assignment

from inputs import ROOT
from privframe.core.video import io
from privframe.core.video.perception.common import box_at, iou
from privframe.service import goldset, partcheck, scoring

KINDS = ("face", "person", "plate", "text")


def annotations(video, original):
    base = ROOT / "evalsets" / original.parent.parent.name
    return goldset.load(base / video, goldset.load_rules(base))


def measure(gold, tracks, persons, times, segments):
    owner = {tid: p.id for p in persons for tid in p.face_tracks + p.body_tracks}
    grouped = defaultdict(list)
    by_kind = defaultdict(list)
    for b in gold.boxes:
        kind = partcheck._kind(gold, b)
        if kind in KINDS:
            grouped[b.frame, kind].append(b)
    for track in tracks:
        by_kind[track.kind].append(track)
    segment_at = {f: s.id for s in segments for f in range(s.start_frame, s.end_frame + 1)}
    need = float(gold.rules["thresholds"]["iou_match"])
    cover = float(gold.rules["thresholds"].get("object_cover_match", 0.5))
    results, sequence, people = [], defaultdict(list), defaultdict(dict)
    totals = {k: Counter() for k in KINDS}
    for (f, kind), boxes in sorted(grouped.items()):
        stats = totals[kind]
        counts = Counter(b.target for b in boxes)
        found = [(t, pos) for t in by_kind[kind] if (pos := box_at(t, f)) is not None]
        overlaps = np.array([[iou(b.rect, pos) for _, pos in found] for b in boxes])
        reward = np.where(overlaps >= need, 1 + min(overlaps.shape) + overlaps, 0.0)
        matched = {i: j for i, j in zip(*linear_sum_assignment(reward, maximize=True)) if reward[i, j] > 0}
        stats.update(
            annotations=len(boxes),
            annotated_frames=1,
            predicted_on_annotated_frames=len(found),
            one_to_one_hits=len(matched),
        )
        for i, b in enumerate(boxes):
            best = float(max(overlaps[i], default=0.0))
            hit = best >= need
            fraction = None
            if kind == "text":
                fraction = scoring.covered(b, [[*pos, "box"] for _, pos in found])
                hit = fraction >= cover
            stats.update(location=int(hit), iou_hits=int(best >= need))
            track_id = found[matched[i]][0].id if i in matched else None
            group = owner.get(track_id)
            valid_id = counts[b.target] == 1 and b.target not in gold.group_ids
            if valid_id:
                sequence[kind, segment_at[f], b.target].append((f, track_id))
                if group:
                    people[f, b.target][kind] = group
            results.append(
                dict(
                    frame=f,
                    segment=segment_at[f],
                    kind=kind,
                    target=b.target,
                    box=b.rect,
                    hit=hit,
                    iou=round(best, 5),
                    cover=fraction,
                    one_to_one_track=track_id,
                    group=group,
                    individual=valid_id,
                )
            )
    links = {}
    for (kind, segment, target), seen in sequence.items():
        for (a, ta), (b, tb) in pairwise(seen):
            if ta and tb and times[b] - times[a] <= 1.5:
                links[kind, segment, target, a, b] = ta == tb
                totals[kind].update(links=1, switches=int(ta != tb))
    pairs = {key: g["face"] == g["person"] for key, g in people.items() if {"face", "person"} <= g.keys()}
    simultaneous = {}
    frames = defaultdict(list)
    for (f, target), groups in people.items():
        frames[f].append((target, set(groups.values())))
    for f, entries in frames.items():
        for (a, ga), (b, gb) in combinations(sorted(entries), 2):
            simultaneous[f, a, b] = bool(ga & gb)
    return (
        dict(
            rows=results,
            totals=totals,
            group_pairs=[[*key, ok] for key, ok in pairs.items()],
            annotation_sha256=io.sha256_file(gold.directory / "gold_visual.csv"),
            rules=dict(iou=need, text_cover=cover),
        ),
        links,
        pairs,
        simultaneous,
    )


def paired(old, new):
    shared = sorted(old.keys() & new.keys())
    return dict(
        count=len(shared),
        before=sum(old[k] for k in shared),
        after=sum(new[k] for k in shared),
        gained=sum(new[k] and not old[k] for k in shared),
        lost=sum(old[k] and not new[k] for k in shared),
    )


def compare(a, b):
    _, old_links, old_pairs, old_sim = a
    _, new_links, new_pairs, new_sim = b
    stability = {
        k: paired(
            {j: v for j, v in old_links.items() if j[0] == k},
            {j: v for j, v in new_links.items() if j[0] == k},
        )
        for k in KINDS
    }
    return dict(
        same_track=stability,
        same_person=paired(old_pairs, new_pairs),
        different_people_sharing_a_group=paired(old_sim, new_sim),
    )
