"""Owned implementations of the existing case nodes; node names and state updates stay unchanged."""
from __future__ import annotations

from typing import Any, Literal

from langgraph.runtime import Runtime
from langgraph.types import Command

from privframe.core.contracts import Finding
from privframe.core.contracts.state import CaseState
from privframe.core.infra.runtime import CaseContext, activity, note, patch
from privframe.core.video import api as coverage
from privframe.core.video.api import understanding_from_state as _understanding

Ctx = Runtime[CaseContext]


def auditor(state: CaseState, runtime: Ctx) -> Command[Literal["await_audit_confirm", "render_original"]]:
    """M4: the deterministic part of the audit — does the reviewed plan still meet every requirement?
    The independent model with its own tools (FR-09) is added in M5."""
    ctx = runtime.context
    if ctx.services.part("llm.auditor").candidate.adapter == "none":
        activity("이 프로필은 감사를 생략합니다. 검토가 끝난 계획으로 바로 렌더합니다.", "warn")
        return Command(update={"findings": []}, goto="render_original")
    understanding = _understanding(state)
    plan, requirements = state["plan"], state.get("requirements") or []
    excused = {u["requirementId"] for u in plan.get("unsatisfied", [])}
    labels = {t["id"]: t["label"] for t in state["targets"]}
    findings: list[dict[str, Any]] = []
    fixes: dict[str, Any] = {}
    for requirement in requirements:
        necessity = requirement.get("necessity")  # rules m1 only (design 35 §5.7); None under the other rules, which take the two branches below as before
        checked = requirement["targets"]
        if requirement["id"] in excused:
            # The plan excuses what it cannot draw on. A requirement that names several targets is excused for the
            # ones with nothing tracked only: the others are still checked, so a review that releases one of them
            # is not passed over. Without an untracked target the plan gave its own reason (model plan) and stands.
            untracked = [target for target in requirement["targets"] if not coverage.required_ranges(requirement, understanding, target)]
            if necessity != "required" and not untracked:
                continue
            # rules m1: the analysis judged this mask legally required and it cannot be applied (nothing of that scope
            # was tracked): the output does not meet it, and the audit says so instead of passing over it (appendix B.8 나)
            for target in untracked if necessity == "required" else []:
                identifier = f"F-{len(findings) + 1}"
                findings.append(
                    Finding(
                        id=identifier,
                        type="requirement_unmet",
                        severity="high",
                        title=f"법적으로 필요하다고 판단한 처리({requirement['id']})를 적용할 수 없습니다",
                        detail=f"{requirement['statement']} — {labels.get(target, target)}의 {requirement['scope']} 범위를 추적하지 못해 모자이크를 적용할 수 없습니다. 출력 영상에는 이 처리가 없습니다.",
                        target_id=target,
                        target_label=labels.get(target, target),
                        citations=requirement["citations"],
                        recommendation="영상을 쓰기 전에 이 대상을 직접 편집하거나, 이 상태로 쓸 수 있는지 다시 판단하세요. 시스템이 대신 적용할 수 있는 처리는 없습니다.",
                    ).wire()
                )
                fixes[identifier] = {"none": True}  # nothing the system can apply: confirming it records the risk as taken
            checked = [target for target in requirement["targets"] if target not in untracked]
        if necessity == "recommended":
            continue  # releasing a recommended mask in the review is the user's choice, not a requirement left unmet
        for target in checked:
            if coverage.coverage_gap(requirement, target, plan["decisions"], understanding) is None:
                continue
            needed = coverage.required_ranges(requirement, understanding, target)
            identifier = f"F-{len(findings) + 1}"
            findings.append(
                Finding(
                    id=identifier,
                    type="requirement_unmet",
                    severity="high",
                    title=f"요건 {requirement['id']}을(를) 충족하지 못합니다",
                    detail=f"{requirement['statement']} — 검토에서 바뀐 계획이 {labels.get(target, target)}의 필요한 구간을 처리하지 않습니다.",
                    target_id=target,
                    target_label=labels.get(target, target),
                    ranges=needed,
                    citations=requirement["citations"],
                    recommendation="필요한 구간 전체를 식별할 수 없게 처리합니다.",
                ).wire()
            )
            fixes[identifier] = {"target": target, "scope": requirement["scope"], "requirement": requirement["id"], "ranges": needed}
    patch(findings=findings)
    note("findings", "auditor", " · ".join(f"{f['id']}({f['severity']})" for f in findings) or "발견 없음 (요건 대조)")
    if not findings:
        activity("요건 대조 감사를 통과했습니다.", "done")
        return Command(update={"findings": [], "finding_fixes": {}}, goto="render_original")
    activity(f"감사에서 확인할 사항 {len(findings)}건이 나왔습니다.", "wait")
    return Command(update={"findings": findings, "finding_fixes": fixes}, goto="await_audit_confirm")
