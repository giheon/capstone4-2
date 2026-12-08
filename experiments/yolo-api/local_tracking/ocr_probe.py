"""Move two copies of a supplied sign along known, independent trajectories."""

from __future__ import annotations

import argparse
from fractions import Fraction
from unittest.mock import patch

import av
import numpy as np
from scipy.optimize import linear_sum_assignment

from inputs import experiment_output, profile, read, video_data, write
from privframe.core.video import io
from privframe.core.video.analysis.text_plate import ocr as text
from privframe.core.video.tracking.common import box_at, iou
from privframe.core.video.preprocess.segments import segments_from_cuts
from tracking_off_review import yolo_review


def run(out, video, patch_box, text_box):
    dest = out / "probes/ocr-two-signs"
    dest.mkdir(parents=True, exist_ok=True)
    case, source, _, _ = video_data(video)
    image = io.read_frame(source, 0)
    x, y, w, h = patch_box
    if not (0 <= x < x + w <= image.shape[1] and 0 <= y < y + h <= image.shape[0] and w <= 270 and h <= 325):  # the two copies are pasted 270 px apart: a wider patch would cover part of the first
        raise ValueError("The sign patch must fit the original frame and both probe positions.")
    tx, ty, tw, th = text_box
    if not (0 <= tx < tx + tw <= w and 0 <= ty < ty + th <= h):
        raise ValueError("The text box must fit inside the sign patch.")
    patch_image = image[y : y + h, x : x + w].copy()
    path = dest / "input.mp4"
    gold = []
    with av.open(str(path), "w") as sink:
        stream = sink.add_stream("libx264", rate=12)
        stream.width, stream.height, stream.pix_fmt = 960, 640, "yuv420p"
        for f in range(73):
            phase = abs((f % 24) / 12 - 1)
            picture = np.full((640, 960, 3), 170, np.uint8)
            regions = []
            for x, y in [(175, round(120 + 105 * phase)), (445, round(225 - 105 * phase))]:
                picture[y : y + h, x : x + w] = patch_image
                regions.append([x + tx, y + ty, tw, th])
            gold.append(regions)
            frame = av.VideoFrame.from_ndarray(picture, format="bgr24")
            frame.pts, frame.time_base = f, Fraction(1, 12)
            for pkt in stream.encode(frame):
                sink.mux(pkt)
        for pkt in stream.encode():
            sink.mux(pkt)
    asset = io.prepare(path, dest, require_identical_pts=True)
    times = io.load_times(asset)
    segments = segments_from_cuts([], times, asset.meta.duration_s)
    results = {}
    write(
        dest / "input.json",
        dict(
            original_sha256=source.meta.sha256,
            source_proxy_sha256=io.sha256_file(case / "proxy.mp4"),
            patch=patch_box,
            text_box=text_box,
            input_sha256=asset.meta.sha256,
            boxes_per_frame=gold,
        ),
    )
    for name in ("service-yolo-local-botsort", "service-yolo-local-v2"):
        chosen = profile(name)
        real = text.text_reader(chosen)
        raw = []

        def record(image):
            result = real.read(image)
            raw.append(result)
            return result

        with patch.object(
            text, "text_reader", return_value=type("Reader", (), {"read": staticmethod(record)})()
        ):
            tracks, items = text.recognize_text(asset, times, segments, chosen)
        matches = []
        for f, boxes in enumerate(gold):
            boxes_found = [(t.id, b) for t in tracks if (b := box_at(t, f))]
            ious = np.array([[iou(b, c) for _, c in boxes_found] for b in boxes])
            pairs = [None, None]
            for i, j in zip(*linear_sum_assignment(ious, maximize=True)):
                if ious[i, j] >= 0.3:
                    pairs[i] = boxes_found[j][0]
            matches.append(pairs)
        switches = sum(
            a != b for before, after in zip(matches, matches[1:]) for a, b in zip(before, after) if a and b
        )
        results[name] = dict(
            hits=sum(bool(t) for row in matches for t in row),
            annotations=len(gold) * 2,
            switches=switches,
            ocr_reads=len(raw),
            tracks=len(tracks),
            matched_ids=matches,
        )
        outdir = dest / name
        write(outdir / "actual-readings.json", raw)
        u = dict(
            tracks=[t.model_dump() for t in tracks],
            segments=[s.model_dump() for s in segments],
            persons=[],
            plates=[],
            texts=[t.model_dump() for t in items],
        )
        write(outdir / "tracks.json", u)
        rendered = yolo_review.original_overlay(
            path, outdir / "detections.mp4", asset.meta, read(dest / "pts.json"), u, "Moving sign OCR probe"
        )
        write(outdir / "overlay.json", rendered)
    write(dest / "result.json", results)
    print({k: {p: v for p, v in r.items() if p != "matched_ids"} for k, r in results.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=experiment_output)
    parser.add_argument("--video", required=True, help="ID of a saved source video with a sign in its first frame")
    parser.add_argument("--patch", required=True, nargs=4, type=int, metavar=("X", "Y", "W", "H"))
    parser.add_argument("--text-box", required=True, nargs=4, type=int, metavar=("X", "Y", "W", "H"), help="Text bounds within the sign patch")
    args = parser.parse_args()
    run(args.out, args.video, args.patch, args.text_box)
