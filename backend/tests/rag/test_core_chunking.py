"""The evidence structure (design 21 §3): chunks are spans of the stored text, cut by the document's own structure,
and an evidence id opens the paragraph it points at whatever the chunker."""
import pytest

from privframe.core.rag import chunking
from privframe.core.rag.chunking import Chunk, parse_evidence_id, structured
from privframe.core.rag.corpus import CorpusStore, Document, Unit
from privframe.core.rag.retrieval import HashEmbedder, RetrievalError, RetrievalSpec, build_index, fingerprint, listed_documents, read

SPEC = RetrievalSpec(embedding_adapter="fixture-hash", embedding_ref="fixture", reranker_adapter="none", reranker_ref=None, top_k=4, chunking="structured")

JUDGMENT = (
    "【원고, 상고인】 원고\n【피고, 피상고인】 피고\n【원심판결】 서울고법 2020. 1. 9. 선고 2019나300 판결\n【주    문】\n원심판결을 파기하고, 사건을 서울고등법원에 환송한다.\n\n"
    "【이    유】상고이유를 판단한다.\n  1. 초상권에 관한 법리\n사람은 누구나 자신의 얼굴을 함부로 촬영당하지 않을 권리를 가진다. " + "이 권리는 헌법상 보장된다. " * 12 + "\n"
    "  2. 이 사건의 판단\n  가. 원심은 피고의 촬영이 위법하지 않다고 판단하였다. 그 이유는 공개된 장소였다는 것이다.\n"
    "  나. 원심판결은 받아들일 수 없다. 공개된 장소라는 사정만으로 촬영이 정당화되지 않는다.\n  3. 결론\n  그러므로 원심판결을 파기한다.\n\n대법관 김○○(재판장) 이○○"
)
DECISION = (  # a commission decision as the API gives it: no line breaks, headings inside the running text
    "1. 배 경신청인은 2015. 5. 18. 영상정보의 제공을 요청하였다. 이에 위원회에 심의를 요청하였다.2. 판 단가. 관련 규정개인정보 보호법 제18조는 목적 외 제공을 제한한다."
    "나. 검토이 건 영상은 제3자의 얼굴을 포함한다. 따라서 가림 처리 후 제공하여야 한다.3. 결 론제공할 수 있다."
)


def doc(doc_id: str, kind: str, units: list[tuple[str, str, str]], title: str = "", **meta) -> Document:
    store_units = [Unit(u, label, text, meta.get(u, {})) for u, label, text in units]
    from privframe.core.rag.corpus import DocRecord

    record = DocRecord(doc_id=doc_id, kind=kind, title=title or doc_id, source="local_file", format="txt", sha256="0" * 64, size=1, fetched_at="2026-11-20", citation=title or doc_id, authority={"law": 1, "guideline": 3}.get(kind, 2))
    return Document(record=record, parser="text", units=store_units)


def test_a_chunk_is_a_span_of_the_stored_text_and_a_judgment_is_cut_at_its_own_numbering():
    document = doc("prec-1", "prec", [("판시사항", "판시사항", "[1] 초상권의 보호 범위\n[2] 공개된 장소에서의 촬영이 정당화되는지 여부(소극)"), ("참조조문", "참조조문", "헌법 제10조"), ("판례내용", "판례내용", JUDGMENT)], "대법원 2021. 4. 29. 선고 2020다1 판결")
    chunks = structured(document)
    for chunk in chunks:  # nothing is rewritten: every chunk is found again at its span
        assert document.unit(chunk.unit_id).text[chunk.start : chunk.end] == chunk.text
    assert [c.path for c in chunks] == ["[1]", "[2]", "주문", "이유 1.", "이유 2.가.", "이유 2.나.", "이유 3."]
    assert not any(c.unit_id == "참조조문" for c in chunks) and "대법관" not in chunks[-1].text and "【원고" not in "".join(c.text for c in chunks)
    reasons = {c.path: c for c in chunks}
    assert reasons["이유 1."].text.startswith("상고이유를 판단한다.")  # a lead-in too short to be found joins what it leads into
    assert reasons["이유 2.가."].text.startswith("2. 이 사건의 판단")  # a title with nothing under it joins the paragraph after it
    # what the text says about who is speaking: "원심은 …" is the lower court's view, "원심판결은 받아들일 수 없다" is this court's
    assert reasons["이유 2.가."].tags == ["원심"] and reasons["이유 2.나."].tags == []
    assert reasons["주문"].prefix == "대법원 2021. 4. 29. 선고 2020다1 판결 · 주문" and reasons["주문"].evidence_id == f"prec-1#판례내용@{reasons['주문'].start}"
    assert parse_evidence_id(reasons["주문"].evidence_id) == ("prec-1", "판례내용", reasons["주문"].start) and parse_evidence_id("pipa#제2조") == ("pipa", "제2조", None)


def test_headings_inside_running_text_count_only_when_they_continue_the_numbering():
    document = doc("ppc-1", "ppc", [("주문", "주문", "제공할 수 있다."), ("이유", "이유", DECISION), ("이의제기방법및기간", "이의제기방법및기간", "90일 이내")], "개인정보보호위원회 2020. 1. 1. 의결 제1호 (영상 제공에 관한 건)")
    chunks = structured(document)
    assert [c.path for c in chunks] == ["주문", "이유 1.", "이유 2.가.", "이유 2.나.", "이유 3."]  # "5. 18." of the date is not a heading; the appeal notice is not searched
    assert chunks[0].whole and chunks[0].evidence_id == "ppc-1#주문" and not chunks[1].whole
    assert chunks[2].text.startswith("2. 판 단가. 관련 규정")
    long_annex = "○ 첫째 사정이 인정됨" + "○ 다음 사정도 같은 취지로 보여짐" * 80
    pieces = chunking.pack(long_annex, 0, len(long_annex), 300)
    assert all(b - a <= 300 for a, b in pieces) and all(long_annex[a] == "○" for a, _ in pieces)  # an itemized text without sentence ends is cut before a bullet


def test_an_article_is_one_chunk_and_a_long_one_is_cut_between_its_paragraphs():
    short = "제2조(정의) 이 법에서 사용하는 용어의 뜻은 다음과 같다."
    long_article = "제18조(목적 외 이용ㆍ제공 제한)\n① " + "가" * 500 + ".\n② " + "나" * 500 + ". 다만, 그러하지 아니하다.\n1. 첫째 호\n2. 둘째 호\n③ " + "다" * 500 + "."
    document = doc("pipa", "law", [("제2조", "제2조(정의)", short), ("제18조", "제18조(목적 외 이용ㆍ제공 제한)", long_article)], "개인정보 보호법")
    chunks = structured(document)
    assert chunks[0].whole and chunks[0].evidence_id == "pipa#제2조" and chunks[0].prefix == "개인정보 보호법 제2조(정의)"
    cut = chunks[1:]
    assert [c.path for c in cut] == ["제1~2항", "제3항"] and cut[0].text.endswith("2. 둘째 호") and cut[1].text.startswith("③")  # 호 stay with their 항
    assert cut[1].evidence_id == f"pipa#제18조@{cut[1].start}" and cut[1].prefix == "개인정보 보호법 제18조(목적 외 이용ㆍ제공 제한) 제3항"


def test_a_guide_page_loses_its_footer_and_a_page_without_a_heading_continues_the_block_before_it():
    pages = [
        ("p1", "1쪽", "C O N T E N T S\n1. 필요성" + "·" * 60 + "1\n2. 적용대상" + "·" * 60 + "3"),
        ("p2", "2쪽", "사 례 번호판이 찍힌 영상\n자동차등록번호는 원칙적으로 개인정보가 아니다.\n다만 예외가 있다:\nⅠ. 안내서 개요 | 2"),
        ("p3", "3쪽", "소유주 정보와 쉽게 결합되는 경우에는 개인정보가 된다.\nⅠ. 안내서 개요 | 3"),
        ("p4", "4쪽", "참 고 이동형 기기의 유형\n착용형, 휴대형, 부착형이 있다.\nⅡ. 준수사항 | 4"),
    ]
    document = doc("guide", "guideline", pages, "이동형 안내서", **{u: {"page": i + 1} for i, (u, _, _) in enumerate(pages)})
    chunks = structured(document)
    assert [c.unit_id for c in chunks] == ["p2", "p4"]  # the contents page is dot leaders: nothing to find
    first, second = chunks
    assert "개요 |" not in first.text and first.text.endswith("개인정보가 된다.") and first.more == [["p3", 0, len("소유주 정보와 쉽게 결합되는 경우에는 개인정보가 된다.")]]
    assert first.prefix == "이동형 안내서 › Ⅰ. 안내서 개요 · 2쪽" and second.prefix == "이동형 안내서 › Ⅱ. 준수사항 · 4쪽" and second.whole


def make_store(tmp_path, documents: list[Document]) -> CorpusStore:
    store = CorpusStore(tmp_path / "corpus")
    for document in documents:
        body = "\n".join(u.text for u in document.units).encode()
        r = document.record
        record, _ = store.put_raw(doc_id=r.doc_id, kind=r.kind, title=r.title, source="local_file", format="txt", content=body, citation=r.citation, authority=r.authority, index=False)
        store.save_document(Document(record=record, parser="text", units=document.units))
    return store


def corpus(tmp_path) -> tuple[CorpusStore, RetrievalSpec]:
    law = doc("pipa", "law", [("제17조", "제17조(개인정보의 제공)", "개인정보처리자는 정보주체의 동의를 받은 경우 개인정보를 제3자에게 제공할 수 있다."), ("제99조", "제99조(벌칙)", "벌칙을 정한다.")], "개인정보 보호법")
    decisions = [
        doc(f"ppc-{n}", "ppc", [("주문", "주문", f"제{n}건: 영상을 제3자에게 제공할 때 얼굴을 가려야 한다."), ("이유", "이유", f"1. 배 경제{n}건의 신청인은 영상을 제3자에게 제공하려 한다. 보호법 제17조에 따른 동의가 없다.2. 판 단영상의 제3자 제공에는 동의가 필요하다.")], f"개인정보보호위원회 제{n}호")
        for n in range(1, 5)
    ]
    trail = doc("prec-trail", "prec", [("판례내용", "판례내용", "【주    문】\n항소를 기각한다.\n【이    유】\n영상 제공은 적법하다.")], "서울고법 2019나300")
    outside = doc("other", "law", [("제1조", "제1조(목적)", "다른 법이다.")], "다른 법")
    store = make_store(tmp_path, [law, *decisions, trail, outside])
    lists = tmp_path / "lists"
    lists.mkdir()
    (lists / "mini.yaml").write_text("id: mini\naliases: {보호법: pipa}\ndocuments:\n- {id: pipa, units: [제17조]}\n" + "".join(f"- id: ppc-{n}\n" for n in range(1, 5)) + "readable:\n- prec-trail\n", encoding="utf-8")
    return store, RetrievalSpec(**{**SPEC.__dict__, "corpus": "mini"})


def test_the_index_holds_the_documents_of_its_list_and_only_the_selected_units(tmp_path):
    store, spec = corpus(tmp_path)
    documents, chosen = listed_documents(store, spec, directory=tmp_path / "lists")
    assert {d.record.doc_id: [u.unit_id for u in d.units] for d in documents}["pipa"] == ["제17조"] and chosen.readable == ("prec-trail",)
    index = build_index(store, spec, embedder=HashEmbedder(), lists=tmp_path / "lists")
    assert index.documents == {"pipa", "ppc-1", "ppc-2", "ppc-3", "ppc-4"} and index.readable == {"prec-trail"} and not any(c.unit_id == "제99조" for c in index.chunks)
    # the chunker and the list are part of what an index is: change either and it is another index
    assert fingerprint(documents, spec, chosen) != fingerprint(documents, RetrievalSpec(**{**spec.__dict__, "chunking": "article-prefix"}), chosen)
    (tmp_path / "lists" / "mini.yaml").write_text((tmp_path / "lists" / "mini.yaml").read_text(encoding="utf-8") + "- other\n", encoding="utf-8")
    assert fingerprint(*reversed((spec, listed_documents(store, spec, directory=tmp_path / "lists")[0])), listed_documents(store, spec, directory=tmp_path / "lists")[1]) != index.fingerprint
    with pytest.raises(RetrievalError, match="색인 목록"):
        build_index(store, RetrievalSpec(**{**spec.__dict__, "corpus": "nowhere"}), embedder=HashEmbedder(), lists=tmp_path / "lists")


def test_one_search_takes_several_wordings_keeps_two_chunks_a_document_and_a_place_for_the_statute(tmp_path):
    store, spec = corpus(tmp_path)
    index = build_index(store, spec, embedder=HashEmbedder(), lists=tmp_path / "lists")
    hits = index.search_many(["영상을 제3자에게 제공할 때 동의", "얼굴을 가려야 하는가"])
    per_document: dict[str, int] = {}
    for hit in hits:
        per_document[hit.doc_id] = per_document.get(hit.doc_id, 0) + 1
    assert len(hits) <= 4 + 3 and max(n for d, n in per_document.items() if d != "pipa") <= 2
    assert any(h.evidence_id == "pipa#제17조" for h in hits)  # the article the decisions quote is among the results
    assert all(h.evidence_id and h.prefix for h in hits)
    with pytest.raises(RetrievalError, match="비어"):
        index.search_many(["  "])


def test_a_traced_search_returns_what_an_untraced_one_does_and_records_each_ranking(tmp_path):
    """Design 38 §6.1-4: the retrieval trace is a record only. Traced or not, twice, the results are the same."""
    store, spec = corpus(tmp_path)
    index = build_index(store, spec, embedder=HashEmbedder(), lists=tmp_path / "lists")
    queries = ["영상을 제3자에게 제공할 때 동의", "얼굴을 가려야 하는가"]
    plain = [repr(h) for h in index.search_many(queries)]
    steps: list[dict] = []
    traced = [repr(h) for h in index.search_many(queries, trace=steps.append)]
    assert traced == plain == [repr(h) for h in index.search_many(queries)]
    searches = [s for s in steps if s["step"] == "search"]
    assert [s["query"] for s in searches][:2] == queries and steps[-1]["step"] == "many"
    assert steps[-1]["result"] == [h.split("chunk_id='")[1].split("'")[0] for h in plain]
    first = searches[0]
    assert first["dense"] and first["bm25"] is not None and first["fused"] and first["reranked"] is None  # this index has no reranker
    assert first["result"] == [c for c, _ in first["fused"]][: len(first["result"])]


def test_two_wordings_that_find_the_same_article_give_it_one_place(tmp_path, monkeypatch):
    """The article was listed once per wording (the scores differ, so the two results were not equal): the second
    copy made a result give up its place and then took none, leaving the answer one short."""
    store, spec = corpus(tmp_path)
    index = build_index(store, spec, embedder=HashEmbedder(), lists=tmp_path / "lists")
    article = next(c for c in index.chunks if c.doc_id == "pipa")
    others = [c for c in index.chunks if c.doc_id != "pipa"]
    scores = iter((0.9, 0.4))

    def search(query, *, kinds=None, **_):
        if kinds:  # the search among statutes alone, once per wording
            return [index.evidence(article, next(scores))]
        return [index.evidence(c, 0.5) for c in others]  # the statute is not among the ranked results

    monkeypatch.setattr(index, "search", search)
    hits = index.search_many(["제3자 제공 동의", "얼굴을 가려야 하는가"])
    assert len(hits) == spec.top_k + 3 and [h.doc_id for h in hits].count("pipa") == 1


def test_an_evidence_id_opens_its_paragraph_with_the_ones_next_to_it_and_what_the_document_decided(tmp_path):
    store, spec = corpus(tmp_path)
    index = build_index(store, spec, embedder=HashEmbedder(), lists=tmp_path / "lists")
    second = next(c for c in index.chunks if c.doc_id == "ppc-2" and c.path == "이유 2.")
    page = read(index, store, second.evidence_id)
    assert page["mode"] == "paragraph" and page["citable"] and [i["target"] for i in page["items"]] == [False, True]
    assert page["items"][1]["evidence_id"] == second.evidence_id and page["items"][0]["path"] == "이유 1."
    assert page["header"][0].startswith("주문: 제2건")  # a sentence of the reasons is read with the order of its decision
    first = next(c for c in index.chunks if c.doc_id == "ppc-2" and c.path == "이유 1.")
    assert read(index, store, first.evidence_id)["links"] == ["pipa#제17조"]  # "보호법 제17조" can be opened: the list names the short form
    assert read(index, store, f"ppc-2#이유@{second.start + 5}")["items"][1]["evidence_id"] == second.evidence_id  # any position inside it
    outline = read(index, store, "ppc-2")
    assert outline["mode"] == "outline" and any(second.evidence_id in line for line in outline["outline"])
    assert [line for line in read(index, store, "개인정보 보호법")["outline"] if line.startswith("[")] == ["[pipa#제17조] 제17조(개인정보의 제공)"]
    unsearched = read(index, store, "pipa", "제99조")  # an article the list did not select can still be read
    assert unsearched["mode"] == "unit" and unsearched["items"][0]["evidence_id"] == "pipa#제99조"
    trail = read(index, store, "prec-trail")
    assert trail["citable"] is False  # another judgment of the case: read to follow it, never cited
    with pytest.raises(RetrievalError, match="이 색인의 문서가 아닙니다"):
        read(index, store, "other")


def test_chunks_of_an_index_built_before_spans_still_load():
    old = {"chunk_id": "pipa::제2조::0", "doc_id": "pipa", "unit_id": "제2조", "label": "제2조(정의)", "prefix": "개인정보 보호법 › 제2조(정의)", "text": "개인정보란 …", "kind": "law", "authority": 1, "citation": "개인정보 보호법"}
    chunk = Chunk(**old)
    assert chunk.evidence_id == "pipa#제2조" and chunk.indexed_text == "개인정보 보호법 › 제2조(정의)\n개인정보란 …"


def test_search_results_are_shown_whole_grouped_by_authority_with_what_can_be_opened(tmp_path):
    from privframe.core.analyst import knowledge
    from privframe.core.analyst.agents.analyst import _queries
    from privframe.core.rag.retrieval import law_names, linked_articles

    store, spec = corpus(tmp_path)
    index = build_index(store, spec, embedder=HashEmbedder(), lists=tmp_path / "lists")
    hits = index.search_many(["신청인은 영상을 제3자에게 제공하려 한다. 보호법 제17조에 따른 동의가 없다", "개인정보처리자는 정보주체의 동의를 받은 경우 제3자에게 제공"])
    text = knowledge.format_hits(hits, lambda hit: linked_articles(hit.text, law_names(index, store, hit.kind), store))
    assert text.splitlines()[0].startswith("규범 1 · 해석 ") and "[규범]" in text and "[해석]" in text and text.index("[규범]") < text.index("[해석]")
    assert "[pipa#제17조] 개인정보 보호법 제17조(개인정보의 제공)" in text and "↳ 여기 나오는 조문(열 수 있음): [pipa#제17조]" in text
    paragraph = next(h for h in hits if h.path == "이유 1.")
    made = knowledge.make_evidence(paragraph.doc_id, paragraph.unit_id, paragraph.citation, paragraph.label, paragraph.kind, paragraph.authority, paragraph.text, ref=paragraph.evidence_id, at=paragraph.start, path=paragraph.path)
    assert made["id"] == paragraph.evidence_id and made["unit_id"] == "이유" and made["label"].endswith("이유 1.") and made["at"] == paragraph.start
    assert knowledge.format_hits([]).startswith("검색 결과가 없습니다")
    # one call takes up to four wordings; a single `query` is still read
    assert _queries({"queries": [" 동의  없는 제공 ", "동의 없는 제공", "a", "b", "c", "d"]}) == ["동의 없는 제공", "a", "b", "c"] and _queries({"query": "x"}) == ["x"]
    # the budget reads the raw arguments: one string is one query, not one per character (design 27 §27.8)
    assert _queries({"queries": " 동의 없는  제공 "}) == ["동의 없는 제공"]


def test_the_search_budget_counts_only_the_searches_that_ran():
    """A refused call (its arguments did not fit the tool), a call blocked by a budget and a failed search spent
    nothing: counted, the corrected call was blocked as a repeat of a search that never happened (design 27 §27.11)."""
    from langchain_core.messages import AIMessage, ToolMessage

    from privframe.core.analyst.agents.analyst import _searched_before

    def call(i: str, queries) -> dict:
        return {"name": "search_law", "args": {"queries": queries}, "id": i, "type": "tool_call"}

    messages = [
        AIMessage(content="", tool_calls=[call("a", ["거절된 질의"])]), ToolMessage("Error invoking tool 'search_law' …", tool_call_id="a", name="search_law", status="error"),
        AIMessage(content="", tool_calls=[call("b", ["막힌 질의"])]), ToolMessage("검색 예산이 끝났습니다", tool_call_id="b", name="search_law", status="error", additional_kwargs={"blocked": True}),
        AIMessage(content="", tool_calls=[call("c", "실행된 질의"), call("d", ["같은 턴의 질의"]), call("e", ["지금 질의"])]), ToolMessage("규범 1 — 1건", tool_call_id="c", name="search_law"),
    ]  # fmt: skip
    last = messages[-2]
    # earlier calls of this turn are counted while they run (no result yet); the refused and the blocked ones are not
    assert _searched_before(messages, last, 2) == ["실행된 질의", "같은 턴의 질의"]

