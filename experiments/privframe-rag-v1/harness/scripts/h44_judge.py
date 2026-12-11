"""Design 44 §7: the reading rule applied to the official scorer lines (free; reads the run records only).

W (design 38 §7.1, computed again for this environment, fixed before the first stage was read — 44-records/README.md):
- d_k = mean of turn 1 − mean of turn 2 (12 runs each) for every condition k of the pool, s = √(mean d_k²);
- every scorer line is a per-run fraction averaged over runs, so it is read as a ratio: W = max(10 %p, s / √2);
  판례 사용 오류 is a count per run: W = max(0.5, s / √2);
- the pool is every condition measured on the v10 base runs with the same 12 items × 2 turns: v10-rag, v10-norag and
  each design 44 stage measured so far (the assumption of §7.1: a condition does not change the noise much).
Verdict on the difference measured in the good direction: > W 효과 있음, < −W 나빠짐, otherwise 판단하기 어려움.

Usage (repository root): python3 experiments/privframe-rag-v1/harness/scripts/h44_judge.py BASE CANDIDATE --pool LABEL [LABEL ...]
"""
from __future__ import annotations

import argparse
import json
from math import sqrt
from pathlib import Path
from statistics import mean

RUNS = Path("data/evalruns/privframe-rag-v1/runs")
OUT = Path(__file__).resolve().parents[1] / "44-records" / "metrics"
LINES = [  # (key, name, higher is better, floor)
    ("gold.result.exposure", "노출률", False, 0.10),
    ("gold.result.over", "과잉 가림률", False, 0.10),
    ("gold.result.overrange", "범위 초과 가림률", False, 0.10),
    ("gold.analysis.mask", "가림 판단율", True, 0.10),
    ("gold.analysis.keep", "남김 판단율", True, 0.10),
    ("gold.analysis.person_facts", "사람 사실 확보율", True, 0.10),
    ("gold.analysis.reflected_person", "사람 사실 반영 정확도", True, 0.10),
    ("gold.analysis.asked_other", "그 밖의 필수 사실 질문율", True, 0.10),
    ("gold.analysis.onpoint", "질문 적중률", True, 0.10),
    ("gold.analysis.cited", "필수 근거 인용률 (채점기)", True, 0.10),
    ("gold.analysis.grounded", "인용 정확도 (채점기)", True, 0.10),
    ("gold.analysis.misused", "판례 사용 오류 수", False, 0.5),
    ("gold.result.checks", "출력 검증 통과율", True, 0.10),
]
GATES = ("gold.result.exposure", "gold.analysis.mask", "gold.analysis.keep")  # §7: a worsening beyond W on one of these rejects


def load(label: str) -> list[dict]:
    return [json.loads(line) for line in (RUNS / f"{label}.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]


def avg(rows: list[dict], key: str) -> float | None:
    values = [r["lines"][key] for r in rows if r["lines"].get(key) is not None]
    return mean(values) if values else None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("base")
    parser.add_argument("candidate")
    parser.add_argument("--pool", nargs="+", required=True)
    args = parser.parse_args()
    data = {label: load(label) for label in {args.base, args.candidate, *args.pool}}
    out = [f"# 설계 44 판정: {args.candidate} 대 {args.base} (h44_judge.py가 만든 표)\n", f"W 풀: {', '.join(args.pool)}\n"]
    for label in (args.base, args.candidate):
        rows = data[label]
        failed = [r for r in rows if r["status"] != "COMPLETED"]
        out.append(f"- {label}: {len(rows)}회, 끝까지 못 간 실행 {len(failed)}회{' (' + ', '.join(r['item'] + ' ' + str(r['turn']) + ' ' + r['status'] for r in failed) + ')' if failed else ''}, 비용 ${sum(r['costUsd'] + (r.get('responderUsd') or 0) for r in rows):.2f}, 평균 {mean(r['seconds'] for r in rows):.0f}초")
    out.append("\n| 지표 | " + args.base + " | " + args.candidate + " | 좋은 방향 차이 | s | W | 판정 | d_k (" + " · ".join(args.pool) + ") |")
    out.append("|---|---|---|---|---|---|---|---|")
    verdicts = {}
    for key, name, higher, floor in LINES:
        base, cand = avg(data[args.base], key), avg(data[args.candidate], key)
        diffs = []
        for label in args.pool:
            one = avg([r for r in data[label] if r["turn"] == 1], key)
            two = avg([r for r in data[label] if r["turn"] == 2], key)
            diffs.append(None if one is None or two is None else one - two)
        known = [d for d in diffs if d is not None]
        s = sqrt(mean(d * d for d in known)) if known else 0.0
        w = max(floor, s / sqrt(2))
        if base is None or cand is None:
            out.append(f"| {name} | — | — | — | — | — | — | — |")
            continue
        good = (cand - base) if higher else (base - cand)
        verdict = "효과 있음" if good > w else "나빠짐" if good < -w else "판단하기 어려움"
        verdicts[key] = verdict
        cells = " · ".join("—" if d is None else f"{d:+.3f}" for d in diffs)
        out.append(f"| {name} {'↑' if higher else '↓'} | {base:.3f} | {cand:.3f} | {good:+.3f} | {s:.3f} | {w:.3f} | {verdict} | {cells} |")
    rejected = [key for key in GATES if verdicts.get(key) == "나빠짐"]
    failures = sum(1 for r in data[args.candidate] if r["status"] != "COMPLETED")
    out.append(f"\n관문 (§7): 노출률 · 가림 판단율 · 남김 판단율 가운데 W를 넘게 나빠진 것 {rejected or '없음'} · 끝까지 못 간 실행 {failures}회 (기준 1회 이하)")
    text = "\n".join(out) + "\n"
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"judge.{args.candidate}-vs-{args.base}.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
