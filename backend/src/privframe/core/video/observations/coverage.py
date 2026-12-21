"""Executable scopes and coverage checks on the original video timeline."""
from __future__ import annotations

from typing import Any

from privframe.core.contracts import VideoUnderstanding, clip_ranges, merge_ranges
from privframe.core.video.geometry import TOLERANCE_S, seen

SCOPES_BY_KIND = {"person": {"face", "body"}, "text": {"text"}, "plate": {"plate"}}


DEFAULT_SHAPE = {"face": "ellipse", "body": "box", "text": "box", "plate": "box"}


def visible_ranges(understanding: VideoUnderstanding, target_id: str, scope: str) -> list[tuple[float, float]]:
    return seen(understanding, target_id, scope)


def required_ranges(requirement: dict[str, Any], understanding: VideoUnderstanding, target_id: str) -> list[tuple[float, float]]:
    visible = visible_ranges(understanding, target_id, requirement["scope"])
    stated = [(float(a), float(b)) for a, b in requirement.get("ranges") or []]
    return clip_ranges(stated, visible) if stated else visible


def _covers(needed: list[tuple[float, float]], given: list[tuple[float, float]]) -> bool:
    merged = merge_ranges(given, gap=TOLERANCE_S)
    return all(any(c - TOLERANCE_S <= a and b <= d + TOLERANCE_S for c, d in merged) for a, b in needed)


def coverage_gap(requirement: dict[str, Any], target: str, decisions: list[dict[str, Any]], understanding: VideoUnderstanding) -> str | None:
    """Why `requirement` is not met for `target` by the decisions, or None when it is."""
    mine = [d for d in decisions if d["targetId"] == target and requirement["id"] in d["satisfies"]]
    needed = required_ranges(requirement, understanding, target)
    if not needed:
        return None  # the target is never visible in the required ranges
    scopes = {requirement["scope"], "body"} if requirement["scope"] == "face" else {requirement["scope"]}
    given = [(float(r[0]), float(r[1])) for d in mine if d["method"] == "mosaic" and d["scope"] in scopes for r in d["ranges"]]
    if not given:
        return f"{requirement['id']}: 대상 {target}에 대한 처리 결정이 없습니다 (satisfies에 {requirement['id']}을(를) 넣은 결정이 필요)."
    if not _covers(needed, given):
        return f"{requirement['id']}: 대상 {target}의 필요한 구간 {needed}을(를) 결정 구간 {given}이(가) 다 덮지 못합니다."
    return None
