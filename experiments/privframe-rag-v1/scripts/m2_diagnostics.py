"""The diagnostics of design 37 §4 and the reading of §5, computed from the records (free: the fact judge's verdicts
must already be in the case folders, `python -m privframe.harness.factjudge judge`).

For every label: the pass criteria of design 35 §6 as m1_criteria.py computes them, and the six diagnostics:
1. required facts not asked: the answers' `required_facts` no delivered question was matched to (table C of the scorer);
2. per-target facts: every (fact, person) pair by the fact judge's status (secured, unknown_ok, question_fault, wrong,
   not_asked), the people's facts and the case's facts apart, beside the scorer's own "사람 사실 확보율";
3. how the questions were built: question units with an error (group_target, group_options, pick_targets, two_facts)
   in number and as a share of the units asked, rows not delivered by reason, questions delivered with a value renamed;
4. what was not secured, by how the submission explains it (effect, mentioned, absent);
5. analyses without a supporting authority, and with reference material only;
6. the diagnostics of m1_diagnostics.py;
and the exposures, run by run.

Then the reading fixed before the measurement (§5): the smallest difference read as one is the larger of 2 (10 points for
a share) and the difference between the two measurements of m1 (12-02 `single-m1` and this measurement's rerun);
m1 → m2a compares m2a with the rerun of the same day, m2a → m2b compares m2b with m2a. A difference within it is
written as "이 측정으로는 판단하기 어려움", never as "no difference". "Did not go down" is read as "did not go down by
more than the smallest difference" (written down before the measurement, design 37 §8).

Usage (from repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/scripts/m2_diagnostics.py
→ analysis/m2-diagnostics.json"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

EARLIER, RERUN, M2A, M2B = "single-m1", "single-m1-rerun", "single-m2a", "single-m2b"
LABELS = [EARLIER, RERUN, M2A, M2B]
STATUSES = ("secured", "unknown_ok", "question_fault", "wrong", "not_asked")
VARIANT_CRITERIA = ("변형: 결과가 모두 맞은 실행", "변형: 사람 사실 반영, 바뀌어야 할 대상", "변형: 사람 사실 반영, 그대로여야 할 대상", "변형: 노출이 난 실행", "변형: 과잉 가림이 난 실행")


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def measure(label: str) -> dict[str, Any]:
    from m1_criteria import measure as criteria
    from m1_diagnostics import diagnose, totals
    from paths import CASES, RUNS

    from privframe.core.infra.settings import CoreSettings
    from privframe.service.runner import RunManager

    records = [json.loads(line) for line in (RUNS / f"{label}.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    out: dict[str, Any] = {"runs": len(records), "criteria": criteria(records, CASES)}
    facts_not_asked: Counter[str] = Counter()
    needed = asked = 0
    pairs: dict[str, Counter[str]] = {"person": Counter(), "case": Counter()}
    units = with_error = 0
    kinds: Counter[str] = Counter()
    levels: Counter[str] = Counter()
    unjudged = 0
    lenient = [0, 0]
    exposures = []
    manager = RunManager(CoreSettings(), recover=False)  # reads only
    rows = []
    try:
        for record in records:
            directory = CASES / record["case"]
            name = record["item"].partition("/")[2] + (f"@{record['variant']}" if record.get("variant") else "") + f" {record.get('turn')}회차"
            score = read(directory / "score.json") or {}
            facts = score.get("facts") or {}
            needed += len(facts.get("needed") or [])
            asked += len(facts.get("asked") or [])
            facts_not_asked.update(f"{record['item'].partition('/')[2]}:{f}" for f in facts.get("needed") or [] if f not in (facts.get("asked") or []))
            person = facts.get("person") or {}
            lenient[0] += len(person.get("secured") or [])
            lenient[1] += len(person.get("needed") or [])
            verdict = read(directory / "fact-judge.json")
            if verdict is None:
                unjudged += 1
            else:
                for f in verdict["facts"]:
                    pairs["person" if f["person"] else "case"][str(f["status"])] += 1
                for q in verdict["questions"]:
                    units += 1
                    with_error += bool(q["errors"])
                    kinds.update(q["errors"] or [])
                levels.update(str(x["level"]) for x in verdict["explanations"])
            summary = ((score.get("targets") or {}).get("summary")) or {}
            if summary.get("exposed"):
                lost = [f"{row.get('target')}({side})" for side, part in ((score.get("targets") or {}).get("mask") or {}).items() for row in part.get("rows") or [] if row.get("lost")]
                exposures.append({"run": name, "case": record["case"], "targets": lost})
            case = manager.get(record["case"])
            events = [json.loads(line) for line in (case.dir / "events.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
            rows.append({"variant": record.get("variant"), **diagnose(manager.state(case), events, status=record["status"], answers=read(directory / "answers.json"), score=score)})
    finally:
        manager.close()
    diag = totals(rows)
    out.update({
        "requiredFacts": {"needed": needed, "asked": asked, "notAsked": needed - asked, "byFact": dict(sorted(facts_not_asked.items()))},
        "pairs": {side: {s: c.get(s, 0) for s in STATUSES} for side, c in pairs.items()},
        "lenientPersonFacts": f"{lenient[0]}/{lenient[1]}",
        "questions": {"units": units, "withError": with_error, "share": round(with_error / units, 3) if units else None, "byKind": dict(kinds), "undeliveredRows": diag["undelivered"], "renamed": diag["renamed"]},
        "explanations": dict(levels),
        "unsupported": {"none": diag["unsupported"], "referenceOnly": diag["referenceOnly"]},
        "askedRuns": diag["runs"] - diag["runsWithoutAnalystQuestion"],
        "exposures": exposures,
        "unjudged": unjudged,
        "diagnostics": diag,
    })  # fmt: skip
    return out


def reading(report: dict[str, Any]) -> dict[str, Any]:
    """§5 of design 37, as written before the measurement."""
    m1, rerun, a, b = (report[label] for label in LABELS)

    def count(r: dict[str, Any], key: str) -> float:
        value = {
            "secured": lambda: r["pairs"]["person"]["secured"],
            "notAskedFacts": lambda: r["requiredFacts"]["notAsked"],
            "askedRuns": lambda: r["askedRuns"],
            "absent": lambda: r["explanations"].get("absent", 0),
            "unsupported": lambda: r["unsupported"]["none"],
            "errorShare": lambda: r["questions"]["share"] or 0.0,
            "errorUnits": lambda: r["questions"]["withError"],
            "reservedUndelivered": lambda: r["questions"]["undeliveredRows"].get("option_value", 0),
        }[key]()
        return value

    def width(key: str) -> float:
        share = key == "errorShare"
        return max(0.10 if share else 2, abs(count(m1, key) - count(rerun, key)))

    def moved(key: str, before: dict[str, Any], after: dict[str, Any], better: str) -> dict[str, Any]:
        """better: "up" or "down". The difference, the smallest one read as a difference, and what it says."""
        delta = count(after, key) - count(before, key)
        w = width(key)
        if abs(delta) <= w:
            said = "이 측정으로는 판단하기 어려움"
        else:
            said = "나아짐" if (delta > 0) == (better == "up") else "나빠짐"
        return {"before": count(before, key), "after": count(after, key), "delta": round(delta, 3), "width": w, "reading": said}

    def criteria_values(r: dict[str, Any]) -> dict[str, Any]:
        return {name: r["criteria"]["verdicts"][name] for name in VARIANT_CRITERIA}

    m1_failed = [n for n, v in criteria_values(rerun).items() if not v["pass"]]
    q = {
        "reservedUndeliveredZero": count(a, "reservedUndelivered") == 0,
        "errorShare": moved("errorShare", rerun, a, "down"),
        "errorUnits": moved("errorUnits", rerun, a, "down"),
        "secured": moved("secured", rerun, a, "up"),
    }
    q["effective"] = q["reservedUndeliveredZero"] and q["errorShare"]["reading"] == "나아짐" and q["secured"]["reading"] == "나아짐"
    q["outcomes"] = {"m1RerunFailed": m1_failed, "m2aNowPasses": [n for n in m1_failed if criteria_values(a)[n]["pass"]]}
    limits = {
        "notAskedFacts": moved("notAskedFacts", a, b, "down"),
        "askedRuns": moved("askedRuns", a, b, "up"),
        "absent": moved("absent", a, b, "down"),
        "unsupported": moved("unsupported", a, b, "down"),
        "variantCriteria": {n: {"m2a": criteria_values(a)[n]["value"], "m2b": criteria_values(b)[n]["value"]} for n in VARIANT_CRITERIA},
    }
    limits["earlyStopLess"] = limits["notAskedFacts"]["reading"] == "나아짐" and limits["askedRuns"]["reading"] != "나빠짐"
    worse_criteria = []
    for n in VARIANT_CRITERIA:  # each criterion's own smallest difference: the larger of 2 and the two measurements of m1
        lower_is_better = "노출" in n or "과잉" in n
        w = max(2, abs(criteria_values(m1)[n]["value"] - criteria_values(rerun)[n]["value"]))
        delta = limits["variantCriteria"][n]["m2b"] - limits["variantCriteria"][n]["m2a"]
        limits["variantCriteria"][n]["width"] = w
        if (delta > w) if lower_is_better else (delta < -w):
            worse_criteria.append(n)
    limits["noClearLoss"] = limits["absent"]["reading"] != "나빠짐" and limits["unsupported"]["reading"] != "나빠짐" and not worse_criteria
    limits["criteriaClearlyWorse"] = worse_criteria
    exposure = {label: {"runs": report[label]["criteria"]["variantExposedRuns"], "baseTargets": report[label]["criteria"]["baseExposedTargets"], "list": report[label]["exposures"]} for label in LABELS}
    return {"widths": {k: width(k) for k in ("secured", "notAskedFacts", "askedRuns", "absent", "unsupported", "errorShare", "errorUnits")}, "m1ToM2a": q, "m2aToM2b": limits, "exposure": exposure}


def main() -> None:
    from paths import OUT

    report = {label: measure(label) for label in LABELS}
    report["reading"] = reading(report)
    for label in LABELS:
        r = report[label]
        print(f"\n== {label} ({r['runs']}회, 판정 없음 {r['unjudged']}) ==")
        print("  기준:", {n: v["value"] for n, v in r["criteria"]["verdicts"].items()})
        print("  1 필수 사실:", f"{r['requiredFacts']['asked']}/{r['requiredFacts']['needed']} 물음")
        print("  2 대상별 사실(사람):", r["pairs"]["person"], "· 사안:", r["pairs"]["case"], "· 채점의 사람 사실 확보:", r["lenientPersonFacts"])
        print("  3 질문:", r["questions"])
        print("  4 설명:", r["explanations"], " 5 근거 없음:", r["unsupported"], " 질문한 실행:", r["askedRuns"])
        print("  노출:", r["exposures"])
    print("\n== 읽는 법 ==\n" + json.dumps(report["reading"], ensure_ascii=False, indent=1))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "m2-diagnostics.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {OUT / 'm2-diagnostics.json'}")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parent))
    main()
