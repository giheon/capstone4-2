"""The verification agent (part analyst.verifier; design 21 §8, stage 3).

Once a submission passes the code checks (core/analyst/agents/casework.py), a model of the auditor slot reads, for each
conclusion, the paragraphs it cites and says whether each one can be used the way it is: the same verdicts as the
precedent probe (ok, not in the text, reversed, someone else's words, facts that differ). A use it finds wrong
sends the submission back once with the paragraph's own sentence; the lead may correct it or resubmit as it was.
It never judges whether a conclusion is right, and it adds nothing to the result.

It is measured before it is run on the evaluation set: on the probe's labelled uses (how often it is right), and
on the final submissions of recorded runs (how often it would have sent one back, and whether rightly).
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from langchain_core.messages import HumanMessage
from pydantic import BaseModel, Field

from privframe.core.analyst import prompts
from privframe.core.infra.runtime import call_json, emit

OFF = "off"
CLAIMS = "claims-v1"
SLOT = "llm.auditor"
VERDICTS = ("ok", "not_in_text", "reversed", "wrong_speaker", "facts_differ")
DECISIONS = ("prec", "detc", "ppc", "expc")
MAX_CHECKS = 12  # authorities read in one call; judgments and decisions first, then the ones a conclusion rests on
MAX_PARAGRAPH = 1500


class CheckOut(BaseModel):
    analysis_id: str = Field(description="결론 ID (A-1 …)")
    evidence_id: str = Field(description="근거 ID")
    verdict: Literal["ok", "not_in_text", "reversed", "wrong_speaker", "facts_differ"]
    quote: str = Field(description="ok가 아니면 판정의 근거가 되는 원문 문장 그대로, ok면 빈 문자열")
    why_ko: str = Field(description="한 문장")


class VerifierOut(BaseModel):
    checks: list[CheckOut]


def checks_of(analyses: list[dict[str, Any]], evidence: dict[str, dict[str, Any]], text_of: Callable[[dict[str, Any]], tuple[str, str]]) -> list[dict[str, Any]]:
    """The authorities to read, at most MAX_CHECKS. `analyses` are in a neutral form: id, applicability, question,
    reasoning, authorities [{evidence_id, use, note, comparison}]. `text_of(item)` gives (paragraph, order line)."""
    rows = []
    for analysis in analyses:
        for authority in analysis.get("authorities") or []:
            item = evidence.get(authority["evidence_id"])
            if item is None:
                continue
            rows.append({"analysis": analysis, "authority": authority, "item": item})
    rows.sort(key=lambda r: (r["item"]["kind"] not in DECISIONS, r["authority"].get("use") != "supports"))
    out = []
    for row in rows[:MAX_CHECKS]:
        paragraph, order = text_of(row["item"])
        out.append({**row, "paragraph": paragraph[:MAX_PARAGRAPH], "order": order})
    return out


def material(case: str, checks: list[dict[str, Any]]) -> str:
    lines = []
    for check in checks:
        analysis, authority, item = check["analysis"], check["authority"], check["item"]
        comparison = authority.get("comparison") or {}
        compared = " · ".join(f"{name} {comparison[key]}" for key, name in (("issue_ko", "쟁점"), ("holding_ko", "결론"), ("material_facts_ko", "중요했던 사실"), ("same_ko", "같은 점"), ("different_ko", "다른 점"), ("quote", "인용")) if comparison.get(key))
        lines.append(prompts.VERIFY_CHECK.format(
            analysis=analysis["id"], applicability=analysis.get("applicability", ""), question=analysis.get("question", ""), reasoning=analysis.get("reasoning", ""),
            evidence=authority["evidence_id"], label=item.get("label") or "", use=prompts.VERIFY_USE.get(authority.get("use") or "supports", authority.get("use") or ""),
            note=f" · 메모: {authority['note']}" if authority.get("note") else "", comparison=f"\n  비교: {compared}" if compared else "",
            paragraph=check["paragraph"] or "(원문을 찾지 못함)", order=f"\n  {check['order']}" if check["order"] else "",
        ))  # fmt: skip
    return prompts.VERIFY_INPUT.format(case=case, checks="\n".join(lines))


def ask(services: Any, case: str, checks: list[dict[str, Any]], *, node: str, agent: str) -> list[dict[str, Any]]:
    """Every verdict of one call on what was read, [{analysis_id, evidence_id, verdict, quote, why_ko}]. Raises
    when the call fails (the measurement tools count that apart)."""
    wanted = {(c["analysis"]["id"], c["authority"]["evidence_id"]) for c in checks}
    out = call_json(services, SLOT, VerifierOut, [HumanMessage(prompts.VERIFY_PROMPT + "\n\n" + material(case, checks))], node=node, agent=agent, payload={"checks": sorted(wanted)}, max_tokens=3000)
    return [c.model_dump() for c in out.checks if (c.analysis_id, c.evidence_id) in wanted]


def verify(services: Any, case: str, checks: list[dict[str, Any]], *, node: str, agent: str) -> list[dict[str, Any]]:
    """The uses the model finds wrong. A failed call finds nothing (the submission goes on as the code checks
    left it)."""
    if not checks:
        return []
    try:
        return [c for c in ask(services, case, checks, node=node, agent=agent) if c["verdict"] != "ok"]
    except Exception as error:  # noqa: BLE001 - a check that could not run leaves the submission as the code checks left it
        emit("activity", text=f"근거 사용 검증을 하지 못했습니다: {type(error).__name__}: {str(error)[:120]}", tone="warn")
        return []


def returned_text(flagged: list[dict[str, Any]]) -> str:
    issues = [prompts.VERIFY_ISSUE.format(analysis=f["analysis_id"], evidence=f["evidence_id"], verdict=prompts.VERIFY_VERDICT_KO.get(f["verdict"], f["verdict"]), why=f["why_ko"], quote=f["quote"]) for f in flagged]
    return prompts.VERIFY_RETURNED.format(issues="\n".join(issues))


def from_submission(submission: dict[str, Any]) -> list[dict[str, Any]]:
    """The casework submission in the neutral form `checks_of` reads."""
    return [
        {"id": a["id"], "applicability": a.get("applicability"), "question": a.get("question_of_law", ""), "reasoning": a.get("reasoning_ko", ""),
         "authorities": [{"evidence_id": x["evidence_id"], "use": x.get("use"), "note": x.get("note_ko"), "comparison": x.get("comparison")} for x in a.get("authorities") or []]}
        for a in submission.get("analyses") or []
    ]  # fmt: skip


def from_contract(analyses: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A run's final analyses (the web contract's form, kept in the case state) in the neutral form."""
    out = []
    for a in analyses:
        authorities = []
        for c in a.get("citations") or []:
            comparison = c.get("comparison") or {}
            authorities.append({"evidence_id": c["id"], "use": c.get("use"), "note": c.get("note"), "comparison": {"issue_ko": comparison.get("issue", ""), "holding_ko": comparison.get("holding", ""), "material_facts_ko": comparison.get("facts", ""), "same_ko": comparison.get("same", ""), "different_ko": comparison.get("different", ""), "quote": comparison.get("quote", "")} if comparison else None})
        out.append({"id": a["id"], "applicability": a.get("applicability"), "question": a.get("question", ""), "reasoning": a.get("reasoning", ""), "authorities": authorities})
    return out


__all__ = ["CLAIMS", "OFF", "VerifierOut", "ask", "checks_of", "from_contract", "from_submission", "material", "returned_text", "verify"]
