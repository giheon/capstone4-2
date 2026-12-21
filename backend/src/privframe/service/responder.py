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
- a hidden fact: the model does not read it (its key-fact line says "사용자가 모름", and the story and the persons'
  consent fields and notes, which retell it, are left out: design 38 B2), and whatever the model chose, a question
  about a fact this run hides is answered "모름", by code;
- which card person a system target id in a question is: written beside the id in the material, by code (B1);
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

import hashlib
import json
import os
import re
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from privframe.harness.prompts import RESPONDER_INSTRUCTIONS as INSTRUCTIONS  # the text: harness/prompts.py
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
# parts of the situation left out when a run hides a fact: the story retells the stated facts, the hidden one too
HIDDEN_SITUATION = ("story",)
# the ids the system gives its targets. ASCII word edges: a Korean particle follows an id directly ("person-5가")
TARGET_ID = re.compile(r"(?<![\w-])((?:person|plate|text)-\d+)(?![\w-])", re.ASCII)
IO_RECORD = "responder-io.jsonl"  # every call to the model: what it read and what it wrote (design 38 B3)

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


def card_names(gold: Gold) -> dict[str, str]:
    """Card id → what the card calls that person or object (its name, else its description)."""
    return {str(e["id"]): str(e.get("name") or e.get("desc") or "") for key in ("persons", "objects") for e in gold.card.get(key) or [] if isinstance(e, dict) and e.get("id")}


def with_card_ids(text: Any, mapping: dict[str, str], names: dict[str, str]) -> Any:
    """Every system target id in `text` followed by the card id it is (design 38 B1): "person-3[=카드 P2 응대한 점원]",
    or "person-9[카드에 없는 대상]". The responder used to match the ids through the [대상 대응] list and got the
    numbers wrong (design 37 §9); the list stays as it was."""
    if not isinstance(text, str) or not text:
        return text

    def named(match: re.Match[str]) -> str:
        system = match.group(1)
        card_id = mapping.get(system)
        if not card_id:
            return f"{system}[카드에 없는 대상]"
        return f"{system}[=카드 {card_id}{' ' + names[card_id] if names.get(card_id) else ''}]"

    return TARGET_ID.sub(named, text)


def redacted_card(gold: Gold, hidden: tuple[str, ...]) -> dict[str, Any]:
    """The card as the model reads it. When this run hides a fact (design 38 B2), the parts of the card that state
    it in other words go too: the situation's story and every person's consent fields and note. Each of those
    sentences is also one of the card's stated facts, so what is not hidden is still on the card, once."""
    card = {key: gold.card[key] for key in CARD_KEYS if key in gold.card}
    if isinstance(card.get("situation"), dict):
        card["situation"] = {k: v for k, v in card["situation"].items() if k not in ASSESSMENTS and not (hidden and k in HIDDEN_SITUATION)}
    if hidden and isinstance(card.get("persons"), list):
        card["persons"] = [{k: v for k, v in p.items() if not (k.startswith("consent_") or k == "note")} if isinstance(p, dict) else p for p in card["persons"]]
    return card


def material(gold: Gold, questions: list[dict[str, Any]], mapping: dict[str, str], hidden: tuple[str, ...] = ()) -> str:
    """What the model reads: the card, the key facts by name, the target mapping and the questions. A key fact the
    run hides reads "사용자가 모름" with the variant's note on what is unknown (design 38 B2), not its sentence."""
    card = redacted_card(gold, hidden)
    stated = (gold.card.get("system_input") or {}).get("facts") or {}
    names = [str(f["fact"]) for f in gold.required_facts()]
    unknown = str((gold.variant or {}).get("unknownNote") or (gold.variant or {}).get("unknown_note") or "").strip()

    def key_line(name: str) -> str:
        if name in hidden:
            return f"- {name}: 사용자가 모름" + (f" — {unknown}" if unknown else "")
        return f"- {name}: {stated.get(name) or '(카드의 인물 · 객체 항목 참고)'}"

    key_facts = "\n".join(key_line(name) for name in names) or "- 없음"
    other = "\n".join(f"- {name}: {text}" for name, text in stated.items() if name not in names)
    card_of = card_names(gold)

    def ids(text: Any) -> Any:
        return with_card_ids(text, mapping, card_of)

    asked = [
        {"id": q["id"], "question": ids(q["prompt"]), "why": ids(q.get("basis")), "targets": [ids(t) for t in q.get("targets") or []],
         "options": [{"value": o["value"], "label": ids(o["label"]), "detail": ids(o.get("detail"))} for o in q["options"]]}
        for q in questions
    ]  # fmt: skip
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
        replies: dict[str, dict[str, Any]] = {}
        shas: dict[str, str] = {}
        for chooser, instructions, group in ((self.chooser, INSTRUCTIONS, plain), (self.typed_chooser, INSTRUCTIONS_TYPED, typed)):
            if not group or chooser is None:
                continue
            text = material(self.gold, group, mapping, self.hidden)
            sha = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
            got = chooser(instructions, text)
            self._io(chooser, instructions, text, sha, [q["id"] for q in group], got)
            replies.update({str(r.get("id")): r for r in got})
            shas.update({q["id"]: sha for q in group})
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
                "materialSha": shas.get(question["id"]),
                **({"typed": True, "text": text} if answer == "other" else {}),
            })  # fmt: skip
        return answers, " · ".join(f"{qid}={value if isinstance(value, str) else 'other'}" for qid, value in answers.items())

    # -- the record --

    def _io(self, chooser: Chooser, instructions: str, text: str, sha: str, ids: list[str], replies: list[dict[str, Any]]) -> None:
        """One line per call to the model in responder-io.jsonl: the instructions' hash, the whole material, what the
        model wrote (raw and parsed), its usage and cost when the chooser reports them (design 38 B3)."""
        if self.directory is None:
            return
        last = getattr(chooser, "last", None) or {}
        row = {
            "at": time.time(), "item": self.gold.id, "variant": (self.gold.variant or {}).get("id"), "hidden": list(self.hidden), "questions": ids,
            "instructionsSha": hashlib.sha256(instructions.encode("utf-8")).hexdigest()[:16], "materialSha": sha, "material": text,
            "parsed": replies, "raw": last.get("raw"), "usage": last.get("usage"), "costUsd": last.get("costUsd"), "model": last.get("model"), "ms": last.get("ms"),
        }  # fmt: skip
        with (self.directory / IO_RECORD).open("a", encoding="utf-8") as out:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")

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


def claude_chooser(settings: Any, schema: type[BaseModel] = Replies, *, default_model: str = "claude-haiku-5.5") -> Chooser:
    """The fixed-prompt model that plays the user: Claude Haiku on the run's Claude route.
    PRIVFRAME_RESPONDER explicitly overrides the catalog candidate.
    `schema` is the form of the reply: Replies, or RepliesTyped for questions that take a typed answer."""
    from privframe.core.infra.llm import chat_model, cost_usd, usage
    from privframe.core.infra.pipeline import Part, load_catalog

    catalog = load_catalog(settings.pipeline_dir)
    slot = catalog.slot("llm.analyst")
    wanted = os.environ.get("PRIVFRAME_RESPONDER", default_model)
    candidate = next((c for c in slot.candidates if c.id == wanted), None)
    if candidate is None or not (candidate.adapter == "anthropic" or (candidate.adapter == "openrouter" and (candidate.ref or "").startswith("anthropic/claude-"))):
        raise ValueError(f"카드 응답기의 모델 '{wanted}'은(는) 카탈로그 llm.analyst의 Claude 후보여야 합니다.")
    part = Part(slot=slot, candidate=candidate, kind=catalog.adapters[candidate.adapter].kind)
    model = chat_model(part, settings, max_tokens=4000, timeout_s=120)

    def choose(instructions: str, text: str) -> list[dict[str, Any]]:
        started = time.perf_counter()
        reply = model.with_structured_output(schema, method="json_schema", include_raw=True).invoke([("system", instructions), ("user", text)])
        raw, parsed = reply["raw"], reply.get("parsed")
        tokens_in, tokens_out, cached, written = usage(raw)
        # what the call read and wrote, for the responder's record (design 38 B3); the answers are the same as before
        billed = raw.response_metadata.get("cost")
        choose.last = {
            "raw": getattr(raw, "text", None) if isinstance(getattr(raw, "text", None), str) else str(raw.content), "model": candidate.id,
            "usage": {"in": tokens_in, "out": tokens_out, "cacheRead": cached, "cacheWrite": written, "stop": raw.response_metadata.get("stop_reason") or raw.response_metadata.get("finish_reason")},
            "costUsd": round(billed if isinstance(billed, (float, int)) else cost_usd(part, tokens_in, tokens_out, cached, written), 6), "ms": round((time.perf_counter() - started) * 1000),
        }  # fmt: skip
        if not isinstance(parsed, schema):
            if reply.get("parsing_error") is not None:
                raise reply["parsing_error"]
            parsed = schema.model_validate_json(choose.last["raw"] or "")
        return [r.model_dump() for r in parsed.replies]

    choose.last = None
    return choose
