"""Design 40 §8: the replay that writes the ledger is Index.search_many under any setting, and the @B view keeps to
its budget. A small corpus with the fixture embedding and a fake reranker; no GPU.
Run: uv run --no-sync pytest -q experiments/privframe-rag-v1/chunking/scripts/test_replay_ledger.py"""
from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import replay_ledger as rl  # noqa: E402

from privframe.core.rag import retrieval  # noqa: E402
from privframe.core.rag.corpus import CorpusStore, Document, Unit  # noqa: E402
from privframe.core.rag.retrieval import HashEmbedder, RetrievalSpec, SearchSettings, build_index, law_names, linked_articles  # noqa: E402

DOCS = {
    "pipa": ("law", "개인정보 보호법", 1, [
        ("제2조", "제2조(정의)", "개인정보란 살아 있는 개인에 관한 정보로서 성명, 주민등록번호 및 영상 등을 통하여 개인을 알아볼 수 있는 정보를 말한다."),
        ("제15조", "제15조(수집 · 이용)", "개인정보처리자는 정보주체의 동의를 받은 경우 개인정보를 수집할 수 있다."),
        ("제17조", "제17조(제공)", "개인정보처리자는 정보주체의 동의를 받은 경우 개인정보를 제3자에게 제공할 수 있다."),
        ("제25조의2", "제25조의2(이동형 영상정보처리기기의 운영 제한)", "이동형 영상정보처리기기로 촬영하는 경우에는 불빛, 소리, 안내판 등으로 촬영 사실을 표시하고 알려야 한다."),
    ]),
    "prec-consent": ("prec", "대법원 2021다219116", 2, [
        ("판결요지", "판결요지", "사진촬영에 관한 동의를 받았다 하더라도 허용 범위를 벗어나 공표하려면 그에 관하여도 피촬영자의 동의를 받아야 한다. 개인정보 보호법 제17조 참조."),
        ("이유", "이유", "원심은 촬영 동의가 공표 동의를 포함한다고 보았으나, 촬영과 공표는 구분된다. 영상의 공개는 별도의 동의가 필요하다."),
    ]),
    "guide-mobile": ("guideline", "이동형 영상정보처리기기 안내서", 3, [
        (f"p{i}", f"{i}쪽", f"배달 로봇과 드론 등 이동형 기기는 촬영 사실을 안내판이나 불빛으로 표시한다. 영상 공개 전 얼굴은 블러링한다. 사례 {i}.") for i in range(1, 7)
    ]),
}


def make_store(tmp_path) -> CorpusStore:
    store = CorpusStore(tmp_path)
    for doc_id, (kind, citation, authority, units) in DOCS.items():
        body = "\n".join(text for _, _, text in units).encode()
        record, _ = store.put_raw(doc_id=doc_id, kind=kind, title=citation, source="local_file", format="txt", content=body, citation=citation, authority=authority)
        store.save_document(Document(record=record, parser="text", units=[Unit(*u) for u in units]))
    return store


class Reranker:
    def __init__(self, ref, device="auto"):
        self.batches = 0

    def score(self, query, texts):
        self.batches += 1
        return [float((sum(map(ord, t + query)) * 7919) % 1000) / 1000 for t in texts]


@pytest.fixture()
def built(tmp_path, monkeypatch):
    monkeypatch.setitem(retrieval.RERANKERS, "fake", Reranker)
    monkeypatch.setattr(retrieval, "_SHARED", {})
    store = make_store(tmp_path)
    spec = RetrievalSpec(embedding_adapter="fixture-hash", embedding_ref="fixture", reranker_adapter="fake", reranker_ref="r", top_k=3)
    index = build_index(store, spec, embedder=HashEmbedder())
    names: dict = {}

    def linked(hit):
        names.setdefault(hit.kind, law_names(index, store, hit.kind))
        return linked_articles(hit.text, names[hit.kind], store)

    return store, index, rl.Rendering(linked)


CALLS = [
    {"call": "a#1", "run": "a", "queries": ["촬영 사실 표시", "영상 공개 동의"], "k": 3, "kinds": None},
    {"call": "a#2", "run": "a", "queries": ["개인정보 제공  동의", "개인정보 제공 동의", "드론 블러링"], "k": 3, "kinds": None},
    {"call": "b#1", "run": "b", "queries": ["촬영 동의"], "k": 3, "kinds": ["law"]},
    {"call": "b#2", "run": "b", "queries": ["안내판 불빛"], "k": 3, "kinds": ["guideline"]},
]
SETTINGS = [SearchSettings(), SearchSettings(rerank_pool=4, per_query=5), SearchSettings(statute_share=0.5), SearchSettings(rerank_pool=6, statute_share=0.5, statute_depth=1)]


@pytest.mark.parametrize("settings", SETTINGS)
def test_the_service_view_is_search_many_under_that_setting(built, settings):
    _, index, rendering = built
    index.spec = replace(index.spec, search=settings)
    for call in CALLS:
        steps: list[dict] = []
        hits = index.search_many(call["queries"], k=call["k"], kinds=call["kinds"], trace=steps.append)
        expected = json.dumps({"call": call["call"], "result": [[h.chunk_id, h.score, h.ranks] for h in hits], "steps": steps}, ensure_ascii=False, sort_keys=True)
        assert rl.worker_line(call["call"], rl.replay_call(index, call, settings, rendering, None)) == expected


def test_the_service_view_renders_as_the_analyst_reads_it(built):
    from privframe.core.rag import knowledge

    _, index, rendering = built
    got = rl.replay_call(index, CALLS[0], SearchSettings(), rendering, None)["service"]
    assert got["renderedChars"] == len(knowledge.format_hits(got["hits"], rendering.links, queries=2))
    pieces = [rendering.parts(h) for h in got["hits"]]
    assert all(header < whole for whole, header in pieces)


@pytest.mark.parametrize("settings", SETTINGS)
def test_the_budget_view_keeps_to_b_and_its_statute_places_to_n(built, settings):
    _, index, rendering = built
    for call in CALLS:
        service = rl.replay_call(index, call, SearchSettings(), rendering, rl.OWN)
        b = service["service"]["renderedChars"]
        got = rl.replay_call(index, call, settings, rendering, b)["budget"]
        assert got["B"] == b
        if not got["empty"]:
            assert got["renderedChars"] <= b and len(got["hits"]) <= got["N"] and got["reserve"] <= got["N"] <= 4 * service["size"]


def test_at_the_service_size_the_budget_view_holds_what_the_service_gave(built):
    _, index, rendering = built
    for call in CALLS:
        got = rl.replay_call(index, call, SearchSettings(), rendering, rl.OWN)
        assert got["budget"]["N"] >= got["size"]  # the service's own list is within its own length
        if got["budget"]["N"] == got["size"]:
            assert [h.chunk_id for h in got["budget"]["hits"]] == [h.chunk_id for h in got["service"]["hits"]]


def test_a_budget_below_one_chunk_is_an_empty_view(built):
    _, index, rendering = built
    got = rl.replay_call(index, CALLS[0], SearchSettings(), rendering, 10)["budget"]
    assert got == {"B": 10, "N": None, "empty": True, "hits": [], "renderedChars": 0}


def test_memoised_models_give_the_numbers_of_the_model(built):
    _, index, rendering = built
    key = f"{index.spec.reranker_adapter}:{index.spec.reranker_ref}"
    plain = [rl.worker_line(c["call"], rl.replay_call(index, c, s, rendering, None)) for s in SETTINGS for c in CALLS]
    inner = retrieval.reranker_for("fake", "r")
    index._rerankers[key] = memo = rl.MemoReranker(inner)
    index._embedder = rl.MemoEmbedder(index._embedder)
    again = [rl.worker_line(c["call"], rl.replay_call(index, c, s, rendering, None)) for s in SETTINGS for c in CALLS]
    assert again == plain and memo.hits > 0


def test_ledger_rows_carry_coordinates_paths_and_budget(built):
    _, index, rendering = built
    got = rl.replay_call(index, CALLS[0], SearchSettings(), rendering, rl.OWN)
    rows = rl.ledger_rows(CALLS[0], "budget", got["budget"], rendering, index)
    assert rows and all({"call", "run", "view", "rank", "chunk_id", "doc", "kind", "authority", "unit", "start", "end", "more", "path", "score", "rrf", "ranks",
                          "renderedChars", "headerChars", "bodyChars", "bodyNonSpace", "N", "B"} <= set(r) for r in rows)  # fmt: skip
    assert [r["rank"] for r in rows] == list(range(1, len(rows) + 1)) and {r["path"] for r in rows} <= {"general", "statute"}


def test_gz_files_are_the_same_bytes_when_written_again():
    assert rl.gz_bytes(["a", "b"]) == rl.gz_bytes(["a", "b"])


def test_a_written_condition_checks_against_the_workers_output(built, tmp_path):
    _, index, rendering = built
    rows, traces, worker = [], [], []
    for call in CALLS:
        got = rl.replay_call(index, call, SearchSettings(), rendering, rl.OWN)
        rows += [json.dumps(r, ensure_ascii=False, sort_keys=True) for r in rl.ledger_rows(call, "service", got["service"], rendering, index) + rl.ledger_rows(call, "budget", got["budget"], rendering, index)]
        traces.append(json.dumps({"call": call["call"], "steps": got["steps"]}, ensure_ascii=False, sort_keys=True))
        steps: list[dict] = []
        hits = index.search_many(call["queries"], k=call["k"], kinds=call["kinds"], trace=steps.append)
        worker.append(json.dumps({"call": call["call"], "result": [[h.chunk_id, h.score, h.ranks] for h in hits], "steps": steps}, ensure_ascii=False, sort_keys=True))
    target = tmp_path / "structured-w20-s25"
    target.mkdir()
    (target / "ledger.jsonl.gz").write_bytes(rl.gz_bytes(rows))
    (target / "trace.jsonl.gz").write_bytes(rl.gz_bytes(traces))
    (tmp_path / "worker.jsonl").write_text("\n".join(worker) + "\n", encoding="utf-8")
    assert rl.check_dir(target, tmp_path / "worker.jsonl")["identical"]
    (tmp_path / "worker.jsonl").write_text("\n".join(worker[:1] + [worker[2], worker[1]] + worker[3:]).replace('"a#2"', '"x"', 1) + "\n", encoding="utf-8")
    assert not rl.check_dir(target, tmp_path / "worker.jsonl")["identical"]


def test_ledger_rows_take_the_parts_on_later_units_from_the_chunk(tmp_path, monkeypatch):
    monkeypatch.setitem(retrieval.RERANKERS, "fake", Reranker)
    monkeypatch.setattr(retrieval, "_SHARED", {})
    store = CorpusStore(tmp_path)
    units = [(f"p{i}", f"{i}쪽", "".join(chr(0xAC00 + (i * 997 + j) % 11172) for j in range(n))) for i, n in enumerate((700, 900))]  # as test_core_search_settings
    record, _ = store.put_raw(doc_id="guide-long", kind="guideline", title="긴 안내서", source="local_file", format="txt", content="\n".join(u[2] for u in units).encode(), citation="긴 안내서", authority=3)
    store.save_document(Document(record=record, parser="text", units=[Unit(*u) for u in units]))
    spec = RetrievalSpec(chunking="fixed-600", embedding_adapter="fixture-hash", embedding_ref="fixture", reranker_adapter="fake", reranker_ref="r", top_k=3)
    index = build_index(store, spec, embedder=HashEmbedder())
    assert any(c.more for c in index.chunks)  # a window over a page break carries the next page
    call = {"call": "c#1", "run": "c", "queries": ["x"], "k": 8, "kinds": None}
    part = {"hits": [index.evidence(c) for c in index.chunks], "paths": ["general"] * len(index.chunks)}  # as the search returns them: no `more`
    rows = rl.ledger_rows(call, "service", part, rl.Rendering(lambda hit: []), index)
    assert [r["more"] for r in rows] == [[list(m) for m in c.more] for c in index.chunks] and any(r["more"] for r in rows)
