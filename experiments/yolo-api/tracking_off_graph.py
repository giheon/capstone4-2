"""Run the ordinary Capstone local tracker on fresh archived HTTP boxes, then the live linked graph."""

from __future__ import annotations

import argparse
import base64
import hashlib
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from tracking_off import ON, KINDS, records
from dataset import LOCAL_YOLO_STUDY, inventory, read, write
import run as linked
from privframe.core.video import perception
from privframe.core.video.tracking import yolo_api
from privframe.core.video.tracking.common import candidate
from privframe.core.video.tracking.yolo_client import _detection, encode_frames


def run_video(output, video, code_record):
    raw = output / "videos" / video / "raw"
    baseline_rows = records(ON / video / "perception/yolo-api/samples.jsonl")
    expected = [r["frame_index"] for r in baseline_rows]
    rows = {}
    for file in sorted(raw.glob("[0-9]*.json")):
        batch = read(file)
        for f, result in zip(batch["frames"], batch["results"], strict=True):
            key = (batch["kind"], f)
            assert key not in rows
            rows[key] = (
                result,
                batch["image_sha256"][result["id"]],
                batch["batches"][0]["options"]["min_score"],
            )
    assert len(rows) == len(expected) * len(KINDS)
    models = read(raw / "models.json")
    cursors = dict.fromkeys(KINDS, 0)
    current_frame, current_image, current_sha = None, None, None

    def received_boxes(kind, image, min_score=None, *, settings=None):
        nonlocal current_frame, current_image, current_sha
        f = expected[cursors[kind]]
        result, expected_sha, floor = rows[kind, f]
        if current_frame != f or current_image is not image:
            enc, _ = encode_frames([(f, image)])
            current_sha = hashlib.sha256(base64.b64decode(enc[0]["data"])).hexdigest()
            current_frame, current_image = f, image
        assert current_sha == expected_sha and min_score == floor
        assert result["id"] == f"f{f:08d}" and image.shape[:2] == (result["height"], result["width"])
        class_id, name = next(iter(models[kind]["classes"].items()))
        detections = [
            _detection(d, result["width"], result["height"], class_id, name, result["id"], None)
            for d in result["detections"]
        ]
        cursors[kind] += 1
        return [(d.box, d.score) for d in detections]

    original = perception.detect_and_track

    def from_received(asset, times, segments, profile, **options):
        assert candidate(profile, "perception.tracker").ref == "botsort"
        # Only the detector input is replayed. Local filtering, tracking, interpolation,
        # grouping, OCR, candidate checks and VLMs all run through the production code.
        with patch.object(yolo_api, "detect_frame", received_boxes):
            tracks = original(asset, times, segments, profile, **options)
        assert all(n == len(expected) for n in cursors.values())
        write(
            raw.parent / "local-tracking-input.json",
            dict(
                source_sha256=row["sha256"],
                kind_frames_consumed=cursors,
                tracker="botsort",
                dataset_pngs_rechecked=len(expected),
                stage="original tracking.detect_and_track",
            ),
        )
        return tracks

    row = next(r for r in inventory() if r["registered"] and r["id"] == video)
    assert row["sha256"] == read(raw.parent / "capture.json")["source_sha256"]
    with patch.object(perception, "detect_and_track", from_received):
        status = linked.run_one(row, output / "verified", code_record, profile_id=LOCAL_YOLO_STUDY)
    if status == "failed":
        raise RuntimeError(f"{video} live graph failed; see the preserved case traceback")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--one", nargs=2, metavar=("VIDEO", "CODE"))
    p.add_argument("--workers", type=int, default=3)
    a = p.parse_args()
    output = a.output.resolve()
    if a.one:
        run_video(output, *a.one)
        return
    rows = inventory()
    write(output / "verified/inventory.json", rows)
    code = linked.provenance(output / "verified", LOCAL_YOLO_STUDY)
    pending = {r["id"] for r in rows if r["registered"]}
    active = {}
    errors = []
    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        while pending or active:
            for v in sorted(pending):
                if len(active) >= a.workers:
                    break
                if (output / "videos" / v / "capture.json").is_file():
                    cmd = [sys.executable, str(Path(__file__).resolve()), str(output), "--one", v, code]
                    active[v] = pool.submit(subprocess.run, cmd, check=True)
                    pending.remove(v)
            for v, job in list(active.items()):
                if job.done():
                    if job.exception():
                        errors.append(v)
                    del active[v]
            if pending or active:
                time.sleep(2)
    if errors:
        raise SystemExit("Failed: " + ", ".join(errors))


if __name__ == "__main__":
    main()
