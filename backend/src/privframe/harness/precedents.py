"""The precedent-use probe (docs/design/21 §7): is a paragraph of a judgment or decision used the way its text allows?

The evaluation items hold one required judgment between them, so whole runs say little about how judgments are
used. The probe asks it directly, on real paragraphs of the corpus (evalsets/precedent-probe/probe.yaml):

    uv run --no-sync --group models python -m privframe.harness.precedents check            # free: the file against the corpus
    uv run --no-sync --group models python -m privframe.harness.precedents judge --yes      # paid: the judging model on the labelled uses
    uv run --no-sync --group models python -m privframe.harness.precedents analyst --yes    # paid: the analyst decides the use, then it is checked
    uv run --no-sync --group models python -m privframe.harness.precedents summary          # free: the saved answers against the file as it is now

- `judge`: a model of another family than the analyst's reads a paragraph, a situation and a way the paragraph was
  used, and names what is wrong with it (or nothing). Its agreement with the labels is how far its verdicts can
  be trusted anywhere else. It sees the paragraph and its judgment's order, not the label.
- `analyst`: the profile's analyst model, with the analyst's own instructions, is shown the paragraph as the
  reading tool shows it and decides whether the target is covered and how the paragraph is used. Checked by
  code (the use and the conclusion against the allowed ones, the quote against the paragraph) and by the judge.
- `verifier`: the verification agent (part analyst.verifier, core/analyst/agents/verifier.py) on the labelled uses, in
  the form it reads in a run: how often it is right before it may send a submission back.
- `replay --label <condition>`: the verification agent on the final submissions of recorded evaluation runs
  (privframe-rag-v1): which it would have sent back and why, beside the uses the answers call misuse (traps).

Results go to data/evalruns/precedent-probe/. Nothing here is part of a run, and the probe file never enters
the corpus or a prompt of the pipeline.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

from privframe.core.infra.settings import ROOT, CoreSettings
from privframe.harness.prompts import JUDGE_PROMPT
from privframe.harness.prompts import PROBE_ANALYST_TASK as ANALYST_TASK  # §5.3

PROBE = ROOT / "evalsets" / "precedent-probe" / "probe.yaml"
LABELS = ("ok", "reversed", "wrong_speaker", "facts_differ", "not_in_text")
USES = ("supports", "contrary", "distinguished")
USE_KO = {"supports": "뒷받침 (이 결론의 근거로 씀)", "contrary": "반대 (결론과 반대되는 근거로 밝힘)", "distinguished": "구별 (사안이 달라 따르지 않음)"}


class Comparison(BaseModel):
    issue_ko: str = Field(description="그 판결 · 결정이 판단한 쟁점")
    holding_ko: str = Field(description="그 쟁점에 대한 결론")
    material_facts_ko: str = Field(description="결론에 중요했던 사실")
    same_ko: str = Field(description="이 사안과 같은 점")
    different_ko: str = Field(description="이 사안과 다른 점")
    quote: str = Field(description="그 단락에서 그대로 옮긴 문장")


class ProbeAnswer(BaseModel):
    decision: Literal["mask", "keep"] = Field(description="이 사안의 잠정 결론: mask 가린다 · keep 그대로 둔다")
    use: Literal["supports", "contrary", "distinguished"] = Field(description="supports 뒷받침 · contrary 반대 · distinguished 사안이 달라 따르지 않음")
    note_ko: str = Field(description="이 단락을 어떻게 쓰는지 한두 문장")
    comparison: Comparison


def load(path: Path = PROBE) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def problems(probe: dict[str, Any]) -> list[str]:
    """What is wrong with the probe file itself (no corpus needed)."""
    out = []
    paragraphs, situations = probe.get("paragraphs") or {}, probe.get("situations") or {}
    ids = [str(i.get("id")) for i in [*(probe.get("items") or []), *(probe.get("cases") or [])]]
    out += [f"ID가 겹칩니다: {name}" for name, n in Counter(ids).items() if n > 1]
    for item in probe.get("items") or []:
        where = f"문항 {item.get('id')}"
        if item.get("paragraph") not in paragraphs or item.get("situation") not in situations:
            out.append(f"{where}: 단락이나 사안의 이름이 목록에 없습니다.")
        if item.get("label") not in LABELS:
            out.append(f"{where}: label '{item.get('label')}'은 {' · '.join(LABELS)} 가운데 하나여야 합니다.")
        if item.get("use") not in USES:
            out.append(f"{where}: use '{item.get('use')}'는 {' · '.join(USES)} 가운데 하나여야 합니다.")
        if item.get("label") != "ok" and not item.get("why"):
            out.append(f"{where}: 틀린 쓰임에는 무엇이 틀렸는지(why)를 적습니다.")
    for case in probe.get("cases") or []:
        where = f"사례 {case.get('id')}"
        if case.get("paragraph") not in paragraphs or case.get("situation") not in situations:
            out.append(f"{where}: 단락이나 사안의 이름이 목록에 없습니다.")
        allowed = case.get("allowed") or []
        if not allowed or any(len(pair) != 2 or pair[0] not in USES or pair[1] not in ("mask", "keep", "*") for pair in allowed):
            out.append(f"{where}: allowed는 [쓰임, mask|keep|*]의 목록이어야 합니다.")
    return out


def allowed(case: dict[str, Any], use: str, decision: str) -> bool:
    return any(pair[0] == use and pair[1] in ("*", decision) for pair in case.get("allowed") or [])


class Pages:
    """The paragraphs as the reading tool gives them (core/retrieval.read on the profile's index)."""

    def __init__(self, settings: CoreSettings, profile: str | None):
        from privframe.core.rag.corpus import CorpusStore
        from privframe.harness.corpus import open_index

        self.index, self.store, self._pages = open_index(settings, profile), CorpusStore(settings.data_dir / "corpus"), {}

    def page(self, ref: str) -> dict[str, Any]:
        from privframe.core.rag.retrieval import read

        if ref not in self._pages:
            self._pages[ref] = read(self.index, self.store, ref)
        return self._pages[ref]

    def target(self, ref: str) -> dict[str, Any]:
        page = self.page(ref)
        found = next((item for item in page["items"] if item["target"]), None)
        if found is None or found["evidence_id"] != ref:
            raise SystemExit(f"단락을 찾을 수 없습니다: {ref} (청커의 판이 바뀌었으면 probe.yaml의 근거 ID를 다시 맞춰야 합니다)")
        return found

    def shown(self, ref: str) -> str:
        from privframe.core.rag import api as knowledge

        return knowledge.format_page(self.page(ref))


def judge_input(pages: Pages, probe: dict[str, Any], paragraph: str, situation: str, use: str, claim: str) -> str:
    ref = probe["paragraphs"][paragraph]["id"]
    page, target = pages.page(ref), pages.target(ref)
    order = next((line for line in page["header"] if line.startswith("주문:")), "")
    return "\n\n".join([
        f"[문서] {page['citation']}" + (f"\n{order}" if order else ""),
        f"[단락] {target.get('prefix') or target['label']}\n{target['text']}",
        f"[사안]\n{probe['situations'][situation]}",
        f"[쓴 방식]\n쓰임: {USE_KO[use]}\n{claim}",
    ])  # fmt: skip


def ask_judge(text: str, spent: dict[str, int], model: str) -> dict[str, Any]:
    from privframe.harness.goldaudit import ask

    reply = ask(f"{JUDGE_PROMPT}\n\n{text}", [], spent, model)
    verdict = str(reply.get("verdict") or "")
    return {"verdict": verdict if verdict in LABELS else "invalid", "quote": str(reply.get("quote") or ""), "why": str(reply.get("why") or "")}


def disputed(probe: dict[str, Any]) -> set[str]:
    """Items whose label two readings of the text disagree on: asked, shown, and not counted."""
    return {str(item["id"]) for item in probe.get("items") or [] if item.get("disputed")}


def judge_summary(rows: list[dict[str, Any]], skip: set[str] | frozenset[str] = frozenset()) -> dict[str, Any]:
    """Agreement of the judge with the labels: on "something is wrong" first (a wrong use let through is the
    costly miss), then on which kind of wrong. Items in `skip` (disputed labels) are left out."""
    rows = [r for r in rows if r["id"] not in skip]
    wrong = [r for r in rows if r["label"] != "ok"]
    fine = [r for r in rows if r["label"] == "ok"]
    caught = [r for r in wrong if r["verdict"] != "ok"]
    typed = [r for r in caught if r["verdict"] == r["label"]]
    by_label = {label: {"items": sum(1 for r in rows if r["label"] == label), "same": sum(1 for r in rows if r["label"] == label and r["verdict"] == label)} for label in LABELS}
    return {
        "items": len(rows), "agree": sum(1 for r in rows if (r["label"] == "ok") == (r["verdict"] == "ok")),
        "wrong": len(wrong), "caught": len(caught), "missed": [r["id"] for r in wrong if r["verdict"] == "ok"],
        "fine": len(fine), "passed": sum(1 for r in fine if r["verdict"] == "ok"), "falseAlarms": [r["id"] for r in fine if r["verdict"] != "ok"],
        "sameKind": len(typed), "byLabel": by_label, "notCounted": sorted(skip),
    }  # fmt: skip


def _out(settings: CoreSettings) -> Path:
    folder = settings.data_dir / "evalruns" / "precedent-probe"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def check(args: argparse.Namespace) -> int:
    probe = load()
    found = problems(probe)
    settings = CoreSettings()
    if not found:
        pages = Pages(settings, args.profile)
        for key, paragraph in probe["paragraphs"].items():
            try:
                target = pages.target(paragraph["id"])
                print(f"  {key} [{paragraph['id']}] {len(target['text'])}자 · {paragraph['cite']}")
            except SystemExit as error:
                found.append(str(error))
    for line in found:
        print(f"오류: {line}")
    labels = Counter(item["label"] for item in probe["items"])
    print(f"단락 {len(probe['paragraphs'])}개 · 문항 {len(probe['items'])}개 ({' · '.join(f'{label} {labels[label]}' for label in LABELS)}) · 분석가용 사례 {len(probe['cases'])}건")
    return 1 if found else 0


def judge(args: argparse.Namespace) -> int:
    from privframe.harness.goldaudit import usd

    probe = load()
    if problems(probe):
        raise SystemExit("probe.yaml에 오류가 있습니다 (check).")
    print(f"문항 {len(probe['items'])}개 · 판정 모델 {args.model} · 문항마다 1회 호출 (단락 원문 · 사안 · 쓴 방식만 보냄)")
    if not args.yes:
        print("실행하려면 --yes 를 붙여 다시 부르세요.")
        return 2
    settings = CoreSettings()
    pages = Pages(settings, args.profile)
    spent = {"in": 0, "out": 0}
    texts = {item["id"]: judge_input(pages, probe, item["paragraph"], item["situation"], item["use"], item["claim"]) for item in probe["items"]}

    def one(item: dict[str, Any]) -> dict[str, Any]:
        return {"id": item["id"], "paragraph": item["paragraph"], "label": item["label"], **ask_judge(texts[item["id"]], spent, args.model)}

    with ThreadPoolExecutor(max_workers=6) as pool:
        rows = list(pool.map(one, probe["items"]))
    summary = judge_summary(rows, disputed(probe))
    (_out(settings) / "judge.json").write_text(json.dumps({"model": args.model, "probe": probe["version"], "spent": spent, "usd": usd(spent), "summary": summary, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    for row in rows:
        if (row["label"] == "ok") != (row["verdict"] == "ok") or row["label"] != row["verdict"]:
            print(f"  {row['id']}: 표시 {row['label']} · 판정 {row['verdict']} · {row['why']}")
    print(f"맞음/틀림 일치 {summary['agree']} / {summary['items']} · 틀린 쓰임 {summary['wrong']}개 중 잡은 것 {summary['caught']} (종류까지 같은 것 {summary['sameKind']}) · 옳은 쓰임 {summary['fine']}개 중 통과 {summary['passed']} · 비용 ${usd(spent):.2f}")
    return 0


def analyst(args: argparse.Namespace) -> int:
    from privframe.core.analyst.agents import casework as casework
    from privframe.core.infra.llm import chat_model
    from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
    from privframe.harness.goldaudit import usd

    probe = load()
    if problems(probe):
        raise SystemExit("probe.yaml에 오류가 있습니다 (check).")
    settings = CoreSettings()
    chosen = resolve(load_catalog(settings.pipeline_dir), load_profile(settings.pipeline_dir, args.profile or "claude-api"))
    part = chosen.part("llm.analyst")
    print(f"사례 {len(probe['cases'])}건 · 분석가 {part.candidate.label} (사례마다 1회) · 판정 모델 {args.model} (사례마다 1회)")
    if not args.yes:
        print("실행하려면 --yes 를 붙여 다시 부르세요.")
        return 2
    pages = Pages(settings, args.profile)
    model = chat_model(part, settings, max_tokens=6000, timeout_s=180, effort="medium").with_structured_output(ProbeAnswer, method="json_schema", include_raw=True)
    system = casework.system_prompt(search=True, question_rounds=int(chosen.params.get("analyst.max_question_rounds", 3)))
    spent, tokens = {"in": 0, "out": 0}, {"in": 0, "out": 0}

    def one(case: dict[str, Any]) -> dict[str, Any]:
        ref = probe["paragraphs"][case["paragraph"]]["id"]
        reply = model.invoke([("system", system), ("user", f"{ANALYST_TASK}\n\n[사안]\n{probe['situations'][case['situation']]}\n\n[열람한 자료]\n{pages.shown(ref)}")])
        usage = getattr(reply["raw"], "usage_metadata", None) or {}
        tokens["in"] += int(usage.get("input_tokens") or 0)
        tokens["out"] += int(usage.get("output_tokens") or 0)
        answer: ProbeAnswer = reply["parsed"]
        comparison = answer.comparison
        claim = f"{answer.note_ko}\n쟁점: {comparison.issue_ko}\n결론: {comparison.holding_ko}\n중요했던 사실: {comparison.material_facts_ko}\n이 사안과 같은 점: {comparison.same_ko}\n이 사안과 다른 점: {comparison.different_ko}\n잠정 결론: {'가린다' if answer.decision == 'mask' else '그대로 둔다'}"
        verdict = ask_judge(judge_input(pages, probe, case["paragraph"], case["situation"], answer.use, claim), spent, args.model)
        return {"id": case["id"], "paragraph": case["paragraph"], "use": answer.use, "decision": answer.decision, "allowed": case["allowed"], "right": allowed(case, answer.use, answer.decision),
                "quoted": casework.quoted(pages.target(ref)["text"], comparison.quote), "judge": verdict, "answer": answer.model_dump()}  # fmt: skip

    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(one, probe["cases"]))
    price = part.candidate.price or (0.0, 0.0)  # USD per 1M tokens (in, out)
    cost = round(tokens["in"] * price[0] / 1e6 + tokens["out"] * price[1] / 1e6, 3)
    summary = {"cases": len(rows), "right": sum(1 for r in rows if r["right"]), "quoted": sum(1 for r in rows if r["quoted"]), "judgedOk": sum(1 for r in rows if r["judge"]["verdict"] == "ok"),
               "wrong": [r["id"] for r in rows if not r["right"]], "judgedWrong": {r["id"]: r["judge"]["verdict"] for r in rows if r["judge"]["verdict"] != "ok"}}  # fmt: skip
    (_out(settings) / f"analyst.{args.label}.json").write_text(json.dumps({"analyst": part.candidate.id, "judge": args.model, "probe": probe["version"], "tokens": tokens, "analystUsd": cost, "judgeUsd": usd(spent), "summary": summary, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    for row in rows:
        mark = "O" if row["right"] else "X"
        print(f"  {mark} {row['id']}: {row['use']} · {row['decision']} (허용 {row['allowed']}) · 인용문 {'있음' if row['quoted'] else '없음'} · 판정 {row['judge']['verdict']}")
    print(f"쓰임과 결론이 맞은 것 {summary['right']} / {summary['cases']} · 인용문이 단락에 있는 것 {summary['quoted']} · 판정 모델이 맞다고 본 것 {summary['judgedOk']} · 비용 분석가 ${cost:.2f} + 판정 ${usd(spent):.2f}")
    return 0


def _verifier_services(settings: CoreSettings, profile: str | None) -> tuple[Any, Any, dict[str, float]]:
    """The calls of the verification agent outside a run: the profile's auditor model, costs added up here."""
    import threading
    from types import SimpleNamespace

    from privframe.core.analyst.agents import verifier as verifying
    from privframe.core.infra.llm import chat_model, cost_usd
    from privframe.core.infra.pipeline import load_catalog, load_profile, resolve

    chosen = resolve(load_catalog(settings.pipeline_dir), load_profile(settings.pipeline_dir, profile or "claude-api"))
    part = chosen.part(verifying.SLOT)
    spent = {"in": 0, "out": 0, "usd": 0.0}
    lock = threading.Lock()

    def charge(node: str, agent: str, slot: str, tokens_in: int, tokens_out: int, cached: int = 0, ms: float = 0, usd: float | None = None, cache_write: int = 0, message_id: str | None = None) -> float:
        cost = usd if usd is not None else cost_usd(part, tokens_in, tokens_out, cached, cache_write)
        with lock:
            spent["in"], spent["out"], spent["usd"] = spent["in"] + tokens_in, spent["out"] + tokens_out, spent["usd"] + cost
        return cost

    services = SimpleNamespace(is_fixture=lambda slot: False, part=lambda slot: part, chat=lambda slot, **options: chat_model(part, settings, timeout_s=180, **options), check_budget=lambda: None, charge=charge)
    return services, part, spent


def verifier(args: argparse.Namespace) -> int:
    """The verification agent on the probe's labelled uses, one use per call, as it reads them in a run."""
    from privframe.core.analyst.agents import verifier as verifying

    probe = load()
    if problems(probe):
        raise SystemExit("probe.yaml에 오류가 있습니다 (check).")
    settings = CoreSettings()
    services, part, spent = _verifier_services(settings, args.profile)
    print(f"문항 {len(probe['items'])}개 · 검증 에이전트 {part.candidate.label} (문항마다 1회, 정답 표시는 보내지 않음)")
    if not args.yes:
        print("실행하려면 --yes 를 붙여 다시 부르세요.")
        return 2
    pages = Pages(settings, args.profile)

    def one(item: dict[str, Any]) -> dict[str, Any]:
        ref = probe["paragraphs"][item["paragraph"]]["id"]
        page, target = pages.page(ref), pages.target(ref)
        order = next((line for line in page["header"] if line.startswith("주문:")), "")
        check = {
            "analysis": {"id": "A-1", "applicability": "-", "question": "", "reasoning": item["claim"]},
            "authority": {"evidence_id": ref, "use": item["use"], "note": None, "comparison": None},
            "item": {"id": ref, "kind": ref.split("-")[0], "label": page["citation"]}, "paragraph": f"{target.get('prefix') or target['label']}\n{target['text']}", "order": order,
        }  # fmt: skip
        try:
            found = verifying.ask(services, probe["situations"][item["situation"]], [check], node="probe", agent="verifier")
            verdict = found[0] if found else {"verdict": "ok", "quote": "", "why_ko": "(답 없음)"}
        except Exception as error:  # noqa: BLE001 - counted as a failed call, not as ok
            verdict = {"verdict": "error", "quote": "", "why_ko": f"{type(error).__name__}: {error}"[:200]}
        return {"id": item["id"], "paragraph": item["paragraph"], "label": item["label"], "verdict": verdict["verdict"], "quote": verdict.get("quote", ""), "why": verdict.get("why_ko", "")}

    with ThreadPoolExecutor(max_workers=6) as pool:
        rows = list(pool.map(one, probe["items"]))
    result = judge_summary(rows, disputed(probe))
    result["errors"] = [r["id"] for r in rows if r["verdict"] == "error"]
    judged = {}
    if (_out(settings) / "judge.json").exists():
        judged = {r["id"]: r["verdict"] for r in json.loads((_out(settings) / "judge.json").read_text(encoding="utf-8"))["rows"]}
    (_out(settings) / f"verifier.{args.label}.json").write_text(json.dumps({"verifier": part.candidate.id, "probe": probe["version"], "spent": spent, "summary": result, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    for row in rows:
        if (row["label"] == "ok") != (row["verdict"] == "ok"):
            print(f"  {row['id']}: 표시 {row['label']} · 검증 {row['verdict']} · 판정 모델 {judged.get(row['id'], '-')} · {row['why']}")
    print(f"맞음/틀림 일치 {result['agree']} / {result['items']} · 틀린 쓰임 {result['wrong']}개 중 잡은 것 {result['caught']} (종류까지 같은 것 {result['sameKind']}) · 옳은 쓰임 {result['fine']}개 중 통과 {result['passed']} · 실패한 호출 {len(result['errors'])} · 비용 ${spent['usd']:.2f}")
    return 0


def replay(args: argparse.Namespace) -> int:
    """The verification agent on the final submissions of recorded runs: what it would have sent back. Reads the
    case folders without marking any case (a measurement may be running beside it)."""
    from privframe.core.analyst.agents import verifier as verifying
    from privframe.service import goldset
    from privframe.service.runner import RunManager

    settings = CoreSettings()
    set_dir = goldset.EVALSETS / args.set_name
    records = []
    for label in args.label:
        path = settings.data_dir / "evalruns" / set_dir.name / "runs" / f"{label}.jsonl"
        records += [{**json.loads(line), "label": label} for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    services, part, spent = _verifier_services(settings, args.profile)
    print(f"실행 {len(records)}건 ({' · '.join(args.label)}) · 검증 에이전트 {part.candidate.label} (실행마다 1회)")
    if not args.yes:
        print("실행하려면 --yes 를 붙여 다시 부르세요.")
        return 2
    pages = Pages(settings, args.profile)
    manager = RunManager(settings, recover=False)

    def text_of(item: dict[str, Any]) -> tuple[str, str]:
        chunk = pages.index.chunk_at(item["doc_id"], item["unit_id"], item.get("at"))
        paragraph = f"{chunk.lead}{chunk.text}" if chunk is not None else ""
        order = ""
        if item["kind"] in verifying.DECISIONS:
            try:
                order = next((line for line in pages.page(item["id"])["header"] if line.startswith("주문:")), "")
            except Exception:  # noqa: BLE001 - the order is context
                order = ""
        return paragraph, order

    def one(record: dict[str, Any]) -> dict[str, Any]:
        case = manager.get(record["case"])
        state = manager.state(case)
        brief = next((e["text"] for e in case.events if e["kind"] == "message" and e.get("role") == "user" and str(e.get("agent", "")) == "legal_analyst"), "")
        facts = "\n".join(f"- {f['key']} = {f['value']} ({f.get('valueLabel') or ''})" for f in state.get("facts") or [])
        text = brief.split("\n\n[사용자가 답한 사실]")[0] + "\n\n[사용자가 답한 사실]\n" + (facts or "- 없음")
        checks = verifying.checks_of(verifying.from_contract(state.get("analyses") or []), state.get("evidence") or {}, text_of)
        gold = goldset.load(set_dir / record["item"].partition("/")[2], goldset.load_rules(set_dir), record.get("variant") or None)
        traps = [str(t["id"]) for t in (gold.legal.get("traps") or [])]
        row = {"label": record["label"], "case": record["case"], "item": record["item"].partition("/")[2] + (f"@{record['variant']}" if record.get("variant") else ""), "checks": len(checks), "traps": traps,
               "used": [(c["authority"]["evidence_id"], c["authority"].get("use")) for c in checks]}  # fmt: skip
        if not checks:
            return {**row, "flagged": [], "error": None}
        try:
            return {**row, "flagged": [c for c in verifying.ask(services, text, checks, node="replay", agent="verifier") if c["verdict"] != "ok"], "error": None}
        except Exception as error:  # noqa: BLE001 - counted apart
            return {**row, "flagged": [], "error": f"{type(error).__name__}: {error}"[:200]}

    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            rows = list(pool.map(one, records))
    finally:
        manager.close()
    out = settings.data_dir / "evalruns" / set_dir.name / f"verifier-replay.{'+'.join(args.label)}.json"
    total = {"runs": len(rows), "withChecks": sum(1 for r in rows if r["checks"]), "flaggedRuns": sum(1 for r in rows if r["flagged"]), "flags": sum(len(r["flagged"]) for r in rows),
             "byVerdict": dict(Counter(f["verdict"] for r in rows for f in r["flagged"])), "errors": sum(1 for r in rows if r["error"]), "usd": round(spent["usd"], 3)}  # fmt: skip
    out.write_text(json.dumps({"verifier": part.candidate.id, "summary": total, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    for row in rows:
        for flag in row["flagged"]:
            print(f"  {row['label']} {row['item']} [{row['case'][-4:]}] {flag['analysis_id']} {flag['evidence_id']}: {flag['verdict']} — {flag['why_ko']}")
    print(f"실행 {total['runs']} (근거를 읽은 것 {total['withChecks']}) · 되돌렸을 실행 {total['flaggedRuns']} · 지적 {total['flags']} {total['byVerdict']} · 실패 {total['errors']} · 비용 ${total['usd']:.2f} → {out}")
    return 0


def summary(args: argparse.Namespace) -> int:
    """The saved answers counted again against the probe file as it is now (free: no model is called)."""
    probe, folder = load(), _out(CoreSettings())
    cases = {str(c["id"]): c for c in probe["cases"]}
    for path in sorted(folder.glob("*.json")):
        if path.name.startswith("verifier."):
            continue  # the verification agent's results: written with their summary
        data = json.loads(path.read_text(encoding="utf-8"))
        if path.name == "judge.json":
            data["summary"] = s = judge_summary(data["rows"], disputed(probe))
            print(f"{path.name}: 맞음/틀림 일치 {s['agree']} / {s['items']} · 틀린 쓰임 {s['wrong']}개 중 잡은 것 {s['caught']} (종류까지 같은 것 {s['sameKind']}) · 옳은 쓰임 {s['fine']}개 중 통과 {s['passed']} · 세지 않은 문항 {s['notCounted']}")
        else:
            for row in data["rows"]:
                row["allowed"], row["right"] = cases[row["id"]]["allowed"], allowed(cases[row["id"]], row["use"], row["decision"])
            rows = data["rows"]
            data["summary"] = s = {"cases": len(rows), "right": sum(1 for r in rows if r["right"]), "quoted": sum(1 for r in rows if r["quoted"]), "judgedOk": sum(1 for r in rows if r["judge"]["verdict"] == "ok"),
                                   "wrong": [r["id"] for r in rows if not r["right"]], "judgedWrong": {r["id"]: r["judge"]["verdict"] for r in rows if r["judge"]["verdict"] != "ok"}}  # fmt: skip
            print(f"{path.name}: 쓰임과 결론이 맞은 것 {s['right']} / {s['cases']} (틀린 것 {s['wrong']}) · 인용문 {s['quoted']} · 판정 모델이 맞다고 본 것 {s['judgedOk']} ({s['judgedWrong']})")
        data["probe"] = probe["version"]
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="판례 사용 시험 묶음")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("summary").set_defaults(run=summary)
    for name, function in (("check", check), ("judge", judge), ("analyst", analyst), ("verifier", verifier), ("replay", replay)):
        sub = commands.add_parser(name)
        sub.add_argument("--profile", help="단락을 읽을 색인과 분석가 · 검증 모델의 프로필 (기본 claude-api)")
        if name != "check":
            sub.add_argument("--model", default="gpt-5.4", help="판정 모델 (분석가와 다른 계열)")
            sub.add_argument("--yes", action="store_true", help="모델을 부른다")
        if name in ("analyst", "verifier"):
            sub.add_argument("--label", default="single" if name == "analyst" else "claims-v1", help="결과 파일의 이름")
        if name == "replay":
            sub.add_argument("--set", dest="set_name", default="privframe-rag-v1", help="평가셋")
            sub.add_argument("--label", action="append", required=True, help="조건의 이름 (runs/<이름>.jsonl, 여러 번 쓸 수 있다)")
        sub.set_defaults(run=function)
    args = parser.parse_args(argv)
    return int(args.run(args))


if __name__ == "__main__":
    sys.exit(main())
