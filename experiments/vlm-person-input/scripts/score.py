"""Metrics of the person-VLM input experiment (design §4.6), from the judge verdicts.

    score.py [--claims-judge NAME]     writes stage0/score.json and prints the tables

Unit: one description call (group × run). Nothing is dropped: a call that ended without an answer is a final
failure; it has no "who" or claims to judge and counts 0 for clue recall. Groups marked `excluded` in truth.json
(the sent frames show more than one person, or the truth could not be established) are reported apart.

who: the two judges' label when they agree; otherwise the third judge's; "uncertain" when there is none or it
says unknown. Misassignment is given twice: uncertain counted as an error, and uncertain left out.
depiction is not judged: the answer's field is compared with the truth (present vs any non-real kind; "unclear"
is an error and is also counted on its own).
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

from common import DATA, DEMO, dump, read  # noqa: E402
from judge import FIRST_PAIR, JUDGE, THIRD, TRUTH  # noqa: E402

NONREAL = {"printed", "screen", "reflection", "illustration"}


def final_who(item_id: str, verdicts: dict[str, dict], pair: tuple[str, str], third: str | None) -> str:
    a, b = (verdicts[j].get(item_id, {}).get("who") for j in pair)
    if a and a == b:
        return a
    t = verdicts.get(third, {}).get(item_id, {}).get("who") if third else None
    return t if t and t != "unknown" else "uncertain"


def depiction_ok(answer: dict[str, Any], truth: str) -> bool | None:
    said = answer.get("depiction")
    if said == "unclear":
        return None
    return (said == "present") == (truth == "present")


def table(rows: list[dict[str, Any]]) -> dict[str, Any]:
    described = [r for r in rows if r["status"] == "ok"]
    failed = [r for r in rows if r["status"] != "ok"]
    who = [r["who"] for r in described]
    wrong = sum(w in {"other", "mixed"} for w in who)
    uncertain = who.count("uncertain")
    dep = [r["depiction_ok"] for r in described]
    claims_m = sum(r["claims"]["match"] for r in described)
    claims_c = sum(r["claims"]["contradict"] for r in described)
    clue = {}
    for kind in ("appearance", "context"):
        have = [r for r in rows if r["clues_total"][kind]]
        clue[kind] = {"present": sum(r["clues_present"][kind] for r in have), "total": sum(r["clues_total"][kind] for r in have),
                      "rate": round(sum(r["clues_present"][kind] for r in have) / max(1, sum(r["clues_total"][kind] for r in have)), 3)}
    return {
        "calls": len(rows), "described": len(described), "final_failed": len(failed),
        "final_failure_rate": round(len(failed) / max(1, len(rows)), 3),
        "first_attempt_ok_rate": round(sum(r["first_ok"] for r in rows) / max(1, len(rows)), 3),
        "misassigned": {"other": who.count("other"), "mixed": who.count("mixed"), "uncertain": uncertain, "target": who.count("target"),
                        "rate_uncertain_as_error": round((wrong + uncertain) / max(1, len(described)), 3),
                        "rate_uncertain_left_out": round(wrong / max(1, len(described) - uncertain), 3)},
        "depiction": {"wrong": sum(d is False for d in dep), "unclear": sum(d is None for d in dep),
                      "error_rate": round(sum(d is not True for d in dep) / max(1, len(dep)), 3)},
        "claims": {"match": claims_m, "contradict": claims_c, "unverifiable": sum(r["claims"]["unverifiable"] for r in described),
                   "wrong_claim_rate": round(claims_c / max(1, claims_m + claims_c), 3)},
        "clue_recall": clue,
        "usd_per_call": round(sum(r["usd"] for r in rows) / max(1, len(rows)), 5),
        "attempts_per_call": round(sum(r["attempts"] for r in rows) / max(1, len(rows)), 2),
    }


def score(claims_judge: str, pair: tuple[str, str] = FIRST_PAIR, third: str | None = THIRD) -> dict[str, Any]:
    truth = read(TRUTH / "truth.json")
    built = read(JUDGE / "items.json")
    verdicts = {j: read(JUDGE / f"{j}.json") for j in {*pair, third, claims_judge} - {None} if (JUDGE / f"{j}.json").exists()}
    answers = {it["id"]: it for it in built["items"] if not it["decoy"]}
    rows = []
    for d in built["descriptions"]:
        group = f"{d['video']}/{d['person']}"
        t = truth.get(group)
        if t is None:
            continue
        item_id = f"{d['case']}/{d['person']}"
        row = {"id": item_id, "video": d["video"], "group": group, "excluded": bool(t.get("excluded")), "status": d["status"],
               "first_ok": d["first_ok"], "attempts": d["attempts"], "usd": d["usd"],
               "clues_total": {"appearance": len(t["appearance"]), "context": len(t["context"])},
               "clues_present": {"appearance": 0, "context": 0}, "claims": {"match": 0, "contradict": 0, "unverifiable": 0}}
        if d["status"] == "ok":
            item = answers[item_id]
            row["who"] = final_who(item_id, verdicts, pair, third)
            row["depiction_ok"] = depiction_ok(item["answer"], t["depiction"])
            v = verdicts.get(claims_judge, {}).get(item_id, {})
            for c in v.get("claims", []):
                row["claims"][c["verdict"]] += 1
            for c in v.get("clues", []):
                kind = "appearance" if c["id"].startswith("A") else "context"
                row["clues_present"][kind] += bool(c["present"])
        rows.append(row)
    main = [r for r in rows if not r["excluded"]]
    out = {"claims_judge": claims_judge, "pair": list(pair), "third": third,
           "main": {"all": table(main), "R0n": table([r for r in main if r["video"] in DEMO]),
                    "S0n": table([r for r in main if r["video"] not in DEMO])},
           "excluded_groups": table([r for r in rows if r["excluded"]]),
           "by_video": {v: table([r for r in main if r["video"] == v]) for v in sorted({r["video"] for r in main})},
           "by_group": defaultdict(list)}
    for r in rows:
        out["by_group"][r["group"]].append({k: r.get(k) for k in ("id", "status", "who", "depiction_ok", "claims", "clues_present")})
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--claims-judge", default=FIRST_PAIR[0])
    parser.add_argument("--pair", nargs=2, default=list(FIRST_PAIR))
    parser.add_argument("--third", default=THIRD, help="'none' leaves disagreements uncertain")
    parser.add_argument("--out", default="score.json")
    args = parser.parse_args()
    result = score(args.claims_judge, tuple(args.pair), None if args.third == "none" else args.third)
    (DATA / "stage0" / args.out).write_text(dump(result), encoding="utf-8")
    for part, t in result["main"].items():
        m, dep, cl, rec = t["misassigned"], t["depiction"], t["claims"], t["clue_recall"]
        print(f"{part:4} calls {t['calls']:2} failed {t['final_failed']} | misassigned other {m['other']} mixed {m['mixed']} uncertain {m['uncertain']} "
              f"→ {m['rate_uncertain_as_error']:.0%} / {m['rate_uncertain_left_out']:.0%} | depiction wrong {dep['wrong']} unclear {dep['unclear']} "
              f"({dep['error_rate']:.0%}) | wrong claims {cl['wrong_claim_rate']:.0%} | clues A {rec['appearance']['rate']:.0%} C {rec['context']['rate']:.0%} "
              f"| first-ok {t['first_attempt_ok_rate']:.0%} | ${t['usd_per_call']:.4f}/call")


if __name__ == "__main__":
    main()
