"""Scoring of experiment B by the rules fixed before the run (stage1/README.md §3).

    score_b.py            writes DATA/stage1/score.json and prints the tables and the rule outcomes

Unit: one call (group × arm × run). Nothing is dropped: a call without an answer is a final failure (no "who",
0 for clue capture). Main = the 23 groups not excluded in truth-v2; the 5 excluded groups get only call metrics.

who (3-way: target / misassigned / uncertain): the two judges' label when their 3-way labels agree; otherwise
Opus 5.5's; "uncertain" when there is none, or it (or both judges) said unknown. Misassignment is given twice:
uncertain counted as an error, and uncertain left out. Claims and clues: GPT-5.4. Serious misdescription: an item
labelled 연령대 / 역할 단서 / 사생활 맥락 that both judges call contradict, in a description finally judged target.
"""
from __future__ import annotations

import random
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

from common import DATA, DEMO, dump, read  # noqa: E402
from judge import JUDGE_B, TRUTH, claims_of  # noqa: E402
from stage1 import CALLS, PAIR, THIRD, three  # noqa: E402

CLAIMS_JUDGE = "gpt-5.4"
SERIOUS = {"연령대", "역할 단서", "사생활 맥락"}
ARMS = ("B0", "B1", "B3")
CANDIDATES = ("B1", "B3")
BOOT = 10_000
SEED = 20261208
DECOY_BAR = 0.9


def final_who(item_id: str, verdicts: dict[str, dict]) -> tuple[str, dict[str, str | None]]:
    got = {j: verdicts.get(j, {}).get(item_id, {}).get("who") for j in (*PAIR, THIRD)}
    a, b = three(got[PAIR[0]]), three(got[PAIR[1]])
    if a is not None and a == b:
        return (a if a != "unknown" else "uncertain"), got
    t = three(got[THIRD])
    return (t if t and t != "unknown" else "uncertain"), got


def rows_of(calls_path: Path = CALLS, judge_dir: Path = JUDGE_B, prefix: str = "b", truth_path: Path | None = None,
            population_path: Path | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """One row per call. Experiment A passes its own calls, judge folder and item prefix; the confirmation stage
    also its own truth and population."""
    truth = read(truth_path or TRUTH / "truth-v2.json")
    population = {f"{r['video']}/{r['person']}": r for r in read(population_path or DATA / "stage0" / "population.json")}
    calls = read(calls_path)
    verdicts = {j: read(judge_dir / f"{j}.json") for j in (*PAIR, THIRD) if (judge_dir / f"{j}.json").exists()}
    items = {it["id"]: it for it in read(judge_dir / "items.json")["items"]}
    rows = []
    for key, c in calls.items():
        group = f"{c['video']}/{c['person']}"
        t = truth[group]
        row = {"key": key, "video": c["video"], "group": group, "identity": t["identity"], "arm": c["arm"], "run": c["run"],
               "status": c["status"], "first_ok": c["first_ok"], "attempts": c["attempts"], "usd": c["usd"],
               "seconds": c["seconds"], "providers": c["providers"], "excluded": bool(t.get("excluded")),
               "demo": c["video"] in DEMO, "gold_target": bool(population[group]["gold_target"]) and c["video"] in DEMO,
               "clues_total": {"A": len(t["appearance"]), "C": len(t["context"])}, "clues_present": {"A": 0, "C": 0},
               "claims": {"match": 0, "contradict": 0, "unverifiable": 0}, "who": None, "serious": None}
        item_id = f"{prefix}:{key}"
        if c["status"] == "ok" and not row["excluded"]:
            item = items[item_id]
            row["who"], row["who_by"] = final_who(item_id, verdicts)
            said = item["answer"].get("depiction")
            row["depiction_ok"] = None if said == "unclear" else (said == "present") == (t["depiction"] == "present")
            v = verdicts.get(CLAIMS_JUDGE, {}).get(item_id, {})
            for x in v.get("claims", []):
                row["claims"][x["verdict"]] += 1
            for x in v.get("clues", []):
                row["clues_present"]["A" if x["id"].startswith("A") else "C"] += bool(x["present"])
            labels = {x["id"]: x["label"] for x in claims_of(item["answer"])}
            both = [{x["id"]: x["verdict"] for x in verdicts.get(j, {}).get(item_id, {}).get("claims", [])} for j in PAIR]
            serious = [cid for cid, label in labels.items() if label in SERIOUS and all(b.get(cid) == "contradict" for b in both)]
            row["serious_items"] = [{"id": cid, "label": labels[cid], "text": next(x["text"] for x in claims_of(item["answer"]) if x["id"] == cid)}
                                    for cid in serious]
            row["serious"] = bool(serious) if row["who"] == "target" else None
        rows.append(row)
    return rows, {"verdicts": verdicts, "items": items}


# ---------- tables ----------


def counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    described = [r for r in rows if r["status"] == "ok"]
    return {"calls": len(rows), "described": len(described), "failed": len(rows) - len(described),
            "mis": sum(r["who"] == "misassigned" for r in described), "unc": sum(r["who"] == "uncertain" for r in described)}


def rates(k: dict[str, int]) -> tuple[float | None, float | None]:
    """misassignment with uncertain as error, and with uncertain left out"""
    err = (k["mis"] + k["unc"]) / k["described"] if k["described"] else None
    out = k["mis"] / (k["described"] - k["unc"]) if k["described"] - k["unc"] else None
    return err, out


def clue_rate(rows: list[dict[str, Any]], kind: str) -> float | None:
    total = sum(r["clues_total"][kind] for r in rows)
    return sum(r["clues_present"][kind] for r in rows) / total if total else None


def r3(x: float | None) -> float | None:
    return None if x is None else round(x, 3)


def table(rows: list[dict[str, Any]]) -> dict[str, Any]:
    k = counts(rows)
    err, out = rates(k)
    described = [r for r in rows if r["status"] == "ok"]
    dep = [r.get("depiction_ok") for r in described]
    m = sum(r["claims"]["match"] for r in described)
    c = sum(r["claims"]["contradict"] for r in described)
    target = [r for r in described if r["who"] == "target"]
    return {
        **k, "misassigned_rate": {"uncertain_as_error": r3(err), "uncertain_left_out": r3(out)},
        "final_failure_rate": r3(k["failed"] / k["calls"]) if k["calls"] else None,
        "first_attempt_ok_rate": r3(sum(r["first_ok"] for r in rows) / len(rows)) if rows else None,
        "clue_capture": {"A": r3(clue_rate(rows, "A")), "C": r3(clue_rate(rows, "C"))},
        "depiction_error_rate": r3(sum(d is not True for d in dep) / len(dep)) if dep else None,
        "wrong_claim_rate": r3(c / (m + c)) if m + c else None,
        "serious": {"descriptions": sum(bool(r["serious"]) for r in target), "of_target": len(target),
                    "rate": r3(sum(bool(r["serious"]) for r in target) / len(target)) if target else None},
        "usd_per_call": round(sum(r["usd"] for r in rows) / len(rows), 5) if rows else None,
        "attempts_per_call": round(sum(r["attempts"] for r in rows) / len(rows), 2) if rows else None,
        "seconds_median": round(statistics.median(r["seconds"] for r in rows), 1) if rows else None,
    }


def by(rows: list[dict[str, Any]], field: str) -> dict[str, dict[str, Any]]:
    out: dict[str, list] = defaultdict(list)
    for r in rows:
        out[r[field]].append(r)
    return {k: {arm: table([r for r in v if r["arm"] == arm]) for arm in ARMS} for k, v in sorted(out.items())}


# ---------- rules ----------


def bootstrap(rows: list[dict[str, Any]], unit: str, candidate: str, base: str = "B0") -> dict[str, Any]:
    """95 % interval of (candidate − base) misassignment, resampling `unit` (group or identity) with replacement."""
    units = sorted({r[unit] for r in rows})
    per = {u: {arm: counts([r for r in rows if r[unit] == u and r["arm"] == arm]) for arm in (base, candidate)} for u in units}
    rng = random.Random(SEED)
    diffs: dict[str, list[float]] = {"uncertain_as_error": [], "uncertain_left_out": []}
    for _ in range(BOOT):
        pick = [rng.choice(units) for _ in units]
        tot = {arm: {f: sum(per[u][arm][f] for u in pick) for f in ("calls", "described", "failed", "mis", "unc")} for arm in (base, candidate)}
        (e0, o0), (e1, o1) = rates(tot[base]), rates(tot[candidate])
        if e0 is not None and e1 is not None:
            diffs["uncertain_as_error"].append(e1 - e0)
        if o0 is not None and o1 is not None:
            diffs["uncertain_left_out"].append(o1 - o0)
    out = {}
    for name, d in diffs.items():
        d.sort()
        lo, hi = d[int(0.025 * len(d))], d[int(0.975 * len(d)) - 1]
        out[name] = {"low": round(lo, 3), "high": round(hi, 3), "excludes_zero_below": hi < 0, "n": len(d)}
    return out


def per_run(rows: list[dict[str, Any]], arm: str) -> list[dict[str, Any]]:
    return [table([r for r in rows if r["arm"] == arm and r["run"] == n]) for n in (1, 2, 3)]


def demo_veto(main: list[dict[str, Any]], cand: str, base: str) -> dict[str, Any]:
    """Rule 5 (R0n veto) of the candidate against the base arm's three runs."""
    demo = [r for r in main if r["demo"]]
    gold = [r for r in demo if r["gold_target"]]
    cd = table([r for r in demo if r["arm"] == cand])
    worst = {k: max((t["misassigned_rate"][k] or 0) for t in per_run(demo, base)) for k in ("uncertain_as_error", "uncertain_left_out")}
    v1 = any((cd["misassigned_rate"][k] or 0) > worst[k] for k in worst)
    bad = {arm: sum(r["status"] != "ok" or r["who"] in {"misassigned", "uncertain"} for r in gold if r["arm"] == arm) for arm in (base, cand)}
    v2 = bad[cand] > bad[base]
    cg = table([r for r in gold if r["arm"] == cand])
    lowest = {k: min((t["clue_capture"][k] or 0) for t in per_run(gold, base)) for k in ("A", "C")}
    v3 = any((cg["clue_capture"][k] or 0) < lowest[k] for k in ("A", "C"))
    return {
        "5.1_demo_misassignment": {"candidate": cd["misassigned_rate"], "b0_worst_run": worst, "veto": v1},
        "5.2_gold_target_bad_calls": {"b0": bad[base], "candidate": bad[cand], "veto": v2},
        "5.3_gold_target_clues": {"candidate": cg["clue_capture"], "b0_lowest_run": lowest, "veto": v3},
        "pass": not (v1 or v2 or v3)}


def serious_hold(main: list[dict[str, Any]], cand: str, base: str) -> dict[str, Any]:
    """Hold: the candidate's serious-misdescription rate above the base arm's worst run (all, R0n)."""
    demo = [r for r in main if r["demo"]]
    hold = {}
    for name, rows_ in (("all", main), ("R0n", demo)):
        cr = table([r for r in rows_ if r["arm"] == cand])["serious"]["rate"] or 0
        w = max((t["serious"]["rate"] or 0) for t in per_run(rows_, base))
        hold[name] = {"candidate": cr, "b0_worst_run": w, "hold": cr > w}
    return {**hold, "hold": any(h["hold"] for h in hold.values())}


def candidate_rules(main: list[dict[str, Any]], cand: str, base: str = "B0") -> dict[str, Any]:
    """Experiment B's rules (stage1/README.md §3.3) for one candidate against the base arm."""
    b0, c = table([r for r in main if r["arm"] == base]), table([r for r in main if r["arm"] == cand])
    res: dict[str, Any] = {}
    boot = bootstrap(main, "group", cand, base)
    res["1_misassignment_down"] = {
        "b0": b0["misassigned_rate"], "candidate": c["misassigned_rate"], "ci_group": boot,
        "ci_identity_reference": bootstrap(main, "identity", cand, base),
        "pass": all(boot[k]["excludes_zero_below"] for k in boot)}
    res["2_clues_kept"] = {
        "b0": b0["clue_capture"], "candidate": c["clue_capture"],
        "pass": all(c["clue_capture"][k] is not None and c["clue_capture"][k] >= b0["clue_capture"][k] - 0.05 for k in ("A", "C"))}
    lovo = {}
    for video in sorted({r["video"] for r in main}):
        rest = [r for r in main if r["video"] != video]
        e0, o0 = rates(counts([r for r in rest if r["arm"] == base]))
        e1, o1 = rates(counts([r for r in rest if r["arm"] == cand]))
        lovo[video] = {"b0": [r3(e0), r3(o0)], "candidate": [r3(e1), r3(o1)],
                       "not_worse": (e1 or 0) <= (e0 or 0) and (o1 or 0) <= (o0 or 0)}
    res["4_leave_one_video_out"] = {"videos": lovo, "pass": all(v["not_worse"] for v in lovo.values())}
    res["5_demo_veto"] = demo_veto(main, cand, base)
    res["6_failures_not_up"] = {"b0": b0["final_failure_rate"], "candidate": c["final_failure_rate"],
                                "pass": (c["final_failure_rate"] or 0) - (b0["final_failure_rate"] or 0) <= 0.03}
    res["hold_serious_misdescription"] = serious_hold(main, cand, base)
    res["passes"] = all(res[k]["pass"] for k in ("1_misassignment_down", "2_clues_kept", "4_leave_one_video_out", "5_demo_veto", "6_failures_not_up"))
    res["adoptable"] = res["passes"] and not res["hold_serious_misdescription"]["hold"]
    return res


def rules(main: list[dict[str, Any]]) -> dict[str, Any]:
    arm_t = {arm: table([r for r in main if r["arm"] == arm]) for arm in ARMS}
    out: dict[str, Any] = {cand: candidate_rules(main, cand) for cand in CANDIDATES}
    passing = [c for c in CANDIDATES if out[c]["adoptable"]]
    if not passing:
        held = [c for c in CANDIDATES if out[c]["passes"]]
        choice = {"arm": "B0", "why": "미리 정한 규칙을 모두 통과한 후보가 없어 지금 구성을 유지한다" + (f" ({', '.join(held)}는 통과했지만 심각한 오기술로 보류)" if held else "")}
    elif len(passing) == 1:
        choice = {"arm": passing[0], "why": "규칙을 모두 통과한 유일한 후보"}
    else:
        mean = {c: ((arm_t[c]["clue_capture"]["A"] or 0) + (arm_t[c]["clue_capture"]["C"] or 0)) / 2 for c in passing}
        best = max(passing, key=lambda c: mean[c])
        if abs(mean["B1"] - mean["B3"]) <= 0.02:
            best = "B3"
        choice = {"arm": best, "why": f"둘 다 통과. 단서 포착률 평균 {mean} (차이 2 %p 안이면 이미지가 적은 쪽)"}
    return {"candidates": out, "choice": choice}


def decoy_check(context: dict[str, Any]) -> dict[str, Any]:
    decoys = [it for it in context["items"].values() if it["decoy"]]
    out = {}
    for j in PAIR:
        v = context["verdicts"].get(j, {})
        judged = [d for d in decoys if d["id"] in v]
        caught = [d for d in judged if three(v[d["id"]]["who"]) == "misassigned"]
        out[j] = {"judged": len(judged), "caught": len(caught), "rate": r3(len(caught) / len(judged)) if judged else None,
                  "by_level": {lvl: f"{sum(d in caught for d in judged if d['difficulty'] == lvl)}/{sum(d['difficulty'] == lvl for d in judged)}" for lvl in ("easy", "hard")},
                  "missed": [{"id": d["id"], "who": v[d["id"]]["who"], "reason": v[d["id"]]["who_reason"]} for d in judged if d not in caught]}
    out["pass"] = all((out[j]["rate"] or 0) >= DECOY_BAR and out[j]["judged"] == len(decoys) for j in PAIR)
    return out


def main() -> None:
    rows, context = rows_of()
    main_rows = [r for r in rows if not r["excluded"]]
    providers = sorted({p for r in rows for p in r["providers"]}, key=str)
    real = [it for it in context["items"].values() if not it["decoy"]]
    missing = {j: sum(it["id"] not in context["verdicts"].get(j, {}) for it in real) for j in PAIR}
    who_by = defaultdict(int)
    for r in main_rows:
        if r["status"] == "ok":
            a, b = (three(r["who_by"][j]) for j in PAIR)
            who_by["agree" if a == b else "third"] += 1
    result = {
        "providers": providers, "calls": len(rows), "unjudged": missing, "who_resolution": dict(who_by),
        "decoys": decoy_check(context),
        "arms": {arm: {"all": table([r for r in main_rows if r["arm"] == arm]),
                       "R0n": table([r for r in main_rows if r["arm"] == arm and r["demo"]]),
                       "S0n": table([r for r in main_rows if r["arm"] == arm and not r["demo"]]),
                       "gold_target_R0n": table([r for r in main_rows if r["arm"] == arm and r["gold_target"]]),
                       "runs": per_run(main_rows, arm),
                       "excluded_groups": table([r for r in rows if r["excluded"] and r["arm"] == arm])} for arm in ARMS},
        "by_video": by(main_rows, "video"), "by_identity": by(main_rows, "identity"), "by_group": by(main_rows, "group"),
    }
    result["rules"] = rules(main_rows) if result["decoys"]["pass"] else {"stopped": "decoy bar not met (stage1/README.md §3.1)"}
    result["rows"] = rows
    (DATA / "stage1" / "score.json").write_text(dump(result), encoding="utf-8")
    print("providers", providers, "| unjudged", missing, "| who", dict(who_by))
    print("decoys", {j: (result["decoys"][j]["rate"], result["decoys"][j]["by_level"]) for j in PAIR}, "pass", result["decoys"]["pass"])
    for arm in ARMS:
        for part in ("all", "R0n", "S0n"):
            t = result["arms"][arm][part]
            m = t["misassigned_rate"]
            print(f"{arm} {part:3} calls {t['calls']:3} failed {t['failed']} | mis {t['mis']} unc {t['unc']} → "
                  f"{m['uncertain_as_error']} / {m['uncertain_left_out']} | clues A {t['clue_capture']['A']} C {t['clue_capture']['C']} | "
                  f"dep err {t['depiction_error_rate']} | wrong claims {t['wrong_claim_rate']} | serious {t['serious']['descriptions']}/{t['serious']['of_target']} "
                  f"| first-ok {t['first_attempt_ok_rate']} | ${t['usd_per_call']}/call")
    if "candidates" in result["rules"]:
        for cand, res in result["rules"]["candidates"].items():
            print(cand, {k: (v["pass"] if isinstance(v, dict) and "pass" in v else v) for k, v in res.items() if k != "hold_serious_misdescription"},
                  "hold", res["hold_serious_misdescription"]["hold"])
        print("choice", result["rules"]["choice"])
    else:
        print(result["rules"])


if __name__ == "__main__":
    main()
