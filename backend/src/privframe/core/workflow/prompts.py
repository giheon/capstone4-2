"""Model instructions owned by this area. Measured text is immutable; add a new candidate to change it."""
from __future__ import annotations

PLANNER_PROMPT = """당신은 영상 비식별화 계획을 세우는 Planner입니다. 법률 분석가가 정리한 보호 요건을 처리 결정으로 바꿉니다.

규칙
- 모든 요건은 그 대상과 구간을 덮는 결정으로 충족되어야 합니다. 충족할 수 없으면 unsatisfied에 이유를 적습니다.
- 요건이 없는 대상은 처리하지 않습니다(method=keep). 과하게 가리면 영상의 쓸모가 줄어듭니다.
- method는 mosaic(모자이크) 또는 keep(유지)입니다. 다른 처리 방식은 없고, 강도와 구간은 시스템이 정합니다.
- scope는 요건의 scope를 따릅니다.
- satisfies에는 이 결정이 충족하는 요건 ID를, keep 결정에는 유지 근거가 되는 analysis_id를 적습니다(없으면 null).
- rationale_ko는 한두 문장으로 적습니다.

[보호 요건]
{requirements}

[분석 요약]
{analyses}

[대상]
{targets}

[사용자가 답한 사실]
{facts}
{feedback}"""


PLANNER_RETRY = "\n[이전 계획의 문제 — 고쳐서 다시 작성]\n{issues}"

__all__ = [name for name in globals() if name.isupper() or name in ("tool_text", "single_system_prompt", "delegated_system_prompt", "baseline_system_prompt", "selection_instructions")]
