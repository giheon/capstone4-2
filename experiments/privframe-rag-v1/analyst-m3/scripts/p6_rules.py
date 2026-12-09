"""Design 39 §5.1 · §5.2 · §5.3 · §1: the rule metrics of each run, the windows the judge will read, and the gold-leak
check (free: the case folders, the corpus index file, the answers, the fixed key-chunk table).

Per required group of the run's item (scoring 2.2 required_with_issues; the key-chunk table gives its key chunks):
  official  the scorer's row as it stands: delivered, cited (supports only, a name in the reasoning counted), named,
            cause (① ② ③ / outside the index). Not changed here.
  F1        a key chunk was among what the analyst was given (any one is enough, user decision 2026-12-09); a case
            group is the official delivery rule. `F1seq`: the event seq of the first such result.
  F1g       a guide group the official rule counts as delivered (some page of the guide) without a key chunk.
  F2        F1, and a key chunk registered in `authorities` as `supports` (a case: a chunk of that case's document;
            a statute: a chunk of that article). F2u: registered with any use (supports · contrary · distinguished).
            A name in the reasoning alone is never a registration.
  H         an undelivered group: outside the corpus/index (H2a/H2b); ① with H1d (one of the run's own queries had a
            chunk of it in its candidate pool); ② with the stage it stopped at, replayed from the run's own search
            trace (H2c not a candidate of any query, H2d a candidate but not among the fused 20, H2e reranked but the
            composition filled up before its turn, H2f its turn came and the composition left it out: two chunks of
            one document, or the statute places), and apart from that whether a fixed reference query of the item
            delivers it (the query-appropriateness estimate, never merged with the stage).
Window A (§5.2): each answered question about a fact the answers say decides a target (variant_chain's fact table),
  with the groups of the issues that target turns on, whether their key chunks had arrived before the answer (rule
  pre-class: apply when all had, supplement when not), and what was observable of a position before the answer.
Window B: each rejected finalize and the next one, with the structural difference of the two inputs.
Leak: the first model input (system, tools, first message) holds no gold id, no `why` text, no key-chunk quote.

Writes 39-records/analysis/rules/<label>.jsonl (one line per run).
Usage (repository root): uv run --no-sync python experiments/privframe-rag-v1/analyst-m3/scripts/p6_rules.py <label> [...]
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
LABELS = sys.argv[1:]
sys.argv = sys.argv[:1]  # m3_metrics, variant_chain and miss_causes read argv at import
sys.path.insert(0, str(HERE))
import m3_metrics as mm  # noqa: E402
import p6_common as pc  # noqa: E402
import variant_chain as vc  # noqa: E402

STAGES = ["H2c", "H2d", "H2e", "H2f"]
NORM = re.compile(r"[\s･·・‧ㆍ․‘’'\"…\.,]+")


def norm(text: str) -> str:
    return NORM.sub("", text)


def registered(run: Any) -> list[tuple[str, str]]:
    """(evidence id, use) of every authority the final analyses and requirements register."""
    out = []
    for item in [*(run.analyses or []), *(run.requirements or [])]:
        for c in item.get("citations") or []:
            out.append((str(c.get("id") or ""), str(c.get("use") or "supports")))
    return out


def is_key(group: dict[str, Any], evidence_id: str) -> bool:
    if evidence_id in group["keyChunks"]:
        return True
    if group["kind"] == "PREC":
        return evidence_id.partition("#")[0] in set(group.get("docs") or [])
    if group["kind"] != "GUIDE":  # a statute: any paragraph of the article (doc#unit with or without @start)
        return evidence_id.partition("@")[0] in set(group.get("articles") or [])
    return False


def delivered_at(tl: dict[str, Any], test) -> tuple[int | None, int | None]:
    """The seq of the first tool result that delivered an id passing `test`, and the model call that read it."""
    for n, e in enumerate(tl["entries"]):
        if e["kind"] == "tool" and any(test(i) for i in e["delivered"]):
            nxt = next((x["call"] for x in tl["entries"][n + 1 :] if x["kind"] == "model"), None)
            return e["seq"], nxt
    if any(test(i) for i in tl["unplaced"]):
        return -1, None  # given without a tool result that shows it (seed): before everything
    return None, None


def stage_of(trace_lines: list[dict[str, Any]], member_eids: set[str]) -> dict[str, Any]:
    """How far the group got in each of the run's searches, replaying the composition of search_many."""
    from privframe.core.rag.retrieval import PER_DOCUMENT, STATUTE_KINDS

    by_eid, to_eid = pc.chunks()
    best: dict[str, Any] = {"stage": "H2c", "call": None, "why": "검색 없음" if not trace_lines else "어느 질의의 후보 80에도 없음"}
    for line in trace_lines:
        steps = line.get("steps") or []
        many = next((s for s in steps if s.get("step") == "many"), {})
        queries = many.get("queries") or line.get("queries") or []
        main = [s for s in steps if s.get("step") == "search"][: len(queries)]
        side = [s for s in steps if s.get("step") == "search"][len(queries) :]

        def ids(xs: Any) -> set[str]:
            return {to_eid.get(x[0] if isinstance(x, list) else x, "") for x in xs or []}

        cand = set().union(*(ids(s.get("dense")) | ids(s.get("bm25")) for s in steps)) if steps else set()
        main_fused = set().union(*(ids(s.get("fused")) for s in main)) if main else set()
        side_fused = set().union(*(ids(s.get("fused")) for s in side)) if side else set()
        side_result = set().union(*(ids(s.get("result")) for s in side)) if side else set()
        final = {to_eid.get(c, "") for c in many.get("result") or line.get("result") or []}
        here = {"stage": "H2c", "call": line.get("call"), "why": "후보 80에 없음"}
        if member_eids & cand:
            here = {"stage": "H2d", "call": line.get("call"), "why": "후보에는 있으나 융합 20 밖"}
        if member_eids & side_fused and not member_eids & (main_fused | side_result | final):
            here = {"stage": "H2e", "call": line.get("call"), "why": "법령 전용 검색의 융합 20 안이나 재순위화 뒤 상위 2 밖"}
        if member_eids & side_result and not member_eids & (main_fused | final):
            here = {"stage": "H2f", "call": line.get("call"), "why": "법령 전용 검색 상위 2였으나 결과 구성에서 자리 없음"}
        if member_eids & final:
            here = {"stage": "delivered-in-trace", "call": line.get("call"), "why": "결과에 있음"}
        elif member_eids & main_fused:
            # replay the composition: each query's reranked list in turn, two chunks a document, `size` places
            size = int(many.get("size") or 0)
            ranked = [[to_eid.get(c, "") for c in s.get("result") or []] for s in main]
            taken: list[str] = []
            per_doc: dict[str, int] = {}
            outcome: dict[str, str] = {}
            for position in range(max((len(r) for r in ranked), default=0)):
                for hits in ranked:
                    if position < len(hits) and len(taken) < size:
                        hit = hits[position]
                        c = by_eid.get(hit) or {}
                        limit = PER_DOCUMENT if c.get("kind") not in STATUTE_KINDS else size
                        if hit in taken:
                            continue
                        if per_doc.get(c.get("doc_id"), 0) >= limit:
                            outcome.setdefault(hit, "문서당 2청크")
                            continue
                        taken.append(hit)
                        per_doc[c.get("doc_id")] = per_doc.get(c.get("doc_id"), 0) + 1
            dropped = {to_eid.get(c, "") for c in many.get("droppedForStatutes") or []}
            hit_members = member_eids & main_fused
            if hit_members & dropped:
                here = {"stage": "H2f", "call": line.get("call"), "why": "법령 자리에 밀려 빠짐"}
            elif any(outcome.get(m) == "문서당 2청크" for m in hit_members):
                here = {"stage": "H2f", "call": line.get("call"), "why": "문서당 2청크 제한"}
            elif member_eids & side_result:
                here = {"stage": "H2f", "call": line.get("call"), "why": "법령 전용 검색 상위 2였으나 결과 구성에서 자리 없음"}
            else:
                here = {"stage": "H2e", "call": line.get("call"), "why": f"재순위화 20 안이나 결과 {size}자리 안에 차례가 오지 않음"}
        order = STAGES + ["delivered-in-trace"]
        if order.index(here["stage"]) > order.index(best["stage"]):
            best = here
    return best


def reference(item: str) -> list[dict[str, Any]]:
    path = pc.R38 / "measurement" / "reference-trace.jsonl"
    return [r for r in (json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()) if r["item"] == item]


def struct(inp: dict[str, Any]) -> dict[str, Any]:
    decisions = {}
    for d in inp.get("decisions") or []:
        key = ",".join(sorted(str(t) for t in d.get("targets") or []))
        decisions[key] = {"treatment": d.get("treatment"), "masks": sorted(f"{m.get('scope')}:{m.get('necessity')}" for m in d.get("masks") or []), "analyses": sorted(d.get("analysis_ids") or [])}
    analyses = {}
    for a in inp.get("analyses") or []:
        analyses[str(a.get("id"))] = {"issue": a.get("issue_ko"), "conclusion": a.get("conclusion_ko"), "targets": sorted(a.get("affected_targets") or []), "authorities": sorted(f"{x.get('evidence_id')}:{x.get('use')}" for x in a.get("authorities") or [])}
    return {"decisions": decisions, "analyses": analyses, "limits": len(inp.get("limits") or [])}


def diff(a: dict[str, Any], b: dict[str, Any]) -> list[dict[str, Any]]:
    sa, sb = struct(a), struct(b)
    out = []
    for kind in ("decisions", "analyses"):
        for key in sorted(set(sa[kind]) | set(sb[kind])):
            x, y = sa[kind].get(key), sb[kind].get(key)
            if x != y:
                fields = sorted(k for k in set(x or {}) | set(y or {}) if (x or {}).get(k) != (y or {}).get(k)) if x and y else None
                out.append({"kind": kind, "key": key, "change": "added" if x is None else "removed" if y is None else "changed", "fields": fields})
    if sa["limits"] != sb["limits"]:
        out.append({"kind": "limits", "key": "count", "change": f"{sa['limits']}→{sb['limits']}", "fields": None})
    return out


def leak(case_dir: Path, gold: Any, table_items: list[dict[str, Any]], quotes: dict[str, Any]) -> dict[str, Any]:
    first = json.loads((case_dir / "analyst" / "first-model-input.json").read_text(encoding="utf-8"))
    system = first.get("system_content") or ""
    system = system if isinstance(system, str) else "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in system)
    text = "\n".join([system, json.dumps(first.get("tools") or [], ensure_ascii=False), str(first.get("human_text") or "")])
    flat = norm(text)
    ids = sorted({str(e["id"]) for e in gold.legal.get("evidence") or []} | {g for row in table_items for g in row["group"]})
    whys = [str(e.get("why") or "") for e in gold.legal.get("evidence") or [] if e.get("why")]
    found = {"ids": [i for i in ids if i in text], "whys": [w[:40] for w in whys if len(norm(w)) >= 12 and norm(w) in flat],
             "quotes": [k for row in table_items for k in row["keyChunks"] if k in quotes and norm(quotes[k]["quote"]) in flat]}  # fmt: skip
    # a why sentence on its own (the answers' explanations are several sentences)
    for w in whys:
        for sentence in re.split(r"(?<=[.다])\s", w):
            if len(norm(sentence)) >= 20 and norm(sentence) in flat:
                found["whys"].append(sentence[:40])
    return {"ok": not any(found.values()), **found}


def one(manager: Any, settings: Any, table: dict[str, Any], rec: dict[str, Any]) -> dict[str, Any]:
    case, gold, run, report, extra = mm.material(manager, settings, rec)
    state = extra["state"]
    evidence = state.get("evidence") or {}
    tl = pc.timeline(rec["case"], evidence)
    rows = (report.get("sources") or {}).get("rows") or []
    items = table["items"][rec["name"]]
    rules = gold.rules
    regs = registered(run)
    trace_lines = pc._jsonl(case.dir / "analyst" / "retrieval-trace.jsonl")
    own_pool = set()
    _, to_eid = pc.chunks()
    for t in trace_lines:
        own_pool |= {to_eid.get(c, "") for c in mm.pool_of(t)}
    refs = reference(rec["name"].split("@")[0])
    groups = []
    from privframe.service import scoring

    for g in items:
        row = next((r for r in rows if list(r.get("needed") or []) == list(g["group"])), None)
        if row is None:
            raise SystemExit(f"{rec['case']} {g['group']}: 공식 행 없음")
        if g["kind"] == "PREC":
            f1 = bool(row.get("delivered"))
            seq, read_by = delivered_at(tl, lambda i: any(scoring.delivered(x, [evidence[i]], rules) for x in g["group"]) if i in evidence else False)
        else:
            f1 = any(is_key(g, i) for i in evidence)
            seq, read_by = delivered_at(tl, lambda i: is_key(g, i))
        mine = [(i, u) for i, u in regs if is_key(g, i)]
        out: dict[str, Any] = {
            "group": g["group"], "kind": g["kind"], "issues": g["issues"],
            "official": {k: row.get(k) for k in ("delivered", "cited", "named", "cause", "collected", "indexed")},
            "F1": f1, "F1seq": seq, "F1readBy": read_by,
            "F1g": bool(g["kind"] == "GUIDE" and row.get("delivered") and not f1),
            "F2": bool(f1 and any(u == "supports" for _, u in mine)), "F2u": bool(f1 and mine),
            "registered": [f"{i}:{u}" for i, u in mine],
            "registeredOtherPage": [f"{i}:{u}" for i, u in regs if g["kind"] == "GUIDE" and i.partition("#")[0] == g.get("doc") and not is_key(g, i)],
            "deliveredKeys": sorted(i for i in evidence if is_key(g, i)) if g["kind"] != "PREC" else None,
        }  # fmt: skip
        if g["kind"] not in ("GUIDE", "PREC") and f1 != bool(row.get("delivered")):
            out["note"] = f"법령 F1({f1})과 공식 전달({row.get('delivered')})이 다름"
        cause = str(row.get("cause") or "")
        if not row.get("delivered"):
            m = pc.members(g["group"], rules)
            if row.get("collected") is False:
                out["H"] = {"stage": "H2a"}
            elif row.get("indexed") is False:
                out["H"] = {"stage": "H2b"}
            elif cause.startswith("①"):
                out["H"] = {"first": True, "H1d": bool(m & own_pool)}
            elif cause.startswith("②"):
                st = stage_of(trace_lines, m)
                ref_result = any(m & {x.get("evidence") for x in r.get("result") or []} for r in refs)
                ref_pool = any(m & {to_eid.get(c, "") for c in mm.pool_of(r)} for r in refs)
                out["H"] = {**st, "referenceDelivers": ref_result, "referencePool": ref_pool}
        groups.append(out)
    # window A
    item, variant = rec["name"].partition("@")[0], rec.get("variant")
    facts_of = vc.VARIANT_FACTS.get((item, variant)) or vc.FACT_TARGETS[item]
    decisive = {f for fs in facts_of.values() for f in fs}
    answers = mm.read(case.dir / "answers.json") or {}
    ask_calls = pc.asks(tl["entries"])
    fins = pc.finalizes(tl["entries"])
    triggers = []
    for q in answers.get("questions") or []:
        about = (set(q.get("facts") or []) | set(q.get("hidden") or [])) & decisive
        if not about or not str(q.get("answer") or "").strip():
            continue
        call = next((a for a in ask_calls if q["id"] in a["ids"]), None)
        answer_seq = call["seq"] if call else None
        targets = sorted(t for t, fs in facts_of.items() if about & set(fs))
        issues = sorted({i for t in targets for i in vc.deciding(gold, t)})
        related = [x for x in groups if set(x["issues"]) & set(issues)]
        before = [x for x in related if x["F1seq"] is not None and answer_seq is not None and x["F1seq"] < answer_seq]
        prior_rejected = [f for f in fins if f["status"] == "rejected" and answer_seq is not None and f["seq"] is not None and f["seq"] < answer_seq]
        state_q = next((s for s in state.get("questions") or [] if s.get("id") == q["id"]), {})
        after = [e for e in tl["entries"] if e["kind"] == "tool" and answer_seq is not None and e["seq"] is not None and e["seq"] > answer_seq and e["name"] in ("search_law", "get_document", "inspect_visual", "ask_user")]
        triggers.append({
            "question": q["id"], "facts": sorted(about), "answer": q.get("answer"), "answerUnknown": bool(set(q.get("hidden") or []) & about),
            "askCall": call["call"] if call else None, "answerSeq": answer_seq, "targets": targets, "issues": issues,
            "groups": [" | ".join(x["group"]) for x in related], "deliveredBefore": [" | ".join(x["group"]) for x in before],
            "needed": "apply" if len(before) == len(related) else "supplement",
            # what could show a position held before the answer (the judge decides whether it asserts one): the question's
            # stated purpose and options, and any finalize rejected before the answer
            "purpose": str(state_q.get("basis") or ""), "priorRejected": [f["call"] for f in prior_rejected],
            "toolsAfter": [f"{e['name']}:{e['call']}" for e in after],
        })  # fmt: skip
    # window B
    pairs = []
    for n, f in enumerate(fins):
        if f["status"] == "rejected" and n + 1 < len(fins):
            nxt = fins[n + 1]
            between = [e for e in tl["entries"] if e["kind"] == "tool" and f["seq"] is not None and nxt["seq"] is not None and f["seq"] < e["seq"] < nxt["seq"] and e["name"] != "finalize"]
            pairs.append({"rejected": f["call"], "next": nxt["call"], "nextStatus": nxt["status"], "reason": f["result"], "changes": diff(f["input"], nxt["input"]), "toolsBetween": [f"{e['name']}:{e['call']}" for e in between]})
    return {
        "label": rec["label"], "item": rec["name"], "variant": variant, "turn": rec.get("turn"), "case": rec["case"], "status": rec["status"],
        "groups": groups, "windowA": triggers, "windowB": pairs, "leak": leak(case.dir, gold, items, table["quotes"]),
        "unplaced": tl["unplaced"], "modelCalls": tl["modelCalls"], "finalizes": [f["status"] for f in fins],
        "thinkingChars": sum(len(e["thinking"]) for e in tl["entries"] if e["kind"] == "model"),
        "visibleChars": sum(len(e["text"]) for e in tl["entries"] if e["kind"] == "model"),
    }  # fmt: skip


def main() -> int:
    from privframe.core.infra.settings import CoreSettings
    from privframe.service.runner import RunManager

    table = pc.key_table()
    settings = CoreSettings()
    manager = RunManager(settings, recover=False)  # reads only
    out_dir = pc.R39 / "analysis" / "rules"
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        for label in LABELS:
            rows = [one(manager, settings, table, rec) for rec in pc.records(label)]
            with (out_dir / f"{label}.jsonl").open("w", encoding="utf-8") as f:
                for row in rows:
                    f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            bad_leak = [r["case"] for r in rows if not r["leak"]["ok"]]
            unplaced = [r["case"] for r in rows if r["unplaced"]]
            notes = [(r["case"], g["note"]) for r in rows for g in r["groups"] if g.get("note")]
            print(f"{label}: 실행 {len(rows)} · 유출 {len(bad_leak)} · 위치 모를 근거 {len(unplaced)} · 법령 F1≠공식 {len(notes)}")
            for x in bad_leak + unplaced + notes:
                print("   ", x)
    finally:
        manager.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
