"""The case graph (design D4): one thread per video, from ingest to the report.

ingest → perceive (subgraph) → [await_identity] → legal_analyst ⇄ ask_user → plan → review_guide → await_review
→ auditor → [await_audit_confirm] → render_original → verify_output → report. When the output check finds
something that was to be redacted still showing, verify_output sends the case back to render_original with
the places to cover (at most MAX_REPAIRS times).

State holds what later steps and the user need, in the web contract's shape where the web app reads it; heavy
artifacts (tracks, regions, the output) stay on disk under the case directory and state keeps their paths.
Models, the corpus index and other services come from the runtime context, never from state.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.messages import HumanMessage
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt

from .util import write_json
from . import artifacts, knowledge, prompts, report as reporting, stages, understanding as views
from .agents import casework, casework_m1, planner
from .agents.analyst import AGENT, AnalystDeps, apply_answers, build_analyst
from .retrieval import OFF as retrieval_off
from .domain import (
    METHOD_LABEL,
    SHAPE_LABEL,
    Analysis,
    Decision,
    Finding,
    Keep,
    Plate,
    Question,
    Requirement,
    SegmentInfo,
    TextItem,
    Track,
    VideoAsset,
    VideoMeta,
    VideoUnderstanding,
    clip_ranges,
    facts_of,
    merge_ranges,
)
from .geometry import SPATIAL_SCALE, STRENGTH, Region, build_regions, expected_frames, regions_from_json, regions_to_json, render_shape, scale_box
from .runtime import CaseContext, activity, emit, note, patch
from .video import load_times, make_proxy, probe
from .vlm import Vision

MAX_REPAIRS = 2  # times the output check may send a case back to the renderer


def _merge_dict(left: dict | None, right: dict | None) -> dict:
    return {**(left or {}), **(right or {})}


class CaseState(TypedDict, total=False):
    upload: dict[str, Any]  # path, filename: the video is all the user gives
    video: dict[str, Any]  # VideoMeta, then VideoAsset once the proxy exists
    perception: Annotated[dict[str, Any], _merge_dict]  # per-step summaries of the perceive subgraph
    understanding: dict[str, Any]  # path and counts of the VideoUnderstanding artifact
    segments: list[dict[str, Any]]
    targets: list[dict[str, Any]]
    identity: dict[str, Any] | None
    intake: dict[str, Any] | None  # the people check before the analysis: its questions and whom it did not ask
    facts: list[dict[str, Any]]
    questions: list[dict[str, Any]]
    evidence: dict[str, dict[str, Any]]
    analyses: list[dict[str, Any]]
    requirements: list[dict[str, Any]]
    keeps: list[dict[str, Any]] | None  # rules r3: the targets the analyst leaves as they are, and why; None under other rules
    unresolved: list[dict[str, Any]]
    reeval: dict[str, Any] | None  # set when the user changed a fact during review
    plan: dict[str, Any]
    findings: list[dict[str, Any]]
    finding_fixes: dict[str, Any]
    audit_rounds: int
    edits: list[str]
    output: dict[str, Any]
    verification: list[dict[str, Any]]
    repairs: dict[str, list[list[Any]]]  # frame → extra regions the output check asked for
    repair_rounds: int
    report: dict[str, Any]


Ctx = Runtime[CaseContext]


def _dir(ctx: CaseContext, name: str) -> Path:
    path = ctx.workdir / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write(path: Path, value: Any) -> None:
    """Write a JSON file by replacing it, so a file that another case or the artifact store shares is never
    changed in place."""
    write_json(path, value)


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _asset(state: CaseState) -> VideoAsset:
    return VideoAsset.model_validate(state["video"])


def _understanding(state: CaseState) -> VideoUnderstanding:
    """The case's video understanding with its coverage filled in (an artifact written before coverage was
    stored gets it here, once)."""
    path = Path(state["understanding"]["path"])
    understanding = views.load(path)
    if not understanding.visible and understanding.tracks:
        views.save(views.with_coverage(understanding, _asset(state)), path)
    return understanding


# ---------- steps whose results are kept ----------

STEP_VERSION = 3  # raise when a step's output format or meaning changes, so stored results are not reused
STATE_VERSION = 5  # raise when what a checkpoint holds changes, so a run is not continued from an older run's state (4: the people check, 5: keeps)


# A part that was added after results had been stored says nothing in a step key while it is at the choice
# those results were made with, so they are still found (the first instructions to the vision models).
KEY_SILENT = {("vlm.prompts", "v0")}


def _sig(ctx: CaseContext, *slots: str) -> list[str]:
    """What identifies the chosen candidate of each part, for a step key."""
    out = []
    for slot in slots:
        candidate = ctx.services.part(slot).candidate
        if (slot, candidate.id) not in KEY_SILENT:
            out.append(f"{slot}={candidate.id}|{candidate.adapter}|{candidate.ref}")
    return out


def _inputs(ctx: CaseContext, node: str) -> list[Any]:
    """The parts and parameters a step's result depends on (core/stages.py), as they are in this run."""
    step = stages.STEPS[node]
    return [_sig(ctx, *step.slots), [float(ctx.services.param(name)) for name in step.params]]


def _step(ctx: CaseContext, step: str, key: str, files: list[str], compute: Any, *, node: str | None = None, keep: Any = None) -> dict[str, Any]:
    """Run one step, or take its stored result when the same step was already computed from the same inputs
    (core/artifacts.py), unless this run computes everything again (`ctx.reuse`). `compute()` writes `files`
    under the case directory and returns the state update; `keep(update)` can refuse to store a result that
    should be computed again next time (a failed model call)."""
    store = ctx.artifacts
    if store is not None:
        hit = store.restore(step, key, ctx.workdir) if ctx.reuse else None
        if hit is not None:
            cost = float(hit.get("costUsd") or 0.0)
            spent = f" · ${cost:.4f}" if cost else ""
            emit("state", channel="reuse", writer=node or f"perceive/{step}", summary=f"같은 입력 · 같은 부품으로 계산한 결과를 재사용 (처음 계산 {hit['seconds']:.1f}초{spent})", step=step, key=key, savedSec=hit["seconds"], savedCostUsd=cost, source=hit.get("source"))
            return hit["update"]
        for name in files:
            (ctx.workdir / name).unlink(missing_ok=True)  # never write over a file another case may share
    started, spent_before = time.perf_counter(), ctx.services.cost.spent
    update = compute()
    if store is not None and (keep is None or keep(update)):
        # steps of one case run side by side, so a model call of another step can land in this figure; the
        # stored cost is what the case spent while this step ran
        store.store(step, key, ctx.workdir, files, update, time.perf_counter() - started, ctx.case_id, cost_usd=ctx.services.cost.spent - spent_before)
    return update


# ---------- ingest ----------


def ingest(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    ctx = runtime.context
    upload = state["upload"]
    meta, pts = probe(Path(upload["path"]), upload.get("filename"))
    _write(ctx.workdir / "pts.json", pts)
    activity("원본을 수정하지 않고 보존했고, 영상의 형식을 읽었습니다.")
    rate = "가변 프레임레이트" if meta.vfr else f"{meta.avg_frame_rate} fps"
    note("video", "ingest", f"원본 보존 · {meta.display_width}×{meta.display_height} · {meta.frame_count:,}프레임 · {rate} · {meta.codec} {meta.profile} · 오디오 {meta.audio}")
    return {"video": {"meta": meta.model_dump()}, "facts": []}  # what is known comes from the video and the user's answers


# ---------- perceive subgraph ----------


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
    key = artifacts.key(STEP_VERSION, "make_proxy", meta.sha256, _inputs(ctx, "perceive/make_proxy"))

    def compute() -> dict[str, Any]:
        return {"proxy": make_proxy(meta, _read(ctx.workdir / "pts.json"), ctx.workdir / "proxy.mp4", short_side).model_dump()}

    from .domain import Proxy

    proxy = Proxy.model_validate(_step(ctx, "make_proxy", key, ["proxy.mp4"], compute)["proxy"])
    asset = VideoAsset(meta=meta, proxy=proxy, pts_path=str(ctx.workdir / "pts.json"))
    same = "원본과 동일" if proxy.pts_identical else "프레임 순번으로 대응"
    note("pts_map", "perceive/make_proxy", f"프록시 {proxy.width}×{proxy.height} · {proxy.frame_count:,}프레임 · PTS {same}")
    activity("분석용 축소 사본을 만들었습니다. 프레임 수가 원본과 같습니다.")
    return {"video": asset.model_dump(), "perception": {"proxy": {"width": proxy.width, "height": proxy.height, "pts_identical": proxy.pts_identical, "key": key}}}


def detect_track(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    ctx, asset = runtime.context, _asset(state)
    services = ctx.services
    key = artifacts.key(STEP_VERSION, "detect_track", state["perception"]["proxy"]["key"], _inputs(ctx, "perceive/detect_track"))

    def compute() -> dict[str, Any]:
        times = load_times(asset)
        out = _dir(ctx, "perception")
        if services.is_fixture("perception.face_detector"):
            segments, tracks = services.fixture.tracks(asset, times)
        else:
            from . import perception

            segments = perception.find_segments(asset, times, services.profile)
            tracks = perception.detect_and_track(asset, times, segments, services.profile)
        _write(out / "segments.json", [s.model_dump() for s in segments])
        _write(out / "tracks.json", [t.model_dump() for t in tracks])
        return {"segments": len(segments), **{kind: sum(1 for t in tracks if t.kind == kind) for kind in ("face", "person", "plate")}}

    counts = _step(ctx, "detect_track", key, ["perception/segments.json", "perception/tracks.json"], compute)
    note("tracks", "perceive/detect_track", f"장면 {counts['segments']} · 얼굴 {counts['face']} · 전신 {counts['person']} · 번호판 {counts['plate']} 트랙")
    activity(f"장면 {counts['segments']}개에서 얼굴 {counts['face']}개, 사람 {counts['person']}명, 번호판 {counts['plate']}개의 움직임을 따라갔습니다.")
    return {"perception": {"detect": {**counts, "key": key}}}


def _tracks(ctx: CaseContext) -> list[Track]:
    return [Track.model_validate(t) for t in _read(ctx.workdir / "perception" / "tracks.json")]


def _segments(ctx: CaseContext) -> list[SegmentInfo]:
    return [SegmentInfo.model_validate(s) for s in _read(ctx.workdir / "perception" / "segments.json")]


def group_identities(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    ctx, asset = runtime.context, _asset(state)
    services = ctx.services
    key = artifacts.key(STEP_VERSION, "group_identities", state["perception"]["detect"]["key"], _inputs(ctx, "perceive/group_identities"))

    def compute() -> dict[str, Any]:
        tracks = _tracks(ctx)
        if services.is_fixture("perception.face_embedding"):
            persons, ambiguities = services.fixture.persons(tracks)
        else:
            from . import perception

            persons, ambiguities = perception.group_identities(asset, tracks, services.profile)
        _write(ctx.workdir / "perception" / "persons.json", {"persons": [p.model_dump() for p in persons], "ambiguities": [a.model_dump() for a in ambiguities]})
        return {"count": len(persons), "uncertain": len(ambiguities)}

    found = _step(ctx, "group_identities", key, ["perception/persons.json"], compute)
    note("person_groups", "perceive/group_identities", f"인물 {found['count']} · 불확실한 묶음 {found['uncertain']}")
    return {"perception": {"persons": {**found, "key": key}}}


def describe_persons(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    ctx, asset = runtime.context, _asset(state)
    key = artifacts.key(STEP_VERSION, "describe_persons", state["perception"]["persons"]["key"], _inputs(ctx, "perceive/describe_persons"))

    def compute() -> dict[str, Any]:
        from .domain import PersonGroup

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


SIX, ALL_AT_MOST = 6, 12  # people described: six present ones, and no more than twelve in all


def _present_six(ctx: CaseContext) -> bool:
    return ctx.services.part("vlm.person_scope").candidate.id == "present6"


def describe_more(persons: list[Any], first: dict[str, Any], describe: Any) -> dict[str, Any]:
    """The people to describe besides the first ones, most prominent first: none unless a face on a poster or a
    screen took one of the places; then the next until six present people (or unclear ones) are described, and no
    more than twelve in all. `describe(person)` gives a description."""
    counted = sum(1 for a in first.values() if (a or {}).get("depiction") != "printed_or_screen")
    more: dict[str, Any] = {}
    if counted == len(first):
        return more
    for person in persons:
        if counted >= SIX or len(first) + len(more) >= ALL_AT_MOST:
            break
        if person.id in first:
            continue
        more[person.id] = describe(person)
        counted += (more[person.id] or {}).get("depiction") != "printed_or_screen"
    return more


def describe_more_persons(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    """When the vision model took some of the six most prominent people for faces on a poster or a screen, the next
    people are described too, until six present ones are (part vlm.person_scope = present6). The first six
    descriptions are kept as they are; only what was missing is added."""
    ctx, asset = runtime.context, _asset(state)
    if not _present_six(ctx):
        return {"perception": {"more_persons": {"described": 0}}}
    key = artifacts.key(STEP_VERSION, "describe_more_persons", state["perception"]["person_attributes"]["key"], _inputs(ctx, "perceive/describe_more_persons"))

    def compute() -> dict[str, Any]:
        from .domain import PersonGroup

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


def ocr(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    ctx, asset = runtime.context, _asset(state)
    services = ctx.services
    key = artifacts.key(STEP_VERSION, "ocr", state["perception"]["detect"]["key"], _inputs(ctx, "perceive/ocr"))

    def compute() -> dict[str, Any]:
        times = load_times(asset)
        if services.is_fixture("perception.ocr"):
            text_tracks, texts = services.fixture.texts(asset, times)
        else:
            from . import perception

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
    from .perception import candidates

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
    from .domain import IdentityAmbiguity, PersonGroup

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
        from .perception import candidates

        plates, texts, checks = candidates.assemble(candidates.from_json(_read(base / "candidates.json"), tracks, text_tracks, texts))
    else:
        plates = [Plate(id=f"plate-{i}", tracks=[t.id]) for i, t in enumerate((t for t in tracks if t.kind == "plate"), start=1)]
    if not ctx.services.is_fixture("perception.ocr"):
        from . import perception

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
    return {"understanding": {"path": str(path), **summary, "ambiguities": len(understanding.ambiguities)}, "segments": segments, "targets": targets}


def build_perceive() -> Any:
    graph = StateGraph(CaseState, context_schema=CaseContext)
    graph.add_node("ingest_probe", ingest_probe)
    graph.add_node("make_proxy", proxy_step)
    graph.add_node("detect_track", detect_track)
    graph.add_node("group_identities", group_identities)
    graph.add_node("describe_persons", describe_persons)
    graph.add_node("describe_more_persons", describe_more_persons)
    graph.add_node("ocr", ocr)
    graph.add_node("describe_segments", describe_segments)
    graph.add_node("check_candidates", check_candidates)
    graph.add_node("assemble", assemble)
    graph.add_edge(START, "ingest_probe")
    graph.add_edge("ingest_probe", "make_proxy")
    graph.add_edge("make_proxy", "detect_track")
    graph.add_edge("detect_track", "group_identities")
    graph.add_edge("detect_track", "ocr")
    graph.add_edge("detect_track", "describe_segments")
    graph.add_edge("group_identities", "describe_persons")
    graph.add_edge("ocr", "check_candidates")
    graph.add_edge("describe_persons", "describe_more_persons")
    graph.add_edge(["describe_more_persons", "check_candidates", "describe_segments"], "assemble")
    graph.add_edge("assemble", END)
    return graph.compile()


# ---------- identity confirmation ----------


def route_identity(state: CaseState) -> Literal["await_identity", "intake"]:
    return "await_identity" if state["understanding"].get("ambiguities") else "intake"


def await_identity(state: CaseState, runtime: Ctx) -> Command[Literal["await_identity", "intake"]]:
    path = Path(state["understanding"]["path"])
    understanding = views.load(path)
    question = views.identity_question(understanding)
    if question is None:
        return Command(goto="intake")
    answer = str(interrupt({"payload": "identity", "summary": f"같은 사람인지 확인 1건 ({question.candidates[0].target} · {question.candidates[1].target})", "identity": question.wire()}))
    if runtime.context.services.is_fixture("perception.face_embedding"):
        updated = runtime.context.services.fixture.apply_identity(understanding, question.id, answer)
    else:
        from . import perception

        updated = perception.apply_identity_answer(understanding, question.id, answer)
    views.save(views.with_coverage(updated, _asset(state)), path)
    question.status, question.answer = "answered", answer
    patch(identity=question.wire())
    update = _publish_understanding(updated, path, _asset(state), announce=False)
    return Command(update={**update, "identity": question.wire()}, goto="await_identity" if updated.ambiguities else "intake")


# ---------- the people check before the analysis (part analyst.intake; core/intake.py) ----------


def intake_step(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    """Whom to ask who they are and whether they agreed to this use, and the questions. Its own node, apart from
    the one that waits for the answers: a node runs again from its start when the graph resumes, and the choice of
    whom to ask (a model call when many people are present) must not be made twice."""
    ctx = runtime.context
    if ctx.services.part("analyst.intake").candidate.id == "off":
        return {"intake": None}
    from . import intake

    found = intake.prepare(_understanding(state), _asset(state), ctx.services, start=len(state.get("questions") or []))
    detail = found["detail"]
    patch(intake=detail)
    others = " · ".join(f"{o['target']}({o['reason'][:24]})" for o in detail["others"]) or "없음"
    note("intake", "intake", f"물을 사람 {len(detail['asked'])}명({', '.join(detail['asked']) or '없음'}) · 묻지 않는 사람: {others} · 고른 방법 {detail['how']}")
    return {"intake": found}


def await_intake(state: CaseState, runtime: Ctx) -> Command[Literal["legal_analyst"]]:
    """Ask the two cards at once and file every answer as a fact (one row, one question, one fact)."""
    from .domain import Question

    found = state.get("intake") or {}
    asked = found.get("questions") or []
    if not asked:
        return Command(goto="legal_analyst")
    people = len(found["detail"]["asked"])
    answers = interrupt({"payload": "questions", "summary": f"사람 확인 {people}명 (누구인지 · 이번 이용에 대한 동의)", "questions": asked, "removed": []})
    answered, facts = apply_answers([Question.model_validate(q) for q in asked], dict(answers or {}))
    mine = {q.id for q in answered}
    questions = [*(q for q in state.get("questions") or [] if q["id"] not in mine), *(q.wire() for q in answered)]
    keys = {f.key for f in facts}
    facts_now = [*(f for f in state.get("facts") or [] if f["key"] not in keys), *(f.wire() for f in facts)]
    patch(questions=questions, facts=facts_now)
    note("facts", "await_intake", " · ".join(f"{f.key}={f.value}" for f in facts) or "새 사실 없음 (모두 나중에)")
    return Command(update={"questions": questions, "facts": facts_now}, goto="legal_analyst")


# ---------- legal analyst (what the analyst is told: core/prompts.py §2) ----------


def _brief(state: CaseState, understanding: VideoUnderstanding, facts: list[dict[str, Any]], seed: knowledge.Seed, services: Any) -> str:
    asset = _asset(state)
    limits = {name: int(services.param(f"analyst.{name}", default)) for name, default in (("max_tool_calls", 25), ("max_searches", 12), ("max_question_rounds", 2), ("max_questions", 6))}
    parts = [
        views.observation_text(understanding, state["targets"], asset.meta.duration_s),
        # what the video shows is in the observation above; this is only what the user was asked and answered
        prompts.BASELINE_BRIEF_FACTS.format(facts="\n".join(prompts.BASELINE_BRIEF_FACT.format(key=f["key"], value=f["value"], label=f["valueLabel"], question=f["questionId"]) for f in facts) or prompts.BASELINE_BRIEF_NO_FACTS),
        prompts.BASELINE_BRIEF_VOCABULARY.format(vocabulary=knowledge.fact_vocabulary()),
        prompts.BASELINE_BRIEF_BUDGET.format(
            tools=limits["max_tool_calls"], rounds=limits["max_question_rounds"], questions=limits["max_questions"],
            searches=(prompts.BASELINE_BRIEF_SEARCHES if services.part("rag.results").candidate.id == "excerpt-v0" else prompts.BASELINE_BRIEF_QUERIES).format(limit=limits["max_searches"]),
        ),
    ]
    parts.append(prompts.BASELINE_BRIEF_SEED.format(seed=seed.as_prompt()) if seed.evidence else prompts.BASELINE_BRIEF_NO_SEED)
    reeval = state.get("reeval")
    if reeval:
        previous = "\n".join(f"- {a['id']} [{a['applicability']}] {a['question']} (의존 사실: {', '.join(a['dependsOn']) or '없음'})" for a in state.get("analyses") or [])
        requirements = "\n".join(f"- {r['id']} {r['statement']} (대상 {', '.join(r['targets'])})" for r in state.get("requirements") or [])
        parts.append(prompts.BASELINE_BRIEF_REEVAL.format(reason=reeval["reason"], previous=previous or "- 없음", requirements=requirements or "- 없음"))
    return "\n\n".join(parts)


def _casework_brief(state: CaseState, understanding: VideoUnderstanding, facts: list[dict[str, Any]], services: Any, searching: bool) -> str:
    """The first message of the casework structure (design 25 §25.4.2): the observation with what was measured
    apart from what was estimated, what the user has answered, and the budgets. Nothing about the law."""
    asset = _asset(state)
    limit = lambda name, default: int(services.param(f"analyst.{name}", default))  # noqa: E731
    parts = [
        views.observation_text_v1(understanding, state["targets"], asset.meta.duration_s),
        prompts.SINGLE_BRIEF_FACTS.format(facts="\n".join(prompts.SINGLE_BRIEF_FACT.format(question=f["questionId"], key=f["key"], value=f["value"], label=f["valueLabel"]) for f in facts) or prompts.SINGLE_BRIEF_NO_FACTS) + _intake_note(state, services.part("analyst.rules").candidate.id),
        prompts.SINGLE_BRIEF_BUDGET.format(
            search=prompts.SINGLE_BRIEF_SEARCH_BUDGET.format(queries=limit("max_searches", 12), chunks=limit("max_chunks", 60)) if searching else "",
            rounds=limit("max_question_rounds", 3), free=casework.FREE_QUESTIONS, tools=limit("max_tool_calls", 25),
        ),
    ]
    reeval = state.get("reeval")
    if reeval:
        previous = "\n".join(f"- {a['id']} [{a['applicability']}] {a['question']} (기대는 질문: {', '.join(a.get('dependsOnQuestions') or a.get('dependsOn') or []) or '없음'})" for a in state.get("analyses") or [])
        requirements = "\n".join([*(f"- {r['id']} {r['statement']} (대상 {', '.join(r['targets'])} · {r['scope']})" for r in state.get("requirements") or []),
                                  *(f"- 유지 {k['target']}: {k['reason']} (기대는 분석 {', '.join(k['analyses']) or '없음'})" for k in state.get("keeps") or [])])  # fmt: skip
        parts.append(prompts.SINGLE_BRIEF_REEVAL.format(reason=reeval["reason"], previous=previous or "- 없음", requirements=requirements or "- 없음"))
    return "\n\n".join(parts)


def _intake_note(state: CaseState, rules: str = "r2") -> str:
    """After the facts, when the people check asked some: that consent is a fact and its effect the analyst's to judge,
    and who was not asked. Nothing is added when there was no people check, so measured first messages stay as they were.
    Rules r5p quote the card's consent question, which the analyst does not otherwise see (design 32)."""
    from .intake import is_intake

    if not any(is_intake(q) and q.get("status") == "answered" for q in state.get("questions") or []):
        return ""
    others = ((state.get("intake") or {}).get("detail") or {}).get("others") or []
    unasked = prompts.SINGLE_BRIEF_INTAKE_UNASKED.format(people=", ".join(o["target"] for o in others)) if others else ""
    note = prompts.SINGLE_BRIEF_INTAKE_NOTE_R5P if rules == "r5p" else prompts.SINGLE_BRIEF_INTAKE_NOTE
    return "\n" + note.format(unasked=unasked)


def legal_analyst(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    ctx = runtime.context
    services, asset = ctx.services, _asset(state)
    understanding = _understanding(state)
    facts = state.get("facts") or []
    if casework_m1.is_mission(services.part("analyst.rules").candidate.id):  # rules m1 · m2a · m2b have their own path and run as nothing else (design 35 §5.1, 37)
        casework_m1.check_supported(services)
        return _legal_casework_m1(state, ctx, understanding, facts)
    if services.part("analyst.structure").candidate.id in casework.STRUCTURES:
        return _legal_casework(state, ctx, understanding, facts)
    searching = services.part("rag.retrieval").candidate.id != retrieval_off  # "none" = the run without RAG: no search, no seed
    seeded = searching and services.part("rag.seed").candidate.id != "disabled"
    seed = knowledge.load_seed(services.store) if seeded else knowledge.Seed([], {}, [])
    reeval = state.get("reeval")
    deps = AnalystDeps(
        services=services,
        understanding=understanding,
        asset=asset,
        vision=Vision(services, asset),
        targets=state["targets"],
        times=load_times(asset),
        allow_questions=not reeval,
        search=searching,
    )
    evidence = {**(state.get("evidence") or {}), **{e["id"]: e for e in seed.evidence}}
    limit = 4 * int(services.param("analyst.max_tool_calls", 25)) + 60
    result = build_analyst(deps).invoke(
        {"messages": [HumanMessage(_brief(state, understanding, facts, seed, services) + ("" if searching else prompts.BASELINE_NO_RETRIEVAL_NOTE))], "evidence": evidence, "facts": facts, "questions": state.get("questions") or []},
        {"recursion_limit": limit},
    )
    evidence = result.get("evidence") or evidence
    analyses, requirements, unresolved = _to_contract(result.get("result") or {}, evidence, state["targets"], understanding, views.timeline(asset, understanding))
    facts, questions = result.get("facts") or facts, result.get("questions") or []
    patch(facts=facts, questions=questions, analyses=analyses, requirements=requirements)
    applies = sum(1 for a in analyses if a["applicability"] == "applies")
    uncertain = sum(1 for a in analyses if a["applicability"] == "uncertain")
    note("analyses", AGENT, f"분석 {len(analyses)}건 · 적용 {applies} · 불확실 {uncertain}")
    note("requirements", AGENT, " · ".join(r["id"] for r in requirements) or "요건 없음")
    activity(f"보호 요건 {len(requirements)}건을 정리했습니다." if not reeval else f"바뀐 사실을 반영해 다시 평가했습니다. 보호 요건 {len(requirements)}건.", "done")
    return {"facts": facts, "questions": questions, "evidence": evidence, "analyses": analyses, "requirements": requirements, "keeps": None, "unresolved": unresolved, "reeval": None}


def _legal_casework_m1(state: CaseState, ctx: CaseContext, understanding: VideoUnderstanding, facts: list[dict[str, Any]]) -> dict[str, Any]:
    """The legal analysis under rules m1 (design 35): the user's mission-style prompt, with code that sends the agent
    facts only and checks the form of what it asks and submits (core/agents/casework_m1.py). A run whose analysis
    does not finish fails here: nothing is masked in its place. Every accepted submission is kept as it was
    submitted beside the case (analyst/m1-submissions.json); a re-evaluation is shown the last one whole."""
    services, asset = ctx.services, _asset(state)
    reeval = state.get("reeval")
    deps = AnalystDeps(services=services, understanding=understanding, asset=asset, vision=Vision(services, asset), targets=state["targets"], times=load_times(asset), allow_questions=not reeval, search=True)
    evidence = dict(state.get("evidence") or {})
    kept = ctx.workdir / "analyst" / "m1-submissions.json"
    earlier = _read(kept) if kept.exists() else []
    asking = deps.allow_questions and services.part("agent.questions").candidate.id != "disabled"
    first = casework_m1.brief(state, understanding, services, asset.meta.duration_s, asking=asking, previous=earlier[-1] if earlier else None)
    limit = 4 * int(services.param("analyst.max_tool_calls", 25)) + 60
    result = casework_m1.build_analyst(deps).invoke({"messages": [HumanMessage(first)], "evidence": evidence, "facts": facts, "questions": state.get("questions") or []}, {"recursion_limit": limit})
    submission = result.get("result") or {}
    facts, questions = result.get("facts") or facts, result.get("questions") or []
    if submission.get("failed") or not submission.get("analyses"):
        patch(facts=facts, questions=questions)  # what was asked and answered stays on the screen of the failed run
        activity("법적 분석이 완료되지 않았습니다. 다시 분석해야 합니다.", "warn")
        raise casework_m1.AnalysisFailed(submission.get("failed") or "접수된 제출이 없습니다.")
    evidence = result.get("evidence") or evidence
    kept.parent.mkdir(parents=True, exist_ok=True)
    _write(kept, [*earlier, submission])
    rules = casework_m1.rules_of(services)
    analyses, requirements, keeps, unresolved = casework_m1.to_contract(submission, evidence, understanding, views.timeline(asset, understanding), questions, limits_used=rules.limits)
    patch(facts=facts, questions=questions, analyses=analyses, requirements=requirements, keeps=keeps)
    if rules.limits:
        uncertain = sum(1 for a in analyses if a.get("applicability") == "uncertain")
        note("analyses", AGENT, f"분석 {len(analyses)}건 · 해소하지 못한 불확실성이 연결된 것 {uncertain}")
    else:  # rules m2b: no limits, nothing is classified as uncertain (design 37)
        note("analyses", AGENT, f"분석 {len(analyses)}건")
    note("requirements", AGENT, " · ".join(f"{r['id']}({r['necessity']})" for r in requirements) or "모자이크 없음")
    note("keeps", AGENT, " · ".join(k["target"] for k in keeps) or "유지 없음")
    activity(f"대상별 처리 판단을 정리했습니다(모자이크 {len(requirements)}건 · 유지 {len(keeps)}건)." if not reeval else f"바뀐 답변을 반영해 다시 평가했습니다(모자이크 {len(requirements)}건 · 유지 {len(keeps)}건).", "done")
    return {"facts": facts, "questions": questions, "evidence": evidence, "analyses": analyses, "requirements": requirements, "keeps": keeps, "unresolved": unresolved, "reeval": None}


def _legal_casework(state: CaseState, ctx: CaseContext, understanding: VideoUnderstanding, facts: list[dict[str, Any]]) -> dict[str, Any]:
    """The legal analysis in the casework structure: nothing is given in advance (no seed, no patterns, no fact
    keys), and the agent's submission is checked against the conditions in core/agents/casework.py."""
    services, asset = ctx.services, _asset(state)
    searching = services.part("rag.retrieval").candidate.id != retrieval_off
    reeval = state.get("reeval")
    deps = AnalystDeps(services=services, understanding=understanding, asset=asset, vision=Vision(services, asset), targets=state["targets"], times=load_times(asset), allow_questions=not reeval, search=searching)
    evidence = dict(state.get("evidence") or {})
    limit = 4 * int(services.param("analyst.max_tool_calls", 25)) + 60
    result = casework.build_analyst(deps).invoke(
        {"messages": [HumanMessage(_casework_brief(state, understanding, facts, services, searching))], "evidence": evidence, "facts": facts, "questions": state.get("questions") or []},
        {"recursion_limit": limit},
    )
    evidence = result.get("evidence") or evidence
    facts, questions = result.get("facts") or facts, result.get("questions") or []
    two_layers = casework.rules_of(deps) in casework.TWO_LAYERS
    analyses, requirements, unresolved, keeps = _to_contract_casework(result.get("result") or {}, evidence, state["targets"], understanding, views.timeline(asset, understanding), questions, two_layers=two_layers)
    patch(facts=facts, questions=questions, analyses=analyses, requirements=requirements, **({"keeps": keeps} if two_layers else {}))
    applies = sum(1 for a in analyses if a["applicability"] == "applies")
    uncertain = sum(1 for a in analyses if a["applicability"] == "uncertain")
    note("analyses", AGENT, f"분석 {len(analyses)}건 · 적용 {applies} · 불확실 {uncertain}")
    note("requirements", AGENT, " · ".join(r["id"] for r in requirements) or "요건 없음")
    if two_layers:
        note("keeps", AGENT, " · ".join(k["target"] for k in keeps) or "유지 없음")
    activity(f"보호 요건 {len(requirements)}건을 정리했습니다." if not reeval else f"바뀐 답을 반영해 다시 평가했습니다. 보호 요건 {len(requirements)}건.", "done")
    return {"facts": facts, "questions": questions, "evidence": evidence, "analyses": analyses, "requirements": requirements, "keeps": keeps if two_layers else None, "unresolved": unresolved, "reeval": None}


def _to_contract_casework(result: dict[str, Any], evidence: dict[str, dict[str, Any]], targets: list[dict[str, Any]], understanding: VideoUnderstanding, timeline: Any,
                          questions: list[dict[str, Any]], *, two_layers: bool = False) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:  # fmt: skip
    """The casework submission in the web contract's shape. Every citation says how it is used (a contrary or
    distinguished authority is not a basis) and carries the comparison of a judgment with this case; a
    requirement keeps the cues behind its range. Under rules r3 the targets left as they are come as keeps (with
    the analyses they rest on). A run without a usable submission is covered conservatively."""
    unresolved = list(result.get("unresolved") or [])
    analyses_in, requirements_in = result.get("analyses") or [], result.get("requirements") or []
    if result.get("forced") or not analyses_in:
        personal = [t for t in targets if t["personal"] and t["ranges"]]
        analyses_in = [{"id": "A-0", "question_of_law": "법적 분석을 끝내지 못했을 때의 보수적 처리", "applicability": "uncertain", "reasoning_ko": "분석이 예산 안에 완료되지 않아 근거를 확정하지 못했습니다.", "authorities": [], "affected_targets": [t["id"] for t in personal], "depends_on_questions": [], "conservative_assumption": "개인을 알아볼 수 있는 모든 대상을 식별할 수 없게 처리"}]
        scope_of = {"person": "face", "text": "text", "plate": "plate"}
        requirements_in = [{"id": f"REQ-{i}", "statement_ko": f"분석이 완료되지 않아 {t['label']}을(를) 보수적으로 식별할 수 없게 처리 (불확실)", "targets": [t["id"]], "scope": scope_of[t["kind"]] if t["kind"] != "person" or planner.visible_ranges(understanding, t["id"], "face") else "body", "time_ranges": None, "derived_from_analysis_ids": ["A-0"], "cues": [], "evidence_ids": []} for i, t in enumerate(personal, start=1)]
        unresolved.append({"item": "법적 분석 미완료", "assumption": "개인을 알아볼 수 있는 모든 대상을 처리"})
    key_of = {q["id"]: q["factKey"] for q in questions}

    def cite(authority: dict[str, Any]) -> dict[str, Any] | None:
        item = evidence.get(authority["evidence_id"])
        if item is None:
            return None
        citation = knowledge.citation_of(item)
        comparison = authority.get("comparison")
        if comparison:
            comparison = {"issue": comparison.get("issue_ko", ""), "holding": comparison.get("holding_ko", ""), "facts": comparison.get("material_facts_ko", ""), "same": comparison.get("same_ko", ""), "different": comparison.get("different_ko", ""), "quote": comparison.get("quote", "")}
        return citation.model_copy(update={"use": authority.get("use") or "supports", "note": authority.get("note_ko") or None, "comparison": comparison or None}).wire()

    analyses = []
    for item in analyses_in:
        reasoning = item["reasoning_ko"] + (f" (보수적 가정: {item['conservative_assumption']})" if item.get("conservative_assumption") else "")
        citations = [c for c in (cite(a) for a in item.get("authorities") or []) if c]
        asked = [q for q in item.get("depends_on_questions") or [] if q in key_of]
        wire = Analysis(id=item["id"], question=item["question_of_law"], applicability=item["applicability"], reasoning=reasoning, depends_on=[key_of[q] for q in asked], targets=item.get("affected_targets", []), depends_on_questions=asked).wire()
        analyses.append({**wire, "citations": citations})
    by_id = {a["id"]: a for a in analyses_in}
    requirements = []
    for item in requirements_in:
        visible = merge_ranges([r for target in item["targets"] for r in planner.visible_ranges(understanding, target, item["scope"])])
        stated = [(float(a), float(b)) for a, b in item.get("time_ranges") or []]
        ranges = clip_ranges(timeline.snap(stated, visible), visible) if stated else visible
        cited = item.get("evidence_ids") or [a["evidence_id"] for source in item["derived_from_analysis_ids"] for a in (by_id.get(source) or {}).get("authorities", []) if a.get("use") == "supports"]
        citations = [c.model_copy(update={"use": "supports"}).wire() for c in knowledge.citations_for(cited, evidence)]
        wire = Requirement(id=item["id"], statement=item["statement_ko"], targets=item["targets"], ranges=ranges, derived_from=item["derived_from_analysis_ids"], scope=item["scope"], cues=[str(c) for c in item.get("cues") or []]).wire()
        requirements.append({**wire, "citations": citations})
    known = {a["id"] for a in analyses}
    keeps = [Keep(target=k["target"], analyses=[a for a in k.get("analysis_ids") or [] if a in known], reason=k.get("reason_ko") or "").wire() for k in (result.get("keeps") or [] if two_layers else [])]
    return analyses, requirements, unresolved, keeps


def _to_contract(result: dict[str, Any], evidence: dict[str, dict[str, Any]], targets: list[dict[str, Any]], understanding: VideoUnderstanding, timeline: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """The agent's submission in the web contract's shape. A run that ended without a usable submission gets
    conservative requirements for everything personal, marked uncertain."""
    unresolved = list(result.get("unresolved") or [])
    analyses_in, requirements_in = result.get("analyses") or [], result.get("requirements") or []
    if result.get("forced") or not analyses_in:
        personal = [t for t in targets if t["personal"] and t["ranges"]]
        analyses_in = [{"id": "A-0", "question_of_law": "법적 분석을 끝내지 못했을 때의 보수적 처리", "applicability": "uncertain", "reasoning_ko": "분석이 예산 안에 완료되지 않아 근거를 확정하지 못했습니다.", "evidence_ids": [], "affected_targets": [t["id"] for t in personal], "depends_on_facts": [], "conservative_assumption": "개인을 알아볼 수 있는 모든 대상을 식별할 수 없게 처리"}]
        scope_of = {"person": "face", "text": "text", "plate": "plate"}
        requirements_in = [{"id": f"REQ-{i}", "statement_ko": f"분석이 완료되지 않아 {t['label']}을(를) 보수적으로 식별할 수 없게 처리 (불확실)", "targets": [t["id"]], "scope": scope_of[t["kind"]], "time_ranges": None, "derived_from_analysis_ids": ["A-0"], "evidence_ids": []} for i, t in enumerate(personal, start=1)]
        unresolved.append({"item": "법적 분석 미완료", "assumption": "개인을 알아볼 수 있는 모든 대상을 처리"})
    analyses = []
    for item in analyses_in:
        reasoning = item["reasoning_ko"] + (f" (보수적 가정: {item['conservative_assumption']})" if item.get("conservative_assumption") else "")
        analyses.append(Analysis(id=item["id"], question=item["question_of_law"], applicability=item["applicability"], reasoning=reasoning, citations=knowledge.citations_for(item.get("evidence_ids", []), evidence), depends_on=item.get("depends_on_facts", []), targets=item.get("affected_targets", [])).wire())
    requirements = []
    for item in requirements_in:
        visible = merge_ranges([r for target in item["targets"] for r in planner.visible_ranges(understanding, target, item["scope"])])
        stated = [(float(a), float(b)) for a, b in item.get("time_ranges") or []]
        # a stated range is the model's reading of the timeline ("0.0–9.9"): fit it to the frames it means
        ranges = clip_ranges(timeline.snap(stated, visible), visible) if stated else visible
        cited = item.get("evidence_ids") or [e for a in analyses_in if a["id"] in item["derived_from_analysis_ids"] for e in a.get("evidence_ids", [])]
        requirements.append(Requirement(id=item["id"], statement=item["statement_ko"], targets=item["targets"], ranges=ranges, derived_from=item["derived_from_analysis_ids"], citations=knowledge.citations_for(cited, evidence), scope=item["scope"]).wire())
    return analyses, requirements, unresolved


# ---------- plan and review ----------


def plan_step(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    ctx = runtime.context
    understanding = _understanding(state)
    requirements = state.get("requirements") or []
    activity(f"보호 요건 {len(requirements)}건을 처리 계획으로 바꾸고 있습니다.")
    version = (state.get("plan") or {}).get("version", 0) + 1
    plan = planner.make_plan(ctx.services, understanding, state["targets"], requirements, state.get("analyses") or [], state.get("facts") or [], version=version, keeps=state.get("keeps"))
    wire = plan.wire()
    patch(plan=wire)
    note("plan", "plan", f"계획 v{plan.version} · 결정 {len(plan.decisions)}건 · 처리 {sum(1 for d in plan.decisions if d.method != 'keep')} · 미충족 {len(plan.unsatisfied)}")
    return {"plan": wire}


def review_guide(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    """What the user needs beside each decision. M4 assembles it from the requirements; real similar cases and
    model-written guidance arrive with FR-08 (M5)."""
    plan = state["plan"]
    statements = {r["id"]: r["statement"] for r in state.get("requirements") or []}
    rank = {"high": 0, "uncertain": 1, "medium": 2, "low": 3}
    mission = casework_m1.is_mission(runtime.context.services.part("analyst.rules").candidate.id)
    decisions = []
    for decision in plan["decisions"]:
        linked = [statements[r] for r in decision["satisfies"] if r in statements]
        if mission and decision["method"] == "keep":
            # rules m1 (design 35 §5.7): the guide says what the analysis judged and nothing beyond it. Whether adding a
            # mask is without legal consequence was not judged, so it is not claimed
            risk = "분석은 이 대상을 유지로 판단했습니다. 모자이크를 추가하는 처리안은 분석에서 판단하지 않았습니다. 가린 만큼 영상의 쓸모는 줄어듭니다."
        elif mission and decision.get("necessity") == "recommended":
            risk = "권고하는 처리입니다. 법적으로 필요한 처리로 판단한 것은 아닙니다. 풀거나 구간을 줄일 때의 위험은 처리 이유를 확인하세요: " + " / ".join(linked)
        elif decision["method"] == "keep":
            risk = "처리를 추가해도 요건에는 영향이 없지만, 가린 만큼 영상의 쓸모가 줄어듭니다."
        else:
            risk = "이 처리를 풀거나 구간을 줄이면 다음 요건을 충족하지 못합니다: " + " / ".join(linked) if linked else "연결된 요건이 없는 처리입니다."
        decisions.append({**decision, "riskIfChanged": risk})
    decisions.sort(key=lambda d: (d["method"] == "keep", rank.get(d["risk"], 2)))
    wire = {**plan, "decisions": decisions}
    patch(plan=wire)
    note("review_guide", "review_guide", "결정별 근거 · 수정 시 위험 (유사 사례와 모델 안내는 M5)")
    return {"plan": wire}


def await_review(state: CaseState, runtime: Ctx) -> Command[Literal["auditor", "legal_analyst"]]:
    plan = state["plan"]
    deferred = sum(1 for q in state.get("questions") or [] if q["status"] == "deferred")
    reply = interrupt({"payload": "review", "summary": f"결정 {len(plan['decisions'])}건 · 미답 질문 {deferred}건"}) or {}
    action = reply.get("action", "approve")
    if action == "answers":
        # A question answered late, or an earlier answer corrected. Either way the answer goes onto its question,
        # and the facts are read back from the questions: a fact is never written by another path.
        answers = reply.get("answers") or {}
        questions = [Question.model_validate(q) for q in state.get("questions") or []]
        before = {q.id: q.answer for q in questions}
        was = {q.id: {"id": q.id, "status": q.status, "answer": q.answer, "answerText": q.answer_text} for q in questions}
        apply_answers([q for q in questions if q.id in answers and q.status in ("deferred", "answered")], answers)
        changed = [f"{'늦은 답변' if before[q.id] is None else '답변 수정'} {q.fact_key}={q.answer}" for q in questions if q.answer != before[q.id]]
        facts, wire = [f.wire() for f in facts_of(questions)], [q.wire() for q in questions]
        patch(facts=facts, questions=wire)
        reason = ", ".join(changed) or "바뀐 답 없음"
        note("facts", "await_review", reason)
        # `changed` is what each changed question held before, for the first message of rules m1 (the other rules read `reason` only)
        moved = [was[q.id] for q in questions if (q.status, q.answer, q.answer_text) != (was[q.id]["status"], was[q.id]["answer"], was[q.id]["answerText"])]
        return Command(update={"facts": facts, "questions": wire, "reeval": {"reason": reason, "changed": moved}, "edits": [*(state.get("edits") or []), *changed]}, goto="legal_analyst")
    incoming = {d["id"]: d for d in reply.get("decisions") or []}
    edits: list[str] = []
    decisions = []
    understanding = _understanding(state)
    timeline = views.timeline(_asset(state), understanding)
    for decision in plan["decisions"]:
        new = incoming.get(decision["id"])
        if not new:
            decisions.append(decision)
            continue
        method = new.get("method", decision["method"])
        if method not in ("keep", "mosaic"):
            method = decision["method"]  # the only choices are to keep the target or to cover it
        ranges = decision["ranges"]
        if "ranges" in new:
            # what the reviewer typed, fitted to frames; a boundary next to where the target appears or disappears means that moment
            ranges = timeline.snap([(float(a), float(b)) for a, b in new["ranges"]], planner.visible_ranges(understanding, decision["targetId"], decision["scope"]))
        shape = new.get("shape") or decision.get("shape")
        checked = Decision.model_validate({**decision, "method": method, "shape": shape, "ranges": ranges}).wire()
        parts = [
            f"처리 {METHOD_LABEL[decision['method']]}→{METHOD_LABEL[checked['method']]}" if checked["method"] != decision["method"] else "",
            f"형태 {SHAPE_LABEL.get(decision.get('shape'), '없음')}→{SHAPE_LABEL.get(checked.get('shape'), '없음')}" if checked.get("shape") != decision.get("shape") else "",
            "구간 수정" if [list(r) for r in checked["ranges"]] != [list(r) for r in decision["ranges"]] else "",
        ]
        parts = [p for p in parts if p]
        if parts:
            edits.append(f"검토 변경 {decision['id']} {decision['targetLabel']}: {', '.join(parts)}")
            checked.update(source="user", edited=True)
        decisions.append(checked)
    wire = {**plan, "version": plan["version"] + (1 if edits else 0), "decisions": decisions}
    if edits:
        patch(plan=wire)
        note("plan", "await_review", f"계획 v{wire['version']} · 사용자 수정 {len(edits)}건")
    return Command(update={"plan": wire, "edits": [*(state.get("edits") or []), *edits]}, goto="auditor")


# ---------- audit ----------


def auditor(state: CaseState, runtime: Ctx) -> Command[Literal["await_audit_confirm", "render_original"]]:
    """M4: the deterministic part of the audit — does the reviewed plan still meet every requirement?
    The independent model with its own tools (FR-09) is added in M5."""
    ctx = runtime.context
    if ctx.services.part("llm.auditor").candidate.adapter == "none":
        activity("이 프로필은 감사를 생략합니다. 검토가 끝난 계획으로 바로 렌더합니다.", "warn")
        return Command(update={"findings": []}, goto="render_original")
    understanding = _understanding(state)
    plan, requirements = state["plan"], state.get("requirements") or []
    excused = {u["requirementId"] for u in plan.get("unsatisfied", [])}
    labels = {t["id"]: t["label"] for t in state["targets"]}
    findings: list[dict[str, Any]] = []
    fixes: dict[str, Any] = {}
    for requirement in requirements:
        necessity = requirement.get("necessity")  # rules m1 only (design 35 §5.7); None under the other rules, which take the two branches below as before
        checked = requirement["targets"]
        if requirement["id"] in excused:
            if necessity != "required":
                continue
            # the analysis judged this mask legally required and it cannot be applied (nothing of that scope was
            # tracked): the output does not meet it, and the audit says so instead of passing over it (appendix B.8 나)
            untracked = [target for target in requirement["targets"] if not planner.required_ranges(requirement, understanding, target)]
            for target in untracked:
                identifier = f"F-{len(findings) + 1}"
                findings.append(
                    Finding(
                        id=identifier,
                        type="requirement_unmet",
                        severity="high",
                        title=f"법적으로 필요하다고 판단한 처리({requirement['id']})를 적용할 수 없습니다",
                        detail=f"{requirement['statement']} — {labels.get(target, target)}의 {requirement['scope']} 범위를 추적하지 못해 모자이크를 적용할 수 없습니다. 출력 영상에는 이 처리가 없습니다.",
                        target_id=target,
                        target_label=labels.get(target, target),
                        citations=requirement["citations"],
                        recommendation="영상을 쓰기 전에 이 대상을 직접 편집하거나, 이 상태로 쓸 수 있는지 다시 판단하세요. 시스템이 대신 적용할 수 있는 처리는 없습니다.",
                    ).wire()
                )
                fixes[identifier] = {"none": True}  # nothing the system can apply: confirming it records the risk as taken
            checked = [target for target in requirement["targets"] if target not in untracked]
        if necessity == "recommended":
            continue  # releasing a recommended mask in the review is the user's choice, not a requirement left unmet
        for target in checked:
            if planner.coverage_gap(requirement, target, plan["decisions"], understanding) is None:
                continue
            needed = planner.required_ranges(requirement, understanding, target)
            identifier = f"F-{len(findings) + 1}"
            findings.append(
                Finding(
                    id=identifier,
                    type="requirement_unmet",
                    severity="high",
                    title=f"요건 {requirement['id']}을(를) 충족하지 못합니다",
                    detail=f"{requirement['statement']} — 검토에서 바뀐 계획이 {labels.get(target, target)}의 필요한 구간을 처리하지 않습니다.",
                    target_id=target,
                    target_label=labels.get(target, target),
                    ranges=needed,
                    citations=requirement["citations"],
                    recommendation="필요한 구간 전체를 식별할 수 없게 처리합니다.",
                ).wire()
            )
            fixes[identifier] = {"target": target, "scope": requirement["scope"], "requirement": requirement["id"], "ranges": needed}
    patch(findings=findings)
    note("findings", "auditor", " · ".join(f"{f['id']}({f['severity']})" for f in findings) or "발견 없음 (요건 대조)")
    if not findings:
        activity("요건 대조 감사를 통과했습니다.", "done")
        return Command(update={"findings": [], "finding_fixes": {}}, goto="render_original")
    activity(f"감사에서 확인할 사항 {len(findings)}건이 나왔습니다.", "wait")
    return Command(update={"findings": findings, "finding_fixes": fixes}, goto="await_audit_confirm")


def await_audit_confirm(state: CaseState, runtime: Ctx) -> Command[Literal["await_review", "await_audit_confirm", "render_original"]]:
    findings = state.get("findings") or []
    rounds = state.get("audit_rounds", 0)
    # going back to the review is offered only while rounds are left; the screen and the API read this flag
    can_return = rounds < int(runtime.context.services.param("auditor.max_rounds", 1))
    reply = interrupt({"payload": "audit", "summary": f"발견 {len(findings)}건", "canReturn": can_return}) or {}
    if reply.get("backToReview"):
        if can_return:
            return Command(update={"audit_rounds": rounds + 1}, goto="await_review")
        return Command(goto="await_audit_confirm")  # not offered: ask again rather than read it as "apply everything"
    resolutions = {r["findingId"]: r for r in reply.get("resolutions") or []}
    plan = state["plan"]
    decisions = [dict(d) for d in plan["decisions"]]
    resolved = []
    edits: list[str] = []
    for finding in findings:
        choice = resolutions.get(finding["id"], {"action": "apply"})
        if choice.get("action") == "reject":
            resolved.append({**finding, "status": "rejected", "rejectReason": choice.get("reason") or ""})
            edits.append(f"감사 {finding['id']} 위험 수용: {choice.get('reason') or '사유 없음'}")
            continue
        fix = (state.get("finding_fixes") or {}).get(finding["id"])
        if fix and fix.get("none"):  # rules m1: a required mask that cannot be applied. There is nothing to apply, so going on is taking the risk
            resolved.append({**finding, "status": "rejected", "rejectReason": "시스템이 적용할 수 있는 처리가 없어 확인하고 진행함"})
            edits.append(f"감사 {finding['id']} 확인: 적용할 수 있는 처리가 없음")
            continue
        if fix:
            _apply_fix(decisions, fix, finding)
        resolved.append({**finding, "status": "applied"})
    wire = {**plan, "version": plan["version"] + 1, "decisions": decisions}
    patch(plan=wire, findings=resolved)
    applied = sum(1 for f in resolved if f["status"] == "applied")
    note("plan", "await_audit_confirm", f"계획 v{wire['version']} · 감사 권고 적용 {applied} · 위험 수용 {len(resolved) - applied}")
    return Command(update={"plan": wire, "findings": resolved, "edits": [*(state.get("edits") or []), *edits]}, goto="render_original")


def _apply_fix(decisions: list[dict[str, Any]], fix: dict[str, Any], finding: dict[str, Any]) -> None:
    """Restore the redaction a requirement needs on one target."""
    scope = fix["scope"]
    for decision in decisions:
        if decision["targetId"] == fix["target"] and decision["scope"] == scope:
            if decision["method"] == "keep":
                decision.update(method="mosaic", ranges=[list(r) for r in fix["ranges"]])
            else:
                decision["ranges"] = [list(r) for r in merge_ranges([*[tuple(r) for r in decision["ranges"]], *fix["ranges"]])]
            decision["satisfies"] = sorted({*decision["satisfies"], fix["requirement"]})
            decision.update(source="auditor", edited=True)
            return
    decisions.append(
        Decision(id=f"D-{len(decisions) + 1}", target_id=fix["target"], target_label=finding["targetLabel"], scope=scope, method="mosaic", shape=planner.DEFAULT_SHAPE.get(scope), ranges=fix["ranges"], satisfies=[fix["requirement"]], rationale=finding["recommendation"], citations=finding["citations"], risk="high", source="auditor", edited=True).wire()
    )


# ---------- render, verify, report ----------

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
    from .render import encoder_for, render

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
    from .verify import passed, verify

    ctx, asset = runtime.context, _asset(state)
    understanding = _understanding(state)
    decisions = _decisions(state)
    timeline = views.timeline(asset, understanding)
    regions = regions_from_json(_read(ctx.workdir / "regions.json"))
    if ctx.services.is_fixture("perception.face_detector"):
        checker = ctx.services.fixture.checker(state.get("repair_rounds", 0), decisions, asset.meta.display_width, asset.meta.display_height)
    else:
        from . import perception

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


def report_step(state: CaseState, runtime: Ctx) -> dict[str, Any]:
    ctx, asset = runtime.context, _asset(state)
    elapsed = ctx.services.elapsed()
    built = reporting.assemble(state=dict(state), elapsed_sec=elapsed, cost_usd=ctx.services.cost.spent, output=state["output"], verification=state["verification"], mission=casework_m1.is_mission(ctx.services.part("analyst.rules").candidate.id), has_audio=asset.meta.audio != "없음")
    wire = built.wire()
    _write(ctx.workdir / "report.json", wire)
    (ctx.workdir / "report.html").write_text(reporting.to_html(asset.meta.filename, wire, state["plan"], state.get("requirements") or []), encoding="utf-8")
    patch(report=wire)
    note("report", "report", f"초 단위 스크립트 {len(built.script)}행 · 인용 {len(built.citations)}건")
    return {"report": wire}


def build_case_graph(checkpointer: Any = None) -> Any:
    graph = StateGraph(CaseState, context_schema=CaseContext)
    graph.add_node("ingest", ingest)
    graph.add_node("perceive", build_perceive())
    graph.add_node("await_identity", await_identity)
    graph.add_node("intake", intake_step)
    graph.add_node("await_intake", await_intake)
    graph.add_node("legal_analyst", legal_analyst)
    graph.add_node("plan", plan_step)
    graph.add_node("review_guide", review_guide)
    graph.add_node("await_review", await_review)
    graph.add_node("auditor", auditor)
    graph.add_node("await_audit_confirm", await_audit_confirm)
    graph.add_node("render_original", render_original)
    graph.add_node("verify_output", verify_output)
    graph.add_node("report", report_step)
    graph.add_edge(START, "ingest")
    graph.add_edge("ingest", "perceive")
    graph.add_conditional_edges("perceive", route_identity, ["await_identity", "intake"])
    graph.add_edge("intake", "await_intake")
    graph.add_edge("legal_analyst", "plan")
    graph.add_edge("plan", "review_guide")
    graph.add_edge("review_guide", "await_review")
    graph.add_edge("render_original", "verify_output")
    graph.add_edge("report", END)
    return graph.compile(checkpointer=checkpointer)
