"""Paired, offline replay of the three stateless API responses and captured RapidOCR readings."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import sys
from collections import Counter, defaultdict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2

from inputs import IDS, PREVIOUS, experiment_output, profile, read, video_data, write
from measure import annotations, compare, measure
from privframe.core.contracts import PersonGroup, Track
from privframe.core.video import io, perception
from privframe.core.video.tracking import local_tracking as local
from privframe.core.video.analysis.text_plate import ocr as text
from privframe.core.video.tracking import yolo_api
from privframe.core.video.tracking.detection import KINDS
from privframe.core.video.tracking.yolo_client import _read_batch
from tracking_off_review import yolo_review


def frozen_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ValueError(f"Cannot load historical implementation {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def decode(rows, frames, kind, models):
    images = [dict(id=f"f{f:08d}", frame=f) for f in frames]
    sizes = {r["id"]: (f, r["width"], r["height"]) for f, r in zip(frames, rows, strict=True)}
    class_id = next(iter(models[kind]["classes"]))
    boxes, _, _ = _read_batch({"results": rows}, images, sizes, kind, class_id)
    return {f: [(d.box, d.score) for d in dets] for f, dets in boxes.items()}


def replay_objects(asset, times, segments, video, *, vehicles, clothing):
    raw = PREVIOUS / "videos" / video / "raw"
    models, per_frame, digests = read(raw / "models.json"), defaultdict(dict), {}
    for path in sorted(raw.glob("[0-9]*.json")):
        batch = read(path)
        assert batch["source_sha256"] == asset.meta.sha256
        kind, frames, rows = batch["kind"], batch["frames"], batch["results"]
        decoded = decode(rows, frames, kind, models)
        for f, row in zip(frames, rows, strict=True):
            assert kind not in per_frame[f]
            assert (row["width"], row["height"]) == (asset.proxy.width, asset.proxy.height)
            cars = local.plate_vehicles(row) if kind == "plate" and vehicles else None
            per_frame[f][kind] = (decoded[f], cars)
            sha = batch["image_sha256"][row["id"]]
            assert digests.setdefault(f, sha) == sha
    _, sampled = yolo_api._select(asset, times, segments, 12)
    owner = {f: s for s, frames in sampled.items() for f in frames}
    assert owner.keys() == per_frame.keys()
    trackers = {(s, k): local.MotionTracker(k) for s in sampled for k in KINDS}
    for f, image in io.iter_proxy(asset, sorted(owner)):
        valid, png = cv2.imencode(".png", image, [cv2.IMWRITE_PNG_COMPRESSION, 1])
        assert valid and hashlib.sha256(png).hexdigest() == digests[f], f
        for k in KINDS:
            dets, cars = per_frame[f][k]
            trackers[owner[f], k].feed(f, times[f], dets, image if clothing else None, cars)
    return local.finish(trackers, sampled, times, asset)


def replay_text(asset, times, segments, chosen, raw, legacy=False):
    frames = iter(raw["old_frames"] if legacy else raw["new_frames"])
    assert raw["source_sha256"] == asset.meta.sha256 and raw["proxy_sha256"] == io.sha256_file(
        Path(asset.proxy.path)
    )

    def get(image):
        item = raw["frames"][str(next(frames))]
        assert hashlib.sha256(image.tobytes()).hexdigest() == item["proxy_bgr_sha256"]
        return [(tuple(box), value, score) for box, value, score in item["readings"]]

    with patch.object(text, "text_reader", return_value=SimpleNamespace(read=get)):
        tracks, items = text.recognize_text(asset, times, segments, chosen)
    assert next(frames, None) is None
    return tracks, items


def verify_previous(video, out):
    """Run the selectable legacy profile on the archived detector replies and compare complete outputs."""
    case, asset, times, segments = video_data(video)
    raw = PREVIOUS / "videos" / video / "raw"
    models = read(raw / "models.json")
    _, samples = yolo_api._select(asset, times, segments, 12)
    frames = [f for group in samples.values() for f in group]
    replies = {}
    for path in sorted(raw.glob("[0-9]*.json")):
        batch = read(path)
        assert batch["source_sha256"] == asset.meta.sha256
        kind = batch["kind"]
        boxes = decode(batch["results"], batch["frames"], kind, models)
        for f, row in zip(batch["frames"], batch["results"], strict=True):
            replies[kind, f] = (
                boxes[f],
                batch["image_sha256"][row["id"]],
                batch["batches"][0]["options"]["min_score"],
            )
    cursors = Counter()
    digests = {}

    def detector(kind, image, min_score, **kwargs):
        f = frames[cursors[kind]]
        cursors[kind] += 1
        if f not in digests:
            ok, png = cv2.imencode(".png", image, [cv2.IMWRITE_PNG_COMPRESSION, 1])
            assert ok
            digests[f] = hashlib.sha256(png).hexdigest()
        boxes, expected, floor = replies[kind, f]
        assert digests[f] == expected and floor == min_score
        return boxes

    previous = profile("service-yolo-local-botsort")
    with patch.object(yolo_api, "detect_frame", detector):
        objects = perception.detect_and_track(asset, times, segments, previous)
    assert all(cursors[k] == len(frames) for k in KINDS)
    target = case / "perception"
    assert [v.model_dump(mode="json") for v in objects] == read(target / "tracks.json"), video
    persons, ambiguities = perception.group_identities(asset, objects, previous)
    groups = dict(
        persons=[v.model_dump(mode="json") for v in persons],
        ambiguities=[v.model_dump(mode="json") for v in ambiguities],
    )
    dest = out / "videos" / video
    expected_groups = read(target / "persons.json")
    assert groups["persons"] == expected_groups["persons"], video

    def question_scores(group):
        return {(q["a"], q["b"], q["at_a"], q["at_b"]): q["similarity"] for q in group["ambiguities"]}

    recorded, replayed = question_scores(expected_groups), question_scores(groups)
    assert recorded.keys() == replayed.keys(), video
    score_error = max((abs(recorded[k] - replayed[k]) for k in recorded), default=0)
    assert score_error <= 0.001001, (video, score_error)
    questions_equal = groups["ambiguities"] == expected_groups["ambiguities"]
    if not questions_equal:
        write(
            out / "trials/legacy-verification" / f"{video}-unequal-groups.json",
            dict(recorded=expected_groups, replayed=groups),
        )
    tx, texts = replay_text(asset, times, segments, previous, read(dest / "ocr-input.json"), legacy=True)
    assert dict(
        tracks=[v.model_dump(mode="json") for v in tx], texts=[v.model_dump(mode="json") for v in texts]
    ) == read(target / "texts.json"), video
    check = dict(
        profile=previous.id,
        config_hash=previous.config_hash,
        source_sha256=asset.meta.sha256,
        frames=len(digests),
        original_files_equal=questions_equal,
        object_tracks_equal=True,
        person_groups_equal=True,
        ocr_equal=True,
        question_pairs_and_frames_equal=True,
        question_order_and_scores_equal=questions_equal,
        max_question_score_difference=round(score_error, 6),
        objects=len(objects),
        people=len(persons),
        ambiguities=len(ambiguities),
        ocr_tracks=len(tx),
    )
    write(dest / "legacy-replay.json", check)
    print(video, check, flush=True)


def render(path, meta, pts, segments, tracks, persons, items, video):
    plates = [
        dict(id=f"plate-{i}", tracks=[tr.id])
        for i, tr in enumerate((t for t in tracks if t.kind == "plate"), 1)
    ]
    u = dict(
        tracks=[t.model_dump() for t in tracks],
        segments=[s.model_dump() for s in segments],
        persons=[p.model_dump() for p in persons],
        texts=[t.model_dump() for t in items],
        plates=plates,
    )
    return yolo_review.original_overlay(Path(meta.path), path / "detections.mp4", meta, pts, u, video)


def run(video, args, group_identities):
    path = args.out / "videos" / video
    dest = path if args.arm == "full" else args.out / "trials" / args.arm / video
    case, asset, times, segments = video_data(video)
    source = Path(asset.meta.path)
    gold = annotations(video, source)
    old_dir = case / "perception"
    old_objects = [Track.model_validate(t) for t in read(old_dir / "tracks.json")]
    old_people = [PersonGroup.model_validate(p) for p in read(old_dir / "persons.json")["persons"]]
    old_text = read(old_dir / "texts.json")
    old_tracks = old_objects + [Track.model_validate(t) for t in old_text["tracks"]]
    baseline = measure(gold, old_tracks, old_people, times, segments)
    old_ocr = profile("service-yolo")
    chosen = profile("service-yolo-local-v2")
    raw = read(path / "ocr-input.json")
    if args.arm == "full":
        rerun, items = replay_text(asset, times, segments, old_ocr, raw, legacy=True)
        assert [t.model_dump(mode="json") for t in rerun] == old_text["tracks"]
        assert [v.model_dump(mode="json") for v in items] == old_text["texts"]
    objects = replay_objects(
        asset, times, segments, video, vehicles=args.arm != "motion-only", clothing=args.arm != "motion-only"
    )
    group_profile = old_ocr if args.arm in ("motion-only", "initial", "deduplicated") else chosen
    people, uncertain = group_identities(asset, objects, group_profile)
    tx, items = replay_text(asset, times, segments, chosen, raw)
    tracks = objects + tx
    new = measure(gold, tracks, people, times, segments)
    comparison = compare(baseline, new)
    legacy_hits = Counter(
        r["kind"] for r in read(PREVIOUS / "videos" / video / "gold-track-matches.json")["rows"] if r["hit"]
    )
    assert all(legacy_hits[k] == baseline[0]["totals"][k]["location"] for k in KINDS)
    write(
        dest / "comparison.json",
        dict(
            video=video,
            arm=args.arm,
            source=asset.meta.sha256,
            baseline=baseline[0]["totals"],
            candidate=new[0]["totals"],
            paired=comparison,
            annotations_sha256=new[0]["annotation_sha256"],
            tracks=Counter(t.kind for t in tracks),
            old_tracks=Counter(t.kind for t in old_tracks),
            groups=len(people),
            old_groups=len(old_people),
        ),
    )
    write(dest / "matches.json", new[0])
    if args.arm == "full":
        write(dest / "baseline-matches.json", baseline[0])
        write(dest / "tracks.json", [t.model_dump() for t in objects])
        write(
            dest / "persons.json",
            dict(persons=[p.model_dump() for p in people], ambiguities=[a.model_dump() for a in uncertain]),
        )
        write(
            dest / "texts.json",
            dict(tracks=[t.model_dump() for t in tx], texts=[v.model_dump() for v in items]),
        )
        if args.render:
            manifest = render(
                dest, asset.meta, read(case / "pts.json"), segments, tracks, people, items, video
            )
            write(dest / "original-overlay.json", manifest)
    print(
        video,
        args.arm,
        {k: v["location"] for k, v in new[0]["totals"].items()},
        comparison["same_person"],
        flush=True,
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--arm",
        choices=["full", "motion-only", "initial", "deduplicated", "anchored", "direct"],
        default="full",
    )
    cli.add_argument(
        "--implementation", type=Path, help="Optional frozen local_tracking.py for a historical arm"
    )
    cli.add_argument("--group-implementation", type=Path, help="Optional frozen grouping implementation")
    cli.add_argument("--out", required=True, type=experiment_output)
    cli.add_argument("--render", action="store_true")
    cli.add_argument(
        "--legacy-check-only",
        action="store_true",
        help="Replay the old local profile and compare full tracks, groups, ambiguity questions and OCR",
    )
    cli.add_argument("--ids", nargs="+", default=IDS, choices=IDS)
    args = cli.parse_args()
    candidates = Path(__file__).resolve().parent / "candidates"
    if args.implementation is None and args.arm in ("motion-only", "initial"):
        args.implementation = candidates / "initial_tracker.py"
    if args.group_implementation is None and args.arm == "anchored":
        args.group_implementation = candidates / "anchored_identity.py"
    if args.implementation:
        local = frozen_module("study_tracker", args.implementation)
    grouping = perception.group_identities
    if args.group_implementation:
        grouping = frozen_module("study_identity", args.group_implementation).group_identities
    cv2.setNumThreads(1)
    for video in args.ids:
        if args.legacy_check_only:
            verify_previous(video, args.out)
        else:
            run(video, args, grouping)
