"""Index one completed experiment and verify the live review geometry against the saved render."""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import tarfile

from inputs import IDS, ROOT, profile, read, write
from plate_fusion_study import ARMS, BASE, HOLDOUT, io, plate_fusion, study_output


def live_review(out):
    http = out / "verified/http-R04"
    live = read(http / "result.json")
    case = http / "cases" / live["case"]
    projection = read(http / "geometry-response.json")
    saved = out / "verified/videos/R04"
    assert live["sha256"] == read(saved / "comparison.json")["source"]
    assert read(http / "targets.json")[0]["tracks"] == read(saved / "fusion/targets.json")[0]["tracks"]
    runs = projection["decisions"]["verify-plate"]["runs"]
    shown = {first + j: box for first, boxes in runs for j, box in enumerate(boxes)}
    regions = read(saved / "fusion/regions.json")
    assert len(shown) == len(regions) == live["original_frames"] == live["single_region_frames"]
    width, height = projection["width"], projection["height"]
    errors = []
    for f, normalized in shown.items():
        [region] = regions[str(f)]
        errors.extend(
            abs(n * size - v)
            for n, size, v in zip(normalized, (width, height, width, height), region[:4], strict=True)
        )
    # Normalized HTTP values have four decimals and saved renderer values one decimal of a pixel.
    assert max(errors) <= 0.00005 * max(width, height) + 0.051
    events = (json.loads(s) for s in (case / "events.jsonl").read_text().splitlines())
    first = next(
        e
        for e in events
        if e["kind"] == "message" and e.get("agent") == "legal_analyst" and e.get("role") == "user"
    )
    message = first["text"]
    assert (
        "plate-1" in message and "plate-2" not in message and "글자 0곳" in message and len(message) < 40000
    )
    (http / "analyst-first-message.txt").write_text(message, encoding="utf-8")
    write(
        http / "render-check.json",
        dict(
            case=live["case"],
            first_message_event=first["seq"],
            frames=len(shown),
            max_preview_render_error_pixels=max(errors),
            state=live["states"][-1],
        ),
    )


def source_snapshot(out):
    include = [
        ROOT / "pyproject.toml",
        ROOT / "uv.lock",
        Path(__file__).resolve(),
        ROOT / "experiments/yolo-api/http_upload.py",
    ]
    for sub, pattern in (
        ("backend/src/privframe", "*.py"),
        ("configs/pipeline", "*.yaml"),
        ("experiments/yolo-api", "*.py"),
        ("experiments/linked-v2", "*.py"),
    ):
        include.extend((ROOT / sub).rglob(pattern))
    include.append(ROOT / "backend/tests/video/test_plate_ocr_fusion.py")
    with tarfile.open(out / "source.tar.gz", "w:gz") as archive:
        for file in sorted(set(include)):
            archive.add(file, arcname=str(file.relative_to(ROOT)), recursive=False)
    write(
        out / "provenance.json",
        dict(
            base_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
            source_archive_sha256=io.sha256_file(out / "source.tar.gz"),
            fusion_version=plate_fusion.VERSION,
            baseline_evidence_sha256=io.sha256_file(BASE / "evidence-sha256.json"),
            full_frame_weights=plate_fusion.weight_hash(),
            profiles={p: profile(p).config_hash for p in ("service-yolo-local-v2", *ARMS.values())},
        ),
    )


def index(out):
    live_review(out)
    source_snapshot(out)
    review = out / "verified/videos/R04/README.md"
    mark = "[전후 박스 비교 영상](comparison.mp4)"
    if mark not in review.read_text():
        title, content = review.read_text().split("\n", 1)
        review.write_text(
            title
            + "\n\n"
            + mark
            + " · [새 모자이크](fusion/masked.mp4) · [실제 분석가 첫 메시지](../../http-R04/analyst-first-message.txt)\n"
            + content
        )
    lines = [
        "# 번호판·OCR 통합 검수",
        "",
        "**R04** · [이전·신규 박스 나란히 재생](verified/videos/R04/comparison.mp4) · [통합 모자이크](verified/videos/R04/fusion/masked.mp4) · [이전 모자이크](verified/videos/R04/previous/masked.mp4)",
        "",
        "[실제 서비스 검토 목록](verified/http-R04/targets.json) · [분석가의 실제 첫 메시지](verified/http-R04/analyst-first-message.txt) · [HTTP 미리보기와 렌더러 대조](verified/http-R04/render-check.json) · [검출원을 뺀 R04 실험](verified/ablations/R04/comparison.json)",
        "",
        "같은 원본·YOLO·OCR·인물 그룹으로 비교했다. 각 행의 링크에서 후보, 원천 트랙, 관찰문과 주석별 정답 대조를 볼 수 있다. 표의 수치는 기존 v3 → 통합 순서다. 중복은 한 주석에 서로 다른 검토 ID 둘 이상이 위치 일치(IoU ≥ 0.30)한 횟수다.",
        "",
        "| 자료 | 번호판 주석 | 번호판 검토 항목 | 위치 일치 | 중복 | 주석 95% 이상 가림 | 주석 전체 가림 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    all_scores = {}
    for name in (*IDS, *HOLDOUT):
        folder = out / "verified/videos" / name
        summary = read(folder / "comparison.json")
        assert summary["fusion_version"] == plate_fusion.VERSION
        scores = summary["profile_scores"]
        before, after = scores["previous"], scores["fusion"]
        assert before["raw"] == after["raw"]
        targets = {t["id"]: t for t in read(folder / "fusion/targets.json")}
        detector_tracks = {
            t["id"] for t in read(BASE / "videos" / name / "v3/tracks.json") if t["kind"] == "plate"
        }
        types = Counter()
        for annotation in read(folder / "fusion/annotations.json"):
            hits = annotation["review_hits"]
            if len(hits) > 1:
                sources = [
                    "API" if detector_tracks.intersection(targets[q]["tracks"]) else "OCR·재확인"
                    for q in hits
                ]
                types[" + ".join(sorted(sources))] += 1
        all_scores[name] = dict(**scores, duplicate_sources=dict(types))
        cells = [f"[{name}](verified/videos/{name}/README.md)", str(before["labels"])]
        for field in ("plates", "location", "duplicates", "mask95", "mask100"):
            cells.append(
                f"{before[field]} → {after[field]}" if before["labels"] or field == "plates" else "—"
            )
        lines.append("| " + " | ".join(cells) + " |")
    write(out / "summary.json", all_scores)
    labeled = [n for n, s in all_scores.items() if s["previous"]["labels"]]
    lines += [
        "",
        f"번호판 주석이 있는 자료는 {'·'.join(labeled)}다. 나머지 {len(all_scores) - len(labeled)}편은 번호판 대상이 새로 생기는지 확인하는 데 사용했다.",
        "",
        "[기준 실험](../local-tracking-v3-20261204/README.md) · [전체 수치](summary.json) · [프로필과 가중치 지문](provenance.json) · [실행 코드와 설정](source.tar.gz) · [최종 결과 SHA-256](evidence-sha256.json)",
    ]
    if (out / "trials.md").exists():
        lines[-1] += " · [개발 중 비교](trials.md)"
    (out / "README.md").write_text("\n".join(lines) + "\n")
    files = [out / "README.md", out / "summary.json", out / "provenance.json", out / "source.tar.gz"]
    if (out / "trials.md").exists():
        files.append(out / "trials.md")
    for optional in (out / "logs/verified-tests.log", out / "baseline-integrity.json"):
        if optional.is_file():
            files.append(optional)
    files += [f for f in (out / "verified").rglob("*") if f.is_file() and "artifacts" not in f.parts]
    write(out / "evidence-sha256.json", {str(f.relative_to(out)): io.sha256_file(f) for f in sorted(files)})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=study_output)
    index(parser.parse_args().out)
