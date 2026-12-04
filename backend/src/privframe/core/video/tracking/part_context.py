"""Find changes of person inside a shot using simultaneous, directly observed face/body pairs."""

from collections import Counter, defaultdict
from itertools import combinations

import numpy as np

from privframe.core.video.tracking.common import centre, iou
from privframe.core.video.tracking.local_tracking import CONFIRM_S, assignments


def head_fit(face, torso):
    x, y, w, h = torso
    if min(w, h) <= 0:
        return 0.0
    cx, cy = centre(face)
    dx, dy = abs((cx - x) / w - 0.5), (cy - y) / h
    if dx < 0.5 and -0.03 <= dy <= 0.52 and face[2] < 0.85 * w:
        return 1 - 0.9 * dx - 0.8 * abs(dy - 0.16)
    return 0.0


def direct_pairs(heads, torsos, *, margin):
    """Reject ambiguous partners in either direction before assigning votes."""
    scores = np.zeros((len(heads), len(torsos)))
    for i, (_, face) in enumerate(heads):
        for j, (_, body) in enumerate(torsos):
            scores[i, j] = head_fit(face, body)
    for i, j in assignments(scores):
        fit = scores[i, j]
        if fit < 0.64:
            continue
        if margin:
            runner_up = max(scores[i, :j].max(initial=0), scores[i, j + 1:].max(initial=0),
                            scores[:i, j].max(initial=0), scores[i + 1:, j].max(initial=0))
            if fit - runner_up < margin:
                continue
        yield heads[i][0], torsos[j][0]


PART_MARGIN = 0.08  # do not infer ownership when another head or body fits almost as well
MIN_SUPPORT = 3  # independent observations; one brief crossing cannot split a track


def distinct_pairs(frames):
    counts = Counter()
    for observations in frames.values():
        for (a, box), (b, other) in combinations(observations, 2):
            if iou(box, other) < 0.2:
                counts[frozenset((a, b))] += 1
    return {pair for pair, count in counts.items() if count >= 2}


def _by_frame(chains):
    frames = defaultdict(list)
    for index, chain in enumerate(chains):
        for point in chain:
            frames[point.f].append((index, point.box))
    return frames


def _partition(chain, labels, apart):
    """Split only on repeated, conflicting witnesses. Leave observations in an unlocated transition separate."""
    runs = []
    for i, point in enumerate(chain):
        owner = labels.get(point.f)
        if owner is None:
            continue
        if runs and runs[-1][0] == owner and point.t - chain[runs[-1][2]].t <= CONFIRM_S:
            previous, first, _, count = runs[-1]
            runs[-1] = (previous, first, i, count + 1)
        else:
            runs.append((owner, i, i, 1))
    cuts, witnesses = set(), set()
    last_supported = 0
    for owner, first, last, count in runs:
        if count < MIN_SUPPORT:
            continue
        if any(frozenset((other, owner)) in apart for other in witnesses):
            cuts.update((last_supported + 1, first))
            witnesses.clear()
        witnesses.add(owner)
        last_supported = last
    return sorted(cuts)


def _partners(faces, bodies):
    heads, torsos = _by_frame(faces), _by_frame(bodies)
    partners = defaultdict(dict)
    for f in heads.keys() & torsos.keys():
        for face, body in direct_pairs(heads[f], torsos[f], margin=PART_MARGIN):
            partners["face", face][f] = body
            partners["person", body][f] = face
    return heads, torsos, partners


def shot_cuts(faces, bodies):
    """First separate mixed faces, then use those pieces as independent witnesses of a body switch."""
    _, torsos, partners = _partners(faces, bodies)
    separate_bodies = distinct_pairs(torsos)
    cuts = {}
    face_pieces = []
    for n, chain in enumerate(faces):
        boundaries = _partition(chain, partners["face", n], separate_bodies)
        if boundaries:
            cuts["face", n] = boundaries
        face_pieces.extend(chain[a:b] for a, b in zip([0, *boundaries], [*boundaries, len(chain)], strict=True))
    heads, _, partners = _partners(face_pieces, bodies)
    separate_faces = distinct_pairs(heads)
    for n, chain in enumerate(bodies):
        boundaries = _partition(chain, partners["person", n], separate_faces)
        if boundaries:
            cuts["person", n] = boundaries
    return cuts
