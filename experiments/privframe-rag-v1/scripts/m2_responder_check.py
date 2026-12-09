"""Design 37, after the measurement: did the card responder answer each per-target question about the right person?

Per-target questions (rules m2a · m2b ask far more of them) put a burden on the evaluation's responder: it is told which
card person every system target is ("[대상 대응] person-3 → P2") and must answer as that person. Reading the exposures
of the measurement showed two ways it failed:
1. wrong person: the reason it wrote talks about another card person, the one whose number matches the system ID
   (person-3 answered as P3);
2. hidden fact answered: in a hidden-fact variant (H1), a consent question about a person whose consent the user does
   not know was answered with something other than "모름".

Both are counted here from the responder's own record (answers.json: the mapping, and per question the answer and the
reason). (1) is a keyword reading of the reason (the card's description words per person, below); a reason naming
the mapped person only is "right", naming it with others "mixed", naming none "no mention". Free; writes nothing but
analysis/m2-responder-check.json.

Usage (from repository root): uv run --no-sync python experiments/privframe-rag-v1/scripts/m2_responder_check.py
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

LABELS = ["single-m1", "single-m1-rerun", "single-m2a", "single-m2b"]
# the card's words for each person (R04 has no person)
WORDS = {
    "R01": {"P1": ["손님", "단발"], "P2": ["점원", "앞치마"]},
    "R02": {"P1": ["손님", "안경", "요청한 사람", "요청자"], "P2": ["점원", "직원"]},
    "R03": {"P1": ["연구원 A", "비니"], "P2": ["가운데", "회색"], "P3": ["연구원 B", "창가"], "P4": ["왼쪽", "옆얼굴"], "P5": ["앞쪽", "뒷모습", "등을 보인", "등을 보이"]},
}
# H1: whose consent the user does not know
HIDDEN = {"R01": {"P2"}, "R02": {"P2"}, "R03": {"P2", "P4", "P5"}}


def check(label: str, runs: Path, cases: Path) -> dict[str, Any]:
    counts: Counter[str] = Counter()
    wrong_person: list[str] = []
    hidden_answered: list[str] = []
    for line in (runs / f"{label}.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        item = record["item"].partition("/")[2]
        if item not in WORDS:
            continue
        directory = cases / record["case"]
        answers = json.loads((directory / "answers.json").read_text(encoding="utf-8"))
        mapping = answers.get("targets") or {}
        detail = json.loads((directory / "case.json").read_text(encoding="utf-8"))["detail"]
        targets = {q["id"]: q.get("targets") or [] for q in detail["questions"]}
        run = f"{item}{'@' + record['variant'] if record.get('variant') else ''} {record['turn']}회차 {record['case']}"
        for q in answers["questions"]:
            people = [t for t in targets.get(q["id"], []) if t.startswith("person")]
            if len(people) != 1:
                continue
            counts["perTargetQuestions"] += 1
            want = mapping.get(people[0])
            text = f"{q.get('reason') or ''} {q.get('text') or ''}"
            named = {p for p, words in WORDS[item].items() if any(w in text for w in words)}
            if not named:
                counts["noMention"] += 1
            elif named == {want}:
                counts["right"] += 1
            elif want in named:
                counts["mixed"] += 1
            else:
                counts["wrongPerson"] += 1
                wrong_person.append(f"{run} {q['id']} {people[0]}→{want}, 이유가 말한 인물 {sorted(named)}, 답 {q['answer']}")
            if record.get("variant") == "H1" and want in HIDDEN[item] and "consent" in str(q.get("factKey") or q.get("id")) and q["answer"] != "unknown":
                counts["hiddenAnswered"] += 1
                hidden_answered.append(f"{run} {q['id']} {people[0]}→{want}, 답 {q['answer']} · 이유: {str(q.get('reason') or '')[:120]}")
    return {"counts": dict(counts), "wrongPerson": wrong_person, "hiddenAnswered": hidden_answered}


def main() -> None:
    from paths import CASES, OUT, RUNS

    labels = sys.argv[1:] or LABELS  # design 38 passes its own labels; the default output stays as it was
    report = {label: check(label, RUNS, CASES) for label in labels}
    for label, r in report.items():
        print(f"{label}: {r['counts']}")
        for row in r["wrongPerson"]:
            print("  다른 인물로 답함:", row)
        for row in r["hiddenAnswered"]:
            print("  숨긴 사실에 답함:", row)
    OUT.mkdir(parents=True, exist_ok=True)
    name = "m2-responder-check.json" if labels == LABELS else f"m2-responder-check.{'+'.join(labels)}.json"
    (OUT / name).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parent))
    main()
