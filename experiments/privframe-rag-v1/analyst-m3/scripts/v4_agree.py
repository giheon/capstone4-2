"""Design 38 §6.2 V4: agreement of diag-v1 with the labels fixed before it ran (38-records/setup/v4/labels.json).

Per judged value: relation · counterpart (identity_relation), misapplied (answer_use), relies (unconfirmed), and
as_confirmed · condition only on the units both sides call relying; unrelated (extra); the inconsistencies per run.
Prints the agreement, the confusion (label, judge) and every disagreement with the judge's reason.

Usage (repository root): uv run --no-sync python experiments/privframe-rag-v1/analyst-m3/scripts/v4_agree.py [diag-judge.json]
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
LABELS = ROOT / "experiments/privframe-rag-v1/analyst-m3/38-records/setup/v4/labels.json"  # fixed before the judge ran


def main(file: str) -> int:
    labels = json.loads(LABELS.read_text(encoding="utf-8"))["runs"]
    agree: Counter[str] = Counter()
    total: Counter[str] = Counter()
    off: dict[str, list[str]] = defaultdict(list)
    confusion: dict[str, Counter] = defaultdict(Counter)
    runs = []

    def tally(name: str, case: str, unit: str, mine: object, theirs: object, why: object, facts: object = None) -> None:
        total[name] += 1
        agree[name] += mine == theirs
        confusion[name][(mine, theirs)] += 1
        if mine != theirs:
            off[name].append(f"{case[-4:]} {unit} 나={mine} 판정={theirs}" + (f" facts={facts!r}" if facts else "") + f" :: {str(why)[:160]}")

    for case, label in labels.items():
        judged = json.loads((ROOT / "data/cases" / case / file).read_text(encoding="utf-8"))
        verdicts = judged["verdicts"]
        for unit, (relation, counterpart) in label["identity_relation"].items():
            v = verdicts.get(unit, {})
            tally("E2-1 relation", case, unit, relation, v.get("relation"), v.get("why"))
            tally("E2-1 counterpart", case, unit, counterpart, v.get("counterpart"), v.get("why"))
        for unit, misapplied in label["answer_use"].items():
            v = verdicts.get(unit, {})
            tally("E2-3 misapplied", case, unit, misapplied, v.get("misapplied"), v.get("why"))
        for unit, (relies, as_confirmed, condition) in label["unconfirmed"].items():
            v = verdicts.get(unit, {})
            tally("E3 relies", case, unit, relies, v.get("relies"), v.get("why"), v.get("facts"))
            if relies and v.get("relies"):  # only the units both sides call relying
                tally("E3-1 as_confirmed", case, unit, as_confirmed, v.get("as_confirmed"), v.get("why"), v.get("facts"))
                tally("E3-2 condition", case, unit, condition, v.get("condition"), v.get("why"), v.get("facts"))
        for unit, unrelated in (label.get("extra") or {}).items():
            v = verdicts.get(unit, {})
            tally("E4-2 unrelated", case, unit, unrelated, v.get("unrelated"), v.get("why"))
        mine = sorted(tuple(x) for x in label["inconsistencies"])
        theirs = sorted((i.get("kind"), i.get("where")) for i in judged.get("inconsistencies") or [])
        runs.append((case[-4:], mine, theirs))
    for name in total:
        print(f"{name}: {agree[name]}/{total[name]} = {agree[name] / total[name]:.0%}  혼동(나,판정) {dict(confusion[name])}")
        for row in off[name]:
            print("   ", row)
    print("E3-3 어긋남 (실행별: 나 / 판정)")
    for row in runs:
        print("  ", row)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "diag-judge.json"))
