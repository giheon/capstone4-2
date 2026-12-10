"""replay_parts.py: parts put together in the set's order are the files one replay writes; a part's call that is not
the final call is not used (it goes to the rest)."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import replay_ledger  # noqa: E402
import replay_parts as rp  # noqa: E402

FILES = ("ledger.jsonl.gz", "calls.jsonl.gz", "trace.jsonl.gz")


def call(cid: str, query: str = "q") -> dict:
    return {"call": cid, "run": cid.split("#")[0], "queries": [query], "k": 8, "kinds": None}


def lines(calls: list[dict], chunker: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {name: [] for name in FILES}
    for c in calls:
        for rank in (1, 2):  # two ledger rows a call: their order inside the call must be kept
            out["ledger.jsonl.gz"].append(json.dumps({"call": c["call"], "rank": rank, "chunker": chunker}, sort_keys=True))
        out["calls.jsonl.gz"].append(json.dumps({"call": c["call"], "service": {"renderedChars": 10}}, sort_keys=True))
        out["trace.jsonl.gz"].append(json.dumps({"call": c["call"], "steps": [chunker]}, sort_keys=True))
    return out


def write_part(parts: Path, name: str, calls: list[dict], done: bool = True) -> None:
    (parts / f"calls-{name}.jsonl").write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in calls), encoding="utf-8")
    for chunker in rp.CHUNKERS:
        folder = parts / name / f"{chunker}-{rp.SETTING}"
        folder.mkdir(parents=True)
        data = {n: replay_ledger.gz_bytes(x) for n, x in lines(calls, chunker).items()}
        for n, d in data.items():
            (folder / n).write_bytes(d)
        meta = {"design": "t", "ledgerFormat": 2, "at": "t", "commit": "c", "dirtyDigest": None, "callsSha256": "p", "calls": len(calls), "index": chunker,
                "chunksSha256": "x", "settings": {}, "settingsSha256": "s", "profile": "p", "budget": {"factor": 4, "empty": 0, "scales": ["0.5", "2"]},
                "files": {n: {"sha256": hashlib.sha256(d).hexdigest(), "bytes": len(d)} for n, d in data.items()}, "seconds": 1.0, "memo": None, "gpuPeakMiBSoFar": 1}  # fmt: skip
        (folder / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    if done:
        (parts / name / "DONE").write_text("t\n", encoding="utf-8")


def test_parts_merge_into_the_files_of_one_replay_and_a_changed_call_is_not_used(tmp_path, monkeypatch):
    parts = tmp_path / "parts"
    parts.mkdir()
    monkeypatch.setattr(rp, "PARTS", parts)
    final = [call("a/R01-t1#1"), call("b/R01-t1#1"), call("a/R02-t1#1"), call("b/R02-t1#1", "new")]
    write_part(parts, "p1", [final[2], final[0]])  # a part in its own order
    write_part(parts, "p2", [final[1], call("b/R02-t1#1", "old")])  # the last call changed since (a retry): not used
    have = rp.covered()
    assert [rp.source_of(have, c) for c in final] == ["p1", "p2", "p1", None]
    write_part(parts, "rest", [final[3]])
    final_path = tmp_path / "calls-new.jsonl"
    final_path.write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in final), encoding="utf-8")
    assert rp.merge(final_path, tmp_path / "out") == 0
    for chunker in rp.CHUNKERS:
        folder = tmp_path / "out" / f"{chunker}-{rp.SETTING}"
        expected = lines(final, chunker)
        for name in FILES:
            assert (folder / name).read_bytes() == replay_ledger.gz_bytes(expected[name])
        meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
        assert meta["calls"] == 4 and meta["only"] is False and meta["set"] == "new"
        assert {p["part"]: p["used"] for p in meta["assembled"]["parts"]} == {"p1": 2, "p2": 1, "rest": 1}
    with pytest.raises(SystemExit, match="덮어쓰지 않습니다"):  # never overwritten
        rp.merge(final_path, tmp_path / "out")


def test_merge_refuses_a_set_the_parts_do_not_cover(tmp_path, monkeypatch):
    parts = tmp_path / "parts"
    parts.mkdir()
    monkeypatch.setattr(rp, "PARTS", parts)
    write_part(parts, "p1", [call("a/R01-t1#1")])
    write_part(parts, "p2", [call("a/R02-t1#1")], done=False)  # not finished: not a source
    final_path = tmp_path / "calls-new.jsonl"
    final_path.write_text("".join(json.dumps(c) + "\n" for c in (call("a/R01-t1#1"), call("a/R02-t1#1"))), encoding="utf-8")
    with pytest.raises(SystemExit, match="a/R02-t1#1"):
        rp.merge(final_path, tmp_path / "out")
