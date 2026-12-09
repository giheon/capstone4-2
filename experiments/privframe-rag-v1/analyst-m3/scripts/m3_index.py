"""Design 38 §6.3 · §6.4: the run index and the raw parts of the export (free: the case folders and run records).

1. measurement/runs.jsonl and index.md — one row per run: arm, item@variant, turn, case, status, cost (analyst ·
   responder), tokens, the largest cumulative input and output of one analyst call, seconds, the analyst's route,
   the hashes of the system prompt, the first human message and the observation text, whether the observation files
   are the base run's (setup/observations.json), the record checklist's verdict, and the link to the readable export.
2. measurement/export/raw/<arm>/<item>[@variant]-<turn>.json — what the readable export shows only in part: every
   question row as made (delivered or not, with its reason and renamed values), every submission (returned ones
   whole, with the format check's sentences), the responder's calls as written.
3. measurement/evidence-texts.jsonl — every authority text the analyst was given, once per evidence ID.

The readable per-run files come from scripts/m1_export.py --to=analyst-m3/38-records/measurement/export.
Usage (repository root): uv run --no-sync python experiments/privframe-rag-v1/analyst-m3/scripts/m3_index.py
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
from paths import CASES, RUNS  # noqa: E402

RECORDS = HERE.parent / "38-records"
MEASUREMENT = RECORDS / "measurement"
ARMS = ["m3-m2a", "m3-p1", "m3-p2", "m3-p3", "m3-p4", "m3-p5"]
NAMES = {"m3-m2a": "M2a", "m3-p1": "P1", "m3-p2": "P2", "m3-p3": "P3", "m3-p4": "P4", "m3-p5": "P5"}
OBSERVATION_FILES = ("perception/persons.json", "perception/tracks.json", "perception/linked_observations.json", "perception/person_attributes.json", "perception/texts.json", "perception/segments.json")


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def sha(text: str | bytes, n: int = 12) -> str:
    return hashlib.sha256(text.encode("utf-8") if isinstance(text, str) else text).hexdigest()[:n]


def lines_of(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path.exists() else []


def main() -> int:
    from privframe.core.infra.settings import CoreSettings
    from privframe.service.runner import RunManager

    bases = read(RECORDS / "setup" / "observations.json") or {}
    checklist = read(MEASUREMENT / "checklist.m3-m2a+m3-p1+m3-p2+m3-p3+m3-p4+m3-p5.json") or {}
    failed_checks = {row["case"]: row.get("failed") or [] for row in checklist.get("rows") or []}
    manager = RunManager(CoreSettings(), recover=False)
    rows, texts = [], {}
    try:
        for arm in ARMS:
            for record in lines_of(RUNS / f"{arm}.jsonl"):
                d = CASES / record["case"]
                item = record["item"].partition("/")[2]
                name = item + (f"@{record['variant']}" if record.get("variant") else "")
                first = read(d / "analyst" / "first-model-input.json") or {}
                llm = [e for e in lines_of(d / "events.jsonl") if e["kind"] == "llm" and e.get("agent") == "legal_analyst"]
                base = bases.get(item) or {}
                same = [f for f in OBSERVATION_FILES if (d / f).exists() and sha((d / f).read_bytes(), 64) == (base.get("sha256") or {}).get(f)]
                state = manager.state(manager.get(record["case"]))
                for eid, ev in (state.get("evidence") or {}).items():
                    texts.setdefault(eid, {"id": eid, **{k: ev.get(k) for k in ("docId", "doc_id", "label", "citation", "kind", "authority", "text") if k in ev}})
                row = {
                    "arm": arm, "item": item, "variant": record.get("variant"), "turn": record.get("turn"), "case": record["case"], "status": record["status"],
                    "costUsd": record.get("costUsd"), "responderUsd": record.get("responderUsd"), "seconds": record.get("seconds"), "configHash": record.get("configHash"), "base": record.get("base"),
                    "calls": len(llm), "tokensIn": sum(int(e.get("tokensIn") or 0) + int(e.get("cachedIn") or 0) for e in llm), "tokensOut": sum(int(e.get("tokensOut") or 0) for e in llm),
                    "maxInput": max((int(e.get("tokensIn") or 0) + int(e.get("cachedIn") or 0) for e in llm), default=0), "maxOutput": max((int(e.get("tokensOut") or 0) for e in llm), default=0),
                    "route": sorted({str(e.get("model")) for e in llm}), "rules": first.get("rules"),
                    "systemSha": sha(first.get("system_content") or ""), "firstMessageSha": sha(first.get("human_text") or ""), "observationSha": str(first.get("observation_text_sha256") or "")[:12],
                    "observationSameAsBase": f"{len(same)}/{len(OBSERVATION_FILES)}", "checklistFailed": failed_checks.get(record["case"], []),
                    "export": f"export/{arm}/{name}-{record.get('turn')}.md", "raw": f"export/raw/{arm}/{name}-{record.get('turn')}.json",
                }  # fmt: skip
                rows.append(row)
                raw = {"questions": state.get("questions") or [], "submissions": read(d / "analyst" / "m1-submissions.json") or [],
                       "formatChecks": [e for e in lines_of(d / "events.jsonl") if e["kind"] == "validator"], "responder": lines_of(d / "responder-io.jsonl")}  # fmt: skip
                out = MEASUREMENT / "export" / "raw" / arm / f"{name}-{record.get('turn')}.json"
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
    finally:
        manager.close()
    with (MEASUREMENT / "runs.jsonl").open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    with (MEASUREMENT / "evidence-texts.jsonl").open("w", encoding="utf-8") as f:
        for eid in sorted(texts):
            f.write(json.dumps(texts[eid], ensure_ascii=False) + "\n")
    systems = {arm: sorted({r["systemSha"] for r in rows if r["arm"] == arm}) for arm in ARMS}
    lines = ["# 설계 38 실행 색인 (자동 생성: `scripts/m3_index.py`)", "",
             f"144회 · 조건별 시스템 문구 해시 {json.dumps(systems, ensure_ascii=False)} (조건마다 하나여야 함) · 관찰 파일이 기준 실행과 같은지는 `관찰` 열(같은 파일 수/{len(OBSERVATION_FILES)}).",
             "읽는 기록은 `export/<조건>/…md`(m1_export.py), 원문 묶음은 `export/raw/…json`(질문 줄 전부 · 제출 전부 · 형식 검증 · 응답기 호출), 근거 본문은 `evidence-texts.jsonl`(ID마다 한 번).", "",
             "| 조건 | 항목 | 회차 | 상태 | 비용 $ (분석가 · 응답기) | 호출 | 최대 입력 · 출력 | 초 | 경로 | 시스템 · 첫 메시지 · 관찰 해시 | 관찰 | 점검표 | 케이스 | 기록 |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for r in rows:
        name = r["item"] + (f"@{r['variant']}" if r["variant"] else "")
        lines.append(f"| {NAMES[r['arm']]} | {name} | {r['turn']} | {r['status']} | {float(r['costUsd'] or 0):.3f} · {float(r['responderUsd'] or 0):.4f} | {r['calls']} | {r['maxInput']:,} · {r['maxOutput']:,} | {r['seconds']} | {' · '.join(r['route'])} | `{r['systemSha']}` · `{r['firstMessageSha']}` · `{r['observationSha']}` | {r['observationSameAsBase']} | {'통과' if not r['checklistFailed'] else ', '.join(r['checklistFailed'])} | `{r['case']}` | [md](./{r['export']}) · [raw](./{r['raw']}) |")
    (MEASUREMENT / "index.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(rows)}회 → {MEASUREMENT / 'index.md'} · 근거 본문 {len(texts)}개 · 시스템 문구 {systems}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
