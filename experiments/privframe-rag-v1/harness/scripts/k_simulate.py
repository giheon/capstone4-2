"""Design 44 stage 1: the K checks run on saved runs, without a model (free).

For every run of the labels: the submission the format check accepted (the finalize call whose result is
"제출이 접수됨."), the record of the tool results before it, and the stored questions and evidence register of the
case. Prints how often each check would have sent that submission back and writes the gaps per run to
44-records/metrics/k-simulate.<labels>.jsonl.

What it cannot say: what the analyst would have done after a returned submission. It only tells how often the
device would fire on the runs as they were.

Usage (repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/harness/scripts/k_simulate.py LABEL [LABEL ...]
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

from privframe.core.analyst.agents import controls
from privframe.core.infra.settings import CoreSettings
from privframe.service.runner import RunManager

SET = "privframe-rag-v1"
OUT = Path(__file__).resolve().parents[1] / "44-records" / "metrics"
ACCEPTED = "제출이 접수됨."


def accepted_submission(events: list[dict]) -> tuple[str, dict] | None:
    results = {e.get("call"): str(e.get("text") or e.get("summary") or "") for e in events if e.get("kind") == "tool.result" and e.get("tool") == "finalize"}
    for event in events:
        if event.get("kind") == "tool.call" and event.get("tool") == "finalize" and results.get(event.get("call")) == ACCEPTED:
            args = event.get("args")
            return event["call"], (json.loads(args) if isinstance(args, str) else args)
    return None


def main(labels: list[str]) -> None:
    settings = CoreSettings()
    manager = RunManager(settings)
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for label in labels:
        for line in (settings.data_dir / "evalruns" / SET / "runs" / f"{label}.jsonl").read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            run = json.loads(line)
            case = manager.get(run["case"])
            state = manager.state(case)
            events = [json.loads(x) for x in (case.dir / "events.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
            item = run["item"].split("/")[-1] + (f"@{run['variant']}" if run.get("variant") else "")
            found = accepted_submission(events)
            if found is None:
                rows.append({"label": label, "item": item, "turn": run["turn"], "case": run["case"], "accepted": False})
                continue
            call, submission = found
            record = controls.record_from_events(events, state.get("questions") or [], state.get("evidence") or {}, until=call)
            gaps = controls.check(submission, record)
            rows.append({"label": label, "item": item, "turn": run["turn"], "case": run["case"], "accepted": True, "gaps": [g.wire() for g in gaps]})
    path = OUT / f"k-simulate.{'+'.join(labels)}.jsonl"
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    for label in labels:
        mine = [r for r in rows if r["label"] == label and r["accepted"]]
        fired = Counter(check for r in mine for check in {g["check"] for g in r["gaps"]})
        anyone = sum(1 for r in mine if r["gaps"])
        kinds = Counter(g.get("kind") for r in mine for g in r["gaps"] if g["check"] == "K3")
        print(f"{label}: 접수된 제출 {len(mine)} · 하나라도 걸림 {anyone} ({anyone / len(mine):.2f}) · K1 {fired['K1']} · K2 {fired['K2']} · K3 {fired['K3']} (K3 항목: {dict(kinds)})")
        for r in mine:
            if r["gaps"]:
                print("   ", r["item"], r["turn"], [g["check"] + ":" + g["text"][:90] for g in r["gaps"]])
    print("written", path)


if __name__ == "__main__":
    main(sys.argv[1:])
