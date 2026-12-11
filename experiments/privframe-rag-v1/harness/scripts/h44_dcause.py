"""Design 44 D: where the differences against B come from, inside each run (free: reads saved runs, scores again
with the scorer's own functions; nothing is written to data/).

For every run of a label:
- the submissions that passed the format check, in order: the one the completion checks sent back (K), the one the
  grader sent back (grading 1), the accepted one;
- 필수 근거 인용률 of each of them, computed with `scoring.trace_sources` on the run with only its analyses replaced
  (the accepted one is computed the same way and checked against the official line), and the number of cited units;
- the treatments that moved between them, with the direction;
- every question the responder answered, whether it was asked before or after the grader's return (or the K return),
  and whether the scorer counts it on point, off point or set aside (`scoring` rules of 질문 적중률);
- (2026-12-12, design 44 follow-up) the gate errors of each submission at the treatment level: every system target the
  gold judges (`scoring.scored` boxes matched by `scoring.sightings`) whose answer is must_mask with nothing masked, or
  must_keep with something masked. The rule planner is deterministic, so a run with no moved treatment has the same
  plan at grading 1 as at the end; the final level is checked against the official lines (exposure · over-masking ·
  mask · keep rates) before the grading-1 level is read.

Usage (repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/harness/scripts/h44_dcause.py LABEL [LABEL ...]
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path
from statistics import mean

from privframe.core.analyst import knowledge, prompts
from privframe.core.infra.settings import CoreSettings
from privframe.service import goldset, scoring
from privframe.service.runner import RunManager

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("h44_checks", HERE / "h44_checks.py")
checks = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(checks)

SET = "privframe-rag-v1"
GOLD = HERE.parents[3] / "evalsets" / SET
OUT = HERE.parent / "44-records" / "metrics"
AGENT = "legal_analyst"
ACCEPTED = "제출이 접수됨."
K_HEAD = prompts.M44_CHECKS_RETURNED.split("{issues}")[0].strip()
G_HEAD = prompts.M44_GRADER_RETURNED.split("{issues}")[0].strip()
QID = re.compile(r"^- (Q\d+) ·", re.M)


def contract_analyses(submission: dict, evidence: dict) -> list[dict]:
    """The analyses as the scorer reads them: only what `scoring.cited` uses (citations and reasoning), built the way
    `casework_m1.to_contract` builds them."""
    out = []
    for item in submission.get("analyses") or []:
        cites = []
        for a in item.get("authorities") or []:
            found = evidence.get(a.get("evidence_id"))
            if found is not None:
                cites.append(knowledge.citation_of(found).model_copy(update={"use": a.get("use")}).wire())
        out.append({"id": item.get("id"), "reasoning": item.get("grounds_ko") or "", "citations": cites, "applicability": "settled", "targets": item.get("affected_targets") or []})
    return out


def cited_rate(gold, run: scoring.Run, submission: dict) -> tuple[float | None, int]:
    analyses = contract_analyses(submission, run.evidence)
    probe = replace(run, analyses=analyses, requirements=[])
    traced = scoring.trace_sources(gold, probe)
    units = len({c.get("id") for a in analyses for c in a["citations"] if c.get("use") not in ("contrary", "distinguished")})
    if not traced or "cited" not in traced["all"]:
        return None, units
    total = traced["all"]
    return (total["cited"] / total["needed"] if total["needed"] else None), units


def question_points(gold, run: scoring.Run) -> dict[str, str]:
    """Question id → on / off / aside, by the scorer's rule (scoring.facts)."""
    record = run.answers or {}
    rows = record.get("questions") or []
    checked = {q["id"] for q in run.questions if q.get("group") in scoring.CHECK_GROUPS}
    decisive, either = gold.decision_facts()
    out = {}
    for row in rows:
        if row.get("id") in checked or "cardFacts" not in row:
            continue
        facts = set(row["cardFacts"])
        out[row["id"]] = "on" if facts & decisive else "aside" if facts and facts <= either else "off"
    return out


def gate_errors(gold, run: scoring.Run, treated: dict[str, str]) -> list[str]:
    """Treatment-level gate errors: a judged target to cover with nothing masked, or a judged target to keep with
    anything masked (a body mask covers the face). Targets the gold leaves neutral are not judged."""
    at = {s.box: s.target for s in scoring.sightings(gold, run) if s.target}
    answers: dict[str, Counter] = defaultdict(Counter)
    for box, _klass, answer in scoring.scored(gold):
        if at.get(box):
            answers[at[box]][answer] += 1
    masked: dict[str, set[str]] = defaultdict(set)
    for key, how in treated.items():
        if how == "mosaic":
            target, part = key.split("|", 1)
            masked[target].add(part)
    errors = []
    for target, counts in sorted(answers.items()):
        answer = counts.most_common(1)[0][0]
        if answer == "must_mask" and not masked.get(target):
            errors.append(f"{target} 가릴 대상 유지")
        elif answer == "must_keep" and masked.get(target):
            errors.append(f"{target} 남길 대상 모자이크({'·'.join(sorted(masked[target]))})")
    return errors


def official_wrong(lines: dict) -> bool:
    """The gate rule of h44_grades.py: exposure or over-masking above 0, or a mask · keep rate below 1."""
    return (lines.get("gold.result.exposure") or 0) > 0 or (lines.get("gold.result.over") or 0) > 0 or (lines.get("gold.analysis.mask", 1) or 0) < 1 or (lines.get("gold.analysis.keep", 1) or 0) < 1  # fmt: skip


def run_row(events: list[dict], state: dict, case_dir: Path, gold) -> dict:
    mine = [e for e in events if e.get("agent") == AGENT]
    results = {e.get("call"): e for e in mine if e.get("kind") == "tool.result"}
    text_of = lambda e: str((results.get(e.get("call")) or {}).get("text") or (results.get(e.get("call")) or {}).get("summary") or "")  # noqa: E731
    seq_of = lambda e: int((results.get(e.get("call")) or {}).get("seq") or e.get("seq") or 0)  # noqa: E731
    finals = [e for e in mine if e.get("kind") == "tool.call" and e.get("tool") == "finalize"]
    k_back = next((e for e in finals if text_of(e).startswith(K_HEAD)), None)
    g_back = next((e for e in finals if text_of(e).startswith(G_HEAD)), None)
    accepted = next((e for e in finals if text_of(e) == ACCEPTED), None)
    passed = [e for e in finals if e in (k_back, g_back, accepted)]
    run = scoring.Run.from_case(case_dir, state)
    points = {}
    for name, event in (("first", passed[0] if passed else None), ("graded1", g_back), ("final", accepted)):
        if event is None:
            continue
        sub = checks.args_of(event)
        rate, units = cited_rate(gold, run, sub)
        treated = checks.treatments(sub)
        points[name] = {"cited": rate, "units": units, "treatments": treated, "gateErrors": gate_errors(gold, run, treated)}
    moved = {}
    if "graded1" in points and "final" in points:
        t0, t1 = points["graded1"]["treatments"], points["final"]["treatments"]
        moved = {k: f"{t0.get(k, 'keep')}→{t1.get(k, 'keep')}" for k in sorted(set(t0) | set(t1)) if t0.get(k, "keep") != t1.get(k, "keep")}
    # questions: which answered round each question came back in, against the return positions
    asks = [e for e in mine if e.get("kind") == "tool.call" and e.get("tool") == "ask_user" and (results.get(e.get("call")) or {}).get("ok")]
    g_seq = seq_of(g_back) if g_back else None
    k_seq = seq_of(k_back) if k_back else None
    when = {}
    for e in asks:
        s = seq_of(e)
        phase = "afterGrader" if g_seq is not None and s > g_seq else "afterK" if k_seq is not None and s > k_seq else "before"
        for q in QID.findall(text_of(e)):
            when.setdefault(q, phase)
    kinds = question_points(gold, run)
    split = Counter((when.get(q, "unknown"), kind) for q, kind in kinds.items())
    order = [n for n, e in (("K", k_back), ("G", g_back)) if e is not None]
    if k_back is not None and g_back is not None and seq_of(k_back) > seq_of(g_back):
        order = ["G", "K"]
    return {"points": {k: {kk: vv for kk, vv in v.items() if kk != "treatments"} for k, v in points.items()}, "moved": moved, "order": order,
            "questions": {f"{a}|{b}": n for (a, b), n in split.items()}}  # fmt: skip


def main(labels: list[str]) -> int:
    settings = CoreSettings()
    manager = RunManager(settings, recover=False)  # reads only
    rules = goldset.load_rules(GOLD)
    rows = []
    try:
        for label in labels:
            for line in (settings.data_dir / "evalruns" / SET / "runs" / f"{label}.jsonl").read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                record = json.loads(line)
                item_id = record["item"].split("/")[-1]
                gold = goldset.load(GOLD / item_id, rules, record.get("variant") or None)
                case = manager.get(record["case"])
                events = [json.loads(x) for x in (case.dir / "events.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
                item = item_id + (f"@{record['variant']}" if record.get("variant") else "")
                row = {"label": label, "item": item, "turn": record["turn"], "case": record["case"], "officialCited": (record.get("lines") or {}).get("gold.analysis.cited"),
                       "officialOnpoint": (record.get("lines") or {}).get("gold.analysis.onpoint"),
                       "officialWrong": official_wrong(record.get("lines") or {}), **run_row(events, manager.state(case), case.dir, gold)}  # fmt: skip
                rows.append(row)
    finally:
        manager.close()
    name = "+".join(labels)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"dcause.{name}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    text = ["# 설계 44 D 원인 분해 (h44_dcause.py가 만든 표)", ""]
    for label in labels:
        mine = [r for r in rows if r["label"] == label]
        base = [r for r in mine if r["officialCited"] is not None]
        check = [r for r in base if "final" in r["points"]]
        mismatch = [f"{r['item']} {r['turn']}" for r in check if r["points"]["final"]["cited"] is None or abs(r["points"]["final"]["cited"] - r["officialCited"]) > 1e-6]
        text += [f"## {label} ({len(mine)}회)", "", f"재계산 확인: 최종 제출의 인용률이 공식 줄과 같은 실행 {len(check) - len(mismatch)}/{len(check)}" + (f" (다름: {', '.join(mismatch)})" if mismatch else ""), ""]
        text += ["### 필수 근거 인용률 (기본 항목만 정의됨)", "", "| 항목 | 회차 | 반려 순서 | 첫 통과 제출 | 채점 1차 제출 | 최종 | 인용 단위 수 (첫 → 최종) |", "|---|---|---|---|---|---|---|"]
        fmt = lambda v: "—" if v is None else f"{v:.2f}"  # noqa: E731
        for r in base:
            p = r["points"]
            text.append(f"| {r['item']} | {r['turn']} | {'→'.join(r['order']) or '—'} | {fmt((p.get('first') or {}).get('cited'))} | {fmt((p.get('graded1') or {}).get('cited'))} | {fmt((p.get('final') or {}).get('cited'))} | {(p.get('first') or {}).get('units')} → {(p.get('final') or {}).get('units')} |")
        firsts = [r["points"]["first"]["cited"] for r in base if "first" in r["points"] and r["points"]["first"]["cited"] is not None]
        g1 = [r["points"]["graded1"]["cited"] for r in base if "graded1" in r["points"] and r["points"]["graded1"]["cited"] is not None]
        finals = [r["points"]["final"]["cited"] for r in base if "final" in r["points"] and r["points"]["final"]["cited"] is not None]
        text += ["", f"평균: 첫 통과 제출 {fmt(mean(firsts) if firsts else None)} · 채점 1차 제출 {fmt(mean(g1) if g1 else None)} · 최종 {fmt(mean(finals) if finals else None)}", ""]
        units_first = [r["points"]["first"]["units"] for r in mine if "first" in r["points"]]
        units_final = [r["points"]["final"]["units"] for r in mine if "final" in r["points"]]
        text += [f"인용 단위 수 평균 (24회 전부): 첫 통과 제출 {mean(units_first):.2f} · 최종 {mean(units_final):.2f}" if units_first and units_final else "", ""]
        moved = [(r["item"], r["turn"], r["moved"]) for r in mine if r["moved"]]
        text += ["### 채점 되돌림 전후로 바뀐 처리", ""] + [f"- {i} {t}회차: " + " · ".join(f"{k} {v}" for k, v in m.items()) for i, t, m in moved] + ([""] if moved else ["- 없음", ""])
        text += ["### 관문 오류 — 처리 수준 (가릴 대상 유지 · 남길 대상 모자이크)", ""]
        finals_ok = [r for r in mine if "final" in r["points"]]
        agree = sum(1 for r in finals_ok if bool(r["points"]["final"]["gateErrors"]) == r["officialWrong"])
        text.append(f"최종 제출: 처리 수준 오류 실행과 공식 줄 오류 실행(노출 · 과잉 > 0 또는 가림 · 남김 판단율 < 1)이 같은 실행 {agree}/{len(finals_ok)}")
        for name, label_ko in (("first", "첫 통과 제출"), ("graded1", "채점 1차 제출"), ("final", "최종 제출")):
            have = [r for r in mine if name in r["points"]]
            if have:
                wrong = [f"{r['item']} {r['turn']}회차" for r in have if r["points"][name]["gateErrors"]]
                text.append(f"- {label_ko}: 오류 있는 실행 {len(wrong)}/{len(have)}" + (f" ({', '.join(wrong)})" if wrong else ""))
        detail = [r for r in mine if any(r["points"].get(n, {}).get("gateErrors") for n in ("first", "graded1", "final")) or r["officialWrong"]]
        if detail:
            text += ["", "| 항목 | 회차 | 공식 줄 오류 | 첫 통과 | 채점 1차 | 최종 |", "|---|---|---|---|---|---|"]
            cell = lambda r, n: "—" if n not in r["points"] else (" · ".join(r["points"][n]["gateErrors"]) or "없음")  # noqa: E731
            for r in detail:
                text.append(f"| {r['item']} | {r['turn']} | {'있음' if r['officialWrong'] else '없음'} | {cell(r, 'first')} | {cell(r, 'graded1')} | {cell(r, 'final')} |")
        text.append("")
        q = Counter()
        for r in mine:
            q.update(r["questions"])
        phases = ("before", "afterK", "afterGrader", "unknown")
        text += ["### 질문: 언제 물었고 적중했나 (채점기 규칙)", "", "| 시점 | 적중 | 빗나감 | 세지 않음 | 적중률 |", "|---|---|---|---|---|"]
        for ph in phases:
            on, off, aside = q[f"{ph}|on"], q[f"{ph}|off"], q[f"{ph}|aside"]
            if on + off + aside:
                text.append(f"| {ph} | {on} | {off} | {aside} | {on / (on + off):.3f} |" if on + off else f"| {ph} | {on} | {off} | {aside} | — |")
        text.append("")
    path = OUT / f"dcause.{name}.md"
    path.write_text("\n".join(text), encoding="utf-8")
    print("\n".join(text))
    print("written", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
