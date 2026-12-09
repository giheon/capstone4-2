"""The user's prompt candidates P6a · P6b · P6c on m2a (design 39): each is the candidates document's text, character
for character, and differs from m2a only where design 39 §2.1 says.

The document is kept as it was received in experiments/privframe-rag-v1/analyst-m3/39-records/setup/candidates-source.md;
for each candidate it holds the whole system prompt and every tool description in ```text blocks and the field
descriptions in a ```json block."""
from __future__ import annotations

import difflib
import hashlib
import json
import re

from privframe.core.analyst import prompts as P
from privframe.core.analyst.agents import casework_m1
from privframe.core.infra.settings import ROOT

SOURCE = ROOT / "experiments/privframe-rag-v1/analyst-m3/39-records/setup/candidates-source.md"
SOURCE_SHA = "dd93405458e89edbe6c1ab00900c3482ac48710b885f3f8212b3cc5b608d4799"
NAMES = ("a", "b", "c")


def source() -> dict[str, tuple[str, dict[str, str], dict[str, dict[str, str]]]]:
    parts = re.split(r"^# (P6[abc])\n", SOURCE.read_text(encoding="utf-8"), flags=re.M)
    found = {}
    for name, body in zip(parts[1::2], parts[2::2]):
        system = re.search(r"## System Prompt\n\n```text\n(.*?)\n```\n", body, re.S).group(1)
        tools = {m.group(1): m.group(2) for m in re.finditer(r"### `(\w+)`\n\n```text\n(.*?)\n```\n", body, re.S)}
        fields = json.loads(re.search(r"## Field Descriptions\n\n```json\n(.*?)\n```", body, re.S).group(1))
        found[name] = (system, tools, fields)
    return found


def changed_lines(old: str, new: str) -> list[tuple[str, list[str], list[str]]]:
    a, b = old.split("\n"), new.split("\n")
    return [(tag, a[i1:i2], b[j1:j2]) for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if tag != "equal"]


def changed_fields(new: dict[str, dict[str, str]]) -> set[str]:
    assert {m: set(f) for m, f in new.items()} == {m: set(f) for m, f in P.M2A_FIELDS.items()}  # 10 models, 45 fields, as in m2a
    return {f"{m}.{f}" for m, fields in new.items() for f, text in fields.items() if text != P.M2A_FIELDS[m][f]}


def test_the_source_document_is_the_one_received():
    assert hashlib.sha256(SOURCE.read_bytes()).hexdigest() == SOURCE_SHA


def test_every_candidate_is_the_documents_text_character_for_character():
    given = source()
    assert set(given) == {"P6a", "P6b", "P6c"}
    for x in NAMES:
        system, tools, fields = given[f"P6{x}"]
        assert getattr(P, f"M2A_P6{x.upper()}_SYSTEM_PROMPT") == system, x
        assert getattr(P, f"M2A_P6{x.upper()}_FIELDS") == fields, x
        assert P.M1_TOOLS == tools, x  # the tools are m1's, unchanged


def test_each_candidate_differs_from_m2a_only_where_design_39_says():
    a, b, c = (getattr(P, f"M2A_P6{x.upper()}_SYSTEM_PROMPT") for x in "ABC")
    # P6a adds one item after the second item of 법적 근거와 판단
    assert changed_lines(P.M2_SYSTEM_PROMPT, a) == [("insert", [], [P.P6A_USE_EVIDENCE_BULLET])]
    # P6b is P6a with the item on new facts and evidence replaced
    assert changed_lines(a, b) == [("replace", [P._M2_NEW_FACTS_BULLET], [P.P6B_REEXAMINE_BULLET])]
    # P6c is P6b with P1's changes: the same edits P1 makes to m2a
    assert changed_lines(b, c) == changed_lines(P.M2_SYSTEM_PROMPT, P.M2A_P1_SYSTEM_PROMPT)
    assert changed_lines(P.M2A_P1_SYSTEM_PROMPT, c) == changed_lines(P.M2_SYSTEM_PROMPT, b)
    # the three share the field descriptions; two of them differ from m2a
    for x in NAMES:
        assert changed_fields(getattr(P, f"M2A_P6{x.upper()}_FIELDS")) == {"AnalysisIn.authorities", "AnalysisIn.grounds_ko"}


def test_the_candidates_run_on_m2as_path_with_only_their_prompt_and_fields_changed():
    m2a = casework_m1.RULESETS["m2a"]
    for x in NAMES:
        rules = casework_m1.RULESETS[f"m2a-p6{x}"]
        assert (rules.id, rules.prompt, rules.fields, rules.rename, rules.limits) == (f"m2a-p6{x}", getattr(P, f"M2A_P6{x.upper()}_SYSTEM_PROMPT"), getattr(P, f"M2A_P6{x.upper()}_FIELDS"), m2a.rename, m2a.limits)
        assert casework_m1.is_mission(rules.id)


# Fixed before the measurement (design 39 §2.3): a run whose system prompt or fields hash differs from its condition's is void.
PINNED = {
    "M2_SYSTEM_PROMPT": "c9e2216c5a010e24", "M2A_FIELDS": "ecf8f10fcb4f37ce", "M2A_P1_SYSTEM_PROMPT": "bc19fd75884835ee",  # the controls
    "M2A_P6A_SYSTEM_PROMPT": "a6d27d17e61e13e4", "M2A_P6B_SYSTEM_PROMPT": "996f3002b5287dd7", "M2A_P6C_SYSTEM_PROMPT": "9d3066f217f2ac4d",
    "M2A_P6A_FIELDS": "d837755c0f631633",
}


def digest(value: object) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def test_the_candidate_texts_are_pinned():
    assert {name: digest(getattr(P, name)) for name in PINNED} == PINNED


# design 39 §5.4: the judge diag-v2, fixed after tuning on design 38's P2–P5 runs only (two rounds, 9 runs) and
# before it reads any run that is compared (M2a · P1 · P6a–c). Changing it after that means judging again.
DIAG_V2_PINNED = {"DIAG_V2_EVIDENCE_PROMPT": "8e359b3fe919533d", "DIAG_V2_PROCESS_PROMPT": "8f41e70640e66264"}


def test_the_diag_v2_judge_texts_are_pinned():
    from privframe.harness import prompts as H

    assert {name: hashlib.sha256(getattr(H, name).encode("utf-8")).hexdigest()[:16] for name in DIAG_V2_PINNED} == DIAG_V2_PINNED
