"""Stage 3: the blind eye review of text-line merges on DSText (experiments/grouping/stage3/judging.md, fixed before any
sheet was made). Followed evidence is left out (stage3 README §14).

    uv run python -I experiments/grouping/scripts/text_review.py build <set> <candidate> [<candidate> ...] [--after <set> ...]
    uv run python -I experiments/grouping/scripts/text_review.py score <set>[+<set> ...] <candidate> [<candidate> ...]

candidate  ncc (stage3 evidence, the baseline) or a band candidate of text_components.py whose evidence exists
build      every merge applied at any setting of any named candidate (the union), decoys (pairs considered and never
           joined, a third of the merges), duplicates (5 % of the merges, A and B swapped); random numbers; sheets of
           three items. data/experiments/grouping/stage3/review/<set>/sheets (what the judges see) and key.json
           (what the numbers are; never shown to a judge)
score      the judges' verdicts (review/<set>/verdicts/<judge>-<part>.json: {"<number>": {"verdict", "why"}}) unblinded:
           per candidate and setting the merges, the wrong ones by eye (evidence wrong / landed on a wrong group), the
           choice rule of text_lines.py with these wrong merges, agreement between the judges, the truth next to it.
           experiments/grouping/stage3/review/<set>/
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))

import metrics  # noqa: E402
import text_components as tc  # noqa: E402
import text_lines as tl  # noqa: E402
import text_public as tp  # noqa: E402
from privframe.core.contracts import VideoAsset  # noqa: E402
from privframe.core.video import io as vio  # noqa: E402
from privframe.core.video.analysis.text_plate import lines  # noqa: E402
from privframe.core.video.analysis.text_plate.ocr import normalize  # noqa: E402

tl.WITHOUT = ("followed",)
FLOORS = list(tl.FLOORS)
COUNTS = [0, 4, 6, 8, 10, 12, 16, 20, 24, 32, 48, 64]  # text_components.COUNTS (a feature candidate's score is a count)
REVIEW = tl.DATA / "review"
JUDGES = ("A", "B")
SAME = ("same-text", "same-place")
SEED = 20261207


def root(candidate: str) -> Path:
    return tl.DATA / "evidence" if candidate == "ncc" else tl.DATA / "components" / candidate


def grid(candidate: str) -> tuple[list[float], float | None]:
    """ncc and its shaken variants score a correlation; a feature candidate counts points."""
    return (list(FLOORS), 1.0) if candidate == "ncc" or candidate.startswith("var-") else (COUNTS, None)


@contextmanager
def installed(candidate: str):
    """A shaken variant (var-<NUMBER>-<factor>) also joins with that number: ROW, HEIGHTS and OVERLAP decide `apart`."""
    if not candidate.startswith("var-"):
        yield
        return
    _, constant, factor = candidate.split("-")
    original = getattr(lines, constant)
    tc.shake(constant, float(factor))
    try:
        yield
    finally:
        setattr(lines, constant, original)


def rows_of(candidate: str, source: str = "dstext") -> list[dict]:
    return [tl.read(p) for p in sorted((root(candidate) / source).glob("*.json"))]


def pair_key(video: str, a: str, b: str) -> str:
    return f"{video}|{a}|{b}"


# ---------- build ----------


def applied(candidates: list[str]) -> tuple[dict[str, list[str]], list[dict]]:
    """Every merge (its evidence pair) applied at some setting of some candidate, with where; and the pairs considered
    by any candidate and never joined anywhere (decoy pool)."""
    where: dict[str, list[str]] = {}
    considered: dict[str, dict] = {}
    for candidate in candidates:
        floors, _ = grid(candidate)
        with installed(candidate):
            gathered = _applied_one(candidate, floors, where, considered)
        print(candidate, "merges so far", len(where), gathered, flush=True)
    pool = [v for k, v in sorted(considered.items()) if k not in where]
    return where, pool


def _applied_one(candidate: str, floors: list[float], where: dict[str, list[str]], considered: dict[str, dict]) -> int:
    n = 0
    for row in rows_of(candidate):
        ids = [x["id"] for x in row["fragments"]]
        for k in row["links"]:
            if k["kind"] not in tl.WITHOUT:
                considered.setdefault(pair_key(row["video"], ids[k["a"]], ids[k["b"]]), {"video": row["video"], "a": ids[k["a"]], "b": ids[k["b"]]})
        for floor in floors:
            for moved in tl.MOVES:
                for m in tl.decide(row, floor, moved)["merges"]:
                    where.setdefault(pair_key(row["video"], *m.via), []).append(f"{candidate} {tl.key(floor, moved)}")
                    n += 1
    return n


def chosen_readings(readings: list[dict], boundary: int, most: int = 4) -> list[int]:
    """Indices: the boundary reading, the first and the last, then readings that read otherwise than the boundary one
    (a mixed fragment shows itself), then evenly spaced; in time order."""
    n = len(readings)
    picked = {boundary, 0, n - 1}
    here = normalize(readings[boundary]["text"])
    otherwise = [i for i, r in enumerate(readings) if normalize(r["text"]) != here]
    spaced = [round(k * (n - 1) / (most - 1)) for k in range(most)]
    for i in otherwise[:: max(1, len(otherwise) // most)] + spaced:
        if len(picked) >= most:
            break
        picked.add(i)
    return sorted(picked)


WIDE = (400, 225)
CROP = (260, 150)
LABEL_W = 40
HEAD_H = 30


def _wide(image: np.ndarray, box) -> np.ndarray:
    img = image.copy()
    x, y, w, h = (int(round(c)) for c in box)
    cv2.rectangle(img, (x - 2, y - 2), (x + w + 2, y + h + 2), (0, 255, 255), 2)
    scale = min(WIDE[0] / img.shape[1], WIDE[1] / img.shape[0])
    small = cv2.resize(img, (max(1, int(img.shape[1] * scale)), max(1, int(img.shape[0] * scale))), interpolation=cv2.INTER_AREA)
    out = np.full((WIDE[1], WIDE[0], 3), 40, np.uint8)
    out[: small.shape[0], : small.shape[1]] = small
    return out


def _crop(image: np.ndarray, box) -> np.ndarray:
    x, y, w, h = box
    cw, ch = max(3 * w, 48.0), max(3 * h, 36.0)
    x0, y0 = int(max(0, x + w / 2 - cw / 2)), int(max(0, y + h / 2 - ch / 2))
    x1, y1 = int(min(image.shape[1], x + w / 2 + cw / 2)), int(min(image.shape[0], y + h / 2 + ch / 2))
    piece = image[y0:y1, x0:x1].copy()
    scale = min(CROP[0] / max(1, piece.shape[1]), CROP[1] / max(1, piece.shape[0]))
    piece = cv2.resize(piece, (max(1, int(piece.shape[1] * scale)), max(1, int(piece.shape[0] * scale))), interpolation=cv2.INTER_CUBIC)
    bx, by = int((x - x0) * scale), int((y - y0) * scale)
    cv2.rectangle(piece, (bx - 2, by - 2), (bx + int(w * scale) + 2, by + int(h * scale) + 2), (0, 255, 255), 2)
    out = np.full((CROP[1], CROP[0], 3), 40, np.uint8)
    out[: piece.shape[0], : piece.shape[1]] = piece
    return out


def _row(label: str, frames: dict[int, np.ndarray], readings: list[dict], boundary: int, scale: float) -> np.ndarray:
    def box(r: dict):
        return tuple(c * scale for c in r["box"])

    tiles = [_wide(frames[readings[boundary]["f"]], box(readings[boundary]))]
    for i in chosen_readings(readings, boundary):
        tile = np.full((WIDE[1], CROP[0], 3), 25, np.uint8)
        tile[(WIDE[1] - CROP[1]) // 2 : (WIDE[1] - CROP[1]) // 2 + CROP[1]] = _crop(frames[readings[i]["f"]], box(readings[i]))
        tiles.append(tile)
    while len(tiles) < 5:
        tiles.append(np.full((WIDE[1], CROP[0], 3), 25, np.uint8))
    strip = np.full((WIDE[1], LABEL_W, 3), 25, np.uint8)
    cv2.putText(strip, label, (8, WIDE[1] // 2 + 10), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
    gap = np.full((WIDE[1], 6, 3), 25, np.uint8)
    parts = [strip]
    for t in tiles:
        parts += [t, gap]
    return np.hstack(parts)


def render(items: list[dict], out: Path) -> list[dict]:
    """Sheets of three items, in number order. Frames read once per video."""
    by_video: dict[str, list[dict]] = {}
    for item in items:
        by_video.setdefault(item["video"], []).append(item)
    tiles: dict[int, np.ndarray] = {}
    for video, mine in sorted(by_video.items()):
        dest = tp.CAPTURE / video
        asset = VideoAsset.model_validate(tl.read(dest / "asset.json"))
        readings = tl.read(dest / "ocr_readings.json")["tracks"]
        need: set[int] = set()
        plan = []
        for item in mine:
            ra, rb = readings[item["a"]], readings[item["b"]]
            top, bottom = ((rb, 0), (ra, len(ra) - 1)) if item["swap"] else ((ra, len(ra) - 1), (rb, 0))
            for rs, boundary in (top, bottom):
                need |= {rs[i]["f"] for i in chosen_readings(rs, boundary)} | {rs[boundary]["f"]}
            plan.append((item, top, bottom))
        frames = dict(vio.iter_proxy(asset, sorted(need)))
        for item, top, bottom in plan:
            rows = [_row("A", frames, *top, asset.proxy.scale), _row("B", frames, *bottom, asset.proxy.scale)]
            width = rows[0].shape[1]
            head = np.full((HEAD_H, width, 3), 0, np.uint8)
            cv2.putText(head, f"#{item['number']}", (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
            tiles[item["number"]] = np.vstack([head, rows[0], np.full((4, width, 3), 60, np.uint8), rows[1], np.full((14, width, 3), 255, np.uint8)])
    out.mkdir(parents=True, exist_ok=True)
    numbers = sorted(tiles)
    index = []
    for n, start in enumerate(range(0, len(numbers), 3), 1):
        chunk = numbers[start : start + 3]
        path = out / f"sheet-{n:03d}.jpg"
        cv2.imwrite(str(path), np.vstack([tiles[x] for x in chunk]), [cv2.IMWRITE_JPEG_QUALITY, 88])
        index.append({"sheet": path.name, "items": chunk})
    return index


def judged_pairs(sets: list[str]) -> set[str]:
    return {pair_key(i["video"], i["a"], i["b"]) for name in sets for i in tl.read(REVIEW / name / "key.json")["items"] if i["role"] == "merge"}


def build(name: str, candidates: list[str], after: list[str] | None = None) -> None:
    """`after`: earlier sets whose merges are not judged again (a later set holds only new pairs)."""
    where, pool = applied(candidates)
    done = judged_pairs(after or [])
    where = {k: v for k, v in where.items() if k not in done}
    rng = random.Random(SEED + len(done))
    merges = [dict(zip(("video", "a", "b"), k.split("|")), role="merge", swap=False) for k in sorted(where)]
    decoys = [dict(v, role="decoy", swap=False) for v in rng.sample(pool, min(len(pool), len(merges) // 3))]
    dups = [dict(m, role="duplicate", swap=True) for m in rng.sample(merges, math.ceil(0.05 * len(merges)))]
    items = merges + decoys + dups
    for item, number in zip(items, rng.sample(range(1000, 10000), len(items))):
        item["number"] = number
    base = REVIEW / name
    index = render(items, base / "sheets")
    tl.write(base / "key.json", {"candidates": candidates, "items": items, "where": where})
    tl.write(base / "sheets" / "index.json", index)
    print(name, "merges", len(merges), "decoys", len(decoys), "duplicates", len(dups), "sheets", len(index))


# ---------- score ----------


def verdicts(name: str) -> dict[str, dict[int, str]]:
    out: dict[str, dict[int, str]] = {j: {} for j in JUDGES}
    for path in sorted((REVIEW / name / "verdicts").glob("*.json")):
        judge = path.stem.split("-")[0]
        for number, v in tl.read(path).items():
            out[judge][int(number)] = v["verdict"]
    return out


def kappa(pairs: list[tuple[str, str]]) -> float | None:
    if not pairs:
        return None
    labels = sorted({x for p in pairs for x in p})
    n = len(pairs)
    observed = sum(a == b for a, b in pairs) / n
    first, second = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    expected = sum(first[x] * second[x] for x in labels) / (n * n)
    return round((observed - expected) / (1 - expected), 3) if expected < 1 else 1.0


def score(name: str, candidates: list[str]) -> None:
    """`name`: one set, or several joined by '+' (numbers are unique within a set; a later set's are kept apart)."""
    said: dict[str, dict[int, str]] = {j: {} for j in JUDGES}
    items: dict[int, dict] = {}
    for n, part in enumerate(name.split("+")):
        offset = 10000 * n
        for i in tl.read(REVIEW / part / "key.json")["items"]:
            items[offset + i["number"]] = i
        for j, calls in verdicts(part).items():
            said[j].update({offset + k: v for k, v in calls.items()})
    missing = {j: sorted(n for n in items if n not in said[j]) for j in JUDGES}
    if any(missing.values()):
        raise SystemExit(f"verdicts missing: { {j: len(m) for j, m in missing.items()} }")
    eye: dict[str, bool] = {}  # merge pair -> right by both judges
    for n, item in items.items():
        if item["role"] == "merge":
            eye[pair_key(item["video"], item["a"], item["b"])] = all(said[j][n] in SAME for j in JUDGES)
    merge_numbers = [n for n, i in items.items() if i["role"] == "merge"]
    agreement = {
        "kappa_4": kappa([(said["A"][n], said["B"][n]) for n in merge_numbers]),
        "kappa_same": kappa([(said["A"][n] in SAME, said["B"][n] in SAME) for n in merge_numbers]),
        "per_judge": {j: dict(Counter(said[j][n] for n in merge_numbers)) for j in JUDGES},
        "decoys": {j: dict(Counter(said[j][n] for n, i in items.items() if i["role"] == "decoy")) for j in JUDGES},
    }
    twin = {pair_key(i["video"], i["a"], i["b"]): n for n, i in items.items() if i["role"] == "merge"}
    agreement["duplicates_same_call"] = {j: sum((said[j][n] in SAME) == (said[j][twin[pair_key(i["video"], i["a"], i["b"])]] in SAME)
                                                 for n, i in items.items() if i["role"] == "duplicate") for j in JUDGES}
    agreement["duplicates"] = sum(i["role"] == "duplicate" for i in items.values())

    truth_rows = {r["video"]: r["truth"] for r in rows_of(candidates[0])}
    versus: Counter = Counter()
    for n in merge_numbers:
        i = items[n]
        ta, tb = truth_rows[i["video"]].get(i["a"]), truth_rows[i["video"]].get(i["b"])
        t = "unknown" if ta is None or tb is None else ("right" if ta == tb else "wrong")
        versus[f"truth {t} | eye {'right' if eye[pair_key(i['video'], i['a'], i['b'])] else 'wrong'}"] += 1

    out = {"set": name, "candidates": candidates, "agreement": agreement, "truth_vs_eye": dict(sorted(versus.items())), "by_candidate": {}}
    for candidate in candidates:
        with installed(candidate):
            out["by_candidate"][candidate] = _score_one(candidate, eye)
    tl.write(tl.OUT / "review" / name / "score.json", out)
    print(json.dumps({k: out[k] for k in ("agreement", "truth_vs_eye")}, ensure_ascii=False, indent=1))


def _score_one(candidate: str, eye: dict[str, bool]) -> dict:
    floors, natural = grid(candidate)
    dstext, synthetic = rows_of(candidate), rows_of(candidate, "synthetic")
    table = {}
    for floor in floors:
        for moved in tl.MOVES:
            c: Counter = Counter()
            per_video: dict[str, list[int]] = {}
            for row in dstext:
                done = tl.decide(row, floor, moved)
                bad: set[frozenset] = set()  # groups that took a wrong merge
                for m in done["merges"]:
                    right = eye[pair_key(row["video"], *m.via)]
                    landed = m.a in bad or m.b in bad
                    wrong = (not right) or landed
                    c["merges"] += 1
                    c["wrong_evidence" if not right else ("wrong_landed" if landed else "right")] += 1
                    if wrong:
                        bad.add(m.a | m.b)
                    v = per_video.setdefault(row["video"], [0, 0])
                    v[0] += wrong
                    v[1] += 1
                res = metrics.resolution([frozenset([x.id]) for x in done["fragments"]], done["groups"], row["truth"])
                c["resolved"] += res["resolved"]
                c["split_targets"] += res["split_before"]
            syn = tl.summary(synthetic, floor, moved)
            wrong = c["wrong_evidence"] + c["wrong_landed"]
            upper = max(metrics.binomial_upper(wrong, c["merges"]), metrics.resampled_upper({k: tuple(v) for k, v in per_video.items()})) if c["merges"] else None
            table[tl.key(floor, moved)] = {**dict(c), "wrong": wrong, "upper95": round(upper, 4) if upper is not None else None,
                                           "synthetic": {k: syn.get(k, 0) for k in ("merges", "wrong", "right", "resolved")}}
    tl.FLOORS = floors  # text_lines.block reads its grid from here
    safe = []
    for floor in floors:
        for moved in tl.MOVES:
            near = tl.block(floor, moved, natural)
            if near is not None and all(table[tl.key(f, m)]["wrong"] == 0 and table[tl.key(f, m)]["synthetic"]["wrong"] == 0 for f, m in near):
                safe.append((floor, moved))
    ranked = sorted(safe, key=lambda s: (-table[tl.key(*s)]["resolved"] - table[tl.key(*s)]["synthetic"]["resolved"],
                                         -table[tl.key(*s)]["right"] - table[tl.key(*s)]["synthetic"]["right"], -s[0], -s[1]))
    result = {"chosen": tl.key(*ranked[0]) if ranked else None, "safe": [tl.key(*s) for s in ranked], "settings": table}
    print(candidate, "chosen", result["chosen"], "safe", len(safe))
    for floor in floors:
        print(f"  floor {floor:5.1f} | " + " ".join(f"{table[tl.key(floor, m)]['wrong']:2d}/{table[tl.key(floor, m)]['merges']:3d}/{table[tl.key(floor, m)]['resolved']:3d}" for m in tl.MOVES))
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("command", choices=["build", "score"])
    cli.add_argument("name")
    cli.add_argument("candidates", nargs="+")
    cli.add_argument("--after", nargs="*", default=[], help="build: earlier sets whose merges are already judged")
    args = cli.parse_args()
    if args.command == "build":
        build(args.name, args.candidates, args.after)
    else:
        score(args.name, args.candidates)
