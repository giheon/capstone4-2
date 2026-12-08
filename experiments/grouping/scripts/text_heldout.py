"""Stage 3 held-out: the one frozen combination, run once on the 43 held-out DSText videos (plan §8.1-5, §9.3).

  freeze  write stage3/heldout/frozen.json: the combination the calibration choice rule picked
          (review/calibration/score.json) and the code and weights it runs with (sha256), before any held-out
          evidence exists; refuses to overwrite
  merges  evidence and merges on every held-out video with the frozen combination; no truth is read (the loader has
          none); counts the merges against the pass bar (§9.3-1: with no wrong merge, 100 are needed)
  build   blind review sheets as judging.md: every merge, decoys (a third, pairs considered and not joined), duplicates
          (5 %, A and B swapped), random numbers; data/.../stage3/review/heldout
  open    the held-out line truth (text_public label), once, after the merges and the sheets are fixed; refuses a
          second time (stage3/heldout/opened.json)
  score   the judges' verdicts unblinded: wrong merges (evidence wrong / landed on a wrong group), observed rate and
          95 % upper bound (binomial and per-video resampled, the larger), resolution (§9.3-6), the verdict
          pass / fail / 판정 불가

    uv run --with kornia==0.9.2 python -I experiments/grouping/scripts/text_heldout.py freeze|merges|build|open|score
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import sys
import time
from collections import Counter
from importlib import metadata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import metrics  # noqa: E402
import text_components as tc  # noqa: E402
import text_lines as tl  # noqa: E402
import text_public as tp  # noqa: E402
import text_review as tr  # noqa: E402
from privframe.core.video.analysis.text_plate import lines  # noqa: E402

OUT = tl.OUT / "heldout"
DATA = tl.DATA / "heldout"
REVIEW = tr.REVIEW / "heldout"
FROZEN = OUT / "frozen.json"
OPENED = OUT / "opened.json"
SEED = 20261208
DEFINING = [  # what decides the merges, and the pass bar: no step runs if one of these changed after the freeze
    "backend/src/privframe/core/video/analysis/text_plate/lines.py",
    "backend/src/privframe/core/video/registration.py",
    "experiments/grouping/scripts/text_lines.py",
    "experiments/grouping/scripts/text_components.py",
    "experiments/grouping/scripts/metrics.py",
]
RECORDED = ["experiments/grouping/scripts/text_review.py", "experiments/grouping/scripts/text_heldout.py"]  # sheets, scoring
WEIGHTS = ["aliked-n16.pth", "aliked_lightglue_v0-1_arxiv-pth"]  # what kornia loaded (torch hub cache)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _version(package: str) -> str | None:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return None


def held_out() -> list[str]:
    return tl.read(tp.DATA / "split.json")["held_out"]


def frozen() -> dict:
    if not FROZEN.exists():
        raise SystemExit("freeze first")
    return tl.read(FROZEN)


def freeze() -> None:
    if FROZEN.exists():
        raise SystemExit(f"{FROZEN} exists: the combination is frozen once")
    score = tl.read(tl.OUT / "review" / "calibration" / "score.json")["by_candidate"]
    chosen = {c: r["chosen"] for c, r in score.items() if r["chosen"]}
    if len(chosen) != 1:
        raise SystemExit(f"the choice rule must leave exactly one candidate with a chosen setting: {chosen}")
    (candidate, setting), = chosen.items()
    _, floor, _, moved = setting.split()
    hub = Path.home() / ".cache/torch/hub/checkpoints"
    tl.write(FROZEN, {
        "frozen_at": time.strftime("%Y-%m-%d %H:%M:%S"), "candidate": candidate, "floor": float(floor), "moved": float(moved),
        "without": list(tl.WITHOUT), "follow": lines.FOLLOW, "lines_version": lines.VERSION,
        "calibration": score[candidate]["settings"][setting], "safe_settings": score[candidate]["safe"],
        "others_chosen": {c: r["chosen"] for c, r in score.items()},
        "packages": {p: _version(p) for p in ("kornia", "torch", "opencv-python", "opencv-python-headless", "rapidocr")},
        "code_sha256": {p: sha(tl.ROOT / p) for p in DEFINING}, "recorded_sha256": {p: sha(tl.ROOT / p) for p in RECORDED},
        "weights_sha256": {w: sha(hub / w) for w in WEIGHTS},
    })  # fmt: skip
    print(json.dumps(tl.read(FROZEN), ensure_ascii=False, indent=1))


def settings(f: dict) -> list[tuple[float, float]]:
    """The frozen setting first, then the rest of its 3x3 block (judging.md §1: held-out judges the merges of the
    frozen combination and its ±20 % settings; plan §9.3-3: the bar must hold when the numbers are shaken by 20 %)."""
    floors, natural = tr.grid(f["candidate"])
    tl.FLOORS = floors
    near = tl.block(f["floor"], f["moved"], natural) or []
    return [(f["floor"], f["moved"])] + [s for s in near if s != (f["floor"], f["moved"])]


def check_code() -> dict:
    """Refuse to run on code or weights other than the frozen ones."""
    f = frozen()
    changed = [p for p, h in f["code_sha256"].items() if sha(tl.ROOT / p) != h]
    if changed:
        raise SystemExit(f"code changed since the freeze: {changed}")
    return f


def merges() -> None:
    f = check_code()
    tl.WITHOUT = tuple(f["without"])
    tc.install_band(f["candidate"])
    block = settings(f)
    per_video, counts, considered, union = {}, Counter(), 0, set()
    tick = time.perf_counter()
    for name in held_out():
        path = DATA / f["candidate"] / f"{name}.json"
        if not path.exists():
            video = tl._captured("dstext", name, tp.CAPTURE / name, {}, {})  # no truth: nothing is read but the capture
            tl.write(path, tl.evidence(video))
        row = tl.read(path)
        for s in block:
            done = tl.decide(row, *s)
            counts[tl.key(*s)] += len(done["merges"])
            union |= {tr.pair_key(name, *m.via) for m in done["merges"]}
            if s == block[0]:
                per_video[name] = [{"a": m.via[0], "b": m.via[1]} for m in done["merges"]]
        considered += sum(k["kind"] not in tl.WITHOUT for k in row["links"])
        print(name, "merges", len(per_video[name]), flush=True)
    total = counts[tl.key(*block[0])]
    could_pass = metrics.binomial_upper(0, total) <= 0.03
    tl.write(OUT / "merges.json", {"setting": tl.key(*block[0]), "merges": total, "videos_with_merges": sum(bool(v) for v in per_video.values()),
                                    "block": dict(counts), "to_judge": len(union), "considered_pairs": considered,
                                    "binomial_upper_if_none_wrong": round(metrics.binomial_upper(0, total), 4), "could_pass": could_pass,
                                    "seconds": round(time.perf_counter() - tick, 1), "by_video": per_video})  # fmt: skip
    print("merges", total, "block", dict(counts), "to judge", len(union), "upper95 if none wrong", round(metrics.binomial_upper(0, total), 4), "could pass", could_pass)


def build() -> None:
    f = check_code()
    tl.WITHOUT = tuple(f["without"])
    if (REVIEW / "key.json").exists():
        raise SystemExit("the held-out sheets are built once")
    pool, merged = [], []
    block = settings(f)
    for name in held_out():
        row = tl.read(DATA / f["candidate"] / f"{name}.json")
        ids = [x["id"] for x in row["fragments"]]
        joined = {tr.pair_key(name, *m.via) for s in block for m in tl.decide(row, *s)["merges"]}
        merged += sorted(joined)
        for k in row["links"]:
            key = tr.pair_key(name, ids[k["a"]], ids[k["b"]])
            if k["kind"] not in tl.WITHOUT and key not in joined:
                pool.append(key)
    pool = sorted(set(pool))
    rng = random.Random(SEED)
    items = [dict(zip(("video", "a", "b"), k.split("|")), role="merge", swap=False) for k in merged]
    items += [dict(zip(("video", "a", "b"), k.split("|")), role="decoy", swap=False) for k in rng.sample(pool, min(len(pool), len(merged) // 3))]
    items += [dict(m, role="duplicate", swap=True) for m in rng.sample(items[: len(merged)], math.ceil(0.05 * len(merged)))]
    for item, number in zip(items, rng.sample(range(1000, 10000), len(items))):
        item["number"] = number
    index = tr.render(items, REVIEW / "sheets")
    tl.write(REVIEW / "key.json", {"frozen": f, "items": items})
    tl.write(REVIEW / "sheets" / "index.json", index)
    print("merges", len(merged), "decoys", sum(i["role"] == "decoy" for i in items), "duplicates", sum(i["role"] == "duplicate" for i in items), "sheets", len(index))


def open_truth() -> None:
    check_code()
    if OPENED.exists():
        raise SystemExit(f"the held-out truth was opened already: {tl.read(OPENED)}")
    if not (REVIEW / "key.json").exists():
        raise SystemExit("build the sheets before the truth is opened")
    tl.write(OPENED, {"opened_at": time.strftime("%Y-%m-%d %H:%M:%S"), "videos": held_out()})
    tp.label(held_out(), held_out_once=True)


def score() -> None:
    f = check_code()
    tl.WITHOUT = tuple(f["without"])
    key = tl.read(REVIEW / "key.json")["items"]
    items = {i["number"]: i for i in key}
    said = tr.verdicts("heldout")
    missing = {j: [n for n in items if n not in said[j]] for j in tr.JUDGES}
    if any(missing.values()):
        raise SystemExit(f"verdicts missing: { {j: len(m) for j, m in missing.items()} }")
    eye = {tr.pair_key(i["video"], i["a"], i["b"]): all(said[j][n] in tr.SAME for j in tr.JUDGES) for n, i in items.items() if i["role"] == "merge"}
    numbers = [n for n, i in items.items() if i["role"] == "merge"]
    twin = {tr.pair_key(i["video"], i["a"], i["b"]): n for n, i in items.items() if i["role"] == "merge"}
    agreement = {
        "kappa_4": tr.kappa([(said["A"][n], said["B"][n]) for n in numbers]),
        "kappa_same": tr.kappa([(said["A"][n] in tr.SAME, said["B"][n] in tr.SAME) for n in numbers]),
        "per_judge": {j: dict(Counter(said[j][n] for n in numbers)) for j in tr.JUDGES},
        "decoys": {j: dict(Counter(said[j][n] for n, i in items.items() if i["role"] == "decoy")) for j in tr.JUDGES},
        "duplicates_same_call": {j: sum((said[j][n] in tr.SAME) == (said[j][twin[tr.pair_key(i["video"], i["a"], i["b"])]] in tr.SAME)
                                         for n, i in items.items() if i["role"] == "duplicate") for j in tr.JUDGES},
        "duplicates": sum(i["role"] == "duplicate" for i in items.values()),
    }  # fmt: skip
    opened = OPENED.exists()
    tallies = {tl.key(*s): _tally(f, s, eye, opened) for s in settings(f)}
    main = tallies[tl.key(f["floor"], f["moved"])]
    shaken_hold = all(t["verdict"] == "통과" for t in tallies.values()) if main["verdict"] == "통과" else None  # §9.3-3
    resolution = main["resolution"]
    out = {"frozen": {k: f[k] for k in ("candidate", "floor", "moved", "frozen_at")}, **{k: main[k] for k in ("merges", "wrong", "observed", "upper95", "verdict")},
           "resolution": resolution, "shaken_hold": shaken_hold,
           "default_possible": bool(main["verdict"] == "통과" and shaken_hold and resolution is not None and resolution >= 0.10),
           "block": {k: {x: t[x] for x in ("merges", "wrong", "observed", "upper95", "verdict", "resolution")} for k, t in tallies.items()},
           "wrong_merges": main["wrong_rows"], "per_video": main["per_video"], "agreement": agreement}  # fmt: skip
    tl.write(OUT / "score.json", out)
    print(json.dumps({k: out[k] for k in ("merges", "wrong", "observed", "upper95", "verdict", "resolution", "shaken_hold", "default_possible", "block", "agreement")},
                     ensure_ascii=False, indent=1))


def _tally(f: dict, setting: tuple[float, float], eye: dict[str, bool], opened: bool) -> dict:
    c: Counter = Counter()
    per_video: dict[str, list[int]] = {}
    wrong_rows = []
    for name in held_out():
        row = tl.read(DATA / f["candidate"] / f"{name}.json")
        done = tl.decide(row, *setting)
        bad: set[frozenset] = set()
        for m in done["merges"]:
            right = eye[tr.pair_key(name, *m.via)]
            landed = m.a in bad or m.b in bad
            wrong = (not right) or landed
            c["wrong_evidence" if not right else ("wrong_landed" if landed else "right")] += 1
            if wrong:
                bad.add(m.a | m.b)
                wrong_rows.append({"video": name, "a": m.via[0], "b": m.via[1], "evidence_wrong": not right})
            v = per_video.setdefault(name, [0, 0])
            v[0] += wrong
            v[1] += 1
        if opened:
            truth = tl.read(tp.CAPTURE / name / "truth.json")["fragments"]
            target = {x.id: (truth.get(x.id) or {}).get("target") for x in done["fragments"]}
            res = metrics.resolution([frozenset([x.id]) for x in done["fragments"]], done["groups"], target)
            c["resolved"] += res["resolved"]
            c["split_targets"] += res["split_before"]
    merges = sum(v[1] for v in per_video.values())
    wrong = c["wrong_evidence"] + c["wrong_landed"]
    upper = max(metrics.binomial_upper(wrong, merges), metrics.resampled_upper({k: tuple(v) for k, v in per_video.items()})) if merges else 1.0
    observed = wrong / merges if merges else None
    verdict = "불통과" if observed is not None and observed > 0.01 else ("통과" if upper <= 0.03 else "판정 불가")
    return {"merges": merges, "counts": dict(c), "wrong": wrong, "observed": round(observed, 4) if observed is not None else None, "upper95": round(upper, 4),
            "verdict": verdict, "resolution": round(c["resolved"] / c["split_targets"], 4) if opened and c["split_targets"] else None,
            "resolved": c["resolved"], "split_targets": c["split_targets"], "wrong_rows": wrong_rows, "per_video": per_video}  # fmt: skip


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("command", choices=["freeze", "merges", "build", "open", "score"])
    args = cli.parse_args()
    {"freeze": freeze, "merges": merges, "build": build, "open": open_truth, "score": score}[args.command]()
