"""Design 43: the RAG-on and RAG-off runs counted by the same rules (free: reads the run records, the case folders and
the corpus registry; writes nothing outside experiments/privframe-rag-v1/rag-off/metrics/).

Per run:
1. 채점 줄: the scorer's lines as recorded (rules 2.2, unchanged).
2. 과정: the analyst's model calls, tokens, tool calls by name, search queries, submissions sent back, questions asked
   (events.jsonl), cost and seconds (the run record).
3. 근거 (base items only: the variants have no legal answer):
   - 필수 근거 인용률 (같은 규칙): the answer's required authorities cited in the citation list, the same way for both
     arms. Every provision written in a citation is read (the scorer reads the first only), a name in the reasoning
     alone does not count for either arm. The scorer's own value stays in the 채점 줄 for comparison.
   - 필수 근거 전달률: required authorities the search delivered to the analyst (score.json `sources.all.delivered`;
     0 by construction without retrieval).
   - 인용 실재: each provision · case · other source cited, as 실재 (a provision in the statute's current article list,
     or within the article range of the Constitution or the Civil Act; a case in the corpus registry; an authority
     received from the corpus), 없음 (a provision outside the list or range), 확인 불가 (anything else: another statute,
     a case not in the corpus, a guide or decision named from memory). Only existence is checked, never content.
   - 이름만 언급: provisions and cases written in the reasoning but not in the citation list.
4. 근거 종류: the kind of every citation, and the share of analyses with at least one basis that is not a statute.

Per label: the mean over the runs a value exists for, with n. The labels compared for the presentation are v10-rag and
v10-norag (the service default, both forked from the same v10 base cases); m3-m2a and m3-norag are the earlier pair on v6.
Usage (repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/rag-off/scripts/rag_metrics.py [label ...]
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

from privframe.core.infra.settings import CoreSettings
from privframe.service import goldset, scoring
from privframe.service.runner import RunManager

LABELS = sys.argv[1:] or ["v10-rag", "v10-norag"]
NAMES = {"v10-rag": "RAG 있음 (v10)", "v10-norag": "RAG 없음 (v10)", "m3-m2a": "RAG 있음 (v6, 12-09)", "m3-norag": "RAG 없음 (v6, 12-11)"}
ROOT = Path(__file__).resolve().parents[4]
SET = goldset.EVALSETS / "privframe-rag-v1"
OUT = Path(__file__).resolve().parents[1] / "metrics"
BASIS = ("supports", None)  # a citation that is a basis; contrary and distinguished are not
REGISTRY = [json.loads(line) for line in (ROOT / "data/corpus/registry.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
CORPUS_CASES = {case for r in REGISTRY for case in scoring._cases(f"{r.get('citation') or ''} {r.get('title') or ''}")}
STATUTE_KIND = "법령"
RANGES = {"CONST": 130, "CIVIL": 1118}  # statutes without an article list in the set's rules: a provision exists when its main number is within the Act (대한민국헌법 제1~130조, 민법 제1~1118조)


def item_name(record: dict) -> str:
    return record["item"].split("/")[-1] + (f"@{record['variant']}" if record.get("variant") else "")


def process(directory: Path) -> dict:
    """The analyst's calls and tools, from events.jsonl."""
    events = [json.loads(line) for line in (directory / "events.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    llm = [e for e in events if e.get("kind") == "llm" and e.get("agent") == "legal_analyst"]
    calls = [e for e in events if e.get("kind") == "tool.call" and e.get("agent") == "legal_analyst"]
    tools = Counter(e["tool"] for e in calls)
    failed = {e.get("call") for e in events if e.get("kind") == "tool.result" and e.get("agent") == "legal_analyst" and str(e.get("ok")) in ("False", "false")}

    def args(e: dict) -> dict:
        try:
            return json.loads(e.get("args") or "{}")
        except json.JSONDecodeError:
            return {}

    def items(value: object) -> list:
        """The items a list argument holds. search_law also takes one query as a plain string (one item); a list sent as
        one JSON string is read as that list (ask_user refuses it, and refused calls are not counted below)."""
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
            except json.JSONDecodeError:
                return [value] if value.strip() else []
            return parsed if isinstance(parsed, list) else [value]
        return value if isinstance(value, list) else []

    # Design 44 (2026-12-12): rounds and questions count only the ask_user calls that reached the user, and a list sent
    # as a string counts its items. Before, a refused call was counted too, and a string counted its characters
    # (895 questions in one D run; search queries 34.33 per run in B).
    asked = [e for e in calls if e["tool"] == "ask_user" and e.get("call") not in failed]
    return {
        "llmCalls": len(llm), "tokensIn": sum(e.get("tokensIn") or 0 for e in llm), "tokensOut": sum(e.get("tokensOut") or 0 for e in llm),
        "maxIn": max((e.get("tokensIn") or 0 for e in llm), default=0), "analystUsd": round(sum(e.get("costUsd") or 0 for e in llm), 4),
        "searches": tools["search_law"], "queries": sum(len(items(args(e).get("queries"))) for e in calls if e["tool"] == "search_law"),
        "opens": tools["get_document"], "looks": tools["inspect_visual"], "askRounds": len(asked),
        "questions": sum(len(items(args(e).get("questions"))) for e in asked),
        "submissions": tools["finalize"], "returned": sum(1 for e in events if e.get("kind") == "validator" and e.get("node") == "legal_analyst/validate" and not e.get("ok")),
    }  # fmt: skip


def parts(citation: dict, rules: dict) -> tuple[set[tuple[str, str]], set[str], str]:
    """Every provision and case one citation names, and its label."""
    words = dict(rules.get("law_words") or {})
    label = str(citation.get("label") or "")
    unit = str(citation.get("id") or "").partition("#")[2].partition("@")[0]
    text = f"{label} {unit}".strip()
    articles: set[tuple[str, str]] = set()
    if scoring._statute_of_label(label, words) is not None or (citation.get("kind") == STATUTE_KIND and not any(w in label for w in scoring.NOT_A_STATUTE)):
        for m in scoring.CLAUSE.finditer(text):
            kind = scoring._law_of(text, m.start(), "", words)
            if kind:
                articles.add((kind, scoring._article_key(m.group(1), m.group(2))))
    return articles, scoring._cases(label), label


def evidence(gold: goldset.Gold, run: scoring.Run, report: dict) -> dict:
    rules = gold.rules
    lists = {kind: set(str(text).split(",")) for kind, text in (rules.get("statute_articles") or {}).items()}
    citations = [c for item in [*(run.analyses or []), *run.requirements] for c in item.get("citations") or []]
    basis = [c for c in citations if c.get("use") in BASIS]
    articles, cases, labels = set(), set(), []
    for c in basis:
        a, k, label = parts(c, rules)
        articles |= a
        cases |= k
        labels.append(label)
    groups = scoring.required_with_issues(gold)
    no_paragraph = rules.get("no_paragraph_articles") or {}
    cited = 0
    for group, _ in groups:
        kinds = {scoring.gold_clause(g, no_paragraph)[:2] for g in group if g.partition("-")[0] in scoring.STATUTE_NAME}
        other = [g for g in group if g.partition("-")[0] not in scoring.STATUTE_NAME and not g.startswith("PREC-")]
        cited += bool(kinds & articles) or any(g.replace("PREC-", "") in cases for g in group) or any(scoring.names_source(g, label, rules) for g in other for label in labels)
    # 인용 실재: every provision · case · other source named in any citation (basis or not), once per run
    real, absent, unknown = set(), set(), set()
    for c in citations:
        a, k, label = parts(c, rules)
        received = str(c.get("id") or "") in run.evidence
        for kind, article in a:
            key = f"{scoring.STATUTE_NAME.get(kind, kind)} 제{article}조"
            if kind in lists:
                (real if article in lists[kind] else absent).add(key)
            elif kind in RANGES:
                (real if 1 <= int(article.partition("의")[0]) <= RANGES[kind] else absent).add(key)
            else:
                unknown.add(key)
        for case in k:
            (real if case in CORPUS_CASES or received else unknown).add(case)
        if not a and not k:
            (real if received else unknown).add(label)
    spoken = scoring.cited(gold, run)
    sources = report.get("sources") or {}
    return {
        "needed": len(groups), "citedFair": cited, "delivered": (sources.get("all") or {}).get("delivered"),
        "real": sorted(real), "absent": sorted(absent), "unknown": sorted(unknown),
        "spokenOnly": sorted({f"{scoring.STATUTE_NAME.get(k, k)} 제{a}조" for k, a in spoken.spoken_articles - articles} | (spoken.spoken_cases - cases)),
    }  # fmt: skip


def kinds(run: scoring.Run) -> dict:
    found = Counter(c.get("kind") or "?" for a in run.analyses or [] for c in a.get("citations") or [])
    interpretive = sum(1 for a in run.analyses or [] if any(c.get("kind") != STATUTE_KIND for c in a.get("citations") or [] if c.get("use") in BASIS))
    return {"kinds": dict(found), "analyses": len(run.analyses or []), "interpretive": interpretive}


def main() -> int:
    settings = CoreSettings()
    rules = goldset.load_rules(SET)
    manager = RunManager(settings, recover=False)  # reads only
    rows = []
    try:
        for label in LABELS:
            for line in (settings.data_dir / "evalruns" / SET.name / "runs" / f"{label}.jsonl").read_text(encoding="utf-8").splitlines():
                record = json.loads(line)
                case = manager.get(record["case"])
                state = manager.state(case)
                gold = goldset.load(SET / record["item"].partition("/")[2], rules, record.get("variant") or None)
                run = scoring.Run.from_case(case.dir, state)
                report = json.loads((case.dir / "score.json").read_text(encoding="utf-8")) if (case.dir / "score.json").exists() else {}
                row = {"label": label, "item": item_name(record), "turn": record["turn"], "case": record["case"], "status": record["status"],
                       "usd": round(record["costUsd"] + (record.get("responderUsd") or 0), 4), "seconds": record["seconds"], "lines": record.get("lines") or {},
                       "process": process(case.dir), **kinds(run)}  # fmt: skip
                if not record.get("variant") and gold.legal.get("issues"):
                    row["evidence"] = evidence(gold, run, report)
                rows.append(row)
    finally:
        manager.close()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "run-metrics.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    (OUT / "metrics.md").write_text(tables(rows), encoding="utf-8")
    print(tables(rows))
    return 0


def tables(rows: list[dict]) -> str:
    by = defaultdict(list)
    for r in rows:
        by[r["label"]].append(r)
    labels = [label for label in LABELS if by[label]]
    head = "| 지표 | " + " | ".join(f"{NAMES.get(a, a)}" for a in labels) + " |\n|---|" + "---|" * len(labels) + "\n"

    def cell(values: list[float], digits: int = 3) -> str:
        return f"{mean(values):.{digits}f} (n={len(values)})" if values else "—"

    def row(name: str, get, digits: int = 3) -> str:
        cells = []
        for a in labels:
            values = [v for v in (get(r) for r in by[a]) if v is not None]
            cells.append(cell(values, digits))
        return f"| {name} | " + " | ".join(cells) + " |\n"

    def ratio(num, den):
        return lambda r: (num(r) / den(r)) if r.get("evidence") and den(r) else None

    out = ["# 설계 43 지표 (rag_metrics.py가 만든 표, 손으로 고치지 않는다)\n\n"]
    out.append("## 실행\n\n" + head)
    out.append("| 실행 수 | " + " | ".join(str(len(by[a])) for a in labels) + " |\n")
    out.append("| COMPLETED | " + " | ".join(str(sum(r["status"] == "COMPLETED" for r in by[a])) for a in labels) + " |\n")
    out.append("| 비용 합계 ($) | " + " | ".join(f"{sum(r['usd'] for r in by[a]):.2f}" for a in labels) + " |\n")
    out.append(row("실행당 시간 (초)", lambda r: r["seconds"], 0))
    out.append("\n## 결과 · 판단 · 사실 (채점 줄, 규칙 2.2 그대로)\n\n" + head)
    names = {"gold.result.exposure": "노출률 ↓", "gold.result.over": "과잉 가림률 ↓", "gold.result.overrange": "범위 초과 가림률 ↓", "gold.analysis.mask": "가림 판단율", "gold.analysis.keep": "남김 판단율",
             "gold.analysis.person_facts": "사람 사실 확보율", "gold.analysis.reflected_person": "사람 사실 반영 정확도", "gold.analysis.asked_other": "그 밖의 필수 사실 질문율", "gold.analysis.onpoint": "질문 적중률",
             "gold.analysis.misused": "판례 사용 오류 수 ↓", "gold.result.checks": "출력 검증 통과율", "gold.analysis.cited": "필수 근거 인용률 (채점기, 조건마다 규칙이 다름)", "gold.analysis.grounded": "인용 정확도 (채점기, 받은 판례만 실재)"}  # fmt: skip
    for key, name in names.items():
        out.append(row(name, lambda r, k=key: r["lines"].get(k)))
    out.append("\n## 근거 (기본 항목 R01~R04, 두 조건을 같은 규칙으로)\n\n" + head)
    out.append(row("필수 근거 인용률 (같은 규칙)", ratio(lambda r: r["evidence"]["citedFair"], lambda r: r["evidence"]["needed"])))
    out.append(row("필수 근거 전달률 (검색이 분석가에게 준 비율)", ratio(lambda r: r["evidence"]["delivered"] or 0, lambda r: r["evidence"]["needed"])))
    for key, name in (("real", "인용 실재: 실재"), ("unknown", "인용 실재: 확인 불가"), ("absent", "인용 실재: 없음"), ("spokenOnly", "이름만 언급 (인용 목록 밖)")):
        out.append(row(f"{name} (실행당 개수)", lambda r, k=key: len(r["evidence"][k]) if r.get("evidence") else None, 2))
    out.append("\n## 근거 종류 (24회 전체, 인용 개수 합)\n\n" + head)
    every = sorted({k for r in rows for k in r["kinds"]})
    for kind in every:
        out.append(f"| {kind} | " + " | ".join(str(sum(r["kinds"].get(kind, 0) for r in by[a])) for a in labels) + " |\n")
    out.append("| 해석 자료를 근거로 쓴 분석의 비율 | " + " | ".join(f"{sum(r['interpretive'] for r in by[a]) / max(1, sum(r['analyses'] for r in by[a])):.3f} ({sum(r['interpretive'] for r in by[a])}/{sum(r['analyses'] for r in by[a])})" for a in labels) + " |\n")
    out.append("\n## 과정 (분석가, 실행당 평균)\n\n" + head)
    for key, name in (("llmCalls", "모델 호출"), ("tokensIn", "입력 토큰 합"), ("tokensOut", "출력 토큰 합"), ("maxIn", "한 호출의 최대 입력 토큰"), ("analystUsd", "분석가 비용 ($)"), ("searches", "검색 호출"), ("queries", "검색 질의"),
                      ("opens", "원문 열람"), ("looks", "다시 보기(VLM)"), ("askRounds", "질문 회차"), ("questions", "질문 수"), ("submissions", "제출"), ("returned", "형식 검사로 돌려받은 제출")):  # fmt: skip
        out.append(row(name, lambda r, k=key: r["process"][k], 2))
    out.append("\n## 항목별 노출률 · 과잉 가림률 (회차 평균)\n\n| 항목 | " + " | ".join(f"노출 {NAMES.get(a, a)}" for a in labels) + " | " + " | ".join(f"과잉 {NAMES.get(a, a)}" for a in labels) + " |\n|---|" + "---|" * (2 * len(labels)) + "\n")
    for item in sorted({r["item"] for r in rows}):
        cells = []
        for key in ("gold.result.exposure", "gold.result.over"):
            for a in labels:
                values = [r["lines"][key] for r in by[a] if r["item"] == item and r["lines"].get(key) is not None]
                cells.append(f"{mean(values):.2f}" if values else "—")
        out.append(f"| {item} | " + " | ".join(cells) + " |\n")
    return "".join(out)


if __name__ == "__main__":
    sys.exit(main())
