"""Checks of individual parts without a full case run (design 23 §2.7).

- `detection`: the detectors alone, on the frames the answers have boxes for. Recall per kind of target, size and
  analysis resolution: what a detector finds at the size the pipeline analyses at, and what it would find at a
  larger one.
- `ceiling`: the local steps of perception (detect and track, group people, read text; the models that describe
  scenes are not called), then the answers' own decisions put on what was found, then table A of the scorer.
  It says how low exposure and over-redaction can get when every judgement is right: a real run cannot do
  better, and the gap between the two is what the judgements cost.

Both decode video locally and use the selected detector backend (local or YOLO API). They take the answers as they are, with their
limits: boxes once a second, and people nobody drew a box for.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np

from privframe.core.infra.pipeline import ResolvedProfile
from privframe.service import scoring
from privframe.service.goldset import IGNORE, Gold, GoldBox

ORIGINAL = "original"
FACE_BUCKETS = (("9px 이하", 0, 10), ("10~13px", 10, 14), ("14~19px", 14, 20), ("20~39px", 20, 40), ("40px 이상", 40, 10**9))
PLATE_BUCKETS = (("높이 11px 이하", 0, 12), ("높이 12~15px", 12, 16), ("높이 16px 이상", 16, 10**9))
KIND_LABEL = {"face": "얼굴", "person": "사람(전신)", "plate": "번호판", "text": "화면 글자 · 표시"}
UNEXPLAINED_SCORE = 0.6  # a detection this sure with no answer box near it is worth a look


def frames(video: Path, wanted: set[int]) -> Iterator[tuple[int, np.ndarray]]:
    """The wanted frames of a video as BGR images, in order. Decoded here with PyAV; a video that is stored
    rotated is not turned upright (the evaluation videos are not)."""
    import av
    from privframe.core.video.io import main_video

    last = max(wanted, default=-1)
    with av.open(str(video)) as container:
        for index, frame in enumerate(container.decode(main_video(container))):
            if index > last:
                return
            if index in wanted:
                yield index, frame.to_ndarray(format="bgr24")


def _bucket(kind: str, box: GoldBox) -> str:
    if kind == "face":
        return next(name for name, low, high in FACE_BUCKETS if low <= box.w < high)
    if kind == "plate":
        return next(name for name, low, high in PLATE_BUCKETS if low <= box.h < high)
    return "전체"


def _kind(gold: Gold, box: GoldBox) -> str | None:
    """Which detector an answer box is a test of."""
    if not box.visible:
        return None
    if box.scope == "face":
        return "face"
    if box.scope == "full_body":
        return "person"
    if box.scope == "object":
        kind = next((str(o.get("type") or "") for o in gold.card.get("objects") or [] if str(o.get("id")) == box.target), "")
        return {"plate": "plate", "text": "text", "tag": "text"}.get(scoring.OBJECT_CLASS.get(kind, "text"))  # a plate of any size: the size is the bucket
    return None


def _resized(image: np.ndarray, side: int | None) -> tuple[np.ndarray, float]:
    import cv2

    height, width = image.shape[:2]
    scale = 1.0 if side is None else side / min(height, width)
    if scale >= 1.0:
        return image, 1.0
    return cv2.resize(image, (round(width * scale), round(height * scale)), interpolation=cv2.INTER_AREA), scale


def detection(gold: Gold, video: Path, profile: ResolvedProfile, sides: tuple[int | None, ...] = (None, 960, 640), kinds: tuple[str, ...] = ("face", "person", "plate", "text")) -> dict[str, Any]:
    """Recall of each detector on the answer boxes, per size and per analysis resolution (`None` = the original
    size; a number = the short side the frame is scaled down to, as the pipeline does before detecting)."""
    from privframe.core.video.perception.models import (
        face_detector,
        person_detector,
        plate_detector,
        text_reader,
    )
    from privframe.core.video.perception.tracking import MIN_SCORE

    limits = gold.rules.get("thresholds") or {}
    need, need_cover = float(limits.get("iou_match", 0.3)), float(limits.get("object_cover_match", 0.5))
    wanted: dict[int, list[tuple[str, GoldBox]]] = defaultdict(list)
    for box in gold.boxes:
        kind = _kind(gold, box)
        if kind in kinds:
            wanted[box.frame].append((kind, box))
    present = {kind for boxes in wanted.values() for kind, _ in boxes}
    detectors: dict[str, Any] = {}
    if "face" in present:
        detectors["face"] = face_detector(profile)
    if "person" in present:
        detectors["person"] = person_detector(profile)
    if "plate" in present and (plates := plate_detector(profile)) is not None:
        detectors["plate"] = plates
    reader = text_reader(profile) if "text" in present else None
    names = [ORIGINAL if side is None else str(side) for side in sides]
    tally: dict[tuple[str, str], dict[str, Any]] = {}
    unexplained = 0
    faces_anywhere = {frame: [b.rect for b in gold.boxes if b.frame == frame and b.scope == "face"] for frame in wanted}
    for index, image in frames(video, set(wanted)):
        found: dict[str, dict[str, list[tuple[float, float, float, float]]]] = defaultdict(dict)
        here = {kind for kind, _ in wanted[index]}
        for name, side in zip(names, sides):
            small, scale = _resized(image, side)
            for kind, detector in detectors.items():
                if kind in here or kind == "face":
                    seen = [(tuple(v / scale for v in box), score) for box, score in detector.detect(small, MIN_SCORE[kind])]
                    found[kind][name] = [box for box, _ in seen]
                    if kind == "face" and side is None:
                        nearby = [*faces_anywhere.get(index, []), *gold.ignored(index)]
                        unexplained += sum(1 for box, score in seen if score >= UNEXPLAINED_SCORE and all(_contain(box, other) < 0.2 for other in nearby))
            if reader is not None and "text" in here:
                found["text"][name] = [tuple(v / scale for v in reading[0]) for reading in reader.read(small)]
        for kind, box in wanted[index]:
            if kind not in found:
                continue
            row = tally.setdefault((kind, _bucket(kind, box)), {"boxes": 0, "found": Counter()})
            row["boxes"] += 1
            for name in names:
                boxes = found[kind].get(name, [])
                if kind == "text":
                    hit = scoring.covered(box, [[*b, "box"] for b in boxes]) >= need_cover
                else:
                    hit = any(scoring.iou(box.rect, b) >= need for b in boxes)
                row["found"][name] += int(hit)
    rows = [{"kind": kind, "label": KIND_LABEL[kind], "bucket": bucket, "boxes": row["boxes"], "found": {name: row["found"][name] for name in names}} for (kind, bucket), row in sorted(tally.items(), key=lambda item: _order(*item[0]))]
    return {"item": gold.id, "frames": len(wanted), "sides": names, "rows": rows, "unexplainedFaces": unexplained if "face" in detectors else None, "match": {"iou": need, "textCover": need_cover}}


def _order(kind: str, bucket: str) -> tuple[int, int]:
    """Rows by kind of target, then from small to large."""
    sizes = [name for name, _, _ in (*FACE_BUCKETS, *PLATE_BUCKETS)] + ["전체"]
    return list(KIND_LABEL).index(kind), sizes.index(bucket)


def _contain(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    """The overlap of two boxes as a share of the smaller one."""
    width = max(0.0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    height = max(0.0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    return (width * height) / max(1e-9, min(a[2] * a[3], b[2] * b[3]))


def merge(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """Several items' detection checks as one table."""
    names = reports[0]["sides"] if reports else []
    total: dict[tuple[str, str, str], dict[str, Any]] = {}
    for report in reports:
        for row in report["rows"]:
            mine = total.setdefault((row["kind"], row["label"], row["bucket"]), {"boxes": 0, "found": Counter()})
            mine["boxes"] += row["boxes"]
            mine["found"].update(row["found"])
    rows = [{"kind": kind, "label": label, "bucket": bucket, "boxes": row["boxes"], "found": {name: row["found"][name] for name in names}} for (kind, label, bucket), row in sorted(total.items(), key=lambda item: _order(item[0][0], item[0][2]))]
    return {"sides": names, "rows": rows, "unexplainedFaces": sum(r["unexplainedFaces"] or 0 for r in reports)}


# ---------- the ceiling of perception ----------


def understand_locally(video: Path, workdir: Path, profile: ResolvedProfile) -> tuple[Any, Any]:
    """Run detection, grouping and OCR without VLM descriptions. Reuse a result for the same video,
    profile and, for network detectors, the same server model and inference configuration."""
    from privframe.core.contracts import Plate, VideoAsset, VideoUnderstanding
    from privframe.core.infra.artifacts import key
    from privframe.core.video import perception as perception
    from privframe.core.video import understanding as views
    from privframe.core.video.io import load_times, prepare, sha256_file
    from privframe.core.video.perception.common import LOCAL_GROUPING_VERSION, LOCAL_TRACKER, uses_yolo_batches, yolo_detector_kinds

    cache_id = profile.config_hash
    local_tracking = profile.part("perception.tracker").candidate.id == LOCAL_TRACKER
    if local_tracking:
        from privframe.core.video.perception.local_tracking import policy

        cache_id += "." + key(policy(), LOCAL_GROUPING_VERSION)
    if ocr_options := profile.part("perception.ocr").candidate.options:
        cache_id += "." + key(ocr_options)
    options = {}
    remote_kinds = yolo_detector_kinds(profile)
    strict_pts = bool(remote_kinds)
    if strict_pts:
        from privframe.core.video.perception import yolo_api

        workdir = workdir / "yolo-strict-pts-v1"
        signature = yolo_api.cache_signature(kinds=remote_kinds)
        cache_id = f"{cache_id}.{key(signature)}"
        if uses_yolo_batches(profile):
            options = {"expected_signature": signature}
    kept, kept_asset = workdir / f"understanding.local.{cache_id}.json", workdir / "asset.json"
    asset = None
    if kept_asset.exists() and (workdir / "proxy.mp4").exists():
        saved = VideoAsset.model_validate_json(kept_asset.read_text(encoding="utf-8"))
        if saved.meta.sha256 == sha256_file(video) and (not strict_pts or saved.proxy.pts_identical):
            asset = saved
    if asset is None:
        # A failed strict rebuild must not leave metadata certifying the previous proxy.
        if strict_pts:
            kept_asset.unlink(missing_ok=True)
        for stale in workdir.glob("understanding.local.*.json"):
            stale.unlink()
        asset = prepare(video, workdir, short_side=int(profile.params.get("perception.proxy_short_side", 640)),
                        require_identical_pts=strict_pts)
        kept_asset.write_text(asset.model_dump_json(), encoding="utf-8")
    if kept.exists():
        return views.load(kept), asset
    times = load_times(asset)
    segments = perception.find_segments(asset, times, profile)
    tracks = perception.detect_and_track(asset, times, segments, profile, **options)
    persons, ambiguities = perception.group_identities(asset, tracks, profile)
    text_tracks, texts = perception.recognize_text(asset, times, segments, profile)
    everything = [*tracks, *text_tracks]
    perception.attach_text(everything, persons, texts)
    plates = [Plate(id=f"plate-{i}", tracks=[t.id]) for i, t in enumerate((t for t in tracks if t.kind == "plate"), start=1)]
    understanding = VideoUnderstanding(
        segments=segments, tracks=everything, persons=persons, texts=texts, plates=plates, ambiguities=ambiguities,
        sample_interval=1.0 / max(float(profile.params.get("perception.analysis_fps", 12)), 0.1),
        provenance={"perception.tracker": LOCAL_TRACKER} if local_tracking else {},
    )  # fmt: skip
    views.save(views.with_coverage(understanding, asset), kept)
    return understanding, asset


def oracle(gold: Gold, run: scoring.Run) -> list[dict[str, Any]]:
    """The decisions a perfect judge would make on what perception found: every system target gets the answer
    of the answer target most of its boxes are on. One decision per answer row that says to cover."""
    votes: dict[str, Counter] = defaultdict(Counter)
    for sighting in scoring.sightings(gold, run):
        if sighting.target:
            votes[sighting.target][sighting.box.target] += 1
    scope = {"person": "face", "text": "text", "plate": "plate"}
    out = []
    for system, count in sorted(votes.items()):
        answer = count.most_common(1)[0][0]
        for row in gold.decisions:
            if row.target != answer or row.label != "must_mask":
                continue
            part = "body" if row.scope == "full_body" else scope.get(system.partition("-")[0], "text")
            out.append({"id": f"O-{system}-{len(out) + 1}", "targetId": system, "scope": part, "method": "mosaic", "ranges": [[max(0.0, row.start - 0.5), row.end + 0.5]], "answer": answer})
    return out


def not_found_split(gold: Gold, video: Path, profile: ResolvedProfile, traced: dict[str, Any]) -> dict[str, dict[str, int]]:
    """The boxes to cover that no system target was on, split by where inside perception they were lost: the
    detector does not find them on that frame either ("detector"), or it does and no target came of it
    ("afterDetection": the tracker did not keep it, or it was not sampled). The detector is run on each such
    frame at the size the pipeline analyses at."""
    from privframe.core.video.perception.models import (
        face_detector,
        person_detector,
        plate_detector,
        text_reader,
    )
    from privframe.core.video.perception.tracking import MIN_SCORE

    limits = gold.rules.get("thresholds") or {}
    need, need_cover = float(limits.get("iou_match", 0.3)), float(limits.get("object_cover_match", 0.5))
    side = int(profile.params.get("perception.proxy_short_side", 640))
    kind_of = {"face": "face", "edge": "face", "body": "person", "plate": "plate", "plate_edge": "plate", "text": "text", "tag": "text"}
    lost: dict[int, list[tuple[str, str, tuple[int, int, int, int]]]] = defaultdict(list)
    for klass, table in traced["mask"].items():
        for row in table["rows"]:
            for frame, x, y, w, h, state in row["lostAt"]:
                if state == "not_found" and klass in kind_of:
                    lost[frame].append((klass, kind_of[klass], (x, y, w, h)))
    out: dict[str, dict[str, int]] = {}
    if not lost:
        return out
    needed = {kind for boxes in lost.values() for _, kind, _ in boxes}
    detectors = {"face": face_detector, "person": person_detector, "plate": plate_detector}
    loaded = {kind: build(profile) for kind, build in detectors.items() if kind in needed}
    reader = text_reader(profile) if "text" in needed else None
    for index, image in frames(video, set(lost)):
        small, scale = _resized(image, side)
        seen: dict[str, list[tuple[float, ...]]] = {}
        for klass, kind, rect in lost[index]:
            if kind not in seen:
                if kind == "text":
                    seen[kind] = [tuple(v / scale for v in reading[0]) for reading in reader.read(small)] if reader else []
                else:
                    seen[kind] = [tuple(v / scale for v in box) for box, _ in loaded[kind].detect(small, MIN_SCORE[kind])] if loaded.get(kind) is not None else []
            box = GoldBox(frame=index, sec=0.0, target="", x=rect[0], y=rect[1], w=rect[2], h=rect[3], scope="object", visible=True)
            hit = scoring.covered(box, [[*b, "box"] for b in seen[kind]]) >= need_cover if kind == "text" else any(scoring.iou(rect, b) >= need for b in seen[kind])
            row = out.setdefault(klass, {"detector": 0, "afterDetection": 0})
            row["afterDetection" if hit else "detector"] += 1
    return out


def ceiling(gold: Gold, video: Path, workdir: Path, profile: ResolvedProfile) -> dict[str, Any]:
    """Table A when every judgement is the answers' own: what is lost is lost by perception and rendering."""
    from privframe.core.contracts import Decision
    from privframe.core.video import understanding as views
    from privframe.core.video.geometry import build_regions, regions_to_json

    understanding, asset = understand_locally(video, workdir, profile)
    data = json.loads(understanding.model_dump_json())
    run = scoring.Run(tracks=data.get("tracks") or [], owner=scoring.owners(data), size=(asset.meta.display_width, asset.meta.display_height))
    decided = oracle(gold, run)
    decisions = [Decision(id=d["id"], target_id=d["targetId"], target_label=d["answer"], scope=d["scope"], method="mosaic", shape="ellipse" if d["scope"] == "face" else "box", ranges=d["ranges"], rationale="정답의 결정") for d in decided]
    regions = build_regions(understanding, decisions, views.timeline(asset, understanding), width=asset.meta.display_width, height=asset.meta.display_height)
    run.decisions = decided
    run.regions = {int(frame): rows for frame, rows in regions_to_json(regions).items()}
    traced = scoring.trace_targets(gold, run)
    counts = Counter(t["kind"] for t in run.tracks)
    traced["notFound"] = not_found_split(gold, video, profile, traced)
    return {"item": gold.id, "profile": profile.id, "configHash": profile.config_hash, "analysis": {"shortSide": profile.params.get("perception.proxy_short_side"), "fps": profile.params.get("perception.analysis_fps")}, "tracks": dict(counts), "systemTargets": len(set(run.owner.values())), "ignoreBoxes": sum(1 for b in gold.boxes if b.scope == IGNORE), "targets": traced, "floors": scoring.floors(gold)}


# ---------- the retrieval check (design 23 §11.12) ----------


def retrieval(gold: Gold, queries: list[str], search: Any, k: int = 8, corpus: scoring.Corpus | None = None) -> dict[str, Any]:
    """Recall@k of the search part: each required authority of the answers counts as found when it is among the
    top k results of at least one of the item's fixed queries. `search(query, k)` returns the evidence the analyst
    would get (dicts with id, unit_id, label, text). Nothing here reads the answers into a query."""
    groups = scoring.required_groups(gold)
    results = [(q, search(q, k)) for q in queries]
    rows = []
    for group in groups:
        where = [(q, rank) for q, found in results for rank, e in enumerate(found, start=1) if any(scoring.delivered(g, [e], gold.rules) for g in group)]
        best = min(where, key=lambda x: x[1]) if where else None
        # an authority that is not in the index cannot come up whatever the query: told apart
        indexed = None if corpus is None else any(scoring.in_index(g, corpus, gold.rules) for g in group)
        rows.append({"needed": group, "found": bool(where), "rank": best[1] if best else None, "query": best[0] if best else None, "inIndex": indexed})
    hit = sum(1 for r in rows if r["found"])
    missing = sum(1 for r in rows if not r["found"] and r["inIndex"] is False)  # of what was not found, what no query could have found
    return {"item": gold.id, "k": k, "queries": len(queries), "needed": len(rows), "found": hit, "recall": round(hit / len(rows), 4) if rows else None, "notInIndex": missing, "rows": rows}

