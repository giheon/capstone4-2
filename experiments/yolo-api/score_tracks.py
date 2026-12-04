"""Compare the tracks actually accepted by the service to registered visual annotations."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment

from privframe.core.contracts import Track
from privframe.core.video.io import sha256_file
from privframe.core.video.perception.common import box_at, iou
from privframe.service import goldset, partcheck

ROOT = Path(__file__).resolve().parents[2]
KINDS = ("face", "person", "plate")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def check_identity(matches, tracks, persons, threshold):
    """Assign distinct predictions per frame and kind, then compare the face/body labels for each person."""
    owner = {tid: p["id"] for p in persons for tid in (*p["face_tracks"], *p["body_tracks"])}
    labels = defaultdict(list)
    for row in matches:
        if row["kind"] in ("face", "person"):
            labels[row["frame"], row["kind"]].append(row)
    assigned = defaultdict(dict)
    for (frame, kind), rows in labels.items():
        candidates = [(t.id, box) for t in tracks if t.kind == kind and (box := box_at(t, frame)) is not None]
        if not candidates:
            continue
        overlaps = np.array([[iou(row["box"], box) for _, box in candidates] for row in rows])
        # One additional eligible pair outweighs any differences in overlap across this frame.
        eligible = overlaps >= threshold
        reward = np.where(eligible, 1 + min(overlaps.shape) + overlaps, 0)
        for j, k in zip(*linear_sum_assignment(reward, maximize=True)):
            if eligible[j, k]:
                tid = candidates[k][0]
                assigned[frame, rows[j]["target"]][kind] = {
                    "track": tid,
                    "group": owner[tid],
                    "iou": round(overlaps[j, k], 4),
                }
    pairs = []
    for (frame, person), entries in sorted(assigned.items()):
        if len(entries) == 2:
            pairs.append(
                {
                    "frame": frame,
                    "gold_target": person,
                    **entries,
                    "same_group": entries["face"]["group"] == entries["person"]["group"],
                }
            )
    return pairs


def score(run_dir, video_dir, baseline=None):
    run = read(video_dir / "run.json")
    source = ROOT / run["source"]
    if sha256_file(source) != run["sha256"]:
        raise ValueError(f"{source.name} 원본 SHA-256 불일치")
    annotations = ROOT / "evalsets" / source.parents[1].name
    gold = goldset.load(annotations / run["id"], goldset.load_rules(annotations))
    threshold = float(gold.rules["thresholds"]["iou_match"])
    track_file = run_dir / "cases" / run["case_id"] / "perception/tracks.json"
    report_name = "gold-track-matches.json"
    if baseline is not None:
        saved = baseline / "_prepare" / run["id"]
        if read(saved / "ready.json")["sha256"] != run["sha256"]:
            raise ValueError(f"{run['id']} 기준선에 기록된 입력 SHA-256 불일치")
        track_file = saved / "perception/tracks.json"
        report_name = "baseline-track-matches.json"
    tracks = [Track.model_validate(t) for t in read(track_file)]
    direct = {t.id: {p.f for p in t.points if p.score > 0} for t in tracks}
    matches = []
    for label in gold.boxes:
        kind = partcheck._kind(gold, label)
        if kind not in KINDS:
            continue
        options = [
            (iou(label.rect, box), t.id)
            for t in tracks
            if t.kind == kind and (box := box_at(t, label.frame)) is not None
        ]
        overlap, track_id = max(options, default=(0.0, None))
        matches.append(
            {
                "frame": label.frame,
                "target": label.target,
                "kind": kind,
                "box": label.rect,
                "best_iou": round(overlap, 4),
                "track_id": track_id,
                "hit": overlap >= threshold,
                "direct": track_id is not None and label.frame in direct[track_id],
            }
        )
    persons = read(track_file.with_name("persons.json"))["persons"]
    pairs = check_identity(matches, tracks, persons, threshold)
    write(
        video_dir / report_name,
        {
            "source_sha256": run["sha256"],
            "tracks_source": str(track_file.resolve().relative_to(ROOT)),
            "tracks_sha256": sha256_file(track_file),
            "annotation_sha256": sha256_file(gold.directory / "gold_visual.csv"),
            "iou_threshold": threshold,
            "rows": matches,
            "face_body_group_pairs": pairs,
        },
    )
    counts = {kind: Counter() for kind in KINDS}
    for row in matches:
        counts[row["kind"]]["annotated"] += 1
        counts[row["kind"]]["hit"] += int(row["hit"])
    return counts, {"matched_pairs": len(pairs), "same_group": sum(p["same_group"] for p in pairs)}


def common_pairs(run_dir, video_dirs):
    totals = Counter()
    videos = {}
    for folder in video_dirs:
        records = []
        for name in ("baseline-track-matches", "gold-track-matches"):
            path = folder / f"{name}.json"
            if not path.exists():
                return
            data = read(path)
            pairs = {(p["frame"], p["gold_target"]): p["same_group"] for p in data["face_body_group_pairs"]}
            records.append((data["source_sha256"], data["annotation_sha256"], pairs))
        if records[0][:2] != records[1][:2]:
            raise ValueError(f"{folder.name} 기준선과 서비스의 영상·주석이 다릅니다.")
        old, new = (r[2] for r in records)
        shared = old.keys() & new.keys()
        counts = Counter(total=len(shared), baseline=sum(old[k] for k in shared), yolo=sum(new[k] for k in shared),
                         lost=sum(old[k] and not new[k] for k in shared), gained=sum(new[k] and not old[k] for k in shared))
        totals.update(counts)
        videos[folder.name] = dict(counts)
    write(run_dir / "group-common-pairs.json", {"basis": "identical video, frame and annotated person matched in both runs",
                                               "totals": dict(totals), "videos": videos})


def main(run_dir, baseline):
    totals = defaultdict(Counter)
    identity_totals = Counter()
    scores = {}
    folders = sorted((run_dir / "videos").iterdir())
    for case in folders:
        counts, identity = score(run_dir, case, baseline)
        scores[case.name] = {**counts, "identity": identity}
        identity_totals.update(identity)
        for kind, counter in counts.items():
            totals[kind].update(counter)
    report = {"videos": scores, "totals": totals, "identity": identity_totals}
    name = "gold-track-summary.json" if baseline is None else "baseline-track-summary.json"
    write(run_dir / name, report)
    common_pairs(run_dir, folders)
    print(json.dumps({"totals": totals, "identity": identity_totals}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--baseline", type=Path, help="existing linked-v2 results with local baseline-v2 preparation")
    args = parser.parse_args()
    main(args.run_dir, args.baseline)
