"""Render the detector and OCR tracks recorded by a linked-v2 run on its exact proxy frames."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
from collections import defaultdict
from fractions import Fraction
from pathlib import Path
from uuid import uuid4

import av
import cv2
import numpy as np

from dataset import ROOT, read, write
from privframe.core.contracts import Track
from privframe.core.video.io import probe, read_pts, sha256_file
from privframe.core.video.perception.common import box_at

# OpenCV uses BGR. Boxes are in the picture area; the legend lives in a separate footer.
COLORS = {"face": (56, 208, 255), "person": (104, 227, 108), "plate": (223, 122, 250), "text": (250, 195, 68)}
SHORT = {"face": "F", "person": "B", "plate": "LP", "text": "TXT"}
FOOTER = 36


def track_labels(understanding):
    labels = {t["id"]: {"kind": t["kind"]} for t in understanding["tracks"]}
    for person in understanding["linked_observations"]["people"]:
        for track_id in person["track_ids"]:
            labels[track_id].update(source_person=person["source_person_id"], person=person["person_id"])
    for obj in [*understanding["plates"], *understanding["texts"]]:
        for track_id in obj["tracks"]:
            labels[track_id]["target"] = obj["id"]
            if obj.get("attached_person"):
                labels[track_id]["attached_person"] = obj["attached_person"]
    for verdict in understanding["checks"]:
        for track_id in verdict["tracks"]:
            labels[track_id]["verification"] = verdict["status"]
    for track_id, entry in labels.items():
        target = entry.get("target", "")
        if "source_person" in entry:
            target = entry["source_person"]
            if target != entry["person"]:
                target += ">" + entry["person"]
        state = entry.get("verification", "")
        suffix = f" [{state}]" if state in {"excluded", "uncertain"} else ""
        entry["label"] = f"{SHORT[entry['kind']]} {track_id} {target}".strip() + suffix
    return labels


def overlays(understanding, labels, frame_count):
    projected = defaultdict(list)
    scenes = {s["id"]: s for s in understanding["segments"]}
    for data in understanding["tracks"]:
        track = Track.model_validate(data)
        seg = scenes[track.segment]
        direct = {p.f for p in track.points if p.score > 0}
        if not track.points:
            continue
        start = max(0, track.points[0].f, seg["start_frame"])
        end = min(frame_count - 1, track.points[-1].f, seg["end_frame"])
        for frame in range(start, end + 1):
            box = box_at(track, frame)  # exact saved point or Capstone's within-track linear interpolation
            if box is not None:
                projected[frame].append((box, labels[track.id], frame in direct))
    return projected


def draw_box(picture, box, entry, direct, scale):
    height, width = picture.shape[:2]
    x, y, w, h = box
    x0, y0 = max(0, round(x * scale)), max(0, round(y * scale))
    x1, y1 = min(width - 1, round((x + w) * scale)), min(height - 1, round((y + h) * scale))
    if x1 <= x0 or y1 <= y0:
        return
    color = COLORS[entry["kind"]]
    if direct:
        cv2.rectangle(picture, (x0, y0), (x1, y1), color, 2)
    else:
        for x in range(x0, x1 + 1, 13):
            for y in (y0, y1):
                cv2.line(picture, (x, y), (min(x + 7, x1), y), color, 1)
        for y in range(y0, y1 + 1, 13):
            for x in (x0, x1):
                cv2.line(picture, (x, y), (x, min(y + 7, y1)), color, 1)
    font = cv2.FONT_HERSHEY_SIMPLEX
    label = entry["label"]
    tw, th = cv2.getTextSize(label, font, 0.42, 1)[0]
    left = max(0, min(x0, width - tw - 5))
    baseline = max(th + 4, y0 - 3) if entry["kind"] != "face" else min(height - 4, max(th + 4, y1 + th + 3))
    cv2.rectangle(picture, (left, baseline - th - 3), (left + tw + 4, baseline + 3), (28, 30, 33), -1)
    cv2.putText(picture, label, (left + 2, baseline), font, 0.42, color, 1, cv2.LINE_AA)


def encode(case, output, meta, pts, understanding, labels):
    proxy = case / "proxy.mp4"
    boxes = overlays(understanding, labels, len(pts))
    scenes = {s["start_frame"]: s["id"] for s in understanding["segments"]}
    tb = Fraction(*meta.time_base)
    maps = {"direct": 0, "interpolated": 0}
    with (
        av.open(str(proxy)) as source,
        av.open(
            str(output), "w", options={"movflags": "+faststart", "video_track_timescale": str(tb.denominator)}
        ) as sink,
    ):
        src = source.streams.video[0]
        width, height = src.width, src.height
        stream = sink.add_stream(
            "libx264",
            rate=src.average_rate or Fraction(meta.avg_frame_rate),
            options={"preset": "veryfast", "crf": "20", "threads": "3"},
        )
        stream.width, stream.height, stream.pix_fmt = width, height + FOOTER, "yuv420p"
        stream.time_base = stream.codec_context.time_base = tb
        canvas = np.empty((height + FOOTER, width, 3), dtype=np.uint8)
        scale = height / meta.display_height  # the inverse of tracking.py's original-coordinate conversion
        first_proxy_pts = None
        proxy_equal = True
        scene = ""
        count = 0
        for frame in source.decode(src):
            if count >= len(pts):
                raise ValueError("프록시 프레임 수가 실행 원본보다 많습니다.")
            offset = pts[count] - pts[0]
            if first_proxy_pts is None:
                first_proxy_pts = frame.pts
            proxy_equal &= (frame.pts - first_proxy_pts) * frame.time_base == offset * tb
            canvas[:height] = frame.to_ndarray(format="bgr24")
            canvas[height:] = (28, 30, 33)
            scene = scenes.get(count, scene)
            for box, entry, direct in boxes[count]:
                draw_box(canvas[:height], box, entry, direct, scale)
                maps["direct" if direct else "interpolated"] += 1
            status = f"{case.parent.name}  {scene}   f{count}/{len(pts) - 1}   {float(offset * tb):.3f}s"
            cv2.putText(
                canvas,
                status,
                (12, height + 23),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.50,
                (242, 242, 242),
                1,
                cv2.LINE_AA,
            )
            legend = "F face   B body   LP plate   TXT OCR   |   solid: observed   dashed: interpolated"
            cv2.putText(
                canvas,
                legend,
                (width - cv2.getTextSize(legend, cv2.FONT_HERSHEY_SIMPLEX, 0.43, 1)[0][0] - 12, height + 23),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.43,
                (220, 220, 220),
                1,
                cv2.LINE_AA,
            )
            result = av.VideoFrame.from_ndarray(canvas, format="bgr24")
            result.pts, result.time_base = offset, tb
            for packet in stream.encode(result):
                sink.mux(packet)
            count += 1
        if count != len(pts):
            raise ValueError("프록시와 원본의 프레임 수가 다릅니다.")
        for packet in stream.encode():
            sink.mux(packet)
    saved_pts, saved_tb = read_pts(output)
    if len(saved_pts) != count or any(p * saved_tb != (q - pts[0]) * tb for p, q in zip(saved_pts, pts)):
        raise ValueError("검출 영상의 타임스탬프가 원본과 일치하지 않습니다.")
    return {
        "frames": count,
        "picture_size": [width, height],
        "footer_height": FOOTER,
        "proxy_time_matches_original": bool(proxy_equal),
        "boxes_per_frame_summed": maps,
        "original_display_size": [meta.display_width, meta.display_height],
        "display_to_proxy_scale": scale,
        "original_time_base": list(meta.time_base),
        "original_first_pts": pts[0],
        "output_time_base": [saved_tb.numerator, saved_tb.denominator],
    }


def ensure_detection_video(case: Path) -> Path:
    """Return a verified local MP4. Equal rendering inputs across attempts can share one immutable MP4."""
    case = Path(case)
    review = case / "review"
    review.mkdir(exist_ok=True)
    dest, manifest = review / "detections.mp4", review / "detections.json"
    run = read(case / "run.json")
    u = read(case / "understanding.json")
    labels = track_labels(u)
    spec = {
        "video_id": run["id"],
        "source_sha256": run["source"]["sha256"],
        "proxy_sha256": sha256_file(case / "proxy.mp4"),
        "pts_sha256": sha256_file(case / "pts.json"),
        "renderer_sha256": sha256_file(Path(__file__)),
        "track_content_sha256": hashlib.sha256(json.dumps(u["tracks"], sort_keys=True).encode()).hexdigest(),
        "segments": [[s["id"], s["start_frame"], s["end_frame"]] for s in u["segments"]],
        "track_labels": labels,
    }
    temp = review / f".detections-{uuid4().hex}.mp4"
    try:
        others = sorted(p for p in case.parent.glob("*/review/detections.json") if p != manifest)
        for record_file in [manifest, *others]:
            if not record_file.is_file():
                continue
            record = read(record_file)
            movie = record_file.with_suffix(".mp4")
            if (
                record.get("inputs") != spec
                or not movie.is_file()
                or sha256_file(movie) != record.get("output_sha256")
            ):
                continue
            if record_file != manifest:
                try:
                    os.link(movie, temp)
                except OSError:
                    shutil.copy2(movie, temp)
                temp.replace(dest)
                write(manifest, record)
            return dest
        original = next((ROOT / name for name in run["source"]["paths"] if (ROOT / name).is_file()), None)
        if original is None:
            raise FileNotFoundError(f"{run['id']} 원본 파일을 찾지 못했습니다.")
        meta, original_pts = probe(original)
        pts = read(case / "pts.json")
        if meta.sha256 != spec["source_sha256"] or pts != original_pts:
            raise ValueError(f"{run['id']} 실행에 기록된 원본 SHA-256 또는 PTS와 다릅니다.")
        verification = encode(case, temp, meta, pts, u, labels)
        output_sha = sha256_file(temp)
        temp.replace(dest)
        write(
            manifest,
            {
                "inputs": spec,
                "video": verification,
                "output_sha256": output_sha,
                "basis": "실행 프록시에 최종 understanding.json에 보존된 face·person·plate·text 트랙을 표시한 무음 검수 영상. 좌표는 원본 표시 방향의 픽셀에서 지각 파이프라인의 프록시 배율로 환산.",
                "legend": "실선은 score > 0인 직접 관측점. 점선은 score 0의 저장된 보간점 또는 같은 장면·트랙의 1초 이내 두 점 사이 프레임의 보간. 트랙 양 끝 바깥으로 연장하지 않음.",
                "ids": "F 얼굴 · B 몸 · LP 번호판 · TXT OCR. T 및 TX는 원 검출 트랙, person-ID는 인물 VLM이 참조한 원그룹. A>B는 원그룹에서 최종 처리 그룹으로의 변경. 제외·불확실 후보는 각각 excluded·uncertain으로 표시.",
            },
        )
        return dest
    finally:
        temp.unlink(missing_ok=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("output", type=Path, help="linked-v2 run collection")
    cli.add_argument("--ids", nargs="+", help="limit to these dataset videos")
    args = cli.parse_args()
    for video in sorted((args.output / "videos").iterdir()):
        if args.ids and video.name not in args.ids:
            continue
        for run in sorted(video.glob("*/run.json")):
            if read(run)["status"] == "received":
                print(ensure_detection_video(run.parent), flush=True)
