"""Which of the answers' legal issues a run's analysis raised (scoring rules 2.2, docs/design/26). Paid for the judge:
a model of ANOTHER family than the analyst's (OpenAI) reads, per run, the analyst's results (analyses, requirements,
keeps, unresolved items) and its search queries against the answers' issues, and says per issue whether the run
answered that legal question (`raised`), aimed a query at it (`searched`) and, when raised, whether its answer agrees
with the answers' note (`judgment`, a reference column). The scorer only reads the saved verdict.

    uv run --no-sync --group models python -m privframe.harness.issuejudge dump --label single-intake --label multi
    uv run --no-sync --group models python -m privframe.harness.issuejudge judge --label single-intake --label multi --yes
    uv run --no-sync --group models python -m privframe.harness.issuejudge agree --labels <yaml>

The verdict of a run goes to its case folder (issue-judge.json); the summary of a call to
data/evalruns/<set>/analysis/issue-judge.<labels>.json. Base runs only: variants are not scored on the legal answers.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from privframe.core.infra.settings import CoreSettings
from privframe.harness.prompts import ISSUE_JUDGE_CRITERIA as CRITERIA
from privframe.harness.prompts import ISSUE_JUDGE_PROMPT as PROMPT  # §5.6
from privframe.service import goldset

FILE = "issue-judge.json"
JUDGMENTS = ("right", "wrong", "unclear")
RESEARCH_AGENT = "legal_analyst/tools"  # the research agent of the delegated structure logs under the lead's tools


def _args(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def searches(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The searches of a run in order: the analyst's and the research agent's `search_law` calls (with the issue they
    name, rules r3), and the research the lead handed over (structure delegated). Only the calls that ran: a call
    refused (its arguments did not fit the tool) or blocked by a budget looked for nothing, and read as a search it
    turned "the issue was never searched" (①) into "searched but not delivered" (②) (design 27 §27.11)."""
    ran = {str(e.get("call")): str(e.get("ok")) != "False" for e in events if e.get("kind") == "tool.result"}
    out: list[dict[str, Any]] = []
    for event in events:
        if event.get("kind") != "tool.call" or event.get("agent") not in ("legal_analyst", RESEARCH_AGENT):
            continue
        if not ran.get(str(event.get("call")), True):  # a call without a recorded result is kept (an older log)
            continue
        args = _args(event.get("args"))
        if event.get("tool") == "search_law":
            queries = args.get("queries") or ([args["query"]] if args.get("query") else [])
            queries = [queries] if isinstance(queries, str) else queries  # one string is one query: before, the judge read it a character at a time (design 27 §27.10)
            out.append({"by": "research_agent" if event.get("agent") == RESEARCH_AGENT else "analyst", "issue": str(args.get("issue") or ""), "queries": [str(q) for q in queries]})
        elif event.get("tool") == "research":
            out.append({"by": "handed_over", "issue": str(args.get("issue") or ""), "queries": [str(args.get("find") or "")]})
    return out


def material(state: dict[str, Any], events: list[dict[str, Any]]) -> dict[str, Any]:
    """What the judge reads of a run: the results as submitted and the searches."""
    return {
        # rules m1 (design 35): an analysis states its judgment in a sentence (`conclusion`), which the judge has to read; the other rules' analyses have none and their material is what it was
        "analyses": [{"id": a.get("id"), "applicability": a.get("applicability"), "targets": a.get("targets") or [], "question": a.get("question") or "", "reasoning": a.get("reasoning") or "", **({"conclusion": a["conclusion"]} if a.get("conclusion") is not None else {})} for a in state.get("analyses") or []],
        "requirements": [{"id": r.get("id"), "targets": r.get("targets") or [], "scope": r.get("scope"), "statement": r.get("statement") or ""} for r in state.get("requirements") or []],
        "keeps": [{"target": k.get("target"), "analyses": k.get("analyses") or [], "reason": k.get("reason") or ""} for k in state.get("keeps") or []],
        "unresolved": [{"item": u.get("item") or "", "assumption": u.get("assumption") or ""} for u in state.get("unresolved") or []],
        "searches": searches(events),
    }


def issues_of(gold: goldset.Gold) -> list[dict[str, Any]]:
    return [{"id": str(i["id"]), "question": str(i.get("question") or ""), "note": str(i.get("note") or "")} for i in gold.legal.get("issues") or []]


def judge_input(gold: goldset.Gold, seen: dict[str, Any]) -> str:
    """The text the judge reads (with ISSUE_JUDGE_PROMPT in front)."""
    lines = ["[정답의 쟁점]"]
    for issue in issues_of(gold):
        lines.append(f"- {issue['id']}: {issue['question']}\n  정답의 판단: {issue['note']}")
    wrong = [str(w.get("text") or "") for w in gold.legal.get("wrong_conclusion") or []]
    if wrong:
        lines += ["", "[정답이 틀렸다고 적은 결론]", *(f"- {text}" for text in wrong)]
    lines += ["", "[분석]"]
    for a in seen["analyses"]:
        concluded = f"\n  결론: {a['conclusion']}" if a.get("conclusion") is not None else ""
        label = f" [{a['applicability']}]" if a.get("applicability") is not None else ""  # rules m2b leave it empty (design 37)
        lines.append(f"- {a['id']}{label} 대상 {', '.join(a['targets']) or '없음'}\n  질문: {a['question']}{concluded}\n  이유: {a['reasoning']}")
    if seen["requirements"]:
        lines += ["", "[요건 (가림)]", *(f"- {r['id']} ({', '.join(r['targets'])} · {r['scope']}): {r['statement']}" for r in seen["requirements"])]
    if seen["keeps"]:
        lines += ["", "[유지]", *(f"- {k['target']} (기대는 분석 {', '.join(k['analyses'])}): {k['reason']}" for k in seen["keeps"])]
    if seen["unresolved"]:
        lines += ["", "[미해결]", *(f"- {u['item']} → {u['assumption']}" for u in seen["unresolved"])]
    lines += ["", "[검색 질의] (적힌 순서)"]
    for s in seen["searches"]:
        head = {"analyst": "분석가", "research_agent": "조사 에이전트", "handed_over": "조사 맡김"}[s["by"]] + (f" · 쟁점: {s['issue']}" if s["issue"] else "")
        lines.append(f"- {head}: " + " | ".join(s["queries"]))
    if not seen["searches"]:
        lines.append("- 없음")
    return "\n".join(lines)


def parse(reply: dict[str, Any], gold: goldset.Gold) -> dict[str, Any]:
    """The judge's reply in the saved form. An issue the reply leaves out is recorded as not judged (None)."""
    given = {str(i.get("id")): i for i in reply.get("issues") or [] if isinstance(i, dict)}
    out: dict[str, Any] = {}
    for issue in issues_of(gold):
        item = given.get(issue["id"])
        if item is None:
            out[issue["id"]] = None
            continue
        raised = bool(item.get("raised"))
        judgment = str(item.get("judgment") or "") if raised else None
        out[issue["id"]] = {
            "raised": raised,
            "where": [str(w) for w in item.get("where") or []],
            "searched": bool(item.get("searched")),
            "queries": [str(q) for q in item.get("queries") or []],
            "judgment": judgment if judgment in JUDGMENTS else ("invalid" if raised else None),
            "sentence": str(item.get("sentence") or "") if judgment == "wrong" else "",
            "why": str(item.get("why") or ""),
        }
    return {"issues": out, "unmatched": [str(u) for u in reply.get("unmatched") or []]}


def majority(attempts: list[dict[str, Any]]) -> dict[str, Any]:
    """One verdict from several readings: per issue the most frequent raised / searched / judgment (ties go to the
    first reading), the analyses all readings left unmatched."""
    first = attempts[0]
    out: dict[str, Any] = {}
    for issue_id in first["issues"]:
        mine = [a["issues"].get(issue_id) for a in attempts if a["issues"].get(issue_id) is not None]
        if not mine:
            out[issue_id] = None
            continue
        pick = dict(mine[0])
        for key in ("raised", "searched"):
            top = Counter(m[key] for m in mine).most_common()
            pick[key] = top[0][0] if len(top) == 1 or top[0][1] > top[1][1] else mine[0][key]
        judged = [m["judgment"] for m in mine if m["raised"] == pick["raised"]]
        pick["judgment"] = Counter(judged).most_common(1)[0][0] if judged else None
        out[issue_id] = pick
    unmatched = set(first["unmatched"])
    for a in attempts[1:]:
        unmatched &= set(a["unmatched"])
    return {"issues": out, "unmatched": sorted(unmatched)}


def _records(settings: CoreSettings, set_name: str, labels: list[str], variants: bool = False) -> list[dict[str, Any]]:
    """The base runs of the labels, or with `variants` their variant runs (design 29)."""
    folder = settings.data_dir / "evalruns" / set_name / "runs"
    out = []
    for label in labels:
        for line in (folder / f"{label}.jsonl").read_text(encoding="utf-8").splitlines():
            if line.strip():
                record = {**json.loads(line), "label": label}
                if bool(record.get("variant")) == variants:
                    out.append(record)
    return out


def _gold(set_name: str, record: dict[str, Any]) -> goldset.Gold:
    """The answers a run is judged against: a base run's own, a variant run's reviewed variant legal answers
    (variants_legal.yaml, design 29) over the variant's decisions."""
    set_dir = goldset.EVALSETS / set_name
    directory = set_dir / record["item"].partition("/")[2]
    if record.get("variant"):
        return goldset.load_with_variant_legal(directory, goldset.load_rules(set_dir), str(record["variant"]))
    return goldset.load(directory, goldset.load_rules(set_dir))


def _read(manager: Any, case_id: str) -> tuple[Any, dict[str, Any], list[dict[str, Any]]]:
    case = manager.get(case_id)
    return case, manager.state(case), list(case.events)


def dump(args: argparse.Namespace) -> int:
    """What the judge would read, run by run (free): for labelling by hand before the judge is asked."""
    from privframe.service.runner import RunManager

    settings = CoreSettings()
    manager = RunManager(settings, recover=False)
    try:
        for record in _records(settings, args.set_name, args.label, getattr(args, "variants", False)):
            gold = _gold(args.set_name, record)
            _, state, events = _read(manager, record["case"])
            print(f"\n######## {record['label']} {gold.id} {record['case']}\n")
            print(judge_input(gold, material(state, events)))
    finally:
        manager.close()
    return 0


def judge(args: argparse.Namespace) -> int:
    from privframe.harness.goldaudit import ask, usd
    from privframe.service.runner import RunManager

    settings = CoreSettings()
    variants = bool(getattr(args, "variants", False))
    name = getattr(args, "file", None) or FILE
    if variants and name == FILE:  # design 29: a variant's verdict is a new result, kept apart from the official files
        print(f"변형 실행의 판정은 별도 파일에 씁니다(--file, 예: issue-judge.29.json). {FILE}에는 쓰지 않습니다.")
        return 2
    records = [r for r in _records(settings, args.set_name, args.label, variants) if not getattr(args, "case", None) or r["case"] in args.case]
    print(f"{'변형' if variants else '기본'} 실행 {len(records)}건 ({' · '.join(args.label)}) · 판정 모델 {args.model} · 실행마다 {args.repeat}회 · 기준 {CRITERIA} · 결과 {name}")
    if not args.yes:
        print("실행하려면 --yes 를 붙여 다시 부르세요.")
        return 2
    manager = RunManager(settings, recover=False)  # reads only: a measurement may be running beside it
    if name != FILE:  # a separate verdict file is never overwritten: refused before any call
        taken = [r["case"] for r in records if (manager.get(r["case"]).dir / name).exists()]
        if taken:
            manager.close()
            print(f"{name}가 이미 있는 실행이 있습니다: {taken[:3]}{' …' if len(taken) > 3 else ''}. 덮어쓰지 않습니다.")
            return 2
    spent = {"in": 0, "out": 0}

    def one(record: dict[str, Any]) -> dict[str, Any]:
        gold = _gold(args.set_name, record)
        case, state, events = _read(manager, record["case"])
        text = judge_input(gold, material(state, events))
        attempts, errors = [], []
        for _ in range(args.repeat):
            try:
                attempts.append(parse(ask(f"{PROMPT}\n\n{text}", [], spent, args.model, raw=case.dir / f"{Path(name).stem}.raw.jsonl"), gold))
            except Exception as error:  # noqa: BLE001 - one failed reading is recorded, the others still count
                errors.append(f"{type(error).__name__}: {error}"[:200])
        if not attempts:
            return {"label": record["label"], "item": gold.id, "case": record["case"], "error": errors[0]}
        version = (yaml.safe_load((goldset.EVALSETS / args.set_name / "dataset.yaml").read_text(encoding="utf-8")) or {}).get("version")
        source = f"variants_legal.yaml (평가셋 {version} · 변형 {gold.variant['id']})" if gold.variant else "gold_legal.yaml"
        verdict = {"model": args.model, "criteria": CRITERIA, "gold": source, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **majority(attempts), "attempts": attempts if len(attempts) > 1 else [], "errors": errors}
        (case.dir / name).write_text(json.dumps(verdict, ensure_ascii=False, indent=1), encoding="utf-8")
        return {"label": record["label"], "item": gold.id, "case": record["case"], "error": None, **verdict}

    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            rows = list(pool.map(one, records))
    finally:
        manager.close()
    judged = [(r, i) for r in rows if not r.get("error") for i in r["issues"].values() if i]
    total = {"runs": len(rows), "errors": sum(1 for r in rows if r.get("error")), "issues": len(judged), "raised": sum(1 for _, i in judged if i["raised"]),
             "searched": sum(1 for _, i in judged if i["searched"]), "judgment": dict(Counter(i["judgment"] for _, i in judged if i["raised"])), "usd": usd(spent)}  # fmt: skip
    # a re-judging of the base runs into another file (design 38 V3) must not replace the summary of the first
    suffix = "." + Path(name).stem.removeprefix("issue-judge.") + "-variants" if variants else ("" if name == FILE else "." + Path(name).stem.removeprefix("issue-judge."))
    out = settings.data_dir / "evalruns" / args.set_name / "analysis" / f"issue-judge.{'+'.join(args.label)}{suffix}.json"
    out.parent.mkdir(parents=True, exist_ok=True)  # the first analysis of a set
    out.write_text(json.dumps({"model": args.model, "criteria": CRITERIA, "repeat": args.repeat, "summary": total, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"실행 {total['runs']} (실패 {total['errors']}) · 쟁점 {total['issues']} 중 제기 {total['raised']} · 검색 {total['searched']} · 판단 {total['judgment']} · 비용 ${total['usd']:.2f} → {out}")
    return 0


def agreement(labels: dict[str, Any], verdicts: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The judge against hand labels: `raised` over every (run, issue) pair; `searched` likewise; `judgment` over the
    pairs both call raised. Disagreements are listed."""
    rows = []
    for case_id, labelled in labels.items():
        verdict = verdicts.get(case_id)
        for issue_id, mine in labelled.items():
            if issue_id == "item":
                continue
            theirs = ((verdict or {}).get("issues") or {}).get(issue_id)
            rows.append({"case": case_id, "item": labelled.get("item"), "issue": issue_id, "label": mine, "judge": theirs})
    present = [r for r in rows if r["judge"] is not None]

    def same(key: str, pool: list[dict[str, Any]]) -> dict[str, Any]:
        off = [f"{r['item']} {r['case'][-4:]} {r['issue']}: 표 {r['label'].get(key)} · 판정 {r['judge'].get(key)}" for r in pool if r["label"].get(key) != r["judge"].get(key)]
        return {"pairs": len(pool), "agree": len(pool) - len(off), "off": off}

    both_raised = [r for r in present if r["label"].get("raised") and r["judge"].get("raised")]
    return {"pairs": len(rows), "judged": len(present), "raised": same("raised", present), "searched": same("searched", present), "judgment": same("judgment", both_raised)}


def agree(args: argparse.Namespace) -> int:
    settings = CoreSettings()
    data = yaml.safe_load(Path(args.labels).read_text(encoding="utf-8"))
    if data.get("criteria") != CRITERIA:
        print(f"표의 기준({data.get('criteria')})이 판정의 기준({CRITERIA})과 다릅니다.")
        return 2
    labels = data["runs"]
    verdicts = {}
    for case_id in labels:
        path = settings.data_dir / "cases" / case_id / FILE
        verdicts[case_id] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    result = agreement(labels, verdicts)
    out = Path(args.labels).with_name(Path(args.labels).stem + ".agreement.json")
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    for key in ("raised", "searched", "judgment"):
        part = result[key]
        print(f"{key}: {part['agree']} / {part['pairs']} 일치")
        for line in part["off"]:
            print(f"    {line}")
    print(f"→ {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="쟁점 판정 (채점 규칙 2.2)")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, function in (("dump", dump), ("judge", judge)):
        sub = commands.add_parser(name)
        sub.add_argument("--set", dest="set_name", default="privframe-rag-v1", help="평가셋")
        sub.add_argument("--label", action="append", required=True, help="조건의 이름 (runs/<이름>.jsonl, 여러 번 쓸 수 있다)")
        sub.add_argument("--variants", action="store_true", help="변형 실행을 검수한 변형 법률 정답(variants_legal.yaml)으로 (설계 29)")
        if name == "judge":
            sub.add_argument("--file", help=f"케이스 폴더에 쓸 판정 파일 (기본 {FILE}. --variants 면 다른 이름이 있어야 하고, 이미 있으면 멈춘다)")
            sub.add_argument("--case", action="append", help="이 케이스만 (여러 번 쓸 수 있다. 판정 흔들림 재기 등)")
            sub.add_argument("--model", default="gpt-5.4", help="판정 모델 (분석가와 다른 계열)")
            sub.add_argument("--repeat", type=int, default=1, help="실행마다 판정하는 횟수 (여러 번이면 다수결)")
            sub.add_argument("--yes", action="store_true", help="모델을 부른다")
        sub.set_defaults(run=function)
    checker = commands.add_parser("agree")
    checker.add_argument("--labels", required=True, help="손으로 붙인 표 (yaml: criteria, runs: {사건 ID: {item, 쟁점 ID: {raised, searched, judgment}}})")
    checker.set_defaults(run=agree)
    args = parser.parse_args(argv)
    return int(args.run(args))


if __name__ == "__main__":
    sys.exit(main())
