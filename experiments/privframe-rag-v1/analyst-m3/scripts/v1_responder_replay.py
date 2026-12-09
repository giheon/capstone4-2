"""Design 38 V1: the card responder's fixes (B1 target ids, B2 hidden facts) replayed on the question rounds of design 37.

For every run of the three labels of design 37 (single-m1-rerun, single-m2a, single-m2b: 72 runs), each round of
questions the analyst delivered is answered again, as it was asked (same questions, same target mapping):
  (a) by the responder as committed before design 38 (git HEAD), once more: how much it varies on its own;
  (b) by the fixed responder.
Both use the same model (claude_chooser, PRIVFRAME_RESPONDER, Haiku 5.5). Paid: one call per round and side.

Pass rule, fixed before the replay (plan §3, §6.2 V1):
  1. (b) answers no per-target question as another card person (the design 37 keyword reading, m2_responder_check.py)
     and answers no hidden fact (H1, a consent question about a person whose consent the user does not know).
  2. On the lines the fixes cannot touch (runs that hide nothing, questions with no system target id anywhere), the
     share of answers that differ from the original answer is at most 5 %p above that share for (a).
Writes 38-records/setup/v1-responder-replay.json and the answers of both sides under data/.../analysis/m3-v1-replay/.

Usage (repository root): uv run --no-sync python experiments/privframe-rag-v1/analyst-m3/scripts/v1_responder_replay.py [--yes]
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
from m2_responder_check import HIDDEN, WORDS  # noqa: E402
from paths import CASES, OUT, REPO, RUNS  # noqa: E402

LABELS = ["single-m1-rerun", "single-m2a", "single-m2b"]
RECORDS = HERE.parent / "38-records" / "setup"
ID = re.compile(r"(?<![\w-])(?:person|plate|text)-\d+(?![\w-])", re.ASCII)
SLACK = 0.05


def old_responder() -> Any:
    """The responder module as committed before design 38 (git HEAD)."""
    source = subprocess.run(["git", "show", "HEAD:backend/src/privframe/service/responder.py"], cwd=REPO, check=True, capture_output=True, text=True).stdout
    spec = importlib.util.spec_from_loader("responder_head", loader=None)
    module = importlib.util.module_from_spec(spec)
    sys.modules["responder_head"] = module  # pydantic resolves the reply models' annotations through it
    exec(compile(source, "responder_head.py", "exec"), module.__dict__)
    return module


def rounds(directory: Path) -> list[list[str]]:
    """The question ids of each round, from the answers the run recorded ("Q1=… · Q2=…")."""
    out = []
    for line in (directory / "events.jsonl").read_text(encoding="utf-8").splitlines():
        event = json.loads(line)
        if event.get("kind") == "resume" and re.match(r"^Q\d+=", str(event.get("summary") or "")):
            out.append([part.split("=", 1)[0].strip() for part in str(event["summary"]).replace(" (자동 응답)", "").split(" · ")])
    return out


def verdict(item: str, variant: str | None, mapping: dict[str, str], question: dict[str, Any], row: dict[str, Any]) -> tuple[str | None, bool]:
    """(the design 37 reading of who the reason talks about, whether a hidden fact was answered) for one line."""
    if item not in WORDS:
        return None, False
    people = [t for t in question.get("targets") or [] if t.startswith("person")]
    if len(people) != 1:
        return None, False
    want = mapping.get(people[0])
    text = f"{row.get('reason') or ''} {row.get('text') or ''}"
    named = {p for p, words in WORDS[item].items() if any(w in text for w in words)}
    kind = "noMention" if not named else "right" if named == {want} else "mixed" if want in named else "wrongPerson"
    hidden = variant == "H1" and want in HIDDEN[item] and "consent" in str(question.get("factKey") or "") and row["answer"] != "unknown"
    return kind, hidden


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--parallel", type=int, default=6)
    args = parser.parse_args()
    from privframe.core.infra.settings import CoreSettings
    from privframe.service import goldset, responder

    old = old_responder()
    settings = CoreSettings()
    runs = [json.loads(line) for label in LABELS for line in (RUNS / f"{label}.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    work = []
    for record in runs:
        directory = CASES / record["case"]
        if not (directory / "answers.json").exists():
            continue
        detail = json.loads((directory / "case.json").read_text(encoding="utf-8"))["detail"]
        by_id = {q["id"]: q for q in detail["questions"]}
        work.append((record, [[by_id[i] for i in ids if i in by_id] for ids in rounds(directory)]))
    print(f"실행 {len(work)} · 질문 묶음 {sum(len(w[1]) for w in work)} · 줄 {sum(len(r) for w in work for r in w[1])} · 묶음마다 응답기 호출 (기존 · 수정) 2회 (유료, Haiku)")
    if not args.yes:
        print("실행하려면 --yes")
        return 2
    out_root = OUT / "m3-v1-replay"
    def answer(job: tuple[dict[str, Any], list[list[dict[str, Any]]]]) -> dict[str, Any]:
        record, asked_rounds = job  # the rounds of one run in order: they add to one answers.json
        directory = CASES / record["case"]
        item = record["item"].split("/", 1)[1]
        gold = goldset.load(REPO / "evalsets" / "privframe-rag-v1" / item, variant=record.get("variant") or None)
        mapping = json.loads((directory / "answers.json").read_text(encoding="utf-8")).get("targets") or {}
        result = {"case": record["case"], "label": record["label"], "item": item, "variant": record.get("variant"), "rounds": len(asked_rounds), "mapping": mapping}
        for side, module in (("old", old), ("new", responder)):
            folder = out_root / side / record["case"]
            if folder.exists():
                shutil.rmtree(folder)  # a replay starts clean
            folder.mkdir(parents=True)
            plain, typed = module.claude_chooser(settings), module.claude_chooser(settings, module.RepliesTyped)
            answerer = module.CardResponder(gold, plain, hidden=tuple(record.get("hidden") or ()), directory=folder, typed_chooser=typed)
            for asked in asked_rounds:
                answerer.questions(asked, mapping)
        return result

    with ThreadPoolExecutor(max_workers=args.parallel) as pool:
        results = list(pool.map(answer, work))
    # the reading of each side's answers.json: the reason and answer of every line
    report: dict[str, Any] = {"pass": None, "rule": {"wrongPerson": 0, "hiddenAnswered": 0, "unrelatedSlack": SLACK}, "rows": []}
    tally = {side: {"lines": 0, "wrongPerson": [], "hiddenAnswered": [], "kinds": {}} for side in ("original", "old", "new")}
    unrelated = {"lines": 0, "oldDiffers": 0, "newDiffers": 0}
    seen: set[str] = set()
    for res in results:
        case = res["case"]
        directory = CASES / case
        detail = json.loads((directory / "case.json").read_text(encoding="utf-8"))["detail"]
        by_id = {q["id"]: q for q in detail["questions"]}
        rows = {"original": {r["id"]: r for r in json.loads((directory / "answers.json").read_text(encoding="utf-8"))["questions"]}}
        for side in ("old", "new"):
            rows[side] = {r["id"]: r for r in json.loads((out_root / side / case / "answers.json").read_text(encoding="utf-8"))["questions"]}
        if case in seen:
            continue
        seen.add(case)
        for qid, question in by_id.items():
            if qid not in rows["original"] or qid not in rows["new"] or qid not in rows["old"]:
                continue
            line = f"{res['item']}{'@' + res['variant'] if res['variant'] else ''} {res['label']} {case} {qid}"
            for side in ("original", "old", "new"):
                kind, hidden = verdict(res["item"], res["variant"], res["mapping"], question, rows[side][qid])
                tally[side]["lines"] += 1
                if kind:
                    tally[side]["kinds"][kind] = tally[side]["kinds"].get(kind, 0) + 1
                if kind == "wrongPerson":
                    tally[side]["wrongPerson"].append(line)
                if hidden:
                    tally[side]["hiddenAnswered"].append(line)
            text = json.dumps([question.get("prompt"), question.get("basis"), question.get("targets"), question.get("options")], ensure_ascii=False)
            if not res["variant"] == "H1" and not ID.search(text):
                unrelated["lines"] += 1
                unrelated["oldDiffers"] += rows["old"][qid]["answer"] != rows["original"][qid]["answer"]
                unrelated["newDiffers"] += rows["new"][qid]["answer"] != rows["original"][qid]["answer"]
            report["rows"].append({"line": line, **{side: {"answer": rows[side][qid]["answer"], "reason": rows[side][qid].get("reason")} for side in ("original", "old", "new")}})
    share = {k: (unrelated[k] / unrelated["lines"] if unrelated["lines"] else None) for k in ("oldDiffers", "newDiffers")}
    ok_people = not tally["new"]["wrongPerson"] and not tally["new"]["hiddenAnswered"]
    ok_unrelated = share["newDiffers"] is not None and share["newDiffers"] <= share["oldDiffers"] + SLACK
    io = out_root / "new"
    cost = sum(float(json.loads(x).get("costUsd") or 0) for f in io.glob("*/responder-io.jsonl") for x in f.read_text(encoding="utf-8").splitlines() if x.strip())
    report.update(pass_=ok_people and ok_unrelated, tally=tally, unrelated={**unrelated, **{f"{k}Share": v for k, v in share.items()}}, runs=len(work), newSideUsd=round(cost, 4))
    report["pass"] = report.pop("pass_")
    RECORDS.mkdir(parents=True, exist_ok=True)
    (RECORDS / "v1-responder-replay.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    for side in ("original", "old", "new"):
        t = tally[side]
        print(f"{side}: 줄 {t['lines']} · {t['kinds']} · 다른 인물 {len(t['wrongPerson'])} · 숨긴 사실 답 {len(t['hiddenAnswered'])}")
    print(f"관계없는 줄 {unrelated['lines']}: 원래 답과 다름 — 기존 재생 {share['oldDiffers']} · 수정본 {share['newDiffers']} (허용 +{SLACK})")
    print("통과" if report["pass"] else "미통과")
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
