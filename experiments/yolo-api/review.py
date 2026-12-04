"""Cross-check live server responses against original timestamps, canonical tracks and groups, and draw MP4s."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from fractions import Fraction
from itertools import combinations
from pathlib import Path
from uuid import uuid4

import av
import cv2

from privframe.core.video.perception.common import iou
from privframe.core.video.io import frame_times, probe, read_pts, sample_indices, sha256_file, upright

ROOT = Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT / "experiments/linked-v2"))
from dataset import read, write  # noqa: E402
from detection_video import COLORS, overlays  # noqa: E402

KINDS = ("face", "person", "plate")


def rows(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def labels_for(u):
    groups = {tid: p["id"] for p in u["persons"] for tid in p["face_tracks"] + p["body_tracks"]}
    for item in [*u["texts"], *u["plates"]]:
        for tid in item["tracks"]:
            groups[tid] = item["id"]
    prefix = {"face": "F", "person": "B", "plate": "LP", "text": "TXT"}
    return {
        t["id"]: {
            "label": f"{prefix[t['kind']]} {t['id']} {groups.get(t['id'], '')}".strip()
            + (" ID?" if t.get("observed_only") else ""),
            "kind": t["kind"],
        }
        for t in u["tracks"]
    }


def draw_detection(image, box, item, direct, scale):
    """Keep line widths and type readable when a 4K original plays in a smaller player."""
    height, width = image.shape[:2]
    x, y, w, h = box
    left, top = max(0, round(x)), max(0, round(y))
    right, bottom = min(width - 1, round(x + w)), min(height - 1, round(y + h))
    color = COLORS[item["kind"]]
    thickness = max(1, round(scale))
    if direct:
        cv2.rectangle(image, (left, top), (right, bottom), color, 2 * thickness)
    else:
        gap, dash = round(13 * scale), round(7 * scale)
        for offset in range(left, right + 1, gap):
            for line in (top, bottom):
                cv2.line(image, (offset, line), (min(right, offset + dash), line), color, thickness)
        for offset in range(top, bottom + 1, gap):
            for line in (left, right):
                cv2.line(image, (line, offset), (line, min(bottom, offset + dash)), color, thickness)
    font = cv2.FONT_HERSHEY_SIMPLEX
    text = item["label"]
    (tw, th), baseline = cv2.getTextSize(text, font, 0.5 * scale, thickness)
    lx = max(0, min(left, width - tw - 5))
    ly = min(height - baseline, max(th + 4, bottom + th + 3 if item["kind"] == "face" else top - 3))
    if ly - th < round(24 * scale):
        ly = min(height - baseline, max(top, round(24 * scale)) + th + round(5 * scale))
    cv2.rectangle(image, (lx, ly - th - 3), (lx + tw + 4, ly + baseline), (28, 30, 33), -1)
    cv2.putText(image, text, (lx + 2, ly), font, 0.5 * scale, color, thickness, cv2.LINE_AA)


def original_overlay(path, movie, meta, pts, u, name):
    """Draw on decoded original upright pixels. Preserve every PTS relative to the first source frame."""
    labels = labels_for(u)
    by_frame = overlays(u, labels, len(pts))
    tb = Fraction(*meta.time_base)
    boundaries = {s["start_frame"]: s["id"] for s in u["segments"]}
    counts = Counter()
    temporary = movie.with_name(f".detections-{uuid4().hex}.mp4")
    try:
        with (
            av.open(str(path)) as src,
            av.open(
                str(temporary),
                "w",
                options={"movflags": "+faststart", "video_track_timescale": str(tb.denominator)},
            ) as dst,
        ):
            video = src.streams.video[0]
            stream = dst.add_stream(
                "libx264",
                rate=video.average_rate,
                options={"preset": "ultrafast", "crf": "23", "threads": "3"},
            )
            stream.width, stream.height = meta.display_width, meta.display_height
            stream.pix_fmt = "yuv420p"
            stream.time_base = stream.codec_context.time_base = tb
            display_scale = max(1.0, stream.width / 1280)
            num = 0
            scene = ""
            for f, source in enumerate(src.decode(video)):
                require(source.pts * source.time_base == pts[f] * tb, f"원본 복호화 PTS 불일치 f{f}")
                img = upright(source.to_ndarray(format="bgr24"), meta.rotation)
                scene = boundaries.get(f, scene)
                for box, item, direct in by_frame[f]:
                    draw_detection(img, box, item, direct, display_scale)
                    counts["direct" if direct else "interpolated"] += 1
                text = f"{name}  {scene}  f{f}  {float((pts[f] - pts[0]) * tb):.3f}s   F:face  B:body  LP:plate  TXT:OCR   solid:observed  dash:interpolated"
                cv2.rectangle(
                    img,
                    (0, 0),
                    (min(stream.width, round(915 * display_scale)), round(24 * display_scale)),
                    (20, 20, 20),
                    -1,
                )
                cv2.putText(
                    img,
                    text,
                    (round(5 * display_scale), round(17 * display_scale)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.5 * display_scale,
                    (245, 245, 245),
                    round(display_scale),
                    cv2.LINE_AA,
                )
                annotated = av.VideoFrame.from_ndarray(img, format="bgr24")
                annotated.pts, annotated.time_base = pts[f] - pts[0], tb
                for packet in stream.encode(annotated):
                    dst.mux(packet)
                num += 1
            require(num == len(pts), "복호화된 원본 프레임 수 불일치")
            for packet in stream.encode():
                dst.mux(packet)
        saved_pts, saved_tb = read_pts(temporary)
        require(
            len(saved_pts) == len(pts)
            and all(a * saved_tb == (b - pts[0]) * tb for a, b in zip(saved_pts, pts)),
            "검수 MP4 프레임 수·PTS 불일치",
        )
        temporary.replace(movie)
    finally:
        temporary.unlink(missing_ok=True)
    return {
        "file": movie.name,
        "sha256": sha256_file(movie),
        "frames": len(pts),
        "display_size": [meta.display_width, meta.display_height],
        "original_relative_pts_equal": True,
        "boxes_drawn": dict(counts),
        "audio": False,
    }


def audit(case, run, meta, pts, u):
    base = case / "perception"
    evidence = base / "yolo-api"
    samples, batches = rows(evidence / "samples.jsonl"), rows(evidence / "batches.jsonl")
    maps, models = read(evidence / "track-map.json"), read(evidence / "models.json")
    tracks = {t["id"]: t for t in read(base / "tracks.json")}
    require(
        list(tracks.values()) == [t for t in u["tracks"] if t["kind"] in KINDS],
        "통합 결과에서 YOLO 트랙이 누락·변경됨",
    )
    require(meta.sha256 == run["sha256"] and pts == read(case / "pts.json"), "원본 SHA-256 또는 PTS 불일치")
    times, tb = frame_times(pts, meta.time_base), Fraction(*meta.time_base)
    proxy_pts, proxy_tb = read_pts(case / "proxy.mp4")
    require(
        len(proxy_pts) == len(pts)
        and all((p - proxy_pts[0]) * proxy_tb == (q - pts[0]) * tb for p, q in zip(proxy_pts, pts)),
        "프록시 타임라인 불일치",
    )
    expected = {s["id"]: sample_indices(times, 12, s["start_frame"], s["end_frame"]) for s in u["segments"]}
    ordered = [i for seq in expected.values() for i in seq]
    plotted = {s["frame_index"]: s for s in samples}
    require([s["frame_index"] for s in samples] == ordered, "12fps 장면별 프레임 표본과 요청이 다름")
    frames_in_session, sessions = defaultdict(list), {}
    for b in batches:
        key, req = (b["segment"], b["kind"]), b["tracking_request"]
        fresh = key not in sessions
        sessions.setdefault(key, req["session"])
        response = b["response_meta"]
        tr = response["track"]
        require(
            req["reset"] is fresh and req["session"] == tr["session"] == sessions[key],
            "서버 세션 초기화·연결 오류",
        )
        require(
            tr["first_frame"] == b["frames"][0] and tr["last_frame"] == b["frames"][-1],
            "서버 보고 원본 구간 불일치",
        )
        require(
            response["model"]["weights_sha256"] == models[b["kind"]]["weights_sha256"],
            "응답 가중치 지문 불일치",
        )
        frames_in_session[key].extend(b["frames"])
    require(len(set(sessions.values())) == len(sessions), "장면 또는 종류 간 세션 중복")
    require(
        all(frames_in_session[s, k] == frames for s, frames in expected.items() for k in KINDS),
        "모델별 요청 누락·중복",
    )
    collisions = {
        (b["segment"], b["kind"], ev["server_track_id"], ev["frame_index"]): ev
        for b in batches
        for ev in b.get("id_collisions", [])
    }
    remaining_collisions = set(collisions)
    observed, merged_duplicates = {}, set()
    hash_checks = 0
    with av.open(str(case / "proxy.mp4")) as stream:
        proxy = stream.streams.video[0]
        pw, ph = proxy.width, proxy.height
        for f, frame in enumerate(stream.decode(proxy)):
            if f not in plotted:
                continue
            sample = plotted[f]
            ident = f"f{f:08d}"
            require(
                sample["id"] == ident and sample["pts"] == pts[f] and abs(sample["time_s"] - times[f]) < 1e-8,
                f"프레임 메타 불일치 {f}",
            )
            require(
                (sample["width"], sample["height"]) == (pw, ph) and set(sample["raw"]) == set(KINDS),
                "응답 크기·종류 불일치",
            )
            ok, encoded = cv2.imencode(
                ".png", frame.to_ndarray(format="bgr24"), [cv2.IMWRITE_PNG_COMPRESSION, 1]
            )
            require(
                ok and hashlib.sha256(encoded).hexdigest() == sample["png_sha256"],
                f"재복호화 PNG가 실제 송신 바이트와 다름 f{f}",
            )
            hash_checks += 1
            for kind, raw in sample["raw"].items():
                require(
                    raw["id"] == ident and (raw["width"], raw["height"]) == (pw, ph),
                    "서버 프레임 식별자·크기 불일치",
                )
                raw_groups = defaultdict(list)
                for index, d in enumerate(raw["detections"]):
                    raw_groups[d["track_id"]].append(index)
                for number, members in raw_groups.items():
                    key = (sample["segment"], kind, number, f)
                    event = collisions.get(key)
                    if len(members) == 1:
                        require(event is None, "단일 관측에 중복 표시")
                        observed[(*key, None)] = raw["detections"][members[0]]
                        continue
                    require(
                        event is not None and members == event["raw_indices"], "중복 ID의 원응답 근거 누락"
                    )
                    remaining_collisions.remove(key)
                    clusters = event["clusters"]
                    kept_indices = event["retained_indices"]
                    require(
                        sorted(i for group in clusters for i in group) == members
                        and len(kept_indices) == len(clusters),
                        "중복 원문 분할 불일치",
                    )
                    for group, winner in zip(clusters, kept_indices):
                        for a, b in combinations(group, 2):
                            aa, bb = raw["detections"][a]["box"], raw["detections"][b]["box"]
                            require(
                                iou(aa, bb) >= 0.979
                                and max(
                                    abs(q - r)
                                    for q, r in zip(
                                        (aa[0], aa[1], aa[0] + aa[2], aa[1] + aa[3]),
                                        (bb[0], bb[1], bb[0] + bb[2], bb[1] + bb[3]),
                                    )
                                )
                                <= 0.52,
                                "서로 다른 위치의 박스가 중복 축약됨",
                            )
                        require(
                            winner in group
                            and raw["detections"][winner]["score"]
                            == max(raw["detections"][i]["score"] for i in group),
                            "중복 대표 박스 점수 불일치",
                        )
                        for i in group:
                            if i != winner:
                                merged_duplicates.add((*key, i))
                        subindex = winner if event["status"] == "ambiguous_server_id" else None
                        observed[(*key, subindex)] = raw["detections"][winner]
    require(not remaining_collisions, "대조되지 않은 중복 메타데이터")
    require(hash_checks == len(samples), "선택된 프레임의 PNG 지문 검증 누락")
    accounted, assigned = set(), set()
    max_axis_error = max_gap_fill_error = 0.0
    kept, rejected, filled = Counter(), Counter(), Counter()
    for row in maps:
        seg, kind, number = row["segment"], row["kind"], row["server_track_id"]
        require(row["server_session"] == sessions[seg, kind], "트랙 출처 세션 오류")
        source_index = row.get("raw_detection_index")
        joined_frames = row["rejected_frames"] + row["observed_frames"]
        if source_index is not None:
            require(
                row["status"] == "ambiguous_server_id"
                and len(joined_frames) == 1
                and not row["interpolated_frames"],
                "미확정 위치가 다른 프레임에 연결됨",
            )
        elif row["observed_frames"]:
            a, b = row["observed_frames"][0], row["observed_frames"][-1]
            require(
                not any(
                    a < f < b and ev["status"] == "ambiguous_server_id"
                    for (s, k, n, f), ev in collisions.items()
                    if (s, k, n) == (seg, kind, number)
                ),
                "미확정 프레임을 가로지르는 보간",
            )
        for f in joined_frames:
            key = (seg, kind, number, f, source_index)
            require(key in observed and key not in accounted, "검출이 중복 분류되거나 증거 없음")
            accounted.add(key)
        rejected[kind] += len(row["rejected_frames"])
        tid = row["track_id"]
        if tid is None:
            continue
        require(tid not in assigned and tid in tracks, "캡스톤 ID 중복·누락")
        assigned.add(tid)
        t = tracks[tid]
        require((t["segment"], t["kind"]) == (seg, kind), "트랙 장면·종류 불일치")
        require(bool(t.get("observed_only")) == (source_index is not None), "단일 프레임 표시 플래그 불일치")
        direct = {p["f"]: p for p in t["points"] if p["score"] > 0}
        require(
            list(direct) == row["observed_frames"]
            and [p["f"] for p in t["points"] if not p["score"]] == row["interpolated_frames"],
            "보간·관측점이 뒤바뀜",
        )
        lo, hi = expected[seg][0], expected[seg][-1]
        require(
            all(lo <= p["f"] <= hi and abs(p["t"] - times[p["f"]]) < 1e-8 for p in t["points"]),
            "구간 밖이거나 시각 불일치",
        )
        seq = [p["f"] for p in t["points"]]
        require(seq == sorted(set(seq)), "저장 트랙의 프레임 역전·중복")
        for f, point in direct.items():
            d = observed[seg, kind, number, f, source_index]
            x, y, w, h = d["box"]
            left, top = max(0, x), max(0, y)
            rect = (left, top, min(w + min(x, 0), pw - left), min(h + min(y, 0), ph - top))
            sx, sy = meta.display_width / pw, meta.display_height / ph
            expect = [v * s for v, s in zip(rect, (sx, sy, sx, sy))]
            for i, limit in [(0, meta.display_width), (1, meta.display_height)]:
                expect[i + 2] = min(expect[i + 2], limit - expect[i])
            max_axis_error = max(max_axis_error, *(abs(a - b) for a, b in zip(point["box"], expect)))
            require(abs(point["score"] - d["score"]) <= 0.000501, "직접 관측 신뢰도 불일치")
        for p in t["points"]:
            x, y, w, h = p["box"]
            require(
                min(x, y) >= 0
                and min(w, h) > 0
                and x + w <= meta.display_width + 0.101
                and y + h <= meta.display_height + 0.101,
                "박스 원본 표시 영역 일탈",
            )
            if p["score"] == 0:
                left = max(f for f in direct if f < p["f"])
                right = min(f for f in direct if f > p["f"])
                ratio = (p["f"] - left) / (right - left)
                prev, nxt = direct[left]["box"], direct[right]["box"]
                max_gap_fill_error = max(
                    max_gap_fill_error,
                    *(abs(v - (a + (b - a) * ratio)) for v, a, b in zip(p["box"], prev, nxt)),
                )
        kept[kind] += len(direct)
        filled[kind] += len(row["interpolated_frames"])
    require(
        accounted == observed.keys() and assigned == tracks.keys(), "서버 관측·트랙 간 설명되지 않은 누락"
    )
    require(max_axis_error <= 0.051 and max_gap_fill_error <= 0.16, "박스 원본 환산·프레임 보간 오차 초과")
    population = read(base / "persons.json")
    person_tracks = Counter(t for p in population["persons"] for t in p["face_tracks"] + p["body_tracks"])
    require(
        person_tracks == Counter({t: 1 for t, row in tracks.items() if row["kind"] in {"face", "person"}}),
        "인물 그룹 소속 중복/누락",
    )
    for p in population["persons"]:
        require(
            all(tracks[t]["kind"] == "face" for t in p["face_tracks"])
            and all(tracks[t]["kind"] == "person" for t in p["body_tracks"]),
            "얼굴·전신 그룹 타입 혼동",
        )
    return {
        "status": "passed",
        "sha256": meta.sha256,
        "frames": len(pts),
        "proxy_size": [pw, ph],
        "time_base": list(meta.time_base),
        "proxy_source_relative_pts_equal": True,
        "samples": len(samples),
        "png_hash_checks": hash_checks,
        "http_batches": len(batches),
        "models": {k: {"id": v["id"], "weights_sha256": v["weights_sha256"]} for k, v in models.items()},
        "session_count": len(sessions),
        "segments": len(expected),
        "raw_detections": len(observed) + len(merged_duplicates),
        "server_id_collision_events": dict(Counter(c["status"] for c in collisions.values())),
        "observed_only_tracks": sum(bool(t.get("observed_only")) for t in tracks.values()),
        "merged_duplicate_observations": len(merged_duplicates),
        "raw_by_kind": dict(Counter(k[1] for k in observed) + Counter(k[1] for k in merged_duplicates)),
        "kept_observations": dict(kept),
        "rejected_observations": dict(rejected),
        "interpolated_sample_points": dict(filled),
        "tracks_by_kind": dict(Counter(t["kind"] for t in tracks.values())),
        "groups": len(population["persons"]),
        "ambiguous_pairs": len(population["ambiguities"]),
        "independent_xy_scaling_max_error_px": round(max_axis_error, 5),
        "interpolated_point_max_error_px": round(max_gap_fill_error, 5),
        "raw_track_partition_complete": True,
        "raw_tracks_equal_integrated": True,
        "group_coverage_complete": True,
    }


def review(output, ids):
    videos = sorted((output / "videos").iterdir())
    for saved in videos:
        if ids and saved.name not in ids:
            continue
        run = read(saved / "run.json")
        case = output / "cases" / run["case_id"]
        if not (case / "understanding.json").is_file():
            print(saved.name, "통합 전", flush=True)
            continue
        u = read(case / "understanding.json")
        movie = saved / "detections.mp4"
        token = [run["case_id"], sha256_file(case / "understanding.json"), sha256_file(Path(__file__))]
        verification = saved / "verification.json"
        if (
            verification.is_file()
            and read(verification).get("inputs") == token
            and movie.exists()
            and sha256_file(movie) == read(verification)["overlay"]["sha256"]
        ):
            continue
        try:
            meta, pts = probe(case / "original.mp4")
            checks = audit(case, run, meta, pts, u)
            print(saved.name, "원응답·PTS·좌표·그룹 검증", flush=True)
            checks["overlay"] = original_overlay(case / "original.mp4", movie, meta, pts, u, saved.name)
            write(verification, {**checks, "inputs": token})
            print(saved.name, movie, flush=True)
        except Exception as exc:
            write(saved / "review-failure.json", {"type": type(exc).__name__, "error": str(exc)})
            raise


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("--ids", nargs="+")
    args = cli.parse_args()
    review(args.output.resolve(), args.ids)
