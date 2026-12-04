"""Exercise the same frame and unsaved geometry routes used in the service review screen."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

import cv2
import numpy as np
from fastapi.testclient import TestClient
from privframe.core.contracts import Plate, VideoAsset, VideoUnderstanding
from privframe.core.video.geometry import cover
from privframe.core.video.observations.understanding import timeline

from run import RunManager, CoreSettings, create_app, read, write, response_ok


def collision_geometry(manager, case, client, u, decisions):
    flagged = [t for t in u["tracks"] if t.get("observed_only") or t.get("frame_limits")]
    if not flagged:
        return {}
    asset = VideoAsset.model_validate(manager.state(case)["video"])
    understanding = VideoUnderstanding.model_validate(u)
    clock = timeline(asset, understanding)
    samples, limits = 0, 0
    for t in flagged:
        isolated = VideoUnderstanding(tracks=[t], plates=[Plate(id="test-track", tracks=[t["id"]])])
        frames = set(cover(isolated, "test-track", "plate", clock))
        if t.get("observed_only"):
            if frames != {p["f"] for p in t["points"]}:
                raise ValueError(f"서로 다른 박스 사이에 범위 생성 {t['id']}")
            samples += 1
        else:
            a, b = t["frame_limits"]
            if not frames or min(frames) < a or max(frames) > b:
                raise ValueError(f"충돌 경계 밖에 모자이크 확장 {t['id']}")
            limits += 1
    affected = []
    for draft in decisions:
        tracks = understanding.tracks_for(draft["targetId"], draft["scope"])
        if any(t.observed_only or t.frame_limits for t in tracks):
            affected.append({**draft, "ranges": [[0, asset.meta.duration_s]]})
    if affected:
        wide = response_ok(client.post(f"/api/cases/{case.id}/geometry", json={"decisions": affected}))[
            "decisions"
        ]
        for draft in affected:
            allowed = set(cover(understanding, draft["targetId"], draft["scope"], clock))
            shown = {start + i for start, boxes in wide[draft["id"]]["runs"] for i in range(len(boxes))}
            if shown != allowed:
                raise ValueError(f"전체 영상 범위 요청 시 관측 지원 범위와 화면 결과가 다름 {draft['id']}")
    return {
        "isolated_tracks_checked": samples,
        "bounded_anchor_tracks_checked": limits,
        "full_range_preview_targets_checked": len(affected),
    }


def check(output):
    manager = RunManager(CoreSettings(), cases_dir=output / "cases", recover=False)
    try:
        with TestClient(create_app(manager.settings, manager=manager)) as client:
            for saved in sorted((output / "videos").iterdir()):
                record = read(saved / "run.json")
                case = manager.get(record["case_id"])
                if not (case.dir / "understanding.json").exists():
                    continue
                if case.running:
                    continue
                u = read(case.dir / "understanding.json")
                picks = []
                for person in u["persons"]:
                    for scope, tracks in [("face", person["face_tracks"]), ("body", person["body_tracks"])]:
                        if tracks:
                            picks.append((person["id"], scope))
                picks += [(p["id"], "plate") for p in u["plates"]]
                drafts = [
                    {
                        "id": f"{target}-{scope}",
                        "targetId": target,
                        "scope": scope,
                        "ranges": u["visible"][f"{target}:{scope}"],
                    }
                    for target, scope in picks
                ]
                route = f"/api/cases/{case.id}"
                reply = response_ok(client.post(f"{route}/geometry", json={"decisions": drafts}))
                geometry = reply["decisions"]
                size = [reply["width"], reply["height"]]
                counts = {}
                for draft in drafts:
                    rendered = geometry[draft["id"]]
                    points = [box for _, boxes in rendered["runs"] for box in boxes]
                    if not (
                        points
                        and all(
                            len(box) == 4
                            and all(0 <= v <= 1 for v in box)
                            and box[0] + box[2] <= 1.00011
                            and box[1] + box[3] <= 1.00011
                            for box in points
                        )
                    ):
                        raise ValueError(f"{saved.name} 미리보기 좌표·영역 불일치 {draft['id']}")
                    if not all(
                        0 <= start < start + len(boxes) <= len(reply["frames"])
                        for start, boxes in rendered["runs"]
                    ):
                        raise ValueError(f"{saved.name} 미리보기 프레임 범위 일탈")
                    counts[draft["id"]] = len(points)
                clocks = reply["frames"]
                jpeg = []
                for index in sorted({0, len(clocks) // 2, len(clocks) - 1}):
                    res = client.get(f"{route}/frame", params={"t": clocks[index], "w": 640})
                    res.raise_for_status()
                    pic = cv2.imdecode(np.frombuffer(res.content, dtype=np.uint8), cv2.IMREAD_COLOR)
                    if pic is None or max(pic.shape[:2]) != 640:
                        raise ValueError(f"{saved.name} 미리보기 JPEG 복호화 실패")
                    jpeg.append(
                        {
                            "frame": index,
                            "seconds": clocks[index],
                            "http": res.status_code,
                            "sha256": hashlib.sha256(res.content).hexdigest(),
                        }
                    )
                write(
                    saved / "preview-check.json",
                    {
                        "endpoint": "POST /geometry + GET /frame",
                        "input": "검수용 임시 편집. 실제 계획/사례에 저장되지 않음",
                        "http": 200,
                        "display_size": size,
                        "frame_count": len(clocks),
                        "preview_regions_by_decision": counts,
                        "jpeg_probes": jpeg,
                        "collision_geometry": collision_geometry(manager, case, client, u, drafts),
                    },
                )
                print(saved.name, len(picks), "개 미리보기 결정", flush=True)
    finally:
        manager.close()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    check(cli.parse_args().output.resolve())
