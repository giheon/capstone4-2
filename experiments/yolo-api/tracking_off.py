"""Capture a paired, stateless run of all three image endpoints on the archived service frames."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from fractions import Fraction
from itertools import groupby, islice
from pathlib import Path

from privframe.core.contracts import Proxy, VideoAsset
from privframe.core.video import io
from privframe.core.video.perception.yolo_client import YoloClient, encode_frames

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "experiments/linked-v2"))
from dataset import read, write  # noqa: E402

ON = ROOT / "data/experiments/video/linked-v2-yolo-20261204/detector/_prepare"
KINDS = ("face", "person", "plate")


def records(path):
    with path.open() as stream:
        return [json.loads(line) for line in stream if line.strip()]


def asset_for(source):
    registered = read(source / "run.json")["source"]
    meta, pts = io.probe(ROOT / registered["paths"][0])
    proxy, proxy_pts = io.probe(source / "proxy.mp4")
    a, b = Fraction(*meta.time_base), Fraction(*proxy.time_base)
    if not (
        registered["sha256"] == meta.sha256
        and pts == read(source / "pts.json")
        and len(pts) == len(proxy_pts)
        and all((i - pts[0]) * a == (j - proxy_pts[0]) * b for i, j in zip(pts, proxy_pts))
    ):
        raise ValueError("Source, proxy, or PTS does not match the tracking-on run")
    return VideoAsset(
        meta=meta,
        pts_path=str(source / "pts.json"),
        proxy=Proxy(
            path=str(source / "proxy.mp4"),
            width=proxy.width,
            height=proxy.height,
            scale=proxy.height / meta.display_height,
            frame_count=len(pts),
            pts_identical=True,
        ),
    )


def has_id(value):
    if isinstance(value, list):
        return any(has_id(v) for v in value)
    if isinstance(value, dict):
        return any(
            (k in {"track_id", "bytetrack_id"} and v is not None) or has_id(v) for k, v in value.items()
        )
    return False


def boxes(row):
    return sorted((tuple(d["box"]), d["class_id"], d["class_name"], d["score"]) for d in row["detections"])


def capture(video, output):
    source = ON / video
    raw = source / "perception/yolo-api"
    folder = output / "videos" / video / "raw"
    folder.mkdir(parents=True, exist_ok=True)
    asset = asset_for(source)
    paired = records(raw / "samples.jsonl")
    by_frame = {r["frame_index"]: r for r in paired}
    indices = list(by_frame)
    segments = read(source / "perception/segments.json")
    expected = [
        i
        for s in segments
        for i in io.sample_indices(
            io.frame_times(read(source / "pts.json"), asset.meta.time_base),
            12,
            s["start_frame"],
            s["end_frame"],
        )
    ]
    assert indices == expected and len(indices) == len(paired)
    batches = records(raw / "batches.jsonl")
    by_batch = groupby(batches, key=lambda row: (row["segment"], tuple(row["frames"])))
    models_on = read(raw / "models.json")
    counts, matches, previous = Counter(), Counter(), Counter()
    completed = 0
    with YoloClient.from_env() as client, closing(io.iter_proxy(asset, indices)) as frames:
        models = {k: client.model(k) for k in KINDS}
        for k in KINDS:
            for key in ("id", "weights_sha256", "defaults", "classes", "vehicle"):
                assert models[k].get(key) == models_on[k].get(key), (video, k, key)
        write(folder / "models.json", models)
        for batch_no, ((segment, group), calls) in enumerate(by_batch):
            calls = list(calls)
            assert sorted(c["kind"] for c in calls) == sorted(KINDS), (video, group)
            images = list(islice(frames, len(group)))
            assert [f for f, _ in images] == list(group)
            encoded = encode_frames(images)
            shas = {im["id"]: hashlib.sha256(base64.b64decode(im["data"])).hexdigest() for im in encoded[0]}
            assert all(by_frame[f]["png_sha256"] == shas[by_frame[f]["id"]] for f in group)
            for c in calls:
                k = c["kind"]
                opts = c["options"]
                file = folder / f"{batch_no:04}-{k}.json"
                if not file.is_file():
                    client.detect(
                        k, encoded, min_score=opts["min_score"], imgsz=opts["imgsz"], track_session=None
                    )
                    new_batches = client.batches
                    assert all(
                        r["tracking_request"] is None
                        and r["options"] == opts
                        and r["response_meta"].get("track") is None
                        for r in new_batches
                    )
                    assert [f for r in new_batches for f in r["frames"]] == list(group)
                    timestamp = datetime.now(timezone.utc).isoformat()
                    write(
                        file,
                        dict(
                            received=timestamp,
                            segment=segment,
                            kind=k,
                            source_sha256=asset.meta.sha256,
                            frames=group,
                            image_sha256=shas,
                            batches=new_batches,
                            results=[client.last_raw[k][f] for f in group],
                        ),
                    )
                saved = read(file)
                assert saved["image_sha256"] == shas and saved["frames"] == list(group) and saved["kind"] == k
                assert saved["source_sha256"] == asset.meta.sha256 and not has_id(saved["results"])
                for r in saved["batches"]:
                    assert r["tracking_request"] is None and r["response_meta"].get("track") is None
                    assert (
                        r["options"] == opts
                        and r["response_meta"]["model"]["weights_sha256"] == models[k]["weights_sha256"]
                    )
                assert len(saved["results"]) == len(group)
                for f, row in zip(group, saved["results"], strict=True):
                    old = by_frame[f]["raw"][k]
                    assert row["id"] == old["id"] and (row["width"], row["height"]) == (
                        old["width"],
                        old["height"],
                    )
                    counts[k] += len(row["detections"])
                    previous[k] += len(old["detections"])
                    matches[k] += boxes(row) == boxes(old)
                completed += len(saved["batches"])
        assert next(frames, None) is None
    write(
        folder.parent / "capture.json",
        dict(
            id=video,
            source_sha256=asset.meta.sha256,
            samples=len(paired),
            frames=asset.meta.frame_count,
            http_batches=completed,
            raw_boxes=counts,
            tracking_on_raw_boxes=previous,
            identical_box_frames=matches,
            tracking_request=False,
            server_track_ids=0,
            all_input_png_hashes_match=True,
        ),
    )
    print(video, "capture complete", completed, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--ids", nargs="+", default=["R02", "D01", "S05", "R01", "S02", "R03", "S01", "S04", "R04"]
    )
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(capture, v, args.output.resolve()) for v in args.ids]
        for f in futures:
            f.result()
