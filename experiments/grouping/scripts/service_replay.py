"""The service's grouping step on the frozen v3 tracks of the registered videos, candidate off and on (stage 1).

For each video the face features are computed once and both runs use them (the YuNet history effect of stage 0
§7 would otherwise make two runs differ for a reason that has nothing to do with consolidation). Checks:
  - coverage: with the same tracks, the union of every person's redaction boxes, frame by frame, is identical with
    the candidate on and off (face scope and body scope). This is the plan §6 invariant on real videos.
  - what joined, and the person-VLM order: the first six groups before and after.
  - time and memory of the step with the candidate on, against off.
Features stay in memory and are never written.

    uv run python experiments/grouping/scripts/service_replay.py [R02 S02 ...]
"""

from __future__ import annotations

import json
import resource
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import causes  # noqa: E402
from privframe.core.contracts import Track, VideoUnderstanding  # noqa: E402
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve  # noqa: E402
from privframe.core.video.analysis.person import consolidation as con  # noqa: E402
from privframe.core.video.analysis.person import identity  # noqa: E402
from privframe.core.video.geometry import cover  # noqa: E402
from privframe.core.video.observations.understanding import timeline  # noqa: E402

OUT = causes.ROOT / "experiments/grouping/stage1/service-replay"
VIDEOS = ("R01", "R02", "R03", "R04", "S01", "S02", "S04", "S05")


def chosen(face_embedding: str):
    path = causes.ROOT / "configs/pipeline"
    return resolve(load_catalog(path), load_profile(path, causes.PROFILE), {"perception.face_embedding": face_embedding})


def covered(understanding: VideoUnderstanding, scope: str, clock) -> dict[int, set]:
    out: dict[int, set] = {}
    for person in understanding.persons:
        for frame, boxes in cover(understanding, person.id, scope, clock).items():
            out.setdefault(frame, set()).update(tuple(round(v, 2) for v in box) for box in boxes)
    return out


def replay(name: str) -> dict:
    asset, _, segments, _, _ = causes.inputs(name, causes.FROZEN)
    tracks = [Track.model_validate(r) for r in causes.read(causes.FROZEN / "videos" / name / "v3" / "tracks.json")]
    faces = [t for t in tracks if t.kind == "face"]
    off_profile, on_profile = chosen("sface"), chosen(identity.CONSOLIDATED)
    features = identity.embed_faces(asset, faces, off_profile) if faces else {}
    embed = lambda _asset, fs: {t.id: features[t.id] for t in fs if t.id in features}  # noqa: E731
    tick = time.perf_counter()
    off, off_questions = identity.group_identities(asset, tracks, off_profile, embed=embed)
    off_s = time.perf_counter() - tick
    links: list[dict] = []
    tick = time.perf_counter()
    on, on_questions = identity.group_identities(asset, tracks, on_profile, embed=embed, record=links)
    on_s = time.perf_counter() - tick
    features.clear()  # the vectors go now; nothing below needs them

    same_cover = {}
    for scope in ("face", "body"):
        views = []
        for persons in (off, on):
            understanding = VideoUnderstanding(segments=segments, tracks=tracks, persons=persons)
            views.append(covered(understanding, scope, timeline(asset, understanding)))
        same_cover[scope] = views[0] == views[1]
        if not same_cover[scope]:
            frames = sorted(set(views[0]) ^ set(views[1]) | {f for f in set(views[0]) & set(views[1]) if views[0][f] != views[1][f]})
            same_cover[f"{scope}_frames_that_differ"] = frames[:50]
    groups = lambda persons: [sorted(p.face_tracks + p.body_tracks) for p in persons]  # noqa: E731
    return {
        "video": name, "floor": con.FLOOR, "at_rest": con.AT_REST, "persons": [len(off), len(on)], "questions": [len(off_questions), len(on_questions)],
        "joined": [{"person": p.id, "parts": p.parts} for p in on if p.parts],
        "first_six": {"off": groups(off)[:6], "on": groups(on)[:6]},
        "same_cover": same_cover,
        "links": {result: sum(1 for link in links if link["result"] == result) for result in sorted({link["result"] for link in links})},
        "seconds": {"off": round(off_s, 2), "on": round(on_s, 2), "added": round(on_s - off_s, 2)},
        "minutes_of_video": round(asset.meta.duration_s / 60, 2),
        "peak_rss_gb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e9, 2),
        "identity_links": links,
    }


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name in sys.argv[1:] or VIDEOS:
        result = replay(name)
        (OUT / f"{name}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
        print(name, result["persons"], result["questions"], result["same_cover"], result["links"], result["seconds"], flush=True)
