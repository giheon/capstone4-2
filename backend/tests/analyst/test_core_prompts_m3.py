"""The user's prompt candidates P1–P5 on m2a (design 38): each is the candidates document's text, character for
character, and differs from m2a only where the document's change log says.

The document is kept as it was received in experiments/privframe-rag-v1/analyst-m3/38-records/setup/candidates-source.md;
its code blocks hold every candidate's whole system prompt, tool descriptions and field descriptions."""
from __future__ import annotations

import ast
import difflib
import hashlib
import json
import re

from privframe.core.analyst import prompts as P
from privframe.core.analyst.agents import casework_m1
from privframe.core.infra.settings import ROOT

SOURCE = ROOT / "experiments/privframe-rag-v1/analyst-m3/38-records/setup/candidates-source.md"
SOURCE_SHA = "394250eef07c09989099b3b2f6280f33c9eb82e0d74e3e123038d9dd9a4422a8"


def source() -> dict[str, object]:
    found: dict[str, object] = {}
    for block in re.findall(r"```python\n(.*?)```", SOURCE.read_text(encoding="utf-8"), re.S):
        for node in ast.parse(block).body:
            if isinstance(node, ast.Assign):
                found[node.targets[0].id] = ast.literal_eval(node.value)
    return found


def changed_lines(new: str) -> list[tuple[str, list[str], list[str]]]:
    old_lines, new_lines = P.M2_SYSTEM_PROMPT.split("\n"), new.split("\n")
    return [(tag, old_lines[i1:i2], new_lines[j1:j2]) for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False).get_opcodes() if tag != "equal"]


def changed_fields(new: dict[str, dict[str, str]]) -> set[str]:
    assert {m: set(f) for m, f in new.items()} == {m: set(f) for m, f in P.M2A_FIELDS.items()}  # 10 models, 45 fields, as in m2a
    return {f"{m}.{f}" for m, fields in new.items() for f, text in fields.items() if text != P.M2A_FIELDS[m][f]}


def test_the_source_document_is_the_one_received():
    assert hashlib.sha256(SOURCE.read_bytes()).hexdigest() == SOURCE_SHA


def test_every_candidate_is_the_documents_text_character_for_character():
    given = source()
    for n in range(1, 6):
        assert getattr(P, f"M2A_P{n}_SYSTEM_PROMPT") == given[f"P{n}_SYSTEM_PROMPT"], n
        assert getattr(P, f"M2A_P{n}_FIELDS") == given[f"P{n}_FIELDS"], n
        assert P.M1_TOOLS == given[f"P{n}_TOOLS"], n  # the tools are m1's, unchanged (document §3)


def test_each_candidate_differs_from_m2a_only_where_the_change_log_says():
    p = {n: getattr(P, f"M2A_P{n}_SYSTEM_PROMPT") for n in range(1, 6)}
    # 1-1 and 1-A replace two completion criteria, 1-2 adds the check before finalize
    assert [(tag, len(old)) for tag, old, _ in changed_lines(p[1])] == [("replace", 1), ("replace", 1), ("insert", 0)]
    assert changed_fields(P.M2A_P1_FIELDS) == set()
    # 2-1 replaces the per-target sentence, 2-3 adds the sentence on applying an answer; 2-2 and 2-추가 two fields
    assert [(tag, old) for tag, old, _ in changed_lines(p[2])] == [("replace", [P.M2_PER_TARGET_BULLET]), ("insert", [])]
    assert changed_fields(P.M2A_P2_FIELDS) == {"QuestionIn.prompt_ko", "QuestionIn.fact_key"}
    # 3-추가 adds a sentence before the one 3-A changes by a word (권고할 → 제시할); 3-1, 3-2, 3-3 three fields
    assert [(tag, len(old), len(new)) for tag, old, new in changed_lines(p[3])] == [("replace", 1, 2)]
    assert changed_fields(P.M2A_P3_FIELDS) == {"FinalizeIn.limits", "AnalysisIn.conclusion_ko", "DecisionIn.reason_ko"}
    # 4-1 adds one sentence after the first item of 법적 근거와 판단
    assert [(tag, len(new)) for tag, _, new in changed_lines(p[4])] == [("insert", 1)]
    assert changed_fields(P.M2A_P4_FIELDS) == set()
    # 5 is all of them
    assert changed_fields(P.M2A_P5_FIELDS) == changed_fields(P.M2A_P2_FIELDS) | changed_fields(P.M2A_P3_FIELDS)
    assert len(changed_lines(p[5])) == sum(len(changed_lines(p[n])) for n in range(1, 5))


def test_the_candidates_run_on_m2as_path_with_only_their_prompt_and_fields_changed():
    m2a = casework_m1.RULESETS["m2a"]
    for n in range(1, 6):
        rules = casework_m1.RULESETS[f"m2a-p{n}"]
        assert (rules.id, rules.prompt, rules.fields, rules.rename, rules.limits) == (f"m2a-p{n}", getattr(P, f"M2A_P{n}_SYSTEM_PROMPT"), getattr(P, f"M2A_P{n}_FIELDS"), m2a.rename, m2a.limits)
        assert casework_m1.is_mission(rules.id)


# Fixed before the measurement (design 38 §2.2): a run whose system prompt or fields hash differs from its condition's is void.
PINNED = {
    "M2_SYSTEM_PROMPT": "c9e2216c5a010e24", "M2A_FIELDS": "ecf8f10fcb4f37ce",  # the control, m2a
    "M2A_P1_SYSTEM_PROMPT": "bc19fd75884835ee", "M2A_P2_SYSTEM_PROMPT": "721e1eca9a91ae1d", "M2A_P3_SYSTEM_PROMPT": "9a3b294db4292159",
    "M2A_P4_SYSTEM_PROMPT": "115463ca1c820800", "M2A_P5_SYSTEM_PROMPT": "11e2f3c72d1ef1c2",
    "M2A_P1_FIELDS": "ecf8f10fcb4f37ce", "M2A_P2_FIELDS": "c2beb9f510142e01", "M2A_P3_FIELDS": "2e1bb56518aa15fa",
    "M2A_P4_FIELDS": "ecf8f10fcb4f37ce", "M2A_P5_FIELDS": "96fb1733241a15d4",
}


def digest(value: object) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def test_the_candidate_texts_are_pinned():
    assert {name: digest(getattr(P, name)) for name in PINNED} == PINNED
