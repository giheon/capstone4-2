"""Stage 1 follow-up (README §18): is a smaller fixed canvas just as repeatable as the 448 one, and does it keep the
crops the 448 canvas loses? For each canvas side, the crops that fit are given to YuNet on that canvas and checked:
  kept           best row with IoU >= 0.3 (the service's rule), against a new detector on the crop as it is
  two_new        two new detectors on the same canvas disagree (rows differ)
  after_content  a detector that saw another image of the same size first disagrees with a new one
  after_size     a detector that saw an image of another size first disagrees with a new one
Diagnosis on registered S01, S02 and calibration MOT17-05 (the videos where the 448 canvas lost crops); held-out is
not read. Only counts are written.

    uv run python experiments/grouping/scripts/face_canvas_sizes.py      # result in stage1/canvas/sizes.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))

import causes  # noqa: E402
import face_canvas_loss as loss  # noqa: E402
from face_canvas import REGISTERED  # noqa: E402
from privframe.core.video import io as video  # noqa: E402
from privframe.core.video.analysis.person import identity  # noqa: E402

SIDES = (96, 128, 160, 224, 320, 448, "fit32")  # fit32: the smallest square with a side of a multiple of 32 that holds the crop
VIDEOS = tuple(sys.argv[1:]) or ("S01", "S02", "MOT17-05")


def equal(a: np.ndarray, b: np.ndarray) -> bool:
    return a.shape == b.shape and (a.size == 0 or bool(np.nanmax(np.abs(a - b)) < 1e-4))


def crops_of(name: str) -> list[tuple[np.ndarray, tuple]]:
    source = causes.registered if name in REGISTERED else causes.public
    asset, tracks, _, _ = source(name)
    scale = asset.proxy.scale
    wanted: dict[str, dict[int, list]] = {"proxy": {}, "original": {}}
    for track in (t for t in tracks if t.kind == "face"):
        for point in identity._pick(track):
            small = point.box[2] * scale < identity.SMALL_FACE_PX and scale < 0.95
            wanted["original" if small else "proxy"].setdefault(point.f, []).append(point.box)
    out = []
    for frame, image in video.iter_proxy(asset, sorted(wanted["proxy"])):
        out += [m for b in wanted["proxy"][frame] if (m := loss.native(image, tuple(v * scale for v in b)))]
    for frame in sorted(wanted["original"]):
        image = video.read_frame(asset, frame, source="original")
        out += [m for b in wanted["original"][frame] if (m := loss.native(image, b))]
    return out


def main() -> None:
    table: dict = {}
    rng = np.random.default_rng(0)
    for name in VIDEOS:
        crops = crops_of(name)
        native_kept = [loss.judged(loss.detect(loss.new_detector((c.shape[1], c.shape[0])), c), e)["kept"] for c, e in crops]
        row = {"crops": len(crops), "native_kept": sum(native_kept)}
        for side in SIDES:
            size_of = (lambda c: max(64, -(-max(c.shape[:2]) // 32) * 32)) if side == "fit32" else (lambda c, s=side: s)  # noqa: E731
            fits = [(i, c, e) for i, (c, e) in enumerate(crops) if max(c.shape[:2]) <= size_of(c)]
            stats = {"fit": len(fits), "native_kept_of_fit": sum(native_kept[i] for i, _, _ in fits), "kept": 0, "lost": 0, "gained": 0,
                     "two_new": 0, "after_content": 0, "after_size": 0}
            for i, crop, expected in fits:
                side_of = size_of(crop)
                canvas = loss.placed(crop, side_of, side_of)
                first = loss.detect(loss.new_detector((side_of, side_of)), canvas)
                kept = loss.judged(first, expected)["kept"]
                stats["kept"] += kept
                stats["lost"] += native_kept[i] and not kept
                stats["gained"] += kept and not native_kept[i]
                stats["two_new"] += not equal(first, loss.detect(loss.new_detector((side_of, side_of)), canvas))
                other = loss.new_detector((side_of, side_of))
                loss.detect(other, rng.integers(0, 255, canvas.shape, dtype=np.uint8))
                stats["after_content"] += not equal(first, loss.detect(other, canvas))
                other = loss.new_detector((side_of, side_of))
                small = rng.integers(0, 255, (int(rng.integers(20, 200)), int(rng.integers(20, 200)), 3), dtype=np.uint8)
                loss.detect(other, small)
                stats["after_size"] += not equal(first, loss.detect(other, canvas))
            row[str(side)] = stats
        table[name] = row
        print(name, json.dumps(row), flush=True)
    name = "sizes.json" if not sys.argv[1:] else f"sizes-{'-'.join(sys.argv[1:])}.json"
    (causes.ROOT / "experiments/grouping/stage1/canvas" / name).write_text(json.dumps(table, indent=1) + "\n")


if __name__ == "__main__":
    main()
