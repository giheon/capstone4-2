"""Licence plate and text candidates checked before the legal analysis (core/video/analysis/text_plate/candidates.py, part
perception.candidate_check; design 21 §12.5): one candidate per object, the doubtful ones looked at by the vision
model, the ones it rules out left out with the reason, every track kept."""
import privframe.core.analyst.observations as observations
from tests.conftest import make_clip, manager_for  # noqa: F401

from privframe.core.video.observations import understanding as views
from privframe.core.contracts import TextItem, Track, TrackPoint, VideoUnderstanding
from privframe.core.video.analysis.text_plate import candidates as C

PLATE = (1000.0, 600.0, 120.0, 40.0)


def track(track_id: str, kind: str, frames, box, *, segment: str = "S1", text: str | None = None) -> Track:
    return Track(id=track_id, kind=kind, segment=segment, points=[TrackPoint(f=f, t=f / 10, box=box, score=0.9) for f in frames], text=text)


def detected() -> tuple[list[Track], list[Track], list[TextItem]]:
    """A parked car's plate the tracker lost for a second, its characters read by OCR, a basket taken for a plate,
    a plate in the next scene, one much later, and a sign."""
    tracks = [
        track("TP1", "plate", range(0, 30), PLATE),  # 0.0–2.9 s
        track("TP2", "plate", range(40, 80), PLATE),  # 4.0–7.9 s, the same place after 1.1 s: the same plate
        track("TP4", "plate", range(45, 70), (100.0, 100.0, 120.0, 40.0)),  # elsewhere at the same time
        track("TP5", "plate", range(82, 90), PLATE, segment="S2"),  # the same place, but the next scene
        track("TP3", "plate", range(200, 230), PLATE),  # 12 s after the first ended
    ]
    text_tracks = [
        track("TX1", "text", range(0, 70, 5), (1010.0, 605.0, 100.0, 30.0), text="12가 3456"),
        track("TX2", "text", range(0, 70, 5), (300.0, 800.0, 200.0, 40.0), text="카페"),
    ]
    texts = [TextItem(id="text-1", text="12가 3456", tracks=["TX1"], confidence=0.8), TextItem(id="text-2", text="카페", tracks=["TX2"], confidence=0.9)]
    return tracks, text_tracks, texts


def test_the_pieces_of_one_plate_and_its_own_characters_become_one_candidate():
    found = C.consolidate(*detected())
    assert [(c.kind, c.sources) for c in found] == [("plate", ["plate-1", "plate-2", "text-1"]), ("plate", ["plate-3"]), ("plate", ["plate-4"]), ("plate", ["plate-5"]), ("text", ["text-2"])]
    plate = found[0]
    assert [t.id for t in plate.tracks] == ["TP1", "TP2", "TX1"] and plate.reading == "12가 3456"
    # what the detectors' own evidence supports needs no look: a number-like reading in a plate, a sure text
    assert [(c.status, c.basis) for c in found] == [("kept", "reading"), ("uncertain", "vlm"), ("uncertain", "vlm"), ("uncertain", "vlm"), ("kept", "reading")]
    assert [C.needs_look(c) for c in found] == [False, True, True, True, False]


def test_a_reading_counts_as_a_registration_number_only_when_it_looks_like_one():
    assert C.plate_like("12가 3456") and C.plate_like("서울 34 나 5678")
    assert not C.plate_like("BNG") and not C.plate_like("가나다라") and not C.plate_like("1") and not C.plate_like(None)


def test_what_the_vision_model_says_decides_and_a_failed_look_never_leaves_a_candidate_out():
    found = C.consolidate(*detected())
    answers = {
        "plate-3": {"observed": "계산대 위의 장바구니 손잡이", "verdict": "no", "confidence": 0.9},
        "plate-4": {"observed": "흐려서 알 수 없음", "verdict": "unclear", "confidence": 0.4},
    }

    def look(candidate):
        if candidate.sources[0] == "plate-5":
            raise TimeoutError("timeout")
        return answers[candidate.sources[0]]

    assert C.check(found, look) == 1
    assert [(c.status, c.basis, c.reason) for c in found[1:4]] == [
        ("excluded", "vlm", "계산대 위의 장바구니 손잡이"),
        ("uncertain", "vlm", "흐려서 알 수 없음"),
        ("uncertain", "failed", "시각 확인 실패: timeout"),
    ]
    # a "no" the model is not sure of is not enough to leave a candidate out
    unsure = C.Candidate(kind="plate", basis="vlm")
    C.judge(unsure, {"verdict": "no", "confidence": 0.6, "observed": "바닥의 무늬로 보임"})
    assert (unsure.status, unsure.reason) == ("uncertain", "바닥의 무늬로 보임")
    sure = C.Candidate(kind="plate", basis="vlm")
    C.judge(sure, {"verdict": "yes", "confidence": 0.8, "observed": "흰 바탕의 번호판"})
    assert (sure.status, sure.basis) == ("kept", "vlm")


def test_the_analysis_gets_the_kept_and_uncertain_ones_numbered_again_and_a_record_of_every_candidate():
    tracks, text_tracks, texts = detected()
    found = C.consolidate(tracks, text_tracks, texts)
    C.check(found, lambda c: {"verdict": "no", "confidence": 0.9, "observed": "장바구니"} if c.sources == ["plate-3"] else {"verdict": "unclear", "confidence": 0.3, "observed": "알 수 없음"})
    # stored and read back (the stored step), it puts together the same
    again = C.from_json(C.to_json(found), tracks, text_tracks, texts)
    plates, kept_texts, checks = C.assemble(again)
    assert [(p.id, p.tracks, p.text) for p in plates] == [("plate-1", ["TP1", "TP2", "TX1"], "12가 3456"), ("plate-2", ["TP5"], None), ("plate-3", ["TP3"], None)]
    assert [(t.id, t.text, t.tracks) for t in kept_texts] == [("text-1", "카페", ["TX2"])]
    assert [(c.kind, c.status, c.target, c.sources) for c in checks] == [
        ("plate", "kept", "plate-1", ["plate-1", "plate-2", "text-1"]),
        ("text", "kept", "text-1", ["text-2"]),
        ("plate", "excluded", None, ["plate-3"]),
        ("plate", "uncertain", "plate-2", ["plate-4"]),
        ("plate", "uncertain", "plate-3", ["plate-5"]),
    ]
    assert checks[2].reason == "장바구니" and (checks[2].start, checks[2].end) == (4.5, 6.9)


def test_the_look_is_at_the_largest_moment_with_crops_of_other_moments_inside_the_frame():
    plate = C.Candidate(kind="plate", plate_tracks=[Track(id="TP1", kind="plate", segment="S1", points=[TrackPoint(f=f, t=f / 10, box=(1850.0, 10.0, 40.0 + f, 20.0), score=0.9) for f in range(0, 20)])])
    (frame, box), crops = C.views(plate, 1920, 1080)
    assert frame == 19 and box == (1850.0, 10.0, 59.0, 20.0)
    assert [f for f, _ in crops] == [5, 15]
    for _, (x, y, w, h) in crops:
        assert x >= 0 and y >= 0 and x + w <= 1920 and y + h <= 1080 and w >= 96 / 2


def test_the_observation_marks_an_uncertain_candidate_and_lists_the_ones_left_out():
    tracks, text_tracks, texts = detected()
    found = C.consolidate(tracks, text_tracks, texts)
    C.check(found, lambda c: {"verdict": "no", "confidence": 0.9, "observed": "장바구니"} if c.sources == ["plate-3"] else {"verdict": "unclear", "confidence": 0.3, "observed": "흐림"})
    plates, kept_texts, checks = C.assemble(found)
    understanding = VideoUnderstanding(tracks=[*tracks, *text_tracks], texts=kept_texts, plates=plates, checks=checks, sample_interval=0.1)
    targets = [t.wire() for t in views.build_targets(understanding)]
    marked = {t["id"]: t.get("verification") for t in targets}
    assert marked == {"text-1": "kept", "plate-1": "kept", "plate-2": "uncertain", "plate-3": "uncertain"}
    text = observations.observation_text_v1(understanding, targets, 30.0)
    assert "plate-2 (번호판 2): 차량 번호판 · 검출 신뢰도 0.90 · 검출이 맞는지 불확실(흐림)" in text
    assert "plate-1 (번호판 1): 차량 번호판 \"12가 3456\" · 검출 신뢰도 0.90 · 보이는" in text  # a kept one says nothing more
    assert text.endswith("[제외한 후보] 검출됐지만 영상 모델이 아니라고 본 것. 대상이 아니므로 요건에 쓸 수 없다\n- 번호판 후보 00:04.5–00:06.9: 장바구니")
    # nothing checked (the part off): the text is as it was measured
    plain = VideoUnderstanding(tracks=tracks, plates=[], sample_interval=0.1)
    assert "[제외한 후보]" not in observations.observation_text_v1(plain, [], 30.0) and "불확실" not in observations.observation_text(plain, [], 30.0)


def test_a_case_checks_its_candidates_unless_the_part_is_off(workspace):
    settings, clip = workspace
    manager = manager_for(settings)
    checked = manager.create(clip, "clip.mp4", overrides={"analyst.structure": "single"})
    assert manager.wait(checked, 120) == "AWAITING_ANSWERS"
    understanding = views.load(checked.dir / "understanding.json")
    assert [(c.kind, c.status, c.basis, c.target, c.sources) for c in understanding.checks] == [("text", "kept", "reading", "text-1", ["text-1"])]
    assert [t.id for t in understanding.texts] == ["text-1"] and understanding.texts[0].attached_person == "person-1"
    assert any(e.get("node") == "perceive/check_candidates" for e in checked.events if e["kind"] == "node.start")
    plain = manager.create(clip, "clip.mp4", overrides={"analyst.structure": "single", "perception.candidate_check": "off"})
    assert manager.wait(plain, 120) == "AWAITING_ANSWERS"
    assert views.load(plain.dir / "understanding.json").checks == []


def test_a_text_inside_a_plate_the_model_rules_out_stays_a_text():
    """Found on dev-sample D01 (2026-11-21): the plate detector took a name tag for a plate, OCR read the name inside
    it, the two were put together, and "this is not a plate" took the name tag out with it."""
    tag = (500.0, 400.0, 160.0, 40.0)
    tracks = [track("TP1", "plate", range(0, 60), tag)]
    text_tracks = [track("TX1", "text", range(0, 60, 5), (510.0, 405.0, 140.0, 30.0), text="김민지 바리스타")]
    texts = [TextItem(id="text-1", text="김민지 바리스타", tracks=["TX1"], attached_person=None, confidence=0.9)]
    found = C.consolidate(tracks, text_tracks, texts)
    assert [(c.kind, c.sources, c.status) for c in found] == [("plate", ["plate-1", "text-1"], "uncertain")]  # no number-like reading
    looked = []

    def look(candidate):
        looked.append(candidate.kind)
        return {"verdict": "no", "confidence": 0.97, "observed": "이름표의 글자"}

    assert C.check(found, look) == 0
    assert looked == ["plate"]  # the text was read surely enough: it needs no look of its own
    assert [(c.kind, c.sources, c.status, c.basis) for c in found] == [("plate", ["plate-1"], "excluded", "vlm"), ("text", ["text-1"], "kept", "reading")]
    plates, kept_texts, checks = C.assemble(C.from_json(C.to_json(found), tracks, text_tracks, texts))
    assert plates == [] and [(t.id, t.text) for t in kept_texts] == [("text-1", "김민지 바리스타")]
    assert [(c.kind, c.status, c.tracks) for c in checks] == [("plate", "excluded", ["TP1"]), ("text", "kept", ["TX1"])]
