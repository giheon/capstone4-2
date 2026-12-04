"""Model instructions owned by this area. Measured text is immutable; add a new candidate to change it."""
from __future__ import annotations

import textwrap


def tool_text(text: str) -> str:
    """A tool description in the shape the model received when the descriptions were docstrings: the first line as
    it is, every other line indented by eight spaces (blank lines stay empty)."""
    first, _, rest = text.partition("\n")
    return first + ("\n" + textwrap.indent(rest, " " * 8) if rest else "")


def _swapped(text: str, old: str, new: str) -> str:
    """`text` with `old` (which must occur exactly once) replaced: a new rule's text is the measured one changed at
    the named places only, and a place that is not there fails loudly instead of leaving the text as it was."""
    if text.count(old) != 1:
        raise ValueError(f"바꿀 문장이 한 번 나오지 않습니다: {old[:40]}")
    return text.replace(old, new)

__all__ = [name for name in globals() if name.isupper() or name in ("tool_text", "single_system_prompt", "delegated_system_prompt", "baseline_system_prompt", "selection_instructions")]
