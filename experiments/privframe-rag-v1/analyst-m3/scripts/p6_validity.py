"""Design 39 §5.4: the check of the diag-v2 judge against Claude blind labels (not a human check), before any metric
number is read.

sheets  Picks the units to label from the saved verdicts of the judged runs and writes one sheet per (run, call): the
        judge's own instructions and material and the picked units, with no verdict, no condition name and no case id.
        Units are picked by run (one run's material serves all its units of that call):
          1. random half: runs in a seeded random order until RANDOM_RUNS runs;
          2. stratified half: for each decision type (TYPES), runs where the judge gave that type, until the judge
             positives of the type reach STRATUM (or none are left);
          3. fill: runs with units of a kind still under TARGET, until it is reached (or none are left).
        Every judged unit of the call in a picked run is labelled. The key (sheet → case, call, units, why picked) stays
        in validation/key-<stage>.json, out of the labellers' reach.
        Two stages (`--stage a|b --share x`): the judge of design 38's runs (M2a · P1, 48) ended first, so stage a picks
        from them with every count above times 0.4 (48 of 120 runs) and is labelled while the new runs are still being
        judged; stage b picks from the new 72 with times 0.6. Same rules, own seed per stage; sheets A### and B###.
agree   Reads validation/labels/<sheet>.json (the judge's answer format) and compares, per metric, the label with the
        judge on the metric's own yes/no: agreement on the random runs, and per decision type the label positives,
        precision (judge positive → label positive) and recall (label positive → judge positive; weighted by the judge
        class within each stage so the stratified runs do not inflate it, the raw value beside it). Pass (plan §5.4): random agreement
        ≥ 85 %, and per type ≥ 8 label positives with precision and recall ≥ 0.75. Writes
        validation/diag-v2-validity.json (metric → "ok" or the reason it is not) and validation/diag-v2-agreement.json.

Usage (repository root):
  uv run --no-sync python experiments/privframe-rag-v1/analyst-m3/scripts/p6_validity.py sheets --stage a --share 0.4 m3-m2a m3-p1
  uv run --no-sync python experiments/privframe-rag-v1/analyst-m3/scripts/p6_validity.py sheets --stage b --share 0.6 m3-p6a m3-p6b m3-p6c
  uv run --no-sync python experiments/privframe-rag-v1/analyst-m3/scripts/p6_validity.py agree
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
ARGV = sys.argv[1:]
sys.argv = sys.argv[:1]
sys.path.insert(0, str(HERE))
import p6_common as pc  # noqa: E402

VAL = pc.R39 / "measurement" / "validation"
FILE = "diag-v2.json"
PARTIAL = False  # --try: runs without the file are left out and nothing is written under VAL
SEED = 3905
RANDOM_RUNS = {"evidence": 20, "process": 20}
STRATUM = 20  # judge positives sought per type, so that ≥ 8 label positives are likely (12 at first; raised to 20 before any label, when stage a showed 5–6 judge positives of the rare f4 types)
TARGET = {"f3": 40, "f4": 40, "f5": 40, "f6": 40, "ga": 40, "gb": 40, "h1": 40}
CALL = {"f3": "evidence", "f4": "evidence", "f5": "evidence", "f6": "process", "ga": "process", "gb": "process", "h1": "process"}
FAILURE = {"issue_missed", "fact_missing", "misread", "misapplied"}

Verdict = dict[str, Any]


def misapply(v: Verdict, u: dict[str, Any]) -> bool | None:
    return None if v.get("reading") in (None, "undecidable") else v["reading"] in ("misread", "misapplied")


def use_bad(v: Verdict, u: dict[str, Any]) -> bool | None:
    return None if v.get("use_fit") in (None, "undecidable") else v["use_fit"] == "inappropriate"


def unrelated(v: Verdict, u: dict[str, Any]) -> bool | None:
    return None if u.get("use") != "supports" or v.get("reading") in (None, "undecidable") else v["reading"] == "unrelated"


def has(field: str, value: Any) -> Callable[[Verdict, dict[str, Any]], bool | None]:
    return lambda v, u: None if v.get(field) in (None, "undecidable") else v[field] == value


def flag(field: str) -> Callable[[Verdict, dict[str, Any]], bool | None]:
    return lambda v, u: None if v.get(field) is None else v[field] is True


def ga_bad(v: Verdict, u: dict[str, Any]) -> bool | None:
    return None if v.get("needed") not in ("apply", "supplement", "restructure") or v.get("appropriate") is None else v["appropriate"] is not True


def corrected(v: Verdict, u: dict[str, Any]) -> bool | None:
    return None if v.get("wrong_before") is not True or v.get("corrected") is None else v["corrected"] is True


# decision type → (unit kind, yes/no of the verdict; None = not decided for this type)
TYPES: dict[str, tuple[str, Callable[[Verdict, dict[str, Any]], bool | None]]] = {
    "f3.failure": ("f3", lambda v, u: None if v.get("main") in (None, "unclear") else v["main"] in FAILURE),
    "f4.misapply": ("f4", misapply),
    "f4.useInappropriate": ("f4", use_bad),
    "f4.unrelatedSupports": ("f4", unrelated),
    "f5.matched": ("f5", has("status", "matched")),
    "f5.factInRecord": ("f5", flag("fact_in_record")),
    "f6.followup": ("f6", lambda v, u: bool(v.get("followups"))),
    "f6.used": ("f6", lambda v, u: any(f.get("used") for f in v.get("followups") or [])),
    "ga.inappropriate": ("ga", ga_bad),
    "ga.misused": ("ga", flag("misused")),
    "gb.unsupported": ("gb", lambda v, u: any(s.get("supported") is False for s in v.get("substantive") or [])),
    "gb.wrongBefore": ("gb", flag("wrong_before")),
    "gb.corrected": ("gb", corrected),
    "h1.notFound": ("h1", has("class", "not_found")),
    "h1.notSearched": ("h1", has("class", "not_searched")),
    "h1.judgeMiss": ("h1", has("class", "judge_miss")),
}
# metric → the decision types that decide it (p6_metrics NEW_METRICS ids)
METRIC_TYPES = {
    "F3": ["f3.failure"], "F3.n": ["f3.failure"], "F4": ["f4.misapply"], "F4k": ["f4.misapply"], "F4u": ["f4.useInappropriate"],
    "F7": ["f4.unrelatedSupports"], "F5": ["f5.matched"], "F5.inRecord": ["f5.matched", "f5.factInRecord"],
    "F6a": ["f6.followup"], "F6b": ["f6.used"], "GA1": ["ga.inappropriate"], "G4": ["ga.misused"],
    "GB1": ["gb.unsupported"], "GB2": ["gb.wrongBefore", "gb.corrected"],
    "H1a": ["h1.notFound"], "H1b": ["h1.notSearched"], "H1c": ["h1.judgeMiss"],
}  # fmt: skip
NEEDED_SPLIT = ("GA1.apply", "GA1.supplement", "GA1.restructure")  # also need the label to agree on `needed`


def judged(v: Verdict | None) -> bool:
    return bool(v) and not v.get("undecidable")


def population(labels: list[str]) -> list[dict[str, Any]]:
    """Every judged unit of the labelled runs: case, label, call, unit, kind, the unit as given, the judge's verdict."""
    out = []
    for label in labels:
        for rec in pc.records(label):
            path = pc.CASES / rec["case"] / FILE
            if not path.exists():
                if PARTIAL:
                    continue
                raise SystemExit(f"{rec['case']}: {FILE} 없음 — 판정이 끝난 뒤에 돈다")
            saved = json.loads(path.read_text(encoding="utf-8"))
            lacking = {x.split(":")[1] + ":" + x.split(":")[0] for x in saved.get("lackingInputs") or []}
            for call in ("evidence", "process"):
                for u in saved[call]["units"]:
                    v = saved[call]["verdicts"].get(u["unit"])
                    if f"{u['unit']}:{u['kind']}" in lacking or not judged(v):
                        continue
                    out.append({"case": rec["case"], "label": label, "call": call, "unit": u["unit"], "kind": u["kind"], "given": u, "judge": v})
    return out


def pick(pop: list[dict[str, Any]], share: float = 1.0, seed: int = SEED) -> dict[str, dict[str, str]]:
    """(call, case) → why picked ("random" · "stratified:<type>" · "fill:<kind>"). Every count times `share`."""
    rng = random.Random(seed)
    random_runs = {k: round(v * share) for k, v in RANDOM_RUNS.items()}
    stratum = math.ceil(STRATUM * share)
    target = {k: math.ceil(v * share) for k, v in TARGET.items()}
    chosen: dict[tuple[str, str], str] = {}
    for call in ("evidence", "process"):
        units = [x for x in pop if x["call"] == call]
        runs = sorted({x["case"] for x in units})
        rng.shuffle(runs)
        for case in runs[: random_runs[call]]:
            chosen[(call, case)] = "random"
        for name, (kind, yes) in TYPES.items():
            if CALL[kind] != call:
                continue
            positives = lambda: sum(1 for x in units if (call, x["case"]) in chosen and x["kind"] == kind and yes(x["judge"], x["given"]))  # noqa: E731
            candidates = [c for c in runs if (call, c) not in chosen and any(x["case"] == c and x["kind"] == kind and yes(x["judge"], x["given"]) for x in units)]
            for case in candidates:
                if positives() >= stratum:
                    break
                chosen[(call, case)] = f"stratified:{name}"
        for kind, want in target.items():
            if CALL[kind] != call:
                continue
            count = lambda: sum(1 for x in units if (call, x["case"]) in chosen and x["kind"] == kind)  # noqa: E731
            for case in [c for c in runs if (call, c) not in chosen and any(x["case"] == c and x["kind"] == kind for x in units)]:
                if count() >= want:
                    break
                chosen[(call, case)] = f"fill:{kind}"
    return {f"{call}|{case}": {"call": call, "case": case, "why": why} for (call, case), why in chosen.items()}


def wrap(text: str, width: int = 1500) -> str:
    """Lines over `width` characters folded (a file reader may cut long lines); a folded line goes on after "↪ "."""
    out = []
    for line in text.split("\n"):
        while len(line) > width:
            out.append(line[:width])
            line = "↪ " + line[width:]
        out.append(line)
    return "\n".join(out)


def sheets(labels: list[str], stage: str, share: float) -> int:
    import diag_judge  # noqa: F401  (p6_diag imports it; keeps the import order of p6_diag)
    import p6_diag as pd

    from privframe.core.infra.settings import CoreSettings
    from privframe.harness.prompts import DIAG_V2_EVIDENCE_PROMPT, DIAG_V2_PROCESS_PROMPT
    from privframe.service.runner import RunManager

    pop = population(labels)
    seed = SEED + ord(stage)
    picked = pick(pop, share, seed)
    table = pc.key_table()
    lines = {}
    for label in labels:
        for x in (pc.R39 / "analysis" / "rules" / f"{label}.jsonl").read_text(encoding="utf-8").splitlines():
            if x.strip():
                row = json.loads(x)
                lines[row["case"]] = row
    recs = {r["case"]: r for label in labels for r in pc.records(label)}
    order = sorted(picked.values(), key=lambda p: (p["case"], p["call"]))
    random.Random(seed + 1).shuffle(order)
    out_dir = VAL / "sheets"
    out_dir.mkdir(parents=True, exist_ok=True)
    prefix = stage.upper()
    if (VAL / f"key-{stage}.json").exists() and (VAL / "labels").exists() and any((VAL / "labels").glob(f"{prefix}*.json")):
        raise SystemExit(f"단계 {stage}에 라벨이 이미 있음: 시트를 다시 만들지 않는다")
    for old in out_dir.glob(f"{prefix}*.md"):
        old.unlink()
    manager = RunManager(CoreSettings(), recover=False)
    # condition names (P1 · P2 … are also the answers' card names for people, so only the longer forms are looked for)
    key, forbidden = {}, list(pc.NAMES) + ["M2a", "P6a", "P6b", "P6c", "m2a-p", "p6a", "p6b", "p6c"]
    try:
        for n, p in enumerate(order, 1):
            sheet = f"{prefix}{n:03d}"
            prep = pd.prepared(manager, recs[p["case"]], table, lines[p["case"]])
            given = prep["judge_ev"] if p["call"] == "evidence" else prep["judge_pr"]
            units = [x for x in pop if x["case"] == p["case"] and x["call"] == p["call"]]
            saved = {x["unit"]: x["given"] for x in units}
            rebuilt = {u["unit"]: u for u in given if u["unit"] in saved}
            if any(rebuilt.get(k) != {kk: vv for kk, vv in v.items() if kk != "has_text"} for k, v in saved.items()):
                raise SystemExit(f"{p['case']} {p['call']}: 다시 만든 단위가 판정 때와 다름")
            material = prep["ev_material"] if p["call"] == "evidence" else prep["pr_material"]
            prompt = DIAG_V2_EVIDENCE_PROMPT if p["call"] == "evidence" else DIAG_V2_PROCESS_PROMPT
            body = f"{prompt}\n\n{pd.with_units(material, [rebuilt[u] for u in sorted(rebuilt, key=lambda u: int(u[1:]))])}"
            leaks = [w for w in forbidden + [p["case"]] if w in body]
            if leaks:
                raise SystemExit(f"{sheet}: 시트에 조건 · 케이스 이름 {leaks}")
            (out_dir / f"{sheet}.md").write_text(f"# {sheet} ({'근거' if p['call'] == 'evidence' else '과정'} 판정)\n\n{wrap(body)}\n", encoding="utf-8")
            key[sheet] = {**p, "stage": stage, "label": recs[p["case"]]["label"], "units": sorted(rebuilt, key=lambda u: int(u[1:])), "kinds": dict(Counter(u["kind"] for u in rebuilt.values())), "chars": len(body)}
    finally:
        manager.close()
    (VAL / f"key-{stage}.json").write_text(json.dumps({"seed": seed, "share": share, "labels": labels, "sheets": key}, ensure_ascii=False, indent=1), encoding="utf-8")
    kinds = Counter()
    for k in key.values():
        kinds.update(k["kinds"])
    why = Counter(k["why"].split(":")[0] for k in key.values())
    print(f"시트 {len(key)}장 (근거 {sum(1 for k in key.values() if k['call'] == 'evidence')} · 과정 {sum(1 for k in key.values() if k['call'] == 'process')}) · 고른 이유 {dict(why)}")
    print(f"단위 {dict(kinds)} · 글자 {sum(k['chars'] for k in key.values())}")
    for name, (kind, yes) in TYPES.items():
        chosen = [x for x in pop if f"{x['call']}|{x['case']}" in picked and x["kind"] == kind]
        print(f"  {name}: 판정 양성 {sum(1 for x in chosen if yes(x['judge'], x['given']))}/{len(chosen)} (모집단 {sum(1 for x in pop if x['kind'] == kind and yes(x['judge'], x['given']))}/{sum(1 for x in pop if x['kind'] == kind)})")
    return 0


def agree(labels: list[str]) -> int:
    key, stage_labels = {}, {}
    for path in sorted(VAL.glob("key-*.json")):
        saved = json.loads(path.read_text(encoding="utf-8"))
        key.update(saved["sheets"])
        stage_labels[path.stem.split("-")[1]] = saved["labels"]
    pop = population(labels)
    stage_of = {label: stage for stage, ls in stage_labels.items() for label in ls}
    by_unit = {(x["case"], x["call"], x["unit"]): x for x in pop}
    rows: list[dict[str, Any]] = []
    missing = []
    for sheet, k in sorted(key.items()):
        path = VAL / "labels" / f"{sheet}.json"
        if not path.exists():
            missing.append(sheet)
            continue
        reply = json.loads(path.read_text(encoding="utf-8"))
        mine = {str(r.get("unit")): r for kind in ("f3", "f4", "f5", "f6", "ga", "gb", "h1") for r in reply.get(kind) or [] if isinstance(r, dict)}
        for unit in k["units"]:
            x = by_unit[(k["case"], k["call"], unit)]
            rows.append({**x, "sheet": sheet, "why": k["why"], "mine": mine.get(unit)})
    if missing:
        raise SystemExit(f"라벨 없는 시트 {len(missing)}장: {missing[:10]}")
    result: dict[str, Any] = {"types": {}, "metrics": {}, "unlabelled": sum(1 for r in rows if not r["mine"])}
    for name, (kind, yes) in TYPES.items():
        units = [r for r in rows if r["kind"] == kind and r["mine"]]
        pairs = [(r, yes(r["judge"], r["given"]), yes(r["mine"], r["given"])) for r in units]
        both = [(r, j, m) for r, j, m in pairs if j is not None and m is not None]
        rand = [(j, m) for r, j, m in both if r["why"] == "random"]
        # post-stratification by (stage, judge class): weight = units of that class in the stage's runs / labelled units of it
        pop_kind = [x for x in pop if x["kind"] == kind and yes(x["judge"], x["given"]) is not None and x["label"] in stage_of]
        n_pop = Counter((stage_of[x["label"]], bool(yes(x["judge"], x["given"]))) for x in pop_kind)
        n_lab = Counter((stage_of[r["label"]], j) for r, j, _ in both)
        w = {c: (n_pop[c] / n_lab[c]) if n_lab[c] else 0.0 for c in n_pop}
        tp = sum(1 for _, j, m in both if j and m)
        judge_pos = sum(1 for _, j, _ in both if j)
        label_pos = sum(1 for _, _, m in both if m)
        recall_w_num = sum(w.get((stage_of[r["label"]], True), 0.0) for r, j, m in both if j and m)
        recall_w_den = sum(w.get((stage_of[r["label"]], j), 0.0) for r, j, m in both if m)
        result["types"][name] = {
            "units": len(units), "compared": len(both), "randomCompared": len(rand),
            "randomAgreement": (sum(1 for j, m in rand if j == m) / len(rand)) if rand else None,
            "agreement": (sum(1 for _, j, m in both if j == m) / len(both)) if both else None,
            "labelPositives": label_pos, "judgePositives": judge_pos, "truePositives": tp,
            "precision": tp / judge_pos if judge_pos else None,
            "recallRaw": tp / label_pos if label_pos else None,
            "recall": recall_w_num / recall_w_den if recall_w_den else None,
            "population": {f"{st}:{'positive' if c else 'negative'}": n for (st, c), n in sorted(n_pop.items())},
        }  # fmt: skip
    status: dict[str, str] = {}
    for metric, types in METRIC_TYPES.items():
        reasons = []
        for t in types:
            r = result["types"][t]
            if r["randomAgreement"] is None or r["randomAgreement"] < 0.85:
                reasons.append(f"{t} 무작위 일치 {fmt(r['randomAgreement'])} < 85 %")
            if r["labelPositives"] < 8:
                reasons.append(f"{t} 라벨 양성 {r['labelPositives']} < 8")
            elif (r["precision"] or 0) < 0.75 or (r["recall"] or 0) < 0.75:
                reasons.append(f"{t} 정밀도 {fmt(r['precision'])} · 재현율 {fmt(r['recall'])} < 0.75")
        few = all("라벨 양성" in x for x in reasons) and reasons
        status[metric] = "ok" if not reasons else ("양성 부족" if few else "검증 미달") + ": " + "; ".join(reasons)
    # GA1 by needed: the split metrics also need the label to agree on what was needed
    ga = [r for r in rows if r["kind"] == "ga" and r["mine"]]
    need = [(r["judge"].get("needed"), r["mine"].get("needed")) for r in ga]
    need_agree = sum(1 for a, b in need if a == b) / len(need) if need else None
    result["gaNeededAgreement"] = {"value": need_agree, "n": len(need), "pairs": dict(Counter(f"{a}→{b}" for a, b in need))}
    for metric in NEEDED_SPLIT:
        status[metric] = status["GA1"] if need_agree is not None and need_agree >= 0.85 else f"검증 미달: needed 일치 {fmt(need_agree)} < 85 %"
    # F3 main cause and H1 class, full category agreement (information)
    for kind, field in (("f3", "main"), ("h1", "class"), ("f5", "status"), ("ga", "actual")):
        units = [r for r in rows if r["kind"] == kind and r["mine"]]
        result[f"{kind}.{field}Agreement"] = {"agree": sum(1 for r in units if r["judge"].get(field) == r["mine"].get(field)), "n": len(units),
                                               "pairs": dict(Counter(f"{r['judge'].get(field)}→{r['mine'].get(field)}" for r in units))}  # fmt: skip
    result["metrics"] = status
    result["rows"] = [{k: r[k] for k in ("sheet", "case", "label", "call", "unit", "kind", "why", "judge", "mine")} for r in rows]
    (VAL / "diag-v2-agreement.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    (VAL / "diag-v2-validity.json").write_text(json.dumps(status, ensure_ascii=False, indent=1), encoding="utf-8")
    for name, r in result["types"].items():
        print(f"{name:22s} 비교 {r['compared']:3d} (무작위 {r['randomCompared']:3d}) 무작위 일치 {fmt(r['randomAgreement'])} · 라벨 양성 {r['labelPositives']} · 정밀도 {fmt(r['precision'])} · 재현율 {fmt(r['recall'])} (원값 {fmt(r['recallRaw'])})")
    for metric, s in status.items():
        print(f"  {metric}: {s}")
    return 0


def fmt(x: float | None) -> str:
    return "—" if x is None else f"{x:.2f}"


def main() -> int:
    global FILE, PARTIAL, VAL
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=["sheets", "agree"])
    parser.add_argument("labels", nargs="*", default=["m3-m2a", "m3-p1", "m3-p6a", "m3-p6b", "m3-p6c"])
    parser.add_argument("--stage", choices=["a", "b"], help="표본 단계 (sheets)")
    parser.add_argument("--share", type=float, default=1.0, help="이 단계의 몫 (실행 수 비례)")
    parser.add_argument("--file", default=FILE, help="판정 파일 이름 (조정 기록으로 시험할 때)")
    parser.add_argument("--try", dest="trial", metavar="DIR", help="시험: 판정 파일이 없는 실행은 빼고, 시트와 열쇠를 DIR에 쓴다")
    args = parser.parse_args(ARGV)
    FILE = args.file
    if args.trial:
        PARTIAL, VAL = True, Path(args.trial)
    if args.step == "sheets":
        if not args.stage:
            raise SystemExit("--stage 필요")
        return sheets(args.labels, args.stage, args.share)
    return agree(args.labels)


if __name__ == "__main__":
    raise SystemExit(main())
