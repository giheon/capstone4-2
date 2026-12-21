"""Compile a comparable YOLO README from observed gold labels, HTTP records and analyst receipts."""

import argparse
from collections import Counter
from pathlib import Path

import httpx
from privframe.core.infra.settings import CoreSettings
from tracking_off import ROOT, ON, KINDS
from tracking_off_review import link
from dataset import read, write

NAMES = {"face": "얼굴", "person": "몸", "plate": "번호판"}
VIDEO = ROOT / "backend/src/privframe/core/video"


def usage(case, report):
    path = report / "analyst-usage.json"
    provider = read(case / "analyst/model-reply.json")["result"]["llm_output"]["id"]
    if not path.is_file():
        token = CoreSettings().openrouter_api_key.get_secret_value()
        response = httpx.get(
            "https://openrouter.ai/api/v1/generation",
            params={"id": provider},
            headers={"Authorization": "Bearer " + token},
            timeout=40,
        )
        response.raise_for_status()
        data = response.json()["data"]
        write(
            path,
            {
                "attempt": case.name,
                "provider": {
                    k: data[k]
                    for k in (
                        "id",
                        "model",
                        "native_tokens_prompt",
                        "native_tokens_completion",
                        "native_tokens_cached",
                    )
                },
            },
        )
    rec = read(path)
    assert rec["attempt"] == case.name and rec["provider"]["id"] == provider
    return rec["provider"]["native_tokens_prompt"]


def table(*cells):
    return "| " + " | ".join(map(str, cells)) + " |"


def audit_coordinates(folder, case):
    from privframe.core.video.io import frame_times, probe

    source = ROOT / read(case / "run.json")["source"]["paths"][0]
    meta, pts = probe(source)
    times = frame_times(pts, meta.time_base)
    frames = {}
    for file in folder.glob("raw/[0-9]*.json"):
        record = read(file)
        for frame, row in zip(record["frames"], record["results"], strict=True):
            key = (record["segment"], record["kind"], frame)
            assert key not in frames
            width, height = row["width"], row["height"]
            scale = meta.display_height / height
            observations = []
            for detection in row["detections"]:
                x, y, w, h = detection["box"]
                left, top = max(0, x), max(0, y)
                right, bottom = min(width, x + w), min(height, y + h)
                box = (left * scale, top * scale, (right - left) * scale, (bottom - top) * scale)
                observations.append((round(detection["score"], 3), box))
            frames[key] = observations

    def clipped(box):
        x, y, w, h = box
        return (x, y, min(w, meta.display_width - x), min(h, meta.display_height - y))

    def distance(a, b):
        return max(abs(x - y) for x, y in zip(a, b, strict=True))

    counts = Counter()
    maximum = 0
    for track in read(case / "perception/tracks.json"):
        last_frame, last_raw = None, None
        pending = []
        for point in track["points"]:
            frame = point["f"]
            key = (track["segment"], track["kind"], frame)
            assert key in frames and point["t"] == times[frame]
            if not point["score"]:
                assert last_frame is not None
                pending.append(point)
                continue
            candidates = [box for score, box in frames[key] if score == point["score"]]
            assert candidates, (folder.name, track["id"], frame)
            raw = min(candidates, key=lambda box: distance(clipped(box), point["box"]))
            maximum = max(maximum, distance(clipped(raw), point["box"]))
            counts["direct"] += 1
            for between in pending:
                assert last_frame is not None and last_raw is not None
                ratio = (between["f"] - last_frame) / (frame - last_frame)
                assert 0 < ratio < 1
                expected = tuple(a + (b - a) * ratio for a, b in zip(last_raw, raw, strict=True))
                maximum = max(maximum, distance(clipped(expected), between["box"]))
                counts["interpolated"] += 1
            last_frame, last_raw = frame, raw
            pending.clear()
        assert not pending
    assert maximum <= 0.050001, (folder.name, maximum)
    write(
        folder / "coordinate-check.json",
        dict(
            attempt=case.name,
            observations=counts,
            max_original_pixel_error=round(maximum, 6),
            max_permitted_pixel_error=0.050001,
            time_and_segment_checked=True,
        ),
    )
    return counts


def compare_gold(folder, old_path):
    baseline = read(old_path)["rows"]
    measured = read(folder / "gold-track-matches.json")["rows"]
    changes = {kind: Counter() for kind in KINDS}
    groups = {kind: {} for kind in KINDS}
    for old, new in zip(baseline, measured, strict=True):
        assert all(new[key] == old[key] for key in ("target", "frame", "kind", "box"))
        if old["hit"] == new["hit"]:
            continue
        kind, target = old["kind"], old["target"]
        direction, hit = ("gained", new) if new["hit"] else ("lost", old)
        changes[kind][direction] += 1
        direct = "direct" if hit["direct"] else "interpolated"
        changes[kind][f"{direction}_{direct}"] += 1
        bucket = groups[kind].setdefault(target, Counter())
        bucket[direction] += 1
    write(folder / "gold-changes.json", {"by_kind": changes, "by_annotated_target": groups})
    return changes


def index_raw(folder):
    raw = folder / "raw"
    lines = [
        "# 프레임 배치별 실제 YOLO 응답",
        "",
        "얼굴·몸·번호판에 보낸 원본 프레임 번호, PNG SHA-256, 요청 옵션, 추적 상태 및 실제 검출 응답을 함께 보관했다.",
        "",
        "| 장면 | 원본 프레임 (처음~끝) | 얼굴 | 몸 | 번호판 |",
        "|---|---|---|---|---|",
    ]
    for face in sorted(raw.glob("[0-9]*-face.json")):
        batch = read(face)
        stem = face.name.split("-")[0]
        links = [link("원응답", raw / f"{stem}-{kind}.json", raw) for kind in KINDS]
        lines.append(table(batch["segment"], f"{batch['frames'][0]}~{batch['frames'][-1]}", *links))
    (raw / "README.md").write_text("\n".join(lines) + "\n")
    doc = folder / "README.md"
    updated = doc.read_text().replace("](raw)", "](raw/README.md)")
    if "](coordinate-check.json)" not in updated:
        updated += "\n[프레임 시각·원검출 좌표·보간 대조](coordinate-check.json)\n"
    if "](gold-changes.json)" not in updated:
        updated += "\n[대상별 주석 일치 증감 · 직접 검출 및 보간](gold-changes.json)\n"
    if (folder / "offline-track-check.json").is_file() and "](offline-track-check.json)" not in updated:
        updated += "\n[동일 원응답으로 캡스톤 트랙 전체 재계산](offline-track-check.json)\n"
    doc.write_text(updated)


def main(root):
    registry = [i["id"] for i in read(root / "verified/inventory.json") if i["registered"]]
    old_tokens = read(ON.parents[1] / "evidence-comparison.json")["videos"]
    canonical = read(root / "verified/summary.json")
    assert set(canonical) == set(registry)
    replay = read(root / "verified/final-code-check.json")
    assert len(replay["cases"]) == len(registry) and not replay["pending"] and not replay["running_attempts"]
    assert all(v["status"] == "equivalent" for v in replay["cases"])
    counts = Counter()
    matched = Counter()
    scores = {k: Counter() for k in KINDS}
    common = Counter()
    vlm = Counter()
    mappings = Counter()
    totals = Counter()
    rows = []
    review_rows = []
    failures = []
    summary = {}

    def local_link(name, path):
        return link(name, path, root)

    for video in registry:
        folder = root / "videos" / video
        d = read(folder / "verification.json")
        raw = d["capture"]
        case = root / "verified/videos" / video / d["attempt"]
        coord = audit_coordinates(folder, case)
        counts.update({"direct_points": coord["direct"], "interpolated_points": coord["interpolated"]})
        compare_gold(folder, ON / video / "gold-tracks.json")
        index_raw(folder)
        assert canonical[video]["attempt"] == case.name
        assert d["original_pts_checked"] == raw["frames"] and raw["server_track_ids"] == 0
        common.update(d["common"])
        common.update(
            {
                "on_available": d["old_face_body"]["n"],
                "on_same": d["old_face_body"]["same"],
                "off_available": d["local_face_body"].get("matched_pairs", 0),
                "off_same": d["local_face_body"].get("same_group", 0),
            }
        )
        vlm.update(d["audit"])
        mappings.update(d["mapping"])
        counts.update({k: raw[k] for k in ("samples", "frames", "http_batches")})
        totals.update(raw["raw_boxes"])
        matched.update(raw["identical_box_frames"])
        tracks = Counter(t["kind"] for t in read(case / "perception/tracks.json"))
        for k in KINDS:
            scores[k].update(d["gold_scores"][k])
            scores[k]["old"] += d["old_gold_hits"].get(k, 0)
        n = usage(case, folder)
        o = old_tokens[video]["yolo"]["analyst_usage"]["native_tokens_prompt"]
        counts.update(
            {"new_tokens": n, "old_tokens": o, "groups": d["raw_groups"], "old_groups": d["old_raw_groups"]}
        )
        gt = d["common"]
        a = d["audit"]
        rows.append(
            table(
                local_link(video, folder / "README.md"),
                local_link("MP4 열기", folder / "detections.mp4"),
                " / ".join(str(tracks[k]) for k in KINDS),
                f"{d['old_raw_groups']} → {d['raw_groups']}",
                raw["samples"],
                local_link("API·추적·주석 대조", folder / "README.md"),
            )
        )
        review_rows.append(
            table(
                video,
                f"{gt['on']} → {gt['off']} / {gt['total']}",
                f"{a.get('scene', 0)}/{a['scene_attempted']}",
                f"{a.get('person', 0)}/{a.get('person_attempted', 0)}",
                local_link("입력·출력", case / "README.md"),
                local_link("첫 메시지", case / "analyst/first-message.txt"),
                f"{o:,} → {n:,}",
            )
        )
        if d["failed_sources"]:
            failures.append(f"- {video} · " + ", ".join(d["failed_sources"]))
        summary[video] = dict(attempt=case.name, raw_tracks=tracks, first_tokens=n, server_on_first_tokens=o)
    report = dict(
        capture=counts,
        raw_boxes=totals,
        identical_box_frames=matched,
        gold=scores,
        paired_groups=common,
        vlm=vlm,
        mapping=mappings,
        videos=summary,
    )
    write(root / "summary.json", report)
    lines = [
        "# 얼굴·몸·번호판 YOLO API 검수 · 서버 추적 OFF",
        "",
        f"같은 원본 {len(registry)}편에 세 YOLO 검출 API를 새로 호출했다. 서버에는 추적 세션을 보내지 않았고, 캡스톤에서 기존 로컬 추적·그룹핑 경로를 실행했다. 비교 기준은 같은 입력으로 서버 추적을 켠 linked-v2 실행이다. 영상의 실선은 직접 관측, 점선은 트랙 내부 보간이다.",
        "",
        " · ".join(
            [
                local_link("기존 YOLO API 검수", ROOT / "data/experiments/video/yolo-api-20261204/README.md"),
                local_link("서버 ON의 VLM 검수", ON.parents[1] / "README.md"),
                local_link("이번 영상별 프롬프트·출력", root / "verified/README.md"),
                *(
                    [local_link("R02 실제 이미지 대조", root / "R02-review.md")]
                    if (root / "R02-review.md").is_file()
                    else []
                ),
            ]
        ),
        "",
        "| 영상 | 원본 해상도 검출 영상 | 얼굴 / 몸 / 번호판 트랙 | 원 인물 그룹 ON → OFF | 전송 프레임 | 상세 |",
        "|---|---|---:|---:|---:|---|",
        *rows,
        "",
        "## 추적 해제와 원검출",
        "",
        f"각 모델에 같은 PNG {counts['samples']:,}장씩을 보냈다. 총 {counts['http_batches']:,}개 응답 배치에서 요청의 track 항목 생략, 서버 세션·서버 track_id·tracking 소요시간 항목 부재를 확인했다. 두 실행의 원본 SHA, PNG SHA, 장면, 프레임 번호, 모델 및 가중치 지문과 호출 옵션을 대조했다. 검수 MP4 {len(registry)}편과 원본 {counts['frames']:,}프레임의 표시 시각이 일치했다. 직접 관측 {counts['direct_points']:,}개와 보간 표본 {counts['interpolated_points']:,}개의 대상 종류·장면·프레임·시각을 대조했고, 원응답에서 재계산한 원본 픽셀 좌표와의 차이는 저장 반올림 이내(0.05px)였다.",
        "",
        "| 종류 | 서버 OFF 원검출 박스 | ON과 박스·점수가 모두 같은 프레임 | ON 주석 일치 | OFF 주석 일치 | 전체 주석 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for k in KINDS:
        s = scores[k]
        lines.append(
            table(
                NAMES[k],
                f"{totals[k]:,}",
                f"{matched[k]:,} / {counts['samples']:,}",
                f"{s['old']:,}",
                f"{s['hit']:,}",
                f"{s['annotated']:,}",
            )
        )
    lines += [
        "",
        "두 실행에서 같은 주석 박스와 IoU ≥ 0.3인 채택 트랙이 있는지 검사했다. 표의 주석 일치에는 직접 검출 사이 보간이 포함된다.",
        "",
        f"얼굴·몸이 두 방식 모두에서 검출된 동일 인물·프레임 {common['total']:,}개 중, 두 박스를 같은 원그룹에 배정한 표본은 {common['on']:,} → {common['off']:,}개다. ON에서 틀리고 OFF에서 맞은 표본은 {common['gained']:,}개, 반대는 {common['lost']:,}개다. 전체 원그룹은 {counts['old_groups']} → {counts['groups']}개다.",
        "",
        f"각 방식이 독립적으로 얼굴·몸을 모두 찾은 주석은 ON {common['on_available']:,}개(같은 그룹 {common['on_same']:,}개), OFF {common['off_available']:,}개(같은 그룹 {common['off_same']:,}개)다. 위의 공통 표본 지표는 한쪽에서 얼굴이나 몸이 빠진 경우를 제외한다.",
        "",
        "## 캡스톤에서 적용한 알고리즘",
        "",
        "1. 장면마다 얼굴·몸·번호판의 별도 BoT-SORT 추적기에 실제 프레임 시각과 해당 종류의 박스를 넣는다. 카메라 움직임 보정은 몸에 적용한다. 첫 프레임에서 ID를 못 받은 관측은 최근 박스와 IoU로 연결하고, 시작·단발 신뢰도 조건을 통과한 트랙만 유지한다. 캡스톤이 누락된 중간 표본을 선형 보간하고 원본 픽셀 좌표로 환산한다. "
        + local_link("추적 구현", VIDEO / "tracking/detection.py"),
        "2. 얼굴 트랙별 대표 이미지 최대 5장을 뽑아 YuNet 랜드마크·SFace 특징을 계산한다. 동시에 등장하는 얼굴을 분리하고 특징 유사도로 묶는다. 얼굴 중심과 몸 박스의 위치를 여러 프레임에서 투표해 연결하고, 위치와 시각이 맞는 몸 트랙 조각도 연결한다. 번호판은 독립된 대상이다. "
        + local_link("그룹핑 구현", VIDEO / "analysis/person/identity.py"),
        "3. 인물 선정·VLM·매핑·분석가 첫 메시지는 기존 linked-v2 조건이다. 분리된 캡스톤 프로세스에서 각 프레임 PNG를 다시 해시 대조한 뒤 그 프레임의 실측 박스를 서비스 추적 함수에 투입했다. 비교에는 두 추적 경로의 기존 점수 필터·보간·좌표 처리 차이도 포함된다.",
        "",
        "## VLM과 분석가",
        "",
        f"장면 설명 {vlm['scene']}/{vlm['scene_attempted']}개, 인물 설명 {vlm['person']}/{vlm['person_attempted']}개 채택. 실제 분석가 첫 응답 {len(registry)}건. 채택된 관찰값 {vlm['same_leaves']:,}/{vlm['leaves']:,}개가 첫 메시지와 일치했다. 공급자 집계의 총 첫 입력은 {counts['old_tokens']:,} → {counts['new_tokens']:,}토큰이다. 값 전달과 시각적 해석의 정답 여부는 별도로 검수했다.",
        "",
        "| 영상 | 공통 얼굴·몸 주석의 그룹 일치 ON → OFF / 표본 | 장면 성공/시도 | 인물 성공/시도 | 장면·인물 원본 | 분석가 입력 | 첫 입력 토큰 ON → OFF |",
        "|---|---:|---:|---:|---|---|---:|",
        *review_rows,
        "",
    ]
    if failures:
        lines += ["모델 재시도 이후에도 설명이 없었던 대상", "", *failures, ""]
    lines += [
        " · ".join(
            [
                local_link("기계 판독 집계", root / "summary.json"),
                local_link("전달·매핑 검증", root / "verified/summary.json"),
                local_link("코드 재계산", root / "verified/final-code-check.json"),
                local_link("실행 소스 스냅샷", root / "verified/provenance.json"),
                *[
                    local_link(name, root / file)
                    for name, file in [
                        ("회귀 시험", "regression.log"),
                        ("영상 전체 회귀 시험", "video-regression.log"),
                        ("검수 도구 스냅샷", "tools-provenance.json"),
                    ]
                    if (root / file).is_file()
                ],
            ]
        )
    ]
    (root / "README.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    main(p.parse_args().output.resolve())
