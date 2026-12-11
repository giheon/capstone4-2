"""Design 44 §4: is a compaction system needed? Four questions, answered from the run records only (free).

1. 문맥 누적: input tokens per call (cache included) and how they grow along a run.
2. 품질: within the same item and label, is the run with the larger context worse on the scorer lines than the one with
   the smaller? (pairs of repeats; descriptive only — a harder case can need both more research and more context, so
   this is never read as a cause. A cause needs an intervention: compaction on/off on the same items.)
3. 비용: what the analyst's cost is made of — uncached input (written to the cache), cache reads, output (thinking
   included) — at Sonnet 5.5's list prices, and how much of a label's increase over the base comes from input.
4. 지연: what a call's time follows — a least-squares fit of ms on output tokens, uncached input and cache reads.

The trigger of §4 for proposing a compaction experiment: (efficiency) time or cost per run above 2× the base and at
least half of the increase coming from input tokens; (quality) larger-context runs worse beyond W within items,
recurring across stages.

Usage (repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/harness/scripts/h44_context.py BASE LABEL [LABEL ...]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from statistics import mean, median

import numpy as np

from privframe.core.infra.settings import CoreSettings
from privframe.service.runner import RunManager

SET = "privframe-rag-v1"
OUT = Path(__file__).resolve().parents[1] / "44-records" / "metrics"
PRICE = {"in": 2.0, "write": 2.5, "read": 0.2, "out": 10.0}  # Sonnet 5.5, $ per million tokens (cache write 1.25×, read 0.1×)
LINES = (("gold.result.exposure", False), ("gold.result.over", False), ("gold.analysis.mask", True), ("gold.analysis.keep", True))


def calls_of(case_dir: Path) -> list[dict]:
    events = [json.loads(line) for line in (case_dir / "events.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    return [e for e in events if e.get("kind") == "llm" and e.get("node") == "legal_analyst/model"]


def run_rows(label: str, settings: CoreSettings, manager: RunManager) -> list[dict]:
    rows = []
    for line in (settings.data_dir / "evalruns" / SET / "runs" / f"{label}.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        calls = calls_of(manager.get(record["case"]).dir)
        ins = [int(c.get("tokensIn") or 0) for c in calls]
        reads = [int(c.get("cachedIn") or 0) for c in calls]
        outs = [int(c.get("tokensOut") or 0) for c in calls]
        fresh = [i - r for i, r in zip(ins, reads)]
        cost = {"fresh": sum(fresh) * PRICE["write"] / 1e6, "read": sum(reads) * PRICE["read"] / 1e6, "out": sum(outs) * PRICE["out"] / 1e6}
        item = record["item"].split("/")[-1] + (f"@{record['variant']}" if record.get("variant") else "")
        rows.append({"label": label, "item": item, "turn": record["turn"], "status": record["status"], "seconds": record.get("seconds") or 0,
                     "usd": record["costUsd"] + (record.get("responderUsd") or 0), "analystUsd": sum(float(c.get("costUsd") or 0) for c in calls),
                     "analystMs": sum(int(c.get("ms") or 0) for c in calls), "calls": len(calls), "maxIn": max(ins, default=0), "sumIn": sum(ins),
                     "fresh": sum(fresh), "reads": sum(reads), "outs": sum(outs), "cost": cost, "lines": record.get("lines") or {},
                     "perCall": [{"in": i, "read": r, "fresh": f, "out": o, "ms": int(c.get("ms") or 0)} for i, r, f, o, c in zip(ins, reads, fresh, outs, calls)]})  # fmt: skip
    return rows


def within_item(rows: list[dict]) -> dict:
    """For each item run twice under the label: is the run with the larger max input worse, better or the same on each line?"""
    by: dict[str, list[dict]] = {}
    for r in rows:
        if r["status"] == "COMPLETED":
            by.setdefault(r["item"], []).append(r)
    tally = {key: {"worse": 0, "better": 0, "same": 0} for key, _ in LINES}
    for runs in by.values():
        if len(runs) < 2:
            continue
        small, large = sorted(runs[:2], key=lambda r: r["maxIn"])
        for key, higher in LINES:
            a, b = small["lines"].get(key), large["lines"].get(key)
            if a is None or b is None:
                continue
            good = (b - a) if higher else (a - b)
            tally[key]["better" if good > 0 else "worse" if good < 0 else "same"] += 1
    return tally


def main(base: str, labels: list[str]) -> None:
    settings = CoreSettings()
    manager = RunManager(settings, recover=False)
    try:
        data = {label: run_rows(label, settings, manager) for label in [base, *labels]}
    finally:
        manager.close()
    out = ["# 설계 44 §4 압축 필요성 (h44_context.py가 만든 표)\n"]
    out.append("## 1. 문맥 · 3. 비용 · 시간 (실행당)\n")
    out.append("| 지표 | " + " | ".join(data) + " |\n|---|" + "---|" * len(data))

    def row(name: str, get, fmt: str = "{:.0f}") -> None:
        out.append(f"| {name} | " + " | ".join(fmt.format(get(rows)) for rows in data.values()) + " |")

    row("모델 호출", lambda rs: mean(r["calls"] for r in rs), "{:.2f}")
    row("호출당 최대 입력 (중앙값)", lambda rs: median(r["maxIn"] for r in rs))
    row("호출당 최대 입력 (최대)", lambda rs: max(r["maxIn"] for r in rs))
    row("합계 입력 (중앙값)", lambda rs: median(r["sumIn"] for r in rs))
    row("캐시 쓰기(새 입력) 토큰 합 (평균)", lambda rs: mean(r["fresh"] for r in rs))
    row("캐시 읽기 토큰 합 (평균)", lambda rs: mean(r["reads"] for r in rs))
    row("출력 토큰 합 (평균, 사고 포함)", lambda rs: mean(r["outs"] for r in rs))
    row("분석가 비용 $ (기록)", lambda rs: mean(r["analystUsd"] for r in rs), "{:.3f}")
    row("  새 입력 $ (목록가 추정)", lambda rs: mean(r["cost"]["fresh"] for r in rs), "{:.3f}")
    row("  캐시 읽기 $", lambda rs: mean(r["cost"]["read"] for r in rs), "{:.3f}")
    row("  출력 $", lambda rs: mean(r["cost"]["out"] for r in rs), "{:.3f}")
    row("실행 비용 $ (전체)", lambda rs: mean(r["usd"] for r in rs), "{:.3f}")
    row("실행 시간 초 (전체)", lambda rs: mean(r["seconds"] for r in rs))
    row("분석가 모델 시간 초", lambda rs: mean(r["analystMs"] for r in rs) / 1000)
    b = data[base]
    for label in labels:
        rs = data[label]
        d_cost = mean(r["analystUsd"] for r in rs) - mean(r["analystUsd"] for r in b)
        d_input = mean(r["cost"]["fresh"] + r["cost"]["read"] for r in rs) - mean(r["cost"]["fresh"] + r["cost"]["read"] for r in b)
        ratio_cost = mean(r["usd"] for r in rs) / mean(r["usd"] for r in b)
        ratio_time = mean(r["seconds"] for r in rs) / mean(r["seconds"] for r in b)
        out.append(f"\n- {label} 대 {base}: 실행 비용 {ratio_cost:.2f}배, 실행 시간 {ratio_time:.2f}배. 분석가 비용 증가 ${d_cost:.3f} 가운데 입력(새 입력 + 캐시 읽기) ${d_input:.3f} = {d_input / d_cost:.0%}" if d_cost else f"\n- {label}: 비용 증가 없음")
    out.append("\n## 4. 지연: 호출 시간(ms)의 최소제곱 적합 (모든 라벨의 호출)\n")
    calls = [c for rows in data.values() for r in rows for c in r["perCall"]]
    x = np.array([[1.0, c["out"], c["fresh"], c["read"]] for c in calls])
    y = np.array([c["ms"] for c in calls], dtype=float)
    coef, *_ = np.linalg.lstsq(x, y, rcond=None)
    pred = x @ coef
    r2 = 1 - ((y - pred) ** 2).sum() / ((y - y.mean()) ** 2).sum()
    out.append(f"ms ≈ {coef[0]:.0f} + {coef[1]:.2f}·출력 + {coef[2]:.4f}·새 입력 + {coef[3]:.4f}·캐시 읽기 (호출 {len(calls)}개, R² {r2:.2f})")
    # 2026-12-12: the share is the output term summed over the calls over their measured time summed. Before, it was the
    # mean of per-call ratios to the fitted time, which runs away when an input coefficient comes out negative (1088 %
    # with D's calls in the fit). A second fit on output tokens alone says how much the input terms add.
    share_out = float((coef[1] * x[:, 1]).sum() / y.sum())
    only, *_ = np.linalg.lstsq(x[:, :2], y, rcond=None)
    r2_only = 1 - ((y - x[:, :2] @ only) ** 2).sum() / ((y - y.mean()) ** 2).sum()
    out.append(f"\n호출 시간 합 가운데 출력 항의 몫: {share_out:.0%} · 출력만으로 적합한 R² {r2_only:.2f} (입력 항을 더해 늘어난 설명력 {r2 - r2_only:+.2f})")
    out.append("\n## 2. 품질: 같은 항목 두 회차 중 문맥이 큰 실행이 나쁜가 (서술, 원인 아님)\n")
    out.append("| 라벨 | " + " | ".join(f"{key.split('.')[-1]} 큰 쪽 나쁨/좋음/같음" for key, _ in LINES) + " |\n|---|" + "---|" * len(LINES))
    for label, rows in data.items():
        tally = within_item(rows)
        out.append(f"| {label} | " + " | ".join(f"{t['worse']}/{t['better']}/{t['same']}" for t in tally.values()) + " |")
    text = "\n".join(out) + "\n"
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"context.{'+'.join([base, *labels])}.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
