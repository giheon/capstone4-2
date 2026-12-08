"""Experiment B (stage1/README.md): the person-VLM calls of the three arms and their judging.

    stage1.py calls [--only KEY ...] [--workers 4]   28 groups × B0 · B1 · B3 × 3 runs, pinned to CoreWeave (fp8),
                                                      seeded order, resumable; writes DATA/stage1/calls.json
    stage1.py items                                   judge items: the main groups' descriptions + stage1/decoys.json
    stage1.py judge JUDGE [--workers 4]               one judge over the items (PROMPT_V2, truth-v2)
    stage1.py third                                   Opus 5.5 on the items whose two judges differ on 3-way "who"

Every paid call goes to the spend ledger; everything stops at the ledger cap (default $14.25 = stage 0 $3.25 + B $11).
Call key: VIDEO/person-N/ARM/RUN. Evidence: DATA/stage1/calls/VIDEO/ARM/runN/person/person-N/<uuid>/.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

from common import ARMS, DATA, StoredCase, dump, read  # noqa: E402
from judge import JUDGE_B, JUDGE_V2, SEED, TRUTH, run, stored_descriptions  # noqa: E402
from run import call, pinned, spent  # noqa: E402

OUT = DATA / "stage1"
CALLS = OUT / "calls.json"
TAG = "coreweave/fp8"
RUNS = (1, 2, 3)
CAP = 14.25
PAIR = ("claude-sonnet-5-5", "gpt-5.4")
THIRD = "claude-opus-5-5"


def jobs() -> list[tuple[str, str, str, str, int]]:
    population = read(DATA / "stage0" / "population.json")
    out = [(r["video"], r["case"], r["person"], arm, n) for r in population for arm in ARMS for n in RUNS]
    random.Random(SEED).shuffle(out)
    return out


def key_of(video: str, person: str, arm: str, n: int) -> str:
    return f"{video}/{person}/{arm}/{n}"


def providers(path: Path) -> list[str | None]:
    """The provider named in each raw response of a call (None when the response body is not JSON)."""
    out = []
    for response in sorted(path.glob("response-*.json")):
        try:
            out.append(json.loads(read(response)["text"]).get("provider"))
        except (json.JSONDecodeError, KeyError, TypeError):
            out.append(None)
    return out


def run_calls(only: set[str] | None, workers: int, cap: float) -> dict[str, Any]:
    index = read(CALLS) if CALLS.exists() else {}
    todo = [j for j in jobs() if key_of(j[0], j[2], j[3], j[4]) not in index
            and (only is None or key_of(j[0], j[2], j[3], j[4]) in only)]
    lock = threading.Lock()
    stop = threading.Event()
    errors: list[str] = []

    def one(job: tuple[str, str, str, str, int]) -> None:
        video, case_id, person, arm, n = job
        key = key_of(video, person, arm, n)
        if stop.is_set():
            return
        try:
            case = StoredCase(case_id)
            result = call(case, person, arm, TAG, OUT / "calls" / video / arm / f"run{n}", label=f"B:{key}",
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
            print(f"[{len(index)}/{len(jobs())}] {key} {row['status']} attempts={row['attempts']} "
                  f"${row['usd']:.4f} {row['seconds']}s {row['providers']}", flush=True)

    OUT.mkdir(parents=True, exist_ok=True)
    with pinned(TAG), ThreadPoolExecutor(max_workers=max(1, workers)) as pool:  # pinned once for every thread
        list(pool.map(one, todo))
    if errors:
        print(f"{len(errors)} errors: {errors[:8]}")
    return index


def build_items() -> dict[str, Any]:
    """B's descriptions of the main groups (failures have nothing to judge) and the new decoys, shuffled."""
    truth = read(TRUTH / "truth-v2.json")
    index = read(CALLS)
    items = []
    for key, c in index.items():
        group = f"{c['video']}/{c['person']}"
        if truth[group].get("excluded") or c["status"] != "ok":
            continue
        answer = read(DATA / c["path"] / "result.json")["result"]
        items.append({"id": f"b:{key}", "group": group, "decoy": False, "answer": answer})
    manual = read(JUDGE_V2 / "manual.json")
    used = {(d["group"], d["donor"]) for d in read(JUDGE_V2 / "decoys.json")["decoys"]}
    by_id = {f"{d['case']}/{d['person']}": d for d in stored_descriptions()}
    for d in read(OUT / "decoys.json")["decoys"]:
        donor = by_id[d["donor"]]
        assert manual[d["donor"]]["who"] == "target", d  # a donor must describe its own group's person
        assert (d["group"], d["donor"]) not in used, d  # not a pairing of the v2 validation
        assert truth[f"{donor['video']}/{donor['person']}"]["identity"] != truth[d["group"]]["identity"], d
        items.append({"id": f"decoy:{d['group']}<-{d['donor']}", "group": d["group"],
                      "source": f"{donor['video']}/{donor['person']}", "decoy": True, "difficulty": d["difficulty"],
                      "answer": donor["answer"]})
    random.Random(SEED).shuffle(items)
    for i, it in enumerate(items, 1):
        it["n"] = i
    return {"seed": SEED, "items": items}


def three(who: str | None) -> str | None:
    return "misassigned" if who in {"other", "mixed"} else who


def disagreements() -> set[str]:
    a, b = (read(JUDGE_B / f"{j}.json") for j in PAIR)
    items = read(JUDGE_B / "items.json")["items"]
    return {it["id"] for it in items if not it["decoy"] and it["id"] in a and it["id"] in b
            and three(a[it["id"]]["who"]) != three(b[it["id"]]["who"])}


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("calls")
    c.add_argument("--only", nargs="*")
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
    if args.cmd == "calls":
        index = run_calls(set(args.only) if args.only else None, args.workers, args.cap)
        print(len(index), "calls recorded", f"ledger ${spent():.4f}")
    elif args.cmd == "items":
        JUDGE_B.mkdir(parents=True, exist_ok=True)
        built = build_items()
        (JUDGE_B / "items.json").write_text(dump(built), encoding="utf-8")
        print(len(built["items"]), "items,", sum(i["decoy"] for i in built["items"]), "decoys")
    elif args.cmd == "judge":
        done = run(args.judge, None, args.cap, "b", args.workers)
        print(args.judge, len(done), "verdicts", f"ledger ${spent():.4f}")
    else:
        ids = disagreements()
        done = run(THIRD, ids, args.cap, "b", args.workers) if ids else {}
        print(THIRD, len(ids), "disagreements,", sum(i in done for i in ids), "judged", f"ledger ${spent():.4f}")


if __name__ == "__main__":
    main()
