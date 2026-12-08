"""Contact sheets of the person tracks of a registered video, to label by eye what each track shows.

One row per track, groups in the order the person VLM takes them (prominence): the whole frame with the box at the
middle of the track, then crops around the box at its first, middle and last detected point. The row says the
group, the track, its frames and the gold target it was matched to ("-" for none).

Sheets show people of the registered videos: they stay in data/ (git-ignored). The labels made from them go to
experiments/grouping/truth/ (identities only, no images).

    uv run python experiments/grouping/scripts/sheets.py R02 [S01 ...]
"""

from __future__ import annotations

import sys
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))

import causes  # noqa: E402

OUT = causes.ROOT / "data/experiments/grouping/truth/sheets"
ROW_H, THUMB_W, ROWS_PER_SHEET = 180, 320, 10


def gold_of(name: str) -> dict[str, str]:
    """track -> the gold target most of its matched gold boxes belong to."""
    votes: dict[str, Counter] = defaultdict(Counter)
    for row in causes.read(causes.FROZEN / "videos" / name / "v3/matches.json")["rows"]:
        if row.get("one_to_one_track"):
            votes[row["one_to_one_track"]][row["target"]] += 1
    return {t: c.most_common(1)[0][0] for t, c in votes.items()}


def crop(image: np.ndarray, box, context: float = 2.5, least: int = 120) -> np.ndarray:
    x, y, w, h = box
    side_w, side_h = max(least, w * context), max(least, h * context)
    cx, cy = x + w / 2, y + h / 2
    x0, y0 = int(max(0, cx - side_w / 2)), int(max(0, cy - side_h / 2))
    x1, y1 = int(min(image.shape[1], cx + side_w / 2)), int(min(image.shape[0], cy + side_h / 2))
    piece = image[y0:y1, x0:x1].copy()
    cv2.rectangle(piece, (int(x - x0), int(y - y0)), (int(x - x0 + w), int(y - y0 + h)), (0, 0, 255), 1)
    ratio = ROW_H / max(1, piece.shape[0])
    return cv2.resize(piece, (max(1, round(piece.shape[1] * ratio)), ROW_H), interpolation=cv2.INTER_AREA if ratio < 1 else cv2.INTER_CUBIC)


def row(asset, track, group: str, gold: str, video) -> np.ndarray:
    detected = [p for p in track.points if p.score > 0] or track.points
    middle = detected[len(detected) // 2]
    whole = video.read_frame(asset, middle.f, source="original")
    scale = THUMB_W / whole.shape[1]
    thumb = cv2.resize(whole, (THUMB_W, round(whole.shape[0] * scale)), interpolation=cv2.INTER_AREA)
    x, y, w, h = (v * scale for v in middle.box)
    cv2.rectangle(thumb, (int(x), int(y)), (int(x + w), int(y + h)), (0, 0, 255), 2)
    thumb = cv2.resize(thumb, (round(thumb.shape[1] * ROW_H / thumb.shape[0]), ROW_H))
    pieces = [thumb]
    for point in (detected[0], middle, detected[-1]):
        image = whole if point is middle else video.read_frame(asset, point.f, source="original")
        pieces.append(crop(image, point.box))
    strip = np.concatenate([np.pad(p, ((0, 0), (0, 4), (0, 0)), constant_values=255) for p in pieces], axis=1)
    label = np.full((ROW_H, 230, 3), 255, np.uint8)
    lines = [group, f"{track.id} {track.kind}", f"f{detected[0].f}-{detected[-1].f} n{len(detected)}", f"w{np.median([p.box[2] for p in detected]):.0f}px", f"gold {gold}"]
    for i, text in enumerate(lines):
        cv2.putText(label, text, (6, 26 + 32 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 1, cv2.LINE_AA)
    return np.concatenate([label, strip], axis=1)


def sheets(name: str) -> list[Path]:
    from privframe.core.contracts import PersonGroup, Track
    from privframe.core.video import io as video

    asset, *_ = causes.inputs(name, causes.FROZEN)
    tracks = {t.id: t for t in (Track.model_validate(r) for r in causes.read(causes.FROZEN / "videos" / name / "v3/tracks.json"))}
    people = sorted((PersonGroup.model_validate(p) for p in causes.read(causes.FROZEN / "videos" / name / "v3/persons.json")["persons"]), key=lambda p: -p.prominence)
    gold = gold_of(name)
    rows = []
    for rank, person in enumerate(people, 1):
        for track_id in person.face_tracks + person.body_tracks:
            rows.append(row(asset, tracks[track_id], f"#{rank} {person.id}", gold.get(track_id, "-"), video))
    width = max(r.shape[1] for r in rows)
    rows = [np.pad(r, ((0, 6), (0, width - r.shape[1]), (0, 0)), constant_values=255) for r in rows]
    (OUT / name).mkdir(parents=True, exist_ok=True)
    out = []
    for i in range(0, len(rows), ROWS_PER_SHEET):
        path = OUT / name / f"{i // ROWS_PER_SHEET + 1:02d}.jpg"
        cv2.imwrite(str(path), np.concatenate(rows[i : i + ROWS_PER_SHEET], axis=0), [cv2.IMWRITE_JPEG_QUALITY, 88])
        out.append(path)
    return out


if __name__ == "__main__":
    for video_id in sys.argv[1:]:
        print(video_id, [str(p) for p in sheets(video_id)], flush=True)
