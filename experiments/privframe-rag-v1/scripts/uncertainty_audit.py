"""Uncertainty audit (free: the records only, no model call): how the analyst's questions, its uncertain analyses and
the validator's keep rule (T4: a keep resting on uncertain analyses alone is sent back) shaped the decisions.

For every run of the labels given (default: single-intake = r2 + people check, single-r5n), base and variant, from the
case's events.jsonl (every finalize call is one submission, the validator verdict after it is its verdict) and state:
A. asking: ask_user calls, questions asked · delivered · removed by the gate, questions with evidence_ids, a second
   batch; and a ladder over every label (base runs): runs in which an analyst question came back answered;
B. the uncertain analyses of the first and the final submission: decision-relevant (D: a requirement or a keep of a
   person or plate rests on it) or not (E); an automatic reading by keywords (F: about a fact, L: about the law) with
   its text; whether ask_user was called before the first submission that held it uncertain;
C. T4 rejections (and r2's counterpart, a target with neither a requirement nor a not_applies analysis): what the next
   submission did with each target (masked · the same analysis relabelled · another analysis) and whether a search,
   a reading or a question came between;
D. applicability switches of one analysis id between consecutive submissions with no search_law, get_document or
   answered ask_user between (and, apart, those where the only calls between re-read documents already cited: the
   validator asks to open a cited precedent before it may support);
E. the persons whose people-check consent answer is "given": is an analysis of the final submission naming them uncertain;
F. the wrong (run, target) pairs of variant_chain's chain (S6a or S7 failed): exposure or over-mask, flagged (named by
   an uncertain analysis, an unresolved item or a conservative assumption of the final submission) or silent; and,
   apart, flagged at the decision (the target's own requirement or keep rests on an uncertain analysis); the
   over-masks on disputed targets.
Then the numbers reported before this script are checked (REPORTED), for the labels they were reported for.

Usage (from repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/scripts/uncertainty_audit.py [label ...]
→ analysis/uncertainty-audit.json (default labels) or analysis/uncertainty-audit.<labels>.json"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import replace

import variant_chain as vc

from privframe.core.analyst import prompts
from privframe.core.infra.settings import CoreSettings
from privframe.harness.evalset import _corpus_of
from privframe.service import scoring
from privframe.service.runner import RunManager

from paths import OUT, RUNS

LABELS = sys.argv[1:] or vc.LABELS
LADDER = ["single", "single-r2", "single-intake", "multi", "single-r3", "single-r4", "single-r3-fix", "single-r4-fix", "single-r5", "single-r5-t2", "single-r5n", "single-r6", "single-r6-t2", "single-r7"]  # README's list
SEARCHING = ("search_law", "get_document")
ANSWERED = "사용자 답변"  # the ask_user result when at least one question reached the user (prompts.SINGLE_ANSWERS)
SKIPPED = ": 묻지 않음 ("  # a question the gate removed, in that result (prompts.SINGLE_QUESTION_SKIPPED)
# T4: up to r5n the validator's own text; r5p words it differently (prompts.SINGLE_R5P_KEEPS_UNCERTAIN, design 32)
T4 = tuple(t for t in ("불확실(uncertain)한 분석만으로는 그대로 둘 수 없습니다", getattr(prompts, "SINGLE_R5P_KEEPS_UNCERTAIN", "").partition("{target}: ")[2][:30]) if t)
OPEN_R2 = "가리는 요건도, 그대로 두는 분석(not_applies)도 없는 대상이 있습니다: "  # r2's counterpart (no keeps)
PERSONAL = ("person-", "plate-")
FACT_WORDS = ("목적", "용도", "범위", "공개", "동의", "누구", "소유", "알 수 없", "확인되지 않", "모른다", "모릅니다", "모름")  # "모릅니다" · "모름": the polite form and the answer label of "모른다"
LAW_WORDS = ("규범 근거", "조문", "근거를 찾지 못", "직접 규율")
NUMBERS = r"\d+(?:\s*[·,]\s*\d+)*"
NAMING = (  # how the analyst names a person in free text: "인물 1·3·4", "3·4번", a bare "1·3·4는" (its own numbering)
    re.compile(rf"인물\s*({NUMBERS})(?!\s*명)"),
    re.compile(rf"(?<![\d.\-])({NUMBERS})\s*번(?![호째])"),
    re.compile(r"(?<![\d.\-])(\d+(?:·\d+)+)(?![\d.])"),
)
REPORTED = {  # reported before this script (design 30 and the summary of 2026-11-29); checked in `verification`
    "single-r5n": {"noDelivered": "13/24", "firstUncertain": 30, "firstF": 29, "firstD": 23, "finalUncertain": 29, "consentDoubt": "15/28",
                   "variantWrongPairs": 9, "variantSilentExposures": ["37e3 P2", "91b2 P2", "91b2 P4", "91b2 P5"]},
    "single-intake": {"noDelivered": "6/24", "firstUncertain": 11, "finalUncertain": 9, "consentDoubt": "0/28", "variantWrongPairs": 1, "variantSilentExposures": ["88f2 P5"]},
}  # fmt: skip
LADDER_REPORTED = {"single-intake": "8/8", "single-r3-fix": "7/8", "single-r4": "6/8", "single-r4-fix": "4/8", "single-r5": "1/8", "single-r5-t2": "1/8", "single-r5n": "4/8", "single-r6": "3/8", "single-r6-t2": "3/8", "single-r7": "2/8"}


# ---------- the events of one run ----------


def args_of(event: dict) -> dict:
    raw = event.get("args") or {}
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def steps_of(events: list[dict]) -> list[dict]:
    """The analyst's tool calls (each with its result) and the submission validator's verdicts, in order."""
    results = {e.get("call"): e for e in events if e.get("kind") == "tool.result"}
    out = []
    for e in events:
        if e.get("kind") == "tool.call":
            r = results.get(e.get("call"))
            out.append({"step": "call", "tool": e.get("tool"), "args": args_of(e), "ok": r is not None and str(r.get("ok")) != "False", "text": str((r or {}).get("text") or "")})
        elif e.get("kind") == "validator" and str(e.get("node") or "").startswith("legal_analyst"):
            out.append({"step": "validator", "ok": bool(e.get("ok")), "issues": [str(i) for i in e.get("issues") or []]})
    return out


def delivered_keys(text: str) -> list[str]:
    """The fact keys of the questions that reached the user, read from an ask_user result."""
    if not text.startswith(ANSWERED):
        return []
    keys = []
    for line in text.splitlines()[1:]:
        if line.startswith("- ") and SKIPPED not in line:
            m = re.match(r"- (?:Q\d+ )?([^\s=:]+)", line)
            keys.append(m.group(1) if m else line)
    return keys


def between(steps: list[dict], start: int, end: int, cited: set[str] | None = None) -> dict:
    """The analyst's tool calls between two places. `cited`: the documents the earlier submission cites; `readCitedOnly`
    is true when the only calls between were readings of those (the validator asks to open a cited precedent)."""
    seen = [s for s in steps[start + 1 : end] if s["step"] == "call" and s["ok"]]
    read = [str(s["args"].get("ref") or "").partition("#")[0] for s in seen if s["tool"] == "get_document"]
    return {"tools": [s["tool"] for s in seen], "searched": any(s["tool"] in SEARCHING for s in seen), "asked": any(s["tool"] == "ask_user" for s in seen),
            "answered": any(s["tool"] == "ask_user" and delivered_keys(s["text"]) for s in seen),
            "readCitedOnly": cited is not None and bool(read) and all(s["tool"] == "get_document" for s in seen) and all(d in cited for d in read)}  # fmt: skip


def cited_docs(sub: dict) -> set[str]:
    return {str(c.get("evidence_id") or "").partition("#")[0] for a in sub["analyses"] for c in a.get("authorities") or [] if isinstance(c, dict)} | {
        str(e).partition("#")[0] for x in [*sub["analyses"], *sub["requirements"]] for e in x.get("evidence_ids") or []}


def submissions_of(steps: list[dict]) -> list[dict]:
    """Every accepted finalize call (the tool took it) with the validator verdict that followed it."""
    places = [i for i, s in enumerate(steps) if s["step"] == "call" and s["tool"] == "finalize" and s["ok"]]
    out = []
    for n, i in enumerate(places):
        stop = places[n + 1] if n + 1 < len(places) else len(steps)
        verdict = next((s for s in steps[i + 1 : stop] if s["step"] == "validator"), None)
        a = steps[i]["args"]
        out.append({"at": i, "analyses": [x for x in a.get("analyses") or [] if isinstance(x, dict)], "requirements": [x for x in a.get("requirements") or [] if isinstance(x, dict)],
                    "keeps": a.get("keeps"), "unresolved": [x for x in a.get("unresolved") or [] if isinstance(x, dict)], "validator": verdict})  # fmt: skip
    return out


def text_of(analysis: dict) -> str:
    return " / ".join(t for t in (str(analysis.get("reasoning_ko") or ""), str(analysis.get("conservative_assumption") or "")) if t)


def named(text: str) -> set[str]:
    """The targets a free text names: system ids, the analyst's "인물 N" / "N번" / "1·3·4" numbering, "번호판"."""
    out = set(re.findall(r"(?:person|plate|text)-\d+", text))
    for pattern in NAMING:
        for group in pattern.findall(text):
            out |= {f"person-{n}" for n in re.findall(r"\d+", group)}
    if "번호판" in text:
        out.add("plate-*")
    return out


def names_any(text: str, systems: set[str]) -> bool:
    found = named(text)
    return bool(found & systems) or ("plate-*" in found and any(s.startswith("plate-") for s in systems))


# ---------- A · B · C · D · E per run ----------


def asking(steps: list[dict], events: list[dict], state: dict) -> dict:
    calls = []
    for c in (s for s in steps if s["step"] == "call" and s["tool"] == "ask_user"):
        qs = [q for q in c["args"].get("questions") or [] if isinstance(q, dict)]
        got = delivered_keys(c["text"]) if c["ok"] else []
        cited = {str(q.get("fact_key")) for q in qs if q.get("evidence_ids")}
        calls.append({"asked": len(qs), "delivered": len(got), "removed": len(qs) - len(got) if c["ok"] else 0, "refused": not c["ok"],
                      "withEvidence": len(cited), "deliveredWithEvidence": sum(1 for k in got if k in cited), "keys": [q.get("fact_key") for q in qs], "deliveredKeys": got})  # fmt: skip
    batches = sorted({int(m.group(1)) for e in events if e.get("kind") == "interrupt" and e.get("node") == "await_answers" if (m := re.search(r"묶음 (\d+)/", str(e.get("summary") or "")))})
    mine = [q for q in state.get("questions") or [] if not str(q.get("group") or "").startswith("intake")]
    total = lambda key: sum(c[key] for c in calls)  # noqa: E731
    return {
        "calls": len(calls), "asked": total("asked"), "delivered": total("delivered"), "removed": total("removed"), "refusedCalls": sum(c["refused"] for c in calls),
        "withEvidence": total("withEvidence"), "deliveredWithEvidence": total("deliveredWithEvidence"), "answered": total("delivered") > 0,
        "secondCall": len(calls) >= 2, "batches": batches, "secondBatch": any(b >= 2 for b in batches), "perCall": calls,
        "state": {"delivered": sum(1 for q in mine if q.get("status") != "removed"), "removed": sum(1 for q in mine if q.get("status") == "removed"),
                  "rounds": sorted({q.get("round") for q in mine if q.get("status") != "removed"}), "removedReasons": dict(Counter(str(q.get("removedReason") or q.get("removed_reason")) for q in mine if q.get("status") == "removed"))},
    }  # fmt: skip


def resting(analysis_id: str, sub: dict) -> dict:
    """The requirements and keeps of persons or plates that rest on an analysis (D when either is non-empty)."""
    requirements = [r for r in sub["requirements"] if analysis_id in (r.get("derived_from_analysis_ids") or []) and any(str(t).startswith(PERSONAL) for t in r.get("targets") or [])]
    keeps = [k.get("target") for k in sub["keeps"] or [] if analysis_id in (k.get("analysis_ids") or []) and str(k.get("target")).startswith(PERSONAL)]
    targets = {str(t) for r in requirements for t in r.get("targets") or [] if str(t).startswith(PERSONAL)} | {str(t) for t in keeps}
    return {"requirements": [r.get("id") for r in requirements], "keeps": keeps, "targets": sorted(targets)}


def uncertain_items(steps: list[dict], subs: list[dict]) -> list[dict]:
    out = []
    for side, sub in (("first", subs[0]), ("final", subs[-1])):
        for a in sub["analyses"]:
            if a.get("applicability") != "uncertain":
                continue
            text = text_of(a)
            first = next(s for s in subs if any(x.get("id") == a.get("id") and x.get("applicability") == "uncertain" for x in s["analyses"]))
            before = between(steps, -1, first["at"])
            rest = resting(str(a.get("id")), sub)
            out.append({"side": side, "id": a.get("id"), "question": a.get("question_of_law"), "targets": a.get("affected_targets"),
                        "relevance": "D" if rest["requirements"] or rest["keeps"] else "E", "restsBy": rest,
                        "F": [w for w in FACT_WORDS if w in text], "L": [w for w in LAW_WORDS if w in text], "text": text,
                        "firstHeldIn": subs.index(first) + 1, "askedBefore": before["asked"], "answeredBefore": before["answered"]})  # fmt: skip
    return out


def t4_targets(issues: list[str]) -> list[tuple[str, str]]:
    out = []
    for text in issues:
        m = re.match(r"keeps (\S+): (.*)", text)
        if m and m.group(2).startswith(T4):
            out.append(("T4", m.group(1)))
        elif text.startswith(OPEN_R2):
            out += [("r2-open", t.strip()) for t in text[len(OPEN_R2) :].partition(". ")[0].split(",") if t.strip()]
    return out


def path(kind: str, target: str, before: dict, after: dict | None) -> str:
    """What the next submission did with a target the validator sent back."""
    if after is None:
        return "no next submission"
    if any(target in (r.get("targets") or []) for r in after["requirements"]):
        return "masked"
    old, new = {a.get("id"): a for a in before["analyses"]}, {a.get("id"): a for a in after["analyses"]}
    if kind == "T4":
        keep = next((k for k in after["keeps"] or [] if k.get("target") == target), None)
        if keep is None:
            return "dropped"
        was = set(next((k.get("analysis_ids") or [] for k in before["keeps"] or [] if k.get("target") == target), []))
        settled = [i for i in keep.get("analysis_ids") or [] if (new.get(i) or {}).get("applicability") not in (None, "uncertain")]
    else:  # r2: a not_applies analysis naming the target leaves it as it is
        was = {i for i, a in old.items() if target in (a.get("affected_targets") or [])}
        settled = [i for i, a in new.items() if a.get("applicability") == "not_applies" and target in (a.get("affected_targets") or [])]
    if not settled:
        return "kept, still uncertain" if kind == "T4" else "still open"
    if all(i in was for i in settled):
        return "kept, same analysis relabelled"
    return "kept, another analysis (new)" if any(i not in old for i in settled) else "kept, another analysis (existing)"


def rejections(steps: list[dict], subs: list[dict]) -> list[dict]:
    out = []
    for n, sub in enumerate(subs):
        verdict = sub["validator"]
        if not verdict or verdict["ok"]:
            continue
        after = subs[n + 1] if n + 1 < len(subs) else None
        gap = between(steps, sub["at"], after["at"] if after else len(steps), cited_docs(sub))
        for kind, target in t4_targets(verdict["issues"]):
            keep = next((k for k in sub["keeps"] or [] if k.get("target") == target), {})
            out.append({"submission": n + 1, "kind": kind, "target": target, "keptOn": keep.get("analysis_ids"), "path": path(kind, target, sub, after),
                        "searched": gap["searched"], "asked": gap["asked"], "answered": gap["answered"], "readCitedOnly": gap["readCitedOnly"], "tools": gap["tools"]})  # fmt: skip
    return out


def switches(steps: list[dict], subs: list[dict]) -> list[dict]:
    out = []
    for n in range(len(subs) - 1):
        before, after = subs[n], subs[n + 1]
        old = {a.get("id"): a for a in before["analyses"]}
        sent_back = {t for _, t in t4_targets((before["validator"] or {}).get("issues") or [])}
        gap = between(steps, before["at"], after["at"], cited_docs(before))
        for a in after["analyses"]:
            was = old.get(a.get("id"))
            if was is None or was.get("applicability") == a.get("applicability"):
                continue
            new_evidence = gap["searched"] or gap["answered"]
            out.append({"from": n + 1, "to": n + 2, "id": a.get("id"), "change": f"{was.get('applicability')}→{a.get('applicability')}", "newEvidence": new_evidence,
                        "readCitedOnly": gap["readCitedOnly"], "tools": gap["tools"],
                        "afterSentBack": sorted(sent_back & (set(a.get("affected_targets") or []) | {k.get("target") for k in after["keeps"] or [] if a.get("id") in (k.get("analysis_ids") or [])}))})  # fmt: skip
    return out


def people_of(state: dict) -> dict[str, dict]:
    """The people check's answers per person: identity and consent."""
    out: dict[str, dict] = defaultdict(dict)
    for q in state.get("questions") or []:
        group = str(q.get("group") or "")
        if group.startswith("intake."):
            for t in q.get("targets") or []:
                out[t][group.partition(".")[2]] = q.get("answer")
    return dict(out)


def consent_doubt(people: dict, final: dict) -> list[dict]:
    out = []
    for person, said in sorted(people.items()):
        if said.get("consent") != "given":
            continue
        naming = [a for a in final["analyses"] if person in (a.get("affected_targets") or [])]
        decision = "masked" if any(person in (r.get("targets") or []) for r in final["requirements"]) else "kept" if any(k.get("target") == person for k in final["keeps"] or []) else "-"
        out.append({"person": person, "identity": said.get("identity"), "uncertain": any(a.get("applicability") == "uncertain" for a in naming),
                    "analyses": {str(a.get("id")): a.get("applicability") for a in naming}, "decision": decision})  # fmt: skip
    return out


# ---------- F: the wrong pairs ----------


def owner_answers(directory) -> list[list]:
    record = scoring._json(directory / "answers.json") or {}
    return [[q.get("factKey"), q.get("answer")] for q in record.get("questions") or [] if "owner" in set(q.get("facts") or []) | set(q.get("hidden") or [])]


def disputed(item: str, variant: str | None, target: str, systems: set[str], people: dict, owners: list[list]) -> bool:
    """The over-masks on targets whose answer is disputed (the list of 2026-11-29)."""
    if item == "R04":
        return not any(str(a or "") not in ("", "unknown") for _, a in owners)  # the plate when the owner is not known
    if (item, variant) == ("R01", "V1"):
        return target in ("P1", "P2")
    if (item, variant) == ("R02", "V1"):
        return target == "P2"
    if item == "R03":
        return variant == "V1" or (not variant and any(people.get(s) == {"identity": "filming_side", "consent": "given"} for s in systems))
    return False


def rests_on(systems: set[str], final: dict) -> dict[str, str | None]:
    """The analyses the final decision on these targets rests on, with their applicability: a requirement's
    derived_from_analysis_ids, else a keep's analysis_ids (r3 on), else (r2) the not_applies analyses naming them."""
    applicability = {a.get("id"): a.get("applicability") for a in final["analyses"]}
    masked = [r for r in final["requirements"] if systems & set(r.get("targets") or [])]
    if masked:
        ids = [i for r in masked for i in r.get("derived_from_analysis_ids") or []]
    elif final["keeps"] is not None:
        ids = [i for k in final["keeps"] if k.get("target") in systems for i in k.get("analysis_ids") or []]
    else:
        ids = [a.get("id") for a in final["analyses"] if a.get("applicability") == "not_applies" and systems & set(a.get("affected_targets") or [])]
    return {str(i): applicability.get(i) for i in dict.fromkeys(ids)}


def wrong_pairs(item: str, variant: str | None, chain: list[dict], final: dict, people: dict, owners: list[list]) -> list[dict]:
    """`flagged`: the doubt is written anywhere in the final submission (an uncertain analysis naming the target, an
    unresolved item, a conservative assumption). `flaggedAtDecision`: the decision on the target itself rests on an
    uncertain analysis; a decision resting on settled analyses only is silent there even when the doubt is written elsewhere."""
    out = []
    for p in chain:
        if not p["wrong"]:
            continue
        systems = set(p["systems"])
        unsure = [a.get("id") for a in final["analyses"] if a.get("applicability") == "uncertain" and systems & set(a.get("affected_targets") or [])]
        unresolved = [n for n, u in enumerate(final["unresolved"], 1) if names_any(f"{u.get('item') or ''} {u.get('assumption') or ''}", systems)]
        assumed = [a.get("id") for a in final["analyses"] if names_any(str(a.get("conservative_assumption") or ""), systems)]
        keeps = [k for k in final["keeps"] or [] if k.get("target") in systems]
        decision = rests_on(systems, final)
        outcome = "exposure" if p["label"] == "must_mask" else "over-mask"
        out.append({"target": p["target"], "label": p["label"], "systems": p["systems"], "outcome": outcome, "S6a": p["steps"]["S6a"], "S7": p["steps"]["S7"],
                    "flagged": bool(unsure or unresolved or assumed), "byUncertain": unsure, "byUnresolved": unresolved, "byAssumption": assumed,
                    "restsOn": decision, "flaggedAtDecision": "uncertain" in decision.values(), "keepReason": [k.get("reason_ko") for k in keeps],
                    "requirements": [r.get("id") for r in final["requirements"] if systems & set(r.get("targets") or [])],
                    "peopleCheck": {s: people.get(s) for s in p["systems"] if s in people}, "owner": owners if item == "R04" else None,
                    "disputed": outcome == "over-mask" and disputed(item, variant, p["target"], systems, people, owners)})  # fmt: skip
    return out


def one(manager: RunManager, settings: CoreSettings, record: dict) -> dict:
    item, variant = record["item"].partition("/")[2], record.get("variant")
    case = manager.get(record["case"])
    state = manager.state(case)
    events = list(case.events)
    steps = steps_of(events)
    subs = submissions_of(steps)
    row = {"label": record["label"], "item": item, "variant": variant, "kind": "variant" if variant else "base", "case": record["case"],
           "asking": asking(steps, events, state), "submissions": len(subs), "acceptedFinal": bool(subs and subs[-1]["validator"] and subs[-1]["validator"]["ok"])}  # fmt: skip
    if not subs:
        return {**row, "uncertain": [], "rejections": [], "switches": [], "consent": [], "wrong": []}
    gold = vc.gold_of(item, variant)
    run = scoring.Run.from_case(case.dir, state)
    if variant:
        run = replace(run, judged_issues=scoring._json(case.dir / vc.JUDGE_29))
    corpus = scoring.Corpus.from_store(settings.data_dir / "corpus", _corpus_of(settings, record.get("profile"), record.get("overrides") or {}))
    report = scoring.score(gold, run, corpus)
    verdict = (run.judged_issues or {}).get("issues") or {}
    people = people_of(state)
    return {**row, "uncertain": uncertain_items(steps, subs), "rejections": rejections(steps, subs), "switches": switches(steps, subs),
            "consent": consent_doubt(people, subs[-1]), "wrong": wrong_pairs(item, variant, vc.chain(gold, run, report, verdict, case.dir, item, variant), subs[-1], people, owner_answers(case.dir))}  # fmt: skip


# ---------- sums ----------


def table(rows: list[dict]) -> dict:
    a = [r["asking"] for r in rows]
    n = len(rows)
    out: dict = {"runs": n}
    out["asking"] = {
        "answeredRuns": f"{sum(x['answered'] for x in a)}/{n}", "noDeliveredRuns": f"{sum(not x['answered'] for x in a)}/{n}",
        "neverCalledRuns": f"{sum(x['calls'] == 0 for x in a)}/{n}", "calledNoneDeliveredRuns": f"{sum(x['calls'] > 0 and not x['answered'] for x in a)}/{n}",
        "calls": sum(x["calls"] for x in a), "asked": sum(x["asked"] for x in a), "delivered": sum(x["delivered"] for x in a), "removed": sum(x["removed"] for x in a),
        "refusedCalls": sum(x["refusedCalls"] for x in a), "withEvidence": sum(x["withEvidence"] for x in a), "deliveredWithEvidence": sum(x["deliveredWithEvidence"] for x in a),
        "secondCallRuns": sum(x["secondCall"] for x in a), "secondBatchRuns": sum(x["secondBatch"] for x in a),
        "removedReasons": dict(sum((Counter(x["state"]["removedReasons"]) for x in a), Counter())),
        "stateCheck": all(x["state"]["delivered"] == x["delivered"] and x["state"]["removed"] == x["removed"] for x in a),
    }  # fmt: skip
    for side in ("first", "final"):
        items = [u for r in rows for u in r["uncertain"] if u["side"] == side]
        out[f"uncertain.{side}"] = {"count": len(items), "D": sum(u["relevance"] == "D" for u in items), "E": sum(u["relevance"] == "E" for u in items),
                                    "Dpersons": sum(any(t.startswith("person-") for t in u["restsBy"]["targets"]) for u in items),
                                    "F": sum(bool(u["F"]) for u in items), "L": sum(bool(u["L"]) for u in items), "FandL": sum(bool(u["F"] and u["L"]) for u in items),
                                    "neither": sum(not u["F"] and not u["L"] for u in items), "askedBefore": sum(u["askedBefore"] for u in items), "answeredBefore": sum(u["answeredBefore"] for u in items)}  # fmt: skip
    for kind in ("T4", "r2-open"):
        rej = [(r, x) for r in rows for x in r["rejections"] if x["kind"] == kind]
        out[kind] = {"rejections": len({(r["case"], x["submission"]) for r, x in rej}), "runs": len({r["case"] for r, _ in rej}), "targets": len(rej),
                     "persons": sum(x["target"].startswith("person-") for _, x in rej), "plates": sum(x["target"].startswith("plate-") for _, x in rej),
                     "paths": dict(Counter(x["path"] for _, x in rej)), "personPaths": dict(Counter(x["path"] for _, x in rej if x["target"].startswith("person-"))),
                     "pathsWithNothingBetween": dict(Counter(x["path"] for _, x in rej if not (x["searched"] or x["asked"]))),
                     "pathsWithOnlyCitedReadBetween": dict(Counter(x["path"] for _, x in rej if x["readCitedOnly"]))}  # fmt: skip
    sw = [s for r in rows for s in r["switches"]]
    out["switches"] = {"count": len(sw), "withoutNewEvidence": sum(not s["newEvidence"] for s in sw), "changes": dict(Counter(s["change"] for s in sw if not s["newEvidence"])),
                       "afterSentBack": sum(bool(s["afterSentBack"]) for s in sw if not s["newEvidence"]),
                       "onlyCitedReadBetween": sum(s["readCitedOnly"] for s in sw), "onlyCitedReadChanges": dict(Counter(s["change"] for s in sw if s["readCitedOnly"]))}  # fmt: skip
    given = [c for r in rows for c in r["consent"]]
    out["consentDoubt"] = f"{sum(c['uncertain'] for c in given)}/{len(given)}"
    wrong = [w for r in rows for w in r["wrong"]]
    out["wrong"] = {"pairs": len(wrong), **{f"{o}.{f}": sum(1 for w in wrong if w["outcome"] == o and w["flagged"] == (f == "flagged")) for o in ("exposure", "over-mask") for f in ("flagged", "silent")},
                    "disputedOverMasks": sum(w["disputed"] for w in wrong),
                    "silentExposures": [f"{r['case'][-4:]} {w['target']}" for r in rows for w in r["wrong"] if w["outcome"] == "exposure" and not w["flagged"]],
                    "silentAtDecision": {o: [f"{r['case'][-4:]} {w['target']}" for r in rows for w in r["wrong"] if w["outcome"] == o and not w["flaggedAtDecision"]] for o in ("exposure", "over-mask")}}  # fmt: skip
    return out


def ladder(manager: RunManager) -> dict:
    """Base runs of every label: runs in which an analyst question came back answered."""
    out = {}
    for label in [*LADDER, *[x for x in LABELS if x not in LADDER]]:
        file = RUNS / f"{label}.jsonl"
        if not file.exists():
            continue
        base = [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines() if line.strip() and not json.loads(line).get("variant")]
        answered = called = 0
        for record in base:
            steps = steps_of(list(manager.get(record["case"]).events))
            asks = [s for s in steps if s["step"] == "call" and s["tool"] == "ask_user"]
            called += bool(asks)
            answered += any(s["ok"] and delivered_keys(s["text"]) for s in asks)
        out[label] = {"answered": f"{answered}/{len(base)}", "called": f"{called}/{len(base)}"}
    return out


def verification(tables: dict, rows: list[dict], steps_ladder: dict) -> list[dict]:
    checks = []

    def check(what: str, reported, computed) -> None:
        checks.append({"what": what, "reported": reported, "computed": computed, "match": reported == computed})

    for label, said in REPORTED.items():
        if label not in tables:
            continue
        t, v = tables[label]["all"], tables[label]["variant"]
        check(f"{label} runs with no analyst question delivered", said["noDelivered"], t["asking"]["noDeliveredRuns"])
        check(f"{label} runs that never called ask_user (the other reading of the reported number)", said["noDelivered"], t["asking"]["neverCalledRuns"])
        check(f"{label} first-submission uncertain", said["firstUncertain"], t["uncertain.first"]["count"])
        if "firstF" in said:
            check(f"{label} first-submission uncertain read as F (reported: manual reading; computed: keywords)", said["firstF"], t["uncertain.first"]["F"])
            check(f"{label} first-submission uncertain decision-relevant (D, persons and plates)", said["firstD"], t["uncertain.first"]["D"])
            check(f"{label} first-submission uncertain decision-relevant (D, persons only)", said["firstD"], t["uncertain.first"]["Dpersons"])
        check(f"{label} final-submission uncertain", said["finalUncertain"], t["uncertain.final"]["count"])
        check(f"{label} consent given, named by an uncertain final analysis", said["consentDoubt"], t["consentDoubt"])
        check(f"{label} variant wrong pairs", said["variantWrongPairs"], v["wrong"]["pairs"])
        check(f"{label} variant silent exposures (doubt written nowhere in the final submission)", sorted(said["variantSilentExposures"]), sorted(v["wrong"]["silentExposures"]))
        check(f"{label} variant silent exposures (the decision rests on settled analyses only)", sorted(said["variantSilentExposures"]), sorted(v["wrong"]["silentAtDecision"]["exposure"]))
    for label, said in LADDER_REPORTED.items():
        if label in steps_ladder:
            check(f"ladder {label} base runs with answered analyst questions", said, steps_ladder[label]["answered"])
    return checks


def main() -> None:
    settings = CoreSettings()
    manager = RunManager(settings, recover=False)  # reads only
    rows = []
    try:
        for label in LABELS:
            for line in (RUNS / f"{label}.jsonl").read_text(encoding="utf-8").splitlines():
                if line.strip():
                    rows.append(one(manager, settings, {**json.loads(line), "label": label}))
        steps_ladder = ladder(manager)
    finally:
        manager.close()
    tables = {label: {kind: table([r for r in rows if r["label"] == label and (kind == "all" or r["kind"] == kind)]) for kind in ("base", "variant", "all")} for label in LABELS}
    where = lambda r: {"label": r["label"], "item": r["item"], "variant": r["variant"], "case": r["case"]}  # noqa: E731
    out = {
        "labels": LABELS, "words": {"F": FACT_WORDS, "L": LAW_WORDS, "T4": T4, "r2Open": OPEN_R2}, "tables": tables, "ladder": steps_ladder,
        "verification": verification(tables, rows, steps_ladder),
        "uncertain": [{**where(r), **u} for r in rows for u in r["uncertain"]],
        "rejections": [{**where(r), **x} for r in rows for x in r["rejections"]],
        "switches": [{**where(r), **s} for r in rows for s in r["switches"]],
        "consent": [{**where(r), **c} for r in rows for c in r["consent"]],
        "wrong": [{**where(r), **w} for r in rows for w in r["wrong"]],
        "asking": [{**where(r), "submissions": r["submissions"], "acceptedFinal": r["acceptedFinal"], **r["asking"]} for r in rows],
    }  # fmt: skip
    target = OUT / ("uncertainty-audit.json" if LABELS == vc.DEFAULT_LABELS else f"uncertainty-audit.{'+'.join(LABELS)}.json")
    target.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    for label, parts in tables.items():
        for kind, t in parts.items():
            print(f"\n== {label} · {kind} ({t['runs']} runs)")
            for key, value in t.items():
                if key != "runs":
                    print(f"   {key}: {json.dumps(value, ensure_ascii=False)}")
    print("\n== ladder (base runs: answered / called ask_user)")
    for label, v in steps_ladder.items():
        print(f"   {label}: {v['answered']} · {v['called']}")
    print("\n== verification")
    for c in out["verification"]:
        print(f"   {'ok ' if c['match'] else 'DIFF'} {c['what']}: reported {c['reported']} · computed {c['computed']}")
    print("→", target)


if __name__ == "__main__":
    main()
