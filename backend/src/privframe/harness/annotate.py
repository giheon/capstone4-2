"""Answer boxes checked and filled in by a strong vision model (docs/design/23 §11.10). Paid: frames of the
evaluation videos go to the Anthropic API.

Local detectors draw the boxes (YuNet for faces, the plate detector of the profile for plates); the model sees
the frame with the numbered boxes and the existing answer boxes, plus enlarged crops of each, and says for every
box what it is (a face, a face turned away, a plate, something else), whose it is (an id of the item's card) and
whether it can be read. It also lists faces and plates nobody drew. Coordinates always come from a detector or
from the answers, never from the model: a vision model's own coordinates are rough.

    uv run --no-sync --group models python -m privframe.harness.annotate S04 --limit 10
    uv run --no-sync --group models python -m privframe.harness.annotate S04 S05 S01 S02

Each frame's verdict is appended to data/evalruns/<set>/<item>/annotate/frames.jsonl with its token use; a frame
already there is not asked again. `--merge` folds the verdicts into the answers by fixed rules (see `merge`).

    uv run --no-sync python -m privframe.harness.annotate S04 --merge
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import cv2
import numpy as np
import yaml

from privframe.core.infra.llm import anthropic_key
from privframe.core.infra.settings import ROOT, CoreSettings
from privframe.harness.evalset import _profile
from privframe.harness.prompts import ANNOTATE_INSTRUCTIONS as INSTRUCTIONS  # §5.5
from privframe.service import goldset
from privframe.service.partcheck import frames as read_frames

SET = "privframe-v0"
MODEL, PRICE_IN, PRICE_OUT = "claude-opus-5-5", 4.0, 20.0  # USD per 1M tokens (configs/pipeline/catalog.yaml)
LONG_EDGE = 1568
DETECT_EDGE = 1920  # a frame larger than this is scaled down before the detectors see it (a 4K face is too large for the face detector)
PLATE_MIN_ASPECT = 1.2
FACE_FLOOR, PLATE_FLOOR, BODY_FLOOR = 0.5, 0.25, 0.5  # low on purpose: the model throws out what is not a face or a plate
KIND_KO = {"face": "얼굴", "plate": "번호판", "person": "사람(몸)"}

# which frames each item needs (design 23 §11.10): every answer frame, and a 0.2-second grid where the boxes are thin
PLAN: dict[str, dict[str, Any]] = {
    "S01": {"every": 30, "dense": [(66.0, 80.0)], "plates": False},
    "S02": {"every": 30, "dense": [(0.0, 33.0)], "plates": False},
    "S04": {"every": 6, "dense": [], "plates": True},
    "S05": {"every": 6, "dense": [], "plates": True},
    # the RAG set (design 24): no answer boxes yet, so every 0.2 seconds; whole-person boxes too, for the people who
    # are covered as a whole and for comparing person detectors
    "R01": {"set": "privframe-rag-v1", "every": 6, "dense": [], "plates": False, "bodies": True},
    "R02": {"set": "privframe-rag-v1", "every": 12, "dense": [], "plates": False, "bodies": True},
    "R03": {"set": "privframe-rag-v1", "every": 6, "dense": [], "plates": False, "bodies": True},
    "R04": {"set": "privframe-rag-v1", "every": 12, "dense": [], "plates": True},
}


def set_of(item: str) -> str:
    return str(PLAN[item].get("set", SET))

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["boxes", "missing"],
    "properties": {
        "boxes": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["n", "what", "target", "readable", "fits", "reason"],
                "properties": {
                    "n": {"type": "integer"},
                    "what": {"type": "string", "enum": ["face", "face_turned_away", "plate", "person", "other"]},
                    "target": {"type": "string"},
                    "readable": {"type": "boolean"},
                    "fits": {"type": "boolean"},
                    "reason": {"type": "string"},
                },
            },
        },
        "missing": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["what", "target", "where"],
                "properties": {"what": {"type": "string", "enum": ["face", "plate"]}, "target": {"type": "string"}, "where": {"type": "string"}},
            },
        },
    },
}


def card_targets(gold: goldset.Gold) -> str:
    lines = []
    for p in gold.card.get("persons") or []:
        lines.append(f"- {p['id']} (사람{', 여러 명' if p.get('group') else ''}): {p.get('name', '')}. {p.get('desc', '')} 등장 {p.get('appear_sec')}초")
    for o in gold.card.get("objects") or []:
        if o.get("personal_info") == "not_judged":
            lines.append(f"- {o['id']} (채점 제외 영역): {o.get('name') or ''}. {o.get('desc', '')}")
            continue
        if o.get("type") in ("region", "overlay", "screen", "name_tag"):
            continue
        lines.append(f"- {o['id']} ({o.get('type')}): {o.get('name') or o.get('desc', '')}. 번호판 {o.get('plate', '?')}. 등장 {o.get('appear_sec')}초")
    return "\n".join(lines)


def wanted_frames(item: str, frame_count: int, fps: float) -> list[int]:
    plan = PLAN[item]
    out = set(range(0, frame_count, plan["every"]))
    for start, end in plan["dense"]:
        out |= set(range(int(round(start * fps)), min(frame_count, int(round(end * fps)) + 1), 6))
    return sorted(out)


def iou(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix, iy = max(0.0, min(ax + aw, bx + bw) - max(ax, bx)), max(0.0, min(ay + ah, by + bh) - max(ay, by))
    union = aw * ah + bw * bh - ix * iy
    return ix * iy / union if union else 0.0


def proposals(image: np.ndarray, faces: Any, plates: Any, gold_here: list[goldset.GoldBox], bodies: Any = None) -> list[dict[str, Any]]:
    """The boxes to ask about: the answer boxes on this frame, then the detections that are not already one."""
    height, width = image.shape[:2]
    # a scene region (a box over most of the picture) is not a face or a plate: not asked about
    boxes = [{"n": 0, "src": "gold", "target": b.target, "scope": b.scope, "box": [b.x, b.y, b.w, b.h]} for b in gold_here if b.scope in ("face", "object") and b.visible and b.w * b.h < 0.25 * width * height]
    shrink = min(1.0, DETECT_EDGE / max(width, height))
    seen = cv2.resize(image, (round(width * shrink), round(height * shrink)), interpolation=cv2.INTER_AREA) if shrink < 1 else image

    def original(box: Any) -> tuple[float, ...]:
        return tuple(float(v) / shrink for v in box)

    found = [("face", original(box), s) for box, s in faces.detect(seen, FACE_FLOOR)]
    if plates is not None:
        found += [("plate", original(box), s) for box, s in plates.detect(seen, PLATE_FLOOR) if box[2] >= PLATE_MIN_ASPECT * box[3]]
    if bodies is not None:
        found += [("person", original(box), s) for box, s in bodies.detect(seen, BODY_FLOOR)]
    for kind, box, score in found:
        if kind != "person" and any(iou(box, tuple(g["box"])) > 0.3 for g in boxes):
            continue
        boxes.append({"n": 0, "src": "detector", "kind": kind, "score": round(float(score), 3), "box": [round(v, 1) for v in box]})
    for n, b in enumerate(boxes, start=1):
        b["n"] = n
    return boxes


def pictures(image: np.ndarray, boxes: list[dict[str, Any]]) -> tuple[bytes, bytes | None]:
    height, width = image.shape[:2]
    scale = min(1.0, LONG_EDGE / max(width, height))
    full = cv2.resize(image, (round(width * scale), round(height * scale)), interpolation=cv2.INTER_AREA) if scale < 1 else image.copy()
    tiles = []
    for b in boxes:
        x, y, w, h = b["box"]
        color = (0, 200, 0) if b["src"] == "gold" else (0, 0, 255)
        p0, p1 = (round(x * scale), round(y * scale)), (round((x + w) * scale), round((y + h) * scale))
        cv2.rectangle(full, p0, p1, color, 2)
        tag = f"{b['n']}" + (f" {b['target']}" if b["src"] == "gold" else "")
        cv2.putText(full, tag, (p0[0], max(12, p0[1] - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 2)
        margin = max(w, h) * 1.2 + 16
        x0, y0, x1, y1 = int(max(0, x - margin)), int(max(0, y - margin)), int(min(width, x + w + margin)), int(min(height, y + h + margin))
        crop = image[y0:y1, x0:x1].copy()
        cv2.rectangle(crop, (int(x - x0), int(y - y0)), (int(x - x0 + w), int(y - y0 + h)), color, 1)
        crop = cv2.resize(crop, (round(crop.shape[1] * 160 / crop.shape[0]), 160), interpolation=cv2.INTER_CUBIC)
        crop = crop[:, :400]
        cv2.putText(crop, tag, (4, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
        tiles.append(crop)
    sheet = None
    if tiles:
        rows, row, used = [], [], 0
        for t in tiles:
            if used + t.shape[1] > LONG_EDGE and row:
                rows.append(row)
                row, used = [], 0
            row.append(t)
            used += t.shape[1] + 4
        rows.append(row)
        lines = [np.hstack([np.pad(t, ((0, 0), (0, 4), (0, 0))) for t in r]) for r in rows]
        wide = max(r.shape[1] for r in lines)
        canvas = np.vstack([np.pad(r, ((0, 4), (0, wide - r.shape[1]), (0, 0))) for r in lines])
        sheet = cv2.imencode(".jpg", canvas[:LONG_EDGE], [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()
    return cv2.imencode(".jpg", full, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes(), sheet


def ask(client: Any, frame: int, sec: float, boxes: list[dict[str, Any]], full: bytes, sheet: bytes | None, targets: str) -> tuple[dict[str, Any], dict[str, int]]:
    listing = "\n".join(f"#{b['n']}: " + (f"기존 정답 상자, 대상 {b['target']} ({'얼굴' if b['scope'] == 'face' else '물체'})" if b["src"] == "gold" else f"검출기 ({KIND_KO[b['kind']]}, 점수 {b['score']})") for b in boxes) or "(상자 없음)"
    content: list[dict[str, Any]] = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(full).decode()}}]
    if sheet:
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(sheet).decode()}})
    content.append({"type": "text", "text": f"{INSTRUCTIONS}\n\n[대상 목록]\n{targets}\n\n[이 프레임] {frame}번, {sec:.1f}초\n[상자]\n{listing}"})
    response = client.messages.create(
        model=MODEL, max_tokens=8000, messages=[{"role": "user", "content": content}],
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
    )  # fmt: skip
    text = next((block.text for block in response.content if block.type == "text"), "{}")
    usage = {"in": response.usage.input_tokens or 0, "out": response.usage.output_tokens or 0}
    return json.loads(text), usage


def run(item: str, limit: int | None, workers: int) -> dict[str, Any]:
    import anthropic

    settings = CoreSettings()
    set_dir = ROOT / "evalsets" / set_of(item)
    gold = goldset.load(set_dir / item, goldset.load_rules(set_dir))
    index = yaml.safe_load((set_dir / "dataset.yaml").read_text(encoding="utf-8"))
    meta = next(i for i in index["items"] if i["id"] == item)["video"]
    video = settings.data_dir / "datasets" / set_of(item) / "videos" / meta["file"]
    out_dir = settings.data_dir / "evalruns" / set_of(item) / item / "annotate"
    out_dir.mkdir(parents=True, exist_ok=True)
    record = out_dir / "frames.jsonl"
    done = {json.loads(line)["frame"] for line in record.read_text(encoding="utf-8").splitlines()} if record.exists() else set()
    todo = [f for f in wanted_frames(item, int(meta["frames"]), float(meta["fps"])) if f not in done][: limit or None]
    from privframe.core.video.perception.models import face_detector, person_detector, plate_detector

    profile = _profile(settings, None, swaps=["perception.plate_detector=yolo11x-plate-ft"])
    faces, plates = face_detector(profile), (plate_detector(profile) if PLAN[item]["plates"] else None)
    bodies = person_detector(profile) if PLAN[item].get("bodies") else None
    client = anthropic.Anthropic(api_key=anthropic_key(settings), timeout=180.0, max_retries=4)
    targets, by_frame = card_targets(gold), {}
    for b in gold.boxes:
        by_frame.setdefault(b.frame, []).append(b)
    lock, spent = threading.Lock(), {"in": 0, "out": 0, "frames": 0, "failed": 0}

    slots = threading.BoundedSemaphore(workers * 2)  # frames waiting for the model; the detectors stay ahead by this much

    def one(frame: int, boxes: list[dict[str, Any]], full: bytes, sheet: bytes | None) -> None:
        try:
            verdict, usage = ask(client, frame, frame / float(meta["fps"]), boxes, full, sheet, targets)
        except Exception as error:  # noqa: BLE001 — recorded and retried on the next run
            with lock:
                spent["failed"] += 1
            print(f"  {item} {frame}: 실패 {error}", flush=True)
            return
        with lock:
            spent["in"] += usage["in"]
            spent["out"] += usage["out"]
            spent["frames"] += 1
            with record.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"frame": frame, "sec": round(frame / float(meta["fps"]), 3), "boxes": boxes, "verdict": verdict, "usage": usage}, ensure_ascii=False) + "\n")
            if spent["frames"] % 20 == 0:
                print(f"  {item}: {spent['frames']}/{len(todo)} 프레임 · ${usd(spent):.2f}", flush=True)

    def guarded(*args: Any) -> None:
        try:
            one(*args)
        finally:
            slots.release()

    futures = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        # the detectors run here, one frame at a time (they are not shared across threads); only the model call is parallel
        for frame, image in read_frames(video, set(todo)):
            boxes = proposals(image, faces, plates, by_frame.get(frame, []), bodies)
            full, sheet = pictures(image, boxes)
            slots.acquire()
            futures.append(pool.submit(guarded, frame, boxes, full, sheet))
        for future in futures:
            future.result()
    return {"item": item, "asked": len(todo), **spent, "usd": round(usd(spent), 3)}


def usd(spent: dict[str, int]) -> float:
    return spent["in"] * PRICE_IN / 1e6 + spent["out"] * PRICE_OUT / 1e6


SOURCE = "detector+opus-review-2026-11-19"


def merge(item: str) -> dict[str, Any]:
    """Fold the verdicts into the item's gold_visual.csv. Coordinates come from the detector or the answer box,
    never from the model; the model's verdict says what a box is, whose it is and whether it can be read.

    - a detector box the model calls a face (or a plate) of a card target, where that target has no box of that
      kind on that frame, becomes a new answer box; a plate is visible only when it can be read (a face's size
      is judged by the size rule of scoring.yaml)
    - an answer box the model says is not a face (turned away, something else), or a plate it cannot read,
      becomes visible = 0; one that does not fit is
      moved onto the detector box the model gave the same target and kind on that frame, when there is one
    - a different target, a target outside the card and anything the model says nobody drew are reported only
    """
    import csv
    import io

    settings = CoreSettings()
    set_dir = ROOT / "evalsets" / set_of(item)
    gold = goldset.load(set_dir / item, goldset.load_rules(set_dir))
    people, vehicles = gold.person_ids, {str(o["id"]) for o in gold.card.get("objects") or [] if o.get("type") in ("vehicle", "taxi", "bus", "van", "caravan")}
    unjudged = {str(o["id"]) for o in gold.card.get("objects") or [] if o.get("personal_info") == "not_judged"}  # a poster's printed faces: marked so that nobody is asked to judge them
    records = [json.loads(line) for line in (settings.data_dir / "evalruns" / set_of(item) / item / "annotate" / "frames.jsonl").read_text(encoding="utf-8").splitlines()]
    path = set_dir / item / "gold_visual.csv"
    raw = path.read_bytes()
    bom, text = raw.startswith(b"\xef\xbb\xbf"), raw.decode("utf-8-sig")
    newline = "\r\n" if "\r\n" in text else "\n"
    rows = list(csv.reader(io.StringIO(text)))
    head, body = rows[0], [r for r in rows[1:] if r]
    col = {name: i for i, name in enumerate(head)}

    def row_of(frame: int, target: str, scope: str) -> list[str] | None:
        return next((r for r in body if int(r[col["frame"]]) == frame and r[col["target"]] == target and r[col["scope"]] == scope), None)

    report: dict[str, list[Any]] = {"added": [], "ignored": [], "hidden": [], "moved": [], "other_target": [], "outside_card": [], "missing": [], "kept_unsure": []}
    fps = float(next(i for i in yaml.safe_load((set_dir / "dataset.yaml").read_text(encoding="utf-8"))["items"] if i["id"] == item)["video"]["fps"])
    for rec in sorted(records, key=lambda r: r["frame"]):
        frame, sec = rec["frame"], rec["sec"]
        boxes = {b["n"]: b for b in rec["boxes"]}
        verdicts = {v["n"]: v for v in rec["verdict"].get("boxes") or []}
        detected = {(v["what"], v["target"]): boxes[n] for n, v in verdicts.items() if n in boxes and boxes[n]["src"] == "detector" and v["fits"]}
        for n, v in verdicts.items():
            box = boxes.get(n)
            if not box:
                continue
            note = v["reason"][:120]
            if box["src"] == "gold":
                scope, target = box["scope"], box["target"]
                kind = "face" if scope == "face" else "plate"
                if target not in people | vehicles:
                    continue  # an overlay or a screen: not this review's business
                if v["target"] not in (target, "none", "unknown") and v["what"] == kind:
                    report["other_target"].append({"frame": frame, "answer": target, "model": v["target"], "reason": note})
                    continue
                row = row_of(frame, target, scope)
                if row is None:
                    continue
                # a face is judged by the size rule of scoring.yaml, not by the model's "readable"; a plate that cannot be read is not one to cover
                if v["what"] != kind or (kind == "plate" and not v["readable"]):
                    row[col["visible"]] = "0"
                    row[col["source"]] = f"{row[col['source']]}|{SOURCE}:hidden"
                    report["hidden"].append({"frame": frame, "target": target, "what": v["what"], "readable": v["readable"], "reason": note})
                elif not v["fits"]:
                    better = detected.get((kind, target))
                    if better:
                        row[col["x"]], row[col["y"]], row[col["w"]], row[col["h"]] = (str(round(c)) for c in better["box"])
                        row[col["source"]] = f"{row[col['source']]}|{SOURCE}:moved"
                        report["moved"].append({"frame": frame, "target": target, "to": better["box"], "reason": note})
                    else:
                        report["kept_unsure"].append({"frame": frame, "target": target, "reason": note})
                continue
            if v["target"] in unjudged and box.get("kind") in ("face", "plate"):
                scope, target = goldset.IGNORE, v["target"]  # kept as a place not to judge, whatever the model called it
                if any(int(r[col["frame"]]) == frame and r[col["scope"]] == scope and iou(tuple(float(r[col[k]]) for k in "xywh"), tuple(box["box"])) > 0.5 for r in body):
                    continue
                report["ignored"].append({"frame": frame, "target": target, "box": box["box"]})
            elif v["what"] not in ("face", "plate", "person") or (v["what"] == "person") != (box.get("kind") == "person"):
                continue
            else:
                target, scope = v["target"], {"face": "face", "plate": "object", "person": "full_body"}[v["what"]]
                if target in ("unknown", "none") or target not in (vehicles if scope == "object" else people):
                    report["outside_card"].append({"frame": frame, "what": v["what"], "box": box["box"], "readable": v["readable"], "reason": note})
                    continue
                if row_of(frame, target, scope) is not None:
                    continue
                if not v["fits"]:  # the detector's box is off the thing it found (a bowed head boxed at the ear): to be drawn, not copied
                    report.setdefault("misfit", []).append({"frame": frame, "sec": sec, "target": target, "what": v["what"], "reason": note})
                    continue
            new = [""] * len(head)
            shown = scope in ("face", goldset.IGNORE) or v["readable"]  # a plate nobody can read, a body mostly hidden: kept, not scored
            values = {"frame": str(frame), "time_sec": f"{frame / fps:.3f}", "target": target, "x": str(round(box["box"][0])), "y": str(round(box["box"][1])),
                      "w": str(round(box["box"][2])), "h": str(round(box["box"][3])), "scope": scope, "visible": "1" if shown else "0", "source": SOURCE, "note": note}  # fmt: skip
            for name, value in values.items():
                if name in col:
                    new[col[name]] = value
            body.append(new)
            if scope != goldset.IGNORE:
                report["added"].append({"frame": frame, "target": target, "what": v["what"], "readable": v["readable"]})
        for m in rec["verdict"].get("missing") or []:
            report["missing"].append({"frame": frame, "sec": sec, **m})
        if PLAN[item].get("bodies"):  # the review is not asked about bodies nobody drew: a person on screen without a whole-body row is listed
            for person in gold.card.get("persons") or []:
                start, end = (person.get("appear_sec") or [0, float("inf")])[:2]
                if start <= sec <= end and row_of(frame, str(person["id"]), "full_body") is None and not any(r[col["target"]] == str(person["id"]) and int(r[col["frame"]]) == frame and r[col["scope"]] == "full_body" for r in body):
                    report.setdefault("body_gaps", []).append({"frame": frame, "sec": sec, "target": str(person["id"])})
    body.sort(key=lambda r: int(r[col["frame"]]))
    out = io.StringIO()
    writer = csv.writer(out, lineterminator=newline)
    writer.writerow(head)
    writer.writerows(body)
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + out.getvalue().encode("utf-8"))
    report_path = settings.data_dir / "evalruns" / set_of(item) / item / "annotate" / "merge-report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"item": item, "rows": len(body), **{k: len(v) for k, v in report.items()}}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("items", nargs="+", choices=sorted(PLAN))
    parser.add_argument("--limit", type=int, help="이번에 물을 프레임 수의 상한 (비용을 먼저 재 볼 때)")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--merge", action="store_true", help="모델을 부르지 않고, 받아 둔 판정을 정답 박스에 합친다")
    args = parser.parse_args(argv)
    if args.merge:
        for item in args.items:
            print(json.dumps(merge(item), ensure_ascii=False), flush=True)
        return 0
    total = 0.0
    for item in args.items:
        result = run(item, args.limit, args.workers)
        total += result["usd"]
        print(json.dumps(result, ensure_ascii=False), flush=True)
    print(f"합계 ${total:.2f}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
