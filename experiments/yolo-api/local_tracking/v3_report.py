"""Build the review index and per-video comparisons from measurements, without rerunning inference."""

import argparse
import os
import subprocess
import sys
import tarfile
from collections import Counter
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2

from inputs import IDS, ROOT, profile, read, write
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
from privframe.core.video.io import sha256_file
from v3_study import ARMS, BASE, HOLDOUT, inputs, study_output

KINDS = {"face": "얼굴", "person": "몸", "plate": "번호판", "text": "OCR"}
CHECK_FRAMES = {"S01": (118, 330, 570, 600, 660, 690, 1710, 1830, 1860), "S02": (120, 660), "S05": (864, 876)}


def link(title, path, here):
    return f"[{title}]({os.path.relpath(path, here)})"


def table(lines, columns):
    lines.extend(["", "| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)])


def row(lines, *items):
    lines.append("| " + " | ".join(map(str, items)) + " |")


def score(s):
    if not s["count"]:
        return "채점할 쌍 없음"
    return f"{s['before']} → {s['after']} / {s['count']}"


def focus_frames(dest, name, movies, metrics):
    if name not in CHECK_FRAMES:
        return []
    notes = []
    table(notes, ["원본 프레임", "v2", "v3", "정답과 대조한 서로 다른 사람의 그룹 공유"])
    data = metrics["groups_in_conflict"]
    for f in CHECK_FRAMES[name]:
        shots = []
        for arm, movie in zip(ARMS, movies, strict=True):
            cap = cv2.VideoCapture(str(movie))
            try:
                cap.set(cv2.CAP_PROP_POS_FRAMES, f)
                ok, image = cap.read()
                assert ok and round(cap.get(cv2.CAP_PROP_POS_FRAMES)) == f + 1
            finally:
                cap.release()
            target = dest / f"{arm}-f{f}.jpg"
            assert cv2.imwrite(str(target), image)
            shots.append(link(str(f), target, dest))
        conflict = [
            f"{'/'.join(r['targets'])} · {int(r['v2'])} → {int(r['v3'])}" for r in data if r["frame"] == f
        ]
        row(notes, f, *shots, ", ".join(conflict) or "별도 검수 프레임")
    return notes


def observation_audit(dest):
    tracks = [{t["id"]: t for t in read(dest / a / "tracks.json")} for a in ARMS]
    direct = [
        Counter(
            (t["kind"], p["f"], tuple(p["box"]), p["score"])
            for t in group.values()
            for p in t["points"]
            if p["score"] > 0
        )
        for group in tracks
    ]
    changes = []
    old, new = [read(dest / a / "matches.json")["rows"] for a in ARMS]
    for a, b in zip(old, new, strict=True):
        assert (a["frame"], a["kind"], a["target"], a["box"]) == (
            b["frame"],
            b["kind"],
            b["target"],
            b["box"],
        )
        if a["hit"] != b["hit"]:
            f = a["frame"]
            points = [
                p["f"] for p in tracks[0].get(a["one_to_one_track"], {}).get("points", []) if p["score"] > 0
            ]
            changes.append(
                dict(
                    v2=a,
                    v3=b,
                    previous_direct_bracket=[
                        max((n for n in points if n <= f), default=None),
                        min((n for n in points if n >= f), default=None),
                    ],
                )
            )
    write(
        dest / "observation-audit.json",
        dict(
            direct_added=list((direct[1] - direct[0]).elements()),
            direct_lost=list((direct[0] - direct[1]).elements()),
            direct_key=["kind", "original_frame", "original_xywh", "score"],
            annotation_location_changes=changes,
        ),
    )


def video_page(name, out):
    dest = out / "videos" / name
    v = read(dest / "comparison.json")
    observation_audit(dest)
    unknown = read(dest / "unknown-answers.json")
    _, _, _, api, raw_ocr = inputs(name, out)
    old_movie = (BASE / "videos" / name if name in IDS else dest / "v2") / "detections.mp4"
    movies = [old_movie, dest / "v3/detections.mp4"]
    lines = [
        f"# {name} 추적 검수",
        "",
        " · ".join(link(a + " 검출 영상", p, dest) for a, p in zip(ARMS, movies, strict=True)),
        "",
        f"원본 {v['source_frames']:,}프레임 중 세 YOLO API에 각각 {v['frames_per_api']:,}장을 보냈다. "
        "직접 검출은 실선, 보간은 점선이다. 사람 번호는 해당 실행 안에서만 유효하다.",
        "",
        " · ".join(
            [
                link("YOLO 프레임별 원응답", api / "samples.jsonl", dest),
                link("요청 배치", api / "batches.jsonl", dest),
                link("OCR 판독 원문", raw_ocr, dest),
                "[정답과 대조한 수치](comparison.json)",
                "[추가·누락 관측과 보간 양끝](observation-audit.json)",
                "[동일인 질문에 모두 모른다고 답한 경우](unknown-answers.json)",
            ]
        ),
    ]
    table(lines, ["검수 항목", "v2", "v3"])
    for armfile, title in [
        ("tracks.json", "객체 트랙"),
        ("persons.json", "얼굴·몸 그룹과 질문"),
        ("texts.json", "OCR 트랙·판독"),
        ("ocr-frames.json", "OCR이 실제 호출된 프레임"),
        ("matches.json", "주석마다 일치한 트랙·그룹"),
    ]:
        row(lines, title, *[f"[{a}]({a}/{armfile})" for a in ARMS])
    table(lines, ["위치", "v2", "v3", "분모", "공통 연속 구간에서 트랙 ID 교체"])
    for k, label in KINDS.items():
        totals = [v[a]["totals"][k] for a in ARMS]
        if not totals[0].get("annotations"):
            continue
        m = v["comparison"]["same_track"][k]
        row(
            lines,
            label,
            totals[0]["location"],
            totals[1]["location"],
            totals[0]["annotations"],
            f"{m['count'] - m['before']} → {m['count'] - m['after']} / {m['count']}",
        )
    table(lines, ["그룹 비교", "사용자 응답 전", "모든 동일인 질문에 unknown을 준 후"])
    for key, label in (
        ("same_person", "같은 사람 얼굴·몸 연결"),
        ("different_people_sharing_a_group", "다른 사람 그룹 공유"),
    ):
        row(lines, label, score(v["comparison"][key]), score(unknown[key]))
    lines.extend(["", f"OCR 판독 횟수는 {v['v2']['ocr_reads']} → {v['v3']['ocr_reads']}회다."])
    if (dest / "ocr-1s.json").exists():
        lines.append(
            f"같은 위치·문구 연결을 쓰는 [고정 1초 방식](ocr-1s.json)은 {len(read(dest / 'ocr-1s.json')['frames'])}회다."
        )
    if name.startswith("TUD"):
        q = read(dest / "face-point-check.json")
        lines.extend(
            [
                "",
                f"원본에 추가 표시한 얼굴 중심 {q['marked']}개 중 두 방식 모두 얼굴·몸을 잡은 경우의 그룹 일치는 {score(q['paired'])}다. "
                "[점별 판정](face-point-check.json) · [몸 전체 궤적 IDF1](body-idf1.json)",
            ]
        )
    lines.extend(focus_frames(dest, name, movies, v))
    (dest / "README.md").write_text("\n".join(lines) + "\n")


def aggregate(results):
    shared = {
        k: sum((Counter(v["comparison"][k]) for v in results), Counter())
        for k in ("same_person", "different_people_sharing_a_group")
    }
    totals = {
        arm: {k: sum((Counter(v[arm]["totals"][k]) for v in results), Counter()) for k in KINDS}
        for arm in ARMS
    }
    minority = {
        k: [sum(v["minority"][k][i] for v in results) for i in range(3)] for k in ("face", "person", "plate")
    }
    continuity = {
        k: sum((Counter(v["comparison"]["same_track"][k]) for v in results), Counter()) for k in KINDS
    }
    return dict(
        totals=totals,
        paired=shared,
        minority=minority,
        continuity=continuity,
        ocr_reads={a: sum(r[a]["ocr_reads"] for r in results) for a in ARMS},
    )


def make(out):
    ids = (*IDS, *HOLDOUT)
    results = {name: read(out / "videos" / name / "comparison.json") for name in ids}
    main = aggregate([results[n] for n in IDS])
    after = {
        k: sum((Counter(read(out / "videos" / n / "unknown-answers.json")[k]) for n in IDS), Counter())
        for k in main["paired"]
    }
    fixed = [read(out / "videos" / n / "ocr-1s.json") for n in IDS]
    write(
        out / "summary.json",
        dict(
            registered=main,
            after_unknown=after,
            fixed_ocr=dict(
                read_count=sum(len(r["frames"]) for r in fixed),
                locations=sum(r["totals"].get("location", 0) for r in fixed),
            ),
            holdout={n: results[n] for n in HOLDOUT},
        ),
    )
    lines = [
        "# 로컬 추적 v3 검수",
        "",
        "서버 추적을 끈 같은 YOLO 원응답에 v2와 v3를 적용했다. 영상명을 누르면 같은 시각의 검출 영상과 트랙·그룹 원문을 비교할 수 있다.",
        "",
        link(
            "핵심 결과와 재현 방법",
            ROOT / "experiments/yolo-api/results-local-tracking-v3-2026-12-04.md",
            out,
        )
        + " · [평가 계획](protocol.md) · [검증 전 코드 지문](freeze.json) · [합산 수치](summary.json) · [결과 SHA-256](evidence-sha256.json)",
    ]
    for title, names in (("기존 9편", IDS), ("별도 검증", HOLDOUT)):
        lines.extend(["", f"## {title}"])
        table(
            lines, ["영상", "이전 영상", "새 영상", "같은 사람의 얼굴·몸", "다른 사람 그룹 공유", "OCR 판독"]
        )
        for n in names:
            video_page(n, out)
            d = out / "videos" / n
            v = results[n]
            old = (BASE / "videos" / n if n in IDS else d / "v2") / "detections.mp4"
            same = (
                score(v["comparison"]["same_person"])
                if v["comparison"]["same_person"]["count"]
                else "해당 쌍 없음"
            )
            if n.startswith("TUD"):
                same = score(read(d / "face-point-check.json")["paired"]) + "¹"
            row(
                lines,
                link(n, d / "README.md", out),
                link("v2", old, out),
                link("v3", d / "v3/detections.mp4", out),
                same,
                score(v["comparison"]["different_people_sharing_a_group"]),
                f"{v['v2']['ocr_reads']} → {v['v3']['ocr_reads']}",
            )
    lines += [
        "",
        "¹ TUD의 같은 사람 얼굴·몸은 원본 영상과 공식 몸 ID만 보고 추가한 얼굴 중심점으로 비교했다. TUD의 그룹 공유 열은 공식 몸 주석으로 측정했다.",
        "",
        "[개선된 S01 570번](videos/S01/v3-f570.jpg) · [새 오류 S01 330번](videos/S01/v3-f330.jpg) · "
        "[S05 번호판 864번](videos/S05/v3-f864.jpg) · [고정 1초가 놓친 짧은 글자](probes/brief-sign/results.json) · "
        "[움직이는 두 간판](probes/moving-signs/results.json) · [회전·가변 프레임 영상](rotated-vfr/detections.mp4) · "
        "[실제 업로드 서비스 결과](http-D01/result.json) · [전체 테스트 로그](logs/regression-final.log)",
    ]
    (out / "README.md").write_text("\n".join(lines) + "\n")


def snapshot(out, basename):
    roots = (
        "backend/src",
        "configs/pipeline",
        "experiments/yolo-api/local_tracking",
        "backend/tests/video/test_part_context_tracking.py",
    )
    names = subprocess.check_output(
        ["git", "ls-files", "-co", "--exclude-standard", *roots], cwd=ROOT, text=True
    )
    paths = [p for p in sorted(set(names.splitlines())) if (ROOT / p).is_file()]
    archive = out / basename
    with tarfile.open(archive, "x:gz") as bundle:
        for name in paths:
            bundle.add(ROOT / name, arcname=name)
    return dict(
        utc=datetime.now(UTC).isoformat(),
        git_base=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        protocol_sha256=sha256_file(out / "protocol.md"),
        source_sha256=sha256_file(archive),
        files={name: sha256_file(ROOT / name) for name in paths},
    )


def freeze(out):
    out.mkdir(parents=True, exist_ok=True)
    if (out / "source.tar.gz").exists() or (out / "freeze.json").exists():
        raise FileExistsError("An evaluation snapshot already exists in this run.")
    (out / "protocol.md").write_bytes(Path(__file__).with_name("v3_protocol.md").read_bytes())
    write(out / "freeze.json", snapshot(out, "source.tar.gz"))


def seal(out):
    frozen = read(out / "freeze.json")
    assert frozen["source_sha256"] == sha256_file(out / "source.tar.gz")
    assert frozen["protocol_sha256"] == sha256_file(out / "protocol.md")
    assert all(sha256_file(ROOT / p) == h for p, h in frozen["files"].items() if p.startswith("backend/src/"))
    with TemporaryDirectory() as tmp, tarfile.open(out / "source.tar.gz") as archive:
        files = [m for m in archive.getmembers() if m.name.startswith("configs/pipeline/")]
        archive.extractall(tmp, members=files, filter="data")
        folder = Path(tmp) / "configs/pipeline"
        for arm in ARMS:
            current = profile("service-yolo-local-" + arm)
            before = resolve(load_catalog(folder), load_profile(folder, current.id))
            assert current.config_hash == before.config_hash and current.params == before.params
            assert all(current.part(s).candidate == before.part(s).candidate for s in current.parts)
    http = out / "http-D01"
    case = http / "cases" / read(http / "result.json")["case"] / "perception"
    observed = {}
    for name in ("tracks.json", "persons.json", "texts.json"):
        replay = out / "videos/D01/v3" / name
        assert read(case / name) == read(replay)
        observed[name] = dict(http=sha256_file(case / name), replay=sha256_file(replay), equal=True)
    write(http / "live-replay.json", observed)
    for name in (*IDS, *HOLDOUT):
        for arm in ARMS if name in HOLDOUT else ("v3",):
            directory = out / "videos" / name / arm
            movie = read(directory / "overlay.json")
            assert movie["original_relative_pts_equal"] and movie["sha256"] == sha256_file(
                directory / movie["file"]
            )
    record = snapshot(out, "review-source.tar.gz")
    record.update(
        runtime_sources_equal_to_freeze=True,
        applied_profile_candidates_equal_to_freeze=True,
        python=sys.version,
        packages={p: version(p) for p in ("av", "numpy", "scipy", "rapidocr", "onnxruntime")},
        ffmpeg=subprocess.check_output(["ffmpeg", "-version"], text=True).splitlines()[0],
    )
    write(out / "review-source.json", record)
    write(
        out / "evidence-sha256.json",
        {str(p.relative_to(out)): sha256_file(p) for p in sorted(out.rglob("*")) if p.is_file()},
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=study_output)
    parser.add_argument("--step", choices=("freeze", "review", "seal"), default="review")
    args = parser.parse_args()
    {"freeze": freeze, "review": make, "seal": seal}[args.step](args.out)
