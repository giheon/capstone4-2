"""The texts of rules m2a and m2b are design 37 §2 to the letter, and differ from m1's only where it says (design 37).

Design 37 is the approved text (2026-12-02, after three reviews). The tables are read cell by cell, so the editor's
padding of a table does not matter; a word changed in either place fails here."""
from __future__ import annotations

import re

from tests.conftest import ROOT as REPO

from privframe.core.analyst import prompts as P

DESIGN = (REPO / "experiments" / "privframe-rag-v1" / "analyst-m2" / "37-analyst-m2-questions-and-limits-plan.md").read_text(encoding="utf-8")


def section(title: str) -> str:
    start = DESIGN.index(title)
    end = DESIGN.find("\n### ", start + len(title))
    return DESIGN[start : end if end > 0 else None]


def rows(text: str) -> dict[str, list[str]]:
    """The rows of the tables of a section whose first cell is a `field`: the field and the other cells."""
    out = {}
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 3 and re.fullmatch(r"`[a-z_\[\].]+`", cells[0]):
            out[cells[0].strip("`")] = cells[1:]
    return out


def test_the_sentence_added_to_the_system_prompt_is_the_approved_one_and_sits_after_the_question_bullet():
    block = section("### 2.1 ① 시스템 프롬프트").split("```")[1]
    added = next(line for line in block.splitlines() if "← 새 항목" in line).split("   ← 새 항목")[0]
    assert added == P.M2_PER_TARGET_BULLET
    assert P.M2_SYSTEM_PROMPT.replace("\n" + P.M2_PER_TARGET_BULLET, "") == P.M1_SYSTEM_PROMPT  # the rest is m1's, which is appendix A
    before = next(line for line in block.splitlines() if line.startswith("- **질문은 실제 사실관계를"))
    assert before + "\n" + P.M2_PER_TARGET_BULLET in P.M2_SYSTEM_PROMPT


def test_the_four_question_fields_are_the_approved_ones_and_the_rest_is_m1s():
    table = rows(section("### 2.2 ② `ask_user` 필드 설명"))
    model_of = {"prompt_ko": "QuestionIn", "options": "QuestionIn", "targets": "QuestionIn", "options[].value": "OptionIn"}
    assert set(table) == set(model_of)
    for field, (was, now) in table.items():
        model, name = model_of[field], field.split(".")[-1]
        assert P.M1_FIELDS[model][name] == was, field
        assert P.M2A_FIELDS[model][name] == now, field
    changed = {(m, f.split(".")[-1]) for f, m in model_of.items()}
    assert all(text == P.M1_FIELDS[m][f] for m, fields in P.M2A_FIELDS.items() for f, text in fields.items() if (m, f) not in changed)
    assert {m: set(f) for m, f in P.M2A_FIELDS.items()} == {m: set(f) for m, f in P.M1_FIELDS.items()}


def test_m2b_drops_the_limits_and_writes_the_four_fields_as_approved():
    table = rows(section("### 2.4 ⑤ ⑥ m2b의 제출"))
    assert table["limits"][1].startswith("**삭제**")
    assert "limits" not in P.M2B_FIELDS["FinalizeIn"] and "LimitIn" not in P.M2B_FIELDS
    where = {"analyses[].authorities": ("AnalysisIn", "authorities"), "analyses[].grounds_ko": ("AnalysisIn", "grounds_ko"), "analyses[].question_ids": ("AnalysisIn", "question_ids"), "decisions[].reason_ko": ("DecisionIn", "reason_ko")}
    for field, (model, name) in where.items():
        was, now = table[field]
        assert P.M1_FIELDS[model][name] == was, field
        expected = P.M1_FIELDS[model][name] + " " + now.removeprefix("(지금 글 뒤에) ") if now.startswith("(지금 글 뒤에) ") else now
        assert P.M2B_FIELDS[model][name] == expected, field
    changed = {*where.values()}
    assert all(text == P.M2A_FIELDS[m][f] for m, fields in P.M2B_FIELDS.items() for f, text in fields.items() if (m, f) not in changed)


def test_the_two_validation_sentences_m2b_no_longer_sends_are_the_ones_the_design_names():
    gone = section("### 2.4 ⑤ ⑥ m2b의 제출")
    assert '"{분석 ID}: supports 근거가 없음."' in gone and P.M1_INVALID["no_support"] == "{analysis}: supports 근거가 없음."
    assert '"limits의 {n}번째 항목: about_analyses와 about_targets가 모두 비어 있음."' in gone and P.M1_INVALID["unlinked"] == "limits의 {n}번째 항목: about_analyses와 about_targets가 모두 비어 있음."
