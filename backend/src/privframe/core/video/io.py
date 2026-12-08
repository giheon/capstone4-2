"""Read and sample frames on the original timeline. The media preparation API is also available here."""
from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from fractions import Fraction
from pathlib import Path

import av
import numpy as np

from privframe.core.contracts import VideoAsset
from privframe.core.video.preprocess.media import (
    VideoError as VideoError,
)
from privframe.core.video.preprocess.media import (
    ffprobe_json as ffprobe_json,
)
from privframe.core.video.preprocess.media import (
    main_video as main_video,
)
from privframe.core.video.preprocess.media import (
    make_proxy as make_proxy,
)
from privframe.core.video.preprocess.media import (
    prepare as prepare,
)
from privframe.core.video.preprocess.media import (
    probe as probe,
)
from privframe.core.video.preprocess.media import (
    read_pts as read_pts,
)
from privframe.core.video.preprocess.media import (
    rotation_cw as rotation_cw,
)
from privframe.core.video.preprocess.media import (
    sha256_file as sha256_file,
)
from privframe.core.video.preprocess.media import (
    upright as upright,
)


def frame_times(pts: list[int], time_base: tuple[int, int]) -> list[float]:
    """Seconds from the first frame for every frame index."""
    base = Fraction(*time_base)
    return [float((p - pts[0]) * base) for p in pts]


def load_times(asset: VideoAsset) -> list[float]:
    return frame_times(json.loads(Path(asset.pts_path).read_text(encoding="utf-8")), asset.meta.time_base)


def sample_indices(times: list[float], fps: float, start: int = 0, end: int | None = None) -> list[int]:
    """Frame indices to analyse at about `fps` between frame `start` and `end` (inclusive)."""
    last = len(times) - 1 if end is None else end
    if last < start:
        return []
    step = 1.0 / max(fps, 0.1)
    out, next_t = [], times[start]
    for index in range(start, last + 1):
        if times[index] + 1e-9 >= next_t:
            out.append(index)
            # advance on the ideal grid, not from the chosen frame, so the average rate is `fps`
            # (12 fps from a 30 fps video takes every 2nd and 3rd frame in turn, not every 3rd)
            while next_t <= times[index] + 1e-9:
                next_t += step
    return out


def iter_proxy(asset: VideoAsset, indices: list[int] | None = None, should_stop: Callable[[], bool] | None = None) -> Iterator[tuple[int, np.ndarray]]:
    """Proxy frames in order as (frame index, BGR image). `indices` must be sorted when given."""
    wanted = None if indices is None else set(indices)
    last = None if indices is None else (max(indices) if indices else -1)
    with av.open(asset.proxy.path) as container:
        stream = main_video(container)
        stream.thread_type = "AUTO"
        for index, frame in enumerate(container.decode(stream)):
            if last is not None and index > last:
                break
            if should_stop and should_stop():
                break
            if wanted is None or index in wanted:
                yield index, frame.to_ndarray(format="bgr24")


def read_frame(asset: VideoAsset, index: int, source: str = "proxy") -> np.ndarray:
    """One upright BGR frame by index, from the proxy (fast, small) or the original (full resolution)."""
    index = max(0, min(index, asset.meta.frame_count - 1))
    path = asset.proxy.path if source == "proxy" else asset.meta.path
    rotation = 0 if source == "proxy" else asset.meta.rotation
    pts = read_pts(Path(path))[0]
    with av.open(path) as container:
        stream = main_video(container)
        stream.thread_type = "AUTO"
        target = pts[min(index, len(pts) - 1)]
        container.seek(target, stream=stream, backward=True, any_frame=False)
        image = None
        for frame in container.decode(stream):
            image = frame
            if frame.pts is not None and frame.pts >= target:
                break
        if image is None:
            raise VideoError(f"프레임 {index}을(를) 읽지 못했습니다.")
        return upright(image.to_ndarray(format="bgr24"), rotation)


def index_at(times: list[float], t: float) -> int:
    """The frame shown at time `t` (the last frame whose timestamp is not after it)."""
    import bisect

    return max(0, min(len(times) - 1, bisect.bisect_right(times, t + 1e-9) - 1))


def encode_jpeg(image: np.ndarray, quality: int = 82, max_side: int | None = None) -> bytes:
    import cv2

    if max_side and max(image.shape[:2]) > max_side:
        ratio = max_side / max(image.shape[:2])
        image = cv2.resize(image, (round(image.shape[1] * ratio), round(image.shape[0] * ratio)), interpolation=cv2.INTER_AREA)
    ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise VideoError("JPEG 인코딩에 실패했습니다.")
    return data.tobytes()
