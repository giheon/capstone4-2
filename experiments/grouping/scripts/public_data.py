"""Public videos for calibrating and checking grouping (plan §9.2). Nothing here reads the registered videos.

  fetch    take only the needed sequences out of the MOTChallenge archive with HTTP range requests (no sign-up)
  capture  run the real first stage on them: shared YOLO server -> local tracking v3 -> current person grouping
  label    match every track to the dataset's identities; write the numbers before any consolidation, and controls

    uv run python experiments/grouping/scripts/public_data.py fetch MOT17-09
    uv run python experiments/grouping/scripts/public_data.py capture MOT17-09
    uv run python experiments/grouping/scripts/public_data.py label MOT17-09

The split was fixed before any sequence was looked at: MOT17's seven training sequences in name order, taken
alternately (CALIBRATION / HELD_OUT below). Held-out sequences are captured and labelled the same way but their
numbers are not opened until one frozen combination is evaluated on them, once (plan §8.1-5).

MOTChallenge data is CC BY-NC-SA 3.0: used here for measurement only, never committed (data/ is git-ignored).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io as bytes_io
import re
import subprocess
import sys
import urllib.request
import zipfile
from collections import Counter, defaultdict
from configparser import ConfigParser
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())
sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(ROOT / "experiments/yolo-api/local_tracking"))

import metrics  # noqa: E402
from inputs import profile, read, write  # noqa: E402

DATA = ROOT / "data/experiments/grouping/public"
ARCHIVE = "https://motchallenge.net/data/MOT17.zip"
SEQUENCES = ("MOT17-02", "MOT17-04", "MOT17-05", "MOT17-09", "MOT17-10", "MOT17-11", "MOT17-13")
CALIBRATION, HELD_OUT = SEQUENCES[0::2], SEQUENCES[1::2]
PROFILE = "service-yolo-local-v3"
MIN_FREE_GB = 8.0
# MOT17 ground-truth classes that are a person-like thing with its own identity: pedestrian, person on vehicle,
# static person, distractor (mannequin, poster), reflection. Anything the detector finds on them is one real object.
PERSON_CLASSES = {1, 2, 7, 8, 12}
IOU_MATCH = 0.5  # MOTChallenge's own matching threshold
# A body box is matched first to the people the dataset marks as mostly visible (gt.txt visibility), and only then to
# hidden ones: otherwise the full-extent box of someone standing behind can take the box of the person in front
# (MOTChallenge itself matches against every pedestrian, but it scores trackers, not which person a box shows).
# Measured on the calibration sequences before any consolidation rule existed (stage 0 README, section 9).
VISIBLE = 0.5


class Remote(bytes_io.RawIOBase):
    """A read-only file over HTTP range requests, so one sequence can be read out of a 5.9 GB archive."""

    def __init__(self, url: str, block: int = 4 << 20) -> None:
        self.url, self.block, self.pos, self.cache = url, block, 0, {}
        self.size = int(urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=60).headers["Content-Length"])

    def seekable(self) -> bool:
        return True

    def readable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.pos

    def seek(self, offset: int, whence: int = 0) -> int:
        self.pos = offset if whence == 0 else self.pos + offset if whence == 1 else self.size + offset
        return self.pos

    def _block(self, index: int) -> bytes:
        if index not in self.cache:
            start = index * self.block
            request = urllib.request.Request(self.url, headers={"Range": f"bytes={start}-{min(self.size, start + self.block) - 1}"})
            self.cache[index] = urllib.request.urlopen(request, timeout=180).read()
            if len(self.cache) > 6:
                self.cache.pop(next(iter(self.cache)))
        return self.cache[index]

    def read(self, size: int = -1) -> bytes:
        size = self.size - self.pos if size < 0 else size
        out = bytearray()
        while size > 0 and self.pos < self.size:
            index, offset = divmod(self.pos, self.block)
            piece = self._block(index)[offset : offset + size]
            out += piece
            self.pos += len(piece)
            size -= len(piece)
        return bytes(out)


def free_gb() -> float:
    import shutil

    return shutil.disk_usage(ROOT).free / 1e9


def fetch(names: list[str]) -> None:
    archive = zipfile.ZipFile(Remote(ARCHIVE))
    for name in names:
        dest = DATA / "source" / name
        wanted = re.compile(rf"MOT17/train/{name}-FRCNN/(img1/\d{{6}}\.jpg|gt/gt\.txt|seqinfo\.ini)")
        members = [info for info in archive.infolist() if wanted.fullmatch(info.filename)]
        need = sum(info.file_size for info in members) / 1e9
        if free_gb() - need < MIN_FREE_GB:
            raise SystemExit(f"{name}: 디스크 여유 {free_gb():.1f}GB, 받으면 {MIN_FREE_GB}GB 아래로 내려간다")
        for info in members:
            target = dest / wanted.fullmatch(info.filename).group(1)  # only the three validated shapes of path
            if target.exists() and target.stat().st_size == info.file_size:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(info))
        print(name, "files", len(members), f"{need * 1000:.0f} MB", flush=True)


def sequence(name: str) -> tuple[Path, dict]:
    source = DATA / "source" / name
    config = ConfigParser()
    config.read(source / "seqinfo.ini")
    return source, dict(config["Sequence"])


def capture(names: list[str]) -> None:
    from privframe.core.video import io, perception

    chosen = profile(PROFILE)
    for name in names:
        source, info = sequence(name)
        dest = DATA / "capture" / name
        if (dest / "persons.json").exists():
            continue
        dest.mkdir(parents=True, exist_ok=True)
        images = sorted((source / info["imdir"]).glob("*.jpg"))
        assert len(images) == int(info["seqlength"]), (name, len(images))
        write(dest / "images.json", {image.name: hashlib.sha256(image.read_bytes()).hexdigest() for image in images})
        video = dest / "source.mp4"
        # near-lossless rather than lossless: 1080p sequences would take gigabytes, and analysis runs on a 640 px proxy
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-framerate", info["framerate"], "-start_number", "1", "-i", str(images[0].parent / "%06d.jpg"),
                        "-c:v", "libx264", "-crf", "10", "-preset", "fast", str(video)], check=True)
        asset = io.prepare(video.resolve(), dest, require_identical_pts=True)
        write(dest / "asset.json", asset.model_dump())
        times = io.load_times(asset)
        assert len(times) == len(images), (name, len(times), len(images))
        segments = perception.find_segments(asset, times, chosen)
        write(dest / "segments.json", [s.model_dump() for s in segments])
        tracks = perception.detect_and_track(asset, times, segments, chosen, evidence_dir=dest / "api")
        write(dest / "tracks.json", [t.model_dump(mode="json") for t in tracks])
        people, questions = perception.group_identities(asset, tracks, chosen)
        write(dest / "persons.json", {"persons": [p.model_dump(mode="json") for p in people],
                                      "ambiguities": [q.model_dump(mode="json") for q in questions]})
        write(dest / "run.json", {"profile": chosen.id, "config_hash": chosen.config_hash, "source_sha256": asset.meta.sha256,
                                  "git": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                                  "frames": len(times), "segments": len(segments), "tracks": dict(Counter(t.kind for t in tracks)),
                                  "cut_pieces": sum(t.frame_limits is not None for t in tracks), "groups": len(people), "questions": len(questions)})
        print(name, read(dest / "run.json"), flush=True)


def identities(name: str) -> dict[int, list[tuple[str, tuple[float, float, float, float], float]]]:
    """frame (0-based) -> [(identity, box, visibility)] for every person-like ground-truth object."""
    source, _ = sequence(name)
    frames: dict[int, list] = defaultdict(list)
    with (source / "gt/gt.txt").open() as stream:
        for row in csv.reader(stream):
            if int(float(row[7])) in PERSON_CLASSES:
                f, who, x, y, w, h = (float(v) for v in row[:6])
                frames[int(f) - 1].append((str(int(who)), (x - 1, y - 1, w, h), float(row[8])))
    return frames


def label(names: list[str]) -> None:
    from privframe.core.contracts import Track
    from privframe.core.video.tracking.common import iou
    from privframe.core.video.tracking.part_context import PART_MARGIN, direct_pairs

    for name in names:
        dest = DATA / "capture" / name
        tracks = [Track.model_validate(row) for row in read(dest / "tracks.json")]
        saved = read(dest / "persons.json")
        truth_boxes = identities(name)
        votes: dict[str, Counter] = defaultdict(Counter)
        seen: Counter = Counter()
        by_frame: dict[int, dict[str, list]] = defaultdict(lambda: {"face": [], "person": []})
        for track in tracks:
            if track.kind in ("face", "person"):
                for point in track.points:
                    if point.score > 0:  # detected, not interpolated
                        by_frame[point.f][track.kind].append((track.id, point.box))
                        seen[track.id] += 1
        for frame, found in by_frame.items():
            people = truth_boxes.get(frame, [])
            if not people:
                continue
            bodies = list(found["person"])
            for visible in (True, False):  # bodies: one-to-one by overlap, the mostly visible people first
                candidates = [(who, box) for who, box, seen in people if (seen >= VISIBLE) == visible]
                if not bodies or not candidates:
                    continue
                overlap = np.array([[iou(box, other) for _, other in candidates] for _, box in bodies])
                taken = set()
                for i, j in zip(*linear_sum_assignment(-overlap), strict=True):
                    if overlap[i, j] >= IOU_MATCH:
                        votes[bodies[i][0]][candidates[j][0]] += 1
                        taken.add(i)
                bodies = [b for i, b in enumerate(bodies) if i not in taken]
            # faces: the dataset has no face boxes. A face belongs to the identity whose body box it sits at the head
            # of, by the rule the tracker itself uses, and to nobody when two bodies fit almost equally. Hidden people
            # stay candidates here: a person behind a car can show a face.
            for face, who in direct_pairs(found["face"], [(who, box) for who, box, _ in people], margin=PART_MARGIN):
                votes[face][who] += 1
        truth = {t.id: (min(votes[t.id], key=lambda k: (-votes[t.id][k], k)) if votes[t.id] else None) for t in tracks if t.kind in ("face", "person")}
        weight = {t: votes[t].total() for t in truth}
        groups = [frozenset(p["face_tracks"] + p["body_tracks"]) for p in saved["persons"]]
        _, everything = metrics.merge_all(groups, name)
        _, at_random = metrics.merge_random(groups, len(groups) // 2, seed=0, video=name)
        result = {
            "sequence": name, "split": "calibration" if name in CALIBRATION else "held-out",
            "identities_in_ground_truth": len({who for people in truth_boxes.values() for who, _, _ in people}),
            "tracks": dict(Counter(t.kind for t in tracks if t.kind in ("face", "person"))),
            "labelled_tracks": {kind: [sum(truth[t.id] is not None for t in tracks if t.kind == kind), sum(t.kind == kind for t in tracks)] for kind in ("face", "person")},
            "tracks_showing_two_identities": sum(1 for t in truth if votes[t] and max(votes[t].values()) < votes[t].total()),
            "cut_pieces": sum(t.frame_limits is not None for t in tracks), "questions": len(saved["ambiguities"]),
            "before": metrics.state(groups, truth), "described": metrics.described(groups, truth, weight),
            "controls": {"merge_everything": metrics.wrong_merge_rate(everything, {name: truth}),
                         "merge_at_random": metrics.wrong_merge_rate(at_random, {name: truth}),
                         "merge_nothing_resolution": metrics.resolution(groups, groups, truth)["rate"],
                         "merge_everything_resolution": metrics.resolution(groups, [frozenset().union(*groups)] if groups else [], truth)["rate"]},
        }
        write(dest / "truth.json", {t: {"identity": truth[t], "matched": weight[t], "detected": seen[t],
                                       "share": round(max(votes[t].values()) / weight[t], 3) if weight[t] else None,
                                       "votes": dict(votes[t].most_common())} for t in sorted(truth)})
        write(dest / "baseline.json", result)
        print(name, {k: result[k] for k in ("split", "tracks", "labelled_tracks", "tracks_showing_two_identities", "before", "described")}, flush=True)


def report(names: list[str]) -> None:
    """The table of what was captured. Held-out sequences show only what does not depend on the ground truth."""
    lines = ["| 영상 | 구분 | 프레임 | 얼굴 / 몸 트랙 | 묶음 | 질문 | 정답과 맞춘 트랙 | 주된 인물 비율 1 / 0.8 이상 / 0.8 미만 | 정답 인물 | 쪼개진 인물 | 인물당 묶음 | 잘못 묶인 쌍 |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    controls = ["| 영상 | 전부 묶기: 오병합률 (틀림/확인) | 무작위로 묶기: 오병합률 (틀림/확인, 판정 불가) | 아무것도 안 묶기: 해소율 | 전부 묶기: 해소율 |", "|---|---|---|---|---|"]
    for name in names:
        dest = DATA / "capture" / name
        if not (dest / "run.json").exists():
            lines.append(f"| {name} | {'조정용' if name in CALIBRATION else 'held-out'} | 아직 실행 안 함 | | | | | | | | | |")
            continue
        run = read(dest / "run.json")
        head = f"| {name} | {'조정용' if name in CALIBRATION else 'held-out'} | {run['frames']} | {run['tracks'].get('face', 0)} / {run['tracks'].get('person', 0)} | {run['groups']} | {run['questions']} |"
        if name in HELD_OUT or not (dest / "baseline.json").exists():
            lines.append(head + " 열지 않음 | 열지 않음 | 열지 않음 | 열지 않음 | 열지 않음 | 열지 않음 |")
            continue
        base, truth = read(dest / "baseline.json"), read(dest / "truth.json")
        shares = [row["share"] for row in truth.values() if row["identity"] is not None]
        before = base["before"]
        lines.append(head + f" {len(shares)} / {len(truth)} | {sum(v == 1 for v in shares)} / {sum(0.8 <= v < 1 for v in shares)} / {sum(v < 0.8 for v in shares)} | "
                     f"{before['real_objects']} | {before['split_objects']} | {before['groups_per_object']} | {before['wrong_pairs']} |")
        c = base["controls"]
        every, chance = c["merge_everything"], c["merge_at_random"]
        controls.append(f"| {name} | {every['observed']} ({every['wrong']}/{every['checked']}) | {chance['observed']} ({chance['wrong']}/{chance['checked']}, {chance['unknown']}) | "
                        f"{c['merge_nothing_resolution']} | {c['merge_everything_resolution']} |")
    print("\n".join(lines) + "\n\n" + "\n".join(controls) + "\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("step", choices=("fetch", "capture", "label", "report"))
    cli.add_argument("names", nargs="*", help=f"sequences (default: all) of {', '.join(SEQUENCES)}")
    args = cli.parse_args()
    args.names = args.names or list(SEQUENCES)
    if set(args.names) - set(SEQUENCES):
        cli.error(f"unknown sequence: {sorted(set(args.names) - set(SEQUENCES))}")
    if args.step == "label" and set(args.names) & set(HELD_OUT):
        raise SystemExit("held-out 영상의 정답 대조는 확정한 조합을 평가할 때 한 번만 한다 (계획 §8.1-5). 조정용 이름만 주세요.")
    {"fetch": fetch, "capture": capture, "label": label, "report": report}[args.step](list(args.names))
