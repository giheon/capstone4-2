"""Design 40 §2: bring the four base cases exported by export_bases.py into this machine's cases (free).

1. Checks each base folder (data/cases/<id>/, unpacked from the transfer bundle) against the manifest's sha256s.
2. Rewrites the old machine's folder path to this machine's (str(cases_dir / id), exactly as RunManager spells
   `case.dir`) inside case.json and inside every checkpoint, checkpoint metadata and pending write, keeping the row
   ids and parents, and puts the rows into cases_dir/checkpoints.sqlite. Running it again replaces the same rows.
3. --verify: for each base, finds the checkpoint in front of the analysis section, registers a fork without starting
   it (no model is called), checks that no old path is left in the fork's state and that the files its state points
   to exist, then removes the fork (folder and checkpoint thread).
Usage (repository root): uv run --no-sync --project backend python experiments/privframe-rag-v1/chunking/scripts/import_bases.py --verify
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / "data/transfer/40/bases"
PROFILE = "service-yolo-plate-fusion-v8"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def moved(value: Any, old: str, new: str) -> Any:
    """Strings that start with the old folder point into the new one (the same walk as service/runner.py `moved`)."""
    if isinstance(value, str):
        return new + value[len(old) :] if value.startswith(old) else value
    if isinstance(value, dict):
        return {k: moved(v, old, new) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(moved(v, old, new) for v in value)
    return value


def strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in strings(v)]
    if isinstance(value, (list, tuple)):
        return [s for v in value for s in strings(v)]
    return []


def check_files(folder: Path, files: dict[str, str]) -> list[str]:
    bad = []
    for name, digest in files.items():
        path = folder / name
        if not path.is_file():
            bad.append(f"없음 {name}")
        elif name != "case.json" and sha256_file(path) != digest:  # case.json is rewritten here
            bad.append(f"해시 다름 {name}")
    return bad


def import_rows(src: Path, cases_dir: Path, paths: dict[str, tuple[str, str]]) -> None:
    from langgraph.checkpoint.sqlite import SqliteSaver

    source = sqlite3.connect(f"file:{src / 'base-checkpoints.sqlite'}?mode=ro", uri=True)
    target = sqlite3.connect(cases_dir / "checkpoints.sqlite")
    saver = SqliteSaver(target)
    saver.setup()
    serde = saver.serde

    def blob(kind: str | None, data: bytes | None, old: str, new: str) -> tuple[str | None, bytes | None]:
        if kind is None or data is None:
            return kind, data
        out_kind, out = serde.dumps_typed(moved(serde.loads_typed((kind, data)), old, new))
        if old.encode("utf-8") in out:
            raise SystemExit("옛 경로가 문자열 밖(다른 객체 안)에 남아 있습니다. 바꾸는 방법을 넓혀야 합니다.")
        return out_kind, out

    for thread_id, (old, new) in paths.items():
        count = 0
        for row in source.execute("SELECT thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id, type, checkpoint, metadata FROM checkpoints WHERE thread_id = ?", (thread_id,)):
            kind, data = blob(row[4], row[5], old, new)
            metadata = json.dumps(moved(json.loads(row[6]), old, new), ensure_ascii=False).encode("utf-8") if row[6] is not None else None
            target.execute("INSERT OR REPLACE INTO checkpoints (thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id, type, checkpoint, metadata) VALUES (?, ?, ?, ?, ?, ?, ?)", (*row[:4], kind, data, metadata))
            count += 1
        writes = 0
        for row in source.execute("SELECT thread_id, checkpoint_ns, checkpoint_id, task_id, task_path, idx, channel, type, value FROM writes WHERE thread_id = ?", (thread_id,)):
            kind, data = blob(row[7], row[8], old, new)
            target.execute("INSERT OR REPLACE INTO writes (thread_id, checkpoint_ns, checkpoint_id, task_id, task_path, idx, channel, type, value) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (*row[:7], kind, data))
            writes += 1
        print(f"  {thread_id}: 체크포인트 {count} · 쓰기 {writes} 넣음")
    target.commit()
    target.close()


def verify(cases_dir: Path, manifest: dict[str, Any], profile: str) -> list[str]:
    from privframe.core.infra.settings import CoreSettings
    from privframe.harness.forkrun import ANALYSIS
    from privframe.service.runner import RunManager

    problems = []
    manager = RunManager(CoreSettings(), cases_dir=cases_dir, recover=False)
    try:
        for item, base in manifest["bases"].items():
            case = manager.get(base["case"])
            if manager.checkpoint_before(case, ANALYSIS) is None:
                problems.append(f"{item}: 분석 단계 앞 체크포인트를 찾지 못함")
                continue
            fork = manager.fork(case, ANALYSIS, profile_id=profile, title=f"설계 40 이전 확인 · {item}", kind="exp")
            try:
                state = manager.saver.get_tuple({"configurable": {"thread_id": fork.id}})
                texts = strings(state.checkpoint["channel_values"]) if state else []
                old_left = [t for t in texts if base["folderInCheckpoints"] in t or t.startswith(str(case.dir))]
                inside = [t for t in texts if t.startswith(str(fork.dir))]
                missing = [t for t in inside if not Path(t).exists()]
                if state is None:
                    problems.append(f"{item}: 분기 체크포인트가 없음")
                if old_left:
                    problems.append(f"{item}: 분기 상태에 옛 경로 {len(old_left)}개 (예: {old_left[0]})")
                if missing:
                    problems.append(f"{item}: 분기 상태가 가리키는 파일 {len(missing)}개가 없음 (예: {missing[0]})")
                print(f"  {item}: 분기 등록됨 · 상태 안 경로 {len(inside)}개 · 옛 경로 {len(old_left)} · 없는 파일 {len(missing)}")
            finally:
                manager.saver.delete_thread(fork.id)
                manager._cases.pop(fork.id, None)
                shutil.rmtree(fork.dir, ignore_errors=True)
    finally:
        manager.close()
    return problems


def main() -> int:
    from privframe.core.infra.settings import CoreSettings
    from privframe.core.infra.util import write_json

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--src", type=Path, default=SRC)
    parser.add_argument("--cases-dir", type=Path, help="없으면 PRIVFRAME_DATA_DIR/cases (보통 data/cases)")
    parser.add_argument("--verify", action="store_true", help="분기를 등록만 해 보고 지운다 (모델 호출 없음)")
    parser.add_argument("--profile", default=PROFILE)
    args = parser.parse_args()

    cases_dir = (args.cases_dir or CoreSettings().data_dir / "cases").resolve()
    manifest = json.loads((args.src / "manifest.json").read_text(encoding="utf-8"))
    if sha256_file(args.src / "base-checkpoints.sqlite") != manifest["sqliteSha256"]:
        raise SystemExit("base-checkpoints.sqlite 해시가 manifest와 다릅니다")
    paths: dict[str, tuple[str, str]] = {}
    for item, base in manifest["bases"].items():
        folder = cases_dir / base["case"]
        bad = check_files(folder, base["files"])
        if bad:
            raise SystemExit(f"{item} {folder}: " + "; ".join(bad[:5]))
        old, new = base["folderInCheckpoints"], str(folder)
        paths[base["case"]] = (old, new)
        record = json.loads((folder / "case.json").read_text(encoding="utf-8"))
        write_json(folder / "case.json", moved(record, old, new))
        print(f"{item} {base['case']}: 파일 {len(base['files'])}개 확인 · 경로 {old} → {new}")
    import_rows(args.src, cases_dir, paths)
    if args.verify:
        problems = verify(cases_dir, manifest, args.profile)
        if problems:
            print("이전 확인 실패:\n  " + "\n  ".join(problems))
            return 1
        print("이전 확인 통과: 네 기준 모두 분석 단계 앞에서 분기할 수 있습니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
