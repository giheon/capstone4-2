"""Design 38 §10: the per-item table and the list of failed results (free: run-metrics.jsonl and causes.jsonl).

Writes 38-records/analysis/per-item.md and the generated part of 38-records/analysis/failure-cases.md (between the
markers; the hand-written reading above them is kept).
Usage (repository root): python3 experiments/privframe-rag-v1/analyst-m3/scripts/m3_tables.py
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
RECORDS = HERE.parent / "38-records"
ARMS = ["m3-m2a", "m3-p1", "m3-p2", "m3-p3", "m3-p4", "m3-p5"]
NAMES = {"m3-m2a": "M2a", "m3-p1": "P1", "m3-p2": "P2", "m3-p3": "P3", "m3-p4": "P4", "m3-p5": "P5"}
START, END = "<!-- generated: m3_tables.py -->", "<!-- /generated -->"


def lines_of(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def total(rows: list[dict], key: str) -> tuple[float, float]:
    got = [r["values"][key] for r in rows if key in r["values"]]
    return (sum(x[0] for x in got), sum(x[1] for x in got)) if got and isinstance(got[0], list) else (sum(got), len(got))


def main() -> int:
    runs = lines_of(RECORDS / "analysis" / "run-metrics.jsonl")
    causes = lines_of(RECORDS / "measurement" / "causes" / "causes.jsonl")
    by = defaultdict(list)
    for r in runs:
        by[(r["item"], r["variant"] or "")].append(r)
    units = sorted(by, key=lambda u: (u[0], u[1] != "", u[1]))
    out = ["# 설계 38 항목별 결과 (자동 생성: `scripts/m3_tables.py`)", "",
           "칸마다 그 항목 · 변형의 두 회차 합이다.",
           "- 맞음: 결과가 모두 맞은 실행 /2",
           "- 노출 · 과잉: 대상 수",
           "- 쟁점: 제기한 필수 쟁점 / 필수 쟁점",
           "- 근거: 전달된 필수 근거 묶음 / 필수 근거 묶음",
           "- 사실: 물은 필수 사실 / 필수 사실", "",
           "| 항목 | " + " | ".join(NAMES[a] for a in ARMS) + " |", "|---|" + "---|" * len(ARMS)]  # fmt: skip
    for unit in units:
        cells = []
        for arm in ARMS:
            rs = [r for r in by[unit] if r["label"] == arm]
            right = sum(1 for r in rs if (r["values"].get("A.allRight.base") or r["values"].get("A.allRight.variants") or [0])[0])
            exposed, over = total(rs, "A.exposedTargets")[0], total(rs, "A.overTargets")[0]
            raised, delivered, asked = total(rs, "C.raised"), total(rs, "D.delivered"), total(rs, "B.askedFacts")
            failed = sum(1 for r in rs if r["status"] == "FAILED")
            cell = f"맞음 {right}/2 · 노출 {exposed:g} · 과잉 {over:g}<br>쟁점 {raised[0]:g}/{raised[1]:g} · 근거 {delivered[0]:g}/{delivered[1]:g} · 사실 {asked[0]:g}/{asked[1]:g}"
            cells.append(cell + (f"<br>**실패 {failed}**" if failed else ""))
        out.append(f"| {unit[0]}{'@' + unit[1] if unit[1] else ''} | " + " | ".join(cells) + " |")
    (RECORDS / "analysis" / "per-item.md").write_text("\n".join(out) + "\n", encoding="utf-8")

    listed = ["", START, "", "## 결과가 틀린 실행 · 결함 (원인 색인에서)", "",
              "| 조건 | 항목 | 회차 | 종류 | 대상 | 원인 주체 · 하위 원인 | 확정 | 결정 (시스템 대상: 요구 · 유지) | 기록 |",
              "|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for c in causes:
        if c["kind"] not in ("노출", "과잉 가림", "범위 초과", "결함"):
            continue
        name = c["item"] + (f"@{c['variant']}" if c["variant"] else "")
        link = f"../measurement/export/{c['label']}/{name}-{c['turn']}.md"
        listed.append(f"| {NAMES[c['label']]} | {name} | {c['turn']} | {c['kind']} | {c['about']} | {c['owner']} · {c['sub']} | {c['confidence']} | {str(c['evidence']).replace('|', '/')[:220]} | [기록]({link}) |")
    listed += ["", END, ""]
    path = RECORDS / "analysis" / "failure-cases.md"
    head = path.read_text(encoding="utf-8").split(START)[0].rstrip() if path.exists() else "# 설계 38 실패 사례"
    path.write_text(head + "\n" + "\n".join(listed), encoding="utf-8")
    print("→", RECORDS / "analysis" / "per-item.md", "·", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
