"""Public video text (DSText V2) for calibrating and checking text-line grouping (plan §9.2, stage 3).

  fetch    unpack the downloaded archives (Zenodo 10010840, CC BY 4.0, no sign-up) and fix the split
  capture  run the service's first text stage on a video: shot cuts -> RapidOCR (rapidocr-spatial-adaptive-readings)
  label    line truth from the word annotations, and the truth line of every text fragment the OCR made
  report   numbers before any grouping (calibration videos only)

    uv run python experiments/grouping/scripts/text_public.py fetch
    uv run python experiments/grouping/scripts/text_public.py capture [--all | Video_101_0_1 ...]
    uv run python experiments/grouping/scripts/text_public.py label [--all | ...]
    uv run python experiments/grouping/scripts/text_public.py report

The split was fixed before any video was looked at (2026-12-07): the annotated training videos, by scenario folder
and then by video number, taken alternately within each folder (first = calibration). Held-out videos are captured
the same way but `label` refuses them until one frozen combination is evaluated on them, once (plan §8.1-5).

Line truth (written before any grouping was run): DSText annotates words, each with an id that follows the same
word instance over frames, also when its value changes (a clock, a score). Two words are on one line when, in at least
half of the frames that show both and in at least MIN_FRAMES of them, they sit on one row (vertical centres within
half the smaller height, heights within 1.5 times) with a horizontal gap of at most the larger height. A line is a
connected set of such words. Nothing about the OCR or the grouping goes into the truth.

Content change at one place (user decision 4, plan §5.1: a line whose value changes is one target). DSText gives a
word a new id when its value changes (a clock: '21:51' then '21:52'), so the line truth above splits such a line.
The target truth joins two lines when, in the annotations alone, the second starts at most CHANGE_S after the first
ends, in the same shot, both stay put in the picture over their whole lives (every box of the line at the place of
its middle box), and the first's last box and the second's first box are at one place. Chained: a clock is one
target. A text that changes while it moves (a sign seen from a moving camera) is not joined: the truth stays strict.
Both truths are kept (`line`, `target`); this rule was fixed before any grouping ran (2026-12-07).

A fragment (one text track of the OCR) gets the line of most of its readings; a reading gets the line holding most of
the width of the words it covers (a word is covered when half of it lies inside the reading box widened by a tenth of
its height and its height is 0.4-2.5 times the box's). Readings that cover no word count for nothing; a fragment none
of whose readings covers a word has no truth (None) and is never counted as right.

The downloaded files are data, not code: nothing in them is run, and they stay under data/ (git-ignored).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())
DATA = ROOT / "data/experiments/grouping/text-public"
SOURCE = DATA / "source"
CAPTURE = DATA / "capture"
PROFILE = "service-yolo-plate-fusion-v2"  # the service default; only the OCR candidate differs
OCR = "rapidocr-spatial-adaptive-readings"

ROW = 0.5  # vertical centres within this share of the smaller height
HEIGHTS = 1.5  # heights within this ratio
GAP = 1.0  # horizontal gap at most this share of the larger height
MIN_FRAMES = 3
MIN_SHARE = 0.5  # of the frames showing both words
COVER = 0.5  # share of a word inside the (widened) reading box
WORD_HEIGHT = (0.4, 2.5)  # word height / reading box height
CHANGE_S = 1.0  # content change: the next value starts at most this long after the last one ends


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


# ---------- split ----------


def annotations() -> dict[str, Path]:
    return {p.name.removesuffix("_GT.xml"): p for p in sorted((SOURCE / "ann").glob("*/*_GT.xml"))}


def split() -> dict[str, list[str]]:
    """Fixed rule: alternate within each scenario folder, by video number."""
    out: dict[str, list[str]] = {"calibration": [], "held_out": []}
    by_folder: dict[str, list[str]] = defaultdict(list)
    for name, path in annotations().items():
        by_folder[path.parent.name].append(name)
    for folder in sorted(by_folder):
        for index, name in enumerate(sorted(by_folder[folder], key=lambda n: int(n.split("_")[1]))):
            out["calibration" if index % 2 == 0 else "held_out"].append(name)
    return out


def fetch() -> None:
    videos = SOURCE / "videos"
    videos.mkdir(parents=True, exist_ok=True)
    for archive in sorted((SOURCE / "zips").glob("split_*.zip")):
        with zipfile.ZipFile(archive) as z:
            for member in z.namelist():
                if member.lower().endswith(".mp4") and ".." not in member and not member.startswith("/"):
                    target = videos / Path(member).name
                    if not target.exists():
                        target.write_bytes(z.read(member))
    found = {p.stem for p in videos.glob("*.mp4")}
    parts = split()
    write(DATA / "split.json", {**parts, "rule": "alternate within each scenario folder by video number, first = calibration",
                                "missing_video": sorted(set(annotations()) - found)})
    print({k: len(v) for k, v in parts.items()}, "videos", len(found), "missing", sorted(set(annotations()) - found))


# ---------- capture: the service's first text stage ----------


def profile():
    from privframe.core.infra.pipeline import load_catalog, load_profile, resolve

    path = ROOT / "configs/pipeline"
    return resolve(load_catalog(path), load_profile(path, PROFILE), {"perception.ocr": OCR})


def capture_video(source: Path, dest: Path, annotated_frames: int | None = None) -> dict:
    """The service's first text stage on one video file: proxy, shot cuts, OCR with readings kept."""
    import time

    from privframe.core.video import io, perception

    chosen = profile()
    dest.mkdir(parents=True, exist_ok=True)
    tick = time.perf_counter()
    asset = io.prepare(source.resolve(), dest)
    write(dest / "asset.json", asset.model_dump())
    times = io.load_times(asset)
    segments = perception.find_segments(asset, times, chosen)
    write(dest / "segments.json", [s.model_dump() for s in segments])
    tracks, texts, readings = perception.read_text(asset, times, segments, chosen)
    write(dest / "texts.json", {"tracks": [t.model_dump() for t in tracks], "texts": [t.model_dump() for t in texts]})
    write(dest / "ocr_readings.json", {"tracks": readings})
    run = {"profile": chosen.id, "ocr": OCR, "config_hash": chosen.config_hash, "source_sha256": asset.meta.sha256,
           "git": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
           "frames": len(times), "annotated_frames": annotated_frames, "segments": len(segments), "fragments": len(tracks),
           "seconds": round(time.perf_counter() - tick, 1), "size": [asset.meta.display_width, asset.meta.display_height]}
    write(dest / "run.json", run)
    return run


def capture(names: list[str]) -> None:
    for name in names:
        dest = CAPTURE / name
        if (dest / "run.json").exists():
            continue
        frames = len(ET.parse(annotations()[name]).getroot().findall("frame"))
        print(name, capture_video(SOURCE / "videos" / f"{name}.mp4", dest, frames), flush=True)


# ---------- truth ----------


def words(name: str) -> dict[int, list[tuple[str, tuple[float, float, float, float], str]]]:
    """frame index (0-based, as decoded) -> [(word id, (x, y, w, h) original pixels, transcription)]."""
    out: dict[int, list] = {}
    for frame in ET.parse(annotations()[name]).getroot().findall("frame"):
        rows = []
        for obj in frame.findall("object"):
            xs = [float(p.get("x")) for p in obj.findall("Point")]
            ys = [float(p.get("y")) for p in obj.findall("Point")]
            if xs and max(xs) > min(xs) and max(ys) > min(ys):
                rows.append((obj.get("ID"), (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)), obj.get("Transcription") or ""))
        out[int(frame.get("ID")) - 1] = rows
    return out


def neighbours(a, b) -> bool:
    (ax, ay, aw, ah), (bx, by, bw, bh) = a, b
    low, high = min(ah, bh), max(ah, bh)
    if low <= 0 or high / low > HEIGHTS or abs((ay + ah / 2) - (by + bh / 2)) > ROW * low:
        return False
    return max(ax, bx) - min(ax + aw, bx + bw) <= GAP * high


def lines(by_frame) -> dict[str, str]:
    """word id -> line id (the smallest word id of its line)."""
    together, both = Counter(), Counter()
    for rows in by_frame.values():
        for (i, a, _), (j, b, _) in combinations(sorted(rows), 2):
            if i == j:
                continue
            pair = (i, j) if i < j else (j, i)
            both[pair] += 1
            if neighbours(a, b):
                together[pair] += 1
    parent: dict[str, str] = {}

    def root(x: str) -> str:
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for rows in by_frame.values():
        for i, _, _ in rows:
            root(i)
    for pair, n in together.items():
        if n >= MIN_FRAMES and n >= MIN_SHARE * both[pair]:
            a, b = root(pair[0]), root(pair[1])
            if a != b:
                parent[max(a, b, key=int)] = min(a, b, key=int)
    return {i: root(i) for i in parent}


def _same_place_v1(a, b) -> bool:
    """The place test the target truth was built with (lines.same_place as it was on 2026-12-07, ROW 0.5), frozen
    here so that the truth does not move when the system's test changes."""
    (ax, ay, aw, ah), (bx, by, bw, bh) = a, b
    low, high = min(ah, bh), max(ah, bh)
    if low <= 0 or min(aw, bw) <= 0 or high / low > 1.5 or abs((ay + ah / 2) - (by + bh / 2)) > 0.5 * low:
        return False
    return min(ax + aw, bx + bw) - max(ax, bx) >= 0.8 * min(aw, bw)


def targets(by_frame, line: dict[str, str], shots: list[tuple[int, int]], fps: float) -> dict[str, str]:
    """line id -> target id (the smallest line id of its target): lines joined by a content change at one place."""
    same_place = _same_place_v1
    life: dict[str, list[tuple[int, tuple]]] = {}
    for f, rows in by_frame.items():
        per: dict[str, list] = {}
        for wid, box, _ in rows:
            per.setdefault(line[wid], []).append(box)
        for lid, boxes in per.items():
            x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
            life.setdefault(lid, []).append((f, (x0, y0, max(b[0] + b[2] for b in boxes) - x0, max(b[1] + b[3] for b in boxes) - y0)))
    still = {}
    for lid, seen in life.items():
        seen.sort()
        middle = seen[len(seen) // 2][1]
        still[lid] = len(seen) >= 2 and all(same_place(box, middle) for _, box in seen)
    shot = lambda f: next((n for n, (a, b) in enumerate(shots) if a <= f <= b), None)  # noqa: E731
    parent = {lid: lid for lid in life}

    def root(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    settled = [lid for lid in life if still[lid]]
    for a in settled:
        (fa, box_a) = life[a][-1]
        for b in settled:
            (fb, box_b) = life[b][0]
            if a != b and 0 < fb - fa <= CHANGE_S * fps and shot(fa) is not None and shot(fa) == shot(fb) and same_place(box_a, box_b):
                ra, rb = root(a), root(b)
                if ra != rb:
                    parent[max(ra, rb, key=int)] = min(ra, rb, key=int)
    return {lid: root(lid) for lid in life}


def covered(box, word) -> bool:
    x, y, w, h = box
    pad = 0.1 * h
    wx, wy, ww, wh = word
    if not (WORD_HEIGHT[0] * h <= wh <= WORD_HEIGHT[1] * h):
        return False
    ix = max(0.0, min(x + w + pad, wx + ww) - max(x - pad, wx))
    iy = max(0.0, min(y + h + pad, wy + wh) - max(y - pad, wy))
    return ix * iy >= COVER * ww * wh


def label(names: list[str], *, held_out_once: bool = False) -> None:
    """`held_out_once`: only text_heldout.py's `open` passes it, after the frozen combination's merges are fixed, and
    it refuses to run twice (stage3/heldout/opened.json)."""
    held = set(json.loads((DATA / "split.json").read_text())["held_out"])
    for name in names:
        if name in held and not held_out_once:
            raise SystemExit(f"{name} is held out: its truth is opened once, for one frozen combination")
        dest = CAPTURE / name
        by_frame = words(name)
        line = lines(by_frame)
        shots = [(seg["start_frame"], seg["end_frame"]) for seg in read(dest / "segments.json")]
        run = read(dest / "run.json")
        fps = run["frames"] / max(1e-9, sum(seg["end"] - seg["start"] for seg in read(dest / "segments.json")))
        target = targets(by_frame, line, shots, fps)
        readings = read(dest / "ocr_readings.json")["tracks"]
        rows: dict[str, dict] = {}
        for track, samples in readings.items():
            votes: Counter = Counter()
            texts: Counter = Counter()
            for s in samples:
                width: Counter = Counter()
                for wid, box, text in by_frame.get(s["f"], []):
                    if covered(s["box"], box):
                        width[line[wid]] += box[2]
                        texts[(line[wid], wid)] += 1
                if width:
                    votes[width.most_common(1)[0][0]] += 1
            best = votes.most_common(1)[0] if votes else (None, 0)
            rows[track] = {"line": best[0], "target": target.get(best[0]) if best[0] is not None else None, "readings": len(samples), "matched": sum(votes.values()),
                           "share": round(best[1] / sum(votes.values()), 3) if votes else None, "votes": dict(votes)}
        line_words: dict[str, set] = defaultdict(set)
        for wid, lid in line.items():
            line_words[lid].add(wid)
        write(dest / "truth.json", {"fragments": rows, "lines": {lid: sorted(ws, key=int) for lid, ws in line_words.items()
                                                                 if any(r["line"] == lid for r in rows.values())},
                                    "targets": {t: sorted({lid for lid, tt in target.items() if tt == t}, key=int)
                                                for t in {r["target"] for r in rows.values() if r["target"] is not None}},
                                    "rule": {"ROW": ROW, "HEIGHTS": HEIGHTS, "GAP": GAP, "MIN_FRAMES": MIN_FRAMES, "MIN_SHARE": MIN_SHARE,
                                             "COVER": COVER, "WORD_HEIGHT": WORD_HEIGHT, "CHANGE_S": CHANGE_S}})
        matched = [r for r in rows.values() if r["line"] is not None]
        print(name, "fragments", len(rows), "matched", len(matched), "lines", len({r["line"] for r in matched}), "targets", len({r["target"] for r in matched}),
              "pure", sum(r["share"] >= 0.8 for r in matched), flush=True)


def report() -> None:
    sys.path.insert(0, str(Path(__file__).parent))
    import metrics

    parts = json.loads((DATA / "split.json").read_text())
    total: Counter = Counter()
    out = []
    for name in parts["calibration"]:
        dest = CAPTURE / name
        if not (dest / "truth.json").exists():
            continue
        truth = {t: r["line"] for t, r in read(dest / "truth.json")["fragments"].items()}
        groups = [frozenset([t]) for t in truth]
        state = metrics.state(groups, truth)
        out.append({"video": name, **state})
        total.update({k: v for k, v in state.items() if isinstance(v, int)})
    write(DATA / "baseline.json", {"videos": out, "total": dict(total)})
    print(dict(total))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("command", choices=["fetch", "capture", "label", "report"])
    cli.add_argument("names", nargs="*")
    cli.add_argument("--all", action="store_true", help="capture: every video; label: every calibration video")
    args = cli.parse_args()
    if args.command == "fetch":
        fetch()
    elif args.command == "report":
        report()
    else:
        parts = json.loads((DATA / "split.json").read_text())
        names = args.names or (parts["calibration"] + (parts["held_out"] if args.command == "capture" else []) if args.all else [])
        (capture if args.command == "capture" else label)(names)
