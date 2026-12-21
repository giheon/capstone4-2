"""What the tests share: the pipeline files, the profile hashes the Lab shows, and a workspace with a small
corpus and a clip in which the fixture stand-ins "find" people, text and plates."""
import av
import numpy as np
import pytest

from privframe.core.rag.corpus import CorpusStore, Document, Unit
from privframe.core.infra.fixture import Fixture, as_fixture
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
from privframe.core.infra.settings import ROOT, CoreSettings
from privframe.service.runner import RunManager

PIPELINE = ROOT / "configs" / "pipeline"
SERVICE_DEFAULT = "service-yolo-plate-fusion-v10"
UNITS = [
    ("제2조", "제2조(정의)", "개인정보란 살아 있는 개인에 관한 정보로서 성명, 주민등록번호 및 영상 등을 통하여 개인을 알아볼 수 있는 정보를 말한다."),
    ("제17조", "제17조(개인정보의 제공)", "개인정보처리자는 정보주체의 동의를 받은 경우 정보주체의 개인정보를 제3자에게 제공할 수 있다. 동의 없는 제3자 얼굴 영상 공개에는 요건이 필요하다."),
]
# config_hash of every profile, as frontend/mock/pipeline.ts computes it
LAB_HASHES = {"baseline-v2": "feb8dbed", "budget-saver": "56940b44", "claude-api": "b904f179", "research-max": "bdd3b247", "service-yolo": "153b0a14", "service-yolo-local-botsort": "da8cc5e1", "service-yolo-local-v2": "febe8c60", "service-yolo-local-v3": "40b30b5a", "service-yolo-plate-fusion": "9fed32ee", "service-yolo-plate-fusion-linked-v2": "ebbfde31", "service-yolo-plate-fusion-v2": "d328efa2", "service-yolo-plate-fusion-v3": "4c8f2882", "service-yolo-plate-fusion-v4": "45356f14", "service-yolo-plate-fusion-v5": "1100a5af", "service-yolo-plate-fusion-v6": "0165b494", "service-yolo-plate-fusion-v6-rag-off": "484e0b8d", "service-yolo-plate-fusion-v7": "ba6de090", "service-yolo-plate-fusion-v8": "2a5c08dd", "service-yolo-plate-fusion-v9": "64c105fb", "service-yolo-plate-fusion-v10-rag-off": "2a86b6e6", "service-yolo-plate-fusion-v10-effort-high": "05887bbf", "service-yolo-plate-fusion-v10-effort-high-checks": "53f8e8c6", "service-yolo-plate-fusion-v10-high-checks-grader": "9fc2066b", "service-yolo-plate-fusion-v10-effort-high-grader": "67fad02e", "service-yolo-plate-fusion-v10-high-checks-no-k2": "4bb8f9c7", "service-yolo-plate-fusion-v10-checks-evidence": "d50b67bc", SERVICE_DEFAULT: "3aa8bdad"}


def make_clip(path, seconds=2, fps=12, size=(320, 240), tags=None) -> None:
    """A tiny clip with audio and no people; the fixture supplies the detections. `tags` are container tags."""
    with av.open(str(path), mode="w") as container:
        container.metadata.update(tags or {})
        video = container.add_stream("libx264", rate=fps)
        video.width, video.height, video.pix_fmt = size[0], size[1], "yuv420p"
        audio = container.add_stream("aac", rate=44100)
        rng = np.random.default_rng(0)
        base = rng.integers(40, 200, (size[1], size[0], 3), dtype=np.uint8)
        for index in range(seconds * fps):
            frame = av.VideoFrame.from_ndarray(np.roll(base, index * 2, axis=1), format="rgb24")
            for packet in video.encode(frame):
                container.mux(packet)
        tone = (np.sin(np.arange(44100 * seconds) * 2 * np.pi * 440 / 44100) * 0.2).astype(np.float32)
        for start in range(0, len(tone), 1024):
            chunk = av.AudioFrame.from_ndarray(tone[start : start + 1024].reshape(1, -1), format="fltp", layout="mono")
            chunk.sample_rate, chunk.pts = 44100, start
            for packet in audio.encode(chunk):
                container.mux(packet)
        for stream in (video, audio):
            for packet in stream.encode():
                container.mux(packet)


@pytest.fixture
def workspace(tmp_path):
    store = CorpusStore(tmp_path / "data" / "corpus")
    record, _ = store.put_raw(doc_id="pipa", kind="law", title="개인정보 보호법", source="local_file", format="txt", content=b"x", citation="개인정보 보호법", authority=1)
    store.save_document(Document(record=record, parser="text", units=[Unit(*u) for u in UNITS]))
    clip = tmp_path / "clip.mp4"
    make_clip(clip)
    settings = CoreSettings(data_dir=tmp_path / "data", langsmith_api_key=None, openrouter_api_key=None)
    return settings, clip


# Cases made by the tests go straight to the analyst unless a test turns on the people check.
TEST_PARTS = {"analyst.intake": "off"}


class _Manager(RunManager):
    def resolve_profile(self, profile_id, overrides=None, params=None):
        if overrides or params:
            overrides = {**TEST_PARTS, **(overrides or {})}
        return super().resolve_profile(profile_id, overrides, params)


def manager_for(settings, fixture=None, max_parallel: int = 2, parts: dict[str, str] | None = None, **params) -> RunManager:
    catalog = load_catalog(PIPELINE)

    def resolver(profile_id: str):
        return as_fixture(resolve(catalog, load_profile(PIPELINE, profile_id.removesuffix("-fixture")), {**TEST_PARTS, **(parts or {})}, params))

    return _Manager(settings, fixture=fixture or Fixture(), profile_resolver=resolver, max_parallel=max_parallel)
