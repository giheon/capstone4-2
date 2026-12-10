"""Every name the analyst's code reads from `core/analyst/knowledge` is there.

After the module split `AUTHORITY_LABEL` was no longer re-exported, and opening a document without naming a paragraph
(its contents) failed with AttributeError only when an analyst did so in a real run (design 43, 2026-12-11)."""
from __future__ import annotations

import ast
from pathlib import Path

from privframe.core.analyst import knowledge
from privframe.core.analyst.agents.analyst import outline_text

ANALYST = Path(knowledge.__file__).parent


def test_every_name_read_from_knowledge_exists():
    used = set()
    for path in ANALYST.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "knowledge":
                used.add((path.relative_to(ANALYST).as_posix(), node.attr))
    assert used and not [f"{where}: knowledge.{name}" for where, name in sorted(used) if not hasattr(knowledge, name)]


def test_a_document_opened_without_a_paragraph_shows_its_contents_with_its_grade():
    text = outline_text({"citation": "대법원 2021다219116", "authority": 2, "outline": ["[prec-2021da219116#주문] 주문"]})
    assert text.startswith("대법원 2021다219116 · 해석 — 차례") and text.endswith("[prec-2021da219116#주문] 주문")
    assert outline_text({"citation": "안내서", "authority": None, "outline": []}).startswith("안내서 · 참고")
