"""Synthetic clips whose truth is known by construction (plan §9.2): what stays where, what the camera did, which
value a text line showed when. They exist to measure the parts (camera compensation, ring registration, following,
picture comparison, value recording), where real videos give no exact answer.

A clip is one still frame of a public calibration sequence (never a registered video) seen through a moving window.
It holds people or text, never both, so that nothing covers a place without the truth saying so:
  people   stationary people of that frame (ground-truth boxes). Their detections are simulated with misses, so the
           fragments and the gaps are known. In a "swap" another person's picture takes the place during a gap (the
           two fragments must not be joined); in a "crossing" something passes in front during a gap. Whenever
           anything covers any part of a place, the truth lists it (`hidden`) and the place is not detected.
  text     lines whose value changes at known times: fixed on the screen (overlay), fixed in the scene (sign), or on a
           panel that moves through the scene (vehicle side). Their positions never overlap.

    uv run python experiments/grouping/scripts/synth.py            # writes data/experiments/grouping/synthetic/<clip>/
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())
SOURCE = ROOT / "data/experiments/grouping/public/source"
OUT = ROOT / "data/experiments/grouping/synthetic"
FONT = "/System/Library/Fonts/AppleSDGothicNeo.ttc"
SIZE = (1280, 720)  # the window; the still scene is 1920x1080, so the window can pan about 300 px either way
FPS = 30.0
ANALYSIS_FPS = 12.0
WORDS = ("약국", "출입금지", "우리은행", "CAFE 24", "주차장 입구", "OPEN", "3번 출구", "분식")


@dataclass(frozen=True)
class Spec:
    name: str
    sequence: str  # a calibration sequence
    frame: int  # the still frame (1-based image number)
    camera: str  # fixed | shake | pan | pan-zoom-roll
    seed: int
    content: str = "people"  # people | text
    seconds: float = 20.0
    people: int = 6
    swaps: int = 1
    crossings: int = 1


# still frames were picked only for how many well visible, non-overlapping people they have
SPECS = (
    Spec("fixed-02", "MOT17-02", 1, "fixed", 1),
    Spec("shake-02", "MOT17-02", 201, "shake", 2),
    Spec("pan-02", "MOT17-02", 151, "pan", 3),
    Spec("pan-10", "MOT17-10", 1, "pan", 4),
    Spec("zoomroll-10", "MOT17-10", 301, "pan-zoom-roll", 5),
    Spec("zoomroll-13", "MOT17-13", 1, "pan-zoom-roll", 6),
    Spec("text-fixed-02", "MOT17-02", 401, "fixed", 7, content="text"),
    Spec("text-pan-10", "MOT17-10", 201, "pan", 8, content="text"),
    Spec("text-zoomroll-13", "MOT17-13", 301, "pan-zoom-roll", 9, content="text"),
)


# ---------- camera ----------


def camera(spec: Spec, count: int, canvas: tuple[int, int]) -> np.ndarray:
    """One 2x3 matrix per frame, scene pixels -> window pixels: a similarity (scale, roll, shift)."""
    rng = np.random.default_rng(spec.seed)
    t = np.arange(count) / FPS
    width, height = SIZE
    reach = ((canvas[0] - width) / 2 - 40, (canvas[1] - height) / 2 - 40)
    shake = np.zeros((count, 2))
    if spec.camera != "fixed":  # hand shake: smoothed noise of about one pixel
        shake = np.stack([np.convolve(rng.normal(0, 4.0, count + 14), np.ones(15) / 15, "valid") for _ in range(2)], axis=1)
    pan = np.zeros((count, 2))
    zoom, roll = np.ones(count), np.zeros(count)
    if spec.camera in ("pan", "pan-zoom-roll"):
        period, phase = rng.uniform(9, 16, 2), rng.uniform(0, 2 * math.pi, 2)
        pan = np.stack([0.8 * reach[i] * np.sin(2 * math.pi * t / period[i] + phase[i]) for i in range(2)], axis=1)
    if spec.camera == "pan-zoom-roll":
        zoom = 1 + 0.06 * np.sin(2 * math.pi * t / rng.uniform(7, 12) + rng.uniform(0, 6))
        roll = np.radians(1.5) * np.sin(2 * math.pi * t / rng.uniform(6, 11) + rng.uniform(0, 6))
    out = np.zeros((count, 2, 3))
    for i in range(count):
        centre = np.array([canvas[0] / 2, canvas[1] / 2]) + pan[i] + shake[i]
        c, s = zoom[i] * math.cos(roll[i]), zoom[i] * math.sin(roll[i])
        linear = np.array([[c, -s], [s, c]])
        out[i, :, :2] = linear
        out[i, :, 2] = np.array([width / 2, height / 2]) - linear @ centre
    return out


def project(matrix: np.ndarray, box: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    """A scene box seen through the window: the upright box around its four corners."""
    x, y, w, h = box
    corners = np.array([[x, y, 1], [x + w, y, 1], [x, y + h, 1], [x + w, y + h, 1]]) @ matrix.T
    (x0, y0), (x1, y1) = corners.min(axis=0), corners.max(axis=0)
    return (float(x0), float(y0), float(x1 - x0), float(y1 - y0))


def inside(box: tuple[float, float, float, float]) -> float:
    """Share of the box that is inside the window."""
    x, y, w, h = box
    shown = max(0.0, min(x + w, SIZE[0]) - max(x, 0.0)) * max(0.0, min(y + h, SIZE[1]) - max(y, 0.0))
    return shown / (w * h) if w > 0 and h > 0 else 0.0


# ---------- scene ----------


def truth_boxes(sequence: str, frame: int) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Well visible pedestrians and static people of one frame."""
    rows = []
    with (SOURCE / sequence / "gt/gt.txt").open() as stream:
        for row in csv.reader(stream):
            if int(float(row[0])) == frame and int(float(row[7])) in (1, 7) and float(row[8]) >= 0.8:
                x, y, w, h = (float(v) for v in row[2:6])
                rows.append((row[1], (x - 1, y - 1, w, h)))
    return rows


def overlap(a, b) -> float:
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return max(0.0, w) * max(0.0, h) / min(a[2] * a[3], b[2] * b[3])


def text_patch(value: str, height: int, dark: bool) -> np.ndarray:
    font = ImageFont.truetype(FONT, int(height * 0.7))
    width = int(font.getlength(value) + height * 0.6)
    image = Image.new("RGB", (width, height), (20, 20, 20) if dark else (240, 240, 235))
    ImageDraw.Draw(image).text((height * 0.3, height * 0.12), value, font=font, fill=(245, 245, 245) if dark else (15, 15, 15))
    return cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)


def slab_box(event: dict, place: tuple, t: float) -> tuple[float, float, float, float] | None:
    """What passes in front of a place during a crossing: a slab wider than the person, moving left to right."""
    if not event["from"] <= t < event["to"]:
        return None
    x, y, w, h = place
    done = (t - event["from"]) / (event["to"] - event["from"])
    return (x - 2.2 * w + done * 3.6 * w, y - 0.1 * h, 1.6 * w, 1.2 * h)


def paste(target: np.ndarray, patch: np.ndarray, x: float, y: float) -> None:
    x, y = int(round(x)), int(round(y))
    h, w = patch.shape[:2]
    x0, y0, x1, y1 = max(0, x), max(0, y), min(target.shape[1], x + w), min(target.shape[0], y + h)
    if x1 > x0 and y1 > y0:
        target[y0:y1, x0:x1] = patch[y0 - y : y1 - y, x0 - x : x1 - x]


def build(spec: Spec) -> dict:
    """Everything about the clip except its pixels: camera, people (places, identities, fragments), texts."""
    rng = np.random.default_rng(spec.seed + 1000)
    still = cv2.imread(str(SOURCE / spec.sequence / "img1" / f"{spec.frame:06d}.jpg"))
    canvas = (still.shape[1], still.shape[0])
    count = int(spec.seconds * FPS)
    matrices = camera(spec, count, canvas)
    middle = (canvas[0] / 2 - SIZE[0] / 2, canvas[1] / 2 - SIZE[1] / 2, SIZE[0], SIZE[1])

    # people: non-overlapping, big enough, in the part of the scene the window starts on
    candidates = [(who, box) for who, box in truth_boxes(spec.sequence, spec.frame) if box[3] >= 90 and overlap(box, middle) >= 0.99]
    chosen: list[tuple[str, tuple]] = []
    for index in rng.permutation(len(candidates)) if spec.content == "people" else ():
        who, box = candidates[index]
        if all(overlap(box, other) == 0 for _, other in chosen):
            chosen.append((who, box))
        if len(chosen) == spec.people:
            break
    # donors for swaps: other identities, from a frame far from the still
    far = spec.frame + 250 if spec.frame < 300 else spec.frame - 250
    donors = [(who, box) for who, box in truth_boxes(spec.sequence, far) if box[3] >= 90 and who not in {w for w, _ in chosen}]
    samples = sorted({int(round(k * FPS / ANALYSIS_FPS)) for k in range(int(spec.seconds * ANALYSIS_FPS))} & set(range(count)))
    people, fragments, events = [], [], []
    plans = []
    for number, (who, box) in enumerate(chosen, 1):
        place = f"p{number}"
        kind = "swap" if number <= spec.swaps and donors else "crossing" if number <= spec.swaps + spec.crossings else "plain"
        # detected stretches and misses; the special gap is long enough to hold its event
        gaps, t = [], float(rng.uniform(1.5, 4.0))
        special = float(rng.uniform(6.0, spec.seconds - 7.0))
        while t < spec.seconds - 1.0:
            length = float(rng.choice([0.4, 0.8, 1.5, 3.0, 6.0]))
            gaps.append((t, t + length))
            t += length + float(rng.uniform(2.0, 5.0))
        if kind != "plain":
            gaps = [g for g in gaps if g[1] < special - 0.5 or g[0] > special + 3.5] + [(special, special + 3.0)]
        identities = [{"id": f"{place}:{who}", "from": 0.0, "to": spec.seconds}]
        if kind == "swap":
            donor = donors[int(rng.integers(len(donors)))]
            change = special + 1.5
            identities = [{"id": f"{place}:{who}", "from": 0.0, "to": change}, {"id": f"{place}:{donor[0]}", "from": change, "to": spec.seconds}]
            events.append({"kind": "swap", "place": place, "at": change, "donor_frame": far, "donor_box": donor[1]})
        if kind == "crossing":
            events.append({"kind": "crossing", "place": place, "from": special + 0.5, "to": special + 2.5})
        plans.append((place, kind, who, box, identities, gaps))
    for place, kind, who, box, identities, gaps in plans:
        # anything in front of the place, also a slab that is crossing a neighbour
        covered = [any((slab := slab_box(e, next(b for p, _, _, b, _, _ in plans if p == e["place"]), f / FPS)) is not None and overlap(box, slab) > 0
                       for e in events if e["kind"] == "crossing") for f in range(count)]
        hidden, f = [], 0
        while f < count:
            if covered[f]:
                end = f
                while end + 1 < count and covered[end + 1]:
                    end += 1
                hidden.append((round(f / FPS, 4), round((end + 1) / FPS, 4)))
                f = end
            f += 1
        boxes = [project(matrices[f], box) for f in range(count)]
        run: list[int] = []
        for f in [*samples, None]:
            seen = f is not None and inside(boxes[f]) >= 0.6 and not covered[f] and not any(a <= f / FPS < b for a, b in gaps)
            if seen:
                run.append(f)
            elif run:
                who_now = next(i["id"] for i in identities if i["from"] <= run[0] / FPS < i["to"])
                assert who_now == next(i["id"] for i in identities if i["from"] <= run[-1] / FPS < i["to"])  # no fragment spans a swap
                if len(run) >= 3:
                    fragments.append({"track": f"T{len(fragments) + 1}", "place": place, "identity": who_now, "frames": run})
                run = []
        people.append({"place": place, "kind": kind, "scene_box": box, "identities": identities, "gaps": gaps, "hidden": hidden})

    # texts: value, start, end
    def spans(values: list[str], low: float, high: float) -> list[tuple[str, float, float]]:
        out, t = [], 0.0
        for value in values:
            if t >= spec.seconds:
                break
            end = min(spec.seconds, t + float(rng.uniform(low, high)))
            out.append((value, round(t, 3), round(end, 3)))
            t = end
        return out

    speed, speeds = int(rng.integers(20, 60)), []
    for _ in range(40):
        speed = int(np.clip(speed + rng.integers(-4, 5), 0, 110))
        if not speeds or speeds[-1] != f"{speed} km/h":
            speeds.append(f"{speed} km/h")
    words = [WORDS[i] for i in rng.permutation(len(WORDS))]
    # screen lines sit at the bottom corners of the window; scene lines in the top band and the moving panel in the
    # middle band of the scene, so that no line ever covers another whatever the camera does
    texts = [
        {"id": "screen-speed", "reference": "screen", "height": 34, "dark": True, "at": (40.0, SIZE[1] - 70.0), "values": spans(speeds, 1.0, 2.5)},
        {"id": "screen-fixed", "reference": "screen", "height": 30, "dark": True, "at": (SIZE[0] - 330.0, SIZE[1] - 66.0), "values": [("2026/12/07 CAM 03", 0.0, spec.seconds)]},
        {"id": "scene-sign", "reference": "scene", "height": 44, "dark": False, "at": (middle[0] + 120.0, middle[1] + 60.0), "values": [(words[0], 0.0, spec.seconds)]},
        {"id": "scene-board", "reference": "scene", "height": 40, "dark": True, "at": (middle[0] + 700.0, middle[1] + 90.0), "values": spans(words[1:5] * 3, 3.0, 6.0)},
        {"id": "moving-panel", "reference": "object", "height": 46, "dark": False, "at": (middle[0] + 60.0, middle[1] + 330.0),
         "velocity": (float(rng.uniform(25, 45)), float(rng.uniform(-4, 4))), "values": [(words[5], 0.0, spec.seconds)]},
    ] if spec.content == "text" else []
    return {"spec": asdict(spec), "fps": FPS, "frames": count, "size": SIZE, "canvas": canvas, "camera": matrices.round(6).tolist(),
            "people": people, "fragments": fragments, "events": events, "texts": texts, "donor_frame": far}


def text_state(text: dict, t: float) -> tuple[str, tuple[float, float]] | None:
    """The value shown at `t` and where its top-left corner is (window pixels for screen text, scene pixels otherwise)."""
    value = next((v for v, a, b in text["values"] if a <= t < b), None)
    if value is None:
        return None
    x, y = text["at"]
    if text["reference"] == "object":
        x, y = x + text["velocity"][0] * t, y + text["velocity"][1] * t
    return value, (x, y)


def text_box(clip: dict, text: dict, frame: int) -> tuple[float, float, float, float] | None:
    """Where the line is in the window at `frame` (None when no value is shown)."""
    state = text_state(text, frame / clip["fps"])
    if state is None:
        return None
    value, (x, y) = state
    h, w = text_patch(value, text["height"], text["dark"]).shape[:2]
    return (x, y, float(w), float(h)) if text["reference"] == "screen" else project(np.array(clip["camera"][frame]), (x, y, w, h))


def render(clip: dict, frames: list[int] | None = None):
    """Yield (frame index, BGR image)."""
    spec = Spec(**clip["spec"])
    source = SOURCE / spec.sequence / "img1"
    still = cv2.imread(str(source / f"{spec.frame:06d}.jpg"))
    donor = cv2.imread(str(source / f"{clip['donor_frame']:06d}.jpg"))
    places = {p["place"]: p["scene_box"] for p in clip["people"]}
    for f in frames if frames is not None else range(clip["frames"]):
        t = f / clip["fps"]
        scene = still.copy()
        for event in clip["events"]:
            x, y, w, h = places[event["place"]]
            if event["kind"] == "swap" and t >= event["at"]:
                dx, dy, dw, dh = (int(round(v)) for v in event["donor_box"])
                crop = donor[max(0, dy) : dy + dh, max(0, dx) : dx + dw]
                paste(scene, cv2.resize(crop, (int(round(w)), int(round(h))), interpolation=cv2.INTER_AREA), x, y)
        for text in clip["texts"]:
            state = text_state(text, t)
            if state and text["reference"] != "screen":
                paste(scene, text_patch(state[0], text["height"], text["dark"]), *state[1])
        for event in clip["events"]:  # something passes in front: a striped grey slab
            box = slab_box(event, places[event["place"]], t) if event["kind"] == "crossing" else None
            if box:
                slab = np.full((int(box[3]), int(box[2]), 3), 90, np.uint8)
                slab[::7] = 140
                paste(scene, slab, box[0], box[1])
        image = cv2.warpAffine(scene, np.array(clip["camera"][f]), SIZE, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        for text in clip["texts"]:
            state = text_state(text, t)
            if state and text["reference"] == "screen":
                paste(image, text_patch(state[0], text["height"], text["dark"]), *state[1])
        yield f, image


def tracks(clip: dict, seed: int) -> list[dict]:
    """The fragments as tracks of the pipeline's contract (kind person), with a little box noise as a detector has."""
    rng = np.random.default_rng(seed + 2000)
    boxes = {p["place"]: p["scene_box"] for p in clip["people"]}
    out = []
    for fragment in clip["fragments"]:
        points = []
        for f in fragment["frames"]:
            x, y, w, h = project(np.array(clip["camera"][f]), boxes[fragment["place"]])
            noise = rng.normal(0, 0.01, 4) * (w, h, w, h)
            points.append({"f": f, "t": round(f / clip["fps"], 6), "box": [x + noise[0], y + noise[1], w + noise[2], h + noise[3]], "score": 0.9})
        out.append({"id": fragment["track"], "kind": "person", "segment": "S1", "points": points})
    return out


def write(spec: Spec) -> Path:
    clip = build(spec)
    dest = OUT / spec.name
    dest.mkdir(parents=True, exist_ok=True)
    encoder = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{SIZE[0]}x{SIZE[1]}", "-r", str(FPS), "-i", "-",
                                "-c:v", "libx264", "-crf", "12", "-preset", "fast", "-pix_fmt", "yuv420p", str(dest / "clip.mp4")], stdin=subprocess.PIPE)
    for _, image in render(clip):
        encoder.stdin.write(image.tobytes())
    encoder.stdin.close()
    assert encoder.wait() == 0
    clip["text_boxes"] = {text["id"]: [text_box(clip, text, f) for f in range(clip["frames"])] for text in clip["texts"]}
    (dest / "truth.json").write_text(json.dumps(clip, ensure_ascii=False) + "\n")
    (dest / "tracks.json").write_text(json.dumps(tracks(clip, spec.seed), ensure_ascii=False) + "\n")
    return dest


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--only", nargs="+", choices=[s.name for s in SPECS])
    args = cli.parse_args()
    for spec in SPECS:
        if not args.only or spec.name in args.only:
            where = write(spec)
            made = json.loads((where / "truth.json").read_text())
            print(spec.name, spec.camera, "people", len(made["people"]), "fragments", len(made["fragments"]),
                  "events", [e["kind"] for e in made["events"]], "texts", len(made["texts"]), flush=True)
