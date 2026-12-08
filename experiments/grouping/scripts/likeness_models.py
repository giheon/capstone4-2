"""Picture-comparison candidates for evidence ② (plan §8.1): swap `registration.patch` / `registration.likeness`.

  ncc          the baseline (registration.py): normalised cross correlation, best within a quarter of the box
  dinov2-base  cosine of DINOv2-base pooled features of the two crops
  dinov3-base  cosine of DINOv3-base (timm) pooled features of the two crops

Same inputs for all: the grey analysis frames ② reads (the crop is repeated over three channels), the same "the area
must lie inside the picture" rule and the same flat-patch rule, so only the comparison differs. Features live in
memory for the run and are never written.

`install(name)` patches the registration module that consolidation.py calls; stay.py --likeness uses it.
"""

from __future__ import annotations

import cv2
import numpy as np

from privframe.core.video import registration as reg

NAMES = ("ncc", "dinov2-base", "dinov3-base")


def install(name: str) -> None:
    if name == "ncc":
        return
    import torch

    from models_check import embedder

    model, (h, w), mean, std, forward = embedder(name)
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    model = model.eval().to(device)
    mean_t, std_t = torch.tensor(mean, device=device).view(1, 3, 1, 1), torch.tensor(std, device=device).view(1, 3, 1, 1)

    def embed(image: np.ndarray, box) -> np.ndarray | None:
        x, y, bw, bh = (int(round(v)) for v in box)
        if bw < 2 or bh < 2 or not reg.inside(image, (x, y, bw, bh)):
            return None
        crop = image[y : y + bh, x : x + bw]
        if float(crop.std()) < 1e-3:
            return None
        crop = cv2.resize(crop, (w, h), interpolation=cv2.INTER_AREA if bw > w else cv2.INTER_LINEAR)
        tensor = torch.from_numpy(np.repeat(crop[None, None], 3, axis=1)).float().to(device) / 255.0
        with torch.inference_mode():
            out = forward(model, (tensor - mean_t) / std_t)
        vector = (out[1] if isinstance(out, tuple) else out).float().cpu().numpy()[0]
        return vector / (np.linalg.norm(vector) + 1e-12)

    def patch(image: np.ndarray, box):
        vector = embed(image, box)
        return None if vector is None else (vector, 1.0)

    def likeness(image: np.ndarray, box, reference) -> float | None:
        x, y, bw, bh = box
        if not reg.inside(image, (x - reg.SEARCH * bw, y - reg.SEARCH * bh, bw * (1 + 2 * reg.SEARCH), bh * (1 + 2 * reg.SEARCH))):
            return None  # the baseline's edge rule, so both answer "unverifiable" at the same places
        vector = embed(image, box)
        return None if vector is None else float(vector @ reference[0])

    reg.patch, reg.likeness = patch, likeness
