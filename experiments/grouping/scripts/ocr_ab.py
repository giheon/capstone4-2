"""Stage 4: condition A (service default, one OCR value per text) against condition B (every reading kept and given to
the analyst in the approved line form). Reads only what the runs left: the run records (runs/ocr-a.jsonl, ocr-b.jsonl),
each case's score.json, understanding.json, report.json and events.jsonl. Free; nothing is called.

    uv run --project backend python experiments/grouping/scripts/ocr_ab.py isolate <case A> <case B>
    uv run --project backend python experiments/grouping/scripts/ocr_ab.py compare [pinned|pilot]

`isolate` is the check of stage4/README.md §2 (before any analyst output is read): the targets, their ranges and the
candidate checks must match; only the readings and the provenance may differ. `compare` writes stage4/ab-<pinned|pilot>.json and
prints the tables of §3 and the three harm signals.
"""
from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
CASES = ROOT / "data" / "cases"
RUNS = ROOT / "data" / "evalruns" / "privframe-rag-v1" / "runs"
OUT = ROOT / "experiments" / "grouping" / "stage4"
# the pilot pair (each run asked the vision models again) and the formal comparison on one pinned observation
# (ocr_pinned.py); the two are never pooled (user, 2026-12-08)
SETS = {"pilot": {"A": "ocr-a", "B": "ocr-b"}, "pinned": {"A": "ocr-pinned-a", "B": "ocr-pinned-b"}}
DECISION_CAUSES = {"judged_keep", "unjudged", "plan_gap", "own_decision"}  # the analyst's call, not detection or tracking


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _events(case: str) -> list[dict[str, Any]]:
    path = CASES / case / "events.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path.exists() else []


def _args(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        return json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}


# ---------- isolation (§2) ----------

def _view(case: str) -> dict[str, Any]:
    u = _json(CASES / case / "understanding.json")
    return {
        "persons": sorted((p["id"], tuple(p.get("face_tracks", [])), tuple(p.get("body_tracks", []))) for p in u["persons"]),
        "texts": sorted((t["id"], t.get("kind"), t.get("text"), tuple(t.get("tracks", [])), t.get("attached_person")) for t in u["texts"]),
        "plates": sorted((p["id"], tuple(p.get("tracks", [])), p.get("text")) for p in u["plates"]),
        "checks": sorted((c.get("kind"), c.get("target") or "", c.get("status"), c.get("basis"), c.get("verdict") or "", tuple(c.get("tracks", []))) for c in u["checks"]),
        "segments": sorted((s["id"], s["start"], s["end"]) for s in u["segments"]),
        # the vision model's own words: with vlm.prompts independent-v2 / linked-v2 the scene and person
        # descriptions are not kept in the step store, so every run asks again (found on the first pair, README §7)
        "described": sorted((s["id"], json.dumps(s.get("description"), sort_keys=True, ensure_ascii=False)) for s in u["segments"])
        + sorted((p["id"], json.dumps(p.get("attributes"), sort_keys=True, ensure_ascii=False)) for p in u["persons"]),
        "readings": {t["id"]: len(t.get("readings") or []) for t in u["texts"]},
        "reasons": {(c.get("target") or "-".join(c.get("tracks", []))): c.get("reason", "") for c in u["checks"]},
        "provenance": u.get("provenance", {}),
    }


def isolate(case_a: str, case_b: str) -> dict[str, Any]:
    a, b = _view(case_a), _view(case_b)
    same = {key: a[key] == b[key] for key in ("persons", "texts", "plates", "checks", "segments", "described")}
    differ = {key: {"A": sorted(set(a[key]) - set(b[key])), "B": sorted(set(b[key]) - set(a[key]))} for key, ok in same.items() if not ok}
    prov = {k: (a["provenance"].get(k), b["provenance"].get(k)) for k in set(a["provenance"]) | set(b["provenance"]) if a["provenance"].get(k) != b["provenance"].get(k)}
    reasons = {k: (a["reasons"].get(k), b["reasons"].get(k)) for k in set(a["reasons"]) | set(b["reasons"]) if a["reasons"].get(k) != b["reasons"].get(k)}
    return {"A": case_a, "B": case_b, "same": same, "isolated": all(same.values()), "differ": differ, "provenance": prov,
            "readingsB": {k: v for k, v in b["readings"].items() if v}, "reasonTextDiffers": reasons}  # fmt: skip


# ---------- one run ----------

def _first_message(events: list[dict[str, Any]]) -> str:
    return next((e.get("text", "") for e in events if e.get("kind") == "message" and e.get("agent") == "legal_analyst" and e.get("role") == "user"), "")


def _submission(events: list[dict[str, Any]]) -> dict[str, Any]:
    """The last finalize the run sent (the accepted one when the run finished)."""
    calls = [e for e in events if e.get("kind") == "tool.call" and e.get("tool") == "finalize"]
    return _args(calls[-1].get("args")) if calls else {}


def _questions(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for e in events:
        if e.get("kind") == "tool.call" and e.get("tool") == "ask_user":
            out += _args(e.get("args")).get("questions") or []
    return out


def _target_rows(score: dict[str, Any]) -> dict[str, dict[str, Any]]:
    rows = {}
    for side in ("mask", "keep"):
        for kind, part in (score["targets"].get(side) or {}).items():
            for row in part.get("rows") or []:
                rows[row["target"]] = {"side": side, "kind": kind, "rate": row.get("rate"), "cause": row.get("cause"),
                                       "decision": "wrong" if row.get("cause") in DECISION_CAUSES else "right"}  # fmt: skip
    return rows


def _decisions(sub: dict[str, Any]) -> dict[str, str]:
    """System target → what the analyst decided (mask scopes or keep), from its submission."""
    out: dict[str, str] = {}
    for d in sub.get("decisions") or []:
        scopes = "+".join(sorted({m.get("scope", "") for m in d.get("masks") or []})) if d.get("treatment") == "mask" else ""
        for target in d.get("targets") or []:
            out[target] = f"{d.get('treatment')}{':' + scopes if scopes else ''}"
    for key in ("requirements", "keeps"):
        for d in sub.get(key) or []:
            for target in d.get("targets") or ([d["target"]] if d.get("target") else []):
                out.setdefault(target, "mask" if key == "requirements" else "keep")
    return out


def _readings(case: str) -> dict[str, dict[str, Any]]:
    u = _json(CASES / case / "understanding.json")
    out = {}
    for t in u["texts"]:
        values = [r["text"] for r in t.get("readings") or []] or [t["text"]]
        out[t["id"]] = {"text": t["text"], "values": sorted(set(values))}
    for p in u["plates"]:
        out[p["id"]] = {"text": p.get("text") or "", "values": [p["text"]] if p.get("text") else []}
    return out


def _noise(case: str, sub: dict[str, Any], questions: list[dict[str, Any]]) -> dict[str, Any]:
    """Where the analyst's own output (its submission and its questions) repeats a value the OCR read. A value other
    than the text's best supported reading is a candidate misreading; the sentences are listed to be read by hand
    (harm signal 2 is judged from them, not from the count).

    `case` is the case whose readings are looked for. In the pinned set both sides share one observation, so A is
    checked against the base's readings too (A's own texts carry none) — otherwise A could never score a mention.
    A value only counts as a whole word: "eace" inside "Peace" is the correct word, not the misreading."""
    blob = json.dumps({"sub": sub, "questions": questions}, ensure_ascii=False)
    sentences = re.split(r"(?<=[.。!?])\s+|\\n|\",\s*\"", blob)
    hits = []
    for target, info in _readings(case).items():
        for value in info["values"]:
            if len(value.strip()) < 2:
                continue
            word = re.compile(rf"(?<![0-9A-Za-z가-힣]){re.escape(value)}(?![0-9A-Za-z가-힣])")
            for sentence in sentences:
                if word.search(sentence):
                    hits.append({"target": target, "value": value, "best": value == info["text"], "sentence": sentence[:240]})
    return {"hits": hits, "other": sum(1 for h in hits if not h["best"]), "best": sum(1 for h in hits if h["best"])}


def run(record: dict[str, Any]) -> dict[str, Any]:
    case = record["case"]
    events = _events(case)
    score = _json(CASES / case / "score.json") or {}
    report = _json(CASES / case / "report.json") or {}
    first = _first_message(events)
    sub = _submission(events)
    questions = _questions(events)
    sources = score.get("sources") or {}
    issues = sources.get("issues") or {}
    facts = score.get("facts") or {}
    llm = [e for e in events if e.get("kind") == "llm"]
    by_node: dict[str, float] = defaultdict(float)
    for e in llm:
        by_node[str(e.get("node", "")).split("/")[0]] += float(e.get("costUsd") or 0)
    seen = record.get("pinnedBase") or case  # pinned set: one shared observation, whose readings both sides were given or not
    values = {v for info in _readings(seen).values() for v in info["values"] if len(v.strip()) >= 2}
    asked = [(q, " ".join([q.get("prompt_ko", ""), *(o.get("label", "") for o in q.get("options") or [])])) for q in questions]
    text_q = [q.get("prompt_ko", "") for q, said in asked if any(v in said for v in values)]  # questions that quote what the OCR read
    return {
        "item": record["item"], "turn": record.get("turn"), "case": case, "status": record.get("status"),
        "usd": record.get("costUsd"), "usdByNode": {k: round(v, 4) for k, v in by_node.items()},
        "sec": report.get("elapsedSec"),
        "firstChars": len(first), "ocrLines": sum(1 for line in first.splitlines() if "OCR 판독값" in line or re.match(r"- (text|plate)-\d", line)),
        "targets": _target_rows(score) if score.get("targets") else {},
        "summary": {k: (score.get("targets") or {}).get("summary", {}).get(k) for k in ("exposure", "over", "balance")},
        "decisions": _decisions(sub),
        "cited": (sources.get("all") or {}).get("cited"), "neededSources": (sources.get("all") or {}).get("needed"),
        "issues": {"judged": issues.get("judged"), "needed": issues.get("needed"), "raised": issues.get("raised"), "missed": issues.get("missed"), "judgment": issues.get("judgment")},
        "questions": len(questions), "textQuestions": text_q,
        "facts": {"needed": facts.get("needed"), "asked": facts.get("asked"), "onPointRate": facts.get("onPointRate")},
        "noise": _noise(seen, sub, questions),
    }  # fmt: skip


# ---------- compare (§3) ----------

def _records(label: str) -> list[dict[str, Any]]:
    path = RUNS / f"{label}.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path.exists() else []
    return [{**r, "item": r["item"].rpartition("/")[2]} for r in rows if r.get("case") and r.get("variant") is None]


def compare(which: str = "pinned") -> dict[str, Any]:
    labels = SETS[which]
    runs = {side: [run(r) for r in _records(label)] for side, label in labels.items()}
    items = sorted({r["item"] for side in runs.values() for r in side})
    table: dict[str, Any] = {}
    harm = {"1_decision": [], "2_misread": [], "3_cost_time": []}
    for item in items:
        a = [r for r in runs["A"] if r["item"] == item]
        b = [r for r in runs["B"] if r["item"] == item]
        gold_targets = sorted({t for r in a + b for t in r["targets"]})
        per_target = {}
        for t in gold_targets:
            ra = [r["targets"].get(t, {}).get("decision") for r in a]
            rb = [r["targets"].get(t, {}).get("decision") for r in b]
            per_target[t] = {"A": ra, "B": rb, "rateA": [r["targets"].get(t, {}).get("rate") for r in a], "rateB": [r["targets"].get(t, {}).get("rate") for r in b]}
            if ra.count("right") >= 2 and rb.count("wrong") >= 2:
                harm["1_decision"].append(f"{item} {t}")
        system = sorted({t for r in a + b for t in r["decisions"] if not t.startswith("person-")})
        def avg(rows: list[dict[str, Any]], key: str) -> float | None:
            values = [r[key] for r in rows if r.get(key) is not None]
            return round(mean(values), 4) if values else None
        cost = {"A": avg(a, "usd"), "B": avg(b, "usd")}
        time = {"A": avg(a, "sec"), "B": avg(b, "sec")}
        for name, pair in (("비용", cost), ("시간", time)):
            if pair["A"] and pair["B"] and pair["B"] > 1.5 * pair["A"]:
                harm["3_cost_time"].append(f"{item} {name} A {pair['A']} → B {pair['B']}")
        table[item] = {
            "runs": {"A": len(a), "B": len(b)}, "goldTargets": per_target,
            "systemDecisions": {t: {"A": [r["decisions"].get(t, "-") for r in a], "B": [r["decisions"].get(t, "-") for r in b]} for t in system},
            "usd": cost, "sec": time, "firstChars": {"A": avg(a, "firstChars"), "B": avg(b, "firstChars")},
            "questions": {"A": [r["questions"] for r in a], "B": [r["questions"] for r in b]},
            "textQuestions": {"A": [len(r["textQuestions"]) for r in a], "B": [len(r["textQuestions"]) for r in b]},
            "cited": {"A": [r["cited"] for r in a], "B": [r["cited"] for r in b], "needed": (a + b)[0]["neededSources"] if a + b else None},
            "issuesRaised": {"A": [r["issues"]["raised"] for r in a], "B": [r["issues"]["raised"] for r in b], "needed": (a + b)[0]["issues"]["needed"] if a + b else None},
            "factsAsked": {"A": [len(r["facts"]["asked"] or []) for r in a], "B": [len(r["facts"]["asked"] or []) for r in b], "needed": len((a + b)[0]["facts"]["needed"] or []) if a + b else None},
            "noiseOther": {"A": [r["noise"]["other"] for r in a], "B": [r["noise"]["other"] for r in b]},
        }  # fmt: skip
        for side, rows in (("A", a), ("B", b)):
            for r in rows:
                for hit in r["noise"]["hits"]:
                    if not hit["best"]:
                        harm["2_misread"].append({"side": side, "item": item, "case": r["case"], **hit})
    out = {"labels": labels, "table": table, "harm": harm, "runs": runs}
    (OUT / f"ab-{which}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def _print(out: dict[str, Any]) -> None:
    for item, t in out["table"].items():
        print(f"\n== {item}  (A {t['runs']['A']}회 · B {t['runs']['B']}회)")
        for target, row in t["goldTargets"].items():
            print(f"  정답 {target:4} A {row['A']} {row['rateA']}  |  B {row['B']} {row['rateB']}")
        for target, row in t["systemDecisions"].items():
            print(f"  시스템 {target:9} A {row['A']}  |  B {row['B']}")
        for key in ("usd", "sec", "firstChars"):
            print(f"  {key:10} A {t[key]['A']}  B {t[key]['B']}")
        for key in ("questions", "textQuestions", "cited", "issuesRaised", "factsAsked", "noiseOther"):
            print(f"  {key:13} A {t[key]['A']}  B {t[key]['B']}" + (f"  (필요 {t[key]['needed']})" if "needed" in t[key] else ""))
    print("\n해로움 신호")
    print(f"  1 결정: {out['harm']['1_decision'] or '없음'}")
    print(f"  2 오인식 값 언급 {len(out['harm']['2_misread'])}건 (문장은 ab-<묶음>.json에서 직접 읽어 판정)")
    print(f"  3 비용·시간: {out['harm']['3_cost_time'] or '없음'}")


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "compare"
    if command == "isolate":
        print(json.dumps(isolate(sys.argv[2], sys.argv[3]), ensure_ascii=False, indent=1, default=list))
    else:
        _print(compare(sys.argv[2] if len(sys.argv) > 2 else "pinned"))
