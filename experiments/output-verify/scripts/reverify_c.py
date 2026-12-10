"""설계 41 · 2단계 보완 — 재생한 v9 출력 40건을 지금 코드의 출력 검증으로 다시 돌린다 (무료, 모델 호출 없음).

C(모자이크 적용)의 화소 판정을 영역별로 바꾸기 전과 후에 같은 기계에서 한 번씩 돌려, 판정과 검증 시간을 나란히 비교한다.
검증 호출은 서비스 검증 노드와 같다: `measure(..., expected=계획의 기대 프레임, checker=None, unchecked=SCAN_OFF)`, VMAF 포함.
렌더는 다시 하지 않는다. 케이스는 읽기만 한다.

    uv run --no-sync --group models python experiments/output-verify/scripts/reverify_c.py run before
    uv run --no-sync --group models python experiments/output-verify/scripts/reverify_c.py run after
    uv run --no-sync --group models python experiments/output-verify/scripts/reverify_c.py compare before after
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
REPLAY = ROOT / "experiments" / "output-verify" / "41-records" / "replay"
APPLIED = "모자이크 적용 (전체 프레임)"


def run(args: argparse.Namespace) -> None:
    from privframe.core.contracts import Decision
    from privframe.core.infra.settings import CoreSettings
    from privframe.core.video.api import asset_from_state, understanding_from_state
    from privframe.core.video.geometry import expected_frames, regions_from_json
    from privframe.core.video.observations import understanding as views
    from privframe.core.video.output import verify as V
    from privframe.service.runner import RunManager

    results = [json.loads(line) for line in (REPLAY / "results.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    target = REPLAY / f"reverify-{args.label}.jsonl"
    target.unlink(missing_ok=True)
    manager = RunManager(CoreSettings(), max_parallel=1, recover=False)
    try:
        for r in results:
            if r.get("skipped"):
                continue
            case = manager.get(r["replay"])
            state = manager.state(case)
            asset, understanding = asset_from_state(state), understanding_from_state(state)
            decisions = [Decision.model_validate(d) for d in state["plan"]["decisions"]]
            expected = expected_frames(understanding, decisions, views.timeline(asset, understanding))
            regions = regions_from_json(json.loads((case.dir / "regions.json").read_text(encoding="utf-8")))
            output = case.dir / "output" / r["outputs"][0]
            started = time.perf_counter()
            rows = V.measure(asset.meta, output, regions, expected=expected, checker=None, unchecked=V.SCAN_OFF).rows
            seconds = round(time.perf_counter() - started, 2)
            c = next(row for row in rows if row.check == APPLIED)
            record = {"video": r["video"], "base": r["base"], "replay": r["replay"], "seconds": seconds,
                      "c": {"verdict": c.verdict, "output": c.output, "note": c.note},
                      "verdicts": {row.check: row.verdict for row in rows}}  # fmt: skip
            with target.open("a", encoding="utf-8") as out:
                out.write(json.dumps(record, ensure_ascii=False) + "\n")
            print(r["video"], r["replay"], seconds, "s", c.verdict, c.output, flush=True)
    finally:
        manager.close()


def compare(args: argparse.Namespace) -> None:
    def load(label: str) -> dict[str, dict]:
        lines = (REPLAY / f"reverify-{label}.jsonl").read_text(encoding="utf-8").splitlines()
        return {r["replay"]: r for r in (json.loads(line) for line in lines if line.strip())}

    before, after = load(args.before), load(args.after)
    shared = sorted(set(before) & set(after))
    changed = [k for k in shared if before[k]["verdicts"] != after[k]["verdicts"] or before[k]["c"] != after[k]["c"]]
    lines = [f"# C 영역별 판정 — 변경 전후 재검증 ({len(shared)}건)", "",
             "같은 출력 파일을 같은 기계에서 한 건씩 검증했다. 검증 호출은 서비스 검증 노드와 같다(VMAF 포함, 재식별 검사 끔).", "",
             "| 영상 | 건수 | C 통과 (전 → 후) | 판정이 달라진 건 | 검증 시간 중앙값 전 (초) | 후 (초) | 증가 |", "|---|---:|---|---:|---:|---:|---:|"]  # fmt: skip
    for video in sorted({before[k]["video"] for k in shared}) + ["전체"]:
        keys = [k for k in shared if video in ("전체", before[k]["video"])]
        b = statistics.median(before[k]["seconds"] for k in keys)
        a = statistics.median(after[k]["seconds"] for k in keys)
        passed = lambda side: sum(side[k]["c"]["verdict"] == "pass" for k in keys)  # noqa: E731
        lines.append(f"| {video} | {len(keys)} | {passed(before)} → {passed(after)} | {sum(k in changed for k in keys)} | {b:.1f} | {a:.1f} | {(a / b - 1) * 100:+.0f} % |")
    total_b, total_a = sum(before[k]["seconds"] for k in shared), sum(after[k]["seconds"] for k in shared)
    lines += ["", f"검증 시간 합: 전 {total_b:.0f}초 → 후 {total_a:.0f}초 ({(total_a / total_b - 1) * 100:+.1f} %).", ""]
    if changed:
        lines += ["## 판정이 달라진 건", ""]
        lines += [f"- {before[k]['video']} {k}: {before[k]['c']} → {after[k]['c']}" for k in changed]
    else:
        lines.append("판정이 달라진 건은 없다. 모든 행의 판정과 C의 출력 · 메모가 변경 전과 같다.")
    text = "\n".join(lines) + "\n"
    (REPLAY / "reverify-c.md").write_text(text, encoding="utf-8")
    print(text)


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("run")
    p.add_argument("label")
    p = sub.add_parser("compare")
    p.add_argument("before")
    p.add_argument("after")
    args = parser.parse_args()
    {"run": run, "compare": compare}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
