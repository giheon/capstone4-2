"""Exercise the production YOLO path with a known scene cut, phone rotation and irregular PTS."""

from __future__ import annotations

import argparse
import itertools
import json
from collections import Counter
from fractions import Fraction
from pathlib import Path

import av
import cv2
import numpy as np

from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
from privframe.core.video import io, perception
from privframe.core.video.perception.common import box_at, iou
from privframe.service import goldset, partcheck

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "data/experiments/video/yolo-api-20261204/probes/rotated-vfr"
IDS = ("R01", "R04")
FRAMES_PER_SHOT = 48
WIDTH, HEIGHT = 1440, 810
TIME_BASE = Fraction(1, 90000)
DELTAS = (1500, 3000, 6000, 4500)


def save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def make_clip(work, plate_start):
    path = work / "rotated-vfr.mp4"
    pts = []
    sources = []
    with av.open(str(path), "w", options={"video_track_timescale": "90000"}) as out:
        stream = out.add_stream("libx264", rate=24, options={"crf": "17", "preset": "veryfast"})
        stream.width, stream.height = HEIGHT, WIDTH
        stream.pix_fmt = "yuv420p"
        stream.time_base = stream.codec_context.time_base = TIME_BASE
        stream.set_display_rotation(-90)
        timestamp = 0
        for name in IDS:
            source = ROOT / f"data/datasets/privframe-rag-v1/videos/{name}.mp4"
            start = plate_start if name == "R04" else 0
            with av.open(str(source)) as original:
                video = original.streams.video[0]
                sources.append(
                    {
                        "id": name,
                        "sha256": io.sha256_file(source),
                        "display_size": [video.width, video.height],
                        "first_frame": start,
                    }
                )
                for frame in itertools.islice(original.decode(video), start, start + FRAMES_PER_SHOT):
                    pic = cv2.resize(
                        frame.to_ndarray(format="bgr24"), (WIDTH, HEIGHT), interpolation=cv2.INTER_AREA
                    )
                    coded = av.VideoFrame.from_ndarray(np.ascontiguousarray(np.rot90(pic)), format="bgr24")
                    coded.pts, coded.time_base = timestamp, TIME_BASE
                    pts.append(timestamp)
                    timestamp += DELTAS[(len(pts) - 1) % len(DELTAS)]
                    out.mux(stream.encode(coded))
        out.mux(stream.encode(None))
    meta, saved = io.probe(path)
    assert meta.rotation == 90 and meta.vfr and (meta.display_width, meta.display_height) == (WIDTH, HEIGHT)
    assert saved == pts and len(saved) == FRAMES_PER_SHOT * len(IDS) and tuple(meta.time_base) == (1, 90000)
    save(
        work / "input.json",
        {"sources": sources, "input_sha256": meta.sha256, "expected_pts": pts, "cut": FRAMES_PER_SHOT},
    )


def check(work, profile_id="service-yolo"):
    manifest = json.loads((work / "input.json").read_text())
    config = ROOT / "configs/pipeline"
    profile = resolve(load_catalog(config), load_profile(config, profile_id))
    assert io.sha256_file(work / "rotated-vfr.mp4") == manifest["input_sha256"]
    asset = io.prepare(
        work / "rotated-vfr.mp4", work, short_side=int(profile.params["perception.proxy_short_side"])
    )
    assert (
        json.loads(Path(asset.pts_path).read_text()) == manifest["expected_pts"] and asset.proxy.pts_identical
    )
    times = io.load_times(asset)
    segments = perception.find_segments(asset, times, profile)
    assert [s.start_frame for s in segments] == [0, manifest["cut"]], segments
    tracks = perception.detect_and_track(asset, times, segments, profile, evidence_dir=work / "yolo")
    persons, ambiguities = perception.group_identities(asset, tracks, profile)
    save(work / "tracks.json", [t.model_dump() for t in tracks])
    save(
        work / "groups.json",
        {"persons": [p.model_dump() for p in persons], "ambiguities": [a.model_dump() for a in ambiguities]},
    )
    for track in tracks:
        seg = next(s for s in segments if s.id == track.segment)
        for pt in track.points:
            x, y, w, h = pt.box
            assert seg.start_frame <= pt.f <= seg.end_frame and abs(pt.t - times[pt.f]) <= 0.00051
            assert 0 <= x < x + w <= WIDTH + 0.01 and 0 <= y < y + h <= HEIGHT + 0.01
    # A physically rotated picture can have valid dimensions while its boxes are on the wrong side.
    # Compare to the source dataset's independently labelled targets at exactly the same frame ordinals.
    hits = []
    gold_root = ROOT / "evalsets/privframe-rag-v1"
    for shot, source in enumerate(manifest["sources"]):
        gold = goldset.load(gold_root / source["id"], goldset.load_rules(gold_root))
        sx, sy = (WIDTH / source["display_size"][0], HEIGHT / source["display_size"][1])
        for row in gold.boxes:
            kind = partcheck._kind(gold, row)
            offset = row.frame - source["first_frame"]
            if not 0 <= offset < FRAMES_PER_SHOT or kind not in {"face", "person", "plate"}:
                continue
            frame = shot * FRAMES_PER_SHOT + offset
            rect = tuple(v * s for v, s in zip(row.rect, (sx, sy, sx, sy)))
            candidates = [
                (iou(rect, box), t.id)
                for t in tracks
                if t.kind == kind and (box := box_at(t, frame)) is not None
            ]
            overlap, matched = max(candidates, default=(0.0, None))
            hits.append(
                {
                    "frame": frame,
                    "source": source["id"],
                    "source_frame": row.frame,
                    "kind": kind,
                    "gold": row.target,
                    "iou": round(overlap, 4),
                    "nearest_track": matched,
                }
            )
    matched = Counter(h["kind"] for h in hits if h["iou"] >= 0.3)
    report = {
        "asset": asset.model_dump(),
        "segments": [s.model_dump() for s in segments],
        "tracks": dict(Counter(t.kind for t in tracks)),
        "persons": len(persons),
        "ambiguities": len(ambiguities),
        "matched_at_iou_0.3": dict(matched),
        "gold_boxes": hits,
    }
    save(work / "validation.json", report)
    assert all(matched[kind] for kind in ("face", "person")), "Missing shop face/body match"
    if (
        manifest["sources"][1]["first_frame"] == 660
    ):  # R04 11s, where Vision Lab recorded a persistent plate ID
        assert matched["plate"], "Missing reference plate in the 11-second R04 segment"
    assert any(p.body_tracks and p.face_tracks for p in persons), (
        "No linked face/body group in the shop scene"
    )
    print(json.dumps({k: report[k] for k in ("tracks", "persons", "matched_at_iou_0.3")}, ensure_ascii=False))


def draw(work):
    from review import original_overlay

    report = json.loads((work / "validation.json").read_text())
    tracks = json.loads((work / "tracks.json").read_text())
    persons = json.loads((work / "groups.json").read_text())["persons"]
    data = {"segments": report["segments"], "tracks": tracks, "persons": persons, "texts": [], "plates": []}
    source = work / "rotated-vfr.mp4"
    meta, pts = io.probe(source)
    saved = original_overlay(source, work / "detections.mp4", meta, pts, data, work.name)
    save(work / "overlay.json", saved)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("prepare", "check", "draw"))
    parser.add_argument("--profile", default="service-yolo")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument(
        "--plate-start", type=int, default=660, help="R04 source frame, 660 is the Vision Lab reference"
    )
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    if args.step == "prepare":
        make_clip(args.output, args.plate_start)
    elif args.step == "check":
        check(args.output, args.profile)
    else:
        draw(args.output)
