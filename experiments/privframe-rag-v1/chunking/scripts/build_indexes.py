"""Design 40 §2 step 2: build the four chunkers' indexes the way the service does (free, local GPU).

Each spec is the default profile with only rag.chunking overridden, resolved by the same code as a run, so the
fingerprint here is the one a run computes. build_index is called unchanged (its batching is kept on purpose:
40-records/setup/gpu-optimization.md §1). Writes 40-records/setup/indexes.json (a new dated file when one is
already there): per chunker the fingerprint, the config hash, the chunk count, chunks.jsonl sha256, the build
seconds and the peak GPU memory. An index that already exists is reused and marked so.
Usage (repository root): PYTHONUTF8=1 HF_HUB_OFFLINE=1 uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/build_indexes.py [chunker ...]
"""
from __future__ import annotations

import gc
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
from privframe.core.infra.settings import ROOT, CoreSettings
from privframe.core.infra.util import now_iso
from privframe.core.rag.corpus import CorpusStore
from privframe.core.rag.retrieval import RetrievalSpec, build_index, fingerprint, listed_documents

PROFILE = "service-yolo-plate-fusion-v8"
CHUNKERS = ("structured", "article-prefix", "fixed-600", "fixed-1200")
OUT = Path(__file__).resolve().parents[1] / "40-records" / "setup"


def spec_for(chunker: str) -> tuple[RetrievalSpec, str]:
    directory = ROOT / "configs" / "pipeline"
    profile = resolve(load_catalog(directory), load_profile(directory, PROFILE), {"rag.chunking": chunker})
    if profile.part("rag.chunking").candidate.id != chunker:
        raise SystemExit(f"카탈로그에 rag.chunking 후보 '{chunker}'이(가) 없습니다 (기본값으로 바뀜).")
    return RetrievalSpec.from_profile(profile), profile.config_hash


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def gpu_used_mib() -> int | None:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=20)
        return int(out.stdout.strip().splitlines()[0])
    except Exception:  # noqa: BLE001 - only a note in the record
        return None


def main(names: list[str]) -> int:
    import torch

    settings = CoreSettings()
    store = CorpusStore(settings.data_dir / "corpus")
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    dirty = bool(subprocess.run(["git", "status", "--porcelain", "--", "backend", "configs"], capture_output=True, text=True, cwd=ROOT).stdout.strip())
    rows = []
    for chunker in names or CHUNKERS:
        spec, config_hash = spec_for(chunker)
        documents, chosen = listed_documents(store, spec)
        digest = fingerprint(documents, spec, chosen)
        existed = (store.index_dir / digest / "meta.json").exists()
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            torch.cuda.reset_peak_memory_stats()
        started = time.perf_counter()
        index = build_index(store, spec, device=settings.torch_device)
        seconds = round(time.perf_counter() - started, 1)
        peak = round(torch.cuda.max_memory_allocated() / 2**20) if torch.cuda.is_available() else None
        row = {
            "chunker": chunker, "fingerprint": index.fingerprint, "configHash": config_hash, "reused": existed,
            "chunks": index.meta["chunks"], "documents": len(index.documents), "dimensions": index.meta["dimensions"], "device": index.meta["device"],
            "chunksSha256": sha256(index.directory / "chunks.jsonl"), "metaSeconds": index.meta["seconds"], "wallSeconds": seconds,
            "peakAllocatedMiB": peak, "nvidiaSmiUsedMiB": gpu_used_mib(),
        }  # fmt: skip
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
        del index
    record = {"at": now_iso(), "commit": commit, "uncommittedCodeChanges": dirty, "profile": PROFILE, "corpusList": "service-v1", "torch": torch.__version__,
              "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None, "indexes": rows}  # fmt: skip
    path = OUT / "indexes.json"
    if path.exists():
        path = OUT / f"indexes-{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"기록: {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
