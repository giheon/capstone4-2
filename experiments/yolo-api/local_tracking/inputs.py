"""Paired inputs for the local tracking study. Paths are relative to the checkout."""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "experiments/linked-v2"))
sys.path.insert(0, str(ROOT / "experiments/yolo-api"))

from dataset import read, write  # noqa: E402
from tracking_off import asset_for  # noqa: E402
from privframe.core.contracts import SegmentInfo  # noqa: E402
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve  # noqa: E402
from privframe.core.video import io  # noqa: E402
from privframe.core.video.analysis.text_plate import ocr as text  # noqa: E402

STUDIES = ROOT / "data/experiments/video"
PREVIOUS = STUDIES / "yolo-api-tracking-off-20261204"
ARCHIVED_RUNS = (
    STUDIES / "local-tracking-v2-20261204",
    STUDIES / "local-tracking-v2-validation-20261204",
)
IDS = ("D01", "R01", "R02", "R03", "R04", "S01", "S02", "S04", "S05")


def experiment_output(value: str) -> Path:
    """Write new runs and derived files outside the preserved result folders."""
    path = Path(value).resolve()
    if any(path.is_relative_to(archive.resolve()) for archive in (*ARCHIVED_RUNS, PREVIOUS)):
        raise argparse.ArgumentTypeError(f"{path} is a preserved experiment. Use a separate --out directory.")
    return path


def profile(name):
    path = ROOT / "configs/pipeline"
    return resolve(load_catalog(path), load_profile(path, name))


def video_data(video):
    where = PREVIOUS / "verified/videos" / video
    case = where / read(where / "latest.json")["attempt"]
    asset = asset_for(case)
    times = io.frame_times(read(case / "pts.json"), asset.meta.time_base)
    segments = [SegmentInfo.model_validate(s) for s in read(case / "perception/segments.json")]
    return case, asset, times, segments


def capture_ocr(video, out):
    case, asset, times, segments = video_data(video)
    reader = text.text_reader(profile("service-yolo"))
    legacy, dense = [], []
    for s in segments:
        sampled = io.sample_indices(times, 12, s.start_frame, s.end_frame)
        legacy.extend(text.ocr_frames(times, sampled))
        dense.extend(text.ocr_frames(times, sampled, interval=0.5))
    frames = {}
    for f, image in io.iter_proxy(asset, sorted(set(legacy) | set(dense))):
        frames[str(f)] = dict(
            proxy_bgr_sha256=hashlib.sha256(image.tobytes()).hexdigest(), readings=reader.read(image)
        )
    write(
        out / "videos" / video / "ocr-input.json",
        dict(
            source_sha256=asset.meta.sha256,
            proxy_sha256=io.sha256_file(case / "proxy.mp4"),
            time_base=asset.meta.time_base,
            old_frames=legacy,
            new_frames=dense,
            frames=frames,
        ),
    )
    print(video, len(legacy), len(dense), "OCR", flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--ids", nargs="+", default=IDS, choices=IDS)
    cli.add_argument("--out", required=True, type=experiment_output)
    args = cli.parse_args()
    cv2.setNumThreads(1)
    for video in args.ids:
        capture_ocr(video, args.out)
