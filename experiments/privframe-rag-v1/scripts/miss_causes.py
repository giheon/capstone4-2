"""Why a required authority did not reach the citation (design 21 §12.9). Free: the local index only, no model call.

For every required authority of every run that has the required-source table (the base items; the scorer does not
build that table for variants), from the run's score.json:
  cited                    -> 인용
  delivered, not cited     -> ③ 전달됐지만 인용하지 않음
  not delivered            -> look at the queries the run itself sent to search_law:
    no query names the issue (ISSUE words)                                    -> ① 그 쟁점을 찾지 않음
    a query names it and the authority is within POOL of that query's ranking -> ② 찾았지만 결과 구성에서 잘림
    a query names it but the authority is not within POOL                     -> ②' 찾았지만 검색기가 못 찾음
The ranking is the one the tool draws from: a statute competes in the statute-only search (search_many's statute
places), anything else in the main search; a call's `kinds` filter is applied as search_many applies it. The ISSUE
words come from the issue notes in evalsets/privframe-rag-v1/<item>/gold_legal.yaml. Ranks alone cannot tell ① from
②: there are few statutes, so even a query on another issue puts an article 4th–9th among them.

Each logged search_law call is replayed with Index.search_many and compared with the evidence ids in its logged
result, to check that the index and settings are the ones the run used.

    uv run --no-sync --group models python experiments/privframe-rag-v1/scripts/miss_causes.py [condition]
writes ../miss-causes.<condition>.json beside the runs folder."""
from __future__ import annotations

import json
import re
import sys
from collections import Counter

from privframe.core.analyst import knowledge
from privframe.core.rag.retrieval import RERANK_POOL, STATUTE_KINDS
from privframe.core.infra.settings import CoreSettings
from privframe.harness.corpus import open_index
from privframe.service import goldset, scoring

from paths import DATA, EVAL, GOLD  # noqa: E402

SET = GOLD
CONDITION = sys.argv[1] if len(sys.argv) > 1 else "single-intake"
DEPTH, POOL = 50, RERANK_POOL  # POOL: how deep the tool looks into one query's ranking (20)
ISSUE = {
    "PIPA-25의2-1": ["이동형", "기기", "휴대", "스마트폰", "영상정보처리기기", "안내문"],  # L09 업무 목적 이동형 기기 촬영
    "PIPA-22-1": ["동의를 받는 방법", "동의 방법", "동의의 방법", "동의 요건", "명시적", "묵시", "의사 표시", "의사표시", "안내문"],  # L05 동의를 받는 방법
    "PIPA-17-1": ["제공", "공개", "게시", "공표", "SNS", "인스타"],  # L03 공개 게시 = 제공 · 공개
    "PREC-2010다103185": ["초상권", "공표", "동의 범위"],  # L11 촬영 동의 범위를 넘는 공표
    "PIPA-35-1": ["열람"], "PIPA-35-4": ["열람"],  # L06 · L07 본인 영상의 열람
    "PIPA-28의2-1": ["가명", "연구", "과학적"],  # L12 연구 목적 가명정보 처리
}


def as_evidence(hit) -> dict:
    """A search hit as the analyst's evidence record (the same conversion as the search_law tool)."""
    return knowledge.make_evidence(hit.doc_id, hit.unit_id, hit.citation, hit.label, hit.kind, hit.authority, hit.text, ref=hit.evidence_id or None, at=hit.start, path=hit.path)


def events(case: str) -> list[dict]:
    return [json.loads(line) for line in open(DATA / "cases" / case / "events.jsonl")]


def calls_of(case: str) -> list[tuple[list[str], list[str] | None]]:
    """The run's search_law calls: (queries, kinds filter)."""
    out = []
    for e in events(case):
        if e["kind"] == "tool.call" and e.get("tool") == "search_law":
            a = e.get("args") or e.get("input") or {}
            a = json.loads(a) if isinstance(a, str) else a
            given = a.get("queries") or [a.get("query")]
            given = [given] if isinstance(given, str) else given  # one string is one query, not one per character (design 27 §27.11)
            kinds = a.get("kinds") or None
            out.append(([q for q in given if q], [kinds] if isinstance(kinds, str) else kinds))
    return out


def logged_ids(case: str) -> list[set[str]]:
    """Evidence ids each search_law call returned, read from its logged result."""
    return [set(re.findall(r"^\[([^\]\s]+#[^\]]+)\]", e.get("text") or "", re.M)) for e in events(case) if e["kind"] == "tool.result" and e.get("tool") == "search_law"]


def ranks(index, queries: list[tuple[str, tuple | None]], group: list[str], rules: dict) -> dict:
    """Rank of the authority for each (query, kinds) the run sent, in the ranking the tool draws it from (None: not
    within DEPTH, or filtered out by the call's kinds)."""
    statute = any(g.partition("-")[0] in scoring.STATUTE_NAME for g in group)
    out = {}
    for q, kinds in queries:
        wanted = [k for k in (kinds or STATUTE_KINDS) if k in STATUTE_KINDS] if statute else (list(kinds) if kinds else None)
        if statute and not wanted:
            out[(q, kinds)] = None
            continue
        hits = index.search(q, k=DEPTH, kinds=wanted or None)
        out[(q, kinds)] = next((i for i, h in enumerate(hits, 1) if any(scoring.delivered(g, [as_evidence(h)], rules) for g in group)), None)
    return out


def label(query: tuple[str, tuple | None]) -> str:
    q, kinds = query
    return q + (f" [{','.join(kinds)}]" if kinds else "")


def main() -> None:
    index = open_index(CoreSettings())
    rules = goldset.load_rules(SET)
    runs = [json.loads(line) for line in open(EVAL / "runs" / f"{CONDITION}.jsonl")]
    rows, replay = [], Counter()
    for r in runs:
        case, item = r["case"], r["item"].split("/")[-1]
        calls = calls_of(case)
        for (qs, kinds), got in zip(calls, logged_ids(case)):
            again = {as_evidence(h)["id"] for h in index.search_many(qs, kinds=kinds)}
            replay["same" if again == got else "different"] += 1
            if again != got:
                print(f"replay differs: {item}{'@' + r['variant'] if r.get('variant') else ''} {case}", file=sys.stderr)
        sources = json.loads((DATA / "cases" / case / "score.json").read_text()).get("sources") or {}
        queries = list(dict.fromkeys((q, tuple(kinds) if kinds else None) for qs, kinds in calls for q in qs))
        for row in sources.get("rows", []):
            group, per, naming = row["needed"], {}, []
            if row.get("cited"):
                cause = "인용"
            elif row.get("delivered"):
                cause = "③ 전달됐지만 인용하지 않음"
            else:
                per = ranks(index, queries, group, rules)
                words = [w for g in group for w in ISSUE.get(g, [])]
                naming = [q for q in queries if any(w in q[0] for w in words)]
                found = [per[q] for q in naming if per[q] is not None and per[q] <= POOL]
                cause = "① 그 쟁점을 찾지 않음" if not naming else "② 찾았지만 결과 구성에서 잘림" if found else "②' 찾았지만 검색기가 못 찾음"
            rows.append({"item": item, "variant": r.get("variant"), "case": case, "needed": group, "kind": row.get("kind"), "cause": cause,
                         "ranks": {label(q): v for q, v in per.items()}, "naming": [label(q) for q in naming], "calls": len(calls), "queries": len(queries)})
    out = EVAL / f"miss-causes.{CONDITION}.json"
    out.write_text(json.dumps({"condition": CONDITION, "index": index.fingerprint, "depth": DEPTH, "pool": POOL, "issueWords": ISSUE,
                               "replay": dict(replay), "counts": dict(Counter(x["cause"] for x in rows)), "rows": rows}, ensure_ascii=False, indent=1))
    print(f"index {index.fingerprint} · replayed calls {dict(replay)} · {len(rows)} required authorities · {dict(Counter(x['cause'] for x in rows))}")
    for x in rows:
        if x["cause"][0] in "①②":
            named = {q: x["ranks"][q] for q in x["naming"]}
            print(f"  {x['item']} {x['case']} {x['needed'][0]}: {x['cause']} · named by {named or '-'}")
    print(f"→ {out}")


if __name__ == "__main__":
    main()
