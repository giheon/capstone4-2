"""The records of the m1 measurement as files a reviewer can read (design 36 §5; free: the records only).

The run records and case folders stay under data/ (not in git). This writes, for the labels given, into
experiments/privframe-rag-v1/analyst-m1/36-records/measurement/:
- runs/<label>.jsonl: the run records as they are (item, variant, turn, case, status, cost, the scorer's lines);
- <label>/<item>[@variant]-<turn>.md: one run, readable from top to bottom: how it ended and what it scored, the
  answers the analyst was given, every tool call in order with what it asked and (for ask_user, finalize and
  inspect_visual in full, for search and reading by its first line) what came back, the format check's verdicts,
  the answers the card responder gave with its reasons, and the submission that was accepted, whole;
- index.md: every run of every label in one table.
The first message's observation is left out of the per-run file (it is the same for every run of an item; one copy
per item is written to observation/<item>.txt from a run under rules m1).

Usage (from repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/scripts/m1_export.py [--to=<folder under experiments/privframe-rag-v1>] <label> [<label> ...]
(default: analyst-m1/36-records/measurement; design 37: analyst-m2/37-records/measurement)"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

FULL = ("ask_user", "finalize", "inspect_visual")
LINES = {
    "gold.result.exposure": "노출률", "gold.result.over": "과잉 가림률", "gold.analysis.mask": "가림 판단율", "gold.analysis.keep": "남김 판단율", "gold.analysis.cited": "필수 근거 인용률",
    "gold.analysis.issues": "쟁점 제기율", "gold.analysis.person_facts": "사람 사실 확보율", "gold.analysis.reflected_person": "사람 사실 반영", "gold.analysis.asked_other": "그 밖의 필수 사실 질문율",
    "gold.analysis.misused": "판례 사용 오류", "gold.result.checks": "출력 검증 통과율",
}  # fmt: skip


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def run_text(record: dict[str, Any], directory: Path, label: str) -> tuple[str, str | None]:
    """(the run as markdown, the observation of its first message when it is an m1 run)."""
    events = [json.loads(line) for line in (directory / "events.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    detail = (read(directory / "case.json") or {}).get("detail") or {}
    name = record["item"].partition("/")[2] + (f"@{record['variant']}" if record.get("variant") else "")
    out = [f"# {name} · {record.get('turn')}회차 · {label}", "", f"- 케이스 `{record['case']}` · 상태 {record['status']} · 비용 ${float(record.get('costUsd') or 0):.4f} · 기록 시각 {record.get('at')}"]
    if detail.get("error"):
        out.append(f"- 오류: {detail['error']}")
    lines = record.get("lines") or {}
    out.append("- 채점: " + (" · ".join(f"{LINES.get(k, k)} {v}" for k, v in lines.items()) or "없음" + (f" ({record.get('scoreError')})" if record.get("scoreError") else "")))
    summary = ((read(directory / "score.json") or {}).get("targets") or {}).get("summary") or {}
    if summary:
        out.append(f"- 대상: 가릴 대상 {summary.get('maskTargets')} 중 노출 {summary.get('exposed')} · 남길 대상 {summary.get('keepTargets')} 중 과잉 가림 {summary.get('overdone')}")
    first = next((e["text"] for e in events if e["kind"] == "message" and e.get("role") == "user"), "")
    mission = first.startswith("[관찰 정보]")
    start = first.find("[사용자 답변]" if mission else "[사용자가 답한 사실]")
    out += ["", "## 첫 메시지 (관찰 정보 뒤)", "", "```", first[start:] if start >= 0 else "(없음)", "```", "", "## 분석가의 도구 호출과 반환", ""]
    results = {str(e.get("call")): e for e in events if e["kind"] == "tool.result"}
    number = 0
    for event in events:
        if event["kind"] == "validator" and str(event.get("node", "")).startswith("legal_analyst"):
            out.append(f"- 제출 검증: {'통과' if event.get('ok') else '반환'}" + ("" if event.get("ok") else " — " + " / ".join(event.get("issues") or [])))
        if event["kind"] == "message" and event.get("role") == "user" and event.get("text") != first:
            out += [f"- (코드가 보낸 글) {event['text']}"]
        if event["kind"] != "tool.call" or event.get("agent") != "legal_analyst":
            continue
        number += 1
        tool = str(event.get("tool"))
        try:
            args = json.loads(event.get("args") or "{}")
        except ValueError:
            args = {"raw": event.get("args")}
        result = results.get(str(event.get("call"))) or {}
        text = str(result.get("text") or "")
        if tool in FULL:
            shown = args if tool != "finalize" else {key: (f"{len(value)}건" if isinstance(value, list) else value) for key, value in args.items()}
            out += [f"### {number}. {tool}", "", "```json", json.dumps(shown, ensure_ascii=False, indent=1), "```", "", "반환:", "", "```", text, "```", ""]
        else:
            said = json.dumps(args, ensure_ascii=False)
            out += [f"### {number}. {tool} {said}", "", f"반환(첫 줄): {text.splitlines()[0] if text else '(없음)'}" + ("" if str(result.get("ok")) != "False" else " — 실행되지 않음"), ""]
    answers = read(directory / "answers.json") or {}
    if answers.get("questions"):
        out += ["## 응답기의 답 (상황 카드에서)", "", "| 질문 | 사실 키 | 답 | 카드의 사실 | 까닭 |", "|---|---|---|---|---|"]
        for row in answers["questions"]:
            given = row.get("answer") if not row.get("typed") else f"기타: {row.get('text')}"
            flags = " (카드에 없음)" if row.get("offCard") else " (맞는 선택지 없음)" if row.get("noOption") else " (숨긴 사실)" if row.get("hidden") else ""
            out.append(f"| {row.get('id')} | {row.get('factKey')} | {given}{flags} | {', '.join(row.get('cardFacts') or []) or '—'} | {str(row.get('reason') or '').replace('|', '/')} |")
        out.append("")
    submissions = read(directory / "analyst" / "m1-submissions.json")
    final = submissions[-1] if submissions else next((json.loads(e["args"]) for e in reversed(events) if e["kind"] == "tool.call" and e.get("tool") == "finalize" and e.get("agent") == "legal_analyst"), None)
    out += ["## 제출" + (" (접수된 것)" if submissions else " (마지막 finalize 호출)"), "", "```json", json.dumps(final, ensure_ascii=False, indent=1) if final else "없음", "```", ""]
    verdict = read(directory / "fact-judge.json")
    if verdict:  # design 37 §4: the fact judge's verdict, when the run was judged
        out += [f"## 사실 판정 ({verdict.get('criteria')} · {verdict.get('model')})", "", "| 사실 | 인물 | 판정 | 코드가 정함 | 붙은 질문 | 까닭 |", "|---|---|---|---|---|---|"]
        out += [f"| {f['fact']} | {f['person'] or '사안'} | {f['status']} | {'예' if f.get('byCode') else ''} | {', '.join(f.get('questions') or [])} | {str(f.get('why') or '').replace('|', '/')} |" for f in verdict.get("facts") or []]
        out += ["", "| 질문 단위 | 오류 | 까닭 |", "|---|---|---|"]
        out += [f"| {q['unit']} | {', '.join(q['errors'] or []) if q['errors'] is not None else '판정 없음'} | {str(q.get('why') or '').replace('|', '/')} |" for q in verdict.get("questions") or []]
        out += ["", "| 받지 못한 사실 | 인물 | 설명 | 있는 곳 |", "|---|---|---|---|"]
        out += [f"| {x['fact']} | {x['person'] or '사안'} | {x['level']} | {', '.join(x.get('where') or [])} |" for x in verdict.get("explanations") or []]
        out.append("")
    return "\n".join(out), (first[:start].rstrip() if mission and start > 0 else None)


def main(labels: list[str], folder: str = "analyst-m1/36-records/measurement") -> None:
    from paths import CASES, EXPERIMENT, RUNS

    target = EXPERIMENT / folder
    (target / "runs").mkdir(parents=True, exist_ok=True)
    (target / "observation").mkdir(exist_ok=True)
    index = ["# 측정 실행 목록", "", "| 라벨 | 항목 | 회차 | 상태 | 비용 | 노출 | 과잉 가림 | 케이스 | 기록 |", "|---|---|---|---|---|---|---|---|---|"]
    for label in labels:
        source = RUNS / f"{label}.jsonl"
        shutil.copyfile(source, target / "runs" / f"{label}.jsonl")
        records = [json.loads(line) for line in source.read_text(encoding="utf-8").splitlines() if line.strip()]
        (target / label).mkdir(exist_ok=True)
        for record in records:
            name = record["item"].partition("/")[2] + (f"@{record['variant']}" if record.get("variant") else "")
            text, observation = run_text(record, CASES / record["case"], label)
            path = target / label / f"{name}-{record.get('turn')}.md"
            path.write_text(text, encoding="utf-8")
            if observation and not (target / "observation" / f"{name.partition('@')[0]}.txt").exists():
                (target / "observation" / f"{name.partition('@')[0]}.txt").write_text(observation + "\n", encoding="utf-8")
            summary = ((read(CASES / record["case"] / "score.json") or {}).get("targets") or {}).get("summary") or {}
            index.append(f"| {label} | {name} | {record.get('turn')} | {record['status']} | ${float(record.get('costUsd') or 0):.2f} | {summary.get('exposed', '—')} | {summary.get('overdone', '—')} | `{record['case']}` | [{path.name}](./{label}/{path.name}) |")
        print(f"{label}: {len(records)}회 → {target / label}")
    (target / "index.md").write_text("\n".join(index) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parent))
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    given = sys.argv[1:]
    folder = next((a.split("=", 1)[1] for a in given if a.startswith("--to=")), "analyst-m1/36-records/measurement")
    main([a for a in given if not a.startswith("--to=")], folder)
