"""Describe a person and select its evidence images."""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

from privframe.core.contracts import Box, PersonGroup, Track, VideoAsset
from privframe.core.infra.runtime import ModelCallError, activity
from privframe.core.video.analysis.person.prompts import PERSON_PROMPT, PERSON_PROMPT_V1
from privframe.core.video.vlm.frames import _timestamps, _with_times


def describe_person(vision, person: PersonGroup, tracks: list[Track], *,
                    scene_descriptions: dict[str, dict] | None = None) -> dict[str, Any]:
    if vision.linked:
        return vision._linked_description("person", person, tracks, scene_descriptions or {})
    if vision.services.is_fixture("vlm.person"):
        return vision.services.fixture.person(person)
    wanted = set(person.body_tracks or person.face_tracks)
    own = [t for t in tracks if t.id in wanted]
    if vision.cues:
        return _describe_person_v1(vision, person, own)
    points = sorted((p for t in own for p in t.points), key=lambda p: -(p.box[2] * p.box[3]))
    picks = points[:1] + points[len(points) // 2 : len(points) // 2 + 1] if len(points) > 1 else points
    images = []
    for point in picks[:2]:
        crop = point.box if person.body_tracks else _around_face(point.box, vision.asset)
        images.append(vision.frame(point.f, crop))
    if not images:
        return {}
    try:
        return vision._ask("vlm.person", PERSON_PROMPT, images, node="perceive/describe_persons", agent="perceive")
    except ModelCallError as error:
        activity(f"{person.id}의 속성 설명을 받지 못했습니다. 설명 없이 진행합니다. ({error})", "warn")
        return {}


def _describe_person_v1(vision, person: PersonGroup, own: list[Track]) -> dict[str, Any]:
    """One frame with the person boxed (where they stand, next to what) and up to three crops spread over the
    time they are on screen (a mark seen only at one moment is not missed by two crops of the same moment)."""
    points = sorted((p for t in own for p in t.points), key=lambda p: p.f)
    if not points:
        return {}
    thirds = [points[i * len(points) // 3 : (i + 1) * len(points) // 3] or points for i in range(3)]
    picks = list({p.f: p for p in (max(part, key=lambda p: p.box[2] * p.box[3]) for part in thirds)}.values())
    largest = max(points, key=lambda p: p.box[2] * p.box[3])
    whole = (lambda box: box) if person.body_tracks else (lambda box: _around_face(box, vision.asset))
    images = [vision.boxed(largest.f, whole(largest.box)), *[vision.frame(p.f, whole(p.box)) for p in picks]]
    try:
        return vision._ask("vlm.person", PERSON_PROMPT_V1, images, node="perceive/describe_persons", agent="perceive", schema="vlm.person.v1")
    except ModelCallError as error:
        activity(f"{person.id}의 속성 설명을 받지 못했습니다. 설명 없이 진행합니다. ({error})", "warn")
        return {}


def _around_face(face: Box, asset: VideoAsset) -> Box:
    """An upper-body area guessed from a face box, for people without a body track."""
    x, y, w, h = face
    x0, y0 = max(0.0, x - w * 1.2), max(0.0, y - h * 0.6)
    x1, y1 = min(float(asset.meta.display_width), x + w * 2.2), min(float(asset.meta.display_height), y + h * 4.0)
    return (x0, y0, x1 - x0, y1 - y0)


MAX_CROPS = 3


def _crop(box, face, width, height):
    x, y, w, h = box
    if (
        not all(math.isfinite(v) for v in box)
        or w <= 0
        or h <= 0
        or x >= width
        or y >= height
        or x + w <= 0
        or y + h <= 0
    ):
        return None
    if face:
        left, top = max(0.0, x - 1.2 * w), max(0.0, y - 0.6 * h)
        right, bottom = min(width, x + 2.2 * w), min(height, y + 4 * h)
        x, y, w, h = left, top, right - left, bottom - top
    x0, y0 = max(0, int(x - 0.15 * w)), max(0, int(y - 0.15 * h))
    x1, y1 = min(width, int(x + 1.15 * w)), min(height, int(y + 1.15 * h))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    return [x0, y0, x1 - x0, y1 - y0]


def person_image_plan(person: PersonGroup, tracks: list[Track], asset: VideoAsset):
    """One context view and up to three distinct observations; first distribute crops across scenes."""
    by_scene = defaultdict(list)
    for track in tracks:
        face = track.kind == "face" and track.id in person.face_tracks
        body = track.kind == "person" and track.id in person.body_tracks
        if not (face or body) or not track.segment:
            continue
        for p in track.points:
            if not math.isfinite(p.score) or p.score <= 0:
                continue
            if not 0 <= p.f < asset.meta.frame_count:
                raise ValueError(f"{track.id}의 프레임 {p.f}가 원본 프레임 범위 밖에 있습니다.")
            crop = _crop(p.box, face, asset.meta.display_width, asset.meta.display_height)
            if crop:
                by_scene[track.segment].append(
                    dict(
                        segment_id=track.segment,
                        track_id=track.id,
                        track_kind=track.kind,
                        frame_index=p.f,
                        box=list(p.box),
                        crop_box=crop,
                        detection_score=p.score,
                    )
                )
    if not by_scene:
        return []

    def rank(p):
        return (-p["box"][2] * p["box"][3], -p["detection_score"], p["frame_index"], p["track_id"])

    candidates = []
    pools = {}
    for seg, points in by_scene.items():
        pool = [p for p in points if p["track_kind"] == "person"] or points
        pools[seg] = pool
        candidates.append(min(pool, key=rank))
    picks = sorted(candidates, key=rank)[:MAX_CROPS]
    remaining = [p for first in picks for p in pools[first["segment_id"]]]
    pts = _timestamps(asset)
    while len(picks) < MAX_CROPS:
        used = {p["frame_index"] for p in picks}
        options = [p for p in remaining if p["frame_index"] not in used]
        if not options:
            break

        def time_distance(point):
            timestamp = pts[point["frame_index"]]
            return min(abs(timestamp - pts[frame]) for frame in used)

        picks.append(min(options, key=lambda point: (-time_distance(point), rank(point))))
    context = {**picks[0], "source": "proxy", "role": "boxed", "crop_box": None}
    crops = [
        {**p, "source": "original", "role": "crop"} for p in sorted(picks, key=lambda p: p["frame_index"])
    ]
    return _with_times([context, *crops], asset, pts)
