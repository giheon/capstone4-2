"""Saved, real RapidOCR reads for constant, briefly visible and moving text, at three sampling policies."""

import argparse
import hashlib
from fractions import Fraction
from pathlib import Path

import av
import cv2
import numpy as np
from scipy.optimize import linear_sum_assignment

from inputs import ROOT, profile, read, write
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
from privframe.core.video import io
from privframe.core.video.analysis.text_plate import ocr as text
from privframe.core.video.tracking.common import box_at, iou
from privframe.core.video.preprocess.segments import segments_from_cuts
from v3_study import paired_ocr, study_output


def blink(path):
    labels = []
    with av.open(str(path), "w") as sink:
        stream = sink.add_stream("libx264", rate=24)
        stream.width, stream.height, stream.pix_fmt = 960, 640, "yuv420p"
        for f in range(145):
            image = np.full((640, 960, 3), 230, np.uint8)
            signs = [("OFFICE 16", 90, 170)]
            if 8 <= f <= 16:
                signs.append(("EXIT 47", 520, 420))
            if 51 <= f <= 55:
                signs.append(("GATE 38", 500, 390))
            truth = []
            for word, x, y in signs:
                size, _ = cv2.getTextSize(word, cv2.FONT_HERSHEY_SIMPLEX, 1.55, 3)
                cv2.putText(image, word, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 1.55, (22, 22, 22), 3, cv2.LINE_AA)
                truth.append((word, (x, y - size[1], *size)))
            labels.append(truth)
            frame = av.VideoFrame.from_ndarray(image, format="bgr24")
            frame.pts, frame.time_base = f, Fraction(1, 24)
            for packet in stream.encode(frame):
                sink.mux(packet)
        for packet in stream.encode():
            sink.mux(packet)
    return labels


def run(out, name, source=None, label=None):
    dest = out / "probes" / name
    dest.mkdir(parents=True, exist_ok=False)
    if name == "brief-sign":
        movie = dest / "input.mp4"
        labels = blink(movie)
    else:
        movie = source / "input.mp4"
        labels = [
            [(label, box) for box in frame] for frame in read(source / "input.json")["boxes_per_frame"]
        ]
    asset = io.prepare(movie.resolve(), dest, require_identical_pts=True)
    times = io.load_times(asset)
    segments = segments_from_cuts([], times, asset.meta.duration_s)
    candidates = io.sample_indices(times, 12, 0, len(times) - 1)
    plans = [text.ocr_frames(times, candidates, interval=interval) for interval in (1.0, 0.5)]
    v2, v3 = profile("service-yolo-local-v2"), profile("service-yolo-local-v3")
    pipeline = ROOT / "configs/pipeline"
    fixed = resolve(
        load_catalog(pipeline),
        load_profile(pipeline, v3.id),
        overrides={"perception.ocr": "rapidocr-spatial-1s"},
    )

    reader = text.text_reader(v2)
    samples = {
        str(f): dict(
            proxy_bgr_sha256=hashlib.sha256(image.tobytes()).hexdigest(), readings=reader.read(image)
        )
        for f, image in io.iter_proxy(asset, sorted(set(plans[0]) | set(plans[1])))
    }
    raw = dict(
        source_sha256=asset.meta.sha256, proxy_sha256=io.sha256_file(Path(asset.proxy.path)), frames=samples
    )
    write(dest / "readings.json", raw)
    write(dest / "labels.json", labels)
    results = {}
    for arm, chosen in (("fixed-1s", fixed), ("fixed-0.5s", v2), ("adaptive", v3)):
        tracks, items, calls = paired_ocr(asset, times, segments, chosen, raw)
        counts = {}
        previous = {}
        switches = 0
        for f, truth in enumerate(labels):
            found = [(tr, b) for tr in tracks if (b := box_at(tr, f)) is not None]
            values = np.array([[iou(box, b) for _, b in found] for _, box in truth])
            reward = np.where(values >= 0.3, 1 + len(truth) + values, 0)
            assigned = {
                i: j for i, j in zip(*linear_sum_assignment(reward, maximize=True)) if reward[i, j] > 0
            }
            current = {}
            for i, (word, _) in enumerate(truth):
                stats = counts.setdefault(word, {"annotated": 0, "locations": 0, "spelling": 0})
                stats["annotated"] += 1
                if i in assigned:
                    tr = found[assigned[i]][0]
                    current[i, word] = tr.id
                    stats["locations"] += 1
                    stats["spelling"] += int(text.normalize(tr.text or "") == text.normalize(word))
            switches += sum(v != previous[k] for k, v in current.items() if k in previous)
            previous = current
        results[arm] = dict(calls=calls, positions=counts, switches=switches)
        write(dest / (arm + "-tracks.json"), [t.model_dump() for t in tracks])
    write(dest / "results.json", results)
    print(name, results, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=study_output)
    parser.add_argument("--moving-signs-source", type=Path, help="Directory containing an optional moving signs video and labels")
    parser.add_argument("--moving-signs-text", help="Text printed on both signs in the optional probe")
    args = parser.parse_args()
    if bool(args.moving_signs_source) != bool(args.moving_signs_text):
        parser.error("Supply the moving signs source and text together.")
    run(args.out, "brief-sign")
    if args.moving_signs_source:
        run(args.out, "moving-signs", args.moving_signs_source, args.moving_signs_text)
