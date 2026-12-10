"""Index and search over normalized corpus documents: the engine behind the search_law and get_document tools.

Every moving part is picked by a profile's rag.* parts (configs/pipeline/catalog.yaml) and looked up in a registry
below, so a new chunker, embedding model, tokenizer, store or reranker is one implementation plus one entry.
An index is immutable and named by a fingerprint of its documents and index-time settings; query-time settings
(search mode, reranker, k) can change without rebuilding.
"""
import hashlib
import json
import math
import re
import shutil
import threading
import time
import zlib
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Protocol

import httpx
import yaml

from privframe.core.contracts.evidence import Evidence as Evidence
from privframe.core.infra.pipeline import Candidate, ResolvedProfile
from privframe.core.rag import casetext
from privframe.core.rag.chunking import CHUNKERS, VERSIONS, Chunk, parse_evidence_id
from privframe.core.rag.corpus import CorpusStore, Document
from privframe.core.infra.settings import ROOT, CoreSettings, secret
from privframe.core.infra.util import now_iso

INDEX_FORMAT = 2  # 2: chunks are spans of unit text, the corpus list and the chunker's version are part of the index
RRF_K = 60
RERANK_POOL = 20
PER_DOCUMENT = 2  # chunks of one judgment, decision or guide in one answer
STATUTE_KINDS = ("law", "admrul")
STATUTE_PLACES = 2  # of one query's results, kept for statute articles
Trace = Callable[[dict[str, Any]], None]  # receives one record per ranking step (design 38 retrieval trace)
REGISTRY = "registry"  # rag.corpus: the documents whose registry record says index (how the first 13 were chosen)
INDEX_LISTS = ROOT / "configs" / "corpus" / "index"


class RetrievalError(RuntimeError):
    pass


# ---------- what a profile asks for ----------


@dataclass(frozen=True)
class SearchSettings:
    """How one call of the search tool builds its list (query time, design 40 §7). The defaults are the constants
    the service used before they became settings; a rag.results candidate may give other values in its `options`
    (an experiment's candidate, so a profile's hash is not changed by adding a number to the catalog)."""

    rerank_pool: int = RERANK_POOL  # of one query's fused ranking, the chunks the reranker scores
    per_query: int = RERANK_POOL  # chunks each query's ranking offers to the call's list
    statute_pool: int = RERANK_POOL  # the reranker's input in the search among statutes alone
    statute_depth: int = STATUTE_PLACES  # articles each query's statute search offers
    statute_min: int = STATUTE_PLACES  # places kept for statute articles: at least this many
    statute_share: float = 0.25  # ... or this share of the list's size, when that is more (never more than the list)
    per_document: int = PER_DOCUMENT  # chunks of one judgment, decision or guide in one answer

    @classmethod
    def from_options(cls, options: dict[str, Any] | None) -> "SearchSettings":
        options = dict(options or {})
        known = {f.name: f.type for f in fields(cls)}
        unknown = sorted(set(options) - set(known))
        if unknown:
            raise RetrievalError(f"rag.results 후보의 검색 설정에 모르는 이름이 있습니다: {', '.join(unknown)} (쓸 수 있는 것: {', '.join(known)})")
        return cls(**{name: float(value) if name == "statute_share" else int(value) for name, value in options.items()})

    def reserve(self, size: int) -> int:
        """Places for statute articles in a list of `size`: min(size, max(minimum, ⌊size × share⌋))."""
        return min(size, max(self.statute_min, math.floor(size * self.statute_share)))


@dataclass(frozen=True)
class RetrievalSpec:
    chunking: str = "article-prefix"
    corpus: str = REGISTRY  # which documents are indexed: the registry's flags, or a list under configs/corpus/index
    embedding_adapter: str = "sentence-transformers"
    embedding_ref: str = "nlpai-lab/KURE-v1"
    embedding_options: tuple[tuple[str, str], ...] = ()  # e.g. (("query_prefix", "query: "),)
    tokenizer: str = "kiwi"
    store: str = "chroma"
    mode: str = "hybrid-rrf"  # query time
    reranker_adapter: str = "cross-encoder"  # query time
    reranker_ref: str | None = "nlpai-lab/KURE-Reranker-nano"
    top_k: int = 8  # query time
    search: SearchSettings = field(default_factory=SearchSettings)  # query time: how one call's list is built

    @classmethod
    def from_profile(cls, profile: ResolvedProfile) -> "RetrievalSpec":
        part = lambda slot: profile.part(slot).candidate  # noqa: E731
        return cls(
            search=SearchSettings.from_options(part("rag.results").options) if "rag.results" in profile.parts else SearchSettings(),
            chunking=part("rag.chunking").id,
            corpus=part("rag.corpus").id if "rag.corpus" in profile.parts else REGISTRY,
            embedding_adapter=part("rag.embedding").adapter,
            embedding_ref=part("rag.embedding").ref or part("rag.embedding").id,
            embedding_options=tuple(sorted((str(k), str(v)) for k, v in part("rag.embedding").options.items())),
            tokenizer=part("rag.bm25_tokenizer").id,
            store=part("rag.store").id,
            mode=part("rag.retrieval").id,
            reranker_adapter=part("rag.reranker").adapter,
            reranker_ref=part("rag.reranker").ref,
            top_k=int(profile.params.get("rag.top_k", 8)),
        )

    def index_fields(self) -> dict[str, Any]:
        return {
            "chunking": self.chunking,
            "chunker_version": VERSIONS.get(self.chunking, 0),
            "corpus": self.corpus,
            "embedding_adapter": self.embedding_adapter,
            "embedding_ref": self.embedding_ref,
            "embedding_options": dict(self.embedding_options),
            "tokenizer": self.tokenizer,
            "store": self.store,
        }


# ---------- which documents ----------


@dataclass(frozen=True)
class IndexList:
    """The documents of one index (configs/corpus/index/<id>.yaml): `documents` are searched and can be cited
    (with the units that were selected, when not all of them were); `readable` can be opened and nothing more
    (the other judgments of a case, kept to follow what happened to it)."""

    id: str
    documents: dict[str, tuple[str, ...] | None]
    readable: tuple[str, ...] = ()
    sha256: str = ""
    aliases: tuple[tuple[str, str], ...] = ()  # short names the guides and decisions define for a statute ("법" → pipa)


def load_index_list(name: str, directory: Path | None = None) -> IndexList:
    path = (directory or INDEX_LISTS) / f"{name}.yaml"
    if not path.exists():
        raise RetrievalError(f"색인 목록 '{name}'이(가) 없습니다 ({path}).")
    raw = path.read_bytes()
    data = yaml.safe_load(raw) or {}
    documents: dict[str, tuple[str, ...] | None] = {}
    for entry in data.get("documents") or []:
        entry = {"id": entry} if isinstance(entry, str) else entry
        documents[str(entry["id"])] = tuple(str(u) for u in entry["units"]) if entry.get("units") else None
    aliases = tuple(sorted((str(k), str(v)) for k, v in (data.get("aliases") or {}).items()))
    return IndexList(str(data.get("id") or name), documents, tuple(str(x) for x in data.get("readable") or []), hashlib.sha256(raw).hexdigest()[:12], aliases)


def listed_documents(store: CorpusStore, spec: RetrievalSpec, kinds: list[str] | None = None, directory: Path | None = None) -> tuple[list[Document], IndexList]:
    """The documents a spec's index holds, each with only the units that are searched."""
    if spec.corpus == REGISTRY:
        documents = [d for d in store.documents(kinds) if d.record.index]
        return documents, IndexList(REGISTRY, {d.record.doc_id: None for d in documents})
    chosen = load_index_list(spec.corpus, directory)
    documents, missing = [], []
    for doc_id, units in chosen.documents.items():
        record = store.get(doc_id)
        document = store.load_document(doc_id) if record else None
        if record is None or document is None or document.record.sha256 != record.sha256:
            missing.append(doc_id)
            continue
        if kinds and record.kind not in kinds:
            continue
        picked = [u for u in document.units if units is None or u.unit_id in units]
        documents.append(Document(record=record, parser=document.parser, units=picked))
    if missing:
        raise RetrievalError(f"색인 목록 '{chosen.id}'의 문서 {len(missing)}건이 코퍼스에 없거나 표준 문서가 원문과 다릅니다: {', '.join(missing[:6])}{' …' if len(missing) > 6 else ''}")
    return documents, chosen


# ---------- embedding ----------


class Embedder(Protocol):
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


def resolve_device(device: str = "auto") -> str:
    if device != "auto":
        return device
    try:
        import torch

        return "mps" if torch.backends.mps.is_available() else "cuda" if torch.cuda.is_available() else "cpu"
    except ImportError:
        return "cpu"


class SentenceTransformerEmbedder:
    """A Hugging Face embedding model run locally. `options` may give query_prefix / passage_prefix for models
    that need them (set per candidate when the model card asks for it)."""

    def __init__(self, ref: str, device: str = "auto", options: dict[str, Any] | None = None):
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as error:
            raise RetrievalError("sentence-transformers가 없습니다. `uv sync --group models`를 실행하세요.") from error
        options = options or {}
        self.device = resolve_device(device)
        self.model = SentenceTransformer(ref, device=self.device)
        self.query_prefix, self.passage_prefix = options.get("query_prefix", ""), options.get("passage_prefix", "")

    def _encode(self, texts: list[str]) -> list[list[float]]:
        return self.model.encode(texts, normalize_embeddings=True, batch_size=8, show_progress_bar=False).tolist()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._encode([self.passage_prefix + t for t in texts])

    def embed_query(self, text: str) -> list[float]:
        return self._encode([self.query_prefix + text])[0]


EMBEDDING_APIS = {  # options.api → (base URL, CoreSettings field, the key's name in .env)
    "openai": ("https://api.openai.com/v1", "openai_api_key", "OPENAI_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "openrouter_api_key", "OPENROUTER_API_KEY"),
}
TRANSIENT_STATUS = {408, 409, 425, 429, 500, 502, 503, 504, 520, 522, 524, 529}


class OpenAIEmbedder:
    """An embedding model behind an OpenAI-compatible HTTP API (POST {base}/embeddings). Options:
    - `api`: openai (api.openai.com, OPENAI_API_KEY; the default) or openrouter (OPENROUTER_API_KEY)
    - `query_prefix` / `passage_prefix`: as for SentenceTransformerEmbedder (e.g. Qwen3-Embedding's instruction)
    - `provider`: OpenRouter only, the providers to route to in order, comma-separated, without fallbacks, so
      the documents and the queries are embedded by the same deployment
    - `batch`: texts per request (64)
    Vectors are L2-normalised. Transient errors (rate limit, 5xx, network) are retried with backoff."""

    RETRIES = 6

    def __init__(self, ref: str, device: str = "api", options: dict[str, Any] | None = None, *,
                 settings: CoreSettings | None = None, transport: httpx.BaseTransport | None = None, sleep: Callable[[float], None] = time.sleep):  # fmt: skip
        options = options or {}
        self.api = str(options.get("api") or "openai")
        if self.api not in EMBEDDING_APIS:
            raise RetrievalError(f"임베딩 API '{self.api}'은(는) 지원하지 않습니다 (쓸 수 있는 것: {', '.join(EMBEDDING_APIS)})")
        base, key_field, key_name = EMBEDDING_APIS[self.api]
        settings = settings or CoreSettings()
        key = secret(getattr(settings, key_field))
        if not key:
            raise RetrievalError(f"{key_name}가 없습니다. 저장소 루트의 .env에 넣으세요.")
        self.ref, self.url, self.device = ref, f"{base}/embeddings", "api"
        self.query_prefix, self.passage_prefix = str(options.get("query_prefix", "")), str(options.get("passage_prefix", ""))
        self.batch = max(1, int(options.get("batch", 64)))
        self.provider: dict[str, Any] | None = None
        if self.api == "openrouter":
            self.provider = {"data_collection": "deny"}
            if settings.openrouter_zdr:
                self.provider["zdr"] = True
            if options.get("provider"):
                self.provider |= {"order": [p.strip() for p in str(options["provider"]).split(",") if p.strip()], "allow_fallbacks": False}
        self._secrets = (key,)
        self._client = httpx.Client(timeout=120, transport=transport, headers={"Authorization": f"Bearer {key}"})
        self._sleep = sleep
        self.usage: dict[str, Any] = {"requests": 0, "texts": 0, "tokens": 0}  # what the API reported (cost too, when it does)

    def _clean(self, text: str) -> str:
        """An error message without the key (some APIs echo part of it back)."""
        for value in self._secrets:
            text = text.replace(value, "…")
        return re.sub(r"\b(sk-[A-Za-z0-9_\-*]{4,})", "sk-…", text)[:300]

    def _request(self, texts: list[str]) -> list[list[float]]:
        body: dict[str, Any] = {"model": self.ref, "input": texts, "encoding_format": "float"}
        if self.provider:
            body["provider"] = self.provider
        problem = ""
        for attempt in range(self.RETRIES):
            if attempt:
                self._sleep(min(60.0, 2.0 ** attempt))
            try:
                response = self._client.post(self.url, json=body)
            except httpx.TransportError as error:
                problem = f"{type(error).__name__}"
                continue
            try:
                reply = response.json()
            except ValueError:
                reply = {}
            error = reply.get("error") if isinstance(reply, dict) else None
            if response.status_code != 200 or error or not isinstance(reply.get("data"), list):
                code = (error or {}).get("code") if isinstance(error, dict) else None
                message = (error or {}).get("message") if isinstance(error, dict) else str(error or response.text)
                problem = f"HTTP {response.status_code}" + (f" ({code})" if code else "") + f": {self._clean(str(message or ''))}"
                status = code if isinstance(code, int) else response.status_code
                if status in TRANSIENT_STATUS or (response.status_code == 200 and not error):
                    continue
                raise RetrievalError(f"임베딩 API({self.api}, {self.ref}) 요청이 거절되었습니다 — {problem}")
            data = sorted(reply["data"], key=lambda d: d.get("index", 0))
            if len(data) != len(texts) or any(not d.get("embedding") for d in data):
                problem = f"임베딩 {len(data)}개가 왔습니다 (보낸 글 {len(texts)}개)"
                continue
            used = reply.get("usage") or {}
            self.usage["requests"] += 1
            self.usage["texts"] += len(texts)
            self.usage["tokens"] += int(used.get("prompt_tokens") or used.get("total_tokens") or 0)
            if used.get("cost") is not None:
                self.usage["cost"] = round(self.usage.get("cost", 0.0) + float(used["cost"]), 8)
            return [self._unit([float(v) for v in d["embedding"]]) for d in data]
        raise RetrievalError(f"임베딩 API({self.api}, {self.ref})를 {self.RETRIES}번 불렀지만 실패했습니다 — {problem}")

    @staticmethod
    def _unit(vector: list[float]) -> list[float]:
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]

    def _encode(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for start in range(0, len(texts), self.batch):
            out.extend(self._request(texts[start : start + self.batch]))
        return out

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._encode([self.passage_prefix + t for t in texts])

    def embed_query(self, text: str) -> list[float]:
        return self._encode([self.query_prefix + text])[0]


class HashEmbedder:
    """Deterministic character-bigram vectors. No model, no download: for tests and offline wiring checks only."""

    def __init__(self, ref: str = "fixture-hash", device: str = "cpu", options: dict[str, Any] | None = None, dimensions: int = 256):
        self.dimensions = dimensions

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self.dimensions
        compact = re.sub(r"\s+", "", text)
        for i in range(len(compact) - 1):
            vector[zlib.crc32(compact[i : i + 2].encode("utf-8")) % self.dimensions] += 1.0
        norm = sum(v * v for v in vector) ** 0.5 or 1.0
        return [v / norm for v in vector]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


EMBEDDERS: dict[str, Callable[..., Embedder]] = {"sentence-transformers": SentenceTransformerEmbedder, "openai-embeddings": OpenAIEmbedder, "fixture-hash": HashEmbedder}


# ---------- BM25 tokenizers ----------

_KIWI = None
KIWI_TAGS = ("N", "VV", "VA", "XR", "SL", "SH", "SN")  # nouns, verbs, adjectives, roots, foreign words, numbers


def kiwi_tokens(text: str) -> list[str]:
    global _KIWI
    if _KIWI is None:
        from kiwipiepy import Kiwi

        _KIWI = Kiwi()
    return [t.form for t in _KIWI.tokenize(text) if t.tag.startswith(KIWI_TAGS)]


def whitespace_tokens(text: str) -> list[str]:
    return text.split()


TOKENIZERS: dict[str, Callable[[str], list[str]]] = {"kiwi": kiwi_tokens, "whitespace": whitespace_tokens}


# ---------- vector store ----------


class ChromaStore:
    def __init__(self, path: Path):
        import chromadb

        self.client = chromadb.PersistentClient(path=str(path), settings=chromadb.Settings(anonymized_telemetry=False))
        self.collection = self.client.get_or_create_collection(name="chunks", embedding_function=None, configuration={"hnsw": {"space": "cosine"}})

    def add(self, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        for start in range(0, len(chunks), 128):
            batch = chunks[start : start + 128]
            self.collection.add(
                ids=[c.chunk_id for c in batch],
                embeddings=vectors[start : start + 128],
                metadatas=[{"doc_id": c.doc_id, "kind": c.kind, "authority": c.authority if c.authority is not None else 99} for c in batch],
            )

    def count(self) -> int:
        return self.collection.count()

    def query(self, vector: list[float], n: int, kinds: list[str] | None, max_authority: int | None) -> list[tuple[str, float]]:
        conditions: list[dict[str, Any]] = []
        if kinds:
            conditions.append({"kind": {"$in": list(kinds)}})
        if max_authority is not None:
            conditions.append({"authority": {"$lte": max_authority}})
        where = None if not conditions else conditions[0] if len(conditions) == 1 else {"$and": conditions}
        result = self.collection.query(query_embeddings=[vector], n_results=max(1, min(n, self.count())), where=where, include=["distances"])
        return [(chunk_id, 1.0 - float(distance)) for chunk_id, distance in zip(result["ids"][0], result["distances"][0])]


STORES: dict[str, Callable[[Path], ChromaStore]] = {"chroma": ChromaStore}


# ---------- rerankers ----------


class CrossEncoderReranker:
    def __init__(self, ref: str, device: str = "auto"):
        try:
            from sentence_transformers import CrossEncoder
        except ImportError as error:
            raise RetrievalError("sentence-transformers가 없습니다. `uv sync --group models`를 실행하세요.") from error
        self.model = CrossEncoder(ref, device=resolve_device(device))

    def score(self, query: str, texts: list[str]) -> list[float]:
        return [float(s) for s in self.model.predict([(query, t) for t in texts], show_progress_bar=False)]


RERANKERS: dict[str, Callable[..., CrossEncoderReranker]] = {"cross-encoder": CrossEncoderReranker}

# One copy of a local model per process (design 40 §7): indexes of different chunkers that use the same embedding
# model or reranker on the same device share it instead of each loading its own (four KURE-v3 copies do not fit a
# 12 GB card). The models only compute; searches already run one at a time (rag/runtime.py _SEARCH_LOCK), so a
# shared model gives the same numbers as an own one. An API embedder is not shared: it counts its own usage, which
# its index records.
SHARED_EMBEDDERS = ("sentence-transformers",)
_SHARED: dict[tuple[Any, ...], Any] = {}
_SHARED_LOCK = threading.Lock()


def embedder_for(adapter: str, ref: str, device: str = "auto", options: dict[str, Any] | None = None) -> Embedder:
    options = dict(options or {})
    if adapter not in SHARED_EMBEDDERS:
        return EMBEDDERS[adapter](ref, device, options)
    key = ("embedding", adapter, ref, resolve_device(device), tuple(sorted((str(k), str(v)) for k, v in options.items())))
    with _SHARED_LOCK:
        if key not in _SHARED:
            _SHARED[key] = EMBEDDERS[adapter](ref, device, options)
        return _SHARED[key]


def reranker_for(adapter: str, ref: str, device: str = "auto") -> CrossEncoderReranker:
    key = ("reranker", adapter, ref, resolve_device(device))
    with _SHARED_LOCK:
        if key not in _SHARED:
            _SHARED[key] = RERANKERS[adapter](ref, device)
        return _SHARED[key]


MODES = ("hybrid-rrf", "dense", "bm25")
OFF = "none"  # rag.retrieval = none: nothing is searched and nothing is given (the "without RAG" condition)


def support(slot: str, candidate: Candidate) -> tuple[bool, str]:
    """Can this backend run the catalog candidate today? Used by the Lab's profile check (core/infra/support.py) and the smoke report."""
    table: dict[str, tuple[Any, str]] = {
        "rag.chunking": (candidate.id in CHUNKERS, "청커 미구현"),
        "rag.corpus": (candidate.id == REGISTRY or (INDEX_LISTS / f"{candidate.id}.yaml").exists(), "색인 목록 파일 없음"),
        "rag.embedding": (candidate.adapter in EMBEDDERS, f"'{candidate.adapter}' 임베딩 어댑터 미구현"),
        "rag.retrieval": (candidate.id in MODES or candidate.id == OFF, "검색 방식 미구현"),
        "rag.bm25_tokenizer": (candidate.id in TOKENIZERS, "토크나이저 미구현"),
        "rag.reranker": (candidate.adapter in RERANKERS or candidate.adapter == "none", f"'{candidate.adapter}' 리랭커 어댑터 미구현"),
        "rag.store": (candidate.id in STORES, "저장소 어댑터 미구현"),
    }
    if slot not in table:
        return True, "에이전트 단계의 설정"
    ok, reason = table[slot]
    return bool(ok), "" if ok else reason


# ---------- index ----------




def fingerprint(documents: list[Document], spec: RetrievalSpec, chosen: IndexList | None = None) -> str:
    body = {
        "format": INDEX_FORMAT,
        "spec": spec.index_fields(),
        "list": [chosen.id, chosen.sha256] if chosen is not None and chosen.id != REGISTRY else None,
        "docs": sorted([d.record.doc_id, d.record.sha256, d.parser, d.record.cite, d.record.kind, d.record.authority, len(d.units)] for d in documents),
    }
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:12]


def compose(ranked: list[list[Evidence]], size: int, settings: SearchSettings, statutes: Callable[[], list[list[Evidence]]] | None = None) -> tuple[list[Evidence], dict[str, Any]]:
    """One call's list of at most `size` chunks from each query's ranking (Index.search_many; design 40 replays it
    with other sizes): the rankings taken in turn, at most settings.per_document chunks of one judgment, decision
    or guide, then places for statute articles. `statutes` gives each query's ranking among statutes alone; it is
    called only when the list holds fewer articles than it keeps places for. Returns the list and what was done."""
    taken: dict[str, Evidence] = {}
    per_document: dict[str, int] = {}

    def take(hit: Evidence) -> bool:
        limit = settings.per_document if hit.kind not in STATUTE_KINDS else size
        if hit.chunk_id in taken or per_document.get(hit.doc_id, 0) >= limit:
            return False
        taken[hit.chunk_id] = hit
        per_document[hit.doc_id] = per_document.get(hit.doc_id, 0) + 1
        return True

    for position in range(max((len(r) for r in ranked), default=0)):
        for hits in ranked:
            if position < len(hits) and len(taken) < size:
                take(hits[position])
    # Places for statute articles. In an index of mostly decisions an article is pushed out by the decisions
    # that quote it (measured: no statute among the top 20 of most queries), so each query is also searched
    # among statutes alone and its best articles take the last places. They are not held to the score of the
    # other results: the reranker scores a short article below a long paragraph that discusses it.
    reserve = settings.reserve(size)
    have = sum(1 for h in taken.values() if h.kind in STATUTE_KINDS)
    candidates: list[Evidence] = []
    if have < reserve and statutes is not None:
        found = statutes()
        listed = set(taken)  # by chunk: two queries that find the same article get one place, not two (their scores differ)
        for position in range(settings.statute_depth):  # every query's best article before any query's second
            for hits in found:
                if position < len(hits) and hits[position].chunk_id not in listed:
                    listed.add(hits[position].chunk_id)
                    candidates.append(hits[position])
    others = [h for h in taken.values() if h.kind not in STATUTE_KINDS]
    dropped_for_statutes: list[str] = []
    for hit in candidates[: reserve - have]:
        if len(taken) >= size and others:
            dropped = others.pop()
            del taken[dropped.chunk_id]
            per_document[dropped.doc_id] -= 1
            dropped_for_statutes.append(dropped.chunk_id)
        take(hit)
    made = {"reserve": reserve, "statutesBefore": have, "statuteCandidates": [h.chunk_id for h in candidates], "droppedForStatutes": dropped_for_statutes}
    return list(taken.values()), made


class Index:
    def __init__(self, directory: Path, spec: RetrievalSpec, *, device: str = "auto", embedder: Embedder | None = None):
        self.directory = directory
        self.spec = spec
        self.device = device
        self.meta: dict[str, Any] = json.loads((directory / "meta.json").read_text(encoding="utf-8"))
        self.chunks: list[Chunk] = [Chunk(**json.loads(line)) for line in (directory / "chunks.jsonl").read_text(encoding="utf-8").splitlines() if line]
        self._by_id = {c.chunk_id: c for c in self.chunks}
        self._by_unit: dict[tuple[str, str], list[Chunk]] = {}
        for chunk in self.chunks:
            self._by_unit.setdefault((chunk.doc_id, chunk.unit_id), []).append(chunk)
            for unit_id, _, _ in chunk.more:
                self._by_unit.setdefault((chunk.doc_id, unit_id), []).append(chunk)
        self.documents: set[str] = {d["doc_id"] for d in self.meta.get("documents") or []}
        self.readable: set[str] = set(self.meta.get("readable") or [])
        self._embedder = embedder
        self._store: ChromaStore | None = None
        self._bm25: Any = None
        self._rerankers: dict[str, CrossEncoderReranker] = {}

    @property
    def fingerprint(self) -> str:
        return self.meta["fingerprint"]

    def _dense(self, query: str, n: int, kinds: list[str] | None, max_authority: int | None) -> list[str]:
        if self._embedder is None:
            self._embedder = embedder_for(self.spec.embedding_adapter, self.spec.embedding_ref, self.device, dict(self.spec.embedding_options))
        if self._store is None:
            self._store = STORES[self.spec.store](self.directory / "store")
        return [chunk_id for chunk_id, _ in self._store.query(self._embedder.embed_query(query), n, kinds, max_authority)]

    def _lexical(self, query: str, n: int, kinds: list[str] | None, max_authority: int | None) -> list[str]:
        import bm25s
        import numpy as np

        tokens = TOKENIZERS[self.spec.tokenizer](query)
        if not tokens:
            return []
        if self._bm25 is None:
            self._bm25 = bm25s.BM25.load(str(self.directory / "bm25"), show_progress=False, verbosity=0)
        allowed = np.array([(not kinds or c.kind in kinds) and (max_authority is None or (c.authority is not None and c.authority <= max_authority)) for c in self.chunks], dtype="float32")
        if not allowed.any():
            return []
        found, scores = self._bm25.retrieve([tokens], k=min(n, len(self.chunks)), show_progress=False, weight_mask=allowed)
        return [self.chunks[int(i)].chunk_id for i, s in zip(found[0], scores[0]) if s > 0]

    def search(self, query: str, *, k: int | None = None, kinds: list[str] | None = None, max_authority: int | None = None, mode: str | None = None, rerank: bool = True, trace: Trace | None = None, rerank_pool: int | None = None) -> list[Evidence]:
        """`trace`, when given, receives one record of how the ranking was made (design 38 §6.3): the dense and
        lexical candidates, the fused scores, the reranked pool and the result. It does not change the result.
        `rerank_pool`: how many of the fused ranking the reranker scores (the spec's search settings by default)."""
        if not query.strip():
            raise RetrievalError("검색어가 비어 있습니다")
        mode = mode or self.spec.mode
        if mode not in MODES:
            raise RetrievalError(f"검색 방식 '{mode}'은(는) 구현되지 않았습니다 (쓸 수 있는 것: {', '.join(MODES)})")
        k = k or self.spec.top_k
        rerank_pool = rerank_pool or self.spec.search.rerank_pool
        pool = max(k * 4, rerank_pool)  # first-stage candidates of each retriever (k × 4, at least the reranker's input)
        dense = self._dense(query, pool, kinds, max_authority) if mode in ("hybrid-rrf", "dense") else []
        lexical = self._lexical(query, pool, kinds, max_authority) if mode in ("hybrid-rrf", "bm25") else []
        scores: dict[str, float] = {}
        ranks: dict[str, dict[str, float]] = {}
        for name, ranked in (("dense", dense), ("bm25", lexical)):
            for rank, chunk_id in enumerate(ranked, 1):
                scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (RRF_K + rank)  # reciprocal rank fusion
                ranks.setdefault(chunk_id, {})[name] = rank
        ordered = sorted(scores, key=lambda c: -scores[c])
        if rerank and self.spec.reranker_adapter != "none" and ordered:
            head = ordered[:rerank_pool]
            if self.spec.reranker_adapter not in RERANKERS:
                raise RetrievalError(f"리랭커 어댑터 '{self.spec.reranker_adapter}'은(는) 구현되지 않았습니다")
            key = f"{self.spec.reranker_adapter}:{self.spec.reranker_ref}"
            if key not in self._rerankers:
                self._rerankers[key] = reranker_for(self.spec.reranker_adapter, self.spec.reranker_ref, self.device)
            for chunk_id, value in zip(head, self._rerankers[key].score(query, [self._by_id[c].indexed_text for c in head])):
                ranks[chunk_id]["rerank"] = value
            ordered = sorted(head, key=lambda c: -ranks[c]["rerank"])
            scores = {c: ranks[c]["rerank"] for c in ordered}
        if trace is not None:
            fused = sorted(ranks, key=lambda c: -sum(1.0 / (RRF_K + r) for n, r in ranks[c].items() if n in ("dense", "bm25")))
            trace({
                "step": "search", "query": query, "mode": mode, "kinds": kinds, "k": k, "pool": pool, "dense": dense, "bm25": lexical,
                "fused": [[c, round(sum(1.0 / (RRF_K + r) for n, r in ranks[c].items() if n in ("dense", "bm25")), 6)] for c in fused[:rerank_pool]],
                "reranked": [[c, round(float(ranks[c]["rerank"]), 6)] for c in ordered] if any("rerank" in ranks[c] for c in ordered) else None,
                "result": ordered[:k],
            })  # fmt: skip
        return [self.evidence(self._by_id[chunk_id], round(scores[chunk_id], 6), ranks[chunk_id]) for chunk_id in ordered[:k]]

    def evidence(self, c: Chunk, score: float = 0.0, ranks: dict[str, float] | None = None) -> Evidence:
        return Evidence(c.chunk_id, c.doc_id, c.unit_id, c.label, c.citation, c.kind, c.authority, c.text, score, ranks or {},
                        evidence_id=c.evidence_id, prefix=c.prefix, path=c.path, tags=tuple(c.tags), lead=c.lead, start=c.start, end=c.end)  # fmt: skip

    def search_many(self, queries: list[str], *, k: int | None = None, kinds: list[str] | None = None, mode: str | None = None, rerank: bool = True, trace: Trace | None = None) -> list[Evidence]:
        """What the search tool returns for one call with several wordings of an issue: each query's ranking
        taken in turn, at most PER_DOCUMENT chunks of one judgment, decision or guide, and a share of the places
        kept for statute articles when the search found any (in an index of mostly decisions, the decisions
        that quote an article push the article itself out). `k` is the size for one query; every further query
        adds three places."""
        queries = [q for q in dict.fromkeys(" ".join(q.split()) for q in queries) if q]
        if not queries:
            raise RetrievalError("검색어가 비어 있습니다")
        settings = self.spec.search
        k = k or self.spec.top_k
        size = k + 3 * (len(queries) - 1)
        ranked = [self.search(q, k=settings.per_query, kinds=kinds, mode=mode, rerank=rerank, trace=trace, rerank_pool=settings.rerank_pool) for q in queries]
        wanted = [k_ for k_ in (kinds or list(STATUTE_KINDS)) if k_ in STATUTE_KINDS]

        def statutes() -> list[list[Evidence]]:
            return [self.search(query, k=settings.statute_depth, kinds=wanted, mode=mode, rerank=rerank, trace=trace, rerank_pool=settings.statute_pool) for query in queries]

        taken, made = compose(ranked, size, settings, statutes if wanted else None)
        if trace is not None:
            trace({
                "step": "many", "queries": queries, "kinds": kinds, "k": k, "size": size, **made, "result": [h.chunk_id for h in taken],
                **({"settings": asdict(settings)} if settings != SearchSettings() else {}),  # the defaults leave the record as it was
            })  # fmt: skip
        return taken

    def chunk_at(self, doc_id: str, unit_id: str, at: int | None) -> Chunk | None:
        """The chunk an evidence id points at: the one that holds that position of the unit (the first of the
        unit when no position is given), whatever the chunker cut the unit into."""
        chunks = self._by_unit.get((doc_id, unit_id)) or []
        if at is None:
            return next((c for c in chunks if c.unit_id == unit_id), chunks[0] if chunks else None)
        exact = next((c for c in chunks if c.unit_id == unit_id and c.start == at), None)
        if exact is not None:  # "doc#unit@start" names the chunk that starts there; with overlapping windows (fixed-*) an earlier window also holds that position
            return exact
        for chunk in chunks:
            spans = [(chunk.unit_id, chunk.start, chunk.end), *[(u, a, b) for u, a, b in chunk.more]]
            if any(unit == unit_id and start <= at < max(end, start + 1) for unit, start, end in spans):
                return chunk
        return None

    def neighbours(self, chunk: Chunk) -> tuple[Chunk | None, Chunk | None]:
        """The chunks right before and after it in the same document (reading order)."""
        position = next((i for i, c in enumerate(self.chunks) if c.chunk_id == chunk.chunk_id), None)
        if position is None:
            return None, None
        before = self.chunks[position - 1] if position > 0 and self.chunks[position - 1].doc_id == chunk.doc_id else None
        after = self.chunks[position + 1] if position + 1 < len(self.chunks) and self.chunks[position + 1].doc_id == chunk.doc_id else None
        return before, after


def build_index(store: CorpusStore, spec: RetrievalSpec, *, device: str = "auto", embedder: Embedder | None = None, kinds: list[str] | None = None, lists: Path | None = None) -> Index:
    """Build the index of the spec's documents (or reuse the one with the same fingerprint). Changing the
    chunker, the embedding or the list gives another fingerprint, so every document of the list is always
    indexed under one set of rules."""
    documents, chosen = listed_documents(store, spec, kinds, lists)
    if not documents:
        raise RetrievalError("색인할 표준 문서가 없습니다. 먼저 fetch와 parse를 실행하세요.")
    for name, registry in (("chunking", CHUNKERS), ("embedding_adapter", EMBEDDERS), ("tokenizer", TOKENIZERS), ("store", STORES)):
        if getattr(spec, name) not in registry and not (name == "embedding_adapter" and embedder is not None):
            raise RetrievalError(f"{name} '{getattr(spec, name)}'은(는) 이 백엔드에 구현되지 않았습니다 (쓸 수 있는 것: {', '.join(registry)})")
    digest = fingerprint(documents, spec, chosen)
    directory = store.index_dir / digest
    if (directory / "meta.json").exists():
        return Index(directory, spec, device=device, embedder=embedder)
    if directory.exists():  # an interrupted build left no meta.json; start over
        shutil.rmtree(directory)
    directory.mkdir(parents=True)
    import bm25s

    started = time.perf_counter()
    chunks = [c for d in documents for c in CHUNKERS[spec.chunking](d)]
    if len({c.chunk_id for c in chunks}) != len(chunks):
        raise RetrievalError("청크 ID가 겹칩니다")
    embedder = embedder or embedder_for(spec.embedding_adapter, spec.embedding_ref, device, dict(spec.embedding_options))
    loaded = time.perf_counter()
    vectors = []
    for start in range(0, len(chunks), 32):
        vectors.extend(embedder.embed_documents([c.indexed_text for c in chunks[start : start + 32]]))
    embedded = time.perf_counter()
    STORES[spec.store](directory / "store").add(chunks, vectors)
    lexical = bm25s.BM25()
    lexical.index([TOKENIZERS[spec.tokenizer](c.indexed_text) or ["∅"] for c in chunks], show_progress=False)
    lexical.save(str(directory / "bm25"), show_progress=False)
    (directory / "chunks.jsonl").write_text("".join(json.dumps(asdict(c), ensure_ascii=False) + "\n" for c in chunks), encoding="utf-8")
    meta = {
        "fingerprint": digest,
        "format": INDEX_FORMAT,
        "spec": spec.index_fields(),
        "list": {"id": chosen.id, "sha256": chosen.sha256},
        "documents": [{"doc_id": d.record.doc_id, "sha256": d.record.sha256, "kind": d.record.kind, "units": len(d.units)} for d in documents],
        "readable": sorted(chosen.readable),
        "aliases": dict(chosen.aliases),
        "chunks": len(chunks),
        "dimensions": len(vectors[0]) if vectors else 0,
        "device": getattr(embedder, "device", "cpu"),
        "seconds": {"load_model": round(loaded - started, 1), "embed": round(embedded - loaded, 1), "total": round(time.perf_counter() - started, 1)},
        **({"api_usage": dict(embedder.usage)} if getattr(embedder, "usage", None) else {}),  # an API embedder's requests and tokens
        "built_at": now_iso(),
    }
    (directory / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")  # written last: its presence means "ready"
    return Index(directory, spec, device=device, embedder=embedder)


def get_document(store: CorpusStore, ref: str, unit_id: str | None = None) -> dict[str, Any]:
    """A document's text by id or citation; one unit when `unit_id` is given. The original text, never a summary."""
    record = store.find(ref)
    document = store.load_document(record.doc_id) if record else None
    if record is None or document is None:
        raise RetrievalError(f"문서를 찾을 수 없습니다: {ref}")
    units = document.units
    if unit_id is not None:
        unit = document.unit(unit_id)
        if unit is None:
            raise RetrievalError(f"{record.doc_id}에 '{unit_id}' 단위가 없습니다 (예: {', '.join(u.unit_id for u in units[:5])})")
        units = [unit]
    return {
        "doc_id": record.doc_id,
        "citation": record.cite,
        "kind": record.kind,
        "authority": record.authority,
        "url": record.url,
        "dates": record.dates,
        "units": [{"unit_id": u.unit_id, "label": u.label, "text": u.text} for u in units],
    }


# ---------- reading ----------

ALIAS_KINDS = ("guideline", "ppc", "casebook", "mediation", "admrul")  # material of the commission, which defines the short names
READ_CAP = 3200


def law_names(index: Index, store: CorpusStore, kind: str) -> dict[str, str]:
    """How the statutes of this index are named in running text → their document id. The short names an index
    list gives ("법", "시행령") count only inside the commission's own material."""
    names: dict[str, str] = {}
    records = {record.doc_id: record for record in store.records()}  # the registry read once, not once per document
    for doc_id in index.documents:
        record = records.get(doc_id)
        if record is not None and record.kind in STATUTE_KINDS:
            for name in {record.cite, record.title}:
                names[name] = doc_id
    if kind in ALIAS_KINDS:
        for short, doc_id in (index.meta.get("aliases") or {}).items():
            if doc_id in index.documents:
                names.setdefault(short, doc_id)
    return names


def linked_articles(text: str, names: dict[str, str], store: CorpusStore, limit: int = 6) -> list[str]:
    """The articles the text names that can be opened: evidence ids of units that exist ("법 제25조의2" → pipa#제25조의2)."""
    if not names:
        return []
    long_first = sorted(names, key=len, reverse=True)
    pattern = re.compile(r"(?<![가-힣])(?:「\s*)?(" + "|".join(re.escape(n) for n in long_first) + r")(?:\s*」)?\s*제\s?(\d+)\s?조(?:\s?의\s?(\d+))?")
    found: list[str] = []
    documents: dict[str, Document | None] = {}
    for match in pattern.finditer(text):
        doc_id = names[match.group(1)]
        unit_id = f"제{match.group(2)}조" + (f"의{match.group(3)}" if match.group(3) else "")
        if doc_id not in documents:
            documents[doc_id] = store.load_document(doc_id)
        document = documents[doc_id]
        ref = f"{doc_id}#{unit_id}"
        if document is not None and document.unit(unit_id) is not None and ref not in found:
            found.append(ref)
            if len(found) >= limit:
                break
    return found


def _order_of(document: Document) -> str:
    """The order of a judgment or decision, as written."""
    body = document.unit("판례내용") or document.unit("전문")
    if body is not None:
        order = casetext.sections(body.text).get("주문", "")
        if order:
            return " ".join(order.split())[:400]
    unit = document.unit("주문")
    return " ".join(unit.text.split())[:400] if unit is not None else ""


def reading_header(document: Document, chunk: Chunk | None) -> list[str]:
    """What a reader is told with a chunk when it is opened, read from the document itself: the order and the
    first holding of a judgment (a sentence of the reasons means little without them), the date a statute is
    in force from, the page of a guide, and what the paragraph says about who is speaking."""
    from privframe.core.rag.chunking import holding_line

    record, lines = document.record, []
    if record.kind in ("prec", "detc", "ppc"):
        order = _order_of(document)
        if order:
            lines.append(f"주문: {order}")
        holding = holding_line(document)
        if holding and (chunk is None or chunk.unit_id not in ("판시사항", "결정요지")):
            lines.append(f"판시 · 결정의 첫 항목: {holding}")
        for unit_id in ("참조조문", "참조판례"):
            unit = document.unit(unit_id)
            if unit is not None and unit.text.strip():
                lines.append(f"{unit_id}: {' '.join(casetext.plain(unit.text).split())[:300]}")
    elif record.kind == "expc":
        answer = document.unit("회답")
        if answer is not None:
            lines.append(f"회답: {' '.join(answer.text.split())[:400]}")
    elif record.kind in STATUTE_KINDS and record.dates.get("effective_from"):
        lines.append(f"시행일: {record.dates['effective_from']}")
    if chunk is not None:
        if "원심" in chunk.tags:
            lines.append("표지: 이 단락은 '원심은 …'으로 시작합니다. 원심의 판단을 옮긴 부분일 수 있으니 이 법원의 판단과 구분해 읽으세요.")
        if "개별 의견" in chunk.tags:
            lines.append("표지: 이 단락은 반대 · 별개 · 보충의견이라는 제목 아래에 있습니다. 법정(다수)의견이 아닐 수 있습니다.")
    return lines


def outline(index: Index, document: Document) -> list[str]:
    """A document's contents: every article title of a statute, the holdings, the order and the paragraphs of a
    judgment, the blocks of a guide, each with the id that opens it."""
    record = document.record
    chunks = [c for c in index.chunks if c.doc_id == record.doc_id]
    lines: list[str] = []
    if record.kind in STATUTE_KINDS:
        searched = {c.unit_id for c in chunks}
        units = [u for u in document.units if u.unit_id in searched] if len(searched) < len(document.units) else document.units
        if len(units) < len(document.units):
            lines.append(f"(조문 {len(document.units)}개 가운데 색인된 {len(units)}개. 다른 조문도 조 번호로 열 수 있습니다.)")
        lines += [f"[{record.doc_id}#{u.unit_id}] {u.label}" for u in units]
        return lines
    for unit_id in ("판시사항", "결정요지", "회답"):
        unit = document.unit(unit_id)
        if unit is not None and unit.text.strip():
            lines.append(f"{unit_id}: {' '.join(unit.text.split())[:500]}")
    order = _order_of(document)
    if order:
        lines.append(f"주문: {order}")
    for chunk in chunks:
        first = " ".join(chunk.text.split())[:60]
        place = chunk.path or chunk.label
        lines.append(f"[{chunk.evidence_id}] {place} · {first}…" + (f" ({', '.join(chunk.tags)})" if chunk.tags else ""))
    return lines


def read(index: Index, store: CorpusStore, ref: str, unit_id: str | None = None) -> dict[str, Any]:
    """What get_document shows. An evidence id (or a document with a unit) gives that paragraph, the ones next
    to it and the reading header; a document alone gives its outline. Only documents of the index can be read;
    those listed as readable only are shown and marked as not citable."""
    doc_ref, unit_from, at = parse_evidence_id(ref)
    unit_id = unit_id or unit_from
    record = store.find(doc_ref)
    if record is None:
        raise RetrievalError(f"문서를 찾을 수 없습니다: {ref}")
    citable = record.doc_id in index.documents
    if not citable and record.doc_id not in index.readable:
        raise RetrievalError(f"'{record.cite}'은(는) 이 색인의 문서가 아닙니다. 검색 결과에 나온 문서만 열 수 있습니다.")
    document = store.load_document(record.doc_id)
    if document is None:
        raise RetrievalError(f"문서를 찾을 수 없습니다: {ref}")
    document = Document(record=record, parser=document.parser, units=document.units)
    base = {"doc_id": record.doc_id, "citation": record.cite, "kind": record.kind, "authority": record.authority, "citable": citable, "title": record.title}
    if unit_id is None:
        return {**base, "mode": "outline", "outline": outline(index, document)}
    unit = document.unit(unit_id)
    if unit is None:
        raise RetrievalError(f"{record.doc_id}에 '{unit_id}' 단위가 없습니다 (예: {', '.join(u.unit_id for u in document.units[:5])})")
    chunk = index.chunk_at(record.doc_id, unit_id, at)
    names = law_names(index, store, record.kind)
    if chunk is None:  # a unit that is not searched (참조조문, an article that was not selected): the unit itself
        text = unit.text if len(unit.text) <= READ_CAP else unit.text[:READ_CAP] + " …(이하 생략)"
        item = {"evidence_id": f"{record.doc_id}#{unit.unit_id}", "unit_id": unit.unit_id, "label": unit.label, "text": text, "path": "", "tags": [], "target": True}
        return {**base, "mode": "unit", "header": reading_header(document, None), "items": [item], "links": linked_articles(unit.text, names, store)}
    before, after = index.neighbours(chunk)
    items = []
    for other, target in ((before, False), (chunk, True), (after, False)):
        if other is not None:
            items.append({"evidence_id": other.evidence_id, "unit_id": other.unit_id, "label": other.label, "text": f"{other.lead}{other.text}", "path": other.path, "tags": list(other.tags), "target": target, "prefix": other.prefix})
    return {**base, "mode": "paragraph", "header": reading_header(document, chunk), "items": items, "links": linked_articles(chunk.text, names, store)}

