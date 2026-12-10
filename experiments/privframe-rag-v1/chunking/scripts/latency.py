"""Design 40 §5.4: search latency per chunker, no cache (free; run with the GPU to itself, after the live runs and the
replays), and the index size and build time.

For each chunker: the index of step 2 with the service's own search (Index.search_many, default settings, no memo:
the service has no cache), the fixed queries (32 calls of one query) and the record-eval calls (135 calls as the
analyst sent them), one after another. The first WARMUP calls are run and not timed. Each call is timed with CUDA
synchronised before and after. Reported: median · p90 · mean milliseconds per call, per set; GPU peak memory; the
processes on the GPU at the start (a measurement with another GPU process running is marked); the index's size on
disk, chunk count and build seconds (its meta.json).
Writes 40-records/analysis/latency-<name>.json. Nothing is overwritten.
Usage (repository root):
  PYTHONUTF8=1 HF_HUB_OFFLINE=1 uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/latency.py --name step4
"""
from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import span_cover as sc  # noqa: E402
from offline import CHUNKERS  # noqa: E402
from replay_ledger import PROFILE  # noqa: E402

RECORDS = sc.RECORDS
WARMUP = 3
SETS = ("fixed", "record-eval")


def gpu_processes() -> list[str]:
    out = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,process_name", "--format=csv,noheader"], capture_output=True, text=True).stdout
    return [line.strip() for line in out.splitlines() if line.strip()]


def folder_bytes(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def measure(chunker: str) -> dict[str, Any]:
    import torch

    from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
    from privframe.core.infra.settings import CoreSettings
    from privframe.core.rag.corpus import CorpusStore
    from privframe.core.rag.retrieval import RetrievalSpec, build_index, embedder_for, reranker_for

    core = CoreSettings()
    spec = RetrievalSpec.from_profile(resolve(load_catalog(core.pipeline_dir), load_profile(core.pipeline_dir, PROFILE), {"rag.chunking": chunker}))
    store = CorpusStore(core.data_dir / "corpus")
    index = build_index(store, spec, device=core.torch_device)
    index._embedder = embedder_for(spec.embedding_adapter, spec.embedding_ref, core.torch_device, dict(spec.embedding_options))
    index._rerankers[f"{spec.reranker_adapter}:{spec.reranker_ref}"] = reranker_for(spec.reranker_adapter, spec.reranker_ref, core.torch_device)
    meta = json.loads((index.directory / "meta.json").read_text(encoding="utf-8"))
    torch.cuda.reset_peak_memory_stats()
    others = gpu_processes()
    result: dict[str, Any] = {"index": index.fingerprint, "chunks": meta.get("chunks"), "indexBytes": folder_bytes(index.directory), "buildSeconds": meta.get("seconds"), "gpuAtStart": others, "sets": {}}
    for set_name in SETS:
        calls = [json.loads(x) for x in (sc.SETUP / f"calls-{set_name}.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
        times = []
        for n, call in enumerate(calls):
            torch.cuda.synchronize()
            started = time.perf_counter()
            index.search_many(list(call["queries"]), k=call.get("k") or 8, kinds=call.get("kinds"))
            torch.cuda.synchronize()
            if n >= WARMUP or set_name != SETS[0]:
                times.append((time.perf_counter() - started) * 1000)
        times.sort()
        queries = sum(len(c["queries"]) for c in calls[WARMUP if set_name == SETS[0] else 0 :])
        result["sets"][set_name] = {"calls": len(times), "queries": queries, "medianMs": round(statistics.median(times), 1), "p90Ms": round(times[int(0.9 * (len(times) - 1))], 1),
                                    "meanMs": round(statistics.fmean(times), 1), "msPerQuery": round(sum(times) / queries, 1) if queries else None}  # fmt: skip
    result["gpuPeakMiB"] = round(torch.cuda.max_memory_allocated() / 2**20)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True)
    parser.add_argument("--chunker", action="append", help="한 청커만 (프로세스마다 하나씩 돌리면 모델 적재가 서로 섞이지 않는다)")
    args = parser.parse_args()
    out_path = RECORDS / "analysis" / f"latency-{args.name}.json"
    data: dict[str, Any] = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {"design": "40 §5.4 지연(캐시 없음) · 색인 크기 · 시간", "chunkers": {}}
    for chunker in args.chunker or list(CHUNKERS):
        if chunker in data["chunkers"]:
            raise SystemExit(f"{chunker}은(는) 이미 재었습니다 ({out_path.name}). 결과는 덮어쓰지 않습니다.")
        data["chunkers"][chunker] = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), **measure(chunker)}
        print(chunker, json.dumps(data["chunkers"][chunker]["sets"], ensure_ascii=False), "· 다른 GPU 프로세스", len(data["chunkers"][chunker]["gpuAtStart"]) - 1, flush=True)
        out_path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
