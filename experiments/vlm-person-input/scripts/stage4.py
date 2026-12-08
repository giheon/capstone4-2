"""Stage 4 (stage4/README.md): B3 made the service default by the user's decision, the narrow JSON repair in the
service, and the R0n integration check.

    stage4.py images                 free: the service path of the new default (vlm.prompts independent-v2-boxed-crops)
                                     rebuilds every person request experiment B (R01–R04 · S01 · S04) and the
                                     confirmation (S02 · S05) sent as B3: same JPEG bytes, same prompt
    stage4.py replay                 free: the service's repair (vlm/client.py `_repaired`) over every stored V2 attempt,
                                     person and scene, in the service's cases and the experiments
    stage4.py run --yes [--turns 3]  paid: R01–R04 through the analyst with `privframe-eval run`, the old default
                                     (v3, B0) and the new one (v4, B3) in turn, until the cap
    stage4.py score                  free: the pre-fixed integration rules (stage4/README.md §3) over the two labels
    stage4.py run-fix --yes          paid: R01–R04 × 3 on the new default again after the cost-count and output-floor
                                     fixes (label person-input-b3-fix, stage4/README.md §8)
    stage4.py score-fix              free: the rules F1–F4 fixed before that run, and the comparison with B0 · B3

Outputs under DATA/stage4/. The runs are recorded like every evaluation run (data/evalruns/privframe-rag-v1/runs/).
"""
from __future__ import annotations

import argparse
import base64
import json
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

from common import DATA, StoredCase, dump, read, sha  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from privframe.core.infra.pipeline import load_catalog, load_profile, resolve  # noqa: E402
from privframe.core.infra.runtime import CostMeter, Services  # noqa: E402
from privframe.core.infra.settings import ROOT, CoreSettings  # noqa: E402
from privframe.core.video.vlm import Vision  # noqa: E402
from privframe.core.video.vlm import client as vlm_client  # noqa: E402
from privframe.core.video.vlm import linked as vlm_v2  # noqa: E402

OUT = DATA / "stage4"
SET = "privframe-rag-v1"
ITEMS = ("R01", "R02", "R03", "R04")
OLD, NEW = "service-yolo-plate-fusion-v3", "service-yolo-plate-fusion-v4"
LABELS = {"B0": "person-input-b0", "B3": "person-input-b3"}
PROFILES = {"B0": OLD, "B3": NEW}
RUNS_DIR = ROOT / "data" / "evalruns" / SET / "runs"
CAP = 16.0  # USD over both labels (stage4/README.md §4)


# ---------- images: the new default sends exactly what experiment B and the confirmation measured as B3 ----------

def _b3_calls() -> list[tuple[str, str, str, Path]]:
    """(video, case, person, stored call folder) of run 1 of every B3 call (the three runs share their input)."""
    out = []
    for stage in ("stage1", "stage3"):
        for key, row in read(DATA / stage / "calls.json").items():
            video, person, arm, run = key.split("/")
            if arm == "B3" and run == "1":
                out.append((video, row["case"], person, DATA / row["path"]))
    return out


def images() -> dict[str, Any]:
    settings = CoreSettings()
    profile = resolve(load_catalog(settings.pipeline_dir), load_profile(settings.pipeline_dir, NEW))
    rows = []
    cases: dict[str, StoredCase] = {}
    with tempfile.TemporaryDirectory() as tmp:
        for video, case_id, person, folder in _b3_calls():
            case = cases.get(case_id) or cases.setdefault(case_id, StoredCase(case_id))
            vision = Vision(Services(settings, profile, CostMeter(0)), case.asset, evidence_dir=Path(tmp) / case_id)
            sent: dict[str, Any] = {}

            def capture(slot, prompt, encoded, **_):
                sent.update(prompt=prompt, encoded=encoded)
                raise vlm_client.ModelCallError("captured, not sent")

            vision._ask_encoded = capture  # nothing leaves the machine
            vision.describe_person(case.persons[person], case.tracks)
            stored = read(folder / "input.json")
            mine = [sha(base64.b64decode(e)) for e in sent.get("encoded", [])]
            theirs = [image["sha256"] for image in stored["images"]]
            rows.append({"video": video, "person": person, "images": len(mine), "same_images": mine == theirs,
                         "same_prompt": sent.get("prompt") == stored["prompt"]})
    result = {"profile": NEW, "calls": len(rows), "all_same": all(r["same_images"] and r["same_prompt"] for r in rows), "rows": rows}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "images.json").write_text(dump(result), encoding="utf-8")
    return result


# ---------- replay: the service's repair over every stored V2 attempt ----------

def _folders() -> list[tuple[str, str, Path]]:
    out = []
    for kind in ("person", "scene"):
        out += [("service", kind, f) for f in sorted((ROOT / "data" / "cases").glob(f"*/perception/vlm_v2/{kind}/*/*"))]
        out += [("earlier", kind, f) for f in sorted((ROOT / "data" / "experiments" / "video").glob(f"**/perception/vlm_v2/{kind}/*/*"))]
    for stage, name in (("stage1", "B"), ("stage2", "A"), ("stage3", "C")):
        out += [(name, "person", f) for f in sorted((DATA / stage / "calls").glob("*/*/run*/person/*/*"))]
    return [(s, k, f) for s, k, f in out if (f / "attempts.jsonl").exists()]


def _schema(folder: Path) -> str | None:
    try:
        body = read(folder / "request-01.json").get("body") or {}
    except (OSError, ValueError):
        return None
    name = ((body.get("response_format") or {}).get("json_schema") or {}).get("name")
    return next((k for k in vlm_v2.ANSWERS if k.replace(".", "_") == name), None)


def _service_parse(schema: str, text: str, finish: str | None) -> tuple[bool, str]:
    try:
        vlm_v2.ANSWERS[schema].model_validate_json(text)
        return True, "strict"
    except ValidationError as error:
        result, kind = vlm_client._repaired(schema, vlm_client._Reply(text, str(finish), 0, 0, None), error)
        return (True, kind) if result is not None else (False, "rejected")


def replay() -> dict[str, Any]:
    attempts, calls = [], []
    for source, kind, folder in _folders():
        schema = _schema(folder)
        if schema is None:
            continue
        rows = [json.loads(line) for line in (folder / "attempts.jsonl").read_text(encoding="utf-8").splitlines()]
        old_final = new_final = None
        for a in rows:
            text, status = a.get("text"), a.get("status")
            ok, how = (False, status or "no-text") if status in {"provider_error", "refused"} or text is None else _service_parse(schema, text, a.get("finish"))
            old_ok = status == "accepted"
            attempts.append({"source": source, "kind": kind, "old_ok": old_ok, "new_ok": ok, "how": how})
            if old_ok and old_final is None:
                old_final = a["attempt"]
            if ok and new_final is None:
                new_final = a["attempt"]
        calls.append({"source": source, "kind": kind, "call": str(folder.relative_to(ROOT)), "old_final": old_final, "new_final": new_final})
    outcome = Counter()
    for c in calls:
        if c["old_final"] is not None:
            outcome[(c["kind"], c["source"], "same attempt" if c["new_final"] == c["old_final"] else "accepted earlier")] += 1
        else:
            outcome[(c["kind"], c["source"], "final failure saved" if c["new_final"] is not None else "still failed")] += 1
    result = {
        "attempts": len(attempts), "calls": len(calls),
        "by_kind": {k: {"attempts": sum(a["kind"] == k for a in attempts), "calls": sum(c["kind"] == k for c in calls)} for k in ("person", "scene")},
        "accepted_unchanged": sum(a["old_ok"] and a["new_ok"] for a in attempts),
        "accepted_now_rejected": sum(a["old_ok"] and not a["new_ok"] for a in attempts),
        "newly_accepted": sorted([[k, h, n] for (k, h), n in Counter((a["kind"], a["how"]) for a in attempts if not a["old_ok"] and a["new_ok"]).items()]),
        "call_outcomes": sorted([[*k, n] for k, n in outcome.items()]),
        "saved_calls": [c for c in calls if c["old_final"] is None and c["new_final"] is not None],
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "recovery-service.json").write_text(dump(result), encoding="utf-8")
    return result


# ---------- the R0n integration runs ----------

def _records(label: str) -> list[dict[str, Any]]:
    path = RUNS_DIR / f"{label}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path.exists() else []


def spent() -> float:
    return sum(float(r.get("costUsd") or 0) for label in LABELS.values() for r in _records(label))


def run(turns: int, first: int) -> int:
    for turn in range(first, first + turns):
        order = ("B0", "B3") if turn % 2 else ("B3", "B0")  # alternate which condition goes first
        for arm in order:
            done = {r["item"].split("/")[-1] for r in _records(LABELS[arm]) if r["turn"] == turn}
            todo = [i for i in ITEMS if i not in done]
            if not todo:
                continue
            if spent() >= CAP:
                print(f"상한 ${CAP} 도달 (${spent():.2f}) → 멈춤", flush=True)
                return 1
            command = ["uv", "run", "--no-sync", "privframe-eval", "run", *[f"{SET}/{i}" for i in todo], "--profile", PROFILES[arm],
                       "--label", LABELS[arm], "--turn-from", str(turn), "--repeat", "1", "--parallel", str(len(todo)),
                       "--max-usd", f"{max(0.0, CAP - spent()):.2f}", "--yes"]
            print(f"회차 {turn} · {arm} ({PROFILES[arm]}) · {', '.join(todo)} · 지금까지 ${spent():.2f}", flush=True)
            subprocess.run(command, cwd=ROOT, check=False)
    print(f"끝 · 합계 ${spent():.2f}", flush=True)
    return 0


# ---------- score: the pre-fixed rules (stage4/README.md §3) ----------

# line → better direction; the rules use these four from the run records (service/scoring.py LINES)
RULE_LINES = {"gold.result.exposure": "lower", "gold.result.over": "lower", "gold.analysis.mask": "higher", "gold.analysis.keep": "higher"}


def _person_failures(case_id: str) -> dict[str, Any]:
    """Persons whose description failed, and how each described person was depicted, from the case's own records."""
    base = ROOT / "data" / "cases" / case_id / "perception"
    ledger = {}
    for name in ("linked_people.json", "linked_more.json"):
        if (base / name).exists():
            ledger.update(read(base / name))
    attributes = {}
    for name in ("person_attributes.json", "person_attributes_more.json"):
        if (base / name).exists():
            attributes.update(read(base / name))
    recovered = 0
    for row in ledger.values():
        folder = ROOT / "data" / "cases" / case_id / row["request_dir"] if row.get("request_dir") else None
        if folder and (folder / "attempts.jsonl").exists():
            recovered += sum(bool(json.loads(line).get("recovered")) for line in (folder / "attempts.jsonl").read_text().splitlines())
    return {"described": len(ledger), "failed": sorted(pid for pid, row in ledger.items() if row.get("status") == "failed"),
            "depiction": {pid: (attributes.get(pid) or {}).get("depiction") for pid in sorted(ledger)},
            "age": {pid: (attributes.get(pid) or {}).get("age_band") for pid in sorted(ledger)}, "recovered_attempts": recovered}


def _call_key(event: dict[str, Any]) -> tuple[Any, ...]:
    return event.get("node"), event.get("tokensIn"), event.get("tokensOut"), event.get("cachedIn"), event.get("costUsd")


def _analyst(case_id: str) -> dict[str, Any]:
    """The analyst's model calls in the case's event log, each counted once.

    When an analyst reply is cut off inside a tool call, langchain's agent repairs it by replacing the whole
    message history (RemoveMessage(REMOVE_ALL_MESSAGES) + the history). The service's event bridge
    (core/infra/events.py `_message`) then reports every earlier AI message again, with new seq numbers, and
    adds its cost to the case total a second time. Seq numbers therefore do not identify a call; the call's
    tokens and cost do. `recorded_usd` is the case's own total, `replayed` the number of repeated reports."""
    path = ROOT / "data" / "cases" / case_id / "events.jsonl"
    seen, calls, recorded, replayed = set(), [], 0.0, 0
    for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else []:
        event = json.loads(line)
        if event.get("kind") != "llm":
            continue
        recorded += float(event.get("costUsd") or 0)
        key = _call_key(event)
        # only model replies come back through the replayed history; a tool's own model call (inspect_visual) is
        # reported once by the tool, and two of them can match in tokens and cost (eval_1208064149_ca58: two
        # inspect calls, both cut off at 3,000, 10 s apart)
        if key in seen and str(event.get("node", "")).endswith("/model"):
            replayed += 1
            continue
        seen.add(key)
        calls.append(event)
    analyst = [e for e in calls if e.get("node") == "legal_analyst/model"]
    return {"calls": len(analyst), "at_output_limit": sum(int(e.get("tokensOut") or 0) >= 6000 for e in analyst),
            "max_out": max((int(e.get("tokensOut") or 0) for e in analyst), default=0),
            "usd": round(sum(float(e.get("costUsd") or 0) for e in analyst), 4),
            "case_usd_once": round(sum(float(e.get("costUsd") or 0) for e in calls), 4),
            "case_usd_recorded": round(recorded, 4), "replayed": replayed}


def score() -> dict[str, Any]:
    runs = {arm: [r for r in _records(label) if r.get("variant") is None] for arm, label in LABELS.items()}
    by_video: dict[str, Any] = {}
    flags = []
    for item in ITEMS:
        rows = {arm: sorted((r for r in runs[arm] if r["item"].endswith("/" + item)), key=lambda r: r["turn"]) for arm in LABELS}
        video: dict[str, Any] = {"runs": {arm: [{"turn": r["turn"], "case": r["case"], "status": r["status"], "usd": r["costUsd"],
                                                 "lines": r.get("lines") or {}, "persons": _person_failures(r["case"]),
                                                 "analyst": _analyst(r["case"])} for r in rows[arm]] for arm in LABELS}}
        # I1 every B3 run completed
        incomplete = [r["case"] for r in rows["B3"] if r["status"] != "COMPLETED"]
        if incomplete:
            flags.append({"rule": "I1", "video": item, "cases": incomplete})
        # I2 the worst B3 run is not worse than the worst B0 run, line by line
        lines_out = {}
        for line, better in RULE_LINES.items():
            values = {arm: [r["lines"][line] for r in rows[arm] if r.get("lines") and r["lines"].get(line) is not None] for arm in LABELS}
            if not values["B0"] or not values["B3"]:
                lines_out[line] = {**values, "rule": "not scored"}
                continue
            worst = (max if better == "lower" else min)
            crossed = (worst(values["B3"]) > worst(values["B0"])) if better == "lower" else (worst(values["B3"]) < worst(values["B0"]))
            lines_out[line] = {**values, "worst_b0": worst(values["B0"]), "worst_b3": worst(values["B3"]), "crossed": crossed}
            if crossed:
                flags.append({"rule": "I2", "video": item, "line": line, "b0": values["B0"], "b3": values["B3"]})
        video["lines"] = lines_out
        # I3 the output checks pass in every B3 run (unless they did not in a B0 run either)
        checks = {arm: [(r.get("lines") or {}).get("gold.result.checks") for r in rows[arm]] for arm in LABELS}
        b0_floor = min((c for c in checks["B0"] if c is not None), default=1.0)
        if any(c is not None and c < min(1.0, b0_floor) for c in checks["B3"]):
            flags.append({"rule": "I3", "video": item, "checks": checks})
        video["checks"] = checks
        by_video[item] = video
    # I4 failed person descriptions: B3 not more than B0 over all runs
    failed = {arm: sum(len(p["persons"]["failed"]) for v in by_video.values() for p in v["runs"][arm]) for arm in LABELS}
    if failed["B3"] > failed["B0"]:
        flags.append({"rule": "I4", "failed": failed})
    counts = {arm: len(runs[arm]) for arm in LABELS}
    result = {"runs": counts, "complete": all(len(v["runs"][arm]) == 3 for v in by_video.values() for arm in LABELS),
              "failed_person_descriptions": failed, "flags": flags,
              "conclusion": "문제 없음" if not flags else "선을 넘은 것 있음", "by_video": by_video,
              "usd": {arm: round(sum(r["costUsd"] for r in runs[arm]), 4) for arm in LABELS},
              "usd_calls_once": {arm: round(sum(p["analyst"]["case_usd_once"] for v in by_video.values() for p in v["runs"][arm]), 4) for arm in LABELS},
              "runs_with_replayed_cost": {arm: [p["case"] for v in by_video.values() for p in v["runs"][arm] if p["analyst"]["replayed"]] for arm in LABELS}}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "integration.json").write_text(dump(result), encoding="utf-8")
    return result


# ---------- after the fixes (stage4/README.md §8): the new default again, with the cost count and the output floor fixed ----------

FIX_LABEL = "person-input-b3-fix"
FIX_CAP = 9.0  # USD for this label (stage4/README.md §8.2)
FIX_LIMIT = 16000  # the analyst's output floor after the fix (core/infra/llm.py CLAUDE_MAX_TOKENS)


def run_fix(turns: int) -> int:
    for turn in range(1, turns + 1):
        done = {r["item"].split("/")[-1] for r in _records(FIX_LABEL) if r["turn"] == turn}
        todo = [i for i in ITEMS if i not in done]
        used = sum(float(r.get("costUsd") or 0) for r in _records(FIX_LABEL))
        if not todo:
            continue
        if used >= FIX_CAP:
            print(f"상한 ${FIX_CAP} 도달 (${used:.2f}) → 멈춤", flush=True)
            return 1
        command = ["uv", "run", "--no-sync", "privframe-eval", "run", *[f"{SET}/{i}" for i in todo], "--profile", NEW,
                   "--label", FIX_LABEL, "--turn-from", str(turn), "--repeat", "1", "--parallel", str(len(todo)),
                   "--max-usd", f"{max(0.0, FIX_CAP - used):.2f}", "--yes"]
        print(f"회차 {turn} · {NEW} · {', '.join(todo)} · 지금까지 ${used:.2f}", flush=True)
        subprocess.run(command, cwd=ROOT, check=False)
    print(f"끝 · 합계 ${sum(float(r.get('costUsd') or 0) for r in _records(FIX_LABEL)):.2f}", flush=True)
    return 0


def _right(record: dict[str, Any]) -> bool:
    """Completed, and every mask/keep line the gold scores is 1 (all targets decided as the gold says)."""
    lines = record.get("lines") or {}
    scored = [lines[k] for k in ("gold.analysis.mask", "gold.analysis.keep") if lines.get(k) is not None]
    return record["status"] == "COMPLETED" and bool(scored) and all(v == 1.0 for v in scored)


def score_fix() -> dict[str, Any]:
    arms = {"B0": LABELS["B0"], "B3": LABELS["B3"], "B3-fix": FIX_LABEL}
    runs = {arm: [r for r in _records(label) if r.get("variant") is None] for arm, label in arms.items()}
    flags, by_video = [], {}
    for item in ITEMS:
        rows = {arm: sorted((r for r in runs[arm] if r["item"].endswith("/" + item)), key=lambda r: r["turn"]) for arm in arms}
        fixed = [{"turn": r["turn"], "case": r["case"], "status": r["status"], "usd": r["costUsd"], "lines": r.get("lines") or {},
                  "analyst": _analyst(r["case"])} for r in rows["B3-fix"]]
        for run_ in fixed:
            a = run_["analyst"]
            if a["replayed"] or abs(a["case_usd_recorded"] - a["case_usd_once"]) > 1e-6:  # F1 each call charged once
                flags.append({"rule": "F1", "case": run_["case"], "recorded": a["case_usd_recorded"], "once": a["case_usd_once"]})
            if a["max_out"] >= FIX_LIMIT:  # F2 no analyst reply cut off
                flags.append({"rule": "F2", "case": run_["case"], "max_out": a["max_out"]})
            if run_["status"] != "COMPLETED":  # F3 every run completes
                flags.append({"rule": "F3", "case": run_["case"], "status": run_["status"]})
            if (run_["lines"].get("gold.result.exposure") or 0) > 0:  # F4 nothing the gold masks is left visible
                flags.append({"rule": "F4", "case": run_["case"], "exposure": run_["lines"]["gold.result.exposure"]})
        by_video[item] = {"runs": fixed, "right": {arm: sum(_right(r) for r in rows[arm]) for arm in arms},
                          "analyst_calls": {arm: [_analyst(r["case"])["calls"] for r in rows[arm]] for arm in arms},
                          "max_out": {arm: [_analyst(r["case"])["max_out"] for r in rows[arm]] for arm in arms}}
    result = {"runs": {arm: len(runs[arm]) for arm in arms}, "flags": flags,
              "conclusion": "문제 없음" if not flags else "선을 넘은 것 있음",
              "right": {arm: sum(v["right"][arm] for v in by_video.values()) for arm in arms},
              "usd": {arm: round(sum(r["costUsd"] for r in runs[arm]), 4) for arm in arms},
              "usd_calls_once": {arm: round(sum(_analyst(r["case"])["case_usd_once"] for r in runs[arm]), 4) for arm in arms},
              "by_video": by_video}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "after-fix.json").write_text(dump(result), encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("images")
    sub.add_parser("replay")
    r = sub.add_parser("run")
    r.add_argument("--turns", type=int, default=3)
    r.add_argument("--first", type=int, default=1)
    r.add_argument("--yes", action="store_true")
    sub.add_parser("score")
    f = sub.add_parser("run-fix")
    f.add_argument("--turns", type=int, default=3)
    f.add_argument("--yes", action="store_true")
    sub.add_parser("score-fix")
    args = parser.parse_args()
    if args.cmd == "run-fix":
        if not args.yes:
            raise SystemExit("모델을 부릅니다(유료). --yes 를 붙여 다시 부르세요.")
        raise SystemExit(run_fix(args.turns))
    if args.cmd == "score-fix":
        result = score_fix()
        print(dump({k: v for k, v in result.items() if k != "by_video"}))
        print(dump({k: {x: v[x] for x in ("right", "analyst_calls", "max_out")} for k, v in result["by_video"].items()}))
        return
    if args.cmd == "images":
        result = images()
        print(dump({k: v for k, v in result.items() if k != "rows"}))
        bad = [r for r in result["rows"] if not (r["same_images"] and r["same_prompt"])]
        print("다른 것:", bad)
    elif args.cmd == "replay":
        result = replay()
        print(dump({k: v for k, v in result.items() if k != "saved_calls"}))
    elif args.cmd == "run":
        if not args.yes:
            raise SystemExit("모델을 부릅니다(유료). --yes 를 붙여 다시 부르세요.")
        raise SystemExit(run(args.turns, args.first))
    else:
        result = score()
        print(dump({k: v for k, v in result.items() if k != "by_video"}))


if __name__ == "__main__":
    main()
