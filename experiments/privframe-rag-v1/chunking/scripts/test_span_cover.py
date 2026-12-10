"""Design 40 §8: the span_cover judgement table, the metrics and the §6 decision rule (no corpus, no model).
Run: uv run --no-sync pytest -q experiments/privframe-rag-v1/chunking/scripts/test_span_cover.py"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import span_cover as sc  # noqa: E402
from span_cover import Alternative, Bundle, Span, Table, Tally, Union, decide, judge, pieces_of  # noqa: E402

LAW = "가" * 10 + " " + "나" * 9  # 20 characters, 19 that count
SHORT = "다" * 10
LONG = "라" * 100


def table(*bundles: Bundle, **spans: Span) -> Table:
    return Table(1, "test", dict(spans), list(bundles))


SPANS = {
    "law": Span("law", "pipa", "제2조", 10, 30, LAW),
    "law2": Span("law2", "pipa", "제2조", 40, 50, SHORT),
    "prec": Span("prec", "prec-167838", "판결요지", 4, 14, SHORT),
    "page": Span("page", "guide", "p2", 10, 30, "마" * 20),
    "long": Span("long", "guide", "p9", 0, 100, LONG),
    "short": Span("short", "guide", "p8", 0, 10, SHORT),
    "gap": Span("gap", "pipa", "제3조", 0, 9, "가나다\n\n 라마바"),  # 9 characters, 6 that count
}


def row(doc, unit, start, end, more=(), path="general", call="c#1", rank=1, body=None):
    return {"call": call, "run": "r", "view": "service", "rank": rank, "chunk_id": f"{doc}::{unit}::{start}", "doc": doc, "unit": unit,
            "start": start, "end": end, "more": [list(m) for m in more], "path": path, "bodyNonSpace": body if body is not None else end - start}  # fmt: skip


def verdict(bundle: Bundle, *rows) -> dict:
    t = table(bundle, **SPANS)
    return judge(bundle, t, Union.of(p for n, r in enumerate(rows) for p in pieces_of(r, n)))


ONE = Bundle("R01", ("PIPA-2",), "PIPA", (Alternative("PIPA-2", ("law",)),))


def test_another_paragraph_of_the_same_article_is_not_delivered():
    v = verdict(ONE, row("pipa", "제2조", 40, 60))
    assert not v["delivered"] and v["ratio"] == 0


def test_a_case_named_by_its_number_elsewhere_is_not_delivered():
    prec = Bundle("R01", ("PREC",), "PREC", (Alternative("PREC", ("prec",)),))
    v = verdict(prec, row("guide", "p1", 0, 500))  # another document that cites the case number
    assert not v["delivered"]


def test_two_adjoining_chunks_deliver_but_do_not_preserve():
    v = verdict(ONE, row("pipa", "제2조", 0, 20), row("pipa", "제2조", 20, 60, rank=2))
    assert v["delivered"]
    kept = sc.preserved(table(ONE, **SPANS), [row("pipa", "제2조", 0, 20), row("pipa", "제2조", 20, 60)])
    assert kept["perSpan"]["law"]["preserved"] is False


def test_part_of_a_span_is_not_delivered_and_its_ratio_is_kept():
    v = verdict(ONE, row("pipa", "제2조", 10, 20))
    assert not v["delivered"] and v["ratio"] == pytest.approx(10 / 19)


def test_alternatives_of_different_length_take_the_higher_ratio():
    both = Bundle("R02", ("GUIDE",), "GUIDE", (Alternative("long", ("long",)), Alternative("short", ("short",))))
    v = verdict(both, row("guide", "p9", 0, 50), row("guide", "p8", 0, 8))  # 50 of 100 characters, 8 of 10
    assert not v["delivered"] and v["ratio"] == pytest.approx(0.8)


def test_and_with_one_side_only_fails():
    pair = Bundle("R01", ("PIPA-2",), "PIPA", (Alternative("PIPA-2", ("law", "law2")),))
    assert not verdict(pair, row("pipa", "제2조", 0, 35))["delivered"]
    assert verdict(pair, row("pipa", "제2조", 0, 35), row("pipa", "제2조", 38, 55))["delivered"]


def test_statute_places_count():
    v = verdict(ONE, row("pipa", "제2조", 0, 40, path="statute"))
    assert v["delivered"] and v["alternatives"][0]["spans"][0]["first"].path == "statute"


def test_a_span_on_a_later_unit_of_the_chunk_counts():
    page = Bundle("R01", ("GUIDE",), "GUIDE", (Alternative("GUIDE", ("page",)),))
    assert verdict(page, row("guide", "p1", 0, 5, more=[("p2", 0, 50)]))["delivered"]


def test_overlap_counts_once_for_recall_and_twice_for_precision():
    t = table(ONE, **SPANS)
    calls = [{"call": "fixed/R01#1", "item": "R01", "number": 1}]
    rows = [row("pipa", "제2조", 0, 30, call="fixed/R01#1"), row("pipa", "제2조", 10, 40, call="fixed/R01#1", rank=2)]
    got = sc.fixed_scores(rows, "service", t, calls, [{"item": "R01", "number": 1, "bundles": ["PIPA-2"]}])
    q = got["perQuery"][0]
    assert q["recall"] == 1.0 and q["keyCovered"] == 19 and q["body"] == 60 and q["precision"] == pytest.approx(19 / 60)


def test_queries_without_bundles_are_left_out_and_counted():
    t = table(ONE, **SPANS)
    calls = [{"call": "fixed/R01#1", "item": "R01", "number": 1}, {"call": "fixed/R01#2", "item": "R01", "number": 2}]
    got = sc.fixed_scores([], "service", t, calls, [{"item": "R01", "number": 1, "bundles": ["PIPA-2"]}, {"item": "R01", "number": 2, "bundles": []}])
    assert got["queries"] == 1 and got["withoutBundles"] == 1 and got["recall"] == 0


def test_a_header_alone_is_not_original_text():
    # a chunk whose header names 제2조 but whose text is another range: only coordinates count
    v = verdict(ONE, {**row("pipa", "제2조", 60, 90), "headerChars": 40})
    assert not v["delivered"]


def test_whitespace_between_chunks_or_stripped_at_an_edge_is_corrected():
    gap = Bundle("R03", ("PIPA-3",), "PIPA", (Alternative("PIPA-3", ("gap",)),))
    v = verdict(gap, row("pipa", "제3조", 0, 3), row("pipa", "제3조", 6, 9, rank=2))  # the newlines and the space are in no chunk
    assert v["delivered"] and v["alternatives"][0]["chars"] == 6


def test_a_span_outside_the_index_is_not_preserved():
    kept = sc.preserved(table(ONE, **SPANS), [row("pipa", "제5조", 0, 100)])
    assert kept["perSpan"]["law"] == {"preserved": False, "chunk": None}
    whole = sc.preserved(table(ONE, **SPANS), [row("pipa", "제2조", 5, 35)])
    assert whole["perSpan"]["law"]["preserved"] is True


def test_an_opened_paragraph_counts_as_delivered():
    assert verdict(ONE, row("pipa", "제2조", 0, 100, path="read"))["delivered"]


def test_runs_without_a_call_stay_in_the_denominator():
    t = table(ONE, **SPANS)
    runs = [{"run": "r", "item": "R01"}, {"run": "silent", "item": "R01"}]
    judged = sc.judge_runs(runs, [row("pipa", "제2조", 0, 40)], "service", t)
    assert [j["delivered"] for j in judged] == [True, False] and sc.tally(judged).m == 0.5


def test_a_run_is_judged_on_the_union_of_its_calls():
    pair = Bundle("R01", ("PIPA-2",), "PIPA", (Alternative("PIPA-2", ("law", "law2")),))
    t = table(pair, **SPANS)
    rows = [row("pipa", "제2조", 0, 35, call="r#1"), row("pipa", "제2조", 38, 55, call="r#2")]
    assert sc.judge_runs([{"run": "r", "item": "R01"}], rows, "service", t)[0]["delivered"]
    other_view = [{**r, "view": "budget"} for r in rows[1:]] + rows[:1]
    assert not sc.judge_runs([{"run": "r", "item": "R01"}], other_view, "service", t)[0]["delivered"]


# ---------- §6 decision rule ----------


def made(delivered_by_pair: dict[tuple[str, str], int], kinds: dict[str, int], runs: int = 8, total: int = 100) -> Tally:
    by_kind = {k: (kinds.get(k, 0), 1) for k in sc.KINDS}
    return Tally(total, sum(delivered_by_pair.values()), by_kind, {p: (d, runs) for p, d in delivered_by_pair.items()})


PAIRS = [("R01", f"b{i}") for i in range(6)]


def test_three_points_three_pairs_and_no_kind_losing_two_is_better():
    base = made(dict.fromkeys(PAIRS, 0), {"statute": 0})
    new = made({**dict.fromkeys(PAIRS, 0), PAIRS[0]: 1, PAIRS[1]: 1, PAIRS[2]: 1}, {"statute": 3})
    d = decide(base, new)
    assert d["verdict"] == "개선" and d["newOverBase"]["mGainPp"] == 3.0
    assert decide(new, base)["verdict"] == "나빠짐"


def test_less_than_three_points_is_no_difference():
    base = made(dict.fromkeys(PAIRS, 0), {})
    new = made({**dict.fromkeys(PAIRS, 0), PAIRS[0]: 1, PAIRS[1]: 1}, {"statute": 2})
    assert decide(base, new)["verdict"] == "차이 확인 안 됨"


def test_pairs_must_rise_at_least_twice_as_often_as_they_fall():
    base = made({**dict.fromkeys(PAIRS, 1)}, {"statute": 6})
    new = made({PAIRS[0]: 4, PAIRS[1]: 2, PAIRS[2]: 2, PAIRS[3]: 2, PAIRS[4]: 0, PAIRS[5]: 0}, {"statute": 10})  # 4 more runs: 4 pairs rose, 2 fell
    d = decide(base, new)
    assert d["newOverBase"]["pairsRose"] == 4 and d["newOverBase"]["pairsFell"] == 2 and d["newOverBase"]["rule2"]
    tight = made({PAIRS[0]: 5, PAIRS[1]: 2, PAIRS[2]: 2, PAIRS[3]: 0, PAIRS[4]: 0, PAIRS[5]: 1}, {"statute": 10})  # 3 rose, 2 fell
    assert not decide(base, tight)["newOverBase"]["rule2"] and decide(base, tight)["verdict"] == "차이 확인 안 됨"


def test_a_kind_losing_two_blocks_better():
    base = made(dict.fromkeys(PAIRS, 0), {"statute": 2, "guide": 0})
    new = made({**dict.fromkeys(PAIRS, 0), PAIRS[0]: 2, PAIRS[1]: 2, PAIRS[2]: 2}, {"statute": 0, "guide": 6})
    d = decide(base, new)
    assert d["newOverBase"]["rule1"] and d["newOverBase"]["rule2"] and not d["newOverBase"]["rule3"] and d["verdict"] == "차이 확인 안 됨"


def test_conditions_on_other_runs_cannot_be_compared():
    with pytest.raises(ValueError):
        decide(made(dict.fromkeys(PAIRS, 0), {}), made(dict.fromkeys(PAIRS, 0), {}, total=99))


# ---------- the real table ----------


def test_the_pinned_table_loads_and_every_bundle_of_a_turn_is_there():
    t = sc.load_table()
    assert len(t.bundles) == 42 and len(t.spans) == 28 and sum(len(b.alternatives) for b in t.bundles) == 64
    assert {b.kind_group for b in t.bundles} == set(sc.KINDS)
    assert all(s.chars > 0 for s in t.spans.values())
    assert len(sc.relevance()) == 32


def test_the_verdict_table_is_the_same_file_when_made_again():
    t = table(ONE, **SPANS)
    judged = sc.judge_runs([{"run": "r", "item": "R01", "turn": 1}], [row("pipa", "제2조", 0, 40)], "service", t)
    assert sc.verdict_csv("s", "c", "service", judged) == sc.verdict_csv("s", "c", "service", sc.judge_runs([{"run": "r", "item": "R01", "turn": 1}], [row("pipa", "제2조", 0, 40)], "service", t))


def test_coordinates_come_from_the_position_table():
    page = Bundle("R01", ("GUIDE",), "GUIDE", (Alternative("GUIDE", ("page",)),))
    t = table(page, **SPANS)
    ledger = [row("guide", "p1", 0, 5)]  # a format-1 ledger row: the chunk's part on p2 was not written
    positions = {ledger[0]["chunk_id"]: {"chunk_id": ledger[0]["chunk_id"], "doc": "guide", "unit": "p1", "start": 0, "end": 5, "more": [["p2", 0, 50]]}}
    assert not sc.judge_runs([{"run": "r", "item": "R01"}], ledger, "service", t)[0]["delivered"]
    assert sc.judge_runs([{"run": "r", "item": "R01"}], sc.placed(ledger, positions), "service", t)[0]["delivered"]
    with pytest.raises(SystemExit):
        sc.placed([row("guide", "p1", 0, 6)], {ledger[0]["chunk_id"].replace("0", "0"): positions[ledger[0]["chunk_id"]]})


def test_an_output_check_failure_is_a_sample_and_other_failures_are_technical():
    assert not sc.technical_failure({"status": "COMPLETED"})
    assert not sc.technical_failure({"status": "FAILED", "error": "출력 검증 실패: 모자이크한 대상의 노출 (전체 프레임 · 화면 전체)"})
    assert sc.technical_failure({"status": "FAILED", "error": "VideoError: ffprobe 실행 파일을 찾을 수 없습니다."})
    assert sc.technical_failure({"status": "TIMEOUT"})
