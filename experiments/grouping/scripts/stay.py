"""Evidence ② "stayed in place" on frozen groups: what it would join, and whether that is right (stage 1).

Runs `consolidation.stayed_in_place` + `consolidation.consolidate` on the groups a video already has (nothing is
re-tracked or re-grouped), then scores the joins against the truth of the source:
  registered  frozen v3 groups of the 8 registered videos; truth = gold matches + experiments/grouping/truth/labels
              (high-confidence labels only). Diagnosis and regression only: no number is chosen here.
  public      MOT17 calibration captures (public_data.py); truth = truth.json. Numbers are chosen on these.
  synthetic   people clips (synth.py), one group per fragment; truth exact by construction.
Face similarities are computed in memory for the run and never written.

    uv run python experiments/grouping/scripts/stay.py public [--floor 0.6]
    uv run python experiments/grouping/scripts/stay.py registered
    uv run python experiments/grouping/scripts/stay.py synthetic
    uv run python experiments/grouping/scripts/stay.py public --features pad --speed ends line   # README §18 -> stay-pad/, stay-pad-line/
"""

from __future__ import annotations

import argparse
import json
import math
import resource
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import numpy as np
import yaml

sys.path.insert(0, str(Path(__file__).parent))

import causes  # noqa: E402
import metrics  # noqa: E402
from privframe.core.contracts import PersonGroup, Track  # noqa: E402
from privframe.core.video import io as video  # noqa: E402
from privframe.core.video.analysis.person import consolidation as con  # noqa: E402
from privframe.core.video.analysis.person import identity  # noqa: E402

ROOT = causes.ROOT
OUT = ROOT / "experiments/grouping/stage1/stay"
LABELS = ROOT / "experiments/grouping/truth/labels"
SYNTHETIC = ROOT / "data/experiments/grouping/synthetic"
PEOPLE_CLIPS = ("fixed-02", "shake-02", "pan-02", "pan-10", "zoomroll-10", "zoomroll-13")
PROXY_SHORT = 640


# ---------- sources: tracks, groups, frames, truth ----------


class Source:
    name: str
    tracks: list[Track]
    members: con.Members
    truth: dict[str, str | None]
    votes: dict[str, dict[str, int]]
    times: list[float]
    shots: list[tuple[int, int]]
    scale: float
    similarity: dict[frozenset[str], float]
    apart: set[frozenset[str]]
    frame_area: float
    duration: float

    def images(self, frames: list[int]) -> dict[int, np.ndarray]:
        raise NotImplementedError


FEATURES = "frozen"  # --features: "frozen" = the stored groups and the sface feature; "pad" / "fit" = sface-canvas-v1 / -fit-v1 (README §18)
CANVAS = {"pad": "sface-canvas-v1", "fit": "sface-canvas-fit-v1"}


def _profile():
    if FEATURES in CANVAS:
        from face_canvas import chosen

        return chosen(CANVAS[FEATURES])
    return causes.profile(causes.PROFILE)


def _similarities(asset, tracks: list[Track], persons: list[dict]) -> tuple[dict[frozenset[str], float], list[dict]]:
    """Face similarities of the run, and the groups: the stored ones, or (pad) the service's grouping step run again on
    the frozen tracks with that feature, before any consolidation (the candidate does not consolidate)."""
    faces = [t for t in tracks if t.kind == "face"]
    profile = _profile()
    features = identity.embed_faces(asset, faces, profile) if faces else {}
    ids = sorted(features)
    out = {frozenset((a, b)): float(features[a] @ features[b]) for i, a in enumerate(ids) for b in ids[i + 1 :]}
    if FEATURES in CANVAS:
        embed = lambda _asset, fs, store=features: {t.id: store[t.id] for t in fs if t.id in store}  # noqa: E731
        persons = [p.model_dump() for p in identity.group_identities(asset, tracks, profile, embed=embed)[0]]
    features.clear()  # vectors stay in memory for the run only
    return out, persons


def _members(persons: list[dict]) -> con.Members:
    ordered = sorted((PersonGroup.model_validate(p) for p in persons), key=lambda p: (-p.prominence, int(p.id.split("-")[1])))
    return [(list(p.face_tracks), list(p.body_tracks)) for p in ordered]


class VideoSource(Source):
    def __init__(self, name: str, asset, tracks: list[Track], persons: list[dict], segments, truth, votes) -> None:
        self.name, self.asset, self.tracks = name, asset, tracks
        self.similarity, persons = _similarities(asset, tracks, persons)
        self.members = _members(persons)
        self.truth, self.votes = truth, votes
        self.times = video.load_times(asset)
        self.shots = [(s.start_frame, s.end_frame) for s in segments]
        self.scale = asset.proxy.scale
        faces, bodies = [t for t in tracks if t.kind == "face"], [t for t in tracks if t.kind == "person"]
        self.apart = identity._body_anchors(faces, bodies, part_context=True)[1]
        self.frame_area = float(asset.meta.display_width * asset.meta.display_height)
        self.duration = asset.meta.duration_s

    def images(self, frames: list[int]) -> dict[int, np.ndarray]:
        return {f: cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) for f, image in video.iter_proxy(self.asset, sorted(frames))}


def registered(name: str) -> VideoSource:
    from privframe.core.contracts import SegmentInfo  # noqa: F401  (segments come typed from inputs)

    asset, _, segments, _, _ = causes.inputs(name, causes.FROZEN)
    frozen = causes.FROZEN / "videos" / name / "v3"
    tracks = [Track.model_validate(r) for r in causes.read(frozen / "tracks.json")]
    votes: dict[str, Counter] = defaultdict(Counter)
    for row in causes.read(frozen / "matches.json")["rows"]:
        if row.get("one_to_one_track"):
            votes[row["one_to_one_track"]][row["target"]] += 1
    truth: dict[str, str | None] = {t: c.most_common(1)[0][0] for t, c in votes.items()}
    card = next(ROOT.glob(f"evalsets/*/{name}/card.yaml"))
    crowds = {p["id"] for p in yaml.safe_load(card.read_text()).get("persons", []) if p.get("group")}
    for track, target in truth.items():
        if target in crowds:
            truth[track] = None  # a gold target that is several people says nothing about who this is: not judged
    path = LABELS / f"{name}.yaml"
    if path.exists():
        for track, row in (yaml.safe_load(path.read_text())["tracks"] or {}).items():
            if row["label"] not in ("unsure", "false") and row.get("confidence") == "high" and track not in truth:
                truth[track] = row["label"]
                votes[track][row["label"]] = sum(p.score > 0 for p in next(t for t in tracks if t.id == track).points)
            elif row["label"] == "false" and track not in truth:
                truth[track] = f"false:{track}"  # not a person: its own object, so joining it to anyone is wrong
                votes[track][truth[track]] = 1
    return VideoSource(name, asset, tracks, causes.read(frozen / "persons.json")["persons"], segments, truth, {t: dict(c) for t, c in votes.items()})


def public(name: str) -> VideoSource:
    from privframe.core.contracts import SegmentInfo, VideoAsset

    capture = causes.PUBLIC / name
    asset = VideoAsset.model_validate(causes.read(capture / "asset.json"))
    tracks = [Track.model_validate(r) for r in causes.read(capture / "tracks.json")]
    rows = causes.read(capture / "truth.json")
    truth = {t: r["identity"] for t, r in rows.items()}
    votes = {t: r.get("votes", {}) for t, r in rows.items()}
    segments = [SegmentInfo.model_validate(s) for s in causes.read(capture / "segments.json")]
    return VideoSource(name, asset, tracks, causes.read(capture / "persons.json")["persons"], segments, truth, votes)


class ClipSource(Source):
    """A synthetic people clip: every fragment starts as its own group (there are no faces to group by)."""

    def __init__(self, name: str) -> None:
        clip = json.loads((SYNTHETIC / name / "truth.json").read_text())
        self.name, self.path = name, SYNTHETIC / name / "clip.mp4"
        self.tracks = [Track.model_validate(r) for r in json.loads((SYNTHETIC / name / "tracks.json").read_text())]
        identity_of = {f["track"]: f["identity"] for f in clip["fragments"]}
        self.truth = {t.id: identity_of[t.id] for t in self.tracks}
        self.votes = {t.id: {identity_of[t.id]: len(t.points)} for t in self.tracks}
        self.members = [([], [t.id]) for t in sorted(self.tracks, key=lambda t: (t.points[0].f, t.id))]
        self.times = [f / clip["fps"] for f in range(clip["frames"])]
        self.shots = [(0, clip["frames"] - 1)]
        height = cv2.VideoCapture(str(self.path)).get(cv2.CAP_PROP_FRAME_HEIGHT)
        self.scale = PROXY_SHORT / height
        self.similarity, self.apart = {}, set()
        self.frame_area, self.duration = 1280.0 * 720.0, clip["frames"] / clip["fps"]

    def images(self, frames: list[int]) -> dict[int, np.ndarray]:
        wanted, out = set(frames), {}
        capture = cv2.VideoCapture(str(self.path))
        f = 0
        while wanted - out.keys():
            ok, image = capture.read()
            if not ok:
                break
            if f in wanted:
                grey = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
                out[f] = cv2.resize(grey, (round(grey.shape[1] * self.scale), round(grey.shape[0] * self.scale)), interpolation=cv2.INTER_AREA)
            f += 1
        return out


# ---------- one run ----------


def evidence(source: Source) -> tuple[list[con.Link], float]:
    """Every handover checked with no rest limit and no picture threshold, so one pass serves every (rest, floor);
    and the seconds. This is the service's own code (consolidation.join_groups runs the same)."""
    started = time.perf_counter()
    links = con.check_handovers(source.members, source.tracks, times=source.times, scale=source.scale, frames=source.images, floor=0.0, rest=math.inf)
    return links, time.perf_counter() - started


def at_floor(links: list[con.Link], floor: float, rest: float = math.inf) -> list[con.Link]:
    """The links as `stayed_in_place(floor=floor, rest=rest)` would have returned them: the speed check comes first
    there and the least likeness does not depend on the floor."""
    out = []
    for link in links:
        copy = con.Link(link.a, link.b, link.kind, link.tracks, link.gap_s, link.result, dict(link.detail))
        if copy.detail.get("speed") is not None and copy.detail["speed"] > rest:
            copy.result, copy.detail = "moving", {"speed": copy.detail["speed"]}
        elif copy.result == "linked" and copy.detail["least"] < floor:
            copy.result = "changed"
        out.append(copy)
    return out


def run(source: Source, floor: float, checked: tuple[list[con.Link], float] | None = None, rest: float = math.inf) -> dict:
    by_id = {t.id: t for t in source.tracks}
    found, seconds = checked or evidence(source)
    started = time.perf_counter()
    links = at_floor(found, floor, rest)
    merged, parts = con.consolidate(source.members, links, by_id, apart=source.apart, similarity=source.similarity)
    seconds += time.perf_counter() - started

    before = [frozenset(f + b) for f, b in source.members]
    after = [frozenset(f + b) for f, b in merged]
    merges, groups = [], {i: set(before[i]) for i in range(len(before))}
    parent = list(range(len(before)))

    def root(i: int) -> int:
        while parent[i] != i:
            i = parent[i]
        return i

    for link in sorted((x for x in links if x.result == "joined"), key=lambda x: (x.gap_s, min(x.a, x.b), max(x.a, x.b))):
        ra, rb = root(link.a), root(link.b)
        if ra != rb:
            merges.append(metrics.Merge(frozenset(groups[ra]), frozenset(groups[rb]), "②", link.tracks, source.name))
            keep, gone = min(ra, rb), max(ra, rb)
            parent[gone] = keep
            groups[keep] |= groups[gone]

    def order(group_list: list[frozenset[str]]) -> list[frozenset[str]]:
        step = 1.0 / 12
        value = {g: identity.prominence([by_id[t] for t in g if by_id[t].kind == "face"], [by_id[t] for t in g if by_id[t].kind == "person"],
                                        source.frame_area, source.duration, step) for g in group_list}
        return sorted(group_list, key=lambda g: (-value[g], min(by_id[t].points[0].f for t in g)))

    weight = {t: sum(v.values()) for t, v in source.votes.items()}

    def outcomes(same: bool) -> dict[str, int]:
        """What happened to handovers whose two fragments are labelled the same (missed chances) or different."""
        return dict(Counter(link.result for link in links if None not in (source.truth.get(link.tracks[0]), source.truth.get(link.tracks[1]))
                            and (source.truth[link.tracks[0]] == source.truth[link.tracks[1]]) == same))

    evidence_of = {tuple(link.tracks): {"gap_s": link.gap_s, **link.detail} for link in links}
    return {
        "video": source.name, "floor": floor, "rest": None if math.isinf(rest) else rest, "min_gap_s": con.MIN_GAP_S, "seconds": round(seconds, 1),
        "candidates": len(links), "results": dict(Counter(link.result.split(":")[0] if link.result.startswith("unverifiable") else link.result for link in links)),
        "unverifiable": dict(Counter(link.result for link in links if link.result.startswith("unverifiable"))),
        "same_object_handovers": outcomes(True), "different_object_handovers": outcomes(False),
        "merges": [{"a": sorted(m.a), "b": sorted(m.b), "via": list(m.via), "verdict": metrics.judge(m, source.truth),
                    **{k: evidence_of[tuple(m.via)].get(k) for k in ("gap_s", "speed", "place_iou", "least")}} for m in merges],
        "wrong_merge_rate": metrics.wrong_merge_rate(merges, {source.name: source.truth}),
        "split_errors": metrics.split_errors(merges, {source.name: source.truth}, {source.name: source.votes}),
        "before": metrics.state(before, source.truth), "after": metrics.state(after, source.truth),
        "resolution": metrics.resolution(before, after, source.truth),
        "impurity_before": metrics.impurity(before, source.votes), "impurity_after": metrics.impurity(after, source.votes),
        "described_before": metrics.described(order(before), source.truth, weight), "described_after": metrics.described(order(after), source.truth, weight),
        "groups": [len(before), len(after)],
        "links": [{"a": link.a, "b": link.b, "kind": link.kind, "tracks": list(link.tracks), "gap_s": link.gap_s, "result": link.result, **link.detail}
                  for link in links if link.result not in ("moved", "moving", "unverifiable:camera", "unverifiable:short") or link.gap_s <= 3.0],
        "_merges": merges,
    }


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("source", choices=("registered", "public", "synthetic"))
    cli.add_argument("--floor", type=float, nargs="+", default=[con.FLOOR], help="one or more floors; the evidence is computed once")
    cli.add_argument("--rest", type=float, nargs="+", default=[con.AT_REST], help="one or more at-rest limits (inf = none)")
    cli.add_argument("--only", nargs="+")
    cli.add_argument("--likeness", default="ncc", help="picture comparison (likeness_models.NAMES); results of others go to stay-<name>/")
    cli.add_argument("--features", choices=("frozen", "pad", "fit"), default="frozen", help="pad / fit: groups and similarities from that face feature (-> stay-pad/, stay-fit/)")
    cli.add_argument("--speed", nargs="+", choices=("ends", "line"), default=["ends"], help="line: at-rest speed by a line fit (speedfit.py, -> *-line/)")
    cli.add_argument("--grouping", choices=("service", "v1a"), default="service",
                     help="v1a: groups from the grouping step with README §19's pre-merge veto (mixing_fix.py, -> *-v1a/; needs --features pad|fit)")
    args = cli.parse_args()
    if args.grouping != "service":
        if args.features == "frozen":
            cli.error("--grouping v1a regroups, so it needs --features pad or fit")
        import mixing_fix

        mixing_fix.use("anchor", False)
    cv2.setNumThreads(1)
    import likeness_models
    import speedfit

    global FEATURES
    FEATURES = args.features
    likeness_models.install(args.likeness)
    base = OUT if args.likeness == "ncc" else OUT.with_name(f"stay-{args.likeness}")
    if args.features != "frozen":
        base = base.with_name(f"{base.name}-{args.features}")
    if args.grouping != "service":
        base = base.with_name(f"{base.name}-{args.grouping}")
    names = {"registered": ["R01", "R02", "R03", "S01", "S02", "S04", "S05"], "public": list(causes.CALIBRATION), "synthetic": list(PEOPLE_CLIPS)}[args.source]
    load = {"registered": registered, "public": public, "synthetic": ClipSource}[args.source]
    for name in args.only or names:
        source = load(name)
        found = evidence(source)
        for speed in args.speed:
            root = base if speed == "ends" else base.with_name(base.name + "-line")
            checked = found
            if speed == "line":
                started = time.perf_counter()
                refit, detail = speedfit.refit(found[0], source)
                checked = (refit, found[1] + time.perf_counter() - started)
                (root / args.source / "speeds").mkdir(parents=True, exist_ok=True)
                (root / args.source / "speeds" / f"{name}.json").write_text(json.dumps(detail, ensure_ascii=False, indent=1) + "\n")
            sweep_one(source, name, checked, args, root)


def sweep_one(source, name: str, checked, args, root: Path) -> None:
    rows = []
    for rest in args.rest:
        for floor in args.floor:
            result = run(source, floor, checked, rest)
            result.pop("_merges")
            result["peak_rss_gb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e9, 2)
            if (math.isinf(rest) and floor == 0.0) or (rest, floor) == (con.AT_REST, con.FLOOR):
                # the raw evidence (every link's speed and least likeness: any other setting follows from it),
                # and the service's own setting, in full
                out = root / args.source / ("rest-inf" if math.isinf(rest) else f"rest-{rest:.2f}") / f"floor-{floor:.2f}"
                out.mkdir(parents=True, exist_ok=True)
                (out / f"{name}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
            rows.append({k: v for k, v in result.items() if k != "links"})
            rate = result["wrong_merge_rate"]
            print(name, rest, floor, result["groups"], f"merges {rate['merges']} wrong {rate['wrong']} unknown {rate['unknown']}",
                  "resolution", result["resolution"]["resolved"], "/", result["resolution"]["split_before"], f"{result['seconds']}s", flush=True)
    sweep = root / args.source / "sweep"
    sweep.mkdir(parents=True, exist_ok=True)
    (sweep / f"{name}.json").write_text(json.dumps(rows, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
