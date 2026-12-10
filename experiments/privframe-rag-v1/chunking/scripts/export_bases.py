"""Design 40 §2: take the four design 38 base cases out of this machine's checkpoint database (free, read-only).

A fork starts from the base case's checkpoints, and those live in data/cases/checkpoints.sqlite (every case,
~2.7 GB), not in the case folder. This copies only the base cases' rows (`checkpoints` and `writes`, bytes
unchanged) into a small sqlite file and writes a manifest: for each base its item, its folder path on this machine
as it appears inside the checkpoints (import_bases.py rewrites it on the other machine), the row counts and the
sha256 of every file in its folder.
Usage (repository root): uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/export_bases.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
BASES = ROOT / "experiments/privframe-rag-v1/analyst-m3/38-records/setup/bases.json"
OUT = ROOT / "data/transfer/40/bases"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def strings(value: Any) -> list[str]:
    """Every string inside a checkpoint's values (dicts, lists and tuples, as service/runner.py `moved` walks them)."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in strings(v)]
    if isinstance(value, (list, tuple)):
        return [s for v in value for s in strings(v)]
    return []


def folder_in_checkpoints(serde: Any, rows: list[tuple], case_id: str) -> str:
    """The base case's folder path as the checkpoints spell it (one prefix for all of them, or an error)."""
    found = set()
    for kind, blob in rows:
        for text in strings(serde.loads_typed((kind, blob))):
            at = text.find(f"/cases/{case_id}")
            if at > 0:
                found.add(text[: at + len(f"/cases/{case_id}")])
    if len(found) != 1:
        raise SystemExit(f"{case_id}: 체크포인트 안의 기준 폴더 경로가 하나가 아닙니다: {sorted(found)}")
    return found.pop()


def main() -> int:
    from langgraph.checkpoint.sqlite import SqliteSaver

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--bases", type=Path, default=BASES)
    parser.add_argument("--db", type=Path, default=ROOT / "data/cases/checkpoints.sqlite")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    bases = json.loads(args.bases.read_text(encoding="utf-8"))
    source = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    serde = SqliteSaver(source).serde
    args.out.mkdir(parents=True, exist_ok=True)
    target_path = args.out / "base-checkpoints.sqlite"
    target_path.unlink(missing_ok=True)
    target = sqlite3.connect(target_path)
    for (sql,) in source.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name IN ('checkpoints', 'writes')"):
        target.execute(sql)

    manifest: dict[str, Any] = {"from": str(args.bases.relative_to(ROOT)), "profile": bases["profile"], "bases": {}}
    for item, base in bases["bases"].items():
        case_id = base["case"]
        checkpoints = source.execute("SELECT * FROM checkpoints WHERE thread_id = ?", (case_id,)).fetchall()
        writes = source.execute("SELECT * FROM writes WHERE thread_id = ?", (case_id,)).fetchall()
        if not checkpoints:
            raise SystemExit(f"{item} {case_id}: 체크포인트가 없습니다")
        target.executemany(f"INSERT INTO checkpoints VALUES ({','.join('?' * len(checkpoints[0]))})", checkpoints)
        if writes:
            target.executemany(f"INSERT INTO writes VALUES ({','.join('?' * len(writes[0]))})", writes)
        folder = ROOT / "data/cases" / case_id
        files = {str(p.relative_to(folder)).replace("\\", "/"): sha256_file(p) for p in sorted(folder.rglob("*")) if p.is_file() and not p.name.startswith(".")}
        manifest["bases"][item] = {
            "case": case_id,
            "videoSha256": base["videoSha256"],
            "folderInCheckpoints": folder_in_checkpoints(serde, [(r[4], r[5]) for r in checkpoints], case_id),
            "checkpoints": len(checkpoints),
            "writes": len(writes),
            "files": files,
        }
        print(f"{item} {case_id}: 체크포인트 {len(checkpoints)} · 쓰기 {len(writes)} · 파일 {len(files)}")
    target.commit()
    target.close()
    manifest["sqliteSha256"] = sha256_file(target_path)
    (args.out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"→ {target_path.relative_to(ROOT)} ({target_path.stat().st_size // 1024} KB), {(args.out / 'manifest.json').relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
