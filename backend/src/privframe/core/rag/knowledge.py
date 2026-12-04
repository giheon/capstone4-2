"""Original evidence, reading presentation and seed resolution. No analyst policy."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from privframe.core.contracts import AUTHORITY_LABEL
from privframe.core.rag.corpus import CorpusStore
from privframe.core.infra.settings import ROOT

KIND_LABEL = {"law": "법령", "admrul": "고시", "prec": "판례", "detc": "헌재 결정", "expc": "법령해석례", "ppc": "개인정보위 결정", "guideline": "안내서", "mediation": "분쟁조정 사례"}


KNOWLEDGE_DIR = ROOT / "configs" / "knowledge"


def evidence_id(doc_id: str, unit_id: str) -> str:
    return f"{doc_id}#{unit_id}"


def make_evidence(doc_id: str, unit_id: str, citation: str, unit_label: str, kind: str, authority: int | None, text: str,
                  *, ref: str | None = None, at: int | None = None, path: str = "") -> dict[str, Any]:  # fmt: skip
    """One piece of evidence the run received. `ref` is its id when it is a paragraph of a longer unit
    ("doc#unit@start"); `text` is kept as a short excerpt for citations (the agent was shown the whole chunk)."""
    return {
        "id": ref or evidence_id(doc_id, unit_id),
        "doc_id": doc_id,
        "unit_id": unit_id,
        "label": f"{citation} {_place(kind, unit_label, path)}".strip(),
        "kind": kind,
        "authority": authority if authority in (1, 2, 3) else 3,
        "text": " ".join(text.split())[:320],
        "at": at,
    }


def _place(kind: str, unit_label: str, path: str) -> str:
    """Where in the document, for a citation: an article with its 항 ("제15조(…) 제1~2항"), a paragraph of a
    judgment or decision by its own numbering ("이유 2.가."), a guide by its page."""
    if kind in ("law", "admrul"):
        return f"{unit_label} {path}".strip()
    if kind in ("prec", "detc", "ppc", "expc") and path:
        return path if path.startswith(unit_label) or unit_label in ("판례내용", "전문") else f"{unit_label} {path}"
    return unit_label


def format_page(page: dict[str, Any]) -> str:
    """An opened paragraph (or unit) as the agent reads it: the document and what kind of authority it is, the
    reading header (a judgment's order and first holding, who is speaking), then the paragraph between the ones
    next to it, each under the id that cites it."""
    lines = [f"{page['citation']} · {AUTHORITY_LABEL[page['authority'] if page['authority'] in (1, 2, 3) else 3]}", *page["header"]]
    if not page["citable"]:
        lines.append("이 문서는 같은 사건의 경과를 확인하는 용도로만 열 수 있습니다. 근거로 인용할 수 없습니다.")
    for item in page["items"]:
        mark = " ◀ 요청한 단락" if item["target"] and len(page["items"]) > 1 else ""
        lines.append(f"\n[{item['evidence_id']}] {item.get('prefix') or item['label']}{mark}")
        lines.append(item["text"])
    if page.get("links"):
        lines.append("\n↳ 여기 나오는 조문(열 수 있음): " + " ".join(f"[{ref}]" for ref in page["links"]))
    return "\n".join(lines)


def format_hits(hits: list[Any], links: Any = None, queries: int = 1) -> str:
    """Search results as the agent reads them: grouped 규범 · 해석 · 참고, each chunk whole, under the id that cites
    it, with what the text says about who is speaking and the articles it names that can be opened."""
    if not hits:
        return "검색 결과가 없습니다. 질의를 바꾸거나 근거 부족(uncertain)으로 기록하세요."
    groups: dict[int, list[Any]] = {1: [], 2: [], 3: []}
    for hit in hits:
        groups[hit.authority if hit.authority in (1, 2, 3) else 3].append(hit)
    lines = [" · ".join(f"{AUTHORITY_LABEL[a]} {len(items)}" for a, items in groups.items() if items) + f" — {len(hits)}건" + (f" (질의 {queries}개)" if queries > 1 else "")]
    for authority, items in groups.items():
        if not items:
            continue
        lines.append(f"\n[{AUTHORITY_LABEL[authority]}]")
        for hit in items:
            lines.append(f"[{hit.evidence_id or evidence_id(hit.doc_id, hit.unit_id)}] {hit.prefix or f'{hit.citation} {hit.label}'}")
            if "원심" in hit.tags:
                lines.append("  표지: '원심은 …'으로 시작하는 단락 (원심의 판단을 옮긴 부분일 수 있음)")
            if "개별 의견" in hit.tags:
                lines.append("  표지: 반대 · 별개 · 보충의견 제목 아래의 단락")
            lines.append("  " + f"{hit.lead}{hit.text}".strip().replace("\n", "\n  "))
            named = links(hit) if links else []
            if named:
                lines.append("  ↳ 여기 나오는 조문(열 수 있음): " + " ".join(f"[{ref}]" for ref in named))
    return "\n".join(lines)


def distribution(items: list[dict[str, Any]]) -> str:
    """'규범 3 · 해석 2 · 참고 1' — lets the agent see which kinds of sources a search returned."""
    counts: dict[int, int] = {}
    for item in items:
        counts[item["authority"]] = counts.get(item["authority"], 0) + 1
    return " · ".join(f"{AUTHORITY_LABEL[a]} {n}" for a, n in sorted(counts.items())) or "결과 없음"


@dataclass
class Seed:
    evidence: list[dict[str, Any]]
    texts: dict[str, str]  # evidence id → text given to the agent
    missing: list[str]

    def as_prompt(self) -> str:
        return "\n\n".join(f"[{e['id']}] {e['label']} · {AUTHORITY_LABEL[e['authority']]}\n{self.texts[e['id']]}" for e in self.evidence)


def load_seed(store: CorpusStore, path: Path | None = None) -> Seed:
    """Resolve the seed bundle against the corpus that is actually present; absent items are reported, not faked."""
    data = yaml.safe_load((path or KNOWLEDGE_DIR / "seed.yaml").read_text(encoding="utf-8")) or {}
    limit = int(data.get("max_chars_per_unit", 1600))
    evidence: list[dict[str, Any]] = []
    texts: dict[str, str] = {}
    missing: list[str] = []
    for entry in data.get("bundle") or []:
        record = store.find(str(entry.get("doc", "")))
        document = store.load_document(record.doc_id) if record and record.index else None
        if record is None or document is None:
            missing.append(str(entry.get("doc")))
            continue
        for unit_id in entry.get("units") or []:
            unit = document.unit(str(unit_id))
            if unit is None:
                missing.append(f"{record.cite} {unit_id}")
                continue
            item = make_evidence(record.doc_id, unit.unit_id, record.cite, unit.label, record.kind, record.authority, unit.text)
            evidence.append(item)
            texts[item["id"]] = unit.text if len(unit.text) <= limit else unit.text[:limit] + " …(이하 생략: get_document로 전문 열람)"
    return Seed(evidence, texts, missing)
