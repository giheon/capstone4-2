"""Person held-out (stage1 README §20): the frozen combination fit feature + V1a + ② (candidate
sface-canvas-fit-veto-consolidated-v1), run once. The rules were written in README §20 before any step here ran.

  stills  MOT20-01 / 02 / 05: take gt.txt and seqinfo.ini out of the archive (HTTP range requests, no sign-up), pick
          the still frames by README §20.3 (ground-truth boxes of the still only), then take those frames and their
          swap donors. Writes stage1/heldout/specs.json
  freeze  stage1/heldout/frozen.json: candidates, numbers, rules, sha256 of the code, weights, specs and the MOT17
          held-out tracks; refuses to overwrite. Every later step stops if the defining code changed
  merges  build the synthetic clips (synth.py, unchanged; only its source folder differs) and count ②'s merges with
          no truth (the clip loader does not read truth.json); add 6 clips while below 100 merges (at most 36).
          MOT17 held-out (no truth file exists yet): V1a's changes, ②'s merges, and the service candidates against the
          experiment copies
  open    once: label MOT17 04 / 09 / 11 (public_data.label) and allow the synthetic truth to be read
  score   the verdicts of README §20.4 -> stage1/heldout/result.json

    uv run --project backend python -I experiments/grouping/scripts/person_heldout.py stills|freeze|merges|open|score

Downloaded files live in data/experiments/grouping/heldout-person/ (git-ignored, CC BY-NC-SA 3.0, measurement only).
Face vectors stay in memory; only counts and track ids are written.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import zipfile
from configparser import ConfigParser
from dataclasses import asdict
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).parent))

import causes  # noqa: E402
import metrics  # noqa: E402
import mixing_fix  # noqa: E402
import public_data  # noqa: E402
import stay  # noqa: E402
import synth  # noqa: E402
from face_canvas import chosen  # noqa: E402
from face_canvas_effect import grouped  # noqa: E402
from privframe.core.contracts import SegmentInfo, Track, VideoAsset  # noqa: E402
from privframe.core.video.analysis.person import consolidation as con  # noqa: E402
from privframe.core.video.analysis.person import identity  # noqa: E402

ROOT = causes.ROOT
DATA = ROOT / "data/experiments/grouping/heldout-person"
OUT = ROOT / "experiments/grouping/stage1/heldout"
SPECS, FROZEN, MERGES, OPENED, RESULT = (OUT / f for f in ("specs.json", "frozen.json", "merges.json", "opened.json", "result.json"))
ARCHIVE = "https://motchallenge.net/data/MOT20.zip"  # the href on https://motchallenge.net/data/MOT20/ (read 2026-12-08)
SEQUENCES = ("MOT20-01", "MOT20-02", "MOT20-05")  # MOT20-03 (1173x880) is smaller than the 1280x720 window
STEP, SPACING, PEOPLE = 50, 100, 6
CAMERAS = ("fixed", "shake", "pan", "pan-zoom-roll", "pan", "pan-zoom-roll")  # the calibration clips' mix
FIRST_SEED, FIRST, BATCH, MOST, NEEDED = 101, 18, 6, 36, 100
FIT, VETO, BOTH = "sface-canvas-fit-v1", "sface-canvas-fit-veto-v1", "sface-canvas-fit-veto-consolidated-v1"
SETTINGS = ((0.20, 0.60), (0.25, 0.40))  # (at-rest limit, floor): the chosen one, and its ±20 % neighbour by choose.py's rule
DEFINING = [  # what decides the merges and the verdicts: no step runs if one of these changed after the freeze
    "backend/src/privframe/core/video/analysis/person/identity.py",
    "backend/src/privframe/core/video/analysis/person/consolidation.py",
    "backend/src/privframe/core/video/registration.py",
    "configs/pipeline/catalog.yaml",
    *(f"experiments/grouping/scripts/{n}" for n in ("stay.py", "metrics.py", "synth.py", "mixing.py", "mixing_fix.py", "face_canvas.py",
                                                     "face_canvas_effect.py", "public_data.py", "causes.py")),
]
RECORDED = ["experiments/grouping/scripts/person_heldout.py"]  # this script: recorded, and any change after the freeze is reported
WEIGHTS = ["models/face_recognition_sface_2021dec.onnx", "models/face_detection_yunet_2023mar.onnx"]
SIMILARITIES = stay._similarities  # mixing.load replaces it for good; the V1a sources below need the real one


def v1a_source(name: str, build):
    """stay.py's source with the fit feature and the V1a groups (as `stay.py --features fit --grouping v1a`)."""
    stay._similarities, stay.FEATURES = SIMILARITIES, "fit"
    mixing_fix.use("anchor", False)
    try:
        return build()
    finally:
        mixing_fix.use(None, None)


def read(path: Path):
    return json.loads(path.read_text())


def write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def key(rest: float, floor: float) -> str:
    return f"rest {rest:.2f} floor {floor:.2f}"


def use_source() -> None:
    synth.SOURCE, synth.OUT, stay.SYNTHETIC = DATA / "source", DATA / "clips", DATA / "clips"


# ---------- stills ----------


def qualifying(sequence: str) -> list[int]:
    """README §20.3: still frames with a swap donor frame and at least six separate people the generator would take."""
    config = ConfigParser()
    config.read(DATA / "source" / sequence / "seqinfo.ini")
    info = config["Sequence"]
    width, height, length = int(info["imwidth"]), int(info["imheight"]), int(info["seqlength"])
    middle = (width / 2 - synth.SIZE[0] / 2, height / 2 - synth.SIZE[1] / 2, *synth.SIZE)
    kept: list[int] = []
    for frame in range(1, length + 1, STEP):
        donor = frame + 250 if frame < 300 else frame - 250
        if not 1 <= donor <= length or (kept and frame - kept[-1] < SPACING):
            continue
        people = [(who, box) for who, box in synth.truth_boxes(sequence, frame) if box[3] >= 90 and synth.overlap(box, middle) >= 0.99]
        separate: list[tuple[str, tuple]] = []
        for who, box in sorted(people, key=lambda p: int(p[0])):
            if all(synth.overlap(box, other) == 0 for _, other in separate):
                separate.append((who, box))
        taken = {who for who, _ in separate}
        donors = [who for who, box in synth.truth_boxes(sequence, donor) if box[3] >= 90 and who not in taken]
        if len(separate) >= PEOPLE and donors:
            kept.append(frame)
    return kept


def stills() -> None:
    if FROZEN.exists():
        raise SystemExit("frozen already: the stills are not picked again")
    use_source()
    archive = zipfile.ZipFile(public_data.Remote(ARCHIVE))
    names = set(archive.namelist())

    def take(sequence: str, inner: str) -> None:
        member = f"MOT20/train/{sequence}/{inner}"
        if member not in names:
            raise SystemExit(f"not in the archive: {member} (first names: {sorted(names)[:5]})")
        if not re.fullmatch(r"(img1/\d{6}\.jpg|gt/gt\.txt|seqinfo\.ini)", inner):
            raise SystemExit(f"unexpected path {inner}")
        target = DATA / "source" / sequence / inner
        info = archive.getinfo(member)
        if not (target.exists() and target.stat().st_size == info.file_size):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(member))

    picked = {}
    for sequence in SEQUENCES:
        take(sequence, "seqinfo.ini")
        take(sequence, "gt/gt.txt")
        picked[sequence] = qualifying(sequence)
        print(sequence, "qualifying stills", len(picked[sequence]), flush=True)
    order = [(s, picked[s][i]) for i in range(max(map(len, picked.values()), default=0)) for s in SEQUENCES if i < len(picked[s])][:MOST]
    specs = [synth.Spec(f"ho{k + 1:02d}-{s[-2:]}-{f:04d}", s, f, CAMERAS[k % len(CAMERAS)], FIRST_SEED + k) for k, (s, f) in enumerate(order)]
    for spec in specs:
        for frame in (spec.frame, spec.frame + 250 if spec.frame < 300 else spec.frame - 250):
            take(spec.sequence, f"img1/{frame:06d}.jpg")
    write(SPECS, {"archive": ARCHIVE, "sequences": SEQUENCES, "rule": "README §20.3", "qualifying": picked, "specs": [asdict(s) for s in specs]})
    print("specs", len(specs), [s.name for s in specs])


# ---------- freeze ----------


def freeze() -> None:
    if FROZEN.exists():
        raise SystemExit(f"{FROZEN} exists: the combination is frozen once")
    if SETTINGS[0] != (con.AT_REST, con.FLOOR):
        raise SystemExit(f"the chosen setting {SETTINGS[0]} is not the service's ({con.AT_REST}, {con.FLOOR})")
    candidate = chosen(BOTH).part("perception.face_embedding").candidate
    write(FROZEN, {
        "frozen_at": time.strftime("%Y-%m-%d %H:%M:%S"), "candidate": BOTH, "options": dict(candidate.options), "against": FIT, "v1a_only": VETO,
        "numbers": {"at_rest": con.AT_REST, "floor": con.FLOOR, "neighbour": key(*SETTINGS[1]), "split_similarity": identity.SPLIT_SIMILARITY,
                    "merge_similarity": identity.MERGE_SIMILARITY},
        "synthetic": {"first": FIRST, "batch": BATCH, "most": MOST, "needed": NEEDED, "specs_sha256": sha(SPECS)},
        "mot17_held_out": {n: sha(public_data.DATA / "capture" / n / "tracks.json") for n in public_data.HELD_OUT},
        "rules": "experiments/grouping/stage1/README.md §20.4 (written before this freeze)",
        "code_sha256": {p: sha(ROOT / p) for p in DEFINING}, "recorded_sha256": {p: sha(ROOT / p) for p in RECORDED},
        "weights_sha256": {p: sha(ROOT / p) for p in WEIGHTS},
    })  # fmt: skip
    print(json.dumps(read(FROZEN), ensure_ascii=False, indent=1))


def check_code() -> dict:
    if not FROZEN.exists():
        raise SystemExit("freeze first")
    frozen = read(FROZEN)
    changed = [p for p, h in {**frozen["code_sha256"], **frozen["weights_sha256"]}.items() if sha(ROOT / p) != h]
    if changed:
        raise SystemExit(f"changed since the freeze: {changed}")
    if sha(SPECS) != frozen["synthetic"]["specs_sha256"]:
        raise SystemExit("specs changed since the freeze")
    return frozen


# ---------- merges, with no truth ----------


class BlindClip(stay.Source):
    """A held-out synthetic clip without its truth: its tracks and its pictures only."""

    images = stay.ClipSource.images

    def __init__(self, name: str) -> None:
        folder = DATA / "clips" / name
        self.name, self.path = name, folder / "clip.mp4"
        self.tracks = [Track.model_validate(r) for r in read(folder / "tracks.json")]
        capture = cv2.VideoCapture(str(self.path))
        fps, count, height = capture.get(cv2.CAP_PROP_FPS), int(capture.get(cv2.CAP_PROP_FRAME_COUNT)), capture.get(cv2.CAP_PROP_FRAME_HEIGHT)
        capture.release()
        self.members = [([], [t.id]) for t in sorted(self.tracks, key=lambda t: (t.points[0].f, t.id))]
        self.times = [f / fps for f in range(count)]
        self.shots = [(0, count - 1)]
        self.scale = stay.PROXY_SHORT / height
        self.similarity, self.apart, self.truth, self.votes = {}, set(), {}, {}
        self.frame_area, self.duration = 1280.0 * 720.0, count / fps


def joined(source: stay.Source, links: list[con.Link]) -> dict[str, list[frozenset[str]]]:
    """The groups after ② at each setting."""
    by_id = {t.id: t for t in source.tracks}
    out = {}
    for rest, floor in SETTINGS:
        merged, _ = con.consolidate(source.members, stay.at_floor(links, floor, rest), by_id, apart=source.apart, similarity=source.similarity)
        out[key(rest, floor)] = [frozenset(f + b) for f, b in merged]
    return out


def groups_questions(asset, tracks, profile, features=None):
    embed = None if features is None else (lambda _asset, faces: {t.id: features[t.id] for t in faces if t.id in features})
    persons, questions = identity.group_identities(asset, tracks, profile, embed=embed)
    by_id = {p.id: frozenset(p.face_tracks + p.body_tracks) for p in persons}
    return set(by_id.values()), {frozenset((by_id[q.a], by_id[q.b])) for q in questions}


def mot17_blind(name: str) -> dict:
    capture = public_data.DATA / "capture" / name
    if (capture / "truth.json").exists():
        raise SystemExit(f"{name}: a truth file exists before the held-out was opened")
    asset = VideoAsset.model_validate(read(capture / "asset.json"))
    tracks = [Track.model_validate(r) for r in read(capture / "tracks.json")]
    segments = [SegmentInfo.model_validate(s) for s in read(capture / "segments.json")]
    faces = [t for t in tracks if t.kind == "face"]
    features = identity.embed_faces(asset, faces, chosen(FIT)) if faces else {}
    try:
        fit, fit_questions = groups_questions(asset, tracks, chosen(FIT), features)
        veto, veto_questions = groups_questions(asset, tracks, chosen(VETO), features)
        mixing_fix.use("anchor", False)
        copy, copy_questions = groups_questions(asset, tracks, chosen(FIT), features)
    finally:
        mixing_fix.use(None, None)
        features.clear()
    both, _ = groups_questions(asset, tracks, chosen(BOTH))  # the service's own path: its own features, its own frames
    source = v1a_source(name, lambda: stay.VideoSource(name, asset, tracks, read(capture / "persons.json")["persons"], segments, {}, {}))
    links, seconds = stay.evidence(source)
    after = joined(source, links)
    return {
        "groups": {"fit": len(fit), "v1a": len(veto), "v1a_changes_groups": fit != veto},
        "questions": {"fit": len(fit_questions), "v1a": len(veto_questions)},
        "merges": {k: len(source.members) - len(g) for k, g in after.items()},
        "service_equals_copy": {"v1a_groups": veto == copy, "v1a_questions": veto_questions == copy_questions,
                                "copy_before_consolidation": {frozenset(f + b) for f, b in source.members} == copy,
                                "consolidated": both == set(after[key(*SETTINGS[0])])},
        "seconds_evidence": round(seconds, 1),
    }


def merges() -> None:
    frozen = check_code()
    if OPENED.exists():
        raise SystemExit("opened already")
    use_source()
    specs = [synth.Spec(**s) for s in read(SPECS)["specs"]]
    first = key(*SETTINGS[0])
    counts: dict[str, dict[str, int]] = {}
    hashes: dict[str, dict[str, str]] = {}
    n = min(FIRST, len(specs))
    while True:
        for spec in specs[:n]:
            if spec.name in counts:
                continue
            folder = DATA / "clips" / spec.name
            if not (folder / "tracks.json").exists():
                synth.write(spec)
            source = BlindClip(spec.name)
            links, _ = stay.evidence(source)
            counts[spec.name] = {k: len(source.members) - len(g) for k, g in joined(source, links).items()}
            hashes[spec.name] = {f: sha(folder / f) for f in ("clip.mp4", "tracks.json", "truth.json")}
            print(spec.name, spec.camera, "fragments", len(source.tracks), "merges", counts[spec.name], flush=True)
        total = sum(c[first] for c in counts.values())
        if total >= NEEDED or n >= min(MOST, len(specs)):
            break
        n = min(n + BATCH, MOST, len(specs))
    mot17 = {}
    for name in public_data.HELD_OUT:
        mot17[name] = mot17_blind(name)
        print(name, mot17[name], flush=True)
    real = sum(v["merges"][first] for v in mot17.values())
    write(MERGES, {
        "frozen_at": frozen["frozen_at"],
        "synthetic": {"clips": list(counts), "merges": {k: sum(c[k] for c in counts.values()) for k in counts[next(iter(counts))]} if counts else {},
                      "could_pass": metrics.binomial_upper(0, total) <= 0.03, "by_clip": counts, "sha256": hashes},
        "mot17_held_out": {"merges": real, "could_pass": metrics.binomial_upper(0, real) <= 0.03 if real else False, "by_video": mot17},
    })  # fmt: skip
    print("synthetic clips", len(counts), "merges", total, "| MOT17 held-out merges", real)


# ---------- open once ----------


def open_truth() -> None:
    check_code()
    if OPENED.exists():
        raise SystemExit(f"the held-out truth was opened already: {read(OPENED)}")
    if not MERGES.exists():
        raise SystemExit("count the merges before the truth is opened")
    write(OPENED, {"opened_at": time.strftime("%Y-%m-%d %H:%M:%S"), "mot17": list(public_data.HELD_OUT), "synthetic": read(MERGES)["synthetic"]["clips"]})
    public_data.label(list(public_data.HELD_OUT))


# ---------- score ----------


def pooled(runs: list[dict], truths: dict) -> dict:
    rate = metrics.wrong_merge_rate([m for r in runs for m in r["_merges"]], truths)
    split = sum(r["resolution"]["split_before"] for r in runs)
    resolved = sum(r["resolution"]["resolved"] for r in runs)
    return {"rate": rate, "verdict": metrics.passes(rate), "resolution": {"split_before": split, "resolved": resolved, "rate": round(resolved / split, 4) if split else None},
            "wrong_pairs": [sum(r["before"]["wrong_pairs"] for r in runs), sum(r["after"]["wrong_pairs"] for r in runs)],
            "groups": [sum(r["groups"][0] for r in runs), sum(r["groups"][1] for r in runs)],
            "wrong_merges": [{"video": r["video"], **m} for r in runs for m in r["merges"] if m["verdict"].startswith("wrong")]}


def score() -> None:
    frozen = check_code()
    if not OPENED.exists():
        raise SystemExit("open first")
    counted = read(MERGES)
    use_source()
    out: dict = {"frozen_at": frozen["frozen_at"], "opened_at": read(OPENED)["opened_at"],
                 "recorded_changed": [p for p, h in frozen["recorded_sha256"].items() if sha(ROOT / p) != h]}

    runs: dict[str, list[dict]] = {key(*s): [] for s in SETTINGS}
    truths, everything = {}, []
    for name in counted["synthetic"]["clips"]:
        source = stay.ClipSource(name)
        truths[name] = source.truth
        found = stay.evidence(source)
        for rest, floor in SETTINGS:
            run = stay.run(source, floor, found, rest=rest)
            if len(run["_merges"]) != counted["synthetic"]["by_clip"][name][key(rest, floor)]:
                raise SystemExit(f"{name}: merges differ from the blind count")
            runs[key(rest, floor)].append(run)
        everything += metrics.merge_all([frozenset(f + b) for f, b in source.members], name)[1]
    synthetic = {k: pooled(v, truths) for k, v in runs.items()}
    nothing = sum(r["resolution"]["split_before"] for r in runs[key(*SETTINGS[0])])
    synthetic["controls"] = {"merge_everything": metrics.wrong_merge_rate(everything, truths), "merge_nothing_resolution": 0.0 if nothing else None}
    verdicts = [synthetic[key(*s)]["verdict"] for s in SETTINGS]
    synthetic["verdict"] = "fail" if "fail" in verdicts else "pass" if all(v == "pass" for v in verdicts) else "undecided"
    out["synthetic"] = synthetic

    v1a_rows, consolidation_runs, real_truths = {}, {key(*s): [] for s in SETTINGS}, {}
    for name in public_data.HELD_OUT:
        source = v1a_source(name, lambda: stay.public(name))
        real_truths[name] = source.truth
        faces = [t for t in source.tracks if t.kind == "face"]
        features = identity.embed_faces(source.asset, faces, chosen(FIT)) if faces else {}
        try:
            fit = grouped(source.asset, source.tracks, chosen(FIT), features, source.truth)
            veto = grouped(source.asset, source.tracks, chosen(VETO), features, source.truth)
        finally:
            features.clear()
        if {frozenset(f + b) for f, b in source.members} != set(veto["groups"]):
            raise SystemExit(f"{name}: the copy's V1a groups differ from the service candidate's")
        v1a_rows[name] = {"changed": set(fit["groups"]) != set(veto["groups"]),
                          **{label: {k: v for k, v in r.items() if k != "groups"} for label, r in (("fit", fit), ("v1a", veto))}}
        found = stay.evidence(source)
        for rest, floor in SETTINGS:
            consolidation_runs[key(rest, floor)].append(stay.run(source, floor, found, rest=rest))

    def total(label: str, pick) -> int:
        return sum(pick(row[label]) for row in v1a_rows.values())

    w = [total(x, lambda r: r["state"]["wrong_pairs"]) for x in ("fit", "v1a")]
    right = [total(x, lambda r: r["right_pairs"]) for x in ("fit", "v1a")]
    distinct = [total(x, lambda r: r["described"]["distinct"]) for x in ("fit", "v1a")]
    repeats = [total(x, lambda r: r["described"]["repeats"]) for x in ("fit", "v1a")]
    one = [total(x, lambda r: r["question_kinds"].get("one_person", 0)) for x in ("fit", "v1a")]
    rules = {"1_wrong_pairs_fewer": w[1] < w[0], "2_right_lost_at_most_wrong_removed": right[0] - right[1] <= w[0] - w[1],
             "3_first_six_not_worse": distinct[1] >= distinct[0] and repeats[1] <= repeats[0], "4_one_person_questions_not_more": one[1] <= one[0]}
    changed = any(row["changed"] for row in v1a_rows.values())
    out["mot17_v1a"] = {"wrong_pairs": w, "right_pairs": right, "first_six_distinct": distinct, "first_six_repeats": repeats, "one_person_questions": one,
                        "rules": rules if changed else None, "verdict": "no effect" if not changed else "pass" if all(rules.values()) else "fail",
                        "by_video": v1a_rows}
    real = {k: pooled(v, real_truths) for k, v in consolidation_runs.items()}
    first = real[key(*SETTINGS[0])]
    real["verdict"] = "fail" if first["verdict"] == "fail" or first["wrong_pairs"][1] > first["wrong_pairs"][0] else first["verdict"]
    out["mot17_consolidation"] = real
    write(RESULT, out)
    print(json.dumps({"synthetic": {k: (v["rate"], v["verdict"], v["resolution"]) for k, v in synthetic.items() if k.startswith("rest")} | {"verdict": synthetic["verdict"]},
                      "mot17_v1a": {k: out["mot17_v1a"][k] for k in ("wrong_pairs", "right_pairs", "first_six_distinct", "first_six_repeats", "one_person_questions", "rules", "verdict")},
                      "mot17_consolidation": {k: (v["rate"], v["verdict"], v["wrong_pairs"]) for k, v in real.items() if k.startswith("rest")} | {"verdict": real["verdict"]}},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("step", choices=("stills", "freeze", "merges", "open", "score"))
    cv2.setNumThreads(1)
    {"stills": stills, "freeze": freeze, "merges": merges, "open": open_truth, "score": score}[cli.parse_args().step]()
