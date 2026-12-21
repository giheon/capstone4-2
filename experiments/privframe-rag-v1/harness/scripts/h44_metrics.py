"""Design 44: the process, context and agreement measures of the analyst runs (free: reads the run records and the
case folders; writes only under experiments/privframe-rag-v1/harness/44-records/metrics/).

The official scorer lines stay with rag-off/scripts/compare.py and rag_metrics.py; this script adds what design 44
reads besides them (plan §7, ★):

Per run (from events.jsonl, the analyst's own events only):
- 과정: model calls, tool calls by name, whether the first question came before the first search (검색 전 질문),
  whether a successful search or reading followed the last answered question round (답변 뒤 조사). A search counts when
  it ran and returned at least one chunk; a reading when it ran and returned a page. A question round counts as
  answered when at least one answer is not "나중에".
- 장치: submissions sent back by the format check, by the completion checks (K) and by the grader (D), and the
  completion gaps left on the accepted submission (events written by design 44's controls; zero before them).
- 문맥: input tokens per call (cache included), the largest and the sum, the cache-read share, the growth per call,
  replies that stopped at the output cap.
- 판단: the final plan's treatment per (target, part) — mosaic or keep — for the agreement between repeats.

Per label: means over the runs a value exists for. 판단 일치율: over the items run twice or more, the share of
(item, target, part) pairs whose treatment is the same in both repeats (pairs of repeats, every target of the case).

Usage (repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/harness/scripts/h44_metrics.py LABEL [LABEL ...]
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
from statistics import mean, median

from privframe.core.infra.settings import CoreSettings
from privframe.service import scoring
from privframe.service.runner import RunManager

ANALYST = "legal_analyst"
SET = "privframe-rag-v1"
OUT = Path(__file__).resolve().parents[1] / "44-records" / "metrics"
HITS = re.compile(r"—\s*(\d+)건")
NOT_RUN = ("호출이 실행되지 않음", "검색 결과가 없음", "법률 검색 실패", "문헌 열람 실패")
LATER = "나중에(이번 실행에서는 답변하지 않음)"
NO_QUESTIONS = "전달된 질문이 없음."
PARTS = ("face", "body")


def events_of(directory: Path) -> list[dict]:
    return [json.loads(line) for line in (directory / "events.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]


def succeeded(result: dict) -> bool:
    text = str(result.get("summary") or "")
    if not result.get("ok") or any(mark in text for mark in NOT_RUN):
        return False
    if result.get("tool") == "search_law":
        found = HITS.search(text)
        return bool(found and int(found.group(1)) > 0)
    return True


def answered(result: dict) -> bool:
    text = str(result.get("summary") or "")
    if not result.get("ok") or text.startswith(NO_QUESTIONS):
        return False
    lines = [line for line in text.splitlines() if "→" in line]
    return any(LATER not in line for line in lines) if lines else "사용자 답변" in text


def process(events: list[dict]) -> dict:
    mine = [e for e in events if e.get("agent") == ANALYST]
    llm = [e for e in mine if e.get("kind") == "llm"]
    calls = [e for e in mine if e.get("kind") == "tool.call"]
    results = [e for e in mine if e.get("kind") == "tool.result"]
    tools = Counter(e["tool"] for e in calls)
    order = [e.get("tool") for e in calls]
    first_ask = order.index("ask_user") if "ask_user" in order else None
    first_search = order.index("search_law") if "search_law" in order else None
    # the last finalize result position, and the last answered question round before it
    last_final = max((i for i, e in enumerate(results) if e.get("tool") == "finalize"), default=len(results))
    rounds = [i for i, e in enumerate(results[:last_final]) if e.get("tool") == "ask_user" and answered(e)]
    after = None
    if rounds:
        tail = results[rounds[-1] + 1:last_final]
        after = any(e.get("tool") in ("search_law", "get_document") and succeeded(e) for e in tail)
    ins = [int(e.get("tokensIn") or 0) for e in llm]
    cached = sum(int(e.get("cachedIn") or 0) for e in llm)
    validators = [e for e in events if e.get("kind") == "validator"]
    gaps = [e for e in events if e.get("kind") == "state" and e.get("channel") == "completion_gaps"]
    return {
        "llmCalls": len(llm), "toolCalls": sum(v for k, v in tools.items() if k != "finalize"),
        "searches": tools["search_law"], "searchesOk": sum(1 for e in results if e.get("tool") == "search_law" and succeeded(e)),
        "opens": tools["get_document"], "opensOk": sum(1 for e in results if e.get("tool") == "get_document" and succeeded(e)),
        # askRounds: the ask_user calls that reached the user (2026-12-12: a call the tool refused is not a round)
        "looks": tools["inspect_visual"], "askRounds": sum(1 for e in results if e.get("tool") == "ask_user" and e.get("ok")), "submissions": tools["finalize"],
        "askBeforeSearch": None if first_ask is None else (first_search is None or first_ask < first_search),
        "answeredRounds": len(rounds), "researchAfterAnswer": after,
        "returnedFormat": sum(1 for e in validators if e.get("node") == f"{ANALYST}/validate" and not e.get("ok")),
        "returnedChecks": sum(1 for e in validators if e.get("node") == f"{ANALYST}/checks" and not e.get("ok")),
        "returnedGrader": sum(1 for e in validators if e.get("node") == f"{ANALYST}/grader" and not e.get("ok")),
        "gapsLeft": (gaps[-1].get("count") if gaps else None),
        "maxIn": max(ins, default=0), "sumIn": sum(ins), "cacheShare": round(cached / sum(ins), 3) if sum(ins) else None,
        "growth": [b - a for a, b in zip(ins, ins[1:])], "capStops": sum(1 for e in llm if e.get("stop") == "max_tokens"),
        "analystUsd": round(sum(float(e.get("costUsd") or 0) for e in llm if e.get("node") == f"{ANALYST}/model"), 4),
        "graderUsd": round(sum(float(e.get("costUsd") or 0) for e in events if e.get("kind") == "llm" and e.get("agent") == "completion_grader"), 4),
    }  # fmt: skip


def treatments(run: scoring.Run, targets: list[str]) -> dict[tuple[str, str], str]:
    out = {(t, p): "keep" for t in targets for p in PARTS}
    for d in run.decisions or []:
        parts = PARTS if d.get("scope") in ("whole", "full", "all") else (d.get("scope"),)
        for p in parts:
            if p in PARTS and d.get("method") not in (None, "keep"):
                out[(d.get("targetId"), p)] = "mosaic"
    return out


def rows_for(label: str, settings: CoreSettings, manager: RunManager) -> list[dict]:
    rows = []
    path = settings.data_dir / "evalruns" / SET / "runs" / f"{label}.jsonl"
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        case = manager.get(record["case"])
        state = manager.state(case)
        run = scoring.Run.from_case(case.dir, state)
        targets = sorted({str(t.get("id")) for t in (state.get("targets") or []) if t.get("id")} | {str(d.get("targetId")) for d in run.decisions or []})
        item = record["item"].split("/")[-1] + (f"@{record['variant']}" if record.get("variant") else "")
        rows.append({"label": label, "item": item, "turn": record["turn"], "case": record["case"], "status": record["status"],
                     "usd": round(record["costUsd"] + (record.get("responderUsd") or 0), 4), "seconds": record.get("seconds"),
                     "lines": record.get("lines") or {}, "process": process(events_of(case.dir)),
                     "treatments": {f"{t}|{p}": v for (t, p), v in treatments(run, targets).items()}})  # fmt: skip
    return rows


def share(values: list) -> str:
    vals = [v for v in values if v is not None]
    return f"{sum(1 for v in vals if v) / len(vals):.3f} ({sum(1 for v in vals if v)}/{len(vals)})" if vals else "—"


def avg(values: list, digits: int = 2) -> str:
    vals = [v for v in values if v is not None]
    return f"{mean(vals):.{digits}f}" if vals else "—"


def agreement(rows: list[dict]) -> tuple[str, dict[str, float]]:
    by_item: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if r["status"] == "COMPLETED" or r["lines"]:
            by_item[r["item"]].append(r)
    same = total = 0
    per_item: dict[str, float] = {}
    for item, runs in by_item.items():
        s = t = 0
        for a, b in combinations(runs, 2):
            keys = set(a["treatments"]) | set(b["treatments"])
            for k in keys:
                t += 1
                s += a["treatments"].get(k, "keep") == b["treatments"].get(k, "keep")
        if t:
            per_item[item] = round(s / t, 3)
        same, total = same + s, total + t
    return (f"{same / total:.3f} ({same}/{total})" if total else "—"), per_item


def table(all_rows: dict[str, list[dict]]) -> str:
    labels = list(all_rows)
    lines = ["| 축 | 지표 | " + " | ".join(labels) + " |", "|---|---|" + "---|" * len(labels)]

    def row(axis: str, name: str, fn) -> None:
        lines.append(f"| {axis} | {name} | " + " | ".join(fn(all_rows[label]) for label in labels) + " |")

    P = lambda key: (lambda rs: avg([r["process"][key] for r in rs]))  # noqa: E731
    row("상태", "COMPLETED / 전체", lambda rs: f"{sum(1 for r in rs if r['status'] == 'COMPLETED')}/{len(rs)}")
    row("과정", "모델 호출 / 실행", P("llmCalls"))
    row("과정", "도구 호출(finalize 제외) / 실행", P("toolCalls"))
    row("과정", "검색 호출 / 실행 (성공)", lambda rs: f"{avg([r['process']['searches'] for r in rs])} ({avg([r['process']['searchesOk'] for r in rs])})")
    row("과정", "열람 / 실행 (성공)", lambda rs: f"{avg([r['process']['opens'] for r in rs])} ({avg([r['process']['opensOk'] for r in rs])})")
    row("과정", "영상 재확인 / 실행", P("looks"))
    row("과정", "질문 라운드 / 실행", P("askRounds"))
    row("과정", "검색 전 질문 비율", lambda rs: share([r["process"]["askBeforeSearch"] for r in rs]))
    row("과정", "답변 뒤 조사 비율 (답을 받은 실행 중)", lambda rs: share([r["process"]["researchAfterAnswer"] for r in rs]))
    row("장치", "형식 반려 / 실행", P("returnedFormat"))
    row("장치", "K 반려 / 실행", P("returnedChecks"))
    row("장치", "채점 되돌림 / 실행", P("returnedGrader"))
    row("장치", "남은 완료 빈 곳이 있는 실행", lambda rs: share([(r["process"]["gapsLeft"] or 0) > 0 if r["process"]["gapsLeft"] is not None else None for r in rs]))
    row("문맥", "호출당 최대 입력 (중앙값)", lambda rs: f"{median([r['process']['maxIn'] for r in rs]):,.0f}" if rs else "—")
    row("문맥", "호출당 최대 입력 (최대)", lambda rs: f"{max(r['process']['maxIn'] for r in rs):,}" if rs else "—")
    row("문맥", "합계 입력 / 실행 (중앙값)", lambda rs: f"{median([r['process']['sumIn'] for r in rs]):,.0f}" if rs else "—")
    row("문맥", "캐시 읽기 비율", lambda rs: avg([r["process"]["cacheShare"] for r in rs], 3))
    row("문맥", "호출당 입력 증가 (중앙값)", lambda rs: f"{median([g for r in rs for g in r['process']['growth']]):,.0f}" if any(r["process"]["growth"] for r in rs) else "—")
    row("문맥", "출력 상한에서 멈춘 응답", lambda rs: str(sum(r["process"]["capStops"] for r in rs)))
    row("판단", "판단 일치율 (반복 사이)", lambda rs: agreement(rs)[0])
    row("비용", "비용 / 실행", lambda rs: f"${avg([r['usd'] for r in rs], 3)}")
    row("비용", "분석가 · 채점 비용 / 실행", lambda rs: f"${avg([r['process']['analystUsd'] for r in rs], 3)} · ${avg([r['process']['graderUsd'] for r in rs], 3)}")
    row("시간", "시간 / 실행 (초)", lambda rs: avg([r["seconds"] for r in rs], 0))
    return "\n".join(lines) + "\n"


def main() -> int:
    labels = sys.argv[1:]
    if not labels:
        print(__doc__)
        return 2
    settings = CoreSettings()
    manager = RunManager(settings, recover=False)  # reads only
    try:
        all_rows = {label: rows_for(label, settings, manager) for label in labels}
    finally:
        manager.close()
    OUT.mkdir(parents=True, exist_ok=True)
    name = "+".join(labels)
    (OUT / f"runs.{name}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for rs in all_rows.values() for r in rs), encoding="utf-8")
    text = table(all_rows)
    per_item = {label: agreement(rs)[1] for label, rs in all_rows.items()}
    text += "\n판단 일치율 (항목별)\n\n| 항목 | " + " | ".join(labels) + " |\n|---|" + "---|" * len(labels) + "\n"
    for item in sorted({i for v in per_item.values() for i in v}):
        text += f"| {item} | " + " | ".join(str(per_item[label].get(item, "—")) for label in labels) + " |\n"
    (OUT / f"process.{name}.md").write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
