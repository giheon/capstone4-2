"""The review guide written by a model (design 42): one explanation per judgment card, made from the analyst's own
material, shown beside the decisions on the review screen and reused word for word by the report.

What is settled is shown by code: the treatment with its scope and ranges, whether it is legally required or only
recommended, the documents with their dates, the user's answers and the analyst's limits. The model writes only the
sentences that join them, each with the ids it rests on. Deterministic checks catch an id outside the card, an
article or case number the card does not hold, a required/recommended word that contradicts the decision and a few
over-claims (ADR-0027). A card that fails is written once more with the problems; if it fails again, or the call
fails or runs out of time, sentences made by rule stand in, so the review is never held up. Whether a sentence is
faithful in meaning to what it cites is not checked.

A card is one masked target (its face and body decisions together) or the kept targets that share the analyses and
the reason they are kept on. Its material is hashed: a card whose material did not change after a re-analysis keeps
the text it had (stored in the case folder), and only the changed cards are written again.
"""
from __future__ import annotations

import contextvars
import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from privframe.core.contracts import METHOD_LABEL, SCOPE_LABEL
from privframe.core.infra.runtime import Services, activity, call_json
from privframe.core.infra.util import now_iso
from privframe.core.workflow import prompts

SLOT = "llm.review_guide"
PART = "review.guide"
SECTIONS = ("why", "exceptions", "residual", "if_changed", "check", "alternatives")
WIRE = {"if_changed": "ifChanged"}  # the other section names are the same on the wire
NECESSITY = {"required": "법적으로 필요한 처리", "recommended": "권고하는 처리"}
LIMIT_KIND = {"uncertainty": "해소하지 못한 불확실성", "assumption": "판단에 사용한 가정", "other": "판단의 한계"}
USE = {"supports": "뒷받침", "contrary": "반대 근거", "distinguished": "구별"}
AUTHORITY = {1: "규범", 2: "해석", 3: "참고"}
DATE_LABEL = {"effective_from": "시행", "promulgated_on": "공포", "decided_on": "선고", "published_at": "발행"}
COLLECTED_ON = "2026-11-13"  # the date the corpus list was collected (data/corpus, M4-1)
# what the screen and the report show for a section the card leaves empty: the material held nothing for it
EMPTY = {
    "exceptions": "분석에서 반대 근거나 예외 사정을 기록하지 않았습니다.",
    "residual": "분석에서 처리 범위 밖에 남는 식별 가능 단서를 기록하지 않았습니다.",
    "check": "이 판단에 남은 확인 사항이 없습니다.",
}
MAX_LINE = 220  # characters in one sentence
MAX_LINES = 6  # sentences in one section
WORKERS = 6


# ---------- what the model returns ----------


class GuideLine(BaseModel):
    text: str = Field(description=prompts.GUIDE_FIELDS["GuideLine"]["text"])
    refs: list[str] = Field(description=prompts.GUIDE_FIELDS["GuideLine"]["refs"])


class GuideCardOut(BaseModel):
    why: list[GuideLine] = Field(description=prompts.GUIDE_FIELDS["GuideCardOut"]["why"])
    exceptions: list[GuideLine] = Field(description=prompts.GUIDE_FIELDS["GuideCardOut"]["exceptions"])
    residual: list[GuideLine] = Field(description=prompts.GUIDE_FIELDS["GuideCardOut"]["residual"])
    if_changed: list[GuideLine] = Field(description=prompts.GUIDE_FIELDS["GuideCardOut"]["if_changed"])
    check: list[GuideLine] = Field(description=prompts.GUIDE_FIELDS["GuideCardOut"]["check"])
    alternatives: list[GuideLine] = Field(description=prompts.GUIDE_FIELDS["GuideCardOut"]["alternatives"])


class GuideSummaryOut(BaseModel):
    summary: list[GuideLine] = Field(description=prompts.GUIDE_FIELDS["GuideSummaryOut"]["summary"])


# ---------- the material: every id a card may cite, and the cards ----------


def digest(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def analysis_hash(state: dict[str, Any]) -> str:
    """What the explanations are written from: the analyses, what they require and keep, their limits and the answers.
    The report shows a guide only while this is unchanged (a re-analysis writes the guide again)."""
    answers = [{k: q.get(k) for k in ("id", "status", "answer", "answerText")} for q in state.get("questions") or []]
    return digest({"analyses": state.get("analyses") or [], "requirements": state.get("requirements") or [], "keeps": state.get("keeps"), "unresolved": state.get("unresolved") or [], "answers": answers})


def answer_text(question: dict[str, Any]) -> str:
    if question.get("status") == "deferred":
        return "나중에(답변하지 않음)"
    if question.get("answer") == "unknown":
        return "모름"
    if question.get("answer") == "other" and question.get("answerText"):
        return f"기타: {question['answerText']}"
    return next((o["label"] for o in question.get("options") or [] if o["value"] == question.get("answer")), str(question.get("answer") or ""))


def open_question(question: dict[str, Any]) -> bool:
    """An answer the analysis could not rest on: unknown, or left for later."""
    return question.get("status") == "deferred" or question.get("answer") == "unknown"


def doc_of(evidence_id: str) -> str:
    return evidence_id.split("#", 1)[0]


def date_text(dates: dict[str, str]) -> str:
    return " · ".join(f"{DATE_LABEL[k]} {v}" for k, v in dates.items() if k in DATE_LABEL and v)


class Material:
    """The case's analyses, decisions, answers and limits, numbered the way every card cites them: an analysis and a
    decision by its own id, a document by E1, E2 … in order of first use, a limit by L1, L2 … in the analyst's order
    and an answer by its question id."""

    def __init__(self, state: dict[str, Any], dates: dict[str, dict[str, str]] | None = None):
        self.state = state
        self.plan = state["plan"]
        self.analyses = {a["id"]: a for a in state.get("analyses") or []}
        self.requirements = {r["id"]: r for r in state.get("requirements") or []}
        self.keeps = {k["target"]: k for k in state.get("keeps") or []}
        self.targets = {t["id"]: t for t in state.get("targets") or []}
        self.questions = {q["id"]: q for q in state.get("questions") or [] if q.get("status") in ("answered", "deferred")}
        self.limits = {f"L{i + 1}": u for i, u in enumerate(state.get("unresolved") or [])}
        self.decisions = {d["id"]: d for d in self.plan.get("decisions") or []}
        self.evidence: dict[str, str] = {}  # evidence id → E-number
        self.citations: dict[str, dict[str, Any]] = {}  # E-number → the citation as first met
        for analysis in self.analyses.values():
            for citation in analysis.get("citations") or []:
                self._number(citation)
        for source in (*self.requirements.values(), *self.decisions.values()):
            for citation in source.get("citations") or []:
                self._number(citation)
        self.dates = dates or {}

    def _number(self, citation: dict[str, Any]) -> str:
        if citation["id"] not in self.evidence:
            ref = f"E{len(self.evidence) + 1}"
            self.evidence[citation["id"]] = ref
            self.citations[ref] = {k: v for k, v in citation.items() if k not in ("use", "note", "comparison")}
        return self.evidence[citation["id"]]

    # what a decision rests on

    def analyses_of(self, decision: dict[str, Any]) -> list[str]:
        ids = [a for r in decision.get("satisfies") or [] for a in (self.requirements.get(r) or {}).get("derivedFrom") or []]
        ids += decision.get("analysisIds") or ([decision["analysisId"]] if decision.get("analysisId") else [])
        return [a for a in dict.fromkeys(ids) if a in self.analyses]

    def reason_of(self, decision: dict[str, Any]) -> str:
        statements = [self.requirements[r]["statement"] for r in decision.get("satisfies") or [] if r in self.requirements and self.requirements[r].get("statement")]
        return decision.get("rationale") or " / ".join(dict.fromkeys(statements))

    def cues_of(self, decision: dict[str, Any]) -> list[str]:
        if decision["method"] == "keep":
            return list((self.keeps.get(decision["targetId"]) or {}).get("cues") or [])
        return list(dict.fromkeys(c for r in decision.get("satisfies") or [] for c in (self.requirements.get(r) or {}).get("cues") or []))

    def cards(self) -> list[dict[str, Any]]:
        """Masked targets one card each, in the order of the decisions; then the kept targets, grouped by the
        analyses and the reason they are kept on."""
        decisions = list(self.decisions.values())
        masked = list(dict.fromkeys(d["targetId"] for d in decisions if d["method"] != "keep"))
        cards: list[dict[str, Any]] = [{"kind": "mask", "decisions": [d for d in decisions if d["targetId"] == target]} for target in masked]
        groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
        for decision in decisions:
            if decision["targetId"] in masked:
                continue
            key = (tuple(self.analyses_of(decision)), decision.get("rationale") or "", tuple(self.cues_of(decision)))
            groups.setdefault(key, []).append(decision)
        cards += [{"kind": "keep", "decisions": group} for group in groups.values()]
        for number, card in enumerate(cards, start=1):
            card["id"] = f"G-{number}"
            card["bundle"] = self.bundle(card["kind"], card["decisions"])
        return cards

    def bundle(self, kind: str, decisions: list[dict[str, Any]]) -> dict[str, Any]:
        """Everything one card may be explained from, and nothing else. Its hash decides whether the card is written again."""
        targets = list(dict.fromkeys(d["targetId"] for d in decisions))
        analysis_ids = list(dict.fromkeys(a for d in decisions for a in self.analyses_of(d)))
        if not analysis_ids:  # nothing linked: the analyses that name these targets
            analysis_ids = [a for a, item in self.analyses.items() if set(item.get("targets") or []) & set(targets)]
        relied = list(dict.fromkeys(q for a in analysis_ids for q in self.analyses[a].get("dependsOnQuestions") or [] if q in self.questions))
        facts = [
            {"id": q["id"], "question": q["prompt"], "answer": answer_text(q), "relied": q["id"] in relied, "open": open_question(q), "about": [t for t in q.get("targets") or [] if t in targets]}
            for q in self.questions.values()
            if q["id"] in relied or set(q.get("targets") or []) & set(targets) or not q.get("targets")
        ]
        limits = [
            {"id": ref, "kind": LIMIT_KIND.get(str(u.get("kind")), "판단의 한계"), "statement": u.get("item") or "", "why": u.get("assumption") or ""}
            for ref, u in self.limits.items()
            if set(u.get("aboutTargets") or []) & set(targets) or set(u.get("aboutAnalyses") or []) & set(analysis_ids)
        ]
        return {
            "kind": kind,
            "names": self.names(),
            "targets": [{"id": t, "label": (self.targets.get(t) or {}).get("label", t)} for t in targets],
            "decisions": [
                {
                    "id": d["id"], "target": d["targetLabel"], "scope": SCOPE_LABEL.get(d["scope"], d["scope"]), "treatment": METHOD_LABEL.get(d["method"], d["method"]),
                    "necessity": NECESSITY.get(str(d.get("necessity"))) if d["method"] != "keep" else None, "ranges": ranges_text(d.get("ranges") or []),
                    "reason": self.reason_of(d), "cues": self.cues_of(d),
                }
                for d in decisions
            ],
            "analyses": [self._analysis(a) for a in analysis_ids],
            "facts": facts,
            "limits": limits,
        }  # fmt: skip

    def names(self) -> dict[str, str]:
        """Every target's id and the name the screen shows: the analyst writes ids, the user reads names."""
        return {t: item.get("label", t) for t, item in self.targets.items()}

    def _analysis(self, analysis_id: str) -> dict[str, Any]:
        a = self.analyses[analysis_id]
        authorities = []
        for citation in a.get("citations") or []:
            ref = self.evidence[citation["id"]]
            comparison = citation.get("comparison") or None
            authorities.append({"ref": ref, "label": citation["label"], "authority": AUTHORITY.get(citation.get("authority"), ""), "use": USE.get(citation.get("use") or "supports", citation.get("use") or ""), "application": citation.get("note") or "", "comparison": comparison})
        return {"id": analysis_id, "issue": a.get("question") or "", "conclusion": a.get("conclusion") or "", "grounds": a.get("reasoning") or "", "relied": [q for q in a.get("dependsOnQuestions") or [] if q in self.questions], "authorities": authorities}

    def overview(self) -> dict[str, Any]:
        """The case summary's material: every analysis in short, every decision and every limit."""
        return {
            "analyses": [{"id": a["id"], "issue": a.get("question") or "", "conclusion": a.get("conclusion") or ""} for a in self.analyses.values()],
            "decisions": [{"id": d["id"], "target": d["targetLabel"], "scope": SCOPE_LABEL.get(d["scope"], d["scope"]), "treatment": METHOD_LABEL.get(d["method"], d["method"]), "necessity": NECESSITY.get(str(d.get("necessity"))) if d["method"] != "keep" else None} for d in self.decisions.values()],
            "facts": [{"id": q["id"], "question": q["prompt"], "answer": answer_text(q), "open": open_question(q), "about": list(q.get("targets") or [])} for q in self.questions.values()],
            "names": self.names(),
            "limits": [{"id": ref, "kind": LIMIT_KIND.get(str(u.get("kind")), "판단의 한계"), "statement": u.get("item") or ""} for ref, u in self.limits.items()],
        }  # fmt: skip

    def refs(self) -> dict[str, dict[str, Any]]:
        """What each id stands for, for the screen and the report: a short label, and for a document its grade and dates."""
        out: dict[str, dict[str, Any]] = {}
        names = self.names()  # the analyst writes target ids; the user reads names
        for d in self.decisions.values():
            out[d["id"]] = {"kind": "decision", "label": f"{d['targetLabel']} {SCOPE_LABEL.get(d['scope'], d['scope'])} {METHOD_LABEL.get(d['method'], d['method'])}"}
        for a in self.analyses.values():
            out[a["id"]] = {"kind": "analysis", "label": named(a.get("question") or "", names)}
        for ref, citation in self.citations.items():
            dates = self.dates.get(doc_of(citation["id"])) or {}
            out[ref] = {"kind": "evidence", "label": citation["label"], "evidenceId": citation["id"], "authority": citation.get("authority"), "type": citation.get("kind"), **({"dates": date_text(dates)} if date_text(dates) else {})}
        for q in self.questions.values():
            out[q["id"]] = {"kind": "answer", "label": named(f"{q['prompt']} → {answer_text(q)}", names)}
        for ref, u in self.limits.items():
            out[ref] = {"kind": "limit", "label": named(f"{LIMIT_KIND.get(str(u.get('kind')), '판단의 한계')}: {u.get('item') or ''}", names)}
        return out


def ranges_text(ranges: list[Any]) -> str:
    return ", ".join(f"{float(a):.1f}~{float(b):.1f}초" for a, b in ranges) or "구간 없음"


def card_ids(bundle: dict[str, Any]) -> set[str]:
    return {d["id"] for d in bundle["decisions"]} | {a["id"] for a in bundle["analyses"]} | {x["ref"] for a in bundle["analyses"] for x in a["authorities"]} | {f["id"] for f in bundle["facts"]} | {u["id"] for u in bundle["limits"]}


# ---------- the material as the model reads it ----------


def render(bundle: dict[str, Any]) -> str:
    kept = bundle["kind"] == "keep"
    lines = [f"[판단 카드] {'같은 이유로 유지하는 대상' if kept else '모자이크하는 대상'}: " + ", ".join(f"{t['id']}({t['label']})" for t in bundle["targets"])]
    lines += ["", "[대상 이름] 사용자에게는 오른쪽 이름으로 적을 것", *(f"- {t} = {label}" for t, label in (bundle.get("names") or {}).items()), "", "[처리 판단]"]
    for d in bundle["decisions"]:
        head = f"- {d['id']} · {d['target']} · {d['scope']} {d['treatment']}" + (f" · {d['necessity']}" if d.get("necessity") else "") + f" · 처리 구간 {d['ranges']}"
        lines += [head, f"  처리 판단의 이유: {d['reason'] or '기록하지 않음'}", f"  분석가가 고려한 식별 가능 단서: {', '.join(d['cues']) if d['cues'] else '기록하지 않음'}"]
    lines += ["", "[쟁점별 법적 분석]"]
    for a in bundle["analyses"]:
        lines += [f"- {a['id']} · 법적 쟁점: {a['issue']}", f"  결론: {a['conclusion'] or '기록하지 않음'}", f"  판단 논리: {a['grounds'] or '기록하지 않음'}", f"  판단에 사용한 사용자 답변: {', '.join(a['relied']) if a['relied'] else '기록하지 않음'}", "  법적 근거:"]
        for x in a["authorities"]:
            lines += [f"  - {x['ref']} · {x['label']} · {x['authority']} · {x['use']}", f"    근거별 적용: {x['application'] or '기록하지 않음'}"]
            c = x.get("comparison") or {}
            if any(c.values()):
                parts = [("쟁점", c.get("issue")), ("판시", c.get("holding")), ("중요한 사실", c.get("facts")), ("같은 점", c.get("same")), ("다른 점", c.get("different")), ("원문 인용", c.get("quote"))]
                lines.append("    판례 비교: " + " · ".join(f"{k} {v}" for k, v in parts if v))
        if not a["authorities"]:
            lines.append("  - 기록하지 않음")
    if not bundle["analyses"]:
        lines.append("- 이 처리 판단에 연결된 쟁점별 법적 분석 없음")
    lines += ["", "[사실관계: 사용자 답변]"]
    for f in bundle["facts"]:
        about = f"대상 {', '.join(f['about'])}" if f["about"] else "사안 전체"
        lines.append(f"- {f['id']} · {about} · \"{f['question']}\" → {f['answer']}" + (" (분석이 판단에 사용함)" if f["relied"] else ""))
    if not bundle["facts"]:
        lines.append("- 이 카드와 관련된 사용자 답변 없음")
    lines += ["", "[해소하지 못한 불확실성 · 판단에 사용한 가정 · 판단의 한계]"]
    lines += [f"- {u['id']} · {u['kind']}: {u['statement']} (이유: {u['why'] or '기록하지 않음'})" for u in bundle["limits"]] or ["- 이 카드와 관련된 항목 없음"]
    return "\n".join(lines)


def render_overview(overview: dict[str, Any]) -> str:
    lines = ["[대상 이름] 사용자에게는 오른쪽 이름으로 적을 것", *(f"- {t} = {label}" for t, label in (overview.get("names") or {}).items()), "", "[쟁점별 법적 분석]", *(f"- {a['id']} · 법적 쟁점: {a['issue']} / 결론: {a['conclusion'] or '기록하지 않음'}" for a in overview["analyses"])]
    lines += ["", "[처리 판단]", *(f"- {d['id']} · {d['target']} · {d['scope']} {d['treatment']}" + (f" · {d['necessity']}" if d.get("necessity") else "") for d in overview["decisions"])]
    lines += ["", "[사실관계: 사용자 답변]", *(f"- {f['id']} · {'대상 ' + ', '.join(f['about']) if f['about'] else '사안 전체'} · \"{f['question']}\" → {f['answer']}" for f in overview["facts"])] if overview["facts"] else []
    lines += ["", "[해소하지 못한 불확실성 · 판단에 사용한 가정 · 판단의 한계]", *(f"- {u['id']} · {u['kind']}: {u['statement']}" for u in overview["limits"])] if overview["limits"] else []
    return "\n".join(lines)


# ---------- checks ----------

ID_IN_TEXT = re.compile(r"(?<![A-Za-z0-9])(?:[ADG]-\d+|[ELQ]\d+)(?![A-Za-z0-9])")
ARTICLE = re.compile(r"제\s?\d+\s?조(?:\s?의\s?\d+)?")
CASE_NUMBER = re.compile(r"\d{2,4}\s?(?:가합|가단|가소|구합|구단|고합|고단|헌마|헌바|헌가|헌라|카합|카단|재다|나|다|누|두|노|도|므|르|머|허|후)\s?\d{1,7}")
FORBIDDEN = (
    (re.compile(r"법적(?:으로)?\s?문제가?\s?(?:없|되지\s?않)"), "법적 문제가 없다는 단정"),
    (re.compile(r"충족하지\s?못(?:합니다|하게\s?됩니다|함|한다)"), "요건을 충족하지 못한다는 단정"),
    (re.compile(r"반대\s?(?:근거|사정|판례)[^.]*?(?:없습니다|없음|없다|없어|없으)"), "반대 근거가 없다는 단정(분석에서 기록하지 않았다고 적을 것)"),
)
IDENTIFIES = re.compile(r"식별(?:할\s?수\s?있(?:습니다|음|다(?=[.\s,]|$))|이?\s?가능(?:합니다|함|하다(?=[.\s,]|$)))")
SAYS_REQUIRED = re.compile(r"법적으로\s?필요(?![^.]*?(?:않|아닙|아님|아니|아닌|없))")
# "권고" as the treatment's class (권고하는 처리, 모자이크를 권고), not advice the analysis gave (재검토를 권고, 확인을 권고)
SAYS_RECOMMENDED = re.compile(r"(?:권고(?:하는|한|된)?\s?처리|(?:모자이크|처리)(?:를|을|는|은)?\s?권고)(?![^.]*?(?:않|아닙|아님|아니|아닌|없))")


def squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def target_ids(names: dict[str, str]) -> re.Pattern[str] | None:
    """Target ids as the analyst writes them ("person-1", and "person-1, 3" shortened): the user reads names."""
    prefixes = sorted({re.sub(r"[-_]?\d+$", "", t) for t in names if re.search(r"\d$", t)} - {""}, key=len, reverse=True)
    return re.compile(r"(?<![A-Za-z])(?:" + "|".join(re.escape(p) for p in prefixes) + r")[-_]?\d+") if prefixes else None


def check_lines(section: str, lines: list[GuideLine], allowed: set[str], material_text: str, names: dict[str, str] | None = None) -> list[str]:
    issues: list[str] = []
    ids = target_ids(names or {})
    if len(lines) > MAX_LINES:
        issues.append(f"{section}: 문장이 {len(lines)}개임(최대 {MAX_LINES}개).")
    for line in lines:
        text = line.text.strip()
        where = f"{section} \"{text[:40]}\""
        if not text:
            issues.append(f"{section}: 빈 문장이 있음.")
            continue
        if len(text) > MAX_LINE:
            issues.append(f"{where}: {len(text)}자임(최대 {MAX_LINE}자).")
        if not line.refs:
            issues.append(f"{where}: refs가 비어 있음.")
        unknown = [r for r in line.refs if r not in allowed]
        if unknown:
            issues.append(f"{where}: 주어지지 않은 ID {unknown}를 참조함.")
        if ID_IN_TEXT.search(text):
            issues.append(f"{where}: 문장 안에 ID를 적음(ID는 refs에만 적을 것).")
        if ids is not None and ids.search(text):
            issues.append(f"{where}: 대상을 ID로 적음(대상 이름표의 이름으로 적을 것).")
        for pattern in (ARTICLE, CASE_NUMBER):
            for found in pattern.findall(text):
                if squash(found) not in material_text:
                    issues.append(f"{where}: 재료에 없는 '{found}'를 적음.")
        for pattern, label in FORBIDDEN:
            if pattern.search(text):
                issues.append(f"{where}: {label}.")
    return issues


def check_card(out: GuideCardOut, bundle: dict[str, Any]) -> list[str]:
    """What the checks can promise (design 42 §5): no id outside the card, no article or case number outside its
    material, no required/recommended word against the decision, none of the over-claims, and a shape the screen
    can show. Faithfulness in meaning is not among them."""
    allowed = card_ids(bundle)
    material_text = squash(render(bundle))
    decisions = {d["id"]: d for d in bundle["decisions"]}
    relied = {q for a in bundle["analyses"] for q in a["relied"]}
    facts = {f["id"] for f in bundle["facts"]}
    issues: list[str] = []
    if not out.why:
        issues.append("why: 비어 있음(2~4문장으로 작성할 것).")
    for section in SECTIONS:
        lines = getattr(out, section)
        issues += check_lines(section, lines, allowed, material_text, bundle.get("names"))
        for line in lines:
            text = line.text
            if section == "why":
                borrowed = [r for r in line.refs if r in facts and r not in relied]
                if borrowed:
                    issues.append(f"why \"{text[:40]}\": 분석이 판단에 사용하지 않은 사용자 답변 {borrowed}를 why에서 참조함(check에서 다룰 것).")
            if section == "residual" and IDENTIFIES.search(text):
                issues.append(f"residual \"{text[:40]}\": 단서로 식별할 수 있다고 단정함.")
            named = [decisions[r] for r in line.refs if r in decisions] or list(decisions.values())
            kinds = {d.get("necessity") for d in named}
            if not any(kinds):
                kinds = {d.get("necessity") for d in decisions.values()}
            if any(kinds) or bundle["kind"] == "keep":
                if SAYS_REQUIRED.search(text) and NECESSITY["required"] not in kinds:
                    issues.append(f"{section} \"{text[:40]}\": 법적으로 필요한 처리가 아닌 처리 판단을 법적으로 필요하다고 적음.")
                if SAYS_RECOMMENDED.search(text) and NECESSITY["recommended"] not in kinds:
                    issues.append(f"{section} \"{text[:40]}\": 권고하는 처리가 아닌 처리 판단을 권고라고 적음.")
    covered = {r for line in out.if_changed for r in line.refs}
    missing = [d for d in decisions if d not in covered]
    if missing:
        issues.append(f"if_changed: 처리 판단 {missing}를 참조하지 않음(이 카드의 처리 판단을 모두 참조할 것).")
    return issues


def check_summary(out: GuideSummaryOut, overview: dict[str, Any], allowed: set[str]) -> list[str]:
    issues = check_lines("summary", out.summary, allowed, squash(render_overview(overview)), overview.get("names"))
    if not 2 <= len(out.summary) <= MAX_LINES:
        issues.append(f"summary: {len(out.summary)}문장임(3~4문장으로 작성할 것).")
    return issues


# ---------- sentences made by rule (the stand-in) ----------


def if_changed_rule(decision: dict[str, Any]) -> str:
    """What changing a decision means, without claiming what the audit will find (design 42 §1 ④)."""
    if decision["treatment"] == METHOD_LABEL["keep"]:
        return "분석은 이 대상을 유지로 판단했습니다. 모자이크를 추가하는 처리안은 분석에서 판단하지 않았습니다. 모자이크한 만큼 영상의 쓸모는 줄어듭니다."
    if decision.get("necessity") == NECESSITY["recommended"]:
        return f"{decision['scope']} 모자이크는 권고하는 처리이며, 법적으로 필요한 처리로 판단한 것은 아닙니다. 풀거나 구간을 줄일지는 처리 판단의 이유를 보고 정할 수 있습니다."
    if decision.get("necessity") == NECESSITY["required"]:
        return f"{decision['scope']} 모자이크는 분석이 법적으로 필요하다고 판단한 처리입니다. 풀거나 구간을 줄이면 감사 단계에서 요건 충족을 다시 확인합니다."
    return f"{decision['scope']} 모자이크를 풀거나 구간을 줄이면 감사 단계에서 요건 충족을 다시 확인합니다."


def named(text: str, names: dict[str, str]) -> str:
    """The analyst's words with each target id replaced by the name the user sees."""
    for target in sorted(names, key=len, reverse=True):
        text = re.sub(rf"(?<![A-Za-z0-9]){re.escape(target)}(?![0-9])", names[target], text)
    return text


def rule_card(bundle: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """The card in the analyst's own words where the model's text did not pass: conclusions, the authorities it set
    apart, the cues it weighed, the limits and the open answers. Nothing is joined that the analyst did not join."""
    why = [{"text": a["conclusion"], "refs": [a["id"]]} for a in bundle["analyses"] if a["conclusion"]]
    if not why:
        why = [{"text": d["reason"], "refs": [d["id"]]} for d in bundle["decisions"] if d["reason"]]
    exceptions = []
    for a in bundle["analyses"]:
        for x in a["authorities"]:
            different = (x.get("comparison") or {}).get("different")
            if x["use"] in (USE["contrary"], USE["distinguished"]):
                exceptions.append({"text": f"{x['label']}: {x['use']}" + (f" — {x['application']}" if x["application"] else ""), "refs": [x["ref"], a["id"]]})
            elif different:
                exceptions.append({"text": f"{x['label']}와(과) 다른 점: {different}", "refs": [x["ref"], a["id"]]})
    cues = list(dict.fromkeys(c for d in bundle["decisions"] for c in d["cues"]))
    residual = [{"text": f"분석가가 고려한 식별 가능 단서: {', '.join(cues)}.", "refs": [d["id"] for d in bundle["decisions"]]}] if cues else []
    if_changed = [{"text": if_changed_rule(d), "refs": [d["id"]]} for d in bundle["decisions"]]
    if bundle["kind"] == "keep" and len(if_changed) > 1:  # one sentence for the group, not one per kept target
        if_changed = [{"text": if_changed[0]["text"], "refs": [d["id"] for d in bundle["decisions"]]}]
    check = [{"text": f"{u['kind']}: {u['statement']}", "refs": [u["id"]]} for u in bundle["limits"]]
    check += [{"text": f"\"{f['question']}\"의 사용자 답변이 {f['answer']}입니다. 답변을 고치면 분석을 다시 합니다.", "refs": [f["id"]]} for f in bundle["facts"] if f["open"]]
    names = bundle.get("names") or {}
    sections = {"why": why, "exceptions": exceptions, "residual": residual, "if_changed": if_changed, "check": check, "alternatives": []}
    return {name: [{**line, "text": named(line["text"], names)} for line in lines] for name, lines in sections.items()}


def rule_summary(overview: dict[str, Any]) -> list[dict[str, Any]]:
    decisions = overview["decisions"]
    masked = [d for d in decisions if d["treatment"] != METHOD_LABEL["keep"]]
    required = sum(1 for d in masked if d.get("necessity") == NECESSITY["required"])
    recommended = sum(1 for d in masked if d.get("necessity") == NECESSITY["recommended"])
    lines = [{"text": f"분석은 법적 쟁점 {len(overview['analyses'])}건을 다뤘습니다.", "refs": [a["id"] for a in overview["analyses"]]}]
    kinds = f" (법적으로 필요한 처리 {required}건 · 권고하는 처리 {recommended}건)" if required or recommended else ""
    lines.append({"text": f"처리 판단 {len(decisions)}건 중 모자이크는 {len(masked)}건{kinds}이고, 나머지는 유지입니다.", "refs": [d["id"] for d in decisions]})
    if overview["limits"]:
        lines.append({"text": f"해소하지 못한 불확실성 · 판단에 사용한 가정 · 판단의 한계가 {len(overview['limits'])}건 있습니다. 아래 우선 확인 사항을 보세요.", "refs": [u["id"] for u in overview["limits"]]})
    return lines


# ---------- writing ----------


def _wire(sections: dict[str, list[Any]]) -> dict[str, list[dict[str, Any]]]:
    return {WIRE.get(name, name): [line if isinstance(line, dict) else line.model_dump() for line in sections.get(name) or []] for name in SECTIONS}


def _system(services: Services) -> SystemMessage:
    if services.part(SLOT).candidate.adapter == "anthropic":  # the instructions are the same for every card: cached after the first
        return SystemMessage(content=[{"type": "text", "text": prompts.GUIDE_SYSTEM, "cache_control": {"type": "ephemeral"}}])
    return SystemMessage(content=prompts.GUIDE_SYSTEM)


def _options(services: Services) -> dict[str, Any]:
    options = services.profile.parts[PART].candidate.options if PART in services.profile.parts else {}
    return {"effort": options.get("effort"), "timeout_s": float(options.get("timeout_s", 90))}


def write_card(services: Services, bundle: dict[str, Any]) -> dict[str, Any]:
    """One card: written, checked, written once more with the problems, and made by rule if it still fails."""
    text = prompts.GUIDE_CARD.format(bundle=render(bundle))
    issues: list[str] = []
    previous = ""
    tried: list[dict[str, Any]] = []  # every output and what the checks found, kept beside the case (review-guide/attempts.json)
    for attempt in range(2):
        body = text if attempt == 0 else text + prompts.GUIDE_RETRY.format(previous=previous, issues="\n".join(f"- {i}" for i in issues))
        try:
            out = call_json(services, SLOT, GuideCardOut, [_system(services), HumanMessage(content=body)], node="review_guide", agent="review_guide", payload=bundle, max_tokens=4000, **_options(services))
        except Exception as error:  # noqa: BLE001 - a failed call leaves the card to the rule text, never the review
            return {"sections": _wire(rule_card(bundle)), "status": "rule", "issues": [*issues, f"호출 실패: {error}"[:300]], "attempts": tried}
        issues = check_card(out, bundle)
        tried.append({"output": out.model_dump(), "issues": issues})
        if not issues:
            return {"sections": _wire(out.model_dump()), "status": "model" if attempt == 0 else "rewritten", "issues": [], "attempts": tried}
        previous = json.dumps(out.model_dump(), ensure_ascii=False)
    return {"sections": _wire(rule_card(bundle)), "status": "rule", "issues": issues, "attempts": tried}


def write_summary(services: Services, overview: dict[str, Any], allowed: set[str]) -> dict[str, Any]:
    text = prompts.GUIDE_SUMMARY.format(overview=render_overview(overview))
    issues: list[str] = []
    previous = ""
    tried: list[dict[str, Any]] = []
    for attempt in range(2):
        body = text if attempt == 0 else text + prompts.GUIDE_RETRY.format(previous=previous, issues="\n".join(f"- {i}" for i in issues))
        try:
            out = call_json(services, SLOT, GuideSummaryOut, [_system(services), HumanMessage(content=body)], node="review_guide", agent="review_guide", payload=overview, max_tokens=2000, **_options(services))
        except Exception as error:  # noqa: BLE001
            return {"lines": rule_summary(overview), "status": "rule", "issues": [*issues, f"호출 실패: {error}"[:300]], "attempts": tried}
        issues = check_summary(out, overview, allowed)
        tried.append({"output": out.model_dump(), "issues": issues})
        if not issues:
            return {"lines": [line.model_dump() for line in out.summary], "status": "model" if attempt == 0 else "rewritten", "issues": [], "attempts": tried}
        previous = json.dumps(out.model_dump(), ensure_ascii=False)
    return {"lines": rule_summary(overview), "status": "rule", "issues": issues, "attempts": tried}


def prompt_digest(services: Services) -> str:
    candidate = services.part(SLOT).candidate
    return digest([prompts.GUIDE_SYSTEM, prompts.GUIDE_CARD, prompts.GUIDE_SUMMARY, prompts.GUIDE_RETRY, prompts.GUIDE_FIELDS, candidate.id, candidate.ref, _options(services)])


def corpus_dates(services: Services, evidence_ids: list[str]) -> dict[str, dict[str, str]]:
    """The dates the corpus registry holds for the documents cited (core/rag is only read)."""
    wanted = {doc_of(e) for e in evidence_ids}
    try:
        return {r.doc_id: dict(r.dates) for r in services.store.records() if r.doc_id in wanted and r.dates}
    except Exception:  # noqa: BLE001 - no registry (a fixture workspace): the dates are left out
        return {}


FIRST_MAX = 4


def first_checks(cards: list[dict[str, Any]], material: Material) -> list[dict[str, Any]]:
    """What to look at first, gathered from every card: each limit and open answer once, with the card it is on.
    Limits about no card's targets or analyses are added in the analyst's words. The analyst's limits come first,
    then the answers to check, a model's sentence before the analyst's own words of the same rank; the rest only when
    there is neither; at most FIRST_MAX lines (the cards keep every one)."""
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for card in cards:
        for line in card["sections"]["check"]:
            keys = sorted(r for r in line["refs"] if r in material.limits or r in material.questions) or [line["text"]]
            if all(k in seen for k in keys):
                continue
            seen.update(keys)
            out.append({**line, "card": card["id"], "raw": card.get("status") == "rule"})
    for ref, u in material.limits.items():
        if ref not in seen:
            seen.add(ref)
            out.append({"text": named(f"{LIMIT_KIND.get(str(u.get('kind')), '판단의 한계')}: {u.get('item') or ''}", material.names()), "refs": [ref], "raw": True})
    rank = lambda line: (0 if any(r in material.limits for r in line["refs"]) else 1 if any(r in material.questions for r in line["refs"]) else 2, line["raw"])  # noqa: E731
    ranked = sorted(out, key=rank)
    # a card's follow-up sentence (no limit, no answer behind it) stays on its card when there is anything else to list
    if any(rank(line)[0] < 2 for line in ranked):
        ranked = [line for line in ranked if rank(line)[0] < 2]
    return [{k: v for k, v in line.items() if k != "raw"} for line in ranked[:FIRST_MAX]]


def write_guide(state: dict[str, Any], services: Services, workdir: Path | None) -> dict[str, Any]:
    """The guide of the plan in `state`: its cards (written in parallel within a time limit), the case summary,
    what to look at first, what every id stands for and what it was all written from."""
    evidence_ids = [c["id"] for a in state.get("analyses") or [] for c in a.get("citations") or []]
    material = Material(state, corpus_dates(services, evidence_ids))
    cards = material.cards()
    prompt = prompt_digest(services)
    store = (workdir / "review-guide" / "cards.json") if workdir is not None else None
    cache: dict[str, Any] = json.loads(store.read_text(encoding="utf-8")) if store is not None and store.exists() else {}
    deadline = float((services.profile.parts[PART].candidate.options if PART in services.profile.parts else {}).get("deadline_s", 150))
    overview = material.overview()
    allowed = set(material.refs())
    for card in cards:
        card["hash"] = digest([card["bundle"], prompt])
    fresh = [card for card in cards if card["hash"] not in cache]
    activity(f"검토 안내를 쓰고 있습니다: 판단 카드 {len(cards)}장" + (f" 중 {len(fresh)}장을 새로 씁니다" if len(fresh) != len(cards) else "") + ".")
    pool = ThreadPoolExecutor(max_workers=WORKERS)
    jobs = {pool.submit(contextvars.copy_context().run, write_card, services, card["bundle"]): card for card in fresh}
    summary_key = digest([overview, prompt])
    summary_job = pool.submit(contextvars.copy_context().run, write_summary, services, overview, allowed) if summary_key not in cache else None
    done, _ = wait([*jobs, *([summary_job] if summary_job else [])], timeout=deadline)
    pool.shutdown(wait=False, cancel_futures=True)
    for job, card in jobs.items():
        if job in done and job.exception() is None:
            card.update(job.result())
            if card["status"] != "rule":
                cache[card["hash"]] = {"sections": card["sections"], "status": card["status"]}
        else:
            card.update(sections=_wire(rule_card(card["bundle"])), status="rule", issues=[f"시간 상한 {deadline:.0f}초 안에 끝나지 않음"])
    for card in cards:
        if card["hash"] in cache and "sections" not in card:
            card.update(sections=cache[card["hash"]]["sections"], status=cache[card["hash"]]["status"], issues=[], reused=True)
    if summary_job is None:
        summary = {**cache[summary_key], "reused": True}
    elif summary_job in done and summary_job.exception() is None:
        summary = summary_job.result()
        if summary["status"] != "rule":
            cache[summary_key] = {"lines": summary["lines"], "status": summary["status"]}
    else:
        summary = {"lines": rule_summary(overview), "status": "rule", "issues": [f"시간 상한 {deadline:.0f}초 안에 끝나지 않음"]}
    attempts = {card["id"]: card.pop("attempts") for card in cards if card.get("attempts")}
    if summary.get("attempts"):
        attempts["summary"] = summary["attempts"]
    summary = {k: v for k, v in summary.items() if k != "attempts"}
    if store is not None:
        store.parent.mkdir(parents=True, exist_ok=True)
        store.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
        if attempts:  # what the model wrote this time, passed or not: the text behind a rule stand-in is otherwise lost
            (store.parent / "attempts.json").write_text(json.dumps(attempts, ensure_ascii=False, indent=1), encoding="utf-8")
    wire_cards = [
        {
            "id": card["id"], "kind": card["kind"], "targets": card["bundle"]["targets"], "decisionIds": [d["id"] for d in card["decisions"]],
            "analysisIds": [a["id"] for a in card["bundle"]["analyses"]], "evidence": list(dict.fromkeys(x["ref"] for a in card["bundle"]["analyses"] for x in a["authorities"])),
            "cues": list(dict.fromkeys(c for d in card["bundle"]["decisions"] for c in d["cues"])), "sections": card["sections"], "status": card["status"],
            **({"issues": card["issues"]} if card.get("issues") else {}), **({"reused": True} if card.get("reused") else {}), "hash": card["hash"],
        }
        for card in cards
    ]  # fmt: skip
    written = sum(1 for c in wire_cards if c["status"] != "rule")
    candidate = services.part(SLOT).candidate
    return {
        "version": 1,
        "summary": summary,
        "first": first_checks(wire_cards, material),
        "cards": wire_cards,
        "refs": material.refs(),
        "empty": EMPTY,
        "collectedOn": COLLECTED_ON,
        "basis": {"analysisHash": analysis_hash(state), "planVersion": state["plan"].get("version", 1), "createdAt": now_iso(), "model": candidate.label, "modelId": candidate.id, "prompt": prompt},
        "counts": {"cards": len(wire_cards), "model": written, "rule": len(wire_cards) - written, "reused": sum(1 for c in wire_cards if c.get("reused"))},
    }  # fmt: skip


def recommended(plan: dict[str, Any]) -> dict[str, Any]:
    """The decisions as the review guide first showed them, before the user's review and the audit change them."""
    keys = ("id", "targetId", "targetLabel", "scope", "method", "shape", "ranges", "necessity", "satisfies", "analysisIds", "analysisId")
    return {"planVersion": plan.get("version", 1), "decisions": [{k: d[k] for k in keys if d.get(k) is not None} for d in plan.get("decisions") or []]}


def model_on(services: Services) -> bool:
    part = services.profile.parts.get(PART)
    return part is not None and part.candidate.id != "rule"


__all__ = ["EMPTY", "GuideCardOut", "GuideLine", "GuideSummaryOut", "Material", "analysis_hash", "check_card", "check_summary", "model_on", "recommended", "render", "rule_card", "write_guide"]
