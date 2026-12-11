"""Design 44 B: did the completion checks change what the analyst did (plan §7 조작 확인, free: reads saved runs).

For every run of a label with design 44's controls:
- the submission the checks sent back (the finalize call whose result is the checks' return text) and the gaps they
  named (the `legal_analyst/checks` validator event), the accepted submission and the gaps left on it
  (`completion_gaps` state event);
- what the analyst did between the return and the accepted submission: successful searches and readings, and the
  documents it opened then;
- per returned gap, whether it is gone from the accepted submission and how:
  K1 — gone when a successful search or reading followed the return;
  K2 — 열고 인용 (the analysis now cites a document opened after the return) · 이미 연 문헌 인용 (it now cites a
       document opened before) · 인용 뺌 (the analysis cites nothing now: the format check's linked-uncertainty rule
       takes over) · 분석 없어짐 · 남음;
  K3 — gone (a limit or analysis now links the question) or 남음;
- whether the treatments changed between the sent-back and the accepted submission ((target, scope) → mosaic/keep),
  so a check that moved a judgment is visible next to the gates;
- whether the analyses were rewritten after the return: for analyses in both submissions, the share whose
  conclusion changed, the mean text similarity of the grounds (difflib ratio, 1 = same text), and evidence IDs added
  or removed — opening the cited documents and resubmitting the same text would show as similarity ≈ 1;
- the status notice: runs where it was sent.

Usage (repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/harness/scripts/h44_checks.py LABEL [LABEL ...]
"""
from __future__ import annotations

import json
import sys
from difflib import SequenceMatcher
from collections import Counter
from pathlib import Path
from statistics import mean

from privframe.core.analyst import prompts
from privframe.core.analyst.agents import controls
from privframe.core.infra.settings import CoreSettings
from privframe.service.runner import RunManager

SET = "privframe-rag-v1"
OUT = Path(__file__).resolve().parents[1] / "44-records" / "metrics"
AGENT = "legal_analyst"
ACCEPTED = "제출이 접수됨."
RETURN_HEAD = prompts.M44_CHECKS_RETURNED.split("{issues}")[0].strip()


def args_of(event: dict) -> dict:
    args = event.get("args")
    return json.loads(args) if isinstance(args, str) else (args or {})


def treatments(submission: dict) -> dict[str, str]:
    """(target, scope) → mosaic for every mask of a submission; anything not listed is kept."""
    return {f"{target}|{m.get('scope')}": "mosaic" for d in submission.get("decisions") or [] if d.get("treatment") == "mask"
            for target in d.get("targets") or [] for m in d.get("masks") or []}  # fmt: skip


def doc_of(ref: str) -> str:
    return str(ref).split("#", 1)[0]


def run_row(events: list[dict], state: dict) -> dict:
    mine = [e for e in events if e.get("agent") == AGENT]
    results = {e.get("call"): e for e in mine if e.get("kind") == "tool.result"}
    calls = [e for e in mine if e.get("kind") == "tool.call"]
    finals = [(e, str((results.get(e.get("call")) or {}).get("text") or (results.get(e.get("call")) or {}).get("summary") or "")) for e in calls if e.get("tool") == "finalize"]
    sent_back = next(((e, text) for e, text in finals if text.startswith(RETURN_HEAD)), None)
    accepted = next(((e, text) for e, text in finals if text == ACCEPTED), None)
    checks = [e for e in events if e.get("kind") == "validator" and e.get("node") == f"{AGENT}/checks"]
    left = [e for e in events if e.get("kind") == "state" and e.get("channel") == "completion_gaps"]
    notes = [e for e in events if e.get("kind") == "state" and e.get("channel") == "status_note"]
    row: dict = {"notes": len(notes), "checked": bool(checks), "returned": sent_back is not None, "accepted": accepted is not None,
                 "gapsLeft": (left[-1].get("gaps") or []) if left else None}  # fmt: skip
    if sent_back is None:
        return row
    returned_gaps = next((e.get("gaps") or [] for e in checks if not e.get("ok")), [])
    seqs = [int(e.get("seq") or 0) for e in mine]
    start = int((results.get(sent_back[0].get("call")) or {}).get("seq") or 0)
    end = int(accepted[0].get("seq") or 0) if accepted else max(seqs, default=0)
    between = [e for e in calls if start < int(e.get("seq") or 0) < end and e.get("tool") != "finalize"]
    ok = lambda e: str((results.get(e.get("call")) or {}).get("ok")) in ("True", "true")  # noqa: E731
    hits = lambda e: controls.HITS.search(str((results.get(e.get("call")) or {}).get("summary") or "").split("\n", 1)[0])  # noqa: E731
    searches = [e for e in between if e.get("tool") == "search_law" and ok(e) and (m := hits(e)) and int(m.group(1)) > 0]
    reads = [e for e in between if e.get("tool") == "get_document" and ok(e)]
    opened_after = {doc_of(args_of(e).get("ref")) for e in reads}
    opened_before = {doc_of(args_of(e).get("ref")) for e in calls if e.get("tool") == "get_document" and int(e.get("seq") or 0) < start and ok(e)}
    evidence = state.get("evidence") or {}
    final = args_of(accepted[0]) if accepted else {}
    analyses = {a["id"]: a for a in final.get("analyses") or []}
    left_keys = {(g.get("check"), g.get("analysis"), g.get("question"), g.get("kind")) for g in (row["gapsLeft"] or [])}
    outcomes = []
    for g in returned_gaps:
        key = (g.get("check"), g.get("analysis"), g.get("question"), g.get("kind"))
        if g["check"] == "K2":
            a = analyses.get(g.get("analysis"))
            if a is None:
                how = "분석 없어짐"
            else:
                docs = {str((evidence.get(x["evidence_id"]) or {}).get("doc_id")) for x in a.get("authorities") or []}
                how = ("인용 뺌" if not docs else "열고 인용" if docs & opened_after else "이미 연 문헌 인용" if docs & opened_before else "남음")
        else:
            how = "남음" if key in left_keys else "사라짐"
        outcomes.append({"check": g["check"], "kind": g.get("kind"), "how": how})
    first = {a["id"]: a for a in args_of(sent_back[0]).get("analyses") or []}
    both = [k for k in first if k in analyses]
    cited = lambda a: {x["evidence_id"] for x in a.get("authorities") or []}  # noqa: E731
    rewrite = {"analyses": len(both), "conclusionChanged": sum(1 for k in both if first[k].get("conclusion_ko") != analyses[k].get("conclusion_ko")),
               "groundsSimilarity": round(mean(SequenceMatcher(None, first[k].get("grounds_ko") or "", analyses[k].get("grounds_ko") or "").ratio() for k in both), 3) if both else None,
               "evidenceAdded": sum(len(cited(analyses[k]) - cited(first[k])) for k in both), "evidenceRemoved": sum(len(cited(first[k]) - cited(analyses[k])) for k in both)}  # fmt: skip
    before, after = treatments(args_of(sent_back[0])), treatments(final)
    moved = sorted(k for k in set(before) | set(after) if before.get(k, "keep") != after.get(k, "keep"))
    row.update(returnedGaps=returned_gaps, outcomes=outcomes, searchesAfter=len(searches), readsAfter=len(reads),
               openedAfter=sorted(opened_after), moved=moved, rewrite=rewrite)  # fmt: skip
    return row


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
                rows.append({"label": label, "item": item, "turn": run["turn"], "case": run["case"], "status": run["status"], **run_row(events, manager.state(case))})
    finally:
        manager.close()
    name = "+".join(labels)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"checks.{name}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    text = ["# 설계 44 B 조작 확인 (h44_checks.py가 만든 표)", ""]
    for label in labels:
        mine = [r for r in rows if r["label"] == label]
        back = [r for r in mine if r["returned"]]
        out = [o for r in back for o in r["outcomes"]]
        text += [f"## {label} ({len(mine)}회)", "",
                 f"- 상태 알림이 간 실행: {sum(1 for r in mine if r['notes'])}/{len(mine)}",
                 f"- K 반려된 실행: {len(back)}/{len(mine)} · 검사별 반려된 실행: " + " · ".join(f"{c} {sum(1 for r in back if any(g['check'] == c for g in r['returnedGaps']))}" for c in ("K1", "K2", "K3")),
                 f"- 반려 뒤 성공한 검색 / 열람 (반려된 실행 평균): {mean([r['searchesAfter'] for r in back]):.2f} / {mean([r['readsAfter'] for r in back]):.2f}" if back else "- 반려 뒤 조사: —",
                 f"- 반려 뒤 처리가 바뀐 실행: {sum(1 for r in back if r['moved'])}/{len(back)}" + (" — " + "; ".join(f"{r['item']} {r['turn']}회차 {r['moved']}" for r in back if r["moved"]) if any(r["moved"] for r in back) else ""),
                 (f"- 반려 뒤 분석 고쳐 씀 (두 제출에 모두 있는 분석 {sum(r['rewrite']['analyses'] for r in back)}개): 결론이 바뀐 분석 {sum(r['rewrite']['conclusionChanged'] for r in back)} · 근거 설명 유사도 평균 {mean([r['rewrite']['groundsSimilarity'] for r in back if r['rewrite']['groundsSimilarity'] is not None]):.3f} · 근거 ID 더함 {sum(r['rewrite']['evidenceAdded'] for r in back)} / 뺌 {sum(r['rewrite']['evidenceRemoved'] for r in back)}" if back else "- 반려 뒤 분석 고쳐 씀: —"),
                 f"- 남은 완료 빈 곳이 있는 실행: {sum(1 for r in mine if r['gapsLeft'])}/{sum(1 for r in mine if r['gapsLeft'] is not None)}", "",
                 "| 검사 | 반려한 빈 곳 | 결과 |", "|---|---|---|"]  # fmt: skip
        for c in ("K1", "K2", "K3"):
            these = [o for o in out if o["check"] == c]
            text.append(f"| {c} | {len(these)} | " + " · ".join(f"{how} {n}" for how, n in Counter(o["how"] for o in these).most_common()) + " |")
        text.append("")
    path = OUT / f"checks.{name}.md"
    path.write_text("\n".join(text), encoding="utf-8")
    print("\n".join(text))
    print("written", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
