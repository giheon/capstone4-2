"""Group identities and select people for visual descriptions."""
from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from privframe.core.contracts import VideoAsset
from privframe.core.contracts.state import STEP_VERSION, CaseState
from privframe.core.infra import artifacts
from privframe.core.infra.runtime import CaseContext, note
from privframe.core.infra.steps import _inputs, _read, _step, _write
from privframe.core.video.api import asset_from_state as _asset
from privframe.core.video.observations import linked_observations as linked
from privframe.core.video.observations.access import _tracks
from privframe.core.video.observations.linked_observations import enabled as _linked
from privframe.core.video.tracking.common import LOCAL_GROUPING
from privframe.core.video.vlm import Vision

SIX, ALL_AT_MOST = 6, 12  # people described: six present ones, and no more than twelve in all


def group_identities(state: CaseState, runtime: Runtime[CaseContext]) -> dict[str, Any]:
    ctx, asset = runtime.context, _asset(state)
    services = ctx.services
    inputs = _inputs(ctx, "perceive/group_identities")
    if (tracker := services.part("perception.tracker").candidate.id) in LOCAL_GROUPING:
        inputs.append(LOCAL_GROUPING[tracker])
    key = artifacts.key(STEP_VERSION, "group_identities", state["perception"]["detect"]["key"], inputs)
    from privframe.core.video.analysis.person.identity import consolidates

    joining = consolidates(services.part("perception.face_embedding").candidate) and not services.is_fixture("perception.face_embedding")
    stored = ["perception/persons.json", *(["perception/identity_links.json"] if joining else [])]

    def compute() -> dict[str, Any]:
        tracks = _tracks(ctx)
        if services.is_fixture("perception.face_embedding"):
            persons, ambiguities = services.fixture.persons(tracks)
        else:
            from privframe.core.video import perception

            links: list[dict] = []
            persons, ambiguities = perception.group_identities(asset, tracks, services.profile, record=links)
            if joining:
                _write(ctx.workdir / "perception" / "identity_links.json", {"links": links})
        _write(ctx.workdir / "perception" / "persons.json", {"persons": [p.model_dump() for p in persons], "ambiguities": [a.model_dump() for a in ambiguities]})
        return {"count": len(persons), "uncertain": len(ambiguities)}

    found = _step(ctx, "group_identities", key, stored, compute)
    note("person_groups", "perceive/group_identities", f"인물 {found['count']} · 불확실한 묶음 {found['uncertain']}")
    return {"perception": {"persons": {**found, "key": key, **({"await_scene": True} if linked.prompt_version(ctx) == linked.VERSION else {})}}}


def describe_persons(state: CaseState, runtime: Runtime[CaseContext]) -> dict[str, Any]:
    ctx, asset = runtime.context, _asset(state)
    if _linked(ctx):
        return _describe_linked_people(state, ctx, asset, more=False)
    key = artifacts.key(STEP_VERSION, "describe_persons", state["perception"]["persons"]["key"], _inputs(ctx, "perceive/describe_persons"))

    def compute() -> dict[str, Any]:
        from privframe.core.contracts import PersonGroup

        data = _read(ctx.workdir / "perception" / "persons.json")
        tracks = _tracks(ctx)
        vision = Vision(ctx.services, asset)
        persons = sorted((PersonGroup.model_validate(p) for p in data["persons"]), key=lambda p: -p.prominence)
        attributes: dict[str, Any] = {}
        for person in persons[:SIX]:  # the most prominent people; the rest keep observation-only attributes
            attributes[person.id] = vision.describe_person(person, tracks)
        _write(ctx.workdir / "perception" / "person_attributes.json", attributes)
        return {"described": len(attributes), "missing": sum(1 for value in attributes.values() if not value)}

    told = _step(ctx, "describe_persons", key, ["perception/person_attributes.json"], compute, keep=lambda update: not update["missing"])
    return {"perception": {"person_attributes": {"described": told["described"], "key": key}}}


def _present_six(ctx: CaseContext) -> bool:
    return ctx.services.part("vlm.person_scope").candidate.id == "present6"


def describe_more(persons: list[Any], first: dict[str, Any], describe: Any, *, linked_v2: bool = False) -> dict[str, Any]:
    """The people to describe besides the first ones, most prominent first: none unless a face on a poster or a
    screen took one of the places; then the next until six present people (or unclear ones) are described, and no
    more than twelve in all. `describe(person)` gives a description."""
    def counts(attributes: dict[str, Any]) -> bool:
        depiction = (attributes or {}).get("depiction")
        return depiction in ("present", "reflection", "unclear") if linked_v2 else depiction != "printed_or_screen"

    counted = sum(counts(a) for a in first.values())
    more: dict[str, Any] = {}
    if counted == len(first):
        return more
    for person in persons:
        if counted >= SIX or len(first) + len(more) >= ALL_AT_MOST:
            break
        if person.id in first:
            continue
        more[person.id] = describe(person)
        counted += counts(more[person.id])
    return more


def describe_more_persons(state: CaseState, runtime: Runtime[CaseContext]) -> dict[str, Any]:
    """When the vision model took some of the six most prominent people for faces on a poster or a screen, the next
    people are described too, until six present ones are (part vlm.person_scope = present6). The first six
    descriptions are kept as they are; only what was missing is added."""
    ctx, asset = runtime.context, _asset(state)
    if not _present_six(ctx):
        return {"perception": {"more_persons": {"described": 0}}}
    if _linked(ctx):
        return _describe_linked_people(state, ctx, asset, more=True)
    key = artifacts.key(STEP_VERSION, "describe_more_persons", state["perception"]["person_attributes"]["key"], _inputs(ctx, "perceive/describe_more_persons"))

    def compute() -> dict[str, Any]:
        from privframe.core.contracts import PersonGroup

        base = ctx.workdir / "perception"
        persons = sorted((PersonGroup.model_validate(p) for p in _read(base / "persons.json")["persons"]), key=lambda p: -p.prominence)
        first = _read(base / "person_attributes.json")
        vision, tracks = Vision(ctx.services, asset), _tracks(ctx)
        more = describe_more(persons, first, lambda person: vision.describe_person(person, tracks))
        _write(base / "person_attributes_more.json", more)
        return {"described": len(more), "missing": sum(1 for value in more.values() if not value)}

    told = _step(ctx, "describe_more_persons", key, ["perception/person_attributes_more.json"], compute, node="perceive/describe_more_persons", keep=lambda update: not update["missing"])
    if told["described"]:
        note("person_attributes", "perceive/describe_more_persons", f"포스터 · 화면 속 사람이 자리를 차지해 {told['described']}명을 더 설명")
    return {"perception": {"more_persons": {"described": told["described"]}}}


def _describe_linked_people(state: CaseState, ctx: CaseContext, asset: VideoAsset, *, more: bool) -> dict[str, Any]:
    from privframe.core.contracts import PersonGroup

    base = ctx.workdir / "perception"
    people = sorted((PersonGroup.model_validate(p) for p in _read(base / "persons.json")["persons"]),
                    key=lambda person: -person.prominence)
    version = linked.prompt_version(ctx)
    keys = [state["perception"]["persons"]["key"]]
    scenes = None
    if version == linked.VERSION:
        keys.append(state["perception"]["segments"]["key"])
        scenes = _read(base / "segment_descriptions.json")
    vision = Vision(ctx.services, asset, evidence_dir=base / "vlm_v2")
    tracks = _tracks(ctx)
    records = {}

    def describe(person: PersonGroup) -> dict[str, Any]:
        result = vision.describe_person(person, tracks, scene_descriptions=scenes)
        records[person.id] = linked.capture(ctx.workdir, vision.last_evidence_path, result, version=version)
        return result

    if more:
        keys.append(state["perception"]["person_attributes"]["key"])
        first = _read(base / "person_attributes.json")
        descriptions = describe_more(people, first, describe, linked_v2=True)
        attr_file, index_file, channel, node = "person_attributes_more", "linked_more", "more_persons", "describe_more_persons"
    else:
        descriptions = {person.id: describe(person) for person in people[:SIX]}
        attr_file, index_file, channel, node = "person_attributes", "linked_people", "person_attributes", "describe_persons"
    _write(base / (attr_file + ".json"), descriptions)
    _write(base / (index_file + ".json"), records)
    key = artifacts.key(STEP_VERSION, node, keys, _inputs(ctx, "perceive/" + node),
                        {pid: record["request_key"] for pid, record in records.items()})
    failed = sum(record["status"] == "failed" for record in records.values())
    return {"perception": {channel: {"attempted": len(records), "described": len(records) - failed, "failed": failed, "key": key}}}
