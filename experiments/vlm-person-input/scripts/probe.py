"""Free probes of stage 0 (design §4.7, §4.9).

    probe.py modules CASE ...   what the four VLM modules sent: image sizes, prompt tokens, provider, truncation
    probe.py paths CASE ...     full frame at 768: proxy route vs original route, against the q80 JPEG difference
                                (decides whether A-원본768 is an arm, design §4.3)

Only reads stored cases. No model calls.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from common import DATA, MAX_SIDE, QUALITY, StoredCase, dump, read  # noqa: E402

from privframe.core.video.io import read_frame  # noqa: E402
from privframe.core.video.observations import understanding as views  # noqa: E402
from privframe.core.video.observations.inspection import inspection_frames  # noqa: E402


def sent_size(shape: tuple[int, ...]) -> tuple[int, int]:
    h, w = shape[:2]
    if max(h, w) > MAX_SIDE:
        r = MAX_SIDE / max(h, w)
        return round(w * r), round(h * r)
    return w, h


def _calls(folder: Path) -> list[dict]:
    """Every stored V2 call under perception/vlm_v2/<kind>: images, attempts, providers."""
    rows = []
    for call in sorted(p for p in folder.glob("*/*") if p.is_dir()):
        inputs = call / "input.json"
        if not inputs.exists():
            continue
        sizes = []
        for f in sorted((call / "images").glob("*.jpg")):
            data = np.frombuffer(f.read_bytes(), np.uint8)
            image = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
            sizes.append([int(image.shape[1]), int(image.shape[0])])
        attempts = [json.loads(line) for line in (call / "attempts.jsonl").read_text().splitlines()] if (call / "attempts.jsonl").exists() else []
        providers = []
        for response in sorted(call.glob("response-*.json")):
            try:
                body = json.loads(read(response)["text"])
                providers.append(body.get("provider"))
                details = (body.get("usage") or {}).get("completion_tokens_details") or {}
                if attempts and len(providers) <= len(attempts):
                    attempts[len(providers) - 1]["reasoning_tokens"] = details.get("reasoning_tokens")
            except (ValueError, KeyError, TypeError):
                providers.append(None)
        status = read(call / "result.json").get("status") if (call / "result.json").exists() else None
        rows.append({"target": call.parent.name, "sizes": sizes, "status": status, "providers": providers,
                     "attempts": [{k: a.get(k) for k in ("status", "finish", "tokens_in", "tokens_out", "reasoning_tokens", "usd")} for a in attempts]})
    return rows


def modules(case_ids: list[str]) -> dict:
    out = {}
    for case_id in case_ids:
        case = StoredCase(case_id)
        base = case.dir / "perception" / "vlm_v2"
        entry = {"person": _calls(base / "person"), "scene": _calls(base / "scene")}
        # candidate check: no images are stored; count the calls and rebuild what they would send
        events = [json.loads(line) for line in (case.dir / "events.jsonl").read_text().splitlines()]
        checks = [e for e in events if e.get("kind") == "llm" and "check_candidates" in str(e.get("node"))]
        entry["candidate_check_calls"] = [{k: e.get(k) for k in ("node", "slot", "tokensIn", "tokensOut", "usd", "tokens_in", "tokens_out")} for e in checks]
        out[case_id] = entry
    return out


def inspect_sizes(case_ids: list[str]) -> list[dict]:
    """The analyst's re-look (`inspect_visual`): what it would send for each call it made, rebuilt with the service's
    frame choice and proxy crops (nothing is stored)."""
    rows = []
    for case_id in case_ids:
        case = StoredCase(case_id)
        understanding = views.load(case.dir / "understanding.json")
        targets = [{"id": p.id, "kind": "person"} for p in understanding.persons] + \
                  [{"id": t.id, "kind": "text"} for t in understanding.texts] + [{"id": p.id, "kind": "plate"} for p in understanding.plates]
        pts = read(case.dir / "pts.json")
        base = Fraction(*case.asset.meta.time_base)
        times = [float((p - pts[0]) * base) for p in pts]
        events = [json.loads(line) for line in (case.dir / "events.jsonl").read_text().splitlines()]
        for e in events:
            if e.get("kind") == "tool.call" and e.get("tool") == "inspect_visual":
                args = json.loads(e["args"])
                frames = inspection_frames(understanding, targets, times, args.get("target"), args.get("start"), args.get("end"))
                sizes = [list(sent_size(case.vision.frame(index, crop).shape)) for index, crop in frames[:4]]
                kind = next((t["kind"] for t in targets if t["id"] == args.get("target")), None)
                person = next((p for p in understanding.persons if p.id == args.get("target")), None)
                rows.append({"case": case_id, "target": args.get("target"), "kind": kind,
                             "face_only": bool(person and not person.body_tracks), "sizes": sizes})
    return rows


def _psnr(a: np.ndarray, b: np.ndarray) -> float:
    mse = float(np.mean((a.astype(np.float64) - b.astype(np.float64)) ** 2))
    return 99.0 if mse == 0 else 10 * np.log10(255.0 ** 2 / mse)


def paths(case_ids: list[str]) -> dict:
    """For each described person's context frame: proxy→768 (the service) vs original→768, compared with the
    difference q80 JPEG makes on the original→768 image. Whole frame and the target box. No box is drawn on either."""
    rows = []
    for case_id in case_ids:
        case = StoredCase(case_id)
        for pid in case.described():
            plan = case.plan(pid)
            boxed = next(r for r in plan if r["role"] == "boxed")
            proxy = read_frame(case.asset, boxed["frame_index"], "proxy")
            original = read_frame(case.asset, boxed["frame_index"], "original")
            w, h = sent_size(proxy.shape)
            p768 = cv2.resize(proxy, (w, h), interpolation=cv2.INTER_AREA)
            o768 = cv2.resize(original, (w, h), interpolation=cv2.INTER_AREA)
            ok, data = cv2.imencode(".jpg", o768, [cv2.IMWRITE_JPEG_QUALITY, QUALITY])
            j768 = cv2.imdecode(data, cv2.IMREAD_COLOR)
            s = w / case.asset.meta.display_width
            x, y, bw, bh = boxed["box"]
            x0, y0 = max(0, int(x * s)), max(0, int(y * s))
            x1, y1 = min(w, int(np.ceil((x + bw) * s))), min(h, int(np.ceil((y + bh) * s)))
            region = (slice(y0, max(y1, y0 + 1)), slice(x0, max(x1, x0 + 1)))
            rows.append({
                "case": case_id, "person": pid, "frame": boxed["frame_index"], "box_px_at_768": [x1 - x0, y1 - y0],
                "whole": {"route_psnr": round(_psnr(p768, o768), 2), "jpeg_psnr": round(_psnr(o768, j768), 2)},
                "box": {"route_psnr": round(_psnr(p768[region], o768[region]), 2), "jpeg_psnr": round(_psnr(o768[region], j768[region]), 2)},
            })
    # a lower PSNR = a larger difference; the route matters when it differs more than the JPEG step does
    exceeds = [r for r in rows if r["whole"]["route_psnr"] < r["whole"]["jpeg_psnr"] or r["box"]["route_psnr"] < r["box"]["jpeg_psnr"]]
    return {"rows": rows, "rule": "A-원본768 is an arm when, for the frames as a whole (median), the route differs more than q80 JPEG does, on the whole frame or inside the box",
            "median": {part: {k: float(np.median([r[part][k] for r in rows])) for k in ("route_psnr", "jpeg_psnr")} for part in ("whole", "box")} if rows else {},
            "frames_where_route_exceeds_jpeg": len(exceeds), "frames": len(rows)}


def first_message(case_ids: list[str]) -> dict:
    """The analyst's first message of a base observation made with the new default (OCR readings kept), against the
    same understanding with the readings dropped and the plain OCR named (what service-yolo-plate-fusion-v2 gives).
    Only the layout changes; nothing is run again (as grouping stage 3 §16.1)."""
    from privframe.core.analyst.linked_observations import project
    from privframe.core.video.observations.understanding import build_targets

    def lines(und):
        return project(und, [t.wire() for t in build_targets(und)], 100).lines

    def section(all_lines):
        header = "[처리 대상 · 가림 가능 구간(초)]"
        start = all_lines.index(header) + 2 if header in all_lines else len(all_lines)
        return [line for line in all_lines[start:] if line.startswith(("- text", "- plate", "text-", "plate-"))]

    out = {}
    for case_id in case_ids:
        case = StoredCase(case_id)
        after_u = views.load(case.dir / "understanding.json")
        before_u = after_u.model_copy(deep=True)
        for t in before_u.texts:
            t.readings = []
        for p in getattr(before_u, "plates", []):
            if hasattr(p, "readings"):
                p.readings = []
        before_u.provenance["perception.ocr"] = "rapidocr-spatial-adaptive"
        after, before = lines(after_u), lines(before_u)
        out[case_id] = {"ocr": after_u.provenance.get("perception.ocr"), "texts": len(after_u.texts), "plates": len(after_u.plates),
                        "with_readings": sum(bool(t.readings) for t in after_u.texts),
                        "text_plate_chars_before": sum(len(x) for x in section(before)), "text_plate_chars_after": sum(len(x) for x in section(after)),
                        "message_chars_before": len("\n".join(before)), "message_chars_after": len("\n".join(after)),
                        "text_plate_lines_after": section(after)}
    return out


def summary(result: dict) -> dict:
    """Counts per module for the report."""
    out = {}
    for kind in ("person", "scene"):
        calls = [c for case in result.values() for c in case[kind]]
        attempts = [a for c in calls for a in c["attempts"]]
        sizes = [tuple(s) for c in calls for s in c["sizes"]]
        out[kind] = {
            "calls": len(calls), "attempts": len(attempts),
            "length_cut": sum(a["finish"] == "length" for a in attempts),
            "first_attempt_ok": sum(bool(c["attempts"]) and c["attempts"][0]["status"] == "accepted" for c in calls),
            "final_failed": sum(c["status"] != "ok" for c in calls),
            "providers": Counter(p for c in calls for p in c["providers"] if p).most_common(),
            "images": len(sizes),
            "long_side_768": sum(max(s) == MAX_SIDE for s in sizes),
            "long_side_under_200": sum(max(s) < 200 for s in sizes),
            "reasoning_share": round(sum((a.get("reasoning_tokens") or 0) for a in attempts) / max(1, sum((a.get("tokens_out") or 0) for a in attempts)), 3),
        }
    out["candidate_check_calls"] = sum(len(case["candidate_check_calls"]) for case in result.values())
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("modules")
    m.add_argument("cases", nargs="+")
    m.add_argument("--inspect", nargs="*", default=[], help="analyst runs whose inspect_visual calls to rebuild")
    p = sub.add_parser("paths")
    p.add_argument("cases", nargs="+")
    f = sub.add_parser("first-message")
    f.add_argument("cases", nargs="+")
    args = parser.parse_args()
    out = DATA / "stage0"
    out.mkdir(parents=True, exist_ok=True)
    if args.cmd == "modules":
        result = modules(args.cases)
        inspect = inspect_sizes(args.inspect) if args.inspect else []
        by_kind = defaultdict(list)
        for row in inspect:
            by_kind["face_only" if row["face_only"] else row["kind"]].extend(row["sizes"])
        report = {"summary": summary(result), "inspect": inspect,
                  "inspect_summary": {k: {"images": len(v), "median_long_side": float(np.median([max(s) for s in v]))} for k, v in by_kind.items()},
                  "cases": result}
        (out / "modules.json").write_text(dump(report), encoding="utf-8")
        print(dump({"summary": report["summary"], "inspect_summary": report["inspect_summary"]}))
    elif args.cmd == "first-message":
        report = first_message(args.cases)
        (out / "first-message.json").write_text(dump(report), encoding="utf-8")
        for case_id, row in report.items():
            print(case_id, {k: v for k, v in row.items() if k != "text_plate_lines_after"})
            for line in row["text_plate_lines_after"]:
                print("   ", line[:200])
    else:
        report = paths(args.cases)
        (out / "paths.json").write_text(dump(report), encoding="utf-8")
        print(dump({k: v for k, v in report.items() if k != "rows"}))


if __name__ == "__main__":
    main()
