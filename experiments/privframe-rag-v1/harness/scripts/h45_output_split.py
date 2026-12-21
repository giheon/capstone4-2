"""Design 45 B2: where the analyst's output tokens go (free: reads saved runs only, no model call).

For every analyst model call (`llm` event of legal_analyst/model) of a label:
- thinking = `reasoningOut`, Anthropic's `usage.output_tokens_details.thinking_tokens` as recorded by
  core/infra/events.py — measured by the API;
- visible = tokensOut − thinking (measured);
- the visible tokens are split between the parts the call emitted — finalize arguments, other tool-call arguments
  (per tool), assistant text — in proportion to their characters as recorded in the events (`tool.call.args`,
  `message role=assistant`). The split is exact for a call that emitted one part only (most finalize calls) and an
  apportionment otherwise.

Each finalize call is labelled by what came before it: the run's first submission, or a resubmission after a format
return, a completion-check (K) return or a grader return (the previous finalize result text). For a resubmission the
items (analyses · decisions · limits) that are identical, as JSON, to an item of the previous submission are counted:
their share of the resubmitted characters, applied to the call's finalize tokens, is the output a partial-revision
system would not have to emit again (an upper bound: it assumes the unchanged items cost nothing to keep and that the
thinking behind the resubmission is not saved). Analyses are also matched by id with equal grounds_ko.

Phases: before the first submission; after it; for runs with a grader, after the grader's return.

Latency: 5.73 ms per output token (the fit of context.v10-rag+h44-e+h44-b.md §4; with D's calls the fit is 6.07).
Price: Sonnet 5.5 output $10 per million tokens.

Usage (repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/harness/scripts/h45_output_split.py LABEL [LABEL ...]
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path
from statistics import mean, median

from privframe.core.analyst import prompts
from privframe.core.infra.settings import CoreSettings
from privframe.service.runner import RunManager

SET = "privframe-rag-v1"
OUT = Path(__file__).resolve().parents[1] / "45-records" / "metrics"
AGENT = "legal_analyst"
ACCEPTED = "제출이 접수됨."
K_HEAD = prompts.M44_CHECKS_RETURNED.split("{issues}")[0].strip()
G_HEAD = prompts.M44_GRADER_RETURNED.split("{issues}")[0].strip()
MS_PER_TOKEN = 5.73
USD_PER_TOKEN = 10.0 / 1e6
SECTIONS = ("analyses", "decisions", "limits")
ANALYSIS_FIELDS = ("issue_ko", "conclusion_ko", "grounds_ko", "question_ids", "affected_targets", "authorities")


def load_events(case_dir: Path) -> list[dict]:
    rows = [json.loads(x) for x in (case_dir / "events.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    for e in rows:
        e["seq"] = int(e.get("seq") or 0)
    return sorted(rows, key=lambda e: e["seq"])


def chars(value: object) -> int:
    return len(value) if isinstance(value, str) else len(json.dumps(value, ensure_ascii=False))


def parse(args: object) -> dict | None:
    if isinstance(args, dict):
        return args
    try:
        value = json.loads(args) if isinstance(args, str) else None
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def result_kind(text: str) -> str:
    if text == ACCEPTED:
        return "accepted"
    if text.startswith(K_HEAD):
        return "K"
    if text.startswith(G_HEAD):
        return "grader"
    return "format"  # the format check's return or a tool error (e.g. arguments cut by the output cap)


def items(sub: dict, section: str) -> list[dict]:
    """A section's items; a model sometimes sends a list as one JSON string (the format check reads it the same way)."""
    value = sub.get(section)
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return []
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


def key_of(section: str, item: dict) -> str:
    """Which earlier item an item is the revision of: analyses by id, decisions by their targets, limits by kind and
    the analyses and targets they are about (a limit has no id)."""
    if section == "analyses":
        return str(item.get("id"))
    if section == "decisions":
        return json.dumps(sorted(map(str, item.get("targets") or [])))
    return json.dumps([item.get("kind"), sorted(map(str, item.get("about_analyses") or [])), sorted(map(str, item.get("about_targets") or []))])


def unchanged(sub: dict, prev: dict) -> dict:
    """Characters of `sub` that repeat an item of `prev` exactly (item level), characters of fields equal to the same
    field of the matching earlier item (field level), and analyses with the same id and grounds_ko."""
    same = fields = total = 0
    for section in SECTIONS:
        before = {json.dumps(item, ensure_ascii=False, sort_keys=True) for item in items(prev, section)}
        earlier = {key_of(section, item): item for item in items(prev, section)}
        for item in items(sub, section):
            n = chars(item)
            total += n
            same += n if json.dumps(item, ensure_ascii=False, sort_keys=True) in before else 0
            match = earlier.get(key_of(section, item))
            if match is not None:
                fields += sum(chars({k: v}) for k, v in item.items() if match.get(k) == v)
    grounds = {a.get("id"): a.get("grounds_ko") for a in items(prev, "analyses")}
    analyses = items(sub, "analyses")
    kept = sum(1 for a in analyses if a.get("id") in grounds and grounds[a.get("id")] == a.get("grounds_ko"))
    earlier_a = {a.get("id"): a for a in items(prev, "analyses")}
    pairs = [(a, earlier_a[a.get("id")]) for a in analyses if a.get("id") in earlier_a]
    equal = {k: sum(1 for a, b in pairs if a.get(k) == b.get(k)) for k in ANALYSIS_FIELDS}
    similar = [SequenceMatcher(None, a.get("grounds_ko") or "", b.get("grounds_ko") or "").ratio() for a, b in pairs]
    return {"sameChars": same, "sameFieldChars": fields, "itemChars": total, "analyses": len(analyses), "sameGrounds": kept,
            "matched": len(pairs), "equalFields": equal, "groundsSimilarity": similar}  # fmt: skip


def run_row(events: list[dict]) -> dict:
    mine = [e for e in events if e.get("agent") == AGENT]
    results = {e.get("call"): e for e in mine if e.get("kind") == "tool.result"}
    finals = [e for e in mine if e.get("kind") == "tool.call" and e.get("tool") == "finalize"]
    kinds = [result_kind(str((results.get(f.get("call")) or {}).get("text") or "")) for f in finals]
    label_of = {}
    for i, f in enumerate(finals):
        label_of[f.get("call")] = "first" if i == 0 else f"after_{kinds[i - 1]}"
    first_seq = finals[0]["seq"] if finals else None
    g_back = next((results[f.get("call")]["seq"] for f, k in zip(finals, kinds) if k == "grader" and f.get("call") in results), None)
    # group each model call with the assistant text and tool calls reported after it (events.py emits them in a row)
    calls, current = [], None
    for e in mine:
        if e.get("kind") == "llm" and e.get("node") == f"{AGENT}/model":
            current = {"seq": e["seq"], "out": int(e.get("tokensOut") or 0), "think": int(e.get("reasoningOut") or 0), "ms": int(e.get("ms") or 0), "parts": []}
            calls.append(current)
        elif current is not None and e.get("kind") == "tool.call":
            current["parts"].append((("finalize:" + label_of.get(e.get("call"), "?")) if e.get("tool") == "finalize" else "tool:" + str(e.get("tool")), chars(e.get("args") or ""), e))
        elif current is not None and e.get("kind") == "message" and e.get("role") == "assistant":
            current["parts"].append(("text", chars(e.get("text") or ""), e))
    split: dict[str, float] = defaultdict(float)
    phases: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    ratios, resub = [], []
    prev_sub = None
    for c in calls:
        visible = max(c["out"] - c["think"], 0)
        total_chars = sum(n for _, n, _ in c["parts"])
        phase = "before_first" if first_seq is None or c["seq"] <= first_seq else "after_grader" if g_back is not None and c["seq"] > g_back else "after_first"
        phases[phase]["out"] += c["out"]
        phases[phase]["think"] += c["think"]
        split["think"] += c["think"]
        if not total_chars:
            split["unattributed"] += visible
            phases[phase]["unattributed"] += visible
            continue
        if len(c["parts"]) == 1 and c["parts"][0][0].startswith("finalize") and total_chars > 2000:
            ratios.append(visible / total_chars)
        for name, n, event in c["parts"]:
            tokens = visible * n / total_chars
            key = "finalize" if name.startswith("finalize") else "tools" if name.startswith("tool:") else "text"
            split[name] += tokens
            phases[phase][key] += tokens
            if name.startswith("finalize"):
                sub = parse(event.get("args"))
                if name != "finalize:first" and sub is not None and prev_sub is not None:
                    u = unchanged(sub, prev_sub)
                    share = u["sameChars"] / n if n else 0.0
                    fshare = min(u["sameFieldChars"] / n, 1.0) if n else 0.0
                    resub.append({"label": name.split(":", 1)[1], "tokens": tokens, "sameTokens": tokens * share, "share": share,
                                  "sameFieldTokens": tokens * fshare, "fieldShare": fshare, **u})  # fmt: skip
                if sub is not None:
                    prev_sub = sub
    return {"calls": len(calls), "out": sum(c["out"] for c in calls), "ms": sum(c["ms"] for c in calls), "split": dict(split),
            "phases": {k: dict(v) for k, v in phases.items()}, "ratios": ratios, "resubmissions": resub,
            "finalizeKinds": [label_of[f.get("call")] + "→" + k for f, k in zip(finals, kinds)]}  # fmt: skip


def table(rows: list[dict], label: str) -> list[str]:
    mine = [r for r in rows if r["label"] == label]
    n = len(mine)
    tot = sum(r["out"] for r in mine)
    keys = sorted({k for r in mine for k in r["split"]}, key=lambda k: (not k.startswith("think"), not k.startswith("finalize"), k))
    lines = [f"### {label} ({n}회)", "", f"출력 토큰 평균 {tot / n:,.0f} / 실행 (분석가 모델 호출 {mean(r['calls'] for r in mine):.2f}회)", "",
             "| 부분 | 토큰 / 실행 | 몫 | 측정 방식 |", "|---|---|---|---|"]  # fmt: skip
    how = {"think": "API 보고(사고 토큰)", "text": "보이는 출력 × 글자 비례", "unattributed": "글자 없는 호출의 보이는 출력"}
    for k in keys:
        v = sum(r["split"].get(k, 0) for r in mine)
        name = {"think": "사고", "text": "응답 글", "unattributed": "(부분 없음)"}.get(k, k.replace("finalize:", "finalize · ").replace("tool:", "도구 인자 · "))
        lines.append(f"| {name} | {v / n:,.0f} | {v / tot:.1%} | {how.get(k, '보이는 출력 × 글자 비례')} |")
    fin = sum(v for r in mine for k, v in r["split"].items() if k.startswith("finalize"))
    fin_first = sum(r["split"].get("finalize:first", 0) for r in mine)
    lines += ["", f"finalize 합 {fin / n:,.0f} / 실행 ({fin / tot:.1%}) · 첫 제출 {fin_first / n:,.0f} · 재제출 {(fin - fin_first) / n:,.0f} ({(fin - fin_first) / tot:.1%})", ""]
    lines += ["| 단계 | 출력 / 실행 | 사고 | finalize | 다른 도구 인자 | 응답 글 |", "|---|---|---|---|---|---|"]
    for ph, ko in (("before_first", "첫 제출까지"), ("after_first", "첫 제출 뒤"), ("after_grader", "채점 되돌림 뒤")):
        vals = [r["phases"].get(ph, {}) for r in mine]
        if not any(vals):
            continue
        s = lambda key: sum(v.get(key, 0) for v in vals) / n  # noqa: E731
        lines.append(f"| {ko} | {s('out'):,.0f} | {s('think'):,.0f} | {s('finalize'):,.0f} | {s('tools'):,.0f} | {s('text'):,.0f} |")
    resubs = [x for r in mine for x in r["resubmissions"]]
    same = sum(x["sameTokens"] for x in resubs)
    lines += ["", f"재제출(파싱된 것) {len(resubs)}개 · 앞 제출과 똑같은 항목의 글자 몫 평균 {mean(x['share'] for x in resubs):.1%}" if resubs else "재제출 없음",
              f"같은 id · 같은 grounds_ko 분석: {sum(x['sameGrounds'] for x in resubs)}/{sum(x['analyses'] for x in resubs)}" if resubs else "", ""]  # fmt: skip
    by = defaultdict(list)
    for x in resubs:
        by[x["label"]].append(x)
    if resubs:
        lines += ["| 재제출 이유 | 수 | finalize 토큰 합 / 실행 | 앞 제출과 같은 항목 / 실행 (몫) | 같은 필드 / 실행 (몫) |", "|---|---|---|---|---|"]
        for k, xs in sorted(by.items()):
            t, s_, f_ = sum(x["tokens"] for x in xs), sum(x["sameTokens"] for x in xs), sum(x["sameFieldTokens"] for x in xs)
            lines.append(f"| {k} | {len(xs)} | {t / n:,.0f} | {s_ / n:,.0f} ({s_ / t:.1%}) | {f_ / n:,.0f} ({f_ / t:.1%}) |")
    if resubs:
        lines += ["", "같은 id로 이어지는 분석의 필드가 앞 제출과 같은 비율 (재제출 이유별)", "",
                  "| 재제출 이유 | 같은 id 분석 / 재제출 분석 | issue | conclusion | grounds | question_ids | affected_targets | authorities | grounds 글 유사도 평균 |", "|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
        for k, xs in sorted(by.items()):
            matched, total_a = sum(x["matched"] for x in xs), sum(x["analyses"] for x in xs)
            cells = " | ".join(f"{sum(x['equalFields'][f] for x in xs) / matched:.0%}" if matched else "—" for f in ANALYSIS_FIELDS)
            sims = [v for x in xs for v in x["groundsSimilarity"]]
            lines.append(f"| {k} | {matched}/{total_a} | {cells} | {mean(sims):.3f} |" if sims else f"| {k} | {matched}/{total_a} | {cells} | — |")
        lines.append("")
    run_out_usd = mean(r["usd"] for r in mine)
    run_sec = mean(r["seconds"] for r in mine)
    field = sum(x["sameFieldTokens"] for x in resubs)
    for title, amount in (("항목 단위(바뀌지 않은 항목은 다시 쓰지 않음)", same), ("필드 단위(바뀌지 않은 필드는 다시 쓰지 않음)", field)):
        per_run = amount / n
        lines += [f"**부분 수정의 상한 — {title}:** {per_run:,.0f}토큰 / 실행 = 출력의 {amount / tot:.1%} · ${per_run * USD_PER_TOKEN:.4f} / 실행"
                  f"(실행 비용 ${run_out_usd:.3f}의 {per_run * USD_PER_TOKEN / run_out_usd:.1%}) · {per_run * MS_PER_TOKEN / 1000:.1f}초 / 실행(실행 시간 {run_sec:.0f}초의 {per_run * MS_PER_TOKEN / 1000 / run_sec:.1%})", ""]  # fmt: skip
    ratios = [x for r in mine for x in r["ratios"]]
    if ratios:
        lines += [f"확인: finalize만 낸 호출에서 보이는 출력 토큰 / 인자 글자 = 중앙값 {median(ratios):.3f} (호출 {len(ratios)}개)", ""]
    return lines


# B0 is a code reading, not a measurement (2026-12-12); it is kept here so the .md is whole when the script reruns.
B0 = """## B0 — B가 고친 연결(한계 ↔ 질문 · 분석)이 사용자에게 보이나 (코드 읽기, 2026-12-12)

B의 K3는 미확정 답(모름 · 나중에)을 법적 분석이나 limits의 `question_ids`에 잇고, 그 분석을 든 limits가 `about_analyses`로 잇게 만든다. 제출은 계약으로 `unresolved[*].aboutAnalyses` · `aboutTargets` · `questionIds`가 된다(`backend/src/privframe/core/analyst/agents/casework_m1.py:909`).

| 연결 | 보고서 JSON · HTML · 결과 화면에 보이나 | 근거 |
|---|---|---|
| 한계 → 분석 (`about_analyses`) | **보인다.** 쟁점(분석)마다 그 분석을 든 한계가 \"남은 한계\"로 붙는다 | `core/workflow/report.py:104-109`(`build_issues`의 `said`), HTML `report.py:942`, 화면 `frontend/src/service/stages/Result.tsx:58-70`. 검토 안내 재료도 대상 · 분석으로 한계를 고른다(`core/workflow/explain.py:192-195`) |
| 한계 → 대상 (`about_targets`) | 보인다 | 한계 목록의 \"대상\"(`report.py:334`, HTML `report.py:907`, `Result.tsx:247`) |
| 한계 → 질문 (`question_ids`) | **보이지 않는다.** 계약에는 `questionIds`로 실리지만 보고서 · 검토 안내 · 화면 어디에서도 읽지 않는다(백엔드 `core/workflow` · 프런트엔드 `src` 검색 0건) | `casework_m1.py:909`만 씀. 한계 절은 id · 종류 · 항목 · 이유 · 대상만 보인다(`report.py:331-336`, `report.py:906-907`, `Result.tsx:237-251`) |
| 분석 → 질문 (`question_ids` → `dependsOnQuestions`) | 일부 보인다. 쟁점의 \"확인한 사실\"은 답을 받은 질문만 \"질문 → 답\"으로 싣고, 나중에(deferred) 질문은 빠진다 | `report.py:98-102`(`fact`: status가 answered가 아니면 None), `report.py:114` |

읽은 것: K3가 메운 두 갈래 가운데 \"분석에 기댄 한계\"는 사용자에게 보이지만, \"이 한계가 어느 질문의 미확정 답에서 왔는지\"는 보고서에 드러나지 않는다. B를 E보다 고를 이유(구조 요건)의 절반은 화면에 닿지 않는다. 고치려면 한계 절에 질문(질문 → 답 또는 \"나중에\")을 붙이면 된다(이번 계획 범위 밖, 서비스 화면 변경).
"""


def main(labels: list[str]) -> int:
    settings = CoreSettings()
    manager = RunManager(settings, recover=False)  # reads only
    rows = []
    try:
        for label in labels:
            for line in (settings.data_dir / "evalruns" / SET / "runs" / f"{label}.jsonl").read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                record = json.loads(line)
                item = record["item"].split("/")[-1] + (f"@{record['variant']}" if record.get("variant") else "")
                row = run_row(load_events(manager.get(record["case"]).dir))
                rows.append({"label": label, "item": item, "turn": record["turn"], "usd": record["costUsd"] + (record.get("responderUsd") or 0),
                             "seconds": record.get("seconds") or 0, **row})  # fmt: skip
    finally:
        manager.close()
    name = "+".join(labels)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"output-split.{name}.jsonl").write_text("".join(json.dumps({k: v for k, v in r.items() if k != "ratios"}, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    text = [f"# 설계 45 B2 — 분석가 출력 토큰은 어디에 쓰이나 (h45_output_split.py, {name})", "",
            "측정: 사고 토큰은 API가 보고한 값(`reasoningOut` = `output_tokens_details.thinking_tokens`), 보이는 출력 = 출력 − 사고. 보이는 출력을 그 호출이 낸 부분(finalize 인자 · 다른 도구 인자 · 응답 글)에 글자 비례로 나눴다(한 부분만 낸 호출은 정확, 여럿이면 비례 배분). 지연 5.73 ms/출력 토큰, 출력 $10/MTok.", ""]  # fmt: skip
    for label in labels:
        text += table(rows, label)
    text += [B0]
    path = OUT / f"output-split.{name}.md"
    path.write_text("\n".join(text), encoding="utf-8")
    print("\n".join(text))
    print("written", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
