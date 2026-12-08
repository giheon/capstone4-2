"""Person grouping (slot perception.face_embedding): which face tracks are the same person, which body
tracks belong to them, and which pairs are too close to call (design §5.7 await_identity).

Face feature vectors may be biometric data. They live in local variables of `group_identities` only: they are
never written to disk, logged, or returned.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Callable

import cv2
import numpy as np

from privframe.core.contracts import (
    Box,
    IdentityAmbiguity,
    PersonGroup,
    Track,
    TrackPoint,
    VideoAsset,
    VideoUnderstanding,
    merge_ranges,
)
from privframe.core.infra.pipeline import ResolvedProfile
from privframe.core.video import io as video
from privframe.core.video.analysis.person import consolidation
from privframe.core.video.observations.linked_observations import identity_answer
from privframe.core.video.tracking.common import (
    LOCAL_GROUPING,
    PART_TRACKER,
    PerceptionError,
    Progress,
    area,
    box_at,
    centre,
    contains,
    iou,
    tell,
)
from privframe.core.video.models import face_embedder, landmark_detector

# OpenCV's SFace demo calls two single images the same person at cosine ≥ 0.363 (its LFW operating point).
# Around that value the answer is unreliable, so only clearly higher track-level scores merge automatically,
# clearly lower ones stay apart, and the band in between is put to the user. Measured on the team clip A_B_A
# (thirds of each face track compared, 2026-11-11): same person 0.82–0.99, different people −0.17–0.25. One clip
# shot in one session does not tune the band; re-measure when labelled videos with harder cases exist.
MERGE_SIMILARITY = 0.50
SPLIT_SIMILARITY = 0.30
SAMPLES_PER_TRACK = 5  # face crops embedded per track, spread over its duration
SMALL_FACE_PX = 80  # proxy faces narrower than this are cropped from the original when it has more pixels
SAME_BODY_IOU = 0.5  # two body tracks whose boxes overlap this much where they meet are one body
SAME_BODY_SHARE = 0.8  # … for at least this share of the shorter track (a second box on the same person)
HANDOVER_SECONDS = 0.5  # … or the later one starts within this long after the earlier one ends, in the same place
CROP_SIDE = 448  # face crops are scaled down to this before landmark detection (SFace aligns to 112 px)
FIT_STEP, FIT_SIDE_MIN = 32, 64  # landmark_canvas "fit": the square's side is a multiple of this, at least that
CONSOLIDATED = "sface-consolidated-v1"  # SFace grouping, then joining groups that show one object (consolidation.py)


def consolidates(candidate) -> bool:
    """Whether the perception.face_embedding candidate joins groups that show one object after grouping: the
    candidate CONSOLIDATED, or any candidate with the option `consolidate`."""
    return candidate.id == CONSOLIDATED or bool(candidate.options.get("consolidate"))

Embed = Callable[[VideoAsset, list[Track]], dict[str, np.ndarray]]


# ---------- features ----------


def _quality(point: TrackPoint) -> float:
    return point.score * math.sqrt(area(point.box))


def best_point(track: Track) -> TrackPoint:
    return max(track.points, key=lambda p: (_quality(p), -p.f))


def _pick(track: Track, count: int = SAMPLES_PER_TRACK) -> list[TrackPoint]:
    """The best detected point of each of `count` equal stretches of the track."""
    detected = [p for p in track.points if p.score > 0]
    if not detected:
        return []
    parts = np.array_split(np.arange(len(detected)), min(count, len(detected)))
    return [max((detected[i] for i in part), key=lambda p: (_quality(p), -p.f)) for part in parts]


def _feature(image: np.ndarray, box: Box, profile: ResolvedProfile) -> np.ndarray | None:
    """Feature of the face at `box` (pixels of `image`): crop with context, find landmarks again, align, embed.
    With the candidate option `landmark_canvas` the crop goes to YuNet at the top-left of one fixed CROP_SIDE square,
    so its input size never changes: after a crop of another size its landmarks could differ, and with them the
    feature of the same face from run to run (experiments/grouping/stage1 §11, §17). "pad" places the crop as it is,
    "fill" scales it up first so its longer side is the square's. "fit" places it as it is on the smallest square
    whose side is a multiple of 32 (at least 64) that holds it: every such square gave the same landmarks whatever
    came before, and less black around a small face keeps YuNet's score up (stage1 §18)."""
    x, y, w, h = box
    x0, y0 = max(0, int(x - w / 2)), max(0, int(y - h / 2))
    x1, y1 = min(image.shape[1], int(x + 1.5 * w)), min(image.shape[0], int(y + 1.5 * h))
    crop = image[y0:y1, x0:x1]
    if crop.size == 0:
        return None
    ratio = min(1.0, CROP_SIDE / max(crop.shape[:2]))
    if ratio < 1:
        crop = cv2.resize(crop, (round(crop.shape[1] * ratio), round(crop.shape[0] * ratio)), interpolation=cv2.INTER_AREA)
    canvas_mode = profile.part("perception.face_embedding").candidate.options.get("landmark_canvas")
    if canvas_mode == "fill":  # scaled up until its longer side is the square's side, then placed like "pad"
        grow = CROP_SIDE / max(crop.shape[:2])
        crop = cv2.resize(crop, (min(CROP_SIDE, round(crop.shape[1] * grow)), min(CROP_SIDE, round(crop.shape[0] * grow))), interpolation=cv2.INTER_CUBIC)
        ratio *= grow
    if canvas_mode:
        side = max(FIT_SIDE_MIN, -(-max(crop.shape[:2]) // FIT_STEP) * FIT_STEP) if canvas_mode == "fit" else CROP_SIDE
        canvas = np.zeros((side, side, *crop.shape[2:]), dtype=crop.dtype)
        canvas[: crop.shape[0], : crop.shape[1]] = crop  # same pixel coordinates; outside the crop is black, as alignment pads
        crop = canvas
    expected = ((x - x0) * ratio, (y - y0) * ratio, w * ratio, h * ratio)
    rows = landmark_detector(profile).rows(crop, 0.5)
    row = max(rows, key=lambda r: iou(tuple(r[:4]), expected), default=None)
    if row is None or iou(tuple(row[:4]), expected) < 0.3:
        return None
    return face_embedder(profile).feature(crop, row)


def embed_faces(asset: VideoAsset, faces: list[Track], profile: ResolvedProfile, progress: Progress | None = None) -> dict[str, np.ndarray]:
    """One unit vector per face track that has at least one usable crop."""
    face_embedder(profile)  # an unsupported candidate fails before any frame is read
    scale = asset.proxy.scale
    wanted: dict[str, dict[int, list[tuple[str, Box]]]] = {"proxy": {}, "original": {}}
    for track in faces:
        for point in _pick(track):
            small = point.box[2] * scale < SMALL_FACE_PX and scale < 0.95
            wanted["original" if small else "proxy"].setdefault(point.f, []).append((track.id, point.box))
    total = max(1, sum(len(frames) for frames in wanted.values()))
    collected: dict[str, list[np.ndarray]] = {}
    done: list[int] = []

    def take(image: np.ndarray, frame: int, source: str, factor: float) -> None:
        for track_id, box in wanted[source][frame]:
            vector = _feature(image, (box[0] * factor, box[1] * factor, box[2] * factor, box[3] * factor), profile)
            if vector is not None:
                collected.setdefault(track_id, []).append(vector)
        done.append(frame)
        tell(progress, "같은 사람의 얼굴을 묶는 중", len(done) / total)

    for frame, image in video.iter_proxy(asset, sorted(wanted["proxy"])):
        take(image, frame, "proxy", scale)
    for frame in sorted(wanted["original"]):
        take(video.read_frame(asset, frame, source="original"), frame, "original", 1.0)
    out: dict[str, np.ndarray] = {}
    for track_id, vectors in collected.items():
        mean = np.mean(vectors, axis=0)
        out[track_id] = mean / max(float(np.linalg.norm(mean)), 1e-9)
    return out


# ---------- grouping ----------


def cluster_faces(
    ids: list[str], features: dict[str, np.ndarray], frames: dict[str, set[int]], *,
    anchors: dict[str, set[str]] | None = None, apart: set[frozenset[str]] | None = None, veto: bool = False,
) -> tuple[list[list[str]], list[tuple[int, int, float, str, str]]]:
    """Constrained average-link agglomeration.

    Two tracks seen in the same frame are different people (cannot-link), and so are any groups containing
    such a pair. Groups merge, most similar first, while their mean pairwise cosine similarity is at least
    MERGE_SIMILARITY. Returns the groups and, for every pair of final groups whose similarity is in
    [SPLIT_SIMILARITY, MERGE_SIMILARITY), `(group a, group b, similarity, closest track of a, of b)`.
    The local motion profile can also connect disjoint faces repeatedly observed on the same body. With `veto`
    that pre-merge does not join two groups holding a face pair below SPLIT_SIMILARITY: the body says one person,
    the faces say clearly two, and conflicting evidence never merges (experiments/grouping/stage1 §19). Such
    groups can still merge later on mean similarity, like any others.
    """
    n = len(ids)
    anchors, apart = anchors or {}, apart or set()
    similarity = np.full((n, n), np.nan)
    blocked = np.zeros((n, n), dtype=bool)  # cannot-link, and later also "merged away"
    for i in range(n):
        for j in range(i + 1, n):
            if (frames[ids[i]] & frames[ids[j]]
                    or any(frozenset((a, b)) in apart for a in anchors.get(ids[i], ()) for b in anchors.get(ids[j], ()))):
                blocked[i, j] = blocked[j, i] = True
            elif ids[i] in features and ids[j] in features:
                similarity[i, j] = similarity[j, i] = float(np.clip(features[ids[i]] @ features[ids[j]], -1.0, 1.0))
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
        return any(similarity[x, y] < SPLIT_SIMILARITY for x in members[i] for y in members[j])  # unknown (nan) is not

    if anchors:
        for i, face in enumerate(ids):
            if not members[i] or face not in anchors:
                continue
            for j in range(i + 1, n):
                if members[j] and not blocked[i, j] and anchors[face].intersection(anchors.get(ids[j], ())):
                    if veto and dissimilar(i, j):
                        continue
                    merge(i, j)

    def links() -> np.ndarray:
        """Mean similarity of every pair of live groups (row < column), -inf where they cannot be linked."""
        value = np.full((n, n), -np.inf)
        usable = (count > 0) & ~blocked
        value[usable] = total[usable] / count[usable]
        value[np.tril_indices(n)] = -np.inf
        return value

    while n > 1:
        value = links()
        i, j = divmod(int(np.argmax(value)), n)  # first maximum in row order: ties go to the earliest tracks
        if value[i, j] < MERGE_SIMILARITY:
            break
        merge(i, j)
    live = [i for i in range(n) if members[i]]
    value = links() if n > 1 else np.zeros((n, n))
    uncertain = []
    for a, i in enumerate(live):
        for b, j in enumerate(live[a + 1 :], a + 1):
            if value[i, j] >= SPLIT_SIMILARITY:
                known = [(similarity[x, y], -x, -y) for x in members[i] for y in members[j] if not np.isnan(similarity[x, y])]
                _, x, y = max(known)  # the most similar pair of tracks, earliest on ties
                uncertain.append((a, b, float(value[i, j]), ids[-x], ids[-y]))
    return [[ids[m] for m in members[i]] for i in live], uncertain


def _body_anchors(faces: list[Track], bodies: list[Track], *, part_context=False):
    """Repeated, direct head/torso observations can join disjoint face fragments on one continuous body."""
    from privframe.core.video.tracking.part_context import PART_MARGIN, direct_pairs, distinct_pairs

    by_frame = defaultdict(list)
    for body in bodies:
        for point in body.points:
            if point.score:
                by_frame[body.segment, point.f].append((body.id, point.box))
    heads = defaultdict(list)
    for face in faces:
        for point in face.points:
            if point.score:
                heads[face.segment, point.f].append((face.id, point.box))
    votes = defaultdict(Counter)
    shared = Counter()
    for frame, torsos in by_frame.items():
        face_boxes = heads.get(frame, [])
        for face, _ in face_boxes:
            for body, _ in torsos:
                shared[face, body] += 1
        for face, body in direct_pairs(face_boxes, torsos, margin=PART_MARGIN if part_context else 0):
            votes[face][body] += 1
    anchors = defaultdict(set)
    for face, counts in votes.items():
        for body, n in counts.items():
            if n >= 3 and n >= 0.70 * shared[face, body]:
                anchors[face].add(body)
    apart = distinct_pairs(by_frame)
    if part_context:
        for a, b in distinct_pairs(heads):
            apart.update(frozenset((x, y)) for x in anchors.get(a, ()) for y in anchors.get(b, ()) if x != y)
    return anchors, apart, votes


def _incompatible(a, b, apart):
    return any(frozenset((x, y)) in apart for x in a for y in b)


def _direct_owners(groups, votes, apart):
    """Prefer the group repeatedly observed at the head of a body; reject co-visible, separate bodies."""
    support = defaultdict(Counter)
    for group, face_ids in enumerate(groups):
        for face in face_ids:
            for body, n in votes.get(face, {}).items():
                support[body][group] += n
    edges = []
    for body, counts in support.items():
        group, count = counts.most_common(1)[0]
        if count >= 2 and count > 0.5 * counts.total():
            edges.append((-count, body, group))
    owners = {}
    for _, body, group in sorted(edges):
        if not any(g == group and frozenset((other, body)) in apart for other, g in owners.items()):
            owners[body] = group
    return owners


def same_body(a: Track, b: Track) -> bool:
    """Whether two body tracks are one body the tracker cut in two: a second box on the same person (the boxes
    coincide for most of the shorter track), or one track taking over where the other stops (it starts in the
    same place, in the frame the other ends or just after). Two people side by side never pass: their boxes
    are apart where both are on screen."""
    if a.segment != b.segment:
        return False
    boxes_a, boxes_b = {p.f: p.box for p in a.points}, {p.f: p.box for p in b.points}
    shared = sorted(set(boxes_a) & set(boxes_b))
    if shared:
        overlap = sum(iou(boxes_a[f], boxes_b[f]) for f in shared) / len(shared)
        if overlap < SAME_BODY_IOU:
            return False
        return len(shared) >= SAME_BODY_SHARE * min(len(boxes_a), len(boxes_b)) or len(shared) <= 2
    first, second = (a, b) if a.points[-1].f < b.points[0].f else (b, a)
    gap = second.points[0].t - first.points[-1].t
    return 0 < gap <= HANDOVER_SECONDS and iou(first.points[-1].box, second.points[0].box) >= SAME_BODY_IOU


def assign_bodies(groups: list[list[str]], faces: dict[str, Track], bodies: list[Track]) -> dict[str, int]:
    """body track id → index of the face group it belongs to.

    At every face sample the face votes for the one body box it sits in best (centre inside the box, closest
    to the box's top centre), so a face inside two overlapping people counts for one of them. A body goes to
    the group that wins more than half of the samples they share, strongest claims first, and a group never
    gets two bodies that are on screen in the same frame, unless they are one body cut in two (`same_body`).
    """
    votes: dict[tuple[str, int], int] = {}
    shared: dict[tuple[str, int], int] = {}
    for group, ids in enumerate(groups):
        for face_id in ids:
            face = faces[face_id]
            nearby = [b for b in bodies if b.segment == face.segment and b.points[0].f <= face.points[-1].f and b.points[-1].f >= face.points[0].f]
            for point in face.points:
                cx, cy = centre(point.box)
                best: tuple[float, str] | None = None
                for body in nearby:
                    box = box_at(body, point.f)
                    if box is None:
                        continue
                    shared[(body.id, group)] = shared.get((body.id, group), 0) + 1
                    if contains(box, (cx, cy)) and box[2] > 0 and box[3] > 0:
                        offset = math.hypot((cx - box[0] - box[2] / 2) / box[2], (cy - box[1]) / box[3])
                        if best is None or (offset, body.id) < best:
                            best = (offset, body.id)
                if best is not None:
                    votes[(best[1], group)] = votes.get((best[1], group), 0) + 1
    frames = {b.id: {p.f for p in b.points} for b in bodies}
    by_id = {b.id: b for b in bodies}
    owner: dict[str, int] = {}
    for (body_id, group), count in sorted(votes.items(), key=lambda kv: (-kv[1], kv[0])):
        if body_id in owner or count * 2 <= shared[(body_id, group)]:
            continue
        if any(frames[body_id] & frames[other] and not same_body(by_id[body_id], by_id[other]) for other, g in owner.items() if g == group):
            continue
        owner[body_id] = group
    return owner


def join_bodies(bodies: list[Track], owner: dict[str, int], *, apart: set[frozenset[str]] | None = None) -> list[list[str]]:
    """Body tracks as bodies: tracks that are one body cut in two (`same_body`) are put together, so that one
    person is one target. Two tracks that belong to different face groups are never joined. Each list is the
    track ids of one body, in the order the tracks were given."""
    parent = {b.id: b.id for b in bodies}

    def root(track_id: str) -> str:
        while parent[track_id] != track_id:
            parent[track_id] = parent[parent[track_id]]
            track_id = parent[track_id]
        return track_id

    owned: dict[str, set[int]] = {b.id: ({owner[b.id]} if b.id in owner else set()) for b in bodies}
    members = {b.id: {b.id} for b in bodies}
    for i, a in enumerate(bodies):
        for b in bodies[i + 1 :]:
            ra, rb = root(a.id), root(b.id)
            if ra == rb or len(owned[ra] | owned[rb]) > 1 or not same_body(a, b):
                continue
            if apart and any(frozenset((x, y)) in apart for x in members[ra] for y in members[rb]):
                continue
            parent[rb] = ra
            owned[ra] |= owned[rb]
            members[ra] |= members[rb]
    together: dict[str, list[str]] = {}
    for body in bodies:
        together.setdefault(root(body.id), []).append(body.id)
    return list(together.values())


def prominence(face_tracks: list[Track], body_tracks: list[Track], frame_area: float, duration: float, step: float) -> float:
    """Share of the video the person is on screen × mean share of the frame their box covers (0..1)."""
    members = face_tracks + body_tracks
    seconds = sum(b - a for a, b in merge_ranges([(t.start, t.end + step) for t in members]))
    shares = [area(p.box) / frame_area for t in (body_tracks or face_tracks) for p in t.points]
    if not shares or duration <= 0:
        return 0.0
    return round(min(1.0, seconds / duration) * min(1.0, sum(shares) / len(shares)), 4)


def _grey_frames(asset: VideoAsset) -> consolidation.Frames:
    """Grey analysis frames, as consolidation reads them."""
    return lambda indices: {f: cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) for f, image in video.iter_proxy(asset, indices)}


def _link_rows(links: list[consolidation.Link], parts: list[list[int]]) -> list[dict]:
    """identity_links.json: every pair of groups consolidation considered, what it found and what it did."""
    joined_into = {old: new for new, olds in enumerate(parts) for old in olds}
    return [
        {"tracks": list(link.tracks), "kind": link.kind, "gap_s": link.gap_s, "result": link.result, **link.detail,
         "same_group_after": joined_into[link.a] == joined_into[link.b]}
        for link in links
    ]  # fmt: skip


def group_identities(
    asset: VideoAsset,
    tracks: list[Track],
    profile: ResolvedProfile,
    *,
    progress: Progress | None = None,
    embed: Embed | None = None,
    frames: consolidation.Frames | None = None,
    record: list[dict] | None = None,
) -> tuple[list[PersonGroup], list[IdentityAmbiguity]]:
    """`embed` replaces the face-feature step (tests); by default the profile's embedding model is used.
    With the candidate option `anchor_veto` the body pre-merge stops at clearly different faces (`cluster_faces`).
    With a consolidating candidate (`consolidates`, local trackers only), groups that show one object are then joined
    (consolidation.py); `frames` replaces reading the analysis frames it needs (tests), and every pair it
    considered is appended to `record` when given."""
    faces = [t for t in tracks if t.kind == "face"]
    bodies = [t for t in tracks if t.kind == "person"]
    by_id = {t.id: t for t in tracks}
    features = embed(asset, faces) if embed else embed_faces(asset, faces, profile, progress)
    seen = {t.id: {p.f for p in t.points if p.score > 0} for t in faces}
    tracker = profile.part("perception.tracker").candidate.id
    local = tracker in LOCAL_GROUPING
    chosen = profile.part("perception.face_embedding").candidate
    consolidating = local and consolidates(chosen)
    anchors, apart, votes = _body_anchors(faces, bodies, part_context=tracker == PART_TRACKER) if local else ({}, set(), {})
    groups, uncertain = cluster_faces([t.id for t in faces], features, seen, anchors=anchors, apart=apart,
                                      veto=bool(chosen.options.get("anchor_veto")))
    known = sorted(features) if consolidating else []
    similarity = {frozenset((a, b)): float(features[a] @ features[b]) for n, a in enumerate(known) for b in known[n + 1 :]}
    del features  # nothing below needs the vectors (`similarity` holds numbers only and is dropped with this call)
    owner = _direct_owners(groups, votes, apart) if local else assign_bodies(groups, {t.id: t for t in faces}, bodies)
    joined = join_bodies(bodies, owner, apart=apart)  # one list per body: a body the tracker cut in two is one person
    for ids in joined:
        group = next((owner[i] for i in ids if i in owner), None)
        if group is not None:
            owner.update({i: group for i in ids})
    members = [(ids, [b.id for b in bodies if owner.get(b.id) == index]) for index, ids in enumerate(groups)]
    members += [([], ids) for ids in joined if not any(i in owner for i in ids)]  # people with no visible face
    before, parts = members, [[i] for i in range(len(members))]
    if consolidating and members:
        tell(progress, "같은 인물 묶음 확인", 0.95)
        read = frames or _grey_frames(asset)
        members, parts, links = consolidation.join_groups(
            before, tracks, times=video.load_times(asset), scale=asset.proxy.scale, frames=read, apart=apart, similarity=similarity,
        )  # fmt: skip
        if record is not None:
            record.extend(_link_rows(links, parts))
    part_of = {old: new for new, olds in enumerate(parts) for old in olds}
    split = {new for new, olds in enumerate(parts) if len(olds) > 1}

    frame_area = float(asset.meta.display_width * asset.meta.display_height)
    step = 1.0 / max(float(profile.params.get("perception.analysis_fps", 12)), 0.1)
    ranked = []
    for index, (face_ids, body_ids) in enumerate(members):
        value = prominence([by_id[i] for i in face_ids], [by_id[i] for i in body_ids], frame_area, asset.meta.duration_s, step)
        ranked.append((-value, min(by_id[i].points[0].f for i in face_ids + body_ids), index))
    ranked.sort()  # most prominent first, then first on screen
    name = {index: f"person-{rank}" for rank, (_, _, index) in enumerate(ranked, 1)}
    persons = [
        PersonGroup(
            id=name[index], face_tracks=members[index][0], body_tracks=members[index][1], prominence=abs(value),
            parts=[before[old][0] + before[old][1] for old in parts[index]] if index in split else [],
        )
        for value, _, index in ranked
    ]  # fmt: skip
    ambiguities, asked = [], set()
    for i, j, value, track_a, track_b in sorted(uncertain, key=lambda item: (-item[2], item[0], item[1])):
        i, j = part_of[i], part_of[j]
        if i == j or frozenset((i, j)) in asked:  # joined by consolidation, or already asked about these two people
            continue
        if local and _incompatible(members[i][1], members[j][1], apart):
            continue
        if int(name[j].split("-")[1]) < int(name[i].split("-")[1]):  # `a` is the more prominent person
            i, j, track_a, track_b = j, i, track_b, track_a
        asked.add(frozenset((i, j)))
        ambiguities.append(
            IdentityAmbiguity(
                id=f"identity-{len(ambiguities) + 1}", a=name[i], b=name[j], similarity=round(value, 3),
                at_a=best_point(by_id[track_a]).t, at_b=best_point(by_id[track_b]).t,
                tracks=(track_a, track_b) if consolidating else None,
            )
        )  # fmt: skip
    tell(progress, f"인물 {len(persons)}명 · 확인 필요 {len(ambiguities)}건", 1.0)
    return persons, ambiguities


def _answer_parts(keep: PersonGroup, gone: PersonGroup, tracks: tuple[str, str] | None) -> list[list[str]]:
    """Parts after answering "same" about two people at least one of whom was joined from parts: the parts of both,
    with the two parts the question came from made one (what the answer would have joined without consolidation).
    Without the question's tracks every part stays apart: less is bridged, never more."""
    parts = [list(p) for p in keep.parts or [keep.face_tracks + keep.body_tracks]]
    parts += [list(p) for p in gone.parts or [gone.face_tracks + gone.body_tracks]]
    if tracks:
        holding = [next((n for n, p in enumerate(parts) if t in p), None) for t in tracks]
        if None not in holding and holding[0] != holding[1]:
            first, second = sorted(holding)
            parts[first] += parts.pop(second)
    return parts if len(parts) > 1 else []


def apply_identity_answer(understanding: VideoUnderstanding, ambiguity_id: str, answer: str) -> VideoUnderstanding:
    """The user's answer to one ambiguity. `same` merges group b into a; `unknown` does the same, because
    treating two possibly-same people as one never leaves one of them unredacted; `different` keeps both."""
    if answer not in ("same", "different", "unknown"):
        raise PerceptionError(f"알 수 없는 답변입니다: '{answer}' (same · different · unknown 중 하나)")
    result = understanding.model_copy(deep=True)
    asked = next((a for a in result.ambiguities if a.id == ambiguity_id), None)
    if asked is None:
        raise PerceptionError(f"인물 묶음 확인 항목 '{ambiguity_id}'을(를) 찾을 수 없습니다.")
    result.ambiguities = [a for a in result.ambiguities if a.id != ambiguity_id]
    keep = next((p for p in result.persons if p.id == asked.a), None)
    gone = next((p for p in result.persons if p.id == asked.b), None)
    if answer == "different" or keep is None or gone is None:
        identity_answer(result, asked.id, asked.a, asked.b, answer)
        return result
    if keep.parts or gone.parts:
        keep.parts = _answer_parts(keep, gone, asked.tracks)
    keep.face_tracks += [t for t in gone.face_tracks if t not in keep.face_tracks]
    keep.body_tracks += [t for t in gone.body_tracks if t not in keep.body_tracks]
    keep.cues += [c for c in gone.cues if c not in keep.cues]
    clashes = {k: [keep.attributes[k], v] for k, v in gone.attributes.items() if k in keep.attributes and keep.attributes[k] != v}
    keep.attributes = {**gone.attributes, **keep.attributes}  # group a's description wins; what b said differently is kept beside it
    if clashes:
        keep.attributes["merge_conflicts"] = {**keep.attributes.get("merge_conflicts", {}), **clashes}
    keep.prominence = round(min(1.0, keep.prominence + gone.prominence), 4)  # exact when the two never overlap in time
    result.persons = [p for p in result.persons if p.id != gone.id]
    for text in result.texts:
        if text.attached_person == gone.id:
            text.attached_person = keep.id
    remaining: list[IdentityAmbiguity] = []
    for other in result.ambiguities:
        a, b = (keep.id if x == gone.id else x for x in (other.a, other.b))
        if a != b and not any({a, b} == {r.a, r.b} for r in remaining):
            remaining.append(other.model_copy(update={"a": a, "b": b}))
    result.ambiguities = remaining
    tracker = result.provenance.get("perception.tracker")
    if remaining and tracker in LOCAL_GROUPING:
        # A newly merged group may now own a body incompatible with a previously possible question.
        from privframe.core.video.tracking.part_context import distinct_pairs

        if tracker == PART_TRACKER:
            faces = [t for t in result.tracks if t.kind == "face"]
            torsos = [t for t in result.tracks if t.kind == "person"]
            _, apart, _ = _body_anchors(faces, torsos, part_context=True)
            face_frames = defaultdict(list)
            for tr in faces:
                for pt in tr.points:
                    if pt.score:
                        face_frames[tr.segment, pt.f].append((tr.id, pt.box))
            apart.update(distinct_pairs(face_frames))
        else:
            by_frame = defaultdict(list)
            for tr in result.tracks:
                if tr.kind == "person":
                    for pt in tr.points:
                        if pt.score > 0:
                            by_frame[tr.segment, pt.f].append((tr.id, pt.box))
            apart = distinct_pairs(by_frame)
        members = {p.id: p.body_tracks + p.face_tracks for p in result.persons}
        result.ambiguities = [q for q in remaining if not _incompatible(members.get(q.a, []), members.get(q.b, []), apart)]
    identity_answer(result, asked.id, asked.a, asked.b, answer)
    return result
