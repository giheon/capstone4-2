"""Design 40: replay search tool calls through whatever `privframe` is importable and write what came back.

Kept to what the code before design 40 already had (build_index, Index.search_many with a trace), so the
regression gate can run the same file against the commit before the change (its worktree first on PYTHONPATH)
and against the changed code, on the same built index, and compare the two outputs byte for byte.
One output line per call: the call id, the result (chunk id, score, ranks) and every trace record.
Usage: python replay_worker.py --chunker structured --calls <calls.jsonl> [--only <ids.txt>] --out <out.jsonl>
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
from privframe.core.infra.settings import CoreSettings
from privframe.core.rag.corpus import CorpusStore
from privframe.core.rag.retrieval import RetrievalSpec, build_index, fingerprint, listed_documents

PROFILE = "service-yolo-plate-fusion-v8"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--chunker", required=True)
    parser.add_argument("--calls", action="append", required=True)
    parser.add_argument("--only", help="call ids to replay, one per line")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    settings = CoreSettings()
    directory = settings.pipeline_dir
    spec = RetrievalSpec.from_profile(resolve(load_catalog(directory), load_profile(directory, PROFILE), {"rag.chunking": args.chunker}))
    store = CorpusStore(settings.data_dir / "corpus")
    documents, chosen = listed_documents(store, spec)
    digest = fingerprint(documents, spec, chosen)
    if not (store.index_dir / digest / "meta.json").exists():
        raise SystemExit(f"색인 {digest}이(가) 없습니다: 회귀 관문은 이미 만든 색인에서만 돈다.")
    index = build_index(store, spec, device=settings.torch_device)
    wanted = set(Path(args.only).read_text(encoding="utf-8").split()) if args.only else None
    calls = [json.loads(line) for path in args.calls for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    calls = [c for c in calls if wanted is None or c["call"] in wanted]
    started = time.perf_counter()
    with open(args.out, "w", encoding="utf-8") as out:
        for n, call in enumerate(calls, 1):
            steps: list[dict] = []
            hits = index.search_many(call["queries"], k=call.get("k"), kinds=call.get("kinds"), trace=steps.append)
            out.write(json.dumps({"call": call["call"], "result": [[h.chunk_id, h.score, h.ranks] for h in hits], "steps": steps}, ensure_ascii=False, sort_keys=True) + "\n")
            if n % 20 == 0:
                print(f"  {n}/{len(calls)} · {time.perf_counter() - started:.0f}s", flush=True)
    print(json.dumps({"index": index.fingerprint, "calls": len(calls), "seconds": round(time.perf_counter() - started, 1)}), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
