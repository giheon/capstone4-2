"""Attach original frame timestamps to VLM inputs and materialize the selected images."""
from __future__ import annotations

import json
from fractions import Fraction
from pathlib import Path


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
