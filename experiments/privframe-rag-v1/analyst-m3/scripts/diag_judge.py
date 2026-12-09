"""Design 38 §5.3: the new judge diag-v1 (E1-3 · E2-1 · E2-2 · E2-3 · E3-1 · E3-2 · E3-3 · E4-2), one call per run.

The code lists the units to be judged (plan §5.1; what code can decide, it decides and leaves out of the call):
- same_fact: an undelivered row (not the ones refused as already asked) with the rows delivered in later calls about
  the same target set but under another fact_key (a later row with the same fact_key and targets is a match by code);
- identity_relation: every delivered row;
- key_pair: two delivered rows under one fact_key whose question texts differ;
- dedup: a row refused as already asked, with the row it was refused for;
- answer_use: an analysis that names answers (question_ids), and a decision whose analyses name answers;
- unconfirmed: every analysis;
- inconsistencies: the whole submission;
- extra: every analysis the issue judge matched to no gold issue ("unmatched").
Before the call, each unit's inputs are checked (REQUIRED); a unit that lacks one is not judged and counts as an
evaluation-tool error (E0-2d). The judge reads the record only: no condition name, no prompt text, no gold.

Writes <case>/diag-judge.json, the raw calls to <case>/diag-judge.raw.jsonl, and a summary per call to
data/evalruns/privframe-rag-v1/analysis/diag-judge.<labels>.json.

Usage (repository root): uv run --no-sync python experiments/privframe-rag-v1/analyst-m3/scripts/diag_judge.py <label> [...] [--model gpt-5.4-mini] [--file diag-judge.json] [--case <id>] [--yes]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
sys.path.insert(0, str(HERE))
from paths import CASES, OUT, RUNS  # noqa: E402

ASKED = re.compile(r"^이미 질문한 사실관계임: (Q\d+)")
TARGET = re.compile(r"(?:person|plate|text)-\d+", re.ASCII)
KINDS = ("same_fact", "identity_relation", "key_pair", "dedup", "answer_use", "unconfirmed", "extra")
# what each kind of unit must have before it is judged (§0.2 ②)
REQUIRED = {
    "same_fact": ("row", "candidates"), "identity_relation": ("row",), "key_pair": ("a", "b"), "dedup": ("row", "earlier"),
    "answer_use": ("item", "answers"), "unconfirmed": ("analysis",), "extra": ("analysis",),
}  # fmt: skip


def bare(row: dict[str, Any]) -> str:
    key = str(row.get("factKey") or "")
    targets = row.get("targets") or []
    return key[len(targets[0]) + 1 :] if targets and key.startswith(f"{targets[0]}.") else key


def answer_text(row: dict[str, Any]) -> str:
    value = row.get("answer")
    if value in (None, ""):
        return "(답 없음)"
    if value == "unknown":
        return "모름"
    if value == "later":
        return "나중에"
    if value == "other":
        return f"기타(직접 입력): {row.get('answerText') or row.get('otherText') or ''}"
    label = next((o.get("label") for o in row.get("options") or [] if o.get("value") == value), None)
    return f"{value} ({label})" if label else str(value)


def line(row: dict[str, Any]) -> dict[str, Any]:
    out = {"id": row["id"], "call": row.get("round"), "fact_key": bare(row), "targets": row.get("targets") or [], "question": row.get("prompt"), "purpose": row.get("basis"),
           "options": [f"{o.get('value')}: {o.get('label')}" for o in row.get("options") or []]}  # fmt: skip
    if row.get("status") == "removed":
        out["undelivered"] = row.get("removedReason") or ""
    else:
        out["answer"] = answer_text(row)
    return out


def first_message(directory: Path, messages: list[Any]) -> str:
    path = directory / "analyst" / "first-model-input.json"
    if path.exists():
        return str(json.loads(path.read_text(encoding="utf-8")).get("human_text") or "")
    first = next((m for m in messages if m.type == "human"), None)
    return str(first.content) if first is not None else ""


def units_of(state: dict[str, Any], submission: dict[str, Any], unmatched: list[str]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The units to judge, and what the code decided by itself."""
    rows = state.get("questions") or []
    delivered = [r for r in rows if r.get("status") != "removed"]
    removed = [r for r in rows if r.get("status") == "removed"]
    by_id = {r["id"]: r for r in rows}
    units: list[dict[str, Any]] = []
    decided: dict[str, Any] = {"sameFactByCode": [], "notRetried": [], "keyWithTarget": [], "identicalPairs": 0}

    def add(kind: str, **body: Any) -> None:
        units.append({"unit": f"U{len(units) + 1}", "kind": kind, **body})

    for row in removed:
        if ASKED.match(str(row.get("removedReason") or "")):
            earlier = by_id.get(ASKED.match(str(row["removedReason"])).group(1))
            add("dedup", row=line(row), earlier=line(earlier) if earlier else None)
            continue
        later = [r for r in delivered if (r.get("round") or 0) > (row.get("round") or 0) and sorted(r.get("targets") or []) == sorted(row.get("targets") or [])]
        same = [r for r in later if bare(r) == bare(row)]
        if same:
            decided["sameFactByCode"].append({"row": row["id"], "match": same[0]["id"]})
        elif later:
            add("same_fact", row=line(row), candidates=[line(r) for r in later])
        else:
            decided["notRetried"].append(row["id"])
    for row in delivered:
        add("identity_relation", row=line(row))
        if TARGET.search(bare(row)):
            decided["keyWithTarget"].append(row["id"])
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in delivered:
        groups.setdefault(bare(row), []).append(row)
    for rows_of_key in groups.values():
        distinct: dict[str, dict[str, Any]] = {}
        for row in rows_of_key:
            text = TARGET.sub("@", " ".join(str(row.get("prompt") or "").split()))
            distinct.setdefault(text, row)
        decided["identicalPairs"] += len(rows_of_key) * (len(rows_of_key) - 1) // 2 - len(distinct) * (len(distinct) - 1) // 2
        variants = list(distinct.values())
        for i in range(len(variants)):
            for j in range(i + 1, len(variants)):
                add("key_pair", a=line(variants[i]), b=line(variants[j]))
    analyses = submission.get("analyses") or []
    decisions = submission.get("decisions") or []
    named = {a["id"]: [q for q in a.get("question_ids") or [] if q in by_id] for a in analyses}
    for analysis in analyses:
        if named.get(analysis["id"]):
            add("answer_use", item={"analysis": analysis["id"], "issue": analysis.get("issue_ko"), "conclusion": analysis.get("conclusion_ko"), "grounds": analysis.get("grounds_ko"), "affected_targets": analysis.get("affected_targets")},
                answers=[line(by_id[q]) for q in named[analysis["id"]]])  # fmt: skip
    for n, decision in enumerate(decisions, 1):
        used = sorted({q for a in decision.get("analysis_ids") or [] for q in named.get(a, [])})
        if used:
            add("answer_use", item={"decision": f"D-{n}", "targets": decision.get("targets"), "treatment": decision.get("treatment"), "reason": decision.get("reason_ko"), "analysis_ids": decision.get("analysis_ids")},
                answers=[line(by_id[q]) for q in used])  # fmt: skip
    for analysis in analyses:
        add("unconfirmed", analysis=analysis["id"])
    for analysis_id in unmatched:
        if any(a["id"] == analysis_id for a in analyses):
            add("extra", analysis=analysis_id)
    return units, decided


def material(first: str, state: dict[str, Any], submission: dict[str, Any], units: list[dict[str, Any]]) -> str:
    rows = state.get("questions") or []
    facts = [{"key": f.get("key"), "value": f.get("value"), "text": f.get("text") or f.get("label")} for f in state.get("facts") or []]
    decisions = [{"id": f"D-{n}", **{k: v for k, v in d.items() if k != "cues"}} for n, d in enumerate(submission.get("decisions") or [], 1)]
    limits = [{"id": f"L-{n}", **limit} for n, limit in enumerate(submission.get("limits") or [], 1)]
    analyses = [{k: v for k, v in a.items() if k != "authorities"} | {"authorities": [{"evidence_id": x.get("evidence_id"), "use": x.get("use")} for x in a.get("authorities") or []]} for a in submission.get("analyses") or []]
    record = {"첫 메시지": first, "질문 줄": [line(r) for r in rows], "확인된 사실": facts, "최종 제출": {"analyses": analyses, "decisions": decisions, "limits": limits}}
    listed = "\n".join(json.dumps(u, ensure_ascii=False) for u in units) or "(없음)"
    return f"[기록]\n{json.dumps(record, ensure_ascii=False, indent=1)}\n\n[판단 단위] {len(units)}개 — 단위마다 한 항목\n{listed}"


def missing_inputs(units: list[dict[str, Any]]) -> list[str]:
    return [f"{u['unit']}:{k}" for u in units for k in REQUIRED.get(u["kind"], ()) if not u.get(k)]


def parse(reply: dict[str, Any], units: list[dict[str, Any]]) -> dict[str, Any]:
    wanted = {u["unit"]: u["kind"] for u in units}
    got: dict[str, dict[str, Any]] = {}
    for kind in KINDS:
        for row in reply.get(kind) or []:
            if isinstance(row, dict) and wanted.get(str(row.get("unit"))) == kind:
                got[str(row["unit"])] = {**row, "kind": kind}
    lost = sorted(set(wanted) - set(got), key=lambda u: int(u[1:]))
    return {"verdicts": got, "inconsistencies": [r for r in reply.get("inconsistencies") or [] if isinstance(r, dict)], "missing": lost}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("labels", nargs="+")
    parser.add_argument("--model", default="gpt-5.4", help="V4 검증은 gpt-5.4로 했다 (조정 표본에서 mini가 일관되지 않아 올림)")
    parser.add_argument("--effort", default="medium", help="reasoning_effort (조정 1차는 지정 없이 돌려 추론 0이었다)")
    parser.add_argument("--file", default="diag-judge.json")
    parser.add_argument("--case", action="append")
    parser.add_argument("--dump", help="이 케이스의 판정 입력을 출력만 한다 (무료)")
    parser.add_argument("--workers", type=int, default=4, help="동시에 부르는 판정 수 (판정 내용과 무관, 속도만)")
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args()
    from m3_records import conversation

    from privframe.core.infra.settings import CoreSettings
    from privframe.harness.goldaudit import ask, usd
    from privframe.harness.prompts import DIAG_JUDGE_CRITERIA as CRITERIA
    from privframe.harness.prompts import DIAG_JUDGE_PROMPT as PROMPT
    from privframe.service.runner import RunManager

    records = [json.loads(x) for label in args.labels for x in (RUNS / f"{label}.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    if args.case:
        records = [r for r in records if r["case"] in args.case]
    manager = RunManager(CoreSettings(), recover=False)  # reads only

    def prepared(record: dict[str, Any]) -> tuple[Path, list[dict[str, Any]], dict[str, Any], str]:
        directory = CASES / record["case"]
        state = manager.state(manager.get(record["case"]))
        kept = directory / "analyst" / "m1-submissions.json"
        submission = json.loads(kept.read_text(encoding="utf-8"))[-1] if kept.exists() else {}
        judged = next((directory / name for name in ("issue-judge.json", "issue-judge.29.json", "issue-judge.38.json") if (directory / name).exists()), None)
        unmatched = json.loads(judged.read_text(encoding="utf-8")).get("unmatched") or [] if judged else []
        units, decided = units_of(state, submission, unmatched)
        decided["issueJudge"] = judged.name if judged else None
        return directory, units, decided, material(first_message(directory, conversation(manager.saver, record["case"])), state, submission, units)

    if args.dump:
        record = next(r for r in records if r["case"] == args.dump)
        _, units, decided, text = prepared(record)
        print(text)
        print(json.dumps(decided, ensure_ascii=False))
        manager.close()
        return 0
    print(f"실행 {len(records)} · 판정 모델 {args.model} · 기준 {CRITERIA} · 결과 {args.file} (유료)")
    if not args.yes:
        print("실행하려면 --yes")
        manager.close()
        return 2
    spent = {"in": 0, "out": 0}
    sha = hashlib.sha256(PROMPT.encode()).hexdigest()[:16]

    def one(record: dict[str, Any]) -> dict[str, Any]:
        directory, units, decided, text = prepared(record)
        base = {"label": record["label"], "item": record["item"], "variant": record.get("variant"), "turn": record.get("turn"), "case": record["case"]}
        lacking = missing_inputs(units)
        judge = [u for u in units if f"{u['unit']}:" not in " ".join(lacking)]
        verdict: dict[str, Any] | None = None
        errors: list[str] = []
        for _ in range(3):  # json_object; a reply that leaves units out is asked again and the most complete kept
            try:
                got = parse(ask(f"{PROMPT}\n\n{text}", [], spent, args.model, max_tokens=16000, raw=directory / f"{Path(args.file).stem}.raw.jsonl", effort=args.effort), judge)
            except Exception as error:  # noqa: BLE001
                errors.append(f"{type(error).__name__}: {error}"[:200])
                continue
            if verdict is None or len(got["missing"]) < len(verdict["missing"]):
                verdict = got
            if not verdict["missing"]:
                break
        saved = {"model": args.model, "effort": args.effort, "criteria": CRITERIA, "promptSha": sha, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "units": units, "decided": decided, "lackingInputs": lacking, "errors": errors, **(verdict or {"verdicts": {}, "inconsistencies": [], "missing": [u["unit"] for u in judge]})}
        (directory / args.file).write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
        return {**base, "units": len(units), "missing": len(saved["missing"]), "lacking": len(lacking), "error": None if verdict else (errors[-1] if errors else "no reply")}

    try:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            rows = list(pool.map(one, records))
    finally:
        manager.close()
    summary = {"model": args.model, "effort": args.effort, "criteria": CRITERIA, "promptSha": sha, "runs": len(rows), "errors": sum(1 for r in rows if r["error"]), "unitsMissing": sum(r["missing"] for r in rows), "inputsLacking": sum(r["lacking"] for r in rows), "usd": usd(spent) if args.model == "gpt-5.4" else round(spent["in"] * 0.75 / 1e6 + spent["out"] * 4.5 / 1e6, 4), "rows": rows}
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / f"{Path(args.file).stem}.{'+'.join(args.labels)}.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"실행 {summary['runs']} · 실패 {summary['errors']} · 빠진 단위 {summary['unitsMissing']} · 입력 부족 {summary['inputsLacking']} · ${summary['usd']} → {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
