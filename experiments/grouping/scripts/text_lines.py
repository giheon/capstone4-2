"""Stage 3: text lines measured (plan §5, §8, §9). Calibration = DSText calibration videos + synthetic text clips.
Registered videos are looked at only at the chosen numbers (diagnosis); they never choose a number. Held-out DSText
videos are not read here.

    uv run python experiments/grouping/scripts/text_lines.py capture-synthetic
    uv run python experiments/grouping/scripts/text_lines.py evidence dstext|synthetic|registered [names ...]
    uv run python experiments/grouping/scripts/text_lines.py sweep
    uv run python experiments/grouping/scripts/text_lines.py table "floor 0.60 moved 1.00"
    uv run python experiments/grouping/scripts/text_lines.py diagnose

evidence  per video, once: the fragments (OCR text tracks, boxes in analysis pixels) and every pair's evidence
          (`lines.evidence`, number-free), with the time and peak memory it took. data/experiments/grouping/stage3/
sweep     every FLOOR x MOVED setting decided from the stored evidence (`lines.join`), per source: merges by kind
          and verdict, wrong pairs, strict resolution; then the choice. experiments/grouping/stage3/sweep/
table     one setting in full for every source, registered included: the merges, the cause of every split left
          (consecutive fragments of one target not joined), link results against the truth.

Truth (never edited by anything here):
  dstext      text_public.py label: `target` (row lines joined by a content change at one place); `line` (row lines
              only) is reported next to it.
  synthetic   the drawn text a fragment's readings lie on (synth.py knows every box); a changing value is one text.
  registered  experiments/grouping/truth/text/<V>.yaml, labelled by eye before any grouping rule ran.

Choice rule (fixed 2026-12-07 before the first sweep; stage1 §16 closes the one-sided neighbour hole):
  1. A setting is safe when it and every setting of its 3x3 block (each number x0.8 and x1.2, rounded outwards to
     the grid; a number at a natural bound - FLOOR 1.0, MOVED 0 - is its own neighbour on that side, and the next
     grid value on the other) have 0 wrong merges (target truth) over calibration. A block that leaves the grid is
     not safe.
  2. Among safe settings: the most strictly resolved targets, then the most right merges, then the stricter
     setting (higher FLOOR, then higher MOVED).
"""

from __future__ import annotations

import argparse
import json
import resource
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import yaml

sys.path.insert(0, str(Path(__file__).parent))

import metrics  # noqa: E402
import text_public as tp  # noqa: E402
from privframe.core.contracts import Box, SegmentInfo, Track, VideoAsset  # noqa: E402
from privframe.core.video import io as vio  # noqa: E402
from privframe.core.video import registration as reg  # noqa: E402
from privframe.core.video.analysis.text_plate import lines  # noqa: E402
from privframe.core.video.tracking.common import box_at, share_inside  # noqa: E402

ROOT = tp.ROOT
OUT = ROOT / "experiments/grouping/stage3"
DATA = ROOT / "data/experiments/grouping/stage3"
SYNTH = ROOT / "data/experiments/grouping/synthetic"
FROZEN = ROOT / "data/experiments/video/local-tracking-v3-20261204"
TEXT_CLIPS = ("text-fixed-02", "text-pan-10", "text-zoomroll-13")
REGISTERED = ("R01", "R02", "R04", "S01", "S02", "S04", "S05")  # the ones with text truth
ANALYSIS_FPS = 12.0  # perception.analysis_fps (catalog default)
FLOORS = [round(0.1 * i, 1) for i in range(11)]
MOVES = [0.0, 0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0]
CALIBRATION = ("dstext", "synthetic")


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


# ---------- videos ----------


@dataclass
class Video:
    source: str
    name: str
    asset: VideoAsset
    segments: list[SegmentInfo]
    texts: list[Track]
    readings: dict[str, list[dict]]
    truth: dict[str, str | None]  # fragment -> target
    row_truth: dict[str, str | None] = field(default_factory=dict)  # fragment -> row line (dstext only)
    others: list[Track] = field(default_factory=list)  # bodies, faces, plates (original pixels)


def _captured(source: str, name: str, dest: Path, truth: dict, row_truth: dict | None = None, others=None) -> Video:
    stored = read(dest / "texts.json")
    return Video(source, name, VideoAsset.model_validate(read(dest / "asset.json")), [SegmentInfo.model_validate(s) for s in read(dest / "segments.json")],
                 [Track.model_validate(t) for t in stored["tracks"]], read(dest / "ocr_readings.json")["tracks"], truth, row_truth or {}, others or [])


def dstext(name: str) -> Video:
    held = set(read(tp.DATA / "split.json")["held_out"])
    if name in held:
        raise SystemExit(f"{name} is held out")
    rows = read(tp.CAPTURE / name / "truth.json")["fragments"]
    return _captured("dstext", name, tp.CAPTURE / name, {t: r["target"] for t, r in rows.items()}, {t: r["line"] for t, r in rows.items()})


def synthetic_truth(clip: str, readings: dict[str, list[dict]]) -> dict[str, str | None]:
    """The drawn text most of a fragment's readings lie on (half of the reading inside the text's box, widened by a
    tenth of its height); readings on no text or on two count for nothing."""
    boxes = read(SYNTH / clip / "truth.json")["text_boxes"]
    out: dict[str, str | None] = {}
    for track, samples in readings.items():
        votes: Counter = Counter()
        for s in samples:
            hits = []
            for text, seq in boxes.items():
                box = seq[s["f"]] if s["f"] < len(seq) else None
                if box is not None:
                    pad = 0.1 * box[3]
                    if share_inside(tuple(s["box"]), (box[0] - pad, box[1] - pad, box[2] + 2 * pad, box[3] + 2 * pad)) >= 0.5:
                        hits.append(text)
            if len(hits) == 1:
                votes[hits[0]] += 1
        out[track] = votes.most_common(1)[0][0] if votes else None
    return out


def synthetic(clip: str) -> Video:
    dest = DATA / "synthetic" / clip
    return _captured("synthetic", clip, dest, synthetic_truth(clip, read(dest / "ocr_readings.json")["tracks"]))


def registered(name: str) -> Video:
    sys.path.insert(0, str(ROOT / "experiments/yolo-api/local_tracking"))
    from v3_study import inputs

    asset, _, segments, _, _ = inputs(name, FROZEN)
    dest = DATA / "registered" / name
    stored = read(dest / "texts.json")
    labels = yaml.safe_load((ROOT / "experiments/grouping/truth/text" / f"{name}.yaml").read_text(encoding="utf-8"))["tracks"]
    others = [Track.model_validate(t) for t in read(FROZEN / "videos" / name / "v3" / "tracks.json")]
    return Video("registered", name, asset, list(segments), [Track.model_validate(t) for t in stored["tracks"]], read(dest / "ocr_readings.json")["tracks"],
                 {t: (labels[t]["label"] if t in labels else None) for t in (x["id"] for x in stored["tracks"])}, {}, others)


def load(source: str, name: str) -> Video:
    return {"dstext": dstext, "synthetic": synthetic, "registered": registered}[source](name)


def names(source: str) -> list[str]:
    if source == "dstext":
        return [n for n in read(tp.DATA / "split.json")["calibration"] if (tp.CAPTURE / n / "truth.json").exists()]
    return list(TEXT_CLIPS if source == "synthetic" else REGISTERED)


# ---------- evidence ----------


def _scaled(box, scale: float) -> Box:
    return (box[0] * scale, box[1] * scale, box[2] * scale, box[3] * scale)


def fragments_of(video: Video) -> tuple[list[lines.Fragment], dict[str, Track]]:
    scale = video.asset.proxy.scale
    bodies = {t.id: t.model_copy(update={"points": [p.model_copy(update={"box": _scaled(p.box, scale)}) for p in t.points]})
              for t in video.others if t.kind == "person"}
    out = []
    for track in video.texts:
        samples = sorted(video.readings.get(track.id, []), key=lambda r: (r["f"], r["t"]))
        if not samples:
            continue
        fragment = lines.Fragment(track.id, track.segment, [(r["f"], r["t"], _scaled(r["box"], scale)) for r in samples])
        fragment.body = lines.on_body(fragment, list(bodies.values()))
        out.append(fragment)
    return out, bodies


def evidence(video: Video) -> dict:
    fragments, bodies = fragments_of(video)
    times = vio.load_times(video.asset)
    scale = video.asset.proxy.scale
    (whole,) = reg.grid_frames(times, [(0, len(times) - 1)])
    grid = [[f for f in whole if s.start_frame <= f <= s.end_frame] for s in video.segments]
    analysis = {s.id: vio.sample_indices(times, ANALYSIS_FPS, s.start_frame, s.end_frame) for s in video.segments}

    def tracked(f: int) -> list[Box]:
        return [_scaled(seen, scale) for t in video.others if (seen := box_at(t, f)) is not None]

    masks = {f: tracked(f) for f in range(len(times))} if video.others else {}
    asked: list[int] = []

    def frames(indices: list[int]):
        asked.extend(indices)
        return {f: cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) for f, image in vio.iter_proxy(video.asset, indices)}

    tick = time.perf_counter()
    found = lines.evidence(fragments, frames=frames, grid=grid, analysis=analysis, times=times, tracked=tracked, masks=masks, bodies=bodies)
    return {
        "source": video.source, "video": video.name, "duration_s": round(times[-1] - times[0], 2) if times else 0.0,
        "fragments": [{"id": x.id, "shot": x.shot, "body": x.body, "readings": [[f, t, list(b)] for f, t, b in x.readings]} for x in fragments],
        "links": [{"a": k.a, "b": k.b, "kind": k.kind, "gap_s": k.gap_s, "result": k.result, "detail": k.detail} for k in found],
        "truth": {x.id: video.truth.get(x.id) for x in fragments}, "row_truth": {x.id: video.row_truth.get(x.id) for x in fragments} if video.row_truth else None,
        "seconds": round(time.perf_counter() - tick, 2), "frames_read": len(asked),
        "peak_rss_gb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e9, 2),  # macOS: bytes; the process so far
    }


def run_evidence(source: str, chosen: list[str]) -> None:
    for name in chosen or names(source):
        row = evidence(load(source, name))
        write(DATA / "evidence" / source / f"{name}.json", row)
        print(name, "fragments", len(row["fragments"]), "links", len(row["links"]), Counter(k["result"].split(":")[0] for k in row["links"]),
              f"{row['seconds']}s", row["peak_rss_gb"], "GB", flush=True)


# ---------- deciding ----------


def restored(row: dict) -> tuple[list[lines.Fragment], list[lines.Link]]:
    fragments = [lines.Fragment(x["id"], x["shot"], [(f, t, tuple(b)) for f, t, b in x["readings"]], x["body"]) for x in row["fragments"]]
    return fragments, [lines.Link(**k) for k in row["links"]]


def merges_of(fragments: list[lines.Fragment], decided: list[lines.Link], video: str) -> tuple[list[metrics.Merge], list[frozenset[str]]]:
    """The merges `lines.join` made, step by step (its own order), with the two groups as they were."""
    group = {i: frozenset([fragments[i].id]) for i in range(len(fragments))}
    out = []
    for k in sorted((k for k in decided if k.result == "joined"), key=lambda k: (lines.ORDER.index(k.kind), k.gap_s, fragments[k.a].id, fragments[k.b].id)):
        a, b = group[k.a], group[k.b]
        if a == b:
            continue
        out.append(metrics.Merge(a, b, k.kind, (fragments[k.a].id, fragments[k.b].id), video))
        united = a | b
        for i, x in enumerate(fragments):
            if x.id in united:
                group[i] = united
    return out, sorted(set(group.values()), key=lambda g: min(g))


WITHOUT: tuple[str, ...] = ()  # evidence kinds left out before joining (--without), e.g. ("followed",)


def decide(row: dict, floor: float, moved: float) -> dict:
    fragments, links = restored(row)
    links = [k for k in links if k.kind not in WITHOUT]  # before joining: a left-out kind contests nothing either
    groups, decided = lines.join(fragments, links, floor=floor, moved=moved)
    merges, replayed = merges_of(fragments, decided, row["video"])
    assert sorted(replayed, key=min) == sorted((frozenset(fragments[i].id for i in g) for g in groups), key=min)
    return {"fragments": fragments, "decided": decided, "merges": merges, "groups": replayed}


def summary(rows: list[dict], floor: float, moved: float) -> dict:
    """Pooled numbers of one setting over videos (target truth; row truth next to it where there is one)."""
    by_kind: dict[str, Counter] = {}
    total: Counter = Counter()
    merges_all, truths = [], {}
    for row in rows:
        done = decide(row, floor, moved)
        truth = row["truth"]
        truths[row["video"]] = truth
        before = [frozenset([x.id]) for x in done["fragments"]]
        res = metrics.resolution(before, done["groups"], truth)
        state0, state1 = metrics.state(before, truth), metrics.state(done["groups"], truth)
        total.update({"split_objects": res["split_before"], "resolved": res["resolved"], "groups_of_split_before": res["groups_of_split_objects"][0],
                      "groups_of_split_after": res["groups_of_split_objects"][1], "wrong_pairs_before": state0["wrong_pairs"], "wrong_pairs_after": state1["wrong_pairs"]})
        if row.get("row_truth"):
            total["wrong_row_truth"] += sum(metrics.judge(m, row["row_truth"]).startswith("wrong") for m in done["merges"])
        for m in done["merges"]:
            verdict = metrics.judge(m, truth)
            kind = by_kind.setdefault(m.evidence, Counter())
            kind["merges"] += 1
            kind["wrong" if verdict.startswith("wrong") else verdict] += 1
            total["merges"] += 1
            total["wrong" if verdict.startswith("wrong") else verdict] += 1
        merges_all.extend(done["merges"])
    rate = metrics.wrong_merge_rate(merges_all, truths) if merges_all else None
    return {"floor": floor, "moved": moved, **dict(total), "by_kind": {k: dict(v) for k, v in sorted(by_kind.items())},
            "upper95": rate["upper95"] if rate else None}


def key(floor: float, moved: float) -> str:
    return f"floor {floor:.2f} moved {moved:.2f}"


def _neighbour(grid: list[float], value: float, up: bool, natural: float | None) -> float | None:
    at_bound = natural is not None and abs(value - natural) < 1e-9
    if up:
        found = [g for g in grid if g > value + 1e-9 and g >= value * 1.2 - 1e-9]
        return found[0] if found else (value if at_bound else None)
    found = [g for g in grid if g < value - 1e-9 and g <= value * 0.8 + 1e-9]
    return found[-1] if found else (value if at_bound else None)


def block(floor: float, moved: float, natural_top: float | None = 1.0) -> list[tuple[float, float]] | None:
    floors = [_neighbour(FLOORS, floor, False, None), floor, _neighbour(FLOORS, floor, True, natural_top)]
    moves = [_neighbour(MOVES, moved, False, 0.0), moved, _neighbour(MOVES, moved, True, None)]
    if None in floors or None in moves:
        return None
    return [(f, m) for f in floors for m in moves]


def sweep(evidence_root: Path = DATA / "evidence", out: Path = OUT / "sweep", natural_top: float | None = 1.0) -> dict:
    """`natural_top`: the FLOOR nothing can be stricter than (1.0 for a correlation, None for a count)."""
    rows = {s: [read(p) for p in sorted((evidence_root / s).glob("*.json"))] for s in CALIBRATION}
    table: dict[str, dict] = {}
    for floor in FLOORS:
        for moved in MOVES:
            per = {s: summary(rows[s], floor, moved) for s in CALIBRATION}
            pooled = {k: sum(per[s].get(k, 0) for s in CALIBRATION) for k in ("merges", "wrong", "right", "unknown", "resolved", "split_objects")}
            table[key(floor, moved)] = {"pooled": pooled, **per}
        print("floor", floor, "done", flush=True)
    safe = []
    for floor in FLOORS:
        for moved in MOVES:
            near = block(floor, moved, natural_top)
            if near is not None and all(table[key(f, m)]["pooled"]["wrong"] == 0 for f, m in near):
                safe.append((floor, moved))
    ranked = sorted(safe, key=lambda s: (-table[key(*s)]["pooled"]["resolved"], -table[key(*s)]["pooled"]["right"], -s[0], -s[1]))
    choice = {"rule": __doc__.split("Choice rule")[1].strip(), "chosen": key(*ranked[0]) if ranked else None, "safe": [key(*s) for s in ranked],
              "videos": {s: [r["video"] for r in rows[s]] for s in CALIBRATION}}
    write(out / "settings.json", table)
    write(out / "choice.json", choice)
    for floor in FLOORS:
        line = []
        for moved in MOVES:
            p = table[key(floor, moved)]["pooled"]
            mark = "*" if key(floor, moved) == choice["chosen"] else ("s" if (floor, moved) in safe else " ")
            line.append(f"{p['wrong']:2d}/{p['right']:3d}/{p['resolved']:3d}{mark}")
        print(f"floor {floor:.1f} | " + " ".join(line))
    print("moved:", MOVES, "cells: wrong/right/resolved, * chosen, s safe")
    print("chosen", choice["chosen"])
    return choice


# ---------- one setting in full ----------


def causes(fragments: list[lines.Fragment], decided: list[lines.Link], groups: list[frozenset[str]], truth: dict) -> Counter:
    """For consecutive fragments of one target (in time order) left in different groups: why."""
    index = {x.id: i for i, x in enumerate(fragments)}
    where = {t: n for n, g in enumerate(groups) for t in g}
    between: dict[frozenset[int], list[lines.Link]] = {}
    for k in decided:
        between.setdefault(frozenset((k.a, k.b)), []).append(k)
    by_target: dict[str, list[lines.Fragment]] = {}
    for x in fragments:
        if truth.get(x.id) is not None:
            by_target.setdefault(truth[x.id], []).append(x)
    out: Counter = Counter()
    for members in by_target.values():
        members.sort(key=lambda x: (x.first[1], x.id))
        for x, y in zip(members, members[1:]):
            if where[x.id] == where[y.id]:
                continue
            found = sorted(between.get(frozenset((index[x.id], index[y.id])), []), key=lambda k: lines.ORDER.index(k.kind))
            if found:
                out["; ".join(f"{k.kind}:{k.result}" for k in found)] += 1
            elif x.shot != y.shot:
                out["no link: different shot"] += 1
            elif lines.apart(x, y):
                out["no link: read side by side"] += 1
            elif not (y.first[1] > x.last[1] or x.first[1] > y.last[1]):
                out["no link: overlap in time, not read together"] += 1
            else:
                out["no link: not at one place"] += 1
    return out


def links_against_truth(fragments: list[lines.Fragment], decided: list[lines.Link], truth: dict) -> Counter:
    """kind / result / relation of the two fragments (same target, different, unknown)."""
    out: Counter = Counter()
    for k in decided:
        a, b = truth.get(fragments[k.a].id), truth.get(fragments[k.b].id)
        relation = "unknown" if a is None or b is None else ("same" if a == b else "different")
        out[f"{k.kind} | {k.result.split(':')[0] if k.result.startswith('taken') else k.result} | {relation}"] += 1
    return out


def table(setting: str) -> None:
    _, floor, _, moved = setting.split()
    floor, moved = float(floor), float(moved)
    for source in (*CALIBRATION, "registered"):
        paths = sorted((DATA / "evidence" / source).glob("*.json"))
        if not paths:
            continue
        videos = []
        all_causes: Counter = Counter()
        all_links: Counter = Counter()
        for path in paths:
            row = read(path)
            done = decide(row, floor, moved)
            truth = row["truth"]
            verdicts = [(m, metrics.judge(m, truth), metrics.judge(m, row["row_truth"]) if row.get("row_truth") else None) for m in done["merges"]]
            here = causes(done["fragments"], done["decided"], done["groups"], truth)
            all_causes.update(here)
            all_links.update(links_against_truth(done["fragments"], done["decided"], truth))
            before = [frozenset([x.id]) for x in done["fragments"]]
            res = metrics.resolution(before, done["groups"], truth)
            videos.append({
                "video": row["video"], "fragments": len(done["fragments"]), "groups": len(done["groups"]),
                "state_before": metrics.state(before, truth), "state_after": metrics.state(done["groups"], truth), "resolution": res,
                "merges": [{"a": sorted(m.a), "b": sorted(m.b), "kind": m.evidence, "via": list(m.via), "verdict": v, "row_truth_verdict": rv,
                            "detail": next((k.detail for k in done["decided"] if {done["fragments"][k.a].id, done["fragments"][k.b].id} == set(m.via) and k.kind == m.evidence), {})}
                           for m, v, rv in verdicts],
                "causes_left": dict(here), "seconds": row["seconds"], "frames_read": row["frames_read"], "duration_s": row["duration_s"],
            })
        merges = [m for r in videos for m in r["merges"]]
        rate = metrics.wrong_merge_rate([metrics.Merge(frozenset(m["a"]), frozenset(m["b"]), m["kind"], tuple(m["via"]), r["video"]) for r in videos for m in r["merges"]],
                                        {read(p)["video"]: read(p)["truth"] for p in paths})
        by_kind = {}
        for kind in lines.ORDER:
            chosen = [m for m in merges if m["kind"] == kind]
            if chosen:
                by_kind[kind] = Counter("wrong" if m["verdict"].startswith("wrong") else m["verdict"] for m in chosen)
        out = {"setting": setting, "source": source, "rate": rate, "pass": metrics.passes(rate) if rate["checked"] else "undecided", "by_kind": by_kind,
               "causes_left": dict(all_causes.most_common()), "links": dict(sorted(all_links.items())),
               "seconds_per_minute": round(60 * sum(r["seconds"] for r in videos) / max(1e-9, sum(r["duration_s"] for r in videos)), 1), "videos": videos}
        write(OUT / "chosen" / f"{source}.json", out)
        print(f"== {source}: merges {rate['merges']} wrong {rate['wrong']} unknown {rate['unknown']} upper95 {rate['upper95']} -> {out['pass']}")
        print("   by kind", {k: dict(v) for k, v in by_kind.items()})
        print("   resolved", sum(r["resolution"]["resolved"] for r in videos), "/", sum(r["resolution"]["split_before"] for r in videos),
              "groups of split targets", sum(r["resolution"]["groups_of_split_objects"][0] for r in videos), "->",
              sum(r["resolution"]["groups_of_split_objects"][1] for r in videos),
              "wrong pairs", sum(r["state_before"]["wrong_pairs"] for r in videos), "->", sum(r["state_after"]["wrong_pairs"] for r in videos))
        print("   left split by", dict(all_causes.most_common(8)))
        print("   seconds per video minute", out["seconds_per_minute"])


# ---------- the row tolerance (lines.ROW), measured without any grouping ----------


def rows() -> dict:
    """Two OCR boxes read in one frame by different fragments are never one line (a frame shows a line once). Among
    such pairs that would otherwise be one place (heights within HEIGHTS, horizontal overlap >= OVERLAP of the
    narrower), how many does a row tolerance let through? Calibration only (dstext + synthetic). Fragments' readings
    do not depend on the joining rules."""
    import numpy as np
    from itertools import combinations

    offsets = []
    for source in CALIBRATION:
        for path in sorted((DATA / "evidence" / source).glob("*.json")):
            by_frame: dict[int, list] = {}
            for x in read(path)["fragments"]:
                for f, _, box in x["readings"]:
                    by_frame.setdefault(f, []).append((x["id"], box))
            for found in by_frame.values():
                for (i, a), (j, b) in combinations(found, 2):
                    low, high = min(a[3], b[3]), max(a[3], b[3])
                    if i == j or low <= 0 or high / low > lines.HEIGHTS:
                        continue
                    if min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]) >= lines.OVERLAP * min(a[2], b[2]):
                        offsets.append(abs((a[1] + a[3] / 2) - (b[1] + b[3] / 2)) / low)
    values = np.array(offsets)
    out = {"pairs": len(values), "percentiles": {str(q): round(float(np.percentile(values, q)), 3) for q in (0, 0.1, 0.5, 1, 5, 10, 25, 50)},
           "passing": {str(row): {"pairs": int((values <= row).sum()), "share": round(float((values <= row).mean()), 5)}
                       for row in (0.2, 0.24, 0.25, 0.3, 0.35, 0.36, 0.4, 0.5)}}
    write(OUT / "rows.json", out)
    print(json.dumps(out, indent=1))
    return out


# ---------- why a merge is wrong (DSText) ----------


def _alnum(text: str) -> str:
    return "".join(ch for ch in text.upper() if ch.isalnum())


def diagnose(where: Path = OUT / "chosen") -> dict:
    """Every wrong merge of the last `table` on DSText, sorted by what can explain it. Diagnosis only: the count
    against the truth is not changed by it, and nothing here chooses a number.
      readings-agree      the two readings the evidence compared lie on one annotated line (the line of the words a
                          reading covers, as `text_public.label` votes); the fragments' labels (the line most of each
                          fragment's readings lie on) differ: a fragment the OCR's first link mixed, or a minority
      annotation-handover the first annotated line ends before the second starts, and at the switch they read alike
                          (transcriptions SIMILAR or more alike: annotators' typos, a score that changed) or sit at one
                          place of the picture (the truth's own place test): an annotation that gave one text a new id,
                          or two identical texts one after the other
      unexplained         neither: looked at by eye (stage3/look)
    """
    from difflib import SequenceMatcher

    SIMILAR = 0.8
    chosen = read(where / "dstext.json")
    rows, tally = [], Counter()
    for v in chosen["videos"]:
        wrong = [m for m in v["merges"] if m["verdict"].startswith("wrong")]
        if not wrong:
            continue
        dest = tp.CAPTURE / v["video"]
        readings = read(dest / "ocr_readings.json")["tracks"]
        labels = read(dest / "truth.json")["fragments"]
        by_frame = tp.words(v["video"])
        line = tp.lines(by_frame)
        life: dict[str, list[int]] = {}
        for f, found in by_frame.items():
            for wid, _, _ in found:
                life.setdefault(line[wid], []).append(f)

        def line_of(reading: dict) -> str | None:
            width: Counter = Counter()
            for wid, box, _ in by_frame.get(reading["f"], []):
                if tp.covered(reading["box"], box):
                    width[line[wid]] += box[2]
            return width.most_common(1)[0][0] if width else None

        def text_of(lid: str, f: int) -> str:
            return _alnum("".join(t for _, b, t in sorted((w for w in by_frame.get(f, []) if line[w[0]] == lid), key=lambda w: w[1][0])))

        def box_of(lid: str, f: int):
            boxes = [b for w, b, _ in by_frame.get(f, []) if line[w] == lid]
            x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
            return (x0, y0, max(b[0] + b[2] for b in boxes) - x0, max(b[1] + b[3] for b in boxes) - y0)

        def handover(la: str | None, lb: str | None) -> bool:
            if not la or not lb or max(life[la]) >= min(life[lb]):
                return False
            fa, fb = max(life[la]), min(life[lb])
            ta, tb = text_of(la, fa), text_of(lb, fb)
            return bool(ta and tb and SequenceMatcher(None, ta, tb).ratio() >= SIMILAR) or tp._same_place_v1(box_of(la, fa), box_of(lb, fb))

        for m in wrong:
            a, b = m["via"]
            ra, rb = readings[a][-1], readings[b][0]
            la, lb = labels[a]["line"], labels[b]["line"]
            if (ha := line_of(ra)) is not None and ha == line_of(rb):
                why = "readings-agree"
            elif handover(la, lb):
                why = "annotation-handover"
            else:
                why = "unexplained"
            tally[(m["kind"], why)] += 1
            rows.append({"video": v["video"], "kind": m["kind"], "via": [a, b], "why": why, "verdict": m["verdict"],
                         "texts": [ra["text"], rb["text"]], "frames": [ra["f"], rb["f"]], "shares": [labels[a]["share"], labels[b]["share"]]})
    out = {"setting": chosen["setting"], "counts": {f"{k} | {w}": n for (k, w), n in sorted(tally.items())}, "merges": rows}
    write(where / "dstext-diagnosis.json", out)
    for key_, n in out["counts"].items():
        print(f"   {key_}: {n}")
    return out


# ---------- synthetic capture ----------


def capture_synthetic() -> None:
    for clip in TEXT_CLIPS:
        dest = DATA / "synthetic" / clip
        if not (dest / "run.json").exists():
            print(clip, tp.capture_video(SYNTH / clip / "clip.mp4", dest), flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("command", choices=["capture-synthetic", "evidence", "sweep", "table", "diagnose", "rows"])
    cli.add_argument("rest", nargs="*")
    cli.add_argument("--without", nargs="*", default=[], help="evidence kinds left out (records go to stage3/without-<kinds>/)")
    args = cli.parse_args()
    if args.without:
        WITHOUT = tuple(args.without)
        OUT = OUT / f"without-{'-'.join(WITHOUT)}"
    if args.command == "capture-synthetic":
        capture_synthetic()
    elif args.command == "evidence":
        run_evidence(args.rest[0], args.rest[1:])
    elif args.command == "sweep":
        sweep(out=OUT / "sweep")
    elif args.command == "rows":
        rows()
    elif args.command == "diagnose":
        diagnose(OUT / "chosen")
    else:
        table(" ".join(args.rest))
