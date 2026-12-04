"""Replay saved live responses through the final track conversion and production assembly in a separate folder."""

from __future__ import annotations

import argparse
import shutil
import tempfile
from collections import defaultdict
from pathlib import Path

from langgraph.runtime import Runtime
from privframe.core.contracts import Decision, VideoAsset, VideoUnderstanding
from privframe.core.infra.runtime import CaseContext
from privframe.core.video import io, nodes, geometry
from privframe.core.video.observations import understanding
from privframe.core.video.tracking import detection as tracking, yolo_api, yolo_client
from privframe.core.infra.settings import CoreSettings
from privframe.service.runner import RunManager
from review import KINDS, ROOT, read, write, rows, require, sha256_file


def replay(manager, case, review_dir):
    src = case.dir / "perception"
    evidence = src / "yolo-api"
    state = manager.state(case)
    asset = VideoAsset.model_validate(state["video"])
    samples = rows(evidence / "samples.jsonl")
    sessions = {}
    next_ids = {}
    for batch in rows(evidence / "batches.jsonl"):
        seg, kind = batch["segment"], batch["kind"]
        tr = batch["response_meta"]["track"]
        sessions[seg, kind] = tr["session"]
        for f in batch["frames"]:
            next_ids[seg, kind, f] = tr["next_track_id"]
    models = read(evidence / "models.json")
    observations = defaultdict(list)
    conflicts = defaultdict(list)
    by_scene = defaultdict(list)
    times = io.load_times(asset)
    for sample in samples:
        f, seg = sample["frame_index"], sample["segment"]
        by_scene[seg].append(f)
        for kind in KINDS:
            class_id, class_name = next(iter(models[kind]["classes"].items()))
            parsed = []
            for detection in sample["raw"][kind]["detections"]:
                det = yolo_client._detection(
                    detection,
                    asset.proxy.width,
                    asset.proxy.height,
                    class_id,
                    class_name,
                    sample["id"],
                    next_ids[seg, kind, f],
                )
                parsed.append(det)
            kept, events = yolo_client._resolve_duplicate_ids(parsed, f)
            for det in kept:
                sample_point = tracking.Sample(f, times[f], det.box, det.score)
                key = (seg, kind, det.track_id)
                if det.ambiguous_index is None:
                    observations[key].append(sample_point)
                else:
                    conflicts[key].append((sample_point, det.ambiguous_index))
    tracks, mapping = yolo_api._tracks(observations, sessions, by_scene, times, asset, conflicts)
    rebuilt = [t.model_dump(mode="json") for t in tracks]
    require(rebuilt == read(src / "tracks.json"), "최종 코드와 실측 T 트랙이 다릅니다")

    # Rejected singletons are unordered across server IDs; compare by stable ID and span.
    def sorted_map(items):
        return sorted(
            items,
            key=lambda entry: (
                entry["segment"],
                entry["kind"],
                entry["server_track_id"],
                entry["track_id"] or "",
                entry["observed_frames"],
            ),
        )

    require(
        sorted_map(mapping) == sorted_map(read(evidence / "track-map.json")),
        "최종 코드와 실제 서버 ID 대응이 다릅니다",
    )
    with tempfile.TemporaryDirectory(prefix="assembly-", dir=review_dir) as tmp:
        tmp = Path(tmp)
        (tmp / "perception").mkdir()
        for material in src.glob("*.json"):
            shutil.copy2(material, tmp / "perception" / material.name)
        write(tmp / "perception" / "tracks.json", rebuilt)
        context = CaseContext(case.id, tmp, manager._services(case), manager.artifacts, reuse=False)
        nodes.assemble(state, Runtime(context=context))
        actual = read(case.dir / "understanding.json")
        current = read(tmp / "understanding.json")
        if current["provenance"].get("perception.plate_detector") != "yolo-plate-api":
            raise ValueError("최종 통합 결과에 번호판 모델 출처가 없습니다")
        changed = {key for key in set(actual) | set(current) if actual.get(key) != current.get(key)}
        if changed == {"provenance"}:
            require(
                {**actual["provenance"], "perception.plate_detector": "yolo-plate-api"}
                == current["provenance"],
                "예상 밖의 출처 변경",
            )
        else:
            require(not changed, f"예상 밖의 통합 변경 {changed}")
        write(review_dir / "final-understanding.json", current)
    render_check = {}
    if (case.dir / "regions.json").is_file() and state.get("output"):
        observation = VideoUnderstanding.model_validate(current)
        selections = [Decision.model_validate(d) for d in state["plan"]["decisions"]]
        rebuilt_regions = geometry.build_regions(
            observation,
            selections,
            understanding.timeline(asset, observation),
            width=asset.meta.display_width,
            height=asset.meta.display_height,
        )
        for f, items in geometry.regions_from_json(state.get("repairs") or {}).items():
            rebuilt_regions.setdefault(f, []).extend(items)
        require(
            geometry.regions_to_json(rebuilt_regions) == read(case.dir / "regions.json"),
            "최종 코드와 실제 모자이크 영역이 다릅니다",
        )
        render_check = {
            "render_regions_equal": True,
            "redacted_frames": len(rebuilt_regions),
            "file_sha256": sha256_file(Path(state["output"]["path"])),
        }
    inputs = [
        Path(module.__file__).resolve() for module in (yolo_api, yolo_client, nodes, tracking, geometry)
    ]
    write(
        review_dir / "final-code-check.json",
        {
            "case_id": case.id,
            "source": "이 케이스의 실제 서버 원응답으로 최종 구현 재계산",
            "tracks_equal": True,
            "mapping_equal": True,
            "understanding_fields_changed": sorted(changed),
            "provenance_added": {} if not changed else {"perception.plate_detector": "yolo-plate-api"},
            "render": render_check,
            "files": {str(p.relative_to(ROOT)): sha256_file(p) for p in inputs},
        },
    )
    print(review_dir.name, "최종 코드 실응답 재계산 확인", flush=True)


def main(output):
    manager = RunManager(CoreSettings(), cases_dir=output / "cases", recover=False)
    try:
        for saved in sorted((output / "videos").iterdir()):
            meta = read(saved / "run.json")
            case = manager.get(meta["case_id"])
            if (case.dir / "understanding.json").is_file():
                replay(manager, case, saved)
    finally:
        manager.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    main(parser.parse_args().output.resolve())
