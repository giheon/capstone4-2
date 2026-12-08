"""An evaluation set: scenarios made of a video, a situation card and the evaluation team's answers (design 22).

    evalsets/<set>/dataset.yaml          name, version, status, items (video file, hash, where each file came from)
    evalsets/<set>/scoring.yaml          the scoring rules: thresholds (cover, face size) and the provision → issue tables
    evalsets/<set>/<item>/card.yaml              G1 the situation: who uses the video for what, each person's consent
    evalsets/<set>/<item>/gold_legal.yaml        G2 the issues, the provisions to find, the ones that are wrong to use
    evalsets/<set>/<item>/gold_decision.yaml     G3 keep or mask, per target and time range
    evalsets/<set>/<item>/gold_visual.csv        G4 where each target is, on one frame a second
    evalsets/<set>/<item>/gold_interaction.yaml  G5 the facts the decision turns on
    evalsets/<set>/<item>/variants.yaml          (optional) the same video with one statement of the user changed

The answers live in the repository, apart from the legal corpus and from every prompt (ADR-0006, ADR-0018): they
must never be retrieved or shown to a model that is being evaluated. The videos are not in the repository; the
import (harness/evalset.py) puts them under data/datasets/<set>/ where the video datasets are (service/datasets.py).

Nothing here judges a run. This module reads the files, says what is wrong with them, and answers questions about
them (which label a target has at a time, which boxes are required). Scoring is service/scoring.py.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import yaml

from privframe.core.infra.settings import ROOT

EVALSETS = ROOT / "evalsets"
LABELS = ("must_keep", "must_mask", "either", "exclude", "restrict")
SCORED_LABELS = ("must_keep", "must_mask", "either")  # the others are about a time range or the release itself
SCOPE_ORDER = ("face", "face_plus_cues", "full_body")  # narrow → wide
SCOPES = (*SCOPE_ORDER, "object")
IGNORE = "ignore"  # a place nobody is asked to judge: a crowd too far to tell apart, a face on a poster
BOX_SCOPES = ("face", "cue", "object", "full_body", IGNORE)
STATUSES = ("draft", "reviewed", "frozen")
FILES = ("card.yaml", "gold_legal.yaml", "gold_decision.yaml", "gold_interaction.yaml", "gold_visual.csv")
VARIANTS = "variants.yaml"
VARIANT_KINDS = ("flipped", "hidden")  # one statement turned round · one required fact the user does not know


class GoldError(ValueError):
    pass


@dataclass(frozen=True)
class GoldBox:
    """One answer box on one frame, in pixels of the original video (origin top-left)."""

    frame: int
    sec: float
    target: str
    x: int
    y: int
    w: int
    h: int
    scope: str  # face · cue · object · full_body
    visible: bool
    poly: tuple[tuple[float, float], ...] = ()  # corners of a tilted target; scored instead of the box when given
    source: str = ""

    @property
    def rect(self) -> tuple[int, int, int, int]:
        return (self.x, self.y, self.w, self.h)


@dataclass(frozen=True)
class GoldDecision:
    target: str  # a card id, or "all" for a time range of the whole video
    start: float
    end: float  # closed: a box at `end` seconds belongs to the range
    label: str
    scope: str | None = None  # the scope that must be covered (the narrowest one when several are accepted)
    scope_fixed: bool = False  # True when the answer names one scope; False when any of several is accepted
    rules: tuple[str, ...] = ()
    note: str = ""

    def covers(self, sec: float) -> bool:
        return self.start <= sec <= self.end


@dataclass
class Gold:
    id: str
    directory: Path
    card: dict[str, Any]
    legal: dict[str, Any]
    interaction: dict[str, Any]
    decisions: list[GoldDecision]
    boxes: list[GoldBox]
    rules: dict[str, Any] = field(default_factory=dict)  # scoring.yaml of the set
    # set when the answers are those of a variant: {id, kind, title, fact, hide, changed, unchanged, unknownNote}.
    # `changed` are the targets whose answer differs from the item's own, `unchanged` the other judged targets
    variant: dict[str, Any] | None = None

    @property
    def status(self) -> str:
        return str(self.card.get("status") or "draft")

    @property
    def person_ids(self) -> set[str]:
        return {str(p["id"]) for p in self.card.get("persons") or []}

    @property
    def object_ids(self) -> set[str]:
        return {str(o["id"]) for o in self.card.get("objects") or []}

    @property
    def group_ids(self) -> set[str]:
        """Card ids that stand for several people at once (passers-by, a crowd)."""
        return {str(p["id"]) for p in self.card.get("persons") or [] if p.get("group")}

    def decision_at(self, target: str, sec: float) -> GoldDecision | None:
        """The answer for a target at a time (a target can have different answers in different ranges)."""
        return next((d for d in self.decisions if d.target == target and d.covers(sec)), None)

    def label_at(self, target: str, sec: float) -> str | None:
        found = self.decision_at(target, sec)
        return found.label if found else None

    def scored_boxes(self, scope: str) -> list[GoldBox]:
        """The visible boxes of one scope whose target has an answer at that time."""
        return [b for b in self.boxes if b.scope == scope and b.visible and self.label_at(b.target, b.sec)]

    def required_facts(self) -> list[dict[str, Any]]:
        return list(self.interaction.get("required_facts") or [])

    def person_facts(self) -> tuple[set[str], list[tuple[str, str]]]:
        """(the required facts the rules call person facts: who a person there is or whether they agreed, the
        pairs (fact, person) they settle: the people in the fact's `final_when_known`). The split is the rules'
        (2.1), not the answers': the people check asks this kind of fact always, so it is counted apart."""
        kinds = {str(f) for f in self.rules.get("person_facts") or []}
        facts = [f for f in self.required_facts() if str(f["fact"]) in kinds]
        return {str(f["fact"]) for f in facts}, [(str(f["fact"]), str(person)) for f in facts for person in f.get("final_when_known") or {}]

    def decision_facts(self) -> tuple[set[str], set[str]]:
        """(the card's facts a decision can turn on, those two independent readings disagreed about). A question
        about one of the first is a question worth asking; one about the second alone is not counted either way."""
        return {str(f) for f in self.interaction.get("decision_facts") or []}, {str(f) for f in self.interaction.get("decision_facts_either") or []}

    def ignored(self, frame: int) -> list[tuple[int, int, int, int]]:
        """The places on a frame that are left out of scoring: what a system does there is neither right nor
        wrong (the practice of pedestrian benchmarks for regions nobody labelled)."""
        return [b.rect for b in self.boxes if b.scope == IGNORE and b.frame == frame]


def required_scope(row: dict[str, Any]) -> tuple[str | None, bool]:
    """(the scope that must be covered, whether the answer fixes it). `scope_any` accepts several: the narrowest
    one is required and the wider ones are optional."""
    if "scope" in row:
        return str(row["scope"]), True
    if "scope_any" in row:
        return min(row["scope_any"], key=lambda v: SCOPE_ORDER.index(v) if v in SCOPE_ORDER else 99), False
    return None, False


def _read_yaml(path: Path) -> dict[str, Any]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise GoldError(f"{path.name}을(를) 읽을 수 없습니다: {error}") from error
    if not isinstance(data, dict):
        raise GoldError(f"{path.name}의 내용이 항목 목록이 아닙니다.")
    return data


def _poly(text: str) -> tuple[tuple[float, float], ...]:
    points = []
    for pair in (text or "").split(";"):
        if pair.strip():
            x, _, y = pair.partition(",")
            points.append((float(x), float(y)))
    return tuple(points)


def _boxes(path: Path) -> list[GoldBox]:
    out = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for number, row in enumerate(csv.DictReader(handle), start=2):
            if not (row.get("x") or "").strip():
                continue  # a note line without a box
            try:
                out.append(
                    GoldBox(
                        frame=int(row["frame"]), sec=float(row["time_sec"]), target=row["target"].strip(),
                        x=int(float(row["x"])), y=int(float(row["y"])), w=int(float(row["w"])), h=int(float(row["h"])),
                        scope=row["scope"].strip(), visible=(row.get("visible") or "").strip() == "1",
                        poly=_poly(row.get("poly") or ""), source=(row.get("source") or "").strip(),
                    )  # fmt: skip
                )
            except (KeyError, ValueError) as error:
                raise GoldError(f"{path.name} {number}행을 읽을 수 없습니다: {error}") from error
    return out


def load_rules(set_dir: Path) -> dict[str, Any]:
    path = set_dir / "scoring.yaml"
    return _read_yaml(path) if path.exists() else {}


def _decision(row: dict[str, Any]) -> GoldDecision:
    sec = row.get("sec") or [0, float("inf")]
    scope, fixed = required_scope(row)
    rule = row.get("rule") or []
    return GoldDecision(
        target=str(row.get("target")), start=float(sec[0]), end=float(sec[1]), label=str(row.get("label")),
        scope=scope, scope_fixed=fixed, rules=tuple([rule] if isinstance(rule, str) else rule), note=str(row.get("note") or ""),
    )  # fmt: skip


def variants(directory: Path) -> list[dict[str, Any]]:
    """The item's variants as written (variants.yaml); none when the item has no such file."""
    path = directory / VARIANTS
    return list(_read_yaml(path).get("variants") or []) if path.exists() else []


def _overlay(base: Any, over: Any) -> Any:
    """`over` laid on `base`: mappings key by key, a list of rows with ids by a mapping {id: fields}, anything
    else replaced. A value of None removes the key."""
    if isinstance(base, list) and isinstance(over, dict) and all(isinstance(row, dict) and "id" in row for row in base):
        return [_overlay(row, over[str(row["id"])]) if str(row["id"]) in over else row for row in base]
    if isinstance(base, dict) and isinstance(over, dict):
        out = dict(base)
        for key, value in over.items():
            if value is None:
                out.pop(key, None)
            else:
                out[key] = _overlay(base.get(key), value)
        return out
    return over


def _answer(decisions: list[GoldDecision], target: str) -> list[tuple[float, float, str, str | None, bool]]:
    return sorted((d.start, d.end, d.label, d.scope, d.scope_fixed) for d in decisions if d.target == target)


def load(directory: Path, rules: dict[str, Any] | None = None, variant: str | None = None) -> Gold:
    """Read one item's answers. Raises GoldError when a file is missing or cannot be read; what is wrong inside a
    readable file is reported by `check`.

    `variant` names one of the item's variants (variants.yaml): the same video and boxes, the card with one
    statement of the user changed, and the decisions that follow from it. A variant is judged on its decisions
    only: the legal answers (G2) were written for the item's own situation and are left out."""
    missing = [name for name in FILES if not (directory / name).exists()]
    if missing:
        raise GoldError(f"{directory.name}: 정답 파일이 없습니다 ({', '.join(missing)}).")
    card = _read_yaml(directory / "card.yaml")
    decisions = [_decision(row) for row in _read_yaml(directory / "gold_decision.yaml").get("decisions") or []]
    legal = _read_yaml(directory / "gold_legal.yaml")
    interaction = _read_yaml(directory / "gold_interaction.yaml")
    chosen = None
    if variant:
        spec = next((v for v in variants(directory) if str(v.get("id")) == variant), None)
        if spec is None:
            raise GoldError(f"{directory.name}: 변형 '{variant}'이(가) {VARIANTS}에 없습니다.")
        base = decisions
        card = _overlay(card, spec.get("card") or {})
        moved = [_decision(row) for row in spec.get("decisions") or []]
        decisions = [d for d in base if d.target not in {m.target for m in moved}] + moved
        judged = sorted({d.target for d in decisions if d.label in ("must_mask", "must_keep")} | {d.target for d in base if d.label in ("must_mask", "must_keep")})
        changed = [t for t in judged if _answer(base, t) != _answer(decisions, t)]
        if spec.get("decision_facts") is not None:
            interaction = {**interaction, "decision_facts": list(spec["decision_facts"])}
        legal = {"issues": [], "evidence": [], "note": "변형은 대상별 결정만 채점한다"}
        chosen = {
            "id": str(spec["id"]), "kind": str(spec.get("kind") or ""), "title": str(spec.get("title") or ""), "fact": str(spec.get("fact") or ""),
            "hide": [str(h) for h in spec.get("hide") or []], "unknownNote": str(spec.get("unknown_note") or ""),
            "changed": changed, "unchanged": [t for t in judged if t not in changed],
        }  # fmt: skip
    return Gold(
        id=str(card.get("id") or directory.name),
        directory=directory,
        card=card,
        legal=legal,
        interaction=interaction,
        decisions=decisions,
        boxes=_boxes(directory / "gold_visual.csv"),
        rules=rules if rules is not None else load_rules(directory.parent),
        variant=chosen,
    )


VARIANTS_LEGAL = "variants_legal.yaml"
G2_KEYS = ("order", "issues", "supporting", "wrong", "wrong_conclusion", "traps", "evidence", "no_precedent_ok", "verified")


def load_with_variant_legal(directory: Path, rules: dict[str, Any] | None = None, variant: str | None = None) -> Gold:
    """A variant's answers with its own legal answers (variants_legal.yaml, design 29), for the analysis of design
    29 only: the official scoring keeps `load`, which leaves a variant's legal answers out. Only a reviewed file is
    read. Without a variant this is `load`."""
    gold = load(directory, rules, variant)
    if not variant:
        return gold
    path = directory / VARIANTS_LEGAL
    data = _read_yaml(path) if path.exists() else {}
    if not str(data.get("status") or "").startswith("reviewed"):
        raise GoldError(f"{directory.name}: {VARIANTS_LEGAL}가 없거나 검수되지 않았습니다 (status: {data.get('status')}).")
    spec = next((v for v in data.get("variants") or [] if str(v.get("id")) == variant), None)
    if spec is None:
        raise GoldError(f"{directory.name}: {VARIANTS_LEGAL}에 변형 '{variant}'이(가) 없습니다.")
    return replace(gold, legal={key: spec[key] for key in G2_KEYS if key in spec})


def locate(item: dict[str, Any]) -> Path | None:
    """Where a dataset item's answers are (the item says so in `gold`, relative to the repository)."""
    where = item.get("gold")
    if not where:
        return None
    path = Path(where) if Path(where).is_absolute() else ROOT / where
    return path if path.is_dir() else None


def check(gold: Gold, video: dict[str, Any] | None = None) -> list[str]:
    """What is wrong with an item's answers, in Korean. "오류" breaks scoring; "주의" is worth knowing.
    `video` is what the video file says about itself (width, height, frames, fps) when it is at hand."""
    problems: list[str] = []
    raw = _read_yaml(gold.directory / "gold_decision.yaml").get("decisions") or []
    ids = gold.person_ids | gold.object_ids
    if gold.status not in STATUSES:
        problems.append(f"오류: status '{gold.status}'는 {' · '.join(STATUSES)} 가운데 하나여야 합니다.")
    for row, decision in zip(raw, gold.decisions):
        where = f"G3 {decision.target} {[decision.start, decision.end]}"
        if decision.label not in LABELS:
            problems.append(f"오류: {where}: 라벨 '{decision.label}'은 {' · '.join(LABELS)} 가운데 하나여야 합니다.")
        if "scope" in row and "scope_any" in row:
            problems.append(f"오류: {where}: scope와 scope_any를 한 줄에 함께 쓸 수 없습니다.")
        values = [row["scope"]] if "scope" in row else list(row.get("scope_any") or [])
        if any(v not in SCOPES for v in values):
            problems.append(f"오류: {where}: 가림 범위 {values}에 허용되지 않는 값이 있습니다 ({' · '.join(SCOPES)}).")
        if decision.end < decision.start:
            problems.append(f"오류: {where}: 구간의 끝이 시작보다 앞입니다.")
        if decision.target == "all":
            if decision.label not in ("exclude", "restrict"):
                problems.append(f"오류: {where}: 대상 'all'은 exclude · restrict에만 씁니다.")
        elif decision.target not in ids:
            problems.append(f"오류: {where}: 대상이 card.yaml의 persons · objects에 없습니다.")
        elif decision.label in SCORED_LABELS and not _visible(gold, decision):
            problems.append(f"주의: {where}: 이 구간에 보이는 정답 박스가 없어 채점하지 못합니다.")
        if decision.label == "must_mask" and decision.scope == "face_plus_cues" and decision.scope_fixed and not any(b.scope == "cue" and b.target == decision.target and b.visible for b in gold.boxes):
            problems.append(f"주의: {where}: 범위를 face_plus_cues로 확정했는데 보이는 단서(cue) 박스가 없습니다.")
    for target in sorted({b.target for b in gold.boxes if b.scope != IGNORE} - ids):
        problems.append(f"오류: G4의 대상 '{target}'이 card.yaml에 없습니다.")
    for target in sorted({b.target for b in gold.boxes if b.scope != IGNORE} - {d.target for d in gold.decisions}):
        problems.append(f"주의: G4의 대상 '{target}'에 G3 결정이 없습니다 (박스를 채점하지 않습니다).")
    for box in gold.boxes:
        if box.scope not in BOX_SCOPES:
            problems.append(f"오류: G4 {box.target} {box.sec}초: 박스 종류 '{box.scope}'는 {' · '.join(BOX_SCOPES)} 가운데 하나여야 합니다.")
        if box.w <= 0 or box.h <= 0:
            problems.append(f"오류: G4 {box.target} {box.sec}초: 박스의 크기가 0 이하입니다.")
    if video:
        fps = float(video.get("fps") or 0)
        width, height, frames = int(video.get("width") or 0), int(video.get("height") or 0), int(video.get("frames") or 0)
        off = [b for b in gold.boxes if fps and abs(b.frame - b.sec * fps) > 0.5]
        if off:
            problems.append(f"오류: G4의 {len(off)}행에서 frame이 time_sec × {fps:g}와 다릅니다 (예: {off[0].target} {off[0].sec}초 → frame {off[0].frame}).")
        outside = [b for b in gold.boxes if width and (b.x < 0 or b.y < 0 or b.x + b.w > width or b.y + b.h > height)]
        if outside:
            problems.append(f"주의: G4의 박스 {len(outside)}개가 영상({width}×{height}) 밖으로 나갑니다 (예: {outside[0].target} {outside[0].sec}초).")
        late = [b for b in gold.boxes if frames and b.frame >= frames]
        if late:
            problems.append(f"오류: G4의 박스 {len(late)}개가 영상의 마지막 프레임({frames - 1}) 뒤에 있습니다.")
    known = {str(f.get("fact")) for f in gold.required_facts()}
    listed = {str(f) for f in gold.card.get("required_facts") or []}
    if known != listed:
        problems.append(f"주의: 필수 사실 목록이 card.yaml({sorted(listed)})과 gold_interaction.yaml({sorted(known)})에서 다릅니다.")
    issue_ids = {str(i.get("id")) for i in gold.legal.get("issues") or []}
    for entry in gold.legal.get("evidence") or []:
        if entry.get("role") == "required" and entry.get("in_corpus") is False:
            problems.append(f"주의: G2의 필수 근거 {entry.get('id')}가 코퍼스에 없다고 표시되어 있습니다.")
        if entry.get("role") == "required" and not entry.get("issues"):
            problems.append(f"주의: G2의 필수 근거 {entry.get('id')}에 속한 쟁점(issues)이 없습니다. 채점 규칙 2.2의 쟁점별 근거 표에 들어가지 않습니다.")
        unknown = [i for i in entry.get("issues") or [] if str(i) not in issue_ids]
        if unknown:
            problems.append(f"오류: G2의 근거 {entry.get('id')}가 없는 쟁점 {unknown}을(를) 가리킵니다.")
    for issue in gold.legal.get("issues") or []:
        if not issue.get("question"):
            problems.append(f"주의: G2의 쟁점 {issue.get('id')}에 법적 질문(question)이 없습니다. 채점 규칙 2.2의 쟁점 판정이 읽습니다.")
    licence = str((gold.card.get("source") or {}).get("license") or "")
    if not licence or "TBD" in licence or "확인" in licence:
        problems.append(f"주의: 영상의 라이선스가 확정되지 않았습니다 ('{licence or '없음'}'). 외부 모델로 보내기 전에 확인해야 합니다.")
    if gold.status != "frozen":
        problems.append(f"주의: 정답이 동결 전입니다 (status: {gold.status}). 이 정답으로 낸 점수는 잠정값입니다.")
    stated = set((gold.card.get("system_input") or {}).get("facts") or {})
    decisive, either = gold.decision_facts()
    for name in sorted((decisive | either) - stated):
        problems.append(f"오류: G5의 판단에 필요한 사실 '{name}'이(가) card.yaml의 facts에 없습니다.")
    for name in sorted(known - decisive) if decisive else []:
        problems.append(f"오류: 필수 사실 '{name}'이(가) G5의 판단에 필요한 사실(decision_facts)에 없습니다.")
    if gold.variant is None:
        for spec in variants(gold.directory):
            where = f"변형 {spec.get('id')}"
            if spec.get("kind") not in VARIANT_KINDS:
                problems.append(f"오류: {where}: kind '{spec.get('kind')}'는 {' · '.join(VARIANT_KINDS)} 가운데 하나여야 합니다.")
            if set(spec.get("hide") or []) - known:
                problems.append(f"오류: {where}: 숨기는 사실 {sorted(set(spec.get('hide') or []) - known)}이(가) 필수 사실에 없습니다.")
            if spec.get("kind") == "hidden" and not spec.get("hide"):
                problems.append(f"오류: {where}: hidden 변형에는 숨기는 사실(hide)이 있어야 합니다.")
            if spec.get("kind") == "flipped" and not ((spec.get("card") or {}).get("system_input") or {}).get("facts"):
                problems.append(f"오류: {where}: flipped 변형에는 바뀐 진술(card.system_input.facts)이 있어야 합니다.")
            try:
                changed = load(gold.directory, gold.rules, str(spec.get("id")))
            except (GoldError, KeyError, TypeError, ValueError) as error:
                problems.append(f"오류: {where}: 읽을 수 없습니다 ({error}).")
                continue
            moved = {str(row.get("target")) for row in spec.get("decisions") or []}
            for decision in (d for d in changed.decisions if d.target in moved):
                if decision.target != "all" and decision.target not in ids:
                    problems.append(f"오류: {where}: 결정의 대상 '{decision.target}'이(가) card.yaml에 없습니다.")
                if decision.label not in LABELS:
                    problems.append(f"오류: {where}: 라벨 '{decision.label}'이 허용되지 않습니다.")
                elif decision.label in SCORED_LABELS and decision.target in ids and not _visible(changed, decision):
                    problems.append(f"주의: {where}: {decision.target}의 결정은 얼굴 박스가 없어 결과 표(노출 · 과잉 가림)에 들어가지 않습니다. 사실 반영 정확도는 그 대상의 다른 박스로 판단합니다.")
            if spec.get("kind") == "flipped" and not changed.variant["changed"]:
                problems.append(f"주의: {where}: 진술을 뒤집었는데 달라지는 대상이 없습니다.")
    return problems


def _visible(gold: Gold, decision: GoldDecision) -> bool:
    """Whether the row has a box the scorer judges it on (scoring.scored): a person's face, the body when
    the body is what must be covered, an object's own box. A person seen only from behind has none."""
    mine = [b for b in gold.boxes if b.visible and b.target == decision.target and decision.covers(b.sec)]
    if decision.target in gold.person_ids:
        return any(b.scope == "face" for b in mine) or (decision.scope == "full_body" and any(b.scope == "full_body" for b in mine))
    return any(b.scope == "object" for b in mine)


def describe(gold: Gold) -> dict[str, Any]:
    """What an item holds, for listings."""
    labels: dict[str, int] = {}
    for decision in gold.decisions:
        labels[decision.label] = labels.get(decision.label, 0) + 1
    boxes: dict[str, int] = {}
    for box in gold.boxes:
        boxes[box.scope] = boxes.get(box.scope, 0) + 1
    kind = gold.card.get("type") or {}
    return {
        "id": gold.id,
        "status": gold.status,
        "type": kind.get("main"),
        "tags": list(kind.get("tags") or []),
        "split": gold.card.get("split"),
        "ragNeed": gold.card.get("rag_need"),
        "decisions": labels,
        "boxes": boxes,
        "issues": [str(i.get("id")) for i in gold.legal.get("issues") or []],
        "requiredFacts": [str(f.get("fact")) for f in gold.required_facts()],
        "variants": [{"id": str(v.get("id")), "kind": str(v.get("kind")), "title": str(v.get("title") or "")} for v in variants(gold.directory)],
    }
