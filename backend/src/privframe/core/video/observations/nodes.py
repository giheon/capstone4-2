"""Assemble scene, person and object observations and apply identity answers."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt

from privframe.core.contracts import Plate, TextItem, Track, VideoAsset, VideoUnderstanding
from privframe.core.contracts.state import CaseState
from privframe.core.infra import artifacts
from privframe.core.infra.runtime import CaseContext, activity, note, patch
from privframe.core.infra.steps import _read, _write
from privframe.core.video.analysis.person.nodes import _present_six
from privframe.core.video.analysis.text_plate.nodes import _checking
from privframe.core.video.api import asset_from_state as _asset
from privframe.core.video.observations import linked_observations as linked
from privframe.core.video.observations import understanding as views
from privframe.core.video.observations.access import _segments, _tracks
from privframe.core.video.observations.linked_observations import enabled as _linked


def assemble(state: CaseState, runtime: Runtime[CaseContext]) -> dict[str, Any]:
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
        from privframe.core.video.analysis.text_plate import candidates

        checked = candidates.from_json(_read(base / "candidates.json"), tracks, text_tracks, texts)
        all_tracks.extend(t for c in checked for t in c.supplemental)
        plates, texts, checks = candidates.assemble(checked)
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
        understanding.provenance["vlm.prompts"] = linked.prompt_version(ctx)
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


def await_identity(state: CaseState, runtime: Runtime[CaseContext]) -> Command[Literal["await_identity", "intake"]]:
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
