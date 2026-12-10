"""Presentation videos: run an off-the-shelf model locally on every frame of one video (free).

  face-yolo   open-source YOLOv12-L face (`yolov12l-face.pt`, the team's fine-tuning baseline; Ultralytics,
              imgsz 1280, conf 0.25 as in YOLO_face_finetuning/report.md). Needs ultralytics, which the project
              does not install: run it in a throwaway environment (`uv run --no-project --with ultralytics ...`).
  plate-oim   open-image-models `yolo-v9-t-384-license-plate-end2end` (the plate model the local profiles used,
              conf_thresh 0.2 as in core/video/models.py, CPU). Runs in the project environment.
Writes the common JSON render.py reads: {"model", "settings", "video", "frames": {"<frame>": [[x, y, w, h, score], ...]}}.
Usage: python detect_local.py face-yolo <video> <out.json> --weights <yolov12l-face.pt>
       python detect_local.py plate-oim <video> <out.json>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path


def face_yolo(video: Path, weights: Path, device: str) -> tuple[dict, dict, dict]:
    from ultralytics import YOLO, settings
    import ultralytics

    settings.update({"sync": False})  # no usage analytics (run with YOLO_CONFIG_DIR in a scratch folder)
    model = YOLO(str(weights))
    frames: dict[str, list] = {}
    for index, result in enumerate(model.predict(source=str(video), stream=True, imgsz=1280, conf=0.25, device=device, verbose=False)):
        frames[str(index)] = [[*map(float, (x0, y0, x1 - x0, y1 - y0)), float(c)] for (x0, y0, x1, y1), c in zip(result.boxes.xyxy.tolist(), result.boxes.conf.tolist())]
        if index % 300 == 0:
            print(f"  {index}", flush=True)
    info = {"source": "open-source YOLOv12-L face (Ultralytics)", "file": weights.name, "weights_sha256": hashlib.sha256(weights.read_bytes()).hexdigest(), "ultralytics": ultralytics.__version__}
    return info, {"imgsz": 1280, "conf": 0.25, "iou": 0.7, "device": device}, frames


def plate_oim(video: Path) -> tuple[dict, dict, dict]:
    import cv2
    from open_image_models import create_detector

    ref = "yolo-v9-t-384-license-plate-end2end"
    model = create_detector(ref, conf_thresh=0.2, providers=["CPUExecutionProvider"])
    capture = cv2.VideoCapture(str(video))
    frames: dict[str, list] = {}
    index = 0
    while True:
        ok, image = capture.read()
        if not ok:
            break
        frames[str(index)] = [[float(b.x1), float(b.y1), float(b.x2 - b.x1), float(b.y2 - b.y1), float(f.confidence)] for f in model.predict(image) for b in [f.bounding_box]]
        index += 1
    capture.release()
    return {"source": "open-image-models (off-the-shelf plate detector)", "ref": ref}, {"conf_thresh": 0.2, "providers": "CPU"}, frames


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("kind", choices=["face-yolo", "plate-oim"])
    parser.add_argument("video", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--weights", type=Path)
    parser.add_argument("--device", default="mps")
    args = parser.parse_args()
    started = time.time()
    if args.kind == "face-yolo":
        model, settings, frames = face_yolo(args.video, args.weights, args.device)
    else:
        model, settings, frames = plate_oim(args.video)
    settings["seconds"] = round(time.time() - started, 1)
    out = {"model": model, "settings": settings, "video": {"name": args.video.name, "sha256": hashlib.sha256(args.video.read_bytes()).hexdigest(), "frame_count": len(frames)}, "frames": frames}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(f"→ {args.out} · 프레임 {len(frames)} · 검출 {sum(len(v) for v in frames.values())} · {settings['seconds']}초")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
