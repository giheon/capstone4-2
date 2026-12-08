"""Write per-video, paired server-on/local-tracker QA and the original-timeline overlay."""

import argparse
import hashlib
import importlib.util
import os
import tempfile
import time
from collections import Counter
from pathlib import Path

from tracking_off import ON, ROOT, KINDS, has_id
from dataset import inventory, read, write
from privframe.core.video.io import probe, read_pts
from fractions import Fraction


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


linked_review = module("case_review", ROOT / "experiments/linked-v2/review.py")
yolo_review = module("server_review", ROOT / "experiments/yolo-api/review.py")
gold = module("box_scores", ROOT / "experiments/yolo-api/score_tracks.py")


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def link(label, path, base):
    assert path.exists(), path
    return f"[{label}]({os.path.relpath(path, base)})"


def group_pairs(data):
    return {(r["frame"], r["gold_target"]): r["same_group"] for r in data["face_body_group_pairs"]}


def raw_check(folder):
    by_kind = Counter()
    for f in folder.glob("[0-9]*.json"):
        rec = read(f)
        assert not has_id(rec["results"])
        for batch in rec["batches"]:
            meta = batch["response_meta"]
            assert (
                batch["tracking_request"] is None
                and "track" not in meta
                and "track" not in meta.get("timing_ms", {})
            )
            assert not batch["id_collisions"]
            by_kind[rec["kind"]] += 1
    return by_kind


def make_video(root, video):
    folder = root / "videos" / video
    latest = read(root / "verified/videos" / video / "latest.json")
    if latest["status"] != "received":
        raise ValueError(latest)
    case = root / "verified/videos" / video / latest["attempt"]
    source = ROOT / latest["source"]["paths"][0]
    capture = read(folder / "capture.json")
    assert read(folder / "local-tracking-input.json")["kind_frames_consumed"] == dict.fromkeys(
        KINDS, capture["samples"]
    )
    meta, pts = probe(source)
    assert meta.sha256 == capture["source_sha256"] == latest["source"]["sha256"]
    assert pts == read(case / "pts.json")
    by_kind = raw_check(folder / "raw")
    assert sum(by_kind.values()) == capture["http_batches"]
    review = linked_review.verify(case)
    counts = review["counts"]
    assert counts["same_leaves"] == counts["leaves"] and not review["request_differences_from_final_policy"]
    exceptional = set()
    sources = read(case / "perception/linked_observations.json")
    for k, key in (("person", "source_person_id"), ("scene", "segment_id")):
        for item in sources["people" if k == "person" else "scenes"]:
            if item["status"] == "failed":
                exceptional.add(f"{k}/{item[key]} 채택 가능한 출력 없음 (failed, 원시 시도 보존)")
    assert set(review["issues"]) == exceptional
    write(
        folder / "run.json",
        dict(
            id=video,
            source=latest["source"]["paths"][0],
            sha256=meta.sha256,
            case_id=video,
            attempt=case.name,
            tracker="local BoT-SORT",
            scope="through first analyst reply",
        ),
    )
    with tempfile.TemporaryDirectory() as temp:
        tmp = Path(temp) / "cases"
        tmp.mkdir()
        (tmp / video).symlink_to(case, target_is_directory=True)
        scores, identity = gold.score(tmp.parent, folder)
    scored = read(folder / "gold-track-matches.json")
    on = read(ON / video / "gold-tracks.json")
    assert (
        scored["source_sha256"] == on["source_sha256"]
        and scored["annotation_sha256"] == on["annotation_sha256"]
    )
    keys = ("frame", "target", "kind", "box")
    assert [[r[k] for k in keys] for r in scored["rows"]] == [[r[k] for k in keys] for r in on["rows"]]
    old, new = group_pairs(on), group_pairs(scored)
    shared = old.keys() & new.keys()
    common = dict(
        total=len(shared),
        on=sum(old[k] for k in shared),
        off=sum(new[k] for k in shared),
        lost=sum(old[k] and not new[k] for k in shared),
        gained=sum(new[k] and not old[k] for k in shared),
    )
    old_hits = Counter(r["kind"] for r in on["rows"] if r["hit"])
    groups = read(case / "perception/persons.json")
    old_groups = read(ON / video / "perception/persons.json")
    movie = folder / "detections.mp4"
    movie_receipt = folder / "original-overlay.json"
    if not (
        movie.is_file()
        and movie_receipt.is_file()
        and read(movie_receipt).get("attempt") == case.name
        and sha(movie) == read(movie_receipt)["sha256"]
    ):
        rendered = yolo_review.original_overlay(
            source, movie, meta, pts, read(case / "understanding.json"), video
        )
        write(movie_receipt, dict(attempt=case.name, **rendered))
    checked_pts, tb = read_pts(movie)
    assert [(a - pts[0]) * Fraction(*meta.time_base) for a in pts] == [b * tb for b in checked_pts]
    d = dict(
        id=video,
        attempt=case.name,
        capture=capture,
        batches_by_kind=by_kind,
        old_gold_hits=old_hits,
        gold_scores=scores,
        raw_groups=len(groups["persons"]),
        old_raw_groups=len(old_groups["persons"]),
        old_face_body=dict(n=len(old), same=sum(old.values())),
        local_face_body=identity,
        common=common,
        final_groups=len(read(case / "understanding.json")["persons"]),
        audit=counts,
        mapping=review["mapping"],
        original_pts_checked=len(pts),
        failed_sources=sorted(exceptional),
        http_and_local_handoff_verified=True,
    )
    write(folder / "verification.json", d)

    def local_link(label, p):
        return link(label, p, folder)

    lines = [
        f"# {video} · 서버 추적 OFF / 캡스톤 로컬 추적",
        "",
        " · ".join(
            [
                local_link("원본 해상도 검출 영상", movie),
                local_link("원본 영상", source),
                local_link("그룹별 VLM 검수", case / "README.md"),
                local_link("분석가 첫 메시지", case / "analyst/first-message.txt"),
            ]
        ),
        "",
        "| 모델 | 실제 입력·이미지 | 응답 전문 |",
        "| --- | --- | --- |",
    ]
    for k, name in (("scene", "장면"), ("person", "인물")):
        lines.append(
            f"| {name} | "
            + local_link("입력", case / f"review/{k}-input.md")
            + " | "
            + local_link("출력·호출별 원응답", case / f"review/{k}-output.md")
            + " |"
        )
    lines += [
        "",
        "| 주석 대조 (IoU ≥ 0.3) | 서버 추적 ON | 서버 OFF + 로컬 추적 | 주석 수 |",
        "| --- | ---: | ---: | ---: |",
    ]
    for k, name in zip(KINDS, ("얼굴", "몸", "번호판")):
        lines.append(
            f"| {name} | {old_hits[k]} | {scores[k].get('hit', 0)} | {scores[k].get('annotated', 0)} |"
        )
    lines += [
        "",
        f"같은 PNG {capture['samples']:,}장을 세 모델에 각각 전송했다. 추적 요청·응답 세션·서버 트랙 ID는 0건이다. 기존 추적 ON과 새 응답의 박스·점수가 모두 같은 프레임은 얼굴 {capture['identical_box_frames']['face']:,}, 몸 {capture['identical_box_frames']['person']:,}, 번호판 {capture['identical_box_frames']['plate']:,}개다.",
        "",
        f"원 인물 그룹 {d['old_raw_groups']} → {d['raw_groups']}개. 두 방식 모두에서 같은 사람의 얼굴과 몸이 검출된 주석 {len(shared)}개 중 같은 원그룹 배정은 {common['on']} → {common['off']}개다.",
        "",
        " · ".join(
            [
                local_link("배치별 실제 원응답", folder / "raw"),
                local_link("모델 지문", folder / "raw/models.json"),
                local_link("전송·검증", folder / "capture.json"),
                local_link("로컬 추적 입력", folder / "local-tracking-input.json"),
                local_link("원 트랙", case / "perception/tracks.json"),
                local_link("원 그룹", case / "perception/persons.json"),
                local_link("장면 인물 연결 검증", case / "perception/linked_observations.json"),
                local_link("주석별 결과", folder / "gold-track-matches.json"),
                local_link("수치 전체", folder / "verification.json"),
            ]
        ),
    ]
    if exceptional:
        lines += ["", "채택 가능한 응답을 얻지 못한 대상", "", *["- " + x for x in sorted(exceptional)]]
    (folder / "README.md").write_text("\n".join(lines) + "\n")
    print(video, "review complete", flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--wait", action="store_true")
    a = p.parse_args()
    out = a.output.resolve()
    pending = {r["id"] for r in inventory() if r["registered"]}
    while pending:
        for v in sorted(pending):
            latest = out / "verified/videos" / v / "latest.json"
            f = out / "videos" / v
            if (
                latest.exists()
                and read(latest)["status"] == "received"
                and (f / "local-tracking-input.json").is_file()
            ):
                if (
                    not (f / "verification.json").exists()
                    or not (f / "README.md").exists()
                    or read(f / "verification.json")["attempt"] != read(latest)["attempt"]
                ):
                    make_video(out, v)
                pending.remove(v)
            elif latest.exists() and read(latest)["status"] == "failed":
                raise RuntimeError(f"{v}: failed run")
        if pending and not a.wait:
            break
        if pending:
            time.sleep(3)


if __name__ == "__main__":
    main()
