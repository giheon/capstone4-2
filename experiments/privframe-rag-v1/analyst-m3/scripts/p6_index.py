"""Design 39 §7.3: the run index of the five judged conditions (free: the run records, the case folders, the checklists).

One row per run (38's M2a · P1 48 runs and the 72 new ones): condition, item@variant, turn, case, status, cost
(analyst · responder), seconds, model calls, tokens, the largest input and output of one call, the hashes of the
system prompt, the first human message and the observation text (from the record checklist, the same values the
comparability check used), the checklist's verdict (it holds the gold-leak check), whether diag-v2 judged it and with
which inputs missing, and the links to the run's export (runs/<condition>/<item>-t<turn>/transcript.md).

Writes 39-records/measurement/runs.jsonl and index.md.
Usage (repository root): uv run --no-sync python experiments/privframe-rag-v1/analyst-m3/scripts/p6_index.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
from paths import CASES, RUNS  # noqa: E402

RECORDS = HERE.parent / "39-records"
MEASUREMENT = RECORDS / "measurement"
ARMS = ["m3-m2a", "m3-p1", "m3-p6a", "m3-p6b", "m3-p6c"]
NAMES = {"m3-m2a": "M2a", "m3-p1": "P1", "m3-p6a": "P6a", "m3-p6b": "P6b", "m3-p6c": "P6c"}
CHECKLISTS = ("checklist.m3-m2a+m3-p1.json", "checklist.m3-p6a+m3-p6b+m3-p6c.json")


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def lines_of(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path.exists() else []


def main() -> int:
    checked = {}
    for name in CHECKLISTS:
        for row in (read(MEASUREMENT / name) or {}).get("rows") or []:
            checked[row["case"]] = row
    rows = []
    for arm in ARMS:
        for record in lines_of(RUNS / f"{arm}.jsonl"):
            d = CASES / record["case"]
            item = record["item"].partition("/")[2]
            name = item + (f"@{record['variant']}" if record.get("variant") else "")
            llm = [e for e in lines_of(d / "events.jsonl") if e["kind"] == "llm" and e.get("agent") == "legal_analyst"]
            check = checked.get(record["case"])
            diag = read(d / "diag-v2.json")
            folder = f"{arm}/{name}-t{record.get('turn')}"
            rows.append({
                "arm": arm, "item": item, "variant": record.get("variant"), "turn": record.get("turn"), "case": record["case"], "status": record["status"],
                "costUsd": record.get("costUsd"), "responderUsd": record.get("responderUsd"), "seconds": record.get("seconds"), "configHash": record.get("configHash"),
                "calls": len(llm), "tokensIn": sum(int(e.get("tokensIn") or 0) + int(e.get("cachedIn") or 0) for e in llm), "tokensOut": sum(int(e.get("tokensOut") or 0) for e in llm),
                "maxInput": (check or {}).get("maxIn"), "maxOutput": (check or {}).get("maxOut"), "rules": (check or {}).get("rules"),
                "systemSha": (check or {}).get("systemSha"), "firstMessageSha": (check or {}).get("humanSha"), "observationSha": (check or {}).get("observationSha"),
                "checklist": None if check is None else (check.get("failed") or []), "diagV2": None if diag is None else (diag.get("lackingInputs") or []),
                "export": f"../runs/{folder}/transcript.md", "folder": f"../runs/{folder}/",
            })  # fmt: skip
    with (MEASUREMENT / "runs.jsonl").open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    systems = {NAMES[arm]: sorted({str(r["systemSha"]) for r in rows if r["arm"] == arm}) for arm in ARMS}
    unchecked = [r["case"] for r in rows if r["checklist"] is None]
    failed = [r["case"] for r in rows if r["checklist"]]
    out = [
        "# 설계 39 실행 색인 (자동 생성: `scripts/p6_index.py`)", "",
        f"- 판정한 다섯 조건 {len(rows)}회다. M2a · P1은 설계 38의 기록이고, P6a~c는 이번 측정이다.",
        f"- 조건별 시스템 문구 해시: {json.dumps(systems, ensure_ascii=False)}. 조건마다 하나여야 한다.",
        f"- 기록 점검표(정답 유출 검사 포함): 실패 {len(failed)}회, 점검표 없음 {len(unchecked)}회.",
        "- `diag-v2` 열: 판정됨(빠진 입력) 또는 없음.",
        "- 읽는 기록은 `기록` 열의 링크다. 폴더에는 근거 첫 등장(`evidence.json`), 질문 · 제출 원문, 시간순 타임라인, 규칙 지표 줄, 판정 요약이 있다.", "",
        "| 조건 | 항목 | 회차 | 상태 | 비용 $ (분석가 · 응답기) | 호출 | 최대 입력 · 출력 | 초 | 시스템 · 첫 메시지 · 관찰 해시 | 점검표 | diag-v2 | 케이스 | 기록 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]  # fmt: skip
    for r in rows:
        name = r["item"] + (f"@{r['variant']}" if r["variant"] else "")
        check = "없음" if r["checklist"] is None else ("통과" if not r["checklist"] else ", ".join(r["checklist"]))
        diag = "없음" if r["diagV2"] is None else ("판정됨" if not r["diagV2"] else f"판정됨 (빠짐: {', '.join(map(str, r['diagV2']))})")
        size = f"{int(r['maxInput'] or 0):,} · {int(r['maxOutput'] or 0):,}"
        out.append(f"| {NAMES[r['arm']]} | {name} | {r['turn']} | {r['status']} | {float(r['costUsd'] or 0):.3f} · {float(r['responderUsd'] or 0):.4f} | {r['calls']} | {size} | {r['seconds']} | `{r['systemSha']}` · `{r['firstMessageSha']}` · `{r['observationSha']}` | {check} | {diag} | `{r['case']}` | [전사본]({r['export']}) · [폴더]({r['folder']}) |")
    (MEASUREMENT / "index.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"{len(rows)}회 → {MEASUREMENT / 'index.md'} · 시스템 문구 {systems} · 점검표 실패 {len(failed)} · 없음 {len(unchecked)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
