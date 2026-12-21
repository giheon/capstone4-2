"""Owned implementations of the existing case nodes; node names and state updates stay unchanged."""
from __future__ import annotations

from typing import Any, Literal

from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt

from privframe.core.analyst.api import apply_answers, is_mission
from privframe.core.contracts import METHOD_LABEL, SHAPE_LABEL, Decision, Question, facts_of, merge_ranges
from privframe.core.contracts.state import CaseState
from privframe.core.infra.runtime import CaseContext, activity, note, patch
from privframe.core.infra.steps import _write
from privframe.core.video import api as views
from privframe.core.video.api import asset_from_state as _asset
from privframe.core.video.api import understanding_from_state as _understanding
from privframe.core.workflow import explain, planner
from privframe.core.workflow import report as reporting

Ctx = Runtime[CaseContext]


def plan_step(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    ctx = runtime.context
    understanding = _understanding(state)
    requirements = state.get("requirements") or []
    activity(f"보호 요건 {len(requirements)}건을 처리 계획으로 바꾸고 있습니다.")
    version = (state.get("plan") or {}).get("version", 0) + 1
    plan = planner.make_plan(ctx.services, understanding, state["targets"], requirements, state.get("analyses") or [], state.get("facts") or [], version=version, keeps=state.get("keeps"))
    wire = plan.wire()
    patch(plan=wire)
    note("plan", "plan", f"계획 v{plan.version} · 결정 {len(plan.decisions)}건 · 처리 {sum(1 for d in plan.decisions if d.method != 'keep')} · 미충족 {len(plan.unsatisfied)}")
    return {"plan": wire}


def review_guide(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    """What the user needs beside each decision: a sentence per decision on what changing it means, made by rule.
    With the part `review.guide` on a model (design 42) the plan also gets the guide, an explanation per judgment
    card written from the analyst's material, checked, and made by rule where it does not pass (`plan.guide`,
    core/workflow/explain.py), and keeps the decisions as first recommended (`plan.recommended`) for the report.
    Under `rule` the plan is stored as it was when the earlier rules were measured (tests/integration/test_stored_results.py)."""
    ctx = runtime.context
    guided = explain.model_on(ctx.services)
    plan = state["plan"]
    statements = {r["id"]: r["statement"] for r in state.get("requirements") or []}
    rank = {"high": 0, "uncertain": 1, "medium": 2, "low": 3}
    mission = is_mission(ctx.services.part("analyst.rules").candidate.id)
    decisions = []
    for decision in plan["decisions"]:
        linked = [statements[r] for r in decision["satisfies"] if r in statements]
        if mission and decision["method"] == "keep":
            # rules m1 (design 35 §5.7): the guide says what the analysis judged and nothing beyond it. Whether adding a
            # mask is without legal consequence was not judged, so it is not claimed
            risk = "분석은 이 대상을 유지로 판단했습니다. 모자이크를 추가하는 처리안은 분석에서 판단하지 않았습니다. 모자이크한 만큼 영상의 쓸모는 줄어듭니다."
        elif mission and decision.get("necessity") == "recommended":
            risk = "권고하는 처리입니다. 법적으로 필요한 처리로 판단한 것은 아닙니다. 풀거나 구간을 줄일 때의 위험은 처리 이유를 확인하세요: " + " / ".join(linked)
        elif decision["method"] == "keep":
            risk = "처리를 추가해도 요건에는 영향이 없지만, 모자이크한 만큼 영상의 쓸모가 줄어듭니다."
        else:
            # with the guide, what the audit will find is not claimed: a face requirement is also met by a body mask, and
            # shortening a range where the target is not seen leaves it met (coverage.coverage_gap; design 42 §1 ④)
            said = "감사 단계에서 다음 요건의 충족 여부를 다시 확인합니다: " if guided else "다음 요건을 충족하지 못합니다: "
            risk = "이 처리를 풀거나 구간을 줄이면 " + said + " / ".join(linked) if linked else "연결된 요건이 없는 처리입니다."
        decisions.append({**decision, "riskIfChanged": risk})
    decisions.sort(key=lambda d: (d["method"] == "keep", rank.get(d["risk"], 2)))
    wire = {**plan, "decisions": decisions}
    if guided:
        wire["recommended"] = explain.recommended(wire)
        wire["guide"] = explain.write_guide({**state, "plan": wire}, ctx.services, ctx.workdir)
        counts = wire["guide"]["counts"]
        activity(f"검토 안내를 썼습니다: 판단 카드 {counts['cards']}장 (모델 {counts['model']} · 규칙 대체 {counts['rule']}" + (f" · 그대로 씀 {counts['reused']}" if counts["reused"] else "") + ").", "done" if not counts["rule"] else "warn")
    patch(plan=wire)
    note("review_guide", "review_guide", f"판단 카드 {wire['guide']['counts']['cards']}장 · 규칙 대체 {wire['guide']['counts']['rule']}" if wire.get("guide") else "결정별 수정 시 위험 (규칙)")
    return {"plan": wire}


def await_review(state: CaseState, runtime: Ctx) -> Command[Literal["auditor", "legal_analyst"]]:
    plan = state["plan"]
    deferred = sum(1 for q in state.get("questions") or [] if q["status"] == "deferred")
    reply = interrupt({"payload": "review", "summary": f"결정 {len(plan['decisions'])}건 · 미답 질문 {deferred}건"}) or {}
    action = reply.get("action", "approve")
    if action == "answers":
        # A question answered late, or an earlier answer corrected. Either way the answer goes onto its question,
        # and the facts are read back from the questions: a fact is never written by another path.
        answers = reply.get("answers") or {}
        questions = [Question.model_validate(q) for q in state.get("questions") or []]
        before = {q.id: q.answer for q in questions}
        was = {q.id: {"id": q.id, "status": q.status, "answer": q.answer, "answerText": q.answer_text} for q in questions}
        apply_answers([q for q in questions if q.id in answers and q.status in ("deferred", "answered")], answers)
        changed = [f"{'늦은 답변' if before[q.id] is None else '답변 수정'} {q.fact_key}={q.answer}" for q in questions if q.answer != before[q.id]]
        facts, wire = [f.wire() for f in facts_of(questions)], [q.wire() for q in questions]
        patch(facts=facts, questions=wire)
        reason = ", ".join(changed) or "바뀐 답 없음"
        note("facts", "await_review", reason)
        # `changed` is what each changed question held before, for the first message of rules m1 (the other rules read `reason` only)
        moved = [was[q.id] for q in questions if (q.status, q.answer, q.answer_text) != (was[q.id]["status"], was[q.id]["answer"], was[q.id]["answerText"])]
        return Command(update={"facts": facts, "questions": wire, "reeval": {"reason": reason, "changed": moved}, "edits": [*(state.get("edits") or []), *changed]}, goto="legal_analyst")
    incoming = {d["id"]: d for d in reply.get("decisions") or []}
    edits: list[str] = []
    decisions = []
    understanding = _understanding(state)
    timeline = views.timeline(_asset(state), understanding)
    for decision in plan["decisions"]:
        new = incoming.get(decision["id"])
        if not new:
            decisions.append(decision)
            continue
        method = new.get("method", decision["method"])
        if method not in ("keep", "mosaic"):
            method = decision["method"]  # the only choices are to keep the target or to cover it
        ranges = decision["ranges"]
        if "ranges" in new:
            # what the reviewer typed, fitted to frames; a boundary next to where the target appears or disappears means that moment
            ranges = timeline.snap([(float(a), float(b)) for a, b in new["ranges"]], planner.visible_ranges(understanding, decision["targetId"], decision["scope"]))
        shape = new.get("shape") or decision.get("shape")
        checked = Decision.model_validate({**decision, "method": method, "shape": shape, "ranges": ranges}).wire()
        parts = [
            f"처리 {METHOD_LABEL[decision['method']]}→{METHOD_LABEL[checked['method']]}" if checked["method"] != decision["method"] else "",
            f"형태 {SHAPE_LABEL.get(decision.get('shape'), '없음')}→{SHAPE_LABEL.get(checked.get('shape'), '없음')}" if checked.get("shape") != decision.get("shape") else "",
            "구간 수정" if [list(r) for r in checked["ranges"]] != [list(r) for r in decision["ranges"]] else "",
        ]
        parts = [p for p in parts if p]
        if parts:
            edits.append(f"검토 변경 {decision['id']} {decision['targetLabel']}: {', '.join(parts)}")
            checked.update(source="user", edited=True)
        decisions.append(checked)
    wire = {**plan, "version": plan["version"] + (1 if edits else 0), "decisions": decisions}
    if edits:
        patch(plan=wire)
        note("plan", "await_review", f"계획 v{wire['version']} · 사용자 수정 {len(edits)}건")
    return Command(update={"plan": wire, "edits": [*(state.get("edits") or []), *edits]}, goto="auditor")


def await_audit_confirm(state: CaseState, runtime: Ctx) -> Command[Literal["await_review", "await_audit_confirm", "render_original"]]:
    findings = state.get("findings") or []
    rounds = state.get("audit_rounds", 0)
    # going back to the review is offered only while rounds are left; the screen and the API read this flag
    can_return = rounds < int(runtime.context.services.param("auditor.max_rounds", 1))
    reply = interrupt({"payload": "audit", "summary": f"발견 {len(findings)}건", "canReturn": can_return}) or {}
    if reply.get("backToReview"):
        if can_return:
            return Command(update={"audit_rounds": rounds + 1}, goto="await_review")
        return Command(goto="await_audit_confirm")  # not offered: ask again rather than read it as "apply everything"
    resolutions = {r["findingId"]: r for r in reply.get("resolutions") or []}
    plan = state["plan"]
    decisions = [dict(d) for d in plan["decisions"]]
    resolved = []
    edits: list[str] = []
    for finding in findings:
        choice = resolutions.get(finding["id"], {"action": "apply"})
        if choice.get("action") == "reject":
            resolved.append({**finding, "status": "rejected", "rejectReason": choice.get("reason") or ""})
            edits.append(f"감사 {finding['id']} 위험 수용: {choice.get('reason') or '사유 없음'}")
            continue
        fix = (state.get("finding_fixes") or {}).get(finding["id"])
        if fix and fix.get("none"):  # rules m1: a required mask that cannot be applied. There is nothing to apply, so going on is taking the risk
            resolved.append({**finding, "status": "rejected", "rejectReason": "시스템이 적용할 수 있는 처리가 없어 확인하고 진행함"})
            edits.append(f"감사 {finding['id']} 확인: 적용할 수 있는 처리가 없음")
            continue
        if fix:
            _apply_fix(decisions, fix, finding)
        resolved.append({**finding, "status": "applied"})
    wire = {**plan, "version": plan["version"] + 1, "decisions": decisions}
    patch(plan=wire, findings=resolved)
    applied = sum(1 for f in resolved if f["status"] == "applied")
    note("plan", "await_audit_confirm", f"계획 v{wire['version']} · 감사 권고 적용 {applied} · 위험 수용 {len(resolved) - applied}")
    return Command(update={"plan": wire, "findings": resolved, "edits": [*(state.get("edits") or []), *edits]}, goto="render_original")


def _apply_fix(decisions: list[dict[str, Any]], fix: dict[str, Any], finding: dict[str, Any]) -> None:
    """Restore the redaction a requirement needs on one target. Under rules m1 a target and scope can have two
    decisions (required and recommended): the one that was made for this requirement is the one restored."""
    scope = fix["scope"]
    same = [d for d in decisions if d["targetId"] == fix["target"] and d["scope"] == scope]
    decision = next((d for d in same if fix["requirement"] in d["satisfies"]), same[0] if same else None)
    if decision is not None:
        if decision["method"] == "keep":
            decision.update(method="mosaic", ranges=[list(r) for r in fix["ranges"]])
        else:
            decision["ranges"] = [list(r) for r in merge_ranges([*[tuple(r) for r in decision["ranges"]], *fix["ranges"]])]
        decision["satisfies"] = sorted({*decision["satisfies"], fix["requirement"]})
        decision.update(source="auditor", edited=True)
        return
    decisions.append(
        Decision(id=f"D-{len(decisions) + 1}", target_id=fix["target"], target_label=finding["targetLabel"], scope=scope, method="mosaic", shape=planner.DEFAULT_SHAPE.get(scope), ranges=fix["ranges"], satisfies=[fix["requirement"]], rationale=finding["recommendation"], citations=finding["citations"], risk="high", source="auditor", edited=True).wire()
    )


def report_step(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    ctx, asset = runtime.context, _asset(state)
    elapsed = ctx.services.elapsed()
    cited = [c["id"] for a in state.get("analyses") or [] for c in a.get("citations") or []] + [c["id"] for r in state.get("requirements") or [] for c in r.get("citations") or []]
    dates = explain.corpus_dates(ctx.services, cited)  # the documents' dates as the corpus registry holds them (design 42 A8)
    try:
        sources = reporting.corpus_sources(ctx.services.store, cited)  # the cited passages and the documents' addresses
    except Exception:  # noqa: BLE001 - no corpus (a fixture workspace): the report goes without the passages
        sources = {}
    built = reporting.assemble(state=dict(state), elapsed_sec=elapsed, cost_usd=ctx.services.cost.spent, output=state["output"], verification=state["verification"], mission=is_mission(ctx.services.part("analyst.rules").candidate.id), has_audio=asset.meta.audio != "없음", dates=dates, sources=sources)
    wire = built.wire()
    _write(ctx.workdir / "report.json", wire)
    (ctx.workdir / "report.html").write_text(reporting.to_html(asset.meta.filename, wire, state["plan"], state.get("requirements") or []), encoding="utf-8")
    patch(report=wire)
    note("report", "report", f"초 단위 스크립트 {len(built.script)}행 · 인용 {len(built.citations)}건")
    return {"report": wire}
