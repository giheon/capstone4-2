"""Design 40 §2 determinism: write each index's whole HNSW graph to disk once, so that opening it adds nothing.

Why: Chroma (1.5.9) keeps the last vectors of a build in its write log until `sync_threshold` (1000) more arrive.
The structured index holds 3,791 vectors and its HNSW files only 3,072; the other 719 are added to the graph again
every time a process opens the store, and that insertion is not repeatable (measured 2026-12-10: the same query
vectors on two fresh copies of the store gave a different dense top 80 for 16 of the 32 fixed queries; setting
`num_threads` 1 did not help). Every replay, the regression gate and the live runs would each search a slightly
different graph.

What this does, per index (data/ only; code and fingerprints unchanged):
1. copy the store to data/work/40-store-backup/<fingerprint>/store (refuses if a backup is already there);
2. set the collection's `batch_size` and `sync_threshold` to 1 and open it once in a fresh process: the log is
   replayed into the graph and the whole graph is written to disk;
3. set them back to 100 and 1000 (Chroma's defaults, as `build_index` made them);
4. check:
   - the content is the same before and after: number of vectors, ids (= the index's chunks.jsonl), every
     embedding bit for bit, every metadata and document, and the collection settings;
   - the vector segment's max_seq_id equals the number of vectors (nothing left to add on opening);
   - three fresh processes give the same dense top 80 for 32 query vectors (the store's own first 32 vectors,
     so no GPU is needed).
The graph written in step 2 is one realisation of that insertion; from then on every open gives the same one.
Usage (repository root): uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/compact_stores.py <fingerprint>...
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
HERE = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("PRIVFRAME_DATA_DIR") or ROOT / "data").resolve()  # another data folder: a trial on a copy
INDEX = DATA / "corpus" / "index"
BACKUP = DATA / "work" / "40-store-backup"
RECORD = HERE / "40-records" / "setup" / "store-compaction.json" if DATA == (ROOT / "data").resolve() else DATA / "store-compaction.json"
DEFAULTS = {"batch_size": 100, "sync_threshold": 1000}


def state(store: Path) -> dict:
    con = sqlite3.connect(f"file:{store / 'chroma.sqlite3'}?mode=ro", uri=True)
    try:
        vectors = con.execute("select count(*) from embeddings").fetchone()[0]
        segments = dict(con.execute("select segment_id, seq_id from max_seq_id").fetchall())
        vector_segment = con.execute("select id from segments where scope = 'VECTOR'").fetchone()[0]
        queue = con.execute("select count(*) from embeddings_queue").fetchone()[0]
    finally:
        con.close()
    return {"vectors": vectors, "graphSeq": segments.get(vector_segment), "queue": queue}


def files(store: Path) -> dict[str, str]:
    return {str(p.relative_to(store)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()[:16] for p in sorted(store.rglob("*")) if p.is_file()}


def child(*args: str) -> str:
    done = subprocess.run([sys.executable, __file__, *args], capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"})
    if done.returncode != 0:
        raise SystemExit(done.stderr[-2000:])
    return done.stdout.strip().splitlines()[-1]


# ---------- steps run in a fresh process ----------


def _client(store: Path):
    import chromadb

    return chromadb.PersistentClient(path=str(store), settings=chromadb.Settings(anonymized_telemetry=False))


def _set(store: Path, batch: int, sync: int) -> None:
    _client(store).get_collection("chunks").modify(configuration={"hnsw": {"batch_size": batch, "sync_threshold": sync}})
    print(json.dumps({"set": [batch, sync]}))


def _content(store: Path) -> None:
    """Digests of everything the collection holds, in id order: ids, embeddings (float32 bytes), metadatas, documents."""
    import numpy as np

    got = _client(store).get_collection("chunks").get(include=["embeddings", "metadatas", "documents"])
    order = sorted(range(len(got["ids"])), key=lambda i: got["ids"][i])
    ids = [got["ids"][i] for i in order]
    vectors = np.asarray(got["embeddings"], dtype=np.float32)[order]
    digest = lambda data: hashlib.sha256(data).hexdigest()  # noqa: E731
    chunk_ids = sorted(json.loads(line)["chunk_id"] for line in (store.parent / "chunks.jsonl").read_text(encoding="utf-8").splitlines() if line.strip())
    print(json.dumps({
        "vectors": len(ids), "dimensions": int(vectors.shape[1]), "idsSha256": digest("\n".join(ids).encode()), "idsAreChunks": ids == chunk_ids,
        "embeddingsSha256": digest(vectors.tobytes()),
        "metadatasSha256": digest(json.dumps([got["metadatas"][i] for i in order], ensure_ascii=False, sort_keys=True).encode()),
        "documentsSha256": digest(json.dumps([got["documents"][i] for i in order], ensure_ascii=False).encode()),
    }))  # fmt: skip


def settings_of(store: Path) -> dict:
    con = sqlite3.connect(f"file:{store / 'chroma.sqlite3'}?mode=ro", uri=True)
    try:
        config, schema = con.execute("select config_json_str, schema_str from collections where name = 'chunks'").fetchone()
    finally:
        con.close()
    return {"config": json.loads(config or "{}"), "schema": json.loads(schema or "{}")}


def _probe(store: Path) -> None:
    """Dense top 80 of the store's own first 32 vectors (opening the store replays its log, if any)."""
    collection = _client(store).get_collection("chunks")
    first = collection.get(limit=32, include=["embeddings"])
    found = collection.query(query_embeddings=[list(map(float, v)) for v in first["embeddings"]], n_results=80, include=[])
    print(hashlib.sha256(json.dumps(found["ids"]).encode()).hexdigest())


# ---------- driver ----------


def compact(fingerprint: str) -> dict:
    store = INDEX / fingerprint / "store"
    if not store.is_dir():
        raise SystemExit(f"색인 저장소가 없다: {store}")
    before = state(store)
    out = {"index": fingerprint, "before": before, "filesBefore": files(store)}
    if before["graphSeq"] == before["vectors"]:
        out["skipped"] = "이미 그래프가 전부 디스크에 있다"
    else:
        backup = BACKUP / fingerprint / "store"
        if backup.exists():
            raise SystemExit(f"백업이 이미 있다(덮어쓰지 않음): {backup}")
        shutil.copytree(store, backup)
        out["backup"] = str(backup)
        out["backupFiles"] = files(backup)
        if out["backupFiles"] != out["filesBefore"]:
            raise SystemExit(f"{fingerprint}: 백업이 원본과 다르다")
        settings_before = settings_of(store)
        out["contentBefore"] = json.loads(child("_content", str(store)))
        started = time.perf_counter()
        child("_set", str(store), "1", "1")
        out["firstOpen"] = child("_probe", str(store))  # replays the log and writes the whole graph
        child("_set", str(store), str(DEFAULTS["batch_size"]), str(DEFAULTS["sync_threshold"]))
        out["seconds"] = round(time.perf_counter() - started, 1)
        out["contentAfter"] = json.loads(child("_content", str(store)))
        out["sameContent"] = out["contentAfter"] == out["contentBefore"] and out["contentAfter"]["idsAreChunks"]
        out["sameSettings"] = settings_of(store) == settings_before
    out["after"] = state(store)
    out["filesAfter"] = files(store)
    probes = [child("_probe", str(store)) for _ in range(3)]
    out["probes"] = probes
    out["repeatable"] = len(set(probes)) == 1
    out["whole"] = out["after"]["graphSeq"] == out["after"]["vectors"]
    return out


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1].startswith("_"):
        step, store = sys.argv[1], Path(sys.argv[2])
        if step == "_set":
            _set(store, int(sys.argv[3]), int(sys.argv[4]))
        elif step == "_probe":
            _probe(store)
        elif step == "_content":
            _content(store)
        return 0
    fingerprints = sys.argv[1:]
    if not fingerprints:
        raise SystemExit("색인 지문을 하나 이상 준다")
    report = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "chromadb": __import__("chromadb").__version__, "indexes": []}
    for fingerprint in fingerprints:
        row = compact(fingerprint)
        report["indexes"].append(row)
        print(f"{fingerprint}: 전 {row['before']} → 후 {row['after']} · 내용 같음 {row.get('sameContent')} · 설정 같음 {row.get('sameSettings')} · 반복 같음 {row['repeatable']} · 전부 디스크 {row['whole']}", flush=True)
    path = RECORD if not RECORD.exists() else RECORD.with_name(f"store-compaction-{time.strftime('%Y%m%d-%H%M%S')}.json")
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"기록: {path}")
    ok = all(r["repeatable"] and r["whole"] and r.get("sameContent", True) and r.get("sameSettings", True) for r in report["indexes"])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
