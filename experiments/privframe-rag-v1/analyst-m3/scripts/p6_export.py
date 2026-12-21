"""Design 39 §7.2: each run readable on GitHub (free: the case folders, the rule-metric lines, the key-chunk table).

For every run of the given labels, 39-records/runs/<label>/<item>-t<turn>/:
  transcript.md        every model call with an anchor (#call-07), its tokens, its visible text, its tool calls with the
                       whole input, then each tool result whole (search and open results, question rows with options and
                       purpose, the answers, every finalize input with its result and the reason a rejected one gave);
                       thinking blocks are kept folded and read by no metric
  timeline.json        the same in order as data (p6_common.timeline), what the diag-v2 judge is given
  evidence.json        per evidence id: the tool call that first returned it, the model call it first entered, the hash
                       of the chunk text, the required groups it is a key chunk or an official member of
  questions.json       the question rows of the state (status, answer, delivery) and the responder's reading
  submissions.json     every finalize: input, status, result
  retrieval-trace.jsonl copy of the run's search trace
  judges.json          the verdicts the case folder holds (issues, facts, diag-v1, diag-v2 when there)
  rules.json           the run's rule-metric line (39-records/analysis/rules/<label>.jsonl)
Writes 39-records/runs/index.json (sizes and hashes).

Usage (repository root): uv run --no-sync python experiments/privframe-rag-v1/analyst-m3/scripts/p6_export.py <label> [...]
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
LABELS = sys.argv[1:]
sys.argv = sys.argv[:1]
sys.path.insert(0, str(HERE))
import p6_common as pc  # noqa: E402
import variant_chain as vc  # noqa: E402

RUNS_OUT = pc.R39 / "runs"


def fence(text: str, lang: str = "") -> str:
    ticks = "````" if "```" in text else "```"
    return f"{ticks}{lang}\n{text}\n{ticks}"


def transcript(rec: dict[str, Any], tl: dict[str, Any], rules_line: dict[str, Any], first: dict[str, Any]) -> str:
    lines = [f"# {pc.NAMES.get(rec['label'], rec['label'])} · {rec['name']} · {rec['turn']}회차", ""]
    lines += [
        f"- 케이스 `{rec['case']}` · 분기 원본 `{rec.get('base')}` · 규칙 `{(rec.get('overrides') or {}).get('analyst.rules')}` · 프로필 `{rec.get('profile')}` ({rec.get('configHash')})",
        f"- 상태 {rec['status']} · 분석가 ${rec.get('costUsd')} · 응답기 ${rec.get('responderUsd')} · {rec.get('seconds')}초 · 모델 호출 {tl['modelCalls']}",
        f"- 첫 입력: 시스템 sha256 `{hashlib.sha256(_system(first).encode()).hexdigest()[:16]}` · 첫 메시지(관찰) sha256 `{first.get('observation_text_sha256', '')[:16]}` (전문은 케이스 폴더 `analyst/first-model-input.json`)",
        f"- 제출: {' → '.join(rules_line.get('finalizes') or []) or '없음'} · 보이는 글 {rules_line.get('visibleChars')}자 · 생각 {rules_line.get('thinkingChars')}자 (생각은 어떤 지표·판정에도 쓰지 않음)",
        "",
        "| 호출 | seq | 입력 토큰 | 출력 토큰 | 멈춤 | 도구 |",
        "|---|---|---|---|---|---|",
    ]  # fmt: skip
    for e in tl["entries"]:
        if e["kind"] == "model":
            lines.append(f"| [{e['call']:02d}](#call-{e['call']:02d}) | {e['seq']} | {e['tokensIn']} | {e['tokensOut']} | {e['stop']} | {', '.join(t['name'] for t in e['toolCalls'])} |")
    lines.append("")
    for e in tl["entries"]:
        if e["kind"] == "observation":
            lines += [f"## 관찰 (첫 메시지) · {e['chars']}자 · sha256 `{e['sha']}`", ""]
        elif e["kind"] == "model":
            lines += [f'<a id="call-{e["call"]:02d}"></a>', f"## 호출 {e['call']:02d} · seq {e['seq']} · 입력 {e['tokensIn']} · 출력 {e['tokensOut']} · {e['stop']}", ""]
            if e["text"].strip():
                lines += ["**보이는 글**", "", e["text"].strip(), ""]
            if e["thinking"] or e["redactedThinking"]:
                lines += [f"<details><summary>생각 {len(e['thinking'])}자 (판정에 쓰지 않음)</summary>", "", fence(e["thinking"]), "", "</details>", ""]
            for t in e["toolCalls"]:
                lines += [f"**도구 호출** `{t['name']}` · `{t['id']}`", "", fence(json.dumps(t["args"], ensure_ascii=False, indent=1), "json"), ""]
        elif e["kind"] == "tool":
            head = f"### 결과 `{e['name']}` · seq {e['seq']} · `{e['call']}`"
            if e["finalize"]:
                head += f" · **{ {'accepted': '접수', 'rejected': '반려', 'other': '기타'}[e['finalize']] }**"
            lines += [head, ""]
            if e["new"]:
                lines += ["새로 전달된 근거: " + ", ".join(f"`{i}`" for i in e["new"]), ""]
            lines += [fence(e["content"]), ""]
    return "\n".join(lines) + "\n"


def _system(first: dict[str, Any]) -> str:
    system = first.get("system_content") or ""
    return system if isinstance(system, str) else "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in system)


def evidence_map(tl: dict[str, Any], state: dict[str, Any], rules_line: dict[str, Any], table_items: list[dict[str, Any]], gold_rules: dict[str, Any]) -> dict[str, Any]:
    by_eid, _ = pc.chunks()
    out: dict[str, Any] = {}
    first_call: dict[str, tuple[str, str, int | None]] = {}
    for e in tl["entries"]:
        if e["kind"] == "tool":
            for i in e["new"]:
                first_call[i] = (e["call"], e["name"], e["seq"])
    from p6_rules import is_key

    for i, rec in (state.get("evidence") or {}).items():
        chunk = by_eid.get(i)
        key_of = [" | ".join(g["group"]) for g in table_items if is_key(g, i)]
        member_of = [" | ".join(g["group"]) for g in table_items if i in pc.members(g["group"], gold_rules)]
        call, name, seq = first_call.get(i, (None, None, None))
        out[i] = {
            "label": rec.get("label"), "firstToolCall": call, "firstTool": name, "firstSeq": seq, "firstModelCall": tl["firstInput"].get(i),
            "textSha": hashlib.sha256(chunk["text"].encode()).hexdigest()[:16] if chunk else None, "inIndex": chunk is not None,
            "keyChunkOf": key_of, "officialMemberOf": member_of,
        }  # fmt: skip
    return out


def main() -> int:
    from privframe.core.infra.settings import CoreSettings
    from privframe.service import goldset
    from privframe.service.runner import RunManager

    table = pc.key_table()
    gold_rules = goldset.load_rules(vc.GOLD)
    manager = RunManager(CoreSettings(), recover=False)
    index_path = RUNS_OUT / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else {}
    try:
        for label in LABELS:
            rule_lines = {json.loads(x)["case"]: json.loads(x) for x in (pc.R39 / "analysis" / "rules" / f"{label}.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()}
            for rec in pc.records(label):
                case = manager.get(rec["case"])
                state = manager.state(case)
                tl = pc.timeline(rec["case"], state.get("evidence") or {})
                folder = RUNS_OUT / label / f"{rec['name']}-t{rec['turn']}"
                folder.mkdir(parents=True, exist_ok=True)
                first = json.loads((case.dir / "analyst" / "first-model-input.json").read_text(encoding="utf-8"))
                line = rule_lines[rec["case"]]
                (folder / "transcript.md").write_text(transcript(rec, tl, line, first), encoding="utf-8")
                (folder / "timeline.json").write_text(json.dumps(tl, ensure_ascii=False, indent=1), encoding="utf-8")
                (folder / "evidence.json").write_text(json.dumps(evidence_map(tl, state, line, table["items"][rec["name"]], gold_rules), ensure_ascii=False, indent=1), encoding="utf-8")
                answers = pc._jsonl(case.dir / "responder-io.jsonl")
                (folder / "questions.json").write_text(json.dumps({"state": state.get("questions") or [], "responder": json.loads((case.dir / "answers.json").read_text(encoding="utf-8")) if (case.dir / "answers.json").exists() else None, "responderCalls": len(answers)}, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
                (folder / "submissions.json").write_text(json.dumps(pc.finalizes(tl["entries"]), ensure_ascii=False, indent=1), encoding="utf-8")
                trace = case.dir / "analyst" / "retrieval-trace.jsonl"
                if trace.exists():
                    shutil.copyfile(trace, folder / "retrieval-trace.jsonl")
                judges = {}
                for name in ("issue-judge.json", vc.JUDGE_29, "fact-judge.json", "diag-judge.json", "diag-v2.json"):
                    path = case.dir / name
                    if path.exists():
                        judges[name] = json.loads(path.read_text(encoding="utf-8"))
                (folder / "judges.json").write_text(json.dumps(judges, ensure_ascii=False, indent=1), encoding="utf-8")
                (folder / "rules.json").write_text(json.dumps(line, ensure_ascii=False, indent=1), encoding="utf-8")
                files = {p.name: {"bytes": p.stat().st_size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()[:16]} for p in sorted(folder.iterdir())}
                index[f"{label}/{rec['name']}-t{rec['turn']}"] = {"case": rec["case"], "files": files}
            print(f"{label}: 내보냄")
    finally:
        manager.close()
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    total = sum(f["bytes"] for v in index.values() for f in v["files"].values())
    print(f"runs/ 합계 {total / 1e6:.1f} MB · 실행 {len(index)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
