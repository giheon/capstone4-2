"""Design 40 §10.2: the chunk position table of each index (free). Bodies are not stored, only where each chunk
sits in the original: the corpus and the chunker version give the bodies back, the index's chunks.jsonl sha256
checks them.

Writes 40-records/setup/chunk-positions/<chunker>.jsonl.gz (one line per chunk, in index order: chunk_id, doc,
kind, unit, start, end, more, prefixChars, bodyChars) and chunk-positions/meta.json (fingerprint, chunks.jsonl
sha256 as recorded in indexes.json, count, file sha256). gzip is written with mtime 0, so the files reproduce.
Usage (repository root): uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/positions.py
"""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
HERE = Path(__file__).resolve().parents[1]
SETUP = HERE / "40-records" / "setup"
OUT = SETUP / "chunk-positions"


def main() -> int:
    indexes = json.loads((SETUP / "indexes.json").read_text(encoding="utf-8"))["indexes"]
    OUT.mkdir(parents=True, exist_ok=True)
    meta = {"source": "indexes.json", "chunkers": {}}
    for row in indexes:
        chunks_file = ROOT / "data" / "corpus" / "index" / row["fingerprint"] / "chunks.jsonl"
        raw = chunks_file.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != row["chunksSha256"]:
            raise SystemExit(f"{row['chunker']}: chunks.jsonl sha256이 indexes.json과 다르다")
        lines = []
        for line in raw.decode("utf-8").splitlines():
            if not line.strip():
                continue
            c = json.loads(line)
            lines.append(json.dumps({"chunk_id": c["chunk_id"], "doc": c["doc_id"], "kind": c["kind"], "unit": c["unit_id"], "start": c["start"], "end": c["end"],
                                     "more": c["more"], "prefixChars": len(c["prefix"] or ""), "bodyChars": len(c["text"])}, ensure_ascii=False))  # fmt: skip
        buffer = io.BytesIO()
        with gzip.GzipFile(filename="", mode="wb", fileobj=buffer, mtime=0) as handle:
            handle.write(("\n".join(lines) + "\n").encode("utf-8"))
        path = OUT / f"{row['chunker']}.jsonl.gz"
        if path.exists() and path.read_bytes() != buffer.getvalue():
            raise SystemExit(f"{path.name}이 이미 있고 내용이 다르다: 덮어쓰지 않는다")
        path.write_bytes(buffer.getvalue())
        meta["chunkers"][row["chunker"]] = {"fingerprint": row["fingerprint"], "chunksSha256": digest, "chunks": len(lines),
                                            "file": path.name, "sha256": hashlib.sha256(buffer.getvalue()).hexdigest(), "bytes": len(buffer.getvalue())}  # fmt: skip
        print(f"{row['chunker']}: 조각 {len(lines)} · {len(buffer.getvalue()) // 1024} KB")
    (OUT / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
