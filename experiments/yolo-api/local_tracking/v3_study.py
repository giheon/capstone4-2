"""Compare the two selectable service profiles on identical detector replies, with original-PTS overlays."""

import argparse
import base64
import csv
import hashlib
import subprocess
from collections import Counter, defaultdict
from configparser import ConfigParser
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2

from inputs import ARCHIVED_RUNS, IDS, ROOT, experiment_output, profile, read, video_data, write
from measure import annotations, compare, measure
from replay import render
from privframe.core.contracts import PersonGroup, SegmentInfo, TextItem, Track, VideoAsset
from privframe.core.video import io, perception
from privframe.core.video.analysis.text_plate import ocr as text
from privframe.core.video.tracking import yolo_api
from privframe.core.video.tracking.yolo_client import YoloClient, _read_batch
from privframe.service import goldset
from tracking_off import has_id, records

BASE = ARCHIVED_RUNS[1]
HOLDOUT = ("S03", "TUD-Campus", "TUD-Stadtmitte")
ARMS = ("v2", "v3")


def study_output(value):
    path = experiment_output(value)
    if any((parent / "evidence-sha256.json").is_file() for parent in (path, *path.parents)):
        raise argparse.ArgumentTypeError(f"{path} belongs to a sealed experiment. Choose a fresh --out.")
    return path


def live_capture(name, out):
    dest = out / "capture" / name
    dest.mkdir(parents=True, exist_ok=False)
    if name == "S03":
        source = ROOT / "data/datasets/privframe-v0/videos/S03.mp4"
        assert io.sha256_file(source) == "cb977ad103b84f09aa22fab91a47881acd1cdace18c6b69ac4f21c1648be724c"
    else:
        src = out / "holdout-source" / name
        config = ConfigParser()
        config.read(src / "seqinfo.ini")
        seq = config["Sequence"]
        images = sorted((src / seq["imDir"]).glob("*.jpg"))
        assert len(images) == seq.getint("seqLength")
        write(dest / "images.json", {im.name: io.sha256_file(im) for im in images})
        source = dest / "source.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-framerate",
                seq["frameRate"],
                "-start_number",
                "1",
                "-i",
                str(images[0].parent / "%06d.jpg"),
                "-c:v",
                "libx264",
                "-threads",
                "2",
                "-qp",
                "0",
                "-preset",
                "fast",
                str(source),
            ],
            check=True,
        )
    chosen = profile("service-yolo-local-v2")
    asset = io.prepare(source.resolve(), dest, require_identical_pts=True)
    write(dest / "asset.json", asset.model_dump())
    times = io.load_times(asset)
    segments = perception.find_segments(asset, times, chosen)
    write(dest / "segments.json", [s.model_dump() for s in segments])
    result = perception.detect_and_track(asset, times, segments, chosen, evidence_dir=dest / "api")
    write(dest / "live-tracks.json", [t.model_dump() for t in result])
    sampled = [io.sample_indices(times, 12, s.start_frame, s.end_frame) for s in segments]
    plans = [
        [f for frames in sampled for f in text.ocr_frames(times, frames, interval=interval)]
        for interval in (1.0, 0.5)
    ]
    real_reader = text.text_reader(chosen)
    frames = {
        str(f): dict(
            proxy_bgr_sha256=hashlib.sha256(image.tobytes()).hexdigest(), readings=real_reader.read(image)
        )
        for f, image in io.iter_proxy(asset, sorted(set(plans[0]) | set(plans[1])))
    }
    write(
        dest / "ocr-input.json",
        dict(
            source_sha256=asset.meta.sha256,
            proxy_sha256=io.sha256_file(Path(asset.proxy.path)),
            old_frames=plans[0],
            new_frames=plans[1],
            frames=frames,
        ),
    )
    print(name, "live capture complete", len(times), flush=True)


class RecordedAPI:
    def __init__(self, directory, asset, times, segments):
        self.models = read(directory / "models.json")
        rows = records(directory / "samples.jsonl")
        self.rows = {r["frame_index"]: r for r in rows}
        self.endpoint_sha256 = "archived"
        self.last_raw = {}
        self.seen = set()
        self.options = {}
        for batch in records(directory / "batches.jsonl"):
            assert batch["tracking_request"] is None and batch["response_meta"].get("track") is None
            for frame in batch["frames"]:
                self.options[batch["kind"], frame] = batch["options"]
        pts, plan = yolo_api._select(asset, times, segments, 12)
        assert [(s, f) for s, fs in plan.items() for f in fs] == [
            (r["segment"], r["frame_index"]) for r in rows
        ]
        assert all(
            pts[f] == r["pts"] and abs(times[f] - r["time_s"]) < 1e-7 and not has_id(r["raw"])
            for f, r in self.rows.items()
        )

    def model(self, kind):
        return self.models[kind]

    def detect(self, kind, encoded, *, min_score, imgsz, track_session):
        assert track_session is None
        images, sizes = encoded
        rows = []
        for im in images:
            f = im["frame"]
            key = kind, f
            assert key not in self.seen
            self.seen.add(key)
            assert self.options[key]["min_score"] == min_score and self.options[key]["imgsz"] == imgsz
            row = self.rows[f]
            assert hashlib.sha256(base64.b64decode(im["data"])).hexdigest() == row["png_sha256"]
            rows.append(row["raw"][kind])
        found, self.last_raw[kind], _ = _read_batch(
            {"results": rows}, images, sizes, kind, next(iter(self.models[kind]["classes"]))
        )
        return found


def mot_gold(name, out, dest, times):
    source = out / "holdout-source" / name / "gt/gt.txt"
    boxes = []
    with source.open() as stream:
        for row in csv.reader(stream):
            if float(row[6]) != 1:
                continue
            f, identity, x, y, w, h = (int(float(n)) for n in row[:6])
            boxes.append(
                goldset.GoldBox(f - 1, times[f - 1], str(identity), x - 1, y - 1, w, h, "full_body", True)
            )
    with (dest / "gold_visual.csv").open("w") as stream:
        writer = csv.writer(stream)
        writer.writerow(("frame", "target", "x", "y", "w", "h"))
        writer.writerows((b.frame, b.target, *b.rect) for b in boxes)
    return SimpleNamespace(
        boxes=boxes, directory=dest, group_ids=set(), rules={"thresholds": {"iou_match": 0.5}}
    )


def inputs(name, out):
    if name in IDS:
        case, asset, times, segments = video_data(name)
        return (
            asset,
            times,
            segments,
            BASE / "live/videos" / name / "api",
            BASE / "videos" / name / "ocr-input.json",
        )
    capture = out / "capture" / name
    asset = VideoAsset.model_validate(read(capture / "asset.json"))
    assert io.sha256_file(Path(asset.meta.path)) == asset.meta.sha256
    return (
        asset,
        io.load_times(asset),
        [SegmentInfo.model_validate(s) for s in read(capture / "segments.json")],
        capture / "api",
        capture / "ocr-input.json",
    )


def minority(rows, kind, allowed):
    counts = defaultdict(Counter)
    for r in rows:
        if (
            (r["frame"], r["target"]) in allowed
            and r["kind"] == kind
            and r["individual"]
            and r["one_to_one_track"]
        ):
            counts[r["one_to_one_track"]][r["target"]] += 1
    return sum(c.total() - max(c.values()) for c in counts.values())


def paired_ocr(asset, times, segments, chosen, raw):
    assert raw["source_sha256"] == asset.meta.sha256 and raw["proxy_sha256"] == io.sha256_file(
        Path(asset.proxy.path)
    )
    calls = []
    original = io.iter_proxy
    frame = None

    def images(*args):
        nonlocal frame
        for frame, image in original(*args):
            yield frame, image

    def lookup(image):
        sample = raw["frames"][str(frame)]
        assert hashlib.sha256(image.tobytes()).hexdigest() == sample["proxy_bgr_sha256"]
        calls.append(frame)
        return [(tuple(box), value, score) for box, value, score in sample["readings"]]

    with (
        patch.object(io, "iter_proxy", images),
        patch.object(text, "text_reader", return_value=SimpleNamespace(read=lookup)),
    ):
        tracks, items = perception.recognize_text(asset, times, segments, chosen)
    return tracks, items, calls


def evaluate(name, out):
    asset, times, segments, api, ocr_path = inputs(name, out)
    dest = out / "videos" / name
    dest.mkdir(parents=True, exist_ok=False)
    if name.startswith("TUD-"):
        gold = mot_gold(name, out, dest, times)
    elif name == "S03":
        dataset = ROOT / "evalsets/privframe-v0"
        gold = goldset.load(dataset / "_reference/dropped/S03", goldset.load_rules(dataset))
    else:
        gold = annotations(name, Path(asset.meta.path))
    ocr = read(ocr_path)
    measures, stats = [], {}
    for arm in ARMS:
        chosen = profile("service-yolo-local-" + arm)
        client = RecordedAPI(api, asset, times, segments)
        with patch.object(YoloClient, "from_env", return_value=nullcontext(client)):
            objects = perception.detect_and_track(asset, times, segments, chosen)
        assert len(client.seen) == 3 * len(client.rows)
        saved_objects = [t.model_dump(mode="json") for t in objects]
        persons, ambiguity = perception.group_identities(asset, objects, chosen)
        tx, items, calls = paired_ocr(asset, times, segments, chosen, ocr)
        folder = dest / arm
        write(folder / "tracks.json", saved_objects)
        groups = {
            "persons": [p.model_dump(mode="json") for p in persons],
            "ambiguities": [a.model_dump(mode="json") for a in ambiguity],
        }
        write(folder / "persons.json", groups)
        ocr_result = dict(
            tracks=[t.model_dump(mode="json") for t in tx], texts=[i.model_dump(mode="json") for i in items]
        )
        write(folder / "texts.json", ocr_result)
        write(folder / "ocr-frames.json", calls)
        measurement = measure(gold, objects + tx, persons, times, segments)
        measures.append(measurement)
        stats[arm] = dict(
            totals=measurement[0]["totals"],
            tracks=Counter(t.kind for t in objects),
            groups=len(persons),
            bounded_pieces=sum(t.frame_limits is not None for t in objects),
            ocr_reads=len(calls),
            profile=chosen.id,
            config_hash=chosen.config_hash,
        )
        write(folder / "matches.json", measurement[0])
        if arm == "v2":
            historical = BASE / "videos" / name if name in IDS else out / "capture" / name
            assert saved_objects == read(historical / ("tracks.json" if name in IDS else "live-tracks.json"))
            if name in IDS:
                assert ocr_result == read(historical / "texts.json")
                assert groups["persons"] == read(historical / "persons.json")["persons"]
        group_for_track = [t for p in persons for t in p.face_tracks + p.body_tracks]
        assert sorted(group_for_track) == sorted(t.id for t in objects if t.kind in ("person", "face"))
        for tr in objects:
            assert all(abs(times[p.f] - p.t) <= 0.00051 for p in tr.points)
            if tr.frame_limits:
                lo, hi = tr.frame_limits
                assert all(lo <= p.f <= hi for p in tr.points)
    paired = compare(*measures)
    impurity = {}
    for kind in ("face", "person", "plate"):
        rows = [m[0]["rows"] for m in measures]
        allowed = set.intersection(
            *[
                {
                    (r["frame"], r["target"])
                    for r in rr
                    if r["individual"] and r["one_to_one_track"] and r["kind"] == kind
                }
                for rr in rows
            ]
        )
        impurity[kind] = [len(allowed), *(minority(rr, kind, allowed) for rr in rows)]
    conflicts = [
        {"frame": key[0], "targets": key[1:], "v2": a, "v3": measures[1][3][key]}
        for key, a in sorted(measures[0][3].items())
        if key in measures[1][3] and (a or measures[1][3][key])
    ]
    write(
        dest / "comparison.json",
        dict(
            source_sha256=asset.meta.sha256,
            api_samples_sha256=io.sha256_file(api / "samples.jsonl"),
            ocr_input_sha256=io.sha256_file(ocr_path),
            source_frames=len(times),
            frames_per_api=len(client.rows),
            comparison=paired,
            minority=impurity,
            groups_in_conflict=conflicts,
            **stats,
        ),
    )
    print(
        name,
        "same",
        paired["same_person"],
        "shared",
        paired["different_people_sharing_a_group"],
        "mixed",
        impurity,
        flush=True,
    )


def draw(name, out):
    asset, times, segments, _, _ = inputs(name, out)
    pts = read(Path(asset.pts_path))
    for arm in ARMS if name in HOLDOUT else ("v3",):
        dest = out / "videos" / name / arm
        tracks = [Track.model_validate(t) for t in read(dest / "tracks.json")]
        persons = [PersonGroup.model_validate(p) for p in read(dest / "persons.json")["persons"]]
        tx = read(dest / "texts.json")
        tracks.extend(Track.model_validate(t) for t in tx["tracks"])
        items = [TextItem.model_validate(t) for t in tx["texts"]]
        write(
            dest / "overlay.json",
            render(dest, asset.meta, pts, segments, tracks, persons, items, name + " " + arm),
        )
    print(name, "rendered", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("capture", "compare", "render"))
    parser.add_argument("--out", required=True, type=study_output)
    parser.add_argument("--ids", nargs="+", choices=(*IDS, *HOLDOUT), required=True)
    args = parser.parse_args()
    cv2.setNumThreads(1)
    for name in args.ids:
        if args.step == "capture" and name not in HOLDOUT:
            parser.error("capture uses held-out videos; registered videos have an archived capture")
        {"capture": live_capture, "compare": evaluate, "render": draw}[args.step](name, args.out)
