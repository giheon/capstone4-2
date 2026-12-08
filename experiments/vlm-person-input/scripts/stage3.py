"""Confirmation stage (stage3/README.md): B3 against B0 on S02 · S05, the videos not used to choose the arm.

    base.py --confirmation S02 S05                 the base observations (DATA/stage3/bases.json)
    truth.py population|views|draft --confirmation the truth material (DATA/stage3/population.json, truth/)
    stage3.py check                                the tool's B0 images and prompt = what the service sent in the bases
    stage3.py calls [--workers 4]                  main groups × {B0, B3} × 3 runs, pinned to CoreWeave (fp8), seeded order
    stage3.py items                                judge items: the calls' descriptions, experiment B's 22 decoys and the
                                                   same-video decoys of DATA/stage3/decoys.json (donors checked by me in
                                                   DATA/stage3/manual.json)
    stage3.py judge JUDGE [--workers 4]            one judge over the items (PROMPT_V2; S02 · S05 read stage 3's truth)
    stage3.py third                                Opus 5.5 on the items whose two judges differ on 3-way "who"

Every paid call goes to the spend ledger; everything stops at the ledger cap ($21.5 = $17.23 before stage 3 + $4.3).
Call key: VIDEO/person-N/ARM/RUN. Evidence: DATA/stage3/calls/VIDEO/ARM/runN/person/person-N/<uuid>/.
The calls use the service's current answer parser, as experiments B and A did (stage3/README.md §2).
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

from common import CONFIRMATION, DATA, StoredCase, arm_images, arm_prompt, dump, prompt_hashes, read, sha  # noqa: E402
from judge import JUDGE_C, JUDGE_V2, SEED, run, stored_descriptions, version_truth  # noqa: E402
from run import call, pinned, spent  # noqa: E402
from stage1 import OUT as B_OUT  # noqa: E402
from stage1 import PAIR, TAG, THIRD, providers, three  # noqa: E402

from privframe.core.video.analysis.person.prompts import PERSON_PROMPT_V2  # noqa: E402
from privframe.core.video.vlm import linked as vlm_v2  # noqa: E402

OUT = DATA / "stage3"
CALLS = OUT / "calls.json"
C_TRUTH = OUT / "truth"
RUNS = (1, 2, 3)
CAP = 21.5
ARMS = ("B0", "B3")
B3_PROMPT = "a732790fd14b"  # the hash B and A used


def bases() -> dict[str, str]:
    out = {video: row["case"] for video, row in read(OUT / "bases.json").items() if row.get("case")}
    assert set(out) <= set(CONFIRMATION), out
    return out


def main_groups() -> list[dict[str, Any]]:
    truth = read(C_TRUTH / "truth.json")
    return [r for r in read(OUT / "population.json") if not truth[f"{r['video']}/{r['person']}"].get("excluded")]


def check() -> dict[str, Any]:
    """Byte identity of the tool's B0 images with the base's stored request, and the arm prompts' hashes."""
    hashes = prompt_hashes()
    out: dict[str, Any] = {"prompt_hashes": hashes, "b3_prompt_as_in_b_and_a": hashes["B3"] == B3_PROMPT,
                           "b0_prompt_is_service": arm_prompt("B0") == PERSON_PROMPT_V2, "cases": {}}
    for video, case_id in bases().items():
        case = StoredCase(case_id)
        rows = {}
        for pid in case.described():
            old = read(case.stored_call(pid) / "input.json")
            plan = case.plan(pid)
            _, jpegs = arm_images(case, plan, "B0")
            prompt = PERSON_PROMPT_V2 + "\n\n[이번 입력의 이미지 순서 및 관찰 자료]\n" + vlm_v2.canonical(dict(target_id=pid, images=plan))
            rows[pid] = {"images": len(jpegs), "stored": len(old["images"]),
                         "identical": len(jpegs) == len(old["images"]) and all(sha(j) == f["sha256"] for j, f in zip(jpegs, old["images"], strict=False)),
                         "prompt_identical": prompt == old["prompt"]}
        out["cases"][video] = {"case": case_id, "persons": rows}
    out["all"] = (out["b3_prompt_as_in_b_and_a"] and out["b0_prompt_is_service"]
                  and all(r["identical"] and r["prompt_identical"] for c in out["cases"].values() for r in c["persons"].values()))
    return out


def jobs() -> list[tuple[str, str, str, str, int]]:
    out = [(r["video"], r["case"], r["person"], arm, n) for r in main_groups() for arm in ARMS for n in RUNS]
    random.Random(SEED).shuffle(out)
    return out


def key_of(video: str, person: str, arm: str, n: int) -> str:
    return f"{video}/{person}/{arm}/{n}"


def run_calls(workers: int, cap: float) -> dict[str, Any]:
    index = read(CALLS) if CALLS.exists() else {}
    all_jobs = jobs()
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
            result = call(StoredCase(case_id), person, arm, TAG, OUT / "calls" / video / arm / f"run{n}", label=f"C:{key}",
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
            print(f"[{len(index)}/{len(all_jobs)}] {key} {row['status']} attempts={row['attempts']} "
                  f"${row['usd']:.4f} {row['seconds']}s {row['providers']}", flush=True)

    OUT.mkdir(parents=True, exist_ok=True)
    print(f"{len(todo)} of {len(all_jobs)} calls to make, ledger ${spent():.4f}, cap ${cap}", flush=True)
    with pinned(TAG), ThreadPoolExecutor(max_workers=max(1, workers)) as pool:  # pinned once for every thread
        list(pool.map(one, todo))
    if errors:
        print(f"{len(errors)} errors: {errors[:8]}")
    return index


def base_descriptions() -> dict[str, dict[str, Any]]:
    """group → the description the service wrote in the base observation (unpinned provider), if any."""
    out = {}
    for video, case_id in bases().items():
        case = StoredCase(case_id)
        for pid in case.described():
            path = case.stored_call(pid) / "result.json"
            result = read(path) if path.exists() else {}
            if result.get("status") == "ok":
                out[f"{video}/{pid}"] = result["result"]
    return out


def build_items() -> dict[str, Any]:
    """The calls' descriptions (failures have nothing to judge), experiment B's 22 decoys and the same-video decoys."""
    truth = version_truth("c")
    items = []
    for key, c in read(CALLS).items():
        group = f"{c['video']}/{c['person']}"
        if truth[group].get("excluded") or c["status"] != "ok":
            continue
        items.append({"id": f"c:{key}", "group": group, "decoy": False, "answer": read(DATA / c["path"] / "result.json")["result"]})
    manual_b = read(JUDGE_V2 / "manual.json")
    by_id = {f"{d['case']}/{d['person']}": d for d in stored_descriptions()}
    for d in read(B_OUT / "decoys.json")["decoys"]:
        donor = by_id[d["donor"]]
        assert manual_b[d["donor"]]["who"] == "target", d
        assert truth[f"{donor['video']}/{donor['person']}"]["identity"] != truth[d["group"]]["identity"], d
        items.append({"id": f"decoy:{d['group']}<-{d['donor']}", "group": d["group"], "source": f"{donor['video']}/{donor['person']}",
                      "decoy": True, "difficulty": d["difficulty"], "set": "B", "answer": donor["answer"]})
    manual = read(OUT / "manual.json")
    described = base_descriptions()
    for d in read(OUT / "decoys.json")["decoys"]:
        assert manual[d["donor"]]["who"] == "target", d  # the donor describes its own group's person
        assert truth[d["donor"]]["identity"] != truth[d["group"]]["identity"], d
        assert not truth[d["group"]].get("excluded") and not truth[d["donor"]].get("excluded"), d
        items.append({"id": f"decoy:{d['group']}<-base:{d['donor']}", "group": d["group"], "source": d["donor"], "decoy": True,
                      "difficulty": d["difficulty"], "set": "same-video", "answer": described[d["donor"]]})
    random.Random(SEED).shuffle(items)
    for i, it in enumerate(items, 1):
        it["n"] = i
    return {"seed": SEED, "items": items}


def disagreements() -> set[str]:
    a, b = (read(JUDGE_C / f"{j}.json") for j in PAIR)
    items = read(JUDGE_C / "items.json")["items"]
    return {it["id"] for it in items if not it["decoy"] and it["id"] in a and it["id"] in b
            and three(a[it["id"]]["who"]) != three(b[it["id"]]["who"])}


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    c = sub.add_parser("calls")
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
    if args.cmd == "check":
        result = check()
        (OUT / "b0-identity.json").write_text(dump(result), encoding="utf-8")
        for video, c_ in result["cases"].items():
            bad = {p: r for p, r in c_["persons"].items() if not (r["identical"] and r["prompt_identical"])}
            print(video, c_["case"], f"{len(c_['persons'])} persons", "B0 identical" if not bad else f"DIFFERENT {bad}")
        print("prompt hashes", result["prompt_hashes"], "| B3 as in B/A:", result["b3_prompt_as_in_b_and_a"], "| all:", result["all"])
    elif args.cmd == "calls":
        if not read(OUT / "b0-identity.json")["all"]:
            raise SystemExit("B0 재현 확인을 통과하지 못했습니다 (stage3/README.md §4)")
        index = run_calls(args.workers, args.cap)
        print(len(index), "calls recorded", f"ledger ${spent():.4f}")
    elif args.cmd == "items":
        JUDGE_C.mkdir(parents=True, exist_ok=True)
        built = build_items()
        (JUDGE_C / "items.json").write_text(dump(built), encoding="utf-8")
        print(len(built["items"]), "items,", sum(i["decoy"] for i in built["items"]), "decoys",
              f"({sum(i.get('set') == 'same-video' for i in built['items'])} same-video)")
    elif args.cmd == "judge":
        done = run(args.judge, None, args.cap, "c", args.workers)
        print(args.judge, len(done), "verdicts", f"ledger ${spent():.4f}")
    else:
        ids = disagreements()
        done = run(THIRD, ids, args.cap, "c", args.workers) if ids else {}
        print(THIRD, len(ids), "disagreements,", sum(i in done for i in ids), "judged", f"ledger ${spent():.4f}")


if __name__ == "__main__":
    main()
