"""A defect found while replaying the registered videos (stage 0): face features are not repeatable for very small faces.

The same face tracks are embedded several times in one process. The vectors of a few tracks differ between passes,
and with them the similarities the grouping uses, so the person groups of one video can differ from run to run.
The tracks concerned are the smallest faces. No vector is written anywhere.

Why: not established. In one probe OpenCV's YuNet (`cv2.FaceDetectorYN`, what `landmark_detector` runs before SFace)
returned rows of meaningless numbers on 40x30 crops that changed from call to call; two later attempts with another
call order did not show it again (see ../stage0/README.md).

    uv run python experiments/grouping/scripts/face_feature_repeat.py            # result in stage0/findings/

Every run writes its own file (face-feature-repeat-<time>.json): the runs disagree with each other, which is the finding.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())
sys.path.insert(0, str(Path(__file__).parent))

import causes  # noqa: E402
from privframe.core.video.analysis.person import identity  # noqa: E402

OUT = ROOT / "experiments/grouping/stage0/findings"


def repeat(name: str, passes: int = 4) -> dict:
    from privframe.core.contracts import Track

    asset, *_ = causes.inputs(name, causes.FROZEN)
    tracks = [Track.model_validate(row) for row in causes.read(causes.FROZEN / "videos" / name / "v3/tracks.json")]
    saved = causes.read(causes.FROZEN / "videos" / name / "v3/persons.json")["persons"]
    chosen = causes.profile(causes.PROFILE)
    faces = [t for t in tracks if t.kind == "face"]
    runs = [identity.embed_faces(asset, faces, chosen) for _ in range(passes)]
    widths = {t.id: float(np.median([p.box[2] for p in identity._pick(t)])) for t in faces}
    differ, groups = {}, []
    for other in runs[1:]:
        for track in runs[0].keys() | other.keys():
            if track not in runs[0] or track not in other:
                differ[track] = None  # has a feature in one pass only
            elif not np.array_equal(runs[0][track], other[track]):
                differ[track] = max(differ.get(track) or 0.0, float(1 - runs[0][track] @ other[track]))
    for features in runs:
        people, _ = identity.group_identities(asset, tracks, chosen, embed=lambda *_, f=features: f)
        groups.append([p.model_dump(mode="json") for p in people] == saved)
    return {
        "video": name, "face_tracks": len(faces), "with_a_feature": len(runs[0]), "passes": passes,
        "tracks_whose_feature_differs": len(differ), "largest_one_minus_cosine": round(max((v for v in differ.values() if v), default=0.0), 4),
        "median_face_width_px_of_those_tracks": sorted(round(widths[t], 1) for t in differ),
        "median_face_width_px_of_all_tracks": round(float(np.median(list(widths.values()))), 1),
        "passes_that_give_the_frozen_groups": groups,
    }


def stages(name: str, repeats: int = 3) -> dict:
    """Which step changes between calls: reading the frame, finding the landmarks (YuNet), or the feature (SFace).
    Every crop `embed_faces` would use is put through each step `repeats` times; a step is compared only when the step
    before it gave the same output. Landmarks are also found once more after another crop, to see whether a call
    depends on the one before it."""
    from privframe.core.contracts import Track
    from privframe.core.video import io as video
    from privframe.core.video.models import face_embedder, landmark_detector

    asset, *_ = causes.inputs(name, causes.FROZEN)
    tracks = [Track.model_validate(row) for row in causes.read(causes.FROZEN / "videos" / name / "v3/tracks.json")]
    chosen = causes.profile(causes.PROFILE)
    detector, embedder = landmark_detector(chosen), face_embedder(chosen)
    scale = asset.proxy.scale
    crops = []
    for track in (t for t in tracks if t.kind == "face"):
        for point in identity._pick(track):
            small = point.box[2] * scale < identity.SMALL_FACE_PX and scale < 0.95
            crops.append((track.id, point.f, "original" if small else "proxy", point.box[2], 1.0 if small else scale))
    frames_differ, rows_differ, rows_after_other_differ, features_differ, sizes = 0, 0, 0, 0, []
    previous = None
    for track_id, f, source, width, factor in crops:
        images = [video.read_frame(asset, f, source=source) for _ in range(repeats)]
        if any(not np.array_equal(images[0], other) for other in images[1:]):
            frames_differ += 1
            continue
        box = next(p.box for p in next(t for t in tracks if t.id == track_id).points if p.f == f)
        x, y, w, h = (v * factor for v in box)
        x0, y0 = max(0, int(x - w / 2)), max(0, int(y - h / 2))
        crop = images[0][y0 : min(images[0].shape[0], int(y + 1.5 * h)), x0 : min(images[0].shape[1], int(x + 1.5 * w))]
        ratio = min(1.0, identity.CROP_SIDE / max(crop.shape[:2]))
        if ratio < 1:
            crop = cv2.resize(crop, (round(crop.shape[1] * ratio), round(crop.shape[0] * ratio)), interpolation=cv2.INTER_AREA)
        rows = [detector.rows(crop, 0.5).copy() for _ in range(repeats)]
        if previous is not None:
            detector.rows(previous, 0.5)
            rows.append(detector.rows(crop, 0.5).copy())
            if not np.array_equal(rows[0], rows[-1]):
                rows_after_other_differ += 1
        previous = crop
        if any(a.shape != b.shape or not np.array_equal(a, b) for a, b in zip(rows[:repeats], rows[1:repeats])):
            rows_differ += 1
            sizes.append([int(crop.shape[1]), int(crop.shape[0]), round(float(width), 1)])
            continue
        if len(rows[0]):
            vectors = [embedder.feature(crop, rows[0][0]) for _ in range(repeats)]
            features_differ += any(not np.array_equal(vectors[0], v) for v in vectors[1:])
    return {"video": name, "crops": len(crops), "from_original": sum(c[2] == "original" for c in crops), "repeats": repeats,
            "frame_reads_that_differ": frames_differ, "landmark_calls_that_differ": rows_differ,
            "landmarks_that_differ_after_another_crop": rows_after_other_differ, "features_that_differ": features_differ,
            "crop_sizes_where_landmarks_differ_w_h_and_face_width_px": sizes}


def history(name: str) -> dict:
    """Does YuNet's answer for a crop depend on the crops before it? Every crop of the video is put through the
    landmark detector in the order `embed_faces` uses and in the reverse order, as it is (the input size changes
    from call to call) and placed on a fixed 448 x 448 canvas (the input size never changes). Rows are compared."""
    from privframe.core.contracts import Track
    from privframe.core.video import io as video
    from privframe.core.video.models import landmark_detector

    asset, *_ = causes.inputs(name, causes.FROZEN)
    tracks = [Track.model_validate(row) for row in causes.read(causes.FROZEN / "videos" / name / "v3/tracks.json")]
    detector = landmark_detector(causes.profile(causes.PROFILE))
    crops = []
    for track in (t for t in tracks if t.kind == "face"):
        for point in identity._pick(track):
            image = video.read_frame(asset, point.f, source="original")
            x, y, w, h = point.box
            x0, y0 = max(0, int(x - w / 2)), max(0, int(y - h / 2))
            crop = image[y0 : min(image.shape[0], int(y + 1.5 * h)), x0 : min(image.shape[1], int(x + 1.5 * w))]
            ratio = min(1.0, identity.CROP_SIDE / max(crop.shape[:2]))
            if ratio < 1:
                crop = cv2.resize(crop, (round(crop.shape[1] * ratio), round(crop.shape[0] * ratio)), interpolation=cv2.INTER_AREA)
            crops.append(crop)

    def canvas(crop: np.ndarray) -> np.ndarray:
        out = np.zeros((identity.CROP_SIDE, identity.CROP_SIDE, 3), np.uint8)
        out[: crop.shape[0], : crop.shape[1]] = crop
        return out

    result = {"video": name, "crops": len(crops)}
    for label, prepare in (("as_is", lambda c: c), ("fixed_canvas", canvas)):
        forward = [detector.rows(prepare(c), 0.5).copy() for c in crops]
        backward = [detector.rows(prepare(c), 0.5).copy() for c in reversed(crops)][::-1]
        result[label] = sum(a.shape != b.shape or not np.array_equal(a, b) for a, b in zip(forward, backward, strict=True))
    return result


if __name__ == "__main__":
    cv2.setNumThreads(1)
    OUT.mkdir(parents=True, exist_ok=True)
    if "--history" in sys.argv:
        result = {"opencv": cv2.__version__, "crops_whose_rows_differ_between_two_orders": [history(name) for name in ("S01", "S02")]}
        (OUT / f"face-feature-history-{time.strftime('%Y%m%d-%H%M%S')}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        print(json.dumps(result, ensure_ascii=False, indent=1))
        sys.exit(0)
    if "--stages" in sys.argv:
        result = {"opencv": cv2.__version__, "stages": [stages(name) for name in ("S01", "S02")]}
        (OUT / f"face-feature-stages-{time.strftime('%Y%m%d-%H%M%S')}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        print(json.dumps(result, ensure_ascii=False, indent=1))
        sys.exit(0)
    result = {"opencv": cv2.__version__, "repeat": [repeat(name) for name in ("S01", "S02")]}
    (OUT / f"face-feature-repeat-{time.strftime('%Y%m%d-%H%M%S')}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(result, ensure_ascii=False, indent=1))
