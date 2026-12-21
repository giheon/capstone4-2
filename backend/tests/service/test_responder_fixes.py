"""The card responder's fixes for design 38 (B1 target ids, B2 hidden facts, B3 the record of each call), on the
evaluation set's own cards (privframe-rag-v1)."""
from __future__ import annotations

import json
from typing import Any

import pytest
from privframe.service import goldset, responder

SET = goldset.EVALSETS / "privframe-rag-v1"
# the items whose variant H1 hides a fact, and a phrase of the card that states it in other words
HIDDEN = {"R01": ("clerk_consent", "입사"), "R02": ("clerk_consent", "동의하지 않았다"), "R03": ("partner_consent", "쓰지 않았다")}


def facts_of(gold: goldset.Gold) -> dict[str, str]:
    return (gold.card.get("system_input") or {}).get("facts") or {}


@pytest.mark.parametrize("item", sorted(HIDDEN))
def test_a_hidden_fact_is_not_in_what_the_responder_reads(item):
    gold = goldset.load(SET / item, variant="H1")
    fact, phrase = HIDDEN[item]
    hidden = tuple(gold.variant["hide"])
    assert hidden == (fact,)
    text = responder.material(gold, [], {}, hidden)
    # neither its sentence, nor the story or the persons' fields that retell it
    assert facts_of(gold)[fact] not in text and phrase not in text
    card = json.loads(text.split("[상황 카드]\n", 1)[1].split("\n\n[핵심 사실]", 1)[0])
    assert "story" not in card["situation"] and all(not k.startswith("consent_") and k != "note" for p in card["persons"] for k in p)
    assert card.get("objects") == gold.card.get("objects")  # objects keep their notes: none of them states a person's consent
    assert f"- {fact}: 사용자가 모름 — {gold.variant['unknownNote']}" in text
    # every other stated fact is still there, word for word
    for name, sentence in facts_of(gold).items():
        if name != fact:
            assert f"- {name}: {sentence}" in text, name
    # the people are still on the card, by id, name and description
    for person in gold.card.get("persons") or []:
        assert person["id"] in text and person["name"] in text and person["desc"] in text


@pytest.mark.parametrize("item", sorted(HIDDEN))
def test_without_a_hidden_fact_the_card_is_read_as_before(item):
    for variant in (None, "V1"):
        gold = goldset.load(SET / item, variant=variant)
        text = responder.material(gold, [], {})
        assert '"story"' in text and "consent_" in text and "사용자가 모름" not in text
        for name, sentence in facts_of(gold).items():
            assert sentence in text, (variant, name)


def test_a_system_target_id_is_written_with_the_card_person_it_is():
    gold = goldset.load(SET / "R02")
    mapping = {"person-5": "P2", "person-1": "P1"}
    asked = [{
        "id": "Q1", "factKey": "person-5.consent", "prompt": "person-5(점원)가 동의했나요? person-12는요? person-5a는 아닙니다", "basis": "person-1과 person-5",
        "targets": ["person-5", "plate-2"], "options": [{"value": "yes", "label": "person-5 동의", "detail": "text-1 없음"}, {"value": "no", "label": "아니요"}],
    }]  # fmt: skip
    text = responder.material(gold, asked, mapping)
    shown = json.loads(text.split("[질문]\n", 1)[1])[0]
    assert shown["question"] == "person-5[=카드 P2 응대한 점원](점원)가 동의했나요? person-12[카드에 없는 대상]는요? person-5a는 아닙니다"
    assert shown["why"] == "person-1[=카드 P1 열람을 요청한 손님]과 person-5[=카드 P2 응대한 점원]"
    assert shown["targets"] == ["person-5[=카드 P2 응대한 점원]", "plate-2[카드에 없는 대상]"]
    assert shown["options"][0] == {"value": "yes", "label": "person-5[=카드 P2 응대한 점원] 동의", "detail": "text-1[카드에 없는 대상] 없음"}
    assert shown["options"][1]["detail"] is None
    # the mapping list stays as it was
    assert "[대상 대응] 시스템 대상 ID → 카드 ID\n- person-1 → P1\n- person-5 → P2" in text


def test_each_call_to_the_model_is_recorded_with_what_it_read_and_wrote(tmp_path):
    gold = goldset.load(SET / "R02", variant="H1")

    def chooser(instructions: str, text: str) -> list[dict[str, Any]]:
        chooser.last = {"raw": '{"replies": []}', "usage": {"in": 10, "out": 5}, "costUsd": 0.001, "model": "fake", "ms": 3}
        return [
            {"id": "Q1", "answer": "no", "on_card": True, "option_fits": True, "facts": ["clerk_consent"], "reason": "카드"},
            {"id": "Q2", "answer": "yes", "on_card": True, "option_fits": True, "facts": ["requester"], "reason": "카드"},
        ]

    asked = [
        {"id": "Q1", "factKey": "person-5.consent", "prompt": "person-5가 동의했나요?", "options": [{"value": "yes", "label": "예"}, {"value": "no", "label": "아니요"}]},
        {"id": "Q2", "factKey": "requester.identity", "prompt": "요청자가 본인인가요?", "options": [{"value": "yes", "label": "예"}, {"value": "no", "label": "아니요"}]},
    ]
    answers, _ = responder.CardResponder(gold, chooser, directory=tmp_path).questions(asked, {"person-5": "P2"})
    assert answers == {"Q1": "unknown", "Q2": "yes"}  # the hidden fact is 모름 by code, whatever the model picked
    rows = [json.loads(line) for line in (tmp_path / responder.IO_RECORD).read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1
    row = rows[0]
    assert row["questions"] == ["Q1", "Q2"] and row["hidden"] == ["clerk_consent"] and row["variant"] == "H1"
    assert "person-5[=카드 P2 응대한 점원]" in row["material"] and row["raw"] == '{"replies": []}' and row["usage"] == {"in": 10, "out": 5}
    assert row["costUsd"] == 0.001 and len(row["instructionsSha"]) == 16 and [r["id"] for r in row["parsed"]] == ["Q1", "Q2"]
    record = json.loads((tmp_path / responder.RECORD).read_text(encoding="utf-8"))
    assert {r["materialSha"] for r in record["questions"]} == {row["materialSha"]}


def test_card_responder_serializes_to_openrouter_without_anthropic_key(monkeypatch):
    import httpx
    from openrouter import OpenRouter
    from privframe.core.infra import llm
    from privframe.core.infra.settings import CoreSettings

    settings = CoreSettings(_env_file=None, openrouter_api_key="or-test", anthropic_api_key=None)
    monkeypatch.delenv("PRIVFRAME_RESPONDER", raising=False)
    calls = []
    def receive(request):
        body = json.loads(request.content)
        calls.append((request.url.host, body["model"], body["response_format"]["type"]))
        return httpx.Response(200, json={
            "id": "test", "object": "chat.completion", "system_fingerprint": "synthetic", "created": 1, "model": body["model"],
            "choices": [{"index": 0, "message": {"role": "assistant", "content": '{"replies":[]}'}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 8, "completion_tokens": 2, "total_tokens": 10, "cost": 0.00001},
        })
    make_model = llm.chat_model
    with httpx.Client(transport=httpx.MockTransport(receive)) as transport:
        def model_with_test_transport(*args, **kwargs):
            model = make_model(*args, **kwargs)
            model.client = OpenRouter(api_key="or-test", client=transport)
            return model
        monkeypatch.setattr(llm, "chat_model", model_with_test_transport)
        for schema in (responder.Replies, responder.RepliesTyped):
            choose = responder.claude_chooser(settings, schema)
            assert choose("지시", "질문") == []
            assert choose.last["model"] == "claude-haiku-5.5"
    assert calls == [("openrouter.ai", "anthropic/claude-haiku-5.5", "json_schema")] * 2
