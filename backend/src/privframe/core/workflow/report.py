"""The case report: a per-second script of what was done and why, the legal analysis issue by issue, plus the
record of questions, edits, audit and output verification (design FR-11). Tables and citations are assembled from
data, not written by a model.

How an authority is used (supports · contrary · distinguished) belongs to the analysis that cites it, not to the
document: one document can support one issue and be distinguished in another. So each issue lists its own
authorities with their use, and the merged citation list says, per document, where and how it was used.
"""
from __future__ import annotations

import html
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from privframe.core.contracts import (
    METHOD_LABEL,
    SCOPE_LABEL,
    SHAPE_LABEL,
    Contract,
    ScriptRow,
    VerificationRow,
)
from privframe.core.infra.util import now_iso
from privframe.core.video.api import timecode
from privframe.core.workflow import explain

KST = timezone(timedelta(hours=9))


class OutputInfo(Contract):
    filename: str
    size_bytes: int
    codec: str


class Report(Contract):
    finished_at: str
    elapsed_sec: float
    cost_usd: float
    output: OutputInfo
    verification: list[VerificationRow]
    script: list[ScriptRow]
    history: list[str]
    notices: list[str]
    citations: list[dict[str, Any]]
    issues: list[dict[str, Any]] = []  # a report stored before the issue sections has none
    # design 42 (none in a report stored before): the review guide's summary and what each id stands for, one
    # section per judgment card (first recommended → review → audit → final), the masks by necessity, what stays
    # identifying, the analyst's limits and the audit's advice
    guide: dict[str, Any] | None = None
    targets: list[dict[str, Any]] = []
    measures: dict[str, list[str]] | None = None
    residual: list[str] = []
    limits: list[dict[str, Any]] = []
    audit: list[dict[str, Any]] = []


ANSWER_LABEL: dict[str, str] = {"applies": "그렇다", "not_applies": "아니다", "uncertain": "정하지 못함"}
USE_LABEL: dict[str, str] = {"supports": "뒷받침", "contrary": "반대", "distinguished": "구별"}
# rules m1 (design 35): a mask is required or recommended, and what stays unresolved says its kind and what it is linked to
NECESSITY_LABEL: dict[str, str] = {"required": "법적으로 필요", "recommended": "권고"}
LIMIT_LABEL: dict[str, str] = {"uncertainty": "해소하지 못한 불확실성", "assumption": "판단에 사용한 가정", "other": "판단의 한계"}
RELATION = ("use", "note", "comparison")  # how an analysis uses a document, not what the document is


def treatment_of(decision: dict[str, Any]) -> str:
    if decision["method"] == "keep":
        return "유지"
    return f"{SCOPE_LABEL[decision['scope']]} {METHOD_LABEL[decision['method']]}"


def answer_label(question: dict[str, Any], unknown: str = "모름") -> Any:
    """The answer a question got, as the report words it: the option's label, what the user typed, or "모름"."""
    if question.get("answer") == "unknown":
        return unknown
    if question.get("answer") == "other" and question.get("answerText"):
        return f"기타: {question['answerText']}"
    return next((o["label"] for o in question.get("options") or [] if o["value"] == question.get("answer")), question.get("answer"))


def build_issues(analyses: list[dict[str, Any]], requirements: list[dict[str, Any]], plan: dict[str, Any], questions: list[dict[str, Any]], unresolved: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """One section per analysis: the legal question, its answer and reasoning, the answered facts it rests on, its
    authorities with their use, and the decisions that rest on it (a redaction through the requirements it
    satisfies, a keep through the analyses it names). An analysis no decision rests on is still a section: the
    report explains the case, not only the redactions."""
    derived = {r["id"]: r.get("derivedFrom") or [] for r in requirements}
    resting: dict[str, list[dict[str, str]]] = {}
    for decision in plan.get("decisions") or []:
        ids = [a for requirement in decision.get("satisfies") or [] for a in derived.get(requirement, [])]
        ids += decision.get("analysisIds") or ([decision["analysisId"]] if decision.get("analysisId") else [])
        for analysis_id in dict.fromkeys(ids):
            resting.setdefault(analysis_id, []).append({"decision": decision["id"], "target": decision["targetLabel"], "treatment": treatment_of(decision)})
    asked = {q["id"]: q for q in questions}
    names = {d["targetId"]: d["targetLabel"] for d in plan.get("decisions") or [] if d.get("targetId")}
    named = lambda text: explain.named(text, names) if text else text  # noqa: E731  (the user reads names, not ids)

    def fact(question_id: str) -> str | None:
        question = asked.get(question_id)
        if question is None or question.get("status") != "answered":
            return None
        return f"{question['prompt']} → {answer_label(question)}"

    def said(a: dict[str, Any]) -> dict[str, Any]:
        """Rules m1: the judgment in a sentence, and what stays unresolved about this analysis."""
        if a.get("conclusion") is None:
            return {}
        linked = [{"kind": u.get("kind"), "item": named(u.get("item") or ""), "why": named(u.get("assumption") or "")} for u in unresolved or [] if a["id"] in (u.get("aboutAnalyses") or [])]
        return {"conclusion": named(a["conclusion"]), "limits": linked}

    return [
        {
            "id": a["id"], "question": named(a["question"]), "answer": a.get("applicability"), "reasoning": named(a["reasoning"]),
            "facts": [f for f in (fact(q) for q in a.get("dependsOnQuestions") or []) if f],
            "citations": a.get("citations") or [], "decisions": resting.get(a["id"], []), **said(a),
        }
        for a in analyses
    ]  # fmt: skip


def build_script(plan: dict[str, Any], requirements: list[dict[str, Any]], segments: list[dict[str, Any]]) -> list[ScriptRow]:
    """One row per time range of every decision, ordered by time."""
    statements = {r["id"]: r["statement"] for r in requirements}

    def scene_at(t: float) -> str:
        # a range that starts exactly on a cut belongs to the scene that begins there
        segment = next((s for s in segments if s["start"] - 1e-6 <= t < s["end"] - 1e-6), segments[-1] if segments else None)
        return (segment["label"] or segment["id"]) if segment else ""

    first = {d["id"]: d for d in (plan.get("recommended") or {}).get("decisions") or []}
    rows: list[ScriptRow] = []
    for decision in plan["decisions"]:
        basis = " / ".join(statements[r] for r in decision["satisfies"] if r in statements) or decision["rationale"]
        if decision["method"] == "keep":
            treatment, basis = "유지", decision["rationale"]
        else:
            treatment = f"{SCOPE_LABEL[decision['scope']]} {METHOD_LABEL[decision['method']]} · {SHAPE_LABEL[decision['shape']]}"
            if decision.get("necessity"):
                treatment += f" · {NECESSITY_LABEL[decision['necessity']]}"
        before = first.get(decision["id"])
        if before is not None and before["method"] != decision["method"]:
            # the reason written for the first recommendation, and that the review or the audit changed it
            basis = f"최초 권고 {treatment_line(before)}에서 바꿈. 최초 권고의 이유: {basis}"
        for start, end in decision["ranges"]:
            rows.append(ScriptRow(start=round(start, 2), end=round(end, 2), scene=scene_at(start), target=decision["targetLabel"], treatment=treatment, basis=basis))
    return sorted(rows, key=lambda r: (r.start, r.target))


def build_history(questions: list[dict[str, Any]], identity: dict[str, Any] | None, edits: list[str], findings: list[dict[str, Any]], *, mission: bool = False) -> list[str]:
    """`mission` (rules m1): nothing is assumed for a fact the user did not know or did not answer, so the record
    does not say a conservative assumption was applied; it says what the answer was."""
    history: list[str] = []
    if identity and identity.get("status") == "answered":
        label = next((o["label"] for o in identity["options"] if o["value"] == identity.get("answer")), identity.get("answer"))
        history.append(f"대상 확인: {identity['prompt']} → {label}")
    for question in questions:
        if question["status"] == "removed":
            continue
        if question["status"] == "answered" and mission:
            history.append(f"{question['id']} {question['prompt']} → {answer_label(question)}")
        elif question["status"] == "answered":
            # the same label as under rules m1, so an answer the user typed (rules r2o: "other") is recorded as typed
            history.append(f"{question['id']} {question['prompt']} → {answer_label(question, '모름 (보수적 가정 적용)')}")
        else:
            history.append(f"{question['id']} {question['prompt']} → " + ("미답" if mission else "미답 (보수적 가정 적용)"))
    # the audit's own line below says the same as the edit the confirmation wrote, with the finding's title: once is enough
    audited = tuple(f"감사 {f['id']} " for f in findings if f["status"] in ("applied", "rejected"))
    history.extend(e for e in edits if not (audited and e.startswith(audited)))
    for finding in findings:
        if finding["status"] == "applied":
            history.append(f"감사 {finding['id']} 적용: {finding['title']}")
        elif finding["status"] == "rejected":
            history.append(f"감사 {finding['id']} 위험 수용: {finding['title']} (사유: {finding.get('rejectReason') or '없음'})")
    return history


def build_notices(unresolved: list[dict[str, Any]], questions: list[dict[str, Any]], plan: dict[str, Any], has_audio: bool, *, requirements: list[dict[str, Any]] | None = None, mission: bool = False, guided: bool = False) -> list[str]:
    deferred = [q["id"] for q in questions if q["status"] == "deferred"]
    if mission:  # rules m1: what stays unresolved by its kind, and a mask that could not be applied with whether it was required
        necessity = {r["id"]: r.get("necessity") for r in requirements or []}
        notices = [f"{LIMIT_LABEL.get(str(u.get('kind')), '판단의 한계')}: {u['item']} (이유: {u['assumption']})" for u in unresolved]
        notices += [f"적용하지 못한 처리({NECESSITY_LABEL.get(str(necessity.get(u['requirementId'])), '모자이크')}) {u['requirementId']}: {u['reason']} 출력 영상에는 이 처리가 없습니다." for u in plan.get("unsatisfied", [])]
        if deferred:
            notices.append(f"답하지 않은 질문({', '.join(deferred)})은 확인되지 않은 사실로 분석에 전달했습니다.")
    else:
        notices = [f"확인하지 못한 사항: {u['item']} → {u['assumption']}" for u in unresolved]
        notices += [f"요건 {u['requirementId']}을(를) 충족하지 못했습니다: {u['reason']}" for u in plan.get("unsatisfied", [])]
        if deferred:
            notices.append(f"답하지 않은 질문({', '.join(deferred)})은 보수적 가정으로 처리했습니다.")
    if has_audio:
        notices.append("음성은 처리하지 않았습니다. 대화에 이름이나 장소가 들릴 수 있습니다.")
    notices.append(disclaimer(guided))
    return notices


def disclaimer(guided: bool) -> str:
    """The last notice. Its first sentence and its place are fixed (design 42 §6 A12)."""
    written = "설명 글은 AI가 분석 결과를 바탕으로 작성했으며" if guided else "법적 분석은 AI가 작성했으며"
    return (
        f"이 보고서는 법률 자문이 아닙니다. 근거는 수집한 법령 · 판례 등 원문(수집 기준일 {explain.COLLECTED_ON})에 한정됩니다. "
        f"{written}, AI가 근거를 검색해 제시했다는 사실만으로 그 해석의 정확성이나 이 영상의 적법성이 보장되지 않습니다. 최종 판단과 책임은 게시하는 사람에게 있습니다."
    )


def collect_citations(plan: dict[str, Any], requirements: list[dict[str, Any]], analyses: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every document cited, once, with `uses`: which analysis used it and how. The first copy of a document used
    to stand for all of them, so a document one analysis distinguished could read as support. A document only a
    requirement or a decision cites (none of the analyses) says that source instead."""
    found: dict[str, dict[str, Any]] = {}

    def add(citation: dict[str, Any], by: str, *, analysis: bool) -> None:
        if not analysis and citation["id"] in found:
            return  # a requirement's citation is its analyses' support, already listed
        entry = found.setdefault(citation["id"], {**{k: v for k, v in citation.items() if k not in RELATION}, "uses": []})
        use = {"by": by, "use": citation.get("use") or "supports", **({"note": citation["note"]} if citation.get("note") else {})}
        if use not in entry["uses"]:
            entry["uses"].append(use)

    for analysis in analyses:
        for citation in analysis.get("citations", []):
            add(citation, analysis["id"], analysis=True)
    for source in (*requirements, *plan["decisions"]):
        for citation in source.get("citations", []):
            add(citation, source["id"], analysis=False)
    return sorted(found.values(), key=lambda c: (c["authority"], c["label"]))


def guide_of(state: dict[str, Any]) -> dict[str, Any] | None:
    """The review guide when it was written from the analysis the case ended with; None without one, or when the
    analysis changed after it (a re-analysis writes the guide again, so this should not happen)."""
    guide = (state.get("plan") or {}).get("guide")
    if not guide or (guide.get("basis") or {}).get("analysisHash") != explain.analysis_hash(state):
        return None
    return guide


def treatment_line(decision: dict[str, Any], *, necessity: bool = True) -> str:
    if decision["method"] == "keep":
        return "유지"
    line = f"{SCOPE_LABEL[decision['scope']]} {METHOD_LABEL[decision['method']]} · {explain.ranges_text(decision.get('ranges') or [])}"
    return line + (f" · {explain.NECESSITY[decision['necessity']]}" if necessity and decision.get("necessity") in explain.NECESSITY else "")


def decision_row(final: dict[str, Any], before: dict[str, Any] | None, edits: list[str], findings: list[dict[str, Any]]) -> dict[str, Any]:
    """One decision from first recommended to final: what changed, and by whom (the review, the audit)."""
    changes: list[str] = []
    if before is not None:
        if before["method"] != final["method"]:
            changes.append(f"처리 {METHOD_LABEL[before['method']]} → {METHOD_LABEL[final['method']]}")
        if final["method"] != "keep" and [list(r) for r in before.get("ranges") or []] != [list(r) for r in final.get("ranges") or []]:
            changes.append(f"구간 {explain.ranges_text(before.get('ranges') or [])} → {explain.ranges_text(final.get('ranges') or [])}")
        if final["method"] != "keep" and before.get("shape") != final.get("shape"):
            changes.append(f"형태 {SHAPE_LABEL.get(before.get('shape'), '없음')} → {SHAPE_LABEL.get(final.get('shape'), '없음')}")
    by = [who for who, hit in (("사용자 검토", any(e.startswith(f"검토 변경 {final['id']} ") for e in edits)), ("감사", final.get("source") == "auditor")) if hit]
    audit = [
        f"감사 {f['id']} " + ("적용" if f["status"] == "applied" else "위험 수용") + f": {f['title']}" + (f" (사유: {f['rejectReason']})" if f["status"] == "rejected" and f.get("rejectReason") else "")
        for f in findings if f.get("targetId") == final["targetId"] and f.get("status") in ("applied", "rejected")
    ]  # fmt: skip
    return {
        "decision": final["id"], "target": final["targetLabel"], "scope": SCOPE_LABEL.get(final["scope"], final["scope"]),
        "recommended": treatment_line(before) if before is not None else None, "final": treatment_line(final, necessity=False),
        "necessity": final.get("necessity"), "changes": changes, "by": by, "audit": audit, "added": before is None and final.get("source") == "auditor",
    }  # fmt: skip


def build_targets(state: dict[str, Any], guide: dict[str, Any] | None) -> list[dict[str, Any]]:
    """One section per judgment card: the review guide's text when there is one, and every decision from first
    recommended to final. Without a guide the cards are made from the final plan the same way."""
    plan = state["plan"]
    material = explain.Material(state)
    before = {d["id"]: d for d in (plan.get("recommended") or {}).get("decisions") or []}
    edits, findings = state.get("edits") or [], state.get("findings") or []
    finals = plan.get("decisions") or []
    if guide is not None:
        cards = [{"id": c["id"], "kind": c["kind"], "targets": [t["id"] for t in c["targets"]], "labels": [t["label"] for t in c["targets"]], "sections": c["sections"], "status": c["status"], "evidence": c.get("evidence") or [], "cues": c.get("cues") or [], "analyses": c.get("analysisIds") or []} for c in guide["cards"]]
    else:
        cards = [
            {"id": c["id"], "kind": c["kind"], "targets": [t["id"] for t in c["bundle"]["targets"]], "labels": [t["label"] for t in c["bundle"]["targets"]], "sections": None, "status": None,
             "evidence": list(dict.fromkeys(x["ref"] for a in c["bundle"]["analyses"] for x in a["authorities"])), "cues": list(dict.fromkeys(cue for d in c["bundle"]["decisions"] for cue in d["cues"])), "analyses": [a["id"] for a in c["bundle"]["analyses"]]}
            for c in material.cards()
        ]  # fmt: skip
    placed = {t for c in cards for t in c["targets"]}
    extra = [d for d in finals if d["targetId"] not in placed]
    if extra:  # a target only the audit added a decision for
        cards.append({"id": f"G-{len(cards) + 1}", "kind": "added", "targets": list(dict.fromkeys(d["targetId"] for d in extra)), "labels": list(dict.fromkeys(d["targetLabel"] for d in extra)), "sections": None, "status": None, "evidence": [], "cues": [], "analyses": []})
    out = []
    for card in cards:
        mine = [d for d in finals if d["targetId"] in card["targets"]]
        facts = [
            {"id": q["id"], "text": f"{q['prompt']} → {explain.answer_text(q)}", "relied": any(q["id"] in (material.analyses.get(a) or {}).get("dependsOnQuestions", []) for a in card["analyses"]), "about": [material.names().get(t, t) for t in q.get("targets") or []]}
            for q in material.questions.values() if set(q.get("targets") or []) & set(card["targets"]) or not q.get("targets")
        ]  # fmt: skip
        out.append({
            **{k: card[k] for k in ("id", "kind", "labels", "sections", "status", "evidence", "cues", "analyses")},
            "rows": [decision_row(d, before.get(d["id"]), edits, findings) for d in mine],
            "reasons": list(dict.fromkeys(material.reason_of(d) for d in mine if material.reason_of(d))),
            "facts": facts,
        })  # fmt: skip
    return out


def build_measures(plan: dict[str, Any], edits: list[str] | None = None) -> dict[str, list[str]] | None:
    """The masks the analysis judged legally required and those it recommended (rules m1), as first recommended
    when the plan keeps that (design 42), each with what became of it in the review or the audit; None when the plan
    does not say (the other rules). A mask recommended and then taken off stays on the list, said so."""
    final = {d["id"]: d for d in plan.get("decisions") or []}
    first = (plan.get("recommended") or {}).get("decisions")
    masks = [d for d in (first if first is not None else final.values()) if d["method"] != "keep"]
    if not any(d.get("necessity") for d in masks):
        return None

    def line(d: dict[str, Any]) -> str:
        text = f"{d['targetLabel']} {treatment_line(d, necessity=False)}"
        now = final.get(d["id"])
        if now is None or treatment_line(now, necessity=False) == treatment_line(d, necessity=False):
            return text
        by = "사용자 검토" if any(e.startswith(f"검토 변경 {d['id']} ") for e in edits or []) else "감사" if now.get("source") == "auditor" else "검토 · 감사"
        return text + f" — {by}에서 바꿈, 최종: {treatment_line(now, necessity=False)}"

    return {"required": [line(d) for d in masks if d.get("necessity") == "required"], "recommended": [line(d) for d in masks if d.get("necessity") == "recommended"]}


def build_residual(targets: list[dict[str, Any]], verification: list[dict[str, Any]]) -> list[str]:
    """What may still identify someone: the cues the analyst weighed per card, and the output checks not run."""
    lines = [f"{', '.join(t['labels'])}: 분석가가 고려한 식별 가능 단서 — {', '.join(t['cues'])}" for t in targets if t["cues"]]
    if any(v.get("output") == "실시 안 함 (이 설정에서 끔)" for v in verification):
        lines.append("모자이크한 대상의 노출 검사(출력 전체 프레임)는 이 설정에서 실시하지 않았습니다. 추적 · 그룹 오류로 계획 밖 자리에 보이는 대상은 확인하지 않았습니다.")
    return lines


def build_limits(state: dict[str, Any]) -> list[dict[str, Any]]:
    names = {t["id"]: t["label"] for t in state.get("targets") or []}
    return [
        {"id": f"L{i + 1}", "kind": LIMIT_LABEL.get(str(u.get("kind")), "판단의 한계"), "item": explain.named(u.get("item") or "", names), "why": explain.named(u.get("assumption") or "", names), "about": [names.get(t, t) for t in u.get("aboutTargets") or []], "analyses": u.get("aboutAnalyses") or []}
        for i, u in enumerate(state.get("unresolved") or [])
    ]  # fmt: skip


def build_audit(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    status = {"applied": "적용", "rejected": "위험 수용"}
    return [{"id": f["id"], "title": f["title"], "target": f.get("targetLabel") or "", "recommendation": f.get("recommendation") or "", "status": status.get(f.get("status") or "", "확인 전"), **({"reason": f["rejectReason"]} if f.get("rejectReason") else {})} for f in findings]


def assemble(*, state: dict[str, Any], elapsed_sec: float, cost_usd: float, output: dict[str, Any], verification: list[dict[str, Any]], has_audio: bool, mission: bool = False, dates: dict[str, dict[str, str]] | None = None) -> Report:
    plan = state["plan"]
    requirements = state.get("requirements") or []
    guide = guide_of(state)
    targets = build_targets(state, guide)
    material = explain.Material(state)
    numbers = material.evidence  # the E-numbers the guide cites by
    names = material.names()  # a guide written before its labels were named still reaches the user by names
    citations = [{**c, "ref": numbers.get(c["id"]), **({"dates": explain.date_text((dates or {}).get(explain.doc_of(c["id"])) or {})} if explain.date_text((dates or {}).get(explain.doc_of(c["id"])) or {}) else {})} for c in collect_citations(plan, requirements, state.get("analyses") or [])]
    return Report(
        finished_at=now_iso(),
        elapsed_sec=round(elapsed_sec, 1),
        cost_usd=round(cost_usd, 5),
        output=OutputInfo(filename=output["filename"], size_bytes=output["sizeBytes"], codec=output["codec"]),
        verification=[VerificationRow.model_validate(v) for v in verification],
        script=build_script(plan, requirements, state.get("segments") or []),
        history=build_history(state.get("questions") or [], state.get("identity"), state.get("edits") or [], state.get("findings") or [], mission=mission),
        notices=[explain.named(n, names) for n in build_notices(state.get("unresolved") or [], state.get("questions") or [], plan, has_audio, requirements=requirements, mission=mission, guided=guide is not None)],
        citations=citations,
        issues=build_issues(state.get("analyses") or [], requirements, plan, state.get("questions") or [], state.get("unresolved") or []),
        guide={**{k: guide[k] for k in ("summary", "first", "empty", "basis", "counts", "collectedOn") if k in guide}, "refs": {ref: {**v, "label": explain.named(str(v.get("label") or ""), names)} for ref, v in (guide.get("refs") or {}).items()}} if guide is not None else None,
        targets=targets,
        measures=build_measures(plan, state.get("edits") or []),
        residual=build_residual(targets, verification),
        limits=build_limits(state),
        audit=build_audit(state.get("findings") or []),
    )


REF_ID = re.compile(r"^([A-Z]+-?)(\d+)$")


def ref_runs(ids: list[str]) -> list[list[str]]:
    """The ids of one sentence as marks: three or more consecutive ids of one kind (D-3, D-4, D-5 …) read as one range."""
    order: dict[str, int] = {}
    parsed = []
    for id_ in ids:
        m = REF_ID.match(id_)
        kind = m.group(1) if m else id_
        order.setdefault(kind, len(order))
        parsed.append((id_, kind, int(m.group(2)) if m else None))
    parsed.sort(key=lambda r: (order[r[1]], r[2] if r[2] is not None else 0))
    runs: list[list[tuple[str, str, int | None]]] = []
    for ref in parsed:
        last = runs[-1][-1] if runs else None
        if last and last[1] == ref[1] and ref[2] is not None and last[2] is not None and ref[2] == last[2] + 1:
            runs[-1].append(ref)
        else:
            runs.append([ref])
    out: list[list[str]] = []
    for run in runs:
        out.extend([[r[0] for r in run]] if len(run) >= 3 else [[r[0]] for r in run])
    return out


def local_time(value: str) -> str:
    """An ISO time as the user reads it: Korean time to the minute; the stored text when it does not parse."""
    try:
        moment = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return value
    if moment.tzinfo is None:
        return moment.strftime("%Y-%m-%d %H:%M")
    return moment.astimezone(KST).strftime("%Y-%m-%d %H:%M") + " (한국 시간)"


def at_a_glance(report: dict[str, Any]) -> str:
    """The final treatments, what the review changed and what the audit raised, in one line."""
    rows = [row for target in report.get("targets") or [] for row in target["rows"]]
    if not rows:
        return ""
    masked = [row for row in rows if row["final"] != "유지"]
    required = sum(1 for row in masked if row.get("necessity") == "required")
    recommended = sum(1 for row in masked if row.get("necessity") == "recommended")
    split = f"(법적으로 필요 {required} · 권고 {recommended})" if required or recommended else ""
    parts = [f"최종 처리: 모자이크 {len(masked)}건{split}", f"유지 {len(rows) - len(masked)}건"]
    edited = sum(1 for row in rows if "사용자 검토" in row["by"])
    parts.append(f"검토에서 바꾼 결정 {edited}건" if edited else "검토에서 바꾼 결정 없음")
    audit = report.get("audit") or []
    if audit:
        applied = sum(1 for a in audit if a["status"] == "적용")
        parts.append(f"감사 권고 {len(audit)}건(적용 {applied} · 위험 수용 {len(audit) - applied})")
    return " · ".join(parts)


SECTION_TITLES = {"why": "판단 이유", "exceptions": "반대 · 예외 사정", "residual": "남는 식별 위험", "ifChanged": "변경 영향", "check": "확인 사항", "alternatives": "다른 해석"}
STYLE = """
:root{--ink:#121619;--ink2:#39424a;--muted:#5d6770;--line:#e0e5e8;--line2:#c9d1d7;--surface:#fff;--surface2:#f7f8f9;--accent:#0b5e74;--accent-soft:#e1eef2;
--req:#1e3a62;--req-soft:#e2e9f4;--rec:#59408a;--rec-soft:#eee9f7;--keep:#146b45;--keep-soft:#e2f2e9;--mosaic:#1f62b8;--warn:#8f5a00;--warn-soft:#fcf0d6}
*{box-sizing:border-box}
body{font-family:"Pretendard Variable",Pretendard,-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Noto Sans KR",sans-serif;max-width:880px;margin:40px auto;padding:0 20px;line-height:1.65;color:var(--ink);font-size:15px;counter-reset:sec}
header{border-bottom:2px solid var(--ink);padding-bottom:14px;margin-bottom:8px}
h1{font-size:24px;margin:0 0 6px;letter-spacing:-.01em}
.meta{color:var(--muted);font-size:13px;margin:0}
.overview{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:6px 20px;margin:10px 0 0}
.overview dt{margin:0;font-size:12px}
.overview dd{margin:0;font-size:14px}
.glance{font-weight:600;margin:0 0 8px;padding-bottom:8px;border-bottom:1px solid var(--line)}
h2{counter-increment:sec;font-size:18px;margin:40px 0 12px;padding-bottom:6px;border-bottom:1px solid var(--line)}
h2::before{content:counter(sec) ". ";color:var(--accent)}
h3{font-size:16px;margin:0}
h4{font-size:13px;color:var(--muted);font-weight:600;margin:16px 0 4px;letter-spacing:.02em}
p{margin:6px 0}
ul{margin:4px 0 8px;padding-left:20px}
li{margin:3px 0}
table{border-collapse:collapse;width:100%;margin:8px 0 16px;font-size:13.5px}
th,td{border-bottom:1px solid var(--line);padding:7px 8px;text-align:left;vertical-align:top;word-break:keep-all;overflow-wrap:break-word}
table.ids td:first-child{white-space:nowrap}
th{color:var(--muted);font-weight:600;font-size:12.5px;border-bottom:1px solid var(--line2)}
.summary{background:var(--surface2);border:1px solid var(--line);border-radius:10px;padding:14px 18px}
.first{border:1px solid var(--line);background:var(--warn-soft);padding:10px 14px;border-radius:8px;margin-top:12px}
.first h4{margin-top:0;color:var(--warn)}
.card{border:1px solid var(--line);border-radius:10px;padding:16px 18px;margin:14px 0;break-inside:avoid}
.card-head{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-bottom:6px}
.card table{table-layout:fixed}
.card th:nth-child(1){width:52px}.card th:nth-child(2){width:16%}.card th:nth-child(3){width:24%}.card th:nth-child(4){width:18%}.card th:nth-child(5){width:16%}
.card td:first-child{white-space:nowrap}
.badge{display:inline-block;font-size:12px;font-weight:600;padding:1px 8px;border-radius:999px;white-space:nowrap}
.req{color:var(--req);background:var(--req-soft)}
.rec{color:var(--rec);background:var(--rec-soft)}
.keep{color:var(--keep);background:var(--keep-soft)}
.mosaic{color:var(--mosaic);background:var(--accent-soft)}
.note{color:var(--muted);font-size:12.5px}
.changed{color:var(--warn);font-weight:600}
.empty{color:var(--muted)}
sup.ref{font-size:10.5px;margin-left:2px}
sup.ref a{color:var(--accent);text-decoration:none;white-space:nowrap}
.limit-kind{font-weight:600}
dl{margin:0}
dt{font-size:13px;color:var(--muted);font-weight:600;margin-top:12px}
dd{margin:2px 0 0}
.disclaimer{border-top:2px solid var(--ink);margin-top:40px;padding-top:12px;font-size:13.5px}
@media print{body{margin:0;max-width:none}a{color:inherit}.card,.summary,.first{break-inside:avoid}h2{break-after:avoid}}
"""


def to_html(title: str, report: dict[str, Any], plan: dict[str, Any], requirements: list[dict[str, Any]]) -> str:
    """A self-contained HTML rendering of the report for reading and printing: summary, one section per judgment
    card, the legal analysis issue by issue, the masks by necessity, what stays identifying, the limits, the
    script, the output checks, the record, the citations and the notices. A report stored before some sections
    renders without them."""
    e = html.escape

    def table(headers: list[str], rows: list[list[str]], *, raw: bool = False, ids: bool = False) -> str:
        head = "".join(f"<th>{e(h)}</th>" for h in headers)
        body = "".join("<tr>" + "".join(f"<td>{c if raw else e(str(c))}</td>" for c in row) + "</tr>" for row in rows)
        return f"<table{' class="ids"' if ids else ''}><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"

    def items(values: list[str], *, raw: bool = False) -> str:
        return "<ul>" + "".join(f"<li>{v if raw else e(v)}</li>" for v in values) + "</ul>" if values else "<p class=\"empty\">없음</p>"

    verdict = {"pass": "통과", "warn": "경고", "fail": "실패", "info": "참고"}
    authority = {1: "규범", 2: "해석", 3: "참고"}
    guide = report.get("guide") or {}
    refs_known = guide.get("refs") or {}

    def anchor(ref: str) -> str:
        if ref.startswith("E"):
            return f"ref-{ref}"
        return ref

    def refs(values: list[str]) -> str:
        shown = ref_runs([r for r in values if r])
        if not shown:
            return ""

        def mark(run: list[str]) -> str:
            title = ", ".join(str((refs_known.get(r) or {}).get("label") or r) for r in run)
            label = run[0] if len(run) == 1 else f"{run[0]}–{run[-1]}"
            return f"<a href=\"#{e(anchor(run[0]))}\" title=\"{e(title)}\">{e(label)}</a>"

        return "<sup class=\"ref\">" + ", ".join(mark(run) for run in shown) + "</sup>"

    def lines(values: list[dict[str, Any]]) -> str:
        return "".join(f"<p>{e(v['text'])}{refs(v.get('refs') or [])}</p>" for v in values)

    def remark(citation: dict[str, Any]) -> str:
        parts = [citation.get("note") or ""]
        comparison = citation.get("comparison") or {}
        if comparison.get("same"):
            parts.append(f"같은 점: {comparison['same']}")
        if comparison.get("different"):
            parts.append(f"다른 점: {comparison['different']}")
        return " · ".join(p for p in parts if p)

    def issue(section: dict[str, Any]) -> str:
        decisions = [f"{d['target']}: {d['treatment']}" for d in section.get("decisions") or []]
        return "".join([
            f"<h3 id=\"{e(section['id'])}\">{e(section['id'])} {e(section['question'])}</h3>",
            # rules m1: the judgment is a sentence, and what stays unresolved about it is listed under it
            f"<p><strong>판단: {e(section['conclusion'])}</strong></p>" if section.get("conclusion") is not None else f"<p><strong>답: {e(ANSWER_LABEL.get(section['answer'], section['answer']))}</strong></p>",
            f"<p>{e(section['reasoning'])}</p>",
            *([f"<h4>남은 한계</h4>{items([LIMIT_LABEL.get(str(x.get('kind')), '판단의 한계') + ': ' + x['item'] + ' (이유: ' + x['why'] + ')' for x in section['limits']])}"] if section.get("limits") else []),
            *([f"<h4>기댄 사실</h4>{items(section['facts'])}"] if section.get("facts") else []),
            table(["등급", "출처", "쓰임", "메모"], [[authority[c["authority"]], c["label"], USE_LABEL.get(c.get("use") or "supports", c.get("use") or ""), remark(c)] for c in section.get("citations") or []]) if section.get("citations") else "<p class=\"empty\">근거 없음</p>",
            f"<p class=\"note\">이 판단에 기댄 결정: {e(', '.join(decisions))}</p>" if decisions else "<p class=\"note\">이 판단에 직접 기댄 결정은 없습니다(사안의 설명).</p>",
        ])  # fmt: skip

    def uses(citation: dict[str, Any]) -> str:
        return " · ".join(f"{u['by']} {USE_LABEL.get(u['use'], u['use'])}" for u in citation.get("uses") or [])

    def badges(card: dict[str, Any]) -> str:
        # the necessity of what is masked in the end; a mask the review took off shows its necessity in the table only
        kinds = {r.get("necessity") for r in card["rows"] if r["final"] != "유지"}
        out = [f"<span class=\"badge req\">{NECESSITY_LABEL['required']}</span>" if "required" in kinds else "", "<span class=\"badge rec\">권고</span>" if "recommended" in kinds else ""]
        if all(r["final"] == "유지" for r in card["rows"]):
            out.append("<span class=\"badge keep\">유지</span>")
        elif not kinds - {None}:
            out.append("<span class=\"badge mosaic\">모자이크</span>")
        return "".join(out)

    def card_html(card: dict[str, Any]) -> str:
        rows = [
            [f"<span id=\"{e(r['decision'])}\">{e(r['decision'])}</span>", e(r["target"]) + (f" · {e(r['scope'])}" if r.get("scope") and not (r["final"] == "유지" and (r["recommended"] or "유지") == "유지") else ""), e(r["recommended"] or ("감사에서 추가" if r["added"] else "기록 없음")), e(r["final"]),
             ("<span class=\"changed\">" + e(" · ".join(r["changes"])) + "</span>" + (f"<br><span class=\"note\">{e(', '.join(r['by']))}</span>" if r["by"] else "")) if r["changes"] or r["by"] else "<span class=\"note\">변경 없음</span>",
             "<br>".join(e(a) for a in r["audit"]) or "<span class=\"note\">—</span>"]
            for r in card["rows"]
        ]  # fmt: skip
        parts = [f"<section class=\"card\" id=\"{e(card['id'])}\"><div class=\"card-head\"><h3>{e(', '.join(card['labels']))}</h3>{badges(card)}</div>"]
        parts.append(table(["ID", "대상", "최초 권고", "최종", "변경", "감사"], rows, raw=True))
        sections = card.get("sections")
        if sections:
            empty = guide.get("empty") or {}
            body = []
            for name, label in SECTION_TITLES.items():
                values = sections.get(name) or []
                if values:
                    body.append(f"<dt>{e(label)}</dt><dd>{lines(values)}</dd>")
                elif empty.get(name):
                    body.append(f"<dt>{e(label)}</dt><dd><p class=\"empty\">{e(empty[name])}</p></dd>")
            parts.append("<dl>" + "".join(body) + "</dl>")
            parts.append("<p class=\"note\">" + ("위 설명은 AI가 분석 결과를 바탕으로 작성했습니다." if card.get("status") != "rule" else "AI 설명이 검사를 통과하지 못해 분석가의 글을 그대로 옮겼습니다.") + "</p>")
        elif card.get("reasons"):
            parts.append("<dl><dt>처리 판단의 이유</dt><dd>" + "".join(f"<p>{e(x)}</p>" for x in card["reasons"]) + "</dd></dl>")
        if card.get("facts"):
            parts.append("<h4>확인된 사실관계</h4>" + items([f"<span id=\"{e(f['id'])}-{e(card['id'])}\"></span>" + e(f["text"]) + (" <span class=\"note\">(분석이 판단에 사용함)</span>" if f["relied"] else "") + (f" <span class=\"note\">· {e(', '.join(f['about']))}</span>" if f["about"] else " <span class=\"note\">· 사안 전체</span>") for f in card["facts"]], raw=True))
        if card.get("evidence"):
            parts.append("<h4>근거</h4>" + items([f"<a href=\"#ref-{e(r)}\">{e(r)}</a> {e(str((refs_known.get(r) or {}).get('label') or cited.get(r, '')))}" for r in card["evidence"]], raw=True))
        parts.append("</section>")
        return "".join(parts)

    cited = {c.get("ref"): c["label"] for c in report.get("citations") or [] if c.get("ref")}
    summary = guide.get("summary") or {}
    measures = report.get("measures")
    overview = [
        ("영상", e(title)),
        ("완료", e(local_time(report["finishedAt"]))),
        ("처리 시간 · 비용", f"{report['elapsedSec']}초 · ${report['costUsd']:.3f}"),
        ("출력 파일", f"{e(report['output']['filename'])} <span class=\"note\">{e(report['output']['codec'])}</span>"),
        *([("설명 작성", e(str((guide.get("basis") or {}).get("model") or "")) + " <span class=\"note\">분석 결과를 바탕으로 AI가 작성</span>")] if guide else []),
        ("근거 수집 기준일", e(explain.COLLECTED_ON)),
    ]
    sections = [
        f"<header><h1>{e(title)} — 비식별화 보고서</h1>",
        "<dl class=\"overview\">" + "".join(f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in overview) + "</dl></header>",
    ]
    if summary.get("lines") or guide.get("first"):
        glance = at_a_glance(report)
        sections += ["<h2>요약</h2>", "<div class=\"summary\">" + (f"<p class=\"glance\">{e(glance)}</p>" if glance else "") + lines(summary.get("lines") or []) + "</div>"]
        if guide:
            sections.append("<p class=\"note\">문장 끝의 작은 번호는 그 문장이 기댄 자료입니다: A 쟁점별 법적 분석 · D 처리 판단 · E 법적 근거(인용 절로 이동) · L 판단의 한계 · Q 사용자 답변.</p>")
        if guide.get("first"):
            sections.append("<div class=\"first\"><h4>우선 확인 사항</h4>" + items([e(x["text"]) + refs(x.get("refs") or []) for x in guide["first"]], raw=True) + "</div>")
    if report.get("targets"):
        sections += ["<h2>대상별 판단</h2>", *(card_html(c) for c in report["targets"])]
    # with a model-written guide the analyst's own record follows the conclusions: a source, not a second reading
    issue_sections = ["<h2>쟁점별 분석</h2>", *(["<p class=\"note\">위 대상별 판단의 설명이 기댄 분석가의 기록을 고치지 않고 싣습니다. 처리를 바꾸지 않는 질문도 함께 적었습니다.</p>"] if guide else []), *(issue(s) for s in report.get("issues") or [])]
    if report.get("issues") and not guide:
        sections += issue_sections
    if measures is not None:
        sections += ["<h2>법적으로 필요한 처리 · 권고하는 처리</h2>", f"<h4>{NECESSITY_LABEL['required']}</h4>", items(measures.get("required") or []), "<h4>권고하는 처리</h4>", items(measures.get("recommended") or [])]
    if report.get("residual"):
        sections += ["<h2>남는 식별 위험</h2>", items(report["residual"])]
    if report.get("limits"):
        sections += ["<h2>해소하지 못한 불확실성 · 판단에 사용한 가정 · 판단의 한계</h2>", items([f"<span id=\"{e(x['id'])}\" class=\"limit-kind\">{e(x['kind'])}</span>: {e(x['item'])} <span class=\"note\">(이유: {e(x['why'] or '기록하지 않음')}" + (f" · 대상 {e(', '.join(x['about']))}" if x["about"] else "") + ")</span>" for x in report["limits"]], raw=True)]
    if report.get("audit"):
        sections += ["<h2>감사 권고</h2>", table(["ID", "대상", "발견", "권고", "처리"], [[a["id"], a["target"], a["title"], a["recommendation"], a["status"] + (f" (사유: {a['reason']})" if a.get("reason") else "")] for a in report["audit"]], ids=True)]
    if report.get("issues") and guide:
        sections += issue_sections
    sections += [
        "<h2>초 단위 스크립트</h2>",
        table(["구간", "장면", "대상", "처리", "근거"], [[f"{timecode(r['start'])}–{timecode(r['end'])}", r["scene"], r["target"], r["treatment"], r["basis"]] for r in report["script"]]),
        "<h2>출력 검증</h2>",
        table(["검사", "원본", "출력", "결과", "비고"], [[v["check"], v["original"], v["output"], verdict[v["verdict"]], v.get("note") or ""] for v in report["verification"]]),
        "<h2>질문 · 수정 · 감사 기록</h2>",
        items(report["history"]),
        "<h2>인용</h2>",
        f"<p class=\"note\">수집 기준일 {e(explain.COLLECTED_ON)}. 날짜는 수집한 원문의 시행 · 공포 · 선고 · 발행일입니다.</p>",
        table(["번호", "등급", "종류", "출처", "날짜", "쓰인 곳"], [[f"<span id=\"ref-{e(c['ref'])}\">{e(c['ref'])}</span>" if c.get("ref") else "", e(authority[c["authority"]]), e(c["kind"]), e(c["label"]), e(c.get("dates") or "기록 없음"), e(uses(c))] for c in report["citations"]], raw=True),
        "<h2>고지</h2>",
        items(report["notices"][:-1]) if len(report["notices"]) > 1 else "",
        f"<p class=\"disclaimer\">{e(report['notices'][-1])}</p>" if report["notices"] else "",
    ]
    return f"<!doctype html><html lang=\"ko\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"><title>{e(title)} 보고서</title><style>{STYLE}</style></head><body>{''.join(sections)}</body></html>"
