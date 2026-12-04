"""Shared common data. Field names, defaults and wire serialization are compatibility contracts."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

Box = tuple[float, float, float, float]


Range = tuple[float, float]


Method = Literal["keep", "mosaic"]


Shape = Literal["ellipse", "box", "outline"]


Scope = Literal["face", "body", "text", "plate", "region"]


TrackKind = Literal["face", "person", "plate", "text"]


TargetKind = Literal["person", "plate", "text", "region"]


Applicability = Literal["applies", "not_applies", "uncertain", "settled"]


Necessity = Literal["required", "recommended"]  # rules m1: a mask the law requires, or one recommended to lower a risk


class Model(BaseModel):
    """Internal objects (snake_case)."""

    model_config = ConfigDict(extra="ignore")


class Contract(BaseModel):
    """Objects the web app reads: camelCase on the wire, snake_case in Python."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")

    def wire(self) -> dict[str, Any]:
        return self.model_dump(by_alias=True, exclude_none=True)


class QuestionOption(Contract):
    value: str
    label: str
    detail: str | None = None


METHOD_LABEL: dict[str, str] = {"keep": "유지", "mosaic": "모자이크"}


SHAPE_LABEL: dict[str, str] = {"ellipse": "타원", "box": "사각형", "outline": "윤곽"}


SCOPE_LABEL: dict[str, str] = {"face": "얼굴", "body": "전신", "text": "글자", "plate": "번호판", "region": "영역"}


AUTHORITY_LABEL: dict[int, str] = {1: "규범", 2: "해석", 3: "참고"}


def merge_ranges(ranges: list[Range], gap: float = 0.0) -> list[Range]:
    """Sorted union of time ranges; ranges closer than `gap` seconds are joined. Times keep millisecond
    precision (a frame lasts at least a few milliseconds, so rounding never moves a boundary across a frame)."""
    out: list[list[float]] = []
    for start, end in sorted((float(a), float(b)) for a, b in ranges if b >= a):
        if out and start <= out[-1][1] + gap:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return [(round(a, 3), round(b, 3)) for a, b in out]


def clip_ranges(ranges: list[Range], within: list[Range]) -> list[Range]:
    """The parts of `ranges` that fall inside `within`."""
    out: list[Range] = []
    for a, b in ranges:
        for c, d in within:
            lo, hi = max(a, c), min(b, d)
            if hi > lo:
                out.append((lo, hi))
    return merge_ranges(out)
