"""Create a direct, portable review index and per-video evidence cards from current on-disk results."""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import tarfile
from datetime import datetime, timezone
from importlib.metadata import version
from collections import Counter
from pathlib import Path

from run import ROOT, read, write, sha256_file


def link(base, target, title):
    return f"[{title}]({os.path.relpath(target, base)})" if target.is_file() else "대기"


def quality_table(output):
    lines = []
    for title, filename in [
        ("적용한 YOLO API", "gold-track-summary.json"),
        ("기존 로컬 검출", "baseline-track-summary.json"),
    ]:
        path = output / filename
        if not path.is_file():
            continue
        report = read(path)
        cells = []
        for kind in ("face", "person", "plate"):
            count = report["totals"].get(kind, {})
            cells.append(f"{count.get('hit', 0):,}/{count.get('annotated', 0):,}")
        identities = report["identity"]
        cells.append(f"{identities['same_group']:,}/{identities['matched_pairs']:,}")
        lines.append(f"| {link(output, path, title)} | " + " | ".join(cells) + " |")
    return (
        [
            "| 검출 경로 | 얼굴 일치/주석 | 몸 일치/주석 | 번호판 일치/주석 | 얼굴·몸 동일 그룹/둘 다 검출 |",
            "|---|---:|---:|---:|---:|",
            *lines,
            "",
        ]
        if lines
        else []
    )


def provenance(output):
    runs = [read(path) for path in sorted((output / "videos").glob("*/run.json"))]
    files = set()
    for directory, pattern in [
        ("backend/src/privframe", "*.py"),
        ("configs/pipeline", "*.yaml"),
        ("experiments/yolo-api", "*.py"),
        ("experiments/yolo-api", "*.md"),
    ]:
        files.update((ROOT / directory).rglob(pattern))
    for run in runs:
        dataset = ROOT / "evalsets" / Path(run["source"]).parents[1].name
        files.update(
            path
            for path in (
                dataset / "scoring.yaml",
                dataset / run["id"] / "card.yaml",
                dataset / run["id"] / "gold_visual.csv",
            )
            if path.is_file()
        )
    files.update(
        ROOT / name
        for name in (
            "pyproject.toml",
            "uv.lock",
            "experiments/linked-v2/dataset.py",
            "experiments/linked-v2/detection_video.py",
        )
    )
    archive = output / "final-verification-source.tar.gz"
    temp = archive.with_name(".source.tmp")
    with tarfile.open(temp, "w:gz") as snap:
        for path in sorted(files):
            snap.add(path, arcname=str(path.relative_to(ROOT)), recursive=False)
    temp.replace(archive)
    write(
        output / "provenance.json",
        {
            "final_verification_snapshot_at": datetime.now(timezone.utc).isoformat(),
            "service_experiment": "default service-yolo, registered original multipart upload, detector artifact reuse disabled, isolated case and checkpoint directories",
            "raw_runs": {
                r["id"]: {
                    "case_id": r["case_id"],
                    "created_at": r["created_at"],
                    "source_sha256": r["sha256"],
                    "profile_hash": r["config_hash"],
                }
                for r in runs
            },
            "calibration_archive": str(output.with_name(output.name + "-pilot-scale"))
            if output.with_name(output.name + "-pilot-scale").is_dir()
            else None,
            "model_revision_source": "per-case perception/yolo-api/models.json, verified against every live batch",
            "final_verification_source": archive.name,
            "sha256": sha256_file(archive),
            "snapshot_scope": "현재 소스의 재검수 스냅샷. 기본 서비스 실측은 각 case 원본으로 보존. 최종 코드 재계산에서 추가된 번호판 출처는 final-code-check.json에 별도 기록.",
            "base_git_commit": subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
            ).strip(),
            "python": platform.python_version(),
            "os": platform.platform(),
            "packages": {
                name: version(name)
                for name in (
                    "av",
                    "opencv-python-headless",
                    "httpx",
                    "fastapi",
                    "langgraph",
                    "pydantic",
                    "numpy",
                )
            },
            "file_sha256": {str(p.relative_to(ROOT)): sha256_file(p) for p in sorted(files)},
        },
    )


def make(output):
    rows = []
    checks = {}
    full_links = []
    session_owner = {}
    model_revisions = {}
    for saved in sorted((output / "videos").iterdir()):
        name = saved.name
        if not (saved / "run.json").is_file():
            continue
        run = read(saved / "run.json")
        base = output / "cases" / run["case_id"]
        directory = base / "perception" / "yolo-api"
        qa = read(saved / "verification.json") if (saved / "verification.json").exists() else {}
        checks[name] = {k: v for k, v in qa.items() if k not in {"inputs", "models", "overlay"}}
        stats = qa.get("tracks_by_kind", {})
        full = run["run_mode"] == "full"
        record = saved / "README.md"
        movie = saved / "detections.mp4"
        lines = [
            f"# {name} YOLO 서비스 검수",
            "",
            link(saved, movie, "원본 해상도 검출 영상 MP4"),
            "",
            f"업로드 실행 `{run['case_id']}` · 프로필 `{run['profile']}` · 설정 해시 `{run['config_hash']}`",
            "",
            "| 확인할 항목 | 실제 기록 |",
            "|---|---|",
        ]
        links = [
            ("입력 영상·실행 조건", saved / "run.json", "원본 경로·SHA·캐시·상태"),
            ("프레임·원본 좌표·그룹·검수 영상", saved / "verification.json", "검증 결과"),
            ("검출 정답 주석 비교", saved / "gold-track-matches.json", "프레임별 IoU·검출 누락·그룹 대응"),
            (
                "전송 이미지 지문 및 세 API 원응답",
                directory / "samples.jsonl",
                "샘플·원본 PTS·검출 박스·서버 ID",
            ),
            ("세션·배치와 모델", directory / "batches.jsonl", "요청 옵션·reset·서버 응답 메타"),
            ("실제 가중치", directory / "models.json", "모델·가중치 SHA-256"),
            ("서버 ID → 캡스톤 ID", directory / "track-map.json", "직접 관측·보간·제외 프레임"),
            ("원본 좌표 트랙", base / "perception/tracks.json", "트랙·프레임별 박스·신뢰도"),
            ("인물 그룹", base / "perception/persons.json", "얼굴·몸 T 번호·애매한 그룹 쌍"),
            ("장면·원본 프레임 범위", base / "perception/segments.json", "장면 및 시간"),
            ("운영 통합 결과", base / "understanding.json", "실제 VideoUnderstanding"),
            ("서비스 화면 조회", saved / "preview-check.json", "임시 편집 요청·모자이크 위치·JPEG 프레임"),
            ("최종 코드 대조", saved / "final-code-check.json", "원응답 재계산 일치·출처 필드 확인"),
            ("최종 코드 재통합", saved / "final-understanding.json", "같은 입력의 통합 결과"),
            ("서비스 진행 결과", saved / "service-detail.json", "실제 화면 상태·대상·이벤트 요약"),
        ]
        if (saved / "group-f465.jpg").is_file():
            links.append(
                ("15.515초 직원 얼굴·몸 그룹", saved / "group-f465.jpg", "실제 프레임 465 · 오른쪽 T2와 T6")
            )
        if (saved / "plate-f120.jpg").is_file():
            links.append(("4초 합성 번호판 표기", saved / "plate-f120.jpg", "실제 프레임 120 · TXT 검출"))
        for prior in sorted((output / "attempts" / name).glob("*/service-detail.json")):
            links.append(("앞선 실제 서비스 실패", prior, f"{prior.parent.name} 오류·단계"))
        for previous in sorted((output / "attempts" / name).glob("*/interrupted.json")):
            links.append(
                ("검수 중 갱신된 구현으로 재시작", previous, f"{previous.parent.name} 부분 시도 기록")
            )
        retry_log = output / f"final-{name}.log"
        if retry_log.is_file():
            links.append(("최종 서비스 재실행", retry_log, "새 케이스의 실제 실행 로그"))
        if (saved / "collision-f13.jpg").is_file():
            links.append(
                (
                    "충돌 번호판 프레임",
                    saved / "collision-f13.jpg",
                    "f13 · 왼쪽 표지판과 차량 번호판에 같은 서버 ID",
                )
            )
        if (saved / "collision-f1238.jpg").is_file():
            links.append(("충돌 번호판 프레임", saved / "collision-f1238.jpg", "f1238 · 서버 ID 충돌 프레임"))
        if name == "S04" and (output / "probes/S04-duplicate/response.json").is_file():
            links.append(
                (
                    "동일 차량 ID 다중 번호판 재현",
                    output / "probes/S04-duplicate/response.json",
                    "같은 입력의 별도 세션 HTTP 200 원문",
                )
            )
        if full:
            redacted = next((base / "output").glob("*.mp4"), base / "output/missing.mp4")
            full_links.extend(
                (
                    link(output, redacted, f"{name} 서비스 모자이크 결과 MP4"),
                    link(output, base / "report.json", f"{name} 렌더 검증 보고서"),
                    link(output, saved / "download.json", f"{name} 다운로드 응답"),
                )
            )
            links += [
                ("테스트 시 사용자 단계", saved / "interactions.jsonl", "질문·검토·감사에 보낸 실제 응답"),
                (
                    "모자이크 결과",
                    redacted,
                    "원본 렌더 MP4",
                ),
                ("렌더 검증", base / "report.json", "보고서·검증 결과"),
            ]
        for what, target, title in links:
            lines.append(f"| {what} | {link(saved, target, title)} |")
        if qa.get("server_id_collision_events"):
            lines.append(
                f"\n서로 다른 박스의 서버 ID 충돌 {qa['server_id_collision_events'].get('ambiguous_server_id', 0)}건 · 그 프레임 단독 처리 트랙 {qa.get('observed_only_tracks', 0)}개 · 사실상 같은 박스의 중복 축약 {qa.get('merged_duplicate_observations', 0)}개."
            )
        if qa:
            with (base / "events.jsonl").open() as event_log:
                events = (json.loads(line) for line in event_log)
                timestamps = {
                    event["kind"]: event["t"]
                    for event in events
                    if event.get("node") == "perceive/detect_track"
                    and event["kind"] in ("node.start", "node.end")
                }
            detector_seconds = (timestamps["node.end"] - timestamps["node.start"]) / 1000
            checks[name]["detector_elapsed_seconds"] = detector_seconds
            for kind, model in qa["models"].items():
                model_revisions.setdefault(kind, set()).add(model["weights_sha256"])
            with (directory / "batches.jsonl").open() as stream:
                for line in stream:
                    batch = json.loads(line)
                    session = batch["tracking_request"]["session"]
                    owner = (run["case_id"], batch["segment"], batch["kind"])
                    if session_owner.setdefault(session, owner) != owner:
                        raise ValueError(f"{name} 다른 케이스·장면·모델이 같은 서버 세션을 사용했습니다")
            lines += [
                "",
                f"원본 {qa['frames']:,}프레임 · 전송 PNG {qa['samples']:,}장 × 3종 · HTTP 배치 {qa['http_batches']:,}회 · 장면별 독립 세션 {qa['session_count']}개.",
                f"복원 원본 좌표 최대 오차 {qa['independent_xy_scaling_max_error_px']:.5f}px · YOLO 트랙 {sum(stats.values())}개 · 인물 그룹 {qa['groups']}개 · 확인 필요 쌍 {qa['ambiguous_pairs']}개.",
                f"서비스 검출·추적 노드 경과 {detector_seconds:.1f}초. 데이터셋 업로드를 병렬 실행한 조건이다.",
            ]
        record.write_text("\n".join(lines) + "\n")
        count = " / ".join(str(stats.get(k, 0)) for k in ("face", "person", "plate")) if qa else "대기"
        rows.append(
            f"| {name} | {link(output, movie, 'MP4 열기')} | {count} | {qa.get('groups', '대기')} | {qa.get('samples', '대기')} | {link(output, record, '단계별 기록')} |"
        )
    ready = [q for q in checks.values() if q]
    http_test = output / "probes/http-D01-final/result.json"
    if not http_test.is_file():
        http_test = output / "probes/http-D01/result.json"
    totals = {
        key: sum(q.get(key, 0) for q in ready)
        for key in (
            "frames",
            "samples",
            "http_batches",
            "raw_detections",
            "session_count",
            "groups",
            "observed_only_tracks",
            "merged_duplicate_observations",
        )
    }
    for key in (
        "kept_observations",
        "rejected_observations",
        "interpolated_sample_points",
        "tracks_by_kind",
        "server_id_collision_events",
    ):
        c = Counter()
        for q in ready:
            c.update(q.get(key, {}))
        totals[key] = dict(c)
    write(
        output / "summary.json",
        {
            "verified": len(ready),
            "registered": len(rows),
            "totals": totals,
            "sessions_unique_across_cases": len(session_owner) == totals["session_count"],
            "observed_model_weight_hashes": {k: sorted(v) for k, v in model_revisions.items()},
            "videos": checks,
        },
    )
    out = [
        "# 얼굴·몸·번호판 YOLO API 실서비스 검수",
        "",
        "검출 영상은 등록 원본을 원래 표시 해상도로 복호화해 전 프레임에 그린 무음 MP4다. 얼굴 F, 몸 B, 번호판 LP, OCR TXT. 실선은 직접 관측, 점선은 같은 트랙의 중간 프레임 보간이다. 시스템이 채택한 트랙에는 T 번호와 확인된 경우 인물 또는 대상 ID가 붙는다. 필터에서 제외한 원검출은 영상별 원응답과 대응 기록에서 볼 수 있다. ID?는 한 서버 ID에 서로 다른 박스가 겹쳐 들어와 그 프레임에만 남긴 관측이다.",
        "",
        "| 영상 | 검출 영상 | 얼굴 / 몸 / 번호판 트랙 | 인물 그룹 | 전송 샘플 | 입력·원응답·좌표·그룹 |",
        "|---|---|---:|---:|---:|---|",
        *rows,
        "",
        " · ".join(full_links),
        "",
        f"등록 영상 {len(rows)}개 중 {len(ready)}개 검수 영상과 대조를 완료했다. 원본 {totals['frames']:,}프레임, 전송한 서로 다른 PNG {totals['samples']:,}장, 세 모델 합계 {totals['http_batches']:,}회 성공 배치다. 매번 장면·모델별 새 서버 세션을 열었고 검출 캐시는 껐다.",
        "",
        "R01은 실제 서비스 질문에 ‘모르겠음’으로 응답하고 제안된 검토·감사 권고를 수락하는 시험 조건이다. 다른 8개는 서비스의 구간 실행 옵션으로 영상 관찰 통합 직후 종료한다. 미리보기 검사는 각 실제 대상에 대한 임시 편집을 전송해 원본 정규화 좌표와 시작·중간·마지막 JPEG를 점검한다.",
        "",
        " · ".join(
            [
                link(output, output / "videos/R01/group-f465.jpg", "R01 얼굴·몸 그룹 분리 프레임"),
                link(output, output / "videos/D01/plate-f120.jpg", "D01 합성 번호판의 OCR 프레임"),
                link(
                    output, output / "videos/S04/collision-f13.jpg", "S04 교통표지판과 번호판의 서버 ID 충돌"
                ),
                link(output, output / "videos/S05/collision-f1238.jpg", "S05 번호판 서버 ID 충돌 프레임"),
            ]
        ),
        "",
        "공간 정확도와 서비스 연결 검증을 각각 확인할 수 있다. 정답 대조는 등록 정답셋에 주석이 있는 프레임·종류의 위치를 비교한다. 기술 검증은 모든 전송 PNG의 SHA와 원본 PTS, 각 서버 ID의 관측·제외·보간 구분, 원본 환산, 인물 그룹 참조를 점검한다.",
        "",
        *quality_table(output),
        "같은 그룹 비율의 분모는 각 경로에서 얼굴과 몸이 모두 검출된 주석 쌍이다. "
        + link(output, output / "group-common-pairs.json", "두 경로의 동일 표본만 사용한 그룹 비교"),
        "",
        " · ".join(
            [
                link(output, output / "summary.json", "기술 검증 합계"),
                link(output, output / "gold-track-summary.json", "주석 대조 합계"),
                link(output, output / "baseline-track-summary.json", "기존 로컬 검출의 같은 주석 대조"),
                link(output, output / "provenance.json", "재현 정보"),
                link(output, output / "live.log", "실행 로그"),
                link(output, output / "probes/rotated-vfr/detections.mp4", "회전·VFR 검출 영상"),
                link(output, output / "probes/rotated-vfr/validation.json", "회전·VFR·장면 전환 대조"),
                link(output, http_test, "Uvicorn 실제 HTTP 업로드"),
            ]
        ),
    ]
    (output / "README.md").write_text("\n".join(out) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--snapshot", action="store_true")
    args = parser.parse_args()
    if args.snapshot:
        provenance(args.output.resolve())
    make(args.output.resolve())
