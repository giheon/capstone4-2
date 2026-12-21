"""Design 30 follow-up (free: records and the local index only): is "① = the analyst, ② = retrieval" a fair split?

For the base and variant runs of single-intake and single-r5n (the answers and verdicts of variant_chain.py):
1. every expected issue of every run: raised and searched by the judge, independent of whether its authorities were
   delivered; and per issue, both structures side by side;
2. every required group classed ① (none of its issues searched): the run's queries, the judge's reason, the three
   readings' agreement on `searched`, and whether any of the run's queries ranks the authority within the pool the
   search tool draws from (a related query judged "not searched" is a candidate for a judge error);
3. the ① difference between the two structures, by variant and group;
4. every group classed ② (searched, not delivered): corpus / index, the rank of the authority for the queries the
   judge tied to its issue, the rank for any query of the run, the rank for the set's fixed reference queries
   (written from the card alone, retrieval_queries.yaml), and whether the replayed search result is the logged one.
   Classes: outside the corpus or index · result composition (within the pool of an aimed query, cut from the
   result) · query wording (no aimed query reaches the pool, a reference query does) · retriever (no query, aimed or
   reference, reaches the pool) · unconfirmed (the replay differs from the log);
5. for every wrong (run, target) pair, the state of the groups of its deciding issues.

Usage (from repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/scripts/retrieval_attribution.py
→ analysis/retrieval-attribution.json"""
from __future__ import annotations

import json
from collections import Counter, defaultdict

import miss_causes as mc
import variant_chain as vc
import yaml

from privframe.core.rag.retrieval import STATUTE_KINDS
from privframe.core.infra.settings import CoreSettings
from privframe.harness.corpus import open_index
from privframe.harness.evalset import _corpus_of
from privframe.service import scoring
from privframe.service.runner import RunManager

from paths import GOLD, OUT, RUNS

PREFIXES = ("분석가: ", "조사 에이전트: ")


def judge_queries(item: dict) -> list[str]:
    """The queries the judge tied to an issue (its `queries` are the lines it read: "분석가: q1 | q2")."""
    out = []
    for line in item.get("queries") or []:
        text = str(line)
        for p in PREFIXES:
            if text.startswith(p):
                text = text[len(p):]
        if text.startswith("조사 맡김"):
            text = text.partition(": ")[2]
        out += [q.strip() for q in text.split(" | ") if q.strip()]
    return out


class Ranker:
    """Ranks of an authority group for a query, with the search the tool draws it from (statutes from the
    statute-only search), cached per (query, kinds)."""

    def __init__(self, index, rules):
        self.index, self.rules, self.cache = index, rules, {}

    def rank(self, query: str, kinds, group: list[str]) -> int | None:
        statute = any(g.partition("-")[0] in scoring.STATUTE_NAME for g in group)
        wanted = [k for k in (kinds or STATUTE_KINDS) if k in STATUTE_KINDS] if statute else (list(kinds) if kinds else None)
        if statute and not wanted:
            return None
        key = (query, tuple(wanted) if wanted else None)
        if key not in self.cache:
            self.cache[key] = self.index.search(query, k=mc.DEPTH, kinds=wanted or None)
        return next((i for i, h in enumerate(self.cache[key], 1) if any(scoring.delivered(g, [mc.as_evidence(h)], self.rules) for g in group)), None)

    def best(self, queries: list[tuple[str, tuple | None]], group: list[str]) -> int | None:
        found = [r for q, k in queries if (r := self.rank(q, k, group)) is not None]
        return min(found) if found else None


def main() -> None:
    settings = CoreSettings()
    index = open_index(settings)
    rules = vc.goldset.load_rules(GOLD)
    ranker = Ranker(index, rules)
    reference = {item: [(q, None) for q in yaml.safe_load((GOLD / item / "retrieval_queries.yaml").read_text(encoding="utf-8"))["queries"]] for item in ("R01", "R02", "R03", "R04")}
    manager = RunManager(settings, recover=False)
    issue_rows, groups, pairs, replay = [], [], [], Counter()
    try:
        for label in vc.LABELS:
            for line in (RUNS / f"{label}.jsonl").read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                record = {**json.loads(line), "label": label}
                item, variant, kind = record["item"].partition("/")[2], record.get("variant"), "variant" if record.get("variant") else "base"
                gold = vc.gold_of(item, variant)
                case = manager.get(record["case"])
                state = manager.state(case)
                run = scoring.Run.from_case(case.dir, state)
                if variant:
                    run = vc.replace(run, judged_issues=scoring._json(case.dir / vc.JUDGE_29))
                corpus = scoring.Corpus.from_store(settings.data_dir / "corpus", _corpus_of(settings, record.get("profile"), record.get("overrides") or {}))
                report = scoring.score(gold, run, corpus)
                judged = run.judged_issues or {}
                verdict = judged.get("issues") or {}
                attempts = judged.get("attempts") or []
                calls = mc.calls_of(record["case"])
                logged = mc.logged_ids(record["case"])
                same = True
                for (qs, kinds), got in zip(calls, logged):
                    again = {mc.as_evidence(h)["id"] for h in index.search_many(qs, kinds=kinds)}
                    same &= again == got
                replay["same" if same else "different"] += 1
                queries = list(dict.fromkeys((q, tuple(k) if k else None) for qs, k in calls for q in qs))
                kinds_of = {q: k for q, k in queries}
                base = dict(label=label, item=item, variant=variant, kind=kind, case=record["case"])
                # 1. every expected issue
                for issue in vc.expected(gold):
                    v = verdict.get(str(issue["id"])) or {}
                    issue_rows.append({**base, "issue": issue["id"], "deciding": vc.deciding_any(gold, issue), "raised": bool(v.get("raised")), "searched": bool(v.get("searched")),
                                       "searchedReadings": [bool(((a.get("issues") or {}).get(str(issue["id"])) or {}).get("searched")) for a in attempts]})  # fmt: skip
                # 2 · 4. every required group not delivered
                for row in (report.get("sources") or {}).get("rows") or []:
                    if row.get("cited") or row.get("delivered"):
                        continue
                    group, belongs = row["needed"], row.get("issues") or []
                    aimed = [(q, kinds_of.get(q)) for i in belongs if (verdict.get(i) or {}).get("searched") for q in judge_queries(verdict[i])]
                    entry = {**base, "group": group, "issues": belongs, "cause": (row.get("cause") or "")[:1], "collected": row.get("collected"), "indexed": row.get("indexed"),
                             "aimedQueries": [q for q, _ in aimed], "aimedBest": ranker.best(aimed, group), "anyBest": ranker.best(queries, group),
                             "referenceBest": ranker.best(reference[item], group), "replaySame": same,
                             "judgeWhy": {i: (verdict.get(i) or {}).get("why") for i in belongs},
                             "searchedReadings": {i: [bool(((a.get("issues") or {}).get(i) or {}).get("searched")) for a in attempts] for i in belongs},
                             "queries": [q for q, _ in queries]}  # fmt: skip
                    pool = mc.POOL
                    if entry["cause"] == "②":
                        if row.get("collected") is False or row.get("indexed") is False:
                            entry["class"] = "corpus or index"
                        elif not same:
                            entry["class"] = "unconfirmed (replay differs)"
                        elif entry["aimedBest"] is not None and entry["aimedBest"] <= pool:
                            entry["class"] = "result composition"
                        elif entry["referenceBest"] is not None and entry["referenceBest"] <= pool:
                            entry["class"] = "query wording"
                        else:
                            entry["class"] = "retriever (no aimed or reference query within the pool)"
                    elif entry["cause"] == "①":
                        entry["class"] = "a query of the run reaches the pool" if entry["anyBest"] is not None and entry["anyBest"] <= pool else "no query of the run reaches the pool"
                    groups.append(entry)
                # 5. wrong pairs
                for p in vc.chain(gold, run, report, verdict, case.dir, item, variant):
                    if p["wrong"]:
                        mine = [r for r in (report.get("sources") or {}).get("rows") or [] if set(r.get("issues") or []) & set(p["issues"])]
                        pairs.append({**base, "target": p["target"], "steps": p["steps"], "issues": p["issues"],
                                      "groups": [{"group": r["needed"], "issues": r.get("issues"), "delivered": r.get("delivered"), "cited": r.get("cited"), "cause": (r.get("cause") or "")[:1]} for r in mine]})  # fmt: skip
    finally:
        manager.close()

    def crosstab(rows):
        c = Counter((r["raised"], r["searched"]) for r in rows)
        return {"issues": len(rows), "raised": sum(r["raised"] for r in rows), "searched": sum(r["searched"] for r in rows),
                "raised·searched": c[(True, True)], "raised·notSearched": c[(True, False)], "notRaised·searched": c[(False, True)], "neither": c[(False, False)],
                "searchedSplit": sum(1 for r in rows if r["searchedReadings"] and len(set(r["searchedReadings"])) > 1)}  # fmt: skip

    summary: dict = {"replay": dict(replay), "pool": mc.POOL, "depth": mc.DEPTH, "index": index.fingerprint}
    for label in vc.LABELS:
        for kind in ("base", "variant"):
            mine = [r for r in issue_rows if r["label"] == label and r["kind"] == kind]
            g = [x for x in groups if x["label"] == label and x["kind"] == kind]
            summary[f"{label}.{kind}"] = {
                "issues": crosstab(mine),
                "first": dict(Counter(x["class"] for x in g if x["cause"] == "①")),
                "second": dict(Counter(x["class"] for x in g if x["cause"] == "②")),
            }
    per_issue = defaultdict(dict)
    for r in issue_rows:
        key = f"{r['item']}@{r['variant'] or '-'} {r['issue']}"
        slot = per_issue[key].setdefault(r["label"], {"runs": 0, "raised": 0, "searched": 0})
        slot["runs"] += 1
        slot["raised"] += r["raised"]
        slot["searched"] += r["searched"]
    first_gap = defaultdict(Counter)
    for x in groups:
        if x["cause"] == "①":
            first_gap[f"{x['item']}@{x['variant'] or '-'} {'/'.join(x['group'])}"][x["label"]] += 1
    out = {"summary": summary, "perIssue": per_issue, "firstByGroup": {k: dict(v) for k, v in first_gap.items()}, "groups": groups, "wrongPairs": pairs, "issueRows": issue_rows}
    # other labels (design 38: the m3 arms) write their own file; the default output stays as it was
    target = OUT / ("retrieval-attribution.json" if vc.LABELS == vc.DEFAULT_LABELS else f"retrieval-attribution.{'+'.join(vc.LABELS)}.json")
    target.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print("→", target)


if __name__ == "__main__":
    main()
