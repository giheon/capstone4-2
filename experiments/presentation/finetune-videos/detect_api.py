"""Presentation videos: run the team YOLO API (fine-tuned models) on every frame of one video (free: team server).

Uploads the video once as a video job (`POST /v1/{faces|plates}/videos?frame_step=1&track=false`) with the server's
default score floor and input size, waits, and writes the detections of every frame as JSON in the common format
render.py reads: {"model", "settings", "video", "frames": {"<frame>": [[x, y, w, h, score], ...]}}.
The server address and key come from .env (PLATE_API_URL, PLATE_API_KEY) and are never printed.
Usage (repository root): uv run --no-sync python experiments/presentation/finetune-videos/detect_api.py faces <video> <out.json>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path

from privframe.core.video.tracking.yolo_client import YoloClient


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("target", choices=["faces", "plates"])
    parser.add_argument("video", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()

    client = YoloClient.from_env()
    http = client._http
    http.timeout = 600
    model = http.get(f"v1/{args.target}/model").json()
    params = {"frame_step": 1, "track": "false", "filename": args.video.name}
    while True:
        with args.video.open("rb") as handle:
            response = http.post(f"v1/{args.target}/videos", params=params, content=handle, headers={"Content-Type": "application/octet-stream"})
        if response.status_code != 409:
            break
        wait = int(response.headers.get("Retry-After", 5))
        print(f"서버가 다른 작업 중 · {wait}초 뒤 다시 보냄", flush=True)
        time.sleep(wait)
    response.raise_for_status()
    job = response.json()["job_id"]
    while (state := http.get(f"v1/jobs/{job}").json())["status"] == "running":
        progress = state.get("progress") or {}
        print(f"  {progress.get('done')}/{progress.get('total')}", flush=True)
        time.sleep(3)
    if state["status"] != "done":
        raise SystemExit(f"작업 실패: {state.get('error')}")
    result = http.get(f"v1/jobs/{job}/result").json()
    http.delete(f"v1/jobs/{job}")
    client.close()

    frames = {str(f["frame"]): [[*d["box"], d["score"]] for d in f["detections"]] for f in result["frames"]}
    out = {
        "model": {"source": "team YOLO API", "target": args.target, **result.get("model", {}),
                  "vehicle": model.get("vehicle", {}).get("id") if isinstance(model.get("vehicle"), dict) else None},
        "settings": {"frame_step": 1, "track": False, "min_score": model.get("defaults", {}).get("min_score"),
                     "imgsz": result.get("model", {}).get("imgsz"), "runtime": result.get("runtime")},
        "video": {**result.get("video", {}), "name": args.video.name,
                  "sha256": hashlib.sha256(args.video.read_bytes()).hexdigest()},
        "frames": frames,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    total = sum(len(v) for v in frames.values())
    print(f"→ {args.out} · 프레임 {len(frames)} · 검출 {total} · 서버 {result.get('timing_sec', {}).get('total')}초")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
