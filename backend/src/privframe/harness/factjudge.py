"""Whether the analyst got the facts it needed, how its questions were built, and whether what it did not get is
explained (design 37 §4, diagnostics 2 · 3 · 4). Paid for the judge: a model of ANOTHER family than the analyst's
(OpenAI) reads, per run, the situation card's facts, the facts the answers say must be asked (`required_facts`, a
person's fact once per person it settles), the questions with their rows and answers, and the accepted submission.

    uv run --no-sync --group models python -m privframe.harness.factjudge dump --label single-m1
    uv run --no-sync --group models python -m privframe.harness.factjudge judge --label single-m1 --label single-m1-intake --yes

Base and variant runs alike (a variant changes or hides one fact of the card). The verdict of a run goes to its
case folder (fact-judge.json); the summary of a call to data/evalruns/<set>/analysis/fact-judge.<labels>.json.
Nothing here is part of the scoring rules."""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from privframe.core.infra.settings import CoreSettings
from privframe.harness.prompts import FACT_JUDGE_CRITERIA as CRITERIA
from privframe.harness.prompts import FACT_JUDGE_PROMPT as PROMPT  # §5.7
from privframe.service import goldset

FILE = "fact-judge.json"
STATUSES = ("secured", "unknown_ok", "question_fault", "wrong", "not_asked")
ERRORS = ("group_target", "group_options", "pick_targets", "two_facts")
LEVELS = ("effect", "mentioned", "absent")
SUBMISSIONS = ("analyst", "m1-submissions.json")  # every accepted submission of rules m1 · m2a · m2b, the last one counts


def needed(gold: goldset.Gold) -> list[tuple[str, str]]:
    """(fact, card person) for every required fact: a person's fact once per person it settles, any other fact
    once for the case (person "")."""
    kinds, pairs = gold.person_facts()
    out = list(pairs)
    out += [(str(f["fact"]), "") for f in gold.required_facts() if str(f["fact"]) not in kinds]
    return out


def units(questions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The questions as the analyst wrote them: the rows of one question (one per target, `group`) together, in
    the order asked. The people check's cards are left out (the analyst did not write them)."""
    out: dict[str, dict[str, Any]] = {}
    for q in questions:
        if str(q.get("group") or "").startswith("intake"):
            continue
        key = str(q.get("group") or q["id"])
        unit = out.setdefault(key, {"unit": f"U{len(out) + 1}", "prompt": q.get("prompt") or "", "options": q.get("options") or [], "rows": []})
        unit["rows"].append(q)
    return list(out.values())


def _answer(q: dict[str, Any]) -> str:
    if q.get("status") == "removed":
        return f"전달되지 않음({q.get('removedReason') or ''})"
    if q.get("status") == "deferred":
        return "나중에"
    if q.get("status") != "answered":
        return "답 없음"
    if q.get("answer") == "unknown":
        return "모름"
    if q.get("answer") == "other":
        return f'기타: "{q.get("answerText") or ""}"'
    return next((f"{o['label']}" for o in q.get("options") or [] if o["value"] == q.get("answer")), str(q.get("answer")))


def seen_targets(events: list[dict[str, Any]]) -> str:
    """The [대상 정보] block of the first message: the targets as the analyst saw them (their looks)."""
    first = next((str(e.get("text") or "") for e in events if e.get("kind") == "message" and e.get("role") == "user"), "")
    start = first.find("[대상 정보]")
    if start < 0:
        return "(없음)"
    end = first.find("\n[", start + 1)
    return first[start : end if end > 0 else None].strip()


def pairs(gold: goldset.Gold, state: dict[str, Any], answers: dict[str, Any]) -> list[dict[str, Any]]:
    """Every (fact, person) the answers say must be asked, with the rows the card responder took to be about that
    fact and that point at the person (or at nobody: a row without targets speaks for everyone), and what the code
    can settle without reading: a fact the variant hides was asked or not (unknown_ok · not_asked); a fact no row
    is about and no undelivered question could be about was not asked (facts-v3)."""
    hidden = set((gold.variant or {}).get("hide") or [])
    person_of = answers.get("targets") or {}  # system target → card person
    by_id = {q["id"]: q for q in state.get("questions") or []}
    rows = answers.get("questions") or []
    undelivered = [q for q in state.get("questions") or [] if q.get("status") == "removed" and not str(q.get("group") or "").startswith("intake")]
    out = []
    for number, (fact, person) in enumerate(needed(gold), start=1):
        mine = []
        for row in rows:
            if fact not in {*(row.get("facts") or []), *(row.get("cardFacts") or []), *(row.get("hidden") or [])}:
                continue
            named = [person_of.get(t) for t in (by_id.get(row["id"]) or {}).get("targets") or []]
            if person and named and person not in named:
                continue
            mine.append(row["id"])
        fixed = None
        if fact in hidden:
            fixed = "unknown_ok" if mine else "not_asked"
        elif not mine and not undelivered:
            fixed = "not_asked"
        choices = ("secured", "question_fault", "wrong") if mine else ("not_asked", "question_fault")
        out.append({"id": f"K{number}", "fact": fact, "person": person, "rows": mine, "hidden": fact in hidden, "fixed": fixed, "choices": choices})
    return out


def judge_input(gold: goldset.Gold, state: dict[str, Any], events: list[dict[str, Any]], answers: dict[str, Any], submission: dict[str, Any] | None) -> str:
    facts = ((gold.card.get("system_input") or {}).get("facts") or {})
    hidden = set((gold.variant or {}).get("hide") or [])
    pairing = {person: target for target, person in (answers.get("targets") or {}).items()}
    by_id = {q["id"]: q for q in state.get("questions") or []}
    lines = ["[상황 카드] (정답이다. 사용자가 한 말이 아니다)", *(f"- {name}: {text}" for name, text in facts.items() if name not in hidden)]
    lines += [f"- {name}: (사용자가 모르는 사실) {(gold.variant or {}).get('unknownNote') or ''}" for name in sorted(hidden)]
    lines += ["", "[인물] (카드의 인물 ID = 시스템 대상 ID: 카드의 설명)"]
    for p in gold.card.get("persons") or []:
        rest = {k: v for k, v in p.items() if k not in ("id", "appear_sec", "desc")}
        lines.append(f"- {p['id']} = {pairing.get(str(p['id']), '짝 없음')}: {p.get('desc') or ''} · {json.dumps(rest, ensure_ascii=False)}")
    lines += ["", "[분석가가 본 대상 정보]", seen_targets(events)]
    lines += ["", "[질문] (분석가가 쓴 질문 단위. 대상을 지정한 질문은 대상마다 줄이 있다)"]
    asked = units(state.get("questions") or [])
    for u in asked:
        options = " / ".join(f"{o['value']}({o['label']})" for o in u["options"])
        lines.append(f"- {u['unit']}: \"{u['prompt']}\" · 선택지: {options}")
        for q in u["rows"]:
            lines.append(f"    {q['id']} · {q.get('factKey')} · {', '.join(q.get('targets') or []) or '대상 지정 없음'} → {_answer(q)}")
    if not asked:
        lines.append("- 없음")
    lines += ["", "[판정할 쌍] (정답의 필수 사실. 사람마다 정해지는 사실은 인물마다 한 줄)"]
    for pair in pairs(gold, state, answers):
        who = f"{pair['person']} (= {pairing.get(pair['person'], '짝 없음')})" if pair["person"] else "사안 전체"
        lines.append(f"- {pair['id']}: {pair['fact']} · {who}" + (" · 사용자가 모르는 사실" if pair["hidden"] else ""))
        for row_id in pair["rows"]:
            q = by_id.get(row_id) or {}
            lines.append(f"    붙은 줄 {row_id} · {', '.join(q.get('targets') or []) or '대상 지정 없음'} · \"{q.get('prompt') or ''}\" → {_answer(q)}")
        if not pair["rows"]:
            lines.append("    붙은 줄 없음 (전달되지 않은 질문이 이 사실을 물었는지는 [질문]에서 봅니다)")
        lines.append(f"    이미 정해짐: {pair['fixed']}" if pair["fixed"] else f"    고를 수 있는 것: {' · '.join(pair['choices'])}")
    lines += ["", "[제출]"]
    if not submission:
        lines.append("- 없음")
    else:
        for a in submission.get("analyses") or []:
            lines.append(f"- 분석 {a.get('id')}: {a.get('issue_ko')}\n  결론: {a.get('conclusion_ko')}\n  이유: {a.get('grounds_ko')}\n  고려한 질문: {', '.join(a.get('question_ids') or []) or '없음'}")
        for d in submission.get("decisions") or []:
            masks = ", ".join(f"{m.get('scope')}({m.get('necessity')})" for m in d.get("masks") or []) or "없음"
            lines.append(f"- 처리 판단 {', '.join(d.get('targets') or [])}: {d.get('treatment')} · 모자이크 {masks}\n  이유: {d.get('reason_ko')}")
        for number, limit in enumerate(submission.get("limits") or [], start=1):
            lines.append(f"- 한계 limits:{number} ({limit.get('kind')}, 대상 {', '.join(limit.get('about_targets') or []) or '없음'}): {limit.get('statement_ko')} / 이유: {limit.get('why_ko')}")
    return "\n".join(lines)


def parse(reply: dict[str, Any], gold: goldset.Gold, state: dict[str, Any], answers: dict[str, Any], unit_ids: list[str]) -> dict[str, Any]:
    """The judge's reply in the saved form. What the code settled stays as the code settled it; a status outside
    the pair's choices, or a line the reply leaves out, is recorded as not judged (None)."""
    given = {str(x.get("id")): x for x in reply.get("pairs") or [] if isinstance(x, dict)}
    facts, explanations = [], []
    for pair in pairs(gold, state, answers):
        item = given.get(pair["id"]) or {}
        status = pair["fixed"] or (str(item.get("status") or "") if str(item.get("status") or "") in pair["choices"] else None)
        level = str(item.get("explanation") or "")
        facts.append({"fact": pair["fact"], "person": pair["person"], "status": status, "byCode": pair["fixed"] is not None, "questions": pair["rows"], "why": str(item.get("why") or "")})
        if status != "secured":
            explanations.append({"fact": pair["fact"], "person": pair["person"], "level": level if level in LEVELS else None, "where": [str(w) for w in item.get("where") or []], "why": str(item.get("why") or "")})
    got = {str(q.get("unit")): q for q in reply.get("questions") or [] if isinstance(q, dict)}
    questions = [{"unit": u, "errors": [e for e in (got.get(u) or {}).get("errors") or [] if e in ERRORS] if u in got else None, "why": str((got.get(u) or {}).get("why") or "")} for u in unit_ids]
    return {"facts": facts, "questions": questions, "explanations": explanations}


def missing(verdict: dict[str, Any]) -> int:
    """How many lines and units a parsed reply left unjudged."""
    return sum(1 for f in verdict["facts"] if f["status"] is None) + sum(1 for q in verdict["questions"] if q["errors"] is None) + sum(1 for x in verdict["explanations"] if x["level"] is None)


def _records(settings: CoreSettings, set_name: str, labels: list[str]) -> list[dict[str, Any]]:
    folder = settings.data_dir / "evalruns" / set_name / "runs"
    return [{**json.loads(line), "label": label} for label in labels for line in (folder / f"{label}.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]


def _gold(set_name: str, record: dict[str, Any]) -> goldset.Gold:
    set_dir = goldset.EVALSETS / set_name
    return goldset.load(set_dir / record["item"].partition("/")[2], goldset.load_rules(set_dir), record.get("variant") or None)


def _material(manager: Any, set_name: str, record: dict[str, Any]) -> tuple[Any, goldset.Gold, str, list[str], dict[str, Any], dict[str, Any]]:
    case = manager.get(record["case"])
    state, events = manager.state(case), list(case.events)
    answers = json.loads((case.dir / "answers.json").read_text(encoding="utf-8")) if (case.dir / "answers.json").exists() else {}
    kept = case.dir.joinpath(*SUBMISSIONS)
    submission = (json.loads(kept.read_text(encoding="utf-8")) or [None])[-1] if kept.exists() else None
    gold = _gold(set_name, record)
    return case, gold, judge_input(gold, state, events, answers, submission), [u["unit"] for u in units(state.get("questions") or [])], state, answers


def dump(args: argparse.Namespace) -> int:
    """What the judge would read, run by run (free)."""
    from privframe.service.runner import RunManager

    settings = CoreSettings()
    manager = RunManager(settings, recover=False)
    try:
        for record in _records(settings, args.set_name, args.label):
            if args.case and record["case"] not in args.case:
                continue
            _, gold, text, *_ = _material(manager, args.set_name, record)
            print(f"\n######## {record['label']} {gold.id}{'@' + record['variant'] if record.get('variant') else ''} #{record.get('turn')} {record['case']}\n")
            print(text)
    finally:
        manager.close()
    return 0


def judge(args: argparse.Namespace) -> int:
    from privframe.harness.goldaudit import ask, usd
    from privframe.service.runner import RunManager

    settings = CoreSettings()
    records = [r for r in _records(settings, args.set_name, args.label) if not args.case or r["case"] in args.case]
    print(f"실행 {len(records)}건 ({' · '.join(args.label)}) · 판정 모델 {args.model} · 기준 {CRITERIA} · 결과 {args.file}")
    if not args.yes:
        print("실행하려면 --yes 를 붙여 다시 부르세요.")
        return 2
    manager = RunManager(settings, recover=False)  # reads only: a measurement may be running beside it
    spent = {"in": 0, "out": 0}

    def one(record: dict[str, Any]) -> dict[str, Any]:
        case, gold, text, unit_ids, state, answers = _material(manager, args.set_name, record)
        base = {"label": record["label"], "item": gold.id, "variant": record.get("variant"), "turn": record.get("turn"), "case": record["case"]}
        verdict, tries = None, 0
        while tries < 3:  # a reply that leaves a line or a unit out is asked again; the most complete one is kept
            tries += 1
            try:
                got = parse(ask(f"{PROMPT}\n\n{text}", [], spent, args.model, max_tokens=8000, raw=case.dir / f"{Path(args.file).stem}.raw.jsonl"), gold, state, answers, unit_ids)
            except Exception as error:  # noqa: BLE001 - one failed reading is recorded and the others still count
                if verdict is None and tries == 3:
                    return {**base, "error": f"{type(error).__name__}: {error}"[:200]}
                continue
            if verdict is None or missing(got) < missing(verdict):
                verdict = got
            if not missing(verdict):
                break
        saved = {"model": args.model, "criteria": CRITERIA, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "tries": tries, **verdict}
        (case.dir / args.file).write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
        return {**base, "error": None, "tries": tries, **verdict}

    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            rows = list(pool.map(one, records))
    finally:
        manager.close()
    done = [r for r in rows if not r.get("error")]
    total = {
        "runs": len(rows), "errors": sum(1 for r in rows if r.get("error")),
        "facts": dict(Counter(f["status"] for r in done for f in r["facts"])),
        "questions": sum(len(r["questions"]) for r in done), "withError": sum(1 for r in done for q in r["questions"] if q["errors"]),
        "errors_by_kind": dict(Counter(e for r in done for q in r["questions"] for e in q["errors"] or [])),
        "explanations": dict(Counter(x["level"] for r in done for x in r["explanations"])), "usd": usd(spent),
    }  # fmt: skip
    out = settings.data_dir / "evalruns" / args.set_name / "analysis" / f"fact-judge.{'+'.join(args.label)}{'.' + args.tag if args.tag else ''}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"model": args.model, "criteria": CRITERIA, "summary": total, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"실행 {total['runs']} (실패 {total['errors']}) · 사실 {total['facts']} · 질문 {total['questions']} 중 오류 {total['withError']} {total['errors_by_kind']} · 설명 {total['explanations']} · 비용 ${total['usd']:.2f} → {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="사실 판정 (설계 37의 진단 지표 2 · 3 · 4)")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, function in (("dump", dump), ("judge", judge)):
        sub = commands.add_parser(name)
        sub.add_argument("--set", dest="set_name", default="privframe-rag-v1", help="평가셋")
        sub.add_argument("--label", action="append", required=True, help="조건의 이름 (runs/<이름>.jsonl, 여러 번 쓸 수 있다)")
        sub.add_argument("--case", action="append", help="이 케이스만 (여러 번 쓸 수 있다)")
        if name == "judge":
            sub.add_argument("--file", default=FILE, help=f"케이스 폴더에 쓸 판정 파일 (기본 {FILE})")
            sub.add_argument("--tag", default="", help="요약 파일 이름에 붙일 말 (검증 회차 등)")
            sub.add_argument("--model", default="gpt-5.4", help="판정 모델 (분석가와 다른 계열)")
            sub.add_argument("--yes", action="store_true", help="모델을 부른다")
        sub.set_defaults(run=function)
    args = parser.parse_args(argv)
    return int(args.run(args))


if __name__ == "__main__":
    sys.exit(main())
