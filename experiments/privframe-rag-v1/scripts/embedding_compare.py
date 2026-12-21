"""Design 33 (free apart from the query embeddings of the API models): the analyst's own searches, replayed against
one index per embedding model. Every index has the same chunker (structured) and corpus (service-v1); only the
embedding differs. Build each one first with `privframe-corpus index --set rag.embedding=<id>`; this script never
builds one.

For the 48 runs of single-intake and single-r5n (base and variants; answers via variant_chain.gold_of, required
authority groups as the scorer counts them, scoring.required_with_issues) and for each search setting
  system          hybrid-rrf + KURE-Reranker-nano (what the runs used)
  dense           dense only + KURE-Reranker-nano
  dense-norerank  dense only, no reranker (the embedding alone)
it counts, per group:
  (i)   delivered  every executed search_law call of the run sent again (same queries and kinds; refused calls,
                   tool.result ok=False, are skipped as retrieval_attribution notes for d7b6) with Index.search_many:
                   the group is delivered when the replayed results hold one of its members (scoring.delivered);
  (ii)  pool       some query of the run ranks the group within the top POOL (20) of the ranking the tool draws it
                   from (retrieval_attribution.Ranker: statutes in the statute-only search, the rest in the main one);
  (iii) refPool    the same for the item's fixed reference queries (retrieval_queries.yaml), and refTop8: one of them
                   delivers it in the top 8 of a one-query search (as privframe-eval retrieval counts recall@8).
`logged` is (i) for the results the runs actually received (read from events.jsonl); the KURE-v1 system replay must
reproduce it (design 30 §30.7.0 found 47 of 48 runs identical).

Each index embeds the same query strings with its own model and that model's own query prefix or instruction (the
candidate's options); the vector store compares unit vectors by cosine distance (ChromaStore, hnsw space cosine).
Reranker scores are kept per (query, passage) pair across searches, settings and indexes (CachedReranker;
--exact-rerank scores every batch afresh).

Usage (from repository root):
  uv run --no-sync --group models python experiments/privframe-rag-v1/scripts/embedding_compare.py [--embedding ID ...] [--setting NAME ...]
→ analysis/embedding-compare.json"""
from __future__ import annotations

import argparse
import gc
import json
import re
import sys
import time
from collections import Counter

import miss_causes as mc
import variant_chain as vc
import yaml
from retrieval_attribution import Ranker

from privframe.core.rag.chunking import parse_evidence_id
from privframe.core.rag.retrieval import EMBEDDERS, RERANKERS, Index, fingerprint, listed_documents
from privframe.core.infra.settings import CoreSettings
from privframe.harness.corpus import open_store, spec_for
from privframe.service import goldset, scoring

from paths import GOLD, OUT, RUNS

LABELS = ("single-intake", "single-r5n")
EMBEDDINGS = ("kure-v1", "kure-v3", "eve-embed-legal-1.1", "qwen3-embedding-8b-api", "openai-3-large")
BASELINE = "kure-v1"
SETTINGS = {
    "system": {"rag.retrieval": "hybrid-rrf", "rag.reranker": "kure-reranker-nano"},
    "dense": {"rag.retrieval": "dense", "rag.reranker": "kure-reranker-nano"},
    "dense-norerank": {"rag.retrieval": "dense", "rag.reranker": "none"},
}
KINDS = ("statute", "guideline", "decision", "precedent")
MEASURES = ("delivered", "pool", "refPool", "refTop8")


def kind_of(group: list[str]) -> str:
    prefixes = {g.partition("-")[0] for g in group}
    if prefixes & set(scoring.STATUTE_NAME):
        return "statute"
    if prefixes & {"GUIDE", "STD"}:  # the commission's guides and the standard guideline (표준 개인정보 보호지침)
        return "guideline"
    if "PREC" in prefixes:
        return "precedent"
    return "decision"  # PPC and other decisions (none is required in this set)


class CachedQueries:
    """The candidate's embedder, built on first use; each query string is embedded once per model (the three
    settings of one embedding search the same strings). Documents are never embedded here."""

    def __init__(self, spec):
        self.spec, self.inner, self.cache = spec, None, {}

    def embed_query(self, text: str) -> list[float]:
        if text not in self.cache:
            if self.inner is None:
                self.inner = EMBEDDERS[self.spec.embedding_adapter](self.spec.embedding_ref, CoreSettings().torch_device, dict(self.spec.embedding_options))
            self.cache[text] = self.inner.embed_query(text)
        return self.cache[text]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise RuntimeError("embedding_compare only opens indexes that are already built")

    @property
    def usage(self) -> dict | None:
        return getattr(self.inner, "usage", None)


class CachedReranker:
    """The reranker with each (query, passage) score kept. A pair recurs across the searches of one setting (the
    tool's top-20 search, the statute search, the deeper ranking), across settings and across indexes (the chunks
    are the same), and scoring is the slow part (about 2 s for 20 pairs on this machine). A pair first scored in
    another batch can differ from its in-batch score by float rounding only."""

    def __init__(self, inner):
        self.inner, self.scores = inner, {}

    def score(self, query: str, texts: list[str]) -> list[float]:
        missing = [t for t in dict.fromkeys(texts) if (query, t) not in self.scores]
        if missing:
            for text, value in zip(missing, self.inner.score(query, missing)):
                self.scores[(query, text)] = value
        return [self.scores[(query, t)] for t in texts]


def open_existing(settings, store, embedding: str, setting: str, embedder: CachedQueries | None, rerankers: dict, exact: bool = False) -> tuple[Index, CachedQueries]:
    spec, _, _ = spec_for(settings, None, {"rag.embedding": embedding, **SETTINGS[setting]})
    documents, chosen = listed_documents(store, spec)
    digest = fingerprint(documents, spec, chosen)
    if not (store.index_dir / digest / "meta.json").exists():
        sys.exit(f"{embedding}: 색인 {digest}이(가) 없습니다. 먼저 privframe-corpus index --set rag.embedding={embedding}")
    embedder = embedder or CachedQueries(spec)
    index = Index(store.index_dir / digest, spec, device=settings.torch_device, embedder=embedder)
    key = f"{spec.reranker_adapter}:{spec.reranker_ref}"
    if spec.reranker_adapter in RERANKERS and key not in rerankers:
        model = RERANKERS[spec.reranker_adapter](spec.reranker_ref, settings.torch_device)
        rerankers[key] = model if exact else CachedReranker(model)
    index._rerankers = rerankers  # one KURE-Reranker-nano for every index
    memo: dict = {}
    search = index.search

    def remembered(query, *, k=None, kinds=None, max_authority=None, mode=None, rerank=True):
        key = (query, k, tuple(kinds) if kinds else None, max_authority, mode, rerank)
        if key not in memo:
            memo[key] = search(query, k=k, kinds=kinds, max_authority=max_authority, mode=mode, rerank=rerank)
        return memo[key]

    index.search = remembered  # search_many and Ranker call it per query; the same (query, kinds) recurs across runs
    return index, embedder


def executed_calls(case: str) -> tuple[list[tuple[list[str], list[str] | None, set[str]]], int]:
    """The run's search_law calls that ran: (queries, kinds, evidence ids of the logged result), and how many were
    refused (a call whose result is ok=False never searched)."""
    events = mc.events(case)
    ids = [e.get("call") for e in events if e["kind"] == "tool.call" and e.get("tool") == "search_law"]
    results = {e.get("call"): e for e in events if e["kind"] == "tool.result" and e.get("tool") == "search_law"}
    out, refused = [], 0
    for (queries, kinds), call in zip(mc.calls_of(case), ids):
        result = results.get(call)
        if result is None or str(result.get("ok")) == "False":
            refused += 1
            continue
        out.append((queries, kinds, set(re.findall(r"^\[([^\]\s]+#[^\]]+)\]", result.get("text") or "", re.M))))
    return out, refused


def logged_evidence(index: Index, ids: set[str]) -> tuple[list[dict], list[str]]:
    """The logged evidence ids as evidence records (every index has the same chunks: same chunker and corpus)."""
    out, missing = [], []
    for ref in sorted(ids):
        doc_id, unit_id, at = parse_evidence_id(ref)
        chunk = index.chunk_at(doc_id, unit_id, at) if unit_id else None
        if chunk is None:
            missing.append(ref)
        else:
            out.append(mc.as_evidence(index.evidence(chunk)))
    return out, missing


def load_runs() -> list[dict]:
    rules = goldset.load_rules(GOLD)
    corpus = None
    runs = []
    for label in LABELS:
        for line in (RUNS / f"{label}.jsonl").read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            record = json.loads(line)
            item, variant = record["item"].partition("/")[2], record.get("variant")
            if corpus is None:
                corpus = scoring.Corpus.from_store(CoreSettings().data_dir / "corpus", (record.get("overrides") or {}).get("rag.corpus"))
            gold = vc.gold_of(item, variant)
            calls, refused = executed_calls(record["case"])
            groups = [{"group": group, "issues": issues, "kind": kind_of(group), "inIndex": any(scoring.in_index(g, corpus, rules) for g in group)}
                      for group, issues in scoring.required_with_issues(gold)]  # fmt: skip
            runs.append({"label": label, "item": item, "variant": variant, "scope": "variant" if variant else "base", "case": record["case"], "calls": calls, "refused": refused, "groups": groups})
    return runs


def measure(index: Index, runs: list[dict], rules: dict, reference: dict, check_log: bool) -> tuple[list[dict], dict]:
    ranker = Ranker(index, rules)
    rows, replay = [], {"runsSame": 0, "runsDifferent": [], "callsSame": 0, "callsDifferent": 0, "groupsSameAsLogged": 0, "groupsDifferent": []}
    for run in runs:
        replayed, same_calls = [], True
        for queries, kinds, logged in run["calls"]:
            hits = index.search_many(queries, kinds=kinds)
            evidence = [mc.as_evidence(h) for h in hits]
            replayed += evidence
            if check_log:
                same = {e["id"] for e in evidence} == logged
                replay["callsSame" if same else "callsDifferent"] += 1
                same_calls &= same
        queries = list(dict.fromkeys((q, tuple(k) if k else None) for qs, k, _ in run["calls"] for q in qs))
        refs = [(q, None) for q in reference[run["item"]]]
        top8 = [[mc.as_evidence(h) for h in index.search_many([q], k=8)] for q, _ in refs]
        if check_log:
            if same_calls:
                replay["runsSame"] += 1
            else:
                replay["runsDifferent"].append(f"{run['label']} {run['item']}@{run['variant'] or '-'} {run['case']}")
            run["loggedEvidence"], missing = logged_evidence(index, set().union(*[c[2] for c in run["calls"]]) if run["calls"] else set())
            run["loggedMissing"] = missing
        for g in run["groups"]:
            any_best, ref_best = ranker.best(queries, g["group"]), ranker.best(refs, g["group"])
            row = {"label": run["label"], "item": run["item"], "variant": run["variant"], "scope": run["scope"], "case": run["case"], "group": g["group"], "kind": g["kind"], "inIndex": g["inIndex"],
                   "delivered": any(scoring.delivered(m, replayed, rules) for m in g["group"]),
                   "pool": any_best is not None and any_best <= mc.POOL, "anyBest": any_best,
                   "refPool": ref_best is not None and ref_best <= mc.POOL, "refBest": ref_best,
                   "refTop8": any(any(scoring.delivered(m, hits, rules) for m in g["group"]) for hits in top8)}  # fmt: skip
            if check_log:
                row["logged"] = any(scoring.delivered(m, run["loggedEvidence"], rules) for m in g["group"])
                if row["logged"] == row["delivered"]:
                    replay["groupsSameAsLogged"] += 1
                else:
                    replay["groupsDifferent"].append({k: row[k] for k in ("label", "item", "variant", "case", "group", "logged", "delivered")})
            rows.append(row)
    return rows, replay


def tally(rows: list[dict], measures=MEASURES) -> dict:
    out = {}
    for scope in ("all", "base", "variant"):
        for kind in ("all", *KINDS):
            mine = [r for r in rows if (scope == "all" or r["scope"] == scope) and (kind == "all" or r["kind"] == kind)]
            out[f"{scope}.{kind}"] = {"groups": len(mine), "inIndex": sum(r["inIndex"] for r in mine), **{m: sum(1 for r in mine if r.get(m)) for m in measures}}
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--embedding", nargs="*", default=list(EMBEDDINGS))
    parser.add_argument("--setting", nargs="*", default=list(SETTINGS))
    parser.add_argument("--exact-rerank", action="store_true", help="score every reranker batch afresh (no pair cache)")
    parser.add_argument("--output", default="embedding-compare.json")
    args = parser.parse_args()
    settings = CoreSettings()
    store = open_store(settings)
    rules = goldset.load_rules(GOLD)
    reference = {item: [str(q) for q in yaml.safe_load((GOLD / item / "retrieval_queries.yaml").read_text(encoding="utf-8"))["queries"]] for item in ("R01", "R02", "R03", "R04")}
    runs = load_runs()
    rerankers: dict = {}
    results: dict = {}
    replay_check = None
    logged_rows = None
    for embedding in args.embedding:
        embedder = None
        for setting in args.setting:
            started = time.perf_counter()
            index, embedder = open_existing(settings, store, embedding, setting, embedder, rerankers, args.exact_rerank)
            check = embedding == BASELINE and setting == "system"
            rows, replay = measure(index, runs, rules, reference, check)
            if check:
                replay_check = {**replay, "index": index.fingerprint}
                logged_rows = [{**r, "delivered": r["logged"]} for r in rows]
            results[f"{embedding}.{setting}"] = {"embedding": embedding, "setting": setting, "index": index.fingerprint, "dimensions": index.meta.get("dimensions"),
                                                 "mode": index.spec.mode, "reranker": index.spec.reranker_ref if index.spec.reranker_adapter != "none" else None,
                                                 "seconds": round(time.perf_counter() - started, 1), "tally": tally(rows), "rows": rows}  # fmt: skip
            print(f"{embedding:<24} {setting:<15} {index.fingerprint} · {results[f'{embedding}.{setting}']['seconds']}s", file=sys.stderr)
        usage = embedder.usage if embedder is not None else None
        for setting in args.setting:
            results[f"{embedding}.{setting}"]["queryEmbedding"] = {"strings": len(embedder.cache) if embedder else 0, **(usage or {})}
        del embedder, index
        gc.collect()
        try:
            import torch

            if torch.backends.mps.is_available():
                torch.mps.empty_cache()
        except ImportError:
            pass

    # what each embedding gains and loses against KURE-v1 in the same setting (by group of a run)
    for key, result in results.items():
        base = results.get(f"{BASELINE}.{result['setting']}")
        if base is None or result["embedding"] == BASELINE:
            continue
        pairs = list(zip(base["rows"], result["rows"]))
        assert all((a["case"], a["group"]) == (b["case"], b["group"]) for a, b in pairs)
        result["againstBaseline"] = {m: {"gained": sum(1 for a, b in pairs if b[m] and not a[m]), "lost": sum(1 for a, b in pairs if a[m] and not b[m]),
                                         "gainedGroups": dict(Counter(f"{b['item']}@{b['variant'] or '-'} {'/'.join(b['group'])}" for a, b in pairs if b[m] and not a[m])),
                                         "lostGroups": dict(Counter(f"{b['item']}@{b['variant'] or '-'} {'/'.join(b['group'])}" for a, b in pairs if a[m] and not b[m]))}
                                     for m in MEASURES}  # fmt: skip

    out = {
        "labels": list(LABELS), "runs": len(runs), "calls": sum(len(r["calls"]) for r in runs), "refusedCalls": sum(r["refused"] for r in runs),
        "groups": sum(len(r["groups"]) for r in runs), "pool": mc.POOL, "depth": mc.DEPTH, "settings": SETTINGS, "rerankScores": "exact" if args.exact_rerank else "pair cache",
        "replayCheck": replay_check, "logged": tally(logged_rows, ("delivered",)) if logged_rows else None,
        "loggedMissing": sorted({m for r in runs for m in r.get("loggedMissing") or []}),
        "results": results,
    }  # fmt: skip
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / args.output
    target.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")

    print(f"runs {out['runs']} · calls {out['calls']} (refused {out['refusedCalls']}) · required groups {out['groups']} · pool {mc.POOL}")
    if replay_check:
        print(f"KURE-v1 system replay vs log: runs same {replay_check['runsSame']}/{out['runs']} · calls same {replay_check['callsSame']}/{replay_check['callsSame'] + replay_check['callsDifferent']} · groups same {replay_check['groupsSameAsLogged']}/{out['groups']}")
        for line in replay_check["runsDifferent"]:
            print("   differs:", line)
    if logged_rows:
        t = out["logged"]
        print(f"logged deliveries: all {t['all.all']['delivered']}/{t['all.all']['groups']} · base {t['base.all']['delivered']}/{t['base.all']['groups']} · variant {t['variant.all']['delivered']}/{t['variant.all']['groups']}")
    header = f"{'embedding':<24} {'setting':<15} " + " ".join(f"{m + '.' + s:>16}" for m in MEASURES for s in ("base", "variant"))
    print(header)
    for key, result in results.items():
        t = result["tally"]
        print(f"{result['embedding']:<24} {result['setting']:<15} " + " ".join(f"{t[s + '.all'][m]:>9}/{t[s + '.all']['groups']:<6}" for m in MEASURES for s in ("base", "variant")))
    print("by kind (all runs): delivered · pool · refPool")
    for key, result in results.items():
        t = result["tally"]
        print(f"{result['embedding']:<24} {result['setting']:<15} " + "  ".join(f"{k} {t['all.' + k]['delivered']}·{t['all.' + k]['pool']}·{t['all.' + k]['refPool']}/{t['all.' + k]['groups']}" for k in KINDS if t["all." + k]["groups"]))
    print("→", target)


if __name__ == "__main__":
    main()
