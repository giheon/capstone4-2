"""Diagnostics of runs under rules m1 (design 35 §6; free: the records only, no model call). None of these numbers
decides whether the rules pass: the pass criteria are the scorer's lines. They say how the analyst worked under a
prompt that leaves the strategy to it, and they are what the follow-up conditions of design 35 are read from.

For every run of the labels given (default: single-m1-intake, single-m1), from the case's state, events.jsonl,
answers.json and score.json:
A. how it ended: completed or failed (a failed analysis is a run defect), submissions returned by the format check
   and the sentences they were returned with, replies without a tool call, calls that did not run (limits, repeats);
B. asking: ask_user calls, cards and rows delivered, rows not delivered and why, answers typed ("기타"), "모름",
   "나중에"; runs in which no analyst question reached the user;
C. searching and reading: search calls, queries per call, documents opened, visual checks; output tokens of the
   analyst (the largest single reply against the 32,000 limit) and the slowest reply;
D. the submission: analyses, those whose support is reference material only, those with no support (allowed with a
   linked uncertainty); limits by kind, uncertainties with no question linked while ask_user calls were left;
E. decisions: targets masked (required · recommended) and kept; masks that could not be applied, by necessity;
   required masks resting on analyses without a statute among their supports;
F. kept persons with no confirmed answer about them (no answered question names the person, or every such answer
   is "모름"), and how many of those the scorer counts as exposed;
G. the answer's side of each target (to mask · to keep) against what the run decided (required mask · recommended
   mask · keep · no decision), for the targets the scorer could match.

Usage (from repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/scripts/m1_diagnostics.py [label ...]
→ analysis/m1-diagnostics.json (default labels) or analysis/m1-diagnostics.<labels>.json"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from privframe.core.analyst import prompts

DEFAULT = ["single-m1-intake", "single-m1"]
VALIDATE = "legal_analyst/validate"
OUTPUT_LIMIT = 32_000


def _matches(template: str, text: str) -> bool:
    """Whether `text` is `template` with its placeholders filled (the confirmed sentences of core/prompts.py)."""
    import re

    pattern = re.sub(r"\\\{[a-z_:.0-9]+\\\}", ".+", re.escape(template))
    return re.fullmatch(pattern, text, re.S) is not None


def _named(table: dict[str, str], text: str) -> str:
    return next((key for key, template in table.items() if _matches(template, text)), "other")


def diagnose(state: dict[str, Any], events: list[dict[str, Any]], *, status: str, answers: dict[str, Any] | None = None, score: dict[str, Any] | None = None, question_calls: int = 3) -> dict[str, Any]:
    """The diagnostics of one run. `question_calls`: how many ask_user calls the run was allowed."""
    questions = state.get("questions") or []
    own = [q for q in questions if int(q.get("round") or 0) >= 1]  # the analyst's own: the people check's cards are round 0
    delivered = [q for q in own if q["status"] != "removed"]
    calls = sorted({q["round"] for q in own})
    analyst = [e for e in events if e.get("agent") == "legal_analyst"]
    tool_calls = [e for e in analyst if e["kind"] == "tool.call"]
    results = [e for e in analyst if e["kind"] == "tool.result"]
    told = [e.get("text") or "" for e in events if e["kind"] == "message" and e.get("role") == "user"]
    replies = [e for e in events if e["kind"] == "llm" and e.get("agent") == "legal_analyst"]
    checks = [e for e in events if e["kind"] == "validator" and e.get("node") == VALIDATE]
    returned = [issue for e in checks if not e.get("ok") for issue in e.get("issues") or [] if not issue.startswith("재제출 횟수")]

    def queries_of(call: dict[str, Any]) -> int:
        try:
            given = json.loads(call.get("args") or "{}").get("queries") or []
        except ValueError:
            return 0
        return 1 if isinstance(given, str) else len(given)

    # how long each reply of the analyst took: from the start of its model step to the reply (the event's own `ms` is not filled for every route)
    took: list[float] = []
    started: float | None = None
    for event in events:
        if event["kind"] == "node.start" and event.get("node") == "legal_analyst/model":
            started = float(event.get("t") or 0)
        elif event["kind"] == "llm" and event.get("agent") == "legal_analyst" and started is not None:
            took.append((float(event.get("t") or 0) - started) / 1000)
            started = None

    searches = [queries_of(c) for c in tool_calls if c.get("tool") == "search_law"]
    refused = Counter()
    for result in results:
        text = result.get("text") or ""
        for name in ("M1_TOOLS_SPENT", "M1_SEARCH_SAME", "M1_SEARCH_SPENT", "M1_CHUNKS_SPENT"):
            if _matches(getattr(prompts, name), text):
                refused[name] += 1

    analyses, requirements, keeps, unresolved = state.get("analyses") or [], state.get("requirements") or [], state.get("keeps") or [], state.get("unresolved") or []
    supports = {a["id"]: [c for c in a.get("citations") or [] if (c.get("use") or "supports") == "supports"] for a in analyses}
    kinds = {t["id"]: t["kind"] for t in state.get("targets") or []}
    plan = state.get("plan") or {}
    necessity = {r["id"]: r.get("necessity") for r in requirements}
    unapplied = Counter(str(necessity.get(u["requirementId"])) for u in plan.get("unsatisfied") or [])
    open_uncertainty = [u for u in unresolved if u.get("kind") == "uncertainty" and not u.get("questionIds")]
    open_assumption = [u for u in unresolved if u.get("kind") == "assumption" and not u.get("questionIds")]

    # F. kept persons nobody confirmed anything about
    confirmed = {t for q in questions if q["status"] == "answered" and q.get("answer") != "unknown" for t in q.get("targets") or []}
    blind = [k["target"] for k in keeps if kinds.get(k["target"]) == "person" and k["target"] not in confirmed]

    # G. the answer's side against the decision, through the scorer's matching of targets (answers.json: system → answer id)
    card_of = (answers or {}).get("targets") or {}
    masked: dict[str, str] = {}
    for requirement in requirements:
        for target in requirement.get("targets") or []:
            if masked.get(target) != "required":
                masked[target] = str(requirement.get("necessity"))
    decided = {**{k["target"]: "keep" for k in keeps}, **masked}
    by_card: dict[str, set[str]] = {}
    for system, card in card_of.items():
        by_card.setdefault(card, set()).add(decided.get(system, "none"))
    cross: Counter[str] = Counter()
    exposed_blind = 0
    for side in ("mask", "keep"):
        for row in ((score or {}).get("targets") or {}).get(side, {}).values():
            for target in row.get("rows") or []:
                said = by_card.get(str(target.get("target")))
                if said is None:
                    continue
                word = "required" if "required" in said else "recommended" if "recommended" in said else "keep" if "keep" in said else "none"
                cross[f"{side}:{word}"] += 1
                if side == "mask" and target.get("lost") and any(card_of.get(system) == target.get("target") for system in blind):
                    exposed_blind += 1

    return {
        "status": status,
        "failed": status == "FAILED",
        "returned": len([e for e in checks if not e.get("ok")]),
        "returnedWith": dict(Counter(_named(prompts.M1_INVALID, issue) for issue in returned)),
        "noToolReplies": sum(1 for text in told if text == prompts.M1_NO_TOOL_CALL),
        "refused": dict(refused),
        "askCalls": len(calls),
        "cards": len({(q["round"], q.get("group") or q["id"]) for q in delivered}),
        "rows": len(delivered),
        "undelivered": dict(Counter(_named(prompts.M1_GATE, q.get("removedReason") or "") for q in own if q["status"] == "removed")),
        "renamed": len({(e.get("call"), e.get("factKey")) for e in events if e["kind"] == "renamed"}),  # rules m2a · m2b: questions delivered with a clashing option value renamed (design 37 ③)
        "typed": sum(1 for q in delivered if q.get("answer") == "other"),
        "unknown": sum(1 for q in delivered if q["status"] == "answered" and q.get("answer") == "unknown"),
        "deferred": sum(1 for q in delivered if q["status"] == "deferred"),
        "searchCalls": len(searches),
        "queries": sum(searches),
        "opened": sum(1 for c in tool_calls if c.get("tool") == "get_document"),
        "inspected": sum(1 for c in tool_calls if c.get("tool") == "inspect_visual"),
        "submissions": sum(1 for c in tool_calls if c.get("tool") == "finalize"),
        "outputTokens": sum(int(e.get("tokensOut") or 0) for e in replies),
        "largestReply": max((int(e.get("tokensOut") or 0) for e in replies), default=0),
        "slowestReplySec": round(max(took, default=0.0), 1),
        "analyses": len(analyses),
        "uncertainAnalyses": sum(1 for a in analyses if a.get("applicability") == "uncertain"),
        "referenceOnly": sum(1 for a in analyses if supports[a["id"]] and all(c.get("authority") == 3 for c in supports[a["id"]])),
        "unsupported": sum(1 for a in analyses if not supports[a["id"]]),
        "limits": dict(Counter(str(u.get("kind")) for u in unresolved)),
        "uncertaintyWithoutQuestion": len(open_uncertainty),
        "uncertaintyWithoutQuestionWhileCallsLeft": len(open_uncertainty) if len(calls) < question_calls else 0,
        "assumptionWithoutQuestion": len(open_assumption),
        "assumptionWithoutQuestionWhileCallsLeft": len(open_assumption) if len(calls) < question_calls else 0,
        "masks": dict(Counter(str(r.get("necessity")) for r in requirements)),
        "maskedTargets": len(masked),
        "keptTargets": len(keeps),
        "unapplied": dict(unapplied),
        "requiredWithoutStatute": sum(1 for r in requirements if r.get("necessity") == "required" and not any(c.get("authority") == 1 for a in r.get("derivedFrom") or [] for c in supports.get(a, []))),
        "keptWithoutConfirmedAnswer": len(blind),
        "keptWithoutConfirmedAnswerExposed": exposed_blind,
        "answerAgainstDecision": dict(cross),
    }


def totals(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts summed over runs, and for the things read per run the number of runs they occurred in."""
    out: dict[str, Any] = {"runs": len(rows), "failedRuns": sum(1 for r in rows if r["failed"]), "runsWithoutAnalystQuestion": sum(1 for r in rows if r["rows"] == 0)}
    for key in ("returned", "noToolReplies", "askCalls", "cards", "rows", "renamed", "typed", "unknown", "deferred", "searchCalls", "queries", "opened", "inspected", "submissions", "analyses", "uncertainAnalyses", "referenceOnly",
                "unsupported", "uncertaintyWithoutQuestion", "uncertaintyWithoutQuestionWhileCallsLeft", "assumptionWithoutQuestion", "assumptionWithoutQuestionWhileCallsLeft", "maskedTargets", "keptTargets", "requiredWithoutStatute", "keptWithoutConfirmedAnswer", "keptWithoutConfirmedAnswerExposed"):  # fmt: skip
        out[key] = sum(r[key] for r in rows)
    for key in ("returnedWith", "refused", "undelivered", "limits", "masks", "unapplied", "answerAgainstDecision"):
        merged: Counter[str] = Counter()
        for r in rows:
            merged.update(r[key])
        out[key] = dict(merged)
    out["queriesPerSearch"] = round(out["queries"] / out["searchCalls"], 2) if out["searchCalls"] else None
    out["largestReply"] = max((r["largestReply"] for r in rows), default=0)
    out["largestReplyShareOfLimit"] = round(out["largestReply"] / OUTPUT_LIMIT, 2)
    out["slowestReplySec"] = max((r["slowestReplySec"] for r in rows), default=0.0)
    out["runsWithExposedUnconfirmedKeep"] = sum(1 for r in rows if r["keptWithoutConfirmedAnswerExposed"])
    return out


def main(labels: list[str]) -> None:
    from paths import OUT, RUNS

    from privframe.core.infra.settings import CoreSettings
    from privframe.service.runner import RunManager

    settings = CoreSettings()
    manager = RunManager(settings, recover=False)  # reads only
    report: dict[str, Any] = {}
    try:
        for label in labels:
            path = RUNS / f"{label}.jsonl"
            records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path.exists() else []
            rows = []
            for record in records:
                case = manager.get(record["case"])
                read = lambda name: json.loads((case.dir / name).read_text(encoding="utf-8")) if (case.dir / name).exists() else None  # noqa: E731
                events = [json.loads(line) for line in (case.dir / "events.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
                state = manager.state(case)
                calls = int((record.get("params") or {}).get("analyst.max_question_rounds", 3))
                rows.append({"item": record["item"], "variant": record.get("variant"), "turn": record.get("turn"), "case": record["case"], **diagnose(state, events, status=record["status"], answers=read("answers.json"), score=read("score.json"), question_calls=calls)})
            split = {"base": [r for r in rows if not r["variant"]], "variants": [r for r in rows if r["variant"]]}
            report[label] = {"all": totals(rows), **{name: totals(part) for name, part in split.items()}, "runs": rows}
            print(f"\n== {label}: {len(rows)}회 ==")
            for name in ("all", "base", "variants"):
                print(f"[{name}] " + json.dumps(report[label][name], ensure_ascii=False))
    finally:
        manager.close()
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / ("m1-diagnostics.json" if labels == DEFAULT else f"m1-diagnostics.{'.'.join(labels)}.json")
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {out}")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parent))
    main(sys.argv[1:] or DEFAULT)
