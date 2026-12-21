"""The registered videos' text, read again with readings kept (stage 3, diagnosis and regression only).

Runs the service's OCR step (`read_text`) with the candidate rapidocr-spatial-adaptive-readings on the frozen v3 inputs
(same proxy, shots and profile as the frozen run, only the OCR candidate differs) and checks that the tracks and
texts are those of the frozen run, the new `readings` lists aside. Writes texts.json and ocr_readings.json per video.

    uv run python experiments/grouping/scripts/text_registered.py [R02 S05 ...]
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import causes  # noqa: E402
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve  # noqa: E402
from privframe.core.video import io, perception  # noqa: E402

OUT = causes.ROOT / "data/experiments/grouping/stage3/registered"
VIDEOS = ("R01", "R02", "R03", "R04", "S01", "S02", "S04", "S05")
OCR = "rapidocr-spatial-adaptive-readings"


def run(name: str) -> dict:
    asset, _, segments, _, _ = causes.inputs(name, causes.FROZEN)
    path = causes.ROOT / "configs/pipeline"
    chosen = resolve(load_catalog(path), load_profile(path, causes.PROFILE), {"perception.ocr": OCR})
    tick = time.perf_counter()
    tracks, texts, readings = perception.read_text(asset, io.load_times(asset), segments, chosen)
    seconds = time.perf_counter() - tick
    dest = OUT / name
    dest.mkdir(parents=True, exist_ok=True)
    stored = {"tracks": [t.model_dump() for t in tracks], "texts": [t.model_dump() for t in texts]}
    (dest / "texts.json").write_text(json.dumps(stored, ensure_ascii=False, indent=1) + "\n")
    (dest / "ocr_readings.json").write_text(json.dumps({"tracks": readings}, ensure_ascii=False, indent=1) + "\n")
    frozen = json.loads((causes.FROZEN / "videos" / name / "v3" / "texts.json").read_text())
    stored = json.loads(json.dumps(stored))  # as written: boxes are lists
    plain = {"tracks": stored["tracks"], "texts": [{k: v for k, v in t.items() if k != "readings"} for t in stored["texts"]]}
    return {"video": name, "fragments": len(tracks), "same_as_frozen": plain == frozen, "with_values": sum(bool(t.readings) for t in texts),
            "seconds": round(seconds, 1)}


if __name__ == "__main__":
    for name in sys.argv[1:] or VIDEOS:
        print(run(name), flush=True)
