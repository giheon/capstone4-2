"""Design 38 §6.2 V2: the sheets I label by hand, with the arm hidden, and the comparison of my labels with the judge.

sheets: for the 12 runs of validation/sample.json `v2_blind_labels`, the exact text the fact judge read (factjudge
        judge_input: card, people, targets seen, questions with answers, pairs, submission), in an order shuffled with
        seed 3802 and named S01..S12. The run, the item's turn and the arm are not on the sheet; the key goes to
        v2-sheets/key.json, which is read only after the labels are written. A labels template lists the pairs the
        judge chooses for (pairs settled by code are left out: they are not the judge's call).
agree:  my labels (v2-sheets/labels.yaml: {sheet: {K-id: status}}) against fact-judge.json and fact-judge.v2.json.

Usage (repository root):
    uv run --no-sync --group models python experiments/privframe-rag-v1/analyst-m3/scripts/v2_sheets.py sheets
    uv run --no-sync --group models python experiments/privframe-rag-v1/analyst-m3/scripts/v2_sheets.py agree
"""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[4]
VAL = Path(__file__).resolve().parent.parent / "38-records" / "measurement" / "validation"
SHEETS = VAL / "v2-sheets"
ARMS = ["m3-m2a", "m3-p1", "m3-p2", "m3-p3", "m3-p4", "m3-p5"]


def sheets() -> int:
    from privframe.core.infra.settings import CoreSettings
    from privframe.harness import factjudge
    from privframe.service.runner import RunManager

    settings = CoreSettings()
    chosen = json.loads((VAL / "sample.json").read_text(encoding="utf-8"))["v2_blind_labels"]
    records = {r["case"]: r for r in factjudge._records(settings, "privframe-rag-v1", ARMS)}
    order = list(chosen)
    random.Random(3802).shuffle(order)
    SHEETS.mkdir(parents=True, exist_ok=True)
    manager = RunManager(settings, recover=False)
    key, template = {}, {}
    try:
        for number, case_id in enumerate(order, start=1):
            sheet = f"S{number:02d}"
            record = records[case_id]
            _, gold, text, _, state, answers = factjudge._material(manager, "privframe-rag-v1", record)
            head = f"# {sheet} · 항목 {gold.id}{'@' + record['variant'] if record.get('variant') else ''}\n\n"
            (SHEETS / f"{sheet}.txt").write_text(head + text + "\n", encoding="utf-8")
            key[sheet] = {"case": case_id, "label": record["label"], "turn": record["turn"]}
            template[sheet] = {p["id"]: f"? ({' · '.join(p['choices'])})" for p in factjudge.pairs(gold, state, answers) if not p["fixed"]}
    finally:
        manager.close()
    (SHEETS / "key.json").write_text(json.dumps(key, indent=1), encoding="utf-8")
    if not (SHEETS / "labels.yaml").exists():
        (SHEETS / "labels.template.yaml").write_text(yaml.safe_dump(template, allow_unicode=True, sort_keys=True), encoding="utf-8")
    print(f"시트 {len(order)}장, 판정할 쌍 {sum(len(v) for v in template.values())}개 → {SHEETS}")
    return 0


def agree() -> int:
    labels = yaml.safe_load((SHEETS / "labels.yaml").read_text(encoding="utf-8"))
    key = json.loads((SHEETS / "key.json").read_text(encoding="utf-8"))
    out: dict = {"sheets": len(labels)}
    for name in ("fact-judge.json", "fact-judge.v2.json"):
        rows, off = 0, []
        for sheet, mine in labels.items():
            case = ROOT / "data" / "cases" / key[sheet]["case"]
            path = case / name
            if not path.exists():
                continue
            facts = json.loads(path.read_text(encoding="utf-8"))["facts"]
            for number, fact in enumerate(facts, start=1):
                pid = f"K{number}"
                if pid not in mine or fact["byCode"]:
                    continue
                rows += 1
                if mine[pid] != fact["status"]:
                    off.append(f"{sheet} ({key[sheet]['label']}) {pid} {fact['fact']} {fact['person'] or '사안'}: 나 {mine[pid]} · 판정 {fact['status']}")
        out[name] = {"pairs": rows, "agree": rows - len(off), "rate": round((rows - len(off)) / rows, 4) if rows else None, "off": off}
    (VAL / "v2-agreement.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for name in ("fact-judge.json", "fact-judge.v2.json"):
        part = out[name]
        print(f"{name}: {part['agree']}/{part['pairs']} ({part['rate']})")
        for line in part["off"]:
            print(f"   {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit({"sheets": sheets, "agree": agree}[sys.argv[1]]())
