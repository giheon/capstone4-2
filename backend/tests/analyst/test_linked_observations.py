"""The opt-in brief is lossless for model observations; its audit points into a real dispatched message."""
import json
from types import SimpleNamespace

import pytest
from langchain_core.messages import HumanMessage, SystemMessage

from privframe.core.analyst import intake, observations
from privframe.core.analyst.agents import casework
from privframe.core.analyst.fixture import FixtureAnalyst
from privframe.core.analyst.linked_observations import project
from privframe.core.contracts import PersonGroup, SegmentInfo, Track, TrackPoint, VideoUnderstanding
from privframe.core.contracts.video import INDEPENDENT_PROMPTS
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
    linked = {"version": "linked-v2", "people": [src, {**src, "source_person_id": "person-6", "attributes": {"description_ko": "다른 원본 설명"}},
              {"source_person_id": "person-12", "person_id": "person-12", "status": "undescribed", "attributes": {}},
              {"source_person_id": "person-13", "person_id": "person-13", "status": "failed", "attributes": {}}],
              "scenes": [{"segment_id": "S1", "status": "described", "request_key": "b" * 64}, {"segment_id": "S2", "status": "failed", "reason": "입력 없음"}],
              "links": [{"segment_id": "S1", "ref": "p1", "source_person_id": "person-8", "person_id": "person-1", "status": "ambiguous", "reason": "unknown_identity_merge"},
                        {"segment_id": "S2", "ref": "p1", "person_id": None, "status": "unmatched", "reason": "no_supported_claim"},
                        {"segment_id": "S1", "ref": "p9", "person_id": "person-1", "status": "invalid", "reason": "unknown_scene_ref"},
                        {"segment_id": "S2", "ref": "p2", "person_id": "person-1", "status": "matched", "basis": "같은 복장"}],
              "identity_answers": [{"a": "person-1", "b": "person-8", "answer": "unknown"}]}
    understanding = VideoUnderstanding(segments=[segment("S1", desc), segment("S2", {**desc, "scene_description": same + "!"})],
                                     persons=[PersonGroup(id="person-1", attributes=raw), PersonGroup(id="person-12"), PersonGroup(id="person-13")],
                                     provenance={"vlm.prompts": "linked-v2"}, linked_observations=linked)
    view = project(understanding, [], 2)
    source = understanding.model_dump()
    roots = ["/segments/0/description", "/segments/1/description", "/persons/0/attributes", "/persons/1/attributes",
             "/persons/2/attributes", "/linked_observations"]
    expected = {leaf for root in roots for leaf in leaves(resolve(source, root), root)}
    omitted = {leaf for root in view.audit_only for leaf in leaves(resolve(source, root), root)}
    assert expected == set(view.coverage) | omitted and not set(view.coverage) & omitted
    for path, loc in view.coverage.items():
        value = json.loads(view.lines[loc["line"] - 1][loc["column"]:])
        assert resolve(value, loc["pointer"]) == resolve(source, path)
    assert view.text.count(same + '"') == 1 and same + "!" in view.text
    assert "a" * 64 not in view.text and "technical-only-uuid" not in view.text
    assert view.text.count("장면 인물 연결 검증 | ") == 1 and '"status":"matched"' in view.text
    for marker in ("unknown_identity_merge", "no_supported_claim", "unknown_scene_ref", "person-12", "person-13", "대표 관찰"):
        assert marker not in view.text
    for formatter in (observations.observation_text, observations.observation_text_v1, observations.observation_text_m1):
        assert formatter(understanding, [], 2) == view.text


def test_redaction_ranges_show_only_the_part_itself(tmp_path):
    timestamp_file = tmp_path / "pts.json"
    timestamp_file.write_text(json.dumps(list(range(10))))
    asset = SimpleNamespace(pts_path=str(timestamp_file), meta=SimpleNamespace(duration_s=10.0, time_base=(1, 1)))
    u = scene(person(1, described=False), person(2, described=False))
    u.segments[0].end_frame = 9
    u.persons[1].body_tracks = ["B2"]
    u.visible.update({"person-1:body": [(0, 10)], "person-2:body": [(0, 10)]})
    u.tracks.append(Track(id="B2", kind="person", segment="S1", observed_only=True, points=[
        TrackPoint(f=2, t=2, box=(0, 0, 10, 20)), TrackPoint(f=7, t=7, box=(0, 0, 10, 20)),
    ]))
    targets = [{"id": p.id, "kind": "person"} for p in u.persons]
    text = project(u, targets, 10, asset=asset).text
    assert "[처리 대상 · 가림 가능 구간(초)]" in text
    assert "person-1 · 얼굴: 0~10 · 몸: 없음" in text
    assert "person-2 · 얼굴: 0~10 · 몸: 2~3, 7~8" in text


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


@pytest.mark.parametrize(("overrides", "rules"), [
    (None, "m2a"),  # the service default v9 (2026-12-11): person fields V3
    ({"vlm.prompts": "independent-v2-boxed-crops"}, "m2a"),  # v8's fields, the default until 2026-12-11
    ({"analyst.structure": "baseline", "analyst.rules": "r1"}, "r1"),
    ({"analyst.rules": "m2b"}, "m2b"),
    ({"vlm.prompts": "independent-v2"}, "m2a"),  # the default before ADR-0025: the analyst reads the same layout
    ({"vlm.prompts": "linked-v2"}, "m2a"),  # the earlier instructions stay selectable: recorded runs are replayed with them
])
def test_first_message_file_matches_what_the_local_model_received(workspace, monkeypatch, overrides, rules):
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
        case = manager.create(clip, "clip.mp4", overrides=overrides)
        manager.wait(case, 60)
        assert captured, case.detail.get("error")
        saved = json.loads((case.dir / "analyst" / "first-model-input.json").read_text())
        first = next(m for m in captured if isinstance(m, HumanMessage))
        assert saved["case_id"] == case.id and saved["adapter"] == "fixture" and saved["rules"] == rules
        assert saved["human_content"] == first.content and saved["human_text"] == first.text
        assert saved["system_content"] == next(m.content for m in captured if isinstance(m, SystemMessage))
        assert "finalize" in [tool["function"]["name"] for tool in saved["tools"]]
        version = (overrides or {}).get("vlm.prompts", "independent-v3-boxed-crops")
        independent = version in INDEPENDENT_PROMPTS
        # boxed crops change only what the person model sees: the analyst's message has independent-v2's layout
        assert saved["coverage"] and saved["observation_layout"] == ("independent-v2" if independent else version) + "-concise"
        assert saved["observation_version"] == version
        assert not independent or "장면 인물 연결 검증" not in first.text
        assert ("외형·위치·행동·등장 구간을 함께 대조한다" in first.text) == independent  # who a scene's person is: left to the analyst
        assert "[처리 대상 · 가림 가능 구간(초)]" in first.text
        assert "[신원·동의 카드를 묻지 않은 대상]" not in first.text
        assert not (case.dir / "analyst" / "intake-model-input.json").exists()
        understanding = json.loads((case.dir / "understanding.json").read_text())
        assert understanding["provenance"]["vlm.prompts"] == version
        assert understanding["linked_observations"]["scenes"]
        assert ("links" in understanding["linked_observations"]) != independent  # links are checked under linked-v2 only
        assert any(row["attributes"] for row in understanding["linked_observations"]["people"])
        assert case.detail["status"] in {"AWAITING_ANSWERS", "AWAITING_REVIEW"}
    finally:
        manager.close()


def ocr_scene(ocr):
    """Two texts and two plates as the candidate check left them: one text read three ways, a name tag read one way,
    a plate kept on its own reading and a plate the vision model could not confirm."""
    from privframe.core.contracts import CandidateCheck, Plate, TextItem, TextValue

    values = [TextValue(text="28 MPH", start=0, end=0.9, count=10, confidence=0.9), TextValue(text="28 MPH", start=1.5, end=1.9, count=5, confidence=0.9),
              TextValue(text="25 MPH", start=2, end=2.9, count=10, confidence=0.9), TextValue(text="25mph", start=4, end=4.3, count=4, confidence=0.7)]
    u = VideoUnderstanding(
        provenance={"vlm.prompts": "independent-v2", "perception.ocr": ocr},
        texts=[TextItem(id="text-1", text="28 MPH", confidence=0.9, readings=values),
               TextItem(id="text-2", text="Peace", kind="nametag", attached_person="person-3", confidence=0.74)],
        plates=[Plate(id="plate-1", text="BND 3210"), Plate(id="plate-2")],
        checks=[CandidateCheck(kind="text", status="kept", basis="vlm", reason="회색 사물함 위 명찰", target="text-2"),
                CandidateCheck(kind="plate", status="kept", basis="reading", reason='번호판 안에서 번호처럼 읽히는 글자 "BND 3210"', target="plate-1"),
                CandidateCheck(kind="plate", status="uncertain", basis="vlm", reason="영상 모델이 판단하지 못함", target="plate-2")],
    )
    targets = [
        {"id": "text-1", "kind": "text", "label": '글자 "28 MPH"', "detail": "화면 속 글자 · 인식 신뢰도 0.90", "ranges": [(0, 4.3)], "confidence": 0.9,
         "verification": "kept", "verificationNote": "글자 인식 신뢰도 0.90"},
        {"id": "text-2", "kind": "text", "label": '명찰 "Peace"', "detail": "인물 3에 붙은 글자 · 인식 신뢰도 0.74", "ranges": [(0.8, 29.6)], "attachedTo": "person-3",
         "confidence": 0.74, "verification": "kept", "verificationNote": "회색 사물함 위 명찰"},
        {"id": "plate-1", "kind": "plate", "label": "번호판 1", "detail": '차량 번호판 "BND 3210"', "ranges": [(0, 14.5)], "confidence": 0.64,
         "verification": "kept", "verificationNote": '번호판 안에서 번호처럼 읽히는 글자 "BND 3210"'},
        {"id": "plate-2", "kind": "plate", "label": "번호판 여부 확인 2", "detail": "번호판 후보", "ranges": [(2.05, 3.55)], "confidence": 0.07,
         "verification": "uncertain", "verificationNote": "영상 모델이 판단하지 못함"},
    ]
    return u, targets


def test_with_every_reading_kept_texts_and_plates_are_listed_by_what_the_ocr_read():
    from privframe.core.analyst.linked_observations import layout

    u, targets = ocr_scene("rapidocr-spatial-adaptive-readings")
    lines = project(u, targets, 30).lines
    section = lines[lines.index("[처리 대상 · 가림 가능 구간(초)]") + 2:]
    assert section[:4] == [
        'text-1 · 가림 가능 구간: 0~4.3 · OCR 판독값(오인식 가능): "28 MPH": 0~0.9, 1.5~1.9 · "25 MPH": 2~2.9 · "25mph": 4~4.3',
        'text-2 (명찰) · person-3에 부착 · 가림 가능 구간: 0.8~29.6 · 영상 모델 확인: 회색 사물함 위 명찰 · OCR 판독값(오인식 가능): "Peace"',
        'plate-1 (번호판) · 가림 가능 구간: 0~14.5 · OCR 판독값(오인식 가능): "BND 3210"',
        "plate-2 (번호판) · 가림 가능 구간: 2.05~3.55 · 실제로 번호판인지 확인되지 않음",
    ]
    assert layout(u) == "independent-v2-concise-ocr-readings"


def test_without_every_reading_kept_the_list_is_written_as_before():
    from privframe.core.analyst.linked_observations import layout

    u, targets = ocr_scene("rapidocr-spatial-adaptive")
    lines = project(u, targets, 30).lines
    section = lines[lines.index("[처리 대상 · 가림 가능 구간(초)]") + 2:]
    assert section[:4] == [
        '- text-1 (글자 "28 MPH") · 화면 속 글자 · 인식 신뢰도 0.90 · 처리 구간 0~4.3 · 검출 신뢰도 0.9 · 후보 검증 kept 글자 인식 신뢰도 0.90',
        '- text-2 (명찰 "Peace") · 인물 3에 붙은 글자 · 인식 신뢰도 0.74 · 처리 구간 0.8~29.6 · person-3에 부착 · 검출 신뢰도 0.74 · 후보 검증 kept 회색 사물함 위 명찰',
        '- plate-1 (번호판 1) · 차량 번호판 "BND 3210" · 처리 구간 0~14.5 · 검출 신뢰도 0.64 · 후보 검증 kept 번호판 안에서 번호처럼 읽히는 글자 "BND 3210"',
        "- plate-2 (번호판 여부 확인 2) · 번호판 후보 · 처리 구간 2.05~3.55 · 검출 신뢰도 0.07 · 후보 검증 uncertain 영상 모델이 판단하지 못함",
    ]
    assert layout(u) == "independent-v2-concise"
