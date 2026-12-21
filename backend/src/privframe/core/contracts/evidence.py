"""Shared evidence data. Field names, defaults and wire serialization are compatibility contracts."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from privframe.core.contracts.common import Contract


class Citation(Contract):
    id: str
    label: str
    authority: Literal[1, 2, 3]
    kind: str
    note: str | None = None
    placeholder: bool | None = None
    # how the analysis uses it: supports · contrary · distinguished (absent in the baseline structure: every citation supports)
    use: str | None = None
    # for a judgment or decision: issue, holding, facts, same, different, quote (design 21 §7)
    comparison: dict[str, str] | None = None


@dataclass
class Evidence:
    chunk_id: str
    doc_id: str
    unit_id: str
    label: str
    citation: str
    kind: str
    authority: int | None
    text: str
    score: float
    ranks: dict[str, float] = field(default_factory=dict)
    evidence_id: str = ""  # "doc#unit", or "doc#unit@start" for a paragraph of a longer unit
    prefix: str = ""
    path: str = ""
    tags: tuple[str, ...] = ()
    lead: str = ""
    start: int = 0
    end: int = 0
