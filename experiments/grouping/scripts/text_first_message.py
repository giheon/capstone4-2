"""Stage 3 follow-up (README §16). Before/after of the analyst's target list on the registered videos: the verified service run's understanding,
with the readings the readings-keeping OCR recorded for the same pieces (stage 3 registered run). Diagnosis only, free.

Run from backend/: uv run python ../experiments/grouping/scripts/text_first_message.py ../experiments/grouping/stage3/tables/first-message-readings.json"""
import glob
import json
import sys
from pathlib import Path

from privframe.core.contracts import VideoUnderstanding, TextValue
from privframe.core.video.observations.understanding import build_targets
from privframe.core.analyst.linked_observations import project

ROOT = Path(__file__).resolve().parents[3]
out = {}
for run in sorted(glob.glob(str(ROOT / "data/experiments/video/linked-v2-service-current-20261205/verified/videos/*/2*/understanding.json"))):
    video = run.split("/")[-3]
    u = VideoUnderstanding.model_validate_json(Path(run).read_text())
    stored = ROOT / f"data/experiments/grouping/stage3/registered/{video}/texts.json"
    if not stored.exists():
        continue
    r = json.loads(stored.read_text())
    by_tracks = {tuple(t["tracks"]): t for t in r["texts"]}
    same = sum(1 for t in u.texts if tuple(t.tracks) in by_tracks and by_tracks[tuple(t.tracks)]["text"] == t.text)
    def section(und):
        targets = [t.wire() for t in build_targets(und)]
        lines = project(und, targets, 100).lines
        i = lines.index("[처리 대상 · 가림 가능 구간(초)]")
        return [line for line in lines[i + 2:] if line.startswith(("- text", "- plate", "text-", "plate-"))]
    before = section(u)
    v = u.model_copy(deep=True)
    for t in v.texts:
        hit = by_tracks.get(tuple(t.tracks))
        if hit and hit.get("readings"):
            t.readings = [TextValue.model_validate(x) for x in hit["readings"]]
    v.provenance["perception.ocr"] = "rapidocr-spatial-adaptive-readings"
    after = section(v)
    multi = [t for t in v.texts if t.readings]
    out[video] = {"ocr": u.provenance.get("perception.ocr"), "texts": len(u.texts), "matched": same, "plates": len(u.plates),
                  "multi": len(multi), "values": sum(len({x.text for x in t.readings}) for t in multi),
                  "max_values": max((len({x.text for x in t.readings}) for t in multi), default=0),
                  "chars_before": sum(len(line) for line in before), "chars_after": sum(len(line) for line in after),
                  "first_message_before": len("\n".join(project(u, [t.wire() for t in build_targets(u)], 100).lines)),
                  "before": before, "after": after}
json.dump(out, open(sys.argv[1], "w"), ensure_ascii=False, indent=1)
for k, x in out.items():
    print(k, {a: b for a, b in x.items() if a not in ("before", "after")})
