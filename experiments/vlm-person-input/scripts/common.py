"""Shared pieces of the person-VLM input experiment (design.md): loading a stored case the way the service sees it,
building the images of each arm from the service's own image plan, and the arm prompts.

Nothing here changes service code. Images of the current setup (B0) are built by the service functions themselves
(`person_image_plan`, `materialize`, `encode_jpeg(q80, 768)`), so `inputs.py check` can compare them byte for byte
with what the service stored."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np

from privframe.core.contracts import PersonGroup, Proxy, SegmentInfo, Track, VideoAsset
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
from privframe.core.infra.runtime import CostMeter, Services
from privframe.core.infra.settings import ROOT, CoreSettings
from privframe.core.video.analysis.person import prompts as person_prompts
from privframe.core.video.analysis.person.description import person_image_plan
from privframe.core.video.io import encode_jpeg, probe
from privframe.core.video.vlm import Vision
from privframe.core.video.vlm.frames import materialize

CASES = ROOT / "data" / "cases"
DATA = ROOT / "data" / "experiments" / "vlm-person-input"
RECORDS = ROOT / "experiments" / "vlm-person-input"

# Videos used to choose an arm, and the ones only used to check the chosen arm at the end (design §4.5).
SELECTION = ("R01", "R02", "R03", "R04", "S01", "S04")
CONFIRMATION = ("S02", "S05")
DEMO = ("R01", "R02", "R03", "R04")

QUALITY, MAX_SIDE = 80, 768  # the service's encoding (vlm/client.py)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=1, default=str)


# ---------- a stored case as the service sees it ----------


class StoredCase:
    """A case directory under data/cases with its tracks, persons and the stored person-VLM records."""

    def __init__(self, case_id: str, *, evidence_dir: Path | None = None):
        self.id = case_id
        self.dir = CASES / case_id
        meta = read(self.dir / "case.json")["meta"]
        self.meta = meta
        original, _ = probe(self.dir / "original.mp4")
        proxy, _ = probe(self.dir / "proxy.mp4")
        self.asset = VideoAsset(
            meta=original, pts_path=str(self.dir / "pts.json"),
            proxy=Proxy(path=str(self.dir / "proxy.mp4"), width=proxy.width, height=proxy.height,
                        scale=proxy.display_height / original.display_height, frame_count=proxy.frame_count, pts_identical=True),
        )
        settings = CoreSettings()
        overrides = dict(meta.get("overrides") or {})
        self.profile = resolve(load_catalog(settings.pipeline_dir), load_profile(settings.pipeline_dir, meta["profileId"]), overrides)
        self.services = Services(settings, self.profile, CostMeter(0))
        self.vision = Vision(self.services, self.asset, evidence_dir=evidence_dir)
        base = self.dir / "perception"
        self.tracks = [Track.model_validate(t) for t in read(base / "tracks.json")]
        self.persons = {p["id"]: PersonGroup.model_validate(p) for p in read(base / "persons.json")["persons"]}
        self.segments = {s["id"]: SegmentInfo.model_validate(s) for s in read(base / "segments.json")}
        self.ledger = read(base / "linked_people.json") if (base / "linked_people.json").exists() else {}
        more = base / "linked_more.json"
        if more.exists():
            self.ledger.update(read(more))

    def described(self) -> list[str]:
        """Persons the service sent to the person VLM, in the order of its ledger."""
        return [pid for pid, row in self.ledger.items() if row.get("request_dir")]

    def stored_call(self, person_id: str) -> Path:
        return self.dir / self.ledger[person_id]["request_dir"]

    def plan(self, person_id: str) -> list[dict[str, Any]]:
        return person_image_plan(self.persons[person_id], self.tracks, self.asset)


# ---------- arms ----------

def stroke_px(w: float, h: float) -> int:
    """Line width of a box drawn on a crop, as in the 2026-12-05 marked-crop experiment
    (data/experiments/video/linked-v2-marked-crops-20261205/replay/compare.py `geometry`): 5.5 % of the box's
    shorter side in the pixels of the image that is sent, 1–3 px."""
    return max(1, min(3, round(0.055 * min(w, h))))


def sent_ratio(shape: tuple[int, ...], max_side: int | None = MAX_SIDE) -> float:
    """Pixels of the sent image per crop pixel when only `encode_jpeg`'s downscale applies."""
    longest = max(shape[:2])
    return min(1.0, max_side / longest) if max_side else 1.0


def draw_box_on_crop(crop: np.ndarray, row: dict[str, Any], ratio: float, scale: float = 1.0) -> np.ndarray:
    """A red band just outside the detection box (the face box for a face track), drawn on the crop's own pixels
    before the single JPEG encoding. `ratio` = sent pixels per crop pixel, so the band has the 12-05 width in the
    image the model sees. The 12-05 run drew on an already encoded q80 JPEG and saved it again at q95; this does not.
    `scale` (experiment A, upscaling): `crop` was already enlarged by this factor; box and band are enlarged with it,
    so the band keeps its relative width. scale 1.0 gives exactly the B images."""
    x, y, w, h = row["box"]
    cx, cy = row["crop_box"][0], row["crop_box"][1]
    stroke = max(1, round(stroke_px(w * ratio, h * ratio) / ratio))
    if scale != 1.0:
        stroke = max(1, round(stroke * scale))
    H, W = crop.shape[:2]
    left, top = round((x - cx) * scale), round((y - cy) * scale)
    right, bottom = round((x - cx + w) * scale), round((y - cy + h) * scale)
    image = crop.copy()
    outer = (max(0, left - stroke), max(0, top - stroke), min(W, right + stroke), min(H, bottom + stroke))
    inner = (max(0, left), max(0, top), min(W, right), min(H, bottom))
    image[outer[1]:outer[3], outer[0]:outer[2]] = (0, 0, 255)  # BGR red
    image[inner[1]:inner[3], inner[0]:inner[2]] = crop[inner[1]:inner[3], inner[0]:inner[2]]
    return image


ARMS = {
    # name: (frame kept, crops boxed)
    "B0": (True, False),
    "B1": (True, True),
    "B3": (False, True),
}


def arm_images(case: StoredCase, plan: list[dict[str, Any]], arm: str) -> tuple[list[dict[str, Any]], list[bytes]]:
    """The plan rows and JPEG bytes of one arm. B0 is exactly the service path."""
    frame_kept, crops_boxed = ARMS[arm]
    rows = [row for row in plan if frame_kept or row["role"] != "boxed"]
    images = materialize(case.vision, rows)
    if crops_boxed:
        images = [draw_box_on_crop(image, row, sent_ratio(image.shape)) if row["role"] == "crop" else image
                  for image, row in zip(images, rows, strict=True)]
    if not frame_kept:  # image numbers follow what is sent
        rows = [{**row, "image_index": i} for i, row in enumerate(rows, 1)]
    return rows, [encode_jpeg(image, quality=QUALITY, max_side=MAX_SIDE) for image in images]


# ---------- experiment A (stage2/README.md §2): one factor at a time on top of B3 ----------

A_BASE = "B3"  # images: boxed crops only; prompt: B3's
A_FACTORS = ("up", "cap", "q95")
UPSCALE_TO, CAP_SIDE, HIGH_QUALITY = 768, 1536, 95


def a_factors(arm: str) -> set[str]:
    """'A0' = B3 as it is; 'A-up', 'A-cap', 'A-q95', or a combination such as 'A-up+cap'."""
    if arm == "A0":
        return set()
    if not arm.startswith("A-"):
        raise ValueError(arm)
    factors = set(arm[2:].split("+"))
    if not factors <= set(A_FACTORS):
        raise ValueError(arm)
    return factors


def a_images(case: StoredCase, plan: list[dict[str, Any]], arm: str) -> tuple[list[dict[str, Any]], list[bytes]]:
    """B3's images with the arm's factors.
    up: a crop whose long side is under 768 is enlarged (cubic) to 768, then boxed with the band scaled alike.
    cap: the boxed crop is reduced only above 1536 (A0: above 768). q95: JPEG quality 95 (A0: 80).
    The band width is A0's in crop pixels in every arm, so only the resolution changes."""
    import cv2

    factors = a_factors(arm)
    rows = [row for row in plan if row["role"] != "boxed"]
    images = materialize(case.vision, rows)
    out = []
    for image, row in zip(images, rows, strict=True):
        ratio, scale = sent_ratio(image.shape), 1.0  # ratio: A0's 768 cap, which sets the band width
        if "up" in factors and max(image.shape[:2]) < UPSCALE_TO:
            scale = UPSCALE_TO / max(image.shape[:2])
            image = cv2.resize(image, (round(image.shape[1] * scale), round(image.shape[0] * scale)), interpolation=cv2.INTER_CUBIC)
        if row["role"] == "crop":
            image = draw_box_on_crop(image, row, ratio, scale)
        out.append(encode_jpeg(image, quality=HIGH_QUALITY if "q95" in factors else QUALITY,
                               max_side=CAP_SIDE if "cap" in factors else MAX_SIDE))
    return [{**row, "image_index": i} for i, row in enumerate(rows, 1)], out


# ---------- prompts (design §4.8; only the first paragraph differs) ----------

IMAGES_B0 = person_prompts._V2_IMAGES
IMAGES_B1 = ("첫 번째 이미지는 영상의 한 프레임이며, 빨간 상자 안이 설명할 인물이다. 나머지 이미지는 빨간 상자 안의 인물을 서로 다른 시간대에 "
             "추출한 이미지이며, 각 이미지에서도 빨간 상자 안이 설명할 인물이다.")
IMAGES_B3 = "입력 이미지는 설명할 인물을 서로 다른 시간대에 추출한 이미지이며, 각 이미지에서 빨간 상자 안이 설명할 인물이다."
FIRST = {"B0": IMAGES_B0, "B1": IMAGES_B1, "B3": IMAGES_B3}


def arm_prompt(arm: str) -> str:
    base = person_prompts.PERSON_PROMPT_V2
    assert base.startswith(IMAGES_B0 + "\n\n"), "PERSON_PROMPT_V2 no longer starts with its image paragraph"
    return FIRST[arm] + base[len(IMAGES_B0):]


def prompt_hashes() -> dict[str, str]:
    return {arm: sha(arm_prompt(arm).encode())[:12] for arm in FIRST}
