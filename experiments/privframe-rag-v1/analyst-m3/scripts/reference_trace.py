"""Design 38 §5.1 E-R ㉯: the search trace of the set's fixed reference queries (free: the local index only).

E-R splits each "searched, not delivered" (②) authority by the search records: ㉯ = not in the pool of any of the
analyst's queries but in the pool of a fixed reference query (`evalsets/privframe-rag-v1/R0n/retrieval_queries.yaml`,
written from the card alone). This runs each reference query once through the path the analyst's search_law takes
(`search_many([query], k=top_k, kinds=None)` on the profile's index, trace on) and keeps the trace in the same form as
<case>/analyst/retrieval-trace.jsonl. It runs everything twice and stops if the two traces differ.

Writes 38-records/measurement/reference-trace.jsonl (one line per query) and reference-trace.meta.json.

Usage (repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/analyst-m3/scripts/reference_trace.py
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
from paths import GOLD  # noqa: E402

MEASUREMENT = HERE.parent / "38-records" / "measurement"
PROFILE = "service-yolo-plate-fusion-v5"
ITEMS = ("R01", "R02", "R03", "R04")


def traced(index: Any, item: str, query: str, k: int) -> dict[str, Any]:
    steps: list[dict[str, Any]] = []
    found = index.search_many([query], k=k, kinds=None, trace=steps.append)
    return {"item": item, "queries": [query], "k": k, "kinds": None, "steps": steps, "result": [{"chunk": h.chunk_id, "evidence": h.evidence_id, "doc": h.doc_id} for h in found]}


def main() -> int:
    from privframe.core.infra.settings import CoreSettings
    from privframe.harness.corpus import open_index, spec_for

    settings = CoreSettings()
    spec, _, _ = spec_for(settings, PROFILE, None)
    index = open_index(settings, PROFILE)
    files = {item: GOLD / item / "retrieval_queries.yaml" for item in ITEMS}
    queries = {item: yaml.safe_load(path.read_text(encoding="utf-8"))["queries"] for item, path in files.items()}
    k = spec.top_k
    runs = [[traced(index, item, q, k) for item in ITEMS for q in queries[item]] for _ in range(2)]
    if json.dumps(runs[0], ensure_ascii=False) != json.dumps(runs[1], ensure_ascii=False):
        print("두 번 돌린 기록이 다르다: 멈춤")
        return 1
    MEASUREMENT.mkdir(parents=True, exist_ok=True)
    with (MEASUREMENT / "reference-trace.jsonl").open("w", encoding="utf-8") as out:
        for row in runs[0]:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
    meta = {
        "profile": PROFILE, "indexFingerprint": index.fingerprint,"k": k, "mode": spec.mode, "reranker": f"{spec.reranker_adapter}:{spec.reranker_ref}",
        "queries": {item: len(q) for item, q in queries.items()},
        "queryFiles": {item: hashlib.sha256(path.read_bytes()).hexdigest()[:16] for item, path in files.items()},
        "deterministic": True,
    }  # fmt: skip
    (MEASUREMENT / "reference-trace.meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(meta, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
