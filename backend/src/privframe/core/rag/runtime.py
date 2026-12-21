"""Per-profile RAG runtime. Index construction, cache and model locks are owned here."""
from __future__ import annotations

import threading
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from privframe.core.infra.pipeline import ResolvedProfile
from privframe.core.infra.settings import CoreSettings

from privframe.core.rag.corpus import CorpusStore
from privframe.core.rag.retrieval import REGISTRY, Index, RetrievalSpec, build_index
from privframe.core.rag.retrieval import read as read_evidence

_INDEXES: dict[tuple[str, RetrievalSpec], Index] = {}
_SEARCH_LOCK = threading.Lock()

@dataclass
class RagSession:
    settings: CoreSettings
    profile: ResolvedProfile
    corpus_dir: Path | None = None
    fixture: Any = None
    _index: Index | None = field(default=None, repr=False)
    _lock: Any = field(default_factory=threading.Lock, repr=False)

    def is_fixture(self, slot: str) -> bool:
        return self.profile.part(slot).candidate.adapter == "fixture"

    @property
    def store(self) -> CorpusStore:
        return CorpusStore(self.corpus_dir or (self.settings.data_dir / "corpus"))

    def index(self) -> Index:
        """The corpus index for this profile's rag.* parts. Built on first use; an index with the same
        fingerprint is shared by every case in the process, so its models load once."""
        with self._lock:
            if self._index is None:
                embedder = self.fixture.embedder() if self.fixture is not None and self.is_fixture("rag.embedding") else None
                spec = RetrievalSpec.from_profile(self.profile)
                if embedder is not None:  # a fixture run searches whatever small corpus its workspace holds
                    spec = replace(spec, corpus=REGISTRY)
                with _SEARCH_LOCK:
                    built = build_index(self.store, spec, device=self.settings.torch_device, embedder=embedder)
                    self._index = _INDEXES.setdefault((str(built.directory), spec), built)
            return self._index

    def search(self, query: str, *, k: int | None = None, kinds: list[str] | None = None) -> list[Any]:
        index = self.index()
        with _SEARCH_LOCK:  # the embedding and reranking models are shared between cases
            return index.search(query, k=k, kinds=kinds)

    def search_many(self, queries: list[str], *, k: int | None = None, kinds: list[str] | None = None, trace: Any = None) -> list[Any]:
        """One call of the search tool: several wordings of an issue, answered as one list (retrieval.search_many)."""
        index = self.index()
        with _SEARCH_LOCK:
            return index.search_many(queries, k=k, kinds=kinds, trace=trace)

    def linked(self, text: str, kind: str) -> list[str]:
        """The articles a text names that can be opened in this index (retrieval.linked_articles)."""
        from privframe.core.rag.retrieval import law_names, linked_articles

        return linked_articles(text, law_names(self.index(), self.store, kind), self.store)

    def read(self, ref: str, unit: str | None = None) -> dict[str, Any]:
        """One call of the reading tool (retrieval.read)."""
        return read_evidence(self.index(), self.store, ref, unit)
