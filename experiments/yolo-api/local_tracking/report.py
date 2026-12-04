"""Verify the canonical local results against real HTTP evidence and index the review artifacts."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import subprocess
import tarfile
from collections import Counter, defaultdict
from datetime import UTC, datetime
from fractions import Fraction
from importlib.metadata import version
from itertools import combinations, islice, pairwise
from pathlib import Path

import av

from inputs import IDS, PREVIOUS, ROOT, experiment_output, profile, read, video_data, write
from measure import KINDS
from privframe.core.contracts import Track, VideoUnderstanding
from privframe.core.video import io
from privframe.core.video.tracking import local_tracking
from privframe.core.video.tracking.common import LOCAL_GROUPING_VERSION, box_at, iou
from privframe.core.video.analysis.person.identity import apply_identity_answer
from tracking_off import records

KO = dict(face="얼굴", person="몸", plate="번호판", text="OCR")
ARMS = ("motion-only", "initial", "deduplicated", "anchored", "direct")
RESULTS_REPORT = ROOT / "experiments/yolo-api/results-local-tracking-v2-validation-2026-12-04.md"


def link(label, file, base):
    if not file.exists():
        raise FileNotFoundError(file)
    return f"[{label}]({os.path.relpath(file, base)})"


def ratio(n, d):
    return f"{n:,}/{d:,} ({100 * n / d:.1f}%)" if d else "주석 없음"


def purity(rows, keys):
    counts = defaultdict(Counter)
    for r in rows:
        key = (r["segment"], r["kind"], r["target"], r["frame"])
        if key in keys:
            counts[r["kind"], r["one_to_one_track"]][r["target"]] += 1
    errors = Counter()
    for (k, _), by_target in counts.items():
        errors[k] += by_target.total() - max(by_target.values())
    return errors


def simultaneous_groups(rows):
    frames = defaultdict(lambda: defaultdict(dict))
    for r in rows:
        if r["individual"] and r["group"]:
            frames[r["frame"]][r["target"]][r["kind"]] = dict(track=r["one_to_one_track"], group=r["group"])
    pairs = {}
    for frame, targets in frames.items():
        for a, b in combinations(sorted(targets), 2):
            left, right = targets[a], targets[b]
            shared = {v["group"] for v in left.values()} & {v["group"] for v in right.values()}
            pairs[frame, a, b] = dict(shared=sorted(shared), targets={a: left, b: right})
    return pairs


def check_interpolation(track):
    points = track.points
    direct = [i for i, point in enumerate(points) if point.score > 0]
    assert direct[0] == 0 and direct[-1] == len(points) - 1
    error = 0.0
    for a, b in pairwise(direct):
        first, last = points[a], points[b]
        for point in points[a + 1 : b]:
            fraction = (point.t - first.t) / (last.t - first.t)
            assert 0 < fraction < 1
            for left, right, value in zip(first.box, last.box, point.box, strict=True):
                error = max(error, abs(value - (left + fraction * (right - left))))
    # Each endpoint and the output point is independently rounded to a tenth of an original pixel.
    assert error <= 0.10001, (track.id, error)
    return error


def still(movie, index, expected_time, output):
    with av.open(str(movie)) as container:
        frame = next(islice(container.decode(video=0), index, index + 1))
        assert frame.pts * frame.time_base == expected_time
        frame.to_image().save(output, quality=92)
    return dict(file=output.name, frame=index, sha256=io.sha256_file(output))


def verify(video, out):
    path = out / "videos" / video
    live = out / "live/videos" / video
    case, asset, times, segments = video_data(video)
    before = read(path / "baseline-matches.json")["rows"]
    after = read(path / "matches.json")["rows"]
    comparison = read(path / "comparison.json")
    check = read(live / "live-check.json")
    assert check["source_sha256"] == asset.meta.sha256 == comparison["source"]
    assert check["models_equal"] and all(
        v == check["pngs_checked"] for v in check["identical_response_rows"].values()
    )
    result = read(path / "tracks.json")
    assert result == read(live / "live-tracks.json"), f"{video}: fresh service/replay track difference"
    tracks = [Track.model_validate(t) for t in result]
    tx = read(path / "texts.json")
    sample_rows = {r["frame_index"]: r for r in records(live / "api/samples.jsonl")}
    expected = [f for s in segments for f in io.sample_indices(times, 12, s.start_frame, s.end_frame)]
    assert list(sample_rows) == expected and len(expected) == check["pngs_checked"]
    pts = read(case / "pts.json")
    sx, sy = asset.meta.display_width / asset.proxy.width, asset.meta.display_height / asset.proxy.height
    observed, inferred = Counter(), Counter()
    maximum = 0.0
    by_seg = {s.id: s for s in segments}
    for tr in tracks:
        segment = by_seg[tr.segment]
        last = -1
        for p in tr.points:
            assert segment.start_frame <= p.f <= segment.end_frame and last < p.f
            last = p.f
            assert abs(p.t - times[p.f]) < 1.0e-8
            if p.score == 0:
                inferred[tr.kind] += 1
                continue
            row = sample_rows[p.f]
            assert row["pts"] == pts[p.f] and row["segment"] == tr.segment
            candidates = []
            for det in row["raw"][tr.kind]["detections"]:
                if abs(det["score"] - p.score) > 0.00051:
                    continue
                x, y, w, h = det["box"]
                box = [
                    max(0, x) * sx,
                    max(0, y) * sy,
                    (min(row["width"], x + w) - max(0, x)) * sx,
                    (min(row["height"], y + h) - max(0, y)) * sy,
                ]
                candidates.append(max(abs(a - b) for a, b in zip(p.box, box)))
            error = min(candidates, default=float("inf"))
            assert error < 0.061, (video, tr.id, p.f, error)
            maximum = max(error, maximum)
            observed[tr.kind] += 1
    ocr_input = read(path / "ocr-input.json")
    text_tracks = [Track.model_validate(t) for t in tx["tracks"]]
    for tr in text_tracks:
        seg = by_seg[tr.segment]
        for p in tr.points:
            assert seg.start_frame <= p.f <= seg.end_frame and abs(times[p.f] - p.t) < 1.0e-8
            if p.score > 0:
                assert p.f in ocr_input["new_frames"]
                readings = ocr_input["frames"][str(p.f)]["readings"]
                errors = [
                    max(abs(a - b * c) for a, b, c in zip(p.box, box, (sx, sy, sx, sy)))
                    for box, _, score in readings
                    if abs(p.score - score) < 0.00051
                ]
                assert min(errors, default=1.0) < 0.061
                observed["text"] += 1
            else:
                inferred["text"] += 1
    manifest = read(path / "original-overlay.json")
    checked, tb = io.read_pts(path / "detections.mp4")
    assert [v * tb for v in checked] == [(v - pts[0]) * Fraction(*asset.meta.time_base) for v in pts]
    assert io.sha256_file(path / "detections.mp4") == manifest["sha256"]

    def keyset(rows):
        return {
            (r["segment"], r["kind"], r["target"], r["frame"])
            for r in rows
            if r["individual"] and r["one_to_one_track"]
        }

    common = keyset(before) & keyset(after)
    labels = Counter(r[1] for r in common)
    old_pairs, new_pairs = simultaneous_groups(before), simultaneous_groups(after)
    shared_pairs = sorted(old_pairs.keys() & new_pairs.keys())
    collisions = [
        dict(frame=f, targets=[a, b], previous=old_pairs[f, a, b], current=new_pairs[f, a, b])
        for f, a, b in shared_pairs
        if old_pairs[f, a, b]["shared"] or new_pairs[f, a, b]["shared"]
    ]
    counted = comparison["paired"]["different_people_sharing_a_group"]
    assert len(shared_pairs) == counted["count"]
    assert sum(bool(r["previous"]["shared"]) for r in collisions) == counted["before"]
    assert sum(bool(r["current"]["shared"]) for r in collisions) == counted["after"]
    write(path / "group-conflicts.json", collisions)
    audit = dict(
        source_sha256=asset.meta.sha256,
        proxy_sha256=ocr_input["proxy_sha256"],
        original_pts_checked=len(pts),
        same_live_and_replay_tracks=len(tracks),
        coordinate_checked=observed,
        interpolated_points=inferred,
        max_detector_coordinate_error_original_px=round(maximum, 6),
        max_interpolation_error_original_px=round(
            max((check_interpolation(t) for t in tracks + text_tracks), default=0.0), 6
        ),
        annotated_shared_ids=labels,
        minority_target_hits_old=purity(before, common),
        minority_target_hits_new=purity(after, common),
        old_ocr_reads=len(ocr_input["old_frames"]),
        new_ocr_reads=len(ocr_input["new_frames"]),
        stateless_api_batches=check["stateless_batches"],
        sample_count=check["pngs_checked"],
        api_files={p.name: io.sha256_file(p) for p in sorted((live / "api").iterdir()) if p.is_file()},
        source_files={
            k: io.sha256_file(path / k)
            for k in (
                "tracks.json",
                "texts.json",
                "persons.json",
                "matches.json",
                "ocr-input.json",
                "detections.mp4",
            )
        },
    )
    current_groups = read(path / "persons.json")
    if (path / "legacy-replay.json").exists():
        old_replay = read(path / "legacy-replay.json")
        assert old_replay["source_sha256"] == asset.meta.sha256
        assert (
            old_replay["object_tracks_equal"]
            and old_replay["person_groups_equal"]
            and old_replay["ocr_equal"]
            and old_replay["question_pairs_and_frames_equal"]
        )
        audit["legacy_replay"] = old_replay
    before_question_guard = out / "trials/direct" / video / "persons-before-question-check.json"
    if before_question_guard.exists():
        earlier_groups = read(before_question_guard)
        assert earlier_groups["persons"] == current_groups["persons"]
        audit["post_group_question_check"] = dict(
            identical_rendered_groups=True,
            questions_before=len(earlier_groups["ambiguities"]),
            questions_after=len(current_groups["ambiguities"]),
        )
    focus = {}
    if video == "S05":
        for name, rows in [("previous", before), ("current", after)]:
            focus[name] = [r for r in rows if r["target"] == "V04" and r["frame"] == 864]
    if video == "S01":
        previous_tracks = {t["id"]: Track.model_validate(t) for t in read(case / "perception/tracks.json")}
        groups = current_groups
        owners = {tid: p["id"] for p in groups["persons"] for tid in p["body_tracks"] + p["face_tracks"]}
        resolved = VideoUnderstanding.model_validate(
            {**groups, "tracks": result, "provenance": {"perception.tracker": "local-motion-v2"}}
        )
        answers = []
        while resolved.ambiguities:
            question = resolved.ambiguities[0]
            answers.append(question.model_dump())
            resolved = apply_identity_answer(resolved, question.id, "unknown")
        after_answers = {tid: p.id for p in resolved.persons for tid in p.body_tracks}
        for old_id in ("T1", "T5", "T6"):
            old_box = box_at(previous_tracks[old_id], 118)
            matches = [
                (iou(old_box, box), tr.id)
                for tr in tracks
                if tr.kind == "person" and (box := box_at(tr, 118))
            ]
            overlap, tid = max(matches)
            focus[old_id] = dict(
                frame=118,
                previous_body=old_id,
                local_body=tid,
                local_group=owners[tid],
                all_unknown_simulation_group=after_answers[tid],
                box_overlap=overlap,
            )
        focus["all_unknown_simulation"] = dict(
            scope="offline replay of the historical identity-answer policy", answers=answers
        )
    if focus:
        index = 118 if video == "S01" else 864
        expected_time = (pts[index] - pts[0]) * Fraction(*asset.meta.time_base)
        focus["stills"] = {
            label: still(movie, index, expected_time, path / f"{label}-f{index}.jpg")
            for label, movie in (
                ("previous", PREVIOUS / "videos" / video / "detections.mp4"),
                ("current", path / "detections.mp4"),
            )
        }
        write(path / "focus.json", focus)
    write(path / "verification.json", audit)
    return comparison, audit


def totals(items):
    out = {}
    for name in ("baseline", "candidate"):
        out[name] = {k: sum((Counter(r[name][k]) for r in items), Counter()) for k in KINDS}
    out["same_track"] = {
        k: sum((Counter(r["paired"]["same_track"][k]) for r in items), Counter()) for k in KINDS
    }
    for name in ("same_person", "different_people_sharing_a_group"):
        out[name] = sum((Counter(r["paired"][name]) for r in items), Counter())
    return out


def metric_table(data):
    lines = [
        "| 대상 | 이전 위치 일치 | 새 위치 일치 | 양쪽이 잡은 같은 구간의 ID 교체, 이전 → 새 |",
        "|---|---:|---:|---:|",
    ]
    for k in KINDS:
        old, new = data["baseline"][k], data["candidate"][k]
        s = data["same_track"][k]
        n = s.get("count", 0)
        line = f"{n - s.get('before', 0)} → {n - s.get('after', 0)} / {n:,}구간" if n else "해당 없음"
        lines.append(
            f"| {KO[k]} | {ratio(old.get('location', 0), old.get('annotations', 0))} | {ratio(new.get('location', 0), new.get('annotations', 0))} | {line} |"
        )
    return lines


def index_trials(out, arms):
    base = out / "trials"
    lines = [
        "# 추적 후보별 실험",
        "",
        "열마다 같은 정답과 같은 YOLO 원검출을 쓴 후보의 위치·ID·그룹 대조 결과를 열 수 있다.",
        "",
        "| 영상 | " + " | ".join(arms) + " |",
        "|---" * (len(arms) + 1) + "|",
    ]
    for video in IDS:
        cells = [link("결과", base / arm / video / "comparison.json", base) for arm in arms]
        lines.append("| " + " | ".join([video, *cells]) + " |")
    lines.extend(
        [
            "",
            link(
                "후보별 변경 이유와 재생 옵션",
                RESULTS_REPORT,
                base,
            ),
        ]
    )
    for name, path in [
        ("첫 추적기 소스", "initial/local_tracking.py"),
        ("중간 그룹핑 소스", "anchored/identity.py"),
        ("첫 후보의 실제 HTTP 입력·응답", "initial-live/videos"),
    ]:
        if (base / path).exists():
            lines += ["", link(name, base / path, base)]
    (base / "README.md").write_text("\n".join(lines) + "\n")


def record_source(out):
    files = set()
    for base in (
        "backend/src/privframe",
        "backend/tests",
        "experiments/linked-v2",
        "experiments/yolo-api",
    ):
        files.update((ROOT / base).rglob("*.py"))
    files.update((ROOT / "configs/pipeline").rglob("*.yaml"))
    files.update(
        [
            ROOT / "pyproject.toml",
            ROOT / "uv.lock",
            RESULTS_REPORT,
        ]
    )
    for video in IDS:
        source = ROOT / read(PREVIOUS / "videos" / video / "run.json")["source"]
        dataset = ROOT / "evalsets" / source.parent.parent.name
        files.update(dataset.glob("*.yaml"))
        files.update((dataset / video).glob("*.yaml"))
        files.add(dataset / video / "gold_visual.csv")
    for arm, name in [("initial", "local_tracking.py"), ("anchored", "identity.py")]:
        path = out / "trials" / arm / name
        if path.exists():
            files.add(path)
    tar = out / "source.tar.gz"
    with tarfile.open(tar, "w:gz", compresslevel=6) as buf:
        for p in sorted(files):
            name = (
                str(p.relative_to(ROOT))
                if p.is_relative_to(ROOT)
                else "trials/" + p.parent.name + "/" + p.name
            )
            buf.add(p, arcname=name)
    names = ("service-yolo", "service-yolo-local-botsort", "service-yolo-local-v2", "baseline-v2")
    profiles = {
        n: dict(
            hash=profile(n).config_hash,
            parts={k: v.candidate.id for k, v in profile(n).parts.items()},
            params=profile(n).params,
        )
        for n in names
    }
    write(
        out / "provenance.json",
        dict(
            created_utc=datetime.now(UTC).isoformat(),
            git_head=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
            dirty=bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT)),
            source_archive_sha256=io.sha256_file(tar),
            profiles=profiles,
            local_policy=local_tracking.policy(),
            local_grouping_version=LOCAL_GROUPING_VERSION,
            python=platform.python_version(),
            packages={
                p: version(p)
                for p in ("numpy", "scipy", "opencv-python-headless", "rapidocr", "trackers", "av")
            },
            inputs="registered original SHA and complete source-relative PTS, previous stateless PNG and raw API results, new HTTP replies, fresh OCR",
            scorer_sha256=io.sha256_file(Path(__file__).with_name("measure.py")),
        ),
    )


def main(out):
    reports, audits = {}, {}
    for video in IDS:
        data, audit = verify(video, out)
        reports[video], audits[video] = data, audit
        dest = out / "videos" / video
        live = out / "live/videos" / video
        lines = [
            f"# {video} · 로컬 추적 검수",
            "",
            "[새 검출 영상](detections.mp4) · "
            + link("이전 BoT-SORT 영상", PREVIOUS / "videos" / video / "detections.mp4", dest)
            + " · [트랙·프레임별 위치 대조](matches.json) · [이전 위치 대조](baseline-matches.json)",
            "",
            *metric_table(totals([data])),
            "",
            "[얼굴·몸·번호판 트랙](tracks.json) · [얼굴·몸 그룹](persons.json) · [OCR 트랙과 판독 결과](texts.json) · [OCR 원판독과 프레임](ocr-input.json) · [OCR 네 가지 조건 비교](ocr-ablation.json)",
            "",
            link("실시간 YOLO 프레임별 원응답", live / "api/samples.jsonl", dest)
            + " · "
            + link("서버 추적 OFF 요청", live / "api/batches.jsonl", dest)
            + " · "
            + link("모델", live / "api/models.json", dest)
            + " · "
            + link("로컬 ID와 보간 근거", live / "api/track-map.json", dest)
            + " · "
            + link("이전 원응답과 SHA 대조", live / "live-check.json", dest),
            "",
            "[그룹·ID 비교](comparison.json) · [같은 그룹으로 겹친 두 인물의 프레임과 ID](group-conflicts.json) · [좌표·PTS·파일 검증](verification.json) · [영상 인코딩 검증](original-overlay.json)",
        ]
        group = data["paired"]["same_person"]
        if "legacy_replay" in audit:
            lines += ["", "[이전 설정으로 재계산한 객체 트랙·인물 그룹·OCR 전체 대조](legacy-replay.json)"]
        if group["count"]:
            lines.extend(
                [
                    "",
                    f"양쪽에서 얼굴과 몸이 잡힌 개별 인물·프레임 {group['count']}쌍 중 같은 그룹이 된 수는 {group['before']} → {group['after']}다.",
                ]
            )
        if (dest / "focus.json").exists():
            stills = read(dest / "focus.json")["stills"]
            lines.extend(
                [
                    "",
                    "[S01 118번 프레임의 세 몸과 원그룹](focus.json)"
                    if video == "S01"
                    else "[S05 V04 번호판 864번 프레임](focus.json)",
                    "",
                    f"[이전 영상의 같은 프레임]({stills['previous']['file']}) · [새 영상의 같은 프레임]({stills['current']['file']})",
                ]
            )
            if video == "S01":
                lines += [
                    "",
                    "118번에서 앞쪽 세 몸은 서로 다른 그룹에 속한다. 가운데 사람의 얼굴 T8(person-14)과 몸 T5(person-2)는 여전히 따로 배정됐다.",
                ]
        (dest / "README.md").write_text("\n".join(lines) + "\n")
    total = totals(reports.values())
    arms = {}
    for a in ARMS:
        paths = [out / "trials" / a / v / "comparison.json" for v in IDS]
        if all(p.exists() for p in paths):
            arms[a] = totals([read(p) for p in paths])
    evidence = {}
    for key in (
        "original_pts_checked",
        "same_live_and_replay_tracks",
        "old_ocr_reads",
        "new_ocr_reads",
        "stateless_api_batches",
        "sample_count",
    ):
        evidence[key] = sum(a[key] for a in audits.values())
    for key in (
        "coordinate_checked",
        "interpolated_points",
        "minority_target_hits_old",
        "minority_target_hits_new",
        "annotated_shared_ids",
    ):
        evidence[key] = sum((Counter(a[key]) for a in audits.values()), Counter())
    evidence["legacy_reproduced"] = {v: a["legacy_replay"] for v, a in audits.items() if "legacy_replay" in a}
    probe = out / "probes/http-D01-final"
    if (probe / "result.json").exists():
        response = read(probe / "result.json")
        case = probe / "cases" / response["case"] / "perception"
        files = ("tracks.json", "persons.json", "texts.json")
        equal = {name: read(case / name) == read(out / "videos/D01" / name) for name in files}
        assert all(equal.values())
        evidence["http_D01_equal"] = equal
        write(probe / "perception-compare.json", dict(case=response["case"], equal=equal))
    write(out / "summary.json", dict(total=total, qa=evidence, trials=arms, videos=reports))
    record_source(out)
    lines = [
        "# 로컬 추적 v2 · 영상 9편",
        "",
        link("이전 로컬 BoT-SORT 실험", PREVIOUS / "README.md", out)
        + " · [측정값 전체](summary.json) · [재현 설정·코드 지문](provenance.json) · [실행 코드 스냅샷](source.tar.gz)",
        "",
        *metric_table(total),
        "",
        f"같은 사람의 얼굴과 몸이 같은 원그룹인 경우는 공통 {total['same_person']['count']:,}쌍 중 {total['same_person']['before']:,} → {total['same_person']['after']:,}쌍이다. 동시에 보인 서로 다른 두 사람이 한 원그룹을 공유한 경우는 공통 {total['different_people_sharing_a_group']['count']:,}쌍 중 {total['different_people_sharing_a_group']['before']} → {total['different_people_sharing_a_group']['after']}건이다.",
        "",
        "영상은 원본 해상도·원본 표시 시각을 따른다. 실선은 직접 검출, 점선은 보간이다. F는 얼굴, B는 몸, LP는 번호판, TXT는 글자다. 영상의 person 번호는 추적 직후의 그룹이다.",
        "",
        "| 영상 | 새 검출 영상 | 단계별 검수 | 이전 검출 영상 | 위치 일치 증감 (얼굴 / 몸 / 번호판 / OCR) |",
        "|---|---|---|---|---:|",
    ]
    for v in IDS:
        d = reports[v]
        deltas = [d["candidate"][k].get("location", 0) - d["baseline"][k].get("location", 0) for k in KINDS]
        change = " / ".join(f"{n:+d}" if n else "0" for n in deltas)
        lines.append(
            f"| {v} | [새 MP4](videos/{v}/detections.mp4) | [원응답·그룹·OCR·정답 비교](videos/{v}/README.md) | "
            + link("이전 MP4", PREVIOUS / "videos" / v / "detections.mp4", out)
            + f" | {change} |"
        )
    lines += ["", link("실험 과정·후보 비교·한계·재실행 방법", RESULTS_REPORT, out), ""]
    if arms:
        index_trials(out, arms)
        lines += ["[후보별·영상별 비교표](trials/README.md)", ""]
    for name, path in [
        ("회전·가변 PTS 영상", "probes/rotated-vfr/detections.mp4"),
        ("회전·가변 PTS 정답 대조", "probes/rotated-vfr/validation.json"),
        ("동일 문구 두 곳의 이동 대조", "probes/ocr-two-signs/result.json"),
        ("두 간판 이전 영상", "probes/ocr-two-signs/service-yolo-local-botsort/detections.mp4"),
        ("두 간판 새 영상", "probes/ocr-two-signs/service-yolo-local-v2/detections.mp4"),
        ("서비스 HTTP 업로드·미리보기", "probes/http-D01-final/result.json"),
        ("업로드된 D01과 실험의 트랙·그룹·OCR 원본 대조", "probes/http-D01-final/perception-compare.json"),
        ("백엔드 회귀 테스트", "service-regression.log"),
        ("보존한 두 중간 후보 재실행 대조", "probes/candidate-replay/result.json"),
    ]:
        if (out / path).exists():
            lines.append(f"- [{name}]({path})")
    lines += [
        "",
        "얼굴·몸·번호판 위치 일치는 기존 실험과 같은 IoU 0.3 기준이다. OCR은 프로젝트의 글자 영역 정답 면적 50% 충족 기준이다. ID 교체는 같은 장면에서 1.5초 이내의 이웃 개별 정답 두 상자에 두 방식 모두 일대일로 위치가 맞은 경우만 센다. 그룹과 ID 연속성에서는 군중 라벨과 한 프레임에서 여러 개체에 쓰인 정답 ID를 제외했다. 인식 문자열 자체의 정확도는 이 표에서 채점하지 않는다.",
    ]
    (out / "README.md").write_text("\n".join(lines) + "\n")
    pages = [out / "README.md", *(out / "videos" / v / "README.md" for v in IDS)]
    if arms:
        pages.append(out / "trials/README.md")
    for p in pages:
        for target in re.findall(r"\]\(([^)]+)\)", p.read_text()):
            assert (p.parent / target).exists(), (p, target)
    print(json.dumps(total, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=experiment_output)
    main(parser.parse_args().out)
