"""The card responder: answers what an evaluation run asks, from the item's situation card and nothing else (design 22).

An evaluation item fixes who the user is and what they know: the situation card (G1). When a run on that item
stops to ask, the answer comes from the card. A fact the card does not state is "모름"; nothing is volunteered
that was not asked. People typing the answers word them differently every time, and three repeats of two
configurations need the same user (the evaluation team's note 5 on their own design).

What is fixed by code and what a model does:
- which answer person a system target is: by where they are in the picture (the answer boxes), by code;
- "are these two the same person": by that mapping, by code;
- which option says what the card says, and which of the card's key facts a question is about: a small model
  with a fixed prompt, because the analyst words its questions and options freely;
- a hidden fact: whatever the model chose, a question about a fact this run hides is answered "모름", by code;
- a question that asks for an evaluation or a legal conclusion instead of a fact: "모름" (rule 4 of the prompt). The
  user this plays knows facts and does not apply legal tests; inferring an answer from the card's facts made the
  same card answer the same question differently from run to run (baseline of 2026-11-20);
- the plan review and the audit: approved as they are, as a demo run does.

The responder reads the card only. It is never given the legal answers (G2), the decisions (G3) or what a
required fact should lead to: it plays the user, who does not know them either. Every answer is recorded beside
the case (answers.json) with the card facts it rests on; the questions are scored from that record
(service/scoring.py `facts`). Experiments in the Lab still wait for a person (ADR-0014); this is for runs
started as evaluation runs (harness/evalset.py `run`).
"""
from __future__ import annotations

import json
import os
from collections import Counter, defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from privframe.harness.prompts import RESPONDER_INSTRUCTIONS as INSTRUCTIONS  # the text: core/prompts.py §5.1
from privframe.harness.prompts import RESPONDER_INSTRUCTIONS_TYPED as INSTRUCTIONS_TYPED
from privframe.service import scoring
from privframe.service.goldset import Gold

UNKNOWN = "unknown"
RECORD = "answers.json"
# what the model may read of the card: the situation, who is in the video and what they agreed to, the objects,
# and the sentences that state the key facts. Not the evaluation's own bookkeeping (type, split, rag_need …).
CARD_KEYS = ("initial_request", "situation", "persons", "objects")
# parts of the situation that are the answer writer's own assessment, not something the user knows or says
# (whether people stay recognisable after redaction is what the run has to judge)
ASSESSMENTS = ("context_reidentifiable",)

Chooser = Callable[[str, str], list[dict[str, Any]]]  # (instructions, material) → one reply per question


class Reply(BaseModel):
    id: str = Field(description="질문 ID")
    answer: str = Field(description='선택지의 value 또는 "unknown"')
    on_card: bool
    option_fits: bool
    facts: list[str] = Field(default_factory=list)
    reason: str = ""


class Replies(BaseModel):
    replies: list[Reply]


class ReplyTyped(Reply):
    """A reply to a question that also takes a typed answer (rules m1, design 35): `text` when no option says what the card says."""

    answer: str = Field(description='선택지의 value, "unknown" 또는 "other"')
    text: str = ""


class RepliesTyped(BaseModel):
    replies: list[ReplyTyped]


def target_map(gold: Gold, run: scoring.Run) -> dict[str, str]:
    """Which card id each system target is: the answer target most of its sightings are of."""
    votes: dict[str, Counter] = defaultdict(Counter)
    for sighting in scoring.sightings(gold, run):
        if sighting.target:
            votes[sighting.target][sighting.box.target] += 1
    return {target: count.most_common(1)[0][0] for target, count in votes.items()}


def material(gold: Gold, questions: list[dict[str, Any]], mapping: dict[str, str]) -> str:
    """What the model reads: the card, the key facts by name, the target mapping and the questions."""
    card = {key: gold.card[key] for key in CARD_KEYS if key in gold.card}
    if isinstance(card.get("situation"), dict):
        card["situation"] = {k: v for k, v in card["situation"].items() if k not in ASSESSMENTS}
    stated = (gold.card.get("system_input") or {}).get("facts") or {}
    names = [str(f["fact"]) for f in gold.required_facts()]
    key_facts = "\n".join(f"- {name}: {stated.get(name) or '(카드의 인물 · 객체 항목 참고)'}" for name in names) or "- 없음"
    other = "\n".join(f"- {name}: {text}" for name, text in stated.items() if name not in names)
    asked = [{"id": q["id"], "question": q["prompt"], "why": q.get("basis"), "targets": q.get("targets") or [], "options": [{"value": o["value"], "label": o["label"], "detail": o.get("detail")} for o in q["options"]]} for q in questions]
    return "\n\n".join(
        [
            "[상황 카드]\n" + json.dumps(card, ensure_ascii=False, indent=1),
            "[핵심 사실]\n" + key_facts,
            "[카드에 적힌 그 밖의 사실]\n" + (other or "- 없음"),
            "[대상 대응] 시스템 대상 ID → 카드 ID\n" + ("\n".join(f"- {system} → {card_id}" for system, card_id in sorted(mapping.items())) or "- 없음"),
            "[질문]\n" + json.dumps(asked, ensure_ascii=False, indent=1),
        ]
    )


class CardResponder:
    def __init__(self, gold: Gold, chooser: Chooser, *, hidden: tuple[str, ...] = (), directory: Path | None = None, typed_chooser: Chooser | None = None):
        # `typed_chooser` answers the questions that take a typed answer (they carry `otherLimit`), with its own
        # instructions and reply form. The other questions are answered as they always were, by `chooser`
        self.typed_chooser = typed_chooser
        hidden = tuple(dict.fromkeys([*hidden, *((gold.variant or {}).get("hide") or [])]))  # a variant can hide a fact too
        known = {str(f["fact"]) for f in gold.required_facts()}
        if set(hidden) - known:
            raise ValueError(f"숨길 사실 {sorted(set(hidden) - known)}이(가) 이 항목의 필수 사실({sorted(known)})에 없습니다.")
        self.gold, self.chooser, self.hidden, self.directory = gold, chooser, tuple(hidden), directory

    # -- what the run asks --

    def identity(self, question: dict[str, Any], mapping: dict[str, str]) -> tuple[str, str]:
        """(answer, what to show) for "are these two the same person"."""
        ids = [mapping.get(c.get("target")) for c in question.get("candidates") or []]
        if len(ids) == 2 and all(ids):
            value = "same" if ids[0] == ids[1] else "different"
        else:
            value = UNKNOWN
        self._record({"kind": "identity", "id": question.get("id"), "answer": value, "cards": ids})
        return value, {"same": "같은 사람", "different": "다른 사람", UNKNOWN: "모르겠음"}[value]

    def questions(self, asked: list[dict[str, Any]], mapping: dict[str, str]) -> tuple[dict[str, Any], str]:
        """({question id: option value, "unknown", or {"value": "other", "text": …}}, what to show) for one round
        of questions. A typed answer is given only to a question that takes one, when the card states the fact and
        no option says it; it is what the card says, in a sentence."""
        if not asked:
            return {}, "질문 없음"
        typed = [q for q in asked if q.get("otherLimit")] if self.typed_chooser else []
        plain = [q for q in asked if q not in typed]
        replies = {str(r.get("id")): r for r in self.chooser(INSTRUCTIONS, material(self.gold, plain, mapping))} if plain else {}
        if typed:
            replies.update({str(r.get("id")): r for r in self.typed_chooser(INSTRUCTIONS_TYPED, material(self.gold, typed, mapping))})
        known = {str(f["fact"]) for f in self.gold.required_facts()}
        stated = set((self.gold.card.get("system_input") or {}).get("facts") or {}) | known
        answers: dict[str, Any] = {}
        for question in asked:
            reply = replies.get(question["id"]) or {}
            named = [f for f in reply.get("facts") or [] if f in stated]  # every card fact the question is about (scoring: on-point questions)
            facts = [f for f in named if f in known]  # the required ones among them (asked rate, hidden facts)
            values = {o["value"] for o in question["options"]}
            on_card, fits = bool(reply.get("on_card")), bool(reply.get("option_fits"))
            answer = str(reply.get("answer") or UNKNOWN)
            hidden = sorted(set(facts) & set(self.hidden))
            text = " ".join(str(reply.get("text") or "").split())[: int(question.get("otherLimit") or 0)] if question in typed else ""
            if text and on_card and not hidden and (not fits or answer not in values):
                answer = "other"  # the card states the fact and no option says it: the user types it
            elif hidden or not on_card or not fits or answer not in values:
                answer, text = UNKNOWN, ""
            else:
                text = ""
            answers[question["id"]] = {"value": "other", "text": text} if answer == "other" else answer
            self._record({
                "kind": "question", "id": question["id"], "factKey": question.get("factKey"), "prompt": question["prompt"], "answer": answer, "facts": facts, "cardFacts": named,
                "offCard": not on_card, "noOption": on_card and not fits and answer != "other", "hidden": hidden, "reason": str(reply.get("reason") or ""),
                **({"typed": True, "text": text} if answer == "other" else {}),
            })  # fmt: skip
        return answers, " · ".join(f"{qid}={value if isinstance(value, str) else 'other'}" for qid, value in answers.items())

    # -- the record --

    def _record(self, row: dict[str, Any]) -> None:
        if self.directory is None:
            return
        path = self.directory / RECORD
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else self._blank()
        data["identity" if row["kind"] == "identity" else "questions"].append({k: v for k, v in row.items() if k != "kind"})
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

    def _blank(self) -> dict[str, Any]:
        return {"mode": "card", "item": self.gold.id, "variant": (self.gold.variant or {}).get("id"), "hidden": list(self.hidden), "questions": [], "identity": []}

    def note_mapping(self, mapping: dict[str, str]) -> None:
        if self.directory is None:
            return
        path = self.directory / RECORD
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else self._blank()
        data["targets"] = mapping
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def claude_chooser(settings: Any, schema: type[BaseModel] = Replies) -> Chooser:
    """The fixed-prompt model that plays the user: a small Claude model on the Anthropic API (the project keeps
    its OpenRouter balance for the pipeline's own parts). PRIVFRAME_RESPONDER names another catalog candidate.
    `schema` is the form of the reply: Replies, or RepliesTyped for questions that take a typed answer."""
    from privframe.core.infra.llm import chat_model
    from privframe.core.infra.pipeline import Part, load_catalog

    catalog = load_catalog(settings.pipeline_dir)
    slot = catalog.slot("llm.analyst")
    wanted = os.environ.get("PRIVFRAME_RESPONDER", "claude-haiku-5-5-api")
    candidate = next((c for c in slot.candidates if c.id == wanted), None)
    if candidate is None or candidate.adapter != "anthropic":
        raise ValueError(f"카드 응답기의 모델 '{wanted}'은(는) 카탈로그 llm.analyst의 Anthropic API 후보여야 합니다.")
    model = chat_model(Part(slot=slot, candidate=candidate, kind=catalog.adapters[candidate.adapter].kind), settings, max_tokens=4000, timeout_s=120)

    def choose(instructions: str, text: str) -> list[dict[str, Any]]:
        reply = model.with_structured_output(schema, method="json_schema").invoke([("system", instructions), ("user", text)])
        return [r.model_dump() for r in reply.replies]

    return choose
