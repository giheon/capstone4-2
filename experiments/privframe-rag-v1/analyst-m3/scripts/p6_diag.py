"""Design 39 §5.4: the judge diag-v2, two calls per run (GPT-5.4, OpenAI API, effort medium, json_object).

evidence call (DIAG_V2_EVIDENCE_PROMPT): F3 (a group delivered and not registered as supports: why), F4 · F4u (every
  registered pair, any use: reading and use fit), F5 (each decision requirement of a registered group). The judge reads
  the text the analyst received under each id (the block of the tool result), the final submission, and the answers'
  issues, why and requirements.
process call (DIAG_V2_PROCESS_PROMPT): F6 (follow-ups that came from evidence), window A (each answered deciding
  question: needed and actual response, G4), window B (each rejected finalize and the next), H1 (each ① group).
  The judge reads the timeline in order: tool calls with their inputs, the evidence each result delivered (id, label,
  the start of the text), the questions with options and purpose and the answers, every finalize input and result.
What the rules decide stays out of the call (rule metrics, p6_rules.py): F3 (바) when the reasoning names the group
without registering it (official `named`), (아1) when it is registered as contrary/distinguished only.
Neither call gets the condition name, the analyst's prompt or the thinking blocks. The units are shuffled (seeded by the
case) and numbered after the shuffle. Each unit's inputs are checked first (REQUIRED); a unit lacking one is not judged
(E0-2d). Each verdict quotes the text it rests on; a quote not found in the given text (spaces and middle dots aside)
is asked again once with only those units, then left as undecidable.

Writes <case>/diag-v2.json and <case>/diag-v2.raw.jsonl; a summary to 39-records/measurement/logs/diag-v2.<labels>.json.
Usage (repository root):
  uv run --no-sync python experiments/privframe-rag-v1/analyst-m3/scripts/p6_diag.py <label> [...] [--case ID] [--dump ID] [--yes]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ARGV = sys.argv[1:]
sys.argv = sys.argv[:1]
sys.path.insert(0, str(HERE))
import diag_judge as d1  # noqa: E402
import p6_common as pc  # noqa: E402
import variant_chain as vc  # noqa: E402

FILE = "diag-v2.json"
REQUIRED = {
    "f3": ("group", "key_ids", "need"), "f4": ("analysis", "evidence_id"), "f5": ("group", "requirement"),
    "f6": ("timeline",), "ga": ("question", "answer"), "gb": ("rejected", "next", "reason"), "h1": ("group", "issues"),
}  # fmt: skip
EVIDENCE_KINDS, PROCESS_KINDS = ("f3", "f4", "f5"), ("f6", "ga", "gb", "h1")
NORM = re.compile(r"[\s･·・‧ㆍ․‘’'\"“”…\.,]+")
EXCERPT = 400


def norm(text: str) -> str:
    return NORM.sub("", str(text or ""))


def blocks(tl: dict[str, Any]) -> dict[str, str]:
    """Each evidence id → the text of its first block in a tool result (from its id line to the next id line)."""
    out: dict[str, str] = {}
    for e in tl["entries"]:
        if e["kind"] != "tool" or not e["delivered"]:
            continue
        content = e["content"]
        marks = list(pc.ID_LINE.finditer(content))
        for n, m in enumerate(marks):
            end = marks[n + 1].start() if n + 1 < len(marks) else len(content)
            out.setdefault(m.group(1), content[m.start() : end].strip())
    return out


def gold_view(gold: Any, case_dir: Path) -> dict[str, Any]:
    """The answers as the judge reads them. The answers name targets by card id (P1, V1); the run by system id
    (person-3): `targets` gives each card id with the system targets the responder matched to it (answers.json)."""
    from privframe.service.responder import card_names

    evidence = {str(e["id"]): e for e in gold.legal.get("evidence") or []}
    record = case_dir / "answers.json"
    system = (json.loads(record.read_text(encoding="utf-8")).get("targets") or {}) if record.exists() else {}
    names = card_names(gold)
    cards = sorted({x.target for x in gold.decisions} | set(system.values()))
    return {
        "issues": [{"id": i["id"], "question": i.get("question"), "note": i.get("note")} for i in gold.legal.get("issues") or []],
        "decisions": [{"target": x.target, "label": x.label, "scope": x.scope, "rules": list(x.rules)} for x in gold.decisions],
        "why": {k: v.get("why") for k, v in evidence.items() if v.get("why")},
        "targets": [{"정답 대상": c, "설명": names.get(c, ""), "이 실행의 대상": sorted(s for s, v in system.items() if v == c)} for c in cards],
        "system": system,
    }


def submission_view(submission: dict[str, Any]) -> dict[str, Any]:
    return {
        "analyses": submission.get("analyses") or [],
        "decisions": [{"id": f"D-{n}", **{k: v for k, v in x.items() if k != "cues"}} for n, x in enumerate(submission.get("decisions") or [], 1)],
        "limits": [{"id": f"L-{n}", **x} for n, x in enumerate(submission.get("limits") or [], 1)],
    }


def render_timeline(tl: dict[str, Any], evidence: dict[str, dict[str, Any]], texts: dict[str, str]) -> str:
    out = []
    for e in tl["entries"]:
        if e["kind"] == "model":
            out.append(f"\n## 모델 호출 {e['call']} (seq {e['seq']})")
            if e["text"].strip():
                out.append(f"보이는 글: {e['text'].strip()}")
            for t in e["toolCalls"]:
                args = {k: v for k, v in t["args"].items() if k != "cues"} if t["name"] != "finalize" else {**t["args"], "decisions": [{k: v for k, v in x.items() if k != "cues"} for x in t["args"].get("decisions") or []]}
                out.append(f"→ 도구 호출 {t['name']} (call {t['id']}): {json.dumps(args, ensure_ascii=False)}")
        elif e["kind"] == "tool":
            head = f"← 결과 {e['name']} (call {e['call']}, seq {e['seq']})"
            if e["name"] in ("search_law", "get_document"):
                again = len(e["delivered"]) - len(e["new"])
                lines = [f"  [{i}] {(evidence.get(i) or {}).get('label', '')} | {' '.join(texts.get(i, '').partition(chr(10))[2].split())[:EXCERPT]}" for i in e["new"]]
                out.append(f"{head}: 새 근거 {len(e['new'])}개" + (f" (이미 받은 근거 {again}개 다시 받음)" if again else "") + ("\n" + "\n".join(lines) if lines else ""))
                if not e["delivered"]:
                    out.append(f"  {e['content'][:600]}")
            elif e["name"] == "finalize":
                out.append(f"{head}: {e['content']}")
            elif e["name"] == "inspect_visual":
                out.append(f"{head}: {e['content'][:1500]}")
            else:
                out.append(f"{head}: {e['content']}")
    return "\n".join(out)


def prepared(manager: Any, rec: dict[str, Any], table: dict[str, Any], line: dict[str, Any]) -> dict[str, Any]:
    case = manager.get(rec["case"])
    state = manager.state(case)
    evidence = state.get("evidence") or {}
    tl = pc.timeline(rec["case"], evidence)
    texts = blocks(tl)
    kept = case.dir / "analyst" / "m1-submissions.json"
    submission = json.loads(kept.read_text(encoding="utf-8"))[-1] if kept.exists() else {}
    first = str(json.loads((case.dir / "analyst" / "first-model-input.json").read_text(encoding="utf-8")).get("human_text") or "")
    item, variant = rec["name"].partition("@")[0], rec.get("variant")
    gold = vc.gold_of(item, variant)
    gv = gold_view(gold, case.dir)
    to_run = lambda cards: [{"정답 대상": c, "이 실행의 대상": sorted(s for s, v in gv["system"].items() if v == c)} for c in cards]  # noqa: E731
    items = {" | ".join(g["group"]): g for g in table["items"][rec["name"]]}
    by_id = {q["id"]: q for q in state.get("questions") or []}
    decided: dict[str, Any] = {"f3": []}
    ev_units: list[dict[str, Any]] = []
    pr_units: list[dict[str, Any]] = []
    for g in line["groups"]:
        name = " | ".join(g["group"])
        if g["F1"] and not g["F2"]:
            if g["official"].get("named"):
                decided["f3"].append({"group": name, "main": "named_only", "by": "rule: official named"})
            elif g["F2u"]:
                decided["f3"].append({"group": name, "main": "registered_other_use", "registered": g["registered"], "by": "rule: F2u"})
            else:
                keys = g["deliveredKeys"] if g["deliveredKeys"] is not None else sorted(i for i in evidence if i.partition("#")[0] in set(items[name].get("docs") or []))
                need = "; ".join(filter(None, [gv["why"].get(x) for x in g["group"]] + [i["note"] for i in gv["issues"] if i["id"] in g["issues"]]))
                ev_units.append({"kind": "f3", "group": name, "issues": g["issues"], "key_ids": keys, "need": need})
        if g["F2"]:
            for r in items[name].get("requirements") or []:
                ev_units.append({"kind": "f5", "group": name, "requirement": r["requirement"], "fact": r["fact"]})
        if g.get("H", {}).get("first"):
            pr_units.append({"kind": "h1", "group": name, "issues": [{"id": i["id"], "question": i["question"], "note": i["note"]} for i in gv["issues"] if i["id"] in g["issues"]]})
    for a in submission.get("analyses") or []:
        for x in a.get("authorities") or []:
            ev_units.append({"kind": "f4", "analysis": a.get("id"), "evidence_id": x.get("evidence_id"), "use": x.get("use"), "has_text": x.get("evidence_id") in texts})
    pr_units.append({"kind": "f6", "timeline": bool(tl["entries"])})
    for t in line["windowA"]:
        q = by_id.get(t["question"]) or {}
        pr_units.append({"kind": "ga", "question": d1.line(q) if q else None, "answer": d1.answer_text(q) if q else None, "facts_deciding": t["facts"], "targets": to_run(t["targets"]),
                         "issues": t["issues"], "ask_call": t["askCall"], "answer_seq": t["answerSeq"], "rule_needed": t["needed"],
                         "related_groups": t["groups"], "delivered_before_answer": t["deliveredBefore"], "rejected_before_answer": t["priorRejected"]})  # fmt: skip
    for b in line["windowB"]:
        pr_units.append({"kind": "gb", "rejected": b["rejected"], "next": b["next"], "reason": b["reason"], "changes": b["changes"], "tools_between": b["toolsBetween"]})
    rng = random.Random(int(hashlib.sha256(rec["case"].encode()).hexdigest()[:8], 16))
    rng.shuffle(ev_units)
    rng.shuffle(pr_units)
    for n, u in enumerate(ev_units, 1):
        u["unit"] = f"U{n}"
    for n, u in enumerate(pr_units, 1):
        u["unit"] = f"U{n}"
    lacking = [f"{u['kind']}:{u['unit']}:{k}" for u in ev_units + pr_units for k in REQUIRED[u["kind"]] if u.get(k) in (None, "", [], False)]
    lacking += [f"f4:{u['unit']}:text" for u in ev_units if u["kind"] == "f4" and not u["has_text"]]
    # what the evidence call reads: the texts of the registered ids and of the delivered key ids
    wanted = sorted({u["evidence_id"] for u in ev_units if u["kind"] == "f4"} | {i for u in ev_units if u["kind"] == "f3" for i in u["key_ids"]})
    common = f"[사안]\n{first}\n\n[질문과 답]\n" + "\n".join(json.dumps(d1.line(q), ensure_ascii=False) for q in state.get("questions") or [])
    sub = json.dumps(submission_view(submission), ensure_ascii=False, indent=1)
    gold_text = json.dumps({"쟁점": gv["issues"], "대상 대응": gv["targets"], "필수 근거 묶음": [{"묶음": n, "쟁점": g["issues"], "이유": [gv["why"][x] for x in g["group"] if x in gv["why"]]} for n, g in items.items()]}, ensure_ascii=False, indent=1)
    ev_material = (
        f"{common}\n\n[최종 제출]\n{sub}\n\n[근거 원문]\n" + "\n\n".join(f"{texts[i]}" for i in wanted if i in texts)
        + f"\n\n[정답]\n{gold_text}"
    )  # fmt: skip
    pr_material = (
        f"{common}\n\n[타임라인]{render_timeline(tl, evidence, texts)}\n\n[최종 제출]\n{sub}\n\n[정답]\n"
        + json.dumps({"쟁점": gv["issues"], "대상 대응": gv["targets"], "대상별 정답 처리": gv["decisions"], "필수 근거 묶음": [{"묶음": n, "쟁점": g["issues"]} for n, g in items.items()]}, ensure_ascii=False, indent=1)
    )  # fmt: skip
    clean = lambda units: [{k: v for k, v in u.items() if k != "has_text"} for u in units if not any(x.startswith(f"{u['kind']}:{u['unit']}:") for x in lacking)]  # noqa: E731
    return {"case": case, "ev_units": ev_units, "pr_units": pr_units, "judge_ev": clean(ev_units), "judge_pr": clean(pr_units),
            "ev_material": ev_material, "pr_material": pr_material, "decided": decided, "lacking": lacking}  # fmt: skip


def with_units(material: str, units: list[dict[str, Any]]) -> str:
    listed = "\n".join(json.dumps(u, ensure_ascii=False) for u in units) or "(없음)"
    return f"{material}\n\n[판단 단위] {len(units)}개 — 단위마다 한 항목\n{listed}"


def quote_problems(kind: str, v: dict[str, Any], flat: str) -> list[str]:
    def bad(q: Any, may_be_empty: bool) -> bool:
        q = str(q or "")
        return (not q and not may_be_empty) or (bool(q) and norm(q) not in flat)

    out = []
    if kind == "f3" and bad(v.get("quote"), v.get("main") in ("issue_missed", "unclear")):
        out.append("quote")
    if kind == "f4":
        if bad(v.get("quote"), v.get("reading") in ("undecidable",)):
            out.append("quote")
        if bad(v.get("evidence_quote"), v.get("reading") in ("unrelated", "undecidable")):
            out.append("evidence_quote")
    if kind == "f5" and bad(v.get("quote"), v.get("status") == "absent"):
        out.append("quote")
    if kind == "f6":
        for f in v.get("followups") or []:
            if bad(f.get("source_quote"), False) or bad(f.get("used_quote"), not f.get("used")):
                out.append(f"followup:{f.get('call')}")
    if kind == "ga":
        if bad(v.get("quote"), v.get("actual") == "ignore" or v.get("needed") == "undecidable"):
            out.append("quote")
        if bad(v.get("stance_quote"), v.get("needed") != "restructure"):
            out.append("stance_quote")
    if kind == "gb":
        if bad(v.get("quote"), not v.get("wrong_before")):
            out.append("quote")
        for s in v.get("substantive") or []:
            if bad(s.get("support_quote"), not s.get("supported")):
                out.append("support_quote")
    if kind == "h1" and bad(v.get("quote"), v.get("class") == "not_found"):
        out.append("quote")
    return out


def judge(ask: Any, prompt: str, material: str, units: list[dict[str, Any]], kinds: tuple[str, ...], spent: dict[str, int], raw: Path, model: str, effort: str) -> dict[str, Any]:
    flat = norm(material)
    wanted = {u["unit"]: u["kind"] for u in units}
    got: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    for _ in range(3):  # a reply that leaves units out is asked again for the units still missing
        todo = [u for u in units if u["unit"] not in got]
        if not todo:
            break
        try:
            reply = ask(f"{prompt}\n\n{with_units(material, todo)}", [], spent, model, max_tokens=24000, raw=raw, effort=effort)
        except Exception as error:  # noqa: BLE001
            errors.append(f"{type(error).__name__}: {error}"[:200])
            continue
        for kind in kinds:
            for row in reply.get(kind) or []:
                if isinstance(row, dict) and wanted.get(str(row.get("unit"))) == kind and str(row["unit"]) in {u["unit"] for u in todo}:
                    got[str(row["unit"])] = {**row, "kind": kind}
    # quotes: the units whose quote is not in the given text are asked once more, alone
    failing = {u: quote_problems(v["kind"], v, flat) for u, v in got.items()}
    failing = {u: p for u, p in failing.items() if p}
    retried: dict[str, Any] = {}
    if failing:
        again = [u for u in units if u["unit"] in failing]
        try:
            reply = ask(f"{prompt}\n\n{with_units(material, again)}", [], spent, model, max_tokens=24000, raw=raw, effort=effort)
            for kind in kinds:
                for row in reply.get(kind) or []:
                    if isinstance(row, dict) and str(row.get("unit")) in failing and wanted.get(str(row["unit"])) == kind:
                        problems = quote_problems(kind, row, flat)
                        retried[str(row["unit"])] = problems
                        if not problems:
                            got[str(row["unit"])] = {**row, "kind": kind, "retriedForQuote": True}
        except Exception as error:  # noqa: BLE001
            errors.append(f"quote retry {type(error).__name__}: {error}"[:200])
    quote_failed = {u: retried.get(u, p) for u, p in failing.items() if retried.get(u, p)}
    for u in quote_failed:
        got[u] = {**got[u], "undecidable": "인용이 주어진 글에 없음"}
    return {"verdicts": got, "missing": sorted(set(wanted) - set(got), key=lambda u: int(u[1:])), "quoteFailed": quote_failed, "errors": errors}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("labels", nargs="+")
    parser.add_argument("--case", action="append")
    parser.add_argument("--dump", help="이 케이스의 두 판정 입력을 쓰기만 한다 (무료)")
    parser.add_argument("--sizes", action="store_true", help="모든 실행의 입력 크기만 잰다 (무료)")
    parser.add_argument("--file", default=FILE)
    parser.add_argument("--model", default="gpt-5.4")
    parser.add_argument("--effort", default="medium")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--resume", action="store_true", help="같은 문구로 이미 판정한 실행은 건너뛴다")
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args(ARGV)
    from privframe.core.infra.settings import CoreSettings
    from privframe.harness.goldaudit import ask, usd
    from privframe.harness.prompts import DIAG_V2_CRITERIA, DIAG_V2_EVIDENCE_PROMPT, DIAG_V2_PROCESS_PROMPT
    from privframe.service.runner import RunManager

    table = pc.key_table()
    manager = RunManager(CoreSettings(), recover=False)
    recs = [r for label in args.labels for r in pc.records(label)]
    if args.case:
        recs = [r for r in recs if r["case"] in args.case]
    lines = {}
    for label in args.labels:
        for x in (pc.R39 / "analysis" / "rules" / f"{label}.jsonl").read_text(encoding="utf-8").splitlines():
            if x.strip():
                row = json.loads(x)
                lines[row["case"]] = row
    shas = {"evidence": hashlib.sha256(DIAG_V2_EVIDENCE_PROMPT.encode()).hexdigest()[:16], "process": hashlib.sha256(DIAG_V2_PROCESS_PROMPT.encode()).hexdigest()[:16]}
    try:
        if args.dump:
            rec = next(r for r in recs if r["case"] == args.dump)
            p = prepared(manager, rec, table, lines[rec["case"]])
            out = pc.R39 / "measurement" / "diag-v2-dump"
            out.mkdir(parents=True, exist_ok=True)
            (out / f"{rec['case']}.evidence.txt").write_text(f"{DIAG_V2_EVIDENCE_PROMPT}\n\n{with_units(p['ev_material'], p['judge_ev'])}", encoding="utf-8")
            (out / f"{rec['case']}.process.txt").write_text(f"{DIAG_V2_PROCESS_PROMPT}\n\n{with_units(p['pr_material'], p['judge_pr'])}", encoding="utf-8")
            print(json.dumps({"decided": p["decided"], "lacking": p["lacking"], "ev": len(p["judge_ev"]), "pr": len(p["judge_pr"])}, ensure_ascii=False))
            return 0
        if args.sizes:
            total = 0
            for rec in recs:
                p = prepared(manager, rec, table, lines[rec["case"]])
                chars = len(DIAG_V2_EVIDENCE_PROMPT) + len(with_units(p["ev_material"], p["judge_ev"])) + len(DIAG_V2_PROCESS_PROMPT) + len(with_units(p["pr_material"], p["judge_pr"]))
                total += chars
                print(rec["label"], rec["name"], rec["turn"], "단위", len(p["judge_ev"]), len(p["judge_pr"]), "글자", chars, "부족", len(p["lacking"]))
            print(f"합계 {total} 글자 · 실행 {len(recs)}")
            return 0
        if args.resume:
            def judged(rec: dict[str, Any]) -> bool:
                path = pc.CASES / rec["case"] / args.file
                return path.exists() and json.loads(path.read_text(encoding="utf-8")).get("promptSha") == shas
            done = [r for r in recs if judged(r)]
            recs = [r for r in recs if not judged(r)]
            print(f"이미 판정함 {len(done)} · 남음 {len(recs)}")
        print(f"실행 {len(recs)} · {args.model} · {DIAG_V2_CRITERIA} · 문구 {shas} (유료)")
        if not args.yes:
            print("실행하려면 --yes")
            return 2
        spent = {"in": 0, "out": 0}

        def one(rec: dict[str, Any]) -> dict[str, Any]:
            p = prepared(manager, rec, table, lines[rec["case"]])
            raw = p["case"].dir / f"{Path(args.file).stem}.raw.jsonl"
            ev = judge(ask, DIAG_V2_EVIDENCE_PROMPT, p["ev_material"], p["judge_ev"], EVIDENCE_KINDS, spent, raw, args.model, args.effort) if p["judge_ev"] else {"verdicts": {}, "missing": [], "quoteFailed": {}, "errors": []}
            pr = judge(ask, DIAG_V2_PROCESS_PROMPT, p["pr_material"], p["judge_pr"], PROCESS_KINDS, spent, raw, args.model, args.effort)
            saved = {
                "model": args.model, "effort": args.effort, "criteria": DIAG_V2_CRITERIA, "promptSha": shas, "keyChunks": pc.KEY_SHA,
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "decided": p["decided"], "lackingInputs": p["lacking"],
                "evidence": {"units": p["ev_units"], **ev}, "process": {"units": p["pr_units"], **pr},
            }  # fmt: skip
            (p["case"].dir / args.file).write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
            return {"label": rec["label"], "item": rec["name"], "turn": rec["turn"], "case": rec["case"], "units": len(p["judge_ev"]) + len(p["judge_pr"]),
                    "missing": len(ev["missing"]) + len(pr["missing"]), "quoteFailed": len(ev["quoteFailed"]) + len(pr["quoteFailed"]), "lacking": len(p["lacking"]),
                    "errors": ev["errors"] + pr["errors"]}  # fmt: skip

        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            rows = list(pool.map(one, recs))
        summary = {"model": args.model, "effort": args.effort, "criteria": DIAG_V2_CRITERIA, "promptSha": shas, "runs": len(rows), "usd": usd(spent), "tokens": spent,
                   "missing": sum(r["missing"] for r in rows), "quoteFailed": sum(r["quoteFailed"] for r in rows), "lacking": sum(r["lacking"] for r in rows), "rows": rows}  # fmt: skip
        out = pc.R39 / "measurement" / "logs" / f"{Path(args.file).stem}.{'+'.join(args.labels)}{'.' + str(len(recs)) if args.case else ''}.json"
        out.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"실행 {len(rows)} · 빠진 단위 {summary['missing']} · 인용 실패 {summary['quoteFailed']} · 입력 부족 {summary['lacking']} · ${summary['usd']} → {out}")
    finally:
        manager.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
