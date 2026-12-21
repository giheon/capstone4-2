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


EXCERPT_MAX = 520


def excerpt_of(text: str, start: int = 0, limit: int = EXCERPT_MAX) -> str:
    """The cited passage: the unit's text from the paragraph the evidence id points at, cut at a sentence end."""
    body = (text[start:] if 0 < start < len(text) else text).strip()
    if len(body) <= limit:
        return body
    cut = body[:limit]
    end = max(cut.rfind("다."), cut.rfind(". "), cut.rfind("\n"))
    return (cut[: end + 2] if end > limit // 2 else cut).rstrip() + " …"


def corpus_sources(store: Any, evidence_ids: list[str]) -> dict[str, dict[str, Any]]:
    """The passage each citation points at and its document's public address, as the corpus holds them (core/rag is
    only read). An id the corpus does not hold (a recalled citation, a fixture) is left out."""
    out: dict[str, dict[str, Any]] = {}
    documents: dict[str, Any] = {}
    for evidence_id in dict.fromkeys(evidence_ids):
        doc_id, _, rest = evidence_id.partition("#")
        unit_id, _, start = rest.partition("@")
        try:
            if doc_id not in documents:
                documents[doc_id] = store.load_document(doc_id)
            document = documents[doc_id]
            unit = document.unit(unit_id) if document is not None and unit_id else None
        except Exception:  # noqa: BLE001 - no corpus (a fixture workspace): the report goes without the passage
            continue
        if document is None:
            continue
        out[evidence_id] = {"excerpt": excerpt_of(unit.text, int(start) if start.isdigit() else 0) if unit is not None else None, "url": document.record.url, "unitLabel": unit.label if unit is not None else None}
    return out


def assemble(*, state: dict[str, Any], elapsed_sec: float, cost_usd: float, output: dict[str, Any], verification: list[dict[str, Any]], has_audio: bool, mission: bool = False, dates: dict[str, dict[str, str]] | None = None, sources: dict[str, dict[str, Any]] | None = None) -> Report:
    plan = state["plan"]
    requirements = state.get("requirements") or []
    guide = guide_of(state)
    targets = build_targets(state, guide)
    material = explain.Material(state)
    numbers = material.evidence  # the E-numbers the guide cites by
    names = material.names()  # a guide written before its labels were named still reaches the user by names
    citations = [{**c, "ref": numbers.get(c["id"]), **({"dates": explain.date_text((dates or {}).get(explain.doc_of(c["id"])) or {})} if explain.date_text((dates or {}).get(explain.doc_of(c["id"])) or {}) else {})} for c in collect_citations(plan, requirements, state.get("analyses") or [])]
    citations = [{**c, **{k: v for k, v in ((sources or {}).get(c["id"]) or {}).items() if v}} for c in citations]  # the cited passage and the address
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
KIND_LABEL = {"person": "인물", "face": "인물", "plate": "번호판", "text": "글자"}
AUTHORITY_LABEL = {1: "규범", 2: "해석", 3: "참고"}
VERDICT_LABEL = {"pass": "통과", "warn": "경고", "fail": "실패", "info": "참고"}
STYLE = """
:root{--ink:#1c1c1a;--ink2:#3a3a36;--muted:#6f6f68;--line:#d9d9d4;--line2:#c2c2bb;--paper:#ededea;--surface:#fff;--surface2:#f6f6f3;
--lime:#d7f23d;--lime-dark:#b8d41f;--dark:#1c1c1a;--keep:#2f6b4a;--keep-soft:#e3efe7;--req:#1c1c1a;--rec:#5b4a8a;--rec-soft:#ece8f5;
--warn:#8a5a00;--warn-soft:#fbf0d4;--danger:#a3261b;--danger-soft:#fbe6e3}
*{box-sizing:border-box}
html{-webkit-print-color-adjust:exact;print-color-adjust:exact}
body{font-family:"Pretendard Variable",Pretendard,-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Noto Sans KR",sans-serif;margin:0;background:var(--paper);line-height:1.6;color:var(--ink);font-size:14px;counter-reset:sec}
.wrap{max-width:880px;margin:0 auto;padding:0 28px 56px}
.band{background:var(--dark);color:#fff;margin-bottom:30px}
.band .wrap{display:flex;flex-wrap:wrap;gap:22px 40px;justify-content:space-between;align-items:flex-start;padding-top:36px;padding-bottom:32px}
.brand h1{font-size:29px;line-height:1.15;margin:0;letter-spacing:-.02em;font-weight:800}
.brand p{margin:10px 0 0;font-size:12.5px;color:#a8a89f}
.file{font-size:17px;font-weight:700;margin:0 0 10px;word-break:break-all}
.band dl{margin:0;display:grid;gap:4px}
.band dl div{display:flex;gap:8px;font-size:12.5px}
.band dt{margin:0;color:#8f8f86;min-width:92px;font-weight:400;font-size:12.5px}
.band dd{margin:0;color:#fff}
.state{display:inline-block;background:var(--lime);color:var(--dark);font-weight:700;font-size:12px;padding:2px 10px;border-radius:3px;margin-bottom:12px}
.state.danger{background:var(--danger);color:#fff}
.state.warn{background:#f2c14e;color:var(--dark)}
h2{counter-increment:sec;font-size:19px;font-weight:800;margin:44px 0 14px;letter-spacing:-.01em;break-after:avoid}
h2::before{content:counter(sec,decimal-leading-zero) ". "}
h3{font-size:15px;margin:0;font-weight:700}
h4{font-size:12px;color:var(--muted);font-weight:700;margin:16px 0 4px;letter-spacing:.03em}
p{margin:6px 0}
ul,ol{margin:4px 0 8px;padding-left:18px}
li{margin:3px 0}
a{color:inherit}
.lead{font-size:23px;font-weight:800;letter-spacing:-.02em;margin:0 0 18px;line-height:1.35}
.hl{background:var(--lime);padding:0 5px;border-radius:2px;box-decoration-break:clone;-webkit-box-decoration-break:clone}
.cols{display:grid;grid-template-columns:1fr 1.15fr;gap:30px;align-items:start}
.gauge{margin:0 0 14px}
.gauge .lab{display:flex;justify-content:space-between;font-size:12.5px;margin-bottom:5px}
.gauge .bar{height:13px;background:#c9c9c2;border-radius:2px;overflow:hidden}
.gauge .fill{height:100%;background:var(--lime)}
.legend{font-size:11.5px;color:var(--muted);margin:2px 0 0}
.stats{margin:18px 0 10px;border-top:2px solid var(--ink)}
.stats div{display:flex;justify-content:space-between;gap:12px;padding:7px 0;border-bottom:1px solid var(--line2);font-size:12.5px}
.stats dt{margin:0;font-weight:600}
.stats dd{margin:0;font-weight:700;white-space:nowrap}
.stats dd.danger{color:var(--danger)}
h4.group{font-size:13px;color:var(--ink);margin:26px 0 8px;break-after:avoid}
.alert{border:2px solid var(--danger);background:var(--danger-soft);border-radius:4px;padding:14px 18px;margin:22px 0 0;break-inside:avoid}
.alert h3{color:var(--danger);font-size:15.5px;margin-bottom:6px}
.alert li{font-size:13px}
.alert.soft{border-color:var(--warn);background:var(--warn-soft)}
.alert.soft h3{color:var(--warn)}
.notice{border:1px solid var(--line2);background:var(--surface);border-radius:4px;padding:13px 18px;font-size:12.5px;color:var(--ink2);margin:16px 0 0}
.notice strong{color:var(--ink)}
.panel{background:var(--dark);color:#fff;border-radius:4px;padding:22px 26px;display:grid;grid-template-columns:1fr 1.3fr;gap:26px;break-inside:avoid}
.panel h3{font-size:16px;line-height:1.45;margin:10px 0 8px}
.panel p{color:#b5b5ac;font-size:12.5px;margin:0}
.panel h4{color:var(--lime);margin-top:0}
.panel ol{margin:0;padding-left:0;list-style:none;counter-reset:rn}
.panel ol li{counter-increment:rn;display:flex;gap:10px;font-size:12.5px;padding:7px 0;border-bottom:1px solid #35352f;color:#e2e2d9}
.panel ol li::before{content:counter(rn);color:var(--lime);font-weight:700}
.panel ol li:last-child{border-bottom:0}
.panel sup.ref a{color:#b5b5ac}
.facts{display:grid;grid-template-columns:1fr 1.4fr;gap:28px;align-items:start}
.kv{display:grid;grid-template-columns:96px 1fr;gap:5px 12px;font-size:12.5px;margin:0}
.kv dt{color:var(--muted);margin:0;font-weight:600;font-size:12.5px}
.kv dd{margin:0}
.kv dd p{margin:0 0 4px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.item{background:var(--surface);border:1px solid var(--line);border-radius:4px;padding:16px 18px;break-inside:avoid;grid-column:1/-1}
.item.compact{grid-column:auto}
.item.released{border:2px solid var(--danger)}
.item-head{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-bottom:10px}
.tag{font-size:11px;font-weight:700;border:1px solid var(--line2);border-radius:3px;padding:1px 7px;color:var(--ink2)}
.tag.on{background:var(--dark);color:#fff;border-color:var(--dark)}
.badge{display:inline-block;font-size:11px;font-weight:700;padding:1px 8px;border-radius:999px;border:1px solid var(--line2);white-space:nowrap}
.badge.req{background:var(--dark);color:#fff;border-color:var(--dark)}
.badge.rec{background:var(--rec-soft);color:var(--rec);border-color:var(--rec-soft)}
.badge.keep{background:var(--keep-soft);color:var(--keep);border-color:var(--keep-soft)}
.badge.danger{background:var(--danger);color:#fff;border-color:var(--danger)}
.at{margin-left:auto;font-size:12px;color:var(--muted);white-space:nowrap}
.three{display:grid;grid-template-columns:repeat(3,1fr);border:1px solid var(--line2);border-radius:3px;overflow:hidden;margin-bottom:10px}
.three>div{padding:7px 10px;border-right:1px solid var(--line2)}
.three>div:last-child{border-right:0}
.three span.k{display:block;font-size:10.5px;color:var(--muted);margin-bottom:2px}
.three b{font-size:13px;font-weight:700}
.three .applied{background:var(--lime)}
.three .applied.released{background:var(--danger);color:#fff}
.three .applied.released span.k{color:#f6d7d3}
.three .changed b{color:var(--warn)}
.why{border-top:1px solid var(--line);padding-top:10px;margin-top:4px}
.chip{display:inline-block;border:1px solid var(--line2);border-radius:3px;padding:1px 7px;margin:0 4px 3px 0;font-size:11.5px}
.chip.relied{border-color:var(--ink);font-weight:600}
.ai{font-size:11.5px;color:var(--muted);margin-top:8px}
.tl{background:var(--surface);border:1px solid var(--line);border-radius:4px;padding:14px 18px;break-inside:avoid}
.tl table{width:100%;border-collapse:collapse;table-layout:fixed;margin:0}
.tl td{padding:3px 0;border:0}
.tl td.name{width:120px;font-size:12px;font-weight:700;padding-right:10px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tl .track{position:relative;height:21px;background:var(--surface2);border:1px solid var(--line)}
.tl .seg{position:absolute;top:0;bottom:0;display:flex;align-items:center;padding:0 5px;font-size:11px;white-space:nowrap;overflow:hidden}
.tl .seg.mask{background:var(--lime);color:var(--dark);font-weight:700}
.tl .seg.keep{background:var(--surface);border:1px solid var(--line2);color:var(--ink2)}
.tl .seg.released{background:repeating-linear-gradient(135deg,var(--danger-soft) 0 6px,#fff 6px 12px);border:1px solid var(--danger);color:var(--danger);font-weight:700}
.tl .axis{display:flex;justify-content:space-between;font-size:11px;color:var(--muted);margin:0 0 6px 120px}
.tl-key{display:flex;gap:14px;justify-content:flex-end;font-size:11.5px;color:var(--muted);margin-bottom:8px}
.tl-key i{display:inline-block;width:14px;height:10px;vertical-align:-1px;margin-right:4px;border:1px solid var(--line2);background:var(--surface)}
.tl-key i.mask{background:var(--lime);border-color:var(--lime-dark)}
.tl-key i.released{background:var(--danger-soft);border-color:var(--danger)}
.two{display:grid;grid-template-columns:1fr 1fr;gap:16px}
.box{background:var(--surface);border:1px solid var(--line);border-radius:4px;padding:14px 18px;break-inside:avoid}
.box h4{margin-top:0}
.src{display:grid;grid-template-columns:52px 1fr;gap:18px;padding:16px 0;border-top:1px solid var(--line2)}
.srchead,.src .kv{break-inside:avoid;break-after:avoid}
.src:last-of-type{border-bottom:1px solid var(--line2)}
.srcno{font-size:21px;font-weight:800;letter-spacing:-.02em}
.srchead{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-bottom:8px}
.srchead b{font-size:14.5px}
.quote{background:var(--surface);border:1px solid var(--line);border-radius:3px;padding:11px 14px;font-size:12.5px;color:var(--ink2);white-space:pre-wrap;margin:8px 0}
.quote.said{border-left:4px solid var(--lime-dark)}
.quote .k{display:block;font-size:10.5px;color:var(--muted);font-weight:700;margin-bottom:3px;white-space:normal}
.srclink{font-size:12px;font-weight:700;color:var(--ink);text-underline-offset:3px}
details.ap{background:var(--surface);border:1px solid var(--line);border-radius:4px;margin:10px 0;padding:0 18px}
details.ap>summary{cursor:pointer;font-weight:700;font-size:13.5px;padding:13px 0;list-style:none}
details.ap>summary::-webkit-details-marker{display:none}
details.ap>summary::before{content:"+ ";color:var(--muted)}
details.ap[open]>summary::before{content:"− "}
details.ap[open]{padding-bottom:14px}
table{border-collapse:collapse;width:100%;margin:8px 0 14px;font-size:12.5px}
th,td{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top;word-break:keep-all;overflow-wrap:break-word}
th{color:var(--muted);font-weight:600;font-size:11.5px;border-bottom:1px solid var(--line2)}
table.ids td:first-child{white-space:nowrap}
.card{border:1px solid var(--line);border-radius:4px;padding:12px 14px;margin:10px 0;background:var(--surface2);break-inside:avoid}
.card h3{margin-bottom:6px}
.note{color:var(--muted);font-size:12px}
.changed{color:var(--warn);font-weight:700}
.empty{color:var(--muted)}
sup.ref{font-size:10px;margin-left:2px}
sup.ref a{color:var(--ink2);text-decoration:none;white-space:nowrap}
.limit-kind{font-weight:700}
.foot{border-top:2px solid var(--ink);margin-top:40px;padding-top:12px;font-size:12.5px;color:var(--ink2)}
.foot .note{display:block;margin-top:6px}
@media (max-width:720px){.cols,.panel,.grid,.facts,.two{grid-template-columns:1fr}.three{grid-template-columns:1fr}.item.compact{grid-column:1/-1}}
@page{size:A4;margin:12mm 0}
@media print{body{background:#fff;font-size:12.5px}.wrap{max-width:none;padding:0 12mm}.band{margin-top:-12mm}.band .wrap{padding-top:16mm}
details.ap>summary::before,details.ap[open]>summary::before{content:""}details.ap>summary{break-after:avoid}h2{margin-top:28px}.item.compact,.tl,.box,.alert,.panel,.three{break-inside:avoid}.card{break-inside:auto}}
"""


def to_html(title: str, report: dict[str, Any], plan: dict[str, Any], requirements: list[dict[str, Any]]) -> str:
    """A self-contained HTML rendering of the report for reading, printing and the PDF (design 42, restyled
    2026-12-11): the conclusion first (what was masked, what the review took off, the output checks), what to check,
    the facts the user gave, one card per judgment (first recommendation → review · audit → applied, with the guide's
    text), the timeline, the masks by necessity, what stays identifying, the limits, the audit, the cited passages,
    then the analyst's record and the technical checks as an appendix. A report stored before some sections renders
    without them."""
    e = html.escape

    def table(headers: list[str], rows: list[list[str]], *, raw: bool = False, ids: bool = False) -> str:
        head = "".join(f"<th>{e(h)}</th>" for h in headers)
        body = "".join("<tr>" + "".join(f"<td>{c if raw else e(str(c))}</td>" for c in row) + "</tr>" for row in rows)
        cls = " class=\"ids\"" if ids else ""
        return f"<table{cls}><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"

    def items(values: list[str], *, raw: bool = False, ordered: bool = False) -> str:
        tag = "ol" if ordered else "ul"
        return f"<{tag}>" + "".join(f"<li>{v if raw else e(v)}</li>" for v in values) + f"</{tag}>" if values else "<p class=\"empty\">없음</p>"

    guide = report.get("guide") or {}
    refs_known = guide.get("refs") or {}
    decisions = {d["id"]: d for d in plan.get("decisions") or []}
    cited = {c.get("ref"): c["label"] for c in report.get("citations") or [] if c.get("ref")}

    def anchor(ref: str) -> str:
        return f"ref-{ref}" if ref.startswith("E") else ref

    def refs(values: list[str]) -> str:
        shown = ref_runs([r for r in values if r])
        if not shown:
            return ""

        def mark(run: list[str]) -> str:
            label = run[0] if len(run) == 1 else f"{run[0]}–{run[-1]}"
            title_ = ", ".join(str((refs_known.get(r) or {}).get("label") or r) for r in run)
            return f"<a href=\"#{e(anchor(run[0]))}\" title=\"{e(title_)}\">{e(label)}</a>"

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

    def uses(citation: dict[str, Any]) -> str:
        return " · ".join(f"{u['by']} {USE_LABEL.get(u['use'], u['use'])}" for u in citation.get("uses") or [])

    # ---- what the review took off: a mask the analysis judged legally required (or recommended) that the user kept
    def released(row: dict[str, Any]) -> str | None:
        if row["final"] != "유지" or row.get("recommended") in (None, "유지") or "사용자 검토" not in row.get("by", []):
            return None
        return row.get("necessity") or "unknown"

    def kind_of(target_id: str) -> str:
        return target_id.split("-", 1)[0]

    def target_of(d: dict[str, Any]) -> str:
        return str(d.get("targetId") or d.get("targetLabel") or d["id"])

    targets = report.get("targets") or []
    rows = [row for card in targets for row in card["rows"]]
    off_required = [r for r in rows if released(r) == "required"]
    off_other = [r for r in rows if released(r) not in (None, "required")]
    narrowed = [r for r in rows if r.get("necessity") == "required" and "사용자 검토" in r.get("by", []) and r["final"] != "유지" and any(c.startswith(("구간", "형태")) for c in r.get("changes") or [])]
    failed = [v for v in report.get("verification") or [] if v.get("verdict") == "fail"]
    unsatisfied = plan.get("unsatisfied") or []

    # ---- 01 conclusion: counts by kind from the final plan
    by_target: dict[str, dict[str, Any]] = {}
    for d in plan.get("decisions") or []:
        entry = by_target.setdefault(target_of(d), {"label": d.get("targetLabel") or target_of(d), "kind": kind_of(target_of(d)), "masked": False, "ranges": [], "decisions": []})
        entry["masked"] = entry["masked"] or d["method"] != "keep"
        entry["ranges"] += [list(r) for r in d.get("ranges") or []]
        entry["decisions"].append(d)
    total, masked_n = len(by_target), sum(1 for t in by_target.values() if t["masked"])
    kinds: dict[str, list[int]] = {}
    for t in by_target.values():
        label = KIND_LABEL.get(t["kind"], t["kind"])
        kinds.setdefault(label, [0, 0])
        kinds[label][0] += 1
        kinds[label][1] += int(t["masked"])

    def gauge(label: str, done: int, of: int) -> str:
        width = 100 * done / of if of else 0
        return f"<div class=\"gauge\"><div class=\"lab\"><span>{e(label)}</span><b>{done} / {of}</b></div><div class=\"bar\"><div class=\"fill\" style=\"width:{width:.1f}%\"></div></div></div>"

    if off_required or failed:
        state, state_class = ("필수 모자이크 해제됨" if off_required else "출력 검증 실패"), "danger"
    elif unsatisfied or off_other or narrowed or report.get("limits") or guide.get("first"):
        state, state_class = "확인 사항 있음", "warn"
    else:
        state, state_class = "완료", ""
    meta = [
        ("완료", e(local_time(report["finishedAt"]))),
        ("근거 수집", f"{e(explain.COLLECTED_ON)} 기준"),
        ("출력 파일", e(report["output"]["filename"])),
        ("처리 시간", f"{report['elapsedSec']}초"),
        *([("설명 작성", e(str((guide.get("basis") or {}).get("model") or "AI")))] if guide else []),
    ]
    out = [
        "<div class=\"band\"><div class=\"wrap\"><div class=\"brand\"><h1>PrivFrame<br>Report</h1><p>개인정보 비식별화 처리 근거 보고서</p></div>",
        f"<div><p class=\"file\">{e(title)}</p><span class=\"state {state_class}\">{e(state)}</span><dl>" + "".join(f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in meta) + "</dl></div></div></div><div class=\"wrap\">",
    ]

    changed_rows = [r for r in rows if r.get("by")]

    def change_line(r: dict[str, Any]) -> str:
        what = " · ".join(r.get("changes") or []) or "변경"
        return f"{e(r['target'])} — {e(r['recommended'] or '기록 없음')} → <b>{e(r['final'])}</b> <span class=\"note\">({e(what)} · {e(', '.join(r['by']))})</span>"

    def stats_html() -> str:
        def count(necessity: str | None) -> list[dict[str, Any]]:
            return [r for r in rows if r.get("recommended") not in (None, "유지") and r.get("necessity") == necessity]

        lines_: list[str] = []
        for label, necessity in (("법적으로 필요한 모자이크", "required"), ("권고한 모자이크", "recommended")):
            asked = count(necessity)
            if asked:
                kept_ = sum(1 for r in asked if r["final"] == "유지")
                value = f"{len(asked) - kept_} / {len(asked)} 적용" + (f" · {kept_} 해제" if kept_ else "")
                cls = " class=\"danger\"" if kept_ and necessity == "required" else ""
                lines_.append(f"<div><dt>{label}</dt><dd{cls}>{value}</dd></div>")
        keeps = sum(1 for r in rows if r.get("recommended") == "유지")
        if keeps:
            lines_.append(f"<div><dt>원본 유지 판단</dt><dd>{keeps}건</dd></div>")
        lines_.append(f"<div><dt>검토 · 감사에서 바꾼 판단</dt><dd>{len(changed_rows)}건</dd></div>")
        return "<dl class=\"stats\">" + "".join(lines_) + "</dl>"

    summary = guide.get("summary") or {}
    glance = at_a_glance(report)
    out += [
        "<h2>처리 결론</h2>",
        f"<p class=\"lead\">대상 {total}개 중 <span class=\"hl\">{masked_n}개를 모자이크했습니다.</span></p>" if total else "",
        "<div class=\"cols\"><div>",
        *(gauge(f"{label} {of}개 중 모자이크", done, of) for label, (of, done) in kinds.items()),
        gauge(f"전체 {total}개 중 모자이크", masked_n, total) if len(kinds) > 1 else "",
        stats_html(),
        "<p class=\"legend\">유지 = 원본 그대로. 대상 하나에 얼굴 · 전신 판단이 함께 있을 수 있습니다.</p></div><div>",
        ("<h4>요약</h4>" + (f"<p><strong>{e(glance)}</strong></p>" if glance else "") + lines(summary.get("lines") or [])) if glance or summary.get("lines") else "",
        "<h4>검토 · 감사에서 바꾼 것</h4>" + (items([change_line(r) for r in changed_rows], raw=True) if changed_rows else "<p class=\"note\">없음 — 최초 권고를 그대로 적용했습니다.</p>"),
        "</div></div>",
    ]
    if off_required:
        out.append(
            f"<div class=\"alert\"><h3>법적으로 필요하다고 판단한 모자이크 {len(off_required)}건을 사용자가 해제했습니다</h3>"
            + items([f"<b>{e(r['target'])}</b> · 최초 권고 {e(r['recommended'] or '')} → 최종 {e(r['final'])}" for r in off_required], raw=True)
            + "<p class=\"note\">분석은 이 처리를 법적으로 필요하다고 판단했습니다. 출력 영상에서는 이 대상을 알아볼 수 있으니, 게시 전에 동의 등 근거를 다시 확인하세요.</p></div>"
        )
    if off_other or narrowed:
        lines_ = [f"<b>{e(r['target'])}</b> · {e(r['recommended'] or '')} → {e(r['final'])}" for r in off_other] + [f"<b>{e(r['target'])}</b> · 법적으로 필요한 모자이크의 {e(' · '.join(r['changes']))}" for r in narrowed]
        out.append(f"<div class=\"alert soft\"><h3>권고 모자이크 해제 · 범위 변경 {len(lines_)}건</h3>" + items(lines_, raw=True) + "</div>")
    if unsatisfied:
        out.append("<div class=\"alert soft\"><h3>적용하지 못한 처리</h3>" + items([f"{u['requirementId']}: {u['reason']}" for u in unsatisfied]) + "</div>")
    checks = [v for v in report.get("verification") or [] if v["check"].startswith(("모자이크 적용", "모자이크한 대상의 노출"))]
    if checks:
        out.append("<div class=\"notice\"><strong>모자이크가 실제로 적용됐는지 확인한 결과</strong>" + items([f"{e(v['check'])}: {e(v['output'])} <span class=\"note\">({VERDICT_LABEL.get(v['verdict'], v['verdict'])})</span>" for v in checks], raw=True) + "</div>")

    # ---- 02 what to check first
    first = guide.get("first") or []
    to_check = [e(x["text"]) + refs(x.get("refs") or []) for x in first] or [f"{e(x['kind'])}: {e(x['item'])}" for x in (report.get("limits") or [])[:4]]
    if to_check:
        headline = "확인이 필요한 점이 있습니다. 아래 항목을 보고 결과를 사용해 주세요." if state_class else "처리를 마쳤습니다. 아래 항목을 확인해 주세요."
        out += [
            "<h2>우선 확인 사항</h2>",
            f"<div class=\"panel\"><div><span class=\"state {state_class}\">{e(state)}</span><h3>{e(headline)}</h3><p>출력 파일 {e(report['output']['filename'])} · {e(report['output']['codec'])}</p></div>",
            f"<div><h4>우선 확인 사항</h4>{items(to_check, raw=True, ordered=True)}</div></div>",
        ]

    # ---- 03 the facts the user gave
    facts: dict[str, dict[str, Any]] = {}
    for card in targets:
        for f in card.get("facts") or []:
            facts.setdefault(f["id"], f)
    out += [
        "<h2>입력한 사실</h2><div class=\"facts\"><dl class=\"kv\">",
        f"<dt>원본 영상</dt><dd>{e(title)}</dd>",
        f"<dt>처리 대상</dt><dd>{e(', '.join(kinds)) or '없음'}</dd>",
        f"<dt>출력 파일</dt><dd>{e(report['output']['filename'])} <span class=\"note\">{e(report['output']['codec'])}</span></dd>",
        "</dl><div><h4>사용자 답변</h4>" + items([f"{e(k)} {e(f['text'])}" for k, f in sorted(facts.items(), key=lambda kv: int(kv[0][1:]) if kv[0][1:].isdigit() else 0)], raw=True) + "</div></div>",
        "<p class=\"legend\">분석가가 물은 질문과 사용자가 고른 답입니다. 판단은 이 사실을 바탕으로 했습니다.</p>",
    ]

    # ---- 04 one card per judgment
    empty = guide.get("empty") or {}

    def span_of(card: dict[str, Any]) -> str:
        spans = [r for d in card["rows"] for r in (decisions.get(d["decision"]) or {}).get("ranges") or []]
        return f"{timecode(min(s[0] for s in spans))}~{timecode(max(s[1] for s in spans))}" if spans else ""

    def badges(card: dict[str, Any]) -> str:
        necessity = {r.get("necessity") for r in card["rows"] if r.get("recommended") not in (None, "유지")}
        out_ = ["<span class=\"badge req\">법적으로 필요</span>" if "required" in necessity else "", "<span class=\"badge rec\">권고</span>" if "recommended" in necessity else ""]
        if any(released(r) for r in card["rows"]):
            out_.append("<span class=\"badge danger\">사용자가 해제</span>")
        elif all(r["final"] == "유지" for r in card["rows"]):
            out_.append("<span class=\"badge keep\">유지</span>")
        return "".join(out_)

    def three(row: dict[str, Any]) -> str:
        middle = " · ".join(row.get("changes") or []) + (f" ({', '.join(row['by'])})" if row.get("by") else "")
        off = released(row)
        return (
            "<div class=\"three\">"
            f"<div><span class=\"k\">최초 권고 · {e(row['decision'])}</span><b>{e(row['recommended'] or ('감사에서 추가' if row.get('added') else '기록 없음'))}</b></div>"
            f"<div class=\"{'changed' if middle else ''}\"><span class=\"k\">검토 · 감사</span><b>{e(middle) if middle else '변경 없음'}</b>" + ("".join(f"<br><span class=\"note\">{e(a)}</span>" for a in row.get("audit") or [])) + "</div>"
            f"<div class=\"applied{' released' if off == 'required' else ''}\"><span class=\"k\">최종 적용</span><b>{e(row['final'])}</b></div>"
            "</div>"
        )

    def card_html(card: dict[str, Any], *, compact: bool) -> str:
        kind = KIND_LABEL.get(kind_of(next((target_of(decisions[r["decision"]]) for r in card["rows"] if r["decision"] in decisions), "")), "대상")
        masked = any(r["final"] != "유지" for r in card["rows"])
        off = any(released(r) == "required" for r in card["rows"])
        classes = "item" + (" compact" if compact else "") + (" released" if off else "")
        parts = [f"<section class=\"{classes}\" id=\"{e(card['id'])}\"><div class=\"item-head\"><span class=\"tag{' on' if masked else ''}\">{e(kind)}</span><h3>{e(', '.join(card['labels']))}</h3>{badges(card)}<span class=\"at\">{e(span_of(card))}</span></div>"]
        if not compact:
            parts += [f"<span id=\"{e(r['decision'])}\"></span>" + three(r) for r in card["rows"]]
        else:
            parts += [f"<span id=\"{e(r['decision'])}\"></span>" for r in card["rows"]]
        body: list[str] = []
        sections = card.get("sections")
        if sections:
            for name, label in SECTION_TITLES.items():
                if name == "ifChanged" and not any(r.get("changes") or r.get("by") for r in card["rows"]):
                    continue  # what a change would do matters on a card the review or the audit changed
                values = sections.get(name) or []
                if values:
                    body.append(f"<dt>{e(label)}</dt><dd>{lines(values)}</dd>")
                elif empty.get(name):
                    body.append(f"<dt>{e(label)}</dt><dd><p class=\"empty\">{e(empty[name])}</p></dd>")
        elif card.get("reasons"):
            body.append("<dt>판단 이유</dt><dd>" + "".join(f"<p>{e(x)}</p>" for x in card["reasons"]) + "</dd>")
        relied = [f for f in card.get("facts") or [] if f["relied"]]
        if relied:
            body.append("<dt>기댄 사실</dt><dd>" + "".join(f"<span class=\"chip relied\" id=\"{e(f['id'])}-{e(card['id'])}\">{e(f['id'])} {e(f['text'].split(' → ', 1)[-1])}</span>" for f in relied) + "</dd>")
        if card.get("evidence"):
            body.append("<dt>인용 근거</dt><dd>" + " · ".join(f"<a href=\"#ref-{e(r)}\" class=\"srclink\">{e(r)}</a> {e(str((refs_known.get(r) or {}).get('label') or cited.get(r, '')))}" for r in card["evidence"]) + "</dd>")
        parts.append("<dl class=\"kv why\">" + "".join(body) + "</dl>")
        if sections:
            parts.append("<p class=\"ai\">" + ("설명은 AI가 분석 결과를 바탕으로 작성했습니다." if card.get("status") != "rule" else "AI 설명이 검사를 통과하지 못해 분석가의 글을 그대로 옮겼습니다.") + "</p>")
        parts.append("</section>")
        return "".join(parts)

    if targets:
        acted = [c for c in targets if any(r["final"] != "유지" or r.get("by") or r.get("changes") for r in c["rows"])]
        kept = [c for c in targets if c not in acted]
        acted.sort(key=lambda c: (not any(released(r) == "required" for r in c["rows"]), not any(r.get("necessity") == "required" for r in c["rows"])))
        out += ["<h2>대상별 판단</h2>", "<p class=\"legend\">문장 끝의 작은 번호는 그 문장이 기댄 자료입니다: A 쟁점별 분석 · D 처리 판단 · E 법적 근거 · L 판단의 한계 · Q 사용자 답변.</p>" if guide else ""]
        out.append("<div class=\"grid\">" + "".join(card_html(c, compact=False) for c in acted) + "</div>")
        if kept:
            out += ["<h4 class=\"group\">원본을 유지한 대상</h4>", "<div class=\"grid\">" + "".join(card_html(c, compact=False) for c in kept) + "</div>"]

    # ---- 05 timeline
    if by_target:
        end = max((r[1] for t in by_target.values() for r in t["ranges"]), default=0.0) or 1.0
        released_ids = {target_of(decisions[r["decision"]]) for r in off_required if r["decision"] in decisions}

        def seg(d: dict[str, Any], start: float, stop: float, target_id: str) -> str:
            left, width = 100 * start / end, max(0.6, 100 * (stop - start) / end)
            cls = "mask" if d["method"] != "keep" else ("released" if target_id in released_ids and d.get("necessity") == "required" else "keep")
            text = {"mask": "모자이크", "released": "해제", "keep": "유지"}[cls] if width > 9 else ""
            return f"<span class=\"seg {cls}\" style=\"left:{left:.2f}%;width:{width:.2f}%\" title=\"{timecode(start)}~{timecode(stop)}\">{text}</span>"

        order = sorted(by_target.items(), key=lambda kv: (not kv[1]["masked"], kv[0] not in released_ids, kv[1]["label"]))
        track_rows = "".join(
            f"<tr><td class=\"name\">{e(t['label'])}</td><td><div class=\"track\">" + "".join(seg(d, a, b, tid) for d in t["decisions"] for a, b in d.get("ranges") or []) + "</div></td></tr>"
            for tid, t in order
        )  # fmt: skip
        ticks = "".join(f"<span>{timecode(end * i / 4)}</span>" for i in range(5))
        out += [
            "<h2>등장 구간과 실제 처리</h2>",
            "<div class=\"tl\"><div class=\"tl-key\"><span><i></i>원본 유지</span><span><i class=\"mask\"></i>모자이크</span>" + ("<span><i class=\"released\"></i>필수 모자이크 해제</span>" if released_ids else "") + "</div>",
            f"<div class=\"axis\">{ticks}</div><table><tbody>{track_rows}</tbody></table></div>",
            "<p class=\"legend\">구간은 처리 계획의 구간입니다. 검출되지 않은 순간은 모자이크되지 않았을 수 있습니다.</p>",
        ]

    # ---- 06 the masks by necessity, what stays identifying, the limits, the audit
    measures = report.get("measures")
    if measures is not None:
        out += [
            "<h2>법적으로 필요한 처리 · 권고하는 처리</h2><div class=\"two\">",
            f"<div class=\"box\"><h4>{NECESSITY_LABEL['required']}</h4>{items(measures.get('required') or [])}</div>",
            f"<div class=\"box\"><h4>권고하는 처리</h4>{items(measures.get('recommended') or [])}</div></div>",
        ]
    if report.get("residual") or report.get("limits"):
        out.append("<h2>남는 위험과 판단의 한계</h2>")
        if report.get("residual"):
            out += ["<h4>남는 식별 위험</h4>", items(report["residual"])]
        if report.get("limits"):
            out += ["<h4>해소하지 못한 불확실성 · 판단에 사용한 가정 · 판단의 한계</h4>", items([f"<span id=\"{e(x['id'])}\" class=\"limit-kind\">{e(x['kind'])}</span>: {e(x['item'])} <span class=\"note\">(이유: {e(x['why'] or '기록하지 않음')}" + (f" · 대상 {e(', '.join(x['about']))}" if x["about"] else "") + ")</span>" for x in report["limits"]], raw=True)]
    if report.get("audit"):
        out += ["<h2>감사 권고</h2>", table(["ID", "대상", "발견", "권고", "처리"], [[a["id"], a["target"], a["title"], a["recommendation"], a["status"] + (f" (사유: {a['reason']})" if a.get("reason") else "")] for a in report["audit"]], ids=True)]

    # ---- 07 the cited passages
    def source(c: dict[str, Any]) -> str:
        said = list(dict.fromkeys(q for u in report.get("issues") or [] for x in u.get("citations") or [] if x.get("id") == c["id"] and (q := (x.get("comparison") or {}).get("quote"))))
        number = c.get("ref") or ""
        return "".join([
            f"<div class=\"src\" id=\"ref-{e(number)}\"><div class=\"srcno\">{e(number)}</div><div>" if number else "<div class=\"src\"><div class=\"srcno\">—</div><div>",
            f"<div class=\"srchead\"><span class=\"tag\">{e(c['kind'])}</span><b>{e(c['label'])}</b></div>",
            "<dl class=\"kv\">",
            f"<dt>등급</dt><dd>{e(AUTHORITY_LABEL.get(c['authority'], str(c['authority'])))}</dd>",
            f"<dt>날짜</dt><dd>{e(c.get('dates') or '기록 없음')}</dd>",
            f"<dt>쓰인 곳</dt><dd>{e(uses(c))}</dd>" if c.get("uses") else "",
            "</dl>",
            *(f"<div class=\"quote said\"><span class=\"k\">분석이 인용한 문장</span>{e(q)}</div>" for q in said),
            f"<div class=\"quote\"><span class=\"k\">수집한 원문{(' · ' + e(c['unitLabel'])) if c.get('unitLabel') else ''}</span>{e(c['excerpt'])}</div>" if c.get("excerpt") else "",
            f"<a class=\"srclink\" href=\"{e(c['url'])}\" rel=\"noreferrer\">원문 보기</a>" if c.get("url") else "",
            "</div></div>",
        ])  # fmt: skip

    out += [
        "<h2>인용</h2>",
        f"<p class=\"legend\">수집 기준일 {e(explain.COLLECTED_ON)}. 날짜는 수집한 원문의 시행 · 공포 · 선고 · 발행일입니다. 원문은 수집한 문서에서 인용한 문단을 옮긴 것입니다.</p>",
        *(source(c) for c in report.get("citations") or []),
    ]

    # ---- 08 appendix: the analyst's record and the technical checks
    def issue(section: dict[str, Any]) -> str:
        resting = [f"{d['target']}: {d['treatment']}" for d in section.get("decisions") or []]
        return "".join([
            f"<div class=\"card\"><h3 id=\"{e(section['id'])}\">{e(section['id'])} {e(section['question'])}</h3>",
            f"<p><strong>판단: {e(section['conclusion'])}</strong></p>" if section.get("conclusion") is not None else f"<p><strong>답: {e(ANSWER_LABEL.get(section['answer'], section['answer']))}</strong></p>",
            f"<p>{e(section['reasoning'])}</p>",
            *([f"<h4>남은 한계</h4>{items([LIMIT_LABEL.get(str(x.get('kind')), '판단의 한계') + ': ' + x['item'] + ' (이유: ' + x['why'] + ')' for x in section['limits']])}"] if section.get("limits") else []),
            *([f"<h4>기댄 사실</h4>{items(section['facts'])}"] if section.get("facts") else []),
            table(["등급", "출처", "쓰임", "메모"], [[AUTHORITY_LABEL[c["authority"]], c["label"], USE_LABEL.get(c.get("use") or "supports", c.get("use") or ""), remark(c)] for c in section.get("citations") or []]) if section.get("citations") else "<p class=\"empty\">근거 없음</p>",
            f"<p class=\"note\">이 판단에 기댄 결정: {e(', '.join(resting))}</p>" if resting else "<p class=\"note\">이 판단에 직접 기댄 결정은 없습니다(사안의 설명).</p>",
            "</div>",
        ])  # fmt: skip

    def record_rows() -> list[list[str]]:
        return [
            [e(r["decision"]), e(r["target"]) + (f" · {e(r['scope'])}" if r.get("scope") else ""), e(r["recommended"] or ("감사에서 추가" if r.get("added") else "기록 없음")), e(r["final"]),
             ("<span class=\"changed\">" + e(" · ".join(r["changes"])) + "</span>" + (f"<br><span class=\"note\">{e(', '.join(r['by']))}</span>" if r["by"] else "")) if r["changes"] or r["by"] else "<span class=\"note\">변경 없음</span>",
             "<br>".join(e(a) for a in r["audit"]) or "<span class=\"note\">—</span>"]
            for r in rows
        ]  # fmt: skip

    out += ["<h2>부록</h2>", "<p class=\"legend\">위 결론이 기댄 분석가의 기록과 기술 검증입니다. PDF에서는 모두 펼쳐 싣습니다.</p>"]
    if report.get("issues"):
        out.append(f"<details class=\"ap\"><summary>쟁점별 분석 {len(report['issues'])}건</summary>" + ("<p class=\"note\">대상별 판단의 설명이 기댄 분석가의 기록을 고치지 않고 싣습니다. 처리를 바꾸지 않는 질문도 함께 적었습니다.</p>" if guide else "") + "".join(issue(s) for s in report["issues"]) + "</details>")
    if rows:
        out.append(f"<details class=\"ap\"><summary>처리 판단 전체 기록 {len(rows)}건 (최초 권고 → 검토 → 감사 → 최종)</summary>" + table(["ID", "대상", "최초 권고", "최종", "변경", "감사"], record_rows(), raw=True, ids=True) + "</details>")
    out += [
        f"<details class=\"ap\"><summary>초 단위 스크립트 {len(report['script'])}행</summary>" + table(["구간", "장면", "대상", "처리", "근거"], [[f"{timecode(r['start'])}–{timecode(r['end'])}", r["scene"], r["target"], r["treatment"], r["basis"]] for r in report["script"]]) + "</details>",
        f"<details class=\"ap\"><summary>출력 검증 {len(report['verification'])}건</summary>" + table(["검사", "원본", "출력", "결과", "비고"], [[v["check"], v["original"], v["output"], VERDICT_LABEL[v["verdict"]], v.get("note") or ""] for v in report["verification"]]) + "</details>",
        "<details class=\"ap\"><summary>질문 · 수정 · 감사 기록</summary>" + items(report["history"]) + "</details>",
        "<details class=\"ap\"><summary>고지 전체</summary>" + items(report["notices"][:-1]) + "</details>" if len(report["notices"]) > 1 else "",
        "<div class=\"foot\">" + (f"<p class=\"disclaimer\">{e(report['notices'][-1])}</p>" if report["notices"] else "") + f"<span class=\"note\">처리 시간 {report['elapsedSec']}초 · 근거 수집 기준일 {e(explain.COLLECTED_ON)}</span></div>",
        "</div>",
    ]
    script = "<script>addEventListener(\"beforeprint\",function(){document.querySelectorAll(\"details.ap\").forEach(function(d){d.open=true})})</script>"
    return f"<!doctype html><html lang=\"ko\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"><title>{e(title)} 보고서</title><style>{STYLE}</style></head><body>{''.join(out)}{script}</body></html>"


def printable(page: str) -> str:
    """The report as the PDF prints it: every appendix section open."""
    return page.replace("<details class=\"ap\">", "<details class=\"ap\" open>")
