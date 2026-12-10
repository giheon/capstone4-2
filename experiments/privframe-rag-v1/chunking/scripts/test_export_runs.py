"""Design 40 §8 (span_cover table, live rows): a get_document block counts as delivered; an authority registered with a
use other than "supports" stays out of the citation rate."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import export_runs as er  # noqa: E402
import span_cover as sc  # noqa: E402


def places() -> er.Places:
    positions = {
        "pipa::제1조::0": {"chunk_id": "pipa::제1조::0", "doc": "pipa", "kind": "law", "unit": "제1조", "start": 0, "end": 10, "more": []},
        "prec-1::판결요지::0": {"chunk_id": "prec-1::판결요지::0", "doc": "prec-1", "kind": "prec", "unit": "판결요지", "start": 0, "end": 6, "more": []},
        "prec-1::판결요지::4": {"chunk_id": "prec-1::판결요지::4", "doc": "prec-1", "kind": "prec", "unit": "판결요지", "start": 4, "end": 10, "more": []},
    }
    return er.Places(positions, lambda doc, unit: 50 if unit == "참조조문" else None, 3200)


def test_reads_and_supports_become_ledger_rows():
    messages = [
        {"type": "tool", "name": "get_document", "toolCallId": "t1", "content": "판결 · 해석\n\n[prec-1#판결요지@4] 판결요지 ◀ 요청한 단락\n본문\n\n[prec-1#참조조문] 참조조문\n…\n↳ 여기 나오는 조문(열 수 있음): [pipa#제1조]"},
        {"type": "tool", "name": "get_document", "toolCallId": "t2", "status": "error", "content": "열람 실패: 없음"},
    ]
    final = {"analyses": [{"id": "A-1", "authorities": [{"evidence_id": "pipa#제1조", "use": "supports"}, {"evidence_id": "prec-1#판결요지@0", "use": "distinguished"}]}]}
    rows = er.ledger("x/R01-t1", messages, [{"call": "c1", "result": ["pipa::제1조::0"]}], final, places())
    assert [(r["view"], r["chunk_id"]) for r in rows] == [("search", "pipa::제1조::0"), ("read", "prec-1::판결요지::4"), ("read", None), ("supports", "pipa::제1조::0")]
    assert rows[1]["start"] == 4 and rows[2]["placed"] == "unit" and (rows[2]["start"], rows[2]["end"]) == (0, 50)


def test_a_read_block_alone_delivers_the_bundle():
    spans = {"s": sc.Span("s", "prec-1", "판결요지", 5, 9, "가나다라")}
    table = sc.Table(1, "x", spans, [sc.Bundle("R01", ("PREC-1",), "PREC", (sc.Alternative("PREC-1", ("s",)),))])
    run = {"run": "x/R01-t1", "item": "R01", "variant": None}
    read = {"run": "x/R01-t1", "view": "received", "doc": "prec-1", "unit": "판결요지", "start": 4, "end": 10, "more": [], "chunk_id": "prec-1::판결요지::4"}
    assert sc.judge_runs([run], [read], "received", table)[0]["delivered"]
    assert not sc.judge_runs([run], [], "supports", table)[0]["delivered"]
