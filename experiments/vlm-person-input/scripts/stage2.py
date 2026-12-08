"""Experiment A (stage2/README.md): one resolution factor at a time on top of B3, and its judging.

    stage2.py inputs                                   builds every arm's images (free): which groups each factor changes,
                                                       and A0 against the images B3 sent in experiment B (must be identical)
    stage2.py calls [--arms A0 A-up ...] [--workers 4] main groups × arms × 3 runs where the input differs from A0,
                                                       pinned to CoreWeave (fp8), seeded order, resumable
    stage2.py items                                    judge items: A's descriptions + experiment B's 22 decoys
    stage2.py judge JUDGE [--workers 4]                one judge over the items (PROMPT_V2, truth-v2)
    stage2.py third                                    Opus 5.5 on the items whose two judges differ on 3-way "who"

Every paid call goes to the spend ledger; everything stops at the ledger cap ($20.5 = $10.37 before A + $10).
Call key: VIDEO/person-N/ARM/RUN. Evidence: DATA/stage2/calls/VIDEO/ARM/runN/person/person-N/<uuid>/.
"""
from __future__ import annotations

import argparse
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

from common import DATA, StoredCase, a_images, dump, read, sha  # noqa: E402
from judge import JUDGE_A, JUDGE_V2, SEED, TRUTH, run, stored_descriptions  # noqa: E402
from run import call, pinned, spent  # noqa: E402
from stage1 import CALLS as B_CALLS  # noqa: E402
from stage1 import OUT as B_OUT  # noqa: E402
from stage1 import PAIR, TAG, THIRD, providers, three  # noqa: E402

OUT = DATA / "stage2"
CALLS = OUT / "calls.json"
INPUTS = OUT / "inputs.json"
RUNS = (1, 2, 3)
CAP = 20.5
ARMS = ("A0", "A-up", "A-cap", "A-q95")


def main_groups() -> list[dict[str, Any]]:
    truth = read(TRUTH / "truth-v2.json")
    return [r for r in read(DATA / "stage0" / "population.json") if not truth[f"{r['video']}/{r['person']}"].get("excluded")]


def build_inputs(arms: tuple[str, ...]) -> dict[str, Any]:
    """Each group's images per arm: sha256 and sent size; `changed` = differs from A0 byte for byte.
    A0 must equal what B3 sent in experiment B (stage2/README.md §2.2)."""
    import cv2
    import numpy as np

    b_calls = read(B_CALLS)
    cases: dict[str, StoredCase] = {}
    out: dict[str, Any] = {}
    for r in main_groups():
        group = f"{r['video']}/{r['person']}"
        case = cases.setdefault(r["case"], StoredCase(r["case"]))
        plan = case.plan(r["person"])
        row: dict[str, Any] = {}
        for arm in ("A0", *[a for a in arms if a != "A0"]):
            _, jpegs = a_images(case, plan, arm)
            sizes = []
            for j in jpegs:
                image = cv2.imdecode(np.frombuffer(j, np.uint8), cv2.IMREAD_COLOR)
                sizes.append([int(image.shape[1]), int(image.shape[0])])
            shas = [sha(j) for j in jpegs]
            row[arm] = {"sha256": shas, "sizes": sizes, "bytes": [len(j) for j in jpegs], "changed": shas != row.get("A0", {}).get("sha256", shas)}
        b3 = read(DATA / b_calls[f"{group}/B3/1"]["path"] / "input.json")["images"]
        row["A0"]["same_as_b3"] = [i["sha256"] for i in b3] == row["A0"]["sha256"]
        out[group] = row
    return out


def jobs(arms: tuple[str, ...]) -> list[tuple[str, str, str, str, int]]:
    inputs = read(INPUTS)
    out = [(r["video"], r["case"], r["person"], arm, n) for r in main_groups() for arm in arms
           if arm == "A0" or inputs[f"{r['video']}/{r['person']}"][arm]["changed"] for n in RUNS]
    random.Random(SEED).shuffle(out)
    return out


def key_of(video: str, person: str, arm: str, n: int) -> str:
    return f"{video}/{person}/{arm}/{n}"


def run_calls(arms: tuple[str, ...], workers: int, cap: float) -> dict[str, Any]:
    index = read(CALLS) if CALLS.exists() else {}
    all_jobs = jobs(arms)
    todo = [j for j in all_jobs if key_of(j[0], j[2], j[3], j[4]) not in index]
    lock = threading.Lock()
    stop = threading.Event()
    errors: list[str] = []

    def one(job: tuple[str, str, str, str, int]) -> None:
        video, case_id, person, arm, n = job
        key = key_of(video, person, arm, n)
        if stop.is_set():
            return
        try:
            result = call(StoredCase(case_id), person, arm, TAG, OUT / "calls" / video / arm / f"run{n}", label=f"A:{key}",
                          approved=True, cap_usd=cap, pin=False)
        except SystemExit as exit_:  # the ledger cap
            stop.set()
            errors.append(str(exit_))
            return
        except Exception as error:  # noqa: BLE001 — not recorded; a rerun picks it up
            errors.append(f"{key}: {type(error).__name__}: {str(error)[:120]}")
            return
        attempts = result["attempts"]
        row = {"video": video, "case": case_id, "person": person, "arm": arm, "run": n, "status": result["status"],
               "path": str(result["path"].relative_to(DATA)), "attempts": len(attempts),
               "first_ok": bool(attempts) and attempts[0].get("status") == "accepted",
               "finishes": [a.get("finish") for a in attempts], "usd": round(result["usd"], 6),
               "seconds": round(result["seconds"], 1), "providers": providers(result["path"]),
               "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        with lock:
            index[key] = row
            CALLS.write_text(dump(dict(sorted(index.items()))), encoding="utf-8")
            print(f"[{len(index)}] {key} {row['status']} attempts={row['attempts']} "
                  f"${row['usd']:.4f} {row['seconds']}s {row['providers']}", flush=True)

    OUT.mkdir(parents=True, exist_ok=True)
    print(f"{len(todo)} of {len(all_jobs)} calls to make, ledger ${spent():.4f}, cap ${cap}", flush=True)
    with pinned(TAG), ThreadPoolExecutor(max_workers=max(1, workers)) as pool:  # pinned once for every thread
        list(pool.map(one, todo))
    if errors:
        print(f"{len(errors)} errors: {errors[:8]}")
    return index


def build_items() -> dict[str, Any]:
    """A's descriptions (failures have nothing to judge) and experiment B's 22 hand-picked decoys, shuffled."""
    truth = read(TRUTH / "truth-v2.json")
    items = []
    for key, c in read(CALLS).items():
        group = f"{c['video']}/{c['person']}"
        if truth[group].get("excluded") or c["status"] != "ok":
            continue
        items.append({"id": f"a:{key}", "group": group, "decoy": False, "answer": read(DATA / c["path"] / "result.json")["result"]})
    manual = read(JUDGE_V2 / "manual.json")
    by_id = {f"{d['case']}/{d['person']}": d for d in stored_descriptions()}
    for d in read(B_OUT / "decoys.json")["decoys"]:
        donor = by_id[d["donor"]]
        assert manual[d["donor"]]["who"] == "target", d
        assert truth[f"{donor['video']}/{donor['person']}"]["identity"] != truth[d["group"]]["identity"], d
        items.append({"id": f"decoy:{d['group']}<-{d['donor']}", "group": d["group"],
                      "source": f"{donor['video']}/{donor['person']}", "decoy": True, "difficulty": d["difficulty"],
                      "answer": donor["answer"]})
    random.Random(SEED).shuffle(items)
    for i, it in enumerate(items, 1):
        it["n"] = i
    return {"seed": SEED, "items": items}


def disagreements() -> set[str]:
    a, b = (read(JUDGE_A / f"{j}.json") for j in PAIR)
    items = read(JUDGE_A / "items.json")["items"]
    return {it["id"] for it in items if not it["decoy"] and it["id"] in a and it["id"] in b
            and three(a[it["id"]]["who"]) != three(b[it["id"]]["who"])}


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("inputs")
    i.add_argument("--arms", nargs="+", default=list(ARMS))
    c = sub.add_parser("calls")
    c.add_argument("--arms", nargs="+", default=list(ARMS))
    c.add_argument("--workers", type=int, default=4)
    c.add_argument("--cap", type=float, default=CAP)
    sub.add_parser("items")
    j = sub.add_parser("judge")
    j.add_argument("judge", choices=[*PAIR, THIRD])
    j.add_argument("--workers", type=int, default=4)
    j.add_argument("--cap", type=float, default=CAP)
    t = sub.add_parser("third")
    t.add_argument("--workers", type=int, default=4)
    t.add_argument("--cap", type=float, default=CAP)
    args = parser.parse_args()
    if args.cmd == "inputs":
        OUT.mkdir(parents=True, exist_ok=True)
        previous = read(INPUTS) if INPUTS.exists() else {}
        built = build_inputs(tuple(args.arms))
        merged = {g: {**previous.get(g, {}), **row} for g, row in built.items()}
        INPUTS.write_text(dump(merged), encoding="utf-8")
        for arm in args.arms:
            print(arm, "changes", sum(row[arm]["changed"] for row in built.values()), "of", len(built), "groups")
        print("A0 identical to B3:", sum(row["A0"]["same_as_b3"] for row in built.values()), "of", len(built))
    elif args.cmd == "calls":
        index = run_calls(tuple(args.arms), args.workers, args.cap)
        print(len(index), "calls recorded", f"ledger ${spent():.4f}")
    elif args.cmd == "items":
        JUDGE_A.mkdir(parents=True, exist_ok=True)
        built = build_items()
        (JUDGE_A / "items.json").write_text(dump(built), encoding="utf-8")
        print(len(built["items"]), "items,", sum(i["decoy"] for i in built["items"]), "decoys")
    elif args.cmd == "judge":
        done = run(args.judge, None, args.cap, "a", args.workers)
        print(args.judge, len(done), "verdicts", f"ledger ${spent():.4f}")
    else:
        ids = disagreements()
        done = run(THIRD, ids, args.cap, "a", args.workers) if ids else {}
        print(THIRD, len(ids), "disagreements,", sum(i in done for i in ids), "judged", f"ledger ${spent():.4f}")


if __name__ == "__main__":
    main()
