"""Design 40 §2: the bundle of git-ignored files the Windows machine needs, and the check of it there (free).

Every entry keeps its path from the repository root, so unpacking the zip at the root puts each file in place:
  data/corpus/registry.jsonl, data/corpus/docs/   the normalized documents an index is built from
  data/videos/                                     the evaluation videos (hash check only)
  data/cases/<id>/                                 the four design 38 base cases (import_bases.py fixes their paths)
  data/transfer/40/bases/                          their checkpoints and manifest (export_bases.py)
  data/transfer/40/38-runs/<case>/                 the 144 design 38 runs: analyst/ (messages, retrieval trace,
                                                   submissions), score.json, case.json — the selection-set queries
  data/transfer/40/MANIFEST.json                   size and sha256 of every entry above
  .env                                             the keys (only when --with-env; never listed with a hash)
Not included, on purpose: data/corpus/index (rebuilt there), raw/inbox/selection (fetch and selection tooling only).
Usage (repository root, Mac):     uv run --no-sync --project backend python experiments/privframe-rag-v1/chunking/scripts/make_transfer.py --zip ../privframe-40-transfer.zip --with-env
Usage (repository root, Windows): uv run --no-sync --project backend python experiments/privframe-rag-v1/chunking/scripts/make_transfer.py --check
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
TRANSFER = ROOT / "data/transfer/40"
BASES = ROOT / "experiments/privframe-rag-v1/analyst-m3/38-records/setup/bases.json"
RUNS = ROOT / "experiments/privframe-rag-v1/analyst-m3/38-records/measurement/runs.jsonl"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def files_under(folder: Path) -> list[Path]:
    return [p for p in sorted(folder.rglob("*")) if p.is_file() and p.name != ".DS_Store"]


def entries() -> list[tuple[Path, str]]:
    """(file on this machine, path in the bundle)."""
    out: list[tuple[Path, str]] = []

    def add(path: Path, arcname: str | None = None) -> None:
        out.append((path, arcname or path.relative_to(ROOT).as_posix()))

    add(ROOT / "data/corpus/registry.jsonl")
    for path in files_under(ROOT / "data/corpus/docs"):
        add(path)
    for path in files_under(ROOT / "data/videos"):
        add(path)
    for base in json.loads(BASES.read_text(encoding="utf-8"))["bases"].values():
        for path in files_under(ROOT / "data/cases" / base["case"]):
            add(path)
    for name in ("base-checkpoints.sqlite", "manifest.json"):
        add(TRANSFER / "bases" / name)
    runs = [json.loads(line) for line in RUNS.read_text(encoding="utf-8").splitlines() if line.strip()]
    for case_id in sorted({r["case"] for r in runs}):
        folder = ROOT / "data/cases" / case_id
        picked = files_under(folder / "analyst") + [folder / "score.json", folder / "case.json"]
        for path in picked:
            if not path.is_file():
                raise SystemExit(f"설계 38 실행 파일이 없습니다: {path}")
            add(path, f"data/transfer/40/38-runs/{case_id}/{path.relative_to(folder).as_posix()}")
    return out


def build(zip_path: Path, with_env: bool) -> None:
    listed = entries()
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    manifest = {
        "purpose": "설계 40 청킹 실험: Windows로 옮기는 git 밖 파일",
        "madeAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "commit": commit,
        "env": "included" if with_env else "not included",
        "files": {arc: {"bytes": path.stat().st_size, "sha256": sha256_file(path)} for path, arc in listed},
    }
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w") as bundle:
        for path, arc in listed:
            kind = zipfile.ZIP_STORED if path.suffix.lower() in {".mp4", ".mov", ".jpg", ".jpeg", ".png", ".webp", ".gz"} else zipfile.ZIP_DEFLATED
            bundle.write(path, arc, compress_type=kind)
        bundle.writestr("data/transfer/40/MANIFEST.json", json.dumps(manifest, ensure_ascii=False, indent=1), compress_type=zipfile.ZIP_DEFLATED)
        if with_env:
            bundle.write(ROOT / ".env", ".env", compress_type=zipfile.ZIP_DEFLATED)
    total = sum(v["bytes"] for v in manifest["files"].values())
    print(f"→ {zip_path} · 파일 {len(listed)}개 · 원본 {total / 1e6:.0f}MB · zip {zip_path.stat().st_size / 1e6:.0f}MB · .env {'포함' if with_env else '없음'}")


def check() -> int:
    manifest = json.loads((TRANSFER / "MANIFEST.json").read_text(encoding="utf-8"))
    bad = []
    for arc, info in manifest["files"].items():
        path = ROOT / arc
        if not path.is_file():
            bad.append(f"없음 {arc}")
        elif arc.startswith("data/cases/") and arc.endswith("/case.json"):
            continue  # import_bases.py rewrites the base cases' paths
        elif sha256_file(path) != info["sha256"]:
            bad.append(f"해시 다름 {arc}")
    env = (ROOT / ".env").is_file()
    print(f"파일 {len(manifest['files'])}개 확인 · 문제 {len(bad)}개 · .env {'있음' if env else '없음'}")
    for line in bad[:20]:
        print("  " + line)
    return 1 if bad or not env else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--zip", type=Path, help="만들 zip 경로 (Mac)")
    parser.add_argument("--with-env", action="store_true", help=".env를 함께 넣는다 (사용자 요청 시에만)")
    parser.add_argument("--check", action="store_true", help="풀어 놓은 파일을 MANIFEST와 대조 (Windows)")
    args = parser.parse_args()
    if args.check:
        return check()
    if not args.zip:
        raise SystemExit("--zip 또는 --check")
    build(args.zip.resolve(), args.with_env)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
