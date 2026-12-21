"""Second look at the faces the review added (docs/design/23 §11.10). Paid.

The review named whose face each new box is; on S02 that was wrong for several boxes. Here each person's boxes that
a person drew (the answers as received) are the reference, and the model is asked, eight new boxes at a time,
whether each is the same person. A box it says is someone else, or cannot tell, is set aside (visible = 0).
Groups (several people under one id) have no single reference and are not checked.

    uv run --no-sync --group models python -m privframe.harness.samecheck S01 S02 S04
"""
from __future__ import annotations

import argparse
import base64
import csv
import io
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
from privframe.harness.annotate import MODEL, SET, usd
from privframe.harness.prompts import SAMECHECK_ASK as ASK  # §5.5
from privframe.service import goldset
from privframe.service.partcheck import frames as read_frames

ADDED = "opus-"  # boxes the review added (opus-review) or drew (opus-locate)
SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["answers"],
    "properties": {"answers": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["n", "same", "reason"],
        "properties": {"n": {"type": "integer"}, "same": {"type": "string", "enum": ["yes", "no", "unsure"]}, "reason": {"type": "string"}}}}},
}  # fmt: skip


def crop(image: np.ndarray, box: tuple[int, int, int, int], tag: str) -> np.ndarray:
    x, y, w, h = box
    height, width = image.shape[:2]
    x0, y0, x1, y1 = max(0, x - 3 * w), max(0, y - h), min(width, x + 4 * w), min(height, y + 7 * h)
    out = image[y0:y1, x0:x1].copy()
    cv2.rectangle(out, (x - x0, y - y0), (x - x0 + w, y - y0 + h), (0, 0, 255), 2)
    out = cv2.resize(out, (200, 300), interpolation=cv2.INTER_CUBIC)
    cv2.putText(out, tag, (4, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
    return out


def jpeg(tiles: list[np.ndarray]) -> str:
    return base64.b64encode(cv2.imencode(".jpg", np.hstack(tiles), [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()).decode()


def check(item: str, client: Any, spent: dict[str, int], lock: threading.Lock, workers: int, also: tuple[str, ...] = ()) -> dict[str, Any]:
    settings = CoreSettings()
    set_dir = ROOT / "evalsets" / SET
    gold = goldset.load(set_dir / item, goldset.load_rules(set_dir))
    meta = next(i for i in yaml.safe_load((set_dir / "dataset.yaml").read_text(encoding="utf-8"))["items"] if i["id"] == item)["video"]
    path = set_dir / item / "gold_visual.csv"
    raw = path.read_bytes()
    bom, text = raw.startswith(b"\xef\xbb\xbf"), raw.decode("utf-8-sig")
    newline = "\r\n" if "\r\n" in text else "\n"
    rows = list(csv.reader(io.StringIO(text)))
    head, body = rows[0], [r for r in rows[1:] if r]
    col = {name: i for i, name in enumerate(head)}
    people = {str(p["id"]): p for p in gold.card.get("persons") or [] if not p.get("group") or str(p["id"]) in also}
    faces = [r for r in body if r[col["scope"]] == "face" and r[col["visible"]] == "1" and r[col["target"]] in people]
    added = {t: [r for r in faces if r[col["target"]] == t and ADDED in r[col["source"]]] for t in people}
    refs = {t: sorted((r for r in faces if r[col["target"]] == t and ADDED not in r[col["source"]]), key=lambda r: -int(r[col["w"]]))[:3] for t in people}
    jobs = [(t, added[t][i : i + 8]) for t in people if added[t] and refs[t] for i in range(0, len(added[t]), 8)]
    need = {int(r[col["frame"]]) for t, batch in jobs for r in [*batch, *refs[t]]}
    images = dict(read_frames(settings.data_dir / "datasets" / SET / "videos" / meta["file"], need))
    verdicts: list[tuple[list[str], str, str]] = []

    def one(target: str, batch: list[list[str]]) -> None:
        box = lambda r: tuple(int(float(r[col[k]])) for k in "xywh")  # noqa: E731
        reference = [crop(images[int(r[col["frame"]])], box(r), f"R{i + 1}") for i, r in enumerate(refs[target])]
        candidates = [crop(images[int(r[col["frame"]])], box(r), str(i + 1)) for i, r in enumerate(batch)]
        who = f"{target}: {people[target].get('name', '')}, {people[target].get('desc', '')}"
        response = client.messages.create(
            model=MODEL, max_tokens=4000,
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": jpeg(reference)}},
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": jpeg(candidates)}},
                {"type": "text", "text": ASK.format(who=who, n=len(batch))}]}],
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
        )  # fmt: skip
        answers = {a["n"]: a for a in json.loads(next(b.text for b in response.content if b.type == "text"))["answers"]}
        with lock:
            spent["in"] += response.usage.input_tokens or 0
            spent["out"] += response.usage.output_tokens or 0
            for i, r in enumerate(batch, start=1):
                a = answers.get(i, {"same": "unsure", "reason": "답 없음"})
                verdicts.append((r, a["same"], a["reason"][:100]))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for f in [pool.submit(one, t, b) for t, b in jobs]:
            f.result()
    tally: dict[str, int] = {"yes": 0, "no": 0, "unsure": 0}
    for r, same, reason in verdicts:
        tally[same] += 1
        if same != "yes":
            r[col["visible"]] = "0"
            r[col["source"]] += f"|samecheck:{same}"
    out = io.StringIO()
    writer = csv.writer(out, lineterminator=newline)
    writer.writerow(head)
    writer.writerows(body)
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + out.getvalue().encode("utf-8"))
    log = settings.data_dir / "evalruns" / SET / item / "annotate" / "samecheck.json"
    log.write_text(json.dumps([{"frame": int(r[col["frame"]]), "target": r[col["target"]], "same": s, "reason": why} for r, s, why in verdicts], ensure_ascii=False, indent=1), encoding="utf-8")
    return {"item": item, "checked": len(verdicts), **tally}


def main(argv: list[str] | None = None) -> int:
    import anthropic

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("items", nargs="+")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--also", nargs="*", default=[], help="여러 명으로 표시됐지만 실제로는 한 사람인 대상")
    args = parser.parse_args(argv)
    client = anthropic.Anthropic(api_key=anthropic_key(CoreSettings()), timeout=180.0, max_retries=4)
    spent, lock = {"in": 0, "out": 0}, threading.Lock()
    for item in args.items:
        print(json.dumps(check(item, client, spent, lock, args.workers, tuple(args.also)), ensure_ascii=False), flush=True)
    print(f"비용 ${usd(spent):.2f}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
