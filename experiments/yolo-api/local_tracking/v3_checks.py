"""Additional paired checks on saved outputs: identity answers, annotated faces and OCR cost."""

import argparse
import csv
from collections import defaultdict
from itertools import combinations
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment

from inputs import IDS, ROOT, read, write
from measure import annotations, measure, paired
from privframe.core.contracts import PersonGroup, Track, VideoUnderstanding
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
from privframe.core.video.tracking.common import box_at, centre, contains, iou
from privframe.core.video.analysis.person.identity import apply_identity_answer
from v3_study import ARMS, HOLDOUT, inputs, paired_ocr, study_output


def answer_check(out, name):
    dest = out / "videos" / name
    metrics = []
    trace = {}
    for arm in ARMS:
        current = dest / arm
        tracks = read(current / "tracks.json")
        groups = read(current / "persons.json")
        u = VideoUnderstanding.model_validate(
            dict(tracks=tracks, **groups, provenance={"perception.tracker": "local-motion-" + arm})
        )
        answered = []
        while u.ambiguities:
            question = u.ambiguities[0]
            answered.append(question.model_dump())
            u = apply_identity_answer(u, question.id, "unknown")
        owners = {track: p.id for p in u.persons for track in p.face_tracks + p.body_tracks}
        people = defaultdict(dict)
        for r in read(current / "matches.json")["rows"]:
            tid = r["one_to_one_track"]
            if r["individual"] and tid in owners:
                people[r["frame"], r["target"]][r["kind"]] = owners[tid]
        same = {k: g["face"] == g["person"] for k, g in people.items() if "face" in g and "person" in g}
        frames = defaultdict(list)
        for (f, person), g in people.items():
            frames[f].append((person, set(g.values())))
        shared = {
            (f, a, b): bool(ga & gb)
            for f, observed in frames.items()
            for (a, ga), (b, gb) in combinations(sorted(observed), 2)
        }
        metrics.append((same, shared))
        trace[arm] = dict(
            answered=answered,
            initial=len(groups["ambiguities"]),
            group_count=len(u.persons),
            persons=[p.model_dump() for p in u.persons],
        )
    write(
        dest / "unknown-answers.json",
        dict(
            trace=trace,
            same_person=paired(metrics[0][0], metrics[1][0]),
            different_people_sharing_a_group=paired(metrics[0][1], metrics[1][1]),
        ),
    )
    print(name, "identity answers", flush=True)


def point_check(out, name):
    # Supplementary point labels were marked on the original frames with official MOT body IDs, without predictions.
    with Path(__file__).with_name("tud-face-points.csv").open() as stream:
        by_frame = defaultdict(list)
        for r in csv.DictReader(stream):
            if r["sequence"] == name:
                by_frame[int(r["frame"])].append((r["mot_body_id"], int(r["face_x"]), int(r["face_y"])))
    dest = out / "videos" / name
    results = {}
    for arm in ARMS:
        tracks = [Track.model_validate(t) for t in read(dest / arm / "tracks.json") if t["kind"] == "face"]
        people = [PersonGroup.model_validate(p) for p in read(dest / arm / "persons.json")["persons"]]
        owner = {t: p.id for p in people for t in p.face_tracks}
        bodies = {
            (r["frame"], r["target"]): r
            for r in read(dest / arm / "matches.json")["rows"]
            if r["kind"] == "person"
        }
        rows = []
        for f, people_at_frame in by_frame.items():
            candidates = [(t.id, b) for t in tracks if (b := box_at(t, f)) is not None]
            rewards = np.zeros((len(people_at_frame), len(candidates)))
            for i, (_, x, y) in enumerate(people_at_frame):
                for j, (_, b) in enumerate(candidates):
                    if contains(b, (x, y)):
                        cx, cy = centre(b)
                        rewards[i, j] = (
                            1 + len(people_at_frame) + 1 - np.hypot((cx - x) / b[2], (cy - y) / b[3])
                        )
            matched = {
                i: j for i, j in zip(*linear_sum_assignment(rewards, maximize=True)) if rewards[i, j] > 0
            }
            for i, (identity, x, y) in enumerate(people_at_frame):
                face = candidates[matched[i]][0] if i in matched else None
                body = bodies[f, identity]
                rows.append(
                    dict(
                        frame=f,
                        body_id=identity,
                        point=[x, y],
                        face_track=face,
                        body_track=body["one_to_one_track"],
                        face_group=owner.get(face),
                        body_group=body["group"],
                        same=owner[face] == body["group"] if face and body["group"] else None,
                    )
                )
        results[arm] = rows
    left, right = [
        {(r["frame"], r["body_id"]): r["same"] for r in results[a] if r["same"] is not None} for a in ARMS
    ]
    write(
        dest / "face-point-check.json",
        dict(rows=results, paired=paired(left, right), marked=len(results["v2"])),
    )
    print(name, "face points", paired(left, right), flush=True)


def fixed_ocr(out, name):
    pipeline = ROOT / "configs/pipeline"
    p = resolve(
        load_catalog(pipeline),
        load_profile(pipeline, "service-yolo-local-v3"),
        overrides={"perception.ocr": "rapidocr-spatial-1s"},
    )
    assert p.part("perception.ocr").candidate.id == "rapidocr-spatial-1s"
    asset, times, segments, _, raw_path = inputs(name, out)
    raw = read(raw_path)
    tracks, items, frames = paired_ocr(asset, times, segments, p, raw)
    assert frames == raw["old_frames"]
    scored = measure(annotations(name, Path(asset.meta.path)), tracks, [], times, segments)[0]
    write(
        out / "videos" / name / "ocr-1s.json",
        dict(
            profile_hash=p.config_hash,
            frames=frames,
            totals=scored["totals"]["text"],
            tracks=[t.model_dump() for t in tracks],
            texts=[item.model_dump() for item in items],
        ),
    )
    print(name, "1s OCR", len(frames), flush=True)


def body_id_score(out, name):
    """Global MOT identity F1 on the full, marked MOT15 pedestrian annotations at IoU 0.5."""
    dest = out / "videos" / name
    with (dest / "gold_visual.csv").open() as stream:
        gold = defaultdict(list)
        for row in csv.DictReader(stream):
            gold[int(row["frame"])].append((row["target"], tuple(int(row[k]) for k in ("x", "y", "w", "h"))))
    identities = sorted({target for entries in gold.values() for target, _ in entries})
    index = {target: i for i, target in enumerate(identities)}
    num_gold = sum(map(len, gold.values()))
    results = {}
    for arm in ARMS:
        tracks = [Track.model_validate(t) for t in read(dest / arm / "tracks.json") if t["kind"] == "person"]
        matches = np.zeros((len(index), len(tracks)), dtype=int)
        num_pred = 0
        for j, track in enumerate(tracks):
            for f in range(track.points[0].f, track.points[-1].f + 1):
                box = box_at(track, f)
                if box is None:
                    continue
                num_pred += 1
                for target, original in gold.get(f, ()):
                    if iou(box, original) >= 0.5:
                        matches[index[target], j] += 1
        rows, cols = linear_sum_assignment(matches, maximize=True)
        true_pos = int(matches[rows, cols].sum())
        results[arm] = dict(
            ground_truth=num_gold,
            predicted=num_pred,
            idtp=true_pos,
            idfn=num_gold - true_pos,
            idfp=num_pred - true_pos,
            idf1=2 * true_pos / (num_gold + num_pred),
        )
    write(dest / "body-idf1.json", results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("answers", "face-points", "body-idf1", "ocr-1s"))
    parser.add_argument("--out", required=True, type=study_output)
    parser.add_argument("--ids", nargs="+", choices=(*IDS, *HOLDOUT), required=True)
    args = parser.parse_args()
    if args.step in ("face-points", "body-idf1") and any(not name.startswith("TUD-") for name in args.ids):
        parser.error("The supplementary MOT measures require a TUD sequence.")
    if args.step == "ocr-1s" and any(name not in IDS for name in args.ids):
        parser.error("The fixed-interval archive comparison uses the nine registered videos.")
    for name in args.ids:
        {
            "answers": answer_check,
            "face-points": point_check,
            "body-idf1": body_id_score,
            "ocr-1s": fixed_ocr,
        }[args.step](args.out, name)
