"""Cross the OCR read interval and linker on the same captured real readings."""

from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path

from inputs import IDS, experiment_output, profile, read, video_data, write
from measure import annotations, compare, measure
from replay import replay_text


def compare_video(video, out):
    case, asset, times, segments = video_data(video)
    gold = annotations(video, Path(asset.meta.path))
    raw = read(out / "videos" / video / "ocr-input.json")
    spec = profile("service-yolo")
    part = spec.part("perception.ocr")
    arms = {}
    for interval in (1.0, 0.5):
        for method in ("legacy", "spatial-v2"):
            options = {"interval_s": interval, "tracking": method}
            slot = replace(part, candidate=replace(part.candidate, options=options))
            trial = replace(spec, parts={**spec.parts, "perception.ocr": slot})
            tracks, items = replay_text(asset, times, segments, trial, raw, legacy=interval == 1.0)
            score = measure(gold, tracks, [], times, segments)
            name = f"{method}-{interval:g}s"
            if not arms:
                baseline = score
            arms[name] = dict(
                measures=score[0]["totals"]["text"],
                text_tracks=len(items),
                id_continuity=compare(baseline, score)["same_track"]["text"],
            )
    write(out / "videos" / video / "ocr-ablation.json", arms)
    print(video, {k: v["measures"]["location"] for k, v in arms.items()}, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=experiment_output)
    parser.add_argument("--ids", nargs="+", choices=IDS, default=IDS)
    args = parser.parse_args()
    for video in args.ids:
        compare_video(video, args.out)
