"""Citation assembly and optional reference-pattern checks for the analyst."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from privframe.core.analyst.linked_observations import uses_linked_observations
from privframe.core.contracts import AUTHORITY_LABEL as AUTHORITY_LABEL
from privframe.core.contracts import Citation, VideoUnderstanding
from privframe.core.rag.api import KIND_LABEL as KIND_LABEL
from privframe.core.rag.api import Seed as Seed
from privframe.core.rag.api import distribution as distribution
from privframe.core.rag.api import evidence_id as evidence_id
from privframe.core.rag.api import format_hits as format_hits
from privframe.core.rag.api import format_page as format_page
from privframe.core.rag.api import load_seed as load_seed
from privframe.core.rag.api import make_evidence as make_evidence
from privframe.core.infra.settings import ROOT

KNOWLEDGE_DIR = ROOT / "configs" / "knowledge"


def citation_of(evidence: dict[str, Any]) -> Citation:
    return Citation(id=evidence["id"], label=evidence["label"], authority=evidence["authority"], kind=KIND_LABEL.get(evidence["kind"], evidence["kind"]))


def citations_for(ids: list[str], evidence: dict[str, dict[str, Any]]) -> list[Citation]:
    seen: dict[str, Citation] = {}
    for item in ids:
        if item in evidence and item not in seen:
            seen[item] = citation_of(evidence[item])
    return sorted(seen.values(), key=lambda c: (c.authority, c.label))


@lru_cache(maxsize=4)
def _patterns_file(path: str, mtime: float) -> dict[str, Any]:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


def load_patterns(path: Path | None = None) -> dict[str, Any]:
    file = path or KNOWLEDGE_DIR / "issue_patterns.yaml"
    return _patterns_file(str(file), file.stat().st_mtime)


def observation_signals(understanding: VideoUnderstanding) -> set[str]:
    """Which reference patterns the observation hints at. Signals are hints for the checklist and the coverage
    question, never a classification the agent must follow. They are read off the VideoUnderstanding alone: what
    the user answered (who a person is, whether they consented) is for the analyst to weigh, not for this."""
    signals = {"always"}
    if understanding.persons:
        signals.add("person")
    if len(understanding.persons) >= 4:
        signals.add("many_people")
    if understanding.texts:
        signals.add("text")
    if understanding.plates:
        signals.add("plate")
    linked = uses_linked_observations(understanding)
    for person in understanding.persons:
        if linked and person.attributes.get("privacy_contexts"):
            signals.add("sensitive")
        if str(person.attributes.get("age_band", "")) in ("child", "teen"):
            signals.add("minor")
    for segment in understanding.segments:
        description = segment.description or {}
        if description.get("minors_present") is True:
            signals.add("minor")
        if description.get("sensitivity_flags") or (linked and description.get("privacy_contexts")):
            signals.add("sensitive")
        if linked and description.get("place_type") == "home":
            signals.add("private_space")
        if str(description.get("place_type", "")) in ("private_home", "restroom", "changing_room", "hospital_room"):
            signals.add("private_space")
    return signals


def checklist_text(understanding: VideoUnderstanding) -> str:
    data = load_patterns()
    signals = observation_signals(understanding)
    hinted = [p for p in data.get("patterns", []) if p["trigger"] in signals and p["trigger"] != "always"]
    lines = ["참고 패턴 (비구속, 분류를 강제하지 않음):"]
    lines += [f"- {p['id']} {p['name']}: {p['hint']}" for p in data.get("patterns", [])]
    lines.append("")
    lines.append("이 영상의 관찰과 맞닿는 패턴: " + (", ".join(f"{p['id']} {p['name']}" for p in hinted) or "없음"))
    return "\n".join(lines)


def uncovered_patterns(understanding: VideoUnderstanding, analyses: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Patterns the observation hints at that no analysis seems to consider (coverage check, design §5.2)."""
    data = load_patterns()
    signals = observation_signals(understanding) - {"always"}
    text = " ".join(f"{a.get('question_of_law', '')} {a.get('reasoning_ko', '')} {a.get('pattern_ref') or ''}" for a in analyses)
    out = []
    for pattern in data.get("patterns", []):
        if pattern["trigger"] not in signals:
            continue
        if pattern["id"] in text or any(word in text for word in pattern.get("keywords", [])):
            continue
        out.append(pattern)
    return out


def fact_vocabulary() -> str:
    data = load_patterns()
    return "\n".join(f"- {f['key']} ({f['label']}): " + " | ".join(f"{k}={v}" for k, v in f.get("options", {}).items()) for f in data.get("fact_keys", []))
