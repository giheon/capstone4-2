"""The analyst harness's completion controls (design 44, catalog slot analyst.harness): pure functions outside the
agent framework, so the same checks run on a live run's messages and on a saved case's events.

- K checks (`check`): computed again on every submission that passed the format check, from what the code knows
  — the tool record, the evidence register (what was opened) and the questions with their answers. Whether a
  judgment is right is not looked at.
  K1  a question round whose answers came back (at least one answer that is not 나중에) is followed by a search that
      returned at least one chunk or a reading that returned a page;
  K2  every analysis that cites authorities cites at least one from a document that was opened;
  K3  every answer that is not confirmed (모름, 나중에) appears by its question id in an analysis's or a limit's
      question_ids, and an analysis that lists one has a limit about it that lists the same question id.
- The status notice (`status_note`): after a question round, once — the answers as confirmed or not, the documents
  opened, how many evidence ids are registered, and what is left of the run's limits. Nothing else.
- D, the completion grader (`packet`, `read_grade`): a model grades the submission against a rubric taken from the
  m2a prompt (M44_RUBRIC, frozen before stage D) on a packet the code builds — the first message as sent, every
  question and answer, the research log, the originals, the submission. No gold. It writes gaps only; a gap that
  names a treatment or a conclusion is held back (`directive`). One return, then one re-grade that returns nothing.
- D′, the evidence supervisor (design 45, rubric m2a-evidence-v1: `read_evidence_grade`, `read_regrade`): C4 · C5
  only, each 충족 / 확인 불가 / 미충족; only a 미충족 gap goes back, framed as an issue to check against the
  originals; a gap about questions or what is left of the run's limits is held back like a directive. The re-grade
  looks only at whether each first gap was resolved (or answered with a reason) and finds nothing new.
- B′ (design 45): the same K checks without K2 (`check(..., skip=("K2",))`).

The texts are in core/analyst/prompts.py (M44_*), in the terms of design 35 appendix B.0.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field

from privframe.core.analyst import prompts

SEARCH, READ, ASK = "search_law", "get_document", "ask_user"
UNCONFIRMED_ANSWERS = ("unknown",)  # an answer that confirms nothing; a deferred question (나중에) is the other case


@dataclass(frozen=True)
class Step:
    """One tool result, in the order the run got them."""

    tool: str
    ok: bool  # a search that returned at least one chunk, a reading that returned a page, a question round delivered
    round: int | None = None  # ask_user: the question round it delivered


@dataclass(frozen=True)
class Record:
    """What the checks read: the tool results in order, the stored questions and the evidence register."""

    steps: list[Step]
    questions: list[dict[str, Any]]
    evidence: dict[str, dict[str, Any]] = field(default_factory=dict)

    def opened_docs(self) -> set[str]:
        return {str(item.get("doc_id")) for item in self.evidence.values() if item.get("opened")}

    def answered_round(self, number: int) -> list[dict[str, Any]]:
        """The questions of a round that have an answer (not deferred)."""
        return [q for q in self.questions if q.get("round") == number and q.get("status") == "answered"]


@dataclass(frozen=True)
class Gap:
    """One thing a check found, as the analyst reads it and as the records keep it."""

    check: str  # K1 · K2 · K3
    text: str
    about: dict[str, Any]

    def wire(self) -> dict[str, Any]:
        return {"check": self.check, "text": self.text, **self.about}


# ---------- the record ----------


def record_from_messages(messages: list[Any], questions: list[dict[str, Any]], evidence: dict[str, dict[str, Any]]) -> Record:
    """The record of a live run from its messages (ToolMessage name, status and the counts the tools attach)."""
    steps: list[Step] = []
    for message in messages:
        if getattr(message, "type", None) != "tool":
            continue
        name, extra = message.name, message.additional_kwargs or {}
        failed = message.status == "error" or extra.get("blocked")
        if name == SEARCH:
            steps.append(Step(SEARCH, not failed and int(extra.get("chunks", 0)) > 0))
        elif name == READ:
            steps.append(Step(READ, not failed and extra.get("doc") is not None))  # an outline names no document read
        elif name == ASK:
            number = extra.get("round")
            steps.append(Step(ASK, not failed and number is not None, int(number) if number is not None else None))
        else:
            steps.append(Step(str(name), not failed))
    return Record(steps, list(questions), dict(evidence))


HITS = re.compile(r"—\s*(\d+)건")
NOT_RUN = ("호출이 실행되지 않음", "검색 결과가 없음", "법률 검색 실패", "문헌 열람 실패")


def record_from_events(events: list[dict[str, Any]], questions: list[dict[str, Any]], evidence: dict[str, dict[str, Any]], *, agent: str = "legal_analyst", until: str | None = None) -> Record:
    """The record of a saved case from its events (the analyst's tool results), up to the tool call `until`.
    A run in the evaluation starts without questions, so the n-th delivered question round is round n."""
    steps: list[Step] = []
    rounds = 0
    for event in events:
        if event.get("agent") != agent or event.get("kind") != "tool.result":
            continue
        if until is not None and event.get("call") == until:
            break
        tool, text = str(event.get("tool")), str(event.get("text") or event.get("summary") or "")
        ran = str(event.get("ok")) in ("True", "true") and not any(mark in text for mark in NOT_RUN)
        if tool == SEARCH:
            found = HITS.search(text.split("\n", 1)[0])
            steps.append(Step(SEARCH, ran and bool(found and int(found.group(1)) > 0)))
        elif tool == READ:
            steps.append(Step(READ, ran and "— 차례" not in text.split("\n", 1)[0]))
        elif tool == ASK:
            delivered = ran and not text.startswith(prompts.M1_ANSWERS_NONE)
            rounds += delivered
            steps.append(Step(ASK, delivered, rounds if delivered else None))
        else:
            steps.append(Step(tool, ran))
    return Record(steps, list(questions), dict(evidence))


# ---------- K checks ----------


def _answer_of(question: dict[str, Any]) -> str | None:
    """How an answer that confirms nothing is named to the analyst (모름 · 나중에); None for a confirmed one."""
    if question.get("status") == "deferred":
        return prompts.M1_ANSWER_LATER
    if question.get("status") == "answered" and question.get("answer") in UNCONFIRMED_ANSWERS:
        return prompts.M1_ANSWER_UNKNOWN
    return None


def k1(record: Record) -> list[Gap]:
    answered = [i for i, step in enumerate(record.steps) if step.tool == ASK and step.ok and step.round is not None and record.answered_round(step.round)]
    if not answered:
        return []
    last = answered[-1]
    if any(step.tool in (SEARCH, READ) and step.ok for step in record.steps[last + 1 :]):
        return []
    number = record.steps[last].round
    ids = [q["id"] for q in record.answered_round(number)]
    return [Gap("K1", prompts.M44_CHECK["K1"].format(round=number, questions=", ".join(ids)), {"round": number, "questions": ids})]


def k2(submission: dict[str, Any], record: Record) -> list[Gap]:
    opened = record.opened_docs()
    gaps = []
    for analysis in submission.get("analyses") or []:
        cited = [a["evidence_id"] for a in analysis.get("authorities") or []]
        if not cited:
            continue  # an analysis without authorities rests on a linked uncertainty (the format check's rule)
        docs = {str((record.evidence.get(e) or {}).get("doc_id")) for e in cited}
        if docs & opened:
            continue
        gaps.append(Gap("K2", prompts.M44_CHECK["K2"].format(analysis=analysis["id"], evidence=", ".join(dict.fromkeys(cited))), {"analysis": analysis["id"], "evidence": list(dict.fromkeys(cited))}))
    return gaps


def k3(submission: dict[str, Any], record: Record) -> list[Gap]:
    analyses, limits = submission.get("analyses") or [], submission.get("limits") or []
    gaps = []
    for question in record.questions:
        answer = _answer_of(question)
        if answer is None:
            continue
        qid = question["id"]
        relying = [a["id"] for a in analyses if qid in (a.get("question_ids") or [])]
        if not relying and not any(qid in (limit.get("question_ids") or []) for limit in limits):
            gaps.append(Gap("K3", prompts.M44_CHECK["K3_unlinked"].format(question=qid, answer=answer), {"question": qid, "kind": "unlinked"}))
            continue
        for analysis in relying:
            if not any(qid in (limit.get("question_ids") or []) and analysis in (limit.get("about_analyses") or []) for limit in limits):
                gaps.append(Gap("K3", prompts.M44_CHECK["K3_limit"].format(analysis=analysis, question=qid, answer=answer), {"question": qid, "analysis": analysis, "kind": "no_limit"}))
    return gaps


def check(submission: dict[str, Any], record: Record, skip: tuple[str, ...] = ()) -> list[Gap]:
    """Every gap of a submission, K1 → K2 → K3; a check in `skip` is not computed (B′ of design 45 leaves out K2)."""
    return [*([] if "K1" in skip else k1(record)), *([] if "K2" in skip else k2(submission, record)), *([] if "K3" in skip else k3(submission, record))]


CONTROLS = {"off": (), "k1-k3": (), "k1-k3-no-k2": ("K2",)}  # analyst.harness option `controls` → the checks left out
GRADERS = ("off", "m2a-rubric-v1", "m2a-evidence-v1")  # analyst.harness option `grader`


def returned_text(gaps: list[Gap]) -> str:
    return prompts.M44_CHECKS_RETURNED.format(issues="\n".join(prompts.M1_ISSUE.format(issue=gap.text) for gap in gaps))


# ---------- the status notice after a question round ----------


def status_note(record: Record, number: int, left: dict[str, int], line: Any) -> str:
    """The notice after question round `number`. `line(question, state)` writes one answer line the way the
    analyst's other texts name a question; `left` has tools · queries · chunks · rounds."""
    rows = []
    for question in record.questions:
        if question.get("round") != number or question.get("status") not in ("answered", "deferred"):
            continue
        answer = _answer_of(question)
        rows.append(line(question, prompts.M44_STATUS_CONFIRMED if answer is None else prompts.M44_STATUS_UNCONFIRMED.format(answer=answer)))
    opened = sorted({str(item.get("citation") or item.get("doc_id")) for item in record.evidence.values() if item.get("opened")})
    return prompts.M44_STATUS.format(answers="\n".join(rows) or prompts.M44_STATUS_NONE, opened=", ".join(opened) or prompts.M44_STATUS_NONE, evidence=len(record.evidence), **{k: max(0, int(v)) for k, v in left.items()})


# ---------- D: the completion grader (rubric m2a-rubric-v1) ----------

GRADER_AGENT = "completion_grader"
RUBRIC_ID = "m2a-rubric-v1"
EVIDENCE_LIMIT = 40_000  # characters of evidence text in a packet
UNCITED_LIMIT = 1_500  # characters of a unit that was opened but not cited
INSPECT_LIMIT = 800  # characters of a visual re-look's answer in the research log
EVIDENCE_LINE = re.compile(r"^\[([^\]\s]+#[^\]\s]+)\]", re.M)


class GradeGap(BaseModel):
    what_ko: str = Field(description=prompts.M44_GRADER_FIELDS["what_ko"])
    analyses: list[str] = Field(description=prompts.M44_GRADER_FIELDS["analyses"])
    targets: list[str] = Field(description=prompts.M44_GRADER_FIELDS["targets"])
    evidence: list[str] = Field(description=prompts.M44_GRADER_FIELDS["evidence"])
    questions: list[str] = Field(description=prompts.M44_GRADER_FIELDS["questions"])


class CriterionGrade(BaseModel):
    criterion_id: str = Field(description=prompts.M44_GRADER_FIELDS["criterion_id"])
    met: bool = Field(description=prompts.M44_GRADER_FIELDS["met"])
    basis_ko: str = Field(description=prompts.M44_GRADER_FIELDS["basis_ko"])
    gaps: list[GradeGap] = Field(description=prompts.M44_GRADER_FIELDS["gaps"])


class GradeOut(BaseModel):
    criteria: list[CriterionGrade] = Field(description=prompts.M44_GRADER_FIELDS["criteria"])


@dataclass(frozen=True)
class Packet:
    text: str
    stats: dict[str, Any]


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + prompts.M44_PACKET_CUT.format(chars=len(text) - limit)


def research_log(messages: list[Any]) -> str:
    """Every tool call of the run with what came back, as facts: queries and the evidence ids returned, the
    documents read, the visual re-looks with their answers, the question rounds and the earlier submissions."""
    results = {m.tool_call_id: m for m in messages if getattr(m, "type", None) == "tool"}
    lines = []
    for message in messages:
        for call in getattr(message, "tool_calls", None) or []:
            result = results.get(call["id"])
            text = str(result.content) if result is not None else ""
            args = call.get("args") or {}
            failed = result is None or result.status == "error"
            if call["name"] == SEARCH:
                queries = args.get("queries") or ([args["query"]] if args.get("query") else [])
                found = list(dict.fromkeys(EVIDENCE_LINE.findall(text)))
                state = text.split("\n", 1)[0] if failed or not found else f"근거 ID {len(found)}개: {', '.join(found)}"
                lines.append(f"- 검색 {json.dumps(queries, ensure_ascii=False)} → {state}")
            elif call["name"] == READ:
                state = text.split("\n", 1)[0]
                lines.append(f"- 열람 {args.get('ref')}{' · ' + str(args['unit']) if args.get('unit') else ''} → {state}")
            elif call["name"] == "inspect_visual":
                where = " · ".join(str(v) for v in (args.get("target"), args.get("start"), args.get("end")) if v is not None)
                lines.append(f"- 영상 재확인 \"{args.get('question')}\"{' (' + where + ')' if where else ''} → {_clip(' '.join(text.split()), INSPECT_LIMIT)}")
            elif call["name"] == ASK:
                round_ = (result.additional_kwargs or {}).get("round") if result is not None else None
                lines.append(f"- 사용자 질문 {round_}회차 (질문 · 답변은 2절)" if round_ else f"- 사용자 질문 → {text.split(chr(10), 1)[0]}")
            elif call["name"] == "finalize" and result is not None:
                lines.append(f"- 제출 → {text.split(chr(10), 1)[0]}" + (f" ({text.split(chr(10))[2]})" if text.count("\n") >= 2 else ""))
    return "\n".join(lines) or prompts.M44_PACKET_NONE


def evidence_text(submission: dict[str, Any], evidence: dict[str, dict[str, Any]], text_of: Any = None) -> tuple[str, dict[str, Any]]:
    """The originals: every cited unit whole, then every unit that was opened but not cited, up to UNCITED_LIMIT
    each, until EVIDENCE_LIMIT characters; what is cut is marked. `text_of(item)` reads a unit's text from the corpus
    (the evidence register keeps only a 320-character excerpt); without it the register's excerpt is used."""
    cited = list(dict.fromkeys(a["evidence_id"] for analysis in submission.get("analyses") or [] for a in analysis.get("authorities") or []))
    uncited = [eid for eid, item in evidence.items() if item.get("opened") and eid not in cited]
    blocks, used, left_out, clipped = [], 0, [], 0
    for eid, limit in [*((e, None) for e in cited), *((e, UNCITED_LIMIT) for e in uncited)]:
        item = evidence.get(eid)
        if item is None:
            continue
        body = str((text_of(item) if text_of else None) or item.get("text") or "")
        if limit is not None and len(body) > limit:
            body, clipped = _clip(body, limit), clipped + 1
        block = f"[{eid}] {item.get('label') or item.get('citation') or ''}{' · 인용함' if limit is None else ' · 열람함, 인용하지 않음'}\n{body}"
        if used + len(block) > EVIDENCE_LIMIT:
            left_out.append(eid)
            continue
        blocks.append(block)
        used += len(block)
    if left_out:
        blocks.append(prompts.M44_PACKET_CAP.format(limit=EVIDENCE_LIMIT, units=len(left_out), ids=", ".join(left_out)))
    return "\n\n".join(blocks) or prompts.M44_PACKET_NONE, {"cited": len(cited), "uncitedOpened": len(uncited), "evidenceChars": used, "clipped": clipped, "leftOut": left_out}


def packet(brief: str, questions: str, messages: list[Any], evidence: dict[str, dict[str, Any]], submission: dict[str, Any], text_of: Any = None, rubric_texts: dict[str, str] | None = None) -> Packet:
    """The grader's packet (design 44 §5.2): the first message as sent, every question with its answer or why it was
    not delivered, the research log, the originals, the submission and the rubric (M44_RUBRIC unless another is
    given: M45_RUBRIC for the evidence supervisor). No gold, no thinking."""
    originals, stats = evidence_text(submission, evidence, text_of)
    rubric = "\n".join(f"- {cid} {text}" for cid, text in (rubric_texts or prompts.M44_RUBRIC).items())
    text = prompts.M44_PACKET.format(brief=brief, questions=questions or prompts.M44_PACKET_NONE, research=research_log(messages), evidence=originals, submission=json.dumps(submission, ensure_ascii=False, indent=1), rubric=rubric)
    return Packet(text, {**stats, "chars": len(text)})


TREATMENT_WORDS = ("모자이크", "비식별", "가림", "유지", "mask", "keep", "treatment", "처리 방식")
DIRECTIVE_ENDINGS = re.compile(r"(해야|하여야|해야\s*함|하십시오|하세요|하라|할 것|바꿔야|바꾸어야|변경해야|변경하라|적용해야|적용하라|필요함|필요하다|바람직)")


def directive(text: str) -> bool:
    """A gap that tells a treatment or a conclusion instead of naming what is missing: a sentence with a treatment
    word, or with 결론, that ends in an instruction. Such a gap is kept in the records and not sent."""
    for sentence in re.split(r"(?<=[.。!?])\s+|\n", text):
        if DIRECTIVE_ENDINGS.search(sentence) and (any(word in sentence for word in TREATMENT_WORDS) or "결론" in sentence):
            return True
    return False


@dataclass(frozen=True)
class Grade:
    """One grading: the grader's answer per criterion, the gaps that go to the analyst and those held back. For the
    evidence supervisor's re-grade (`read_regrade`) the gaps are the first ones still not resolved: they are
    recorded as what is left, never sent."""

    round: int
    criteria: list[dict[str, Any]]
    gaps: list[dict[str, Any]]  # sent (round 1), or left unresolved (the evidence supervisor's re-grade)
    held: list[dict[str, Any]]  # directive (or, for the evidence supervisor, about questions · limits): kept here, not sent
    packet: dict[str, Any]
    failed: str | None = None
    rubric: str = RUBRIC_ID

    @property
    def steer(self) -> bool:
        return bool(self.gaps)

    def wire(self) -> dict[str, Any]:
        return {"round": self.round, "rubric": self.rubric, "verdict": "Steer" if self.steer else "AllGood", "criteria": self.criteria, "gaps": self.gaps, "held": self.held, "packet": self.packet, **({"failed": self.failed} if self.failed else {})}


def read_grade(answer: GradeOut, round_: int, stats: dict[str, Any]) -> Grade:
    criteria, gaps, held = [], [], []
    for criterion in answer.criteria:
        if criterion.criterion_id not in prompts.M44_RUBRIC:
            continue
        criteria.append({"id": criterion.criterion_id, "met": criterion.met, "basis": criterion.basis_ko, "gaps": len(criterion.gaps)})
        for gap in criterion.gaps:
            item = {"criterion": criterion.criterion_id, "what": gap.what_ko, "analyses": gap.analyses, "targets": gap.targets, "evidence": gap.evidence, "questions": gap.questions}
            (held if directive(gap.what_ko) else gaps).append(item)
    return Grade(round_, criteria, gaps, held, stats)


def grader_returned_text(grade: Grade) -> str:
    lines = []
    for gap in grade.gaps:
        ids = list(dict.fromkeys([*gap["analyses"], *gap["targets"], *gap["evidence"], *gap["questions"]]))
        where = prompts.M44_GRADER_WHERE.format(ids=", ".join(ids)) if ids else ""
        lines.append(prompts.M44_GRADER_ISSUE.format(criterion=prompts.M44_RUBRIC_NAMES[gap["criterion"]], what=gap["what"], where=where))
    return prompts.M44_GRADER_RETURNED.format(issues="\n".join(lines))


# ---------- D′: the evidence supervisor (design 45, rubric m2a-evidence-v1) ----------

EVIDENCE_RUBRIC_ID = "m2a-evidence-v1"
ASKS_OR_LIMITS = re.compile(r"(사용자에게|사용자 질문|추가 질문|질문하지|질문으로|되묻|물어보|물을 수|남은|남아 있|잔여|한도|\d+\s*회\s*중|\d+회만)")


class EvidenceGap(BaseModel):
    what_ko: str = Field(description=prompts.M45_GRADER_FIELDS["what_ko"])
    analyses: list[str] = Field(description=prompts.M45_GRADER_FIELDS["analyses"])
    evidence: list[str] = Field(description=prompts.M45_GRADER_FIELDS["evidence"])
    quote_ko: str = Field(description=prompts.M45_GRADER_FIELDS["quote_ko"])


class EvidenceCriterion(BaseModel):
    criterion_id: str = Field(description=prompts.M45_GRADER_FIELDS["criterion_id"])
    state: Literal["충족", "확인 불가", "미충족"] = Field(description=prompts.M45_GRADER_FIELDS["state"])
    basis_ko: str = Field(description=prompts.M45_GRADER_FIELDS["basis_ko"])
    unverifiable_ko: str = Field(description=prompts.M45_GRADER_FIELDS["unverifiable_ko"])
    gaps: list[EvidenceGap] = Field(description=prompts.M45_GRADER_FIELDS["gaps"])


class EvidenceGradeOut(BaseModel):
    criteria: list[EvidenceCriterion] = Field(description=prompts.M45_GRADER_FIELDS["criteria"])


class RegradeItem(BaseModel):
    gap_no: int = Field(description=prompts.M45_REGRADE_FIELDS["gap_no"])
    state: Literal["해소", "미해소", "확인 불가"] = Field(description=prompts.M45_REGRADE_FIELDS["state"])
    basis_ko: str = Field(description=prompts.M45_REGRADE_FIELDS["basis_ko"])


class RegradeOut(BaseModel):
    items: list[RegradeItem] = Field(description=prompts.M45_REGRADE_FIELDS["items"])


def asks_or_limits(text: str) -> bool:
    """A gap about questions to the user or about what is left of the run's limits: outside the evidence
    supervisor's rubric (the m2a rule of asking as little as needed stays with the analyst). Kept, not sent."""
    return bool(ASKS_OR_LIMITS.search(text))


def read_evidence_grade(answer: EvidenceGradeOut, round_: int, stats: dict[str, Any]) -> Grade:
    """The first grading of the evidence supervisor: only a 미충족 criterion's gaps can go back; a gap under 충족 or
    확인 불가 is kept as held (the grader contradicted itself), and so is a gap that tells a treatment or a conclusion
    or that is about questions or limits."""
    criteria, gaps, held = [], [], []
    for criterion in answer.criteria:
        if criterion.criterion_id not in prompts.M45_RUBRIC:
            continue
        criteria.append({"id": criterion.criterion_id, "state": criterion.state, "met": criterion.state == "충족", "basis": criterion.basis_ko, "unverifiable": criterion.unverifiable_ko, "gaps": len(criterion.gaps)})
        for gap in criterion.gaps:
            item = {"criterion": criterion.criterion_id, "what": gap.what_ko, "analyses": gap.analyses, "targets": [], "evidence": gap.evidence, "questions": [], "quote": gap.quote_ko}
            reason = "state" if criterion.state != "미충족" else "directive" if directive(gap.what_ko) else "asks_or_limits" if asks_or_limits(gap.what_ko) else None
            (held.append({**item, "heldFor": reason}) if reason else gaps.append(item))
    return Grade(round_, criteria, gaps, held, stats, rubric=EVIDENCE_RUBRIC_ID)


def evidence_returned_text(grade: Grade) -> str:
    lines = []
    for gap in grade.gaps:
        ids = list(dict.fromkeys([*gap["analyses"], *gap["evidence"]]))
        where = prompts.M44_GRADER_WHERE.format(ids=", ".join(ids)) if ids else ""
        quote = prompts.M45_GRADER_QUOTE.format(quote=" ".join(str(gap.get("quote") or "").split())) if gap.get("quote") else ""
        lines.append(prompts.M45_GRADER_ISSUE.format(criterion=prompts.M44_RUBRIC_NAMES[gap["criterion"]], what=gap["what"], where=where, quote=quote))
    return prompts.M45_GRADER_RETURNED.format(issues="\n".join(lines))


def regrade_text(packet_text: str, first: list[dict[str, Any]]) -> str:
    """The re-grade's input: the packet of the new submission with the first gaps, numbered, at the end."""
    lines = [f"{i}. [{prompts.M44_RUBRIC_NAMES[g['criterion']]}] {g['what']}" + (f" (관련 ID: {', '.join(dict.fromkeys([*g['analyses'], *g['evidence']]))})" if g["analyses"] or g["evidence"] else "") for i, g in enumerate(first, 1)]
    return packet_text + prompts.M45_REGRADE_GAPS.format(gaps="\n".join(lines))


def read_regrade(answer: RegradeOut, round_: int, stats: dict[str, Any], first: list[dict[str, Any]]) -> Grade:
    """The re-grade: each first gap 해소 / 미해소 / 확인 불가. What is left (미해소, and a gap the grader did not
    answer) becomes the grade's gaps, recorded as completion gaps; nothing goes back."""
    states = {item.gap_no: item for item in answer.items}
    criteria, left = [], []
    for i, gap in enumerate(first, 1):
        item = states.get(i)
        state = item.state if item else "답 없음"
        criteria.append({"gap": i, "criterion": gap["criterion"], "state": state, "basis": item.basis_ko if item else ""})
        if state in ("미해소", "답 없음"):
            left.append({**gap, "regrade": state})
    return Grade(round_, criteria, left, [], stats, rubric=EVIDENCE_RUBRIC_ID)
