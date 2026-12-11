"""Design 44 D: what the supervising grader found and what the analyst did after its return (plan §7 조작 확인 and
README §6.1, free: reads saved runs).

For every run of a label with the grader:
- the gradings (`grade` state events): verdict, criteria met or not, the gaps sent and those held back as
  directives, the packet size, a failed grading;
- the grader's return (the finalize call whose result is the grader's return text) and the accepted submission;
- 실질 변화 after the return (README §6.1 (b)): a successful new search, a document opened that was not opened before
  the return, a new question round, a visual re-check, a new analysis ID, a new evidence ID, a changed treatment;
  each counted, and whether any of them happened;
- 메움: per criterion, the gaps of grading 1 minus those of grading 2 (not below zero), summed, over the gaps of
  grading 1 — gaps are free text, so they are matched by criterion only (an approximation, stated in the table);
  and the criteria that failed in grading 1 and are met in grading 2;
- 채점과 gold: grading 1's verdict next to the run's scorer lines — a run is wrong when its exposure or over-masking is
  above 0 or its mask or keep judgment rate is below 1.

Usage (repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/harness/scripts/h44_grades.py LABEL [LABEL ...]
"""
from __future__ import annotations

import importlib.util
import json
import sys
from collections import Counter
from pathlib import Path
from statistics import mean, median

from privframe.core.analyst import prompts
from privframe.core.analyst.agents import controls
from privframe.core.infra.settings import CoreSettings
from privframe.service.runner import RunManager

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("h44_checks", HERE / "h44_checks.py")
checks = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(checks)

SET = "privframe-rag-v1"
OUT = HERE.parent / "44-records" / "metrics"
AGENT = "legal_analyst"
ACCEPTED = "제출이 접수됨."
RETURN_HEAD = prompts.M44_GRADER_RETURNED.split("{issues}")[0].strip()
CRITERIA = list(prompts.M44_RUBRIC)


def wrong(lines: dict) -> bool | None:
    if not lines:
        return None
    return (lines.get("gold.result.exposure") or 0) > 0 or (lines.get("gold.result.over") or 0) > 0 or (lines.get("gold.analysis.mask", 1) or 0) < 1 or (lines.get("gold.analysis.keep", 1) or 0) < 1


def run_row(events: list[dict], state: dict, lines: dict) -> dict:
    mine = [e for e in events if e.get("agent") == AGENT]
    results = {e.get("call"): e for e in mine if e.get("kind") == "tool.result"}
    text_of = lambda e: str((results.get(e.get("call")) or {}).get("text") or (results.get(e.get("call")) or {}).get("summary") or "")  # noqa: E731
    calls = [e for e in mine if e.get("kind") == "tool.call"]
    finals = [e for e in calls if e.get("tool") == "finalize"]
    sent_back = next((e for e in finals if text_of(e).startswith(RETURN_HEAD)), None)
    accepted = next((e for e in finals if text_of(e) == ACCEPTED), None)
    grades = [e for e in events if e.get("kind") == "state" and e.get("channel") == "grade"]
    grader_usd = sum(float(e.get("costUsd") or 0) for e in events if e.get("kind") == "llm" and e.get("agent") == controls.GRADER_AGENT)
    row: dict = {"grades": [{k: g.get(k) for k in ("round", "verdict", "criteria", "gaps", "held", "packet", "failed")} for g in grades],
                 "returned": sent_back is not None, "accepted": accepted is not None, "graderUsd": round(grader_usd, 4), "wrong": wrong(lines)}  # fmt: skip
    if sent_back is None:
        return row
    start = int((results.get(sent_back.get("call")) or {}).get("seq") or 0)
    end = int(accepted.get("seq") or 0) if accepted else max(int(e.get("seq") or 0) for e in mine)
    ok = lambda e: str((results.get(e.get("call")) or {}).get("ok")) in ("True", "true")  # noqa: E731
    between = [e for e in calls if start < int(e.get("seq") or 0) < end and e.get("tool") != "finalize"]
    before = [e for e in calls if int(e.get("seq") or 0) < start]
    hits = lambda e: controls.HITS.search(text_of(e).split("\n", 1)[0])  # noqa: E731
    new_searches = [e for e in between if e.get("tool") == "search_law" and ok(e) and (m := hits(e)) and int(m.group(1)) > 0]
    opened_before = {checks.doc_of(checks.args_of(e).get("ref")) for e in before if e.get("tool") == "get_document" and ok(e)}
    new_docs = {checks.doc_of(checks.args_of(e).get("ref")) for e in between if e.get("tool") == "get_document" and ok(e)} - opened_before
    asks = [e for e in between if e.get("tool") == "ask_user" and ok(e)]
    looks = [e for e in between if e.get("tool") == "inspect_visual" and ok(e)]
    first, final = checks.args_of(sent_back), checks.args_of(accepted) if accepted else {}
    ids = lambda sub: {a["id"] for a in sub.get("analyses") or []}  # noqa: E731
    evidence = lambda sub: {x["evidence_id"] for a in sub.get("analyses") or [] for x in a.get("authorities") or []}  # noqa: E731
    t0, t1 = checks.treatments(first), checks.treatments(final)
    moved = sorted(k for k in set(t0) | set(t1) if t0.get(k, "keep") != t1.get(k, "keep"))
    substance = {"searches": len(new_searches), "newDocs": len(new_docs), "asks": len(asks), "looks": len(looks),
                 "newAnalyses": len(ids(final) - ids(first)), "newEvidence": len(evidence(final) - evidence(first)), "moved": moved}  # fmt: skip
    row.update(substance=substance, substantive=any(v for k, v in substance.items()))
    return row


def fill(rows: list[dict]) -> tuple[str, str]:
    r1 = r2 = 0
    fixed = failed = 0
    for r in rows:
        g = {x["round"]: x for x in r["grades"]}
        if not r["returned"] or 1 not in g or 2 not in g:
            continue
        c1, c2 = Counter(x["criterion"] for x in g[1]["gaps"] or []), Counter(x["criterion"] for x in g[2]["gaps"] or [])
        r1 += sum(c1.values())
        r2 += sum(max(0, c1[c] - c2[c]) for c in c1)
        m1 = {c["id"]: c["met"] for c in g[1]["criteria"] or []}
        m2 = {c["id"]: c["met"] for c in g[2]["criteria"] or []}
        failed += sum(1 for c, met in m1.items() if not met)
        fixed += sum(1 for c, met in m1.items() if not met and m2.get(c))
    return (f"{r2 / r1:.2f} ({r2}/{r1})" if r1 else "—"), (f"{fixed / failed:.2f} ({fixed}/{failed})" if failed else "—")


def main(labels: list[str]) -> int:
    settings = CoreSettings()
    manager = RunManager(settings, recover=False)  # reads only
    rows = []
    try:
        for label in labels:
            for line in (settings.data_dir / "evalruns" / SET / "runs" / f"{label}.jsonl").read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                run = json.loads(line)
                case = manager.get(run["case"])
                events = [json.loads(x) for x in (case.dir / "events.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
                item = run["item"].split("/")[-1] + (f"@{run['variant']}" if run.get("variant") else "")
                rows.append({"label": label, "item": item, "turn": run["turn"], "case": run["case"], "status": run["status"], **run_row(events, manager.state(case), run.get("lines") or {})})
    finally:
        manager.close()
    name = "+".join(labels)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"grades.{name}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    text = ["# 설계 44 D 조작 확인 (h44_grades.py가 만든 표)", ""]
    for label in labels:
        mine = [r for r in rows if r["label"] == label]
        g1 = [next((g for g in r["grades"] if g["round"] == 1), None) for r in mine]
        g1 = [g for g in g1 if g]
        back = [r for r in mine if r["returned"]]
        sizes = [g["packet"].get("chars") or 0 for r in mine for g in r["grades"] if g.get("packet")]
        evid = [g["packet"].get("evidenceChars") or 0 for r in mine for g in r["grades"] if g.get("packet")]
        filled, fixed = fill(mine)
        sub = Counter(k for r in back for k, v in r["substance"].items() if v)
        crit = Counter(c["id"] for g in g1 for c in g["criteria"] or [] if not c["met"])
        pairs = [(any(g["round"] == 1 and g["verdict"] == "Steer" for g in r["grades"]), r["wrong"]) for r in mine if r["wrong"] is not None and r["grades"]]
        table = Counter(pairs)
        text += [f"## {label} ({len(mine)}회)", "",
                 f"- 채점: 1차 {len(g1)}회 · Steer {sum(1 for g in g1 if g['verdict'] == 'Steer')} · 채점 실패 {sum(1 for r in mine for g in r['grades'] if g.get('failed'))} · 2차 {sum(1 for r in mine for g in r['grades'] if g['round'] == 2)}회",
                 f"- 1차 빈 곳: 보냄 {sum(len(g['gaps'] or []) for g in g1)} · 처리 · 결론 지시로 걸러 둠 {sum(len(g['held'] or []) for g in g1)} · 2차 빈 곳 {sum(len(g['gaps'] or []) for r in mine for g in r['grades'] if g['round'] == 2)}",
                 "- 1차에서 충족되지 않은 기준: " + " · ".join(f"{c} {crit[c]}" for c in CRITERIA),
                 f"- 채점 되돌림 뒤 실질 변화가 있은 실행: {sum(1 for r in back if r['substantive'])}/{len(back)} · 종류별 실행 수: " + " · ".join(f"{k} {n}" for k, n in sub.most_common()),
                 f"- 메움 (기준 단위로 맞춤, 근사): 빈 곳 {filled} · 1차 미충족 기준이 2차 충족 {fixed}",
                 f"- 판단 묶음 글자 수: 중앙값 {median(sizes):,.0f} · 최대 {max(sizes):,} · 근거 원문 중앙값 {median(evid):,.0f}" if sizes else "- 판단 묶음: —",
                 f"- 채점 비용 / 실행: ${mean([r['graderUsd'] for r in mine]):.3f}" if mine else "",
                 f"- 1차 판정 대 gold 오류(노출 · 과잉 > 0 또는 가림 · 남김 판단율 < 1): Steer·오류 {table[(True, True)]} · Steer·정답 {table[(True, False)]} · AllGood·오류 {table[(False, True)]} · AllGood·정답 {table[(False, False)]}",
                 ""]  # fmt: skip
    path = OUT / f"grades.{name}.md"
    path.write_text("\n".join(text), encoding="utf-8")
    print("\n".join(text))
    print("written", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
