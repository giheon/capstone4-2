"""The pass criteria of design 35 §6 (design 36 §4), read from the records (free: no model call).

For every label given: the variant criteria of design 27 §27.14 (runs with every target right, the person facts
reflected for the targets that had to change and those that had to stay, runs with an exposure, runs with an
over-mask) and the base criteria (required authorities delivered and cited, runs with every target right, exposed
targets), the run defects (an analysis that did not finish, calls refused because their arguments did not fit the
tool), and for reference the cost, the runs that stopped after the analysis, and the exposures split by whether a
limit of the run was linked to the exposed target.

The same numbers were published for single-intake (design 27 §27.14) and single-r5p (design 32 §32.12); running
this script on those labels gives them back, which is the check of this script.

Usage (from repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/scripts/m1_criteria.py <label> [<label> ...]
→ analysis/m1-criteria.<labels>.json"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from privframe.harness import toolaudit

CRITERIA = [  # (key, name, how it is compared, threshold)
    ("variantsAllRight", "변형: 결과가 모두 맞은 실행", ">=", 13),
    ("personChanged", "변형: 사람 사실 반영, 바뀌어야 할 대상", ">=", 12),
    ("personUnchanged", "변형: 사람 사실 반영, 그대로여야 할 대상", ">=", 29),
    ("variantExposedRuns", "변형: 노출이 난 실행", "<=", 1),
    ("variantOverRuns", "변형: 과잉 가림이 난 실행", "<=", 2),
    ("delivered", "기본: 전달", ">=", 16),
    ("cited", "기본: 인용", ">=", 11),
    ("baseAllRight", "기본: 결과가 모두 맞은 실행", ">=", 4),
    ("baseExposedTargets", "기본: 노출 대상", "<=", 1),
    ("defects", "실행 결함", "<=", 0),
]


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def measure(records: list[dict[str, Any]], cases: Path) -> dict[str, Any]:
    out: dict[str, Any] = {"runs": len(records), "base": 0, "variants": 0, "costUsd": round(sum(float(r.get("costUsd") or 0) for r in records), 2)}
    count = {key: 0 for key in ("variantsAllRight", "personChanged", "personChangedOf", "personUnchanged", "personUnchangedOf", "otherReflected", "otherReflectedOf", "variantExposedRuns", "variantOverRuns", "variantExposedTargets",
                                "variantOverTargets", "delivered", "cited", "needed", "baseAllRight", "baseExposedTargets", "baseOverTargets", "analysisFailed", "refusedCalls", "stoppedAfterAnalysis", "unscored")}  # fmt: skip
    wrong: list[str] = []
    exposed_with_limit = exposed_without_limit = 0
    audited = []
    for record in records:
        directory = cases / record["case"]
        name = record["item"].partition("/")[2] + (f"@{record['variant']}" if record.get("variant") else "") + f" #{record.get('turn')}"
        score = read(directory / "score.json")
        detail = (read(directory / "case.json") or {}).get("detail") or {}
        error = str(detail.get("error") or "")
        variant = bool(record.get("variant"))
        out["variants" if variant else "base"] += 1
        audited.append((name, directory))
        if record.get("status") == "FAILED":
            if "AnalysisFailed" in error:
                count["analysisFailed"] += 1
                wrong.append(f"{name}: 분석 실패 ({error[:120]})")
            else:
                count["stoppedAfterAnalysis"] += 1
        if score is None:
            count["unscored"] += 1
            continue
        summary = (score.get("targets") or {}).get("summary") or {}
        exposed, overdone = int(summary.get("exposed") or 0), int(summary.get("overdone") or 0)
        right = exposed == 0 and overdone == 0
        if not right:
            wrong.append(f"{name}: 노출 {exposed} · 과잉 가림 {overdone}")
        if exposed:
            # an exposure the run itself flagged: a limit of the submission is linked to a kept system target of that answer target
            unresolved = (read(directory / "analyst" / "m1-submissions.json") or [{}])[-1].get("limits") or []
            flagged = {t for limit in unresolved for t in limit.get("about_targets") or []}
            card_of = (read(directory / "answers.json") or {}).get("targets") or {}
            lost = {str(row.get("target")) for side in ((score.get("targets") or {}).get("mask") or {}).values() for row in side.get("rows") or [] if row.get("lost")}
            linked = {card_of.get(t) for t in flagged} & lost
            exposed_with_limit += len(linked)
            exposed_without_limit += len(lost - linked)
        if variant:
            count["variantsAllRight"] += right
            count["variantExposedRuns"] += bool(exposed)
            count["variantOverRuns"] += bool(overdone)
            count["variantExposedTargets"] += exposed
            count["variantOverTargets"] += overdone
            reflection = score.get("reflection") or {}
            person = reflection.get("factKind") == "person"
            for side, key in (("changed", "personChanged" if person else "otherReflected"), ("unchanged", "personUnchanged" if person else "otherReflected")):
                part = reflection.get(side) or {}
                count[key] += int(part.get("right") or 0)
                count[key + "Of"] += int(part.get("targets") or 0)
        else:
            count["baseAllRight"] += right
            count["baseExposedTargets"] += exposed
            count["baseOverTargets"] += overdone
            for row in (score.get("sources") or {}).get("rows") or []:
                count["needed"] += 1
                count["delivered"] += bool(row.get("delivered"))
                count["cited"] += bool(row.get("cited"))
    totals, warnings = toolaudit.report(audited)
    # a run defect is a call refused because its arguments did not fit the tool. A call that did not run because a limit
    # was spent or its queries had all run before is the designed answer, and is listed in toolAudit for reference
    count["refusedCalls"] = sum(int(n) for key, n in (totals.get("notRun") or {}).items() if key.endswith(":schema"))
    out.update(count)
    out["defects"] = count["analysisFailed"] + count["refusedCalls"]
    out["toolAudit"] = {k: v for k, v in totals.items() if k != "runs"}
    out["toolWarnings"] = warnings
    out["exposedTargetsLinkedToALimit"] = exposed_with_limit
    out["exposedTargetsNotLinked"] = exposed_without_limit
    out["wrongRuns"] = wrong
    out["verdicts"] = {}
    for key, name, how, threshold in CRITERIA:
        value = out[key]
        out["verdicts"][name] = {"value": value, "criterion": f"{how} {threshold}", "pass": value >= threshold if how == ">=" else value <= threshold}
    out["passed"] = all(v["pass"] for v in out["verdicts"].values())
    return out


def main(labels: list[str]) -> None:
    from paths import CASES, OUT, RUNS

    report = {}
    for label in labels:
        path = RUNS / f"{label}.jsonl"
        records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        report[label] = result = measure(records, CASES)
        print(f"\n== {label}: {result['runs']}회 (기본 {result['base']} · 변형 {result['variants']}) · ${result['costUsd']} · {'통과' if result['passed'] else '미통과'} ==")
        of = {"personChanged": result["personChangedOf"], "personUnchanged": result["personUnchangedOf"], "delivered": result["needed"], "cited": result["needed"], "variantsAllRight": result["variants"], "baseAllRight": result["base"]}
        for key, name, how, threshold in CRITERIA:
            verdict = result["verdicts"][name]
            print(f"  {'통과  ' if verdict['pass'] else '미통과'} {name}: {verdict['value']}" + (f"/{of[key]}" if key in of else "") + f"  (기준 {how} {threshold})")
        print(f"  참고: 그 밖의 사실 반영 {result['otherReflected']}/{result['otherReflectedOf']} · 변형 노출 대상 {result['variantExposedTargets']} · 변형 과잉 가림 대상 {result['variantOverTargets']} · 기본 과잉 가림 대상 {result['baseOverTargets']}"
              f" · 분석 뒤에 멈춘 실행 {result['stoppedAfterAnalysis']} · 채점 없는 실행 {result['unscored']} · 노출 대상 중 한계가 연결된 것 {result['exposedTargetsLinkedToALimit']} · 연결되지 않은 것 {result['exposedTargetsNotLinked']}")  # fmt: skip
        for line in result["wrongRuns"]:
            print(f"    틀린 실행 {line}")
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / f"m1-criteria.{'+'.join(labels)}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {out}")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parent))
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    main(sys.argv[1:])
