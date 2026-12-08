"""A narrow repair of a vision reply that should be one JSON object (ADR-0025).

Used only after the reply failed schema validation with a JSON syntax error and the model ended the reply by itself
(finish_reason "stop"). Two shapes are repaired, nothing else:

- fence: the whole reply is one Markdown code fence (```json … ```) → its inside.
- duplicate: one JSON object followed by one or more JSON values that are all equal to it (parsed values compared,
  so spacing and key order do not matter) → the exact text of the first object.

The repaired text goes through the same schema validation as any reply. A cut reply, a tail that differs from the
first object, a tail that is not JSON and any schema error stay failures: choosing between two different answers
is not a repair. Measured on every stored person attempt in experiments/vlm-person-input/stage3/README.md §8.
"""
from __future__ import annotations

import json
import re
from typing import Any

FENCE = re.compile(r"^```[A-Za-z]*\s*\n?(.*?)\n?\s*```$", re.S)
_DECODER = json.JSONDecoder()


def _values(text: str, start: int) -> list[tuple[Any, str]] | None:
    """Every JSON value (with its exact text) from `start` to the end, separated by whitespace only; None when the
    rest is not that."""
    out, i, n = [], start, len(text)
    while True:
        while i < n and text[i].isspace():
            i += 1
        if i == n:
            return out
        try:
            value, end = _DECODER.raw_decode(text, i)
        except ValueError:
            return None
        out.append((value, text[i:end]))
        i = end


def repair(text: str) -> tuple[str, str | None]:
    """(kind, repaired text or None). kind: none | fence | duplicate | fence+duplicate | duplicate-different |
    repeat-prefix | trailing-other | not-json. Only none, fence, duplicate and fence+duplicate give a text."""
    body = text.strip()
    kind = "none"
    fenced = FENCE.match(body)
    if fenced:
        body, kind = fenced.group(1).strip(), "fence"
    try:
        first, end = _DECODER.raw_decode(body, 0)
    except ValueError:
        return "not-json", None
    if not isinstance(first, dict):
        return "not-json", None
    head = body[:end]
    rest = _values(body, end)
    if rest is None:
        tail = re.sub(r"\s+", "", body[end:])
        return ("repeat-prefix" if tail and re.sub(r"\s+", "", head).startswith(tail) else "trailing-other"), None
    if not rest:
        return kind, head
    if all(value == first for value, _ in rest):
        return "duplicate" if kind == "none" else "fence+duplicate", head
    return "duplicate-different", None
