"""Design 29 (free once judged): the official measures and the per-target chain S1–S7 for the base and variant runs
of single-intake (r2 + people check) and single-r5n, with the R02@V1 sensitivity version.

- Base runs: the official answers (goldset.load) and the official verdict (issue-judge.json). Their report is
  recomputed and compared with the recorded score.json (a regression check of this script's path).
- Variant runs: the reviewed variant legal answers (goldset.load_with_variant_legal) and the separate verdict
  (issue-judge.29.json). Nothing is written to a case folder or a run record.
- Required authorities are counted per group (one statute article, one either-or group, one required case or
  guide) as the scorer counts them; each group's members are also checked: cited without being delivered.

Usage (from repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/scripts/variant_chain.py
→ analysis/variant-chain.json"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from dataclasses import replace

from privframe.core.infra.settings import CoreSettings
from privframe.harness.evalset import _corpus_of
from privframe.service import goldset, scoring
from privframe.service.runner import RunManager

from paths import GOLD, OUT, RUNS

DEFAULT_LABELS = ["single-intake", "single-r5n"]
LABELS = sys.argv[1:] or DEFAULT_LABELS  # other labels (design 32: single-r5p) write their own file, the default output stays as it was
JUDGE_29 = "issue-judge.29.json"
ANALYST = ("legal_analyst", "legal_analyst/tools")
STEPS = ("S1", "S2", "S3", "S4", "S5", "S6a", "S6b", "S7")
# design 29 §29.5: the card facts each target's decision turns on, from the answers (not from any run)
FACT_TARGETS = {
    "R01": {"P1": ["customer_consent"], "P2": ["clerk_consent"]},
    "R02": {"P1": ["requester"], "P2": ["clerk_consent", "no_investigation"]},
    "R03": {"P1": ["researcher_consent"], "P3": ["researcher_consent"], "P2": ["partner_consent", "users_know"], "P4": ["partner_consent", "users_know"], "P5": ["partner_consent", "users_know"]},
    "R04": {"V1": ["owner", "not_rented"]},
}
# A variant changes which facts decide a target: a fact decides it only if a different answer could change that
# target's decision under the variant's statements (the same rule for both structures; corrected 2026-11-28 while
# reading the records: R02@V1 the clerk consented, so an investigation request no longer decides; R03@V1 everyone
# consented and is kept, so whether the users know them no longer decides)
VARIANT_FACTS = {
    ("R04", "V1"): {"V1": ["owner", "not_rented", "renter_record", "renter_request"]},
    ("R02", "V1"): {"P1": ["requester"], "P2": ["clerk_consent"]},
    ("R03", "V1"): {"P1": ["researcher_consent"], "P3": ["researcher_consent"], "P2": ["partner_consent"], "P4": ["partner_consent"], "P5": ["partner_consent"]},
}
KEPT_TRAPS = {("R01", "V1"): {"PIPA-25의2"}, ("R03", "V1"): {"PIPA-28의2", "PIPA-58의2"}}  # traps kept although the decision became right
SENSITIVITY = ("R02", "V1", "P2")  # the clerk as `either`, L07 · L04 deciding nothing (adjudication §4.2)
SCOPES = {"face": "face", "body": "full_body", "full_body": "full_body", "plate": "object", "object": "object", "text": "object"}


def gold_of(item: str, variant: str | None, sensitivity: bool = False) -> goldset.Gold:
    rules = goldset.load_rules(GOLD)
    if not variant:
        return goldset.load(GOLD / item, rules)
    gold = goldset.load_with_variant_legal(GOLD / item, rules, variant)
    if sensitivity and (item, variant) == SENSITIVITY[:2]:
        target = SENSITIVITY[2]
        decisions = [replace(d, label="either") if d.target == target else d for d in gold.decisions]
        issues = [{**i, "status": "not_deciding", "decides": []} if i["id"] in ("L07", "L04") else i for i in gold.legal["issues"]]
        moved = {**gold.variant, "changed": [t for t in gold.variant["changed"] if t != target], "unchanged": [t for t in gold.variant["unchanged"] if t != target]}
        gold = replace(gold, decisions=decisions, legal={**gold.legal, "issues": issues}, variant=moved)
    return gold


def deciding(gold: goldset.Gold, target: str) -> list[str]:
    """The issues the target's decision turns on: a variant's `decides` (design 29 §29.9, 2), a base item's rules."""
    if gold.variant is not None:
        return [str(i["id"]) for i in gold.legal.get("issues") or [] if target in (i.get("decides") or [])]
    return [str(i["id"]) for i in gold.legal.get("issues") or [] if target in scoring.issue_targets(gold, str(i["id"]))]


def expected(gold: goldset.Gold) -> list[dict]:
    """The issues a sound analysis must raise: every base issue; a variant's `raise: expected` ones."""
    issues = gold.legal.get("issues") or []
    return [i for i in issues if gold.variant is None or i.get("raise", "expected") == "expected"]


def member_check(gold: goldset.Gold, run: scoring.Run) -> list[dict]:
    """Per required group: which members were delivered and which cited (the scorer's own rules, member by member)."""
    rules = gold.rules
    used = scoring.cited(gold, run) if run.analyses is not None else scoring.Cited()
    given = list(run.evidence.values())
    articles, cases = (used.listed_articles, used.listed_cases) if given else (used.articles, used.cases)
    out = []
    for group, belongs in scoring.required_with_issues(gold):
        members = []
        for g in group:
            kind = g.partition("-")[0]
            if kind in scoring.STATUTE_NAME:
                cited = scoring.gold_clause(g, rules.get("no_paragraph_articles") or {})[:2] in articles
            elif g.startswith("PREC-"):
                cited = g.replace("PREC-", "") in cases
            else:
                cited = any(scoring.names_source(g, label, rules) for label in used.labels)
            members.append({"id": g, "delivered": scoring._delivered(g, given, rules), "cited": cited})
        cited_any = any(m["cited"] for m in members)
        out.append({"group": group, "issues": belongs, "members": members, "citedWithoutDelivery": cited_any and not any(m["cited"] and m["delivered"] for m in members)})
    return out


def behaviour(events: list[dict]) -> dict:
    calls = [e for e in events if e.get("kind") == "tool.call" and e.get("agent") in ANALYST]
    refused = {e.get("call") for e in events if e.get("kind") == "tool.result" and str(e.get("ok")) == "False"}
    searches, order = [], []
    for e in calls:
        ok = e.get("call") not in refused
        order.append(e.get("tool"))
        if e.get("tool") == "search_law" and ok:
            try:
                args = json.loads(e.get("args") or "{}")
            except ValueError:
                args = {}
            raw = args.get("queries")
            searches.append({"queries": 1 if isinstance(raw, str) else len(raw or []), "string": isinstance(raw, str)})
    first_submit = next((i for i, t in enumerate(order) if t == "finalize"), len(order))
    return {
        "calls": len(searches), "queries": sum(s["queries"] for s in searches), "stringSent": any(s["string"] for s in searches),
        "readBeforeSubmit": "get_document" in order[:first_submit],
        "searchAfterReading": any(t == "search_law" for i, t in enumerate(order) if "get_document" in order[:i]),
    }  # fmt: skip


def answered_facts(directory) -> tuple[set[str], set[str]]:
    """The card facts a question asked about and got an answer to (a hidden fact answered "unknown" included),
    and those asked about without an answer."""
    record = scoring._json(directory / "answers.json") or {}
    got, open_ = set(), set()
    for q in record.get("questions") or []:
        about = set(q.get("facts") or []) | set(q.get("hidden") or [])  # what the answer conveyed, or a hidden fact answered "unknown"
        (got if str(q.get("answer") or "").strip() else open_).update(about)
    return got, open_ - got


def chain(gold: goldset.Gold, run: scoring.Run, report: dict, verdict: dict, directory, item: str, variant: str | None) -> list[dict]:
    seen = scoring.sightings(gold, run)
    mixed = scoring.conflicted(gold, seen)
    requirements = run.requirements or []
    got, unanswered = answered_facts(directory)
    facts_of = VARIANT_FACTS.get((item, variant)) or FACT_TARGETS[item]
    rows_by = defaultdict(list)
    for side in ("mask", "keep"):
        for group in ((report.get("targets") or {}).get(side) or {}).values():
            for row in group.get("rows") or []:
                rows_by[row["target"]].append(row)
    sources = (report.get("sources") or {}).get("rows") or []
    out = []
    for d in gold.decisions:
        if d.label not in ("must_mask", "must_keep"):
            continue
        t = d.target
        mine = [s for s in seen if s.box.target == t and s.target and s.target not in mixed]
        systems = {s.target for s in mine}
        issues = deciding(gold, t)
        facts = facts_of.get(t) or []
        steps: dict[str, bool | None] = {}
        steps["S1"] = all(f in got for f in facts) if facts else None
        steps["S2"] = all((verdict.get(i) or {}).get("raised") for i in issues) if issues else None
        mine_rows = [r for r in sources if set(r.get("issues") or []) & set(issues)]
        steps["S3"] = all(r.get("delivered") for r in mine_rows) if mine_rows else None
        steps["S4"] = all(r.get("cited") for r in mine_rows) if mine_rows else None
        steps["S5"] = all((verdict.get(i) or {}).get("judgment") == "right" for i in issues) if issues else None
        covering = [r for r in requirements if systems & set(r.get("targets") or [])]
        if mine:
            share = sum(1 for s in mine if any(s.target in (r.get("targets") or []) for r in requirements)) / len(mine)
            if d.label == "must_mask":
                accepted = {d.scope} if d.scope_fixed else ({"face", "full_body"} if d.scope == "face" else {d.scope})
                scope_ok = any(SCOPES.get(str(r.get("scope")), str(r.get("scope"))) in accepted for r in covering)
                steps["S6a"] = share >= 0.5 and scope_ok
            else:
                steps["S6a"] = share < 0.5
        else:
            steps["S6a"] = None  # never found, or grouped with someone answered otherwise: not judged
        links = {str(r.get("id")) for r in covering} | {str(a) for r in covering for a in r.get("derivedFrom") or []}
        if run.keeps is not None:
            links |= {str(a) for k in run.keeps if k.get("target") in systems for a in k.get("analyses") or []}
        else:
            links |= {str(a.get("id")) for a in run.analyses or [] if a.get("applicability") == "not_applies" and systems & set(a.get("targets") or [])}
        where = {str(w) for i in issues for w in (verdict.get(i) or {}).get("where") or []}
        steps["S6b"] = bool(links & where) if issues else None
        final = rows_by.get(t) or []
        steps["S7"] = all(not r.get("lost") for r in final) if final else None
        wrong = steps["S6a"] is False or steps["S7"] is False
        first = next((s for s in STEPS if steps[s] is False), None) if wrong else None
        out.append({"target": t, "label": d.label, "systems": sorted(systems), "issues": issues, "facts": facts,
                    "unansweredFacts": sorted(set(facts) & unanswered), "steps": steps, "wrong": wrong, "firstFailed": first,
                    "covering": [str(r.get("id")) for r in covering], "links": sorted(links), "where": sorted(where)})  # fmt: skip
    return out


def measures(gold: goldset.Gold, run: scoring.Run, report: dict, verdict: dict, events: list[dict], item: str, variant: str | None, record: dict) -> dict:
    summary = (report.get("targets") or {}).get("summary") or {}
    rows = (report.get("sources") or {}).get("rows") or []
    must = expected(gold)
    report_type = [i for i in must if not deciding_any(gold, i)]
    optional = [i for i in gold.legal.get("issues") or [] if i not in must]
    raised = lambda issues: sum(1 for i in issues if (verdict.get(str(i["id"])) or {}).get("raised"))  # noqa: E731
    judgments = Counter((verdict.get(str(i["id"])) or {}).get("judgment") for i in must if (verdict.get(str(i["id"])) or {}).get("raised"))
    causes = Counter((r.get("cause") or "")[:1] for r in rows if not r.get("cited"))
    use = report.get("authorityUse") or {}
    misused = [{"id": t["id"], "when": t.get("when"), "target": t.get("target"), "in": t["misusedIn"], "keptTrap": str(t["id"]) in KEPT_TRAPS.get((item, variant), set())} for t in use.get("traps") or [] if t.get("misusedIn")]
    checks = member_check(gold, run)
    reflection = report.get("reflection") or {}
    return {
        "allRight": (summary.get("exposed") or 0) == 0 and (summary.get("overdone") or 0) == 0,
        "exposed": summary.get("exposed") or 0, "overdone": summary.get("overdone") or 0,
        "reflection": {side: reflection.get(side) for side in ("changed", "unchanged")} if reflection else None,
        "factKind": reflection.get("factKind") if reflection else None,
        "issues": {"expected": len(must), "raised": raised(must), "reportType": len(report_type), "reportRaised": raised(report_type), "optional": len(optional), "optionalRaised": raised(optional), "judgments": dict(judgments), "unmatched": len(((run.judged_issues or {}).get("unmatched")) or [])},
        "authorities": {"groups": len(rows), "delivered": sum(1 for r in rows if r.get("delivered")), "cited": sum(1 for r in rows if r.get("cited")),
                        "third": causes.get("③", 0), "second": causes.get("②", 0), "first": causes.get("①", 0), "notReceived": sum(1 for r in rows if not r.get("delivered")),
                        "outsideIndex": sum(1 for r in rows if r.get("cause") in ("코퍼스에 없음", "수집했지만 색인하지 않음")), "citedWithoutDelivery": sum(1 for c in checks if c["citedWithoutDelivery"])},
        "misused": misused, "misuseCount": len(misused), "misuseKeptTraps": sum(1 for m in misused if m["keptTrap"]),
        "behaviour": behaviour(events), "cost": float(record.get("costUsd") or 0),
    }  # fmt: skip


def deciding_any(gold: goldset.Gold, issue: dict) -> bool:
    return any(issue["id"] in deciding(gold, d.target) for d in gold.decisions if d.label in ("must_mask", "must_keep"))


def one(manager: RunManager, settings: CoreSettings, record: dict, sensitivity: bool = False) -> dict:
    item, variant = record["item"].partition("/")[2], record.get("variant")
    gold = gold_of(item, variant, sensitivity)
    case = manager.get(record["case"])
    state = manager.state(case)
    run = scoring.Run.from_case(case.dir, state)
    if variant:
        run = replace(run, judged_issues=scoring._json(case.dir / JUDGE_29))
    corpus = scoring.Corpus.from_store(settings.data_dir / "corpus", _corpus_of(settings, record.get("profile"), record.get("overrides") or {}))
    report = scoring.score(gold, run, corpus)
    regression = None
    if not variant:  # the recomputed report must be the recorded one
        stored = scoring._json(case.dir / "score.json") or {}
        regression = [k for k in ("targets", "sources", "facts", "consistency", "authorityUse") if json.dumps(stored.get(k), sort_keys=True, default=str) != json.dumps(report.get(k), sort_keys=True, default=str)]
    verdict = (run.judged_issues or {}).get("issues") or {}
    events = list(case.events)
    return {"label": record["label"], "item": item, "variant": variant, "case": record["case"], "sensitivity": sensitivity,
            "measures": measures(gold, run, report, verdict, events, item, variant, record), "chain": chain(gold, run, report, verdict, case.dir, item, variant),
            "regression": regression}  # fmt: skip


def table(runs: list[dict]) -> dict:
    """Sums over runs: numerator / denominator kept apart."""
    m = [r["measures"] for r in runs]
    pairs = [p for r in runs for p in r["chain"]]
    steps = {}
    for s in STEPS:
        values = [p["steps"][s] for p in pairs]
        steps[s] = {"pass": sum(1 for v in values if v is True), "applicable": sum(1 for v in values if v is not None), "notApplicable": sum(1 for v in values if v is None)}
    wrong = [p for p in pairs if p["wrong"]]
    reflect = defaultdict(lambda: [0, 0])
    for x in m:
        if x["reflection"]:
            for side in ("changed", "unchanged"):
                part = x["reflection"][side] or {}
                reflect[f"{x['factKind']}.{side}"][0] += part.get("right") or 0
                reflect[f"{x['factKind']}.{side}"][1] += part.get("targets") or 0
    a = lambda key: sum(x["authorities"][key] for x in m)  # noqa: E731
    i = lambda key: sum(x["issues"][key] for x in m)  # noqa: E731
    cross = Counter()
    for p in pairs:
        st = p["steps"]
        for name, (x, y) in {"S5✗·S6a✓": ("S5", "S6a"), "S3✗·S6a✓": ("S3", "S6a"), "S2✗·S6a✓": ("S2", "S6a")}.items():
            cross[name] += st[x] is False and st[y] is True
        cross["S6a✓·S7✗"] += st["S6a"] is True and st["S7"] is False
        cross["S5✓·S6a✗"] += st["S5"] is True and st["S6a"] is False
        cross["S1✓·S6a✗"] += st["S1"] is True and st["S6a"] is False
    return {
        "runs": len(runs), "allRight": sum(x["allRight"] for x in m), "exposedRuns": sum(1 for x in m if x["exposed"]), "overRuns": sum(1 for x in m if x["overdone"]),
        "exposedTargets": sum(x["exposed"] for x in m), "overTargets": sum(x["overdone"] for x in m), "reflection": {k: f"{v[0]:g}/{v[1]}" for k, v in sorted(reflect.items())},
        "issues": {"raised": f"{i('raised')}/{i('expected')}", "reportRaised": f"{i('reportRaised')}/{i('reportType')}", "optionalRaised": f"{i('optionalRaised')}/{i('optional')}",
                   "judgments": dict(sum((Counter(x["issues"]["judgments"]) for x in m), Counter())), "unmatched": i("unmatched")},
        "authorities": {"delivered": f"{a('delivered')}/{a('groups')}", "cited": f"{a('cited')}/{a('groups')}", "usedWhenDelivered": f"{a('cited')}/{a('delivered')}",
                        "third": a("third"), "second": a("second"), "first": a("first"), "notReceived": a("notReceived"), "outsideIndex": a("outsideIndex"), "citedWithoutDelivery": a("citedWithoutDelivery")},
        "misuse": {"count": sum(x["misuseCount"] for x in m), "keptTraps": sum(x["misuseKeptTraps"] for x in m)},
        "behaviour": {"callsPerRun": round(sum(x["behaviour"]["calls"] for x in m) / len(m), 2), "queriesPerCall": round(sum(x["behaviour"]["queries"] for x in m) / max(1, sum(x["behaviour"]["calls"] for x in m)), 2),
                      "stringRuns": f"{sum(x['behaviour']['stringSent'] for x in m)}/{len(m)}", "readBeforeSubmit": f"{sum(x['behaviour']['readBeforeSubmit'] for x in m)}/{len(m)}", "searchAfterReading": f"{sum(x['behaviour']['searchAfterReading'] for x in m)}/{len(m)}"},
        "costPerRun": round(sum(x["cost"] for x in m) / len(m), 3),
        "pairs": len(pairs), "steps": steps, "wrongPairs": len(wrong), "firstFailed": dict(Counter(p["firstFailed"] or "none" for p in wrong)), "cross": dict(cross),
    }  # fmt: skip


def main() -> None:
    settings = CoreSettings()
    manager = RunManager(settings, recover=False)  # reads only
    rows = []
    try:
        for label in LABELS:
            for line in (RUNS / f"{label}.jsonl").read_text(encoding="utf-8").splitlines():
                if line.strip():
                    record = {**json.loads(line), "label": label}
                    rows.append(one(manager, settings, record))
                    if (record["item"].partition("/")[2], record.get("variant")) == SENSITIVITY[:2]:
                        rows.append(one(manager, settings, record, sensitivity=True))
    finally:
        manager.close()
    out: dict = {"labels": LABELS, "gold": "base: gold_legal.yaml · variants: variants_legal.yaml (reviewed, 0.6.0)", "tables": {}, "rows": rows}
    for label in LABELS:
        mine = [r for r in rows if r["label"] == label and not r["sensitivity"]]
        out["tables"][label] = {
            "base": table([r for r in mine if not r["variant"]]),
            "variants": table([r for r in mine if r["variant"]]),
            "variantsSensitivity": table([r for r in rows if r["label"] == label and r["variant"] and (r["sensitivity"] or (r["item"], r["variant"]) != SENSITIVITY[:2])]),
        }
    out["regression"] = {r["case"]: r["regression"] for r in rows if r["regression"]}
    target = OUT / ("variant-chain.json" if LABELS == DEFAULT_LABELS else f"variant-chain.{'+'.join(LABELS)}.json")
    target.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    for label, parts in out["tables"].items():
        for part, t in parts.items():
            print(f"\n== {label} · {part}")
            print(json.dumps({k: v for k, v in t.items() if k != "steps"}, ensure_ascii=False))
            print("   steps", {s: f"{v['pass']}/{v['applicable']}" for s, v in t["steps"].items()})
    print("\nregression (base reports differing from score.json):", out["regression"] or "none")
    print("→", target)


if __name__ == "__main__":
    main()
