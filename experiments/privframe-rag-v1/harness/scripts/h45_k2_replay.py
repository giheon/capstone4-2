"""Design 45 B1: configuration B′ (B without K2: effort high + K1 + K3 + status notice) estimated from the saved B
runs (free: reads saved runs, scores again with the scorer's own functions; nothing is written to data/).

K2 acts only inside submit(): nothing the analyst reads before its first submission mentions K2 (the status notice
lists the opened documents but asks nothing of them). So every saved B run falls in one of three classes:
- exact, same as B: no K return, or a K return without K2 (K1/K3 only) — B′ would have sent back the same gaps;
- exact, first submission: a K return with K2 only — B′ accepts the first submission that passed the format check.
  Its cited rate (base items only) and treatment-level gate errors are computed on it; the cost and time after it
  (the analyst's model calls between the returned and the accepted finalize result, and the responder's share for
  any question asked then) are what B′ saves;
- approximate: a K return with K2 and K1 and/or K3 — B′ would still have returned, with a different message, so what
  the analyst would then have done is unknown. The real outcome is kept; the saving is estimated as the model calls
  after the return whose tool calls were all openings of documents the K2-flagged analyses already cited (the
  openings K2 asked for). The fresh input those openings added to later calls is not counted, so the saving is a low
  estimate.

Also: the K2 property B′ gives up — runs whose accepted submission would have an analysis citing no opened
document (exactly known for the exact classes, the returned K2 gaps for the approximate class).

Usage (repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/harness/scripts/h45_k2_replay.py LABEL [E_LABEL]
(E_LABEL defaults to h44-e and is read only for its mean cost and time.)
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from statistics import mean

from privframe.core.infra.settings import CoreSettings
from privframe.service import goldset, scoring
from privframe.service.runner import RunManager

HERE = Path(__file__).resolve().parent


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checks = _load("h44_checks")
dcause = _load("h44_dcause")

SET = "privframe-rag-v1"
GOLD = HERE.parents[3] / "evalsets" / SET
OUT = HERE.parent / "45-records" / "metrics"
AGENT = "legal_analyst"
ACCEPTED = "제출이 접수됨."
CHECKS_RECORD = HERE.parent / "44-records" / "metrics"


def result_text(results: dict, event: dict) -> str:
    found = results.get(event.get("call")) or {}
    return str(found.get("text") or found.get("summary") or "")


def run_row(record: dict, events: list[dict], state: dict, case_dir: Path, gold, fired: list[str]) -> dict:
    mine = [e for e in events if e.get("agent") == AGENT]
    results = {e.get("call"): e for e in mine if e.get("kind") == "tool.result"}
    finals = [e for e in mine if e.get("kind") == "tool.call" and e.get("tool") == "finalize"]
    k_back = next((e for e in finals if result_text(results, e).startswith(checks.RETURN_HEAD)), None)
    accepted = next((e for e in finals if result_text(results, e) == ACCEPTED), None)
    usd = float(record.get("costUsd") or 0) + float(record.get("responderUsd") or 0)
    seconds = float(record.get("seconds") or 0)
    k2 = "K2" in fired
    klass = "exact-same" if not k2 else "exact-first" if set(fired) == {"K2"} else "approx"
    row = {"klass": klass, "fired": fired, "usd": usd, "seconds": seconds, "usdPrime": usd, "secondsPrime": seconds, "savedUsd": 0.0, "savedSeconds": 0.0}
    if not k2 or k_back is None or accepted is None:
        return row
    run = scoring.Run.from_case(case_dir, state)
    first, final = checks.args_of(k_back), checks.args_of(accepted)
    t_back = int((results.get(k_back.get("call")) or {}).get("t") or 0)
    t_acc = int((results.get(accepted.get("call")) or {}).get("t") or 0)
    s_back = int((results.get(k_back.get("call")) or {}).get("seq") or 0)
    s_acc = int((results.get(accepted.get("call")) or {}).get("seq") or 0)
    after = [e for e in events if s_back < int(e.get("seq") or 0) <= s_acc]
    llm_after = [e for e in after if e.get("kind") == "llm"]
    asks = [e for e in mine if e.get("kind") == "tool.call" and e.get("tool") == "ask_user" and str((results.get(e.get("call")) or {}).get("ok")) in ("True", "true")]
    asks_after = [e for e in asks if s_back < int(e.get("seq") or 0) <= s_acc]
    responder_share = float(record.get("responderUsd") or 0) * (len(asks_after) / len(asks)) if asks else 0.0
    t_first, t_final = checks.treatments(first), checks.treatments(final)
    row.update(
        treatmentsChanged=sorted(k for k in set(t_first) | set(t_final) if t_first.get(k, "keep") != t_final.get(k, "keep")),
        citedFirst=dcause.cited_rate(gold, run, first)[0], citedFinal=dcause.cited_rate(gold, run, final)[0],
        gateFirst=dcause.gate_errors(gold, run, t_first), gateFinal=dcause.gate_errors(gold, run, t_final),
        asksAfter=len(asks_after), k2Gaps=sum(1 for g in record.get("_returned", []) if g.get("check") == "K2"),
    )  # fmt: skip
    if klass == "exact-first":
        saved_usd = sum(float(e.get("costUsd") or 0) for e in llm_after) + responder_share
        saved_s = max(0, t_acc - t_back) / 1000
        row.update(savedUsd=saved_usd, savedSeconds=saved_s, method="반려 결과 뒤 ~ 접수 결과까지의 모델 호출 비용(+응답기 몫) · 경과 시간")
    else:
        # documents the K2-flagged analyses cited in the returned submission
        evidence = state.get("evidence") or {}
        flagged = {g.get("analysis") for g in record.get("_returned", []) if g.get("check") == "K2"}
        docs = set()
        for a in first.get("analyses") or []:
            if a.get("id") in flagged:
                for x in a.get("authorities") or []:
                    found = evidence.get(x.get("evidence_id")) or {}
                    docs.add(str(found.get("doc_id") or checks.doc_of(x.get("evidence_id"))))
        # attribute every tool call after the return to the model call that emitted it (the latest analyst model event)
        emitted: dict[int, list[dict]] = {}
        current = None
        for e in after:
            if e.get("kind") == "llm" and e.get("node") == f"{AGENT}/model":
                current = int(e.get("seq") or 0)
                emitted.setdefault(current, [])
            elif e.get("kind") == "tool.call" and e.get("agent") == AGENT and current is not None:
                emitted[current].append(e)
        is_k2_open = lambda e: e.get("tool") == "get_document" and checks.doc_of(checks.args_of(e).get("ref")) in docs  # noqa: E731
        removable = [s for s, calls in emitted.items() if calls and all(is_k2_open(c) for c in calls)]
        by_seq = {int(e.get("seq") or 0): e for e in llm_after}
        saved_usd = sum(float(by_seq[s].get("costUsd") or 0) for s in removable)
        saved_s = sum(int(by_seq[s].get("ms") or 0) for s in removable) / 1000
        opens_after = [c for calls in emitted.values() for c in calls if c.get("tool") == "get_document"]
        row.update(savedUsd=saved_usd, savedSeconds=saved_s, k2Opens=sum(1 for c in opens_after if is_k2_open(c)), opensAfter=len(opens_after),
                   removableCalls=len(removable), modelCallsAfter=sum(1 for e in llm_after if e.get("node") == f"{AGENT}/model"),
                   method="반려 뒤 모델 호출 가운데 낸 도구 호출이 모두 'K2가 짚은 분석이 이미 인용한 문헌의 열람'인 호출의 비용 · 시간 (낮게 잡은 추정)")  # fmt: skip
    row["usdPrime"] = usd - row["savedUsd"]
    row["secondsPrime"] = seconds - row["savedSeconds"]
    return row


def main(label: str, e_label: str = "h44-e") -> int:
    settings = CoreSettings()
    manager = RunManager(settings, recover=False)  # reads only
    rules = goldset.load_rules(GOLD)
    fired_by = {}
    for line in (CHECKS_RECORD / f"checks.{label}.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            c = json.loads(line)
            fired_by[c["case"]] = (sorted({g["check"] for g in c.get("returnedGaps") or []}), c.get("returnedGaps") or [], c.get("gapsLeft"))
    runs_dir = settings.data_dir / "evalruns" / SET / "runs"
    rows = []
    try:
        for line in (runs_dir / f"{label}.jsonl").read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            record = json.loads(line)
            item_id = record["item"].split("/")[-1]
            gold = goldset.load(GOLD / item_id, rules, record.get("variant") or None)
            case = manager.get(record["case"])
            events = [json.loads(x) for x in (case.dir / "events.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
            fired, returned, left = fired_by.get(record["case"], ([], [], None))
            record["_returned"] = returned
            item = item_id + (f"@{record['variant']}" if record.get("variant") else "")
            row = {"item": item, "turn": record["turn"], "case": record["case"], "base": record.get("variant") in (None, ""),
                   "officialCited": (record.get("lines") or {}).get("gold.analysis.cited"), "gapsLeftB": left,
                   **run_row(record, events, manager.state(case), case.dir, gold, fired)}  # fmt: skip
            rows.append(row)
        e_runs = [json.loads(x) for x in (runs_dir / f"{e_label}.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    finally:
        manager.close()
    e_usd = mean(float(r.get("costUsd") or 0) + float(r.get("responderUsd") or 0) for r in e_runs)
    e_s = mean(float(r.get("seconds") or 0) for r in e_runs)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"k2-replay.{label}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")

    fmt = lambda v: "—" if v is None else f"{v:.2f}"  # noqa: E731
    names = {"exact-same": "정확 (B와 같음)", "exact-first": "정확 (첫 제출 접수)", "approx": "근사"}
    n = {k: sum(1 for r in rows if r["klass"] == k) for k in names}
    exact = n["exact-same"] + n["exact-first"]
    b_usd, b_s = mean(r["usd"] for r in rows), mean(r["seconds"] for r in rows)
    p_usd, p_s = mean(r["usdPrime"] for r in rows), mean(r["secondsPrime"] for r in rows)
    k2_runs = [r for r in rows if "K2" in r["fired"]]
    text = [
        "# 설계 45 B1 — K2를 뺀 구성 B′의 재생 추정 (h45_k2_replay.py가 만든 표)", "",
        f"대상: 저장된 `{label}` {len(rows)}회. B′ = effort high + K1 + K3 + 답변 뒤 상태 알림(K2 검사 없음). 유료 호출 없음.", "",
        "## 요약", "",
        f"- **정확한 재구성 {exact}회 + 근사 {n['approx']}회.** 정확: K 반려가 없거나 K2 없이 반려된 실행 {n['exact-same']}회(B′ = B), K2만 걸린 실행 {n['exact-first']}회(B′는 첫 제출을 접수). 근사: K2와 K1 · K3가 함께 걸린 실행 {n['approx']}회(반려 글이 달라지므로 이후 행동을 알 수 없어 실제 결과를 그대로 두었다).",
        "- **결과 줄은 같다고 단정하지 않는다.** 정확한 실행에서는 처리 · 인용률을 아래 표처럼 직접 계산했다. 근사 실행의 결과는 B의 실제 값이고 B′에서 같다는 보장은 없다.",
        f"- **비용 · 시간 (실행당 평균, 24회):** B ${b_usd:.3f} · {b_s:.0f}초 → B′ 추정 ${p_usd:.3f} · {p_s:.0f}초 (E ${e_usd:.3f} · {e_s:.0f}초). 줄어든 몫 ${b_usd - p_usd:.3f} · {b_s - p_s:.0f}초 가운데 정확한 실행에서 ${sum(r['savedUsd'] for r in rows if r['klass'] == 'exact-first') / len(rows):.3f} · {sum(r['savedSeconds'] for r in rows if r['klass'] == 'exact-first') / len(rows):.0f}초, 근사 실행에서 ${sum(r['savedUsd'] for r in rows if r['klass'] == 'approx') / len(rows):.3f} · {sum(r['savedSeconds'] for r in rows if r['klass'] == 'approx') / len(rows):.0f}초(낮게 잡은 추정).",
        f"- **B′가 포기하는 K2 성질:** 접수된 제출에 '열람한 문헌 없이 인용한 분석'이 남는 실행. B는 {sum(1 for r in rows if r['gapsLeftB'] and any(g.get('check') == 'K2' for g in r['gapsLeftB']))}/24, B′는 {sum(1 for r in k2_runs if r['klass'] == 'exact-first')}회 확정 + {sum(1 for r in k2_runs if r['klass'] == 'approx')}회 근사(K3 · K1 반려만으로는 열람을 요구받지 않으므로 남을 것으로 봄) = 최대 {len(k2_runs)}/24. 해당 분석 수(반려 때 K2가 짚은 수): {sum(1 for r in k2_runs for g in fired_by[r['case']][1] if g.get('check') == 'K2')}개.",
        "", "## 실행별", "",
        "| 항목 | 회차 | 분류 | 걸린 K | 처리 변화 (첫 → 최종) | 관문 오류 (첫 / 최종) | 인용률 첫 → 최종 (기본 항목) | 반려 뒤 질문 | 비용 B → B′ | 시간 B → B′ (초) |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]  # fmt: skip
    for r in rows:
        changed = "—" if "treatmentsChanged" not in r else (", ".join(r["treatmentsChanged"]) or "없음")
        gate = "—" if "gateFirst" not in r else f"{' · '.join(r['gateFirst']) or '없음'} / {' · '.join(r['gateFinal']) or '없음'}"
        cited = f"{fmt(r.get('citedFirst'))} → {fmt(r.get('citedFinal'))}" if r["base"] and "citedFirst" in r else "—"
        text.append(f"| {r['item']} | {r['turn']} | {names[r['klass']]} | {'·'.join(r['fired']) or '—'} | {changed} | {gate} | {cited} | {r.get('asksAfter', '—')} | ${r['usd']:.3f} → ${r['usdPrime']:.3f} | {r['seconds']:.0f} → {r['secondsPrime']:.0f} |")
    text += ["", "## 근사 실행의 추정 내역", "", "| 항목 | 회차 | 반려 뒤 열람 (그중 K2가 짚은 문헌) | 반려 뒤 모델 호출 (뺀 호출) | 뺀 비용 · 시간 |", "|---|---|---|---|---|"]
    for r in rows:
        if r["klass"] == "approx":
            text.append(f"| {r['item']} | {r['turn']} | {r.get('opensAfter')} ({r.get('k2Opens')}) | {r.get('modelCallsAfter')} ({r.get('removableCalls')}) | ${r['savedUsd']:.3f} · {r['savedSeconds']:.0f}초 |")
    text += [
        "", "## 방법과 한계", "",
        "- K2는 `submit()` 안에서만 작용한다. 첫 제출 전에 분석가가 읽는 글(상태 알림 포함)에는 K2 요구가 없으므로 첫 제출까지의 궤적은 B′에서도 같은 분포다. 같은 실행을 다시 돌린 것은 아니므로 '정확'은 '저장된 실행에서 B′가 했을 일을 그대로 알 수 있다'는 뜻이다.",
        "- 정확 (첫 제출 접수): 절약 = K 반려 결과가 돌아온 시점부터 접수 결과까지 사이의 모델 호출 비용(분석가 · 영상 재확인) + 그 사이에 한 질문의 응답기 몫(응답기 비용 × 그 사이 질문 회차 / 전체 질문 회차), 시간 = 두 결과 사이의 경과 시간. 처리가 첫 제출과 최종에서 같으면 규칙 계획기가 결정적이므로 계획 · 관문 줄이 같다. 검토 안내 등 분석 뒤 단계의 비용은 B와 같다고 두었다.",
        "- 근사: 반려 뒤 분석가 모델 호출마다 그 호출이 낸 도구 호출을 묶고, 모두가 'K2가 짚은 분석이 반려 때 인용한 문헌의 열람'인 호출만 뺐다. 그 열람 결과가 뒤 호출의 입력에 더한 몫과, 반려 글이 짧아진 몫은 세지 않았다(절약을 낮게 잡음). 결과 줄은 B의 실제 값을 그대로 썼다.",
        "- 인용률은 `h44_dcause.cited_rate`(채점기의 `scoring.trace_sources`에 분석만 바꿔 넣음), 관문 오류는 `h44_dcause.gate_errors`(처리 수준)로 계산했다.",
    ]  # fmt: skip
    path = OUT / f"k2-replay.{label}.md"
    path.write_text("\n".join(text) + "\n", encoding="utf-8")
    print("\n".join(text))
    print("written", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:]))
