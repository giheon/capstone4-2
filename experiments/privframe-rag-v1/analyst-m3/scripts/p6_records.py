"""Design 39 §7.3 (record checklist) and §3.1 C4 in the runs: every record each run must have, checked by code
(free: the case folders and checkpoints).

For every run of the given labels: design 38's checks (m3_records.check: the first model input carries the arm's rules
and its pinned system prompt, one responder record per question round, one trace line per search, the re-look records,
the llm event fields and every model call's input rebuilt from messages.jsonl with the same hash, score.json), and
design 39's: the first message of each video has the same hash as in design 38's measurement (the observation held
fixed), the rule-metric line exists with no gold leak and every given evidence placed in a tool result, and the export
folder holds every file of §7.2.

The analyst's messages are written to <case>/analyst/messages.jsonl only for the runs of design 39 (labels m3-p6* and
m3s-p6*); a design 38 run keeps the file it has.
Writes 39-records/measurement/checklist.<labels>.json.

Usage (repository root): uv run --no-sync python experiments/privframe-rag-v1/analyst-m3/scripts/p6_records.py <label> [...]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
LABELS = sys.argv[1:]
sys.argv = sys.argv[:1]
sys.path.insert(0, str(HERE))
import m3_records  # noqa: E402
import p6_common as pc  # noqa: E402

FIRST_38 = pc.R38 / "measurement" / "checklist.m3-m2a+m3-p1+m3-p2+m3-p3+m3-p4+m3-p5.json"
EXPORT_FILES = ("transcript.md", "timeline.json", "evidence.json", "questions.json", "submissions.json", "judges.json", "rules.json")


def ours(label: str) -> bool:
    return label.startswith(("m3-p6", "m3s-p6"))


def main() -> int:
    from privframe.core.infra.settings import CoreSettings
    from privframe.service.runner import RunManager

    first_38 = {k: set(v) for k, v in json.loads(FIRST_38.read_text(encoding="utf-8"))["firstMessageByVideo"].items()}
    manager = RunManager(CoreSettings(), recover=False)
    pinned = m3_records.pinned_prompts()
    rows: list[dict[str, Any]] = []
    try:
        for label in LABELS:
            rule_path = pc.R39 / "analysis" / "rules" / f"{label}.jsonl"
            rule_lines = {json.loads(x)["case"]: json.loads(x) for x in rule_path.read_text(encoding="utf-8").splitlines() if x.strip()} if rule_path.exists() else {}
            for rec in pc.records(label):
                messages = m3_records.export(manager.saver, rec["case"]) if ours(label) else m3_records.conversation(manager.saver, rec["case"])
                row = m3_records.check(rec, messages, pinned)
                video = rec["name"].split("@")[0]
                if row.get("humanSha") not in first_38.get(video, set()):
                    row["failed"].append(f"첫 메시지 해시가 38과 다름 ({row.get('humanSha')} ∉ {sorted(first_38.get(video, set()))})")
                line = rule_lines.get(rec["case"])
                if line is None:
                    row["failed"].append("규칙 지표 줄 없음 (p6_rules.py)")
                else:
                    if not line["leak"]["ok"]:
                        row["failed"].append(f"정답 유출 {line['leak']}")
                    if line["unplaced"]:
                        row["failed"].append(f"도구 결과에 없는 근거 {line['unplaced']}")
                folder = pc.R39 / "runs" / label / f"{rec['name']}-t{rec['turn']}"
                if ours(label) or folder.exists():
                    lacking = [f for f in EXPORT_FILES if not (folder / f).exists()]
                    if lacking:
                        row["failed"].append(f"내보내기 파일 없음 {lacking}")
                rows.append(row)
    finally:
        manager.close()
    out = pc.R39 / "measurement" / f"checklist.{'+'.join(LABELS)}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"labels": LABELS, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    bad = [r for r in rows if r["failed"]]
    print(f"실행 {len(rows)} · 점검 실패 {len(bad)} → {out}")
    for r in bad:
        print(f"  {r['label']} {r['item']} {r['turn']} {r['case']}: {' / '.join(r['failed'])}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
