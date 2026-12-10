"""Design 40 step 4 aggregation: reading order, first key position, bootstrap (no corpus, no model).
Run: uv run --no-sync python -m pytest -q experiments/privframe-rag-v1/chunking/scripts/test_offline.py"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import offline  # noqa: E402
from span_cover import Alternative, Bundle, Span, Table  # noqa: E402

SPAN = Span("law", "pipa", "제2조", 10, 20, "가" * 10)
BUNDLE = Bundle("R01", ("PIPA-2",), "PIPA", (Alternative("PIPA-2", ("law",)),))
TABLE = Table(1, "t", {"law": SPAN}, [BUNDLE])


def row(call, rank, authority, doc="prec", unit="u", start=0, end=10, rendered=100, view="budget"):
    return {"run": "r", "call": call, "rank": rank, "authority": authority, "doc": doc, "unit": unit, "start": start, "end": end, "more": [], "renderedChars": rendered, "view": view, "chunk_id": f"{doc}{rank}"}


def test_reading_order_groups_by_authority_then_rank():
    rows = [row("c", 1, 2), row("c", 2, 1), row("c", 3, 3), row("c", 4, 1)]
    assert [r["rank"] for r in offline.reading_order(rows)] == [2, 4, 1, 3]


def test_first_key_position_counts_what_is_read_before_it():
    rows = [row("c#1", 1, 2, rendered=50), row("c#1", 2, 1, doc="pipa", unit="제2조", start=0, end=30, rendered=70), row("c#1", 3, 1, rendered=40)]
    # reading order: rank 2 (규범) first → nothing before it
    assert offline.first_key_position(rows, "budget", {"r": [BUNDLE]}, TABLE) == [0]
    rows[1]["authority"] = 3
    assert offline.first_key_position(rows, "budget", {"r": [BUNDLE]}, TABLE) == [41 + 51]  # rank 3 (규범), rank 1 (해석), then it
    assert offline.first_key_position(rows, "service", {"r": [BUNDLE]}, TABLE) == []


def test_bootstrap_of_identical_conditions_is_zero():
    judged = [{"run": {"run": f"r{i}"}, "delivered": i % 2 == 0} for i in range(20)]
    assert offline.bootstrap(judged, judged) == {"low": 0.0, "high": 0.0, "resamples": offline.BOOTSTRAP, "seed": offline.SEED}
