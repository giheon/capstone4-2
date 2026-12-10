"""Chunkers: how a normalized document is cut into the pieces a search index holds (design 21 §3).

A chunk is a span of a stored unit's text (document, unit, start, end): nothing is rewritten, so a chunk can
always be found again in the original and a quoted sentence can be checked against it. What travels with a
chunk is read from the document by rule, never written by a model:

- `prefix`: a short header for the index ("개인정보 보호법 제25조의2(…)", "대법원 2021. 4. 29. 선고 2020다227455 판결
  · 위자료 · 이유 2.가."). Kept short on purpose: the order and the holding of a judgment are shown when the
  chunk is read (retrieval.reading_header), not put into every chunk's indexed text, where they would make the
  chunks of one judgment look alike to the embedding, BM25 and the reranker;
- `path`: where the chunk sits in the document's own numbering ("이유 2.가.");
- `tags`: what the text itself says about who is speaking ("원심" for a paragraph that begins "원심은 …",
  "개별 의견" under a heading that names a dissenting, separate or supplementary opinion). A tag is shown to
  the reader and never used to drop or rank a chunk: a paragraph that begins with the lower court's view often
  goes on to the court's own assessment.

Rules by kind of document (the same stored units as before; parsers and stored documents are untouched):
- statute, notice: one article = one chunk; an article longer than ARTICLE_CAP is cut between 항 (①②…), or
  between 호 (1. 2. …) when it has no 항, a 단서 staying with its sentence and 목 with their 호;
- judgment: each [n] item of 판시사항 · 판결요지; 【주문】; 【이유】 cut at its numbered headings (1. · 가. · (1) · (가));
  a paragraph longer than CAP is cut at paragraph breaks, then sentence ends; party lines and the judges'
  names are not chunks; 참조조문 · 참조판례 are shown on reading, not searched;
- constitutional court decision, commission decision, interpretation: the same, with headings found inside
  running text (these originals have no line breaks), kept only when they continue the numbering in order;
- guide, casebook (PDF pages): running headers and footers cut off; a page that does not begin with a heading
  continues the last block of the page before it; a block longer than PAGE_CAP is cut at heading, question or
  case-box lines. Tables and boxes are not rebuilt: the stored form is page text only.
"""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from privframe.core.rag import casetext
from privframe.core.rag.corpus import Document, Unit

CAP = 1000  # a paragraph of a judgment or decision
ARTICLE_CAP = 1200  # an article is cut only above this (9 of the Act's 127 articles)
PAGE_CAP = 1200
LEAD_IN = 100  # a piece shorter than this that only introduces the next one is joined to it
VERSIONS = {"article-prefix": 2, "fixed-1200": 2, "fixed-600": 2, "structured": 4, "structured-plain": 4, "structured-holding": 4}  # raise when a chunker's rules change: the index fingerprint carries it (fixed-600 uses fixed-1200's rules)


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    unit_id: str
    label: str
    prefix: str  # the index header: travels with the text so a fragment is never read without its source
    text: str
    kind: str
    authority: int | None
    citation: str
    start: int = 0  # where the text begins in the unit's stored text
    end: int = 0
    whole: bool = True  # the chunk is its whole unit, so its evidence id is "doc#unit"; otherwise "doc#unit@start"
    path: str = ""
    tags: list[str] = field(default_factory=list)
    lead: str = ""  # shown before the text and indexed with it (an interpretation's question before its answer)
    more: list[list[Any]] = field(default_factory=list)  # [unit_id, start, end] of the parts on later units (a block over a page break)
    index_text: str | None = None  # what is embedded and matched when it is not "prefix + lead + text"

    @property
    def indexed_text(self) -> str:
        return self.index_text if self.index_text is not None else f"{self.prefix}\n{self.lead}{self.text}"

    @property
    def evidence_id(self) -> str:
        return f"{self.doc_id}#{self.unit_id}" if self.whole else f"{self.doc_id}#{self.unit_id}@{self.start}"


def parse_evidence_id(value: str) -> tuple[str, str | None, int | None]:
    """"doc#unit@123" → (doc, unit, 123); the unit and the position may be absent."""
    doc, _, rest = value.partition("#")
    unit, _, at = rest.partition("@")
    return doc, unit or None, int(at) if at.isdigit() else None


# ---------- cutting text into spans ----------

# where a long paragraph may be cut: after a sentence ("…한다."), at a line break, and before the bullet of an
# itemized text without sentence ends ("…보여짐○ 따라서 …", "…부합할 것으로 보임- 그러나 …": commission annexes)
_SENTENCE_END = re.compile(r"(?<=[다음함됨임요])\.(?:\s+|(?=[^\d\s.,)]))|\n+|(?<=\S)(?=[○□■◆▶※])|(?<=[음임함됨])\s?(?=-\s)")
_BREAK = re.compile(r"\n+|(?<=[.다])\s+(?=[①-⑳\d가-힣(])|\s+(?=[①-⑳])")


def _trim(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def window_spans(text: str, max_chars: int) -> list[tuple[int, int]]:
    """Cut at a paragraph, sentence or 항 boundary before the limit when there is one, else at the limit
    (the rule of the first chunker, kept so that its pieces stay where they were)."""
    spans, start = [], 0
    while len(text) - start > max_chars:
        window = text[start : start + max_chars]
        cut = max((m.start() for m in _BREAK.finditer(window) if m.start() > max_chars // 3), default=None)
        end = start + (cut if cut is not None else max_chars)
        spans.append(_trim(text, start, end))
        start = end
    spans.append(_trim(text, start, len(text)))
    return [(a, b) for a, b in spans if b > a]


def pack(text: str, start: int, end: int, cap: int) -> list[tuple[int, int]]:
    """[start, end) as pieces no longer than `cap`, cut at paragraph breaks or sentence ends (greedy)."""
    start, end = _trim(text, start, end)
    if end - start <= cap:
        return [(start, end)] if end > start else []
    cuts = [start + m.end() for m in _SENTENCE_END.finditer(text[start:end])]
    cuts = [c for c in cuts if start < c < end] + [end]
    pieces, begin, last = [], start, start
    for cut in cuts:
        if cut - begin > cap and last > begin:
            pieces.append((begin, last))
            begin = last
        while cut - begin > cap:  # one sentence longer than the cap: cut it at a comma or a space near the cap
            window = text[begin : begin + cap]
            at = max(window.rfind(", "), window.rfind("， "))
            at = at + 1 if at > cap // 2 else (window.rfind(" ") if window.rfind(" ") > cap // 2 else cap - 1)
            pieces.append((begin, begin + at + 1))
            begin += at + 1
        last = cut
    pieces.append((begin, end))
    return [(a, b) for a, b in (_trim(text, a, b) for a, b in pieces) if b > a]


# ---------- numbered headings ----------

_GANADA = "가나다라마바사아자차카타파하"
_LEVELS: tuple[tuple[str, str], ...] = (
    ("n", r"(\d{1,2})\."),
    ("g", rf"([{_GANADA}])\."),
    ("pn", r"\((\d{1,2})\)|(\d{1,2})\)"),
    ("pg", rf"\(([{_GANADA}])\)|([{_GANADA}])\)"),
)
_LINE_HEADING = re.compile(r"(?m)^[ \t]*(?:" + "|".join(f"(?P<{name}>{pattern})" for name, pattern in _LEVELS) + r")[ \t]*(?=\S)")
# Inside running text a heading follows the end of a sentence or a closing bracket, and a Korean word follows it.
# A numeral heading ("2. 판 단") also follows a clause that ends without a full stop, as the commission writes
# ("… 받아야 하는지 여부2. 판 단", "… 통보함2. 검토"); a 가나다 heading does not get that latitude, because many
# words end in the same syllables ("…하는가. 살피건대", "평가. 다음으로"). The numbering check does the rest.
_BY_NAME = dict(_LEVELS)
_INLINE_HEADING = re.compile(
    r"(?:(?<=[가-힣.\]】)〕’”])[ \t]*(?P<n>" + _BY_NAME["n"] + r")"
    r"|(?<=[.\]】다)〕’”])[ \t]*(?:" + "|".join(f"(?P<{name}>{_BY_NAME[name]})" for name in ("g", "pn", "pg")) + r"))[ \t]?(?=[가-힣「\[(])"
)
_OPINION = re.compile(r"(반대|별개|보충)\s?의견")
_LOWER_COURT = re.compile(r"^(원심[은이]\s|원심(판결)?의\s?(판단|요지|인정)|제1심[은이]\s)")  # "원심판결은 … 정당하다" is this court speaking


def _value(match: re.Match[str], name: str) -> int | None:
    """The number a heading mark stands for (가 = 1, 나 = 2 …)."""
    text = match.group(name)
    if text is None:
        return None
    inner = re.sub(r"[().\s]", "", text)
    if inner.isdigit():
        return int(inner)
    return _GANADA.index(inner) + 1 if inner in _GANADA else None


_MARK = "(?:" + "|".join(f"(?P<{name}>{pattern})" for name, pattern in _LEVELS) + ")"
_START_HEADING = re.compile(r"[ \t]*" + _MARK + r"[ \t]?(?=[가-힣「\[(])")  # at the very beginning of the text
_SUB_HEADING = re.compile(_MARK + r"[ \t]?(?=[가-힣「\[(])")  # right after a heading's title ("2. 판 단가. 관련 규정…")
TITLE_WINDOW = 40


def headings(text: str, start: int, end: int, *, inline: bool) -> list[tuple[int, int, int, int]]:
    """Numbered headings in [start, end): (position, level, number, where the heading mark ends). A mark is a
    heading only when it continues its level's numbering (1, 2, 3 …; 가, 나, 다 …) under the heading above it,
    which leaves out dates ("2015. 5. 18."), list items inside a sentence and quoted provisions. In running
    text a heading follows the end of a sentence; the first one may open the text, and the first of a deeper
    level may follow its parent's title without a sentence end between them."""
    names = [name for name, _ in _LEVELS]
    found: list[tuple[int, int, int, int]] = []
    expect = [1, 1, 1, 1]

    def consider(match: re.Match[str], deeper_than: int = -1) -> tuple[int, int, int, int] | None:
        level = next(i for i, name in enumerate(names) if match.group(name) is not None)
        number = _value(match, names[level])
        if number is None or level <= deeper_than or number != expect[level]:
            return None
        if inline and level == 0 and re.search(r"\d\.\s*$", text[max(start, match.start() - 4) : match.start()]):
            return None  # "5. 18." of a date
        lead = len(match.group(0)) - len(match.group(0).lstrip())
        return (match.start() + lead, level, number, match.end())

    def accept(heading: tuple[int, int, int, int]) -> None:
        found.append(heading)
        _, level, number, _ = heading
        expect[level] = number + 1
        for deeper in range(level + 1, len(expect)):
            expect[deeper] = 1

    candidates = list((_INLINE_HEADING if inline else _LINE_HEADING).finditer(text, start, end))
    if inline:
        opening = _START_HEADING.match(text, start, end)
        if opening is not None:
            candidates.insert(0, opening)
    for index, match in enumerate(candidates):
        if found and match.start() < found[-1][3]:
            continue  # inside a heading already taken
        heading = consider(match)
        if heading is None:
            continue
        accept(heading)
        if inline:  # the first sub-heading may sit right behind the title, with no sentence end before it
            limit = min(end, heading[3] + TITLE_WINDOW, candidates[index + 1].start() if index + 1 < len(candidates) else end)
            while True:
                sub = next((m for m in _SUB_HEADING.finditer(text, found[-1][3], limit) if consider(m, deeper_than=found[-1][1]) is not None), None)
                if sub is None:
                    break
                accept(consider(sub, deeper_than=found[-1][1]))  # type: ignore[arg-type]
                limit = min(limit, found[-1][3] + TITLE_WINDOW)
    return found


def _path(stack: list[int | None]) -> str:
    out = []
    for level, number in enumerate(stack):
        if number is None:
            continue
        mark = str(number) if level in (0, 2) else _GANADA[number - 1] if 0 < number <= len(_GANADA) else str(number)
        out.append(f"{mark}." if level < 2 else f"({mark})")
    return "".join(out)


@dataclass
class Piece:
    start: int
    end: int
    path: str = ""
    tags: tuple[str, ...] = ()


def numbered_pieces(text: str, start: int, end: int, *, inline: bool, cap: int = CAP, root: str = "") -> list[Piece]:
    """[start, end) cut at its numbered headings; long paragraphs are cut further at sentence ends. A heading with
    nothing under it (a title line) joins the paragraph after it."""
    start, end = _trim(text, start, end)
    marks = headings(text, start, end, inline=inline)
    bounds = [start, *[position for position, *_ in marks if position > start], end]
    stack: list[int | None] = [None, None, None, None]
    opinion_level: int | None = None
    pieces: list[Piece] = []
    carry: int | None = None  # start of a title-only segment waiting for the paragraph after it
    by_position = {position: (level, number, mark_end) for position, level, number, mark_end in marks}
    for a, b in zip(bounds, bounds[1:]):
        tags: list[str] = []
        body_from = a
        if a in by_position:
            level, number, mark_end = by_position[a]
            stack[level] = number
            for deeper in range(level + 1, len(stack)):
                stack[deeper] = None
            if opinion_level is not None and level <= opinion_level:
                opinion_level = None
            title = text[mark_end : min(b, mark_end + 80)].split("\n")[0]
            if _OPINION.search(title):
                opinion_level = level
            body_from = mark_end
        if opinion_level is not None:
            tags.append("개별 의견")
        if _LOWER_COURT.match(text[body_from:b].lstrip()[:14]):
            tags.append("원심")
        a2, b2 = _trim(text, a, b)
        if b2 <= a2:
            continue
        segment = text[a2:b2]
        title_only = not inline and len(segment) < 60 and "\n" not in segment and not re.search(r"[다음함]\.$", segment)
        if title_only and b < end:
            carry = a2 if carry is None else carry
            continue
        begin = carry if carry is not None else a2
        carry = None
        path = f"{root} {_path(stack)}".strip() if root or any(n is not None for n in stack) else ""
        pieces.extend(Piece(x, y, path, tuple(tags)) for x, y in pack(text, begin, b2, cap))
    if carry is not None:
        pieces.extend(Piece(x, y, root, ()) for x, y in pack(text, carry, end, cap))
    return _join_lead_ins(text, pieces, cap)


def _join_lead_ins(text: str, pieces: list[Piece], cap: int) -> list[Piece]:
    """A piece too short to be found by itself ("상고이유를 판단한다.") joins the paragraph it leads into, when
    that paragraph sits under it (its path begins with this piece's path) and the two fit together."""
    out: list[Piece] = []
    index = 0
    while index < len(pieces):
        piece = pieces[index]
        following = pieces[index + 1] if index + 1 < len(pieces) else None
        if following is not None and piece.end - piece.start < LEAD_IN and following.path.startswith(piece.path) and following.end - piece.start <= cap * 1.1 and not text[piece.end : following.start].strip():
            pieces[index + 1] = Piece(piece.start, following.end, following.path, following.tags)
        else:
            out.append(piece)
        index += 1
    return out


_ITEM = re.compile(r"(?m)(?:^|(?<=\s))\[(\d{1,2})\]\s*")


def item_pieces(text: str, cap: int = CAP) -> list[Piece]:
    """The [1] [2] … items of 판시사항 · 판결요지 (in order), or the text as one piece when it has none."""
    marks, expect = [], 1
    for match in _ITEM.finditer(text):
        if int(match.group(1)) == expect:
            marks.append(match.start())
            expect += 1
    if len(marks) < 2:
        return [Piece(a, b) for a, b in pack(text, 0, len(text), cap)]
    bounds = [*marks, len(text)]
    if marks[0] > 0 and text[: marks[0]].strip():
        bounds = [0, *bounds]
    pieces = []
    for number, (a, b) in enumerate(zip(bounds, bounds[1:]), start=1 if bounds[0] == marks[0] else 0):
        pieces.extend(Piece(x, y, f"[{number}]" if number else "") for x, y in pack(text, a, b, cap))
    return pieces


# ---------- statutes ----------

_HANG = re.compile(r"(?m)^[ \t]*([①-⑳])")
_HO = re.compile(r"(?m)^[ \t]*(\d{1,2}(?:의\d+)?)\.\s")


def article_pieces(text: str, cap: int = ARTICLE_CAP) -> list[Piece]:
    """An article as one piece, or cut between 항 (else between 호) when it is longer than `cap`: neighbouring
    항 stay together while they fit, so a 단서 stays with its sentence and 목 with their 호."""
    if len(text) <= cap:
        return [Piece(0, len(text))]
    for pattern, unit_name in ((_HANG, "항"), (_HO, "호")):
        marks = [m.start() for m in pattern.finditer(text)]
        if len(marks) < 2:
            continue
        names = [m.group(1) for m in pattern.finditer(text)]
        bounds = [0, *marks[1:], len(text)] if marks[0] < 80 else [0, *marks, len(text)]
        labels = names if marks[0] < 80 else ["", *names]
        pieces: list[Piece] = []
        begin, first = bounds[0], labels[0]
        for index in range(1, len(bounds)):
            close = bounds[index]
            following = bounds[index + 1] if index + 1 < len(bounds) else None
            if following is None or following - begin > cap:
                last = labels[index - 1]
                name = first if first == last else f"{first}~{last}"
                path = (f"제{_circled(name)}항" if unit_name == "항" else f"제{name}호") if name else ""
                for x, y in pack(text, begin, close, cap):
                    pieces.append(Piece(x, y, path))
                begin = close
                first = labels[index] if index < len(labels) else ""
        return pieces
    return [Piece(a, b) for a, b in pack(text, 0, len(text), cap)]


def _circled(name: str) -> str:
    return "~".join(str(ord(part) - ord("①") + 1) if part and "①" <= part <= "⑳" else part for part in name.split("~"))


# ---------- pages of a guide ----------

_PAGE_FOOT = re.compile(r"^(?:(?P<a>.{2,40}?)\s*\|\s*\d{1,3}|\d{1,3}\s*\|\s*(?P<b>.{2,40})|[-–]?\s*\d{1,3}\s*[-–]?)$")
_BLOCK_START = re.compile(
    r"^(?:사\s?례|참\s?고|Q\s?\d{0,2}\s?[.:)]?|질의|답변|\[?\s?(?:질문|문)\s?\d|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+\s?[.．]|제\s?\d+\s?[장절]|\d{1,2}\s?[.．]\s?[가-힣]|[가-하]\s?[.．]\s?[가-힣]|[□■◆◇▶]\s?[가-힣])"
)


def _lines(text: str) -> list[tuple[int, int]]:
    out, position = [], 0
    for line in text.split("\n"):
        out.append((position, position + len(line)))
        position += len(line) + 1
    return out


def page_content(text: str, running: set[str]) -> tuple[int, int, str]:
    """The page without its running header and footer: (start, end, chapter title read from the footer)."""
    lines = _lines(text)
    first, last, chapter = 0, len(lines) - 1, ""
    while last >= first:
        line = text[lines[last][0] : lines[last][1]].strip()
        foot = _PAGE_FOOT.match(line) if line else None
        if not line or foot or line in running:
            chapter = chapter or ((foot.group("a") or foot.group("b") or "") if foot else "")
            last -= 1
            continue
        break
    while first <= last:
        line = text[lines[first][0] : lines[first][1]].strip()
        if not line or line in running or re.fullmatch(r"\d{1,3}", line):
            first += 1
            continue
        break
    if first > last:
        return 0, 0, chapter.strip()
    return lines[first][0], lines[last][1], chapter.strip()


def page_pieces(text: str, start: int, end: int, cap: int = PAGE_CAP) -> list[tuple[int, int]]:
    """A page as one block, or cut at heading, question and case-box lines when it is longer than `cap`."""
    if end - start <= cap:
        return [(start, end)] if end > start else []
    marks = [a for a, b in _lines(text) if start < a < end and _BLOCK_START.match(text[a:b].strip())]
    bounds = [start, *marks, end]
    blocks: list[tuple[int, int]] = []
    begin = bounds[0]
    for index in range(1, len(bounds)):
        following = bounds[index + 1] if index + 1 < len(bounds) else None
        if following is None or following - begin > cap:
            blocks.extend(pack(text, begin, bounds[index], cap))
            begin = bounds[index]
    return blocks


# ---------- headers ----------


def _case_name(document: Document) -> str:
    api = (document.record.extra or {}).get("api") or {}
    return str(api.get("사건명") or api.get("안건명") or "").strip()


def doc_header(document: Document) -> str:
    """How the document is named in an index header: its citation with what it is about."""
    record = document.record
    if record.kind in ("prec", "detc"):
        name = _case_name(document)
        return f"{record.title}" + (f" · {name[:60]}" if name else "")
    if record.kind in ("ppc", "expc"):
        return re.sub(r"\s*\(null\)", "", record.title)[:140]
    return record.cite


def holding_line(document: Document) -> str:
    """One line that says what the document decided: the first item of 판시사항 (judgments), else of 결정요지,
    else the first sentence of the order."""
    for unit_id in ("판시사항", "결정요지", "판결요지", "회답", "주문"):
        unit = document.unit(unit_id)
        if unit and unit.text.strip():
            pieces = item_pieces(unit.text, cap=300)
            first = unit.text[pieces[0].start : pieces[0].end] if pieces else unit.text
            return " ".join(first.split())[:300]
    return ""


# ---------- chunkers ----------

SEARCHED_UNITS = {
    "prec": ("판시사항", "판결요지", "판례내용"),
    "detc": ("판시사항", "결정요지", "전문"),
    "ppc": ("주문", "결정요지", "이유", "별지", "주요내용"),
    "expc": ("회답", "이유"),
}
_SIGNATURE = re.compile(r"\n\s*(?:대법관|재판관|재판장|판사)\s[^\n]{2,80}$")


def _make(document: Document, unit: Unit, piece: Piece, number: int, header: str, *, lead: str = "") -> Chunk:
    record = document.record
    whole = piece.start == 0 and piece.end >= len(unit.text.rstrip())
    if record.kind in ("law", "admrul"):  # "개인정보 보호법 제15조(개인정보의 수집ㆍ이용) 제1~2항"
        prefix = " ".join(x for x in (header, unit.label, piece.path) if x)
    else:  # "… 판결 · 위자료 · 이유 2.가." (the body's own field name says nothing, its path does)
        label = "" if unit.unit_id in ("판례내용", "전문") or piece.path.startswith(unit.label) else unit.label
        prefix = " · ".join(x for x in (header, label, piece.path) if x)
    return Chunk(
        chunk_id=f"{record.doc_id}::{unit.unit_id}::{piece.start}",
        doc_id=record.doc_id, unit_id=unit.unit_id, label=unit.label,
        prefix=prefix,
        text=unit.text[piece.start : piece.end], kind=record.kind, authority=record.authority, citation=record.cite,
        start=piece.start, end=piece.end, whole=whole, path=piece.path, tags=list(piece.tags), lead=lead,
    )  # fmt: skip


def _judgment_body(unit: Unit, *, inline: bool) -> list[Piece]:
    text = unit.text
    marks = list(casetext.MARKER.finditer(text))
    if not marks:
        return numbered_pieces(text, 0, len(text), inline=inline)
    pieces: list[Piece] = []
    for index, mark in enumerate(marks):
        name = casetext.squeeze(mark.group(1))
        begin, close = mark.end(), marks[index + 1].start() if index + 1 < len(marks) else len(text)
        if name == "주문":
            pieces.extend(Piece(a, b, "주문") for a, b in pack(text, begin, close, CAP))
        elif name == "이유":
            signature = _SIGNATURE.search(text, begin, close)
            pieces.extend(numbered_pieces(text, begin, signature.start() if signature else close, inline=inline, root="이유"))
    return pieces


def _decision_pieces(document: Document, unit: Unit) -> list[Piece]:
    kind, text = document.record.kind, unit.text
    inline = "\n" not in text.strip()
    if unit.unit_id in ("판시사항", "판결요지", "결정요지"):
        pieces = item_pieces(text)
        return pieces if len(pieces) > 1 or len(text) <= CAP else numbered_pieces(text, 0, len(text), inline=inline)
    if unit.unit_id in ("판례내용", "전문"):
        return _judgment_body(unit, inline=inline)
    if kind == "ppc" and unit.unit_id == "주문":
        return [Piece(a, b, "주문") for a, b in pack(text, 0, len(text), CAP)]
    return numbered_pieces(text, 0, len(text), inline=inline, root=unit.label if kind in ("ppc", "expc") else "")


def _guide_chunks(document: Document, header: str) -> list[Chunk]:
    record = document.record
    counts = Counter(line.strip() for unit in document.units for line in set(unit.text.split("\n")) if 2 <= len(line.strip()) <= 60)
    running = {line for line, n in counts.items() if n >= max(4, len(document.units) * 0.3)}
    feet = Counter(page_content(unit.text, running)[2] for unit in document.units)
    titles = {title for title, n in feet.items() if title and n >= max(4, len(document.units) * 0.3)}
    chunks: list[Chunk] = []
    chapter = ""
    for unit in document.units:
        start, end, foot = page_content(unit.text, running)
        chapter = (foot if foot not in titles else "") or chapter
        blocks = page_pieces(unit.text, start, end)
        for number, (a, b) in enumerate(blocks):
            text = unit.text[a:b]
            if sum(text.count(mark) for mark in "·…") > len(text) * 0.2:  # a table of contents: dot leaders, nothing to find
                continue
            first_line = text.split("\n", 1)[0].strip()
            last = chunks[-1] if chunks else None
            continues = number == 0 and last is not None and not _BLOCK_START.match(first_line) and len(last.text) + len(text) <= PAGE_CAP * 1.25 and _follows(last, unit, document)
            if continues and last is not None:
                last.more.append([unit.unit_id, a, b])
                last.text = f"{last.text}\n{text}"
                last.whole = False
                continue
            prefix = " › ".join(x for x in (header, chapter) if x) + f" · {unit.label}"
            chunks.append(Chunk(
                chunk_id=f"{record.doc_id}::{unit.unit_id}::{a}", doc_id=record.doc_id, unit_id=unit.unit_id, label=unit.label, prefix=prefix, text=text,
                kind=record.kind, authority=record.authority, citation=record.cite, start=a, end=b, whole=len(blocks) == 1, path=chapter,
            ))  # fmt: skip
    return chunks


def _follows(last: Chunk, unit: Unit, document: Document) -> bool:
    """Whether `unit` is the page right after the page the chunk ends on, and the chunk reaches that page's end."""
    order = [u.unit_id for u in document.units]
    tail_unit, tail_end = (last.more[-1][0], last.more[-1][2]) if last.more else (last.unit_id, last.end)
    if order.index(unit.unit_id) != order.index(tail_unit) + 1:
        return False
    previous = document.unit(tail_unit)
    return previous is not None and len(previous.text[tail_end:].strip()) < 60  # only a footer is left after the block


def structured(document: Document, *, mode: str = "structured") -> list[Chunk]:
    """The rules above. `mode` only changes what is indexed with each chunk: "structured" the short header,
    "structured-plain" nothing, "structured-holding" the header and one line of what the document decided."""
    record = document.record
    header = doc_header(document)
    chunks: list[Chunk] = []
    if record.kind in ("law", "admrul"):
        for unit in document.units:
            for number, piece in enumerate(article_pieces(unit.text)):
                chunks.append(_make(document, unit, piece, number, f"{record.cite}"))
    elif record.kind in SEARCHED_UNITS:
        question = document.unit("질의요지") if record.kind == "expc" else None
        for unit in document.units:
            if unit.unit_id not in SEARCHED_UNITS[record.kind] or not unit.text.strip():
                continue
            lead = f"질의요지: {' '.join(question.text.split())[:600]}\n" if question is not None and unit.unit_id == "회답" else ""
            for number, piece in enumerate(_decision_pieces(document, unit)):
                chunks.append(_make(document, unit, piece, number, header, lead=lead))
    elif any(unit.meta.get("page") for unit in document.units):
        chunks = _guide_chunks(document, header)
    else:  # a kind without rules of its own: one chunk per unit, long units cut at sentence ends
        for unit in document.units:
            for number, (a, b) in enumerate(pack(unit.text, 0, len(unit.text), ARTICLE_CAP)):
                chunks.append(_make(document, unit, Piece(a, b), number, header))
    seen: set[str] = set()
    for chunk in chunks:  # two pieces can start at one position only by a rule error; keep ids unique anyway
        while chunk.chunk_id in seen:
            chunk.chunk_id += "+"
        seen.add(chunk.chunk_id)
    if mode == "structured-plain":
        for chunk in chunks:
            chunk.index_text = f"{chunk.lead}{chunk.text}"
    elif mode == "structured-holding" and record.kind in SEARCHED_UNITS:
        line = holding_line(document)
        for chunk in chunks:
            if line and chunk.unit_id not in ("판시사항", "결정요지", "회답"):
                chunk.index_text = f"{chunk.prefix}\n[이 글의 판단] {line}\n{chunk.lead}{chunk.text}"
    return chunks


def by_unit(document: Document, max_chars: int = 1200) -> list[Chunk]:
    """One chunk per unit (article, page, field); a long unit is cut and every piece keeps the unit's prefix."""
    record, chunks = document.record, []
    for unit in document.units:
        spans = window_spans(unit.text, max_chars)
        for number, (a, b) in enumerate(spans):
            chunks.append(Chunk(
                f"{record.doc_id}::{unit.unit_id}::{number}", record.doc_id, unit.unit_id, unit.label, f"{record.cite} › {unit.label}", unit.text[a:b],
                record.kind, record.authority, record.cite, start=a, end=b, whole=len(spans) == 1,
            ))  # fmt: skip
    return chunks


def fixed(document: Document, size: int = 1200, overlap: int = 150) -> list[Chunk]:
    """Fixed windows over the whole text, ignoring unit boundaries (the pre-2.0 setting, kept for comparison)."""
    record, chunks = document.record, []
    starts, parts, offset = [], [], 0
    for unit in document.units:
        starts.append((offset, unit))
        parts.append(unit.text)
        offset += len(unit.text) + 1
    text = "\n".join(parts)
    for number, begin in enumerate(range(0, max(len(text), 1), size - overlap)):
        piece = text[begin : begin + size]
        if not piece.strip():
            continue
        at, unit = next((o, u) for o, u in reversed(starts) if o <= begin)
        close = min(begin + size, at + len(unit.text))
        more = [[u.unit_id, 0, min(len(u.text), begin + size - o)] for o, u in starts if begin < o < begin + size]
        chunks.append(Chunk(
            f"{record.doc_id}::w{number}", record.doc_id, unit.unit_id, unit.label, record.cite, piece.strip(), record.kind, record.authority, record.cite,
            start=begin - at, end=close - at, whole=False, more=more,
        ))  # fmt: skip
    return chunks


CHUNKERS: dict[str, Callable[[Document], list[Chunk]]] = {
    "article-prefix": by_unit,
    "fixed-1200": fixed,
    "fixed-600": lambda document: fixed(document, 600, 75),  # design 40: half the window, the same 1/8 overlap
    "structured": structured,
    "structured-plain": lambda document: structured(document, mode="structured-plain"),
    "structured-holding": lambda document: structured(document, mode="structured-holding"),
}
