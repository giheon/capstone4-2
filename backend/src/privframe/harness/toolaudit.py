"""A check of the analyst's tool calls in recorded runs (design 27 §27.11). It runs at the end of every measurement
(`privframe-eval run`) and on demand:

    uv run --no-sync --group models python -m privframe.harness.toolaudit --label single-r5n [--label …]

Three defects of the search tool went unseen for several measurements because nothing looked at the calls: a
single query sent as a string was refused, then counted per character by the budget, then read per character by
the issue judge. This pairs every tool call with its result and reports, per run:
- the calls that did not run, by reason (schema refusal · search budget · same query · chunk or tool budget ·
  retrieval or reading failure), and for a schema refusal the argument and the shape that was sent;
- the blocks the search budget made that its own rule, counted again from the log, would not make;
- a refused or blocked search that no successful search followed (the run lost that search);
- the arguments sent as a string where a list is asked (accepted for `queries` and `kinds`).
Warnings are what needs a look before the run is read as a measurement. Free: it reads the case folders."""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from privframe.core.analyst import prompts
from privframe.core.analyst.agents.analyst import _queries
from privframe.core.infra.settings import CoreSettings

BLOCKS = {
    "searchBudget": prompts.BUDGET_SEARCHES_SPENT.split("{")[0],
    "sameQuery": prompts.BUDGET_SAME_QUERY[:12],
    "chunkBudget": prompts.BUDGET_CHUNKS_SPENT.split("{")[0],
    "toolBudget": prompts.BUDGET_TOOLS_SPENT.split("{")[0],
    "researchBudget": prompts.RESEARCH_BUDGET_SPENT.split("{")[0],
}
RESEARCH_BLOCK = re.compile(re.sub(r"\\\{\w+\\\}", lambda _: r"\d+", re.escape(prompts.RESEARCH_BUDGET_SPENT)))  # the message with its numbers left open
LIMIT = re.compile(r"질의 (\d+)개")
SEARCHERS = ("legal_analyst", "legal_analyst/tools")


def _args(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def reason(text: str) -> str:
    """Why a call did not run, from its result text."""
    for name, head in BLOCKS.items():
        if text.startswith(head):
            # the analyst's and the research agent's search budgets begin with the same words; the latter also counts chunks
            return "researchBudget" if name == "searchBudget" and RESEARCH_BLOCK.match(text) else name
    if text.startswith("Error invoking tool"):
        return "schema"
    if text.startswith("검색 실패"):
        return "retrieval"
    if text.startswith("열람 실패"):
        return "reading"
    return "other"


def refused_fields(text: str, args: dict[str, Any]) -> list[str]:
    """The arguments a schema refusal names, with the message and the shape that was sent ("queries: Input should
    be a valid list (sent str)")."""
    out = []
    for line in text[text.find("with error:"):].splitlines()[1:]:
        line = line.strip()
        if ":" not in line or line.startswith("Please"):
            continue
        field, message = line.split(":", 1)
        sent = args.get(field.split(".")[0])
        out.append(f"{field}: {message.strip()} (sent {type(sent).__name__})")
    return out


def audit(events: list[dict[str, Any]]) -> dict[str, Any]:
    """One run's tool calls, as described in the module."""
    results = {str(e.get("call")): e for e in events if e.get("kind") == "tool.result"}
    out: dict[str, Any] = {"calls": 0, "notRun": Counter(), "schema": Counter(), "falseBlocks": [], "lostSearches": 0, "stringArgs": Counter()}
    ran: dict[str, list[str]] = {}  # per agent: the queries of the searches that ran
    pending_refusal: dict[str, bool] = {}
    for call in (e for e in events if e.get("kind") == "tool.call"):
        out["calls"] += 1
        result = results.get(str(call.get("call"))) or {}
        ok = str(result.get("ok")) != "False"
        text = str(result.get("text") or result.get("summary") or "")
        args = _args(call.get("args"))
        tool, agent = str(call.get("tool")), str(call.get("agent"))
        for name in ("queries", "kinds"):
            if isinstance(args.get(name), str):
                out["stringArgs"][f"{tool}.{name}"] += 1
        why = None if ok else reason(text)
        if why:
            out["notRun"][f"{tool}:{why}"] += 1
            if why == "schema":
                out["schema"].update(f"{tool}.{f}" for f in refused_fields(text, args))
        if tool != "search_law" or agent not in SEARCHERS:
            continue
        asked, earlier = _queries(args), ran.setdefault(agent, [])
        false_block = False
        if why in ("searchBudget", "sameQuery"):
            limit = int(LIMIT.search(text).group(1)) if LIMIT.search(text) else 12
            would = (bool(asked) and all(q in earlier for q in asked)) if why == "sameQuery" else len(earlier) + len(asked) > limit
            if not would:
                false_block = True
                out["falseBlocks"].append({"why": why, "ran": len(earlier), "asked": len(asked), "limit": limit})
        if ok:
            earlier += asked
            pending_refusal[agent] = False
        elif why in ("schema", "retrieval", "other") or false_block:  # a budget that is really spent loses nothing
            pending_refusal[agent] = True
    out["lostSearches"] = sum(1 for lost in pending_refusal.values() if lost)
    for key in ("notRun", "schema", "stringArgs"):
        out[key] = dict(out[key])
    return out


def warnings(audited: dict[str, Any]) -> list[str]:
    """What needs a look before the run is read as a measurement."""
    found = []
    if audited["falseBlocks"]:
        found.append(f"검색 예산의 차단 {len(audited['falseBlocks'])}건이 예산 규칙과 맞지 않음")
    if audited["lostSearches"]:
        found.append("거절되거나 막힌 검색 뒤에 성공한 검색이 없음 (그 검색을 잃음)")
    shapes = [k for k in audited["schema"] if "valid list (sent str)" in k]
    if shapes:
        found.append(f"목록 칸에 문자열이 와서 거절됨: {', '.join(sorted(shapes))}")
    other = {k: n for k, n in audited["notRun"].items() if k.endswith((":retrieval", ":reading", ":other"))}
    if other:
        found.append(f"실행되지 않은 호출: {other}")
    return found


def audit_case(directory: Path) -> dict[str, Any] | None:
    path = directory / "events.jsonl"
    if not path.exists():
        return None
    events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return audit(events)


def report(cases: list[tuple[str, Path]]) -> tuple[dict[str, Any], list[str]]:
    """The audit of several runs: totals, and the warnings run by run ("<name> <case>: …")."""
    totals: dict[str, Counter] = {"notRun": Counter(), "schema": Counter(), "stringArgs": Counter()}
    lines, runs = [], 0
    for name, directory in cases:
        audited = audit_case(directory)
        if audited is None:
            lines.append(f"{name} {directory.name}: 이벤트 기록 없음")
            continue
        runs += 1
        for key in totals:
            totals[key].update(audited[key])
        lines += [f"{name} {directory.name}: {w}" for w in warnings(audited)]
    return {"runs": runs, **{k: dict(v) for k, v in totals.items()}}, lines


def summary_text(totals: dict[str, Any], lines: list[str]) -> str:
    head = f"도구 점검: 실행 {totals['runs']}회 · 실행되지 않은 호출 {sum(totals['notRun'].values())}건 {totals['notRun'] or ''} · 문자열로 온 인자 {totals['stringArgs'] or '없음'}"
    return "\n".join([head, *(f"  경고 {line}" for line in lines)] if lines else [head, "  경고 없음"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="분석가 도구 호출 점검 (설계 27의 27.11)")
    parser.add_argument("--set", dest="set_name", default="privframe-rag-v1")
    parser.add_argument("--label", action="append", required=True, help="조건의 이름 (runs/<이름>.jsonl)")
    args = parser.parse_args(argv)
    settings = CoreSettings()
    for label in args.label:
        path = settings.data_dir / "evalruns" / args.set_name / "runs" / f"{label}.jsonl"
        records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        cases = [(record["item"].partition("/")[2] + (f"@{record['variant']}" if record.get("variant") else ""), settings.data_dir / "cases" / record["case"]) for record in records]
        print(f"[{label}] " + summary_text(*report(cases)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
