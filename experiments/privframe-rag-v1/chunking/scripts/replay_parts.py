"""Design 40 step 6: the new set replayed in parts while the live runs of step 5 still go on (the GPU idles during
them: the runs wait on the model API), then put together in the record folder as one replay of the whole set writes it.

Why the parts are the whole: replay_ledger.py replays call by call, with no batch across calls and here no memo
(--no-memo), and the same input gives the same bytes (setup/determinism.md). A call's rows depend only on the call and,
for @B, on the structured service view of the same call, which each part replays first. So the lines of a call are the
same whichever process replayed it, and the parts' lines put in the order of setup/calls-new.jsonl are the files a
single replay writes. meta.json says how they were made (`assembled`).
Checks: a part's call is used only if it is the final call (the same JSON line content); the parts cover the set
exactly once (calls left over are replayed in the last part, `rest`); a sample of the parts' calls is replayed again
in another process and must give the same lines (`spot`); cross.py verify then holds each chunker's own calls to the
live traces.

Commands (repository root, PYTHONUTF8=1 HF_HUB_OFFLINE=1 uv run --no-sync python <this file> ...):
  calls <part> [--min n]   calls of the finished live runs not in a finished part yet → PARTS/calls-<part>.jsonl
  rest <part>              calls of setup/calls-new.jsonl not covered by a finished part → PARTS/calls-<part>.jsonl
  spot <part> <n>          n calls from each finished part (fixed choice) → PARTS/calls-<part>.jsonl
  replay <part> <chunker>  replay_ledger.py --no-memo on that part into PARTS/<part>/ (structured first: it gives B)
  done <part>              mark a part finished (its four chunkers replayed)
  spot-check <part>        the spot part's lines against the same calls' lines in the finished parts
  merge                    40-records/replay/new/<chunker>-w20-s25 from the finished parts (never overwritten)
  merge --final <calls> --into <dir>   self-test: a part's own calls as the set; its files must come out byte for byte
"""
from __future__ import annotations

import gzip
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
RECORDS = HERE.parent / "40-records"
PARTS = ROOT / "data" / "work" / "40-parts"
SETTING = "w20-s25"
CHUNKERS = ("structured", "article-prefix", "fixed-600", "fixed-1200")  # structured first: B
sys.path.insert(0, str(HERE))
import export_calls  # noqa: E402
import replay_ledger  # noqa: E402
from export_runs import chosen  # noqa: E402
from span_cover import technical_failure  # noqa: E402


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def lines_of(path: Path) -> list[str]:
    return [line for line in gzip.decompress(path.read_bytes()).decode("utf-8").splitlines() if line]


def read_calls(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_calls(part: str, calls: list[dict[str, Any]]) -> None:
    PARTS.mkdir(parents=True, exist_ok=True)
    path = PARTS / f"calls-{part}.jsonl"
    if path.exists():
        raise SystemExit(f"이미 있는 묶음입니다: {path}")
    path.write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in calls), encoding="utf-8")


def finished() -> list[str]:
    return sorted((p.parent.name for p in PARTS.glob("*/DONE")), key=lambda name: (PARTS / name / "DONE").stat().st_mtime)


def covered() -> dict[str, list[tuple[str, dict[str, Any]]]]:
    """call id → [(part, call)] over the finished parts, in the order they finished (spot parts are checks, not parts)."""
    out: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for part in finished():
        if part.startswith("spot"):
            continue
        for call in read_calls(PARTS / f"calls-{part}.jsonl"):
            out.setdefault(call["call"], []).append((part, call))
    return out


def source_of(have: dict[str, list[tuple[str, dict[str, Any]]]], call: dict[str, Any]) -> str | None:
    """The first finished part whose call is this very call (the same content), else None (replay it again)."""
    return next((part for part, theirs in have.get(call["call"], []) if theirs == call), None)


def live_calls() -> list[dict[str, Any]]:
    """export_calls.new over the label files as they are now: the chosen record of each finished run (a technical
    failure is not an outcome yet: it is run again), its trace read from the case folder export_runs copies it from."""
    from privframe.core.infra.settings import CoreSettings

    data_dir = CoreSettings().data_dir
    calls = []
    for label in export_calls.NEW_LABELS:
        for record in chosen(label, data_dir):
            if technical_failure(record):
                continue
            item = record["item"].partition("/")[2]
            key = export_calls.run_key(item, record.get("variant"), int(record["turn"]))
            found = export_calls.calls_of(data_dir / "cases" / record["case"] / "analyst" / "retrieval-trace.jsonl")
            source = str((record.get("overrides") or {}).get("rag.chunking") or "structured")
            run = f"{label}/{key}"
            for number, call in enumerate(found, 1):
                calls.append({
                    "call": f"{run}#{number}", "run": run, "arm": label, "item": item, "variant": record.get("variant"), "turn": int(record["turn"]),
                    "case": record["case"], "sourceChunker": source, "number": number, "toolCall": call.get("call"), "queries": call["queries"], "k": call.get("k"),
                    "kinds": call.get("kinds"), "recordedResult": call.get("result"),
                })  # fmt: skip
    return calls


def replay(part: str, chunker: str) -> int:
    replay_ledger.SETUP = PARTS  # calls-<part>.jsonl lives here, not in the record folder
    sys.argv = ["replay_ledger.py", "--set", part, "--chunker", chunker, "--setting", SETTING, "--no-memo", "--out", str(PARTS / part)]
    return replay_ledger.main()


def merge(final_path: Path | None = None, into: Path | None = None) -> int:
    """`final_path` · `into` are for the self-test only (a part's own calls as the set: the files must come out the same)."""
    final_path = final_path or RECORDS / "setup" / "calls-new.jsonl"
    final_bytes = final_path.read_bytes()
    final = read_calls(final_path)
    have = covered()
    use = {c["call"]: source_of(have, c) for c in final}
    wrong = [call for call, part in use.items() if part is None]
    if wrong:
        raise SystemExit(f"묶음이 세트를 덮지 못함 (없거나 다른 호출): {wrong[:10]} ({len(wrong)})")
    parts = sorted(set(use.values()), key=finished().index)
    budget_sha = None
    for chunker in CHUNKERS:
        condition = f"{chunker}-{SETTING}"
        target = (into or RECORDS / "replay" / "new") / condition
        if target.exists():
            raise SystemExit(f"이미 있는 조건 폴더는 덮어쓰지 않습니다: {target}")
        by_part = {}
        for part in parts:
            folder = PARTS / part / condition
            meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
            files = {name: lines_of(folder / name) for name in ("ledger.jsonl.gz", "calls.jsonl.gz", "trace.jsonl.gz")}
            for name, lines in files.items():
                if sha256(replay_ledger.gz_bytes(lines)) != meta["files"][name]["sha256"]:
                    raise SystemExit(f"{part}/{condition}/{name}의 sha256이 meta.json과 다릅니다")
            by_part[part] = (meta, files)
        metas = [m for m, _ in by_part.values()]
        for key in ("index", "chunksSha256", "settings", "profile", "ledgerFormat"):
            if len({json.dumps(m[key], sort_keys=True) for m in metas}) != 1:
                raise SystemExit(f"{condition}: 묶음마다 {key}가 다릅니다")
        if len({json.dumps(m["budget"]["scales"]) for m in metas}) != 1 or any(m["memo"] is not None for m in metas):
            raise SystemExit(f"{condition}: 묶음마다 예산 배수가 다르거나 메모를 썼습니다")
        ledger, summary, trace = [], [], []
        grouped: dict[str, dict[str, dict[str, list[str]]]] = {}  # part → call → file → lines (in the part's order)
        for part, (_, files) in by_part.items():
            for name, lines in files.items():
                for line in lines:
                    grouped.setdefault(part, {}).setdefault(json.loads(line)["call"], {}).setdefault(name, []).append(line)
        for call in final:
            part = use[call["call"]]
            got = grouped[part].get(call["call"], {})
            if len(got.get("calls.jsonl.gz", [])) != 1 or len(got.get("trace.jsonl.gz", [])) != 1:
                raise SystemExit(f"{condition}: {call['call']}의 줄이 {part}에 하나씩 있지 않습니다")
            ledger += got.get("ledger.jsonl.gz", [])
            summary += got["calls.jsonl.gz"]
            trace += got["trace.jsonl.gz"]
        data = {"ledger.jsonl.gz": replay_ledger.gz_bytes(ledger), "calls.jsonl.gz": replay_ledger.gz_bytes(summary), "trace.jsonl.gz": replay_ledger.gz_bytes(trace)}
        first = metas[0]
        own = condition == replay_ledger.BUDGET_CONDITION
        meta = {
            **{k: first[k] for k in ("design", "ledgerFormat")}, "at": time.strftime("%Y-%m-%dT%H:%M:%S"), **replay_ledger.git_state(), "set": "new", "callsFile": final_path.name,
            "callsSha256": sha256(final_bytes), "calls": len(final), "only": False, "chunker": chunker, "condition": condition, "settings": first["settings"],
            "settingsSha256": first["settingsSha256"], "profile": first["profile"], "index": first["index"], "chunksSha256": first["chunksSha256"],
            "budget": {"condition": replay_ledger.BUDGET_CONDITION, "callsSha256": "(이 조건)" if own else budget_sha, "factor": first["budget"]["factor"],
                       "empty": sum(m["budget"]["empty"] for m in metas), "scales": first["budget"]["scales"]},
            "files": {name: {"sha256": sha256(d), "bytes": len(d)} for name, d in data.items()}, "seconds": round(sum(m["seconds"] for m in metas), 1), "memo": None,
            "gpuPeakMiBSoFar": max(m["gpuPeakMiBSoFar"] or 0 for m in metas), "verify": None,
            "assembled": {"tool": "scripts/replay_parts.py", "why": "5단계 유료 실행 중 노는 GPU로 끝난 실행의 호출부터 재생 (호출마다 독립 · --no-memo)",
                          "parts": [{"part": p, "calls": m["calls"], "used": sum(1 for c in final if use[c["call"]] == p), "at": m["at"], "seconds": m["seconds"],
                                     "commit": m["commit"], "dirtyDigest": m["dirtyDigest"], "partCallsSha256": m["callsSha256"], "files": m["files"]} for p, (m, _) in by_part.items()]},
        }  # fmt: skip
        target.mkdir(parents=True)
        for name, d in data.items():
            (target / name).write_bytes(d)
        (target / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        if own:
            budget_sha = meta["files"]["calls.jsonl.gz"]["sha256"]
        print(json.dumps({condition: {"calls": len(final), "rows": len(ledger), "parts": {p: meta["assembled"]["parts"][i]["used"] for i, p in enumerate(by_part)}}}, ensure_ascii=False))
    return 0


def spot_check(part: str) -> int:
    """The spot part's lines, call by call, against the lines of the same calls in the parts they came from."""
    report = {}
    have = covered()
    calls = read_calls(PARTS / f"calls-{part}.jsonl")
    for chunker in CHUNKERS:
        condition = f"{chunker}-{SETTING}"
        cache: dict[tuple[str, str], dict[str, list[str]]] = {}

        def by_call(source: str, name: str) -> dict[str, list[str]]:
            if (source, name) not in cache:
                grouped: dict[str, list[str]] = {}
                for line in lines_of(PARTS / source / condition / name):
                    grouped.setdefault(json.loads(line)["call"], []).append(line)
                cache[(source, name)] = grouped
            return cache[(source, name)]

        differ = []
        for call in calls:
            source = source_of(have, call)
            for name in ("ledger.jsonl.gz", "calls.jsonl.gz", "trace.jsonl.gz"):
                if source is None or by_call(part, name).get(call["call"]) != by_call(source, name).get(call["call"]):
                    differ.append(f"{call['call']} {name}")
        report[condition] = {"calls": len(calls), "identical": not differ, "differ": differ[:10]}
    print(json.dumps(report, ensure_ascii=False, indent=1))
    (PARTS / part / "spot-check.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0 if all(r["identical"] for r in report.values()) else 1


def main(argv: list[str]) -> int:
    command, rest = argv[0], argv[1:]
    if command == "calls":
        part = rest[0]
        minimum = int(rest[rest.index("--min") + 1]) if "--min" in rest else 1
        have = covered()
        calls = [c for c in live_calls() if c["call"] not in have]
        runs = len({c["run"] for c in calls})
        if len(calls) >= minimum:
            write_calls(part, calls)
        print(f"{len(calls) if len(calls) >= minimum else 0} {runs}")
        return 0
    if command == "rest":
        have = covered()
        calls = [c for c in read_calls(RECORDS / "setup" / "calls-new.jsonl") if source_of(have, c) is None]
        if calls:
            write_calls(rest[0], calls)
        print(len(calls))
        return 0
    if command == "spot":
        part, n = rest[0], int(rest[1])
        picked = []
        for source in [p for p in finished() if not p.startswith("spot")]:
            calls = sorted(read_calls(PARTS / f"calls-{source}.jsonl"), key=lambda c: sha256(c["call"].encode()))
            picked += calls[:n]
        write_calls(part, picked)
        print(len(picked))
        return 0
    if command == "replay":
        return replay(rest[0], rest[1])
    if command == "done":
        missing = [c for c in CHUNKERS if not (PARTS / rest[0] / f"{c}-{SETTING}" / "meta.json").exists()]
        if missing:
            raise SystemExit(f"{rest[0]}: 재생 안 된 청커 {missing}")
        (PARTS / rest[0] / "DONE").write_text(time.strftime("%Y-%m-%dT%H:%M:%S") + "\n", encoding="utf-8")
        return 0
    if command == "spot-check":
        return spot_check(rest[0])
    if command == "merge":
        if "--final" in rest:  # self-test: merge --final <calls file> --into <dir>
            return merge(Path(rest[rest.index("--final") + 1]), Path(rest[rest.index("--into") + 1]))
        return merge()
    raise SystemExit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
