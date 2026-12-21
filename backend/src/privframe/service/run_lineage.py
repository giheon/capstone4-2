"""Read-only projections over a single run's retained artifacts; never rerun a component."""

from __future__ import annotations

import json
from pathlib import Path

from privframe.service.errors import ServiceError


def load(root, name, default=None):
    path = root / name
    if not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
        return default
    try:
        return json.loads(path.read_bytes())
    except (ValueError, OSError) as exc:
        raise ServiceError(422, "저장 자료를 읽을 수 없습니다.") from exc


def pointer(obj, path):
    for part in path[1:].split("/") if path else []:
        part = part.replace("~1", "/").replace("~0", "~")
        obj = obj[int(part)] if isinstance(obj, list) else obj[part]
    return obj


def coverage(root: Path, group: str):
    capture = load(root, "analyst/first-model-input.json", {})
    if capture.get("case_id") != root.name or capture.get("capture_point") != "model_dispatch":
        return []
    u = load(root, "understanding.json", {})
    ledger = u.get("linked_observations") or {}
    prefixes = []
    for kind in ("scenes", "people"):
        for i, item in enumerate(ledger.get(kind, [])):
            if item.get("request_dir") != group:
                continue
            prefixes.append(f"/linked_observations/{kind}/{i}/")
            if kind == "scenes":
                prefixes.extend(
                    f"/segments/{j}/description/"
                    for j, s in enumerate(u.get("segments", []))
                    if s.get("id") == item.get("segment_id")
                )
    lines = capture.get("human_text", "").splitlines()
    rows = []
    for path, pos in capture.get("coverage", {}).items():
        if not path.startswith(tuple(prefixes)):
            continue
        try:
            line = pos["line"]
            if line < 1 or pos["column"] < 0:
                continue
            text = lines[line - 1]
            literal, _ = json.JSONDecoder().raw_decode(text[pos["column"] :])
            value, expected = pointer(literal, pos["pointer"]), pointer(u, path)
            same = type(value) is type(expected) and value == expected
            rows.append(dict(path=path, line=line, value=value, text=text, matched=same))
        except (IndexError, KeyError, ValueError, TypeError):
            rows.append(dict(path=path, matched=False))
    return rows


def frame_data(root, mode, track_id, decision, frame):
    u = load(root, "understanding.json", {})
    detail = load(root, "case.json", {}).get("detail", {})
    video = detail.get("video") or {}
    pts = load(root, "pts.json", [])
    regions = load(root, "regions.json") if mode == "render" else None
    source = "understanding.json" if u else None
    track_rows = u.get("tracks", [])
    persons = u.get("persons", [])
    targets = [*persons, *u.get("texts", []), *u.get("plates", [])]
    outline_ids = set()
    segments = []
    if mode in {"detection", "group"}:
        direct = load(root, "perception/tracks.json")
        if direct is not None:
            track_rows, source = direct, "perception/tracks.json"
        if mode == "group":
            groups = load(root, "perception/persons.json")
            if groups is not None:
                persons = groups.get("persons", [])
            targets = persons
            track_rows = [t for t in track_rows if t["kind"] in {"face", "body", "person"}]
    elif mode == "assembled":
        # Match VideoUnderstanding.tracks_for: use a plate's fused outline when retained.
        # A raw track may still belong to another target in the same frame.
        replaced = set()
        targets = [*persons, *u.get("texts", [])]
        outlines = []
        for plate in u.get("plates", []):
            outline = plate.get("outline") or []
            if outline:
                replaced.update(plate.get("tracks", []))
                ids = [t["id"] for t in outline]
                outline_ids.update(ids)
                outlines.extend(outline)
                targets.append({"id": plate["id"], "tracks": ids})
            else:
                targets.append(plate)
        kept = {
            tid for target in targets for key in ("tracks", "face_tracks", "body_tracks")
            for tid in target.get(key, [])
        }
        superseded = replaced - kept
        track_rows = [t for t in track_rows if t["id"] not in superseded] + outlines
    elif mode == "ocr":
        ocr = load(root, "perception/texts.json")
        if ocr is not None:
            track_rows, source = ocr.get("tracks", []), "perception/texts.json"
            targets = ocr.get("texts", [])
        else:
            track_rows = [t for t in track_rows if t["kind"] == "text"]
    elif mode == "scene":
        saved_segments = load(root, "perception/segments.json")
        segments = u.get("segments", []) if saved_segments is None else saved_segments
        if saved_segments is not None:
            source = "perception/segments.json"
        track_rows = []
    elif mode == "render":
        source = "regions.json" if regions is not None else None
        track_rows = []
    tracks = {t["id"]: t for t in track_rows}
    owners = {}
    for target in targets:
        for tid in target.get("tracks", []) + target.get("face_tracks", []) + target.get("body_tracks", []):
            owners.setdefault(tid, []).append(target["id"])
    if track_id and track_id not in tracks:
        raise ServiceError(404, "저장된 트랙이 없습니다.")
    mapping = {r["track_id"]: r for r in load(root, "perception/yolo-api/track-map.json", [])}
    points = [p["f"] for t in tracks.values() if not track_id or track_id == t["id"] for p in t["points"]]
    selected = [
        int(f) for f, rs in (regions or {}).items() if any(not decision or r[5] == decision for r in rs)
    ]
    if mode == "scene":
        points = [f for segment in segments for f in segment.get("keyframes", [])]
    frames = sorted(set(selected if mode == "render" else points))
    index = frame if frame is not None else next(iter(frames), 0)
    total = len(pts) or video.get("frameCount", 0)
    if total and index >= total:
        raise ServiceError(422, "원본 프레임 범위를 벗어났습니다.")
    boxes = []
    if mode == "render":
        for x, y, w, h, shape, did, *_ in (regions or {}).get(str(index), []):
            if not decision or did == decision:
                boxes.append(dict(id=did, box=[x, y, w, h], shape=shape, source="렌더 영역"))
    else:
        for tid, t in tracks.items():
            if track_id and tid != track_id:
                continue
            for p in t["points"]:
                if p["f"] != index:
                    continue
                m = mapping.get(tid, {}) if source == "perception/tracks.json" else {}
                provenance = (
                    "직접 관측"
                    if index in m.get("observed_frames", [])
                    else "보간"
                    if index in m.get("interpolated_frames", [])
                    else "저장 좌표"
                )
                boxes.append(
                    dict(
                        id=tid,
                        box=p["box"],
                        kind=t["kind"],
                        source="통합 번호판 외곽" if tid in outline_ids else provenance,
                        owners=owners.get(tid, []),
                        score=p.get("score"),
                    )
                )
    out = dict(
        video=video,
        frame=index,
        pts=pts[index] if index < len(pts) else None,
        total=total,
        previous=next((f for f in reversed(frames) if f < index), None),
        next=next((f for f in frames if f > index), None),
        boxes=boxes,
        tracks=[dict(id=k, kind=t["kind"], owners=owners.get(k, [])) for k, t in tracks.items()],
        source=source,
    )
    if mode == "group":
        out["persons"] = [
            {k: v for k, v in person.items() if k in {"id", "face_tracks", "body_tracks"}}
            for person in persons
        ]
    if mode == "ocr":
        readings = load(root, "perception/ocr_readings.json", {}).get("tracks", {})
        out["readings"] = [
            dict(track=k, **r)
            for k, rs in readings.items()
            if not track_id or k == track_id
            for r in rs
            if r["f"] == index
        ]
    if mode == "candidates":
        out["candidates"] = [
            {
                k: v
                for k, v in row.items()
                if k in {"kind", "plateTracks", "texts", "sources", "status", "basis", "reason", "confidence"}
            }
            for row in load(root, "perception/candidates.json", [])
        ]
    if mode == "scene":
        out["segments"] = [
            {k: v for k, v in s.items() if k in {"id", "start_frame", "end_frame", "keyframes", "label"}}
            for s in segments
        ]
    return out
