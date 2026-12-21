"""Design 39 §12 (5, 7): the per-item table and the list of failed results (free: run-metrics.jsonl and causes.jsonl).

Writes 39-records/analysis/per-item.md and the generated part of 39-records/analysis/failure-cases.md (between the
markers; the hand-written reading above them is kept). Same shape as 38's m3_tables.py, for the five judged conditions,
with the design 39 rule metrics (F1 · F2 · GA1) added and one row per run under the two-turn table.
Usage (repository root): python3 experiments/privframe-rag-v1/analyst-m3/scripts/p6_tables.py
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
RECORDS = HERE.parent / "39-records"
ARMS = ["m3-m2a", "m3-p1", "m3-p6a", "m3-p6b", "m3-p6c"]
NAMES = {"m3-m2a": "M2a", "m3-p1": "P1", "m3-p6a": "P6a", "m3-p6b": "P6b", "m3-p6c": "P6c"}
START, END = "<!-- generated: p6_tables.py -->", "<!-- /generated -->"
FAILED_KINDS = ("노출", "과잉 가림", "범위 초과", "결함")


def lines_of(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def total(rows: list[dict], key: str) -> tuple[float, float]:
    got = [r["values"][key] for r in rows if r["values"].get(key) is not None]
    if not got:
        return (0, 0)
    return (sum(x[0] for x in got), sum(x[1] for x in got)) if isinstance(got[0], list) else (sum(got), len(got))


def name_of(row: dict) -> str:
    return row["item"] + (f"@{row['variant']}" if row["variant"] else "")


def right_of(row: dict) -> int:
    return int((row["values"].get("A.allRight.base") or row["values"].get("A.allRight.variants") or [0])[0])


def frac(pair: tuple[float, float]) -> str:
    return f"{pair[0]:g}/{pair[1]:g}" if pair[1] else "–"


def main() -> int:
    runs = [r for r in lines_of(RECORDS / "analysis" / "run-metrics.jsonl") if r["label"] in ARMS]
    causes = lines_of(RECORDS / "measurement" / "causes" / "causes.jsonl")
    by = defaultdict(list)
    for r in runs:
        by[(r["item"], r["variant"] or "")].append(r)
    units = sorted(by, key=lambda u: (u[0], u[1] != "", u[1]))
    out = ["# 설계 39 항목별 결과 (자동 생성: `scripts/p6_tables.py`)", "",
           "판정까지 한 다섯 조건만 싣는다. P2~P5는 규칙 지표의 W에만 쓰였다.", "",
           "## 항목별 (두 회차 합)", "",
           "- 맞음: 결과가 모두 맞은 실행 /2",
           "- 노출 · 과잉: 대상 수",
           "- 쟁점: 제기한 필수 쟁점 / 필수 쟁점",
           "- 근거: 전달된 필수 근거 묶음 / 필수 근거 묶음 (공식 D.delivered)",
           "- 사실: 물은 필수 사실 / 필수 사실",
           "- F2: 핵심 청크를 `supports`로 등록한 묶음 / 핵심 청크가 전달된 묶음 (F1)",
           "- GA1: 답 뒤 적절 대응 / 계기 (diag-v2, 검증 통과)",
           "- 실패: 상태가 FAILED인 실행. 이번 기록에서는 모두 출력 검증 실패(모자이크한 대상의 노출, R02 계열의 포스터 얼굴 재식별)다", "",
           "| 항목 | " + " | ".join(NAMES[a] for a in ARMS) + " |", "|---|" + "---|" * len(ARMS)]  # fmt: skip
    for unit in units:
        cells = []
        for arm in ARMS:
            rs = [r for r in by[unit] if r["label"] == arm]
            right = sum(right_of(r) for r in rs)
            exposed, over = total(rs, "A.exposedTargets")[0], total(rs, "A.overTargets")[0]
            raised, delivered, asked = total(rs, "C.raised"), total(rs, "D.delivered"), total(rs, "B.askedFacts")
            failed = sum(1 for r in rs if r["status"] == "FAILED")
            cell = (f"맞음 {right}/2 · 노출 {exposed:g} · 과잉 {over:g}<br>쟁점 {frac(raised)} · 근거 {frac(delivered)} · "
                    f"사실 {frac(asked)}<br>F2 {frac(total(rs, 'F2'))} · GA1 {frac(total(rs, 'GA1'))}")
            cells.append(cell + (f"<br>**실패 {failed}**" if failed else ""))
        out.append(f"| {unit[0]}{'@' + unit[1] if unit[1] else ''} | " + " | ".join(cells) + " |")

    out += ["", "## 회차별", "",
            "| 조건 | 항목 | 회차 | 맞음 | 노출 | 과잉 | 쟁점 | 근거 | F1 | F2 | F2u | GA1 | 반려 | 비용 $ | 기록 |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    order = {a: i for i, a in enumerate(ARMS)}
    for r in sorted(runs, key=lambda r: (order[r["label"]], r["item"], r["variant"] or "", r["turn"])):
        name = name_of(r)
        link = f"../runs/{r['label']}/{name}-t{r['turn']}/transcript.md"
        out.append(" | ".join([
            f"| {NAMES[r['label']]}", name, str(r["turn"]), "✓" if right_of(r) else "✗",
            f"{total([r], 'A.exposedTargets')[0]:g}", f"{total([r], 'A.overTargets')[0]:g}",
            frac(total([r], "C.raised")), frac(total([r], "D.delivered")), frac(total([r], "F1")),
            frac(total([r], "F2")), frac(total([r], "F2u")), frac(total([r], "GA1")),
            f"{total([r], 'R.returned')[0]:g}", f"{total([r], 'R.costUsd')[0]:.3f}", f"[전사본]({link}) |"]))
    (RECORDS / "analysis" / "per-item.md").write_text("\n".join(out) + "\n", encoding="utf-8")

    listed = ["", START, "", "## 결과가 틀린 실행 · 결함 (원인 색인에서)", "",
              "| 조건 | 항목 | 회차 | 종류 | 대상 | 원인 주체 · 하위 원인 | 확정 | 결정 (시스템 대상: 요구 · 유지) | 기록 |",
              "|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for c in causes:
        if c["kind"] not in FAILED_KINDS or c["label"] not in ARMS:
            continue
        link = c["link"].replace("../../runs/", "../runs/", 1)
        listed.append(f"| {NAMES[c['label']]} | {name_of(c)} | {c['turn']} | {c['kind']} | {c['about']} | {c['owner']} · {c['sub']} | "
                      f"{c['confidence']} | {str(c['evidence']).replace('|', '/')[:220]} | [전사본]({link}) |")
    listed += ["", END, ""]
    path = RECORDS / "analysis" / "failure-cases.md"
    head = path.read_text(encoding="utf-8").split(START)[0].rstrip() if path.exists() else "# 설계 39 실패 사례"
    path.write_text(head + "\n" + "\n".join(listed), encoding="utf-8")
    print("→", RECORDS / "analysis" / "per-item.md", "·", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
