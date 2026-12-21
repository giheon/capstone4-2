"""설계 41 · 0a 보충 — 마지막 회차의 노출(수리 없이 끝나 상자가 기록에 없는 것)을 저장된 최종 출력에서 다시 찾는다.

무료 · 로컬. 케이스 폴더와 체크포인트는 읽기만 한다(이해 결과의 coverage도 메모리에서만 채운다). 검사기는 지금 코드의
재식별 검사(v8과 같음)다. 그래서 11월 케이스는 그때의 검사기와 결과가 다를 수 있고, 표에 케이스 날짜를 함께 적는다.

    uv run --no-sync python experiments/output-verify/scripts/rescan_final.py
"""
from __future__ import annotations

import csv
import importlib.util
import json
import sqlite3
import time
from pathlib import Path

from privframe.core.contracts import Decision, VideoAsset
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
from privframe.core.video import perception
from privframe.core.video.geometry import regions_from_json
from privframe.core.video.observations import understanding as views
from privframe.core.video.output.verify import _compare_frames

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("leak_classes", HERE / "leak_classes.py")
lc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lc)

ROOT, CASES, OUT = lc.ROOT, lc.CASES, lc.OUT
PIPELINE = ROOT / "configs" / "pipeline"


def state_of(db: sqlite3.Connection, cid: str) -> dict:
    row = db.execute("select type, checkpoint from checkpoints where thread_id=? order by checkpoint_id desc limit 1", (cid,)).fetchone()
    return lc.serde.loads_typed(row)["channel_values"]


def main() -> None:
    todo = list(csv.DictReader(open(OUT / "final_round_leaks.csv", encoding="utf-8")))
    db = sqlite3.connect(f"file:{CASES / 'checkpoints.sqlite'}?mode=ro", uri=True)
    catalog = load_catalog(PIPELINE)
    golds = {v: lc.Gold(v) for v in lc.VIDEOS.values()}
    rows = []
    for n, item in enumerate(todo, 1):
        cid = item["case"]
        started = time.perf_counter()
        case = json.loads((CASES / cid / "case.json").read_text(encoding="utf-8"))
        meta = case["meta"]
        profile = resolve(catalog, load_profile(PIPELINE, meta["profileId"]), meta.get("overrides") or None, meta.get("params") or None)
        values = state_of(db, cid)
        asset = VideoAsset.model_validate(values["video"])
        understanding = views.load(Path(values["understanding"]["path"]))
        if not understanding.visible and understanding.tracks:
            understanding = views.with_coverage(understanding, asset)  # 메모리에서만
        decisions = [Decision.model_validate(d) for d in values["plan"]["decisions"]]
        timeline = views.timeline(asset, understanding)
        checker = perception.output_checker(profile, asset, understanding, decisions, timeline)
        regions = regions_from_json(json.loads((CASES / cid / "regions.json").read_text(encoding="utf-8")))
        output = next((CASES / cid / "output").iterdir())
        _compare_frames(asset.meta, output, regions, checker, lambda text, fraction: None)
        raw = json.loads((CASES / cid / "understanding.json").read_text(encoding="utf-8")) if (CASES / cid / "understanding.json").is_file() else json.loads(Path(values["understanding"]["path"]).read_text(encoding="utf-8"))
        by_id = {d.id: d for d in decisions}
        gold = golds[item["video"]]
        for leak in checker.leaks:
            decision = by_id.get(leak.ref)
            person = decision.target_id if decision else None
            is_text = not str(person or "").startswith("person")
            judged = gold.judge_text(leak.frame, leak.box) if is_text else gold.judge(leak.frame, leak.box)
            kind, owner, mine, theirs = lc.track_class(raw, person, leak.frame, leak.box)
            rows.append({"case": cid, "video": item["video"], "profile": meta["profileId"], "frame": leak.frame, "ref": leak.ref,
                         "maskedLabel": decision.target_label if decision else leak.ref, "maskedPerson": person, "what": leak.what,
                         "box": [round(v, 1) for v in leak.box], "goldClass": judged["class"], "goldTarget": judged["target"],
                         "goldMethod": judged["method"], "ambiguous": judged["ambiguous"], "trackClass": kind, "trackOwner": owner,
                         "maskedDepiction": mine, "ownerDepiction": theirs})  # fmt: skip
        print(f"{n}/{len(todo)} {cid}: 노출 {len(checker.leaks)}건 · {time.perf_counter() - started:.0f}초", flush=True)
    lc.write_csv(OUT / "final_round_rescan.csv", rows)
    from collections import Counter

    print(Counter(r["goldClass"] for r in rows))
    print(Counter(r["trackClass"] for r in rows))


if __name__ == "__main__":
    main()
