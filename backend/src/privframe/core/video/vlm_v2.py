"""Inputs and answer contracts for the opt-in scene-linked vision experiment."""

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from fractions import Fraction
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from privframe.core.contracts import PersonGroup, SegmentInfo, Track, VideoAsset

CANDIDATE = "linked-v2"
MAX_CROPS = 3


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ScenePerson(Answer):
    ref: str
    description: str


class SceneAnswer(Answer):
    label_ko: str
    place_type: Literal[
        "cafe",
        "restaurant",
        "store",
        "office",
        "school",
        "hospital",
        "street",
        "park",
        "transport",
        "vehicle",
        "home",
        "restroom",
        "event",
        "outdoor",
        "other",
        "unknown",
    ]
    setting: str
    scene_description: str
    privacy_contexts: list[str]
    contextual_cues: list[str]
    recording_context: str
    person_descriptions: list[ScenePerson]
    uncertainties: list[str]


class Appearance(Answer):
    kind: Literal["hair", "clothing", "belonging", "mark", "text", "build", "accessory", "other"]
    description: str
    body_region: str
    visual_salience: Literal["high", "ordinary", "unclear"]


class SceneMatch(Answer):
    segment_id: str
    ref: str
    basis: str


class PersonAnswer(Answer):
    depiction: Literal["present", "printed", "screen", "reflection", "illustration", "unclear"]
    age_band: Literal["child", "teen", "adult", "senior", "unknown"]
    position_ko: str
    appearance: list[Appearance]
    description_ko: str
    role_cues: list[str]
    observed_actions: list[str]
    privacy_contexts: list[str]
    linked_cues: list[str]
    scene_person_matches: list[SceneMatch]
    uncertainties: list[str]


ANSWERS = {"vlm.scene.v2": SceneAnswer, "vlm.person.v2": PersonAnswer}


def canonical(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _timestamps(asset):
    pts = json.loads(Path(asset.pts_path).read_text(encoding="utf-8"))
    if not isinstance(pts, list) or not pts or len(pts) != asset.meta.frame_count:
        raise ValueError("원본 PTS 표의 프레임 수가 일치하지 않습니다.")
    if any(type(value) is not int for value in pts) or any(a >= b for a, b in zip(pts, pts[1:])):
        raise ValueError("원본 PTS 표에서 프레임의 표시 시각을 구분할 수 없습니다.")
    return pts


def _with_times(plan, asset, pts):
    base = Fraction(*asset.meta.time_base)
    for i, row in enumerate(plan, 1):
        f = row["frame_index"]
        if not 0 <= f < len(pts):
            raise ValueError(f"프레임 {f}가 원본 PTS 표의 범위를 벗어났습니다.")
        row.update(
            image_index=i,
            pts=pts[f],
            time_s=float((pts[f] - pts[0]) * base),
            time_base=list(asset.meta.time_base),
        )
    return plan


def scene_image_plan(segment: SegmentInfo, asset: VideoAsset):
    plan = [
        dict(
            segment_id=segment.id,
            track_id=None,
            frame_index=f,
            role="scene",
            box=None,
            crop_box=None,
            source="proxy",
        )
        for f in sorted(set(segment.keyframes))[:8]
    ]
    if any(not segment.start_frame <= row["frame_index"] <= segment.end_frame for row in plan):
        raise ValueError(f"{segment.id}의 키프레임이 장면 범위 밖에 있습니다.")
    return _with_times(plan, asset, _timestamps(asset))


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


def materialize(vision, plan):
    images = []
    for row in plan:
        index = row["frame_index"]
        if row["role"] == "boxed":
            image = vision.boxed(index, row["box"])
        else:
            image = vision.frame(index, source=row["source"])
            if row["role"] == "crop":
                x, y, w, h = row["crop_box"]
                image = image[y : y + h, x : x + w].copy()
                if image.shape[:2] != (h, w):
                    raise ValueError(f"프레임 {index}의 크롭 좌표가 원본과 일치하지 않습니다.")
        images.append(image)
    return images


def fixture_answer(schema, fixture, target):
    # Derive only what the existing scripted fixture explicitly supplies.
    if schema == "vlm.scene.v2":
        scene = fixture.scene(target)
        return dict(
            label_ko=scene["label_ko"],
            place_type=scene["place_type"],
            setting=scene["setting"],
            scene_description=scene["summary_ko"],
            privacy_contexts=[],
            contextual_cues=[],
            recording_context="",
            person_descriptions=[],
            uncertainties=[],
        )
    person = fixture.person(target)
    return dict(
        depiction="unclear",
        age_band=person["age_band"],
        position_ko="",
        appearance=[],
        description_ko=person["description_ko"],
        role_cues=person["role_cues"],
        observed_actions=[],
        privacy_contexts=[],
        linked_cues=[],
        scene_person_matches=[],
        uncertainties=[],
    )
