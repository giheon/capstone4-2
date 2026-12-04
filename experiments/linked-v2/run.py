"""Run the normal case graph through the first live analyst reply, preserving each attempt."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import subprocess
import tarfile
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from langchain_core.callbacks import BaseCallbackHandler
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from langsmith import tracing_context
from privframe.core.infra.artifacts import ArtifactStore

from dataset import LOCAL_YOLO_STUDY, ROOT, context, inventory, read, upload, write


def now():
    return datetime.now(timezone.utc).isoformat()


class FirstReplyReceived(BaseException):
    """Stop the experiment before any subsequent analyst tool or model call."""


class PreparedYoloInputs(ArtifactStore):
    """Only restore the four steps computed in this experiment's detector pass."""

    steps = {
        "make_proxy": ("proxy", ["proxy.mp4"]),
        "detect_track": (
            "detect",
            ["perception/segments.json", "perception/tracks.json"]
            + [
                f"perception/yolo-api/{name}"
                for name in ("models.json", "batches.jsonl", "samples.jsonl", "track-map.json")
            ],
        ),
        "group_identities": ("persons", ["perception/persons.json"]),
        "ocr": ("texts", ["perception/texts.json"]),
    }

    def __init__(self, directory, row):
        super().__init__(directory / "artifacts")
        self.prepared = directory / "_prepare" / row["id"]
        receipt = read(self.prepared / "ready.json")
        if receipt["sha256"] != row["sha256"]:
            raise ValueError("Prepared YOLO source SHA-256 disagrees with the registered video")
        self.keys = {step: receipt["perception"][channel]["key"] for step, (channel, _) in self.steps.items()}
        self.restored = {}

    def restore(self, step, key, workdir):
        if step not in self.steps:
            return None
        if key != self.keys[step]:
            raise ValueError(f"{step}: prepared key {self.keys[step]} differs from runtime key {key}")
        record = super().restore(step, key, workdir)
        required = self.steps[step][1]
        if not record or set(required) != set(record["files"]):
            raise ValueError(f"{step}: incomplete fresh detector artifact {key}")
        digests = {}
        for name in required:
            with (workdir / name).open("rb") as restored, (self.prepared / name).open("rb") as original:
                digest = hashlib.file_digest(restored, "sha256").hexdigest()
                if digest != hashlib.file_digest(original, "sha256").hexdigest():
                    raise ValueError(f"{step}: restored {name} differs from the detector execution")
                digests[name] = digest
        self.restored[step] = {"key": key, "files_sha256": digests}
        return record

    def store(self, *args, **kwargs):
        pass  # All later steps execute live and write their evidence directly into the attempt.


class Receipt(BaseCallbackHandler):
    run_inline = True
    raise_error = True

    def __init__(self, directory):
        self.folder = directory / "analyst"
        self.run_id = None

    def on_chat_model_start(self, serialized, messages, *, run_id, **kwargs):
        path = self.folder / "first-model-input.json"
        if self.run_id or not path.is_file():
            return
        text = read(path)["human_text"]
        humans = [msg for batch in messages for msg in batch if msg.type == "human"]
        if not humans or humans[0].text != text:
            return
        self.run_id = run_id
        write(
            self.folder / "model-start.json",
            {
                "run_id": str(run_id),
                "at": now(),
                "human_text_sha256": hashlib.sha256(text.encode()).hexdigest(),
                "messages": [[msg.model_dump(mode="json") for msg in batch] for batch in messages],
            },
        )

    def on_llm_end(self, response, *, run_id, **kwargs):
        if self.run_id == run_id:
            write(
                self.folder / "model-reply.json",
                {"run_id": str(run_id), "at": now(), "result": response.model_dump(mode="json")},
            )
            raise FirstReplyReceived()


def provenance(output, profile_id="baseline-v2"):
    files = sorted(
        p
        for base in ("backend/src/privframe", "configs/pipeline", "experiments/linked-v2")
        for p in (ROOT / base).rglob("*")
        if p.is_file() and p.suffix in {".py", ".yaml", ".json", ".md"}
    )
    if profile_id == LOCAL_YOLO_STUDY:
        files.extend(sorted((ROOT / "experiments/yolo-api").glob("tracking_off*.py")))
    files += [ROOT / "uv.lock", ROOT / "pyproject.toml"]
    inputs = {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in files}
    signature = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()
    directory = output
    if (output / "source.tar.gz").exists():
        directory = output / "revisions" / signature[:16]
        previous = read(output / "provenance.json")
        if previous["baseline"] != profile_id:
            raise ValueError("Select a different output directory for this detector profile")
        if previous.get("inputs_sha256") == signature:
            directory = output
    record = directory / "provenance.json"
    if record.exists():
        return str(record.relative_to(output))
    directory.mkdir(parents=True, exist_ok=True)
    archive = directory / "source.tar.gz"
    with tarfile.open(archive, "x:gz") as bundle:
        for path in files:
            bundle.add(path, arcname=str(path.relative_to(ROOT)), recursive=False)
    with archive.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    write(
        record,
        {
            "inputs_sha256": signature,
            "created": now(),
            "git_head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
            "git_dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT)),
            "source_archive": archive.name,
            "source_sha256": digest,
            "versions": {
                p: importlib.metadata.version(p)
                for p in ("langgraph", "langchain", "langchain-anthropic", "av", "torch", "rfdetr")
            },
            "baseline": profile_id,
            "overrides": ({"vlm.prompts": "linked-v2", "perception.tracker": "botsort"}
                          if profile_id == LOCAL_YOLO_STUDY else {"vlm.prompts": "linked-v2"}),
            "service_profile": "service-yolo" if profile_id == LOCAL_YOLO_STUDY else profile_id,
            "test_scope": "through first live analyst reply",
            "intake": "skip unanswered",
            "identity": "unknown",
        },
    )

    return str(record.relative_to(output))


def run_one(row, output, code_record, repeat=False, profile_id="baseline-v2", prepared_from=None):
    from privframe.core.workflow.graph import build_case_graph

    folder = output / "videos" / row["id"]
    if (
        not repeat
        and (folder / "latest.json").is_file()
        and read(folder / "latest.json")["status"] == "received"
    ):
        return
    attempt = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:6]
    case = folder / attempt
    ctx = context(row, case, linked=True, profile_id=profile_id)
    if (
        ctx.services.is_fixture("vlm.scene")
        or ctx.services.is_fixture("vlm.person")
        or ctx.services.is_fixture("llm.analyst")
    ):
        raise RuntimeError("This study requires live providers")
    receipt = Receipt(case)
    graph = build_case_graph(InMemorySaver())
    config = {"configurable": {"thread_id": uuid.uuid4().hex}, "callbacks": [receipt], "recursion_limit": 400}
    start = now()
    status = {
        "id": row["id"],
        "attempt": attempt,
        "source": row,
        "code_record": code_record,
        "profile": profile_id,
        "start": start,
        "status": "running",
    }
    write(case / "run.json", status)
    print(row["id"], attempt, "started", flush=True)
    try:
        if profile_id == "service-yolo":
            ctx.artifacts = PreparedYoloInputs(prepared_from, row)
        with tracing_context(enabled=False), (case / "events.jsonl").open("x", encoding="utf-8") as stream:
            arg = upload(row)
            answered = set()
            while True:
                for scope, kind, event in graph.stream(
                    arg, config, context=ctx, stream_mode=["custom", "updates"], subgraphs=True
                ):
                    if kind == "custom" and event.get("kind") == "state":
                        stream.write(
                            json.dumps({"at": now(), "scope": scope, **event}, ensure_ascii=False) + "\n"
                        )
                        stream.flush()
                snapshot = graph.get_state(config)
                interrupts = [i for task in snapshot.tasks for i in task.interrupts]
                if len(interrupts) != 1:
                    raise RuntimeError(f"Graph stopped before first analyst receipt: {snapshot.next}")
                pending = interrupts[0]
                if pending.id in answered:
                    raise RuntimeError(f"Previously answered interrupt remained pending: {pending.id}")
                answered.add(pending.id)
                event = pending.value
                if snapshot.next == ("await_identity",) and event["payload"] == "identity":
                    answer = "unknown"
                elif snapshot.next == ("await_intake",) and event["payload"] == "questions":
                    answer = {}
                else:
                    raise RuntimeError(f"Unexpected interrupt before analyst receipt: {snapshot.next}")
                stream.write(
                    json.dumps({"at": now(), "interrupt": event, "test_answer": answer}, ensure_ascii=False)
                    + "\n"
                )
                stream.flush()
                arg = Command(resume={pending.id: answer})
    except FirstReplyReceived:
        status["status"] = "received"
        if (
            isinstance(ctx.artifacts, PreparedYoloInputs)
            and ctx.artifacts.restored.keys() != ctx.artifacts.steps.keys()
        ):
            status.update(status="failed", error_type="IncompletePreparedInputs")
    except Exception as exc:
        status.update(status="failed", error_type=type(exc).__name__)
        write(case / "error.json", {"traceback": traceback.format_exc()})
    finally:
        if isinstance(ctx.artifacts, PreparedYoloInputs):
            write(
                case / "prepared-inputs.json",
                {
                    "source": str(
                        ctx.artifacts.prepared.relative_to(ROOT)
                        if ctx.artifacts.prepared.is_relative_to(ROOT)
                        else ctx.artifacts.prepared
                    ),
                    "source_sha256": row["sha256"],
                    "restored": ctx.artifacts.restored,
                },
            )
        status.update(end=now(), metered_usd=ctx.services.cost.spent)
        write(case / "run.json", status)
        write(folder / "latest.json", status)
        print(row["id"], status["status"], case, flush=True)
    return status["status"]


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("output", type=Path)
    cli.add_argument("--ids", nargs="*")
    cli.add_argument("--workers", type=int, default=2)
    cli.add_argument("--profile", choices=["baseline-v2", "service-yolo"], default="baseline-v2")
    cli.add_argument(
        "--wait-prepared", action="store_true", help="run alongside dataset.py; wait for detection/OCR caches"
    )
    cli.add_argument(
        "--prepared-from", type=Path, help="output directory of a separate dataset.py preparation"
    )
    cli.add_argument(
        "--repeat",
        action="store_true",
        help="repeat the selected IDs with new live calls and keep each attempt",
    )
    args = cli.parse_args()
    if args.profile == "service-yolo" and not args.prepared_from:
        cli.error("service-yolo requires --prepared-from with this experiment's fresh detector artifacts")
    if args.repeat and not args.ids:
        cli.error("--repeat requires explicit video IDs")
    output = args.output.resolve()
    rows = inventory()
    write(output / "inventory.json", rows)
    code_record = provenance(output, args.profile)
    pending = (
        [row for row in rows if row["id"] in args.ids]
        if args.ids
        else [row for row in rows if row["registered"]]
    )
    if args.ids and set(args.ids) != {r["id"] for r in pending}:
        cli.error("Unknown dataset ID")
    failed = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        jobs = {}
        while pending or jobs:
            for row in list(pending):
                if len(jobs) == args.workers:
                    break
                prep = (args.prepared_from or output) / "_prepare" / row["id"]
                if args.wait_prepared and not (prep / "ready.json").exists():
                    if (prep / "failure.json").exists():
                        pending.remove(row)
                        failed.append(row["id"])
                    continue
                prepared_from = args.prepared_from.resolve() if args.prepared_from else None
                jobs[
                    pool.submit(run_one, row, output, code_record, args.repeat, args.profile, prepared_from)
                ] = row["id"]
                pending.remove(row)
            for job, video in list(jobs.items()):
                if job.done():
                    if job.result() == "failed":
                        failed.append(video)
                    del jobs[job]
            if pending or jobs:
                time.sleep(1)
    if failed:
        raise SystemExit("Failed videos: " + ", ".join(failed))


if __name__ == "__main__":
    main()
