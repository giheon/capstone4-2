"""Scoring of the confirmation stage by the rules fixed before the run (stage3/README.md §3).

    score_c.py            writes DATA/stage3/score.json and prints the tables and the conclusion

B3 against B0 on the main groups of S02 · S05, both run three times in this stage. Unit: one call; nothing is dropped
(a final failure has no "who" and counts 0 for clue capture). Labels as in experiment B (score_b.rows_of).

C1–C6 (§3.2): a metric is "over its line" when B3 is worse than B0 by more than the line. Conclusion (§3.3):
confirmed = nothing over its line; contradicted = something over its line whose 95 % group-bootstrap interval of
(B3 − B0) lies wholly on the worse side; undetermined = something over its line, every such interval containing 0.
"""
from __future__ import annotations

import random
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

from common import DATA, dump, read  # noqa: E402
from judge import JUDGE_C, claims_of  # noqa: E402
from score_b import BOOT, DECOY_BAR, SEED, clue_rate, counts, per_run, r3, rates, rows_of, table  # noqa: E402
from stage1 import PAIR, three  # noqa: E402

OUT = DATA / "stage3"
CALLS = OUT / "calls.json"
TRUTH_C = OUT / "truth" / "truth.json"
BASE, CAND = "B0", "B3"
LINE_CLUES, LINE_RATE = 0.05, 0.03


# ---------- metrics on a list of rows (one arm) ----------

def mis_error(rows: list[dict[str, Any]]) -> float | None:
    return rates(counts(rows))[0]


def mis_left_out(rows: list[dict[str, Any]]) -> float | None:
    return rates(counts(rows))[1]


def depiction_error(rows: list[dict[str, Any]]) -> float | None:
    described = [r for r in rows if r["status"] == "ok"]
    return sum(r.get("depiction_ok") is not True for r in described) / len(described) if described else None


def failure(rows: list[dict[str, Any]]) -> float | None:
    return sum(r["status"] != "ok" for r in rows) / len(rows) if rows else None


def serious(rows: list[dict[str, Any]]) -> float | None:
    target = [r for r in rows if r["status"] == "ok" and r["who"] == "target"]
    return sum(bool(r["serious"]) for r in target) / len(target) if target else None


def clues(kind: str) -> Callable[[list[dict[str, Any]]], float | None]:
    return lambda rows: clue_rate(rows, kind)


def interval(main: list[dict[str, Any]], fn: Callable[[list[dict[str, Any]]], float | None]) -> dict[str, Any]:
    """95 % interval of fn(B3) − fn(B0), resampling groups with replacement."""
    groups = sorted({r["group"] for r in main})
    per = {g: {arm: [r for r in main if r["group"] == g and r["arm"] == arm] for arm in (BASE, CAND)} for g in groups}
    rng = random.Random(SEED)
    diffs = []
    for _ in range(BOOT):
        pick = [rng.choice(groups) for _ in groups]
        a = fn([r for g in pick for r in per[g][BASE]])
        b = fn([r for g in pick for r in per[g][CAND]])
        if a is not None and b is not None:
            diffs.append(b - a)
    diffs.sort()
    if not diffs:
        return {"low": None, "high": None, "n": 0}
    return {"low": round(diffs[int(0.025 * len(diffs))], 3), "high": round(diffs[int(0.975 * len(diffs)) - 1], 3), "n": len(diffs)}


# ---------- rules (stage3/README.md §3.2 · §3.3) ----------

def comparisons(main: list[dict[str, Any]]) -> dict[str, Any]:
    base = [r for r in main if r["arm"] == BASE]
    cand = [r for r in main if r["arm"] == CAND]
    runs = [[r for r in base if r["run"] == n] for n in (1, 2, 3)]
    out: dict[str, Any] = {}

    def worst(fn: Callable[[list[dict[str, Any]]], float | None]) -> float:
        return max((fn(rows) or 0) for rows in runs)

    # higher is worse; line = B0's worst run
    for name, fn in (("C1_misassignment_uncertain_as_error", mis_error), ("C1_misassignment_uncertain_left_out", mis_left_out),
                     ("C6_serious_misdescription", serious)):
        b, c, w = fn(base), fn(cand), worst(fn)
        ci = interval(main, fn)
        over = (c or 0) > w
        out[name] = {"b0": r3(b), "b3": r3(c), "b0_worst_run": r3(w), "over_line": over, "ci": ci,
                     "wholly_worse": over and ci["low"] is not None and ci["low"] > 0}
    # higher is worse; line = B0 + 3 %p
    for name, fn in (("C4_depiction_error", depiction_error), ("C5_final_failure", failure)):
        b, c = fn(base), fn(cand)
        ci = interval(main, fn)
        over = (c or 0) - (b or 0) > LINE_RATE
        out[name] = {"b0": r3(b), "b3": r3(c), "line": f"B0 + {LINE_RATE:.0%}", "over_line": over, "ci": ci,
                     "wholly_worse": over and ci["low"] is not None and ci["low"] > 0}
    # lower is worse; line = B0 − 5 %p
    for name, kind in (("C2_appearance_clues", "A"), ("C3_context_clues", "C")):
        fn = clues(kind)
        b, c = fn(base), fn(cand)
        ci = interval(main, fn)
        over = c is None or (b is not None and c < b - LINE_CLUES)
        out[name] = {"b0": r3(b), "b3": r3(c), "line": f"B0 − {LINE_CLUES:.0%}", "over_line": over, "ci": ci,
                     "wholly_worse": over and ci["high"] is not None and ci["high"] < 0}
    over = [k for k, v in out.items() if v["over_line"]]
    worse = [k for k in over if out[k]["wholly_worse"]]
    if not over:
        conclusion = "확인됨"
    elif worse:
        conclusion = "반대로 나옴"
    else:
        conclusion = "판정 불가"
    return {"metrics": out, "over_line": over, "wholly_worse": worse, "conclusion": conclusion}


# ---------- what is listed whatever the conclusion (§3.4) ----------

def text_of(answer: dict[str, Any]) -> str:
    return " / ".join(f"[{c['label']}] {c['text']}" for c in claims_of(answer))


def listings(main: list[dict[str, Any]], context: dict[str, Any], truth: dict[str, Any]) -> dict[str, Any]:
    items = context["items"]
    gpt = context["verdicts"].get("gpt-5.4", {})
    out: dict[str, list] = {"context_below_b0": [], "depiction_errors": [], "misassigned_or_uncertain": [], "final_failures": [], "serious": []}
    for r in sorted(main, key=lambda r: r["key"]):
        t = truth[r["group"]]
        item = items.get(f"c:{r['key']}")
        answer = item["answer"] if item else None
        if r["status"] != "ok":
            out["final_failures"].append({"key": r["key"], "attempts": r["attempts"], "providers": r["providers"]})
            continue
        if r["arm"] == CAND:
            b0 = [x for x in main if x["group"] == r["group"] and x["arm"] == BASE]
            mean_b0 = clue_rate(b0, "C")
            mine = clue_rate([r], "C")
            if mean_b0 is not None and mine is not None and mine < mean_b0:
                missed = [t["context"][int(x["id"][1:]) - 1] for x in gpt.get(f"c:{r['key']}", {}).get("clues", [])
                          if x["id"].startswith("C") and not x["present"]]
                out["context_below_b0"].append({"key": r["key"], "b3": r3(mine), "b0_mean": r3(mean_b0), "missed": missed,
                                                "description": text_of(answer)})
        if r.get("depiction_ok") is not True:
            out["depiction_errors"].append({"key": r["key"], "truth": t["depiction"], "said": answer.get("depiction"), "description": text_of(answer)})
        if r["who"] in {"misassigned", "uncertain"}:
            out["misassigned_or_uncertain"].append({"key": r["key"], "who": r["who"], "by": r.get("who_by"), "description": text_of(answer)})
        if r.get("serious"):
            out["serious"].append({"key": r["key"], "items": r["serious_items"]})
    return out


def decoys(context: dict[str, Any]) -> dict[str, Any]:
    all_decoys = [it for it in context["items"].values() if it["decoy"]]
    out: dict[str, Any] = {}
    for j in PAIR:
        v = context["verdicts"].get(j, {})
        judged = [d for d in all_decoys if d["id"] in v]
        caught = [d for d in judged if three(v[d["id"]]["who"]) == "misassigned"]
        out[j] = {"judged": len(judged), "caught": len(caught), "rate": r3(len(caught) / len(judged)) if judged else None,
                  "by_set": {s: f"{sum(d in caught for d in judged if d['set'] == s)}/{sum(d['set'] == s for d in judged)}" for s in ("B", "same-video")},
                  "missed": [{"id": d["id"], "who": v[d["id"]]["who"], "reason": v[d["id"]]["who_reason"]} for d in judged if d not in caught]}
    out["pass"] = all((out[j]["rate"] or 0) >= DECOY_BAR and out[j]["judged"] == len(all_decoys) for j in PAIR)
    return out


def main() -> None:
    rows, context = rows_of(CALLS, JUDGE_C, "c", TRUTH_C, OUT / "population.json")
    truth = read(TRUTH_C)
    main_rows = [r for r in rows if not r["excluded"]]
    assert all(r["arm"] in (BASE, CAND) for r in rows)
    real = [it for it in context["items"].values() if not it["decoy"]]
    missing = {j: sum(it["id"] not in context["verdicts"].get(j, {}) for it in real) for j in PAIR}
    who_by: dict[str, int] = {"agree": 0, "third": 0}
    for r in main_rows:
        if r["status"] == "ok":
            a, b = (three(r["who_by"][j]) for j in PAIR)
            who_by["agree" if a == b else "third"] += 1
    videos = sorted({r["video"] for r in main_rows})
    result: dict[str, Any] = {
        "providers": sorted({p for r in rows for p in r["providers"]}, key=str), "calls": len(rows), "unjudged": missing,
        "who_resolution": who_by, "decoys": decoys(context),
        "arms": {arm: {"all": table([r for r in main_rows if r["arm"] == arm]), "runs": per_run(main_rows, arm),
                       **{v: table([r for r in main_rows if r["arm"] == arm and r["video"] == v]) for v in videos}} for arm in (BASE, CAND)},
        "by_group": {g: {arm: table([r for r in main_rows if r["group"] == g and r["arm"] == arm]) for arm in (BASE, CAND)}
                     for g in sorted({r["group"] for r in main_rows})},
    }
    result["rules"] = comparisons(main_rows) if result["decoys"]["pass"] else {"stopped": "decoy bar not met (stage3/README.md §3.1)"}
    result["listings"] = listings(main_rows, context, truth)
    result["rows"] = rows
    (OUT / "score.json").write_text(dump(result), encoding="utf-8")
    print("providers", result["providers"], "| unjudged", missing, "| who", who_by)
    print("decoys", {j: (result["decoys"][j]["rate"], result["decoys"][j]["by_set"]) for j in PAIR}, "pass", result["decoys"]["pass"])
    for arm in (BASE, CAND):
        for part in ("all", *videos):
            t = result["arms"][arm][part]
            m = t["misassigned_rate"]
            print(f"{arm} {part:3} calls {t['calls']:3} failed {t['failed']} | mis {t['mis']} unc {t['unc']} → "
                  f"{m['uncertain_as_error']} / {m['uncertain_left_out']} | clues A {t['clue_capture']['A']} C {t['clue_capture']['C']} | "
                  f"dep err {t['depiction_error_rate']} | serious {t['serious']['descriptions']}/{t['serious']['of_target']} "
                  f"| first-ok {t['first_attempt_ok_rate']} | ${t['usd_per_call']}/call")
    if "metrics" in result["rules"]:
        for k, v in result["rules"]["metrics"].items():
            print(k, {x: v[x] for x in v if x != "ci"}, "ci", v["ci"])
        print("conclusion", result["rules"]["conclusion"], "| over", result["rules"]["over_line"], "| wholly worse", result["rules"]["wholly_worse"])
    else:
        print(result["rules"])
    print({k: len(v) for k, v in result["listings"].items()})


if __name__ == "__main__":
    main()
