"""Design 40 §2: GPU memory and search time with several chunkers' indexes open in one process (free, local GPU).

Opens each named chunker's index (default profile, only rag.chunking overridden; the index must already be built),
runs the same search tool call on each (that loads the models), and reports after each index: allocated and peak
GPU memory and nvidia-smi's figure; then the warm time of the call on every index. Runs against whatever
`privframe` is importable, so the code before design 40 is measured by putting its worktree first on PYTHONPATH.
Usage: PYTHONUTF8=1 HF_HUB_OFFLINE=1 python experiments/privframe-rag-v1/chunking/scripts/gpu_memory.py structured article-prefix fixed-1200
"""
from __future__ import annotations

import json
import subprocess
import sys
import time

import torch

from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
from privframe.core.infra.settings import CoreSettings
from privframe.core.rag.corpus import CorpusStore
from privframe.core.rag.retrieval import RetrievalSpec, build_index, fingerprint, listed_documents

PROFILE = "service-yolo-plate-fusion-v8"
QUERIES = ["매장 안내문 게시 후 촬영을 거부하지 않은 손님의 묵시적 동의 인정 여부", "영상 공개 게시를 위한 얼굴 모자이크 등 가명처리 및 비식별 조치 기준"]


def smi() -> int | None:
    try:
        return int(subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=20).stdout.split()[0])
    except Exception:  # noqa: BLE001
        return None


def main(chunkers: list[str]) -> int:
    settings = CoreSettings()
    store = CorpusStore(settings.data_dir / "corpus")
    directory = settings.pipeline_dir
    catalog, base = load_catalog(directory), load_profile(directory, PROFILE)
    torch.cuda.reset_peak_memory_stats()
    import privframe

    report = {"code": privframe.__file__, "chunkers": chunkers, "steps": []}
    indexes = []
    for chunker in chunkers:
        spec = RetrievalSpec.from_profile(resolve(catalog, base, {"rag.chunking": chunker}))
        documents, chosen = listed_documents(store, spec)
        if not (store.index_dir / fingerprint(documents, spec, chosen) / "meta.json").exists():
            raise SystemExit(f"{chunker}: 색인이 없습니다. build_indexes.py를 먼저 돌리세요.")
        index = build_index(store, spec, device=settings.torch_device)
        try:
            index.search_many(QUERIES)
        except torch.cuda.OutOfMemoryError as error:
            report["steps"].append({"chunker": chunker, "outOfMemory": str(error)[:200]})
            print(json.dumps(report["steps"][-1], ensure_ascii=False), flush=True)
            break
        indexes.append((chunker, index))
        step = {"chunker": chunker, "fingerprint": index.fingerprint, "allocatedMiB": round(torch.cuda.memory_allocated() / 2**20),
                "peakMiB": round(torch.cuda.max_memory_allocated() / 2**20), "nvidiaSmiMiB": smi()}  # fmt: skip
        report["steps"].append(step)
        print(json.dumps(step, ensure_ascii=False), flush=True)
    timings = {}
    for chunker, index in indexes:
        torch.cuda.synchronize()
        started = time.perf_counter()
        for _ in range(3):
            index.search_many(QUERIES)
        torch.cuda.synchronize()
        timings[chunker] = round((time.perf_counter() - started) / 3, 3)
    report["warmSecondsPerCall"] = timings
    report["finalPeakMiB"] = round(torch.cuda.max_memory_allocated() / 2**20)
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or ["structured", "article-prefix", "fixed-600", "fixed-1200"]))
