"""Corpus commands: collect documents, normalize them, build an index and search it.

    uv run privframe-corpus fetch configs/corpus/smoke.yaml    # collect the documents a list names
    uv run privframe-corpus parse                               # raw → normalized units
    uv run privframe-corpus index [--profile baseline-v2]       # embed and index with the profile's rag.* parts
    uv run privframe-corpus search "촬영 동의와 공표" [-k 5] [--kind prec] [--mode bm25] [--no-rerank]
    uv run privframe-corpus show pipa 제25조의2                  # original text of a document or one unit
    uv run privframe-corpus status

The tools do not know which documents belong in the corpus: that is the list file's job (configs/corpus/*.yaml).
Storage and index layout: privframe.core.corpus. Index and search parts: privframe.core.retrieval.
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

from privframe.core.infra.pipeline import load_catalog, load_profile, resolve, service_profiles
from privframe.core.rag.corpus import CorpusStore
from privframe.core.rag.lawgokr import LawGoKr
from privframe.core.rag.parsers import parse_all
from privframe.core.rag.retrieval import Index, RetrievalError, RetrievalSpec, build_index, get_document
from privframe.core.rag.selection import Halted, Rules, Selection, llm_grader, publish, report
from privframe.core.rag.sources import FetchContext, Outcome, fetch_all, http_client
from privframe.core.infra.settings import ROOT, CoreSettings, secret


def open_store(settings: CoreSettings) -> CorpusStore:
    return CorpusStore(settings.data_dir / "corpus")


def load_list(path: Path) -> tuple[list[dict[str, Any]], bool | None]:
    """The documents of a list file, and what the list says about indexing its new documents (`defaults.index`)."""
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    entries = data.get("documents")
    if not isinstance(entries, list):
        raise SystemExit(f"{path}: 최상위에 documents 목록이 있어야 합니다")
    return entries, (data.get("defaults") or {}).get("index")


def fetch(settings: CoreSettings, list_file: Path) -> list[Outcome]:
    oc = secret(settings.law_oc)
    entries, default_index = load_list(list_file)
    with http_client() as http:
        ctx = FetchContext(root=ROOT, http=http, law=LawGoKr(oc, client=http) if oc else None)
        return fetch_all(entries, open_store(settings), ctx, default_index)


def select(settings: CoreSettings, rules_file: Path, version: str, *, until: str | None = None, directory: Path | None = None, cost_cap: float | None = None) -> tuple[Selection, Path | None]:
    """Run the selection (M4-1) with the models the rules name. The run folder is named by version and rules,
    so a changed rules file starts a new run; grades and originals are reused across runs."""
    rules = Rules(rules_file)
    base = settings.data_dir / "corpus" / "selection"
    oc = secret(settings.law_oc)
    grading = rules["grading"]
    with http_client() as http:
        law = LawGoKr(oc, client=http) if oc else None
        graders = {role: llm_grader(settings, grading["slot"], grading[role]) for role in ("model", "check_model")}
        selection = Selection(rules, open_store(settings), law, directory or base / f"{version}-{rules.sha[:8]}", version=version, graders=graders, root=ROOT, grade_cache=base / "grades.jsonl", cost_cap=cost_cap)
        selection.run(until=until)
        list_file = publish(selection, ROOT / "configs" / "corpus" / "lists")[0] if until is None else None
    return selection, list_file


def spec_for(settings: CoreSettings, profile_id: str | None, overrides: dict[str, str] | None = None) -> tuple[RetrievalSpec, str, str]:
    """The retrieval settings of a profile (default: the service profile). Returns (spec, profile id, config hash)."""
    profile_id = profile_id or service_profiles(settings.pipeline_dir)["default"]
    resolved = resolve(load_catalog(settings.pipeline_dir), load_profile(settings.pipeline_dir, profile_id), overrides)
    return RetrievalSpec.from_profile(resolved), profile_id, resolved.config_hash


def open_index(settings: CoreSettings, profile_id: str | None = None, overrides: dict[str, str] | None = None) -> Index:
    spec, _, _ = spec_for(settings, profile_id, overrides)
    return build_index(open_store(settings), spec, device=settings.torch_device)


def located_quotes(state_file: Path, doc_ids: set[str]) -> list[dict[str, Any]]:
    """The sentences the selection run quoted from the listed documents and found in their text: one per
    (document, unit, position). They are where the documents answer the selection questions, so a chunker should
    keep each whole and a search for one should find its chunk."""
    state = json.loads(state_file.read_text(encoding="utf-8"))
    seen: dict[tuple[str, str, int], dict[str, Any]] = {}
    for candidate in (state.get("candidates") or {}).values():
        doc_id = candidate.get("doc_id")
        if doc_id not in doc_ids:
            continue
        for answer in ((candidate.get("final") or candidate.get("grade") or {}).get("answers") or []):
            where = answer.get("located")
            if where and answer.get("quote"):
                seen.setdefault((doc_id, where["unit"], int(where["at"])), {"doc_id": doc_id, "unit": where["unit"], "at": int(where["at"]), "length": int(where["length"]), "quote": answer["quote"], "question": answer.get("question")})
    return list(seen.values())


def check_chunkers(settings: CoreSettings, profile_id: str | None, overrides: dict[str, str], chunkers: list[str], state_file: Path, search: bool, sample: int | None = None) -> dict[str, Any]:
    """The free checks of an evidence structure (design 21 §3.6): how each chunker cuts the listed documents,
    whether the quoted sentences stay whole, and (with `search`) whether a search for a sentence finds its chunk."""
    from statistics import median

    from privframe.core.rag.chunking import CHUNKERS
    from privframe.core.rag.retrieval import listed_documents

    store = open_store(settings)
    spec, _, _ = spec_for(settings, profile_id, overrides)
    documents, chosen = listed_documents(store, spec)
    quotes = located_quotes(state_file, {d.record.doc_id for d in documents})
    out: dict[str, Any] = {"list": chosen.id, "documents": len(documents), "quotes": len(quotes), "chunkers": {}}
    for name in chunkers:
        chunks = [c for d in documents for c in CHUNKERS[name](d)]
        by_kind: dict[str, list[int]] = {}
        spans: dict[tuple[str, str], list[tuple[int, int]]] = {}
        for c in chunks:
            by_kind.setdefault(c.kind, []).append(len(c.text))
            spans.setdefault((c.doc_id, c.unit_id), []).append((c.start, c.end))
            for unit_id, a, b in c.more:
                spans.setdefault((c.doc_id, unit_id), []).append((a, b))
        whole = sum(1 for q in quotes if any(a <= q["at"] and q["at"] + q["length"] <= b for a, b in spans.get((q["doc_id"], q["unit"]), [])))
        unsearched = sum(1 for q in quotes if (q["doc_id"], q["unit"]) not in spans)
        out["chunkers"][name] = {
            "chunks": len(chunks),
            "kinds": {kind: {"chunks": len(v), "median": int(median(v)), "p90": sorted(v)[int(len(v) * 0.9)], "max": max(v)} for kind, v in sorted(by_kind.items())},
            "quotesWhole": whole, "quotesInUnsearchedUnit": unsearched,
        }  # fmt: skip
        if search:
            index = build_index(store, RetrievalSpec(**{**spec.__dict__, "chunking": name}), device=settings.torch_device)
            hit_chunk = hit_doc = 0
            asked = quotes
            if sample and sample < len(quotes):  # the same sentences for every chunker (searching all of them takes most of an hour)
                import random

                asked = random.Random(20261120).sample(sorted(quotes, key=lambda q: (q["doc_id"], q["unit"], q["at"])), sample)
            for q in asked:
                hits = index.search_many([q["quote"]])
                hit_doc += any(h.doc_id == q["doc_id"] for h in hits)
                target = index.chunk_at(q["doc_id"], q["unit"], q["at"])
                hit_chunk += target is not None and any(h.chunk_id == target.chunk_id for h in hits)
            out["chunkers"][name].update({"index": index.fingerprint, "searched": len(asked), "quoteFindsChunk": hit_chunk, "quoteFindsDocument": hit_doc})
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("fetch", help="목록 파일의 문서를 수집")
    p.add_argument("list_file", type=Path)
    p = sub.add_parser("parse", help="원문을 단위로 분할")
    p.add_argument("doc_ids", nargs="*")
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("index", help="프로필의 rag.* 부품으로 색인")
    p.add_argument("--profile")
    p.add_argument("--set", action="append", metavar="부품=후보", help="프로필의 부품을 바꿔 색인한다 (예: rag.chunking=structured)")
    p = sub.add_parser("check", help="근거 구조의 무료 점검: 청커별 조각 통계와 선정 기록의 근거 문장이 조각 하나에 드는지 (설계 21의 3.6절)")
    p.add_argument("--profile")
    p.add_argument("--set", action="append", metavar="부품=후보")
    p.add_argument("--chunker", action="append", help="볼 청커 (여러 번. 없으면 구현된 것 전부)")
    p.add_argument("--state", type=Path, help="선정 실행의 state.json (없으면 가장 최근 것)")
    p.add_argument("--search", action="store_true", help="청커마다 색인을 만들어(없으면) 근거 문장으로 검색해 본다. 로컬 임베딩이라 무료지만 색인마다 몇 분 걸린다")
    p.add_argument("--sample", type=int, help="검색해 볼 근거 문장 수 (고정된 표본. 없으면 전부)")
    p.add_argument("--output", type=Path)
    p = sub.add_parser("search", help="검색")
    p.add_argument("query")
    p.add_argument("--profile")
    p.add_argument("-k", type=int)
    p.add_argument("--kind", action="append")
    p.add_argument("--mode", choices=["hybrid-rrf", "dense", "bm25"])
    p.add_argument("--no-rerank", action="store_true")
    p = sub.add_parser("show", help="문서나 단위의 원문")
    p.add_argument("ref")
    p.add_argument("unit", nargs="?")
    sub.add_parser("status", help="등록부와 색인 현황")
    p = sub.add_parser("select", help="선정 규칙으로 후보를 찾아 원문을 확보하고 채택 목록을 만든다 (M4-1)")
    p.add_argument("rules_file", type=Path)
    p.add_argument("--version", default="v1")
    p.add_argument("--until", choices=Selection.STEPS, help="이 단계까지만 (목록은 만들지 않는다)")
    p.add_argument("--cost-cap", type=float, help="모델 비용 상한(USD). 기본은 규칙 파일의 값. 올려서 같은 실행을 이어 갈 수 있다")
    args = parser.parse_args(argv)
    settings = CoreSettings()
    store = open_store(settings)

    if args.command == "fetch":
        outcomes = fetch(settings, args.list_file)
        for o in outcomes:
            print(f"[{o.status:>11}] {o.entry_id}  {o.detail}")
        return 1 if any(o.status == "failed" for o in outcomes) else 0
    if args.command == "select":
        try:
            selection, list_file = select(settings, args.rules_file, args.version, until=args.until, cost_cap=args.cost_cap)
        except Halted as error:
            print(f"멈춤: {error}\n목록은 만들지 않았습니다. 확보한 원문과 채점은 남아 있으니 같은 명령으로 이어서 하면 됩니다.", file=sys.stderr)
            return 75  # EX_TEMPFAIL: the run is sound and the API has to come back, unlike a failure (1)
        summary = report(selection)
        print(json.dumps({k: summary[k] for k in ("version", "stages", "relations", "changes", "unconfirmed", "grading")}, ensure_ascii=False, indent=1))
        print(f"기록: {selection.dir}" + (f"\n목록: {list_file}" if list_file else ""))
        return 0
    if args.command == "parse":
        results = parse_all(store, args.doc_ids or None, force=args.force)
        for record, status in results:
            print(f"{record.doc_id:<32} {status}")
        return 1 if any(s.startswith("error") for _, s in results) else 0
    try:
        if args.command == "index":
            index = open_index(settings, args.profile, dict(pair.split("=", 1) for pair in args.set or []))
            print(json.dumps({k: v for k, v in index.meta.items() if k != "documents"} | {"documents": len(index.meta["documents"])}, ensure_ascii=False, indent=1))
        elif args.command == "check":
            from privframe.core.rag.chunking import CHUNKERS

            states = sorted((settings.data_dir / "corpus" / "selection").glob("*/state.json"), key=lambda f: f.stat().st_mtime)
            state_file = args.state or (states[-1] if states else None)
            if state_file is None:
                raise RetrievalError("선정 실행의 기록(state.json)이 없습니다.")
            result = check_chunkers(settings, args.profile, dict(pair.split("=", 1) for pair in args.set or []), args.chunker or list(CHUNKERS), state_file, args.search, args.sample)
            if args.output:
                args.output.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"색인 목록 {result['list']} · 문서 {result['documents']}건 · 근거 문장 {result['quotes']}개 ({state_file.parent.name})")
            for name, row in result["chunkers"].items():
                found = f" · 문장으로 검색하면 그 조각이 나옴 {row['quoteFindsChunk']}/{row['searched']} · 그 문서가 나옴 {row['quoteFindsDocument']}/{row['searched']}" if "quoteFindsChunk" in row else ""
                print(f"\n{name}: 조각 {row['chunks']:,}개 · 문장이 조각 하나에 온전히 듦 {row['quotesWhole']}/{result['quotes']} (색인하지 않는 단위에 있는 문장 {row['quotesInUnsearchedUnit']}){found}")
                for kind, k in row["kinds"].items():
                    print(f"    {kind:<10} 조각 {k['chunks']:>5} · 길이 중앙 {k['median']:>5} · 90% {k['p90']:>5} · 최대 {k['max']:>5}")
        elif args.command == "search":
            index = open_index(settings, args.profile)
            for e in index.search(args.query, k=args.k, kinds=args.kind, mode=args.mode, rerank=not args.no_rerank):
                print(f"{e.score:>8.4f}  {e.citation} › {e.label}  [{e.doc_id} {e.unit_id}]  {e.ranks}")
                print(f"          {e.text[:160].replace(chr(10), ' ')}")
        elif args.command == "show":
            print(json.dumps(get_document(store, args.ref, args.unit), ensure_ascii=False, indent=1))
        elif args.command == "status":
            records = store.records()
            parsed = {d.record.doc_id: len(d.units) for d in store.documents()}
            print(f"저장 위치 {store.root}")
            print(f"문서 {len(records)}건 · 종류별 {dict(Counter(r.kind for r in records))} · 분할 완료 {len(parsed)}건 · 단위 {sum(parsed.values())}개")
            for r in records:
                print(f"  {r.doc_id:<32} {r.kind:<10} {r.format:<5} {r.size:>9,}B  단위 {parsed.get(r.doc_id, '—')}")
            for meta in sorted(store.index_dir.glob("*/meta.json")):
                m = json.loads(meta.read_text(encoding="utf-8"))
                print(f"색인 {m['fingerprint']} · 문서 {len(m['documents'])} · 청크 {m['chunks']} · {m['spec']['embedding_ref']} · {m['built_at']}")
    except RetrievalError as error:
        print(f"오류: {error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
