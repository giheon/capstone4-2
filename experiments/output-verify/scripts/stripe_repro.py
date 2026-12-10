"""설계 41 · 0b — 화질 실패(가로 줄무늬)를 다시 만들어 원인을 좁히고, 국소 결함 기준을 실측한다.

무료 · 로컬. 제품 코드는 바꾸지 않는다: 렌더 함수의 스레드 설정만 이 스크립트 안에서 바꾼 사본으로 돌린다.
렌더 결과는 스크래치에 쓰고, 줄무늬가 나온 것만 남긴다.

- 렌더 재현: cdeb(346프레임) · 4eaa(60프레임)를 저장된 regions.json으로, 디코더 스레드(AUTO/NONE) ×
  인코더 스레드(AUTO/1) × 3회 = 케이스마다 12회
- 검증 쪽 재현: ee99의 저장된 출력을 AUTO 디코드로 3번, NONE으로 1번 다시 잰다
- 국소 결함 기준: 프레임마다 영역 밖 PSNR-Y와 훼손 면적(영역 밖 화소 중 |ΔY| > T인 비율, T = 16 · 32 · 48)을
  정상 출력(영상마다 최근 통과 케이스 1건)과 결함 프레임에서 잰다

    uv run --no-sync --group models python experiments/output-verify/scripts/stripe_repro.py --scratch <dir>
"""
from __future__ import annotations

import argparse
import csv
import inspect
import json
import sqlite3
import statistics
import time
from pathlib import Path

import av
import cv2
import numpy as np
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from privframe.core.contracts import VideoAsset
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
from privframe.core.video.geometry import regions_from_json
from privframe.core.video.output import render as R
from privframe.core.video.output.verify import GUARD

ROOT = Path(__file__).resolve().parents[3]
CASES = ROOT / "data" / "cases"
OUT = ROOT / "experiments" / "output-verify" / "41-records" / "0b"
PIPELINE = ROOT / "configs" / "pipeline"
DEFECTS = {"eval_1209034114_cdeb": (346, 619, 624), "eval_1119172330_4eaa": (60, 86, 91)}  # 프레임, 줄 구간(y0, y1)
VERIFY_ONLY = "eval_1129094202_ee99"
LEVELS = (16, 32, 48)
serde = JsonPlusSerializer()


def patched(decoder: str, encoder: str):
    """`render._render`와 `_add_video`의 스레드 줄만 바꾼 사본을 render 모듈에 끼운다. 원래 함수를 돌려준다."""
    original = (R._render, R._add_video)
    ns = vars(R)
    src = inspect.getsource(original[0]).replace('video.thread_type = "AUTO"', f'video.thread_type = "{decoder}"')
    exec(compile(src, R.__file__, "exec"), ns)  # noqa: S102 — 저장소 안의 함수 사본, 스레드 줄만 다름
    add = inspect.getsource(original[1])
    if encoder == "1":
        add = add.replace('stream.thread_type = "AUTO"', 'stream.thread_type = "NONE"; stream.codec_context.thread_count = 1')
    exec(compile(add, R.__file__, "exec"), ns)  # noqa: S102
    return original


def restore(original) -> None:
    R._render, R._add_video = original


def case_inputs(db, cid):
    row = db.execute("select type, checkpoint from checkpoints where thread_id=? order by checkpoint_id desc limit 1", (cid,)).fetchone()
    values = serde.loads_typed(row)["channel_values"]
    asset = VideoAsset.model_validate(values["video"])
    meta_json = json.loads((CASES / cid / "case.json").read_text(encoding="utf-8"))["meta"]
    profile = resolve(load_catalog(PIPELINE), load_profile(PIPELINE, meta_json["profileId"]), meta_json.get("overrides") or None, meta_json.get("params") or None)
    encoder = R.encoder_for(profile.parts["render.encoder"].candidate.id, asset.meta)
    regions = regions_from_json(json.loads((CASES / cid / "regions.json").read_text(encoding="utf-8")))
    return asset.meta, encoder, regions


def frame_stats(original: Path, output: Path, regions, threads: str = "AUTO") -> list[dict]:
    """프레임마다 영역 밖 PSNR-Y와 훼손 면적. verify._compare_frames와 같은 마스크(영역 + GUARD 확장)를 쓴다."""
    numbers = R.frame_numbers(str(original))
    kernel = np.ones((2 * GUARD + 1, 2 * GUARD + 1), np.uint8)
    out = []
    with av.open(str(original)) as s, av.open(str(output)) as r:
        a, b = R.main_video(s), R.main_video(r)
        a.thread_type = b.thread_type = threads
        pix = a.codec_context.pix_fmt
        depth = R.PIX_FMTS[pix][0]
        peak = (1 << depth) - 1
        for count, (fa, fb) in enumerate(zip(s.decode(a), r.decode(b))):
            index = numbers.get(fa.pts, count)
            here = regions.get(index) or ()
            ya, yb = R.plane_views(fa, depth)[0], R.plane_views(fb, depth)[0]
            mask = R.region_mask(here, pix, 0, a.width, a.height) if here else None
            outside = (1 - cv2.dilate(mask, kernel)) if mask is not None else np.ones(ya.shape, np.uint8)
            pixels = int(outside.sum())
            if not pixels:
                continue
            mse = cv2.norm(ya, yb, cv2.NORM_L2SQR, outside) / pixels
            diff = cv2.absdiff(ya, yb)
            row = {"frame": index, "psnr": 99.0 if mse == 0 else round(10 * float(np.log10(peak * peak / mse)), 2)}
            for t in LEVELS:
                row[f"area{t}"] = round(float(((diff > t) & (outside > 0)).sum()) / pixels, 6)
            out.append(row)
    return out


def band(original: Path, output: Path, frame: int, y0: int, y1: int) -> float:
    """결함 프레임의 줄 구간에서 출력과 원본의 평균 |ΔY|."""
    got = {}
    for name, path in (("a", original), ("b", output)):
        with av.open(str(path)) as c:
            v = c.streams.video[0]
            v.thread_type = "NONE"
            for i, f in enumerate(c.decode(v)):
                if i == frame:
                    got[name] = f.to_ndarray(format="gray").astype(np.int16)
                    break
    return round(float(np.abs(got["a"][y0:y1] - got["b"][y0:y1]).mean()), 2)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--reps", type=int, default=3)
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    args.scratch.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(f"file:{CASES / 'checkpoints.sqlite'}?mode=ro", uri=True)
    results = {"renders": [], "verifyOnly": [], "normal": [], "defectFrames": []}

    # 1) 렌더 재현
    for cid, (frame, y0, y1) in DEFECTS.items():
        meta, encoder, regions = case_inputs(db, cid)
        stored = next((CASES / cid / "output").iterdir())
        stats = frame_stats(Path(meta.path), stored, regions)
        worst = min(stats, key=lambda r: r["psnr"])
        results["defectFrames"].append({"case": cid, "source": "저장된 출력", **worst, "band": band(Path(meta.path), stored, frame, y0, y1)})
        for decoder in ("AUTO", "NONE"):
            for enc in ("AUTO", "1"):
                for rep in range(args.reps):
                    original = patched(decoder, enc)
                    try:
                        target = args.scratch / f"{cid}-{decoder}-{enc}-{rep}.mp4"
                        started = time.perf_counter()
                        R.render(meta, target, regions, encoder)
                        seconds = round(time.perf_counter() - started, 1)
                    finally:
                        restore(original)
                    stats = frame_stats(Path(meta.path), target, regions)
                    below = [r for r in stats if r["psnr"] < 38.0]
                    row = {"case": cid, "decoder": decoder, "encoder": enc, "rep": rep, "seconds": seconds,
                           "minPsnr": min(r["psnr"] for r in stats), "below38": [r["frame"] for r in below],
                           "band": band(Path(meta.path), target, frame, y0, y1)}  # fmt: skip
                    results["renders"].append(row)
                    print(json.dumps(row, ensure_ascii=False), flush=True)
                    if below:
                        results["defectFrames"] += [{"case": cid, "source": target.name, **r} for r in below]
                    else:
                        target.unlink()

    # 2) 검증 쪽 재현 (ee99)
    meta, _, regions = case_inputs(db, VERIFY_ONLY)
    stored = next((CASES / VERIFY_ONLY / "output").iterdir())
    for threads in ("AUTO", "AUTO", "AUTO", "NONE"):
        stats = frame_stats(Path(meta.path), stored, regions, threads)
        worst = min(stats, key=lambda r: r["psnr"])
        results["verifyOnly"].append({"case": VERIFY_ONLY, "threads": threads, **worst})
        print("ee99", threads, worst, flush=True)

    # 3) 정상 출력의 분포: 영상마다 최근 통과 케이스 1건의 모든 프레임
    tally = list(csv.DictReader(open(ROOT / "experiments/output-verify/41-records/0a/tally.csv", encoding="utf-8")))
    passed = {}
    for r in tally:
        if r["group"] == "B" and r["verdict"] == "pass" and r["case"].startswith(("eval_12", "exp_12")):
            passed[r["video"]] = r["case"]  # 이름순 마지막 = 가장 최근
    for video, cid in sorted(passed.items()):
        meta, _, regions = case_inputs(db, cid)
        stats = frame_stats(Path(meta.path), next((CASES / cid / "output").iterdir()), regions)
        summary = {"video": video, "case": cid, "frames": len(stats), "minPsnr": min(r["psnr"] for r in stats),
                   "medianPsnr": statistics.median(r["psnr"] for r in stats)}  # fmt: skip
        for t in LEVELS:
            summary[f"maxArea{t}"] = max(r[f"area{t}"] for r in stats)
            summary[f"p99Area{t}"] = sorted(r[f"area{t}"] for r in stats)[int(0.99 * (len(stats) - 1))]
        results["normal"].append(summary)
        print(json.dumps(summary, ensure_ascii=False), flush=True)

    (OUT / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
