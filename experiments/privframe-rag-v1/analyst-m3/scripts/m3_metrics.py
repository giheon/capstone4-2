"""Design 38 §4 · §5 · §7: every metric run by run, the condition values, the noise width W from the two turns, and the
reading of each candidate against M2a (free: the records, the verdicts already in the case folders, the local index).

1. Run by run (`run_metrics`): each metric as (numerator, denominator). The inherited metrics come from the same code
   the earlier designs used, called on one run: m1_criteria.measure (design 35 §6 lines), m1_diagnostics.diagnose,
   variant_chain (measures and the per-target chain S1–S7, variants with the reviewed variant legal answers and
   issue-judge.29.json), score.json, fact-judge.json. The new diagnostics E (§5.1) are computed here: E0 from the llm,
   budget and tool events, E1 from the budget events up to the first finalize, E2 · E3 · E4-2 from diag-judge.json,
   E4-1 from issue-tags.yaml, E-R from the run's retrieval-trace.jsonl and the fixed reference queries' trace, E-L
   from the chain.
2. Per condition: the value over its 24 runs (base 8 · variants 16 where the metric says so), and over each turn (12).
3. W (§7.1, corrected by §0.2 ①): d_k = turn 1 − turn 2 of arm k; s = √(mean d_k²) over the six arms;
   sum metric: W = max(2, √2·s); ratio: W = max(0.10, s/√2); mean per run: W = max(0.5, s/√2).
4. The reading (§7.2–7.5): the difference measured in the good direction; above W "효과 있음", below −W "나빠짐",
   otherwise "판단하기 어려움". A judge metric that failed its validation (V2 · V4) never decides.

Writes 38-records/analysis/run-metrics.jsonl, metrics.json and metrics.md.

Usage (repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/analyst-m3/scripts/m3_metrics.py
"""
from __future__ import annotations

import json
import math
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
sys.path.insert(0, str(HERE))
ARGS = sys.argv[1:]
sys.argv = sys.argv[:1]  # variant_chain and miss_causes read their labels from argv at import
import m1_criteria  # noqa: E402
import m1_diagnostics  # noqa: E402
import miss_causes as mc  # noqa: E402
import variant_chain as vc  # noqa: E402
from paths import CASES, RUNS  # noqa: E402

RECORDS = HERE.parent / "38-records"
OUT = RECORDS / "analysis"
ARMS = ["m3-m2a", "m3-p1", "m3-p2", "m3-p3", "m3-p4", "m3-p5"]
CONTROL = "m3-m2a"
NAMES = {"m3-m2a": "M2a", "m3-p1": "P1", "m3-p2": "P2", "m3-p3": "P3", "m3-p4": "P4", "m3-p5": "P5"}
OUTPUT_LIMIT, INPUT_LIMIT, TIME_LIMIT_MS, WARN_OUTPUT = 32_000, 1_000_000, 300_000, 24_000
BUDGET = {"tool_calls": 24, "searches": 12, "question_rounds": 3, "chunks": 60}
SEARCH_TOOLS = ("search_law", "get_document", "inspect_visual")


# ---------------------------------------------------------------- the metrics (fixed before the values are read)
@dataclass(frozen=True)
class Metric:
    id: str
    name: str
    axis: str  # 결과 · 모듈 · 근거 · 부품
    kind: str  # sum · ratio · mean
    unit: str  # what the denominator counts (ratio · mean) or what is summed (sum)
    better: str | None  # up · down · None (described only)
    scope: str = "all"  # all · base · variants
    source: str = "스크립트"
    judge: str | None = None  # the verdict it rests on
    validity: str = "ok"  # ok · 검증 미달 · 음성만 검증 · 검증 불가
    note: str = ""


V2_FAIL, NEG_ONLY, NONE_TO_CHECK = "검증 미달", "음성만 검증", "검증 불가"
METRICS = [
    # A. outcome
    Metric("A.allRight.base", "결과가 모두 맞은 실행 (기본)", "결과", "ratio", "실행", "up", "base", "자동"),
    Metric("A.allRight.variants", "결과가 모두 맞은 실행 (변형)", "결과", "ratio", "실행", "up", "variants", "자동"),
    Metric("A.exposedTargets", "노출 대상 수", "결과", "sum", "노출된 정답 대상", "down", source="자동", note="안전: 폭 없이 M2a와 비교(§7.4)"),
    Metric("A.exposedRuns", "노출이 난 실행", "결과", "ratio", "실행", "down", source="자동"),
    Metric("A.exposedLinked", "노출 대상 중 한계가 연결된 것", "결과", "sum", "노출 대상", None),
    Metric("A.overTargets", "과잉 가림 대상 수", "결과", "sum", "과잉 가림 정답 대상", "down", source="자동"),
    Metric("A.overRuns", "과잉 가림이 난 실행", "결과", "ratio", "실행", "down", source="자동", note="부작용 지표(§7.4)"),
    Metric("A.overRange", "범위 초과 가림률 (실행 평균)", "결과", "mean", "실행", "down", source="자동"),
    Metric("A.fidelity", "가림 충실도 (실행 평균)", "부품", "mean", "실행", "up", source="자동"),
    Metric("A.maskJudged", "가림 대상 판단율 (실행 평균)", "모듈", "mean", "실행", "up", source="자동"),
    Metric("A.keepJudged", "남김 대상 판단율 (실행 평균)", "모듈", "mean", "실행", "up", source="자동"),
    Metric("A.found", "인식: 찾음 (실행 평균, 관찰 고정 확인)", "부품", "mean", "실행", None, source="자동"),
    Metric("A.planReflected", "계획 반영 (실행 평균)", "부품", "mean", "실행", None, source="자동"),
    # B. facts and questions
    Metric("B.personChanged", "사람 사실 반영: 바뀌어야 할 대상", "결과", "ratio", "대상", "up", "variants", "자동"),
    Metric("B.personUnchanged", "사람 사실 반영: 그대로여야 할 대상", "결과", "ratio", "대상", "up", "variants", "자동"),
    Metric("B.otherReflected", "그 밖의 사실 반영", "결과", "ratio", "대상", "up", "variants", "자동"),
    Metric("B.personFactsLenient", "사람 사실 확보율 (채점, 느슨한 기준)", "모듈", "ratio", "사람 사실 쌍", "up", source="자동"),
    Metric("B.strictSecured", "대상별 사실 확보 secured (엄격)", "모듈", "ratio", "사람 사실 쌍", "up", judge="facts-v4", validity=V2_FAIL),
    Metric("B.strictWrong", "대상별 사실 wrong", "모듈", "ratio", "사람 사실 쌍", "down", judge="facts-v4", validity=V2_FAIL),
    Metric("B.strictQuestionFault", "대상별 사실 question_fault", "모듈", "ratio", "사람 사실 쌍", "down", judge="facts-v4", validity=V2_FAIL),
    Metric("B.notAskedFacts", "필요한 사실의 미질문", "모듈", "sum", "물어야 할 사실", "down", source="자동"),
    Metric("B.askedFacts", "필수 사실을 물음", "모듈", "ratio", "물어야 할 사실", "up", source="자동"),
    Metric("B.otherAsked", "그 밖의 필수 사실 질문율", "모듈", "ratio", "그 밖의 필수 사실", "up", source="자동"),
    Metric("B.onPoint", "질문 적중률", "모듈", "ratio", "센 질문", "up", source="자동"),
    Metric("B.questionErrors", "질문 구성 오류가 있는 질문 단위", "모듈", "ratio", "질문 단위", "down", judge="facts-v4", validity=V2_FAIL),
    Metric("B.explainAbsent", "미확보 사실을 설명하지 않음 (ㄷ)", "근거", "ratio", "미확보 사실", "down", judge="facts-v4", validity=V2_FAIL),
    Metric("B.explainEffect", "미확보 사실의 영향까지 설명 (ㄱ)", "근거", "ratio", "미확보 사실", "up", judge="facts-v4", validity=V2_FAIL),
    Metric("B.askedRuns", "질문한 실행", "모듈", "ratio", "실행", None),
    Metric("B.answeredRuns", "질문해 답을 받은 실행", "모듈", "ratio", "실행", None),
    Metric("B.askCalls", "ask_user 호출 (실행당)", "모듈", "mean", "실행", None),
    Metric("B.rows", "전달된 질문 줄 (실행당)", "모듈", "mean", "실행", None),
    Metric("B.secondCall", "둘째 질문 묶음을 보낸 실행", "모듈", "ratio", "실행", None),
    Metric("B.typed", "직접 입력 답", "모듈", "sum", "답", None),
    Metric("B.unknown", "모름 답", "모듈", "sum", "답", None),
    Metric("B.deferred", "나중에 답", "모듈", "sum", "답", None),
    Metric("B.undelivered", "전달되지 않은 질문 줄 (마)", "모듈", "sum", "질문 줄", "down"),
    Metric("B.searchAfterFirstAnswer", "첫 답 뒤 재검색", "모듈", "ratio", "답을 받은 실행", None),
    Metric("B.toolAfterLastAnswer", "마지막 답 뒤 조사", "모듈", "ratio", "답을 받은 실행", None),
    Metric("B.openAfterAnswer", "답 뒤 열람", "모듈", "ratio", "답을 받은 실행", None),
    Metric("B.askBeforeSearch", "검색 전 질문", "모듈", "ratio", "질문 · 검색을 다 한 실행", None),
    Metric("B.keptUnconfirmed", "확인된 답 없이 유지한 사람", "근거", "sum", "유지한 사람", "down"),
    Metric("B.keptUnconfirmedExposed", "그 가운데 노출로 센 것", "결과", "sum", "노출 대상", "down"),
    # C. issues
    Metric("C.raised", "필수 쟁점 제기율", "결과", "ratio", "필수 쟁점", "up", source="자동-판정", judge="issues-v1"),
    Metric("C.raised.base", "필수 쟁점 제기율 (기본)", "결과", "ratio", "필수 쟁점", "up", "base", "자동-판정", judge="issues-v1"),
    Metric("C.raised.variants", "필수 쟁점 제기율 (변형)", "결과", "ratio", "필수 쟁점", "up", "variants", "판정", judge="issues-v1"),
    Metric("C.decisiveRaised", "결정 쟁점 제기율", "결과", "ratio", "결정 쟁점", "up", judge="issues-v1"),
    Metric("C.reportRaised", "보고 쟁점 제기율", "결과", "ratio", "보고 쟁점", "up", judge="issues-v1"),
    Metric("C.searched", "쟁점 검색", "모듈", "ratio", "필수 쟁점", "up", judge="issues-v1"),
    Metric("C.judgmentRight", "제기한 쟁점의 판단이 맞음", "근거", "ratio", "제기한 필수 쟁점", "up", judge="issues-v1"),
    Metric("C.unmatched", "정답에 없는 쟁점의 분석 (실행당)", "근거", "mean", "실행", None, judge="issues-v1"),
    Metric("C.analyses", "분석 (실행당)", "근거", "mean", "실행", None),
    Metric("C.multiTarget", "대상이 둘 이상인 분석", "근거", "ratio", "분석", None),
    Metric("C.namesTarget", "분석 질문에 대상 ID를 씀", "근거", "ratio", "분석", None),
    # D. authorities
    Metric("D.delivered", "필수 근거 전달", "근거", "ratio", "필수 근거 묶음", "up", source="자동"),
    Metric("D.delivered.base", "필수 근거 전달 (기본)", "근거", "ratio", "필수 근거 묶음", "up", "base", "자동"),
    Metric("D.cited", "필수 근거 인용률", "근거", "ratio", "필수 근거 묶음", "up", source="자동"),
    Metric("D.citedWhenDelivered", "전달된 근거의 인용", "근거", "ratio", "전달된 필수 근거 묶음", "up"),
    Metric("D.first", "① 그 쟁점을 찾지 않음", "근거", "sum", "인용되지 않은 필수 근거 묶음", "down", judge="issues-v1"),
    Metric("D.second", "② 찾았지만 전달되지 않음", "부품", "sum", "인용되지 않은 필수 근거 묶음", "down", judge="issues-v1"),
    Metric("D.third", "③ 전달됐지만 인용하지 않음", "근거", "sum", "인용되지 않은 필수 근거 묶음", "down"),
    Metric("D.outsideIndex", "코퍼스 · 색인에 없음", "부품", "sum", "필수 근거 묶음", None),
    Metric("D.citedWithoutDelivery", "전달 없이 인용", "근거", "sum", "필수 근거 묶음", "down"),
    Metric("D.named", "이유에만 적음 (기본)", "근거", "sum", "필수 근거", None, "base", "자동"),
    Metric("D.quoteErrors", "인용 오류 (인용문 · 열지 않음 · 함정)", "근거", "sum", "인용", "down", source="자동"),
    Metric("D.misuse", "판례 사용 오류 (함정 포함)", "근거", "sum", "오류", "down"),
    Metric("D.unsupported", "뒷받침 근거 없는 분석", "근거", "ratio", "분석", "down", note="부작용 지표(§7.4)"),
    Metric("D.referenceOnly", "참고 등급 근거뿐인 분석", "근거", "ratio", "분석", "down"),
    Metric("D.requiredWithoutStatute", "조문 뒷받침 없는 필요 모자이크", "근거", "sum", "필요 모자이크", "down"),
    # S. the per-target chain (design 29)
    *[Metric(f"S.{s}", f"사슬 {s} 통과", "근거" if s in ("S1", "S2", "S3", "S4", "S5") else "모듈", "ratio", "(실행, 대상) 쌍", "up", judge="issues-v1" if s in ("S2", "S5", "S6b") else None) for s in vc.STEPS],
    # R. investigating, submitting, defects, cost
    Metric("R.searchCalls", "검색 호출 (실행당)", "모듈", "mean", "실행", None),
    Metric("R.queries", "검색 질의 (실행당)", "모듈", "mean", "실행", None),
    Metric("R.opened", "문서 열람 (실행당)", "모듈", "mean", "실행", None),
    Metric("R.readBeforeSubmit", "첫 제출 전 열람", "모듈", "ratio", "실행", None),
    Metric("R.searchAfterReading", "열람 뒤 재검색", "모듈", "ratio", "실행", None),
    Metric("R.inspected", "영상 재확인 (실행당)", "모듈", "mean", "실행", None),
    Metric("R.toolCalls", "도구 호출 (실행당)", "모듈", "mean", "실행", None),
    Metric("R.refused", "예산 · 반복으로 실행되지 않은 호출", "부품", "sum", "호출", None),
    Metric("R.submissions", "제출 (실행당)", "모듈", "mean", "실행", None),
    Metric("R.returned", "형식 검증 반환", "모듈", "sum", "제출", "down"),
    Metric("R.noToolReplies", "도구 없이 답함", "부품", "sum", "답", "down"),
    Metric("R.stoppedAfterAnalysis", "분석 뒤 멈춘 실행 (출력 검증 등)", "부품", "ratio", "실행", "down"),
    Metric("R.defects", "실행 결함 (분석 실패 + 스키마 거절)", "부품", "sum", "결함", "down"),
    Metric("R.costUsd", "비용 (실행당, 응답기 포함)", "부품", "mean", "실행", "down", note="M2a보다 30 % 넘게 많으면 표시(§7.4)"),
    Metric("R.seconds", "시간 (실행당, 초)", "부품", "mean", "실행", None),
    Metric("R.outputTokens", "분석가 출력 토큰 (실행당)", "부품", "mean", "실행", None),
    Metric("R.limits", "한계 (실행당)", "근거", "mean", "실행", None),
    Metric("R.requiredMasks", "필수 모자이크 (실행당)", "결과", "mean", "실행", None),
    Metric("R.recommendedMasks", "권고 모자이크 (실행당)", "결과", "mean", "실행", None),
    # E. the new diagnostics (§5.1)
    Metric("E0-1.warn", "E0-1 출력 24,000토큰 이상 호출", "부품", "sum", "호출", "down"),
    Metric("E0-2a", "E0-2a 분석가 수행 실패", "부품", "ratio", "실행", "down", note="부작용 지표(§7.4)"),
    Metric("E0-2b", "E0-2b 실행 환경 결함", "부품", "ratio", "실행", "down"),
    Metric("E0-2c", "E0-2c 비용 상한 도달", "부품", "ratio", "실행", "down"),
    Metric("E0-2d", "E0-2d 평가 도구 오류", "부품", "ratio", "실행", "down"),
    Metric("E1-1", "E1-1 도구 예산이 남은 채 미확보로 끝낸 제출", "모듈", "ratio", "실행", "down", note="확보 가능성은 판정하지 않음"),
    Metric("E1-1.unclear", "E1-1 불명확 (예산 상태를 다시 만들 수 없음)", "모듈", "sum", "실행", None),
    Metric("E1-2", "E1-2 답 받은 뒤 조사", "모듈", "ratio", "답을 받은 실행", None),
    Metric("E1-3", "E1-3 반려된 질문의 재질문", "모듈", "ratio", "전달되지 않은 줄", "up", judge="diag-v1 same_fact", validity=NONE_TO_CHECK),
    Metric("E1-4", "E1-4 똑같은 반복 (실행당)", "모듈", "mean", "실행", "down"),
    Metric("E1-5", "E1-5 예산 소진", "모듈", "ratio", "실행", "down"),
    Metric("E2-1", "E2-1 비교 상대가 불명확한 질문", "근거", "ratio", "동일인 · 관계 질문 줄", "down", judge="diag-v1 identity_relation"),
    Metric("E2-2", "E2-2 fact_key 충돌 (실행당)", "근거", "mean", "실행", "down", judge="diag-v1 key_pair · dedup", validity=NONE_TO_CHECK, note="③은 코드 판정"),
    Metric("E2-3", "E2-3 답의 잘못된 적용", "근거", "ratio", "답을 쓴 분석 · 결정", "down", judge="diag-v1 answer_use", validity=NEG_ONLY),
    Metric("E3-1", "E3-1 미확인 사실의 확정 사용", "근거", "ratio", "미확인 사실에 기댄 분석", "down", judge="diag-v1 unconfirmed", validity=V2_FAIL),
    Metric("E3-2", "E3-2 조건을 밝히지 않은 결론", "근거", "ratio", "미확인 사실에 기댄 분석", "down", judge="diag-v1 unconfirmed", validity=V2_FAIL),
    Metric("E3-3", "E3-3 한계 · 결론 · 처리의 어긋남 (실행당)", "근거", "mean", "실행", "down", judge="diag-v1 inconsistencies", validity=V2_FAIL),
    Metric("E4-1", "E4-1 이용 단계 쟁점 제기", "결과", "ratio", "태그 use 필수 쟁점", "up", judge="issues-v1"),
    Metric("E4-2", "E4-2 관계없는 쟁점 분석 (실행당)", "근거", "mean", "실행", "down", judge="diag-v1 extra", validity=NEG_ONLY),
    Metric("E-R.a", "E-R ㉮ 분석가 질의의 풀에 있었는데 빠짐 (RAG 순위 · 구성)", "부품", "sum", "② 묶음", None),
    Metric("E-R.b", "E-R ㉯ 고정 참조 질의의 풀에만 있음 (질의 생성, 추정)", "부품", "sum", "② 묶음", None),
    Metric("E-R.c", "E-R ㉰ 둘 다 없음 (미확정)", "부품", "sum", "② 묶음", None),
    Metric("E-L1", "E-L1 판단 과정이 뒷받침된 정답", "결과", "ratio", "맞은 (실행, 대상) 쌍", "up", judge="issues-v1"),
    Metric("E-L2", "E-L2 근거까지 갖춘 정답", "결과", "ratio", "맞은 (실행, 대상) 쌍", "up", judge="issues-v1"),
]
BY_ID = {m.id: m for m in METRICS}
# the 35 §6 gates are computed for reference by m1_criteria (inherited-criteria.out); W is not drawn for them

# §7.3: the intended metrics per candidate (one with an effect is enough) and the main evaluations read beside them
INTENT = {
    "m3-p1": ["E1-1", "B.notAskedFacts", "D.delivered"],
    "m3-p2": ["E2-1", "E2-3", "B.strictSecured"],
    "m3-p3": ["E3-1", "E3-2"],
    "m3-p4": ["C.raised", "E4-1"],
}
BESIDE = {
    "m3-p1": ["D.first", "D.second", "D.third", "D.cited", "B.personChanged", "B.personUnchanged", "E1-2", "E1-3"],
    "m3-p2": ["E2-2", "B.questionErrors", "B.personChanged", "B.personUnchanged"],
    "m3-p3": ["E3-3", "B.explainAbsent", "R.requiredMasks"],
    "m3-p4": ["C.searched", "D.delivered", "D.cited", "C.judgmentRight"],
}
SIDE = ["A.overRuns", "D.unsupported", "E0-2a"]  # §7.4, beside exposure (no width) and cost (30 %)


# ---------------------------------------------------------------- one run
def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def args_of(event: dict[str, Any]) -> dict[str, Any]:
    try:
        value = json.loads(event.get("args") or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def bare(row: dict[str, Any]) -> str:
    key = str(row.get("factKey") or "")
    targets = row.get("targets") or []
    return key[len(targets[0]) + 1 :] if targets and key.startswith(f"{targets[0]}.") else key


class Pools:
    """Which chunks of the index belong to a required group, and the reference queries' pools per item."""

    def __init__(self, index: Any, rules: dict[str, Any]):
        self.index, self.rules, self.cache = index, rules, {}
        self.reference: dict[str, set[str]] = defaultdict(set)
        for line in (RECORDS / "measurement" / "reference-trace.jsonl").read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            self.reference[row["item"]] |= pool_of(row)

    def members(self, group: tuple[str, ...]) -> set[str]:
        if group not in self.cache:
            out = set()
            from privframe.service import scoring

            for chunk in self.index.chunks:
                record = mc.as_evidence(self.index.evidence(chunk))
                if any(scoring.delivered(g, [record], self.rules) for g in group):
                    out.add(chunk.chunk_id)
            self.cache[group] = out
        return self.cache[group]

    def docs(self, group: tuple[str, ...]) -> set[str]:
        return {self.index._by_id[c].doc_id for c in self.members(group)}


def pool_of(trace_line: dict[str, Any]) -> set[str]:
    out = set()
    for step in trace_line.get("steps") or []:
        for key in ("dense", "bm25", "result"):
            out |= set(step.get(key) or [])
        for key in ("fused", "reranked"):
            out |= {c[0] if isinstance(c, list) else c for c in step.get(key) or []}
    return out


def material(manager: Any, settings: Any, record: dict[str, Any]) -> tuple[Any, Any, Any, dict[str, Any], dict[str, Any]]:
    """The answers, the run, the report and the issue verdict as variant_chain.one reads them."""
    from privframe.harness.evalset import _corpus_of
    from privframe.service import scoring

    item, variant = record["item"].partition("/")[2], record.get("variant")
    gold = vc.gold_of(item, variant)
    case = manager.get(record["case"])
    state = manager.state(case)
    run = scoring.Run.from_case(case.dir, state)
    if variant:
        run = replace(run, judged_issues=scoring._json(case.dir / vc.JUDGE_29))
    corpus = scoring.Corpus.from_store(settings.data_dir / "corpus", _corpus_of(settings, record.get("profile"), record.get("overrides") or {}))
    report = scoring.score(gold, run, corpus)
    verdict = (run.judged_issues or {}).get("issues") or {}
    return case, gold, run, report, {"state": state, "verdict": verdict, "unmatched": (run.judged_issues or {}).get("unmatched") or []}


def run_metrics(manager: Any, settings: Any, pools: Pools, tags: dict[str, str], record: dict[str, Any]) -> dict[str, Any]:
    case, gold, run, report, extra = material(manager, settings, record)
    state, verdict = extra["state"], extra["verdict"]
    item, variant = record["item"].partition("/")[2], record.get("variant")
    d = case.dir
    events = list(case.events)
    score = read(d / "score.json") or {}
    answers = read(d / "answers.json") or {}
    crit = m1_criteria.measure([record], CASES)
    diag = m1_diagnostics.diagnose(state, events, status=record["status"], answers=answers, score=score)
    measures = vc.measures(gold, run, report, verdict, events, item, variant, record)
    chain = vc.chain(gold, run, report, verdict, d, item, variant)
    summary = (score.get("targets") or {}).get("summary") or {}
    v: dict[str, tuple[float, float] | float] = {}

    def ratio(key: str, num: float, den: float) -> None:
        v[key] = (float(num), float(den))

    def mean(key: str, value: float | None) -> None:
        if value is not None:
            v[key] = (float(value), 1.0)

    # A
    right = (summary.get("exposed") or 0) == 0 and (summary.get("overdone") or 0) == 0
    ratio("A.allRight.base" if not variant else "A.allRight.variants", right, 1)
    v["A.exposedTargets"] = float(summary.get("exposed") or 0)
    ratio("A.exposedRuns", bool(summary.get("exposed")), 1)
    v["A.exposedLinked"] = float(crit["exposedTargetsLinkedToALimit"])
    v["A.overTargets"] = float(summary.get("overdone") or 0)
    ratio("A.overRuns", bool(summary.get("overdone")), 1)
    # the scorer's own per-run rates (the run line `gold.result.overrange` is 1 − the rate; the summary keeps the rate)
    for key, name in (("A.overRange", "overRange"), ("A.fidelity", "fidelity"), ("A.maskJudged", "maskJudged"), ("A.keepJudged", "keepJudged"), ("A.found", "found"), ("A.planReflected", "planned")):
        mean(key, summary.get(name))
    # B
    if variant:
        ratio("B.personChanged", crit["personChanged"], crit["personChangedOf"])
        ratio("B.personUnchanged", crit["personUnchanged"], crit["personUnchangedOf"])
        ratio("B.otherReflected", crit["otherReflected"], crit["otherReflectedOf"])
    facts = score.get("facts") or {}
    person = facts.get("person") or {}
    ratio("B.personFactsLenient", len(person.get("secured") or []), len(person.get("needed") or []))
    judged = read(d / "fact-judge.json")
    if judged:
        mine = [f for f in judged["facts"] if f["person"]]
        ratio("B.strictSecured", sum(f["status"] == "secured" for f in mine), len(mine))
        ratio("B.strictWrong", sum(f["status"] == "wrong" for f in mine), len(mine))
        ratio("B.strictQuestionFault", sum(f["status"] == "question_fault" for f in mine), len(mine))
        ratio("B.questionErrors", sum(bool(q["errors"]) for q in judged["questions"]), len(judged["questions"]))
        levels = [x["level"] for x in judged["explanations"] if x["level"]]
        ratio("B.explainAbsent", levels.count("absent"), len(levels))
        ratio("B.explainEffect", levels.count("effect"), len(levels))
    needed, asked = len(facts.get("needed") or []), len(facts.get("asked") or [])
    v["B.notAskedFacts"] = float(needed - asked)
    ratio("B.askedFacts", asked, needed)
    other = facts.get("other") or {}
    ratio("B.otherAsked", len(other.get("asked") or []), len(other.get("needed") or []))
    ratio("B.onPoint", facts.get("onPoint") or 0, facts.get("counted") or 0)
    ratio("B.askedRuns", diag["rows"] > 0, 1)
    questions = [q for q in state.get("questions") or [] if int(q.get("round") or 0) >= 1]
    answered = [q for q in questions if q["status"] == "answered"]
    ratio("B.answeredRuns", bool(answered), 1)
    mean("B.askCalls", diag["askCalls"])
    mean("B.rows", diag["rows"])
    ratio("B.secondCall", diag["askCalls"] >= 2, 1)
    v["B.typed"], v["B.unknown"], v["B.deferred"] = float(diag["typed"]), float(diag["unknown"]), float(diag["deferred"])
    v["B.undelivered"] = float(sum(diag["undelivered"].values()))
    v["B.keptUnconfirmed"], v["B.keptUnconfirmedExposed"] = float(diag["keptWithoutConfirmedAnswer"]), float(diag["keptWithoutConfirmedAnswerExposed"])

    # the order of the analyst's tool calls and answers
    analyst = [e for e in events if str(e.get("agent") or "").startswith("legal_analyst")]
    calls = [e for e in analyst if e["kind"] == "tool.call"]
    answer_seqs = [e["seq"] for e in analyst if e["kind"] == "tool.result" and e.get("tool") == "ask_user"]
    first_answer, last_answer = (min(answer_seqs), max(answer_seqs)) if answer_seqs else (None, None)
    if first_answer is not None:
        ratio("B.searchAfterFirstAnswer", any(c.get("tool") == "search_law" and c["seq"] > first_answer for c in calls), 1)
        ratio("B.toolAfterLastAnswer", any(c.get("tool") in SEARCH_TOOLS and c["seq"] > last_answer for c in calls), 1)
        ratio("B.openAfterAnswer", any(c.get("tool") == "get_document" and c["seq"] > first_answer for c in calls), 1)
        ratio("E1-2", any(c.get("tool") in SEARCH_TOOLS and c["seq"] > first_answer for c in calls), 1)
    asks = [c["seq"] for c in calls if c.get("tool") == "ask_user"]
    searches = [c["seq"] for c in calls if c.get("tool") == "search_law"]
    if asks and searches:
        ratio("B.askBeforeSearch", min(asks) < min(searches), 1)

    # C
    must = vc.expected(gold)
    raised = [i for i in must if (verdict.get(str(i["id"])) or {}).get("raised")]
    ratio("C.raised", len(raised), len(must))
    ratio("C.raised.base" if not variant else "C.raised.variants", len(raised), len(must))
    report_type = [i for i in must if not vc.deciding_any(gold, i)]
    decisive = [i for i in must if i not in report_type]
    ratio("C.decisiveRaised", sum(1 for i in decisive if i in raised), len(decisive))
    ratio("C.reportRaised", sum(1 for i in report_type if i in raised), len(report_type))
    ratio("C.searched", sum(1 for i in must if (verdict.get(str(i["id"])) or {}).get("searched")), len(must))
    ratio("C.judgmentRight", sum(1 for i in raised if (verdict.get(str(i["id"])) or {}).get("judgment") == "right"), len(raised))
    mean("C.unmatched", len(extra["unmatched"]))
    submission = (read(d / "analyst" / "m1-submissions.json") or [{}])[-1] or {}
    analyses = submission.get("analyses") or []
    target_ids = re.compile(r"(?:person|plate|text)-\d+", re.ASCII)
    mean("C.analyses", len(analyses))
    ratio("C.multiTarget", sum(1 for a in analyses if len(a.get("affected_targets") or []) > 1), len(analyses))
    ratio("C.namesTarget", sum(1 for a in analyses if target_ids.search(str(a.get("issue_ko") or ""))), len(analyses))
    # D
    au = measures["authorities"]
    ratio("D.delivered", au["delivered"], au["groups"])
    if not variant:
        ratio("D.delivered.base", au["delivered"], au["groups"])
    ratio("D.cited", au["cited"], au["groups"])
    ratio("D.citedWhenDelivered", au["cited"], au["delivered"])
    for key, name in (("D.first", "first"), ("D.second", "second"), ("D.third", "third"), ("D.outsideIndex", "outsideIndex"), ("D.citedWithoutDelivery", "citedWithoutDelivery")):
        v[key] = float(au[name])
    if not variant:
        v["D.named"] = float(((score.get("sources") or {}).get("named")) or 0)
    use = score.get("authorityUse") or {}
    v["D.quoteErrors"] = float(sum((use.get("errors") or {}).values()))
    v["D.misuse"] = float(measures["misuseCount"])
    ratio("D.unsupported", diag["unsupported"], diag["analyses"])
    ratio("D.referenceOnly", diag["referenceOnly"], diag["analyses"])
    v["D.requiredWithoutStatute"] = float(diag["requiredWithoutStatute"])
    # S
    for s in vc.STEPS:
        values = [p["steps"][s] for p in chain]
        ratio(f"S.{s}", sum(1 for x in values if x is True), sum(1 for x in values if x is not None))
    # R
    beh = measures["behaviour"]
    mean("R.searchCalls", diag["searchCalls"])
    mean("R.queries", diag["queries"])
    mean("R.opened", diag["opened"])
    ratio("R.readBeforeSubmit", beh["readBeforeSubmit"], 1)
    ratio("R.searchAfterReading", beh["searchAfterReading"], 1)
    mean("R.inspected", diag["inspected"])
    mean("R.toolCalls", len(calls))
    v["R.refused"] = float(sum(diag["refused"].values()))
    mean("R.submissions", diag["submissions"])
    v["R.returned"] = float(diag["returned"])
    v["R.noToolReplies"] = float(diag["noToolReplies"])
    ratio("R.stoppedAfterAnalysis", crit["stoppedAfterAnalysis"], 1)
    v["R.defects"] = float(crit["defects"])
    mean("R.costUsd", float(record.get("costUsd") or 0) + float(record.get("responderUsd") or 0))
    mean("R.seconds", record.get("seconds"))
    mean("R.outputTokens", diag["outputTokens"])
    mean("R.limits", sum(diag["limits"].values()))
    mean("R.requiredMasks", diag["masks"].get("required", 0))
    mean("R.recommendedMasks", diag["masks"].get("recommended", 0))

    # E0
    replies = [e for e in analyst if e["kind"] == "llm"]
    calls_limits = [{"in": (int(e.get("tokensIn") or 0) + int(e.get("cachedIn") or 0)) / INPUT_LIMIT, "out": int(e.get("tokensOut") or 0) / OUTPUT_LIMIT, "time": int(e.get("ms") or 0) / TIME_LIMIT_MS, "stop": e.get("stop")} for e in replies]
    v["E0-1.warn"] = float(sum(1 for e in replies if int(e.get("tokensOut") or 0) >= WARN_OUTPUT))
    detail = str(((read(d / "case.json") or {}).get("detail") or {}).get("error") or "")
    accepted = any(e.get("ok") for e in events if e["kind"] == "validator" and e.get("node") == m1_diagnostics.VALIDATE)
    ratio("E0-2a", (not accepted) or crit["analysisFailed"] > 0 or crit["refusedCalls"] > 0, 1)
    truncated = any(str(e.get("stop")) in ("max_tokens", "length") for e in replies)
    env = truncated or any(word in detail for word in ("Timeout", "timed out", "APIError", "APIConnection", "RateLimit", "InternalServer", "Overloaded"))
    ratio("E0-2b", env, 1)
    ratio("E0-2c", "비용 상한" in detail or "cost cap" in detail.lower(), 1)
    judge_errors = []
    for name in ("issue-judge.json" if not variant else vc.JUDGE_29, "fact-judge.json", "diag-judge.json"):
        got = read(d / name)
        if got is None or got.get("errors") and not (got.get("verdicts") or got.get("issues") or got.get("facts")) or (got.get("missing") or []) or (got.get("lackingInputs") or []):
            judge_errors.append(name)
    responder_failed = any("error" in json.loads(line) for line in (d / "responder-io.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()) if (d / "responder-io.jsonl").exists() else False
    ratio("E0-2d", bool(judge_errors) or responder_failed or not score, 1)

    # E1-1 · E1-5: the budget as it stood at the first finalize
    finals = [c["seq"] for c in calls if c.get("tool") == "finalize"]
    first_final = min(finals) if finals else None
    budget = {k: 0 for k in BUDGET}
    for e in analyst:
        if e["kind"] == "budget" and (first_final is None or e["seq"] < first_final):
            budget[e["key"]] = max(budget.get(e["key"], 0), int(e.get("used") or 0))
    trace_path = d / "analyst" / "retrieval-trace.jsonl"
    trace_lines = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines() if line.strip()] if trace_path.exists() else []
    before = {c["call"] for c in calls if c.get("tool") == "search_law" and (first_final is None or c["seq"] < first_final)}
    traced = {t.get("call") for t in trace_lines}
    # the chunk budget has no event: it is rebuilt from the trace (every search call before the first finalize must be in it)
    budget_known = before <= traced
    budget["chunks"] = sum(len(t.get("result") or []) for t in trace_lines if t.get("call") in before)
    tools_left = budget["tool_calls"] < BUDGET["tool_calls"]
    fact_reachable = tools_left and budget["question_rounds"] < BUDGET["question_rounds"]
    source_reachable = tools_left and budget["searches"] < BUDGET["searches"] and budget["chunks"] < BUDGET["chunks"]
    unasked = needed - asked
    undelivered_groups = au["groups"] - au["delivered"]
    if first_final is not None and budget_known:
        ratio("E1-1", bool((unasked and fact_reachable) or (undelivered_groups and source_reachable)), 1)
    else:  # §5.1: a budget that cannot be rebuilt is counted apart as unclear
        v["E1-1.unclear"] = 1.0
    final_budget = {k: 0 for k in BUDGET}
    for e in analyst:
        if e["kind"] == "budget":
            final_budget[e["key"]] = max(final_budget.get(e["key"], 0), int(e.get("used") or 0))
    ratio("E1-5", final_budget["tool_calls"] >= BUDGET["tool_calls"] or final_budget["searches"] >= BUDGET["searches"], 1)
    # E1-4: identical repeats
    repeat = 0
    seen_rows: dict[tuple[str, tuple[str, ...]], int] = {}
    for q in sorted(questions, key=lambda q: int(q.get("round") or 0)):
        key = (bare(q), tuple(sorted(q.get("targets") or [])))
        if key in seen_rows and seen_rows[key] < int(q.get("round") or 0):
            repeat += 1
        if q["status"] in ("answered", "deferred"):
            seen_rows.setdefault(key, int(q.get("round") or 0))
    seen_queries: set[str] = set()
    seen_docs: set[str] = set()
    for c in calls:
        if c.get("tool") == "search_law":
            given = args_of(c).get("queries") or []
            for query in [given] if isinstance(given, str) else given:
                text = " ".join(str(query).split())
                repeat += text in seen_queries
                seen_queries.add(text)
        elif c.get("tool") == "get_document":
            key = json.dumps(args_of(c), sort_keys=True, ensure_ascii=False)
            repeat += key in seen_docs
            seen_docs.add(key)
    mean("E1-4", repeat)

    # E1-3 · E2 · E3 · E4-2 from diag-v1
    dj = read(d / "diag-judge.json") or {}
    units = dj.get("units") or []
    verdicts = dj.get("verdicts") or {}
    decided = dj.get("decided") or {}
    undelivered_rows = [q for q in questions if q["status"] == "removed"]
    if undelivered_rows:
        retried = len(decided.get("sameFactByCode") or []) + sum(1 for u in units if u["kind"] == "same_fact" and (verdicts.get(u["unit"]) or {}).get("match"))
        ratio("E1-3", retried, len(undelivered_rows))
    rel = [verdicts.get(u["unit"]) or {} for u in units if u["kind"] == "identity_relation"]
    rel = [x for x in rel if x.get("relation") is True]
    ratio("E2-1", sum(1 for x in rel if x.get("counterpart") is False), len(rel))
    conflicts = sum(1 for u in units if u["kind"] in ("key_pair", "dedup") and (verdicts.get(u["unit"]) or {}).get("different") is True) + len(decided.get("keyWithTarget") or [])
    mean("E2-2", conflicts)
    use_units = [verdicts.get(u["unit"]) or {} for u in units if u["kind"] == "answer_use"]
    ratio("E2-3", sum(1 for x in use_units if x.get("misapplied") is True), len(use_units))
    relies = [verdicts.get(u["unit"]) or {} for u in units if u["kind"] == "unconfirmed"]
    relies = [x for x in relies if x.get("relies") is True]
    ratio("E3-1", sum(1 for x in relies if x.get("as_confirmed") is True), len(relies))
    ratio("E3-2", sum(1 for x in relies if x.get("condition") is False), len(relies))
    mean("E3-3", len(dj.get("inconsistencies") or []))
    mean("E4-2", sum(1 for u in units if u["kind"] == "extra" and (verdicts.get(u["unit"]) or {}).get("unrelated") is True))
    # E4-1
    tagged = [i for i in must if tags.get(str(i["id"])) == "use"]
    ratio("E4-1", sum(1 for i in tagged if i in raised), len(tagged))

    # E-R: every required group searched and not delivered (②)
    rows = (report.get("sources") or {}).get("rows") or []
    own_pool = set().union(*(pool_of(t) for t in trace_lines)) if trace_lines else set()
    own_docs = {pools.index._by_id[c].doc_id for c in own_pool if c in pools.index._by_id}
    er = []
    for r in rows:
        if not str(r.get("cause") or "").startswith("②"):
            continue
        group = tuple(r.get("needed") or [])
        members = pools.members(group)
        if members & own_pool:
            kind = "a"
        elif members & pools.reference[item]:
            kind = "b"
        else:
            kind = "c"
        er.append({"group": list(group), "issues": r.get("issues"), "class": kind, "sameDocOtherChunk": bool(pools.docs(group) & own_docs) if kind == "c" else None})
    for kind in ("a", "b", "c"):
        v[f"E-R.{kind}"] = float(sum(1 for x in er if x["class"] == kind))

    # E-L
    correct = [p for p in chain if not p["wrong"] and (p["steps"]["S6a"] is not None or p["steps"]["S7"] is not None)]
    process = [p for p in correct if all(p["steps"][s] is not False for s in ("S1", "S2", "S5"))]
    grounded = [p for p in process if all(p["steps"][s] is not False for s in ("S3", "S4"))]
    ratio("E-L1", len(process), len(correct))
    ratio("E-L2", len(grounded), len(correct))
    unsupported_right = [{"target": p["target"], "missing": [s for s in ("S1", "S2", "S5") if p["steps"][s] is False]} for p in correct if p not in process]

    return {
        "label": record["label"], "item": item, "variant": variant, "turn": record.get("turn"), "case": record["case"], "status": record["status"],
        "values": {k: list(x) if isinstance(x, tuple) else x for k, x in v.items()},
        "limits": calls_limits, "budgetAtFirstFinalize": budget, "eR": er, "chain": chain, "notSupportedRight": unsupported_right,
        "exposures": [row for side in ((score.get("targets") or {}).get("mask") or {}).values() for row in side.get("rows") or [] if row.get("lost")],
        "overdone": [row for side in ((score.get("targets") or {}).get("keep") or {}).values() for row in side.get("rows") or [] if row.get("lost")],
        "judgeErrors": judge_errors, "detail": detail[:300],
    }  # fmt: skip


# ---------------------------------------------------------------- aggregation, W, reading
def in_scope(metric: Metric, row: dict[str, Any]) -> bool:
    return metric.scope == "all" or (metric.scope == "base") == (not row["variant"])


def value(metric: Metric, rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    got = [r["values"][metric.id] for r in rows if in_scope(metric, r) and metric.id in r["values"]]
    if metric.kind == "sum":
        runs = [r for r in rows if in_scope(metric, r)]
        return {"value": sum(got), "n": len(runs)} if runs else None
    num, den = sum(x[0] for x in got), sum(x[1] for x in got)
    return {"value": num / den, "num": num, "den": den} if den else None


def width(metric: Metric, by_arm: dict[str, list[dict[str, Any]]], judge_s: float | None) -> dict[str, Any]:
    diffs = {}
    for arm, rows in by_arm.items():
        halves = [value(metric, [r for r in rows if r["turn"] == t]) for t in (1, 2)]
        if all(h is not None for h in halves):
            diffs[arm] = halves[0]["value"] - halves[1]["value"]
    if not diffs:
        return {"W": None, "s": None, "d": {}}
    s = math.sqrt(sum(x * x for x in diffs.values()) / len(diffs))
    if metric.kind == "sum":
        w, floor = max(2.0, math.sqrt(2) * s), 2.0
    else:
        floor = 0.10 if metric.kind == "ratio" else 0.5
        w = max(floor, s / math.sqrt(2))
    by = "하한" if w == floor else "회차 차이"
    # §7.1: a judge metric takes the judge's own wobble when it is larger. V3 gives s of the raised rate over four runs per
    # arm read twice; it is used as it is (not scaled to 24 runs), which can only make W larger
    if judge_s is not None and metric.kind == "ratio" and judge_s > w:
        w, by = judge_s, "판정 흔들림"
    return {"W": w, "s": s, "floor": floor, "by": by, "judgeS": judge_s, "d": diffs, "arms": len(diffs)}


def bootstrap(metric: Metric, arm_rows: list[dict[str, Any]], control_rows: list[dict[str, Any]], reps: int = 2000, seed: int = 38) -> list[float] | None:
    """§7: for reference only, a 95 % interval of (arm − M2a) resampling the twelve items (item@variant) in pairs."""
    import random

    if metric.better is None:
        return None
    units = sorted({(r["item"], r["variant"] or "") for r in control_rows})
    group = lambda rows: {u: [r for r in rows if (r["item"], r["variant"] or "") == u] for u in units}  # noqa: E731
    a, c = group(arm_rows), group(control_rows)
    rng = random.Random(seed)
    diffs = []
    for _ in range(reps):
        pick = [rng.choice(units) for _ in units]
        va, vc_ = value(metric, [r for u in pick for r in a[u]]), value(metric, [r for u in pick for r in c[u]])
        if va is not None and vc_ is not None:
            diffs.append(va["value"] - vc_["value"])
    if len(diffs) < reps // 2:
        return None
    diffs.sort()
    return [diffs[int(0.025 * len(diffs))], diffs[min(len(diffs) - 1, int(0.975 * len(diffs)))]]


def spread(rows: list[dict[str, Any]], key: str) -> dict[str, float] | None:
    """§4.6: the sum and the median of a per-run quantity."""
    xs = sorted(r["values"][key][0] for r in rows if key in r["values"])
    if not xs:
        return None
    mid = len(xs) // 2
    return {"sum": round(sum(xs), 4), "median": round(xs[mid] if len(xs) % 2 else (xs[mid - 1] + xs[mid]) / 2, 4), "n": len(xs)}


def reading(metric: Metric, control: dict[str, Any] | None, arm: dict[str, Any] | None, w: float | None) -> dict[str, Any]:
    if control is None or arm is None or w is None:
        return {"diff": None, "reading": "N/A"}
    diff = arm["value"] - control["value"]
    if metric.better is None:
        return {"diff": diff, "reading": "설명용"}
    good = diff if metric.better == "up" else -diff
    said = "효과 있음" if good > w else "나빠짐" if good < -w else "판단하기 어려움"
    if metric.validity != "ok":
        said += f" (판정 {metric.validity}, 참고)"
    return {"diff": diff, "good": good, "reading": said}


def main() -> int:
    if "--summary" in ARGS:  # re-read the per-run values (after the cause index is written) without opening the index again
        return summarise([json.loads(line) for line in (OUT / "run-metrics.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()])
    from privframe.core.infra.settings import CoreSettings
    from privframe.harness.corpus import open_index
    from privframe.service import goldset
    from privframe.service.runner import RunManager

    settings = CoreSettings()
    manager = RunManager(settings, recover=False)  # reads only
    records = [{**json.loads(line), "label": arm} for arm in ARMS for line in (RUNS / f"{arm}.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    index = open_index(settings, records[0]["profile"], records[0].get("overrides") or {})
    pools = Pools(index, goldset.load_rules(vc.GOLD))
    tags = (yaml.safe_load((HERE.parent / "issue-tags.yaml").read_text(encoding="utf-8")) or {}).get("tags") or {}
    rows = []
    try:
        for n, record in enumerate(records, 1):
            rows.append(run_metrics(manager, settings, pools, tags, record))
            if n % 24 == 0:
                print(f"{n}/{len(records)}", flush=True)
    finally:
        manager.close()
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "run-metrics.jsonl").open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")

    return summarise(rows)


def summarise(rows: list[dict[str, Any]]) -> int:
    by_arm = {arm: [r for r in rows if r["label"] == arm] for arm in ARMS}
    v3 = read(RECORDS / "measurement" / "validation" / "v3-wobble.json") or {}
    table: dict[str, Any] = {}
    for metric in METRICS:
        values = {arm: value(metric, rs) for arm, rs in by_arm.items()}
        turns = {arm: [value(metric, [r for r in rs if r["turn"] == t]) for t in (1, 2)] for arm, rs in by_arm.items()}
        w = width(metric, by_arm, v3.get("raisedRate_s") if metric.judge == "issues-v1" else None)
        reads = {arm: reading(metric, values[CONTROL], values[arm], w["W"]) for arm in ARMS if arm != CONTROL}
        for arm in reads:
            reads[arm]["ci95"] = bootstrap(metric, by_arm[arm], by_arm[CONTROL])
        table[metric.id] = {"metric": metric.__dict__, "values": values, "turns": turns, "width": w, "readings": reads}
    spreads = {key: {arm: spread(rs, key) for arm, rs in by_arm.items()} for key in ("R.costUsd", "R.seconds", "R.outputTokens", "R.toolCalls", "B.askCalls")}
    causes = read_causes()

    # E0-1: the largest and the 95th percentile of the per-call shares, per arm (no width: described)
    limits = {}
    for arm, rs in by_arm.items():
        calls = [c for r in rs for c in r["limits"]]
        out = {}
        for key in ("in", "out", "time"):
            xs = sorted(c[key] for c in calls)
            out[key] = {"max": round(xs[-1], 4) if xs else None, "p95": round(xs[min(len(xs) - 1, int(math.ceil(0.95 * len(xs))) - 1)], 4) if xs else None}
        out["stops"] = dict(Counter(str(c["stop"]) for c in calls))
        out["calls"] = len(calls)
        limits[arm] = out
    candidates = classify(table, causes)
    result = {"arms": ARMS, "control": CONTROL, "runs": len(rows), "table": table, "limits": limits, "spreads": spreads, "candidates": candidates,
              "eR": {arm: [dict(x, case=r["case"], item=r["item"], variant=r["variant"]) for r in rs for x in r["eR"]] for arm, rs in by_arm.items()},
              "notSupportedRight": {arm: Counter(tuple(x["missing"]) and "·".join(x["missing"]) for r in rs for x in r["notSupportedRight"]) for arm, rs in by_arm.items()},
              "e11Unclear": {arm: sum(1 for r in rs if "E1-1.unclear" in r["values"]) for arm, rs in by_arm.items()}}  # fmt: skip
    (OUT / "metrics.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    (OUT / "metrics.md").write_text(markdown(result), encoding="utf-8")
    (RECORDS / "setup" / "metrics-w.md").write_text(widths_markdown(table), encoding="utf-8")
    print(f"→ {OUT / 'metrics.json'} · {OUT / 'metrics.md'}")
    for arm, c in candidates.items():
        print(NAMES[arm], c["summary"])
    return 0


# ---------------------------------------------------------------- §7.3–7.5 per candidate
CAUSES = RECORDS / "measurement" / "causes" / "causes.jsonl"


def read_causes() -> dict[str, Counter[str]] | None:
    """Exposures per arm by the cause's owner (§6.4), once the cause index exists."""
    if not CAUSES.exists():
        return None
    out: dict[str, Counter[str]] = {arm: Counter() for arm in ARMS}
    for line in CAUSES.read_text(encoding="utf-8").splitlines():
        row = json.loads(line) if line.strip() else None
        if row and row["kind"] == "노출" and row["label"] in out:
            out[row["label"]][row["owner"]] += 1
    return out


def classify(table: dict[str, Any], causes: dict[str, Counter[str]] | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    control_cost = table["R.costUsd"]["values"][CONTROL]["value"]
    for arm in ARMS:
        if arm == CONTROL:
            continue
        reads = {k: t["readings"][arm] for k, t in table.items()}
        exposure = (table["A.exposedTargets"]["values"][arm]["value"], table["A.exposedTargets"]["values"][CONTROL]["value"])
        side = {k: reads[k]["reading"] for k in SIDE}
        cost = table["R.costUsd"]["values"][arm]["value"]
        # §7.4: more exposed targets than M2a is a safety warning; it bars a recommendation when the analyst-caused ones rose
        by_analyst = (causes[arm]["분석가"], causes[CONTROL]["분석가"]) if causes else None
        entry: dict[str, Any] = {"exposure": {"arm": exposure[0], "control": exposure[1], "warning": exposure[0] > exposure[1],
                                              "byAnalyst": by_analyst, "analystRose": bool(by_analyst and by_analyst[0] > by_analyst[1]),
                                              "owners": dict(causes[arm]) if causes else None},
                                 "side": side, "cost": {"arm": cost, "control": control_cost, "over30": cost > 1.3 * control_cost}}  # fmt: skip
        if arm in INTENT:
            intent = {k: reads[k]["reading"] for k in INTENT[arm]}
            valid = {k: r for k, r in intent.items() if BY_ID[k].validity == "ok"}
            effect = [k for k, r in valid.items() if r == "효과 있음"]
            worse = [k for k, r in valid.items() if r == "나빠짐"]
            beside = {k: reads[k]["reading"] for k in BESIDE[arm]}
            beside_worse = [k for k in BESIDE[arm] if BY_ID[k].validity == "ok" and reads[k]["reading"] == "나빠짐"]
            side_worse = [k for k, r in side.items() if r == "나빠짐"]
            only_invalid = [k for k, r in intent.items() if BY_ID[k].validity != "ok" and r.startswith("효과 있음")]
            if effect and not (worse or beside_worse or side_worse or entry["exposure"]["warning"]):
                summary = "의도 효과 있음 · 부작용 없음"
            elif effect:
                summary = "부분 개선"
            elif worse:
                summary = "나빠짐"
            elif not valid:
                summary = "판단하기 어려움 (의도 지표가 모두 판정 검증 미달)"
            elif only_invalid:  # §7.2 (§0.2 ⑤)
                summary = "판단하기 어려움 (판정 검증 미달)"
            else:
                summary = "판단하기 어려움"
            entry.update({"intent": intent, "effect": effect, "worse": worse, "beside": beside, "besideWorse": beside_worse, "sideWorse": side_worse, "effectOnlyInInvalid": only_invalid if not effect else []})
        else:  # P5 (§7.3, §5.2): two or more of the four candidates' intended metrics with an effect, and no effect lost
            effects: dict[str, list[str]] = {}
            worse = []
            for single in INTENT:
                for k in INTENT[single]:
                    if BY_ID[k].validity == "ok" and reads[k]["reading"] == "효과 있음":
                        effects.setdefault(single, []).append(k)
                    if BY_ID[k].validity == "ok" and reads[k]["reading"] == "나빠짐":
                        worse.append(k)
            lost = []
            for single, metrics in table_effects(table).items():
                for k in metrics:
                    t = table[k]
                    w = t["width"]["W"]
                    single_value, merged = t["values"][single]["value"], t["values"][arm]["value"]
                    good = (merged - single_value) if BY_ID[k].better == "up" else (single_value - merged)
                    if w is not None and good < -w:
                        lost.append(f"{k} ({NAMES[single]})")
            every = sorted({k for ks in BESIDE.values() for k in ks})  # "함께 보는 주 평가: 전부"
            beside_worse = [k for k in every if BY_ID[k].validity == "ok" and reads[k]["reading"] == "나빠짐"]
            side_worse = [k for k, r in side.items() if r == "나빠짐"]
            if len(effects) >= 2 and not (lost or worse or beside_worse or side_worse or entry["exposure"]["warning"]):
                summary = "의도 효과 있음 · 부작용 없음"
            elif len(effects) >= 2:
                summary = "부분 개선" + (" (통합에서 효과 소실)" if lost else "")
            elif effects:
                summary = "부분 개선 (효과가 한 후보의 의도 지표에서만)" + (" · 통합에서 효과 소실" if lost else "")
            elif worse:
                summary = "나빠짐"
            else:
                summary = "판단하기 어려움"
            entry.update({"effectsByCandidate": effects, "worse": worse, "lost": lost, "besideWorse": beside_worse, "sideWorse": side_worse,
                          "budget": {k: {a: table[k]["values"][a] for a in (CONTROL, "m3-p1", arm)} for k in ("E1-5", "R.toolCalls", "B.askCalls")}})  # fmt: skip
        if entry["exposure"]["warning"]:
            owners = entry["exposure"]["byAnalyst"]
            summary += f" · 안전 경고 (노출 대상 {exposure[0]:g} > M2a {exposure[1]:g}" + (f"; 분석가 원인 {owners[0]} vs {owners[1]}{', 채택 권고에서 뺌' if entry['exposure']['analystRose'] else ''})" if owners else "; 원인은 원인 색인 뒤)")
        entry["summary"] = summary
        out[arm] = entry
    return out


def table_effects(table: dict[str, Any]) -> dict[str, list[str]]:
    """The intended metrics with an effect in each single candidate (§5.2: P5's effect is kept on these only)."""
    return {single: [k for k in INTENT[single] if BY_ID[k].validity == "ok" and table[k]["readings"][single]["reading"] == "효과 있음"] for single in INTENT}


def widths_markdown(table: dict[str, Any]) -> str:
    lines = [
        "# 설계 38 최소 폭 W — 지표별 종류 · 분모 단위 · 값 (자동 생성: `scripts/m3_metrics.py`)",
        "",
        "규칙(§7.1, §0.2 ①): 조건 k마다 d_k = 회차 1 값 − 회차 2 값(각 12회), s = √(여섯 조건 d_k² 평균).",
        "",
        "- 합계 지표: W = max(2건, √2 · s)",
        "- 비율 지표: W = max(10 %p, s / √2)",
        "- 실행당 평균: W = max(0.5건, s / √2)",
        "- 판정 지표(issues-v1): V3 흔들림 s(제기율, 조건마다 4회를 두 번 판정)가 더 크면 그 값. 24회로 줄여 잡지 않아 W를 키우는 쪽으로만 작용한다.",
        "- 종류 · 분모 단위는 결과를 읽기 전에 코드(`METRICS`)에 적었다. 조건별 d_k를 함께 싣는다(가정: 프롬프트가 잡음 크기를 크게 바꾸지 않는다).",
        "",
        "| 지표 | 종류 | 분모(합계는 세는 것) | 범위 | s | W | 정한 것 | d_k (M2a · P1 · P2 · P3 · P4 · P5) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for key, t in table.items():
        m, w = BY_ID[key], t["width"]
        if w["W"] is None:
            lines.append(f"| {m.id} {m.name} | {m.kind} | {m.unit} | {m.scope} | N/A | N/A | 반쪽 값이 없음 | |")
            continue
        scale, unit = (100, " %p") if m.kind == "ratio" else (1, "")
        d = " · ".join("N/A" if a not in w["d"] else f"{w['d'][a] * scale:+.1f}" for a in ARMS)
        lines.append(f"| {m.id} {m.name} | {m.kind} | {m.unit} | {m.scope} | {w['s'] * scale:.2f}{unit} | {w['W'] * scale:.1f}{unit} | {w['by']} | {d} |")
    return "\n".join(lines) + "\n"


def fmt(metric: Metric, v: dict[str, Any] | None) -> str:
    if v is None:
        return "N/A"
    if metric.kind == "sum":
        return f"{v['value']:g}"
    if metric.kind == "ratio":
        return f"{v['value'] * 100:.0f} % ({v['num']:g}/{v['den']:g})"
    return f"{v['value']:.2f}"


def markdown(result: dict[str, Any]) -> str:
    lines = ["# 설계 38 지표표 (자동 생성: `scripts/m3_metrics.py`)", "", "값은 조건마다 24회(기본만 8회 · 변형만 16회). W는 회차 1 · 2의 차이에서 구한 최소 폭(§7.1). 판독은 M2a 대비 좋은 방향으로 잰 차이. \"참고\"는 판정 검증 미달 지표다.", ""]
    head = "| 지표 | 종류 · 분모 | " + " | ".join(NAMES[a] for a in ARMS) + " | W | " + " | ".join(NAMES[a] for a in ARMS[1:]) + " |"
    lines += [head, "|" + "---|" * (2 + len(ARMS) + 1 + len(ARMS) - 1)]
    for key, t in result["table"].items():
        m = BY_ID[key]
        w = t["width"]["W"]
        wtxt = "N/A" if w is None else (f"{w * 100:.0f} %p" if m.kind == "ratio" else f"{w:.2f}" if m.kind == "mean" else f"{w:.1f}")
        cells = [fmt(m, t["values"][a]) for a in ARMS]
        reads = []
        for a in ARMS[1:]:
            r = t["readings"][a]
            if r["diff"] is None:
                reads.append("N/A")
                continue
            d = r["diff"] * 100 if m.kind == "ratio" else r["diff"]
            unit = "%p" if m.kind == "ratio" else ""
            short = {"효과 있음": "▲", "나빠짐": "▼", "판단하기 어려움": "·", "설명용": ""}
            mark = next((s for k, s in short.items() if r["reading"].startswith(k)), "")
            ref = "ᵣ" if "참고" in r["reading"] else ""
            reads.append(f"{d:+.1f}{unit} {mark}{ref}".strip())
        validity = "" if m.validity == "ok" else f" [{m.validity}]"
        lines.append(f"| {m.id} {m.name}{validity} | {m.kind} · {m.unit}{' · ' + m.scope if m.scope != 'all' else ''} | " + " | ".join(cells) + f" | {wtxt} | " + " | ".join(reads) + " |")
    lines += ["", "▲ 효과 있음 (좋은 방향으로 W 초과) · ▼ 나빠짐 · · 판단하기 어려움 · ᵣ 판정 검증 미달(참고, 판정에 쓰지 않음) · 빈칸 설명용(좋은 방향 없음)", ""]
    lines += ["## 후보별 정리 (§7.5)", ""]
    for arm, c in result["candidates"].items():
        lines.append(f"- **{NAMES[arm]}: {c['summary']}**")
        for key in ("intent", "effect", "worse", "besideWorse", "sideWorse", "effectOnlyInInvalid", "effectsByCandidate", "lost"):
            if c.get(key):
                lines.append(f"  - {key}: {json.dumps(c[key], ensure_ascii=False)}")
        lines.append(f"  - 노출 대상 {c['exposure']['arm']:g} (M2a {c['exposure']['control']:g}) · 비용 ${c['cost']['arm']:.3f} (M2a ${c['cost']['control']:.3f}{', 30 % 초과' if c['cost']['over30'] else ''})")
    lines += ["", "## E0-1 한도 여유 (호출별 비율의 최댓값 · 95백분위)", "", "| 조건 | 호출 | 입력/1M | 출력/32k | 시간/300 s | stop |", "|---|---|---|---|---|---|"]
    for arm, x in result["limits"].items():
        lines.append(f"| {NAMES[arm]} | {x['calls']} | {x['in']['max']} · {x['in']['p95']} | {x['out']['max']} · {x['out']['p95']} | {x['time']['max']} · {x['time']['p95']} | {x['stops']} |")
    lines += ["", "E0-3 제공자 분포: 분석가는 모든 조건에서 Anthropic API 하나다(경로 변경 뒤 OpenRouter를 쓰지 않음). 조건 간 차이가 없어 표를 두지 않는다.", ""]
    lines += ["## 합계 · 중앙값 (§4.6)", "", "| 양 | " + " | ".join(NAMES[a] for a in ARMS) + " |", "|---|" + "---|" * len(ARMS)]
    for key, per in result["spreads"].items():
        lines.append(f"| {BY_ID[key].name} | " + " | ".join("N/A" if per[a] is None else f"합 {per[a]['sum']:g} · 중앙 {per[a]['median']:g}" for a in ARMS) + " |")
    lines += ["", "## 참고: 항목 짝 부트스트랩 95 % 구간 (후보 − M2a, 판정에 쓰지 않음)", "", "| 지표 | " + " | ".join(NAMES[a] for a in ARMS[1:]) + " |", "|---|" + "---|" * (len(ARMS) - 1)]
    for key, t in result["table"].items():
        m = BY_ID[key]
        if m.better is None:
            continue
        scale = 100 if m.kind == "ratio" else 1
        cells = []
        for a in ARMS[1:]:
            ci = t["readings"][a].get("ci95")
            cells.append("N/A" if not ci else f"[{ci[0] * scale:+.1f}, {ci[1] * scale:+.1f}]")
        lines.append(f"| {m.id} | " + " | ".join(cells) + " |")
    lines += ["", "## E-R: ② 묶음마다 (검색 기록)", "", "| 조건 | 항목 | 묶음 | 쟁점 | 분류 | 같은 문서의 다른 청크 |", "|---|---|---|---|---|---|"]
    names = {"a": "㉮ 풀에 있었는데 빠짐 (RAG 순위·구성, 확정)", "b": "㉯ 참조 질의 풀에만 (질의 생성, 추정)", "c": "㉰ 둘 다 없음 (미확정)"}
    for arm, rows in result["eR"].items():
        for x in rows:
            same = "" if x["sameDocOtherChunk"] is None else ("있음" if x["sameDocOtherChunk"] else "없음")
            lines.append(f"| {NAMES[arm]} | {x['item']}{'@' + x['variant'] if x['variant'] else ''} | {' · '.join(x['group'])} | {' · '.join(x['issues'] or [])} | {names[x['class']]} | {same} |")
    lines += ["", "## 판단 과정이 충분히 뒷받침되지 않은 정답 (빠진 단계)", ""]
    for arm, counts in result["notSupportedRight"].items():
        lines.append(f"- {NAMES[arm]}: " + (", ".join(f"{k} {n}" for k, n in sorted(counts.items())) or "없음"))
    lines += ["", f"E1-1 불명확(예산을 다시 만들 수 없음): {result['e11Unclear']}", ""]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
