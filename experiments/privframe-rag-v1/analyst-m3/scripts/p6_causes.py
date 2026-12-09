"""Design 39 §7.3: the indexes from a metric to a run to a line of its transcript (free: the case folders, the verdicts
already written, analysis/run-metrics.jsonl (p6_metrics.py --rows-only first) and analysis/rules/<label>.jsonl).

1. causes.jsonl · causes.md — one line per failure of the five judged conditions. The official kinds and owners are
   design 38's (m3_causes.causes_of, its rules unchanged). Design 39 adds, apart from them:
   - on each official ③ (delivered, not cited) line the F3 cause (rule: named only · registered with another use;
     otherwise diag-v2 main cause), on each ① line the H1 class (diag-v2) and H1d (rule), on each ② line the stage
     H2a–H2f and whether the reference queries deliver it (rule);
   - new kinds from diag-v2: 근거 오적용 (F4), use 부적절 (F4u), 장식 인용 (F7), 요건 대조 틀림 (F5 mismatched),
     답 뒤 부적절 대응 (GA1), 답 오용 (G4), 근거 없는 변경 (GB1).
   Every line keeps 관측 (the record: rule facts or the verdict's quote), 해석 (the rule's or the judge's reading) and
   가설 (what is not shown by the record) in separate fields, and the judge's validity (validation/diag-v2-validity.json:
   a line resting on a metric not validated says 참고).
2. bundles.jsonl · bundles.md — every required group not cited (officially) in the five conditions: official ①②③,
   F1 · F1g · F2 · F2u, the run's search queries, the stage, the reference queries, the sub-cause, the judgment of its
   issues.
3. windows.jsonl · windows.md — every window-A trigger and window-B rejection: rule-needed, judge needed · actual ·
   appropriate · misused, the changes and their support, links.
Links go to 39-records/runs/<label>/<item>-t<turn>/transcript.md#call-NN (the model call that made the tool call).

Writes 39-records/measurement/causes/.
Usage (repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/analyst-m3/scripts/p6_causes.py
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.argv = sys.argv[:1]
sys.path.insert(0, str(HERE))
import m3_causes as m3c  # noqa: E402  (imports m3_metrics, which sets the import paths)
import p6_common as pc  # noqa: E402

mm = m3c.mm
OUT = pc.R39 / "measurement" / "causes"
JUDGED = ["m3-m2a", "m3-p1", "m3-p6a", "m3-p6b", "m3-p6c"]
RESPONDER = [mm.RUNS.parent / "analysis" / "m2-responder-check.m3-m2a+m3-p1+m3-p2+m3-p3+m3-p4+m3-p5.json",
             mm.RUNS.parent / "analysis" / "m2-responder-check.m3-p6a+m3-p6b+m3-p6c.json"]  # fmt: skip
VALIDITY = pc.R39 / "measurement" / "validation" / "diag-v2-validity.json"
F3_NAMES = {"issue_missed": "(나) 쟁점 · 적용 조건 미발견", "fact_missing": "(다) 필요한 사실 미확인", "misread": "(라) 의미 · 요건 · 예외 오해석",
            "misapplied": "(마) 사실에 부적절 적용", "named_only": "(바) 이유에만 언급 · 미등록", "other_source": "(사) 같은 내용을 다른 근거로",
            "registered_other_use": "(아1) contrary · distinguished로 등록", "excluded_ok": "(아2) 검토 후 적절히 제외", "unclear": "(자) 불명"}  # fmt: skip
H2_NAMES = {"H2a": "코퍼스에 없음", "H2b": "색인에 없음", "H2c": "dense · BM25 80에 없음", "H2d": "융합 20에서 빠짐", "H2e": "재순위화 뒤 k 밖", "H2f": "결과 구성에서 빠짐"}


def folder(row: dict[str, Any]) -> str:
    name = f"{row['item']}@{row['variant']}" if row.get("variant") else row["item"]
    return f"../../runs/{row['label']}/{name}-t{row['turn']}"


def exported_timeline(row: dict[str, Any]) -> dict[str, Any]:
    return json.loads((pc.R39 / "runs" / row["label"] / folder(row).rsplit("/", 1)[1] / "timeline.json").read_text(encoding="utf-8"))


def link(row: dict[str, Any], call: int | None) -> str:
    return f"{folder(row)}/transcript.md" + (f"#call-{call:02d}" if call else "")


def validity_of(checked: dict[str, str], metric: str) -> str:
    v = checked.get(metric) or "검증 전"
    return "검증 통과" if v == "ok" else f"{v.split(':')[0]}, 참고"


def queries(timeline: dict[str, Any]) -> list[str]:
    out = []
    for e in timeline["entries"]:
        if e["kind"] == "model":
            for t in e["toolCalls"]:
                if t["name"] == "search_law":
                    out += [str(q.get("query") if isinstance(q, dict) else q) for q in t["args"].get("queries") or []]
    return out


def enrich(row: dict[str, Any], base: list[dict[str, Any]], line: dict[str, Any], saved: dict[str, Any] | None, checked: dict[str, str], timeline: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """(cause lines, bundle lines, window lines) of one run."""
    calls = {t["id"]: e["call"] for e in timeline["entries"] if e["kind"] == "model" for t in e["toolCalls"]}  # tool call id → model call
    finalize_calls = [e["call"] for e in timeline["entries"] if e["kind"] == "model" and any(t["name"] == "finalize" for t in e["toolCalls"])]
    last_fin = finalize_calls[-1] if finalize_calls else None
    ev = (saved or {}).get("evidence") or {"units": [], "verdicts": {}}
    pr = (saved or {}).get("process") or {"units": [], "verdicts": {}}
    ev_units = {u["unit"]: u for u in ev["units"]}
    pr_units = {u["unit"]: u for u in pr["units"]}
    decided_f3 = {d["group"]: d for d in ((saved or {}).get("decided") or {}).get("f3") or []}
    f3_by_group = {ev_units[u]["group"]: v for u, v in ev["verdicts"].items() if ev_units.get(u, {}).get("kind") == "f3"}
    h1_by_group = {pr_units[u]["group"]: v for u, v in pr["verdicts"].items() if pr_units.get(u, {}).get("kind") == "h1"}
    groups = {" · ".join(g["group"]): g for g in line["groups"]}
    out = []
    for c in base:
        c = {**c, "observed": c.get("evidence", ""), "reading": c.get("sub", ""), "hypothesis": "결정과의 인과는 가설" if "가설" in str(c.get("confidence")) else "", "link": link(row, last_fin)}
        g = groups.get(c.get("about", ""))
        if g is not None and c["kind"] in ("미인용", "근거 미전달"):
            name = " | ".join(g["group"])
            c["F"] = {"F1": g["F1"], "F1g": g["F1g"], "F2": g["F2"], "F2u": g["F2u"], "registered": g["registered"]}
            if c["kind"] == "미인용":
                if name in decided_f3:
                    d = decided_f3[name]
                    c["detail"] = f"F3 {F3_NAMES[d['main']]} (규칙: {d['by']})"
                elif name in f3_by_group:
                    v = f3_by_group[name]
                    c["detail"] = f"F3 {F3_NAMES.get(v.get('main'), v.get('main'))} (diag-v2, {validity_of(checked, 'F3')})"
                    c["observed"] = v.get("quote") or c["observed"]
                    c["reading"] = v.get("why") or c["reading"]
                elif not g["F1"]:
                    c["detail"] = "F1 아님: 안내서 문서는 왔으나 핵심 청크 미전달 (F1g)" if g["F1g"] else "F1 아님"
            elif "H" in g:
                h = g["H"]
                if h.get("first"):
                    v = h1_by_group.get(name) or {}
                    c["detail"] = f"H1 {v.get('class', '판정 없음')} (diag-v2, {validity_of(checked, 'H1a')}) · H1d 우연 확보 가능 {h.get('H1d')}"
                    c["observed"] = v.get("quote") or c["observed"]
                elif h.get("stage"):
                    ref = "" if "referenceDelivers" not in h else f" · 참조 질의로는 {'전달됨' if h['referenceDelivers'] else '전달 안 됨'}{' (풀에는 있음)' if h.get('referencePool') and not h['referenceDelivers'] else ''}"
                    c["detail"] = f"{h['stage']} {H2_NAMES.get(h['stage'], '')}{ref} (규칙)"
                    if "referenceDelivers" in h:
                        c["hypothesis"] = "질의 적절성은 추정: 참조 질의와 실제 질의의 차이로만 본다"
        out.append(c)
    keyrow = {"label": row["label"], "item": row["item"], "variant": row["variant"], "turn": row["turn"], "case": row["case"]}

    def add(kind: str, about: str, metric: str, observed: str, reading: str, call: int | None, hypothesis: str = "") -> None:
        out.append({**keyrow, "kind": kind, "about": about, "owner": "분석가", "sub": kind, "method": f"판정 diag-v2 ({validity_of(checked, metric)})",
                    "confidence": "판정" if checked.get(metric) == "ok" else "판정 검증 전 · 미달", "where": "diag-v2.json", "evidence": observed,
                    "observed": observed, "reading": reading, "hypothesis": hypothesis, "link": link(row, call), "metric": metric})  # fmt: skip

    for u, v in ev["verdicts"].items():
        x = ev_units.get(u) or {}
        if v.get("undecidable"):
            continue
        if x.get("kind") == "f4":
            about = f"{x['analysis']} ← {x['evidence_id']} ({x.get('use')})"
            if v.get("reading") in ("misread", "misapplied"):
                add("근거 오적용", about, "F4", f"{v.get('quote')} / 근거: {v.get('evidence_quote')}", f"{v['reading']}: {v.get('why')}", last_fin)
            if v.get("reading") == "unrelated" and x.get("use") == "supports":
                add("장식 인용", about, "F7", v.get("quote") or "", str(v.get("why")), last_fin)
            if v.get("use_fit") == "inappropriate":
                add("use 부적절", about, "F4u", v.get("quote") or "", f"맞는 use {v.get('right_use')}: {v.get('why')}", last_fin)
        elif x.get("kind") == "f5" and v.get("status") == "mismatched":
            add("요건 대조 틀림", f"{x['group']} · {x['requirement'][:60]}", "F5", v.get("quote") or "", str(v.get("why")), last_fin)
    windows = []
    by_q = {pr_units[u]["question"]["id"] if isinstance(pr_units[u].get("question"), dict) and pr_units[u]["question"].get("id") else u: (u, v)
            for u, v in pr["verdicts"].items() if pr_units.get(u, {}).get("kind") == "ga"}  # fmt: skip
    for t in line["windowA"]:
        u, v = by_q.get(t["question"], (None, {}))
        ask = calls.get(t["askCall"]) if t["askCall"] else None
        w = {**keyrow, "window": "A", "question": t["question"], "facts": t["facts"], "answer": t["answer"], "ruleNeeded": t["needed"],
             "needed": v.get("needed"), "actual": v.get("actual"), "appropriate": v.get("appropriate"), "misused": v.get("misused"),
             "quote": v.get("quote"), "stance": v.get("stance_quote"), "why": v.get("why"), "unit": u, "link": link(row, ask)}  # fmt: skip
        windows.append(w)
        if v.get("needed") in ("apply", "supplement", "restructure") and v.get("appropriate") is False:
            add("답 뒤 부적절 대응", f"{t['question']} ({', '.join(t['facts'])})", "GA1", v.get("quote") or "", f"필요 {v['needed']} · 실제 {v.get('actual')}: {v.get('why')}", ask)
        if v.get("misused") is True:
            add("답 오용", f"{t['question']} ({', '.join(t['facts'])})", "G4", v.get("quote") or "", str(v.get("why")), ask)
    gb = [(u, v) for u, v in pr["verdicts"].items() if pr_units.get(u, {}).get("kind") == "gb"]
    for b in line["windowB"]:
        match = next(((u, v) for u, v in gb if pr_units[u].get("rejected") == b["rejected"]), (None, {}))
        u, v = match
        call = calls.get(b["rejected"])
        w = {**keyrow, "window": "B", "reason": b["reason"], "changes": b["changes"], "substantive": v.get("substantive"), "wrongBefore": v.get("wrong_before"),
             "corrected": v.get("corrected"), "quote": v.get("quote"), "why": v.get("why"), "unit": u, "link": link(row, call)}  # fmt: skip
        windows.append(w)
        for s in v.get("substantive") or []:
            if s.get("supported") is False:
                add("근거 없는 변경", str(s.get("what"))[:120], "GB1", "", f"방향 {s.get('direction')}: {v.get('why')}", call)
    bundles = []
    issue_verdicts = json.loads((pc.CASES / row["case"] / (mm.vc.JUDGE_29 if row["variant"] else "issue-judge.json")).read_text(encoding="utf-8")).get("issues") or {}
    qs = queries(timeline)
    for g in line["groups"]:
        o = g["official"]
        if o.get("cited"):
            continue
        name = " | ".join(g["group"])
        cls = str(o.get("cause") or "")[:1] if not o.get("delivered") else "③"
        sub = ""
        if cls == "③":
            d = decided_f3.get(name)
            sub = F3_NAMES[d["main"]] if d else F3_NAMES.get((f3_by_group.get(name) or {}).get("main"), "F1 아님" if not g["F1"] else "")
        elif "H" in g:
            h = g["H"]
            sub = f"H1 {(h1_by_group.get(name) or {}).get('class', '')} · H1d {h.get('H1d')}" if h.get("first") else f"{h.get('stage')} {H2_NAMES.get(h.get('stage'), '')}"
        bundles.append({**keyrow, "group": name, "kind": g["kind"], "issues": g["issues"], "official": cls, "F1": g["F1"], "F1g": g["F1g"], "F2": g["F2"], "F2u": g["F2u"],
                        "registered": g["registered"], "H": g.get("H"), "sub": sub, "queries": qs,
                        "judgment": {i: (issue_verdicts.get(i) or {}).get("judgment") for i in g["issues"]}, "link": link(row, None)})  # fmt: skip
    return out, bundles, windows


def main() -> int:
    from privframe.core.infra.settings import CoreSettings
    from privframe.service.runner import RunManager

    metrics = {r["case"]: r for r in (json.loads(x) for x in (pc.R39 / "analysis" / "run-metrics.jsonl").read_text(encoding="utf-8").splitlines() if x.strip())}
    lines = {json.loads(x)["case"]: json.loads(x) for arm in JUDGED for x in (pc.R39 / "analysis" / "rules" / f"{arm}.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()}
    records = [{**json.loads(x), "label": arm} for arm in JUDGED for x in (mm.RUNS / f"{arm}.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    responder: dict[str, Any] = {}
    for path in RESPONDER:
        responder.update(mm.read(path) or {})
    checked = json.loads(VALIDITY.read_text(encoding="utf-8")) if VALIDITY.exists() else {}
    settings = CoreSettings()
    manager = RunManager(settings, recover=False)
    causes, bundles, windows = [], [], []
    try:
        for record in records:
            row = metrics[record["case"]]
            base = m3c.causes_of(manager, settings, record, row, responder)
            saved = mm.read(pc.CASES / record["case"] / "diag-v2.json")
            c, b, w = enrich(row, base, lines[record["case"]], saved, checked, exported_timeline(row))
            causes += c
            bundles += b
            windows += w
    finally:
        manager.close()
    OUT.mkdir(parents=True, exist_ok=True)
    for name, rows in (("causes", causes), ("bundles", bundles), ("windows", windows)):
        with (OUT / f"{name}.jsonl").open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
    (OUT / "causes.md").write_text(causes_md(causes), encoding="utf-8")
    (OUT / "bundles.md").write_text(bundles_md(bundles), encoding="utf-8")
    (OUT / "windows.md").write_text(windows_md(windows), encoding="utf-8")
    print(f"원인 {len(causes)} · 묶음 {len(bundles)} · 창 {len(windows)} → {OUT}")
    return 0


def cell(x: Any, n: int = 200) -> str:
    return str(x if x is not None else "").replace("|", "/").replace("\n", " ")[:n]


def causes_md(rows: list[dict[str, Any]]) -> str:
    kinds = ["노출", "과잉 가림", "범위 초과", "사실 미확보", "쟁점 미제기", "근거 미전달", "미인용", "판단 틀림", "결함", "질문 낭비", "판단 차이",
             "근거 오적용", "use 부적절", "장식 인용", "요건 대조 틀림", "답 뒤 부적절 대응", "답 오용", "근거 없는 변경"]  # fmt: skip
    out = ["# 설계 39 원인 색인 (자동 생성: `scripts/p6_causes.py`)", "",
           "- 실패 하나가 한 줄이다(`causes.jsonl`).",
           "- 공식 종류와 원인 주체는 설계 38의 규칙 그대로다(`m3_causes.causes_of`). 39는 세부 원인(F3 · H1 · H2)과 diag-v2 종류를 더했다.",
           "- diag-v2에 기댄 줄은 검증 상태를 함께 적는다. 검증을 통과하지 못한 지표의 줄은 참고다.",
           "- 칸: 관측(기록 문장) / 해석(규칙 · 판정의 읽기) / 가설(기록으로 보이지 않는 것).", "", "## 종류 × 조건", "",
           "| 종류 | " + " | ".join(pc.NAMES[a] for a in JUDGED) + " |", "|---|" + "---|" * len(JUDGED)]  # fmt: skip
    for kind in kinds:
        c = Counter(r["label"] for r in rows if r["kind"] == kind)
        if c:
            out.append(f"| {kind} | " + " | ".join(str(c.get(a, 0)) for a in JUDGED) + " |")
    out += ["", "## 줄마다", "", "| 조건 | 항목 | 회차 | 종류 | 대상 | 주체 | 세부 원인 | 판정 방법 | 관측 | 해석 | 가설 | 기록 |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        item = f"{r['item']}{'@' + r['variant'] if r['variant'] else ''}"
        out.append(f"| {pc.NAMES[r['label']]} | {item} | {r['turn']} | {r['kind']} | {cell(r['about'], 80)} | {r['owner']} | {cell(r.get('detail') or r.get('sub'), 120)} | {cell(r['method'], 60)} | "
                   f"{cell(r.get('observed'), 160)} | {cell(r.get('reading'), 160)} | {cell(r.get('hypothesis'), 80)} | [전사본]({r['link']}) |")  # fmt: skip
    return "\n".join(out) + "\n"


def bundles_md(rows: list[dict[str, Any]]) -> str:
    out = ["# 설계 39 ①②③ 묶음 색인 (자동 생성: `scripts/p6_causes.py`)", "",
           "- 공식으로 인용되지 않은 필수 근거 묶음마다 한 줄이다.",
           "- 공식 분류(①②③)는 그대로 두고, F1 상태를 별도 칸으로 붙인다. 안내서 문서는 왔으나 핵심 청크가 안 온 경우는 공식으로 ③이고, F1g로만 센다.",
           "- 탈락 단계(H2)는 규칙, 질의 적절성은 참조 질의 재현으로 본 추정이다.", "",
           "| 조건 | 항목 | 회차 | 묶음 | 공식 | F1 | F1g | F2u | 세부 원인 | 단계 · 참조 질의 | 쟁점 판단 | 기록 |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for r in rows:
        h = r.get("H") or {}
        ref = "" if "referenceDelivers" not in h else f"참조 {'전달' if h['referenceDelivers'] else '미전달'}"
        item = f"{r['item']}{'@' + r['variant'] if r['variant'] else ''}"
        out.append(f"| {pc.NAMES[r['label']]} | {item} | {r['turn']} | {cell(r['group'], 70)} | {r['official']} | {'✓' if r['F1'] else '✗'} | {'✓' if r['F1g'] else ''} | {'✓' if r['F2u'] else ''} | "
                   f"{cell(r['sub'], 60)} | {cell(h.get('stage', ''))} {ref} | {cell(r['judgment'], 80)} | [전사본]({r['link']}) |")  # fmt: skip
    return "\n".join(out) + "\n"


def windows_md(rows: list[dict[str, Any]]) -> str:
    out = ["# 설계 39 창 색인 (자동 생성: `scripts/p6_causes.py`)", "",
           "- 창 A: 정답이 판단을 가른다고 정한 사실의 질문에 답을 받은 지점이다. 창 B: 반려 뒤 재제출이다.",
           "- needed · actual · 뒷받침은 diag-v2 판정이고, 규칙 필요 대응은 답 전 전달 여부로 정한 값이다.", "",
           "## 창 A", "", "| 조건 | 항목 | 회차 | 질문 | 사실 | 규칙 필요 | 판정 필요 | 실제 | 적절 | 오용 | 근거 문장 | 기록 |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for r in rows:
        if r["window"] == "A":
            item = f"{r['item']}{'@' + r['variant'] if r['variant'] else ''}"
            out.append(f"| {pc.NAMES[r['label']]} | {item} | {r['turn']} | {r['question']} | {cell(', '.join(r['facts']), 60)} | {r['ruleNeeded']} | {r['needed']} | {r['actual']} | {r['appropriate']} | {r['misused']} | {cell(r['quote'], 140)} | [전사본]({r['link']}) |")
    out += ["", "## 창 B", "", "| 조건 | 항목 | 회차 | 반려 사유 | 실질 변경 (뒷받침 · 방향) | 반려 전 오답 | 교정 | 기록 |", "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if r["window"] == "B":
            item = f"{r['item']}{'@' + r['variant'] if r['variant'] else ''}"
            subs = "; ".join(f"{cell(s.get('what'), 60)} ({'뒷받침' if s.get('supported') else '뒷받침 없음'} · {s.get('direction')})" for s in r.get("substantive") or []) or "없음"
            out.append(f"| {pc.NAMES[r['label']]} | {item} | {r['turn']} | {cell(r['reason'], 120)} | {cell(subs, 240)} | {r['wrongBefore']} | {r['corrected']} | [전사본]({r['link']}) |")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
