"""Design 40 §7–8: query-time search settings, the list composed for a given size, fixed-600, shared models."""
from __future__ import annotations

import pytest

from tests.conftest import PIPELINE
from tests.rag.test_core_retrieval import SPEC, make_store

from privframe.core.contracts.evidence import Evidence
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
from privframe.core.rag import retrieval
from privframe.core.rag.chunking import CHUNKERS, VERSIONS
from privframe.core.rag.corpus import Document
from privframe.core.rag.retrieval import HashEmbedder, Index, RetrievalError, RetrievalSpec, SearchSettings, build_index, compose


def hit(chunk_id: str, kind: str = "prec", doc_id: str | None = None) -> Evidence:
    return Evidence(chunk_id, doc_id or chunk_id.split("::")[0], "u", "u", "c", kind, 1 if kind == "law" else 2, "본문", 0.0, evidence_id=chunk_id)


# ---------- settings ----------


def test_the_default_settings_are_the_constants_they_replace():
    s = SearchSettings()
    assert (s.rerank_pool, s.per_query, s.statute_pool, s.statute_depth, s.statute_min, s.statute_share, s.per_document) == (20, 20, 20, 2, 2, 0.25, 2)
    assert all(s.reserve(size) == max(2, size // 4) for size in range(2, 200))  # the former max(STATUTE_PLACES, size // 4)


def test_settings_come_from_the_options_of_a_rag_results_candidate():
    assert SearchSettings.from_options({"rerank_pool": "60", "statute_share": "0.5"}) == SearchSettings(rerank_pool=60, statute_share=0.5)
    with pytest.raises(RetrievalError, match="모르는 이름"):
        SearchSettings.from_options({"rerank_input": 60})
    v8 = RetrievalSpec.from_profile(resolve(load_catalog(PIPELINE), load_profile(PIPELINE, "service-yolo-plate-fusion-v8")))
    assert v8.search == SearchSettings()  # the service's candidate has no options: the former constants


def test_statute_places_never_exceed_the_list_and_half_share_doubles_them():
    s = SearchSettings()
    assert (s.reserve(1), s.reserve(2), s.reserve(8), s.reserve(17)) == (1, 2, 2, 4)
    half = SearchSettings(statute_share=0.5)
    assert (half.reserve(1), half.reserve(8), half.reserve(17)) == (1, 4, 8)


# ---------- composing one call's list ----------


def test_a_list_of_size_one_or_two_holds_at_most_that_many_even_with_statutes_waiting():
    ranked = [[hit(f"d{i}::u::0") for i in range(6)], [hit(f"e{i}::u::0") for i in range(6)]]
    statutes = [[hit("law::a::0", "law"), hit("law::b::0", "law")], [hit("law::c::0", "law")]]
    for size in (1, 2, 3):
        taken, made = compose(ranked, size, SearchSettings(), lambda: statutes)
        assert len(taken) <= size and sum(h.kind == "law" for h in taken) <= made["reserve"] <= size


def test_composition_takes_queries_in_turn_two_per_document_then_statutes_take_the_last_places():
    ranked = [[hit("A::u::0"), hit("A::u::1"), hit("A::u::2"), hit("B::u::0")], [hit("C::u::0"), hit("D::u::0")]]
    asked = []

    def statutes():
        asked.append(True)
        return [[hit("law::1::0", "law"), hit("law::2::0", "law")], [hit("law::1::0", "law")]]

    taken, made = compose(ranked, 5, SearchSettings(), statutes)
    assert [h.chunk_id for h in taken] == ["A::u::0", "C::u::0", "A::u::1", "law::1::0", "law::2::0"]  # A's third is over its two
    assert made == {"reserve": 2, "statutesBefore": 0, "statuteCandidates": ["law::1::0", "law::2::0"], "droppedForStatutes": ["B::u::0", "D::u::0"]}
    assert asked == [True]
    full, made = compose([[hit("law::9::0", "law"), hit("law::8::0", "law"), hit("X::u::0")]], 3, SearchSettings(), statutes)
    assert made["statuteCandidates"] == [] and len(asked) == 1  # enough articles already: no statute search


# ---------- the search calls one tool call makes ----------


def test_rerank_input_sixty_keeps_the_first_stage_at_eighty_and_the_statute_branch_at_20_20_2(tmp_path, monkeypatch):
    scored: list[int] = []

    class Reranker:
        def __init__(self, ref, device="auto"):
            pass

        def score(self, query, texts):
            scored.append(len(texts))
            return [float(-i) for i in range(len(texts))]

    monkeypatch.setitem(retrieval.RERANKERS, "fake", Reranker)
    monkeypatch.setattr(retrieval, "_SHARED", {})
    spec = RetrievalSpec(**{**SPEC.__dict__, "reranker_adapter": "fake", "reranker_ref": "r", "search": SearchSettings(rerank_pool=60)})
    index = build_index(make_store(tmp_path), spec, embedder=HashEmbedder())
    calls: list[dict] = []
    inner = Index.search

    def spy(self, query, **kw):
        calls.append({"k": kw.get("k"), "kinds": kw.get("kinds"), "rerank_pool": kw.get("rerank_pool")})
        found = inner(self, query, **kw)
        return [h for h in found if h.kind not in retrieval.STATUTE_KINDS] if kw.get("kinds") is None else found  # push the statute branch

    monkeypatch.setattr(Index, "search", spy)
    records: list[dict] = []
    index.search_many(["영상 촬영 동의", "이동형 기기"], trace=records.append)
    general, statute = calls[:2], calls[2:]
    assert all(c == {"k": 20, "kinds": None, "rerank_pool": 60} for c in general)
    assert statute and all(c == {"k": 2, "kinds": ["law", "admrul"], "rerank_pool": 20} for c in statute)
    searches = [r for r in records if r["step"] == "search"]
    assert [r["pool"] for r in searches] == [80, 80, 20, 20]  # max(k × 4, reranker input)
    many = records[-1]
    assert many["step"] == "many" and many["settings"]["rerank_pool"] == 60 and many["reserve"] == 2


def test_default_settings_leave_the_trace_record_as_it_was(tmp_path):
    index = build_index(make_store(tmp_path), SPEC, embedder=HashEmbedder())
    records: list[dict] = []
    index.search_many(["촬영 사실 표시"], trace=records.append)
    assert list(records[-1]) == ["step", "queries", "kinds", "k", "size", "reserve", "statutesBefore", "statuteCandidates", "droppedForStatutes", "result"]
    assert records[0]["k"] == 20 and records[0]["pool"] == 80  # each query's search: k = 20 per query → first stage max(20 × 4, 20)


# ---------- fixed-600 ----------


def fixed_document(tmp_path, lengths=(700, 900)) -> Document:
    units = [(f"p{i}", f"{i}쪽", "".join(chr(0xAC00 + (i * 997 + j) % 11172) for j in range(n))) for i, n in enumerate(lengths)]
    store = make_store(tmp_path, {"guide": ("guideline", "어느 안내서", 3, units)})
    return store.documents()[0]


def test_fixed_600_windows_are_600_long_step_525_cover_the_whole_text_and_carry_later_units(tmp_path):
    document = fixed_document(tmp_path)
    chunks = CHUNKERS["fixed-600"](document)
    assert all(len(c.text) <= 600 for c in chunks)
    offsets = {u.unit_id: o for u, o in zip(document.units, (0, len(document.units[0].text) + 1))}
    starts = [offsets[c.unit_id] + c.start for c in chunks]
    assert starts == list(range(0, starts[-1] + 1, 525)) and len(chunks) == 4  # 0, 525, 1050, 1575 over 1601 characters
    covered = {u.unit_id: [False] * len(u.text) for u in document.units}
    for c in chunks:
        for unit_id, a, b in [(c.unit_id, c.start, c.end), *c.more]:
            for i in range(a, b):
                covered[unit_id][i] = True
    assert all(all(flags) for flags in covered.values())
    crossing = next(c for c in chunks if c.more)
    assert crossing.unit_id == "p0" and crossing.more[0][0] == "p1"  # a window over the page break names the next page
    assert VERSIONS["fixed-600"] == VERSIONS["fixed-1200"]  # the same rules, half the window


def test_an_evidence_id_names_the_window_that_starts_there_not_an_earlier_overlapping_one(tmp_path):
    store = make_store(tmp_path, {"guide": ("guideline", "어느 안내서", 3, [(f"p{i}", f"{i}쪽", "".join(chr(0xAC00 + (i * 997 + j) % 11172) for j in range(n))) for i, n in enumerate((700, 900))])})
    index = build_index(store, RetrievalSpec(**{**SPEC.__dict__, "chunking": "fixed-600"}), embedder=HashEmbedder())
    overlapped = [c for c in index.chunks if any(o is not c and any(u == c.unit_id and a <= c.start < b for u, a, b in [(o.unit_id, o.start, o.end), *o.more]) for o in index.chunks)]
    assert overlapped  # windows overlap by 75 characters, so a window's start is also inside the one before it
    assert all(index.chunk_at(c.doc_id, c.unit_id, c.start) is c for c in index.chunks)  # "doc#unit@start" → that window (the reading tool and the quote check)


def test_fixed_600_is_its_own_index(tmp_path):
    store = make_store(tmp_path)
    a = build_index(store, RetrievalSpec(**{**SPEC.__dict__, "chunking": "fixed-600"}), embedder=HashEmbedder())
    b = build_index(store, RetrievalSpec(**{**SPEC.__dict__, "chunking": "fixed-1200"}), embedder=HashEmbedder())
    assert a.fingerprint != b.fingerprint and a.meta["spec"]["chunker_version"] == 2


# ---------- shared models ----------


def test_indexes_with_the_same_embedding_share_one_model_and_search_as_before(tmp_path, monkeypatch):
    made: list[object] = []

    class Model(HashEmbedder):
        def __init__(self, ref, device="auto", options=None):
            super().__init__(ref, device, options)
            made.append(self)

    monkeypatch.setitem(retrieval.EMBEDDERS, "sentence-transformers", Model)
    monkeypatch.setattr(retrieval, "_SHARED", {})
    store = make_store(tmp_path)
    shared = RetrievalSpec(**{**SPEC.__dict__, "embedding_adapter": "sentence-transformers", "embedding_ref": "m"})
    one = build_index(store, shared, device="cpu")
    two = build_index(store, RetrievalSpec(**{**shared.__dict__, "chunking": "fixed-1200"}), device="cpu")
    reopened = Index(one.directory, shared, device="cpu")  # an index opened from disk loads the model on first search
    for index in (one, two, reopened):
        index.search("촬영 사실")
    assert len(made) == 1 and one._embedder is two._embedder is reopened._embedder
    own = Index(one.directory, shared, device="cpu", embedder=HashEmbedder())  # the same numbers as a model of its own
    assert [h.chunk_id for h in own.search_many(["촬영 사실", "동의"])] == [h.chunk_id for h in reopened.search_many(["촬영 사실", "동의"])]


def test_an_api_embedder_is_not_shared(monkeypatch):
    made: list[object] = []

    class Api(HashEmbedder):
        def __init__(self, ref, device="api", options=None):
            made.append(self)

    monkeypatch.setitem(retrieval.EMBEDDERS, "openai-embeddings", Api)
    monkeypatch.setattr(retrieval, "_SHARED", {})
    assert retrieval.embedder_for("openai-embeddings", "m", "api") is not retrieval.embedder_for("openai-embeddings", "m", "api")


def test_a_reranker_is_shared_by_model_and_device(monkeypatch):
    class Reranker:
        def __init__(self, ref, device="auto"):
            self.ref = ref

    monkeypatch.setitem(retrieval.RERANKERS, "fake", Reranker)
    monkeypatch.setattr(retrieval, "_SHARED", {})
    assert retrieval.reranker_for("fake", "a", "cpu") is retrieval.reranker_for("fake", "a", "cpu")
    assert retrieval.reranker_for("fake", "a", "cpu") is not retrieval.reranker_for("fake", "b", "cpu")
