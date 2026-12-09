"""Design 38 §6.3: the records of each run, completed and checked (free: reads the case folders and checkpoints).

For every run of the given labels:
1. messages: the analyst's whole conversation, taken from its checkpoints (the legal_analyst namespace), is written to
   <case>/analyst/messages.jsonl: one message per line, whole, with tool calls, ids, stop reason and usage.
2. inputs: every model call of the analyst read the messages before its reply; their hash is worked out again from
   messages.jsonl and compared with the hash the llm event recorded when the call was made (core/infra/events.py).
3. checklist: every record the plan asks for is there (first model input with the arm's system prompt, the responder's
   calls, the search trace for each search, the frames and replies of each re-look, the llm event fields, the score).
Writes 38-records/measurement/checklist.json (one row per run, the failed checks named) and prints the failures.

Usage (repository root): uv run --no-sync python experiments/privframe-rag-v1/analyst-m3/scripts/m3_records.py <label> [<label> ...]
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
from paths import CASES, RUNS  # noqa: E402

MEASUREMENT = HERE.parent / "38-records" / "measurement"
ANALYST_NS = "legal_analyst:"


def conversation(saver: Any, case_id: str) -> list[Any]:
    """The analyst's messages at its last checkpoint (the longest list of the newest namespace)."""
    best: tuple[str, int, list[Any]] | None = None
    for snapshot in saver.list({"configurable": {"thread_id": case_id}}):
        ns = snapshot.config["configurable"].get("checkpoint_ns", "")
        messages = (snapshot.checkpoint.get("channel_values") or {}).get("messages")
        if not ns.startswith(ANALYST_NS) or messages is None:
            continue
        key = (snapshot.checkpoint["ts"], len(messages))
        if best is None or key > (best[0], best[1]):
            best = (snapshot.checkpoint["ts"], len(messages), messages)
    return best[2] if best else []


def as_row(message: Any) -> dict[str, Any]:
    meta = getattr(message, "response_metadata", None) or {}
    return {
        "type": message.type, "id": message.id, "name": getattr(message, "name", None), "content": message.content,
        "toolCalls": getattr(message, "tool_calls", None) or None, "toolCallId": getattr(message, "tool_call_id", None), "status": getattr(message, "status", None),
        "additional": getattr(message, "additional_kwargs", None) or None, "usage": getattr(message, "usage_metadata", None),
        "stop": meta.get("stop_reason") or meta.get("finish_reason"), "provider": meta.get("provider"), "model": meta.get("model_name") or meta.get("model"),
        "generation": meta.get("id") if str(meta.get("id") or "").startswith("gen-") else None,  # OpenRouter: the provider is looked up by this id (providers.py)
    }  # fmt: skip


def export(saver: Any, case_id: str) -> list[Any]:
    messages = conversation(saver, case_id)
    folder = CASES / case_id / "analyst"
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "messages.jsonl").open("w", encoding="utf-8") as out:
        for message in messages:
            out.write(json.dumps(as_row(message), ensure_ascii=False, default=str) + "\n")
    return messages


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def check(record: dict[str, Any], messages: list[Any], pinned: dict[str, str]) -> dict[str, Any]:
    from privframe.core.infra.events import _messages_sha

    directory = CASES / record["case"]
    events = [json.loads(line) for line in (directory / "events.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    failed: list[str] = []
    info: dict[str, Any] = {}
    first_path = directory / "analyst" / "first-model-input.json"
    if not first_path.exists():
        failed.append("first-model-input 없음")
    else:
        first = json.loads(first_path.read_text(encoding="utf-8"))
        info["rules"] = first.get("rules")
        system = first.get("system_content") or ""  # a list of blocks when the prompt is marked for caching
        system = system if isinstance(system, str) else "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in system)
        info["systemSha"] = sha(system)[:16]
        info["humanSha"] = sha(str(first.get("human_text") or ""))[:16]
        info["observationSha"] = first.get("observation_text_sha256", "")[:16]
        rules = (record.get("overrides") or {}).get("analyst.rules")
        if first.get("rules") != rules:
            failed.append(f"규칙 다름 {first.get('rules')} ≠ {rules}")
        if rules in pinned and info["systemSha"] != pinned[rules]:
            failed.append(f"시스템 문구 해시 다름 {info['systemSha']} ≠ {pinned[rules]}")
    # the responder: one recorded call per round answered from the card
    rounds = sum(1 for e in events if e.get("kind") == "resume" and str(e.get("summary") or "").startswith("Q"))
    io = directory / "responder-io.jsonl"
    io_rows = len(io.read_text(encoding="utf-8").splitlines()) if io.exists() else 0
    info["questionRounds"], info["responderCalls"] = rounds, io_rows
    if rounds and io_rows < rounds:
        failed.append(f"응답기 기록 {io_rows} < 질문 묶음 {rounds}")
    # searches: one trace line per search that ran
    ran = [m for m in messages if m.type == "tool" and m.name == "search_law" and (m.additional_kwargs or {}).get("chunks") is not None]
    trace = directory / "analyst" / "retrieval-trace.jsonl"
    traced = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines()] if trace.exists() else []
    info["searches"], info["traced"] = len(ran), len(traced)
    if {m.tool_call_id for m in ran} != {t.get("call") for t in traced}:
        failed.append(f"검색 기록 불일치 (검색 {len(ran)} · 기록 {len(traced)})")
    # re-looks: frames, prompt and the model's replies for each
    looks = [m for m in messages if m.type == "tool" and m.name == "inspect_visual"]
    folders = sorted((directory / "analyst" / "inspect").glob("*")) if (directory / "analyst" / "inspect").exists() else []
    whole = [f for f in folders if (f / "request.json").exists() and (f / "result.json").exists() and list(f.glob("image-*.jpg"))]
    info["inspections"], info["inspectRecords"] = len(looks), len(whole)
    if len(whole) < len([m for m in looks if "볼 수 있는 프레임이 없습니다" not in str(m.content)]):
        failed.append(f"재확인 기록 {len(whole)} < 재확인 {len(looks)}")
    # the analyst's model calls: the new fields, and the input hash worked out again from the messages
    calls = [e for e in events if e.get("kind") == "llm" and e.get("node") == "legal_analyst/model"]  # not the vision model inside inspect_visual
    info["modelCalls"] = len(calls)
    missing = [e.get("seq") for e in calls if not e.get("ms") or not e.get("stop") or not e.get("inputSha") or not e.get("messagesIn")]
    if missing:
        failed.append(f"llm 이벤트 필드 없음 {len(missing)}건")
    by_id = {m.id: i for i, m in enumerate(messages) if m.type == "ai"}
    mismatched = 0
    for event in calls:
        at = by_id.get(event.get("messageId"))
        if at is None or _messages_sha(messages[:at]) != event.get("inputSha"):
            mismatched += 1
    info["inputMismatch"] = mismatched
    if mismatched:
        failed.append(f"호출 입력 재구성 불일치 {mismatched}/{len(calls)}")
    info["maxOut"] = max((int(e.get("tokensOut") or 0) for e in calls), default=0)
    info["maxIn"] = max((int(e.get("tokensIn") or 0) for e in calls), default=0)
    info["maxMs"] = max((int(e.get("ms") or 0) for e in calls), default=0)
    info["providers"] = sorted({str(e.get("provider")) for e in calls if e.get("provider")})
    info["stops"] = sorted({str(e.get("stop")) for e in calls})
    if not (directory / "score.json").exists():
        failed.append("score.json 없음")
    return {"label": record["label"], "item": record["item"].split("/", 1)[1] + (f"@{record['variant']}" if record.get("variant") else ""), "turn": record["turn"], "case": record["case"], "status": record["status"], "failed": failed, **info}


def pinned_prompts() -> dict[str, str]:
    from privframe.core.analyst.agents import casework_m1

    return {rid: sha(rules.prompt)[:16] for rid, rules in casework_m1.RULESETS.items()}


def main(labels: list[str]) -> int:
    from privframe.core.infra.settings import CoreSettings
    from privframe.service.runner import RunManager

    manager = RunManager(CoreSettings(), recover=False)  # reads only: a measurement may be running beside it
    pinned = pinned_prompts()
    rows = []
    try:
        for label in labels:
            for line in (RUNS / f"{label}.jsonl").read_text(encoding="utf-8").splitlines():
                if line.strip():
                    record = json.loads(line)
                    rows.append(check(record, export(manager.saver, record["case"]), pinned))
    finally:
        manager.close()
    # the same video gives every run the same first message
    by_video: dict[str, set[str]] = {}
    for row in rows:
        by_video.setdefault(row["item"].split("@")[0], set()).add(row.get("humanSha", ""))
    for row in rows:
        if len(by_video[row["item"].split("@")[0]]) > 1:
            row["failed"].append("같은 영상의 첫 메시지 해시가 여럿")
    MEASUREMENT.mkdir(parents=True, exist_ok=True)
    out = MEASUREMENT / f"checklist.{'+'.join(labels)}.json"
    out.write_text(json.dumps({"labels": labels, "firstMessageByVideo": {k: sorted(v) for k, v in by_video.items()}, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    bad = [r for r in rows if r["failed"]]
    print(f"실행 {len(rows)} · 점검 실패 {len(bad)} → {out}")
    for row in bad:
        print(f"  {row['label']} {row['item']} {row['turn']} {row['case']}: {' / '.join(row['failed'])}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
