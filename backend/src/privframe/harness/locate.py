"""Boxes drawn by a vision model where the local detectors found nothing (docs/design/23 §11.10). Paid.

Two looks: the whole frame to find the thing, then an enlarged crop around that guess to draw it tightly. The
coordinates are mapped back to the original frame. `--test` measures how well this draws: it asks for boxes the
answers already have and reports the overlap (IoU) with them.

    uv run --no-sync --group models python -m privframe.harness.locate --test 30
    uv run --no-sync --group models python -m privframe.harness.locate --fill S01 S02 S04 S05
"""
from __future__ import annotations

import argparse
import base64
import json
import random
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import cv2
import numpy as np
import yaml

from privframe.core.infra.llm import anthropic_key
from privframe.core.infra.settings import ROOT, CoreSettings
from privframe.harness.annotate import LONG_EDGE, MODEL, PLAN, SET, iou, set_of, usd
from privframe.harness.prompts import LOCATE_ASK as ASK
from privframe.harness.prompts import LOCATE_TIGHT as TIGHT  # §5.5
from privframe.service import goldset
from privframe.service.partcheck import frames as read_frames

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["found", "x0", "y0", "x1", "y1", "reason"],
    "properties": {"found": {"type": "boolean"}, "x0": {"type": "integer"}, "y0": {"type": "integer"}, "x1": {"type": "integer"}, "y1": {"type": "integer"}, "reason": {"type": "string"}},
}
SCOPE = {"face": "face", "plate": "object", "person": "full_body"}


def _jpeg(image: np.ndarray) -> str:
    return base64.b64encode(cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes()).decode()


def _ask(client: Any, image: np.ndarray, what: str, kind: str, spent: dict[str, int], lock: threading.Lock) -> dict[str, Any]:
    h, w = image.shape[:2]
    response = client.messages.create(
        model=MODEL, max_tokens=4000,
        messages=[{"role": "user", "content": [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": _jpeg(image)}}, {"type": "text", "text": ASK.format(what=what, w=w, h=h, tight=TIGHT[kind])}]}],
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
    )  # fmt: skip
    with lock:
        spent["in"] += response.usage.input_tokens or 0
        spent["out"] += response.usage.output_tokens or 0
    return json.loads(next((b.text for b in response.content if b.type == "text"), "{}"))


def locate(client: Any, frame: np.ndarray, what: str, kind: str, spent: dict[str, int], lock: threading.Lock) -> tuple[list[float] | None, str]:
    """(box in original pixels or None, reason)."""
    height, width = frame.shape[:2]
    scale = min(1.0, LONG_EDGE / max(width, height))
    small = cv2.resize(frame, (round(width * scale), round(height * scale)), interpolation=cv2.INTER_AREA) if scale < 1 else frame
    first = _ask(client, small, what, kind, spent, lock)
    if not first.get("found"):
        return None, first.get("reason", "")
    x0, y0, x1, y1 = (first[k] / scale for k in ("x0", "y0", "x1", "y1"))
    bw, bh = max(8.0, x1 - x0), max(8.0, y1 - y0)
    margin = max(bw, bh) * 1.5 + 40
    cx0, cy0 = int(max(0, x0 - margin)), int(max(0, y0 - margin))
    cx1, cy1 = int(min(width, x1 + margin)), int(min(height, y1 + margin))
    crop = frame[cy0:cy1, cx0:cx1]
    zoom = min(6.0, 800 / max(crop.shape[:2]))
    big = cv2.resize(crop, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_CUBIC)
    second = _ask(client, big, what, kind, spent, lock)
    if not second.get("found"):
        return [round(v, 1) for v in (x0, y0, bw, bh)], "확대 그림에서 못 찾아 첫 좌표: " + first.get("reason", "")
    bx0, by0, bx1, by1 = (cx0 + second["x0"] / zoom, cy0 + second["y0"] / zoom, cx0 + second["x1"] / zoom, cy0 + second["y1"] / zoom)
    return [round(bx0, 1), round(by0, 1), round(bx1 - bx0, 1), round(by1 - by0, 1)], second.get("reason", "")


def describe(gold: goldset.Gold, target: str, kind: str) -> str:
    for p in gold.card.get("persons") or []:
        if p["id"] == target:
            return f"{'사람의 몸 전체' if kind == 'person' else '사람의 얼굴'} — {p.get('name', '')}: {p.get('desc', '')}"
    for o in gold.card.get("objects") or []:
        if o["id"] == target:
            return f"차량 번호판 — {o.get('name', '')}, 번호 {o.get('plate', '?')}"
    return "얼굴" if kind == "face" else "번호판"


def test(count: int, workers: int) -> int:
    """Ask for boxes the answers already have; report the overlap with them."""
    import anthropic

    settings = CoreSettings()
    set_dir = ROOT / "evalsets" / SET
    index = {i["id"]: i for i in yaml.safe_load((set_dir / "dataset.yaml").read_text(encoding="utf-8"))["items"]}
    rng = random.Random(7)
    picks: list[tuple[str, goldset.Gold, goldset.GoldBox, str]] = []
    for item, kind, scope in (("S02", "face", "face"), ("S01", "face", "face"), ("S05", "plate", "object"), ("S04", "plate", "object")):
        gold = goldset.load(set_dir / item, goldset.load_rules(set_dir))
        pool = [b for b in gold.boxes if b.scope == scope and b.visible and b.target not in gold.group_ids and (scope == "face" or b.target.startswith(("V", "K", "B")))]
        picks += [(item, gold, b, kind) for b in rng.sample(pool, min(count // 4, len(pool)))]
    client = anthropic.Anthropic(api_key=anthropic_key(settings), timeout=180.0, max_retries=4)
    spent, lock, results = {"in": 0, "out": 0}, threading.Lock(), []

    def one(item: str, gold: goldset.Gold, box: goldset.GoldBox, kind: str, image: np.ndarray) -> None:
        found, reason = locate(client, image, describe(gold, box.target, kind), kind, spent, lock)
        overlap = iou(tuple(found), box.rect) if found else 0.0
        with lock:
            results.append({"item": item, "target": box.target, "frame": box.frame, "kind": kind, "size": [box.w, box.h], "answer": list(box.rect), "model": found, "iou": round(overlap, 3), "reason": reason[:100]})

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = []
        for item in ("S01", "S02", "S04", "S05"):
            mine = [p for p in picks if p[0] == item]
            video = settings.data_dir / "datasets" / SET / "videos" / index[item]["video"]["file"]
            for frame, image in read_frames(video, {p[2].frame for p in mine}):
                for p in mine:
                    if p[2].frame == frame:
                        futures.append(executor.submit(one, *p, image))
        for f in futures:
            f.result()
    out = settings.data_dir / "evalruns" / SET / "locate-test.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    for kind in ("face", "plate"):
        rows = [r for r in results if r["kind"] == kind]
        ious = sorted(r["iou"] for r in rows)
        if rows:
            print(f"{kind}: {len(rows)}개 · IoU 중앙값 {ious[len(ious) // 2]:.2f} · 0.5 이상 {sum(i >= 0.5 for i in ious)} · 0.3 이상 {sum(i >= 0.3 for i in ious)} · 못 찾음 {sum(1 for r in rows if not r['model'])}")
    print(f"비용 ${usd(spent):.2f} · 결과 {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--test", type=int, default=0, help="정답에 이미 있는 박스 몇 개로 정확도를 잰다")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--fill", nargs="+", help="검수에서 '박스가 없다'고 한 곳을 그려 정답에 넣을 항목들")
    args = parser.parse_args(argv)
    if args.test:
        return test(args.test, args.workers)
    if args.fill:
        return fill(args.fill, args.workers)
    parser.print_help()
    return 2


FILL_SOURCE = "opus-locate-2026-11-19"


def fill(items: list[str], workers: int) -> int:
    """Draw the boxes the review said nobody drew (`missing` with a card target) and the answer boxes it could not
    move (`kept_unsure`), and add them to gold_visual.csv. A thing the model cannot find on the zoomed look is
    left out and reported."""
    import csv
    import io

    import anthropic

    settings = CoreSettings()
    client = anthropic.Anthropic(api_key=anthropic_key(settings), timeout=180.0, max_retries=4)
    spent, lock = {"in": 0, "out": 0}, threading.Lock()
    for item in items:
        set_name = set_of(item) if item in PLAN else SET
        set_dir = ROOT / "evalsets" / set_name
        index = {i["id"]: i for i in yaml.safe_load((set_dir / "dataset.yaml").read_text(encoding="utf-8"))["items"]}
        gold = goldset.load(set_dir / item, goldset.load_rules(set_dir))
        known = gold.person_ids | {str(o["id"]) for o in gold.card.get("objects") or [] if o.get("personal_info") != "not_judged"}  # a place nobody judges is not drawn
        report = json.loads((settings.data_dir / "evalruns" / set_name / item / "annotate" / "merge-report.json").read_text(encoding="utf-8"))
        asks = [(m["frame"], m["target"], m["what"], m.get("where", "")) for m in report["missing"] if m["target"] in known]
        asks += [(k["frame"], k["target"], "face" if k["target"] in gold.person_ids else "plate", "") for k in report["kept_unsure"]]
        asks += [(g["frame"], g["target"], "person", "") for g in report.get("body_gaps") or []]
        asks += [(m["frame"], m["target"], m["what"], "") for m in report.get("misfit") or []]  # the detector's box was off: drawn instead
        asks = sorted({(frame, target, kind): (frame, target, kind, where) for frame, target, kind, where in asks}.values())  # a person the detector drew no whole-body box for
        path = set_dir / item / "gold_visual.csv"
        raw = path.read_bytes()
        bom, text = raw.startswith(b"\xef\xbb\xbf"), raw.decode("utf-8-sig")
        newline = "\r\n" if "\r\n" in text else "\n"
        rows = list(csv.reader(io.StringIO(text)))
        head, body = rows[0], [r for r in rows[1:] if r]
        col = {name: i for i, name in enumerate(head)}
        fps = float(index[item]["video"]["fps"])
        results: list[dict[str, Any]] = []

        def one(frame: int, target: str, kind: str, where: str, image: np.ndarray) -> None:
            what = describe(gold, target, kind) + (f". 위치: {where}" if where else "")
            box, reason = locate(client, image, what, kind, spent, lock)
            with lock:
                results.append({"frame": frame, "target": target, "kind": kind, "box": box, "reason": reason[:120]})

        video = settings.data_dir / "datasets" / set_name / "videos" / index[item]["video"]["file"]
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [executor.submit(one, *a, image) for frame, image in read_frames(video, {a[0] for a in asks}) for a in asks if a[0] == frame]
            for f in futures:
                f.result()
        added = 0
        for r in sorted(results, key=lambda r: r["frame"]):
            if not r["box"]:
                continue
            scope = SCOPE[r["kind"]]
            same = next((row for row in body if int(row[col["frame"]]) == r["frame"] and row[col["target"]] == r["target"] and row[col["scope"]] == scope), None)
            values = {"x": str(round(r["box"][0])), "y": str(round(r["box"][1])), "w": str(round(r["box"][2])), "h": str(round(r["box"][3]))}
            if same is not None:  # an answer box that sat in the wrong place: moved onto the drawn one
                for name, value in values.items():
                    same[col[name]] = value
                same[col["visible"]] = "1"
                same[col["source"]] = f"{same[col['source']]}|{FILL_SOURCE}:moved"
                continue
            new = [""] * len(head)
            for name, value in {**values, "frame": str(r["frame"]), "time_sec": f"{r['frame'] / fps:.3f}", "target": r["target"], "scope": scope, "visible": "1", "source": FILL_SOURCE, "note": r["reason"]}.items():
                if name in col:
                    new[col[name]] = value
            body.append(new)
            added += 1
        body.sort(key=lambda row: int(row[col["frame"]]))
        out = io.StringIO()
        writer = csv.writer(out, lineterminator=newline)
        writer.writerow(head)
        writer.writerows(body)
        path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + out.getvalue().encode("utf-8"))
        (settings.data_dir / "evalruns" / set_name / item / "annotate" / "fill-report.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps({"item": item, "asked": len(asks), "drawn": sum(1 for r in results if r["box"]), "added": added, "notFound": [(r["frame"], r["target"]) for r in results if not r["box"]]}, ensure_ascii=False), flush=True)
    print(f"비용 ${usd(spent):.2f}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
