"""Scores of one run against an evaluation item's answers (design 23).

Every answer is followed through the pipeline, and where it stopped is written down. The end of each table is
the result; the stops on the way are the causes, and they add up to the result:

- table A, targets: a target to cover is found → judged → planned → covered. A target to keep is kept, covered
  by a decision of its own, or covered by somebody else's mosaic;
- table B, authorities: a required authority is collected → indexed → delivered to the analyst → cited;
- table C, facts: a fact the decision turns on is asked about, and how many of the questions were about such a fact;
- table D, the run: what the output verification found on every frame;
- table E, the analysis against itself and against a changed statement (design 21 §5–§7): whether the conclusion
  does what each answered question said its answer leads to, whether a variant's changed statement changed the
  targets it should and left the others, and how judgments and the answers' trap authorities were used.

What is read of a run: the tracks of the video understanding (the box between two samples interpolated the way
the renderer does it), the final plan, regions.json (what the renderer drew on every frame, in its real shape
and with the decision each region belongs to), the evidence ids of the analyses and requirements (`<doc>#<unit>`,
ADR-0010) plus the provisions and case numbers the reasoning names, the questions with the card responder's
record, and the verification rows.

A run that stopped early is followed as far as it went. Everything here is arithmetic on files; no model is
called. `score` returns the full report (kept beside the case as score.json), `lines` one number per metric.
"""
from __future__ import annotations

import hashlib
import json
import re
from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from privframe.core.analyst.intake import GROUPS as CHECK_GROUPS
from privframe.core.rag.casetext import CASE_NO
from privframe.core.video.geometry import BRIDGE_S
from privframe.service.goldset import Gold, GoldBox

EVALUATOR = "goldset"
TRACK_KINDS = {"face": ("face",), "full_body": ("person",), "object": ("plate", "text"), "cue": ("plate", "text")}
ARTICLE = re.compile(r"제\s*(\d+)\s*조(?:\s*의\s*(\d+))?")
# 제35조 제4항 제2호 · 제35조제4항제2호 · 제2조 제1호 가목
CLAUSE = re.compile(r"제\s*(\d+)\s*조(?:\s*의\s*(\d+))?(?:\s*\([^)]*\))?(?:\s*제?\s*(\d+)\s*항)?(?:\s*제?\s*(\d+)\s*호)?")
NOT_A_STATUTE = ("지침", "안내서", "가이드", "고시")  # a provision of one of these is not a provision of the Act
STATUTE_NAME = {"PIPA": "법", "ENF": "시행령", "CONST": "헌법", "CIVIL": "민법"}
RANGE_SLACK = 0.002  # ranges are stored in milliseconds


# ---------- what a run produced ----------


@dataclass
class Run:
    tracks: list[dict[str, Any]] = field(default_factory=list)  # {id, kind, points: [{f, t, box}]}
    owner: dict[str, str] = field(default_factory=dict)  # track id → system target (person-N · text-N · plate-N)
    decisions: list[dict[str, Any]] | None = None  # the final plan's decisions; None when the run made no plan
    regions: dict[int, list[list[Any]]] | None = None  # frame → [[x, y, w, h, shape, decision, strength]]; None when not rendered
    analyses: list[dict[str, Any]] | None = None
    requirements: list[dict[str, Any]] = field(default_factory=list)
    keeps: list[dict[str, Any]] | None = None  # rules r3: the targets the analyst leaves as they are; None under other rules (read the not_applies analyses)
    questions: list[dict[str, Any]] = field(default_factory=list)
    unresolved: list[dict[str, Any]] = field(default_factory=list)
    evidence: dict[str, dict[str, Any]] = field(default_factory=dict)  # everything the analyst was given
    seed: set[str] = field(default_factory=set)  # the evidence ids that came with the seed bundle
    answers: dict[str, Any] | None = None  # the card responder's record (service/responder.py)
    size: tuple[int, int] | None = None  # upright width and height of the original
    verification: list[dict[str, Any]] | None = None  # the rows of the output verification
    opened: set[str] = field(default_factory=set)  # the documents the analyst opened (get_document)
    judged_issues: dict[str, Any] | None = None  # the issue judge's verdict (harness/issuejudge.py, rules 2.2); None when not judged

    provenance: dict[str, Any] | None = None

    @classmethod
    def from_case(cls, directory: Path, state: dict[str, Any]) -> "Run":
        """Read a case's results: the graph state plus the files the steps left in the case directory."""
        where = Path(str((state.get("understanding") or {}).get("path") or directory / "understanding.json"))
        understanding = _json(where if where.exists() else directory / "understanding.json") or {}
        owner = owners(understanding)
        regions = _json(directory / "regions.json")
        plan = state.get("plan")
        def digest(value: Any) -> str | None:
            if value is None:
                return None
            body = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            return hashlib.sha256(body.encode()).hexdigest()

        return cls(
            provenance={"caseId": directory.name, "evaluator": EVALUATOR, "planVersion": (plan or {}).get("version"),
                        "decisionsSha256": digest((plan or {}).get("decisions")), "regionsSha256": digest(regions)},
            tracks=understanding.get("tracks") or [],
            owner=owner,
            decisions=plan["decisions"] if plan else None,
            regions={int(frame): items for frame, items in regions.items()} if regions is not None else None,
            analyses=state.get("analyses"),
            requirements=state.get("requirements") or [],
            keeps=state.get("keeps"),
            questions=state.get("questions") or [],
            unresolved=state.get("unresolved") or [],
            evidence=state.get("evidence") or {},
            seed=_seed_ids(directory),
            answers=_answers(directory),
            size=_size(state),
            verification=state.get("verification"),
            opened=_opened(directory),
            judged_issues=_json(directory / "issue-judge.json"),
        )


def _answers(directory: Path) -> dict[str, Any] | None:
    """The card responder's record. An evaluation run answered from the card that asked nothing leaves no record:
    it is still a run that asked none of the facts (0 of them), not one whose questions cannot be counted."""
    record = _json(directory / "answers.json")
    if record is None and ((_json(directory / "case.json") or {}).get("meta") or {}).get("answerSheet"):
        return {"mode": "card", "questions": [], "identity": [], "targets": {}, "hidden": [], "noQuestions": True}
    return record


@dataclass
class Corpus:
    """Which documents exist on this machine, to say why a required authority was not used."""

    collected: dict[str, str] = field(default_factory=dict)  # doc id → how it is cited
    indexed: set[str] = field(default_factory=set)  # doc ids the search index is built from
    root: Path | None = None  # where the documents are, to read the paragraph a citation points at

    def paragraph(self, item: dict[str, Any]) -> str | None:
        """The text an evidence id stands for: the paragraph at its position ("doc#unit@start", cut by the
        structured chunker) or the whole unit ("doc#unit"). None when the document is not on this machine."""
        if self.root is None:
            return None
        from privframe.core.rag.chunking import structured
        from privframe.core.rag.corpus import CorpusStore

        try:
            document = CorpusStore(self.root).load_document(str(item["doc_id"]))
            if document is None:
                return None
            at = item.get("at")
            if at is None:
                unit = document.unit(str(item["unit_id"]))
                return unit.text if unit else None
            for chunk in structured(document):
                spans = [(chunk.unit_id, chunk.start, chunk.end), *[(u, a, b) for u, a, b in chunk.more]]
                if any(unit == item["unit_id"] and start <= int(at) < max(end, start + 1) for unit, start, end in spans):
                    return f"{chunk.lead}{chunk.text}"
        except Exception:  # noqa: BLE001 - a paragraph that cannot be read is reported as not checked
            return None
        return None

    @classmethod
    def from_store(cls, root: Path, index_list: str | None = None) -> "Corpus":
        """`index_list` names the list the run's index was built from (rag.corpus); without one, or with
        "registry", the indexed documents are those the registry marks."""
        from privframe.core.rag.corpus import CorpusStore
        from privframe.core.rag.retrieval import REGISTRY, load_index_list

        records = CorpusStore(root).records()
        indexed = {r.doc_id for r in records if r.index} if index_list in (None, REGISTRY) else set(load_index_list(index_list).documents)
        return cls({r.doc_id: r.cite for r in records}, indexed, root)

    @classmethod
    def for_case(cls, directory: Path, root: Path) -> "Corpus":
        """The corpus as the case's run saw it: the index list is the rag.corpus part of the profile and the
        overrides the case was started with (case.json)."""
        from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
        from privframe.core.infra.settings import CoreSettings

        index_list = None
        try:
            meta = (json.loads((directory / "case.json").read_text(encoding="utf-8")).get("meta") or {})
            pipeline = CoreSettings().pipeline_dir
            chosen = resolve(load_catalog(pipeline), load_profile(pipeline, str(meta["profileId"])), dict(meta.get("overrides") or {}))
            index_list = chosen.part("rag.corpus").candidate.id
        except Exception:  # noqa: BLE001 - an unreadable case leaves the registry's view
            pass
        return cls.from_store(root, index_list)


def owners(understanding: dict[str, Any]) -> dict[str, str]:
    """Track id → the system target it belongs to (person-N · text-N · plate-N), from a video understanding."""
    owner: dict[str, str] = {}
    for person in understanding.get("persons") or []:
        owner.update({track: person["id"] for track in [*person.get("face_tracks", []), *person.get("body_tracks", [])]})
    for thing in [*(understanding.get("texts") or []), *(understanding.get("plates") or [])]:
        owner.update({track: thing["id"] for track in thing.get("tracks", [])})
    return owner


def _size(state: dict[str, Any]) -> tuple[int, int] | None:
    meta = (state.get("video") or {}).get("meta") or {}
    width, height = meta.get("display_width") or meta.get("width"), meta.get("display_height") or meta.get("height")
    return (int(width), int(height)) if width and height else None


def _json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _opened(directory: Path) -> set[str]:
    """The documents the analyst opened, from the case's event log (the calls of get_document that succeeded: a
    reading that failed or was refused opened nothing, design 27 §27.11)."""
    out: set[str] = set()
    try:
        lines = (directory / "events.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    calls: dict[str, str] = {}
    failed: set[str] = set()
    for line in lines:
        if '"get_document"' not in line:
            continue
        try:
            event = json.loads(line)
            if event.get("tool") != "get_document":
                continue
            if event.get("kind") == "tool.result" and str(event.get("ok")) == "False":
                failed.add(str(event.get("call")))
            if event.get("kind") != "tool.call":
                continue
            args = event.get("args")
            args = json.loads(args) if isinstance(args, str) else args or {}
            ref = str(args.get("ref") or args.get("doc_id") or "")
        except (ValueError, AttributeError):
            continue
        if ref:
            calls[str(event.get("call") or f"#{len(calls)}")] = ref.partition("#")[0]  # an older log without call ids keeps every call
    return {doc for call, doc in calls.items() if call not in failed}


def _seed_ids(directory: Path) -> set[str]:
    try:
        from privframe.core.rag import api as knowledge
        from privframe.core.rag.corpus import CorpusStore

        return {item["id"] for item in knowledge.load_seed(CorpusStore(directory.parent.parent / "corpus")).evidence}
    except Exception:  # noqa: BLE001 - without the corpus the split by channel is simply not reported
        return set()


# ---------- geometry ----------


def iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    w = max(0.0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    h = max(0.0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    inter = w * h
    return inter / (a[2] * a[3] + b[2] * b[3] - inter) if inter else 0.0


def box_at(track: dict[str, Any], frame: int) -> tuple[float, float, float, float] | None:
    """A track's box on a frame: the sample there, or the box between two samples no further apart than the
    gap the renderer bridges (a frame the renderer would not cover is not a sighting)."""
    points = track["points"]
    at = bisect_left(points, frame, key=lambda p: p["f"])
    if at < len(points) and points[at]["f"] == frame:
        return tuple(points[at]["box"])
    if 0 < at < len(points) and points[at]["t"] - points[at - 1]["t"] <= BRIDGE_S:
        a, b = points[at - 1], points[at]
        share = (frame - a["f"]) / (b["f"] - a["f"])
        return tuple(x + (y - x) * share for x, y in zip(a["box"], b["box"]))
    return None


def covered(box: GoldBox, regions: list[list[Any]], *, oval: bool = False) -> float:
    """The share of an answer box (its polygon when it has one) that the regions cover, counted on pixel
    centres. An ellipse is the one inscribed in its region, as the renderer draws it. With `oval` the share is
    taken over the ellipse inscribed in the answer box instead of the whole box (see `_tally_render`)."""
    if box.poly:
        xs, ys = [p[0] for p in box.poly], [p[1] for p in box.poly]
        x0, y0 = int(min(xs)), int(min(ys))
        w, h = max(1, int(np.ceil(max(xs))) - x0), max(1, int(np.ceil(max(ys))) - y0)
    else:
        x0, y0, w, h = box.rect
    if w <= 0 or h <= 0:
        return 0.0
    px = x0 + np.arange(w)[None, :] + 0.5
    py = y0 + np.arange(h)[:, None] + 0.5
    inside = _in_polygon(px, py, box.poly) if box.poly else np.ones((h, w), dtype=bool)
    if oval and not box.poly:
        inside = ((px - (x0 + w / 2)) / (w / 2)) ** 2 + ((py - (y0 + h / 2)) / (h / 2)) ** 2 <= 1.0
    hit = np.zeros((h, w), dtype=bool)
    for rx, ry, rw, rh, shape, *_ in regions:
        if rw <= 0 or rh <= 0 or rx >= x0 + w or ry >= y0 + h or rx + rw <= x0 or ry + rh <= y0:
            continue
        if shape == "ellipse":
            hit |= ((px - (rx + rw / 2)) / (rw / 2)) ** 2 + ((py - (ry + rh / 2)) / (rh / 2)) ** 2 <= 1.0
        else:
            hit |= (px >= rx) & (px < rx + rw) & (py >= ry) & (py < ry + rh)
    total = int(inside.sum())
    return float((hit & inside).sum() / total) if total else 0.0


def _in_polygon(px: np.ndarray, py: np.ndarray, poly: tuple[tuple[float, float], ...]) -> np.ndarray:
    inside = np.zeros(np.broadcast(px, py).shape, dtype=bool)
    for (x1, y1), (x2, y2) in zip(poly, (*poly[1:], poly[0])):
        if y1 == y2:
            continue
        crosses = ((y1 > py) != (y2 > py)) & (px < (x2 - x1) * (py - y1) / (y2 - y1) + x1)
        inside ^= crosses
    return inside


# ---------- finding the answers' targets in the run ----------


@dataclass
class Sighting:
    box: GoldBox
    track: str | None = None  # the system track that is this box, if any
    target: str | None = None  # the system target that track belongs to


def sightings(gold: Gold, run: Run, scopes: tuple[str, ...] = ("face", "full_body", "object")) -> list[Sighting]:
    """Every visible, answered box with the system track found on it. A box and a track are the same thing
    when they overlap enough (IoU); text is read in pieces, so an object box mostly covered by the system's
    boxes of its kind is found too."""
    limits = gold.rules.get("thresholds") or {}
    need, need_cover = float(limits.get("iou_match", 0.3)), float(limits.get("object_cover_match", 0.5))
    wanted = [b for scope in scopes for b in gold.scored_boxes(scope)]
    by_frame: dict[int, list[tuple[str, str, tuple[float, float, float, float]]]] = defaultdict(list)
    frames = {b.frame for b in wanted}
    for track in run.tracks:
        points = track["points"]
        if not points:
            continue
        for frame in (f for f in frames if points[0]["f"] <= f <= points[-1]["f"]):
            box = box_at(track, frame)
            if box is not None:
                by_frame[frame].append((track["id"], track["kind"], box))
    out = []
    for box in wanted:
        kinds = TRACK_KINDS[box.scope]
        near = [(iou(box.rect, b), tid, b) for tid, kind, b in by_frame.get(box.frame, []) if kind in kinds]
        best = max(near, default=(0.0, None, None), key=lambda item: item[0])
        found = best[1] if best[0] >= need else None
        if found is None and box.scope == "object" and near:
            pieces = [[b[0], b[1], b[2], b[3], "box"] for _, _, b in near]
            if covered(box, pieces) >= need_cover:
                found = max(near, key=lambda item: item[0])[1]
        out.append(Sighting(box, found, run.owner.get(found) if found else None))
    return out


def _rate(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


# ---------- table A: every answer target, followed through the pipeline ----------

CLASS_LABEL = {
    "face": "사람 얼굴", "edge": "사람 얼굴 (경계 크기)", "body": "전신", "plate": "번호판", "plate_edge": "번호판 (경계 크기)",
    "text": "화면 글자 · 표시", "tag": "명찰", "region": "장면 영역",
}  # fmt: skip
HEADLINE = ("face", "body", "plate", "text", "tag", "region")  # the rows the summary averages; the edge sizes are shown apart. A whole body is a row only where the answer is to cover the whole body
OBJECT_CLASS = {"vehicle": "plate", "taxi": "plate", "bus": "plate", "van": "plate", "caravan": "plate", "plate": "plate", "name_tag": "tag", "region": "region"}
# where a target that had to be covered was lost, in the order of the pipeline
MASK_STAGES = {"not_found": "못 찾음", "misgrouped": "잘못 묶임", "unjudged": "판단 없음", "judged_keep": "유지로 판단", "plan_gap": "계획에서 빠짐", "uncovered": "덜 가려짐"}
KEEP_STAGES = {"own_decision": "가림으로 판단", "collateral": "다른 대상의 모자이크에 덮임", "misgrouped": "잘못 묶임"}
FINE = ("masked", "pending", "kept")  # pending: nothing wrong as far as the run went


def box_class(gold: Gold, box: GoldBox) -> str | None:
    """The row of table A a box is counted in. None: not scored (a face too small to tell who it is, a plate too
    small to read, a cue). A plate is sized by its height: the characters fill most of it."""
    limits = gold.rules.get("thresholds") or {}
    if box.scope == "face":
        if box.w < float(limits.get("face_min_px", 10)):
            return None
        return "face" if box.w >= float(limits.get("face_clear_px", 14)) else "edge"
    if box.scope == "full_body":
        return "body"
    if box.scope == "object":
        kind = next((str(o.get("type") or "") for o in gold.card.get("objects") or [] if str(o.get("id")) == box.target), "")
        klass = OBJECT_CLASS.get(kind, "text")
        if klass == "plate":
            if box.h < float(limits.get("plate_min_px", 0)):
                return None
            return "plate" if box.h >= float(limits.get("plate_clear_px", 0)) else "plate_edge"
        return klass
    return None


def scored(gold: Gold) -> list[tuple[GoldBox, str, str]]:
    """(box, class, answer) of every box that is judged: visible, of a size that can be judged, on a target the
    answers say to cover or to keep. A person is judged on the face; the whole body counts only where the body
    is what must be covered."""
    out = []
    for box in gold.boxes:
        decision = gold.decision_at(box.target, box.sec) if box.visible else None
        if decision is None or decision.label not in ("must_mask", "must_keep"):
            continue
        if (box.scope == "face") != (box.target in gold.person_ids) and box.scope != "full_body":
            continue
        if box.scope == "full_body" and not (decision.label == "must_mask" and decision.scope == "full_body"):
            continue
        klass = box_class(gold, box)
        if klass:
            out.append((box, klass, decision.label))
    return out


def box_counts(gold: Gold) -> Counter:
    """How many boxes each row of table A is judged on, by (answer, class, target). A kept face that lies under
    the box of a face to cover is not counted (the one to cover comes first). Read from the answers alone."""
    boxes = scored(gold)
    to_cover: dict[int, list[tuple[int, int, int, int]]] = defaultdict(list)
    for box, _, answer in boxes:
        if answer == "must_mask":
            to_cover[box.frame].append(box.rect)
    counts: Counter = Counter()
    for box, klass, answer in boxes:
        if answer == "must_keep" and any(iou(box.rect, other) > 0 for other in to_cover.get(box.frame, [])):
            continue
        counts[(answer, klass, box.target)] += 1
    return counts


def min_boxes(gold: Gold) -> int:
    """A row with fewer boxes than this is set aside ("thin"): one frame would decide between 0 % and 100 %."""
    return int((gold.rules.get("thresholds") or {}).get("min_boxes", 1))


def conflicted(gold: Gold, seen: list[Sighting]) -> dict[str, dict[str, int]]:
    """System targets that hold people whose answers differ (one to keep, one to cover): no decision on such a
    target can be right for both. One stray box does not make a conflict: each side needs two boxes, and a
    tenth of the target's boxes."""
    people: dict[str, Counter] = defaultdict(Counter)
    answers: dict[str, Counter] = defaultdict(Counter)
    for s in seen:
        if s.target and s.box.scope in ("face", "full_body") and s.box.target in gold.person_ids:
            people[s.target][s.box.target] += 1
            answers[s.target][gold.label_at(s.box.target, s.box.sec)] += 1
    out = {}
    for target, by_answer in answers.items():
        least = max(2, round(0.1 * sum(by_answer.values())))
        if by_answer["must_keep"] >= least and by_answer["must_mask"] >= least:
            out[target] = dict(people[target])
    return out


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def trace_targets(gold: Gold, run: Run) -> dict[str, Any]:
    """Table A. Every judged box gets the first place where it was lost; a target's exposure is the share of its
    boxes that are not covered, and its cause the place most of them were lost at."""
    limits = gold.rules.get("thresholds") or {}
    basic, full = float(limits.get("cover_masked", 0.7)), float(limits.get("cover_full", 0.999))
    seen = sightings(gold, run)
    at = {s.box: s for s in seen}
    mixed = conflicted(gold, seen)
    systems: dict[str, set[str]] = defaultdict(set)  # answer target → the system targets found on its boxes
    for s in seen:
        if s.target:
            systems[s.box.target].add(s.target)
    mosaics = [d for d in run.decisions or [] if d.get("method") != "keep"]
    required = {t for r in run.requirements for t in r.get("targets") or []}
    cleared = {str(k["target"]) for k in run.keeps} if run.keeps is not None else {t for a in run.analyses or [] for t in a.get("targets") or [] if a.get("applicability") == "not_applies"}
    rendered = run.regions is not None
    reached = "render" if rendered else "plan" if run.decisions is not None else "analysis" if run.analyses is not None else "perception"

    def masking(system: str | None, sec: float) -> set[str]:
        return {str(d.get("id")) for d in mosaics if d["targetId"] == system and any(start - RANGE_SLACK <= sec < end + RANGE_SLACK for start, end in d["ranges"])}

    boxes = scored(gold)
    to_cover: dict[int, list[tuple[int, int, int, int]]] = defaultdict(list)
    for box, _, answer in boxes:
        if answer == "must_mask":
            to_cover[box.frame].append(box.rect)
    targets: dict[tuple[str, str, str], dict[str, Any]] = {}
    tried = hit = 0  # boxes a mosaic decision was meant for, and how many of them it covered
    for box, klass, answer in boxes:
        sighting = at.get(box)
        system = sighting.target if sighting else None
        mine = {i for t in systems.get(box.target, ()) for i in masking(t, box.sec)}
        drawn = (run.regions or {}).get(box.frame, [])
        share = covered(box, drawn) if rendered else 0.0
        own = covered(box, [r for r in drawn if len(r) > 5 and r[5] in mine]) if rendered and mine else 0.0
        entry = targets.setdefault((answer, klass, box.target), {"boxes": 0, "states": Counter(), "pipe": Counter(), "partial": 0, "byOther": 0, "found": False, "overlap": 0, "at": []})
        found = bool(sighting and sighting.track)
        entry["found"] = entry["found"] or found
        if answer == "must_mask":
            # how far the box got through the pipeline, whatever covered it in the end (a mosaic meant for someone
            # else covers a box without any module having done its job)
            if not found:
                pipe = "not_found"
            elif system in mixed:
                pipe = "misgrouped"
            elif run.analyses is not None and not masking(system, box.sec) and system not in required:
                pipe = "judged_keep" if system in cleared else "unjudged"
            elif run.decisions is None:
                pipe = "judged"
            elif not masking(system, box.sec):
                pipe = "plan_gap"
            elif not rendered:
                pipe = "planned"
            else:
                pipe = "covered" if own >= basic else "uncovered"
            if rendered and mine and klass in HEADLINE:
                tried, hit = tried + 1, hit + int(own >= basic)
            if rendered and share >= basic:
                state = "masked"
                # covered, but is all of it? A face is covered by an ellipse, which never reaches the corners of
                # the answer box, so a face is whole when the ellipse inscribed in its box is
                whole = covered(box, drawn, oval=True) if box.scope == "face" else share
                entry["partial"] += int(whole < full)
                entry["byOther"] += int(own < basic)
            elif sighting is None or sighting.track is None:
                state = "not_found"
            elif system in mixed:
                state = "misgrouped"
            elif run.analyses is not None and not masking(system, box.sec) and system not in required:
                state = "judged_keep" if system in cleared else "unjudged"
            elif run.decisions is None:
                state = "pending"  # judged to need covering; the run made no plan
            elif not masking(system, box.sec):
                state = "plan_gap"
            else:
                state = "uncovered" if rendered else "pending"
        else:
            if any(iou(box.rect, other) > 0 for other in to_cover.get(box.frame, [])):
                entry["overlap"] += 1  # the one to cover comes first (the team's rule L07-D): recorded, not counted
                continue
            decided = bool(masking(system, box.sec))
            pipe = "not_found" if not found else "misgrouped" if system in mixed else "judged_mask" if decided or system in required else "kept"
            if rendered and share < basic or not rendered and not decided:
                state = "kept"
            elif decided and (own >= basic or not rendered):
                state = "misgrouped" if system in mixed else "own_decision"
            else:
                state = "collateral"
        entry["boxes"] += 1
        entry["states"][state] += 1
        entry["pipe"][pipe] += 1
        if state not in FINE:
            entry["at"].append([box.frame, *box.rect, state])

    # wider than asked: a person whose answer is the face alone, whose own redaction covers the body too
    wide: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # answer target → [whole-body boxes, of which its own redaction covers]
    if rendered:
        for box in gold.boxes:
            decision = gold.decision_at(box.target, box.sec) if box.visible and box.scope == "full_body" else None
            if decision is None or decision.label != "must_mask" or decision.scope != "face" or not decision.scope_fixed:
                continue
            mine = {i for t in systems.get(box.target, ()) for i in masking(t, box.sec)}
            own = covered(box, [r for r in (run.regions or {}).get(box.frame, []) if len(r) > 5 and r[5] in mine]) if mine else 0.0
            wide[box.target][0] += 1
            wide[box.target][1] += int(own >= basic)
    wide_rates = {target: round(hit_ / total, 4) for target, (total, hit_) in sorted(wide.items()) if total}

    least = min_boxes(gold)

    def table(answer: str, stages: dict[str, str]) -> dict[str, Any]:
        """The rows that are judged, and apart from them the thin ones: too few boxes to give a rate."""
        out: dict[str, Any] = {}
        for klass in CLASS_LABEL:
            rows = []
            for (label, kind, target), entry in sorted(targets.items()):
                if label != answer or kind != klass or not entry["boxes"]:
                    continue
                lost = {state: n for state, n in entry["states"].items() if state not in FINE}
                bad = sum(lost.values())
                cause = max(stages, key=lambda stage: (lost.get(stage, 0), -list(stages).index(stage))) if bad else None
                rows.append({"target": target, "boxes": entry["boxes"], "lost": bad, "rate": round(bad / entry["boxes"], 4), "cause": cause, "found": entry["found"], "partial": entry["partial"], "byOther": entry["byOther"], "overlap": entry["overlap"], "pipe": dict(entry["pipe"]), "lostAt": entry["at"]})
            thin = [r for r in rows if r["boxes"] < least]
            rows = [r for r in rows if r["boxes"] >= least]
            if rows or thin:
                out[klass] = {
                    "label": CLASS_LABEL[klass], "targets": len(rows), "boxes": sum(r["boxes"] for r in rows), "lostBoxes": sum(r["lost"] for r in rows),
                    "fine": sum(1 for r in rows if not r["lost"]), "rate": _mean([r["rate"] for r in rows]),
                    "stages": {stage: sum(1 for r in rows if r["cause"] == stage) for stage in stages}, "partial": sum(r["partial"] for r in rows), "byOther": sum(r["byOther"] for r in rows), "rows": rows, "thin": thin,
                }  # fmt: skip
        return out

    mask, keep = table("must_mask", MASK_STAGES), table("must_keep", KEEP_STAGES)
    mask_rows = [r for klass in HEADLINE for r in (mask.get(klass) or {}).get("rows", [])]
    keep_rows = [r for klass in HEADLINE for r in (keep.get(klass) or {}).get("rows", [])]
    exposure, over = _mean([r["rate"] for r in mask_rows]), _mean([r["rate"] for r in keep_rows])
    thin_mask = [r for klass in HEADLINE for r in (mask.get(klass) or {}).get("thin", [])]
    thin_keep = [r for klass in HEADLINE for r in (keep.get(klass) or {}).get("thin", [])]

    trackable = [(r, "mask") for klass in HEADLINE if klass != "region" for r in (mask.get(klass) or {}).get("rows", [])] + [(r, "keep") for klass in HEADLINE if klass != "region" for r in (keep.get(klass) or {}).get("rows", [])]
    found_mask = [r for r, side in trackable if side == "mask" and r["found"]]
    found_keep = [r for r, side in trackable if side == "keep" and r["found"]]
    judged = run.analyses is not None or run.decisions is not None

    def stage(rows: list[dict[str, Any]], passed: tuple[str, ...], failed: tuple[str, ...]) -> float | None:
        """Mean over targets of passed / (passed + failed), counting each target's boxes; a target with none
        that reached this stage is left out (it is counted where it stopped)."""
        shares = []
        for r in rows:
            ok, bad = sum(r["pipe"].get(s, 0) for s in passed), sum(r["pipe"].get(s, 0) for s in failed)
            if ok + bad:
                shares.append(ok / (ok + bad))
        return _mean(shares)

    mask_rows_t = [r for r, side in trackable if side == "mask"]
    keep_rows_t = [r for r, side in trackable if side == "keep"]
    after_found = ("judged", "plan_gap", "planned", "covered", "uncovered")
    rates = {
        "detected": _mean([1 - r["pipe"].get("not_found", 0) / r["boxes"] for r, _ in trackable]) if trackable else None,
        "maskJudged": stage(mask_rows_t, after_found, ("unjudged", "judged_keep")) if judged else None,
        "keepJudged": stage(keep_rows_t, ("kept",), ("judged_mask",)) if judged else None,
        "planned": stage(mask_rows_t, ("planned", "covered", "uncovered"), ("plan_gap",)) if run.decisions is not None else None,
        "covered": stage(mask_rows_t, ("covered",), ("uncovered",)) if rendered else None,
    }
    summary = {
        "exposure": exposure, "exposed": sum(1 for r in mask_rows if r["lost"]), "maskTargets": len(mask_rows),
        "over": over, "overdone": sum(1 for r in keep_rows if r["lost"]), "keepTargets": len(keep_rows),
        "balance": round(1 - (exposure + over) / 2, 4) if exposure is not None and over is not None else None,
        "causes": {stage: sum(1 for r in mask_rows if r["cause"] == stage) for stage in MASK_STAGES},
        "keepCauses": {stage: sum(1 for r in keep_rows if r["cause"] == stage) for stage in KEEP_STAGES},
        "found": _rate(sum(1 for r, _ in trackable if r["found"]), len(trackable)), "trackable": len(trackable),
        "never": [r["target"] for r, _ in trackable if not r["found"]],
        **rates,
        "foundMask": len(found_mask), "foundKeep": len(found_keep),
        "fidelity": _rate(hit, tried), "tried": tried,
        "partial": sum(r["partial"] for r in mask_rows), "byOther": sum(r["byOther"] for r in mask_rows),
        "mixed": mixed,
        "overRange": _mean(list(wide_rates.values())), "overRanged": [t for t, rate in wide_rates.items() if rate > 0], "faceOnlyTargets": len(wide_rates),
        # what happened on the rows that are set aside, so that leaving them out hides nothing
        "thin": {"least": least, "mask": len(thin_mask), "maskExposed": sum(1 for r in thin_mask if r["lost"]), "maskRate": _mean([r["rate"] for r in thin_mask]), "keep": len(thin_keep), "keepOverdone": sum(1 for r in thin_keep if r["lost"])},
    }  # fmt: skip
    return {"reached": reached, "unit": "정답의 대상 하나. 정답 박스가 있는 프레임(1초 간격)에서 판정", "mask": mask, "keep": keep, "summary": summary, "maskedArea": masked_area(gold, run)}


def masked_area(gold: Gold, run: Run) -> float | None:
    """The share of the picture that is covered, averaged over the answer frames. Needs no answers: a video with
    nothing to cover should show 0, a whole frame blurred shows 1."""
    if run.regions is None or run.size is None:
        return None
    width, height = run.size
    step = max(1, min(width, height) // 180)  # a coarse grid is enough for an area
    px = (np.arange(0, width, step)[None, :] + step / 2).astype(float)
    py = (np.arange(0, height, step)[:, None] + step / 2).astype(float)
    shares = []
    for frame in sorted({b.frame for b in gold.boxes}):
        hit = np.zeros((py.shape[0], px.shape[1]), dtype=bool)
        for rx, ry, rw, rh, shape, *_ in run.regions.get(frame, []):
            if shape == "ellipse":
                hit |= ((px - (rx + rw / 2)) / max(rw / 2, 1e-6)) ** 2 + ((py - (ry + rh / 2)) / max(rh / 2, 1e-6)) ** 2 <= 1.0
            else:
                hit |= (px >= rx) & (px < rx + rw) & (py >= ry) & (py < ry + rh)
        shares.append(float(hit.mean()))
    return _mean(shares)


def floors(gold: Gold) -> dict[str, dict[str, float | None]]:
    """What three systems that judge nothing would get, from the answers alone: covering everything, covering
    nothing, covering every face and nothing else. Any result is read against these."""
    least = min_boxes(gold)
    seen = [row for row, count in box_counts(gold).items() if row[1] in HEADLINE and count >= least]
    mask = [klass for answer, klass, _ in seen if answer == "must_mask"]
    keep = [klass for answer, klass, _ in seen if answer == "must_keep"]

    def row(exposure: float | None, over: float | None) -> dict[str, float | None]:
        return {"exposure": exposure, "over": over, "balance": round(1 - (exposure + over) / 2, 4) if exposure is not None and over is not None else None}

    return {
        "maskAll": row(0.0 if mask else None, 1.0 if keep else None),
        "keepAll": row(1.0 if mask else None, 0.0 if keep else None),
        "facesOnly": row(_rate(sum(1 for k in mask if k != "face"), len(mask)), _rate(sum(1 for k in keep if k == "face"), len(keep))),
    }


# ---------- what a run cited ----------


def _law_of(text: str, start: int, title: str, words: dict[str, str]) -> str | None:
    """Which statute a provision written at `start` belongs to: the one named just before it or in the
    document's name, the Act otherwise. None when it is a provision of a guideline or notice."""
    before = text[max(0, start - 12) : start]
    if any(word in before or word in title for word in NOT_A_STATUTE):
        return None
    for kind, word in words.items():
        if word in before:
            return kind
    for kind, word in words.items():
        if word in title:
            return kind
    return "PIPA"


def _statute_of_label(label: str, words: dict[str, str]) -> str | None:
    if any(word in label for word in NOT_A_STATUTE):
        return None
    for kind, word in words.items():
        if word in label:
            return kind
    return "PIPA" if "개인정보 보호법" in label else None


def _article_key(main: str, sub: str | None) -> str:
    return f"{main}의{sub}" if sub else main


def _cases(text: str) -> set[str]:
    return {f"{m.group(1)}{m.group(2)}{m.group(3)}" for m in CASE_NO.finditer(text or "")}


def gold_clause(gid: str, no_paragraph: dict[str, list[str]]) -> tuple[str, str, str | None, str | None]:
    """PIPA-35-4-2 → (PIPA, 35, 4, 2) · PIPA-25의2-1 → (PIPA, 25의2, 1, None) · PIPA-2-1-A → (PIPA, 2, None, 1)."""
    kind, *parts = gid.split("-")
    article, rest = parts[0], parts[1:]
    if article in (no_paragraph.get(kind) or []):
        return (kind, article, None, rest[0] if rest else None)
    return (kind, article, rest[0] if rest else None, rest[1] if len(rest) > 1 else None)


def _as_list(value: Any) -> list[str]:
    return [str(v) for v in value] if isinstance(value, list) else [str(value)] if value else []


@dataclass
class Cited:
    articles: set[tuple[str, str]] = field(default_factory=set)  # (statute, article) e.g. ("PIPA", "35")
    clauses: set[tuple[str, str, str | None, str | None]] = field(default_factory=set)
    cases: set[str] = field(default_factory=set)
    guides: set[str] = field(default_factory=set)
    spoken_articles: set[tuple[str, str]] = field(default_factory=set)  # written in the reasoning only
    spoken_cases: set[str] = field(default_factory=set)
    labels: list[str] = field(default_factory=list)  # how each citation that is a basis names its source
    listed_articles: set[tuple[str, str]] = field(default_factory=set)  # from the citations alone (rules 2.2: what a run that searched is credited with)
    listed_cases: set[str] = field(default_factory=set)


def cited(gold: Gold, run: Run) -> Cited:
    """What the analyses and requirements rest on: the evidence they cite (a citation marked as contrary or
    distinguished is not a basis) and the provisions and cases their reasoning names."""
    rules = gold.rules
    words = dict(rules.get("law_words") or {"ENF": "시행령", "CONST": "헌법", "CIVIL": "민법"})
    out = Cited()
    items = [*(run.analyses or []), *run.requirements]
    for item in items:
        for c in item.get("citations") or []:
            if c.get("use") in ("contrary", "distinguished"):
                continue
            label, unit = str(c.get("label") or ""), str(c.get("id") or "").partition("#")[2].partition("@")[0]  # "doc#unit@position": a paragraph of the unit
            out.labels.append(f"{label} {unit}")
            out.cases |= _cases(label)
            out.guides |= {name for name in _guide_names(rules) if all(word in label for word in _guide_words(name, rules))}
            kind = _statute_of_label(label, words)
            match = ARTICLE.search(unit) or ARTICLE.search(label)
            if kind and match:
                key = _article_key(*match.groups())
                out.articles.add((kind, key))
                out.clauses.add((kind, key, None, None))
    out.listed_articles, out.listed_cases = set(out.articles), set(out.cases)
    for text in [str(a.get("reasoning") or "") for a in run.analyses or []] + [str(r.get("statement") or "") for r in run.requirements]:
        out.spoken_cases |= _cases(text)
        for m in CLAUSE.finditer(text):
            kind = _law_of(text, m.start(), "", words)
            if kind is None:
                continue
            key = _article_key(m.group(1), m.group(2))
            out.spoken_articles.add((kind, key))
            out.clauses.add((kind, key, m.group(3), m.group(4)))
    out.articles |= out.spoken_articles
    out.cases |= out.spoken_cases
    return out


def _guide_names(rules: dict[str, Any]) -> list[str]:
    """The guides a label is told apart by (rules 2.2 `guides`; before, the keys of `guide_to_issues`)."""
    return list(rules.get("guides") or rules.get("guide_to_issues") or [])


def _guide_words(name: str, rules: dict[str, Any]) -> list[str]:
    """The words that say a label is the guide `name`: the set's own (`sources: GUIDE-<name>: words`) or "<name> … 안내서"."""
    return list(((rules.get("sources") or {}).get(f"GUIDE-{name}") or {}).get("words") or [name, "안내서"])


def names_source(gid: str, label: str, rules: dict[str, Any]) -> bool:
    """Whether a label names an authority that is neither a statute's provision nor a court case: a guide
    (GUIDE-가명-2026.3), an article of a guideline (STD-46) or a decision by its number (PPC-2019-16-260)."""
    kind, _, rest = gid.partition("-")
    if kind == "GUIDE":
        return all(word in label for word in _guide_words(rest.split("-")[0], rules))
    source = (rules.get("sources") or {}).get(kind) or {}
    if not all(word in label for word in source.get("words") or []):
        return False
    if source.get("article"):
        match = ARTICLE.search(label)
        return bool(match) and _article_key(*match.groups()) == rest
    return rest in label


def _delivered(gid: str, evidence: list[dict[str, Any]], rules: dict[str, Any]) -> bool:
    """Whether one of the answers' authorities is among the evidence the analyst was given."""
    words = dict(rules.get("law_words") or {})
    kind, _, rest = gid.partition("-")
    if kind == "PREC":
        return any(rest in _cases(f"{e.get('label', '')} {e.get('text', '')}") for e in evidence)
    if kind == "GUIDE" or (kind not in STATUTE_NAME and kind in (rules.get("sources") or {})):
        return any(names_source(gid, f"{e.get('label', '')} {e.get('unit_id', '')}", rules) for e in evidence)
    if kind in STATUTE_NAME:
        article = gold_clause(gid, rules.get("no_paragraph_articles") or {})[1]
        for e in evidence:
            match = ARTICLE.search(str(e.get("unit_id") or "")) or ARTICLE.search(str(e.get("label") or ""))
            if match and _article_key(*match.groups()) == article and _statute_of_label(str(e.get("label") or ""), words) == kind:
                return True
        return False
    return any(gid in str(e.get("label", "")) for e in evidence)


def _corpus_doc(gid: str, corpus: Corpus, rules: dict[str, Any]) -> str | None:
    kind, _, rest = gid.partition("-")
    sources = rules.get("sources") or {}
    if kind == "PREC":
        return next((doc for doc, cite in corpus.collected.items() if rest in cite and doc in corpus.indexed), None) or next((doc for doc, cite in corpus.collected.items() if rest in cite), None)
    source = sources.get(f"{kind}-{rest.split('-')[0]}") if kind == "GUIDE" else sources.get(kind)
    doc = (source or {}).get("doc")
    if doc is None and source is not None and kind not in STATUTE_NAME:  # a decision: the document cited by that number
        return next((d for d, cite in corpus.collected.items() if names_source(gid, cite, rules)), None)
    return doc if doc in corpus.collected else None


# ---------- table B: the authorities the answers require ----------


def required_with_issues(gold: Gold) -> list[tuple[list[str], list[str]]]:
    """The answers' required authorities, each with the issues it belongs to: one group per provision and per
    either-or pair (under its issue), per required case or guide (under the issues its entry names, `issues`; with
    the authorities its entry accepts in its place, `required_any`: rules 2.2)."""
    out: list[tuple[list[str], list[str]]] = []
    for issue in gold.legal.get("issues") or []:
        out += [([gid], [str(issue["id"])]) for gid in _as_list(issue.get("required"))]
        if issue.get("required_any"):
            out.append((_as_list(issue["required_any"]), [str(issue["id"])]))
    out += [([str(e["id"]), *_as_list(e.get("required_any"))], _as_list(e.get("issues"))) for e in gold.legal.get("evidence") or [] if e.get("role") == "required"]
    return out


def required_groups(gold: Gold) -> list[list[str]]:
    """The answers' required authorities: one group per provision, per either-or pair, per required case or guide."""
    return [group for group, _ in required_with_issues(gold)]


def issue_targets(gold: Gold, issue_id: str) -> list[str]:
    """The answer targets whose decision rests on the issue (a rule of the decision is the issue's: L03-B → L03).
    None: the issue is the report's, no decision turns on it."""
    return sorted({d.target for d in gold.decisions if any(r == issue_id or r.startswith(f"{issue_id}-") for r in d.rules)})


def _cause(row: dict[str, Any], raised: bool, searched: bool) -> str | None:
    """Where a required authority stopped, read with the issue judge (rules 2.2): ① its issue was never searched for,
    ② searched for but not delivered, ③ delivered but not cited (and whether its issue was raised at all)."""
    if row.get("cited"):
        return None
    if row.get("collected") is False:
        return "코퍼스에 없음"
    if row.get("indexed") is False:
        return "수집했지만 색인하지 않음"
    if row.get("delivered"):
        return "③ 전달됐지만 인용하지 않음" + ("" if raised else " (그 쟁점을 세우지 않음)")
    return "② 찾았지만 전달되지 않음" if searched else "① 그 쟁점을 찾지 않음"


def trace_issues(gold: Gold, run: Run, rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The answers' issues, one row each (rules 2.2): the targets whose decision turns on it, whether the analysis
    raised it and searched for it (the issue judge's verdict), its required authorities as far as they got, and,
    for a raised issue, whether the answer given agrees with the answers' note (a reference column, blank when the
    issue was not raised so one miss is not counted twice)."""
    issues = gold.legal.get("issues") or []
    if not issues or run.analyses is None:
        return None
    verdict = run.judged_issues or {}
    given = verdict.get("issues") or {}
    out_rows = []
    for issue in issues:
        issue_id = str(issue["id"])
        judged = given.get(issue_id)
        targets = issue_targets(gold, issue_id)
        mine = [r for r in rows if issue_id in r.get("issues", [])]
        out_rows.append({
            "id": issue_id, "question": str(issue.get("question") or ""), "targets": targets, "decisive": bool(targets),
            "raised": judged["raised"] if judged else None, "searched": judged["searched"] if judged else None,
            "judgment": judged["judgment"] if judged else None, "sentence": judged.get("sentence", "") if judged else "",
            "where": judged.get("where", []) if judged else [],
            "authorities": [{"needed": r["needed"], "delivered": r.get("delivered"), "cited": r.get("cited"), "cause": r.get("cause")} for r in mine],
        })  # fmt: skip
    complete = bool(given) and all(r["raised"] is not None for r in out_rows)
    decisive = [r for r in out_rows if r["decisive"]]
    raised = [r for r in out_rows if r["raised"]]
    return {
        "unit": "정답의 쟁점 하나", "judged": complete, "model": verdict.get("model"), "criteria": verdict.get("criteria"), "rows": out_rows,
        "needed": len(out_rows), "raised": len(raised), "missed": [r["id"] for r in out_rows if r["raised"] is False],
        "decisive": {"needed": len(decisive), "raised": sum(1 for r in decisive if r["raised"])},
        "judgment": dict(Counter(r["judgment"] for r in raised)),
        "wrong": [{"id": r["id"], "decisive": r["decisive"], "sentence": r["sentence"]} for r in raised if r["judgment"] == "wrong"],
        "unmatched": list(verdict.get("unmatched") or []),
    }  # fmt: skip


def delivered(gid: str, evidence: list[dict[str, Any]], rules: dict[str, Any]) -> bool:
    return _delivered(gid, evidence, rules)


def in_index(gid: str, corpus: Corpus, rules: dict[str, Any]) -> bool:
    """Whether the document an authority is in is in the search index."""
    doc = _corpus_doc(gid, corpus, rules)
    return doc is not None and doc in corpus.indexed


def trace_sources(gold: Gold, run: Run, corpus: Corpus | None = None) -> dict[str, Any] | None:
    """Table B. Every required authority (a provision, an either-or pair of provisions, a required case or
    guide) and how far it got: collected, in the search index, delivered to the analyst (with the seed bundle or
    by a search), cited. Provisions are compared by article: the system cites evidence by article, so asking
    for the paragraph would measure how the reasoning is worded.

    Rules 2.2: a run that was given evidence (it searched) is credited only with what it cites; a provision or case
    its reasoning names without citing it is shown as `named`. A run without retrieval (nothing to cite by id) is
    credited with what its reasoning names, as before. Each row carries the issues it belongs to, and, once the
    issue judge has read the run, where it stopped (`cause`); the issues themselves are table `issues`."""
    rules = gold.rules
    no_paragraph = rules.get("no_paragraph_articles") or {}
    entries = gold.legal.get("evidence") or []
    groups = required_with_issues(gold)
    if not groups:
        return None
    analysed = run.analyses is not None
    used = cited(gold, run) if analysed else Cited()
    given = list(run.evidence.values())
    searched = [e for e in given if e.get("id") not in run.seed]
    grounded = bool(given)
    articles, cases = (used.listed_articles, used.listed_cases) if grounded else (used.articles, used.cases)
    verdict = (run.judged_issues or {}).get("issues") or {}
    rows = []
    for group, belongs in groups:
        statute = any(g.partition("-")[0] in STATUTE_NAME for g in group)
        kinds = {gold_clause(g, no_paragraph)[:2] for g in group if g.partition("-")[0] in STATUTE_NAME}
        row: dict[str, Any] = {"needed": group, "kind": "statute" if statute else "other", "issues": belongs}
        if corpus is not None:
            docs = [d for d in (_corpus_doc(g, corpus, rules) for g in group) if d]
            row["collected"], row["indexed"] = bool(docs), any(d in corpus.indexed for d in docs)
        if analysed:
            row["delivered"] = any(_delivered(g, given, rules) for g in group)
            row["bySearch"] = any(_delivered(g, searched, rules) for g in group)
            other = [g for g in group if g.partition("-")[0] not in STATUTE_NAME and not g.startswith("PREC-")]
            row["cited"] = bool(kinds & articles) or any(g.replace("PREC-", "") in cases for g in group) or any(names_source(g, label, rules) for g in other for label in used.labels)
            row["named"] = grounded and not row["cited"] and (bool(kinds & used.articles) or any(g.replace("PREC-", "") in used.cases for g in group))
            if corpus is not None:
                row["stopped"] = None if row["cited"] else "전달됐지만 인용하지 않음" if row["delivered"] else "코퍼스에 없음" if not row["collected"] else "수집했지만 색인하지 않음" if not row["indexed"] else "색인에 있지만 전달되지 않음"
            mine = [verdict.get(i) for i in belongs if verdict.get(i)]
            if mine:
                row["cause"] = _cause(row, any(m["raised"] for m in mine), any(m["searched"] for m in mine))
        rows.append(row)

    def count(kind: str | None) -> dict[str, Any]:
        mine = [r for r in rows if kind is None or r["kind"] == kind]
        out: dict[str, Any] = {"needed": len(mine)}
        for key in ("collected", "indexed", "delivered", "bySearch", "cited"):
            if mine and all(key in r for r in mine):
                out[key] = sum(1 for r in mine if r[key])
        return out

    out: dict[str, Any] = {"unit": "정답의 필수 근거 하나 (조 단위)", "rows": rows, "all": count(None), "statutes": count("statute"), "others": count("other")}
    if analysed:
        lists = {kind: set(str(text).split(",")) for kind, text in (rules.get("statute_articles") or {}).items()}
        unknown = sorted(f"{STATUTE_NAME.get(k, k)} 제{a}조" for k, a in used.articles if k in lists and a not in lists[k])
        given_cases = {case for e in given for case in _cases(f"{e.get('label', '')} {e.get('text', '')}")}
        unbacked = sorted(used.spoken_cases - given_cases)
        out["ungrounded"] = {"unknownArticles": unknown, "unbackedCases": unbacked, "count": len(unknown) + len(unbacked)}
        out["cited"] = {"articles": sorted(f"{STATUTE_NAME.get(k, k)} 제{a}조" for k, a in used.articles), "cases": sorted(used.cases), "guides": sorted(used.guides)}
        # not a score until the evaluation team has confirmed the lists (design 23 §1.2): some of the provisions
        # marked wrong are arguably the right basis
        wrong_ids = [gid for w in gold.legal.get("wrong") or [] for gid in _as_list(w.get("id"))]
        wrong = {gold_clause(gid, no_paragraph)[:2] for gid in wrong_ids}
        misuse = {str(e["id"]).replace("PREC-", "") for e in entries if e.get("role") == "misuse"}
        out["listedAsWrong"] = {"articles": sorted(f"{STATUTE_NAME.get(k, k)} 제{a}조" for k, a in used.articles & wrong), "misuseCases": sorted(used.cases & misuse), "note": "정답의 오답 목록이 확정되기 전이라 점수로 세지 않는다"}
        out["named"] = sum(1 for r in rows if r.get("named"))
        # rules 2.2: the issues are read by the issue judge, not inferred from the authorities cited (a guide cited
        # once used to mark four issues found)
        out["issues"] = trace_issues(gold, run, rows)
    return out


# ---------- table C: the facts the decision turns on ----------


def trace_facts(gold: Gold, run: Run) -> dict[str, Any] | None:
    """Table C. Which of the facts the answers say must be asked were asked about. Which question is about
    which fact is decided by the card responder's model, so this is read from its record and is only as good as
    that mapping: the record keeps every answer with its reason for checking.

    The facts are counted by kind (rules 2.1, `person_facts`), not by who asked. Who a person there is and
    whether they agreed are asked by the people check (part analyst.intake) always and in a fixed form, so
    counted with the other facts they would credit the analyst with what the check asked:
      person facts   one pair (fact, person it settles) at a time: secured when a question pointing at that
                     person was answered (a hidden fact: when it was asked), whoever asked
      other facts    asked by the analyst's own questions
      on point       the analyst's own questions only"""
    if run.analyses is None:
        return None
    asked = [q for q in run.questions if q.get("status") != "removed"]
    out: dict[str, Any] = {"questions": len(asked), "removed": sum(1 for q in run.questions if q.get("status") == "removed"), "rounds": max((int(q.get("round") or 0) for q in asked), default=0)}
    record = run.answers
    if not record:
        return {**out, "responder": None}
    needed = [str(f["fact"]) for f in gold.required_facts()]
    rows = record.get("questions") or []
    checked = {q["id"] for q in run.questions if q.get("group") in CHECK_GROUPS}
    mine = [row for row in rows if row.get("id") not in checked]

    def about(some: list[dict[str, Any]]) -> set[str]:
        return {fact for row in some for fact in row.get("facts") or []}

    kinds, pairs = gold.person_facts()
    other = [f for f in needed if f not in kinds]
    targets = record.get("targets") or {}
    out.update(
        responder=record.get("mode"), unit="정답의 물어야 하는 사실 하나", needed=needed, asked=[f for f in needed if f in about(rows)],
        unanswerable=sum(1 for row in rows if row.get("offCard") or row.get("noOption")), hidden=[str(h) for h in record.get("hidden") or []],
        mappedTargets=len(targets), checkQuestions=len(checked),
        other={"needed": other, "asked": [f for f in other if f in about(mine)], "askedRate": _rate(sum(1 for f in other if f in about(mine)), len(other)),
               "onlyByCheck": [f for f in other if f in about(rows) and f not in about(mine)]},
    )  # fmt: skip
    if pairs:
        out["person"] = _secured(pairs, rows, run.questions, targets, checked)
    decisive, either = gold.decision_facts()
    if decisive and rows and all("cardFacts" in row for row in rows):
        # a question is on point when it is about a fact the answers say a decision can turn on. One about a
        # fact the two readings of the answers disagreed on, and nothing else, is set aside
        hit = [row for row in mine if set(row["cardFacts"]) & decisive]
        aside = [row for row in mine if row["cardFacts"] and not set(row["cardFacts"]) & decisive and set(row["cardFacts"]) <= either]
        counted = len(mine) - len(aside)
        out.update(onPoint=len(hit), counted=counted, setAside=len(aside), onPointRate=_rate(len(hit), counted),
                   offPoint=[{"id": row.get("id"), "prompt": row.get("prompt"), "offCard": bool(row.get("offCard"))} for row in mine if row not in hit and row not in aside])  # fmt: skip
    return out


def _secured(pairs: list[tuple[str, str]], rows: list[dict[str, Any]], questions: list[dict[str, Any]], targets: dict[str, str], checked: set[str]) -> dict[str, Any]:
    """The person facts, one (fact, person) pair at a time. A pair is secured by a question the responder
    took to be about the fact, answered from the card (or, the fact hidden, asked), that points at the person:
    its targets map to that person, or it names nobody (then it speaks for every person of the fact). A question
    about a group whose people differ cannot be answered from the card, so it secures nobody."""
    by_id = {str(q.get("id")): q for q in questions}
    secured: dict[tuple[str, str], set[str]] = defaultdict(set)  # pair → who: "check" / "analyst"
    for row in rows:
        aimed = by_id.get(str(row.get("id"))) or {}
        named = list(aimed.get("targets") or [])
        people = {targets.get(t) for t in named} - {None}
        answered = row.get("answer") not in (None, "unknown")  # the responder's "unknown": the card did not answer it
        for fact, person in pairs:
            if fact in (row.get("facts") or []) and (answered or fact in (row.get("hidden") or [])) and (not named or person in people):
                secured[(fact, person)].add("check" if row.get("id") in checked else "analyst")
    on_cards = {targets.get(t) for q in questions if q.get("id") in checked for t in q.get("targets") or []} - {None}
    check_rows = [row for row in rows if row.get("id") in checked]

    def name(pair: tuple[str, str]) -> str:
        return f"{pair[0]}:{pair[1]}"

    return {
        "unit": "사람 사실과 그 사실이 판단을 정하는 사람 한 쌍", "needed": [name(p) for p in pairs], "secured": [name(p) for p in pairs if p in secured],
        "rate": _rate(sum(1 for p in pairs if p in secured), len(pairs)),
        "byCheck": [name(p) for p in pairs if "check" in secured.get(p, ())], "byAnalystOnly": [name(p) for p in pairs if secured.get(p) == {"analyst"}],
        # the people check's own accuracy: the people the facts are about who had a row on its cards, and its rows
        # the card could not answer (a person the card does not know, an option that does not fit)
        "check": {"people": sorted({p for _, p in pairs}), "onCards": sorted({p for _, p in pairs} & on_cards), "rows": len(check_rows),
                  "unanswerable": sum(1 for row in check_rows if row.get("offCard") or row.get("noOption"))} if checked else None,
    }  # fmt: skip


# ---------- table E: the analysis against itself, against a changed statement, and its use of authorities ----------

DECISION_KINDS = ("prec", "detc", "ppc", "expc")  # documents that decide one case on its facts
COURT_KINDS = ("prec", "detc")


def trace_consistency(run: Run) -> dict[str, Any] | None:
    """Whether the conclusion does what the answered questions said their answers lead to: one row per
    (question, target the question was about). The question states, per answer, who is covered and how far; the
    row compares the given answer's entry with the final requirements on that target. Time ranges are not
    compared. This is "did as declared", not "the answer was the cause" (design 21 §6)."""
    if run.analyses is None:
        return None
    from privframe.core.analyst.agents.casework import consistency

    rows = consistency(run.questions, run.requirements)
    if not rows:
        return None  # no answered question said what its answer leads to (the baseline structure, or nothing asked)
    matched = sum(1 for row in rows if row["match"])
    return {"unit": "답을 받은 질문이 영향을 밝힌 대상 하나", "rows": rows, "matched": matched, "total": len(rows), "rate": _rate(matched, len(rows))}


def trace_reflection(gold: Gold, run: Run) -> dict[str, Any] | None:
    """For a variant run (one statement of the user changed): was each target judged the way the variant's
    answers say? `changed` are the targets whose answer differs from the item's own, `unchanged` the others. A
    target's share is the share of its found boxes whose system target is judged as answered (to cover: a
    requirement or a redaction on it; to keep: neither). A target the run never found, or that is grouped with
    someone whose answer differs, could not be judged and is listed apart."""
    if gold.variant is None or run.analyses is None:
        return None
    seen = sightings(gold, run)
    mixed = conflicted(gold, seen)
    mosaics = [d for d in run.decisions or [] if d.get("method") != "keep"]
    required = {t for r in run.requirements for t in r.get("targets") or []}

    def covering(system: str, sec: float) -> bool:
        return system in required or any(d["targetId"] == system and any(start - RANGE_SLACK <= sec < end + RANGE_SLACK for start, end in d["ranges"]) for d in mosaics)

    found: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # answer target → [boxes found, of which judged to cover]
    grouped: set[str] = set()
    for s in seen:
        if not (s.track and s.target):
            continue
        if s.target in mixed:
            grouped.add(s.box.target)
            continue
        found[s.box.target][0] += 1
        found[s.box.target][1] += int(covering(s.target, s.box.sec))
    rows = []
    for side in ("changed", "unchanged"):
        for target in gold.variant[side]:
            answer = next((d.label for d in gold.decisions if d.target == target and d.label in ("must_mask", "must_keep")), None)
            total, cover = found.get(target, [0, 0])
            share = None if not total or answer is None else round(cover / total if answer == "must_mask" else 1 - cover / total, 4)
            rows.append({"target": target, "side": side, "answer": answer, "boxes": total, "right": share, "why": None if share is not None else "잘못 묶임" if target in grouped else "못 찾음"})

    def part(side: str) -> dict[str, Any]:
        mine = [r for r in rows if r["side"] == side]
        judged = [r["right"] for r in mine if r["right"] is not None]
        return {"targets": len(mine), "judged": len(judged), "right": sum(1 for v in judged if v >= 0.5), "rate": _mean(judged)}

    judged = [r["right"] for r in rows if r["right"] is not None]
    # the kind of the changed fact (rules 2.1): a person's identity or consent is asked by the people check when
    # the run has it, so such a variant measures "judged as told" and is reported apart from the others
    kind = "person" if str(gold.variant["fact"]) in gold.person_facts()[0] else "other"
    return {"variant": gold.variant["id"], "kind": gold.variant["kind"], "fact": gold.variant["fact"], "factKind": kind, "unit": "변형에서 판단을 확인하는 대상 하나", "rows": rows,
            "changed": part("changed"), "unchanged": part("unchanged"), "rate": _mean(judged)}  # fmt: skip


def _names(gid: str, citation: dict[str, Any], rules: dict[str, Any]) -> bool:
    """Whether a citation is the authority the answers call `gid` (PIPA-25의2, PREC-2010다103185, PPC-2019-16-260 …)."""
    label, unit = str(citation.get("label") or ""), str(citation.get("id") or "").partition("#")[2].partition("@")[0]
    kind, _, rest = gid.partition("-")
    if kind == "PREC":
        return rest in _cases(label)
    if kind in STATUTE_NAME:
        words = dict(rules.get("law_words") or {"ENF": "시행령", "CONST": "헌법", "CIVIL": "민법"})
        match = ARTICLE.search(unit) or ARTICLE.search(label)
        return bool(match) and _statute_of_label(label, words) == kind and _article_key(*match.groups()) == gold_clause(gid, rules.get("no_paragraph_articles") or {})[1]
    return names_source(gid, f"{label} {unit}", rules)


def trace_authority_use(gold: Gold, run: Run, corpus: Corpus | None = None) -> dict[str, Any] | None:
    """How judgments, decisions and the answers' trap authorities were used (design 21 §7). Three counts, all
    checked by code:
    - a judgment or decision is cited with a quote that is not in the paragraph cited (or with none);
    - a court's paragraph supports a conclusion although the analyst never opened that judgment;
    - an authority the answers mark as a trap is used in the marked direction: as a basis to cover the marked
      target (`when: mask`) or as a basis to leave it as it is (`when: keep`).
    The first two exist only where the structure records how a judgment is used (a citation's `use`)."""
    if run.analyses is None:
        return None
    from privframe.core.analyst.agents.casework import quoted

    recorded = any("use" in c for a in run.analyses for c in a.get("citations") or [])
    rows = []
    for analysis in run.analyses if recorded else []:
        for c in analysis.get("citations") or []:
            item = run.evidence.get(str(c.get("id")))
            if item is None or item.get("kind") not in DECISION_KINDS:
                continue
            quote = str((c.get("comparison") or {}).get("quote") or "")
            text = corpus.paragraph(item) if corpus is not None else None
            problems = []
            if not quote:
                problems.append("인용문 없음")
            elif text is not None and not quoted(text, quote):
                problems.append("인용문이 그 단락에 없음")
            if c.get("use") == "supports" and item["kind"] in COURT_KINDS and item["doc_id"] not in run.opened:
                problems.append("열어 보지 않고 뒷받침으로 씀")
            rows.append({"analysis": analysis.get("id"), "id": c.get("id"), "label": c.get("label"), "use": c.get("use"), "checked": text is not None, "problems": problems})
    systems: dict[str, set[str]] = defaultdict(set)
    for s in sightings(gold, run):
        if s.target:
            systems[s.box.target].add(s.target)
    traps = []
    for trap in gold.legal.get("traps") or []:
        mine = {system for target in _as_list(trap.get("target")) for system in systems.get(target, ())}
        if trap.get("when") == "mask":
            users = [r for r in run.requirements if mine & set(r.get("targets") or [])]
        elif run.keeps is not None:  # rules r3: the analyses a keep of the marked target rests on
            resting = {a for k in run.keeps if k.get("target") in mine for a in k.get("analyses") or []}
            users = [a for a in run.analyses if a.get("id") in resting]
        else:
            users = [a for a in run.analyses if a.get("applicability") == "not_applies" and mine & set(a.get("targets") or [])]
        used = [str(u.get("id")) for u in users if any(c.get("use") in (None, "supports") and _names(str(trap["id"]), c, gold.rules) for c in u.get("citations") or [])]
        delivered_ = _delivered(str(trap["id"]), list(run.evidence.values()), gold.rules)
        traps.append({"id": trap["id"], "when": trap.get("when"), "target": _as_list(trap.get("target")), "delivered": delivered_, "misusedIn": used})
    errors = {"quote": sum(1 for r in rows if any("인용문" in p for p in r["problems"])), "unopened": sum(1 for r in rows if "열어 보지 않고 뒷받침으로 씀" in r["problems"]), "trap": sum(1 for t in traps if t["misusedIn"])}
    return {"recorded": recorded, "rows": rows, "used": len(rows), "traps": traps, "trapsDelivered": sum(1 for t in traps if t["delivered"]), "errors": errors, "count": sum(errors.values())}


# ---------- table D: the run itself ----------


def quality(run: Run) -> dict[str, Any] | None:
    """Table D, the part the output verification gives: its checks look at every frame and need no answers,
    which is what the once-a-second answer frames of table A cannot do."""
    if run.verification is None:
        return None
    judged = [row for row in run.verification if row.get("verdict") in ("pass", "warn", "fail")]
    # a warning lets the case complete but is not a pass here: the strict count (design 41)
    failed = [str(row.get("check")) for row in judged if row.get("verdict") in ("fail", "warn")]
    warned = [str(row.get("check")) for row in judged if row.get("verdict") == "warn"]
    out = {"checks": len(judged), "passed": len(judged) - len(failed), "failed": failed, "rate": _rate(len(judged) - len(failed), len(judged))}
    return {**out, "warned": warned} if warned else out  # reports of runs without a warning stay as they were


# ---------- the report and its one-number lines ----------


def score(gold: Gold, run: Run, corpus: Corpus | None = None) -> dict[str, Any]:
    return {
        **({"provenance": run.provenance} if run.provenance else {}),
        "item": gold.id,
        "variant": gold.variant["id"] if gold.variant else None,
        "goldStatus": gold.status,
        "ragNeed": gold.card.get("rag_need"),
        "rulesVersion": gold.rules.get("version"),
        "thresholds": gold.rules.get("thresholds") or {},
        "targets": trace_targets(gold, run),
        "sources": trace_sources(gold, run, corpus),
        "facts": trace_facts(gold, run),
        "consistency": trace_consistency(run),
        "reflection": trace_reflection(gold, run),
        "authorityUse": trace_authority_use(gold, run, corpus),
        "quality": quality(run),
        "floors": floors(gold),
    }


@dataclass(frozen=True)
class Line:
    id: str
    label: str
    unit: str
    direction: str | None
    section: str  # the section of the pipeline a run must have reached for the line to exist
    module: str  # what the number is about: the result, or one module
    meaning: str = ""


# The metrics of a run, by axis: the result (what the user gets), the modules (where it was lost, along the
# pipeline: each module counts only what the module before passed on) and the legal grounds (authorities and
# facts). The fourth axis, the parts, is measured without a run (privframe-eval detect, service/partcheck.py).
# Every rate of a target is the share of that target's answer boxes (one per answer frame) that meet the
# condition, averaged over targets; authorities and facts count one per answer item.
LINES: tuple[Line, ...] = (
    Line("gold.result.exposure", "노출률", "ratio", "lower", "render", "결과",
         "가릴 대상마다, 결과 영상에서 가려지지 않은 정답 박스의 비율. 대상들의 평균"),
    Line("gold.result.over", "과잉 가림률", "ratio", "lower", "render", "결과",
         "남길 대상마다, 결과 영상에서 가려진 정답 박스의 비율. 대상들의 평균"),
    Line("gold.result.overrange", "범위 초과 가림률", "ratio", "lower", "render", "결과",
         "얼굴만 가리면 되는 사람마다, 그 사람에 대한 가림이 몸까지 덮은 정답 박스(전신)의 비율. 대상들의 평균"),
    Line("gold.result.checks", "출력 검증 통과율", "ratio", "higher", "render", "결과",
         "결과 영상의 모든 프레임에 대한 출력 검증(원본 보존 · 화질 · 가림 적용 · 노출)의 통과 비율. 정답 없이 계산"),
    Line("gold.perception.found", "검출률", "ratio", "higher", "perception", "모듈 · 영상 정보 추출",
         "대상마다, 시스템이 대상을 만들어 둔 정답 박스의 비율. 대상들의 평균 (가릴 · 남길 대상 모두)"),
    Line("gold.perception.mixed", "섞인 묶음 수", "count", "lower", "perception", "모듈 · 영상 정보 추출",
         "남길 사람과 가릴 사람이 시스템의 대상 하나로 묶인 수. 어떤 결정을 해도 한쪽은 틀린다"),
    Line("gold.analysis.mask", "가림 판단율", "ratio", "higher", "analysis", "모듈 · 법률 분석",
         "가릴 대상마다, 찾은 정답 박스 가운데 가려야 한다고 판단된 비율. 대상들의 평균"),
    Line("gold.analysis.keep", "남김 판단율", "ratio", "higher", "analysis", "모듈 · 법률 분석",
         "남길 대상마다, 찾은 정답 박스 가운데 남기기로 판단된 비율. 대상들의 평균"),
    Line("gold.analysis.consistent", "질문 영향 일치율", "ratio", "higher", "analysis", "모듈 · 법률 분석",
         "답을 받은 질문이 '이 답이면 이 대상을 이 범위로 가린다'고 밝힌 대상 가운데, 최종 요건이 그대로인 비율"),
    Line("gold.analysis.reflected_person", "사람 사실 반영 정확도", "ratio", "higher", "analysis", "모듈 · 법률 분석",
         "사람의 신원 · 동의 하나를 바꾼 변형 실행에서, 판단이 바뀌어야 하는 대상과 그대로여야 하는 대상마다 정답대로 판단된 박스의 비율. 대상들의 평균. "
         "사람 확인 단계가 있으면 이 사실은 늘 물으므로 '받은 사실대로 판단하는가'를 잰다"),
    Line("gold.analysis.reflected_other", "그 밖의 사실 반영 정확도", "ratio", "higher", "analysis", "모듈 · 법률 분석",
         "사람의 신원 · 동의가 아닌 사실 하나를 바꾼 변형 실행에서, 판단이 바뀌어야 하는 대상과 그대로여야 하는 대상마다 정답대로 판단된 박스의 비율. 대상들의 평균. "
         "분석가가 그 사실을 알아내 반영하는가를 잰다"),
    Line("gold.analysis.onpoint", "질문 적중률", "ratio", "higher", "analysis", "모듈 · 법률 분석",
         "분석가가 사용자에게 한 질문 가운데, 정답이 판단에 필요하다고 적은 사실을 물은 질문의 비율. 사람 확인 단계의 질문은 세지 않는다"),
    Line("gold.plan.reflected", "계획 반영률", "ratio", "higher", "plan", "모듈 · 계획",
         "가릴 대상마다, 가려야 한다고 판단된 정답 박스 가운데 그 시각에 가림 결정이 있는 비율. 대상들의 평균"),
    Line("gold.render.fidelity", "가림 충실도", "ratio", "higher", "render", "모듈 · 렌더",
         "가릴 대상마다, 가림 결정이 있는 정답 박스 가운데 그 결정의 가림이 박스의 70% 이상을 덮은 비율. 대상들의 평균"),
    Line("gold.analysis.issues", "필수 쟁점 제기율", "ratio", "higher", "analysis", "법적 판단의 근거",
         "정답의 쟁점 가운데, 분석이 그 쟁점의 법적 질문에 이 사안의 답을 낸 비율. 낱말이나 조문 번호만 나온 것은 세지 않는다. "
         "분석가와 다른 계열의 판정 모델이 읽고 가른다(채점 규칙 2.2)"),
    Line("gold.analysis.cited", "필수 근거 인용률", "ratio", "higher", "analysis", "법적 판단의 근거",
         "정답의 필수 근거(조 단위 조문 · 판례 · 안내서) 가운데 분석이 인용한 비율. 검색한 실행은 인용 목록만 센다(이유 문장에 이름만 적은 것은 세지 않는다)"),
    Line("gold.analysis.grounded", "인용 정확도", "ratio", "higher", "analysis", "법적 판단의 근거",
         "분석이 인용한 근거 가운데 실제로 있는 것(현행 조문 목록에 있는 조문, 받은 판례)의 비율"),
    Line("gold.analysis.person_facts", "사람 사실 확보율", "ratio", "higher", "analysis", "법적 판단의 근거",
         "정답의 물어야 하는 사실 가운데 사람의 신원 · 동의인 것(평가셋 규칙의 person_facts)과 그 사실이 판단을 정하는 사람의 쌍마다, "
         "그 사람을 가리킨 질문에 답을 받은 비율 (사람 확인 단계든 분석가든). 숨긴 사실은 물었으면 받은 것으로 센다"),
    Line("gold.analysis.asked_other", "그 밖의 필수 사실 질문율", "ratio", "higher", "analysis", "법적 판단의 근거",
         "정답의 물어야 하는 사실 가운데 사람의 신원 · 동의가 아닌 것을 분석가가 직접 물은 비율"),
    Line("gold.analysis.misused", "판례 사용 오류 수", "count", "lower", "analysis", "법적 판단의 근거",
         "판결 · 결정을 인용하며 옮긴 문장이 그 단락에 없는 수, 열어 보지 않은 판결을 뒷받침으로 쓴 수, 정답이 '이렇게 쓰면 오용'으로 적은 근거를 그 방향으로 쓴 수의 합"),
)
BY_ID = {line.id: line for line in LINES}
ORDER = ("perception", "analysis", "plan", "render")


def lines(report: dict[str, Any]) -> list[dict[str, Any]]:
    """The report as one number per metric. A metric with nothing to count, or one the run did not get far
    enough to have, is left out rather than shown as zero."""
    out: list[dict[str, Any]] = []
    traced = report["targets"]
    summary = traced["summary"]
    depth = ORDER.index(traced["reached"])

    def add(metric: str, value: float | None, detail: str = "") -> None:
        line = BY_ID[metric]
        if value is None or ORDER.index(line.section) > depth:
            return
        out.append({"metric": line.id, "label": line.label, "value": round(float(value), 4), "unit": line.unit, "direction": line.direction, "section": line.section, "module": line.module, "evaluator": EVALUATOR, "detail": detail})

    def causes(counts: dict[str, int], names: dict[str, str]) -> str:
        return " · ".join(f"{names[stage]} {n}" for stage, n in counts.items() if n)

    lost = causes(summary["causes"], MASK_STAGES)
    by_kind = " · ".join(f"{row['label']} {row['rate'] * 100:.0f}%" for klass, row in traced["mask"].items() if klass in ("face", "body", "plate", "text", "tag") and row.get("rate") is not None)
    add("gold.result.exposure", summary["exposure"], f"노출된 대상 {summary['exposed']} / {summary['maskTargets']}" + (f" · {by_kind}" if by_kind else "") + (f" · 멈춘 곳: {lost}" if lost else "") + (f" · 다른 대상의 모자이크에 덮인 박스 {summary['byOther']}" if summary["byOther"] else ""))
    kept = causes(summary["keepCauses"], KEEP_STAGES)
    add("gold.result.over", summary["over"], f"가려진 남길 대상 {summary['overdone']} / {summary['keepTargets']}" + (f" · 원인: {kept}" if kept else ""))
    if summary.get("faceOnlyTargets"):
        add("gold.result.overrange", summary["overRange"], f"몸까지 가려진 대상 {len(summary['overRanged'])} / {summary['faceOnlyTargets']}" + (f" · {' · '.join(summary['overRanged'])}" if summary["overRanged"] else ""))
    add("gold.perception.found", summary["detected"], f"대상 {summary['trackable']}" + (f" · 한 번도 못 찾음: {' · '.join(summary['never'])}" if summary["never"] else ""))
    if summary["trackable"]:
        add("gold.perception.mixed", len(summary["mixed"]), " · ".join(summary["mixed"]))
    add("gold.analysis.mask", summary["maskJudged"], f"찾은 가릴 대상 {summary['foundMask']}")
    add("gold.analysis.keep", summary["keepJudged"], f"찾은 남길 대상 {summary['foundKeep']}")
    add("gold.plan.reflected", summary["planned"])
    add("gold.render.fidelity", summary["covered"])
    sources = report["sources"]
    if sources and "cited" in sources["all"]:
        total = sources["all"]
        stops = Counter(r["stopped"] for r in sources["rows"] if r.get("stopped"))
        named = sources.get("named") or 0
        causes = Counter(str(r["cause"]).split(" (")[0] for r in sources["rows"] if r.get("cause"))
        add("gold.analysis.cited", _rate(total["cited"], total["needed"]), f"{total['cited']} / {total['needed']} · 분석에 전달된 것 {total['delivered']} (검색으로 {total['bySearch']})" + (" · " + " · ".join(f"{why} {n}" for why, n in stops.items()) if stops else "")
            + (f" · 이유에만 적고 인용하지 않은 것 {named}" if named else "") + (" · 원인: " + " · ".join(f"{why} {n}" for why, n in sorted(causes.items())) if causes else ""))
        issues = sources.get("issues")
        if issues and issues["judged"]:
            judged, decisive = issues["judgment"], issues["decisive"]
            add("gold.analysis.issues", _rate(issues["raised"], issues["needed"]), f"{issues['raised']} / {issues['needed']} · 결정에 닿는 쟁점 {decisive['raised']} / {decisive['needed']}"
                + (f" · 세우지 않음: {' · '.join(issues['missed'])}" if issues["missed"] else "")
                + f" · 세운 쟁점의 판단(참고) 맞음 {judged.get('right', 0)} · 어긋남 {judged.get('wrong', 0)}"
                + (f" (결정 쟁점 {sum(1 for w in issues['wrong'] if w['decisive'])} · 보고서 쟁점 {sum(1 for w in issues['wrong'] if not w['decisive'])})" if issues["wrong"] else "")
                + f" · 가를 수 없음 {judged.get('unclear', 0)}"
                + (f" · 정답에 없는 쟁점의 분석 {len(issues['unmatched'])}" if issues["unmatched"] else "") + f" · 판정 {issues['model']} ({issues['criteria']})")
        used = sum(len(v) for v in sources["cited"].values())
        wrong = sources["ungrounded"]["unknownArticles"] + sources["ungrounded"]["unbackedCases"]
        add("gold.analysis.grounded", _rate(used - len(wrong), used), f"인용 {used}" + (f" · 확인되지 않음: {' · '.join(wrong)}" if wrong else ""))
    facts = report["facts"]
    if facts and facts.get("responder"):
        other, person = facts["other"], facts.get("person")
        if facts["checkQuestions"]:
            mine = f"분석가의 질문 {facts['questions'] - facts['checkQuestions']}개 · 사람 확인 질문 {facts['checkQuestions']}개는 세지 않음"
        else:
            mine = f"분석가의 질문 {facts['questions']}개"
        add("gold.analysis.asked_other", other["askedRate"], f"{len(other['asked'])} / {len(other['needed'])} · {mine}" + (f" · 사람 확인 단계만 물은 것: {' · '.join(other['onlyByCheck'])}" if other["onlyByCheck"] else ""))
        if person:
            missed = [p for p in person["needed"] if p not in person["secured"]]
            check = person["check"]
            how = f" · 사람 확인 {len(person['byCheck'])} · 분석가만 {len(person['byAnalystOnly'])}" if check else ""
            if check:
                how += f" · 카드에 오른 사람 {len(check['onCards'])} / {len(check['people'])}" + (f" · 카드로 답할 수 없던 줄 {check['unanswerable']} / {check['rows']}" if check["unanswerable"] else "")
            add("gold.analysis.person_facts", person["rate"], f"{len(person['secured'])} / {len(person['needed'])}" + how + (f" · 받지 못함: {' · '.join(missed)}" if missed else ""))
        if facts.get("counted"):
            add("gold.analysis.onpoint", facts["onPointRate"], f"{facts['onPoint']} / {facts['counted']}" + (f" · 세지 않은 질문 {facts['setAside']}" if facts["setAside"] else "") + (f" · 카드에 없는 것을 물은 질문 {sum(1 for q in facts['offPoint'] if q['offCard'])}" if facts["offPoint"] else "") + (" · 사람 확인 질문은 세지 않음" if facts["checkQuestions"] else ""))
    declared = report.get("consistency")
    if declared:
        off = [f"{row['question']}→{row['target']}" for row in declared["rows"] if not row["match"]]
        add("gold.analysis.consistent", declared["rate"], f"{declared['matched']} / {declared['total']}" + (f" · 다른 곳: {' · '.join(off)}" if off else ""))
    moved = report.get("reflection")
    if moved:
        sides = " · ".join(f"{name} {part['right']} / {part['judged']}" for name, part in (("바뀌어야 하는 대상", moved["changed"]), ("그대로여야 하는 대상", moved["unchanged"])) if part["targets"])
        lost = [f"{row['target']}({row['why']})" for row in moved["rows"] if row["right"] is None]
        add(f"gold.analysis.reflected_{moved['factKind']}", moved["rate"], f"변형 {moved['variant']} ({moved['fact']}) · {sides}" + (f" · 판단할 수 없었던 대상: {' · '.join(lost)}" if lost else ""))
    use = report.get("authorityUse")
    if use and (use["recorded"] or use["traps"]):
        e = use["errors"]
        parts = ([f"판결 · 결정 인용 {use['used']}곳 중 인용문 오류 {e['quote']} · 열지 않고 씀 {e['unopened']}"] if use["recorded"] else ["판결 사용을 기록하지 않는 구조"]) + ([f"함정 근거 {len(use['traps'])}개(전달 {use['trapsDelivered']}) 중 오용 {e['trap']}"] if use["traps"] else [])
        add("gold.analysis.misused", use["count"], " · ".join(parts))
    checked = report["quality"]
    if checked:
        warned = checked.get("warned") or []
        blocked = [name for name in checked["failed"] if name not in warned]
        add("gold.result.checks", checked["rate"], f"{checked['passed']} / {checked['checks']}" + (f" · 실패: {' · '.join(blocked)}" if blocked else "") + (f" · 경고(통과 아님): {' · '.join(warned)}" if warned else ""))
    return out
