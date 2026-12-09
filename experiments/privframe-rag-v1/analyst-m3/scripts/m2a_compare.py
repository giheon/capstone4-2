"""m2a before and after: design 37 `single-m2a` (2026-12-02) against design 38 `m3-m2a` (2026-12-09).

Both groups are the same twelve items × two turns, gold 0.6.0, rules m2a, analyst Sonnet 5.5 (Anthropic API). Everything
around the analyst changed between them (the VLM model and prompts, the detectors, the tracker, OCR, the candidate
check, the responder fixes, a fixed observation per video), so this is a before/after of the whole environment, not a
test of one change. No adoption verdict is drawn.

1. Every metric of design 38 (m3_metrics.run_metrics, the same code) on both groups, except those design 37's records
   cannot give (NOT_COMPUTABLE, with the reason). E0-2d is counted without diag-judge.json on both sides; cost is the
   analyst's (design 37 recorded no responder cost).
2. The noise yardstick is design 38's W (two turns × six arms on the same items); each group's own turn difference and
   a bootstrap over the twelve items are shown beside it, for reference.
3. The observation the analyst read: persons, tracks, texts, plates, segments, appearance items, the first call's input,
   the perception lines of the scorer, per video. Both groups read one observation per video (design 37 through the
   stage cache, design 38 by forking from one base per video): the file hash is counted per video to show it.
4. The cause index of design 38 (m3_causes.causes_of) on both groups, with E-R left out on both sides (design 37 has no
   retrieval trace; the re-run of the queries is retrieval_attribution.py, reported apart).

Writes experiments/privframe-rag-v1/analyst-m3/m2a-before-after/{run-metrics.jsonl, compare.json, compare.md}.
Usage (repository root):
  PRIVFRAME_TORCH_DEVICE=cpu uv run --no-sync --group models python experiments/privframe-rag-v1/analyst-m3/scripts/m2a_compare.py
"""
from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import m3_causes as mc3  # noqa: E402
import m3_metrics as mm  # noqa: E402  (sets the import paths and argv for the shared scripts)

BEFORE, AFTER = "single-m2a", "m3-m2a"
GROUPS = [BEFORE, AFTER]
NAMES = {BEFORE: "전 (37)", AFTER: "후 (38)"}
OUT = HERE.parent / "m2a-before-after"
ANALYSIS = mm.RUNS.parent / "analysis"
RESPONDER = ANALYSIS / "m2-responder-check.single-m2a+m3-m2a.json"
W38 = mm.OUT / "metrics.json"
DIAG = "diag-judge.json"
VIDEOS = ["R01", "R02", "R03", "R04"]
PRINTED = ("printed", "printed_or_screen")  # the person describer's word for a printed or on-screen figure: independent-v2 · cues-v1
COST_RULE = 0.30  # design 38 §7.4: cost is read against a 30 % rise, not a width

NO_TRACE = "설계 37 기록에 analyst/retrieval-trace.jsonl이 없다. 분석가 질의의 풀을 알 수 없어 ㉮가 ㉯ · ㉰로 잘못 분류된다. 질의를 다시 돌린 retrieval_attribution.py 결과를 따로 싣는다"
DIAG_V1 = "판정 diag-v1(diag-judge.json)에 기댄다. 설계 37 single-m2a 기록은 이 판정기를 맞춘 표본(tune1~4g)이라 다시 판정하면 자기 학습 자료를 채점하게 된다. 그래서 돌리지 않았다(사용자 승인)"
NOT_COMPUTABLE = {
    "E-R.a": NO_TRACE, "E-R.b": NO_TRACE, "E-R.c": NO_TRACE,
    "E1-1": "청크 예산을 retrieval-trace에서 다시 세는데 설계 37에는 그 기록이 없다. 37은 24회 모두 '불명확'이 된다(E1-1.unclear 줄)",
    "E1-3": DIAG_V1, "E2-1": DIAG_V1, "E2-2": DIAG_V1, "E2-3": DIAG_V1, "E3-1": DIAG_V1, "E3-2": DIAG_V1, "E3-3": DIAG_V1, "E4-2": DIAG_V1,
    "R.costUsd": "설계 37은 응답기 비용을 기록하지 않았다(responderUsd 없음). 분석가 비용 R.analystUsd로 바꿔 비교한다",
    "R.seconds": "설계 37 기록에 실행 시간(seconds)이 없다",
}  # fmt: skip
ANALYST_USD = mm.Metric("R.analystUsd", "분석가 비용 (실행당, USD)", "부품", "mean", "실행", "down", note="W는 설계 38 R.costUsd의 W(응답기 몫 ≈ $0.001)")
E02D = replace(mm.BY_ID["E0-2d"], name="E0-2d 평가 도구 오류 (diag-judge 제외)")
OBS = [
    ("O.persons", "인물 그룹"), ("O.printed", "인쇄물 · 화면 인물 그룹 (depiction printed)"), ("O.faceTracks", "얼굴 트랙"),
    ("O.personTracks", "몸 트랙"), ("O.textTracks", "글자 트랙"), ("O.texts", "글자 대상"), ("O.plates", "번호판 대상"),
    ("O.segments", "장면 구간"), ("O.ambiguities", "모호함 기록"), ("O.appearance", "외모 항목 (인물 합)"),
    ("O.describedChars", "인물 설명 글자 수 (합)"), ("O.firstInput", "분석가 첫 호출 입력 토큰"),
    ("O.found", "인식: 찾음 (gold.perception.found)"), ("O.mixed", "인식: 섞임 (gold.perception.mixed)"),
    ("O.planned", "계획 반영 (gold.plan.reflected)"), ("O.fidelity", "가림 충실도 (gold.render.fidelity)"),
    ("O.checks", "출력 검증 통과 (gold.result.checks)"), ("O.failed", "출력 검증 실패로 끝난 실행"),
]  # fmt: skip


# ---------------------------------------------------------------- one run
def poster_ids(case_dir: Path) -> set[str]:
    """m3_causes.poster_ids with design 37's word for a printed figure too (cues-v1 wrote printed_or_screen)."""
    attributes = {**(mm.read(case_dir / "perception" / "person_attributes.json") or {}), **(mm.read(case_dir / "perception" / "person_attributes_more.json") or {})}
    return {pid for pid, a in attributes.items() if isinstance(a, dict) and a.get("depiction") in PRINTED}


mc3.poster_ids = poster_ids  # causes_of looks it up at call time


def observation(record: dict[str, Any], case_dir: Path, events: list[dict[str, Any]]) -> dict[str, Any]:
    path = case_dir / "understanding.json"
    u = mm.read(path) or {}
    persons = u.get("persons") or []
    attrs = [p.get("attributes") or {} for p in persons]
    kinds = Counter(t.get("kind") for t in u.get("tracks") or [])
    first = next((e for e in events if e["kind"] == "llm" and str(e.get("agent") or "").startswith("legal_analyst")), None)
    lines = record.get("lines") or {}
    values = {
        "O.persons": len(persons), "O.printed": sum(a.get("depiction") in PRINTED for a in attrs),
        "O.faceTracks": kinds.get("face", 0), "O.personTracks": kinds.get("person", 0) + kinds.get("body", 0), "O.textTracks": kinds.get("text", 0),
        "O.texts": len(u.get("texts") or []), "O.plates": len(u.get("plates") or []), "O.segments": len(u.get("segments") or []),
        "O.ambiguities": len(u.get("ambiguities") or []), "O.appearance": sum(len(a.get("appearance") or []) for a in attrs),
        "O.describedChars": sum(len(str(a.get("description_ko") or "")) for a in attrs),
        "O.firstInput": int(first.get("tokensIn") or 0) if first else None,  # tokensIn already holds the cached part
        "O.found": lines.get("gold.perception.found"), "O.mixed": lines.get("gold.perception.mixed"),
        "O.planned": lines.get("gold.plan.reflected"), "O.fidelity": lines.get("gold.render.fidelity"),
        "O.checks": lines.get("gold.result.checks"), "O.failed": float(record["status"] == "FAILED"),
    }  # fmt: skip
    return {"values": values, "trackKinds": dict(kinds), "understandingSha": hashlib.sha256(path.read_bytes()).hexdigest()[:12] if path.exists() else None}


def adjust(row: dict[str, Any], case_dir: Path, record: dict[str, Any]) -> dict[str, Any]:
    """The same metric on both sides: drop what design 37 cannot give, E0-2d without diag-judge, the analyst's cost."""
    values = {k: v for k, v in row["values"].items() if k not in NOT_COMPUTABLE}
    errors = [name for name in row["judgeErrors"] if name != DIAG]
    io = case_dir / "responder-io.jsonl"
    responder_failed = io.exists() and any("error" in json.loads(line) for line in io.read_text(encoding="utf-8").splitlines() if line.strip())
    values["E0-2d"] = [float(bool(errors) or responder_failed or not (case_dir / "score.json").exists()), 1.0]
    values["R.analystUsd"] = [float(record.get("costUsd") or 0), 1.0]
    return {**row, "values": values, "judgeErrorsCompared": errors}


def vlm_cost(case_dir: Path) -> float | None:
    """The perception models' cost recorded in a case's events (design 37 recorded none)."""
    path = case_dir / "events.jsonl"
    if not path.exists():
        return None
    spent = [float(e.get("costUsd") or 0) for e in (json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()) if e.get("kind") == "llm" and not str(e.get("agent") or "").startswith("legal_analyst")]
    return round(sum(spent), 4) if spent else None


# ---------------------------------------------------------------- aggregation
def metrics_compared() -> list[mm.Metric]:
    out = []
    for m in mm.METRICS:
        if m.id in NOT_COMPUTABLE:
            continue
        out.append(E02D if m.id == "E0-2d" else m)
        if m.id == "R.costUsd":
            out.append(ANALYST_USD)
    if ANALYST_USD not in out:
        out.append(ANALYST_USD)
    return out


def compare(metric: mm.Metric, by: dict[str, list[dict[str, Any]]], widths: dict[str, Any]) -> dict[str, Any]:
    values = {g: mm.value(metric, by[g]) for g in GROUPS}
    turns = {g: [mm.value(metric, [r for r in by[g] if r["turn"] == t]) for t in (1, 2)] for g in GROUPS}
    own = {g: (t[0]["value"] - t[1]["value"]) if t[0] is not None and t[1] is not None else None for g, t in turns.items()}
    w = (widths.get("R.costUsd" if metric.id == "R.analystUsd" else metric.id) or {}).get("width", {}).get("W")
    said = mm.reading(metric, values[BEFORE], values[AFTER], w)
    label = {"효과 있음": "W 밖 · 좋아짐", "나빠짐": "W 밖 · 나빠짐", "판단하기 어려움": "W 안"}
    head, _, rest = said["reading"].partition(" (")
    said["label"] = label.get(head, head) + (f" ({rest}" if rest else "")
    if metric.id == ANALYST_USD.id and values[BEFORE] and values[AFTER]:  # the mean floor 0.5 of W means nothing in dollars
        rise = values[AFTER]["value"] / values[BEFORE]["value"] - 1
        w, said["label"] = None, f"30 % 규칙: {rise * 100:+.0f} % ({'넘음' if rise > COST_RULE else '안'})"
    said["ci95"] = mm.bootstrap(metric, by[AFTER], by[BEFORE])
    return {"metric": metric.__dict__, "values": values, "turns": turns, "ownTurnDiff": own, "W": w, **said}


def observation_table(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for g in GROUPS:
        for video in VIDEOS:
            mine = [r for r in rows if r["label"] == g and r["item"] == video]
            cell: dict[str, Any] = {"runs": len(mine), "observations": len({r["observation"]["understandingSha"] for r in mine})}
            for key, _ in OBS:
                xs = [r["observation"]["values"][key] for r in mine if r["observation"]["values"].get(key) is not None]
                cell[key] = {"mean": round(sum(xs) / len(xs), 3), "min": min(xs), "max": max(xs)} if xs else None
            cell["vlmUsd"] = sorted({r["vlmUsd"] for r in mine if r["vlmUsd"] is not None}) or None
            out[f"{g}/{video}"] = cell
    return out


def per_item(by: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    out = []
    units = sorted({(r["item"], r["variant"] or "") for r in by[AFTER]})
    for item, variant in units:
        row: dict[str, Any] = {"item": item, "variant": variant}
        for g in GROUPS:
            mine = [r for r in by[g] if r["item"] == item and (r["variant"] or "") == variant]
            v = lambda key: [r["values"].get(key) for r in mine]  # noqa: E731
            row[g] = {
                "allRight": sum(int(x[0]) for x in v("A.allRight.variants" if variant else "A.allRight.base") if x), "runs": len(mine),
                "exposed": sum(x or 0 for x in v("A.exposedTargets")), "over": sum(x or 0 for x in v("A.overTargets")),
                "raised": [sum(x[0] for x in v("C.raised") if x), sum(x[1] for x in v("C.raised") if x)],
                "cited": [sum(x[0] for x in v("D.cited") if x), sum(x[1] for x in v("D.cited") if x)],
                "failed": sum(1 for r in mine if r["status"] == "FAILED"), "analystUsd": round(sum(x[0] for x in v("R.analystUsd") if x), 4),
            }  # fmt: skip
        out.append(row)
    return out


def cause_tables(cause_rows: list[dict[str, Any]], rows: list[dict[str, Any]]) -> dict[str, Any]:
    kinds = Counter((r["label"], r["kind"], r["owner"]) for r in cause_rows)
    et: dict[str, Counter[str]] = {g: Counter() for g in GROUPS}
    pairs = Counter()
    for m in rows:
        for p in m["chain"]:
            if not p["wrong"]:
                continue
            pairs[m["label"]] += 1
            found = [r for r in cause_rows if r["case"] == m["case"] and r["kind"] in ("노출", "과잉 가림") and r["about"] == p["target"]]
            et[m["label"]][found[0]["owner"] if found else "분석가"] += 1
    return {"kindOwner": [{"label": g, "kind": k, "owner": o, "n": n} for (g, k, o), n in sorted(kinds.items())], "eT": {g: dict(c) for g, c in et.items()}, "wrongPairs": dict(pairs)}


# ---------------------------------------------------------------- markdown (tables only; the reading is in m2a-before-after.md)
def fmt_w(metric: dict[str, Any], w: float | None) -> str:
    if w is None:
        return "–"
    return f"{w * 100:.0f} %p" if metric["kind"] == "ratio" else f"{w:.2f}" if metric["kind"] == "mean" else f"{w:.1f}"


def fmt_diff(metric: dict[str, Any], d: float | None) -> str:
    if d is None:
        return "–"
    return f"{d * 100:+.0f} %p" if metric["kind"] == "ratio" else f"{d:+.3f}" if metric["kind"] == "mean" else f"{d:+g}"


def markdown(result: dict[str, Any]) -> str:
    lines = ["# m2a 전후 지표표 (자동 생성: `scripts/m2a_compare.py`)", "",
             "전 = 설계 37 `single-m2a` (2026-12-02), 후 = 설계 38 `m3-m2a` (2026-12-09). 각 24회(기본만 8 · 변형만 16). 차이 = 후 − 전.",
             "W는 설계 38의 폭(같은 12항목 · 2회차 · 6조건의 회차 차이)을 빌린 것이다. 'W 밖'은 차이가 그 폭보다 크다는 뜻일 뿐 원인을 말하지 않는다. 회차 차이는 각 묶음 안의 1회차 − 2회차.", ""]  # fmt: skip
    lines += ["| 지표 | 축 · 종류 | 전 | 후 | 차이 | W(38) | 판독 | 95 % 구간 (참고) | 회차 차이 전 · 후 |", "|---|---|---|---|---|---|---|---|---|"]
    for key, t in result["table"].items():
        m = t["metric"]
        metric = mm.BY_ID.get(key) or (ANALYST_USD if key == ANALYST_USD.id else None)
        cell = lambda v: mm.fmt(metric, v)  # noqa: E731
        ci = t.get("ci95")
        own = " · ".join(fmt_diff(m, t["ownTurnDiff"][g]) for g in GROUPS)
        lines.append(f"| `{key}` {m['name']} | {m['axis']} · {m['kind']} | {cell(t['values'][BEFORE])} | {cell(t['values'][AFTER])} | {fmt_diff(m, t.get('diff'))} | {fmt_w(m, t['W'])} | {t['label']} | {'–' if not ci else fmt_diff(m, ci[0]) + ' ~ ' + fmt_diff(m, ci[1])} | {own} |")
    lines += ["", "## 계산하지 않은 지표", "", "| 지표 | 이유 |", "|---|---|"] + [f"| `{k}` | {v} |" for k, v in NOT_COMPUTABLE.items()]
    lines += ["", f"E1-1 불명확: 전 {result['e11Unclear'][BEFORE]}회 · 후 {result['e11Unclear'][AFTER]}회.", ""]
    lines += ["## 관찰 (영상별: 평균 [최소~최대])", "", "| 항목 | " + " | ".join(f"{v} {NAMES[g]}" for v in VIDEOS for g in GROUPS) + " |", "|---|" + "---|" * (2 * len(VIDEOS))]
    obs = result["observation"]
    lines.append("| 실행 수 · 서로 다른 관찰 | " + " | ".join(f"{obs[f'{g}/{v}']['runs']} · {obs[f'{g}/{v}']['observations']}" for v in VIDEOS for g in GROUPS) + " |")
    for key, name in OBS:
        cells = []
        for v in VIDEOS:
            for g in GROUPS:
                c = obs[f"{g}/{v}"][key]
                cells.append("–" if c is None else f"{c['mean']:g}" if c["min"] == c["max"] else f"{c['mean']:g} [{c['min']:g}~{c['max']:g}]")
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    lines.append("| VLM 비용 (USD, 기록) | " + " | ".join("기록 없음" if not obs[f"{g}/{v}"]["vlmUsd"] else " · ".join(f"{x:g}" for x in obs[f"{g}/{v}"]["vlmUsd"]) for v in VIDEOS for g in GROUPS) + " |")
    lines += ["", "## 항목별", "", "| 항목 | 모두 맞음 전 · 후 | 노출 전 · 후 | 과잉 가림 전 · 후 | 쟁점 제기 전 · 후 | 근거 인용 전 · 후 | 출력 검증 실패 전 · 후 | 분석가 비용 전 · 후 |", "|---|---|---|---|---|---|---|---|"]
    for r in result["perItem"]:
        b, a = r[BEFORE], r[AFTER]
        frac = lambda x: f"{x[0]:g}/{x[1]:g}"  # noqa: E731
        lines.append(f"| {r['item']}{'@' + r['variant'] if r['variant'] else ''} | {b['allRight']}/{b['runs']} · {a['allRight']}/{a['runs']} | {b['exposed']:g} · {a['exposed']:g} | {b['over']:g} · {a['over']:g} | {frac(b['raised'])} · {frac(a['raised'])} | {frac(b['cited'])} · {frac(a['cited'])} | {b['failed']} · {a['failed']} | {b['analystUsd']:.3f} · {a['analystUsd']:.3f} |")
    owners = ["분석가", "RAG", "영상 인식", "계획·렌더", "응답기", "판정 모델", "미확정"]
    kinds = ["노출", "과잉 가림", "범위 초과", "사실 미확보", "쟁점 미제기", "근거 미전달", "미인용", "판단 틀림", "결함", "질문 낭비", "판단 차이"]
    lines += ["", "## 원인 색인 (설계 38 규칙, E-R 없이: ②는 두 묶음 모두 '미확정')", ""]
    ko = result["causes"]["kindOwner"]
    for g in GROUPS:
        lines += [f"### {NAMES[g]}", "", "| 종류 | " + " | ".join(owners) + " | 합 |", "|---|" + "---|" * (len(owners) + 1)]
        for kind in kinds:
            c = {x["owner"]: x["n"] for x in ko if x["label"] == g and x["kind"] == kind}
            if c:
                lines.append(f"| {kind} | " + " | ".join(str(c.get(o, "")) for o in owners) + f" | {sum(c.values())} |")
        lines.append("")
    lines += ["### E-T 오답 (실행, 대상) 쌍의 원인 주체", "", "| 묶음 | 쌍 | " + " | ".join(owners) + " |", "|---|---|" + "---|" * len(owners)]
    for g in GROUPS:
        c = result["causes"]["eT"][g]
        lines.append(f"| {NAMES[g]} | {result['causes']['wrongPairs'].get(g, 0)} | " + " | ".join(str(c.get(o, "")) for o in owners) + " |")
    lines += ["", "## 노출 · 과잉 가림 · 결함 줄", "", "| 묶음 | 항목 | 회차 | 케이스 | 종류 | 대상 | 원인 주체 | 하위 원인 |", "|---|---|---|---|---|---|---|---|"]
    for r in result["causeRows"]:
        if r["kind"] in ("노출", "과잉 가림", "범위 초과", "결함", "질문 낭비", "판단 차이"):
            lines.append(f"| {NAMES[r['label']]} | {r['item']}{'@' + r['variant'] if r['variant'] else ''} | {r['turn']} | {r['case'][-4:]} | {r['kind']} | {r['about']} | {r['owner']} | {str(r['sub']).replace('|', '/')[:120]} |")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- main
def main() -> int:
    from privframe.core.infra.settings import CoreSettings
    from privframe.harness.corpus import open_index
    from privframe.service import goldset
    from privframe.service.runner import RunManager

    import yaml

    settings = CoreSettings()
    manager = RunManager(settings, recover=False)  # reads only
    records = [{**json.loads(line), "label": g} for g in GROUPS for line in (mm.RUNS / f"{g}.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    after = next(r for r in records if r["label"] == AFTER)
    index = open_index(settings, after["profile"], after.get("overrides") or {})  # the same RAG settings on both sides; only E-R reads it
    pools = mm.Pools(index, goldset.load_rules(mm.vc.GOLD))
    tags = (yaml.safe_load((HERE.parent / "issue-tags.yaml").read_text(encoding="utf-8")) or {}).get("tags") or {}
    responder = mm.read(RESPONDER) or {}
    stored = {r["case"]: r for r in (json.loads(line) for line in (mm.OUT / "run-metrics.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()) if r["label"] == AFTER}
    rows, cause_rows, mismatches = [], [], []
    try:
        for n, record in enumerate(records, 1):
            raw = mm.run_metrics(manager, settings, pools, tags, record)
            case_dir = mm.CASES / record["case"]
            if record["label"] == AFTER:  # the same code on the same records must give design 38's values
                old = stored[record["case"]]["values"]
                mismatches += [(record["case"], k) for k in set(old) | set(raw["values"]) if old.get(k) != raw["values"].get(k)]
            row = adjust(raw, case_dir, record)
            events = list(manager.get(record["case"]).events)
            row["observation"] = observation(record, case_dir, events)
            row["vlmUsd"] = vlm_cost(mm.CASES / record["base"]) if record.get("base") else vlm_cost(case_dir)
            rows.append(row)
            cause_rows += mc3.causes_of(manager, settings, record, {**raw, "eR": []}, responder)
            if n % 12 == 0:
                print(f"{n}/{len(records)}", flush=True)
    finally:
        manager.close()
    print(f"설계 38 저장값과 다른 값: {len(mismatches)}개 {mismatches[:6]}")

    by = {g: [r for r in rows if r["label"] == g] for g in GROUPS}
    widths = (mm.read(W38) or {}).get("table") or {}
    table = {m.id: compare(m, by, widths) for m in metrics_compared()}
    result = {
        "groups": GROUPS, "names": NAMES, "runs": {g: len(by[g]) for g in GROUPS}, "table": table,
        "notComputable": NOT_COMPUTABLE, "e11Unclear": {g: sum(1 for r in by[g] if "E1-1.unclear" in r["values"]) for g in GROUPS},
        "observation": observation_table(rows), "perItem": per_item(by), "causes": cause_tables(cause_rows, rows), "causeRows": cause_rows,
        "storedMismatches": mismatches,
        "limits": {g: {"calls": sum(len(r["limits"]) for r in by[g]), "stops": dict(Counter(str(c["stop"]) for r in by[g] for c in r["limits"])),
                       "maxIn": max((c["in"] for r in by[g] for c in r["limits"]), default=None), "maxOut": max((c["out"] for r in by[g] for c in r["limits"]), default=None)} for g in GROUPS},
        "notSupportedRight": {g: dict(Counter("·".join(x["missing"]) for r in by[g] for x in r["notSupportedRight"])) for g in GROUPS},
        "exposures": {g: [{"case": r["case"], "item": r["item"], "variant": r["variant"], "turn": r["turn"], **x} for r in by[g] for x in r["exposures"]] for g in GROUPS},
    }  # fmt: skip
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "run-metrics.jsonl").open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
    (OUT / "compare.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    (OUT / "compare.md").write_text(markdown(result), encoding="utf-8")
    print(f"→ {OUT / 'compare.json'} · {OUT / 'compare.md'}")
    outside = defaultdict(list)
    for key, t in table.items():
        if t["label"].startswith("W 밖"):
            outside[t["label"]].append(key)
    for label, keys in outside.items():
        print(label, len(keys), keys)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
