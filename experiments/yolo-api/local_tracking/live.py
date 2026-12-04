"""Run the service detection entry point with live stateless requests and retain each original response."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from inputs import IDS, PREVIOUS, experiment_output, profile, read, video_data, write
from privframe.core.video import perception
from privframe.core.video.perception import yolo_api
from privframe.core.video.perception.tracking import KINDS
from tracking_off import has_id, records


def run(video, out):
    started = datetime.now(UTC).isoformat()
    previous, asset, times, old_segments = video_data(video)
    path = out / "videos" / video
    remote = path / "api"
    local = profile("service-yolo-local-v2")
    segments = perception.find_segments(asset, times, local)
    if segments != old_segments:
        raise ValueError(f"{video}: scene boundaries or keyframes changed")
    signature = yolo_api.cache_signature()
    tracks = perception.detect_and_track(
        asset, times, segments, local, evidence_dir=remote, expected_signature=signature
    )
    write(path / "live-tracks.json", [tr.model_dump() for tr in tracks])
    write(path / "segments.json", [s.model_dump() for s in segments])
    source = PREVIOUS / "videos" / video / "raw"
    old = {}
    for batch in sorted(source.glob("[0-9]*.json")):
        data = read(batch)
        for f, row in zip(data["frames"], data["results"], strict=True):
            old[f, data["kind"]] = (row, data["image_sha256"][row["id"]])
    identical = dict.fromkeys(KINDS, 0)
    samples = records(remote / "samples.jsonl")
    assert len(old) == 3 * len(samples) and len({s["frame_index"] for s in samples}) == len(samples)
    for s in samples:
        for k in KINDS:
            row, sha = old[s["frame_index"], k]
            new = s["raw"][k]
            assert sha == s["png_sha256"] and new["id"] == row["id"] and not has_id(new)
            identical[k] += new == row
    batches = records(remote / "batches.jsonl")
    assert all(b["tracking_request"] is None and b["response_meta"].get("track") is None for b in batches)
    write(
        path / "live-check.json",
        dict(
            start=started,
            end=datetime.now(UTC).isoformat(),
            profile=local.id,
            config_hash=local.config_hash,
            signature=signature,
            models_equal=signature["models"] == read(source / "models.json"),
            source_sha256=asset.meta.sha256,
            pngs_checked=len(samples),
            identical_response_rows=identical,
            stateless_batches=len(batches),
            server_ids=0,
            segments_equal=True,
        ),
    )
    print(video, len(samples), identical, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=experiment_output)
    parser.add_argument("--ids", nargs="+", choices=IDS, default=IDS)
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(lambda video: run(video, args.out), args.ids))
