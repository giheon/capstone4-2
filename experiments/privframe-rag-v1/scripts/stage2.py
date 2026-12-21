"""Stage 2 read-out: what the single-agent runs did (reads records and case folders only)."""
from __future__ import annotations

import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from paths import CASES, REPO, RUNS  # noqa: E402

ROOT = REPO  # stage2b reads it
SHORT = {"search_law": "검색", "get_document": "열람", "ask_user": "질문", "finalize": "제출", "checklist": "점검표", "inspect_visual": "영상확인", "research": "조사"}
RESEARCH_AGENT = "legal_analyst/tools"  # the research agent of the delegated structure (multi) logs under the lead's tools


def load(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def events(case: str) -> list[dict]:
    path = CASES / case / "events.jsonl"
    return [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()] if path.exists() else []


def one(record: dict) -> dict:
    case = record["case"]
    ev = events(case)
    calls = [e for e in ev if e["kind"] == "tool.call" and e.get("agent") == "legal_analyst"]
    inner = [e for e in ev if e["kind"] == "tool.call" and e.get("agent") == RESEARCH_AGENT]
    order = [SHORT.get(c["tool"], c["tool"]) for c in calls]
    queries = []
    for c in [*calls, *inner]:
        if c["tool"] == "search_law":
            try:
                a = json.loads(c["args"])
                q = a.get("queries") or [a.get("query")]
                queries += [q] if isinstance(q, str) else q  # one string is one query: `+=` added it a character at a time (design 27 §27.11)
            except Exception:
                queries.append(str(c["args"])[:80])
    validators = [e for e in ev if e["kind"] == "validator" and str(e.get("node", "")).startswith("legal_analyst")]
    returned = [i for e in validators if not e.get("ok") for i in e.get("issues") or [] if not str(i).startswith("알림")]
    noticed = [i for e in validators for i in e.get("issues") or [] if str(i).startswith("알림")]
    score = load(CASES / case / "score.json")
    answers = load(CASES / case / "answers.json")
    report = load(CASES / case / "report.json")
    cost = defaultdict(float)
    for e in ev:
        if e["kind"] == "llm":
            cost[e.get("agent") or e.get("node")] += e.get("costUsd") or 0
    targets = score.get("targets") or {}
    summary = targets.get("summary") or {}
    sources = (score.get("sources") or {}).get("all") or {}
    facts = score.get("facts") or {}
    rows = []
    for side in ("mask", "keep"):
        for kind, table in (targets.get(side) or {}).items():
            for row in [*(table.get("rows") or []), *(table.get("thin") or [])]:
                rows.append({"side": side, "kind": kind, **{k: row.get(k) for k in ("target", "boxes", "lost", "rate", "cause", "found", "pipe")}})
    first_q = next((i for i, o in enumerate(order) if o == "질문"), None)
    first_s = next((i for i, o in enumerate(order) if o in ("검색", "열람")), None)
    use = score.get("authorityUse") or {}
    return {
        "case": case, "item": record["item"].split("/")[-1], "variant": record.get("variant"), "name": record["item"].split("/")[-1] + (f"@{record['variant']}" if record.get("variant") else ""),
        "status": record["status"], "error": record.get("error"), "cost": record["costUsd"], "elapsed": report.get("elapsedSec"),
        "order": order, "queries": queries, "searches": len(queries), "opens": order.count("열람") + sum(1 for c in inner if c["tool"] == "get_document"), "researchCalls": order.count("조사"), "looks": order.count("영상확인"), "rounds": order.count("질문"), "submits": order.count("제출"),
        "asked_before_search": first_q is not None and (first_s is None or first_q < first_s), "returned": returned, "noticed": noticed,
        "exposed": summary.get("exposed"), "maskTargets": summary.get("maskTargets"), "overdone": summary.get("overdone"), "keepTargets": summary.get("keepTargets"),
        "exposure": summary.get("exposure"), "over": summary.get("over"), "overRange": summary.get("overRange"), "overRanged": summary.get("overRanged"),
        "maskJudged": summary.get("maskJudged"), "keepJudged": summary.get("keepJudged"), "causes": {k: v for k, v in (summary.get("causes") or {}).items() if v}, "keepCauses": {k: v for k, v in (summary.get("keepCauses") or {}).items() if v},
        "needed": sources.get("needed"), "delivered": sources.get("delivered"), "citedNeeded": sources.get("cited"),
        "sourceRows": (score.get("sources") or {}).get("rows") or [],
        "questions": facts.get("questions"), "factsNeeded": facts.get("needed"), "factsAsked": facts.get("asked"), "onPoint": facts.get("onPoint"), "counted": facts.get("counted"), "setAside": facts.get("setAside"), "offPoint": facts.get("offPoint"),
        "answers": [(q.get("id"), q.get("prompt"), q.get("answer"), q.get("cardFacts"), "카드에 없음" if q.get("offCard") else "") for q in answers.get("questions") or []],
        "consistency": score.get("consistency"), "reflection": score.get("reflection"), "use": use,
        # rules 2.1: the facts by kind (a person's identity or consent, counted per fact-person pair whoever asked;
        # the others, asked by the analyst), and how many questions the people check asked
        "otherFacts": facts.get("other"), "personFacts": facts.get("person"), "checkQuestions": facts.get("checkQuestions") or 0,
        "rows": rows, "costBy": dict(cost), "lines": record.get("lines") or {}, "mapping": answers.get("targets") or {},
    }


def right(r: dict) -> bool | None:
    """Every judged target ended as the answers say (nothing to cover left shown, nothing to keep covered)."""
    if r["exposed"] is None and r["overdone"] is None:
        return None
    return not (r["exposed"] or 0) and not (r["overdone"] or 0)


def pct(v):
    return "–" if v is None else f"{v * 100:.0f}%"


def main() -> None:
    labels = sys.argv[1:] or ["single"]
    data = {}
    for label in labels:
        path = RUNS / f"{label}.jsonl"
        if path.exists():
            data[label] = [one(json.loads(line)) for line in path.open(encoding="utf-8") if line.strip()]
    for label, runs in data.items():
        print(f"\n===== {label}: 실행 {len(runs)} · 비용 ${sum(r['cost'] for r in runs):.2f} · 끝까지 {sum(r['status'] == 'COMPLETED' for r in runs)} · 결과가 모두 맞은 실행 {sum(1 for r in runs if right(r))}/{len(runs)}")
        by = defaultdict(list)
        for r in runs:
            by[r["name"]].append(r)
        for name, rs in by.items():
            print(f"\n-- {name} ({len(rs)}회) 결과가 맞은 실행 {sum(1 for r in rs if right(r))}/{len(rs)} · 비용 평균 ${statistics.mean(r['cost'] for r in rs):.3f} (분석가 ${statistics.mean(r['costBy'].get('legal_analyst', 0) for r in rs):.3f}) · 시간 {[r['elapsed'] for r in rs]}")
            for r in rs:
                print(f"   [{r['case'][-4:]}] {r['status']}{' · ' + str(r['error'])[:120] if r['error'] else ''} · 순서 {' → '.join(r['order'])}")
                print(f"      노출 {r['exposed']}/{r['maskTargets']} ({pct(r['exposure'])}) · 과잉 {r['overdone']}/{r['keepTargets']} ({pct(r['over'])}) · 범위초과 {pct(r['overRange'])} {r['overRanged'] or ''} · 가림판단 {pct(r['maskJudged'])} · 유지판단 {pct(r['keepJudged'])} · 원인 {r['causes'] or '-'} {r['keepCauses'] or ''}")
                if r["needed"]:
                    print(f"      필수근거 {r['needed']} 중 전달 {r['delivered']} · 인용 {r['citedNeeded']} · " + " / ".join(f"{'+'.join(row.get('needed'))}:{'인용' if row.get('cited') else row.get('stopped')}" for row in r["sourceRows"]))
                print(f"      질의 {r['searches']} · 열람 {r['opens']} · 영상확인 {r['looks']} · 질문묶음 {r['rounds']} · 질문 {r['questions']} · 적중 {r['onPoint']}/{r['counted']} (세지 않음 {r['setAside']}) · 필수사실 {r['factsAsked']}/{r['factsNeeded']} · 검색 전 질문 {r['asked_before_search']}")
                for a in r["answers"]:
                    print(f"        {a[0]} {str(a[1])[:110]} → {a[2]} {a[3]} {a[4]}")
                c = r["consistency"]
                if c:
                    print(f"      일치 {c['matched']}/{c['total']} · 다른 곳 {[(x['question'], x['target'], x['expected'], x['actual']) for x in c['rows'] if not x['match']]}")
                m = r["reflection"]
                if m:
                    print(f"      사실반영 {pct(m['rate'])} · 바뀜 {m['changed']} · 그대로 {m['unchanged']} · {[(x['target'], x['side'], x['answer'], x['right'], x['why']) for x in m['rows']]}")
                u = r["use"]
                if u:
                    print(f"      판결·결정 인용 {u.get('used')} · 오류 {u.get('errors')} · 함정 {[(t['id'], t['delivered'], t['misusedIn']) for t in u.get('traps') or []]} · {[(x['id'], x['use'], x['problems']) for x in u.get('rows') or []]}")
                if r["returned"]:
                    print(f"      되돌림 {len(r['returned'])}: {[str(x)[:110] for x in r['returned'][:4]]}")
                if r["noticed"]:
                    print(f"      알림 {len(r['noticed'])}: {[str(x)[:90] for x in r['noticed'][:3]]}")
                print(f"      질의 {r['queries']}")
                for row in r["rows"]:
                    if row["lost"]:
                        print(f"        틀림 {row}")
    out = ROOT / "data/evalruns/privframe-rag-v1/stage2-summary.json"
    out.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n저장: {out}")


if __name__ == "__main__":
    main()
