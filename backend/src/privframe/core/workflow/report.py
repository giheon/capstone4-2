"""The case report: a per-second script of what was done and why, the legal analysis issue by issue, plus the
record of questions, edits, audit and output verification (design FR-11). Tables and citations are assembled from
data, not written by a model.

How an authority is used (supports · contrary · distinguished) belongs to the analysis that cites it, not to the
document: one document can support one issue and be distinguished in another. So each issue lists its own
authorities with their use, and the merged citation list says, per document, where and how it was used.
"""
from __future__ import annotations

import html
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

    def fact(question_id: str) -> str | None:
        question = asked.get(question_id)
        if question is None or question.get("status") != "answered":
            return None
        return f"{question['prompt']} → {answer_label(question)}"

    def said(a: dict[str, Any]) -> dict[str, Any]:
        """Rules m1: the judgment in a sentence, and what stays unresolved about this analysis."""
        if a.get("conclusion") is None:
            return {}
        linked = [{"kind": u.get("kind"), "item": u.get("item") or "", "why": u.get("assumption") or ""} for u in unresolved or [] if a["id"] in (u.get("aboutAnalyses") or [])]
        return {"conclusion": a["conclusion"], "limits": linked}

    return [
        {
            "id": a["id"], "question": a["question"], "answer": a.get("applicability"), "reasoning": a["reasoning"],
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

    rows: list[ScriptRow] = []
    for decision in plan["decisions"]:
        basis = " / ".join(statements[r] for r in decision["satisfies"] if r in statements) or decision["rationale"]
        if decision["method"] == "keep":
            treatment, basis = "유지", decision["rationale"]
        else:
            treatment = f"{SCOPE_LABEL[decision['scope']]} {METHOD_LABEL[decision['method']]} · {SHAPE_LABEL[decision['shape']]}"
            if decision.get("necessity"):
                treatment += f" · {NECESSITY_LABEL[decision['necessity']]}"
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
            label = "모름 (보수적 가정 적용)" if question.get("answer") == "unknown" else next((o["label"] for o in question["options"] if o["value"] == question.get("answer")), question.get("answer"))
            history.append(f"{question['id']} {question['prompt']} → {label}")
        else:
            history.append(f"{question['id']} {question['prompt']} → " + ("미답" if mission else "미답 (보수적 가정 적용)"))
    history.extend(edits)
    for finding in findings:
        if finding["status"] == "applied":
            history.append(f"감사 {finding['id']} 적용: {finding['title']}")
        elif finding["status"] == "rejected":
            history.append(f"감사 {finding['id']} 위험 수용: {finding['title']} (사유: {finding.get('rejectReason') or '없음'})")
    return history


def build_notices(unresolved: list[dict[str, Any]], questions: list[dict[str, Any]], plan: dict[str, Any], has_audio: bool, *, requirements: list[dict[str, Any]] | None = None, mission: bool = False) -> list[str]:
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
    notices.append("이 보고서는 법률 자문이 아닙니다. 근거는 수집한 법령·판례 원문에 한정되며, 최종 판단과 책임은 게시하는 사람에게 있습니다.")
    return notices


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


def assemble(*, state: dict[str, Any], elapsed_sec: float, cost_usd: float, output: dict[str, Any], verification: list[dict[str, Any]], has_audio: bool, mission: bool = False) -> Report:
    plan = state["plan"]
    requirements = state.get("requirements") or []
    return Report(
        finished_at=now_iso(),
        elapsed_sec=round(elapsed_sec, 1),
        cost_usd=round(cost_usd, 5),
        output=OutputInfo(filename=output["filename"], size_bytes=output["sizeBytes"], codec=output["codec"]),
        verification=[VerificationRow.model_validate(v) for v in verification],
        script=build_script(plan, requirements, state.get("segments") or []),
        history=build_history(state.get("questions") or [], state.get("identity"), state.get("edits") or [], state.get("findings") or [], mission=mission),
        notices=build_notices(state.get("unresolved") or [], state.get("questions") or [], plan, has_audio, requirements=requirements, mission=mission),
        citations=collect_citations(plan, requirements, state.get("analyses") or []),
        issues=build_issues(state.get("analyses") or [], requirements, plan, state.get("questions") or [], state.get("unresolved") or []),
    )


def to_html(title: str, report: dict[str, Any], plan: dict[str, Any], requirements: list[dict[str, Any]]) -> str:
    """A self-contained HTML rendering of the report for reading and printing."""
    e = html.escape

    def table(headers: list[str], rows: list[list[str]]) -> str:
        head = "".join(f"<th>{e(h)}</th>" for h in headers)
        body = "".join("<tr>" + "".join(f"<td>{e(str(c))}</td>" for c in row) + "</tr>" for row in rows)
        return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"

    def items(values: list[str]) -> str:
        return "<ul>" + "".join(f"<li>{e(v)}</li>" for v in values) + "</ul>" if values else "<p>없음</p>"

    verdict = {"pass": "통과", "fail": "실패", "info": "참고"}
    authority = {1: "규범", 2: "해석", 3: "참고"}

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
            f"<h3>{e(section['id'])} {e(section['question'])}</h3>",
            # rules m1: the judgment is a sentence, and what stays unresolved about it is listed under it
            f"<p><strong>판단: {e(section['conclusion'])}</strong></p>" if section.get("conclusion") is not None else f"<p><strong>답: {e(ANSWER_LABEL.get(section['answer'], section['answer']))}</strong></p>",
            f"<p>{e(section['reasoning'])}</p>",
            *([f"<p>남은 한계</p>{items([LIMIT_LABEL.get(str(x.get('kind')), '판단의 한계') + ': ' + x['item'] + ' (이유: ' + x['why'] + ')' for x in section['limits']])}"] if section.get("limits") else []),
            *([f"<p>기댄 사실</p>{items(section['facts'])}"] if section.get("facts") else []),
            table(["등급", "출처", "쓰임", "메모"], [[authority[c["authority"]], c["label"], USE_LABEL.get(c.get("use") or "supports", c.get("use") or ""), remark(c)] for c in section.get("citations") or []]) if section.get("citations") else "<p>근거 없음</p>",
            f"<p>이 판단에 기댄 결정: {e(', '.join(decisions))}</p>" if decisions else "<p>이 판단에 직접 기댄 결정은 없습니다(사안의 설명).</p>",
        ])  # fmt: skip

    def uses(citation: dict[str, Any]) -> str:
        return " · ".join(f"{u['by']} {USE_LABEL.get(u['use'], u['use'])}" for u in citation.get("uses") or [])

    sections = [
        f"<h1>{e(title)} — 비식별화 보고서</h1>",
        f"<p>완료 {e(report['finishedAt'])} · 처리 시간 {report['elapsedSec']}초 · 비용 ${report['costUsd']:.3f} · 출력 {e(report['output']['filename'])} ({e(report['output']['codec'])})</p>",
        "<h2>초 단위 스크립트</h2>",
        table(["구간", "장면", "대상", "처리", "근거"], [[f"{timecode(r['start'])}–{timecode(r['end'])}", r["scene"], r["target"], r["treatment"], r["basis"]] for r in report["script"]]),
        "<h2>보호 요건</h2>",
        table(["ID", "요건", "대상", "근거"], [[r["id"], r["statement"], ", ".join(r["targets"]), "; ".join(c["label"] for c in r["citations"])] for r in requirements]),
        "<h2>결정</h2>",
        table(["ID", "대상", "처리", "충족 요건", "이유"], [[d["id"], d["targetLabel"], METHOD_LABEL[d["method"]], ", ".join(d["satisfies"]), d["rationale"]] for d in plan["decisions"]]),
        *(["<h2>쟁점별 분석</h2>", *(issue(s) for s in report["issues"])] if report.get("issues") else []),
        "<h2>출력 검증</h2>",
        table(["검사", "원본", "출력", "결과", "비고"], [[v["check"], v["original"], v["output"], verdict[v["verdict"]], v.get("note") or ""] for v in report["verification"]]),
        "<h2>질문 · 수정 · 감사 기록</h2>",
        items(report["history"]),
        "<h2>고지</h2>",
        items(report["notices"]),
        "<h2>인용</h2>",
        table(["등급", "종류", "출처", "쓰인 곳"], [[authority[c["authority"]], c["kind"], c["label"], uses(c)] for c in report["citations"]]),
    ]
    style = "body{font-family:-apple-system,'Apple SD Gothic Neo',sans-serif;max-width:960px;margin:32px auto;padding:0 16px;line-height:1.6;color:#1c2126}table{border-collapse:collapse;width:100%;margin:8px 0 24px;font-size:14px}th,td{border:1px solid #d5dade;padding:6px 8px;text-align:left;vertical-align:top}th{background:#f1f4f6}h2{margin-top:28px;font-size:18px}h3{margin:22px 0 4px;font-size:16px}"
    return f"<!doctype html><html lang=\"ko\"><head><meta charset=\"utf-8\"><title>{e(title)} 보고서</title><style>{style}</style></head><body>{''.join(sections)}</body></html>"
