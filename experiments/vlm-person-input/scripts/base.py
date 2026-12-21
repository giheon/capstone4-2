"""One base observation per selection video, stopped before the analyst (`intake`): the tracks, person groups and
current-setup (B0) person-VLM answers that every arm shares (design §4.4 · §4.5). No analyst runs.

R02 and R04 reuse the stage-4 bases of the grouping work (same hash 4ec2697d as the new default).
S02 and S05 are confirmation videos: refused unless `--confirmation` (stage 3, stage3/README.md §2), which writes
them to their own list DATA/stage3/bases.json and logs their cost in the spend ledger, so the selection list and
everything read from it stay as they were.

    uv run --no-sync python experiments/vlm-person-input/scripts/base.py R01 R03 S01 S04
    uv run --no-sync python experiments/vlm-person-input/scripts/base.py --confirmation S02 S05
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from common import CONFIRMATION, DATA, dump, read  # noqa: E402

from privframe.core.infra.settings import CoreSettings  # noqa: E402
from privframe.core.infra.util import now_iso  # noqa: E402
from privframe.harness.evalset import _index, _set_dir, _video  # noqa: E402

PROFILE = "service-yolo-plate-fusion-v3"
ENTRY = "intake"
BASES = DATA / "bases.json"
CONFIRMATION_BASES = DATA / "stage3" / "bases.json"
KNOWN = {"R02": "exp_1207182822_665d", "R04": "exp_1207183411_3457"}  # grouping stage 4, same configuration hash
SETS = {"R": "privframe-rag-v1", "S": "privframe-v0"}


def video_of(name: str) -> Path:
    set_dir = _set_dir(SETS[name[0]])
    index = _index(set_dir)
    item = next(i for i in index["items"] if i["id"] == name)
    return _video(CoreSettings(), index["id"], item)


def main(argv: list[str]) -> int:
    from privframe.service.runner import RunManager

    confirmation = "--confirmation" in argv
    names = [a for a in argv if a != "--confirmation"]
    if confirmation:
        wrong = [n for n in names if n not in CONFIRMATION]
        if wrong:
            raise SystemExit(f"--confirmation 은 확인용 영상만 받습니다: {wrong}")
        path, stage = CONFIRMATION_BASES, "stage3"
    else:
        refused = [n for n in names if n in CONFIRMATION]
        if refused:
            raise SystemExit(f"확인용 영상은 0단계에서 열지 않습니다: {refused}")
        path, stage = BASES, "stage0"
    bases = read(path) if path.exists() else {}
    if not confirmation:
        for name, case_id in KNOWN.items():
            bases.setdefault(name, {"case": case_id, "status": "reused (grouping stage 4)", "costUsd": 0.0})
    manager = RunManager(CoreSettings(), max_parallel=1)
    try:
        for name in names:
            if name in bases and (confirmation or name not in KNOWN):
                print(f"{name}: 이미 있음 {bases[name]['case']}", flush=True)
                continue
            video = video_of(name)
            case = manager.create(video, video.name, profile_id=PROFILE, autopilot=True, kind="exp",
                                  title=f"{name} 인물 VLM 입력 실험 기준 관찰 ({'확인 단계' if confirmation else '0단계'})", stop={"before": [ENTRY]},
                                  experiment=f"vlm-person-input-{stage}", notes={"purpose": f"vlm-person-input {stage} base", "video": name})
            status = manager.wait(case, timeout=2400.0)
            snapshot = manager.checkpoint_before(case, ENTRY)
            bases[name] = {"case": case.id, "status": status, "costUsd": round(float(case.detail.get("costUsd") or 0), 4),
                           "at": now_iso(), "entryReached": snapshot is not None, "profile": PROFILE}
            print(f"{name}: {case.id} · {status} · ${bases[name]['costUsd']:.4f} · {ENTRY} 앞 {'도달' if snapshot else '미도달'}", flush=True)
            if confirmation:  # the selection bases are counted from bases.json; these go to the ledger
                from run import log_spend

                log_spend(kind="base", video=name, case=case.id, usd=bases[name]["costUsd"], status=status)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(dump(bases), encoding="utf-8")
    finally:
        manager.close()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump(bases), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
