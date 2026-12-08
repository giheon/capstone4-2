"""Person VLM input (design: experiments/grouping/vlm-input/design.md): who gets the six descriptions today.

On the frozen v3 groups of the registered videos (the stored grouping, no consolidation), in the service's order
(prominence = share of the video on screen x mean share of the frame, `identity.prominence`), per group: rank,
prominence, seconds on screen, mean box share of the frame, whether it has a face, and who it is (gold match by
majority, else the separate high-confidence label; gold crowd targets are not judged). Per gold person: role (card),
the best rank of a group showing them, how many groups show them. Diagnosis only: nothing is chosen here.

    uv run python experiments/grouping/scripts/vlm_input.py      # result in experiments/grouping/vlm-input/registered.json
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))

import causes  # noqa: E402
import stay  # noqa: E402
from privframe.core.video.analysis.person import identity  # noqa: E402

OUT = causes.ROOT / "experiments/grouping/vlm-input"
VIDEOS = ("R01", "R02", "R03", "S01", "S02", "S04", "S05")
SIX = 6


def roles(name: str) -> dict[str, dict]:
    card = yaml.safe_load(next(causes.ROOT.glob(f"evalsets/*/{name}/card.yaml")).read_text())
    return {p["id"]: {"role": p.get("role"), "crowd": bool(p.get("group")), "name": p.get("name")} for p in card.get("persons", [])}


def study(name: str) -> dict:
    stay._similarities = lambda asset, tracks, persons: ({}, persons)  # the stored groups; no feature is computed
    source = stay.registered(name)
    by_id = {t.id: t for t in source.tracks}
    gold = roles(name)
    step = 1.0 / 12
    rows = []
    for rank, (faces, bodies) in enumerate(source.members, start=1):
        face_tracks, body_tracks = [by_id[t] for t in faces], [by_id[t] for t in bodies]
        members = face_tracks + body_tracks
        seconds = sum(b - a for a, b in identity.merge_ranges([(t.start, t.end + step) for t in members]))
        shares = [p.box[2] * p.box[3] / source.frame_area for t in (body_tracks or face_tracks) for p in t.points]
        votes = Counter()
        for t in faces + bodies:
            if source.truth.get(t) is not None:
                votes[source.truth[t]] += sum(source.votes.get(t, {}).values()) or 1
        who = min(votes, key=lambda k: (-votes[k], k)) if votes else None
        rows.append({
            "rank": rank, "prominence": identity.prominence(face_tracks, body_tracks, source.frame_area, source.duration, step),
            "seconds": round(seconds, 1), "box_share": round(sum(shares) / len(shares), 4) if shares else 0.0,
            "face": bool(faces), "body": bool(bodies), "tracks": len(members), "who": who,
            "role": gold.get(who, {}).get("role") if who else None, "mixed": len(votes) > 1,
        })
    people = {}
    for pid, info in gold.items():
        shown = [r["rank"] for r in rows if r["who"] == pid]
        people[pid] = {**info, "groups": len(shown), "best_rank": min(shown) if shown else None,
                       "in_first_six": bool(shown) and min(shown) <= SIX}
    first = rows[:SIX]
    seen: list[str] = []
    repeats = 0
    for r in first:
        if r["who"] is not None:
            repeats += r["who"] in seen
            seen.append(r["who"])
    return {
        "video": name, "groups": len(rows), "first_six": {"repeats": repeats, "unknown": sum(r["who"] is None for r in first),
                                                           "short_under_2s": sum(r["seconds"] < 2 for r in first),
                                                           "no_face": sum(not r["face"] for r in first)},
        "gold_people": people, "groups_by_rank": rows,
    }


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    results = [study(name) for name in VIDEOS]
    (OUT / "registered.json").write_text(json.dumps(results, ensure_ascii=False, indent=1) + "\n")
    for r in results:
        missed = {pid: (p["role"], p["best_rank"], p["groups"]) for pid, p in r["gold_people"].items() if not p["in_first_six"]}
        print(r["video"], "groups", r["groups"], "first six", r["first_six"], "gold not in first six:", missed)
