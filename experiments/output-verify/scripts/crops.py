"""설계 41 · 0a 보충 — G4(정답 상자 밖)로 남은 노출의 원본 크롭을 저장한다. 판정 근거가 아니라 사용자가 보기 위한 것이다.

- 마지막 회차 재검사의 G4 전부(같은 영상 · 프레임 · 상자는 한 장)
- 수리 영역에서 되살린 G4 중 케이스마다 고르게 최대 20장
각 장: 왼쪽은 노출 상자 주변(상자 4배), 오른쪽은 넓은 주변에 노출 상자(빨강)와 가장 가까운 정답 프레임의 정답 상자(초록, 대상 이름)

    uv run --no-sync python experiments/output-verify/scripts/crops.py
"""
from __future__ import annotations

import csv
import importlib.util
import json
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("leak_classes", HERE / "leak_classes.py")
lc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lc)
OUT = lc.DATA / "crops"  # 원본 얼굴 크롭이라 Git에 올리지 않는다


def frame_at(path: Path, index: int) -> np.ndarray | None:
    capture = cv2.VideoCapture(str(path))
    capture.set(cv2.CAP_PROP_POS_FRAMES, index)
    ok, image = capture.read()
    capture.release()
    return image if ok else None


def sheet(image: np.ndarray, box, gold: lc.Gold, frame: int) -> np.ndarray:
    h, w = image.shape[:2]
    x, y, bw, bh = box
    cx, cy = x + bw / 2, y + bh / 2
    s = max(bw, bh) * 2
    close = image[max(0, int(cy - s)) : min(h, int(cy + s)), max(0, int(cx - s)) : min(w, int(cx + s))]
    close = cv2.resize(close, (320, 320), interpolation=cv2.INTER_CUBIC)
    wide = image.copy()
    before, after = gold.neighbours(frame)
    nearest = before if after is None or (before is not None and frame - before <= after - frame) else after
    for target, scope, b in gold.all.get(nearest, []):
        p, q = (int(b[0]), int(b[1])), (int(b[0] + b[2]), int(b[1] + b[3]))
        cv2.rectangle(wide, p, q, (0, 200, 0), 2)
        cv2.putText(wide, f"{target}.{scope}", (p[0], max(12, p[1] - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 200, 0), 1)
    cv2.rectangle(wide, (int(x), int(y)), (int(x + bw), int(y + bh)), (0, 0, 255), 2)
    r = 220
    wide = wide[max(0, int(cy - r)) : min(h, int(cy + r)), max(0, int(cx - r * 1.4)) : min(w, int(cx + r * 1.4))]
    wide = cv2.resize(wide, (int(320 * wide.shape[1] / wide.shape[0]), 320))
    return np.hstack([close, wide])


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    golds = {v: lc.Gold(v) for v in lc.VIDEOS.values()}
    picked: list[dict] = []
    seen = set()
    for r in csv.DictReader(open(lc.OUT / "final_round_rescan.csv", encoding="utf-8")):
        key = (r["video"], r["frame"], r["box"])
        if r["goldClass"] == "G4" and key not in seen:
            seen.add(key)
            picked.append({**r, "source": "마지막 회차"})
    rebuilt = [r for r in csv.DictReader(open(lc.OUT / "leaks.csv", encoding="utf-8")) if r["goldClass"] == "G4"]
    by_case: dict[str, list[dict]] = {}
    for r in rebuilt:
        by_case.setdefault(r["case"], []).append(r)
    cases = sorted(by_case)
    step = max(1, len(cases) // 20)
    for cid in cases[::step][:20]:
        rows = by_case[cid]
        picked.append({**rows[len(rows) // 2], "source": "되살린 노출"})
    index = []
    for n, r in enumerate(picked, 1):
        box = json.loads(r["box"])
        image = frame_at(lc.CASES / r["case"] / "original.mp4", int(r["frame"]))
        if image is None:
            continue
        name = f"{n:02d}_{r['video']}_{r['case'][-4:]}_f{r['frame']}.jpg"
        cv2.imwrite(str(OUT / name), sheet(image, box, golds[r["video"]], int(r["frame"])), [cv2.IMWRITE_JPEG_QUALITY, 88])
        index.append(f"| {name} | {r['source']} | {r['case']} | {r['frame']} | {r['maskedLabel']} | {r.get('similarityMax') or r.get('what', '')} | {r['trackClass']} |")
    (OUT / "README.md").write_text(
        "# G4(정답 상자 밖) 노출의 원본 크롭\n\n판정 근거가 아니다(계획 §1 0a). 왼쪽: 노출 상자 주변, 오른쪽: 빨강 = 노출 상자, 초록 = 가장 가까운 정답 프레임의 정답 상자.\n\n"
        "| 파일 | 출처 | 케이스 | 프레임 | 가린 대상 | 유사도 | 트랙 분류 |\n|---|---|---|---:|---|---|---|\n" + "\n".join(index) + "\n",
        encoding="utf-8",
    )
    print(len(index), "장")


if __name__ == "__main__":
    main()
