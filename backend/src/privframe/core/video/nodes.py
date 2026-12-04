"""Owned implementations of the existing case nodes; node names and state updates stay unchanged."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt

from privframe.core.infra import artifacts
from privframe.core.contracts import (
    Decision,
    Plate,
    SegmentInfo,
    TextItem,
    Track,
    VideoAsset,
    VideoMeta,
    VideoUnderstanding,
)
from privframe.core.contracts.state import STEP_VERSION, CaseState
from privframe.core.infra.runtime import CaseContext, activity, note, patch
from privframe.core.infra.steps import _dir, _inputs, _read, _step, _write
from privframe.core.video import linked_observations as linked
from privframe.core.video import understanding as views
from privframe.core.video.api import asset_from_state as _asset
from privframe.core.video.api import understanding_from_state as _understanding
from privframe.core.video.geometry import (
    SPATIAL_SCALE,
    STRENGTH,
    Region,
    build_regions,
    expected_frames,
    regions_from_json,
    regions_to_json,
    render_shape,
    scale_box,
)
from privframe.core.video.io import load_times, make_proxy, probe
from privframe.core.video.perception.common import LOCAL_GROUPING_VERSION, LOCAL_TRACKER, uses_yolo_batches, yolo_detector_kinds
from privframe.core.video.vlm import Vision

Ctx = Runtime[CaseContext]
SIX, ALL_AT_MOST = 6, 12  # people described: six present ones, and no more than twelve in all


def _linked(ctx: CaseContext) -> bool:
    return ctx.services.part("vlm.prompts").candidate.id == linked.VERSION


def ingest(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    ctx = runtime.context
    upload = state["upload"]
    meta, pts = probe(Path(upload["path"]), upload.get("filename"))
    _write(ctx.workdir / "pts.json", pts)
    activity("원본을 수정하지 않고 보존했고, 영상의 형식을 읽었습니다.")
    rate = "가변 프레임레이트" if meta.vfr else f"{meta.avg_frame_rate} fps"
    note("video", "ingest", f"원본 보존 · {meta.display_width}×{meta.display_height} · {meta.frame_count:,}프레임 · {rate} · {meta.codec} {meta.profile} · 오디오 {meta.audio}")
    return {"video": {"meta": meta.model_dump()}, "facts": []}  # what is known comes from the video and the user's answers


def ingest_probe(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    ctx = runtime.context
    meta = VideoMeta.model_validate(state["video"]["meta"])
    fps = float(ctx.services.param("perception.analysis_fps", 12))
    samples = max(1, round(meta.duration_s * fps))
    return {"perception": {"probe": {"frames": meta.frame_count, "analysis_fps": fps, "samples": samples, "rotation": meta.rotation}}}


def proxy_step(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    ctx = runtime.context
    meta = VideoMeta.model_validate(state["video"]["meta"])
    short_side = int(ctx.services.param("perception.proxy_short_side", 640))
    strict_pts = bool(yolo_detector_kinds(ctx.services.profile))
    inputs = _inputs(ctx, "perceive/make_proxy")
    if strict_pts:
        inputs.append("strict-pts-v1")
    key = artifacts.key(STEP_VERSION, "make_proxy", meta.sha256, inputs)

    def compute() -> dict[str, Any]:
        proxy = make_proxy(meta, _read(ctx.workdir / "pts.json"), ctx.workdir / "proxy.mp4", short_side,
                           require_identical_pts=strict_pts)
        return {"proxy": proxy.model_dump()}

    from privframe.core.contracts import Proxy

    proxy = Proxy.model_validate(_step(ctx, "make_proxy", key, ["proxy.mp4"], compute)["proxy"])
    asset = VideoAsset(meta=meta, proxy=proxy, pts_path=str(ctx.workdir / "pts.json"))
    same = "원본과 동일" if proxy.pts_identical else "프레임 순번으로 대응"
    note("pts_map", "perceive/make_proxy", f"프록시 {proxy.width}×{proxy.height} · {proxy.frame_count:,}프레임 · PTS {same}")
    activity("분석용 축소 사본을 만들었습니다. 프레임 수가 원본과 같습니다.")
    return {"video": asset.model_dump(), "perception": {"proxy": {"width": proxy.width, "height": proxy.height, "pts_identical": proxy.pts_identical, "key": key}}}


def detect_track(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    ctx, asset = runtime.context, _asset(state)
    services = ctx.services
    inputs = _inputs(ctx, "perceive/detect_track")
    files = ["perception/segments.json", "perception/tracks.json"]
    fixture = services.is_fixture("perception.face_detector")
    options: dict[str, Any] = {}
    if services.part("perception.tracker").candidate.id == LOCAL_TRACKER:
        from privframe.core.video.perception.local_tracking import policy

        inputs.append(policy())
    if not fixture and (remote_kinds := yolo_detector_kinds(services.profile)):
        from privframe.core.video.perception import yolo_api

        signature = yolo_api.cache_signature(services.settings, kinds=remote_kinds)
        inputs.append(signature)
        options["settings"] = services.settings
        if uses_yolo_batches(services.profile):
            directory = "perception/yolo-api"
            files.extend(f"{directory}/{name}" for name in ("models.json", "samples.jsonl", "batches.jsonl", "track-map.json"))
            options.update(evidence_dir=ctx.workdir / directory, expected_signature=signature)
    key = artifacts.key(STEP_VERSION, "detect_track", state["perception"]["proxy"]["key"], inputs)

    def compute() -> dict[str, Any]:
        times = load_times(asset)
        out = _dir(ctx, "perception")
        if fixture:
            segments, tracks = services.fixture.tracks(asset, times)
        else:
            from privframe.core.video import perception

            segments = perception.find_segments(asset, times, services.profile)
            tracks = perception.detect_and_track(asset, times, segments, services.profile, **options)
        _write(out / "segments.json", [s.model_dump() for s in segments])
        _write(out / "tracks.json", [t.model_dump() for t in tracks])
        counts = {"segments": len(segments), **{kind: sum(1 for t in tracks if t.kind == kind) for kind in ("face", "person", "plate")}}
        isolated = sum(t.observed_only for t in tracks)
        if isolated:
            counts["ambiguous_id_observations"] = isolated
        return counts

    counts = _step(ctx, "detect_track", key, files, compute)
    note("tracks", "perceive/detect_track", f"장면 {counts['segments']} · 얼굴 {counts['face']} · 전신 {counts['person']} · 번호판 {counts['plate']} 트랙")
    activity(f"장면 {counts['segments']}개에서 얼굴 {counts['face']}개, 사람 {counts['person']}명, 번호판 {counts['plate']}개의 움직임을 따라갔습니다.")
    if isolated := counts.get("ambiguous_id_observations"):
        message = f"서버 추적 ID가 한 프레임의 서로 다른 박스에 중복되어 {isolated}개 관찰은 해당 프레임에만 표시합니다."
        note("track_conflicts", "perceive/detect_track", message)
        activity(message)
    return {"perception": {"detect": {**counts, "key": key}}}


def _tracks(ctx: CaseContext) -> list[Track]:
    return [Track.model_validate(t) for t in _read(ctx.workdir / "perception" / "tracks.json")]


def _segments(ctx: CaseContext) -> list[SegmentInfo]:
    return [SegmentInfo.model_validate(s) for s in _read(ctx.workdir / "perception" / "segments.json")]


def group_identities(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    ctx, asset = runtime.context, _asset(state)
    services = ctx.services
    inputs = _inputs(ctx, "perceive/group_identities")
    if services.part("perception.tracker").candidate.id == LOCAL_TRACKER:
        inputs.append(LOCAL_GROUPING_VERSION)
    key = artifacts.key(STEP_VERSION, "group_identities", state["perception"]["detect"]["key"], inputs)

    def compute() -> dict[str, Any]:
        tracks = _tracks(ctx)
        if services.is_fixture("perception.face_embedding"):
            persons, ambiguities = services.fixture.persons(tracks)
        else:
            from privframe.core.video import perception

            persons, ambiguities = perception.group_identities(asset, tracks, services.profile)
        _write(ctx.workdir / "perception" / "persons.json", {"persons": [p.model_dump() for p in persons], "ambiguities": [a.model_dump() for a in ambiguities]})
        return {"count": len(persons), "uncertain": len(ambiguities)}

    found = _step(ctx, "group_identities", key, ["perception/persons.json"], compute)
    note("person_groups", "perceive/group_identities", f"인물 {found['count']} · 불확실한 묶음 {found['uncertain']}")
    return {"perception": {"persons": {**found, "key": key, **({"await_scene": True} if _linked(ctx) else {})}}}


def describe_persons(state: CaseState, runtime: Ctx) -> dict[str, Any]:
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
        for person in persons[:6]:  # the most prominent people; the rest keep observation-only attributes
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


def describe_more_persons(state: CaseState, runtime: Ctx) -> dict[str, Any]:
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
    # The scene and grouping branches must both have published their completed outputs.
    keys = [state["perception"][step]["key"] for step in ("persons", "segments")]
    scenes = _read(base / "segment_descriptions.json")
    vision = Vision(ctx.services, asset, evidence_dir=base / "vlm_v2")
    tracks = _tracks(ctx)
    records = {}

    def describe(person: PersonGroup) -> dict[str, Any]:
        result = vision.describe_person(person, tracks, scene_descriptions=scenes)
        records[person.id] = linked.capture(ctx.workdir, vision.last_evidence_path, result)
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


def ocr(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    ctx, asset = runtime.context, _asset(state)
    services = ctx.services
    inputs = _inputs(ctx, "perceive/ocr")
    if options := services.part("perception.ocr").candidate.options:
        inputs.append(options)
    key = artifacts.key(STEP_VERSION, "ocr", state["perception"]["detect"]["key"], inputs)

    def compute() -> dict[str, Any]:
        times = load_times(asset)
        if services.is_fixture("perception.ocr"):
            text_tracks, texts = services.fixture.texts(asset, times)
        else:
            from privframe.core.video import perception

            text_tracks, texts = perception.recognize_text(asset, times, _segments(ctx), services.profile)
        _write(ctx.workdir / "perception" / "texts.json", {"tracks": [t.model_dump() for t in text_tracks], "texts": [t.model_dump() for t in texts]})
        return {"count": len(texts), "shown": " · ".join(f'"{t.text}" {t.confidence:.2f}' for t in texts[:4])}

    read = _step(ctx, "ocr", key, ["perception/texts.json"], compute)
    note("text_items", "perceive/ocr", f"글자 {read['count']}곳" + (f" · {read['shown']}" if read["shown"] else ""))
    return {"perception": {"texts": {"count": read["count"], "key": key}}}


def _checking(ctx: CaseContext) -> bool:
    return ctx.services.part("perception.candidate_check").candidate.id != "off"


def check_candidates(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    """Plate and text candidates put together by object, and the doubtful ones looked at again, before the analysis
    (core/perception/candidates.py, part perception.candidate_check). Off: every track is a target, as measured
    up to stage 2."""
    ctx, asset = runtime.context, _asset(state)
    if not _checking(ctx):
        return {"perception": {"candidates": {"checked": False}}}
    from privframe.core.video.perception import candidates

    key = artifacts.key(STEP_VERSION, "check_candidates", candidates.VERSION, state["perception"]["detect"]["key"], state["perception"]["texts"]["key"], _inputs(ctx, "perceive/check_candidates"))

    def compute() -> dict[str, Any]:
        base = ctx.workdir / "perception"
        text_data = _read(base / "texts.json")
        text_tracks = [Track.model_validate(t) for t in text_data["tracks"]]
        texts = [TextItem.model_validate(t) for t in text_data["texts"]]
        found = candidates.consolidate(_tracks(ctx), text_tracks, texts)
        vision, width, height = Vision(ctx.services, asset), asset.meta.display_width, asset.meta.display_height
        looked = sum(candidates.needs_look(c) for c in found)
        failed = candidates.check(found, lambda c: vision.check_candidate(c.kind, *candidates.views(c, width, height)))
        _write(base / "candidates.json", candidates.to_json(found))
        counts = {status: sum(c.status == status for c in found) for status in ("kept", "uncertain", "excluded")}
        pieces = sum(len(c.plate_tracks) + len(c.texts) for c in found)
        return {"candidates": len(found), "pieces": pieces, "looked": looked, "failed": failed, **counts}

    done = _step(ctx, "check_candidates", key, ["perception/candidates.json"], compute, keep=lambda update: not update["failed"])
    note("candidates", "perceive/check_candidates", f"후보 {done['pieces']} → {done['candidates']} (같은 대상 통합) · 영상 모델 확인 {done['looked']} · 유지 {done['kept']} · 불확실 {done['uncertain']} · 제외 {done['excluded']}" + (f" · 확인 실패 {done['failed']}" if done["failed"] else ""))
    if done["looked"] or done["pieces"] != done["candidates"]:
        activity(f"번호판 · 글자 후보 {done['pieces']}개를 같은 대상끼리 묶어 {done['candidates']}개로 정리했고, 의심스러운 {done['looked']}개를 영상 모델로 다시 봤습니다 (제외 {done['excluded']} · 불확실 {done['uncertain']}).")
    return {"perception": {"candidates": {**done, "checked": True}}}


def describe_segments(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    ctx, asset = runtime.context, _asset(state)
    key = artifacts.key(STEP_VERSION, "describe_segments", state["perception"]["detect"]["key"], _inputs(ctx, "perceive/describe_segments"))
    if _linked(ctx):
        base = ctx.workdir / "perception"
        vision = Vision(ctx.services, asset, evidence_dir=base / "vlm_v2")
        descriptions, records = {}, {}
        for segment in _segments(ctx):
            result = vision.describe_segment(segment)
            descriptions[segment.id] = result
            records[segment.id] = linked.capture(ctx.workdir, vision.last_evidence_path, result)
        _write(base / "segment_descriptions.json", descriptions)
        _write(base / "linked_scenes.json", records)
        key = artifacts.key(key, {sid: record["request_key"] for sid, record in records.items()})
        failed = sum(record["status"] == "failed" for record in records.values())
        note("segments", "perceive/describe_segments", f"장면 관찰 {len(records) - failed}개 · 실패 {failed}개")
        return {"perception": {"segments": {"attempted": len(records), "described": len(records) - failed, "failed": failed, "key": key}}}

    def compute() -> dict[str, Any]:
        vision = Vision(ctx.services, asset)
        descriptions = {segment.id: vision.describe_segment(segment) for segment in _segments(ctx)}
        _write(ctx.workdir / "perception" / "segment_descriptions.json", descriptions)
        return {"described": len(descriptions), "missing": sum(1 for value in descriptions.values() if not value)}

    told = _step(ctx, "describe_segments", key, ["perception/segment_descriptions.json"], compute, keep=lambda update: not update["missing"])
    note("segments", "perceive/describe_segments", f"장면 {told['described']} 설명")
    return {"perception": {"segments": {"described": told["described"]}}}


def assemble(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    ctx, asset = runtime.context, _asset(state)
    base = ctx.workdir / "perception"
    from privframe.core.contracts import IdentityAmbiguity, PersonGroup

    tracks = _tracks(ctx)
    grouped = _read(base / "persons.json")
    persons = [PersonGroup.model_validate(p) for p in grouped["persons"]]
    attributes = _read(base / "person_attributes.json")
    if _present_six(ctx) and (base / "person_attributes_more.json").exists():
        attributes = {**attributes, **_read(base / "person_attributes_more.json")}
    for person in persons:
        person.attributes = {**person.attributes, **(attributes.get(person.id) or {})}
    text_data = _read(base / "texts.json")
    text_tracks = [Track.model_validate(t) for t in text_data["tracks"]]
    texts = [TextItem.model_validate(t) for t in text_data["texts"]]
    descriptions = _read(base / "segment_descriptions.json")
    segments = _segments(ctx)
    for segment in segments:
        segment.description = descriptions.get(segment.id) or {}
        segment.label = str(segment.description.get("label_ko") or f"장면 {segment.id[1:]}")
    all_tracks = [*tracks, *text_tracks]
    checks = []
    if _checking(ctx):
        # the candidates as checked: one plate per object with its own characters, the ones left out recorded in
        # `checks`; every track stays in the understanding
        from privframe.core.video.perception import candidates

        plates, texts, checks = candidates.assemble(candidates.from_json(_read(base / "candidates.json"), tracks, text_tracks, texts))
    else:
        plates = [Plate(id=f"plate-{i}", tracks=[t.id]) for i, t in enumerate((t for t in tracks if t.kind == "plate"), start=1)]
    if not ctx.services.is_fixture("perception.ocr"):
        from privframe.core.video import perception

        perception.attach_text(all_tracks, persons, texts)
    understanding = VideoUnderstanding(
        segments=segments,
        tracks=all_tracks,
        persons=persons,
        texts=texts,
        plates=plates,
        checks=checks,
        ambiguities=[IdentityAmbiguity.model_validate(a) for a in grouped["ambiguities"]],
        summary_ko=" ".join(str(s.description.get("summary_ko", "")) for s in segments).strip(),
        provenance={slot: ctx.services.part(slot).candidate.id for slot in ("perception.face_detector", "perception.object_detector", "perception.tracker", "perception.ocr", "vlm.scene", "perception.candidate_check")},
        sample_interval=1.0 / max(float(ctx.services.param("perception.analysis_fps", 12)), 0.1),
    )
    if ctx.services.part("perception.plate_detector").candidate.adapter == "yolo-api":
        understanding.provenance["perception.plate_detector"] = ctx.services.part("perception.plate_detector").candidate.id
    if _linked(ctx):
        understanding.provenance["vlm.prompts"] = linked.VERSION
        understanding.provenance["vlm.person"] = ctx.services.part("vlm.person").candidate.id
        understanding.summary_ko = " ".join(s.description.get("scene_description", "") for s in segments).strip()
        records = _read(base / "linked_people.json")
        if _present_six(ctx):
            records.update(_read(base / "linked_more.json"))
        linked.initialize(understanding, _read(base / "linked_scenes.json"), records, attributes)
        _write(base / "linked_observations.json", understanding.linked_observations)
    path = ctx.workdir / "understanding.json"
    views.save(views.with_coverage(understanding, asset), path)
    return _publish_understanding(understanding, path, asset, announce=True)


def _publish_understanding(understanding: VideoUnderstanding, path: Path, asset: VideoAsset, *, announce: bool) -> dict[str, Any]:
    targets = [t.wire() for t in views.build_targets(understanding)]
    segments = [{"id": s.id, "start": round(s.start, 2), "end": round(s.end, 2), "label": s.label} for s in understanding.segments]
    summary = views.perception_summary(understanding)
    patch(perception=summary, segments=segments, targets=targets)
    note("understanding", "perceive/assemble", f"장면 {summary['scenes']} · 인물 {summary['people']} · 번호판 {summary['plates']} · 글자 {summary['texts']} (원본 시간 기준)")
    if announce:
        activity(f"사람 {summary['people']}명, 번호판 {summary['plates']}개, 글자 {summary['texts']}곳, 장면 {summary['scenes']}개를 찾았습니다.", "done")
    record = {"path": str(path), **summary, "ambiguities": len(understanding.ambiguities)}
    if understanding.linked_observations is not None and (understanding.ambiguities or understanding.linked_observations["identity_answers"]):
        # The main file serves the current case. A LangGraph checkpoint must keep
        # the identity decision as it stood at that instant, including retries/forks.
        revision = Path("perception") / "linked_identity" / (artifacts.key(understanding.model_dump()) + ".json")
        target = path.parent / revision
        target.parent.mkdir(exist_ok=True)
        if not target.exists():
            artifacts.place(path, target)
        record["identity_revision"] = str(revision)
    return {"understanding": record, "segments": segments, "targets": targets}


def route_identity(state: CaseState) -> Literal["await_identity", "intake"]:
    return "await_identity" if state["understanding"].get("ambiguities") else "intake"


def await_identity(state: CaseState, runtime: Ctx) -> Command[Literal["await_identity", "intake"]]:
    path = Path(state["understanding"]["path"])
    revision = state["understanding"].get("identity_revision")
    understanding = views.load(path.parent / revision if revision else path)
    question = views.identity_question(understanding)
    if question is None:
        return Command(goto="intake")
    answer = str(interrupt({"payload": "identity", "summary": f"같은 사람인지 확인 1건 ({question.candidates[0].target} · {question.candidates[1].target})", "identity": question.wire()}))
    if runtime.context.services.is_fixture("perception.face_embedding") and understanding.linked_observations is None:
        updated = runtime.context.services.fixture.apply_identity(understanding, question.id, answer)
    else:
        from privframe.core.video import perception

        updated = perception.apply_identity_answer(understanding, question.id, answer)
    if updated.linked_observations is not None:
        _write(path.parent / "perception" / "linked_observations.json", updated.linked_observations)
    views.save(views.with_coverage(updated, _asset(state)), path)
    question.status, question.answer = "answered", answer
    patch(identity=question.wire())
    update = _publish_understanding(updated, path, _asset(state), announce=False)
    return Command(update={**update, "identity": question.wire()}, goto="await_identity" if updated.ambiguities else "intake")


MAX_REPAIRS = 2  # times the output check may send a case back to the renderer


RENDER_STEPS = ["원본 디코드", "프레임 수정 · 재인코딩", "스트림 복사 · 마무리", "출력 검증"]


def _steps(active: int, detail: str | None = None) -> list[dict[str, Any]]:
    out = []
    for index, label in enumerate(RENDER_STEPS):
        step: dict[str, Any] = {"label": label, "state": "done" if index < active else "running" if index == active else "pending"}
        if detail and index == active - 1:
            step["detail"] = detail
        out.append(step)
    return out


def _decisions(state: CaseState) -> list[Decision]:
    return [Decision.model_validate(d) for d in state["plan"]["decisions"]]


def render_original(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    from privframe.core.video.render import encoder_for, render

    ctx, asset = runtime.context, _asset(state)
    understanding = _understanding(state)
    decisions = _decisions(state)
    regions = build_regions(understanding, decisions, views.timeline(asset, understanding), width=asset.meta.display_width, height=asset.meta.display_height)
    for frame, extra in regions_from_json(state.get("repairs") or {}).items():
        regions.setdefault(frame, []).extend(extra)
    _write(ctx.workdir / "regions.json", regions_to_json(regions))
    source = Path(asset.meta.path)
    stem = Path(asset.meta.filename).stem
    output = _dir(ctx, "output") / f"{stem}.privframe{source.suffix or '.mp4'}"
    encoder = encoder_for(ctx.services.part("render.encoder").candidate.id, asset.meta)
    round_number = state.get("repair_rounds", 0)
    activity("원본 스트림에 처리 결과를 입히고 있습니다." if not round_number else f"검증에서 드러난 자리를 더 가려 다시 렌더합니다 ({round_number}회차).")
    seen = {"step": -1}

    def progress(text: str, fraction: float) -> None:
        step = 0 if fraction < 0.05 else 1 if fraction < 0.95 else 2
        if step != seen["step"]:
            seen["step"] = step
            patch(renderSteps=_steps(step))
            note("render_progress", "render_original", text)

    result = render(asset.meta, output, regions, encoder, progress=progress)
    patch(renderSteps=_steps(3))
    info = {"path": str(output), "filename": output.name, "sizeBytes": result.size_bytes, "codec": f"{asset.meta.codec.upper()} {asset.meta.profile} · {result.codec_label}".strip(), "frames": result.frames, "modifiedFrames": result.modified_frames, "seconds": round(result.seconds, 1)}
    note("output", "render_original", f"{result.frames:,}프레임 중 {result.modified_frames:,}프레임 수정 · {result.codec_label} · {result.seconds:.1f}초")
    return {"output": info}


def verify_output(state: CaseState, runtime: Ctx) -> Command[Literal["render_original", "report"]]:
    from privframe.core.video.verify import passed, verify

    ctx, asset = runtime.context, _asset(state)
    understanding = _understanding(state)
    decisions = _decisions(state)
    timeline = views.timeline(asset, understanding)
    regions = regions_from_json(_read(ctx.workdir / "regions.json"))
    if ctx.services.is_fixture("perception.face_detector"):
        checker = ctx.services.fixture.checker(state.get("repair_rounds", 0), decisions, asset.meta.display_width, asset.meta.display_height)
    else:
        from privframe.core.video import perception

        checker = perception.output_checker(ctx.services.profile, asset, understanding, decisions, timeline)
    rows = verify(asset.meta, Path(state["output"]["path"]), regions, expected=expected_frames(understanding, decisions, timeline), checker=checker)
    wire = [r.wire() for r in rows]
    ok = passed(rows)
    good = sum(1 for r in rows if r.verdict != "fail")
    note("verification", "verify_output", " · ".join(f"{r.check}: {r.verdict}" for r in rows))
    rounds = state.get("repair_rounds", 0)
    leaks = list(checker.leaks) if checker is not None else []
    if leaks and rounds < MAX_REPAIRS:
        repairs = _repairs(leaks, decisions, timeline, asset, state.get("repairs") or {})
        frames = len({leak.frame for leak in leaks})
        activity(f"출력의 {frames}개 프레임에서 가려야 할 대상이 보여, 그 자리를 더 가려 다시 렌더합니다.", "warn")
        note("repairs", "verify_output", f"노출 {len(leaks)}곳 · {frames}프레임 → 보정 {rounds + 1}회차")
        patch(renderSteps=_steps(1))
        return Command(update={"verification": wire, "repairs": repairs, "repair_rounds": rounds + 1}, goto="render_original")
    patch(renderSteps=_steps(4, f"{good} / {len(rows)} 통과"))
    activity(f"출력 검증 {len(rows)}항목을 모두 통과했습니다." if ok else "출력 검증에 실패한 항목이 있습니다: " + ", ".join(r.check for r in rows if r.verdict == "fail"), "done" if ok else "warn")
    return Command(update={"verification": wire}, goto="report")


def _repairs(leaks: list[Any], decisions: list[Decision], timeline: Any, asset: VideoAsset, earlier: dict[str, list[list[Any]]]) -> dict[str, list[list[Any]]]:
    """Regions that cover what the output check still recognised, added to the ones already asked for. Each is
    held for the timeline's padding around the frames it was seen on."""
    by_id = {d.id: d for d in decisions}
    out = regions_from_json(earlier)
    width, height = asset.meta.display_width, asset.meta.display_height
    for leak in leaks:
        decision = by_id.get(leak.ref)
        if decision is None:
            continue
        x, y, w, h = scale_box(leak.box, SPATIAL_SCALE.get(decision.scope, 1.1) * 1.15, width, height)  # a little wider than a tracked box: this one is a single sighting
        region = Region(x, y, w, h, render_shape(decision), decision.id, STRENGTH.get(decision.scope, 1.0))
        first, last = max(0, leak.span[0]), min(timeline.count - 1, leak.span[1])
        while first > 0 and timeline.times[leak.span[0]] - timeline.times[first - 1] <= timeline.pad:
            first -= 1
        while last < timeline.count - 1 and timeline.times[last + 1] - timeline.times[leak.span[1]] <= timeline.pad:
            last += 1
        for frame in range(first, last + 1):
            out.setdefault(frame, []).append(region)
    return regions_to_json(out)
