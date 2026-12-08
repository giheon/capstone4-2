"""Stage 1 component comparison (plan §8.1): camera registration candidates on clips whose camera path is known.

Every synthetic clip (people and text) is a still scene seen through a window moved by a known similarity per frame,
so the true camera move between any two frames is exact. Pairs: consecutive chain frames (STEP_S apart, what the
camera chain uses) and direct pairs 1, 3 and 10 seconds apart. Frames are scaled to the analysis proxy (short side
640) as in the service. Every candidate ends in the same robust fit and the same validity rule as the baseline
(registration.py: similarity by RANSAC, 3 px, at least 12 agreeing matches and 30 % of the matches), so only the
points and their matching differ.

  sift              registration.register (OpenCV SIFT, ratio test 0.75), the baseline
  sift-lightglue    SIFT points matched by LightGlue
  aliked-lightglue  ALIKED points matched by LightGlue
Moving things are masked as in the service: the people fragments' boxes (points inside are dropped).

Per candidate: pairs, unverifiable share, wrong-valid share (valid but off by more than 3 px at a box corner), error
median / 95th percentile, time per pair, peak memory.

    uv run --with "lightglue @ git+https://github.com/cvg/LightGlue.git" python experiments/grouping/scripts/components.py registration

`chain` does the same on real videos (MOT17 calibration, or registered ones with --videos), where the camera path is
unknown: the share of 0.5-second chain steps verified, and loop disagreement (f -> g -> h against f -> h) as a
stand-in for wrong-valid.
"""

from __future__ import annotations

import argparse
import json
import resource
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))

from privframe.core.video import registration as reg  # noqa: E402

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())
SYNTHETIC = ROOT / "data/experiments/grouping/synthetic"
OUT = ROOT / "experiments/grouping/stage1/components"
CLIPS = ("fixed-02", "shake-02", "pan-02", "pan-10", "zoomroll-10", "zoomroll-13", "text-fixed-02", "text-pan-10", "text-zoomroll-13")
PROXY_SHORT = 640
TOLERANCE_PX = reg.REPROJECTION_PX
DIRECT_GAPS_S = (1.0, 3.0, 10.0)
STEP_S = 0.5


def frames_of(path: Path, wanted: set[int], scale: float) -> dict[int, np.ndarray]:
    capture, out, f = cv2.VideoCapture(str(path)), {}, 0
    while wanted - out.keys():
        ok, image = capture.read()
        if not ok:
            break
        if f in wanted:
            grey = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            out[f] = cv2.resize(grey, (round(grey.shape[1] * scale), round(grey.shape[0] * scale)), interpolation=cv2.INTER_AREA)
        f += 1
    return out


def true_move(clip: dict, f: int, g: int, scale: float) -> np.ndarray:
    """Frame f -> frame g in proxy pixels."""
    to_g = reg.compose(cv2.invertAffineTransform(np.array(clip["camera"][f])), np.array(clip["camera"][g]))
    scaling = np.array([[scale, 0, 0], [0, scale, 0]], float)
    return reg.compose(reg.compose(cv2.invertAffineTransform(scaling), to_g), scaling)


def corner_error(found: np.ndarray, true: np.ndarray, shape) -> float:
    h, w = shape
    corners = np.array([[0.15 * w, 0.15 * h, 1], [0.85 * w, 0.15 * h, 1], [0.15 * w, 0.85 * h, 1], [0.85 * w, 0.85 * h, 1]])
    return float(np.abs(corners @ found.T - corners @ true.T).max())


def masks_of(clip: dict, f: int, scale: float) -> list:
    from synth import project

    boxes = {p["place"]: p["scene_box"] for p in clip["people"]}
    out = []
    for fragment in clip["fragments"]:
        if fragment["frames"][0] <= f <= fragment["frames"][-1]:
            x, y, w, h = project(np.array(clip["camera"][f]), boxes[fragment["place"]])
            out.append((x * scale, y * scale, w * scale, h * scale))
    return out


def fit(source: np.ndarray, target: np.ndarray) -> reg.Registration:
    """The baseline's robust fit and validity rule, for matches found any way."""
    if len(source) < reg.MIN_INLIERS:
        return reg.Registration(None, len(source), 0, "few matches")
    matrix, inliers = cv2.estimateAffinePartial2D(source.astype(np.float32), target.astype(np.float32), method=cv2.RANSAC, ransacReprojThreshold=reg.REPROJECTION_PX)
    count = int(inliers.sum()) if inliers is not None else 0
    if matrix is None or count < reg.MIN_INLIERS or count < reg.MIN_INLIER_SHARE * len(source):
        return reg.Registration(None, len(source), count, "few agreeing matches")
    return reg.Registration(matrix, len(source), count)


def lightglue_candidate(name: str):
    import torch
    from lightglue import ALIKED, SIFT, LightGlue
    from lightglue.utils import rbd

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    extractor = (ALIKED(max_num_keypoints=2048) if name == "aliked" else SIFT(max_num_keypoints=2048)).eval().to(device)
    matcher = LightGlue(features=name).eval().to(device)

    def keep(points: np.ndarray, masks: list) -> np.ndarray:
        ok = np.ones(len(points), bool)
        for x, y, w, h in masks:
            ok &= ~((points[:, 0] >= x) & (points[:, 0] <= x + w) & (points[:, 1] >= y) & (points[:, 1] <= y + h))
        return ok

    def register(a: np.ndarray, b: np.ndarray, masks_a: list, masks_b: list) -> reg.Registration:
        with torch.inference_mode():
            x = torch.from_numpy(a).float().div(255.0)[None].to(device)
            y = torch.from_numpy(b).float().div(255.0)[None].to(device)
            fa, fb = extractor.extract(x), extractor.extract(y)
            found = rbd(matcher({"image0": fa, "image1": fb}))
            ka, kb = rbd(fa)["keypoints"].cpu().numpy(), rbd(fb)["keypoints"].cpu().numpy()
            pairs = found["matches"].cpu().numpy()
        if not len(pairs):
            return reg.Registration(None, 0, 0, "few matches")
        source, target = ka[pairs[:, 0]], kb[pairs[:, 1]]
        ok = keep(source, masks_a) & keep(target, masks_b)
        return fit(source[ok], target[ok])

    return register


def registration_table(candidates: list[str]) -> dict:
    results = {}
    for name in candidates:
        register = reg.register if name == "sift" else lightglue_candidate(name.split("-")[0])
        rows, took = [], []
        for clip_name in CLIPS:
            clip = json.loads((SYNTHETIC / clip_name / "truth.json").read_text())
            scale = PROXY_SHORT / clip["size"][1]
            step = round(STEP_S * clip["fps"])
            chain = [(f, f + step) for f in range(0, clip["frames"] - step, step)]
            direct = [(f, f + round(gap * clip["fps"])) for gap in DIRECT_GAPS_S for f in range(0, clip["frames"] - round(gap * clip["fps"]), round(2 * clip["fps"]))]
            pairs = chain + direct
            images = frames_of(SYNTHETIC / clip_name / "clip.mp4", {f for p in pairs for f in p}, scale)
            for f, g in pairs:
                tick = time.perf_counter()
                found = register(images[f], images[g], masks_of(clip, f, scale), masks_of(clip, g, scale))
                took.append(time.perf_counter() - tick)
                error = corner_error(found.matrix, true_move(clip, f, g, scale), images[f].shape) if found.valid else None
                rows.append({"clip": clip_name, "pair": [f, g], "kind": "chain" if (f, g) in chain else "direct", "valid": found.valid,
                             "error_px": None if error is None else round(error, 3), "matches": found.matches, "inliers": found.inliers})
        valid = [r for r in rows if r["valid"]]
        errors = sorted(r["error_px"] for r in valid)
        results[name] = {
            "pairs": len(rows), "unverifiable": round(1 - len(valid) / len(rows), 4),
            "wrong_valid": round(sum(e > TOLERANCE_PX for e in errors) / len(valid), 4) if valid else None,
            "error_px_median": round(float(np.median(errors)), 3) if errors else None,
            "error_px_p95": round(float(np.percentile(errors, 95)), 3) if errors else None,
            "error_px_max": round(max(errors), 3) if errors else None,
            "by_kind": {k: {"pairs": sum(r["kind"] == k for r in rows), "unverifiable": sum(r["kind"] == k and not r["valid"] for r in rows),
                            "wrong_valid": sum(r["kind"] == k and r["valid"] and r["error_px"] > TOLERANCE_PX for r in rows)} for k in ("chain", "direct")},
            "ms_per_pair": round(1000 * float(np.mean(took)), 1),
            "peak_rss_gb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e9, 2),
            "failures": [r for r in rows if not r["valid"] or r["error_px"] > TOLERANCE_PX][:20],
        }
        print(name, {k: v for k, v in results[name].items() if k != "failures"}, flush=True)
    return results


def chain_table(candidates: list[str], videos: list[str]) -> dict:
    """Real videos have no known camera path, so: how often a 0.5-second chain step is verified (what ② can use),
    and, where three consecutive steps are all verified, whether going f -> g -> h agrees with registering f -> h
    directly (more than 3 px apart at a box corner = at least one of them is wrong; a proxy for wrong-valid)."""
    import stay
    from privframe.core.video.analysis.person import consolidation as con
    from privframe.core.video.tracking.common import box_at

    results = {}
    for name in candidates:
        register = reg.register if name == "sift" else lightglue_candidate(name.split("-")[0])
        per_video = {}
        for video_name in videos:
            source = stay.public(video_name) if video_name.startswith("MOT") else stay.registered(video_name)
            grid_by_shot = con.grid_frames(source.times, source.shots)
            images = source.images(sorted(f for frames in grid_by_shot for f in frames))
            masks = {f: [tuple(v * source.scale for v in box) for t in source.tracks if (box := box_at(t, f)) is not None] for f in images}
            covered = []
            for f, boxes in masks.items():
                keep = np.ones(images[f].shape, bool)
                for x, y, w, h in boxes:
                    keep[max(0, int(y)) : max(0, int(y + h + 1)), max(0, int(x)) : max(0, int(x + w + 1))] = False
                covered.append(1 - keep.mean())
            steps, took, loops = [], [], []
            for frames in grid_by_shot:
                found = {}
                for f, g in zip(frames, frames[1:]):
                    tick = time.perf_counter()
                    found[(f, g)] = register(images[f], images[g], masks[f], masks[g])
                    took.append(time.perf_counter() - tick)
                    steps.append(found[(f, g)].valid)
                for f, g, h in zip(frames, frames[1:], frames[2:]):
                    if found[(f, g)].valid and found[(g, h)].valid:
                        direct = register(images[f], images[h], masks[f], masks[h])
                        if direct.valid:
                            loops.append(corner_error(reg.compose(found[(f, g)].matrix, found[(g, h)].matrix), direct.matrix, images[f].shape))
            per_video[video_name] = {
                "steps": len(steps), "unverifiable": round(1 - sum(steps) / len(steps), 4) if steps else None,
                "breaks": sum(not s for s in steps), "masked_share_median": round(float(np.median(covered)), 3) if covered else None,
                "loops": len(loops), "loop_disagree": round(sum(e > TOLERANCE_PX for e in loops) / len(loops), 4) if loops else None,
                "loop_error_px_p95": round(float(np.percentile(loops, 95)), 3) if loops else None,
                "ms_per_pair": round(1000 * float(np.mean(took)), 1) if took else None,
            }
            print(name, video_name, per_video[video_name], flush=True)
        results[name] = {"videos": per_video, "peak_rss_gb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e9, 2)}
    return results


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("part", choices=("registration", "chain"))
    cli.add_argument("--candidates", nargs="+", default=["sift", "sift-lightglue", "aliked-lightglue"])
    cli.add_argument("--videos", nargs="+", default=["MOT17-02", "MOT17-05", "MOT17-10", "MOT17-13"])
    args = cli.parse_args()
    cv2.setNumThreads(1)
    OUT.mkdir(parents=True, exist_ok=True)
    suffix = "" if args.candidates == ["sift", "sift-lightglue", "aliked-lightglue"] else "-" + "-".join(args.candidates)
    if args.part == "registration":
        table, name = registration_table(args.candidates), "registration" + suffix
    else:
        table, name = chain_table(args.candidates, args.videos), "chain" + suffix + ("" if args.videos[0].startswith("MOT") else "-registered")
    (OUT / f"{name}.json").write_text(json.dumps(table, ensure_ascii=False, indent=1) + "\n")
