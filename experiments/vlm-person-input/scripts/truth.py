"""Truth material of the person-VLM input experiment (design §4.5, §4.6). Built before any arm is run.

    truth.py population            groups sent to the person VLM, per selection video: sizes, crops, other boxes
                                   in the crops, overlap with the gold persons (read only), mixed groups
    truth.py views                 one sheet per group from ORIGINAL pixels, the target outlined in green
                                   (red is what the arms use): the context frame and a wider area around each crop
    truth.py draft                 clue drafts (appearance / context) from a judge model looking at the sheet;
                                   paid, a few cents. I check every draft against the sheet and write truth.json

Groups are read from the base observations in DATA/bases.json. The three stored R02 runs share tracks and
persons byte for byte (checked 2026-12-08), so one truth set covers them. S02 · S05 are refused here unless
`--confirmation` (stage 3): their bases come from DATA/stage3/bases.json and everything is written under
DATA/stage3/ (population.json, truth/), so the selection truth stays as it was.
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
import time
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from common import CONFIRMATION, DATA, DEMO, ROOT, StoredCase, dump, read  # noqa: E402

from privframe.core.infra.settings import CoreSettings, secret  # noqa: E402
from privframe.core.video.io import read_frame  # noqa: E402
from privframe.service import goldset  # noqa: E402

TRUTH = DATA / "stage0" / "truth"
C_TRUTH = DATA / "stage3" / "truth"  # confirmation videos (stage3/README.md §2)
GREEN = (0, 200, 0)
GOLD_SETS = {"R": ROOT / "evalsets" / "privframe-rag-v1", "S": ROOT / "evalsets" / "privframe-v0"}


def bases(confirmation: bool = False) -> dict[str, str]:
    """video → base case id: the selection videos, or with `confirmation` only S02 · S05 (stage 3)."""
    if confirmation:
        out = {video: row["case"] for video, row in read(DATA / "stage3" / "bases.json").items() if row.get("case")}
        assert set(out) <= set(CONFIRMATION), out
        return out
    out = {video: row["case"] for video, row in read(DATA / "bases.json").items() if row.get("case")}
    assert not set(out) & set(CONFIRMATION), "S02 · S05 are confirmation videos (design §4.5)"
    return out


def _iou(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    return inter / max(1e-9, aw * ah + bw * bh - inter)


def _inside(box, region) -> float:
    """Share of `box` inside `region`."""
    bx, by, bw, bh = box
    rx, ry, rw, rh = region
    ix = max(0.0, min(bx + bw, rx + rw) - max(bx, rx))
    iy = max(0.0, min(by + bh, ry + rh) - max(by, ry))
    return ix * iy / max(1e-9, bw * bh)


def population(confirmation: bool = False) -> list[dict[str, Any]]:
    rows = []
    for video, case_id in bases(confirmation).items():
        case = StoredCase(case_id)
        gold = goldset.load(GOLD_SETS[video[0]] / video)
        gold_boxes = [b for b in gold.boxes if b.scope in {"face", "full_body"} and b.visible]
        by_frame: dict[int, list] = {}
        for b in gold_boxes:
            by_frame.setdefault(b.frame, []).append(b)
        points_by_frame: dict[int, list] = {}
        for t in case.tracks:
            if t.kind in {"face", "person"}:
                for p in t.points:
                    points_by_frame.setdefault(p.f, []).append((t.id, t.kind, p.box))
        for pid in case.described():
            person = case.persons[pid]
            own = set(person.body_tracks) | set(person.face_tracks)
            main = set(person.body_tracks) or set(person.face_tracks)
            points = [p for t in case.tracks if t.id in main for p in t.points]
            matches: Counter = Counter()
            for t in case.tracks:
                if t.id not in own:
                    continue
                for p in t.points:
                    for b in by_frame.get(p.f, []):
                        same_scope = (t.kind == "face") == (b.scope == "face")
                        if same_scope and _iou(p.box, b.rect) >= 0.3:
                            matches[b.target] += 1
            plan = case.plan(pid)
            crops = []
            for r in plan:
                if r["role"] != "crop":
                    continue
                others = {tid for tid, kind, box in points_by_frame.get(r["frame_index"], [])
                          if tid not in own and _inside(box, r["crop_box"]) >= 0.5}
                crops.append({"size": r["crop_box"][2:], "other_boxes": len(others)})
            gold_targets = [t for t, n in matches.most_common() if n >= 2]
            rows.append({
                "video": video, "case": case_id, "person": pid, "demo": video in DEMO,
                "body_tracks": list(person.body_tracks), "face_tracks": list(person.face_tracks),
                "face_only": not person.body_tracks,
                "target_long_side_median": round(float(np.median([max(p.box[2], p.box[3]) for p in points])), 1) if points else None,
                "crops": crops, "small_crop": any(max(c["size"]) < 768 for c in crops),
                "capped_crop": any(max(c["size"]) > 768 for c in crops),
                "other_boxes_in_crops": sum(c["other_boxes"] > 0 for c in crops),
                "gold_matches": dict(matches), "gold_target": gold_targets[0] if gold_targets else None,
                "gold_mixed": len(gold_targets) > 1,
            })
    return rows


# ---------- truth views ----------


def _rect(image: np.ndarray, box, scale: float, thickness: int) -> None:
    x, y, w, h = box
    cv2.rectangle(image, (round(x * scale) - thickness, round(y * scale) - thickness),
                  (round((x + w) * scale) + thickness, round((y + h) * scale) + thickness), GREEN, thickness)


def sheet(case: StoredCase, pid: str) -> np.ndarray:
    """Top: the context frame (original, 1280 wide) with the target outlined. Bottom: around each crop, an area
    three times as wide and twice as high (original pixels, 360 high), target outlined."""
    plan = case.plan(pid)
    boxed = next(r for r in plan if r["role"] == "boxed")
    frame = read_frame(case.asset, boxed["frame_index"], "original")
    H, W = frame.shape[:2]
    s = 1280 / W
    top = cv2.resize(frame, (1280, round(H * s)), interpolation=cv2.INTER_AREA)
    _rect(top, boxed["box"], s, 3)
    tiles = []
    for r in plan:
        if r["role"] != "crop":
            continue
        image = read_frame(case.asset, r["frame_index"], "original")
        cx, cy, cw, ch = r["crop_box"]
        x0, x1 = max(0, round(cx - cw)), min(W, round(cx + 2 * cw))
        y0, y1 = max(0, round(cy - ch / 2)), min(H, round(cy + 1.5 * ch))
        area = image[y0:y1, x0:x1].copy()
        k = 360 / area.shape[0]
        area = cv2.resize(area, (max(1, round(area.shape[1] * k)), 360), interpolation=cv2.INTER_CUBIC if k > 1 else cv2.INTER_AREA)
        bx, by, bw, bh = r["box"]
        _rect(area, (bx - x0, by - y0, bw, bh), k, 2)
        tiles.append(area)
    if tiles:
        row = np.concatenate([np.pad(t, ((0, 0), (0, 8), (0, 0)), constant_values=255) for t in tiles], axis=1)
        if row.shape[1] > 1280:
            row = cv2.resize(row, (1280, round(row.shape[0] * 1280 / row.shape[1])), interpolation=cv2.INTER_AREA)
        row = np.pad(row, ((8, 0), (0, max(0, 1280 - row.shape[1])), (0, 0)), constant_values=255)
        top = np.concatenate([top, row], axis=0)
    return top


def views(confirmation: bool = False) -> list[Path]:
    out = []
    for video, case_id in bases(confirmation).items():
        case = StoredCase(case_id)
        folder = (C_TRUTH if confirmation else TRUTH) / "sheets" / video
        folder.mkdir(parents=True, exist_ok=True)
        for pid in case.described():
            path = folder / f"{pid}.jpg"
            cv2.imwrite(str(path), sheet(case, pid), [cv2.IMWRITE_JPEG_QUALITY, 90])
            out.append(path)
    return out


# ---------- clue drafts ----------

DRAFT_MODEL, DRAFT_IN, DRAFT_OUT = "gpt-5.4-mini", 0.75, 4.5  # USD / 1M tokens (configs/pipeline/catalog.yaml)

DRAFT_PROMPT = """이 이미지는 한 영상에서 같은 인물로 묶인 대상을 보여 준다. 위쪽은 영상의 한 프레임 전체이고, 아래쪽은 다른 시점에 그 인물 주변을 넓게 자른 것이다. 초록 상자가 대상이다.

대상만 보고, 이미지에서 실제로 확인되는 것만 적어라. 추측은 적지 않는다.

1. depiction: 대상이 실제 사람(present)인지, 포스터·사진·간판 등 인쇄물 속 인물(printed)인지, 화면 속 인물(screen)인지, 판단할 수 없는지(unclear).
2. who: 대상을 다른 사람과 구별할 수 있게 한 문장으로.
3. appearance: 외형 단서. 머리, 옷, 소지품, 표식, 몸에 보이는 글자. 단서 하나에 한 항목, 짧게. 대상에게서 보이는 것만.
4. context: 맥락 단서. 하는 행동, 역할(점원·손님 등 보이는 근거가 있을 때만), 주변 사람·사물과의 관계, 있는 자리. 단서 하나에 한 항목, 짧게.
5. other_people: 대상 가까이에 있어 혼동될 수 있는 다른 사람(인쇄물 속 인물 포함)을 각각 한 문장으로.

JSON 하나로 답한다: {"depiction": "...", "who": "...", "appearance": ["..."], "context": ["..."], "other_people": ["..."]}"""


def _ask_openai(prompt: str, image_paths: list[Path], spent: dict[str, int]) -> dict[str, Any]:
    key = secret(CoreSettings().openai_api_key)
    content: list[dict[str, Any]] = [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(p.read_bytes()).decode()}}
                                     for p in image_paths]
    content.append({"type": "text", "text": prompt})
    body = {"model": DRAFT_MODEL, "messages": [{"role": "user", "content": content}], "response_format": {"type": "json_object"},
            "max_completion_tokens": 4000}
    request = urllib.request.Request("https://api.openai.com/v1/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    last: Exception | None = None
    for _ in range(3):
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                reply = json.loads(response.read())
            break
        except Exception as error:  # noqa: BLE001 — retried, then reported without the key
            last = error
            time.sleep(2)
    else:
        raise RuntimeError(f"OpenAI 호출 실패: {type(last).__name__}")
    usage = reply.get("usage") or {}
    spent["in"] += int(usage.get("prompt_tokens") or 0)
    spent["out"] += int(usage.get("completion_tokens") or 0)
    return json.loads(reply["choices"][0]["message"]["content"] or "{}")


def draft(cap_usd: float, confirmation: bool = False) -> dict[str, Any]:
    from run import log_spend, spent as ledger  # the stage-0 spend ledger

    folder = C_TRUTH if confirmation else TRUTH
    path = folder / "clues.draft.json"
    drafts = read(path) if path.exists() else {}
    for video in bases(confirmation):
        for sheet_path in sorted((folder / "sheets" / video).glob("*.jpg")):
            key = f"{video}/{sheet_path.stem}"
            if key in drafts:
                continue
            if ledger() >= cap_usd:
                raise SystemExit(f"spend ledger at ${ledger():.4f} ≥ cap ${cap_usd}")
            spent = {"in": 0, "out": 0}
            drafts[key] = _ask_openai(DRAFT_PROMPT, [sheet_path], spent)
            usd = spent["in"] * DRAFT_IN / 1e6 + spent["out"] * DRAFT_OUT / 1e6
            log_spend(kind="clue-draft", model=DRAFT_MODEL, item=key, tokens_in=spent["in"], tokens_out=spent["out"], usd=usd)
            path.write_text(dump(drafts), encoding="utf-8")
    return drafts


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("population", "views"):
        sub.add_parser(name).add_argument("--confirmation", action="store_true")
    d = sub.add_parser("draft")
    d.add_argument("--cap", type=float, default=3.0)
    d.add_argument("--confirmation", action="store_true")
    args = parser.parse_args()
    (C_TRUTH if args.confirmation else TRUTH).mkdir(parents=True, exist_ok=True)
    if args.cmd == "population":
        rows = population(args.confirmation)
        (DATA / ("stage3" if args.confirmation else "stage0") / "population.json").write_text(dump(rows), encoding="utf-8")
        for r in rows:
            print(r["video"], r["person"], "face-only" if r["face_only"] else "body", r["target_long_side_median"],
                  [tuple(c["size"]) for c in r["crops"]], "others", r["other_boxes_in_crops"], "gold", r["gold_target"],
                  "MIXED" if r["gold_mixed"] else "", r["gold_matches"])
    elif args.cmd == "views":
        print(len(views(args.confirmation)), "sheets")
    else:
        drafts = draft(args.cap, args.confirmation)
        print(len(drafts), "drafts")


if __name__ == "__main__":
    main()
