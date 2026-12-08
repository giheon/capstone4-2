"""Stage 1 follow-up (README §18): why the fixed landmark canvas (pad, sface-canvas-v1) gives fewer face tracks a
feature than the crop as it is (sface). Every crop the service would take is given to YuNet in several ways, and
for each the rows are compared with the expected face box (the service keeps a crop when the best row has IoU >= 0.3).

  history  one detector, crops in the service's order (what sface does; its result depends on the crop before)
  fresh    a new detector for every crop (nothing before it)
  sized    one detector per input size (no size ever changes on a detector)
  pad32    a new detector, the crop placed on a black canvas rounded up to multiples of 32
  pad      one detector, the crop at the top-left of the 448 black square (what sface-canvas-v1 does)

Registered videos and the MOT17 calibration captures; held-out sequences are not read. Only counts, sizes, IoU and
scores are written (no landmarks, no vectors).

    uv run python experiments/grouping/scripts/face_canvas_loss.py [R01 MOT17-02 ...]   # result in stage1/canvas/loss/
"""

from __future__ import annotations

import json
import sys
import time
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))

import causes  # noqa: E402
from face_canvas import REGISTERED, chosen  # noqa: E402
from privframe.core.video import io as video  # noqa: E402
from privframe.core.video.analysis.person import identity  # noqa: E402
from privframe.core.video.analysis.person.identity import iou  # noqa: E402
from privframe.core.video.models import MODELS_DIR, YUNET, FaceDetector  # noqa: E402

OUT = causes.ROOT / "experiments/grouping/stage1/canvas/loss"
MODES = ("history", "fresh", "sized", "pad32", "pad")
PATH = str(MODELS_DIR / YUNET["name"])


def new_detector(size: tuple[int, int]):
    return cv2.FaceDetectorYN.create(PATH, "", size, 0.5, 0.3, 5000)


def detect(net, image: np.ndarray) -> np.ndarray:
    net.setInputSize((image.shape[1], image.shape[0]))
    _, faces = net.detect(image)
    return np.empty((0, 15), np.float32) if faces is None else faces


def placed(crop: np.ndarray, height: int, width: int) -> np.ndarray:
    canvas = np.zeros((height, width, *crop.shape[2:]), dtype=crop.dtype)
    canvas[: crop.shape[0], : crop.shape[1]] = crop
    return canvas


def native(image: np.ndarray, box) -> tuple[np.ndarray, tuple] | None:
    """The crop and expected box exactly as identity._feature makes them before any canvas."""
    x, y, w, h = box
    x0, y0 = max(0, int(x - w / 2)), max(0, int(y - h / 2))
    x1, y1 = min(image.shape[1], int(x + 1.5 * w)), min(image.shape[0], int(y + 1.5 * h))
    crop = image[y0:y1, x0:x1]
    if crop.size == 0:
        return None
    ratio = min(1.0, identity.CROP_SIDE / max(crop.shape[:2]))
    if ratio < 1:
        crop = cv2.resize(crop, (round(crop.shape[1] * ratio), round(crop.shape[0] * ratio)), interpolation=cv2.INTER_AREA)
    return crop, ((x - x0) * ratio, (y - y0) * ratio, w * ratio, h * ratio)


def judged(rows: np.ndarray, expected) -> dict:
    best = max(rows, key=lambda r: iou(tuple(r[:4]), expected), default=None)
    overlap = 0.0 if best is None else float(iou(tuple(best[:4]), expected))
    return {"rows": len(rows), "iou": round(overlap, 3), "score": None if best is None else round(float(best[14]), 3),
            "top_score": round(float(rows[:, 14].max()), 3) if len(rows) else None, "kept": overlap >= 0.3}


def study(name: str) -> dict:
    source = causes.registered if name in REGISTERED else causes.public
    asset, tracks, _, _ = source(name)
    faces = [t for t in tracks if t.kind == "face"]
    chosen("sface")  # the same profile resolution as face_canvas.py
    scale = asset.proxy.scale
    wanted: dict[str, dict[int, list]] = {"proxy": {}, "original": {}}
    for track in faces:
        for point in identity._pick(track):
            small = point.box[2] * scale < identity.SMALL_FACE_PX and scale < 0.95
            wanted["original" if small else "proxy"].setdefault(point.f, []).append((track.id, point.box))
    history, pad, sized = FaceDetector(Path(PATH)), FaceDetector(Path(PATH)), {}
    crops: list[dict] = []
    same_fresh_sized = same_fresh_pad32 = differ_history = 0
    seconds = Counter()

    def take(image, frame, where, factor):
        nonlocal same_fresh_sized, same_fresh_pad32, differ_history
        for track_id, box in wanted[where][frame]:
            made = native(image, (box[0] * factor, box[1] * factor, box[2] * factor, box[3] * factor))
            if made is None:
                continue
            crop, expected = made
            size = (crop.shape[1], crop.shape[0])
            rows = {}
            tick = time.perf_counter()
            rows["history"] = history.rows(crop, 0.5)
            seconds["history"] += time.perf_counter() - tick
            tick = time.perf_counter()
            rows["fresh"] = detect(new_detector(size), crop)
            seconds["fresh"] += time.perf_counter() - tick
            tick = time.perf_counter()
            if size not in sized:
                sized[size] = new_detector(size)
            rows["sized"] = detect(sized[size], crop)
            seconds["sized"] += time.perf_counter() - tick
            up = lambda n: -(-n // 32) * 32  # noqa: E731
            rows["pad32"] = detect(new_detector((up(size[0]), up(size[1]))), placed(crop, up(size[1]), up(size[0])))
            tick = time.perf_counter()
            rows["pad"] = pad.rows(placed(crop, identity.CROP_SIDE, identity.CROP_SIDE), 0.5)
            seconds["pad"] += time.perf_counter() - tick
            equal = lambda a, b: a.shape == b.shape and (a.size == 0 or float(np.max(np.abs(a - b))) < 1e-4)  # noqa: E731
            same_fresh_sized += equal(rows["fresh"], rows["sized"])
            same_fresh_pad32 += equal(rows["fresh"], rows["pad32"])
            differ_history += not equal(rows["fresh"], rows["history"])
            crops.append({"track": track_id, "frame": int(frame), "source": where, "crop": [size[0], size[1]],
                          "face_px": round(expected[2], 1), **{m: judged(rows[m], expected) for m in MODES}})

    for frame, image in video.iter_proxy(asset, sorted(wanted["proxy"])):
        take(image, frame, "proxy", scale)
    for frame in sorted(wanted["original"]):
        take(video.read_frame(asset, frame, source="original"), frame, "original", 1.0)

    featured = {m: sorted({c["track"] for c in crops if c[m]["kept"]}) for m in MODES}
    lost = [c for c in crops if c["fresh"]["kept"] and not c["pad"]["kept"]]
    gained = [c for c in crops if c["pad"]["kept"] and not c["fresh"]["kept"]]
    return {
        "video": name, "face_tracks": len(faces), "crops": len(crops),
        "tracks_with_feature": {m: len(featured[m]) for m in MODES},
        "crops_kept": {m: sum(c[m]["kept"] for c in crops) for m in MODES},
        "fresh_equals_sized": same_fresh_sized, "fresh_equals_pad32": same_fresh_pad32, "history_differs_from_fresh": differ_history,
        "tracks_only_fresh_vs_pad": sorted(set(featured["fresh"]) - set(featured["pad"])),
        "tracks_only_pad_vs_fresh": sorted(set(featured["pad"]) - set(featured["fresh"])),
        "tracks_only_history_vs_fresh": sorted(set(featured["history"]) - set(featured["fresh"])),
        "tracks_only_fresh_vs_history": sorted(set(featured["fresh"]) - set(featured["history"])),
        "crops_lost_by_pad": {"count": len(lost), "no_row": sum(c["pad"]["rows"] == 0 for c in lost),
                              "row_elsewhere": sum(c["pad"]["rows"] > 0 for c in lost)},
        "crops_gained_by_pad": len(gained),
        "seconds": {m: round(s, 2) for m, s in seconds.items()}, "detectors_sized": len(sized),
        "crop_rows": crops,
    }


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name in sys.argv[1:] or (*REGISTERED, *causes.CALIBRATION):
        result = study(name)
        (OUT / f"{name}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
        print(name, result["tracks_with_feature"], "lost", result["crops_lost_by_pad"], "gained", result["crops_gained_by_pad"],
              "fresh=sized", f"{result['fresh_equals_sized']}/{result['crops']}", "fresh=pad32", result["fresh_equals_pad32"],
              "history≠fresh", result["history_differs_from_fresh"], flush=True)
