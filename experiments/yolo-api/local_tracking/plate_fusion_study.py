"""Compare the candidate stage on frozen v3 detections. Originals, profile choices and model replies stay auditable."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from fractions import Fraction
from itertools import combinations
from os.path import relpath
from pathlib import Path

import av
import cv2
import numpy as np

from inputs import IDS, STUDIES, profile, read, write
from privframe.core.analyst.observations import observation_text_v1
from privframe.core.contracts import Decision, PersonGroup, TextItem, Track, VideoUnderstanding
from privframe.core.infra.runtime import CostMeter, Services
from privframe.core.infra.settings import CoreSettings
from privframe.core.video import geometry, io
from privframe.core.video.analysis.text_plate import prompts
from privframe.core.video.output import render
from privframe.core.video.observations import understanding
from privframe.core.video.analysis.text_plate import candidates, plate_fusion
from privframe.core.video.tracking.common import iou
from privframe.core.video.vlm import Vision
from privframe.service.goldset import GoldBox
from privframe.service.scoring import covered
from v3_study import HOLDOUT, inputs, study_output

BASE = STUDIES / "local-tracking-v3-20261204"
ARMS = {"previous": "service-yolo-local-v3", "fusion": "service-yolo-plate-fusion"}


def sha(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def masks(u, clock, size):
    decisions = [
        Decision(
            id=p.id,
            target_id=p.id,
            target_label=p.id,
            scope="plate",
            method="mosaic",
            shape="box",
            ranges=u.visible[p.id + ":plate"],
            rationale="검수용 전체 번호판 가림",
        )
        for p in u.plates
    ]
    return geometry.build_regions(u, decisions, clock, width=size[0], height=size[1])


def metrics(rows, u, clock, regions, times):
    boxes = {p.id: geometry.cover(u, p.id, "plate", clock) for p in u.plates}
    results, owners = [], {}
    for row in rows:
        f = row["frame"]
        gold = GoldBox(f, times[f], row["target"], *row["box"], "object", True)
        best = {
            target: max((iou(gold.rect, b) for b in frames.get(f, [])), default=0.0)
            for target, frames in boxes.items()
        }
        hits = sorted(target for target, value in best.items() if value >= 0.3)
        if hits:
            owners.setdefault(f, []).append((row["target"], set(hits)))
        frac = covered(gold, [r.as_list() for r in regions.get(f, [])])
        results.append(
            dict(
                frame=f,
                target=row["target"],
                raw_plate=row["hit"],
                review_hits=hits,
                best_iou=max(best.values(), default=0.0),
                mask_coverage=frac,
            )
        )
    sharing = [
        [f, a, b]
        for f, members in owners.items()
        for (a, aa), (b, bb) in combinations(members, 2)
        if a != b and aa & bb
    ]
    return dict(
        labels=len(rows),
        raw=sum(r["hit"] for r in rows),
        location=sum(bool(r["review_hits"]) for r in results),
        duplicates=sum(len(r["review_hits"]) > 1 for r in results),
        shared=sharing,
        mask95=sum(r["mask_coverage"] >= 0.95 for r in results),
        mask100=sum(r["mask_coverage"] == 1 for r in results),
        min_cover=min((r["mask_coverage"] for r in results), default=None),
    ), results


class RecordedLooks:
    """Reuse an identical frame/crop request only for the same original, model and instructions."""

    def __init__(self, dest, model, *, source=None, signature=None):
        self.dest, self.model, self.cache = dest, model, {}
        self.recorded, self.reused = {}, 0
        if source is not None:
            previous = read(source / "comparison.json")
            if not all(previous.get(key) == val for key, val in signature.items()):
                raise ValueError(f"Different video, inspection model or instructions in {source}")
            if (source / "looks.jsonl").exists():
                for line in (source / "looks.jsonl").read_text().splitlines():
                    record = json.loads(line)
                    self.recorded[sha(record["request"])] = record["answer"]

    def __call__(self, kind, boxed, crops):
        request = dict(kind=kind, boxed=boxed, crops=crops)
        key = sha(request)
        if key not in self.cache:
            if key in self.recorded:
                answer = self.recorded[key]
                self.reused += 1
            else:
                answer = self.model.check_candidate(kind, boxed, crops)
            self.cache[key] = answer
            with (self.dest / "looks.jsonl").open("a", encoding="utf-8") as log:
                log.write(
                    json.dumps(
                        dict(request=request, answer=answer, reused=key in self.recorded), ensure_ascii=False
                    )
                    + "\n"
                )
        return self.cache[key]


def compare(name, out, *, movie=False, reuse=None):
    dest = out / "videos" / name
    dest.mkdir(parents=True, exist_ok=False)
    src = BASE / "videos" / name / "v3"
    asset, times, segments, _, _ = inputs(name, BASE)
    size = (asset.meta.display_width, asset.meta.display_height)
    raw = [Track.model_validate(t) for t in read(src / "tracks.json")]
    text_data = read(src / "texts.json")
    ocr = [Track.model_validate(t) for t in text_data["tracks"]]
    words = [TextItem.model_validate(w) for w in text_data["texts"]]
    people = [PersonGroup.model_validate(p) for p in read(src / "persons.json")["persons"]]
    rows = [r for r in read(src / "matches.json")["rows"] if r["kind"] == "plate"]
    clock = geometry.Timeline.build(
        times, asset.meta.duration_s, 1 / 12, [(s.start_frame, s.end_frame) for s in segments]
    )
    services = Services(settings=CoreSettings(), profile=profile(ARMS["fusion"]), cost=CostMeter(1.0))
    signature = dict(
        source=asset.meta.sha256,
        inspect_model=services.part("vlm.inspect").candidate.id,
        prompt_sha256=sha(
            [prompts.CANDIDATE_CHECK_PROMPT, prompts.CANDIDATE_WHAT, prompts.PLATE_LETTERING_PROMPT]
        ),
    )
    look = RecordedLooks(
        dest, Vision(services, asset), source=reuse / "videos" / name if reuse else None, signature=signature
    )
    detect = plate_fusion.FullFramePlates(asset)
    score = {}
    for arm in ARMS:
        folder = dest / arm
        cs = (
            candidates.consolidate(raw, ocr, words)
            if arm == "previous"
            else plate_fusion.consolidate(raw, ocr, words, times, size, recheck=detect, verify_link=look)
        )
        failed = candidates.check(cs, lambda c: look(c.kind, *candidates.views(c, *size)))
        record = candidates.to_json(cs)
        write(folder / "candidates.json", record)
        p, t, checks = candidates.assemble(candidates.from_json(record, raw, ocr, words))
        u = VideoUnderstanding(
            segments=segments,
            plates=p,
            texts=t,
            persons=people,
            checks=checks,
            tracks=[*raw, *ocr, *(extra for c in cs for extra in c.supplemental)],
        )
        u.visible = geometry.visible_ranges(u, clock)
        targets = [t.wire() for t in understanding.build_targets(u)]
        write(folder / "targets.json", targets)
        (folder / "observation.txt").write_text(observation_text_v1(u, targets, asset.meta.duration_s))
        regions = masks(u, clock, size)
        summary, by_frame = metrics(rows, u, clock, regions, times)
        summary.update(
            plates=len(p),
            texts=len(t),
            checks=dict(Counter(c.status for c in checks)),
            failed=failed,
            visual_link_errors=sum("error" in c.fusion.get("unassigned", {}) for c in cs),
            profile=profile(ARMS[arm]).config_hash,
        )
        write(folder / "annotations.json", by_frame)
        if movie:
            write(folder / "regions.json", geometry.regions_to_json(regions))
            movie_path = folder / "masked.mp4"
            encoded = render.render(
                asset.meta, movie_path, regions, render.encoder_for("x264-crf16", asset.meta)
            )
            pts, base = io.read_pts(movie_path)
            rendered_times = io.frame_times(pts, (base.numerator, base.denominator))
            assert (
                len(times) == len(rendered_times)
                and max(abs(a - b) for a, b in zip(times, rendered_times)) < 1e-6
            )
            summary.update(
                rendered=encoded.frames,
                modified=encoded.modified_frames,
                pts_checked=len(times),
                mosaic_frames=len(regions),
                one_region_frames=sum(len(r) == 1 for r in regions.values()),
            )
        score[arm] = summary
    write(
        dest / "whole-frame.json",
        dict(weights=plate_fusion.weight_hash(), frames=detect.cache, errors=detect.errors),
    )
    write(
        dest / "comparison.json",
        dict(
            **signature,
            fusion_version=plate_fusion.VERSION,
            inputs={
                f: io.sha256_file(src / f)
                for f in ("tracks.json", "texts.json", "matches.json", "persons.json")
            },
            profile_scores=score,
            unique_vision_calls=len(look.cache),
            replayed=look.reused,
            usd=round(services.cost.spent, 5),
        ),
    )
    lines = [
        f"# {name} 번호판·OCR 검수",
        "",
        f"비교 입력은 [보존된 v3 검출과 OCR]({relpath(src.parent / 'README.md', dest)})이다.",
        "",
        "| 단계 | 기존 v3 | 번호판·OCR 통합 |",
        "|---|---|---|",
    ]
    files = {
        "후보·채택 근거": "candidates.json",
        "검토 대상": "targets.json",
        "분석가용 관찰문": "observation.txt",
        "주석별 위치·가림": "annotations.json",
    }
    if movie:
        files.update({"검수용 모자이크 영상": "masked.mp4", "프레임별 모자이크 영역": "regions.json"})
    for label, f in files.items():
        lines.append(f"| {label} | [보기](previous/{f}) | [보기](fusion/{f}) |")
    lines.extend(["", "[점수·입력 SHA](comparison.json) · [전체 프레임 재검출](whole-frame.json)"])
    if look.cache:
        lines[-1] += " · [시각 확인 질의 위치·응답](looks.jsonl)"
    (dest / "README.md").write_text("\n".join(lines) + "\n")
    print(name, json.dumps(score, ensure_ascii=False), flush=True)


def source_ablation(name, out):
    """Remove entire sources or keep a single real detection. No synthetic box or ground-truth input."""
    src = BASE / "videos" / name / "v3"
    dest = out / "ablations" / name
    dest.mkdir(parents=True, exist_ok=False)
    asset, times, segments, _, _ = inputs(name, BASE)
    size = asset.meta.display_width, asset.meta.display_height
    plates = [Track.model_validate(t) for t in read(src / "tracks.json") if t["kind"] == "plate"]
    data = read(src / "texts.json")
    ocr = [Track.model_validate(t) for t in data["tracks"]]
    texts = [TextItem.model_validate(t) for t in data["texts"]]
    direct = sorted(((p.f, t.id, p, t) for t in plates for p in t.points if p.score > 0), key=lambda o: o[:2])
    _, _, point, owner = direct[len(direct) // 2]
    longest = max(plates, key=lambda t: sum(p.score > 0 for p in t.points))
    rows = [r for r in read(src / "matches.json")["rows"] if r["kind"] == "plate"]
    clock = geometry.Timeline.build(
        times, asset.meta.duration_s, 1 / 12, [(s.start_frame, s.end_frame) for s in segments]
    )
    services = Services(settings=CoreSettings(), profile=profile(ARMS["fusion"]), cost=CostMeter(1.0))
    look, detect = RecordedLooks(dest, Vision(services, asset)), plate_fusion.FullFramePlates(asset)
    conditions = {
        "continuous-plate-only": ([longest], [], []),
        "all-plate-tracks-no-ocr": (plates, [], []),
        "single-plate-plus-ocr": ([owner.model_copy(update={"points": [point]})], ocr, texts),
        "ocr-without-vehicle-detector": ([], ocr, texts),
    }
    scores = {}
    for condition, (raw, reading_tracks, words) in conditions.items():
        cs = plate_fusion.consolidate(
            raw, reading_tracks, words, times, size, recheck=detect, verify_link=look
        )
        failed = candidates.check(cs, lambda c: look(c.kind, *candidates.views(c, *size)))
        records = candidates.to_json(cs)
        write(dest / condition / "candidates.json", records)
        p, ts, checks = candidates.assemble(candidates.from_json(records, raw, reading_tracks, words))
        u = VideoUnderstanding(
            plates=p,
            texts=ts,
            checks=checks,
            segments=segments,
            tracks=[*raw, *reading_tracks, *(t for c in cs for t in c.supplemental)],
        )
        u.visible = geometry.visible_ranges(u, clock)
        targets = [t.wire() for t in understanding.build_targets(u)]
        write(dest / condition / "targets.json", targets)
        score, _ = metrics(rows, u, clock, masks(u, clock, size), times)
        # The saved raw annotation hit flags belong to the unmodified upstream arm.
        score.pop("raw")
        scores[condition] = dict(
            remote_points=sum(p.score > 0 for t in raw for p in t.points),
            ocr_tracks=len(reading_tracks),
            plates=len(p),
            texts=len(ts),
            failed=failed,
            **score,
        )
    write(
        dest / "whole-frame.json",
        dict(weights=plate_fusion.weight_hash(), frames=detect.cache, errors=detect.errors),
    )
    write(dest / "comparison.json", dict(source=asset.meta.sha256, single_frame=point.f, scores=scores))
    print(name, "source ablations", json.dumps(scores, ensure_ascii=False), flush=True)


def review_movie(name, out):
    """Show the exact rectangles of each arm's saved redaction on identical source frames."""
    dest = out / "videos" / name
    video = dest / "comparison.mp4"
    if video.exists():
        raise FileExistsError(video)
    asset, times, _, _, _ = inputs(name, BASE)
    width, height = asset.meta.display_width, asset.meta.display_height
    pts, time_base = io.read_pts(asset.meta.path)
    panel_width, panel_height = 640, 2 * round(height * 320 / width)
    labels = [
        ("v3", read(dest / "previous/regions.json")),
        ("Plate + OCR", read(dest / "fusion/regions.json")),
    ]
    gold_frames = {r["frame"] for r in read(dest / "fusion/annotations.json")}
    painted = {label: [] for label, _ in labels}
    with av.open(str(video), "w") as sink:
        stream = sink.add_stream("libx264", rate=Fraction(asset.meta.avg_frame_rate))
        stream.width, stream.height, stream.pix_fmt = panel_width * 2, panel_height + 32, "yuv420p"
        stream.time_base = stream.codec_context.time_base = time_base
        for f, source in io.iter_proxy(asset):
            panels = []
            for label, regions in labels:
                panel = cv2.copyMakeBorder(
                    cv2.resize(source, (panel_width, panel_height)), 32, 0, 0, 0, cv2.BORDER_CONSTANT
                )
                cv2.putText(
                    panel,
                    f"{label}   frame {f}   {times[f]:.2f}s",
                    (8, 22),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.57,
                    (255, 255, 255),
                    1,
                    cv2.LINE_AA,
                )
                mask = np.zeros((height, width), np.uint8) if f in gold_frames else None
                for x, y, w, h, _, target, _ in regions.get(str(f), []):
                    x0, y0 = round(x * panel_width / width), 32 + round(y * panel_height / height)
                    x1, y1 = round((x + w) * panel_width / width), 32 + round((y + h) * panel_height / height)
                    color = (80, 220, 90) if target.endswith("-1") else (70, 155, 255)
                    cv2.rectangle(panel, (x0, y0), (x1, y1), color, 2)
                    cv2.putText(
                        panel,
                        target,
                        (max(0, min(x0, panel_width - 65)), max(47, y0 - 4)),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.46,
                        color,
                        1,
                        cv2.LINE_AA,
                    )
                    if mask is not None:
                        mask[round(y) : round(y + h), round(x) : round(x + w)] = 1
                if mask is not None:
                    painted[label].append(int(mask.sum()))
                panels.append(panel)
            frame = av.VideoFrame.from_ndarray(np.hstack(panels), format="bgr24")
            frame.pts, frame.time_base = pts[f] - pts[0], time_base
            for packet in stream.encode(frame):
                sink.mux(packet)
        for packet in stream.encode():
            sink.mux(packet)
    rendered_pts, base = io.read_pts(video)
    assert [v * base for v in rendered_pts] == [(v - pts[0]) * time_base for v in pts]
    write(
        dest / "comparison-video.json",
        dict(
            sha256=io.sha256_file(video),
            original_frames=len(times),
            pts_equal=True,
            annotated_frames=len(gold_frames),
            mean_image_percent_covered={
                k: 100 * np.mean(v) / (width * height) for k, v in painted.items() if v
            },
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=study_output)
    parser.add_argument("--ids", nargs="+", choices=(*IDS, *HOLDOUT), required=True)
    parser.add_argument("--movie", action="store_true")
    parser.add_argument(
        "--review-video",
        action="store_true",
        help="Make a side-by-side review from both arms' saved regions.",
    )
    parser.add_argument(
        "--source-ablation", action="store_true", help="Run the source-removal experiment on a plate video."
    )
    parser.add_argument(
        "--reuse-looks",
        type=Path,
        help="Optional previous comparison root for identical original-frame VLM requests.",
    )
    args = parser.parse_args()
    cv2.setNumThreads(1)
    for name in args.ids:
        if args.review_video:
            review_movie(name, args.out)
        elif args.source_ablation:
            source_ablation(name, args.out)
        else:
            compare(name, args.out, movie=args.movie, reuse=args.reuse_looks)
