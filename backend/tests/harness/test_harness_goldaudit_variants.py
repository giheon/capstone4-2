"""The cross-check of the variants' legal answers (harness/goldaudit.py legal-blind · legal-review, design 29 §29.9):
the first stage sees nothing of the answers, the second sees the draft, and neither starts a call past its budget."""
from __future__ import annotations

import argparse
import json

import yaml

from privframe.harness import prompts
from privframe.harness import goldaudit
from privframe.service import goldset

SET_DIR = goldaudit.ROOT / "evalsets" / "privframe-rag-v1"
ITEMS = ("R01", "R02", "R03", "R04")


def variants():
    for item in ITEMS:
        for spec in goldset.variants(SET_DIR / item):
            yield item, str(spec["id"]), goldset.load(SET_DIR / item, goldset.load_rules(SET_DIR), str(spec["id"]))


def answer_texts(item: str, variant: str) -> list[str]:
    """Every sentence of the answers for that variant: decision notes, legal notes and questions, wrong
    conclusions, and the card's own evaluation notes."""
    directory = SET_DIR / item
    texts = [d.get("note", "") for d in yaml.safe_load((directory / "gold_decision.yaml").read_text(encoding="utf-8"))["decisions"]]
    spec = next(v for v in goldset.variants(directory) if str(v["id"]) == variant)
    texts += [d.get("note", "") for d in spec.get("decisions") or []]
    drafted = next(v for v in yaml.safe_load((directory / "variants_legal.yaml").read_text(encoding="utf-8"))["variants"] if str(v["id"]) == variant)
    texts += [i.get("note", "") for i in drafted["issues"]] + [w.get("text", "") for w in drafted.get("wrong_conclusion") or []]
    card = yaml.safe_load((directory / "card.yaml").read_text(encoding="utf-8"))
    texts += [str((card.get("situation") or {}).get("context_reidentifiable", {}).get("note", "")), str(card.get("rag_need", ""))]
    return [t for t in texts if len(t) >= 12]


def test_the_first_stage_sees_nothing_of_the_answers():
    for item, variant, gold in variants():
        prompt = goldaudit.blind_prompt(gold, ["■ 원문"])
        assert "must_mask" not in prompt and "must_keep" not in prompt and "[정답 초안]" not in prompt
        leaked = [t[:30] for t in answer_texts(item, variant) if t in prompt]
        assert not leaked, f"{item}@{variant}: {leaked}"


def test_a_hidden_fact_is_left_out_and_said_to_be_unconfirmed():
    for item, variant, gold in variants():
        if not gold.variant["hide"]:
            continue
        prompt = goldaudit.blind_prompt(gold, [])
        hidden = [text for name, text in gold.card["system_input"]["facts"].items() if name in gold.variant["hide"]]
        assert gold.variant["unknownNote"] in prompt and not any(text in prompt for text in hidden)


def test_the_second_stage_reads_every_decision_and_every_drafted_issue():
    for item, variant, gold in variants():
        draft = goldaudit.draft_of(SET_DIR / item, variant)
        prompt = goldaudit.review_prompt(gold, [], draft)
        assert prompts.AUDIT_LEGAL_REVIEW_PROMPT in prompt and "[정답 초안]" in prompt
        assert {d["target"] for d in draft["decisions"]} == {d.target for d in gold.decisions}
        assert all(f"id: {i['id']}" in prompt for i in draft["issues"])
        moved = {d.target: d.label for d in gold.decisions}
        assert all(moved[d["target"]] == d["label"] for d in draft["decisions"])  # the variant's own decisions, laid over the item's


def test_the_old_check_still_reads_the_same_text():
    for item, variant, gold in variants():
        card, hide = gold.card, set(gold.variant["hide"])
        stated = [t for n, t in card["system_input"]["facts"].items() if n not in hide] + ([gold.variant["unknownNote"]] if hide else [])
        before = f"[상황]\n요청: {card.get('initial_request')}\n" + "\n".join(f"- {t}" for t in stated) + "\n\n[대상]\n" + "\n".join(goldaudit._targets(card))
        assert goldaudit._situation(gold) == before


def test_no_call_starts_past_the_budget(tmp_path, monkeypatch):
    calls = []

    def ask(prompt, images, spent, model, max_tokens=4000):
        calls.append(len(prompt))
        spent["in"] += 40_000  # $0.10 a call
        return {"items": []}

    monkeypatch.setattr(goldaudit, "ask", ask)
    monkeypatch.setattr(goldaudit, "_set", lambda name: (SET_DIR, yaml.safe_load((SET_DIR / "dataset.yaml").read_text(encoding="utf-8")), tmp_path, tmp_path))
    pack = tmp_path / "pack.yaml"
    pack.write_text("{}", encoding="utf-8")
    assert goldaudit.legal_review(argparse.Namespace(set="privframe-rag-v1", model="m", pack=str(pack), max_usd=0.25)) == 0
    saved = json.loads((tmp_path / "legal-variants-review.json").read_text(encoding="utf-8"))
    assert len(calls) == 2 and len(saved["rows"]) == 2 and len(saved["stopped"]) == 6


def test_an_earlier_draft_can_be_reviewed_from_its_copy(tmp_path):
    copy = tmp_path / "R02.yaml"
    drafted = yaml.safe_load((SET_DIR / "R02" / "variants_legal.yaml").read_text(encoding="utf-8"))
    drafted["variants"][1]["issues"][0]["note"] = "사본의 문장"
    copy.write_text(yaml.safe_dump(drafted, allow_unicode=True), encoding="utf-8")
    assert goldaudit.draft_of(SET_DIR / "R02", "H1", copy)["issues"][0]["note"] == "사본의 문장"
    assert goldaudit.draft_of(SET_DIR / "R02", "H1")["issues"][0]["note"] != "사본의 문장"


def test_a_check_never_overwrites_an_earlier_record(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(goldaudit, "ask", lambda prompt, images, spent, model, max_tokens=4000: calls.append(1) or {})
    monkeypatch.setattr(goldaudit, "_set", lambda name: (SET_DIR, yaml.safe_load((SET_DIR / "dataset.yaml").read_text(encoding="utf-8")), tmp_path, tmp_path))
    (tmp_path / "legal-variants-review.json").write_text("{}", encoding="utf-8")
    pack = tmp_path / "pack.yaml"
    pack.write_text("{}", encoding="utf-8")
    args = argparse.Namespace(set="privframe-rag-v1", model="m", pack=str(pack), max_usd=1.0, only=["R02@H1"], out=None, draft_dir=None)
    try:
        goldaudit.legal_review(args)
        raise AssertionError("overwrote")
    except SystemExit:
        pass
    assert (tmp_path / "legal-variants-review.json").read_text(encoding="utf-8") == "{}" and not calls  # refused before any call
