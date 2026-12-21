"""Presentation videos: draw "before" and "after" detections on a video (free, local).

Reads two detection files in the common JSON format (detect_local.py / detect_api.py) and writes three H.264 videos:
  <prefix>_1_파인튜닝전.mp4   the source with the before model's boxes and a banner (model, count in this frame)
  <prefix>_2_파인튜닝후.mp4   the same with the after model's boxes
  <prefix>_3_좌우비교.mp4      one 1920×1080 screen: before on the left, after on the right, same frame, with the
                               count of each frame and whole-video statistics under the panes
and <prefix>_통계.json with the whole-video numbers.
Both models' boxes pass the same filter first (--min-score/--min-side/--min-aspect: the service's detector entry rule).
With --gold, the statistics file also records how many visible gold boxes each model found (IoU >= --iou); the screen does not show it.
Usage (repository root): uv run --no-sync python experiments/presentation/finetune-videos/render.py --video ... --before ... --after ...
       --title ... --before-label ... --after-label ... --noun 번호판 --note ... --out-dir ... --prefix 번호판_S05
       --min-score 0.3 --min-side 2 --min-aspect 1.2 --gold evalsets/privframe-v0/S05/gold_visual.csv --gold-kind plate
"""
from __future__ import annotations

import argparse
import csv
import json
import subprocess
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONT = "/System/Library/Fonts/AppleSDGothicNeo.ttc"
REGULAR, MEDIUM, BOLD, EXTRABOLD = 0, 2, 6, 14
BEFORE = (40, 160, 255)  # BGR: orange
AFTER = (90, 220, 60)  # BGR: green
BG = (21, 17, 15)
W, H = 1920, 1080
GAP = 16
PANE_W = (W - 3 * GAP) // 2
PANE_H = round(PANE_W * 9 / 16)
PANE_Y = 250


def font(size: int, face: int = MEDIUM) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT, size, index=face)


def rgb(bgr: tuple[int, int, int]) -> tuple[int, int, int]:
    return bgr[2], bgr[1], bgr[0]


def text_layer(size: tuple[int, int], items: list[tuple[tuple[int, int], str, ImageFont.FreeTypeFont, tuple[int, int, int], str]], fill: tuple[int, int, int, int] | None = None) -> np.ndarray:
    """An RGBA layer (as BGRA numpy) with the given texts; anchor 'la' left, 'ma' centre, 'ra' right."""
    image = Image.new("RGBA", size, fill or (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    for xy, text, typeface, colour, anchor in items:
        draw.text(xy, text, font=typeface, fill=(*colour, 255), anchor=anchor)
    return cv2.cvtColor(np.array(image), cv2.COLOR_RGBA2BGRA)


def paste(canvas: np.ndarray, layer: np.ndarray, x: int, y: int) -> None:
    h, w = layer.shape[:2]
    region = canvas[y : y + h, x : x + w]
    alpha = layer[:, :, 3:4].astype(np.float32) / 255
    region[:] = (layer[:, :, :3] * alpha + region * (1 - alpha)).astype(np.uint8)


def boxes(image: np.ndarray, found: list[list[float]], colour: tuple[int, int, int], thickness: int) -> np.ndarray:
    out = image.copy()
    for x, y, w, h, _ in found:
        cv2.rectangle(out, (round(x), round(y)), (round(x + w), round(y + h)), colour, thickness, cv2.LINE_AA)
    return out


def stats(frames: dict[str, list], count: int) -> dict:
    per = [len(frames.get(str(i), [])) for i in range(count)]
    return {"frames": count, "detections": sum(per), "mean": round(sum(per) / count, 2), "max": max(per), "framesWithAny": round(100 * sum(1 for n in per if n) / count, 1)}


def keep(found: list[list[float]], min_score: float, min_side: float, min_aspect: float | None) -> list[list[float]]:
    """The service's entry rule (core/video/tracking/detection.py MIN_SCORE, yolo_api._eligible), same for both models."""
    return [d for d in found if d[4] >= min_score and d[2] >= min_side and d[3] >= min_side and (min_aspect is None or d[2] >= min_aspect * d[3])]


def gold_boxes(path: Path, kind: str) -> dict[str, list[tuple[float, float, float, float]]]:
    """Visible gold boxes of one kind by frame. Faces: scope face. Plates: object targets whose notes call them a plate
    (번호판), leaving out targets marked as having no visible plate (보이지 않아)."""
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig")))
    if kind == "face":
        chosen = [r for r in rows if r["scope"] == "face"]
    else:
        plates = {r["target"] for r in rows if r["scope"] == "object" and "번호판" in r["note"]} - {r["target"] for r in rows if "보이지 않아" in r["note"]}
        chosen = [r for r in rows if r["target"] in plates]
    out: dict[str, list] = {}
    for r in chosen:
        if r["visible"] == "1":
            out.setdefault(str(int(r["frame"])), []).append((float(r["x"]), float(r["y"]), float(r["w"]), float(r["h"])))
    return out


def iou(a, b) -> float:
    ix = max(0.0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    inter = ix * iy
    return inter / (a[2] * a[3] + b[2] * b[3] - inter) if inter else 0.0


def recall(frames: dict[str, list], gold: dict[str, list], threshold: float) -> dict:
    total = sum(len(g) for g in gold.values())
    found = sum(any(iou(g, d[:4]) >= threshold for d in frames.get(f, [])) for f, gs in gold.items() for g in gs)
    return {"goldBoxes": total, "goldFrames": len(gold), "found": found, "recall": round(100 * found / total, 1), "iou": threshold}


class Writer:
    def __init__(self, path: Path, size: tuple[int, int], fps: float):
        self.proc = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{size[0]}x{size[1]}", "-r", str(fps), "-i", "-",
                                      "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(path)], stdin=subprocess.PIPE)

    def write(self, frame: np.ndarray) -> None:
        self.proc.stdin.write(np.ascontiguousarray(frame).tobytes())

    def close(self) -> None:
        self.proc.stdin.close()
        if self.proc.wait() != 0:
            raise SystemExit("ffmpeg 인코딩 실패")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for name in ("video", "before", "after", "out-dir"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    for name in ("title", "before-label", "after-label", "noun", "note", "prefix"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--min-score", type=float, default=0.0, help="drop boxes below this score (both models)")
    parser.add_argument("--min-side", type=float, default=0.0, help="drop boxes narrower or lower than this (px)")
    parser.add_argument("--min-aspect", type=float, default=None, help="drop boxes with width < this × height (plates)")
    parser.add_argument("--gold", type=Path, help="gold_visual.csv: recall of each model against its visible boxes")
    parser.add_argument("--gold-kind", choices=("face", "plate"))
    parser.add_argument("--iou", type=float, default=0.3, help="a gold box counts as found when a box overlaps it this much")
    args = parser.parse_args()

    rule = (args.min_score, args.min_side, args.min_aspect)
    raw_before = json.loads(args.before.read_text(encoding="utf-8"))
    raw_after = json.loads(args.after.read_text(encoding="utf-8"))
    before = {f: keep(v, *rule) for f, v in raw_before["frames"].items()}
    after = {f: keep(v, *rule) for f, v in raw_after["frames"].items()}
    capture = cv2.VideoCapture(str(args.video))
    fps = capture.get(cv2.CAP_PROP_FPS)
    count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    width, height = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)), int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    summary = {"video": args.video.name, "filter": {"minScore": args.min_score, "minSide": args.min_side, "minAspect": args.min_aspect},
               "before": {"label": args.before_label, "model": raw_before["model"], "settings": raw_before["settings"], **stats(before, count)},
               "after": {"label": args.after_label, "model": raw_after["model"], "settings": raw_after["settings"], **stats(after, count)}}
    if args.gold:
        gold = gold_boxes(args.gold, args.gold_kind)
        summary["gold"] = {"file": str(args.gold), "kind": args.gold_kind}
        summary["before"]["gold"] = recall(before, gold, args.iou)
        summary["after"]["gold"] = recall(after, gold, args.iou)

    @lru_cache(maxsize=None)
    def banner(label: str, n: int, colour: tuple[int, int, int], scale: float) -> np.ndarray:
        big, small = font(round(40 * scale), BOLD), font(round(30 * scale), MEDIUM)
        w = round(max(big.getlength(f"{args.noun} {n}개"), small.getlength(label)) + 48 * scale)
        return text_layer((w, round(118 * scale)), [((round(24 * scale), round(14 * scale)), label, small, (235, 235, 235), "la"),
                                                     ((round(24 * scale), round(56 * scale)), f"{args.noun} {n}개", big, rgb(colour), "la")], fill=(10, 12, 16, 190))

    # the comparison screen's fixed parts
    static = np.full((H, W, 3), BG, np.uint8)
    title, label, line, note = font(46, EXTRABOLD), font(32, BOLD), font(28, MEDIUM), font(22, REGULAR)
    left_x, right_x = GAP, 2 * GAP + PANE_W
    b, a = summary["before"], summary["after"]
    items = [((W // 2, 44), args.title, title, (245, 245, 245), "ma"),
             ((left_x, PANE_Y - 50), "파인튜닝 전 · " + args.before_label, label, rgb(BEFORE), "la"),
             ((right_x, PANE_Y - 50), "파인튜닝 후 · " + args.after_label, label, rgb(AFTER), "la")]
    # gold recall goes only to <prefix>_통계.json (user decision 2026-12-10: no gold numbers on screen)
    for x, s in ((left_x, b), (right_x, a)):
        items += [((x, PANE_Y + PANE_H + 28), f"영상 전체  프레임당 평균 {s['mean']}개 · 최대 {s['max']}개", line, (220, 220, 220), "la"),
                  ((x, PANE_Y + PANE_H + 68), f"하나라도 찾은 프레임 {s['framesWithAny']}% · 총 {s['detections']:,}개", line, (220, 220, 220), "la")]
    items.append(((W // 2, H - 52), args.note, note, (150, 150, 150), "ma"))
    paste(static, text_layer((W, H), items), 0, 0)
    for x, colour in ((left_x, BEFORE), (right_x, AFTER)):
        cv2.rectangle(static, (x - 3, PANE_Y - 3), (x + PANE_W + 2, PANE_Y + PANE_H + 2), colour, 3)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    out_before = Writer(args.out_dir / f"{args.prefix}_1_파인튜닝전.mp4", (width, height), fps)
    out_after = Writer(args.out_dir / f"{args.prefix}_2_파인튜닝후.mp4", (width, height), fps)
    out_side = Writer(args.out_dir / f"{args.prefix}_3_좌우비교.mp4", (W, H), fps)
    index = 0
    while True:
        ok, frame = capture.read()
        if not ok:
            break
        found_b, found_a = before.get(str(index), []), after.get(str(index), [])
        for found, colour, label_text, writer in ((found_b, BEFORE, "파인튜닝 전 · " + args.before_label, out_before), (found_a, AFTER, "파인튜닝 후 · " + args.after_label, out_after)):
            single = boxes(frame, found, colour, 3)
            paste(single, banner(label_text, len(found), colour, 1.0), 24, 24)
            writer.write(single)
        side = static.copy()
        for found, colour, x in ((found_b, BEFORE, left_x), (found_a, AFTER, right_x)):
            pane = cv2.resize(boxes(frame, found, colour, 5), (PANE_W, PANE_H), interpolation=cv2.INTER_AREA)
            side[PANE_Y : PANE_Y + PANE_H, x : x + PANE_W] = pane
            paste(side, banner("이 프레임", len(found), colour, 0.8), x + 14, PANE_Y + 14)
        out_side.write(side)
        index += 1
    capture.release()
    for writer in (out_before, out_after, out_side):
        writer.close()
    summary["renderedFrames"] = index
    (args.out_dir / f"{args.prefix}_통계.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
