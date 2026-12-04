"""Describe a scene and select its evidence images."""
from __future__ import annotations

from typing import Any

from privframe.core.contracts import SegmentInfo, VideoAsset
from privframe.core.infra.runtime import ModelCallError, activity
from privframe.core.video.analysis.scene.prompts import SCENE_NOTE_V1, SCENE_PROMPT
from privframe.core.video.vlm.frames import _timestamps, _with_times


def describe_segment(vision, segment: SegmentInfo) -> dict[str, Any]:
    """A scene description, or {} when the model could not give one: the analyst can still look at the
    scene itself with inspect_visual, so one failed description must not end the case."""
    if vision.linked:
        return vision._linked_description("scene", segment, [], {})
    if vision.services.is_fixture("vlm.scene"):
        return vision.services.fixture.scene(segment)
    images = [vision.frame(index) for index in segment.keyframes[:8]]
    prompt = f"{SCENE_PROMPT}\n{SCENE_NOTE_V1}" if vision.cues else SCENE_PROMPT
    try:
        return vision._ask("vlm.scene", prompt, images, node="perceive/describe_segments", agent="perceive")
    except ModelCallError as error:
        activity(f"장면 {segment.id}의 설명을 받지 못했습니다. 설명 없이 진행합니다. ({error})", "warn")
        return {}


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
