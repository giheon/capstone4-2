"""The opt-in brief is lossless for model observations; its audit points into a real dispatched message."""
import json
from types import SimpleNamespace

import pytest
from langchain_core.messages import HumanMessage, SystemMessage

from privframe.core.analyst import intake, observations
from privframe.core.analyst.agents import casework
from privframe.core.analyst.fixture import FixtureAnalyst
from privframe.core.analyst.linked_observations import project
from privframe.core.contracts import PersonGroup, SegmentInfo, VideoUnderstanding
from tests.analyst.test_core_casework import deps_for
from tests.conftest import manager_for
from tests.analyst.test_core_intake import ASSET, person, scene


def segment(key, description):
    return SegmentInfo(id=key, start=0, end=1, start_frame=0, end_frame=10, description=description)


def resolve(data, pointer):
    for key in pointer.split("/")[1:]:
        key = key.replace("~1", "/").replace("~0", "~")
        data = data[int(key)] if isinstance(data, list) else data[key]
    return data


def leaves(data, path=""):
    if data and isinstance(data, (dict, list)):
        entries = data.items() if isinstance(data, dict) else enumerate(data)
        for key, value in entries:
            yield from leaves(value, path + "/" + str(key).replace("~", "~0").replace("/", "~1"))
    else:
        yield path


def test_all_observation_values_recover_from_the_message_at_their_actual_source_paths():
    same = "같은 문구가 정확히 반복되어도 장면별 인물 p1의 신원은 별도로 보존한다."
    desc = {"scene_description": same, "contextual_cues": ["다른 글자"], "person_descriptions": [{"ref": "p1", "description": "장면에서만 관찰"}],
            "uncertainties": ["유리 반사인지 불명"], "x/y~z": {"quoted": '첫 줄\n"둘째 줄"'}}
    raw = {"description_ko": same, "position_ko": "왼쪽", "appearance": [{"kind": "text", "description": "명찰", "body_region": "오른 가슴", "visual_salience": "high"}],
           "depiction": "reflection", "age_band": "unknown", "privacy_contexts": ["문서 접수 창구"], "observed_actions": ["번호표를 건넴"], "linked_cues": ["번호표 끝 8"],
           "scene_person_matches": [{"segment_id": "S1", "ref": "p1", "basis": "청색 옷"}], "uncertainties": ["틱/따옴표: `~\""]}
    src = {"source_person_id": "person-8", "person_id": "person-1", "status": "described", "identity_uncertain": True, "attributes": raw,
           "images": [{"segment_id": "S1", "track_id": "T7", "frame_index": 0, "role": "boxed", "sha256": "a" * 64}], "request_dir": "technical-only-uuid"}
    linked = {"version": "linked-v2", "people": [src, {**src, "source_person_id": "person-6", "attributes": {"description_ko": "다른 원본 설명"}}],
              "scenes": [{"segment_id": "S1", "status": "described", "request_key": "b" * 64}, {"segment_id": "S2", "status": "failed", "reason": "입력 없음"}],
              "links": [{"segment_id": "S1", "ref": "p1", "source_person_id": "person-8", "person_id": "person-1", "status": "ambiguous", "reason": "unknown_identity_merge"},
                        {"segment_id": "S2", "ref": "p1", "person_id": None, "status": "unmatched", "reason": "no_supported_claim"}],
              "identity_answers": [{"a": "person-1", "b": "person-8", "answer": "unknown"}]}
    understanding = VideoUnderstanding(segments=[segment("S1", desc), segment("S2", {**desc, "scene_description": same + "!"})],
                                     persons=[PersonGroup(id="person-1", attributes=raw)], provenance={"vlm.prompts": "linked-v2"}, linked_observations=linked)
    view = project(understanding, [], 2)
    source = understanding.model_dump()
    roots = ["/segments/0/description", "/segments/1/description", "/persons/0/attributes", "/linked_observations"]
    expected = {leaf for root in roots for leaf in leaves(resolve(source, root), root)}
    omitted = {leaf for root in view.audit_only for leaf in leaves(resolve(source, root), root)}
    assert expected == set(view.coverage) | omitted and not set(view.coverage) & omitted
    for path, loc in view.coverage.items():
        value = json.loads(view.lines[loc["line"] - 1][loc["column"]:])
        assert resolve(value, loc["pointer"]) == resolve(source, path)
    assert view.text.count(same + '"') == 1 and same + "!" in view.text
    assert "a" * 64 not in view.text and "technical-only-uuid" not in view.text
    assert "unknown_identity_merge" in view.text and "no_supported_claim" in view.text
    for formatter in (observations.observation_text, observations.observation_text_v1, observations.observation_text_m1):
        assert formatter(understanding, [], 2) == view.text


def test_intake_depiction_and_salience_keep_separate_meanings():
    u = VideoUnderstanding(provenance={"vlm.prompts": "linked-v2"}, segments=[segment("S1", {"scene_description": "창구에 줄이 생긴다", "uncertainties": ["용도 불명"]})])
    profiles = [{ "id": d, "depiction": d, "described": True} for d in ("present", "printed", "screen", "reflection", "illustration", "unclear")]
    ask, skipped = intake.askable(profiles, linked=True)
    assert [p["id"] for p in ask] == ["present", "reflection", "unclear"]
    assert [p["target"] for p in skipped] == ["printed", "screen", "illustration"]
    assert "창구에 줄이 생긴다" in intake._scene_lines(u) and "불확실한 부분: 용도 불명" in intake._scene_lines(u)
    target = {"id": "person-1", "cueItems": [{"description": "노랑 단추", "source": "vlm", "visual_salience": "high", "distinctive": "unsure"}]}
    notices = casework.notices({}, {}, deps_for(u, [target]))
    assert len(notices) == 1 and "실제 식별 가능성은 맥락과 다른 근거" in notices[0] and "얼굴만 가려도" not in notices[0]


def test_intake_distinguishes_unconfirmed_groups_failed_calls_and_direct_observations():
    u = scene(person(1), person(2, described=False), person(3, "printed"))
    u.provenance = {"vlm.prompts": "linked-v2"}
    u.linked_observations = {"people": [
        {"person_id": "person-1", "status": "described", "identity_uncertain": True},
        {"person_id": "person-2", "status": "failed"},
        {"person_id": "person-3", "status": "described", "attributes": {"depiction": "printed"}},
        {"person_id": "person-3", "status": "described", "attributes": {"depiction": "present"}},
    ]}
    profiles = intake.people(u, ASSET)
    ask, others = intake.askable(profiles, linked=True)
    assert [p["id"] for p in ask] == ["person-3"] and ask[0]["depiction"] == "present"
    note = intake.skipped_note(u, {"intake": {"detail": {"others": others}}})
    assert "동일인 여부가 확인되지 않은" in note and "영상 모델의 인물 설명 실패" in note


def test_intake_selection_keeps_its_separate_input_only_if_a_model_was_called(tmp_path, monkeypatch):
    u = scene(*(person(i) for i in range(1, 6)))
    u.provenance = {"vlm.prompts": "linked-v2"}
    u.segments[0].description = {"scene_description": "기다리던 두 사람이 번호표를 건넸다."}
    captured = []
    candidate = SimpleNamespace(id="offline", ref="test", adapter="fixture")
    services = SimpleNamespace(part=lambda slot: SimpleNamespace(candidate=candidate))
    ctx = SimpleNamespace(workdir=tmp_path, case_id="one")
    def choose(services, slot, schema, messages, **kwargs):
        captured.append(messages[0].content)
        return schema.model_validate({"people": []})
    monkeypatch.setattr("privframe.core.infra.runtime.call_json", choose)
    found = intake.people(u, ASSET)
    intake.select(u, found[:4], services, case_context=ctx)
    assert not (tmp_path / "analyst").exists()
    intake.select(u, found, services, case_context=ctx)
    saved = json.loads((tmp_path / "analyst" / "intake-model-input.json").read_text())
    assert [saved["human_content"]] == captured and saved["node"] == "intake"
    assert "기다리던 두 사람이 번호표를 건넸다." in captured[0]
    assert not (tmp_path / "analyst" / "first-model-input.json").exists()


@pytest.mark.parametrize(("structure", "rules"), [("single", "r2"), ("baseline", "r1"), ("single", "m2b")])
def test_first_message_file_matches_what_the_local_model_received(workspace, monkeypatch, structure, rules):
    settings, clip = workspace
    captured = []
    generate = FixtureAnalyst._generate

    def capture(self, messages, *args, **kwargs):
        if not captured:
            captured.extend(messages)
        return generate(self, messages, *args, **kwargs)

    monkeypatch.setattr(FixtureAnalyst, "_generate", capture)
    manager = manager_for(settings)
    try:
        case = manager.create(clip, "clip.mp4", overrides={"vlm.prompts": "linked-v2", "analyst.structure": structure,
                              "analyst.rules": rules, "analyst.verifier": "off", "planner.method": "rule"})
        manager.wait(case, 60)
        assert captured, case.detail.get("error")
        saved = json.loads((case.dir / "analyst" / "first-model-input.json").read_text())
        first = next(m for m in captured if isinstance(m, HumanMessage))
        assert saved["case_id"] == case.id and saved["adapter"] == "fixture" and saved["rules"] == rules
        assert saved["human_content"] == first.content and saved["human_text"] == first.text
        assert saved["system_content"] == next(m.content for m in captured if isinstance(m, SystemMessage))
        assert "finalize" in [tool["function"]["name"] for tool in saved["tools"]]
        assert saved["coverage"] and not (case.dir / "analyst" / "intake-model-input.json").exists()
        assert case.detail["status"] in {"AWAITING_ANSWERS", "AWAITING_REVIEW"}
    finally:
        manager.close()
