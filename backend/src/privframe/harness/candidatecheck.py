"""Does the candidate check leave out real plates or texts? (design 21 §12.5; part perception.candidate_check)

    uv run privframe-eval candidates privframe-rag-v1/R04 privframe-v0/S04 … [--condition single-r2] [--yes]

For each evaluation video this runs only the steps the check needs, exactly as a case would (core/workflow/graph.py, with the
step store, so a later evaluation run reuses every result): probe, proxy, detection and tracking, OCR, and the
candidate check. Scene and person descriptions are not made. Then it holds the result against the gold boxes of
the item's plates and texts (gold_visual.csv, objects of the situation card that are plates or texts):

- covered    the gold box overlaps a candidate that goes to the analysis (kept or uncertain)
- removed    the gold box overlaps only candidates the check left out: a real plate or text wrongly removed
- missed     no candidate overlaps it: the detectors did not find it (not this step's doing)

Without --yes it stops before the vision model and says how many candidates it would look at and what that costs.
Each candidate left out is also written as pictures (the frame with the box and the crops the model saw) next to the
report, data/evalruns/<set>/candidates/<item>/, so that a person can look at what was removed.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import yaml

from privframe.core.infra.settings import CoreSettings

PLATE_TYPES = {"vehicle", "taxi", "van", "bus", "truck", "motorcycle", "plate"}
TEXT_TYPES = {"name_tag", "sign", "caption", "overlay", "text", "document", "screen"}
OVERLAP = 0.3  # a gold box and a candidate box overlap when they share this much of the smaller one
LOOK_USD = 0.012  # one look: three pictures and the instructions in, a short JSON out (Claude Opus 5.5, measured below)


def gold_objects(set_dir: Path, item_id: str) -> dict[str, str]:
    """{gold target id: plate · text} for the card's objects that are a visible plate or a text."""
    card = yaml.safe_load((set_dir / item_id / "card.yaml").read_text(encoding="utf-8")) or {}
    out = {}
    for item in card.get("objects") or []:
        kind = str(item.get("type") or "")
        if kind in TEXT_TYPES:
            out[str(item["id"])] = "text"
        elif kind in PLATE_TYPES and str(item.get("plate") or "") not in ("", "보이지 않음"):
            out[str(item["id"])] = "plate"
    return out


def gold_boxes(set_dir: Path, item_id: str, wanted: dict[str, str]) -> dict[str, list[tuple[int, tuple[float, float, float, float]]]]:
    rows = csv.DictReader((set_dir / item_id / "gold_visual.csv").open(encoding="utf-8-sig"))
    out: dict[str, list[tuple[int, tuple[float, float, float, float]]]] = {}
    for row in rows:
        if row["target"] in wanted and row["visible"] == "1" and row["x"]:
            out.setdefault(row["target"], []).append((int(row["frame"]), (float(row["x"]), float(row["y"]), float(row["w"]), float(row["h"]))))
    return out


def _overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    from privframe.core.video.tracking.common import area, intersection

    smaller = min(area(a), area(b))
    return intersection(a, b) / smaller if smaller > 0 else 0.0


def compare(found: list[Any], boxes: dict[str, list[tuple[int, tuple[float, float, float, float]]]], kinds: dict[str, str]) -> dict[str, dict[str, Any]]:
    """Per gold target: how many of its boxes a candidate going to the analysis covers, how many only a left-out
    candidate covers, how many no candidate covers."""
    from privframe.core.video.tracking.common import box_at

    out = {}
    for target, rows in boxes.items():
        counts = {"boxes": len(rows), "covered": 0, "removed": 0, "missed": 0, "removedBy": []}
        for frame, box in rows:
            hits = [c for c in found if any((b := box_at(t, frame, 0.5)) is not None and _overlap(b, box) >= OVERLAP for t in (getattr(c, "outline", None) or c.tracks))]
            if any(c.status != "excluded" for c in hits):
                counts["covered"] += 1
            elif hits:
                counts["removed"] += 1
                counts["removedBy"] += [s for c in hits for s in c.sources if s not in counts["removedBy"]]
            else:
                counts["missed"] += 1
        out[target] = {"kind": kinds[target], **counts}
    return out


def _context(settings: CoreSettings, condition: str, workdir: Path, case_id: str) -> Any:
    from privframe.core.infra.artifacts import ArtifactStore
    from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
    from privframe.core.infra.runtime import CaseContext, CostMeter, Services
    from privframe.harness.evalset import load_condition

    named = load_condition(condition)
    pipeline = settings.pipeline_dir
    profile = resolve(load_catalog(pipeline), load_profile(pipeline, named["profile"]), named["selections"], named["params"])
    services = Services(settings=settings, profile=profile, cost=CostMeter(5.0))
    return CaseContext(case_id=case_id, workdir=workdir, services=services, artifacts=ArtifactStore(settings.data_dir / "artifacts"))


def _merge(state: dict[str, Any], update: dict[str, Any]) -> dict[str, Any]:
    for key, value in update.items():
        state[key] = {**state.get(key, {}), **value} if key == "perception" else value
    return state


def run_item(settings: CoreSettings, set_name: str, item_id: str, condition: str, look: bool) -> dict[str, Any]:
    from privframe.core.contracts import TextItem, Track, VideoAsset
    from privframe.core.video import io
    from privframe.core.video.analysis.text_plate import candidates, plate_fusion
    from privframe.core.video.vlm import Vision
    from privframe.core.workflow import graph as graph
    from privframe.harness.evalset import _index, _set_dir, _video

    set_dir = _set_dir(set_name)
    index = _index(set_dir)
    item = next(i for i in index["items"] if i["id"] == item_id)
    video = _video(settings, index["id"], item)
    workdir = settings.data_dir / "evalruns" / set_name / "candidates" / item_id
    workdir.mkdir(parents=True, exist_ok=True)
    ctx = _context(settings, condition, workdir, f"candidates-{set_name}-{item_id}")
    runtime = SimpleNamespace(context=ctx)
    state: dict[str, Any] = {"upload": {"path": str(video), "filename": video.name}}
    for node in (graph.ingest, graph.ingest_probe, graph.proxy_step, graph.detect_track, graph.ocr):
        _merge(state, node(state, runtime))
    asset = VideoAsset.model_validate(state["video"])
    base = workdir / "perception"
    text_data = json.loads((base / "texts.json").read_text(encoding="utf-8"))
    tracks = [Track.model_validate(t) for t in json.loads((base / "tracks.json").read_text(encoding="utf-8"))]
    text_tracks = [Track.model_validate(t) for t in text_data["tracks"]]
    texts = [TextItem.model_validate(t) for t in text_data["texts"]]
    links_to_check = 0

    def estimate_link(kind, boxed, crops):
        nonlocal links_to_check
        links_to_check += 1
        return {"verdict": "unclear", "confidence": 0}

    fusion = ctx.services.part("perception.candidate_check").candidate.id == plate_fusion.MODE
    if fusion:
        planned = plate_fusion.consolidate(tracks, text_tracks, texts, io.load_times(asset),
                                           (asset.meta.display_width, asset.meta.display_height),
                                           recheck=plate_fusion.FullFramePlates(asset), verify_link=estimate_link)
    else:
        planned = candidates.consolidate(tracks, text_tracks, texts)
    report: dict[str, Any] = {"item": f"{set_name}/{item_id}", "condition": condition, "pieces": sum(len(c.plate_tracks) + len(c.texts) for c in planned), "candidates": len(planned), "looks": links_to_check + sum(candidates.needs_look(c) for c in planned)}
    if not look:
        return report
    spent = ctx.services.cost.spent
    _merge(state, graph.check_candidates(state, runtime))
    if fusion:
        for key, field in (("looks", "looked"), ("pieces", "pieces"), ("candidates", "candidates")):
            report[key] = state["perception"]["candidates"][field]
    found = candidates.from_json(json.loads((base / "candidates.json").read_text(encoding="utf-8")), tracks, text_tracks, texts)
    report["costUsd"] = round(ctx.services.cost.spent - spent, 4)
    report["status"] = {s: sum(c.status == s for c in found) for s in ("kept", "uncertain", "excluded")}
    report["checked"] = [{"kind": c.kind, "sources": c.sources, "status": c.status, "basis": c.basis, "verdict": c.verdict, "confidence": c.confidence, "reason": c.reason, "reading": c.reading, "start": round(c.start, 2), "end": round(c.end, 2)} for c in found if c.basis != "reading"]
    kinds = gold_objects(set_dir, item_id)
    report["gold"] = compare(found, gold_boxes(set_dir, item_id, kinds), kinds)
    _pictures(Vision(ctx.services, asset), [c for c in found if c.status == "excluded"], asset, workdir / "excluded")
    (workdir / "gold_check.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def _pictures(vision: Any, gone: list[Any], asset: Any, folder: Path) -> None:
    """What the vision model was shown for every candidate it ruled out, for a person to look at."""
    import cv2

    from privframe.core.video.analysis.text_plate import candidates as candidates

    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.jpg"):
        old.unlink()
    for number, candidate in enumerate(gone, start=1):
        (frame, box), crops = candidates.views(candidate, asset.meta.display_width, asset.meta.display_height)
        name = "_".join(candidate.sources)
        cv2.imwrite(str(folder / f"{number:02d}_{name}_frame.jpg"), vision.boxed(frame, box))
        for k, (index, crop) in enumerate(crops, start=1):
            cv2.imwrite(str(folder / f"{number:02d}_{name}_crop{k}.jpg"), vision.frame(index, crop, "original"))


def main(args: argparse.Namespace) -> int:
    settings = CoreSettings()
    reports = []
    for name in args.items:
        set_name, _, item_id = name.partition("/")
        reports.append(run_item(settings, set_name, item_id, args.condition, look=False))
        print(f"{name}: 후보 {reports[-1]['pieces']} → {reports[-1]['candidates']} · 영상 모델로 볼 것 {reports[-1]['looks']}", flush=True)
    looks = sum(r["looks"] for r in reports)
    print(f"합계: 영상 모델 확인 {looks}회 · 예상 약 ${looks * LOOK_USD:.2f} (조건 {args.condition}의 vlm.inspect)")
    if not args.yes:
        print("  확인하려면 --yes를 붙이세요. 프레임과 자른 그림을 그 모델의 서비스로 보냅니다.")
        return 0
    total = 0.0
    for name in args.items:
        set_name, _, item_id = name.partition("/")
        report = run_item(settings, set_name, item_id, args.condition, look=True)
        total += report.get("costUsd", 0.0)
        gold = " · ".join(f"{t}({g['kind']}) {g['covered']}/{g['boxes']}" + (f" 잘못 제거 {g['removed']} ← {', '.join(g['removedBy'])}" if g["removed"] else "") + (f" 검출 없음 {g['missed']}" if g["missed"] else "") for t, g in report["gold"].items())
        print(f"{name}: 유지 {report['status']['kept']} · 불확실 {report['status']['uncertain']} · 제외 {report['status']['excluded']} · ${report['costUsd']:.4f}\n  정답 대조: {gold or '정답에 번호판 · 글자 없음'}", flush=True)
        for row in report["checked"]:
            print(f"    {row['status']:9} {row['kind']:5} {','.join(row['sources']):24} {row['start']:6.1f}–{row['end']:<6.1f} {row['verdict'] or '-':7} {row['confidence'] if row['confidence'] is not None else '-'}  {row['reason'][:70]}")
    print(f"쓴 돈 ${total:.4f}")
    return 0


def register(commands: Any) -> None:
    checker = commands.add_parser("candidates", help="번호판 · 글자 후보 확인이 정답의 번호판 · 글자를 빼지 않는지 본다")
    checker.add_argument("items", nargs="+", help="<평가셋>/<항목> (여러 개)")
    checker.add_argument("--condition", default="single-r2", help="부품과 값을 정하는 조건 (configs/eval/conditions.yaml)")
    checker.add_argument("--yes", action="store_true", help="영상 모델을 불러 확인한다 (유료). 없으면 볼 것의 수와 예상 비용만 말한다")
    checker.set_defaults(run=main)
