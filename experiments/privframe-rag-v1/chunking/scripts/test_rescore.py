"""Design 40 §10.3: the rescoring options (merge, kinds, partial cover) change only what they say."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import rescore as r  # noqa: E402
import span_cover as sc  # noqa: E402


def table() -> sc.Table:
    spans = {"a": sc.Span("a", "pipa", "제1조", 0, 4, "가나다라"), "b": sc.Span("b", "guide", "p1", 0, 4, "마바사아")}
    bundles = [sc.Bundle("R01", ("PIPA-1",), "PIPA", (sc.Alternative("PIPA-1", ("a",)),)), sc.Bundle("R01", ("GUIDE-1",), "GUIDE", (sc.Alternative("GUIDE-1", ("b",)),))]
    return sc.Table(1, "x", spans, bundles)


def test_default_options_leave_the_table_and_judgements_alone():
    t = table()
    options = r.Options()
    assert options.default and options.table(t).bundles == t.bundles
    judged = [{"delivered": False, "ratio": 0.9}]
    assert options.judged(judged) == judged


def test_kinds_keep_only_those_bundles():
    assert [b.id for b in r.Options(kinds=["statute"]).table(table()).bundles] == ["PIPA-1"]


def test_a_merged_bundle_is_delivered_when_any_member_alternative_is():
    t = r.Options(merge=[{"item": "R01", "groups": ["PIPA-1", "GUIDE-1"]}]).table(table())
    assert [b.id for b in t.bundles] == ["PIPA-1|GUIDE-1"]
    union = sc.Union.of([sc.Piece("guide", "p1", 0, 4)])
    assert sc.judge(t.bundles[0], t, union)["delivered"]
    assert r.mapped("R01", ["GUIDE-1"], t) == ["PIPA-1|GUIDE-1"]


def test_min_ratio_counts_a_partial_cover():
    judged = [{"delivered": False, "ratio": 0.8}, {"delivered": False, "ratio": 0.5}]
    assert [j["delivered"] for j in r.Options(min_ratio=0.8).judged(judged)] == [True, False]
