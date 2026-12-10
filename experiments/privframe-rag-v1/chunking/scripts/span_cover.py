"""Design 40 §5–6: whether delivered text covers the key spans, the metrics made of it and the decision rule (free).

Judging (§5.1), on original-text coordinates only (ledger + key-span table; no corpus, no replay):
- What a run was given is the union of the pieces of every chunk it received: [start, end) on the chunk's unit and
  every part of `more` on later units. Headers, links and marker lines are not original text, so they never count.
- Characters are counted on the span's non-whitespace characters (read from the quote the table keeps): a chunk
  whose edge was stripped of whitespace, or a newline between two chunks, does not change a count (the `strip`
  correction of §5.1). Spans of other units or documents never count, whatever they say.
- An alternative is fully covered when every one of its spans (AND) is; a bundle is delivered when any alternative
  (OR) is. Its recovery ratio r_g is the best alternative's covered ÷ total characters.

Metrics: M (delivered (run, bundle) ÷ all, runs that never searched included), by kind (statute · guide ·
precedent), per unique (item, bundle) pair the share of its runs that delivered it, Recall@B / Precision@B on the
fixed queries (§5.3), preservation (one chunk holds the whole span, §5.3) and the §6 decision between two conditions.

Usage (repository root):
  uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/span_cover.py judge --set selection --condition structured-w20-s25 --view service
  uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/span_cover.py compare --set selection --view service --base structured-w20-s25 --new structured-w40-s25 --name 3a-w40-vs-w20
  uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/span_cover.py preserve
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

import yaml

HERE = Path(__file__).resolve().parent
RECORDS = HERE.parent / "40-records"
SETUP = RECORDS / "setup"
SPANS_V1 = SETUP / "key-spans.v1.yaml"
RELEVANCE_V1 = SETUP / "query-relevance.v1.yaml"
PIN_V1 = SETUP / "key-spans.v1.sha256"
KIND_GROUP = {"PIPA": "statute", "STD": "statute", "GUIDE": "guide", "PREC": "precedent"}  # §5.4: 법령 · 안내서 · 판례
KINDS = ("statute", "guide", "precedent")
RISE_PP = 3  # §6 (1): M rises by at least 3 %p
PAIRS_MIN = 3  # §6 (2): at least 3 pairs rise, and at least twice as many as fall
PAIRS_FACTOR = 2
KIND_DROP = 2  # §6 (3): no kind loses 2 or more (run, bundle) on balance


# ---------- the table ----------


@dataclass(frozen=True)
class Span:
    id: str
    doc: str
    unit: str
    start: int
    end: int
    quote: str

    @property
    def positions(self) -> tuple[int, ...]:
        """The span's non-whitespace character positions on the unit's stored text."""
        return tuple(self.start + i for i, ch in enumerate(self.quote) if not ch.isspace())

    @property
    def chars(self) -> int:
        return len(self.positions)


@dataclass(frozen=True)
class Alternative:
    authority: str
    spans: tuple[str, ...]


@dataclass(frozen=True)
class Bundle:
    item: str  # "R01" or "R01@H1"
    group: tuple[str, ...]
    kind: str
    alternatives: tuple[Alternative, ...]

    @property
    def id(self) -> str:
        return "|".join(self.group)

    @property
    def kind_group(self) -> str:
        return KIND_GROUP[self.kind]


@dataclass
class Table:
    version: int
    sha256: str
    spans: dict[str, Span]
    bundles: list[Bundle]

    def of_item(self, item: str) -> list[Bundle]:
        return [b for b in self.bundles if b.item == item]


def load_table(path: Path = SPANS_V1, pin: Path | None = PIN_V1) -> Table:
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if pin is not None and pin.exists():
        pinned = {line.split()[1].lstrip("*"): line.split()[0] for line in pin.read_text(encoding="utf-8").splitlines() if line.strip()}
        if pinned.get(path.name) not in (None, digest):
            raise SystemExit(f"구간표 {path.name}의 sha256이 고정값과 다릅니다 (멈춤: §11 구간표 검사 실패)")
    raw = yaml.safe_load(data.decode("utf-8"))
    spans = {sid: Span(sid, s["doc"], s["unit"], int(s["start"]), int(s["end"]), s["quote"]) for sid, s in raw["spans"].items()}
    bundles = [Bundle(b["item"], tuple(b["group"]), b["kind"], tuple(Alternative(a["authority"], tuple(a["spans"])) for a in b["alternatives"])) for b in raw["bundles"]]
    return Table(int(raw["version"]), digest, spans, bundles)


# ---------- what was delivered ----------


@dataclass(frozen=True)
class Piece:
    doc: str
    unit: str
    start: int
    end: int
    call: str | None = None
    rank: int | None = None
    chunk: str | None = None
    path: str | None = None  # general · statute (search) · read (an opened paragraph, real runs)
    order: int = 0  # the order it was received in, for "first covered by"


def pieces_of(row: dict[str, Any], order: int = 0) -> list[Piece]:
    """A ledger row's original text: its own range and every part on a later unit."""
    base = {"call": row.get("call"), "rank": row.get("rank"), "chunk": row.get("chunk_id"), "path": row.get("path"), "order": order}
    out = [Piece(row["doc"], row["unit"], int(row["start"]), int(row["end"]), **base)]
    out += [Piece(row["doc"], str(unit), int(a), int(b), **base) for unit, a, b in row.get("more") or []]
    return out


@dataclass
class Union:
    by_unit: dict[tuple[str, str], list[Piece]] = field(default_factory=dict)

    @classmethod
    def of(cls, pieces: Iterable[Piece]) -> "Union":
        union = cls()
        for piece in pieces:
            union.by_unit.setdefault((piece.doc, piece.unit), []).append(piece)
        for items in union.by_unit.values():
            items.sort(key=lambda p: p.order)
        return union

    def cover(self, span: Span) -> tuple[int, Piece | None]:
        """(non-whitespace characters of the span inside the union, the first piece received that holds any)."""
        pieces = self.by_unit.get((span.doc, span.unit)) or []
        covered = sum(1 for at in span.positions if any(p.start <= at < p.end for p in pieces))
        first = next((p for p in pieces if any(p.start <= at < p.end for at in span.positions)), None)
        return covered, first


def judge(bundle: Bundle, table: Table, union: Union) -> dict[str, Any]:
    """The bundle against what was delivered: every alternative's spans, its ratio, fully covered or not."""
    alternatives = []
    for n, alternative in enumerate(bundle.alternatives, 1):
        spans = []
        for sid in alternative.spans:
            span = table.spans[sid]
            covered, first = union.cover(span)
            spans.append({"span": sid, "chars": span.chars, "covered": covered, "full": covered == span.chars, "first": first})
        chars = sum(s["chars"] for s in spans)
        covered = sum(s["covered"] for s in spans)
        alternatives.append({"n": n, "authority": alternative.authority, "spans": spans, "chars": chars, "covered": covered,
                             "ratio": covered / chars if chars else 0.0, "full": all(s["full"] for s in spans)})  # fmt: skip
    return {"bundle": bundle, "alternatives": alternatives, "delivered": any(a["full"] for a in alternatives), "ratio": max(a["ratio"] for a in alternatives)}


# ---------- a condition's ledger, judged per run ----------


def read_gz(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in gzip.decompress(path.read_bytes()).decode("utf-8").splitlines() if line]


OUTPUT_CHECK = "출력 검증 실패"  # the analysis, plan, render and scoring all ran; the post-render check failed (designs 38 · 39 keep these)


def technical_failure(run: dict[str, Any]) -> bool:
    """A run that did not finish for a technical reason (§11: retried twice, then left out with its pair). An output
    check failure is an outcome of the run's own decisions, kept as a sample like designs 38 · 39 did (logs/failures.md)."""
    return run.get("status") != "COMPLETED" and not str(run.get("error") or "").startswith(OUTPUT_CHECK)


def item_key(run: dict[str, Any]) -> str:
    return run["item"] + (f"@{run['variant']}" if run.get("variant") else "")


def runs_of(set_name: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (SETUP / f"calls-{set_name}.runs.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]


def judge_runs(runs: list[dict[str, Any]], rows: list[dict[str, Any]], view: str, table: Table) -> list[dict[str, Any]]:
    """One judgement per (run, bundle of the run's item): the union of every call of the run, in that view.
    A run with no call (or nothing returned) is judged against nothing, so it stays in the denominator."""
    by_run: dict[str, list[Piece]] = {}
    for order, row in enumerate(r for r in rows if r["view"] == view):
        by_run.setdefault(row["run"], []).extend(pieces_of(row, order))
    out = []
    for run in runs:
        union = Union.of(by_run.get(run["run"], []))
        for bundle in table.of_item(item_key(run)):
            out.append({"run": run, **judge(bundle, table, union)})
    return out


@dataclass
class Tally:
    total: int
    delivered: int
    by_kind: dict[str, tuple[int, int]]  # kind → (delivered, total)
    pairs: dict[tuple[str, str], tuple[int, int]]  # (item, bundle) → (runs that delivered it, runs)

    @property
    def m(self) -> float:
        return self.delivered / self.total if self.total else 0.0

    def as_json(self) -> dict[str, Any]:
        return {"M": round(self.m, 6), "delivered": self.delivered, "total": self.total,
                "byKind": {k: {"delivered": d, "total": t, "rate": round(d / t, 6) if t else None} for k, (d, t) in self.by_kind.items()},
                "pairs": {f"{i} · {b}": {"delivered": d, "runs": t} for (i, b), (d, t) in sorted(self.pairs.items())}}  # fmt: skip


def tally(judgements: list[dict[str, Any]]) -> Tally:
    by_kind = {k: [0, 0] for k in KINDS}
    pairs: dict[tuple[str, str], list[int]] = {}
    for j in judgements:
        bundle: Bundle = j["bundle"]
        by_kind[bundle.kind_group][0] += j["delivered"]
        by_kind[bundle.kind_group][1] += 1
        pair = pairs.setdefault((bundle.item, bundle.id), [0, 0])
        pair[0] += j["delivered"]
        pair[1] += 1
    return Tally(len(judgements), sum(j["delivered"] for j in judgements), {k: (d, t) for k, (d, t) in by_kind.items()}, {p: (d, t) for p, (d, t) in pairs.items()})


def decide(base: Tally, new: Tally) -> dict[str, Any]:
    """§6, fixed before any result: '개선' when all three hold for new over base, '나빠짐' when they hold the other way,
    otherwise '차이 확인 안 됨'. M is compared on counts (no rounding): 100 × (Δ delivered) ≥ 3 × total."""
    if base.total != new.total or set(base.pairs) != set(new.pairs):
        raise ValueError("두 조건의 (실행, 묶음)이 다릅니다: 같은 실행과 묶음으로만 비교한다")
    for pair, (_, runs) in base.pairs.items():
        if new.pairs[pair][1] != runs:
            raise ValueError(f"{pair}의 실행 수가 다릅니다")

    def holds(up: Tally, down: Tally) -> dict[str, Any]:
        gain = up.delivered - down.delivered
        rose = [p for p in up.pairs if up.pairs[p][0] > down.pairs[p][0]]
        fell = [p for p in up.pairs if up.pairs[p][0] < down.pairs[p][0]]
        net = {k: up.by_kind[k][0] - down.by_kind[k][0] for k in KINDS}
        one = 100 * gain >= RISE_PP * up.total
        two = len(rose) >= PAIRS_MIN and len(rose) >= PAIRS_FACTOR * len(fell)
        three = all(v > -KIND_DROP for v in net.values())
        return {"mGainPp": round(100 * gain / up.total, 3), "rule1": one, "pairsRose": len(rose), "pairsFell": len(fell), "rule2": two, "kindNet": net, "rule3": three, "all": one and two and three}

    better, worse = holds(new, base), holds(base, new)
    verdict = "개선" if better["all"] else "나빠짐" if worse["all"] else "차이 확인 안 됨"
    return {"verdict": verdict, "newOverBase": better, "baseOverNew": worse}


# ---------- fixed queries (§5.3) ----------


def relevance(path: Path = RELEVANCE_V1, pin: Path | None = PIN_V1) -> list[dict[str, Any]]:
    data = path.read_bytes()
    if pin is not None and pin.exists():
        pinned = {line.split()[1].lstrip("*"): line.split()[0] for line in pin.read_text(encoding="utf-8").splitlines() if line.strip()}
        if pinned.get(path.name) not in (None, hashlib.sha256(data).hexdigest()):
            raise SystemExit(f"관련 묶음 표 {path.name}의 sha256이 고정값과 다릅니다 (멈춤: §11 구간표 검사 실패)")
    return yaml.safe_load(data.decode("utf-8"))["queries"]


def fixed_scores(rows: list[dict[str, Any]], view: str, table: Table, calls: list[dict[str, Any]], relevant: list[dict[str, Any]]) -> dict[str, Any]:
    """Recall@B: per query with relevant bundles, the mean of their r_g. Precision@B: the key characters covered
    (every alternative's spans of the relevant bundles, each position once) ÷ the returned body characters
    (non-whitespace, every chunk counted, overlaps twice; headers excluded). Queries without bundles are left out
    and counted."""
    wanted = {(q["item"], int(q["number"])): q["bundles"] for q in relevant}
    by_call: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if row["view"] == view:
            by_call.setdefault(row["call"], []).append(row)
    per_query = []
    for call in calls:
        names = wanted.get((call["item"], int(call["number"])))
        if names is None:
            raise ValueError(f"관련 묶음 표에 없는 고정 질의: {call['call']}")
        if not names:
            continue
        got = by_call.get(call["call"], [])
        union = Union.of(p for order, row in enumerate(got) for p in pieces_of(row, order))
        bundles = [b for b in table.of_item(call["item"]) if b.id in names]
        if len(bundles) != len(names):
            raise ValueError(f"{call['call']}: 관련 묶음 {names} 중 구간표에 없는 것이 있습니다")
        judged = [judge(b, table, union) for b in bundles]
        positions = {(table.spans[s].doc, table.spans[s].unit, at) for b in bundles for a in b.alternatives for s in a.spans for at in table.spans[s].positions}
        covered = sum(1 for doc, unit, at in positions if any(p.start <= at < p.end for p in union.by_unit.get((doc, unit), [])))
        body = sum(int(row["bodyNonSpace"]) for row in got)
        per_query.append({"call": call["call"], "bundles": names, "recall": sum(j["ratio"] for j in judged) / len(judged), "keyCovered": covered, "body": body,
                          "precision": covered / body if body else 0.0, "delivered": sum(j["delivered"] for j in judged)})  # fmt: skip
    n = len(per_query)
    return {"queries": n, "withoutBundles": len(calls) - n, "recall": sum(q["recall"] for q in per_query) / n if n else None,
            "precision": sum(q["precision"] for q in per_query) / n if n else None, "perQuery": per_query}  # fmt: skip


# ---------- preservation (§5.3) ----------


def preserved(table: Table, positions_rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """A span is preserved when one chunk alone holds all of its characters; a span no chunk holds fails."""
    chunks = [pieces_of(row) for row in positions_rows]
    by_unit: dict[tuple[str, str], list[list[Piece]]] = {}
    for pieces in chunks:
        for piece in pieces:
            by_unit.setdefault((piece.doc, piece.unit), []).append(pieces)
    result = {}
    for sid, span in table.spans.items():
        holders = by_unit.get((span.doc, span.unit), [])
        whole = [ps for ps in holders if all(any(p.doc == span.doc and p.unit == span.unit and p.start <= at < p.end for p in ps) for at in span.positions)]
        result[sid] = {"preserved": bool(whole), "chunk": whole[0][0].chunk if whole else None}
    kept = sum(1 for v in result.values() if v["preserved"])
    return {"spans": len(result), "preserved": kept, "rate": kept / len(result) if result else None, "perSpan": result}


# ---------- files ----------


COLUMNS = ["set", "condition", "view", "run", "sourceChunker", "item", "variant", "turn", "bundle", "kind", "kindGroup", "alternative", "authority",
           "span", "spanChars", "coveredChars", "ratio", "full", "altFull", "bundleDelivered", "firstCall", "firstRank", "firstChunk", "path"]  # fmt: skip


def verdict_csv(set_name: str, condition: str, view: str, judgements: list[dict[str, Any]]) -> bytes:
    """One line per (run, bundle, alternative, span): §10.2's verdict table (citation columns are for real runs)."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(COLUMNS)
    for j in judgements:
        run, bundle = j["run"], j["bundle"]
        for alt in j["alternatives"]:
            for s in alt["spans"]:
                first: Piece | None = s["first"]
                writer.writerow([set_name, condition, view, run["run"], run.get("sourceChunker") or "", run["item"], run.get("variant") or "", run.get("turn") or "",
                                 bundle.id, bundle.kind, bundle.kind_group, alt["n"], alt["authority"], s["span"], s["chars"], s["covered"],
                                 f"{s['covered'] / s['chars']:.4f}" if s["chars"] else "", int(s["full"]), int(alt["full"]), int(j["delivered"]),
                                 first.call if first else "", first.rank if first else "", first.chunk if first else "", first.path if first else ""])  # fmt: skip
    return buffer.getvalue().encode("utf-8")


def write_once(path: Path, data: bytes) -> str:
    """Write a result file; one that exists is never overwritten: the same bytes are fine, other bytes stop."""
    if path.exists():
        if path.read_bytes() != data:
            raise SystemExit(f"이미 있는 결과 파일과 내용이 다릅니다(덮어쓰지 않음): {path}")
        return "같음(그대로)"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return "씀"


def positions_of(index: str) -> dict[str, dict[str, Any]]:
    """The chunk position table of the index with that fingerprint (setup/chunk-positions), checked against its hash."""
    meta = json.loads((SETUP / "chunk-positions" / "meta.json").read_text(encoding="utf-8"))
    info = next((v for v in meta["chunkers"].values() if v["fingerprint"] == index), None)
    if info is None:
        raise SystemExit(f"색인 {index}의 조각 위치표가 없습니다")
    path = SETUP / "chunk-positions" / info["file"]
    if hashlib.sha256(path.read_bytes()).hexdigest() != info["sha256"]:
        raise SystemExit(f"조각 위치표 {path.name}의 sha256이 meta.json과 다릅니다")
    return {row["chunk_id"]: row for row in read_gz(path)}


def placed(rows: list[dict[str, Any]], positions: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Ledger rows with their coordinates from the position table (§10.1: ledger + position table + span table).
    The ledger's own document, unit, start and end must agree; `more` is the table's (ledger format 1 has none)."""
    out = []
    for row in rows:
        pos = positions.get(row["chunk_id"])
        if pos is None or (pos["doc"], pos["unit"], pos["start"], pos["end"]) != (row["doc"], row["unit"], row["start"], row["end"]):
            raise SystemExit(f"원장과 조각 위치표의 좌표가 다릅니다: {row['chunk_id']}")
        if row.get("more") and row["more"] != pos["more"]:
            raise SystemExit(f"원장과 조각 위치표의 more가 다릅니다: {row['chunk_id']}")
        out.append({**row, "more": pos["more"]})
    return out


def condition_rows(set_name: str, condition: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    directory = RECORDS / "replay" / set_name / condition
    meta = json.loads((directory / "meta.json").read_text(encoding="utf-8"))
    ledger = directory / "ledger.jsonl.gz"
    if hashlib.sha256(ledger.read_bytes()).hexdigest() != meta["files"]["ledger.jsonl.gz"]["sha256"]:
        raise SystemExit(f"{condition} 원장의 sha256이 meta.json과 다릅니다")
    return placed(read_gz(ledger), positions_of(meta["index"])), meta


def judged_condition(set_name: str, condition: str, view: str, table: Table) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows, meta = condition_rows(set_name, condition)
    judgements = judge_runs(runs_of(set_name), rows, view, table)
    data = verdict_csv(set_name, condition, view, judgements)
    state = write_once(RECORDS / "verdicts" / set_name / f"{condition}.{view}.csv", data)
    return judgements, {"meta": meta, "verdicts": {"file": f"verdicts/{set_name}/{condition}.{view}.csv", "sha256": hashlib.sha256(data).hexdigest(), "state": state}}


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("judge")
    one.add_argument("--set", required=True)
    one.add_argument("--condition", required=True)
    one.add_argument("--view", default="service", choices=("service", "budget"))
    two = sub.add_parser("compare")
    two.add_argument("--set", required=True)
    two.add_argument("--view", default="service", choices=("service", "budget"))
    two.add_argument("--base", required=True)
    two.add_argument("--new", required=True)
    two.add_argument("--name", required=True, help="analysis/common-setting/<name>.json")
    sub.add_parser("preserve")
    args = parser.parse_args()
    table = load_table()
    if args.command == "judge":
        judgements, info = judged_condition(args.set, args.condition, args.view, table)
        print(json.dumps({"condition": args.condition, "view": args.view, **tally(judgements).as_json(), "verdicts": info["verdicts"]}, ensure_ascii=False, indent=1))
        return 0
    if args.command == "compare":
        base_j, base_info = judged_condition(args.set, args.base, args.view, table)
        new_j, new_info = judged_condition(args.set, args.new, args.view, table)
        base_t, new_t = tally(base_j), tally(new_j)
        decision = decide(base_t, new_t)
        out = {
            "design": "40 §6 (사전 등록 판정 규칙)", "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "set": args.set, "view": args.view, "metric": "M = 서비스 설정 전달률" if args.view == "service" else "M = 전달률@B",
            "spans": {"file": SPANS_V1.name, "sha256": table.sha256}, "base": {"condition": args.base, "index": base_info["meta"]["index"], "settings": base_info["meta"]["settings"], "ledger": base_info["meta"]["files"]["ledger.jsonl.gz"]["sha256"], "verdicts": base_info["verdicts"], **base_t.as_json()},
            "new": {"condition": args.new, "index": new_info["meta"]["index"], "settings": new_info["meta"]["settings"], "ledger": new_info["meta"]["files"]["ledger.jsonl.gz"]["sha256"], "verdicts": new_info["verdicts"], **new_t.as_json()},
            "decision": decision,
        }  # fmt: skip
        data = (json.dumps(out, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
        path = RECORDS / "analysis" / "common-setting" / f"{args.name}.json"
        if path.exists():
            path = path.with_name(f"{path.stem}-{time.strftime('%Y%m%d-%H%M%S')}.json")
        write_once(path, data)
        print(json.dumps({"name": args.name, "verdict": decision["verdict"], "base": {"M": round(base_t.m, 4), "byKind": base_t.as_json()["byKind"]},
                          "new": {"M": round(new_t.m, 4), "byKind": new_t.as_json()["byKind"]}, "newOverBase": decision["newOverBase"], "file": str(path.relative_to(RECORDS))}, ensure_ascii=False, indent=1))  # fmt: skip
        return 0
    if args.command == "preserve":
        meta = json.loads((SETUP / "chunk-positions" / "meta.json").read_text(encoding="utf-8"))
        out = {}
        for chunker, info in meta["chunkers"].items():
            rows = read_gz(SETUP / "chunk-positions" / info["file"])
            result = preserved(table, rows)
            out[chunker] = {k: v for k, v in result.items() if k != "perSpan"} | {"failed": sorted(s for s, v in result["perSpan"].items() if not v["preserved"])}
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
