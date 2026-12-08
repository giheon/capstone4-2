"""Stage 3 component comparison (plan §8.1) for text lines: each part swapped alone, the rest as lines.py.

  surroundings (evidence `scene`: does the place still look like both ends?)
    ncc               lines.band_likeness: masked normalised correlation of the surroundings, the baseline
    sift              SIFT points of the surroundings (the box left out) matched by the ratio test, a similarity by
                      RANSAC (3 px); the score is the number of agreeing points, 0 unless the fit keeps the window
                      within the search and the points lie in at least three of its four quarters (plan §8)
    sift-lightglue    the same with LightGlue matching SIFT points
    aliked-lightglue  the same with ALIKED points and LightGlue
  following (evidence `followed`)
    lk                lines.follow: Lucas-Kanade on corner points of the surroundings, kept when they come back
    raft-small/large  the same points moved by RAFT flow (torchvision, weights C_T_V2) of a crop around the window,
                      the same forward-backward rule and fit

`evidence <candidate> <source>` recomputes the evidence with one candidate installed; `sweep <candidate>` decides it
with text_lines.py's choice rule on its own threshold grid (the score of a feature candidate is a count);
`follow-truth` measures the followers on the synthetic clips against the drawn boxes: at every step, valid and at the
true place / valid but elsewhere (wrong-valid) / lost (unverifiable).

    uv run python -I experiments/grouping/scripts/text_components.py evidence sift dstext
    uv run --with kornia==0.9.2 python -I experiments/grouping/scripts/text_components.py evidence sift-lightglue dstext
    uv run python experiments/grouping/scripts/text_components.py follow-truth
"""

from __future__ import annotations

import argparse
import resource
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))

import text_lines as tl  # noqa: E402
from privframe.core.video import io as vio  # noqa: E402
from privframe.core.video import registration as reg  # noqa: E402
from privframe.core.video.analysis.text_plate import lines  # noqa: E402

BANDS = ("ncc", "sift", "sift-lightglue", "aliked-lightglue")
FOLLOWERS = ("lk", "raft-small", "raft-large")
COUNTS = [0, 4, 6, 8, 10, 12, 16, 20, 24, 32, 48, 64]  # threshold grid of the feature candidates (agreeing points)


# ---------- surroundings by points ----------


def _sift_pairs(a: np.ndarray, mask_a: np.ndarray, b: np.ndarray, mask_b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    sift = cv2.SIFT_create()
    ka, da = sift.detectAndCompute(a, mask_a)
    kb, db = sift.detectAndCompute(b, mask_b)
    if da is None or db is None or len(ka) < 2 or len(kb) < 2:
        return np.zeros((0, 2), np.float32), np.zeros((0, 2), np.float32)
    good = [p[0] for p in cv2.BFMatcher(cv2.NORM_L2).knnMatch(da, db, k=2) if len(p) == 2 and p[0].distance < reg.RATIO * p[1].distance]
    return np.float32([ka[m.queryIdx].pt for m in good]).reshape(-1, 2), np.float32([kb[m.trainIdx].pt for m in good]).reshape(-1, 2)


def _lightglue_pairs(name: str):
    """LightGlue from kornia 0.9.2 (PyPI, Apache-2.0), which loads the cvg/LightGlue release weights. `sift` keeps the
    baseline's OpenCV SIFT points of the surroundings and swaps only the ratio test for LightGlue (RootSIFT
    descriptors and scale/orientation frames, as the weights were trained: kornia's convention, scale = 3 x size,
    orientation = -angle). `aliked` swaps the points too (ALIKED n16, at most 1024, BSD-3-Clause); its points inside
    the box are dropped before matching, so both see the surroundings only, as the baseline does."""
    import kornia.feature as KF
    import torch

    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    matcher = KF.LightGlueMatcher(name).eval().to(device)
    aliked = KF.ALIKED.from_pretrained("aliked-n16", max_num_keypoints=1024, device=device).eval() if name == "aliked" else None
    sift = cv2.SIFT_create()
    empty = np.zeros((0, 2), np.float32)

    def features(image: np.ndarray, mask: np.ndarray):
        if aliked is None:
            points, descriptors = sift.detectAndCompute(image, mask)
            if descriptors is None or len(points) < 2:
                return None
            d = torch.from_numpy(descriptors).float()
            d = torch.nn.functional.normalize(d, p=1, dim=-1, eps=1e-6).clip(min=1e-6).sqrt()  # RootSIFT
            d = torch.nn.functional.normalize(d, p=2, dim=-1, eps=1e-6)
            centre = torch.tensor([p.pt for p in points], dtype=torch.float32)[None]
            size = torch.tensor([p.size for p in points], dtype=torch.float32).view(1, -1, 1, 1)
            angle = torch.tensor([p.angle for p in points], dtype=torch.float32).view(1, -1, 1)
            return KF.laf_from_center_scale_ori(centre, 3.0 * size, -angle).to(device), d.to(device)
        tensor = torch.from_numpy(image).float().div(255.0)[None, None].to(device)
        lafs, _, descriptors = aliked.forward_laf(tensor)
        centre = KF.get_laf_center(lafs)[0].cpu().numpy()
        xs = np.clip(centre[:, 0].astype(int), 0, mask.shape[1] - 1)
        ys = np.clip(centre[:, 1].astype(int), 0, mask.shape[0] - 1)
        keep = (mask[ys, xs] > 0) & KF.laf_is_filled(lafs)[0].cpu().numpy() if hasattr(KF, "laf_is_filled") else mask[ys, xs] > 0
        if int(keep.sum()) < 2:
            return None
        keep_t = torch.from_numpy(keep).to(device)
        return lafs[:, keep_t], descriptors[0, keep_t]

    def pairs(a: np.ndarray, mask_a: np.ndarray, b: np.ndarray, mask_b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        with torch.inference_mode():
            fa, fb = features(a, mask_a), features(b, mask_b)
            if fa is None or fb is None:
                return empty, empty
            _, idxs = matcher(fa[1], fb[1], fa[0], fb[0], hw1=a.shape[:2], hw2=b.shape[:2])
            if not len(idxs):
                return empty, empty
            idxs = idxs.cpu()
            ka, kb = KF.get_laf_center(fa[0])[0].cpu(), KF.get_laf_center(fb[0])[0].cpu()
            return ka[idxs[:, 0]].numpy().astype(np.float32), kb[idxs[:, 1]].numpy().astype(np.float32)

    return pairs


def install_band(name: str) -> None:
    """Patch lines.band / lines.band_likeness (looked up by `_scene` at call time)."""
    if name == "ncc":
        return
    pairs = _sift_pairs if name == "sift" else _lightglue_pairs(name.split("-")[0])
    plain_band = lines.band

    def band(image: np.ndarray, box):
        found = plain_band(image, box)  # the same "inside the picture" and "not flat" rules as the baseline
        if found is None:
            return None
        x0, y0, w, h = (int(round(v)) for v in found[2])
        crop = image[y0 : y0 + h, x0 : x0 + w].copy()
        mask = np.full(crop.shape, 255, np.uint8)
        bx, by = int(box[0] - x0), int(box[1] - y0)
        mask[max(0, by) : max(0, by + int(np.ceil(box[3]))), max(0, bx) : max(0, bx + int(np.ceil(box[2])))] = 0
        return crop, mask, found[2]

    def likeness(image: np.ndarray, window, reference) -> float | None:
        crop, mask, ref_window = reference
        x, y, w, h = window
        pad_x, pad_y = lines.SEARCH * w / lines.BAND, lines.SEARCH * h / lines.BAND
        area = (x - pad_x, y - pad_y, w + 2 * pad_x, h + 2 * pad_y)
        if not reg.inside(image, area):
            return None
        ax, ay, aw, ah = (int(round(v)) for v in area)
        region = image[ay : ay + ah, ax : ax + aw]
        scale = crop.shape[1] / max(w, 1e-6)  # bring the searched area to the reference's pixel size
        if abs(scale - 1.0) > 0.02:
            region = cv2.resize(region, (max(8, round(aw * scale)), max(8, round(ah * scale))), interpolation=cv2.INTER_AREA)
        offset = np.array([pad_x * scale, pad_y * scale])
        region_mask = np.full(region.shape, 255, np.uint8)
        hole = np.argwhere(mask == 0)
        if len(hole):
            (r0, c0), (r1, c1) = hole.min(axis=0), hole.max(axis=0)
            region_mask[int(r0 + offset[1]) : int(r1 + offset[1]) + 1, int(c0 + offset[0]) : int(c1 + offset[0]) + 1] = 0
        source, target = pairs(crop, mask, region, region_mask)
        if len(source) < 4:
            return 0.0
        matrix, inliers = cv2.estimateAffinePartial2D(source, target, method=cv2.RANSAC, ransacReprojThreshold=reg.REPROJECTION_PX)
        if matrix is None or inliers is None:
            return 0.0
        kept = source[inliers.ravel() == 1]
        centre = np.array([crop.shape[1] / 2, crop.shape[0] / 2])
        landed = matrix @ np.array([*centre, 1.0])
        if np.any(np.abs(landed - (centre + offset)) > offset + 1.0):
            return 0.0  # the surroundings were found, but not at the place
        if len({(px >= centre[0], py >= centre[1]) for px, py in kept}) < 3:
            return 0.0
        return float(len(kept))

    lines.band, lines.band_likeness = band, likeness


# ---------- following by flow ----------


def install_follower(name: str) -> None:
    if name == "lk":
        return
    import torch
    from torchvision.models.optical_flow import Raft_Large_Weights, Raft_Small_Weights, raft_large, raft_small

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    model = (raft_small(weights=Raft_Small_Weights.C_T_V2) if name == "raft-small" else raft_large(weights=Raft_Large_Weights.C_T_V2)).eval().to(device)

    def flow(a: np.ndarray, b: np.ndarray) -> np.ndarray:
        """Flow from a to b (grey crops of one size), (h, w, 2)."""
        h, w = a.shape
        ph, pw = (-h) % 8, (-w) % 8

        def tensor(image: np.ndarray):
            padded = cv2.copyMakeBorder(image, 0, ph, 0, pw, cv2.BORDER_REPLICATE)
            t = torch.from_numpy(padded).float().div(255.0).mul(2.0).sub(1.0)
            return t[None, None].repeat(1, 3, 1, 1).to(device)

        with torch.inference_mode():
            out = model(tensor(a), tensor(b))[-1][0].permute(1, 2, 0).cpu().numpy()
        return out[:h, :w]

    def sample(field: np.ndarray, points: np.ndarray) -> np.ndarray:
        xs, ys = points[:, 0], points[:, 1]
        return np.stack([cv2.remap(field[:, :, k], xs.reshape(1, -1).astype(np.float32), ys.reshape(1, -1).astype(np.float32), cv2.INTER_LINEAR,
                                   borderMode=cv2.BORDER_REPLICATE).ravel() for k in (0, 1)], axis=1)

    def follow(images: dict, frames: list[int], box):
        out = [box]
        current = box
        for f, g in zip(frames, frames[1:]):
            a, b = images[f], images[g]
            x, y, w, h = current
            full = (x + w / 2 - lines.BAND * w / 2, y + h / 2 - lines.BAND * h / 2, lines.BAND * w, lines.BAND * h)
            mask = np.zeros(a.shape, np.uint8)
            x0, y0 = max(0, int(full[0])), max(0, int(full[1]))
            x1, y1 = min(a.shape[1], int(full[0] + full[2])), min(a.shape[0], int(full[1] + full[3]))
            if x1 - x0 < 4 or y1 - y0 < 4:
                break
            mask[y0:y1, x0:x1] = 255
            mask[max(0, int(y)) : max(0, int(y + h)), max(0, int(x)) : max(0, int(x + w))] = 0
            points = cv2.goodFeaturesToTrack(a, 60, 0.01, 3, mask=mask)
            if points is None or len(points) < lines.MIN_POINTS:
                break
            points = points.reshape(-1, 2)
            reach = int(max(64, full[2], full[3]))  # room for the move inside the crop
            cx0, cy0 = max(0, x0 - reach), max(0, y0 - reach)
            cx1, cy1 = min(a.shape[1], x1 + reach), min(a.shape[0], y1 + reach)
            ca, cb = a[cy0:cy1, cx0:cx1], b[cy0:cy1, cx0:cx1]
            local = points - [cx0, cy0]
            ahead = local + sample(flow(ca, cb), local)
            back = ahead + sample(flow(cb, ca), ahead)
            inside = (ahead[:, 0] >= 0) & (ahead[:, 1] >= 0) & (ahead[:, 0] < ca.shape[1]) & (ahead[:, 1] < ca.shape[0])
            good = inside & (np.linalg.norm(back - local, axis=1) <= lines.FB_PX)
            if good.sum() < lines.MIN_POINTS:
                break
            matrix, inliers = cv2.estimateAffinePartial2D(points[good].astype(np.float32), (ahead[good] + [cx0, cy0]).astype(np.float32), method=cv2.RANSAC,
                                                          ransacReprojThreshold=reg.REPROJECTION_PX)
            if matrix is None or inliers is None or int(inliers.sum()) < lines.MIN_POINTS:
                break
            current = reg.move_box(matrix, current)
            out.append(current)
        return out + [None] * (len(frames) - len(out))

    lines.follow = follow


# ---------- runs ----------


def evidence(candidate: str, source: str, chosen: list[str]) -> None:
    (install_band if candidate in BANDS else install_follower)(candidate)
    for name in chosen or tl.names(source):
        row = tl.evidence(tl.load(source, name))
        tl.write(tl.DATA / "components" / candidate / source / f"{name}.json", row)
        print(candidate, name, len(row["links"]), f"{row['seconds']}s", row["peak_rss_gb"], "GB", flush=True)


SHAKEN = ("ROW", "HEIGHTS", "OVERLAP", "BAND", "BAND_SIDE", "MIN_BAND", "SEARCH", "COVERED", "EDGE")  # lines.py's fixed numbers


def variant_name(constant: str, factor: float) -> str:
    return f"var-{constant}-{factor:.1f}"


def shake(constant: str, factor: float) -> None:
    """Set one of lines.py's fixed numbers to `factor` times its value (plan §9.3-3: the numbers shaken by 20 %).
    The joining reads ROW, HEIGHTS and OVERLAP too, so a caller deciding variant evidence sets them the same way."""
    value = getattr(lines, constant) * factor
    setattr(lines, constant, round(value) if constant == "BAND_SIDE" else value)


def variants(sources: list[str]) -> None:
    """Evidence of every SHAKEN number at x0.8 and x1.2, the rest as lines.py (followed off, as lines.FOLLOW)."""
    for constant in SHAKEN:
        for factor in (0.8, 1.2):
            name = variant_name(constant, factor)
            original = getattr(lines, constant)
            shake(constant, factor)
            for source in sources:
                for video in tl.names(source):
                    path = tl.DATA / "components" / name / source / f"{video}.json"
                    if not path.exists():
                        tl.write(path, tl.evidence(tl.load(source, video)))
            setattr(lines, constant, original)
            print(name, "done", flush=True)


def sweep(candidate: str) -> None:
    root = tl.DATA / "components" / candidate
    floors = COUNTS if candidate in BANDS[1:] else tl.FLOORS
    tl.FLOORS[:] = floors  # the choice rule's grid for this candidate
    tl.sweep(evidence_root=root, out=tl.OUT / "components" / candidate, natural_top=None if candidate in BANDS[1:] else 1.0)


def follow_truth() -> None:
    """Per follower on the synthetic clips: from every fragment's last reading, follow its box for FOLLOW_S and compare
    each step with the drawn box of the fragment's text."""
    results = {}
    for name in FOLLOWERS:
        install_follower(name)
        counts = {"steps": 0, "right": 0, "wrong_valid": 0, "lost": 0}
        tick = time.perf_counter()
        for clip in tl.TEXT_CLIPS:
            video = tl.load("synthetic", clip)
            fragments, _ = tl.fragments_of(video)
            times = vio.load_times(video.asset)
            scale = video.asset.proxy.scale
            drawn = tl.read(tl.SYNTH / clip / "truth.json")["text_boxes"]
            frames = vio.sample_indices(times, tl.ANALYSIS_FPS)
            for x in fragments:
                text = video.truth.get(x.id)
                if text is None:
                    continue
                steps = [f for f in frames if f >= x.last[0] and times[f] - x.last[1] <= lines.FOLLOW_S]
                images = {f: cv2.cvtColor(i, cv2.COLOR_BGR2GRAY) for f, i in vio.iter_proxy(video.asset, steps)}
                for f, box in list(zip(steps, lines.follow(images, steps, x.last[2])))[1:]:
                    true = drawn[text][f]
                    if true is None:
                        continue
                    counts["steps"] += 1
                    if box is None:
                        counts["lost"] += 1
                    elif lines.same_place(box, tl._scaled(true, scale)):
                        counts["right"] += 1
                    else:
                        counts["wrong_valid"] += 1
        counts["seconds"] = round(time.perf_counter() - tick, 1)
        counts["peak_rss_gb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e9, 2)
        results[name] = counts
        print(name, counts, flush=True)
        lines.follow = _plain_follow
    tl.write(tl.OUT / "components" / "follow-truth.json", results)


_plain_follow = lines.follow


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("command", choices=["evidence", "sweep", "follow-truth", "variants"])
    cli.add_argument("rest", nargs="*")
    args = cli.parse_args()
    if args.command == "evidence":
        evidence(args.rest[0], args.rest[1], args.rest[2:])
    elif args.command == "variants":
        variants(args.rest or ["dstext", "synthetic"])
    elif args.command == "sweep":
        sweep(args.rest[0])
    else:
        follow_truth()
