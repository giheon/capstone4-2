"""Design 39 §4 · §5 · §6 · §8: every metric run by run over the nine conditions, the noise width W, the readings of
the planned comparisons and the candidate selection (free: the records, the verdicts in the case folders, the index).

1. Inherited metrics (§4): design 38's own code, `m3_metrics.run_metrics`, on each run. The six arms of design 38 are
   recomputed too and checked against 38's run-metrics.jsonl (`--check38`): the same code on the same records must
   give the same values, so the nine conditions are read on one footing.
2. New metrics (§5, setup/metrics-fgh.md): the rule metrics from analysis/rules/<label>.jsonl (nine conditions) and
   the diag-v2 metrics from <case>/diag-v2.json (five conditions: M2a · P1 · P6a–c).
3. W (§8, design 38 §7.1): d_k = turn 1 − turn 2 of condition k; s = √(mean d_k²) over the conditions the metric is
   measured on (nine, or five for diag-v2); sum W = max(2, √2·s), ratio W = max(0.10, s/√2), mean W = max(0.5, s/√2).
   A judge metric takes the judge's wobble when larger (issues-v1: design 38 V3 and this design's re-judge; diag-v2:
   its re-judge of 24 runs).
4. Readings: the comparisons of §6, each in the good direction against W. A ratio whose denominator is under 10 in
   either condition is described, not read (§8). A metric not validated never decides.
5. Selection (§8.1) for P6a · P6b · P6c against M2a.

Writes 39-records/analysis/run-metrics.jsonl, metrics.json, metrics.md and 39-records/setup/metrics-w.md.
Usage (repository root):
  uv run --no-sync --group models python experiments/privframe-rag-v1/analyst-m3/scripts/p6_metrics.py [--check38] [--rows-only | --summary]
"""
from __future__ import annotations

import json
import math
import sys
from collections import Counter
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ARGS = sys.argv[1:]
sys.argv = sys.argv[:1]
sys.path.insert(0, str(HERE))
import m3_metrics as mm  # noqa: E402
import p6_common as pc  # noqa: E402
import p6_rules as pr  # noqa: E402

Metric = mm.Metric
ARMS = ["m3-m2a", "m3-p1", "m3-p2", "m3-p3", "m3-p4", "m3-p5", "m3-p6a", "m3-p6b", "m3-p6c"]
JUDGED = ["m3-m2a", "m3-p1", "m3-p6a", "m3-p6b", "m3-p6c"]  # the conditions diag-v2 reads
NEW = ["m3-p6a", "m3-p6b", "m3-p6c"]
NAMES = {**mm.NAMES, "m3-p6a": "P6a", "m3-p6b": "P6b", "m3-p6c": "P6c"}
OUT = pc.R39 / "analysis"
VALIDITY = pc.R39 / "measurement" / "validation" / "diag-v2-validity.json"
REJUDGE = "diag-v2-rejudge.json"
DV2 = "diag-v2"
FAILURE = {"issue_missed", "fact_missing", "misread", "misapplied", "named_only"}  # F3 (나)~(바)

NEW_METRICS = [
    Metric("F1", "핵심 청크 전달", "근거", "ratio", "필수 근거 묶음", "up", source="규칙"),
    Metric("F1g", "안내서 문서는 왔으나 핵심 청크 미전달", "부품", "ratio", "공식 전달 안내서 묶음", "down", source="규칙"),
    Metric("F2", "핵심 근거 등록 인용 (supports)", "근거", "ratio", "F1 묶음", "up", source="규칙"),
    Metric("F2u", "핵심 근거 등록 인용 (용도 무관)", "근거", "ratio", "F1 묶음", "up", source="규칙"),
    Metric("F3", "전달 후 분석가 실패율", "근거", "ratio", "판정된 F1 묶음", "down", judge=DV2, note="(나)~(바) / F1 묶음"),
    Metric("F3.n", "전달 후 분석가 실패 (건수)", "근거", "sum", "F1 묶음", None, judge=DV2),
    Metric("F4", "근거 오적용률 (해석 · 적용)", "근거", "ratio", "판정된 등록 쌍", "down", judge=DV2),
    Metric("F4k", "근거 오적용률 (핵심 청크 쌍)", "근거", "ratio", "판정된 핵심 청크 쌍", "down", judge=DV2),
    Metric("F4u", "use 지정 부적절률", "근거", "ratio", "판정된 등록 쌍", "down", judge=DV2),
    Metric("F5", "결정 요건 정확 대조", "근거", "ratio", "판정된 결정 요건", "up", judge=DV2),
    Metric("F5.inRecord", "결정 요건 정확 대조 (사실이 기록에 있는 요건)", "근거", "ratio", "판정된 결정 요건", "up", judge=DV2),
    Metric("F6a", "근거에서 비롯된 후속 조사가 있는 실행", "모듈", "ratio", "실행", None, judge=DV2),
    Metric("F6b", "근거에서 비롯된 후속 조사가 최종에 쓰인 실행", "모듈", "ratio", "실행", "up", judge=DV2),
    Metric("F7", "장식 인용 (supports인데 무관)", "근거", "ratio", "판정된 supports 쌍", "down", judge=DV2),
    Metric("GA1", "질문 답 뒤 적절 대응", "모듈", "ratio", "판정된 계기", "up", judge=DV2),
    Metric("GA1.apply", "질문 답 뒤 적절 대응 (필요: 적용)", "모듈", "ratio", "계기", "up", judge=DV2),
    Metric("GA1.supplement", "질문 답 뒤 적절 대응 (필요: 보완)", "모듈", "ratio", "계기", "up", judge=DV2),
    Metric("GA1.restructure", "질문 답 뒤 적절 대응 (필요: 재구성)", "모듈", "ratio", "계기", "up", judge=DV2),
    Metric("G4", "확인된 답과 어긋난 판단", "근거", "ratio", "판정된 계기", "down", judge=DV2),
    Metric("GB1", "근거 없는 실질 변경", "근거", "ratio", "실질 변경", "down", judge=DV2),
    Metric("GB2", "반려 뒤 재검토 교정", "근거", "ratio", "정답과 다른 반려 제출", "up", judge=DV2),
    Metric("WA.n", "창 A 계기 (실행당)", "모듈", "mean", "실행", None, source="규칙"),
    Metric("WB.n", "창 B 반려 쌍 (실행당)", "모듈", "mean", "실행", None, source="규칙"),
    Metric("H1a", "① 쟁점 미발견", "근거", "sum", "① 묶음", "down", judge=DV2),
    Metric("H1b", "① 발견했으나 미검색", "근거", "sum", "① 묶음", "down", judge=DV2),
    Metric("H1c", "① 판정기 불일치 (실제로는 검색함)", "근거", "sum", "① 묶음", None, judge=DV2),
    Metric("H1d", "① 그 실행의 다른 질의 후보에 있었음", "부품", "sum", "① 묶음", None, source="규칙"),
    *[Metric(f"H2.{s}", f"② 탈락 단계 {s}", "부품", "sum", "② 묶음", None, source="규칙") for s in ("H2c", "H2d", "H2e", "H2f")],
    Metric("H2.refDelivers", "② 참조 질의로는 전달됨 (질의 적절성, 추정)", "부품", "sum", "② 묶음", None, source="규칙"),
    Metric("T.thinkingChars", "생각 블록 글자 (실행당, 서술)", "부품", "mean", "실행", None, source="규칙"),
]
ALL = mm.METRICS + NEW_METRICS
BY_ID = {m.id: m for m in ALL}

# §6: the planned comparisons (control, candidate), the intended metrics, the ones read beside them, the side effects
COMPARISONS = [
    {"id": "M2a→P6a", "control": "m3-m2a", "arm": "m3-p6a", "intent": ["F2", "F3"],
     "beside": ["F2u", "F4", "F4u", "F5", "F6b", "D.cited", "D.citedWhenDelivered", "D.named", "D.unsupported", "C.judgmentRight"],
     "side": ["F4", "F4u", "F7", "R.returned", "E0-2a"]},
    {"id": "P6a→P6b", "control": "m3-p6a", "arm": "m3-p6b", "intent": ["GA1.supplement", "GA1.restructure", "GB2"],
     "beside": ["B.personChanged", "S.S5", "S.S6a", "S.S6b", "A.allRight.variants", "F2", "F3", "F4"],
     "side": ["GB1", "G4", "E2-3"]},
    {"id": "P6b→P6c", "control": "m3-p6b", "arm": "m3-p6c", "intent": ["B.notAskedFacts", "D.delivered", "F6b"],
     "beside": ["GA1", "GB2", "F2", "F3", "F4"], "side": ["E1-4"]},
    {"id": "P1→P6c", "control": "m3-p1", "arm": "m3-p6c", "intent": ["F2", "F3", "F4", "GA1", "GB2"],
     "beside": ["B.notAskedFacts", "D.delivered", "F6b", "R.searchCalls", "R.opened"], "side": ["GB1", "G4", "F7"]},
    {"id": "M2a→P6b", "control": "m3-m2a", "arm": "m3-p6b", "intent": ["F2", "F3", "GA1", "GB2"], "beside": [], "side": ["F4", "F7", "GB1", "G4"]},
    {"id": "M2a→P6c", "control": "m3-m2a", "arm": "m3-p6c", "intent": ["F2", "F3", "GA1", "GB2"], "beside": [], "side": ["F4", "F7", "GB1", "G4"]},
]  # fmt: skip
OUTCOME = ["A.allRight.base", "A.allRight.variants", "A.overRuns", "C.judgmentRight"]  # §8.1-4 (exposure apart, no width)


def ratio(num: float, den: float) -> list[float] | None:
    return [num, den] if den else None


def set_value(values: dict[str, Any], key: str, v: Any) -> None:
    if v is not None:
        values[key] = v


# ---------------------------------------------------------------- the new metrics of one run
def rule_values(line: dict[str, Any]) -> dict[str, Any]:
    g = line["groups"]
    f1 = [x for x in g if x["F1"]]
    guides = [x for x in g if x["kind"] == "GUIDE" and x["official"].get("delivered")]
    out: dict[str, Any] = {}
    set_value(out, "F1", ratio(len(f1), len(g)))
    set_value(out, "F1g", ratio(sum(1 for x in guides if x["F1g"]), len(guides)))
    set_value(out, "F2", ratio(sum(1 for x in f1 if x["F2"]), len(f1)))
    set_value(out, "F2u", ratio(sum(1 for x in f1 if x["F2u"]), len(f1)))
    out["WA.n"] = [len(line["windowA"]), 1]
    out["WB.n"] = [len(line["windowB"]), 1]
    first = [x for x in g if (x.get("H") or {}).get("first")]
    out["H1d"] = float(sum(1 for x in first if x["H"].get("H1d")))
    second = [x for x in g if str(x["official"].get("cause") or "").startswith("②")]
    for s in ("H2c", "H2d", "H2e", "H2f"):
        out[f"H2.{s}"] = float(sum(1 for x in second if (x.get("H") or {}).get("stage") == s))
    out["H2.refDelivers"] = float(sum(1 for x in second if (x.get("H") or {}).get("referenceDelivers")))
    out["T.thinkingChars"] = [line.get("thinkingChars") or 0, 1]
    return out


def judged(v: dict[str, Any] | None) -> bool:
    return bool(v) and not v.get("undecidable")


def diag_values(line: dict[str, Any], saved: dict[str, Any], key_items: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The diag-v2 metrics of one run (setup/metrics-fgh.md)."""
    out: dict[str, Any] = {}
    ev, pr_ = saved["evidence"], saved["process"]
    units = {u["unit"]: u for u in ev["units"]}
    verdicts = ev["verdicts"]
    # F3: the rule-decided groups first, then the judge's main cause
    f1 = sum(1 for x in line["groups"] if x["F1"] and not x["F2"])
    causes = [d["main"] for d in saved["decided"]["f3"]]
    causes += [verdicts[u]["main"] for u, x in units.items() if x["kind"] == "f3" and judged(verdicts.get(u))]
    f1_all = sum(1 for x in line["groups"] if x["F1"])
    undecided = f1 - len(causes)
    fail = sum(1 for c in causes if c in FAILURE)
    set_value(out, "F3", ratio(fail, f1_all - undecided))
    out["F3.n"] = float(fail)
    pairs = [(x, verdicts.get(u)) for u, x in units.items() if x["kind"] == "f4"]
    read_ok = [(x, v) for x, v in pairs if judged(v) and v.get("reading") != "undecidable"]
    set_value(out, "F4", ratio(sum(1 for _, v in read_ok if v["reading"] in ("misread", "misapplied")), len(read_ok)))
    keys = [(x, v) for x, v in read_ok if any(pr.is_key(k, str(x["evidence_id"])) for k in key_items.values())]
    set_value(out, "F4k", ratio(sum(1 for _, v in keys if v["reading"] in ("misread", "misapplied")), len(keys)))
    use_ok = [(x, v) for x, v in pairs if judged(v) and v.get("use_fit") != "undecidable"]
    set_value(out, "F4u", ratio(sum(1 for _, v in use_ok if v["use_fit"] == "inappropriate"), len(use_ok)))
    supports = [(x, v) for x, v in read_ok if x.get("use") == "supports"]
    set_value(out, "F7", ratio(sum(1 for _, v in supports if v["reading"] == "unrelated"), len(supports)))
    reqs = [verdicts.get(u) for u, x in units.items() if x["kind"] == "f5"]
    reqs = [v for v in reqs if judged(v)]
    set_value(out, "F5", ratio(sum(1 for v in reqs if v["status"] == "matched"), len(reqs)))
    rec = [v for v in reqs if v.get("fact_in_record") is True]
    set_value(out, "F5.inRecord", ratio(sum(1 for v in rec if v["status"] == "matched"), len(rec)))
    p_units = {u["unit"]: u for u in pr_["units"]}
    pv = pr_["verdicts"]
    f6 = next((pv[u] for u, x in p_units.items() if x["kind"] == "f6" and judged(pv.get(u))), None)
    if f6 is not None:
        follow = f6.get("followups") or []
        out["F6a"] = [1.0 if follow else 0.0, 1.0]
        out["F6b"] = [1.0 if any(f.get("used") for f in follow) else 0.0, 1.0]
    ga = [pv[u] for u, x in p_units.items() if x["kind"] == "ga" and judged(pv.get(u))]
    decided = [v for v in ga if v.get("needed") in ("apply", "supplement", "restructure")]
    set_value(out, "GA1", ratio(sum(1 for v in decided if v.get("appropriate") is True), len(decided)))
    for need in ("apply", "supplement", "restructure"):
        some = [v for v in decided if v["needed"] == need]
        set_value(out, f"GA1.{need}", ratio(sum(1 for v in some if v.get("appropriate") is True), len(some)))
    set_value(out, "G4", ratio(sum(1 for v in ga if v.get("misused") is True), len(ga)))
    gb = [pv[u] for u, x in p_units.items() if x["kind"] == "gb" and judged(pv.get(u))]
    changes = [s for v in gb for s in v.get("substantive") or []]
    set_value(out, "GB1", ratio(sum(1 for s in changes if s.get("supported") is False), len(changes)))
    wrong = [v for v in gb if v.get("wrong_before") is True]
    set_value(out, "GB2", ratio(sum(1 for v in wrong if v.get("corrected") is True), len(wrong)))
    h1 = [pv[u]["class"] for u, x in p_units.items() if x["kind"] == "h1" and judged(pv.get(u))]
    for k, name in (("H1a", "not_found"), ("H1b", "not_searched"), ("H1c", "judge_miss")):
        out[k] = float(sum(1 for c in h1 if c == name))
    return out


# ---------------------------------------------------------------- the runs
def rule_lines() -> dict[str, dict[str, Any]]:
    out = {}
    for arm in ARMS:
        for x in (pc.R39 / "analysis" / "rules" / f"{arm}.jsonl").read_text(encoding="utf-8").splitlines():
            if x.strip():
                line = json.loads(x)
                out[line["case"]] = line
    return out


def add_new(rows: list[dict[str, Any]], file: str = f"{DV2}.json") -> list[dict[str, Any]]:
    table = pc.key_table()
    lines = rule_lines()
    for row in rows:
        line = lines[row["case"]]
        row["values"].update(rule_values(line))
        saved = pc.CASES / row["case"] / file
        if row["label"] in JUDGED and saved.exists():
            name = f"{row['item']}@{row['variant']}" if row["variant"] else row["item"]
            key_items = {" | ".join(g["group"]): g for g in table["items"][name]}
            row["values"].update(diag_values(line, json.loads(saved.read_text(encoding="utf-8")), key_items))
    return rows


def compute_rows(arms: list[str]) -> list[dict[str, Any]]:
    from privframe.core.infra.settings import CoreSettings
    from privframe.harness.corpus import open_index
    from privframe.service import goldset
    from privframe.service.runner import RunManager

    import yaml

    settings = CoreSettings()
    manager = RunManager(settings, recover=False)  # reads only
    records = [{**json.loads(x), "label": arm} for arm in arms for x in (mm.RUNS / f"{arm}.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    index = open_index(settings, records[0]["profile"], records[0].get("overrides") or {})
    pools = mm.Pools(index, goldset.load_rules(mm.vc.GOLD))
    tags = (yaml.safe_load((HERE.parent / "issue-tags.yaml").read_text(encoding="utf-8")) or {}).get("tags") or {}
    rows = []
    try:
        for n, record in enumerate(records, 1):
            rows.append(mm.run_metrics(manager, settings, pools, tags, record))
            if n % 24 == 0:
                print(f"{n}/{len(records)}", flush=True)
    finally:
        manager.close()
    return rows


def check38(rows: list[dict[str, Any]]) -> list[str]:
    """The six arms of design 38 recomputed with the same code must equal 38's run-metrics.jsonl."""
    old = {json.loads(x)["case"]: json.loads(x) for x in (mm.OUT / "run-metrics.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()}
    bad = []
    for row in rows:
        before = old.get(row["case"])
        if before is None:
            continue
        mine = json.loads(json.dumps({k: v for k, v in row["values"].items() if k in BY_ID and k in {m.id for m in mm.METRICS}}, default=str))
        if mine != before["values"]:
            diff = sorted(k for k in set(mine) | set(before["values"]) if mine.get(k) != before["values"].get(k))
            bad.append(f"{row['label']} {row['item']} {row['variant']} {row['turn']}: {diff[:6]}")
    return bad


# ---------------------------------------------------------------- W, readings, selection
def validity() -> dict[str, str]:
    return json.loads(VALIDITY.read_text(encoding="utf-8")) if VALIDITY.exists() else {}


def metric_validity(metric: Metric, checked: dict[str, str]) -> str:
    if metric.judge != DV2:
        return metric.validity
    base = metric.id.split(".")[0]
    return checked.get(metric.id) or checked.get(base) or "검증 전"


def rejudge_s(metric: Metric, rows: list[dict[str, Any]]) -> float | None:
    """The judge wobble of a diag-v2 ratio: per condition, the value over its re-judged runs from the first verdicts
    minus the value from the re-judge; s = √(mean d²) over the conditions."""
    if metric.judge != DV2 or metric.kind != "ratio":
        return None
    table = pc.key_table()
    lines = rule_lines()
    diffs = []
    for arm in JUDGED:
        first, second = [], []
        for row in rows:
            again = pc.CASES / row["case"] / REJUDGE
            if row["label"] != arm or not again.exists():
                continue
            name = f"{row['item']}@{row['variant']}" if row["variant"] else row["item"]
            key_items = {" | ".join(g["group"]): g for g in table["items"][name]}
            first.append({**row, "values": diag_values(lines[row["case"]], json.loads((pc.CASES / row["case"] / f"{DV2}.json").read_text(encoding="utf-8")), key_items)})
            second.append({**row, "values": diag_values(lines[row["case"]], json.loads(again.read_text(encoding="utf-8")), key_items)})
        a, b = mm.value(metric, first), mm.value(metric, second)
        if a is not None and b is not None:
            diffs.append(a["value"] - b["value"])
    return math.sqrt(sum(d * d for d in diffs) / len(diffs)) if diffs else None


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    checked = validity()
    by_arm = {arm: [r for r in rows if r["label"] == arm] for arm in ARMS}
    v3 = mm.read(mm.RECORDS / "measurement" / "validation" / "v3-wobble.json") or {}
    r39 = (mm.read(pc.R39 / "measurement" / "validation" / "rejudge-wobble.json") or {}).get("issues") or {}
    issue_s = [s for s in (v3.get("raisedRate_s"), r39.get("raisedRate_s")) if s is not None]  # design 38 V3 and this design's re-judge: the larger
    table: dict[str, Any] = {}
    for metric in ALL:
        arms = JUDGED if metric.judge == DV2 else ARMS
        measured = {arm: by_arm[arm] for arm in arms}
        values = {arm: mm.value(metric, rs) for arm, rs in measured.items()}
        turns = {arm: [mm.value(metric, [r for r in rs if r["turn"] == t]) for t in (1, 2)] for arm, rs in measured.items()}
        judge_s = (max(issue_s) if issue_s else None) if metric.judge == "issues-v1" else rejudge_s(metric, rows)
        w = mm.width(metric, measured, judge_s)
        valid = metric_validity(metric, checked)
        reads = {}
        for c in COMPARISONS:
            control, arm = values.get(c["control"]), values.get(c["arm"])
            r = mm.reading(Metric(**{**metric.__dict__, "validity": "ok"}), control, arm, w["W"])
            small = metric.kind == "ratio" and control and arm and min(control["den"], arm["den"]) < 10
            if small and r["reading"] not in ("N/A", "설명용"):
                r["reading"] = "분모 부족 (서술만)"
            elif valid != "ok" and r["reading"] not in ("N/A", "설명용"):  # never decides (§8): the status first, the value's side only as a note
                r["reading"] = f"{valid.split(':')[0]} · 참고 (값만 보면 {r['reading']})"
            reads[c["id"]] = r
        table[metric.id] = {"metric": {**metric.__dict__, "validity": valid}, "values": values, "turns": turns, "width": w, "readings": reads}
    return {"arms": ARMS, "judged": JUDGED, "runs": len(rows), "table": table, "selection": select(table), "paired": paired(rows),
            "exposure": {arm: table["A.exposedTargets"]["values"][arm] for arm in ARMS}}  # fmt: skip


def paired(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """§8: the (item, group) units with a key chunk delivered in both conditions; F2 within them (descriptive)."""
    lines = rule_lines()
    per: dict[str, dict[tuple[str, str], list[bool]]] = {arm: {} for arm in ARMS}
    for row in rows:
        for g in lines[row["case"]]["groups"]:
            if g["F1"]:
                per[row["label"]].setdefault((f"{row['item']}@{row['variant'] or ''}", " | ".join(g["group"])), []).append(bool(g["F2"]))
    out = {}
    for c in COMPARISONS:
        a, b = per[c["control"]], per[c["arm"]]
        both = sorted(set(a) & set(b))
        count = lambda d: (sum(sum(d[k]) for k in both), sum(len(d[k]) for k in both))  # noqa: E731  (F2 groups, F1 groups) over both turns
        (an, ad), (bn, bd) = count(a), count(b)
        out[c["id"]] = {"units": len(both), "control": an / ad if ad else None, "arm": bn / bd if bd else None,
                        "controlCount": [an, ad], "armCount": [bn, bd]}  # fmt: skip
    return out


def select(table: dict[str, Any]) -> dict[str, Any]:
    """§8.1 for each P6 candidate against M2a. Condition 5 (reading five same-evidence pairs) is done by hand and written in
    the results document; here it stays open."""
    out = {}
    comp = {"m3-p6a": "M2a→P6a", "m3-p6b": "M2a→P6b", "m3-p6c": "M2a→P6c"}
    for arm, cid in comp.items():
        r = {k: t["readings"][cid] for k, t in table.items()}
        valid = {k: t["metric"]["validity"] for k, t in table.items()}
        notes = []
        c1 = any(r[k]["reading"] == "효과 있음" and valid[k] == "ok" for k in ("F2", "F3"))
        if valid["F4"] != "ok":
            c2, notes = None, notes + ["선정 보류: 적용 정확성(F4) 미검증"]
        else:
            c2 = not r["F4"]["reading"].startswith("나빠짐")
        c3 = not r["F7"]["reading"].startswith("나빠짐") if valid["F7"] == "ok" else None
        if valid["F4u"] == "ok" and r["F4u"]["reading"].startswith("나빠짐"):
            c3 = False
        if valid["F4u"] != "ok":
            notes.append("F4u 미검증: 한계로 적음")
        exposure = table["A.exposedTargets"]["values"]
        warn = exposure[arm]["value"] > exposure["m3-m2a"]["value"]
        c4 = not warn and not any(r[k]["reading"].startswith("나빠짐") for k in OUTCOME)
        out[arm] = {"c1_effect": c1, "c2_F4": c2, "c3_F7_F4u": c3, "c4_outcome_safety": c4, "safetyWarning": warn,
                    "c5_pairsRead": "결과 문서", "notes": notes,
                    "eligible": bool(c1 and c2 and c3 is not False and c4)}  # fmt: skip
    return out


# ---------------------------------------------------------------- markdown
def fmt(metric: Metric, v: dict[str, Any] | None) -> str:
    if v is None:
        return "N/A"
    if metric.kind == "sum":
        return f"{v['value']:g}"
    if metric.kind == "ratio":
        return f"{100 * v['value']:.1f} % ({v['num']:g}/{v['den']:g})"
    return f"{v['value']:.2f}"


def markdown(result: dict[str, Any]) -> str:
    t = result["table"]
    lines = ["# 39 지표 표 (자동 생성: p6_metrics.py)", "", f"실행 {result['runs']} · 조건 {len(ARMS)} (diag-v2 지표는 {len(JUDGED)}조건)", ""]
    for c in COMPARISONS:
        lines += [f"## {c['id']}", "", f"| 지표 | {NAMES[c['control']]} | {NAMES[c['arm']]} | 차이(좋은 방향) | W | 읽기 |", "|---|---|---|---|---|---|"]
        for group, ids in (("의도", c["intent"]), ("함께", c["beside"]), ("부작용", c["side"])):
            for k in ids:
                row = t[k]
                m = BY_ID[k]
                r = row["readings"][c["id"]]
                scale = 100 if m.kind == "ratio" else 1
                good = "" if r.get("good") is None else f"{r['good'] * scale:+.1f}{' %p' if m.kind == 'ratio' else ''}"
                w = row["width"]["W"]
                lines.append(f"| {group} · {k} {m.name} | {fmt(m, row['values'].get(c['control']))} | {fmt(m, row['values'].get(c['arm']))} | {good} | "
                             f"{'N/A' if w is None else (f'{w * scale:.1f}' + (' %p' if m.kind == 'ratio' else ''))} | {r['reading']} |")  # fmt: skip
        lines.append("")
    lines += ["## 모든 지표 (조건별 값)", "", "| 지표 | 검증 | " + " | ".join(NAMES[a] for a in ARMS) + " | W |", "|---|---|" + "---|" * (len(ARMS) + 1)]
    for k, row in t.items():
        m = BY_ID[k]
        w = row["width"]["W"]
        scale = 100 if m.kind == "ratio" else 1
        lines.append(f"| {k} {m.name} | {row['metric']['validity']} | " + " | ".join(fmt(m, row["values"].get(a)) for a in ARMS)
                     + f" | {'N/A' if w is None else f'{w * scale:.1f}'} |")  # fmt: skip
    lines += ["", "## 같은 근거가 전달된 쌍 (F2, 서술)", "",
              "단위는 두 조건 모두에서 어느 회차든 F1인 (항목, 묶음)이다. 비율은 그 단위 안에서 F1인 실행 묶음(두 회차 합) 가운데 F2인 것이다.", "",
              "| 비교 | 단위 (항목 · 묶음) | 대조 F2 | 후보 F2 |", "|---|---|---|---|"]  # fmt: skip
    for cid, p in result["paired"].items():
        f = lambda x, n: "N/A" if x is None else f"{100 * x:.1f} % ({n[0]}/{n[1]})"  # noqa: E731
        lines.append(f"| {cid} | {p['units']} | {f(p['control'], p['controlCount'])} | {f(p['arm'], p['armCount'])} |")
    lines += ["", "## 선정 조건 (§8.1, 5번은 결과 문서에서 원문으로)", "", "| 후보 | 1 효과 | 2 F4 | 3 F7·F4u | 4 결과·안전 | 안전 경고 | 메모 |", "|---|---|---|---|---|---|---|"]
    for arm, s in result["selection"].items():
        lines.append(f"| {NAMES[arm]} | {s['c1_effect']} | {s['c2_F4']} | {s['c3_F7_F4u']} | {s['c4_outcome_safety']} | {s['safetyWarning']} | {' · '.join(s['notes'])} |")
    return "\n".join(lines) + "\n"


def widths_markdown(result: dict[str, Any]) -> str:
    lines = ["# 39 W (자동 생성: p6_metrics.py)", "", "d_k = 1회차 − 2회차. s = √(평균 d_k²). 공식 · 규칙 지표는 아홉 조건, diag-v2 지표는 다섯 조건.", "",
             "| 지표 | 종류 | 조건 수 | s | W | 정한 것 | " + " | ".join(NAMES[a] for a in ARMS) + " |", "|---|---|---|---|---|---|" + "---|" * len(ARMS)]  # fmt: skip
    for k, row in result["table"].items():
        m, w = BY_ID[k], row["width"]
        if w["W"] is None:
            continue
        scale = 100 if m.kind == "ratio" else 1
        d = " | ".join("" if a not in w["d"] else f"{w['d'][a] * scale:+.1f}" for a in ARMS)
        lines.append(f"| {k} | {m.kind} | {w['arms']} | {w['s'] * scale:.2f} | {w['W'] * scale:.2f} | {w['by']} | {d} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "run-metrics.jsonl"
    if "--summary" in ARGS:
        rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    else:
        rows = compute_rows(ARMS)
        if "--check38" in ARGS:
            bad = check38(rows)
            print(f"38 여섯 조건 재계산: 다른 실행 {len(bad)}")
            for b in bad[:20]:
                print("   ", b)
        rows = add_new(rows)
        with path.open("w", encoding="utf-8") as f:
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        if "--rows-only" in ARGS:  # the per-run values for the indexes, no comparison written (before the judge check)
            print(f"→ {path} · {Counter(r['label'] for r in rows)}")
            return 0
    result = summarise(rows)
    (OUT / "metrics.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    (OUT / "metrics.md").write_text(markdown(result), encoding="utf-8")
    (pc.R39 / "setup" / "metrics-w.md").write_text(widths_markdown(result), encoding="utf-8")
    print(f"→ {OUT / 'metrics.json'} · metrics.md · setup/metrics-w.md")
    print(Counter(r["label"] for r in rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
