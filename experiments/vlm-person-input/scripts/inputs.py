"""Build the images of each arm from a stored case, and check that the current setup (B0) is byte-identical to what
the service sent (design §4.4 "재현 확인").

    uv run --no-sync python experiments/vlm-person-input/scripts/inputs.py check CASE [CASE ...]
    uv run --no-sync python experiments/vlm-person-input/scripts/inputs.py render CASE --arms B0 B1 B3   # previews
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from common import ARMS, DATA, StoredCase, arm_images, arm_prompt, dump, read, sha  # noqa: E402

from privframe.core.video.analysis.person.prompts import PERSON_PROMPT_V2  # noqa: E402
from privframe.core.video.vlm import linked as vlm_v2  # noqa: E402


def check(case_id: str) -> dict:
    case = StoredCase(case_id)
    rows = {}
    for pid in case.described():
        stored = case.stored_call(pid)
        old = read(stored / "input.json")
        plan = case.plan(pid)
        _, jpegs = arm_images(case, plan, "B0")
        prompt = PERSON_PROMPT_V2 + "\n\n[이번 입력의 이미지 순서 및 관찰 자료]\n" + vlm_v2.canonical(dict(target_id=pid, images=plan))
        same_images = [sha(j) == f["sha256"] for j, f in zip(jpegs, old["images"], strict=False)]
        rows[pid] = {
            "images": len(jpegs), "stored": len(old["images"]),
            "identical": len(jpegs) == len(old["images"]) and all(same_images),
            "prompt_identical": prompt == old["prompt"],
            "b0_prompt_identical": arm_prompt("B0") == PERSON_PROMPT_V2,
        }
    return {"case": case_id, "persons": rows, "all": all(r["identical"] and r["prompt_identical"] for r in rows.values())}


def render(case_id: str, arms: list[str], out: Path) -> None:
    case = StoredCase(case_id)
    for pid in case.described():
        plan = case.plan(pid)
        for arm in arms:
            rows, jpegs = arm_images(case, plan, arm)
            folder = out / case_id / pid / arm
            folder.mkdir(parents=True, exist_ok=True)
            for i, data in enumerate(jpegs, 1):
                (folder / f"{i:02d}.jpg").write_bytes(data)
            (folder / "rows.json").write_text(dump(rows), encoding="utf-8")
    print(out / case_id)


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("cases", nargs="+")
    r = sub.add_parser("render")
    r.add_argument("case")
    r.add_argument("--arms", nargs="+", default=list(ARMS))
    args = parser.parse_args()
    if args.cmd == "check":
        results = [check(case) for case in args.cases]
        out = DATA / "stage0" / "b0-identity.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(dump(results), encoding="utf-8")
        for result in results:
            bad = {pid: r for pid, r in result["persons"].items() if not (r["identical"] and r["prompt_identical"])}
            print(result["case"], "B0 identical" if result["all"] else f"DIFFERENT: {bad}", f"({len(result['persons'])} persons)")
    else:
        render(args.case, args.arms, DATA / "stage0" / "previews")


if __name__ == "__main__":
    main()
