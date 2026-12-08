"""Provenance for V2 observations and validation of historical scene-local matches.

Original descriptions and claims stay under their source person. Identity answers only
change their current target and validation; they never rewrite what a model observed.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from privframe.core.contracts import VideoUnderstanding
from privframe.core.contracts.video import LINKED_V2 as VERSION, V2_PROMPTS
from privframe.core.infra import artifacts
from privframe.core.infra.runtime import CaseContext


def prompt_version(ctx: CaseContext) -> str:
    return ctx.services.part("vlm.prompts").candidate.id


def enabled(ctx: CaseContext) -> bool:
    return prompt_version(ctx) in V2_PROMPTS


def capture(workdir: Path, request_dir: Path | None, result: dict[str, Any], *, version: str = VERSION) -> dict[str, Any]:
    """Read the request actually prepared by Vision, including exact image and response digests."""
    if request_dir is None:
        raise RuntimeError("V2 영상 관찰의 입력 기록을 찾을 수 없습니다.")
    request_dir = Path(request_dir)
    outcome = json.loads((request_dir / "result.json").read_text(encoding="utf-8"))
    input_file = request_dir / "input.json"
    # Decode/selection can fail before a JPEG or request body exists.
    data = {} if outcome["status"] == "failed" and not input_file.exists() else json.loads(input_file.read_text(encoding="utf-8"))
    images = data.get("images") or []
    supplied = data.get("scene_descriptions") or {}
    # Actual request/response attempts are unique to this call. Replays bypass the
    # description cache, so a fixture or an old response can never pose as a new one.
    raw_files = [*request_dir.glob("request-*.json"), *request_dir.glob("response-*.json")]
    if (request_dir / "attempts.jsonl").is_file():
        raw_files.append(request_dir / "attempts.jsonl")
    wire = {file.name: hashlib.sha256(file.read_bytes()).hexdigest() for file in raw_files}
    status = outcome["status"]
    if status not in {"ok", "fixture", "failed"}:
        raise ValueError(f"Unknown V2 request status: {status}")
    record = {
        "request_dir": str(request_dir.relative_to(workdir)),
        "source_case_id": workdir.name,
        "request_status": status,
        "status": "failed" if status == "failed" else "described",
        "reason": str(outcome.get("error") or outcome.get("reason") or ""),
        "request_key": artifacts.key(version, data.get("request_identity"), data.get("schema"),
                                     data.get("prompt"), images, supplied, outcome, result, wire),
        "segment_ids": list(dict.fromkeys(image["segment_id"] for image in images if image.get("segment_id"))),
        "images": [{key: image.get(key) for key in ("segment_id", "track_id", "frame_index", "role", "sha256")}
                   for image in images],
    }
    if version == VERSION:
        record["provided_refs"] = {
            sid: [person.get("ref") for person in (scene or {}).get("person_descriptions", []) if isinstance(person, dict)]
            for sid, scene in supplied.items()
        }
    return record


def initialize(understanding: VideoUnderstanding, scenes: dict, persons: dict, observations: dict) -> None:
    version = understanding.provenance.get("vlm.prompts", VERSION)
    def undescribed() -> dict[str, Any]:
        """A record of its own for each person outside the description scope: its lists are not shared."""
        record: dict[str, Any] = {"status": "undescribed", "reason": "outside_description_scope", "segment_ids": [], "images": []}
        if version == VERSION:
            record["provided_refs"] = {}
        return record

    people = []
    tracks = {track.id: track for track in understanding.tracks}
    for person in understanding.persons:
        record = persons[person.id] if person.id in persons else undescribed()
        track_ids = [*person.face_tracks, *person.body_tracks]
        eligible = sorted({tracks[tid].segment for tid in track_ids if tid in tracks and tracks[tid].segment
                           and any(point.score > 0 for point in tracks[tid].points)})
        people.append({**record, "source_person_id": person.id, "person_id": person.id,
                       "attributes": observations.get(person.id) or {},
                       "track_ids": track_ids, "eligible_segment_ids": eligible,
                       "unrepresented_segment_ids": sorted(set(eligible) - set(record["segment_ids"]))})
    understanding.linked_observations = {
        "version": version,
        "scenes": [{"segment_id": segment.id, **scenes[segment.id]} for segment in understanding.segments],
        "people": people, "identity_answers": [],
    }
    if version == VERSION:
        validate_links(understanding)


def identity_answer(understanding: VideoUnderstanding, question_id: str, a: str, b: str, answer: str) -> None:
    linked = understanding.linked_observations
    if linked is None:
        return
    linked["identity_answers"].append({"id": question_id, "a": a, "b": b, "answer": answer})
    surviving_ids = {person.id for person in understanding.persons}
    if answer in {"same", "unknown"} and a in surviving_ids and b not in surviving_ids:
        for person in linked["people"]:
            if person["person_id"] == b:
                person["person_id"] = a
            if answer == "unknown" and person["person_id"] == a:
                person["identity_uncertain"] = True
    if linked.get("version", VERSION) == VERSION:
        validate_links(understanding)


def validate_links(understanding: VideoUnderstanding) -> None:
    linked = understanding.linked_observations
    if linked is None or linked.get("version", VERSION) != VERSION:
        return
    scenes = {segment.id: segment for segment in understanding.segments}
    refs: Counter[tuple[str, str]] = Counter()
    for segment in scenes.values():
        for item in segment.description.get("person_descriptions", []):
            refs[(segment.id, item["ref"])] += 1

    tracks = {track.id: track for track in understanding.tracks}
    direct_frames = {track.id: {point.f for point in track.points if point.score > 0} for track in tracks.values()}
    canonical = {person.id for person in understanding.persons}
    claims: list[dict] = []
    for person in linked["people"]:
        # A person image must represent this source group's original track, at a
        # frame inside the claimed segment. A frame of another group cannot qualify.
        supported = set()
        for image in person["images"]:
            sid = image["segment_id"]
            track = tracks.get(image["track_id"])
            segment = scenes.get(sid)
            frame = image["frame_index"]
            if (track is not None and track.id in person["track_ids"] and track.segment == sid
                    and segment is not None and isinstance(frame, int)
                    and segment.start_frame <= frame <= segment.end_frame and frame in direct_frames[track.id]):
                supported.add(sid)
        for claim in person["attributes"].get("scene_person_matches", []):
            sid, ref, basis = claim["segment_id"], claim["ref"], claim["basis"]
            status, reason = "matched", "unique_supported_claim"
            if person["status"] != "described":
                status, reason = "invalid", "person_description_failed"
            elif person["person_id"] not in canonical:
                status, reason = "invalid", "unknown_canonical_person"
            elif sid not in scenes:
                status, reason = "invalid", "unknown_segment"
            elif not ref.strip():
                status, reason = "invalid", "empty_scene_ref"
            elif not refs[(sid, ref)]:
                status, reason = "invalid", "unknown_scene_ref"
            elif sid not in supported:
                status, reason = "invalid", "no_same_segment_image"
            elif ref not in person["provided_refs"].get(sid, []):
                status, reason = "invalid", "ref_not_in_person_input"
            elif not basis.strip():
                status, reason = "invalid", "missing_basis"
            claims.append({"segment_id": sid, "ref": ref, "basis": basis, "person_id": person["person_id"],
                           "source_person_id": person["source_person_id"], "status": status, "reason": reason})

    by_ref: dict[tuple[str, str], set[str]] = defaultdict(set)
    by_person: dict[tuple[str, str], set[str]] = defaultdict(set)
    occurrences: Counter[tuple[str, str, str]] = Counter()
    for row in claims:
        if row["status"] == "matched":
            sid, ref, pid = row["segment_id"], row["ref"], row["person_id"]
            by_ref[(sid, ref)].add(pid)
            by_person[(sid, pid)].add(ref)
            occurrences[(sid, ref, row["source_person_id"])] += 1
    uncertain = {p["person_id"] for p in linked["people"] if p.get("identity_uncertain")}
    for row in claims:
        if row["status"] != "matched":
            continue
        sid, ref, pid = row["segment_id"], row["ref"], row["person_id"]
        reasons = []
        if refs[(sid, ref)] > 1:
            reasons.append("duplicate_scene_ref")
        if occurrences[(sid, ref, row["source_person_id"])] > 1:
            reasons.append("duplicate_source_claim")
        if len(by_ref[(sid, ref)]) > 1:
            reasons.append("multiple_people_for_ref")
        if len(by_person[(sid, pid)]) > 1:
            reasons.append("multiple_refs_for_person")
        if pid in uncertain:
            reasons.append("unknown_identity_merge")
        if reasons:
            row.update(status="ambiguous", reason=",".join(reasons))
    for (sid, ref), count in refs.items():
        if (sid, ref) not in by_ref:
            claims.append({"segment_id": sid, "ref": ref, "person_id": None, "source_person_id": None,
                           "basis": "", "status": "ambiguous" if count > 1 else "unmatched",
                           "reason": "duplicate_scene_ref" if count > 1 else "no_supported_claim"})
            if not ref.strip():
                claims[-1].update(status="invalid", reason="empty_scene_ref")
    linked["links"] = claims
