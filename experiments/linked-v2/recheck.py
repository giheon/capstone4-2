"""Replay final deterministic selection, identity resolution and observation projection from real calls."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tarfile
import tempfile
from collections import Counter
from fractions import Fraction
from pathlib import Path
from types import ModuleType

from langgraph.runtime import Runtime

from dataset import ROOT, context, read, write
from privframe.core.analyst.linked_observations import LAYOUT, project
from privframe.core.contracts import PersonGroup, Proxy, VideoAsset
from privframe.core.video.observations import linked_observations
from privframe.core.video import nodes
from privframe.core.video.observations import understanding as views
from privframe.core.video.io import probe
from privframe.core.video.analysis.person.identity import apply_identity_answer

SCOPE = [
    "Replay prominence top six and present6 with the real captured descriptions; stop on any newly needed call.",
    "Rebuild scene/person manifests from the archived request, response and JPEGs; reassemble canonical tracking, OCR and links.",
    "Compare the pre-answer identity revision and replay the actual recorded answers with current code.",
    "Compare first-dispatch observation text, field-to-message pointers and audit-only paths byte-for-byte or by JSON value.",
    "Original detections, JPEG generation, provider request options (including token budgets), retries, VLM inference and the analyst response are held fixed; this does not verify transport equivalence.",
]


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def value_hash(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode())


def versions(root, record):
    provenance_file = root / record
    provenance = read(provenance_file)
    archive = provenance_file.parent / provenance["source_archive"]
    archive_hash = file_hash(archive)
    if archive_hash != provenance["source_sha256"]:
        raise ValueError("source.tar.gz disagrees with provenance.json")
    old, new = {}, {}
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            name = member.name
            if not member.isfile() or not (
                name.startswith(("backend/src/privframe/", "configs/pipeline/"))
                or name in ("pyproject.toml", "uv.lock")
            ):
                continue
            old[name] = sha256(tar.extractfile(member).read())
            new[name] = file_hash(ROOT / name) if (ROOT / name).is_file() else None
    for base in ("backend/src/privframe", "configs/pipeline"):
        for path in (ROOT / base).rglob("*"):
            name = str(path.relative_to(ROOT))
            if path.is_file() and path.suffix in {".py", ".yaml", ".json", ".md"} and name not in new:
                new[name] = file_hash(path)
    return {
        "code_record": record,
        "archive_path": str(archive.relative_to(root)),
        "source_archive_sha256": archive_hash,
        "archived_code_manifest_sha256": value_hash(old),
        "rechecked_code_manifest_sha256": value_hash(new),
        "verifier_sha256": file_hash(Path(__file__)),
        "changed_runtime_files": {
            k: {"live": old.get(k), "final": new.get(k)}
            for k in sorted(old.keys() | new.keys())
            if old.get(k) != new.get(k)
        },
    }


def recorded_projection(archive, understanding, targets, duration):
    """Historical receipts use the formatter in the verified source archive."""
    member = "backend/src/privframe/core/analyst/linked_observations.py"
    with tarfile.open(archive, "r:gz") as bundle:
        source = bundle.extractfile(member).read()
    module = ModuleType("_recorded_linked_observations")
    sys.modules[module.__name__] = module
    try:
        exec(compile(source, f"{archive}/{member}", "exec"), module.__dict__)
        return module.project(understanding, targets, duration)
    finally:
        del sys.modules[module.__name__]


def replay(case, temp, sources, archive):
    run = read(case / "run.json")
    report = {
        "id": run["id"],
        "attempt": run["attempt"],
        "code": sources,
        "scope": SCOPE,
        "scope_id": "selection_identity_projection_with_original_provider_calls",
        "comparisons": {},
        "issues": [],
        "inputs": {},
    }
    comparisons = report["comparisons"]

    def compare_hashes(name, live, final):
        same = live == final
        comparisons[name] = {
            "equal": same,
            "live_sha256": live,
            "final_sha256": final,
        }
        if not same:
            report["issues"].append(name)

    def compare(name, live, final):
        compare_hashes(name, value_hash(live), value_hash(final))

    def finish():
        report["status"] = "equivalent" if not report["issues"] else "requires_review"
        report["impact_ko"] = "검증 범위에서 차이 또는 대조 불가 항목이 발견됐다."
        if not report["issues"]:
            selection = report["selection"]
            count = len(report["identity_answers_replayed"])
            ident = (
                f"동일인 응답 {count}건을 시간순으로 재적용했다." if count else "동일인 확인 질문이 없었다."
            )
            report["impact_ko"] = (
                f"최초 {len(selection['final_first'])}명과 추가 {len(selection['final_more'])}명의 "
                f"선정 순서가 같았다. {ident} 연결 검증 결과, 첫 분석 요청의 관찰 전문과 필드 위치가 실호출과 같다."
            )
        return report

    try:
        source = next(ROOT / p for p in run["source"]["paths"] if (ROOT / p).is_file())
        meta, pts = probe(source)
        original_pts = read(case / "pts.json")
        compare("source_video_sha256", run["source"]["sha256"], meta.sha256)
        compare("original_frame_pts", original_pts, pts)
        proxy_file = case / "proxy.mp4"
        proxy_meta, proxy_pts = probe(proxy_file)
        original_base, proxy_base = Fraction(*meta.time_base), Fraction(*proxy_meta.time_base)
        identical = len(pts) == len(proxy_pts) and all(
            (a - pts[0]) * original_base == (b - proxy_pts[0]) * proxy_base for a, b in zip(pts, proxy_pts)
        )
        asset = VideoAsset(
            meta=meta,
            pts_path=str(case / "pts.json"),
            proxy=Proxy(
                path=str(proxy_file),
                width=proxy_meta.width,
                height=proxy_meta.height,
                scale=proxy_meta.height / meta.display_height,
                frame_count=len(proxy_pts),
                pts_identical=identical,
            ),
        )
        base = case / "perception"
        work = temp / case.name
        out = work / "perception"
        out.mkdir(parents=True)
        for name in ("tracks", "segments", "persons", "texts", "candidates"):
            file = base / (name + ".json")
            (out / file.name).symlink_to(file)
            report["inputs"][file.name] = file_hash(file)
        records = {}
        answers = {}
        jpeg_hashes = {}
        for stage, raw_name in [
            ("scenes", "segment_descriptions"),
            ("people", "person_attributes"),
            ("more", "person_attributes_more"),
        ]:
            stage_records, stage_answers = {}, {}
            live_records = read(base / ("linked_" + stage + ".json"))
            for target, stored in live_records.items():
                folder = case / stored["request_dir"]
                result = read(folder / "result.json")
                if result["status"] not in ("ok", "failed"):
                    raise ValueError(f"Unexpected live capture status for {target}: {result['status']}")
                if result["status"] == "ok" and not any(folder.glob("response-*.json")):
                    raise ValueError(f"Provider response file missing for {target}")
                observation = result["result"] if result["status"] == "ok" else {}
                stage_answers[target] = observation
                stage_records[target] = linked_observations.capture(case, folder, observation)
                if (folder / "input.json").is_file():
                    for image in read(folder / "input.json")["images"]:
                        path = folder / image["file"]
                        digest = file_hash(path)
                        if digest != image["sha256"]:
                            report["issues"].append(f"JPEG hash mismatch: {path.relative_to(case)}")
                        jpeg_hashes[str(path.relative_to(case))] = digest
            records[stage], answers[stage] = stage_records, stage_answers
            compare(stage + "_actual_request_manifests", live_records, stage_records)
            compare(stage + "_actual_model_results", read(base / (raw_name + ".json")), stage_answers)
            write(out / ("linked_" + stage + ".json"), stage_records)
            write(out / (raw_name + ".json"), stage_answers)
        report["jpeg_count"] = len(jpeg_hashes)
        report["inputs"]["jpeg_manifest_sha256"] = value_hash(jpeg_hashes)

        grouped = read(base / "persons.json")
        people = sorted(
            (PersonGroup.model_validate(p) for p in grouped["persons"]), key=lambda p: -p.prominence
        )
        first = [person.id for person in people[: nodes.SIX]]
        needed = []

        def next_person(person):
            needed.append(person.id)
            if person.id not in answers["more"]:
                raise LookupError(f"Final present6 needs an unrecorded VLM response for {person.id}")
            return answers["more"][person.id]

        report["selection"] = {
            "live_first": list(answers["people"]),
            "final_first": first,
            "live_more": list(answers["more"]),
            "final_more": needed,
        }
        compare("first_six_in_order", list(answers["people"]), first)
        try:
            nodes.describe_more(people, {p: answers["people"][p] for p in first}, next_person, linked_v2=True)
            report["selection"]["complete"] = True
        except LookupError as error:
            report["selection"]["complete"] = False
            report["issues"].append(str(error))
        compare("present6_additional_in_order", list(answers["more"]), needed)
        selected_same = (
            report["selection"]["complete"]
            and first == list(answers["people"])
            and list(answers["more"]) == needed
        )
        report["downstream_basis"] = "final_selection" if selected_same else "archived_selection_only"
        report["description_counts"] = {
            stage: {
                "archived_attempts": len(group),
                "attempted": len(group),
                "described": sum(r["status"] == "described" for r in group.values()),
                "failed": sum(r["status"] == "failed" for r in group.values()),
            }
            for stage, group in records.items()
        }
        # Assembly outputs including identity revisions are written only in the disposable directory.
        ctx = context(run["source"], work, linked=True, profile_id=run.get("profile", "baseline-v2"))
        nodes.assemble({"video": asset.model_dump()}, Runtime(context=ctx))
        initial = views.load(work / "understanding.json")
        revisions = sorted((base / "linked_identity").glob("*.json"))
        snapshots = {}
        for path in revisions:
            snapshot = read(path)
            history = value_hash(snapshot["linked_observations"]["identity_answers"])
            if history in snapshots:
                raise ValueError(f"Multiple snapshots for identity history {history}")
            snapshots[history] = value_hash(snapshot)
        if grouped["ambiguities"]:
            compare_hashes(
                "initial_identity_revision",
                snapshots[value_hash([])],
                value_hash(initial.model_dump(mode="json")),
            )
        else:
            compare("initial_no_ambiguities", [], [q.model_dump() for q in initial.ambiguities])

        events_file = case / "events.jsonl"
        events = [json.loads(line) for line in events_file.read_text().splitlines()]
        pending = [event for event in events if event.get("interrupt", {}).get("payload") == "identity"]
        report["inputs"]["events.jsonl"] = file_hash(events_file)
        report["identity_answers_replayed"] = []
        final = initial
        for event in pending:
            question = event["interrupt"]["identity"]
            response = event["test_answer"]
            asked = views.identity_question(final)
            compare("identity_question_" + question["id"], question, asked.wire() if asked else None)
            final = apply_identity_answer(final, question["id"], response)
            final = views.with_coverage(final, asset)
            recorded = final.linked_observations["identity_answers"]
            report["identity_answers_replayed"].append(recorded[-1])
            if response == "unknown" and not (
                any(p.id == recorded[-1]["a"] for p in final.persons)
                and all(p.id != recorded[-1]["b"] for p in final.persons)
            ):
                report["issues"].append(
                    "Unknown merge did not satisfy final surviving-group guard: " + question["id"]
                )
            compare_hashes(
                "identity_revision_after_" + question["id"],
                snapshots[value_hash(recorded)],
                value_hash(final.model_dump(mode="json")),
            )

        stored_final = read(case / "understanding.json")
        compare("final_understanding", stored_final, final.model_dump(mode="json"))
        compare("final_link_ledger", read(base / "linked_observations.json"), final.linked_observations)
        report["mapping"] = dict(Counter(link["status"] for link in final.linked_observations.get("links") or []))  # independent-v2 keeps no links
        targets = [target.wire() for target in views.build_targets(final)]
        first_input = read(case / "analyst/first-model-input.json")
        layout = first_input.get("observation_layout")
        if layout == LAYOUT:
            projected = project(final, targets, meta.duration_s, asset=asset)
        elif layout is None:
            projected = recorded_projection(archive, final, targets, meta.duration_s)
        else:
            raise ValueError(f"Unknown observation layout: {layout}")
        start = read(case / "analyst/model-start.json")
        received = next(
            msg["content"] for batch in start["messages"] for msg in batch if msg["type"] == "human"
        )
        if isinstance(received, list):
            received = "".join(
                block.get("text", "") if isinstance(block, dict) else block for block in received
            )
        compare("actual_first_model_message", received, first_input["human_text"])
        compare("first_model_message_sha256", start["human_text_sha256"], sha256(received.encode()))
        observed = "\n".join(received.split("\n")[: first_input["observation_lines"]])
        compare("first_model_observation_text", observed, projected.text)
        compare(
            "first_model_observation_sha256",
            first_input["observation_text_sha256"],
            sha256(projected.text.encode()),
        )
        compare("first_model_coverage_index", first_input["coverage"], projected.coverage)
        compare("first_model_audit_only", first_input["audit_only"], projected.audit_only)
        report["inputs"]["observed_projection_text_sha256"] = sha256(observed.encode())
        report["replayed_projection_text_sha256"] = sha256(projected.text.encode())
        report["trace_metadata_ko"] = (
            "최종 코드의 상태 집계는 시도·성공·실패를 구분한다. 실제 사용한 인물·장면 입력의 "
            "동등성은 모델 호출 당시의 상태 이벤트 문구와 별도로 비교했다."
        )
    except (OSError, ValueError, LookupError, RuntimeError, StopIteration) as error:
        report["issues"].append(f"{type(error).__name__}: {error}")
    return finish()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("run", type=Path)
    root = cli.parse_args().run.resolve()
    sources = {}
    cases, pending, running, superseded = [], [], [], []
    for row in read(root / "inventory.json"):
        if not row["registered"]:
            continue
        folder = root / "videos" / row["id"]
        latest = read(folder / "latest.json") if (folder / "latest.json").is_file() else {}
        if latest.get("status") != "received":
            pending.append(row["id"])
        for manifest in sorted(folder.glob("*/run.json")):
            run = read(manifest)
            if run["status"] == "running":
                running.append({"id": row["id"], "attempt": run["attempt"]})
            if run["status"] != "received":
                continue
            case = manifest.parent
            record = run.get("code_record") or "provenance.json"
            if record not in sources:
                sources[record] = versions(root, record)
            with tempfile.TemporaryDirectory(prefix="linked-v2-recheck-") as temp:
                result = replay(case, Path(temp), sources[record], root / sources[record]["archive_path"])
            dest = case / "final-code-check.json"
            write(dest, result)
            checked = {
                "id": row["id"],
                "attempt": case.name,
                "code_record": record,
                "status": result["status"],
                "issues": result["issues"],
                "report": str(dest.relative_to(root)),
                "sha256": file_hash(dest),
            }
            (cases if latest.get("attempt") == case.name else superseded).append(checked)
            print(row["id"], case.name, result["status"], result["issues"], flush=True)
    write(
        root / "final-code-check.json",
        {
            "scope": SCOPE,
            "code_records": sources,
            "pending": pending,
            "running_attempts": running,
            "cases": cases,
            "other_received_attempts": superseded,
        },
    )
    if any(r["issues"] for r in cases):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
