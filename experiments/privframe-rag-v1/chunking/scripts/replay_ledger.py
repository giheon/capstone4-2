"""Design 40 §5–6, §10.2: replay a call set on one chunker under one or more search settings and write the delivery
ledger of each condition (free, local GPU).

For every call the rankings are computed once per setting, exactly as Index.search_many makes them (each query's
ranking, then each query's ranking among statutes alone when the list needs articles), and the list is composed
twice with the service's own function (retrieval.compose):
- service view: the service's size (k + 3 per further query), what the analyst would have been given;
- budget view (@B, §5.2): the largest N in 1..4×size whose rendered text (knowledge.format_hits, links included,
  as the analyst reads it) is at most B characters, B being the rendered length of the structured chunker's
  service view under the former settings (condition `structured-w20-s25`) for the same call. When even N = 1 is
  over B the view is empty and counted.

Writes 40-records/replay/<set>/<chunker>-<label>/: ledger.jsonl.gz (one line per returned chunk: call, view, rank,
chunk id, document, kind, unit, start, end, more, path general/statute, scores, rendered and header characters),
calls.jsonl.gz (one line per call: size, N, B, rendered characters, tokens), trace.jsonl.gz (the service view's
trace records in the service's own format) and meta.json (commit, settings, index fingerprint, input hashes).
A condition directory that exists is never overwritten.

Model calls are memoised on their exact input (the query text for the embedding; the query and the whole list of
texts for the reranker), so a setting that repeats a ranking of another (the statute searches, a share that changes
only the composition) reuses it instead of computing it again; the numbers are the ones the model gave for that
exact input (gpu-optimization.md: before/after). --verify compares the service view of the former settings with the
regression gate's output of replay_worker.py (Index.search_many itself), call by call, byte for byte.

Usage (repository root):
  PYTHONUTF8=1 HF_HUB_OFFLINE=1 uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/replay_ledger.py \
    --set selection --chunker structured --setting w20-s25 --setting w40-s25:rerank_pool=40 [--verify data/work/40-regress/structured-after.jsonl]
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import math
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[4]
HERE = Path(__file__).resolve().parent
RECORDS = HERE.parent / "40-records"
SETUP = RECORDS / "setup"
PROFILE = "service-yolo-plate-fusion-v8"
BUDGET_CONDITION = "structured-w20-s25"  # §5.2: B is what this condition's service view rendered
BUDGET_FACTOR = 4  # N is tried from 1 to 4 × the service's size


# ---------- memoised model calls (exact input → the model's output for it) ----------


class MemoEmbedder:
    def __init__(self, inner: Any):
        self.inner, self.memo, self.hits = inner, {}, 0

    def embed_query(self, text: str) -> list[float]:
        if text in self.memo:
            self.hits += 1
        else:
            self.memo[text] = self.inner.embed_query(text)
        return self.memo[text]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self.inner.embed_documents(texts)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)


class MemoReranker:
    def __init__(self, inner: Any):
        self.inner, self.memo, self.hits = inner, {}, 0

    def score(self, query: str, texts: list[str]) -> list[float]:
        key = (query, tuple(texts))  # the whole batch: a batch of other texts may pad and round differently
        if key in self.memo:
            self.hits += 1
        else:
            self.memo[key] = list(self.inner.score(query, texts))
        return list(self.memo[key])


# ---------- one call ----------


def normalise(queries: list[str]) -> list[str]:
    return [q for q in dict.fromkeys(" ".join(q.split()) for q in queries) if q]


@dataclass
class Rendering:
    """How a list reads to the analyst (knowledge.format_hits with the service's links) and what that costs."""

    linked: Callable[[Any], list[str]]
    tokens: Callable[[str], int] | None = None
    _links: dict[str, list[str]] = field(default_factory=dict)

    def links(self, hit: Any) -> list[str]:
        if hit.chunk_id not in self._links:
            self._links[hit.chunk_id] = self.linked(hit)
        return self._links[hit.chunk_id]

    def text(self, hits: list[Any], queries: int) -> str:
        from privframe.core.rag import knowledge

        return knowledge.format_hits(hits, self.links, queries=queries)

    def parts(self, hit: Any) -> tuple[int, int]:
        """(rendered characters of the hit's own lines, characters of its header line), as format_hits writes them."""
        from privframe.core.rag.knowledge import evidence_id

        header = f"[{hit.evidence_id or evidence_id(hit.doc_id, hit.unit_id)}] {hit.prefix or f'{hit.citation} {hit.label}'}"
        lines = [header]
        if "원심" in hit.tags:
            lines.append("  표지: '원심은 …'으로 시작하는 단락 (원심의 판단을 옮긴 부분일 수 있음)")
        if "개별 의견" in hit.tags:
            lines.append("  표지: 반대 · 별개 · 보충의견 제목 아래의 단락")
        lines.append("  " + f"{hit.lead}{hit.text}".strip().replace("\n", "\n  "))
        named = self.links(hit)
        if named:
            lines.append("  ↳ 여기 나오는 조문(열 수 있음): " + " ".join(f"[{ref}]" for ref in named))
        return len("\n".join(lines)), len(header)


OWN = "own"  # budget: the service view's own rendered length (the condition that defines B)


def budget_view(name: str) -> str:
    return "budget" if name == "1" else f"budget@{name}"


def replay_call(index: Any, call: dict[str, Any], settings: Any, rendering: Rendering, budget: int | str | None, scales: tuple[str, ...] = ()) -> dict[str, Any]:
    """One call under `settings`: the service view (and its trace records, as Index.search_many writes them) and,
    when `budget` is given (characters, or OWN), the @B view; `scales` ("0.5", "2") add views at ⌊B × scale⌋ for
    the budget curve (§5.5). Mirrors Index.search_many; --verify and the tests hold it to it."""
    from privframe.core.rag.retrieval import STATUTE_KINDS, RetrievalError, SearchSettings, compose

    queries = normalise(call["queries"])
    if not queries:
        raise RetrievalError("검색어가 비어 있습니다")
    kinds = call.get("kinds")
    k = call.get("k") or index.spec.top_k
    size = k + 3 * (len(queries) - 1)
    steps: list[dict[str, Any]] = []
    ranked = [index.search(q, k=settings.per_query, kinds=kinds, trace=steps.append, rerank_pool=settings.rerank_pool) for q in queries]
    wanted = [k_ for k_ in (kinds or list(STATUTE_KINDS)) if k_ in STATUTE_KINDS]
    found: list[list[Any]] | None = None

    def statutes(record: bool = True) -> list[list[Any]]:
        nonlocal found
        if found is None:  # the service searches among statutes only when the list needs articles; its trace says so
            found = [index.search(q, k=settings.statute_depth, kinds=wanted, trace=steps.append if record else None, rerank_pool=settings.statute_pool) for q in queries]
        return found

    taken, made = compose(ranked, size, settings, statutes if wanted else None)
    steps.append({
        "step": "many", "queries": queries, "kinds": kinds, "k": k, "size": size, **made, "result": [h.chunk_id for h in taken],
        **({"settings": asdict(settings)} if settings != SearchSettings() else {}),
    })  # fmt: skip
    out = {"queries": queries, "size": size, "steps": steps, "service": view(taken, made, rendering, len(queries))}
    if budget == OWN:
        budget = out["service"]["renderedChars"]
    if budget is not None:
        tried = []
        for n in range(1, BUDGET_FACTOR * size + 1):
            hits, made_n = compose(ranked, n, settings, (lambda: statutes(False)) if wanted else None)
            tried.append((n, hits, made_n, len(rendering.text(hits, len(queries)))))
        for scale in ("1", *scales):
            limit = int(budget) if scale == "1" else math.floor(int(budget) * float(scale))
            best = None
            for n, hits, made_n, length in tried:
                if length <= limit:
                    best = (n, hits, made_n)
            empty = {"B": limit, "N": None, "empty": True, "hits": [], "renderedChars": 0}
            out[budget_view(scale)] = empty if best is None else {"B": limit, "N": best[0], "empty": False, **view(best[1], best[2], rendering, len(queries))}
    return out


def view(hits: list[Any], made: dict[str, Any], rendering: Rendering, queries: int) -> dict[str, Any]:
    text = rendering.text(hits, queries)
    statute = set(made["statuteCandidates"])  # candidates exclude what the list already held: in the list, they came by the statute places
    return {
        "hits": hits, "paths": ["statute" if h.chunk_id in statute else "general" for h in hits], "renderedChars": len(text),
        "tokens": rendering.tokens(text) if rendering.tokens else None, "reserve": made["reserve"], "statutesBefore": made["statutesBefore"],
        "droppedForStatutes": made["droppedForStatutes"],
    }  # fmt: skip


def worker_line(call_id: str, replayed: dict[str, Any]) -> str:
    """The service view in replay_worker.py's output format (what Index.search_many returned and traced)."""
    return json.dumps({"call": call_id, "result": [[h.chunk_id, h.score, h.ranks] for h in replayed["service"]["hits"]], "steps": replayed["steps"]}, ensure_ascii=False, sort_keys=True)


def rrf(ranks: dict[str, float]) -> float:
    from privframe.core.rag.retrieval import RRF_K

    return round(sum(1.0 / (RRF_K + r) for name, r in ranks.items() if name in ("dense", "bm25")), 6)


LEDGER_FORMAT = 2  # 1 (the first selection-set conditions): `more` was always empty (Evidence has none) and no authority


def ledger_rows(call: dict[str, Any], name: str, part: dict[str, Any], rendering: Rendering, index: Any) -> list[dict[str, Any]]:
    """`more` comes from the index's chunk: the search result (Evidence) does not carry the parts on later units."""
    rows = []
    for rank, (hit, path) in enumerate(zip(part["hits"], part["paths"]), 1):
        rendered, header = rendering.parts(hit)
        rows.append({
            "call": call["call"], "run": call.get("run"), "view": name, "rank": rank, "chunk_id": hit.chunk_id, "doc": hit.doc_id, "kind": hit.kind,
            "authority": hit.authority, "unit": hit.unit_id, "start": hit.start, "end": hit.end, "more": [list(m) for m in index._by_id[hit.chunk_id].more], "path": path,
            "score": hit.score, "rrf": rrf(hit.ranks), "ranks": hit.ranks, "renderedChars": rendered, "headerChars": header,
            "bodyChars": len(hit.text), "bodyNonSpace": sum(1 for ch in hit.text if not ch.isspace()),
            **({"N": part.get("N"), "B": part.get("B")} if name.startswith("budget") else {}),
        })  # fmt: skip
    return rows


# ---------- files ----------


def gz_bytes(lines: list[str]) -> bytes:
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as gz:
        gz.write(("\n".join(lines) + ("\n" if lines else "")).encode("utf-8"))
    return buffer.getvalue()


def read_gz(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in gzip.decompress(path.read_bytes()).decode("utf-8").splitlines() if line]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git_state() -> dict[str, Any]:
    head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "--", "backend", "configs", "experiments/privframe-rag-v1/chunking/scripts"], capture_output=True, text=True, cwd=ROOT).stdout
    return {"commit": head, "dirty": bool(dirty.strip()), "dirtyDigest": sha256(dirty.encode("utf-8"))[:12] if dirty.strip() else None}


def parse_setting(text: str) -> tuple[str, dict[str, str]]:
    label, _, rest = text.partition(":")
    options = dict(part.split("=", 1) for part in rest.split(",") if part) if rest else {}
    return label, options


def check_dir(target: Path, worker_file: Path) -> dict[str, Any]:
    """A written condition's service view (ledger + trace) against replay_worker.py's output for the same calls:
    the worker line rebuilt from the files must be the worker's line, byte for byte."""
    expected = {json.loads(line)["call"]: line for line in worker_file.read_text(encoding="utf-8").splitlines() if line.strip()}
    rows = read_gz(target / "ledger.jsonl.gz")
    traces = {t["call"]: t["steps"] for t in read_gz(target / "trace.jsonl.gz")}
    results: dict[str, list[Any]] = {call: [] for call in traces}
    for r in sorted((r for r in rows if r["view"] == "service"), key=lambda r: r["rank"]):
        results[r["call"]].append([r["chunk_id"], r["score"], r["ranks"]])
    differ = [call for call in traces if expected.get(call) != json.dumps({"call": call, "result": results[call], "steps": traces[call]}, ensure_ascii=False, sort_keys=True)]
    missing = [call for call in traces if call not in expected]
    return {"condition": target.name, "against": worker_file.name, "calls": len(traces), "identical": not differ, "differ": differ[:20], "missingInWorker": len(missing)}


def budgets(set_name: str) -> tuple[dict[str, int], str]:
    path = RECORDS / "replay" / set_name / BUDGET_CONDITION / "calls.jsonl.gz"
    if not path.exists():
        raise SystemExit(f"@B의 B를 정할 {BUDGET_CONDITION} 재생이 없습니다: 먼저 --chunker structured --setting w20-s25 로 돌리세요 ({path})")
    return {row["call"]: row["service"]["renderedChars"] for row in read_gz(path)}, sha256(path.read_bytes())


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "check":  # check <condition dir> <replay_worker output>: no model, no replay
        report = check_dir(Path(sys.argv[2]), Path(sys.argv[3]))
        print(json.dumps(report, ensure_ascii=False, indent=1))
        return 0 if report["identical"] and not report["missingInWorker"] else 1
    parser = argparse.ArgumentParser()
    parser.add_argument("--set", required=True, help="selection · record-eval · fixed · new (setup/calls-<set>.jsonl)")
    parser.add_argument("--chunker", required=True)
    parser.add_argument("--setting", action="append", required=True, help="이름[:설정=값,…] (SearchSettings의 이름). 예: w40-s25:rerank_pool=40")
    parser.add_argument("--no-budget", action="store_true", help="서비스 보기만 (@B 생략)")
    parser.add_argument("--scales", default="0.5,2", help="@B 말고 더 낼 예산 배수 (예산 곡선, §5.5). 빈 문자열이면 없음")
    parser.add_argument("--no-memo", action="store_true", help="모델 호출 메모 끔 (전후 측정용)")
    parser.add_argument("--only", help="재생할 호출 ID 파일 (측정용; 기록 폴더 대신 --out에 쓴다)")
    parser.add_argument("--out", help="기록 폴더 대신 여기에 쓴다 (측정 · 시험용)")
    parser.add_argument("--verify", help="기존 설정의 서비스 보기를 비교할 replay_worker.py 출력 (회귀 관문의 변경 후 출력)")
    args = parser.parse_args()

    import torch

    from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
    from privframe.core.infra.settings import CoreSettings
    from privframe.core.rag.corpus import CorpusStore
    from privframe.core.rag.retrieval import RetrievalSpec, SearchSettings, build_index, embedder_for, fingerprint, law_names, linked_articles, listed_documents, reranker_for

    calls_path = SETUP / f"calls-{args.set}.jsonl"
    calls_bytes = calls_path.read_bytes()
    calls = [json.loads(line) for line in calls_bytes.decode("utf-8").splitlines() if line.strip()]
    if args.only:
        wanted = set(Path(args.only).read_text(encoding="utf-8").split())
        calls = [c for c in calls if c["call"] in wanted]
        if not args.out:
            raise SystemExit("--only는 --out과 함께만 쓴다 (기록 폴더에는 세트 전체만 둔다)")
    settings_by_label = {}
    for text in args.setting:
        label, options = parse_setting(text)
        settings_by_label[label] = SearchSettings.from_options(options)
    base = Path(args.out) if args.out else RECORDS / "replay" / args.set
    targets = {label: base / f"{args.chunker}-{label}" for label in settings_by_label}
    for label, target in targets.items():
        if target.exists():
            raise SystemExit(f"이미 있는 조건 폴더는 덮어쓰지 않습니다: {target}")
    if f"{args.chunker}-w20-s25" == BUDGET_CONDITION and settings_by_label.get("w20-s25", SearchSettings()) != SearchSettings():
        raise SystemExit(f"{BUDGET_CONDITION}은(는) 기존 설정(기본값)이어야 합니다")
    makes_budget = f"{args.chunker}-w20-s25" == BUDGET_CONDITION and "w20-s25" in settings_by_label
    if makes_budget:  # B first: the other settings of this run are measured against it
        settings_by_label = {"w20-s25": settings_by_label.pop("w20-s25"), **settings_by_label}
    budget_of: dict[str, int] | None = None
    budget_digest = None
    if not args.no_budget and not makes_budget:
        if args.out and (base / BUDGET_CONDITION / "calls.jsonl.gz").exists():
            rows = read_gz(base / BUDGET_CONDITION / "calls.jsonl.gz")
            budget_of, budget_digest = {r["call"]: r["service"]["renderedChars"] for r in rows}, sha256((base / BUDGET_CONDITION / "calls.jsonl.gz").read_bytes())
        else:
            budget_of, budget_digest = budgets(args.set)

    core = CoreSettings()
    directory = core.pipeline_dir
    spec = RetrievalSpec.from_profile(resolve(load_catalog(directory), load_profile(directory, PROFILE), {"rag.chunking": args.chunker}))
    store = CorpusStore(core.data_dir / "corpus")
    documents, chosen = listed_documents(store, spec)
    digest = fingerprint(documents, spec, chosen)
    if not (store.index_dir / digest / "meta.json").exists():
        raise SystemExit(f"색인 {digest}이(가) 없습니다: 재생은 2단계에서 만든 색인에서만 돈다.")
    index = build_index(store, spec, device=core.torch_device)
    embedder = embedder_for(spec.embedding_adapter, spec.embedding_ref, core.torch_device, dict(spec.embedding_options))
    reranker = reranker_for(spec.reranker_adapter, spec.reranker_ref, core.torch_device)
    memo_e, memo_r = (None, None) if args.no_memo else (MemoEmbedder(embedder), MemoReranker(reranker))
    index._embedder = memo_e or embedder
    index._rerankers[f"{spec.reranker_adapter}:{spec.reranker_ref}"] = memo_r or reranker
    names: dict[str, dict[str, str]] = {}

    def linked(hit: Any) -> list[str]:  # what the analyst's search tool does (runtime.linked)
        if hit.kind not in names:
            names[hit.kind] = law_names(index, store, hit.kind)
        return linked_articles(hit.text, names[hit.kind], store)

    tokenizer = getattr(getattr(embedder, "model", None), "tokenizer", None)
    scales = tuple(x.strip() for x in args.scales.split(",") if x.strip()) if not args.no_budget else ()
    rendering = Rendering(linked, (lambda text: len(tokenizer(text, add_special_tokens=False)["input_ids"])) if tokenizer is not None else None)
    verify = {json.loads(line)["call"]: line for line in Path(args.verify).read_text(encoding="utf-8").splitlines() if line.strip()} if args.verify else None
    chunks_sha = sha256((index.directory / "chunks.jsonl").read_bytes())
    if torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()
    report: dict[str, Any] = {}
    failed = False
    for label, settings in settings_by_label.items():
        condition = f"{args.chunker}-{label}"
        own_budget = condition == BUDGET_CONDITION and not args.no_budget
        started = time.perf_counter()
        hits_before = (memo_e.hits, memo_r.hits) if memo_e else None
        ledger: list[str] = []
        summary: list[str] = []
        trace: list[str] = []
        differ: list[str] = []
        empty = 0
        for n, call in enumerate(calls, 1):
            budget: int | str | None = None
            if not args.no_budget:
                budget = OWN if own_budget else budget_of.get(call["call"])
                if budget is None:
                    raise SystemExit(f"{call['call']}의 B가 없습니다")
            replayed = replay_call(index, call, settings, rendering, budget, scales)
            if verify is not None and settings == SearchSettings():
                if verify.get(call["call"]) != worker_line(call["call"], replayed):
                    differ.append(call["call"])
            rows = ledger_rows(call, "service", replayed["service"], rendering, index)
            line = {"call": call["call"], "run": call.get("run"), "queries": len(replayed["queries"]), "size": replayed["size"],
                    "service": {k_: v for k_, v in replayed["service"].items() if k_ not in ("hits", "paths")} | {"chunks": len(replayed["service"]["hits"])}}  # fmt: skip
            for name in [v for v in replayed if v.startswith("budget")]:
                part = replayed[name]
                rows += ledger_rows(call, name, part, rendering, index) if not part["empty"] else []
                empty += part["empty"] and name == "budget"
                line[name] = {k_: v for k_, v in part.items() if k_ not in ("hits", "paths")} | {"chunks": len(part["hits"]), "use": round(part["renderedChars"] / part["B"], 4) if part["B"] else None,
                                                                                                    "headerChars": sum(rendering.parts(h)[1] for h in part["hits"])}  # fmt: skip
            ledger += [json.dumps(r, ensure_ascii=False, sort_keys=True) for r in rows]
            summary.append(json.dumps(line, ensure_ascii=False, sort_keys=True))
            trace.append(json.dumps({"call": call["call"], "steps": replayed["steps"]}, ensure_ascii=False, sort_keys=True))
            if n % 25 == 0:
                print(f"  {condition}: {n}/{len(calls)} · {time.perf_counter() - started:.0f}s", flush=True)
        seconds = round(time.perf_counter() - started, 1)
        target = targets[label]
        target.mkdir(parents=True)
        files = {"ledger.jsonl.gz": gz_bytes(ledger), "calls.jsonl.gz": gz_bytes(summary), "trace.jsonl.gz": gz_bytes(trace)}
        for name, data in files.items():
            (target / name).write_bytes(data)
        meta = {
            "design": "40 §5.2 · §10.2", "ledgerFormat": LEDGER_FORMAT, "at": time.strftime("%Y-%m-%dT%H:%M:%S"), **git_state(), "set": args.set, "callsFile": calls_path.name,
            "callsSha256": sha256(calls_bytes), "calls": len(calls), "only": bool(args.only), "chunker": args.chunker, "condition": condition,
            "settings": asdict(settings), "settingsSha256": sha256(json.dumps(asdict(settings), sort_keys=True).encode())[:12], "profile": PROFILE,
            "index": index.fingerprint, "chunksSha256": chunks_sha, "budget": None if args.no_budget else {"condition": BUDGET_CONDITION, "callsSha256": budget_digest if not own_budget else "(이 조건)", "factor": BUDGET_FACTOR, "empty": empty, "scales": list(scales)},
            "files": {name: {"sha256": sha256(data), "bytes": len(data)} for name, data in files.items()}, "seconds": seconds,
            "memo": None if args.no_memo else {"embeddingHits": memo_e.hits - hits_before[0], "rerankHits": memo_r.hits - hits_before[1]},
            "gpuPeakMiBSoFar": round(torch.cuda.max_memory_allocated() / 2**20) if torch.cuda.is_available() else None,
            "verify": None if verify is None or settings != SearchSettings() else {"against": str(Path(args.verify).name), "identical": not differ, "differ": differ[:20]},
        }  # fmt: skip
        (target / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        if own_budget:
            budget_of = {json.loads(s)["call"]: json.loads(s)["service"]["renderedChars"] for s in summary}
            budget_digest = meta["files"]["calls.jsonl.gz"]["sha256"]
        report[condition] = {"seconds": seconds, "rows": len(ledger), "empty": empty, "verify": meta["verify"], "memo": meta["memo"]}
        print(json.dumps({condition: report[condition]}, ensure_ascii=False), flush=True)
        failed |= bool(differ)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
