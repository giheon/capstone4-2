"""Design 40 §10.2: the live runs (step 5) kept in git, and what each run received (free, after the runs).

For each label (m40b-<chunker>), per (item, variant, turn) in data/evalruns/<set>/runs/<label>.jsonl the first record
that is an outcome (COMPLETED, or an output check failure: span_cover.technical_failure), else the last one; a retry of
a technical failure is a later line, and a run that already gave an outcome is never replaced (logs/failures.md):
  40-records/runs/<label>/<item>[@<variant>]-t<turn>/
    messages.jsonl.gz      the analyst's messages at its last checkpoint: every search and read result whole (gzip, mtime 0)
    first-model-input.json · retrieval-trace.jsonl · m1-submissions.json   (copies of <case>/analyst/)
    responder-io.jsonl · score.json · case.json · events.jsonl              (copies of <case>/)
    transcript.md          for reading: each model call, its tool calls and each tool result whole
  40-records/runs/<label>/ledger.jsonl.gz: one line per original text the run received or cited, in its index's coordinates
    view "search"   a search result chunk: the call (its line in the trace) and the rank
    view "read"     a get_document block: the read number and the evidence id the block was shown under
    view "supports" an evidence id the accepted submission (m1-submissions.json, the last) registered with use "supports"
    chunk_id, doc, unit, start, end, more come from the chunk position table of the run's index (setup/chunk-positions);
    a read of a unit that is not a chunk (get_document's unit mode) is the unit's first READ_CAP characters.
  40-records/runs/<label>/runs.jsonl: the chosen fork-run lines
  40-records/runs/index.json: per run the files with size and sha256; per label the ledger's
Videos and rendered outputs stay in data/cases (not copied, not deleted).

Usage (repository root): uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/export_runs.py m40b-structured m40b-unit m40b-fixed-600 m40b-fixed-1200
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
RECORDS = HERE.parent / "40-records"
SETUP = RECORDS / "setup"
OUT = RECORDS / "runs"
SET_ID = "privframe-rag-v1"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "analyst-m3" / "scripts"))
from replay_ledger import gz_bytes  # noqa: E402
from span_cover import technical_failure  # noqa: E402

ID_LINE = re.compile(r"^\[([^\]\s]+#[^\]\s]+)\]", re.M)  # a block starts its line with its id; "↳ … [pipa#제15조]" links do not
CASE_FILES = ("responder-io.jsonl", "score.json", "case.json", "events.jsonl")
ANALYST_FILES = ("first-model-input.json", "retrieval-trace.jsonl", "m1-submissions.json")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def run_key(record: dict[str, Any]) -> str:
    item = record["item"].partition("/")[2]
    return f"{item}{'@' + record['variant'] if record.get('variant') else ''}-t{record['turn']}"


def chosen(label: str, data_dir: Path) -> list[dict[str, Any]]:
    path = data_dir / "evalruns" / SET_ID / "runs" / f"{label}.jsonl"
    last: dict[tuple[str, str, int], dict[str, Any]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            record = json.loads(line)
            key = (record["item"], record.get("variant") or "", int(record["turn"]))
            if key not in last or technical_failure(last[key]):  # the first record that is an outcome, else the last (logs/failures.md)
                last[key] = record
    return [last[k] for k in sorted(last)]


def chunker_of(record: dict[str, Any]) -> str:
    return str((record.get("overrides") or {}).get("rag.chunking") or "structured")


def text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content or [])


class Places:
    """Evidence ids and chunk ids of one index placed in original coordinates."""

    def __init__(self, positions: dict[str, dict[str, Any]], unit_length: Any, read_cap: int):
        self.positions = positions
        self.by_unit: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for row in positions.values():
            self.by_unit.setdefault((row["doc"], row["unit"]), []).append(row)
        for rows in self.by_unit.values():
            rows.sort(key=lambda r: r["start"])
        self.unit_length = unit_length
        self.read_cap = read_cap

    @staticmethod
    def coords(row: dict[str, Any]) -> dict[str, Any]:
        return {"chunk_id": row["chunk_id"], "doc": row["doc"], "kind": row["kind"], "unit": row["unit"], "start": row["start"], "end": row["end"], "more": row["more"]}

    def chunk(self, chunk_id: str) -> dict[str, Any]:
        row = self.positions.get(chunk_id)
        if row is None:
            raise SystemExit(f"조각 위치표에 없는 조각: {chunk_id}")
        return self.coords(row)

    def evidence(self, evidence_id: str) -> dict[str, Any]:
        from privframe.core.rag.chunking import parse_evidence_id

        doc, unit, at = parse_evidence_id(evidence_id)
        rows = self.by_unit.get((doc, unit or "")) or []
        if at is not None:
            exact = next((r for r in rows if r["start"] == at), None)
            if exact is not None:
                return {**self.coords(exact), "placed": "chunk"}
            raise SystemExit(f"근거 ID {evidence_id}에서 시작하는 조각이 위치표에 없습니다")
        if len(rows) == 1:  # "doc#unit": the chunk that is the whole unit
            return {**self.coords(rows[0]), "placed": "chunk"}
        if rows:
            raise SystemExit(f"근거 ID {evidence_id}: 위치 없이 여러 조각이 있는 단위")
        length = self.unit_length(doc, unit)
        if length is None:
            raise SystemExit(f"근거 ID {evidence_id}: 문서나 단위를 찾을 수 없습니다")
        return {"chunk_id": None, "doc": doc, "kind": None, "unit": unit, "start": 0, "end": min(length, self.read_cap), "more": [], "placed": "unit"}


def ledger(run: str, messages: list[dict[str, Any]], trace: list[dict[str, Any]], final: dict[str, Any], places: Places) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for number, call in enumerate(trace, 1):
        for rank, chunk_id in enumerate(call.get("result") or [], 1):
            rows.append({"run": run, "view": "search", "call": number, "toolCall": call.get("call"), "rank": rank, **places.chunk(chunk_id)})
    reads = 0
    for message in messages:
        if message["type"] != "tool" or message.get("name") != "get_document" or message.get("status") == "error":
            continue
        reads += 1
        for order, evidence_id in enumerate(ID_LINE.findall(text_of(message["content"])), 1):
            rows.append({"run": run, "view": "read", "call": reads, "toolCall": message.get("toolCallId"), "rank": order, "evidence": evidence_id, **places.evidence(evidence_id)})
    for analysis in final.get("analyses") or []:  # every kind (score.json authorityUse holds judgments and decisions only)
        for authority in analysis.get("authorities") or []:
            if authority.get("use") == "supports":
                rows.append({"run": run, "view": "supports", "analysis": analysis.get("id"), "evidence": authority["evidence_id"], **places.evidence(authority["evidence_id"])})
    return rows


def transcript(record: dict[str, Any], messages: list[dict[str, Any]]) -> str:
    lines = [f"# {record['label']} · {run_key(record)} · {record['case']}", "",
             f"상태 {record['status']} · 비용 ${record.get('costUsd', 0):.4f} (+응답기 ${record.get('responderUsd', 0):.5f}) · {record.get('seconds')}초 · 설정 해시 {record.get('configHash')}", ""]  # fmt: skip
    model = 0
    for message in messages:
        kind = message["type"]
        if kind == "human":
            lines += ["## 관찰 (첫 입력)", "", "````", text_of(message["content"]), "````", ""]
        elif kind == "ai":
            model += 1
            usage = message.get("usage") or {}
            lines += [f'## 모델 호출 {model} <a id="call-{model:02d}"></a>', "", f"토큰 입력 {usage.get('input_tokens')} · 출력 {usage.get('output_tokens')} · 멈춤 {message.get('stop')}", ""]
            visible = "".join(b.get("text", "") for b in message["content"] if isinstance(b, dict) and b.get("type") == "text") if isinstance(message["content"], list) else str(message["content"])
            if visible.strip():
                lines += [visible, ""]
            for call in message.get("toolCalls") or []:
                lines += [f"**도구 호출** `{call['name']}` ({call['id']})", "", "```json", json.dumps(call.get("args"), ensure_ascii=False, indent=1), "```", ""]
        elif kind == "tool":
            lines += [f"### 도구 결과 `{message.get('name')}` ({message.get('toolCallId')}){' · 오류' if message.get('status') == 'error' else ''}", "", "````", text_of(message["content"]), "````", ""]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("labels", nargs="+")
    parser.add_argument("--out", help="기록 폴더 대신 여기에 쓴다 (시험용)")
    args = parser.parse_args()
    out_dir = Path(args.out) if args.out else OUT

    from privframe.core.infra.settings import CoreSettings
    from privframe.core.rag.corpus import CorpusStore
    from privframe.core.rag.retrieval import READ_CAP
    from privframe.service.runner import RunManager

    import m3_records  # noqa: E402  (analyst-m3/scripts: the analyst's messages at the last checkpoint)

    settings = CoreSettings()
    cases = settings.data_dir / "cases"
    store = CorpusStore(settings.data_dir / "corpus")

    def unit_length(doc: str, unit: str | None) -> int | None:
        document = store.load_document(doc)
        found = document.unit(unit) if document is not None and unit else None
        return len(found.text) if found is not None else None

    meta = json.loads((SETUP / "chunk-positions" / "meta.json").read_text(encoding="utf-8"))
    from span_cover import positions_of

    index_path = out_dir / "index.json"
    index: dict[str, Any] = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else {"runs": {}, "labels": {}}
    manager = RunManager(settings, recover=False)
    try:
        for label in args.labels:
            records = chosen(label, settings.data_dir)
            chunkers = {chunker_of(r) for r in records}
            if len(chunkers) != 1:
                raise SystemExit(f"{label}: 청커가 하나가 아닙니다 {sorted(chunkers)}")
            chunker = chunkers.pop()
            fingerprint = meta["chunkers"][chunker]["fingerprint"]
            places = Places(positions_of(fingerprint), unit_length, READ_CAP)
            folder = out_dir / label
            if folder.exists():
                raise SystemExit(f"{folder}가 이미 있습니다. 결과 파일은 덮어쓰지 않습니다(계획서 §10.1). 다른 이름으로 옮긴 뒤 다시 하세요.")
            all_rows: list[dict[str, Any]] = []
            for record in records:
                key = run_key(record)
                case_dir = cases / record["case"]
                target = folder / key
                target.mkdir(parents=True)
                messages = [m3_records.as_row(m) for m in m3_records.conversation(manager.saver, record["case"])]
                (target / "messages.jsonl.gz").write_bytes(gz_bytes([json.dumps(m, ensure_ascii=False, default=str) for m in messages]))
                for name in ANALYST_FILES:
                    if (case_dir / "analyst" / name).exists():
                        shutil.copyfile(case_dir / "analyst" / name, target / name)
                for name in CASE_FILES:
                    if (case_dir / name).exists():
                        shutil.copyfile(case_dir / name, target / name)
                (target / "transcript.md").write_text(transcript(record, messages), encoding="utf-8")
                trace_path = target / "retrieval-trace.jsonl"
                trace = [json.loads(x) for x in trace_path.read_text(encoding="utf-8").splitlines() if x.strip()] if trace_path.exists() else []
                submissions = json.loads((target / "m1-submissions.json").read_text(encoding="utf-8")) if (target / "m1-submissions.json").exists() else []
                all_rows += ledger(f"{label}/{key}", messages, trace, submissions[-1] if submissions else {}, places)  # the accepted submission
                index["runs"][f"{label}/{key}"] = {"case": record["case"], "status": record["status"], "files": {p.name: {"bytes": p.stat().st_size, "sha256": sha256(p.read_bytes())} for p in sorted(target.iterdir())}}
            data = gz_bytes([json.dumps(r, ensure_ascii=False) for r in all_rows])
            (folder / "ledger.jsonl.gz").write_bytes(data)
            (folder / "runs.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
            views = {v: sum(1 for r in all_rows if r["view"] == v) for v in ("search", "read", "supports")}
            index["labels"][label] = {"chunker": chunker, "index": fingerprint, "runs": len(records), "completed": sum(r["status"] == "COMPLETED" for r in records),
                                      "ledger": {"bytes": len(data), "sha256": sha256(data), "rows": views, "unitReads": sum(1 for r in all_rows if r.get("placed") == "unit")}}  # fmt: skip
            print(f"{label}: 실행 {len(records)} · 원장 {views}")
    finally:
        manager.close()
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
