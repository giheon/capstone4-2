"""Verify saved analyst calls using the Inspector reader. Run from the repository root."""

import json
from collections import Counter
from pathlib import Path

from privframe.service.model_history import model_history


def jsonlines(path):
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def inspect_experiment(records, cases):
    case_ids = {row["case"] for path in records.rglob("*.jsonl") for row in jsonlines(path) if row.get("case")}
    if not case_ids:
        raise ValueError(f"실험 기록을 찾을 수 없습니다: {records}")
    counts = Counter(cases=len(case_ids))
    for case_id in sorted(case_ids):
        directory = cases / case_id
        events = list(jsonlines(directory / "events.jsonl"))
        detailed = json.loads((directory / "case.json").read_text())["meta"].get("fullRecords") is True
        for event in events:
            if event["kind"] != "llm" or event.get("node") != "legal_analyst/model":
                continue
            seq = event["seq"]
            history = model_history(cases / "checkpoints.sqlite", case_id, events, seq, detailed=detailed)
            counts["calls"] += 1
            if detailed and event.get("inputSha"):
                assert len(history["messages"]) == event["messagesIn"] and not history["inputAmbiguous"], (case_id, seq)
                counts["checkpointInputs"] += 1
            else:
                assert not history["messages"], (case_id, seq)
            if detailed and event.get("messageId"):
                assert history["reply"] and not history["replyAmbiguous"], (case_id, seq)
                counts["checkpointReplies"] += 1
            else:
                assert history["reply"] is None, (case_id, seq)
            if not history["messages"] and not history["reply"]:
                assert all(item["seq"] < seq for item in history["related"]), (case_id, seq)
                counts["relatedOnly" if history["related"] else "noEarlierContext"] += 1
    return dict(counts)


if __name__ == "__main__":
    root = Path("experiments/privframe-rag-v1")
    groups = ("analyst-m1/36-records", "analyst-m2/37-records", "harness/44-records", "harness/45-records")
    results = {group: inspect_experiment(root / group, Path("data/cases")) for group in groups}
    print(json.dumps(results, indent=2))
