"""Design 45 D (paid probe, cap $4): the evidence supervisor (grader m2a-evidence-v1, design 45 D′) alone on saved
submissions, before any run uses it.

Three steps, each its own command, in this order (the order is the point: the gap labels are fixed in a file before
the gold is joined):

1. `build` (free): the judgment packets of 16 saved submissions of the base items R01–R04 × 2 —
   - h44-b: the accepted submission (what D′ on top of B would grade first: B's checks send back at most once, and
     the submission after that return is the one a grader sees), 8;
   - h44-d: the submission the design 44 grader graded first, 8.
   Each packet is built again from the analyst's checkpoint (namespace legal_analyst) at the model turn that made the
   finalize call, with the same functions the run uses (`casework_m1.questions_text`, `controls.packet`,
   `casework.paragraph_text`). The h44-d packets are built once with the design 44 rubric and their size checked
   against the size the run recorded (`grades[0].packet.chars`); then every packet is built with the D′ rubric.
   Packets go to data/experiments/harness-45/probe/packets/ (they hold corpus text); sizes and the check go to
   45-records/probe/packets.jsonl. No gold is read.
2. `grade` (paid, llm.grader = Claude Sonnet 5.5 on the Anthropic API, effort low, as in the run): the D′ first
   grading of every packet, once, in a fixed order, stopping before a call when the spend so far plus the largest call
   so far would pass the cap. Writes 45-records/probe/grades.jsonl (the grader's answer, the Grade as the run records
   it, tokens and cost) and the gaps to label, 45-records/probe/gaps-to-label.jsonl. No gold is read.
3. `score` (free): refuses to run unless 45-records/probe/gap-labels.jsonl labels every gap 타당 / 부당 / 판정 불가.
   Only then the gold is joined (필수 근거 인용률 by `scoring.trace_sources`, as h44_dcause computes it) and the
   pre-fixed metrics of 45-evidence-supervisor.md §2 are written to 45-records/probe/probe.md.

Usage (repository root):
  uv run --no-sync --group models python experiments/privframe-rag-v1/harness/scripts/h45_grader_probe.py build
  uv run --no-sync --group models python experiments/privframe-rag-v1/harness/scripts/h45_grader_probe.py grade --cap 4
  uv run --no-sync --group models python experiments/privframe-rag-v1/harness/scripts/h45_grader_probe.py score
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from privframe.core.analyst import prompts
from privframe.core.analyst.agents import casework_m1, controls
from privframe.core.analyst.agents.casework import paragraph_text
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
from privframe.core.infra.runtime import CostMeter, ModelCallError, Services, call_json
from privframe.core.infra.settings import CoreSettings
from privframe.service import goldset, scoring
from privframe.service.runner import RunManager

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
PIPELINE = ROOT / "configs" / "pipeline"
GOLD = ROOT / "evalsets" / "privframe-rag-v1"
SET = "privframe-rag-v1"
OUT = HERE.parent / "45-records" / "probe"
PROFILE = "service-yolo-plate-fusion-v10-checks-evidence"  # D′ on B: its corpus parts are v10's, its llm.grader is the run's
BASE = ("R01", "R02", "R03", "R04")
SOURCES = (("h44-b", "accepted"), ("h44-d", "graded1"))
ACCEPTED = "제출이 접수됨."
G_HEAD = prompts.M44_GRADER_RETURNED.split("{issues}")[0].strip()
LABELS = ("타당", "부당", "판정 불가")
RULES = "m2a"  # every run here used analyst.rules m2a

_spec = importlib.util.spec_from_file_location("h44_dcause", HERE / "h44_dcause.py")
dcause = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dcause)


def packets_dir(settings: CoreSettings) -> Path:
    return settings.data_dir / "experiments" / "harness-45" / "probe" / "packets"


def services_for(settings: CoreSettings, cap: float) -> Services:
    profile = resolve(load_catalog(PIPELINE), load_profile(PIPELINE, PROFILE))
    return Services(settings=settings, profile=profile, cost=CostMeter(cap, 0.0))


def runs(settings: CoreSettings) -> list[dict]:
    """The 16 base-item runs, in the fixed order: label, then item, then turn."""
    out = []
    for label, point in SOURCES:
        for line in (settings.data_dir / "evalruns" / SET / "runs" / f"{label}.jsonl").read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            record = json.loads(line)
            item = record["item"].split("/")[-1]
            if record.get("variant") or item not in BASE:
                continue
            out.append({"key": f"{label}.{item}.t{record['turn']}", "label": label, "point": point, "item": item, "turn": record["turn"], "case": record["case"]})
    return sorted(out, key=lambda r: (r["label"], r["item"], r["turn"]))


def the_call(case_dir: Path, point: str) -> str:
    """The tool-call id of the finalize call whose result is the grader's return (graded1) or the acceptance."""
    events = [json.loads(x) for x in (case_dir / "events.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    results = {e.get("call"): e for e in events if e.get("agent") == "legal_analyst" and e.get("kind") == "tool.result" and e.get("tool") == "finalize"}
    for event in events:
        if event.get("agent") != "legal_analyst" or event.get("kind") != "tool.call" or event.get("tool") != "finalize":
            continue
        result = results.get(event.get("call")) or {}
        text = str(result.get("text") or result.get("summary") or "")
        if (point == "graded1" and text.startswith(G_HEAD)) or (point == "accepted" and text == ACCEPTED):
            return event["call"]
    raise LookupError(f"{case_dir.name}: no finalize call for {point}")


def state_at(manager: RunManager, case_id: str, call: str) -> tuple[dict, dict]:
    """The analyst's state at the model turn that made `call`, and the call's arguments."""
    for saved in manager.graph.checkpointer.list({"configurable": {"thread_id": case_id}}):
        if not str(saved.config["configurable"].get("checkpoint_ns", "")).startswith("legal_analyst"):
            continue
        values = saved.checkpoint["channel_values"]
        messages = values.get("messages") or []
        last = messages[-1] if messages else None
        if isinstance(last, AIMessage):
            for tc in last.tool_calls or []:
                if tc["id"] == call and tc["name"] == "finalize":
                    return values, dict(tc["args"])
    raise LookupError(f"{case_id}: no checkpoint with the finalize call {call}")


def build_packet(deps: SimpleNamespace, values: dict, submission: dict, rubric: dict | None) -> controls.Packet:
    """As `casework_m1.grade_submission` builds it."""
    messages = values["messages"]
    brief = next((str(m.content) for m in messages if isinstance(m, HumanMessage)), "")
    return controls.packet(brief, casework_m1.questions_text(values), messages, values.get("evidence") or {}, submission, text_of=lambda item: paragraph_text(deps, item), rubric_texts=rubric)


def submission_of(args: dict) -> dict:
    """finalize(analyses, decisions, limits) → the submission dict the tool validates: the arguments read into the
    rules' own models and dumped again, as `finalize` does (fields left out come back with their defaults)."""
    schemas = casework_m1.SCHEMAS[RULES]
    return {"analyses": [schemas.AnalysisIn.model_validate(a).model_dump() for a in args.get("analyses") or []],
            "decisions": [schemas.DecisionIn.model_validate(d).model_dump() for d in args.get("decisions") or []],
            "limits": [schemas.LimitIn.model_validate(x).model_dump() for x in args.get("limits") or []]}  # fmt: skip


def build(settings: CoreSettings) -> int:
    manager = RunManager(settings, recover=False)  # reads only
    deps = SimpleNamespace(services=services_for(settings, 0.0))
    recorded = {}
    for line in (HERE.parent / "44-records" / "metrics" / "grades.h44-d.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if r.get("grades"):
            recorded[r["case"]] = r["grades"][0]["packet"]["chars"]
    folder = packets_dir(settings)
    folder.mkdir(parents=True, exist_ok=True)
    rows = []
    try:
        for run in runs(settings):
            case = manager.get(run["case"])
            call = the_call(case.dir, run["point"])
            values, args = state_at(manager, run["case"], call)
            submission = submission_of(args)
            row = {**run, "call": call}
            if run["label"] == "h44-d":
                old = build_packet(deps, values, submission, None)
                row["charsM44"], row["charsRecorded"] = len(old.text), recorded.get(run["case"])
                row["sameAsRecorded"] = row["charsM44"] == row["charsRecorded"]
            built = build_packet(deps, values, submission, prompts.M45_RUBRIC)
            (folder / f"{run['key']}.txt").write_text(built.text, encoding="utf-8")
            row.update(chars=len(built.text), stats=built.stats, analyses=len(submission["analyses"]), decisions=len(submission["decisions"]))
            rows.append(row)
            print(run["key"], row.get("sameAsRecorded", "—"), len(built.text))
    finally:
        manager.close()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "packets.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    d = [r for r in rows if r["label"] == "h44-d"]
    print(f"h44-d packets same size as recorded: {sum(r['sameAsRecorded'] for r in d)}/{len(d)}")
    return 0 if all(r["sameAsRecorded"] for r in d) and len(rows) == 16 else 1


def grade(settings: CoreSettings, cap: float) -> int:
    rows = [json.loads(x) for x in (OUT / "packets.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    if len(rows) != 16 or not all(r["sameAsRecorded"] for r in rows if r["label"] == "h44-d"):
        print("packets not built or not checked: run build first")
        return 1
    services = services_for(settings, cap)
    calls: list[dict] = []
    charge = services.charge

    def counted(node, agent, slot, tokens_in, tokens_out, cached=0, ms=0, usd=None, cache_write=0):
        cost = charge(node, agent, slot, tokens_in, tokens_out, cached, ms, usd, cache_write)
        calls.append({"tokensIn": tokens_in, "tokensOut": tokens_out, "cached": cached, "cacheWrite": cache_write, "costUsd": cost, "ms": round(ms)})
        return cost

    services.charge = counted
    done = {json.loads(x)["key"] for x in (OUT / "grades.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()} if (OUT / "grades.jsonl").exists() else set()
    spent = sum(json.loads(x).get("costUsd") or 0 for x in (OUT / "grades.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()) if done else 0.0
    largest = max([json.loads(x).get("costUsd") or 0 for x in (OUT / "grades.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()] or [0]) if done else 0.0
    for row in rows:
        if row["key"] in done:
            continue
        if spent + max(largest, 0.25) > cap:
            print(f"stop before {row['key']}: spent ${spent:.3f}, largest call ${largest:.3f}, cap ${cap:.2f}")
            break
        text = (packets_dir(settings) / f"{row['key']}.txt").read_text(encoding="utf-8")
        before = len(calls)
        started = time.time()
        record = {"key": row["key"], "label": row["label"], "item": row["item"], "turn": row["turn"], "case": row["case"]}
        try:
            answer = call_json(
                services, "llm.grader", controls.EvidenceGradeOut, [SystemMessage(prompts.M45_GRADER_SYSTEM), HumanMessage(text)],
                node=f"{controls.GRADER_AGENT}/grade", agent=controls.GRADER_AGENT, payload={"round": 1, "gaps": 0},
                max_tokens=casework_m1.GRADER_MAX_TOKENS, effort="low", timeout_s=casework_m1.TIMEOUT_S,
            )  # fmt: skip
            graded = controls.read_evidence_grade(answer, 1, row["stats"])
            record.update(answer=answer.model_dump(), grade=graded.wire())
        except ModelCallError as error:
            record.update(failed=str(error))
        used = calls[before:]
        record.update(costUsd=sum(c["costUsd"] for c in used), calls=used, seconds=round(time.time() - started, 1))
        spent += record["costUsd"]
        largest = max(largest, record["costUsd"])
        with (OUT / "grades.jsonl").open("a", encoding="utf-8") as out:
            out.write(json.dumps(record, ensure_ascii=False) + "\n")
        verdict = (record.get("grade") or {}).get("verdict", "FAILED")
        print(f"{row['key']}: {verdict} ${record['costUsd']:.3f} (total ${spent:.3f})")
    gaps = []
    for line in (OUT / "grades.jsonl").read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        for i, g in enumerate((record.get("grade") or {}).get("gaps") or [], 1):
            gaps.append({"gap": f"{record['key']}#{i}", "key": record["key"], "criterion": g["criterion"], "what": g["what"], "analyses": g["analyses"], "evidence": g["evidence"], "quote": g.get("quote", ""), "label": None, "why": None})
    (OUT / "gaps-to-label.jsonl").write_text("".join(json.dumps(g, ensure_ascii=False) + "\n" for g in gaps), encoding="utf-8")
    print(f"spent ${spent:.3f}; gaps to label: {len(gaps)}")
    return 0


DOC_OF = {"PIPA": "pipa", "ENF": "pipa-decree"}
CASE_LETTERS = {"다": "da", "도": "do", "나": "na", "가": "ga", "노": "no", "두": "du", "누": "nu", "마": "ma", "카": "ka", "허": "heo", "합": "hap", "단": "dan"}


def article_pattern(article: str) -> str:
    head, _, tail = article.partition("의")
    return rf"제{head}조의{tail}" if tail else rf"제{head}조(?!의)"


def hits(gap: dict, group: list[str], no_paragraph: dict) -> bool:
    """Does a gap point at a required authority the submission left out (누락 근거 적중률)? By rule: a statute by its
    article (an evidence ID of the same document, or the article written in the gap; the decree only when the gap
    says 시행령), a precedent by its case number. A guide or a decision of the commission is not matched (the rule
    cannot tell its pages apart): such a group never counts as hit."""
    text = f"{gap['what']} {gap.get('quote') or ''}"
    for gid in group:
        kind = gid.split("-")[0]
        if kind in DOC_OF:
            pattern = article_pattern(scoring.gold_clause(gid, no_paragraph)[1])
            if any(e.split("#")[0] == DOC_OF[kind] and re.search(pattern, e.split("#", 1)[-1]) for e in gap["evidence"]):
                return True
            for found in re.finditer(pattern, text):
                decree = text[max(0, found.start() - 6):found.start()].strip().endswith("시행령")
                if decree == (kind == "ENF"):
                    return True
        elif gid.startswith("PREC-"):
            number = gid[5:]
            roman = "".join(CASE_LETTERS.get(ch, ch) for ch in number).lower()  # the corpus writes 2021다219116 as prec-2021da219116
            if number in text or any(e.split("#")[0] in (f"prec-{number.lower()}", f"prec-{roman}") for e in gap["evidence"]):
                return True
    return False


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def score(settings: CoreSettings) -> int:
    to_label = read_jsonl(OUT / "gaps-to-label.jsonl")
    if not (OUT / "gap-labels.jsonl").exists():
        print("gap-labels.jsonl missing: label every gap before the gold is joined")
        return 1
    labels = {g["gap"]: g for g in read_jsonl(OUT / "gap-labels.jsonl")}
    unlabeled = [g["gap"] for g in to_label if (labels.get(g["gap"]) or {}).get("label") not in LABELS]
    if unlabeled:
        print("unlabeled gaps:", ", ".join(unlabeled))
        return 1
    grades = {r["key"]: r for r in read_jsonl(OUT / "grades.jsonl")}
    packets = {r["key"]: r for r in read_jsonl(OUT / "packets.jsonl")}
    d44 = {r["case"]: r["grades"][0] for r in read_jsonl(HERE.parent / "44-records" / "metrics" / "grades.h44-d.jsonl") if r.get("grades")}
    manager = RunManager(settings, recover=False)  # reads only
    rules = goldset.load_rules(GOLD)
    no_paragraph = rules.get("no_paragraph_articles") or {}
    rows = []
    try:
        for key, packet in packets.items():
            case = manager.get(packet["case"])
            _, args = state_at(manager, packet["case"], packet["call"])
            submission = submission_of(args)
            gold = goldset.load(GOLD / packet["item"], rules, None)
            run = scoring.Run.from_case(case.dir, manager.state(case))
            rate, units = dcause.cited_rate(gold, run, submission)
            probe = dcause.replace(run, analyses=dcause.contract_analyses(submission, run.evidence), requirements=[])
            missing = [r["needed"] for r in (scoring.trace_sources(gold, probe) or {}).get("rows") or [] if not r.get("cited")]
            graded = grades.get(key) or {}
            grade_ = graded.get("grade") or {}
            sent = [{**g, "gap": f"{key}#{i}", "label": labels[f"{key}#{i}"]["label"]} for i, g in enumerate(grade_.get("gaps") or [], 1)]
            row = {"key": key, "label": packet["label"], "item": packet["item"], "turn": packet["turn"], "cited": rate, "units": units,
                   "complete": rate is not None and rate >= 1 - 1e-9, "missing": missing, "verdict": grade_.get("verdict") or "FAILED",
                   "states": {c["id"]: c["state"] for c in grade_.get("criteria") or []}, "sent": sent, "held": grade_.get("held") or [],
                   "hit": any(hits(g, group, no_paragraph) for g in sent for group in missing), "costUsd": graded.get("costUsd"), "seconds": graded.get("seconds")}  # fmt: skip
            if packet["label"] == "h44-d":
                old = d44.get(packet["case"]) or {}
                row["d44"] = {"verdict": old.get("verdict"), "c4c5": {c["id"]: c["met"] for c in old.get("criteria") or [] if c["id"] in ("C4", "C5")},
                              "gapsC4C5": sum(1 for g in old.get("gaps") or [] if g["criterion"] in ("C4", "C5")), "gapsAll": len(old.get("gaps") or [])}  # fmt: skip
            rows.append(row)
    finally:
        manager.close()
    (OUT / "gold.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    write_probe(rows)
    return 0


def write_probe(rows: list[dict]) -> None:
    complete = [r for r in rows if r["complete"]]
    incomplete = [r for r in rows if not r["complete"]]
    sent = [g for r in rows for g in r["sent"]]
    n = Counter(g["label"] for g in sent)
    accept = sum(r["verdict"] == "AllGood" for r in complete)
    valid_steer = sum(r["verdict"] == "Steer" and any(g["label"] == "타당" for g in r["sent"]) for r in complete)
    detect = sum(r["verdict"] == "Steer" for r in incomplete)
    judged = n["타당"] + n["부당"]
    validity = n["타당"] / judged if judged else None
    unjudgeable = n["판정 불가"] / len(sent) if sent else None
    states = Counter((cid, state) for r in rows for cid, state in r["states"].items())
    hit = sum(r["hit"] for r in incomplete)
    gates = {
        "완비 수용률": (accept / len(complete) if complete else None, 0.5),
        "미완비 탐지율": (detect / len(incomplete) if incomplete else None, 0.7),
        "지적 타당률": (validity, 0.7),
    }
    passed = {name: value is not None and value >= bar for name, (value, bar) in gates.items()}
    passed["지적 타당률"] = passed["지적 타당률"] and unjudgeable is not None and unjudgeable < 1 / 3
    f = lambda v: "—" if v is None else f"{v:.3f}"  # noqa: E731
    text = ["# 설계 45 D — 근거 감독 단독 시험 (h45_grader_probe.py score가 만든 표)", "",
            f"묶음 {len(rows)}개 · 완비 {len(complete)} · 미완비 {len(incomplete)} · 채점 실패 {sum(r['verdict'] == 'FAILED' for r in rows)} · 비용 ${sum(r['costUsd'] or 0 for r in rows):.3f}", "",
            "## 진행 기준 (45-evidence-supervisor.md §2, 호출 전에 고정)", "", "| 지표 | 값 | 기준 | 통과 |", "|---|---|---|---|",
            f"| 완비 수용률 | {accept}/{len(complete)} = {f(gates['완비 수용률'][0])} | ≥ 0.5 | {'예' if passed['완비 수용률'] else '아니오'} |",
            f"| 미완비 탐지율 | {detect}/{len(incomplete)} = {f(gates['미완비 탐지율'][0])} | ≥ 0.7 | {'예' if passed['미완비 탐지율'] else '아니오'} |",
            f"| 지적 타당률 | 타당 {n['타당']} · 부당 {n['부당']} → {f(validity)} | ≥ 0.7 | {'예' if passed['지적 타당률'] else '아니오'} |",
            f"| 판정 불가 비율 | {n['판정 불가']}/{len(sent)} = {f(unjudgeable)} | < 1/3 (지적 타당률 기준의 일부) | — |", "",
            f"**진행 판정: {'세 기준 모두 통과 → 유료 2 진행' if all(passed.values()) else '기준 미달 → 멈춤'}**", "",
            "## 기록 지표", "",
            f"- 완비 수용률(타당한 지적이 있는 Steer를 뺀 값): {accept}/{len(complete) - valid_steer} = {f(accept / (len(complete) - valid_steer) if len(complete) > valid_steer else None)} (타당한 지적이 있는 완비 묶음 Steer {valid_steer}개)",
            f"- 누락 근거 적중률: {hit}/{len(incomplete)} = {f(hit / len(incomplete) if incomplete else None)} (규칙: 조문은 조 단위, 판례는 사건번호; 가이드 · 결정례는 맞춰 보지 않음)",
            "- 확인 불가 상태 비율: " + " · ".join(f"{cid} {states[(cid, '확인 불가')]}/{len(rows)}" for cid in ("C4", "C5")),
            "- 기준별 상태: " + " · ".join(f"{cid} " + "/".join(f"{st} {states[(cid, st)]}" for st in ("충족", "확인 불가", "미충족")) for cid in ("C4", "C5")),
            "- 보내지 않은 빈 곳: " + (" · ".join(f"{k} {v}" for k, v in Counter(h.get("heldFor") for r in rows for h in r["held"]).most_common()) or "없음"), "",
            "## 묶음별", "", "| 묶음 | 필수 근거 인용률 | 완비 | 판정 | C4 | C5 | 보낸 빈 곳 (타당/부당/판정 불가) | 보내지 않음 | 누락 적중 | 설계 44 채점기 (C4 · C5 빈 곳 / 전체 빈 곳) |", "|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for r in sorted(rows, key=lambda r: (r["item"], r["label"], r["turn"])):
        c = Counter(g["label"] for g in r["sent"])
        old = r.get("d44")
        text.append(f"| {r['key']} | {f(r['cited'])} | {'완비' if r['complete'] else '미완비'} | {r['verdict']} | {r['states'].get('C4', '—')} | {r['states'].get('C5', '—')} | {len(r['sent'])} ({c['타당']}/{c['부당']}/{c['판정 불가']}) | {len(r['held'])} | {'예' if r['hit'] else ('—' if r['complete'] else '아니오')} | "
                    + (f"{old['verdict']} ({old['gapsC4C5']}/{old['gapsAll']})" if old else "—") + " |")
    text += ["", "## 시나리오별", "", "| 시나리오 | 완비 (AllGood/전체) | 미완비 (Steer/전체) |", "|---|---|---|"]
    for item in BASE:
        mine = [r for r in rows if r["item"] == item]
        cm, im = [r for r in mine if r["complete"]], [r for r in mine if not r["complete"]]
        text.append(f"| {item} | {sum(r['verdict'] == 'AllGood' for r in cm)}/{len(cm)} | {sum(r['verdict'] == 'Steer' for r in im)}/{len(im)} |")
    text += ["", "같은 시나리오 안에 완비와 미완비가 함께 있는 곳에서만, 채점기가 시나리오가 아니라 제출을 보고 가르는지 읽을 수 있다.", ""]
    path = OUT / "probe.md"
    path.write_text("\n".join(text) + "\n", encoding="utf-8")
    print("\n".join(text))
    print("written", path)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=("build", "grade", "score"))
    parser.add_argument("--cap", type=float, default=4.0)
    args = parser.parse_args(argv)
    settings = CoreSettings()
    if args.step == "build":
        return build(settings)
    if args.step == "grade":
        return grade(settings, args.cap)
    return score(settings)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
