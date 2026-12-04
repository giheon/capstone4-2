"""Service profile compatibility and model-aware reuse at the LangGraph and Lab entry points."""
from pathlib import Path
import json
import subprocess
from types import SimpleNamespace

import av
import cv2
import numpy as np
import pytest
from langgraph.runtime import Runtime

from privframe.core.infra.artifacts import ArtifactStore
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
from privframe.core.infra.runtime import CaseContext, CostMeter, Services
from privframe.core.video import io, nodes
from privframe.core.video.preprocess import media
from privframe.core.video import models
from privframe.core.video.tracking import detection as tracking, yolo_api
from privframe.core.video.tracking.common import DETECTOR_SLOTS, PerceptionError
from privframe.service import partcheck
from privframe.service.pipeline_store import PipelineStore
from tests.conftest import PIPELINE
from tests.video.test_core_render import make_clip as make_vfr_clip


def profile(name="service-yolo", **overrides):
    return resolve(load_catalog(PIPELINE), load_profile(PIPELINE, name), overrides)


def test_service_profile_changes_only_the_detectors_and_tracker():
    old, new = profile("baseline-v2"), profile()
    assert old.params == new.params
    assert {s for s in old.parts if old.part(s).candidate.id != new.part(s).candidate.id} == {*DETECTOR_SLOTS, "perception.tracker"}
    assert all(new.part(s).candidate.adapter == "yolo-api" for s in (*DETECTOR_SLOTS, "perception.tracker"))


def test_server_tracker_rejects_local_detector_before_inference():
    store = PipelineStore(PIPELINE)
    spec = store.get_profile("service-yolo")["spec"]
    spec["selections"]["perception.face_detector"] = "yunet"
    assert [issue["slot"] for issue in store.issues(spec) if issue["level"] == "error"] == ["perception.tracker"]
    with pytest.raises(PerceptionError, match="얼굴·전신·번호판"):
        tracking.detect_and_track(None, [], [], store.resolved(spec))


def test_one_frame_checks_use_yolo_and_embedding_uses_yunet(monkeypatch):
    calls = []
    def detect(kind, image, min_score, *, settings):
        calls.append((kind, image.shape, min_score))
        return [((1., 2., 3., 4.), .9)]

    monkeypatch.setattr(yolo_api, "detect_frame", detect)
    chosen = profile()
    for factory in (models.face_detector, models.person_detector, models.plate_detector):
        assert factory(chosen).detect(np.zeros((24, 32, 3), np.uint8), .25) == [((1., 2., 3., 4.), .9)]
    assert calls == [(k, (24, 32, 3), .25) for k in ("face", "person", "plate")]
    monkeypatch.setattr(models, "_weights", lambda name, *_args, **_kwargs: Path(name))
    monkeypatch.setattr(models, "_once", lambda cache_key, _build: cache_key)
    assert models.landmark_detector(chosen) == models.face_detector(profile("baseline-v2"))


def test_service_cache_restores_evidence_and_separates_model_versions(workspace, tmp_path, monkeypatch):
    settings, clip = workspace
    asset = io.prepare(clip, tmp_path / "asset")
    state = {"video": asset.model_dump(), "perception": {"proxy": {"key": "source"}}}
    store = ArtifactStore(tmp_path / "cache")
    services = Services(settings, profile(), CostMeter(0))
    version = ["model-a"]
    def signature(actual_settings, *, kinds=tracking.KINDS):
        assert kinds == tracking.KINDS
        assert actual_settings is settings
        return {"model": version[0]}

    names = ("models.json", "samples.jsonl", "batches.jsonl", "track-map.json")
    runs = []
    def infer(asset, times, segments, profile, *, evidence_dir, expected_signature, settings, **kwargs):
        assert expected_signature == signature(settings)
        evidence_dir.mkdir(parents=True)
        for name in names:
            (evidence_dir / name).write_text(version[0])
        runs.append(version[0])
        return []

    monkeypatch.setattr(yolo_api, "cache_signature", signature)
    monkeypatch.setattr(yolo_api, "detect_and_track", infer)
    def run(case):
        ctx = CaseContext(case, tmp_path / case, services, store)
        update = nodes.detect_track(state, Runtime(context=ctx))
        assert all((ctx.workdir / "perception/yolo-api" / name).read_text() == version[0] for name in names)
        return update["perception"]["detect"]["key"]

    first = run("first")
    assert run("copied") == first
    version[0] = "model-b"
    assert run("changed") != first
    assert runs == ["model-a", "model-b"]


def test_partcheck_cache_separates_server_versions(workspace, tmp_path, monkeypatch):
    _, clip = workspace
    workdir = tmp_path / "ceiling"
    version = ["a"]
    calls = []
    monkeypatch.setattr(yolo_api, "cache_signature", lambda *, kinds: {"model": version[0]})
    def infer(asset, times, segments, profile, *, expected_signature, **kwargs):
        calls.append(expected_signature)
        return []

    monkeypatch.setattr(yolo_api, "detect_and_track", infer)
    from privframe.core.video import perception
    monkeypatch.setattr(perception, "recognize_text", lambda *args: ([], []))
    chosen = profile()
    for value in ("a", "a", "b"):
        version[0] = value
        partcheck.understand_locally(clip, workdir, chosen)
    assert calls == [{"model": "a"}, {"model": "b"}]
    assert len(list((workdir / "yolo-strict-pts-v1").glob("understanding.local.*.json"))) == 2


def test_service_rebuilds_a_proxy_with_same_count_but_shifted_pts_and_skips_legacy_cache(workspace, tmp_path, monkeypatch):
    settings, _ = workspace
    original = make_vfr_clip(tmp_path / "bframes-vfr.mp4", audio=False)
    meta, pts = io.probe(original)
    assert meta.vfr
    assert int(io.ffprobe_json(original)["streams"][0]["has_b_frames"]) > 0
    run_command, decode = media._run, media._proxy_by_decode
    rebuilt = []

    def shift_one_frame(args, timeout):
        if "-vf" in args:
            args = list(args)
            args[args.index("-vf") + 1] += ",setpts='PTS+if(eq(N,5),100,0)'"
        return run_command(args, timeout)

    def rebuild(meta, destination, short):
        rebuilt.append(destination)
        decode(meta, destination, short)

    monkeypatch.setattr(media, "_run", shift_one_frame)
    monkeypatch.setattr(media, "_proxy_by_decode", rebuild)
    store = ArtifactStore(tmp_path / "shared")
    def proxy_for(case, profile_id):
        work = tmp_path / case
        work.mkdir()
        (work / "pts.json").write_text(json.dumps(pts))
        ctx = CaseContext(case, work, Services(settings, profile(profile_id), CostMeter(0)), store)
        return nodes.proxy_step({"video": {"meta": meta.model_dump()}}, Runtime(context=ctx))

    legacy = proxy_for("local", "baseline-v2")
    assert legacy["video"]["proxy"]["frame_count"] == len(pts)
    assert not legacy["video"]["proxy"]["pts_identical"] and not rebuilt
    exact = proxy_for("remote", "service-yolo")
    assert exact["video"]["proxy"]["pts_identical"]
    assert legacy["perception"]["proxy"]["key"] != exact["perception"]["proxy"]["key"]
    restored = proxy_for("restored", "service-yolo")
    assert restored["perception"]["proxy"]["key"] == exact["perception"]["proxy"]["key"]
    for case in ("remote", "restored"):
        actual, base = io.read_pts(tmp_path / case / "proxy.mp4")
        assert io.frame_times(actual, (base.numerator, base.denominator)) == io.frame_times(pts, meta.time_base)
    assert rebuilt == [tmp_path / "remote/proxy.mp4"]
    monkeypatch.setattr(media, "_proxy_by_decode", lambda *args: None)
    with pytest.raises(io.VideoError, match="표시 시각"):
        io.prepare(original, tmp_path / "unrecoverable", require_identical_pts=True)


def test_cover_art_is_skipped_by_probe_proxy_and_original_frame_reader(tmp_path):
    original = make_vfr_clip(tmp_path / "motion.mp4", audio=False)
    cover = tmp_path / "cover.jpg"
    assert cv2.imwrite(str(cover), np.full((16, 16, 3), 50, np.uint8))
    combined = tmp_path / "covered.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(cover), "-i", str(original), "-map", "0:v:0",
                    "-map", "1:v:0", "-c", "copy", "-disposition:v:0", "attached_pic", str(combined)], check=True)
    with av.open(str(combined)) as container:
        pictures = [s for s in container.streams.video if s.disposition & av.stream.Disposition.attached_pic]
        assert len(pictures) == 1
        motion = io.main_video(container)
        # Some demuxers append cover art at the end even when explicitly mapped first.
        assert io.main_video(SimpleNamespace(streams=SimpleNamespace(video=[pictures[0], motion]))) is motion
    asset = io.prepare(combined, tmp_path / "asset", require_identical_pts=True)
    assert io.read_pts(combined) == io.read_pts(original)
    assert (asset.proxy.width, asset.proxy.height) == (asset.meta.width, asset.meta.height)
    assert asset.proxy.pts_identical and asset.proxy.frame_count > 1
    assert io.read_frame(asset, 8, source="original").shape == (asset.meta.height, asset.meta.width, 3)


@pytest.mark.parametrize("entry_point", ["service", "partcheck"])
def test_mixed_profile_only_contacts_selected_yolo_model(entry_point, workspace, tmp_path, monkeypatch):
    from privframe.core.video import perception
    from privframe.core.video.tracking.yolo_client import YoloClient
    from .test_yolo_api import Server, make_client

    settings, clip = workspace
    server = Server()
    def face_only(request):
        assert request.url.path == "/v1/faces/model"
        return server(request)

    monkeypatch.setattr(YoloClient, "from_env", lambda settings=None: make_client(face_only))
    monkeypatch.setattr(perception, "detect_and_track", lambda *args, **kwargs: [])
    chosen = profile("baseline-v2", **{"perception.face_detector": "yolo-face-api"})
    if entry_point == "service":
        services = Services(settings, chosen, CostMeter(0))
        asset = io.prepare(clip, tmp_path / "asset")
        state = {"video": asset.model_dump(), "perception": {"proxy": {"key": "source"}}}
        ctx = CaseContext("mixed", tmp_path / "mixed", services, ArtifactStore(tmp_path / "cache"))
        nodes.detect_track(state, Runtime(context=ctx))
    else:
        monkeypatch.setattr(perception, "recognize_text", lambda *args: ([], []))
        partcheck.understand_locally(clip, tmp_path / "mixed", chosen)
    assert len(server.requests) == 1
