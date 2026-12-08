"""Scoring of experiment A by the rules fixed before the run (stage2/README.md §3).

    score_a.py            writes DATA/stage2/score.json and prints the tables and the rule outcomes

Question 1, per factor F, on the groups whose input F changes, against A0 on the same groups:
  1 clue capture (appearance or context) up, 95 % group-bootstrap interval above 0, the other not down > 5 %p
  2 misassignment not above A0's worst run (uncertain as error, and left out)
  3 experiment B's R0n veto (5.1–5.3) with A0 as the base
  4 final failures not up > 3 %p
  hold: serious misdescription above A0's worst run
Question 2, only when a factor passes: the final candidate (F's calls where F changes the input, A0's elsewhere)
against experiment B's B0 by experiment B's rules (score_b.candidate_rules), word for word.
Reference only (never changes a verdict): the gold-target appearance-clue gap of rule 5.3, A0 against experiment B's B3,
small-crop misreads, and how many final failures a first-object parser would have avoided.
"""
from __future__ import annotations

import json
import random
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

from common import DATA, dump, read  # noqa: E402
from judge import JUDGE_A  # noqa: E402
from score_b import BOOT, SEED, candidate_rules, decoy_check, demo_veto, per_run, rows_of, serious_hold, table  # noqa: E402
from stage1 import PAIR, three  # noqa: E402
from stage2 import ARMS, CALLS, INPUTS  # noqa: E402

FACTORS = tuple(a for a in ARMS if a != "A0")


def clue_bootstrap(rows: list[dict[str, Any]], cand: str, base: str = "A0") -> dict[str, Any]:
    """95 % interval of (cand − base) clue capture, appearance and context, resampling groups with replacement."""
    groups = sorted({r["group"] for r in rows})
    per = {g: {arm: {k: (sum(r["clues_present"][k] for r in rows if r["group"] == g and r["arm"] == arm),
                         sum(r["clues_total"][k] for r in rows if r["group"] == g and r["arm"] == arm)) for k in ("A", "C")}
               for arm in (base, cand)} for g in groups}
    rng = random.Random(SEED)
    diffs: dict[str, list[float]] = {"A": [], "C": []}
    for _ in range(BOOT):
        pick = [rng.choice(groups) for _ in groups]
        for k in ("A", "C"):
            got = {arm: [sum(per[g][arm][k][i] for g in pick) for i in (0, 1)] for arm in (base, cand)}
            if got[base][1] and got[cand][1]:
                diffs[k].append(got[cand][0] / got[cand][1] - got[base][0] / got[base][1])
    out = {}
    for k, d in diffs.items():
        d.sort()
        out[k] = {"low": round(d[int(0.025 * len(d))], 3), "high": round(d[int(0.975 * len(d)) - 1], 3), "n": len(d)} if d else None
    return out


def question1(rows: list[dict[str, Any]], inputs: dict[str, Any], factor: str) -> dict[str, Any]:
    groups = {g for g, row in inputs.items() if row[factor]["changed"]}
    sub = [r for r in rows if r["group"] in groups and r["arm"] in ("A0", factor)]
    a0, f = table([r for r in sub if r["arm"] == "A0"]), table([r for r in sub if r["arm"] == factor])
    res: dict[str, Any] = {"groups": len(groups), "a0": {k: a0[k] for k in ("clue_capture", "misassigned_rate", "final_failure_rate")},
                           "factor": {k: f[k] for k in ("clue_capture", "misassigned_rate", "final_failure_rate")}}
    ci = clue_bootstrap(sub, factor)
    diff = {k: None if f["clue_capture"][k] is None or a0["clue_capture"][k] is None else round(f["clue_capture"][k] - a0["clue_capture"][k], 3)
            for k in ("A", "C")}
    up = [k for k in ("A", "C") if ci[k] and ci[k]["low"] > 0]
    other_ok = all(diff[o] is None or diff[o] >= -0.05 for k in up for o in ("A", "C") if o != k)
    res["1_clues_up"] = {"diff": diff, "ci": ci, "up": up, "pass": bool(up) and other_ok}
    worst = {k: max((t["misassigned_rate"][k] or 0) for t in per_run(sub, "A0")) for k in ("uncertain_as_error", "uncertain_left_out")}
    res["2_misassignment"] = {"factor": f["misassigned_rate"], "a0_worst_run": worst,
                              "pass": all((f["misassigned_rate"][k] or 0) <= worst[k] for k in worst)}
    res["3_demo_veto"] = demo_veto(sub, factor, "A0")
    res["4_failures"] = {"a0": a0["final_failure_rate"], "factor": f["final_failure_rate"],
                         "pass": (f["final_failure_rate"] or 0) - (a0["final_failure_rate"] or 0) <= 0.03}
    res["hold_serious"] = serious_hold(sub, factor, "A0")
    res["passes"] = all(res[k]["pass"] for k in ("1_clues_up", "2_misassignment", "3_demo_veto", "4_failures"))
    res["adoptable"] = res["passes"] and not res["hold_serious"]["hold"]
    return res


def composite(rows: list[dict[str, Any]], inputs: dict[str, Any], factors: list[str], name: str) -> list[dict[str, Any]]:
    """B3 + factors: a factor's calls where it changes the input, A0's elsewhere (same input), relabelled `name`.
    With two or more factors this is only a reference; the combined arm must be run (stage2/README.md §3.2)."""
    out = []
    for g in sorted({r["group"] for r in rows}):
        arm = next((f for f in factors if inputs[g][f]["changed"]), "A0")
        out += [{**r, "arm": name} for r in rows if r["group"] == g and r["arm"] == arm]
    return out


def first_object_saves(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Final failures where an attempt was the same answer written twice and its first object passes the schema."""
    from privframe.core.video.vlm import linked as vlm_v2

    decoder = json.JSONDecoder()
    calls = read(CALLS)
    saved = []
    for r in rows:
        if r["status"] == "ok":
            continue
        folder = DATA / calls[r["key"]]["path"]
        for line in (folder / "attempts.jsonl").read_text(encoding="utf-8").splitlines():
            a = json.loads(line)
            text = (a.get("text") or "").strip()
            if a.get("finish") != "stop" or not text:
                continue
            try:
                first, end = decoder.raw_decode(text)
                if text[end:].strip().startswith("{"):
                    vlm_v2.ANSWERS["vlm.person.v2.independent"].model_validate(first)
                    saved.append(r["key"])
                    break
            except Exception:  # noqa: BLE001
                continue
    return {"final_failures": sum(r["status"] != "ok" for r in rows), "first_object_would_save": saved}


def by(rows: list[dict[str, Any]], field: str, arms: tuple[str, ...]) -> dict[str, dict[str, Any]]:
    out: dict[str, list] = defaultdict(list)
    for r in rows:
        out[r[field]].append(r)
    return {k: {arm: table([r for r in v if r["arm"] == arm]) for arm in arms if any(r["arm"] == arm for r in v)} for k, v in sorted(out.items())}


def main() -> None:
    rows, context = rows_of(CALLS, JUDGE_A, "a")
    inputs = read(INPUTS)
    b_rows = [r for r in rows_of()[0] if not r["excluded"]]
    real = [it for it in context["items"].values() if not it["decoy"]]
    missing = {j: sum(it["id"] not in context["verdicts"].get(j, {}) for it in real) for j in PAIR}
    who_by = defaultdict(int)
    for r in rows:
        if r["status"] == "ok":
            a, b = (three(r["who_by"][j]) for j in PAIR)
            who_by["agree" if a == b else "third"] += 1
    arms = tuple(a for a in ARMS if any(r["arm"] == a for r in rows))
    result: dict[str, Any] = {
        "providers": sorted({p for r in rows for p in r["providers"]}, key=str), "calls": len(rows), "unjudged": missing,
        "who_resolution": dict(who_by), "decoys": decoy_check(context),
        "arms": {arm: {"all": table([r for r in rows if r["arm"] == arm]),
                       "R0n": table([r for r in rows if r["arm"] == arm and r["demo"]]),
                       "S0n": table([r for r in rows if r["arm"] == arm and not r["demo"]]),
                       "gold_target_R0n": table([r for r in rows if r["arm"] == arm and r["gold_target"]]),
                       "runs": per_run([r for r in rows if r["arm"] == arm], arm)} for arm in arms},
        "by_video": by(rows, "video", arms), "by_identity": by(rows, "identity", arms), "by_group": by(rows, "group", arms),
    }
    # reference: A0 (fresh) against experiment B's B3, same groups, same provider
    result["reproduction_b3"] = {part: {"A0": table([r for r in rows if r["arm"] == "A0" and sel(r)]),
                                        "B3_in_B": table([r for r in b_rows if r["arm"] == "B3" and sel(r)])}
                                 for part, sel in (("all", lambda r: True), ("R0n", lambda r: r["demo"]), ("S0n", lambda r: not r["demo"]))}
    b0_gold_runs = per_run([r for r in b_rows if r["gold_target"]], "B0")
    lowest = {k: min((t["clue_capture"][k] or 0) for t in b0_gold_runs) for k in ("A", "C")}
    result["rule_5_3_gap_reference"] = {
        "b0_lowest_run": lowest,
        **{f"B3+{f}": table([r for r in composite(rows, inputs, [f], f) if r["gold_target"]])["clue_capture"] for f in FACTORS if f in arms},
        "A0": table([r for r in rows if r["arm"] == "A0" and r["gold_target"]])["clue_capture"]}
    result["small_crop_misreads"] = [{"key": r["key"], "who": r["who"], "who_by": r["who_by"]} for r in rows
                                     if r["video"] == "S04" and r["status"] == "ok" and r["who"] != "target"]
    result["first_object_parser"] = {arm: first_object_saves([r for r in rows if r["arm"] == arm]) for arm in arms}
    if not result["decoys"]["pass"]:
        result["question1"] = {"stopped": "decoy bar not met (stage2/README.md §2.4)"}
    else:
        q1 = {f: question1(rows, inputs, f) for f in FACTORS if f in arms}
        passing = [f for f, res in q1.items() if res["adoptable"]]
        result["question1"] = q1
        if not passing:
            result["final"] = {"candidate": "B3", "why": "질문 1을 통과한 요인이 없어 B3(잠정 후보, 검수의 예외) 그대로. 질문 2는 하지 않는다"}
        elif len(passing) == 1:
            final = composite(rows, inputs, passing, "FINAL")
            result["final"] = {"candidate": f"B3+{passing[0]}", "question2": candidate_rules(b_rows + final, "FINAL", "B0")}
        else:
            result["final"] = {"candidate": None, "why": f"요인 {passing} 이 통과. 합친 구성을 3회 더 돌려 질문 1을 다시 본다 (§3.2)"}
    result["rows"] = rows
    (DATA / "stage2" / "score.json").write_text(dump(result), encoding="utf-8")

    print("providers", result["providers"], "| unjudged", missing, "| who", dict(who_by))
    print("decoys", {j: (result["decoys"][j]["rate"], result["decoys"][j]["by_level"]) for j in PAIR}, "pass", result["decoys"]["pass"])
    for arm in arms:
        for part in ("all", "R0n", "S0n"):
            t = result["arms"][arm][part]
            m = t["misassigned_rate"]
            print(f"{arm:6} {part:3} calls {t['calls']:3} failed {t['failed']} | mis {t['mis']} unc {t['unc']} → "
                  f"{m['uncertain_as_error']} / {m['uncertain_left_out']} | clues A {t['clue_capture']['A']} C {t['clue_capture']['C']} | "
                  f"dep err {t['depiction_error_rate']} | wrong claims {t['wrong_claim_rate']} | first-ok {t['first_attempt_ok_rate']} "
                  f"| ${t['usd_per_call']}/call")
    for part, pair in result["reproduction_b3"].items():
        print("A0 vs B3(B)", part, {k: (pair["A0"][k], pair["B3_in_B"][k]) for k in ("clue_capture", "misassigned_rate", "final_failure_rate")})
    print("5.3 gap", result["rule_5_3_gap_reference"])
    print("S04 misreads", [(m["key"], m["who"]) for m in result["small_crop_misreads"]])
    print("first-object parser", {a: (v["final_failures"], len(v["first_object_would_save"])) for a, v in result["first_object_parser"].items()})
    if isinstance(result["question1"], dict) and "stopped" not in result["question1"]:
        for f, res in result["question1"].items():
            print(f, res["groups"], "groups |", {k: res[k]["pass"] for k in ("1_clues_up", "2_misassignment", "3_demo_veto", "4_failures")},
                  "hold", res["hold_serious"]["hold"], "| diff", res["1_clues_up"]["diff"], "ci", res["1_clues_up"]["ci"])
        print("final", {k: v for k, v in result["final"].items() if k != "question2"})
        if "question2" in result["final"]:
            q2 = result["final"]["question2"]
            print("question2", {k: (v["pass"] if isinstance(v, dict) and "pass" in v else v) for k, v in q2.items() if k != "hold_serious_misdescription"},
                  "hold", q2["hold_serious_misdescription"]["hold"])
    else:
        print(result["question1"])


if __name__ == "__main__":
    main()
