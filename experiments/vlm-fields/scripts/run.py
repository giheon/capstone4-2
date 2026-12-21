"""R01–R04 once through the service default, stopped before the analyst (`intake`), so that the VLM answers of the
current setup (scene, person, candidate check) can be read side by side before the VLM field prompt work.
No analyst runs. Every step is computed again (`reuse=False`), so every VLM answer is a fresh call.

    uv run --no-sync python experiments/vlm-fields/scripts/run.py            # paid: VLM calls only (~$0.1)
    uv run --no-sync python experiments/vlm-fields/scripts/report.py         # free: writes experiments/vlm-fields/baseline.md

Case ids go to data/experiments/vlm-fields/cases.json (git-ignored, like every case under data/).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from privframe.core.infra.settings import ROOT, CoreSettings
from privframe.core.infra.util import now_iso
from privframe.harness.evalset import _index, _set_dir, _video

SET = "privframe-rag-v1"
ITEMS = ("R01", "R02", "R03", "R04")
PROFILE = "service-yolo-plate-fusion-v4"
ENTRY = "intake"
OUT = ROOT / "data" / "experiments" / "vlm-fields" / "cases.json"


def video_of(name: str) -> Path:
    set_dir = _set_dir(SET)
    index = _index(set_dir)
    item = next(i for i in index["items"] if i["id"] == name)
    return _video(CoreSettings(), index["id"], item)


def main(argv: list[str]) -> int:
    from privframe.service.runner import RunManager

    names = argv or list(ITEMS)
    cases = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    manager = RunManager(CoreSettings(), max_parallel=1)
    try:
        if manager.service_profile() != PROFILE:
            raise SystemExit(f"서비스 기본값이 {manager.service_profile()}로 바뀌었습니다. PROFILE을 확인하세요.")
        for name in names:
            if name in cases:
                print(f"{name}: 이미 있음 {cases[name]['case']}", flush=True)
                continue
            video = video_of(name)
            case = manager.create(video, video.name, profile_id=PROFILE, autopilot=True, kind="exp", reuse=False,
                                  title=f"{name} VLM 필드 기준 실행 (분석가 앞까지)", stop={"before": [ENTRY]},
                                  experiment="vlm-fields-baseline", notes={"purpose": "vlm-fields baseline", "video": name})
            status = manager.wait(case, timeout=2400.0)
            snapshot = manager.checkpoint_before(case, ENTRY)
            cases[name] = {"case": case.id, "status": status, "costUsd": round(float(case.detail.get("costUsd") or 0), 4),
                           "at": now_iso(), "entryReached": snapshot is not None, "profile": PROFILE}
            print(f"{name}: {case.id} · {status} · ${cases[name]['costUsd']:.4f} · {ENTRY} 앞 {'도달' if snapshot else '미도달'}", flush=True)
            OUT.parent.mkdir(parents=True, exist_ok=True)
            OUT.write_text(json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
    finally:
        manager.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
