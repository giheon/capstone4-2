"""Design 40 replays (free, local GPU).

--regress [--sample N] [--chunkers ...]: the regression gate (§6 step 2). On the same built index, the commit
before design 40 (a worktree, --base) and the changed code (defaults) replay the same calls through
replay_worker.py; the two outputs (result chunk ids, scores, ranks and every trace record) must be identical.
--sample 40 takes a fixed sample of the 235 recorded calls plus the 32 fixed queries first; without it, all
235 + 32. Writes 40-records/setup/regression-<name>.json and stops with exit 1 on any difference.

--determinism [--chunkers ...]: the determinism check (§2, §10.1): the changed code replays the 32 fixed queries
twice, each time in a fresh process; the two outputs must be identical. Writes determinism-fixed.json.
A record that already exists is never overwritten: the new one gets the time in its name.
Usage (repository root):
  PYTHONUTF8=1 HF_HUB_OFFLINE=1 uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/replay.py --regress --sample 40
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
HERE = Path(__file__).resolve().parent
SETUP = HERE.parent / "40-records" / "setup"
CALL_SETS = ("calls-selection.jsonl", "calls-record-eval.jsonl", "calls-fixed.jsonl")
BASE_COMMIT_FILE = "experiments/privframe-rag-v1/chunking/HANDOFF.md"  # the commit that first added it is the gate's "before"


def _calls() -> list[dict]:
    return [json.loads(line) for name in CALL_SETS for line in (SETUP / name).read_text(encoding="utf-8").splitlines() if line.strip()]


def sample_ids(n: int) -> list[str]:
    """A fixed sample: every call that filters by kind (the rarer path), the rest drawn with seed 40, and all fixed queries."""
    recorded = [c for c in _calls() if not c["call"].startswith("fixed/")]
    kinds = [c["call"] for c in recorded if c.get("kinds")]
    rest = sorted(c["call"] for c in recorded if not c.get("kinds"))
    drawn = random.Random(40).sample(rest, max(0, n - len(kinds)))
    return sorted(kinds[:n] + drawn) + [c["call"] for c in _calls() if c["call"].startswith("fixed/")]


def _worker(src: Path | None, chunker: str, only: Path | None, out: Path, data_dir: Path) -> dict:
    env = {**os.environ, "PYTHONUTF8": "1", "HF_HUB_OFFLINE": "1", "PRIVFRAME_DATA_DIR": str(data_dir)}
    if src is not None:
        env["PYTHONPATH"] = str(src)
    command = [sys.executable, str(HERE / "replay_worker.py"), "--chunker", chunker, "--out", str(out), *[a for name in CALL_SETS for a in ("--calls", str(SETUP / name))]]
    if only is not None:
        command += ["--only", str(only)]
    done = subprocess.run(command, env=env, capture_output=True, text=True, encoding="utf-8")
    if done.returncode != 0:
        raise SystemExit(f"재생 실패 ({'변경 전' if src else '변경 후'} · {chunker}):\n{done.stderr[-2000:]}")
    return json.loads(done.stdout.strip().splitlines()[-1])


def _record(name: str, report: dict) -> Path:
    path = SETUP / name
    if path.exists():
        path = path.with_name(f"{path.stem}-{time.strftime('%Y%m%d-%H%M%S')}{path.suffix}")
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return path


def _compare(first: bytes, second: bytes) -> list[str]:
    a, b = first.decode("utf-8").splitlines(), second.decode("utf-8").splitlines()
    return [json.loads(x)["call"] for x, y in zip(a, b) if x != y] + (["(줄 수 다름)"] if len(a) != len(b) else [])


def determinism(args: argparse.Namespace) -> int:
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    only = work / "fixed.txt"
    ids = [c["call"] for c in _calls() if c["call"].startswith("fixed/")]
    only.write_text("\n".join(ids) + "\n", encoding="utf-8")
    head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    report = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "code": f"{head} + 작업 중 변경", "calls": len(ids), "chunkers": {}}
    failed = False
    for chunker in args.chunkers:
        outputs = []
        for turn in (1, 2):
            out = work / f"{chunker}-fixed-{turn}.jsonl"
            info = _worker(None, chunker, only, out, ROOT / "data")
            outputs.append((out.read_bytes(), info))
            print(f"{chunker} {turn}회: 호출 {info['calls']} · {info['seconds']}초 · 색인 {info['index']}", flush=True)
        differ = _compare(outputs[0][0], outputs[1][0])
        report["chunkers"][chunker] = {"index": outputs[1][1]["index"], "calls": len(ids), "identical": not differ, "differ": differ[:20],
                                       "sha256": hashlib.sha256(outputs[1][0]).hexdigest()[:16], "seconds": [o[1]["seconds"] for o in outputs]}  # fmt: skip
        failed |= bool(differ)
        print(f"{chunker}: {'완전히 같음' if not differ else f'다름 {len(differ)}건: {differ[:5]}'}", flush=True)
    print(f"기록: {_record('determinism-fixed.json', report)}")
    return 1 if failed else 0


def regress(args: argparse.Namespace) -> int:
    base = Path(args.base)
    base_commit = subprocess.run(["git", "-C", str(base), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    expected = subprocess.run(["git", "log", "--format=%h", "--diff-filter=A", "-1", "--", BASE_COMMIT_FILE], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    if base_commit != expected:
        raise SystemExit(f"--base의 커밋 {base_commit}이(가) 인계 커밋 {expected}이(가) 아닙니다.")
    head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    only = None
    ids = sample_ids(args.sample) if args.sample else [c["call"] for c in _calls()]
    if args.sample:
        only = work / "sample.txt"
        only.write_text("\n".join(ids) + "\n", encoding="utf-8")
    report = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "before": base_commit, "after": f"{head} + 작업 중 변경", "calls": len(ids), "sample": args.sample or None, "chunkers": {}}
    failed = False
    for chunker in args.chunkers:
        outputs = {}
        for side, src in (("before", base / "backend" / "src"), ("after", None)):
            out = work / f"{chunker}-{side}.jsonl"
            info = _worker(src, chunker, only, out, ROOT / "data")
            outputs[side] = (out.read_bytes(), info)
            print(f"{chunker} {side}: 호출 {info['calls']} · {info['seconds']}초 · 색인 {info['index']}", flush=True)
        before, after = outputs["before"][0], outputs["after"][0]
        differ = _compare(before, after)
        report["chunkers"][chunker] = {"index": outputs["after"][1]["index"], "calls": len(after.decode("utf-8").splitlines()), "identical": not differ, "differ": differ[:20],
                                       "sha256": hashlib.sha256(after).hexdigest()[:16], "secondsBefore": outputs["before"][1]["seconds"], "secondsAfter": outputs["after"][1]["seconds"]}  # fmt: skip
        failed |= bool(differ)
        print(f"{chunker}: {'완전히 같음' if not differ else f'다름 {len(differ)}건: {differ[:5]}'}", flush=True)
    name = f"regression-{'sample' + str(args.sample) if args.sample else 'all'}.json"
    print(f"기록: {_record(name, report)}")
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--regress", action="store_true")
    parser.add_argument("--determinism", action="store_true")
    parser.add_argument("--sample", type=int)
    parser.add_argument("--chunkers", nargs="+", default=["structured"])
    parser.add_argument("--base", default=str(ROOT.parent / "capstone4-2-base"), help="변경 전 커밋의 worktree")
    parser.add_argument("--work", default=str(ROOT / "data" / "work" / "40-regress"), help="재생 출력을 둘 곳 (git 밖)")
    args = parser.parse_args()
    if args.regress:
        return regress(args)
    if args.determinism:
        return determinism(args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
