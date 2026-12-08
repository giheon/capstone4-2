"""A text line joined from pieces, as a candidate and as a target (experiments/grouping/plan.md §5.2, §5.6, §6, §7):
its values, the two looks it needs before it is left out, its coverage (each piece where it was read, nothing
between) and the leak check over every value it showed."""

import numpy as np

from privframe.core.contracts import TextItem, TextValue, Track, TrackPoint
from privframe.core.video.analysis.text_plate import candidates as C
from privframe.core.video.geometry import cover, cover_tracks
from tests.video.test_core_geometry import clip, known
from tests.video.test_core_perception import SceneReader, checker, never, small_frame

SPEED = (864.0, 1028.0, 143.0, 34.0)


def piece(track_id: str, frames, box=SPEED, fps: float = 10.0) -> Track:
    return Track(id=track_id, kind="text", segment="S1", points=[TrackPoint(f=f, t=f / fps, box=box, score=0.9) for f in frames])


def speed_line():
    """A speed display read as three pieces: 28 MPH (one value), then 28 -> 25 MPH, then 25 MPH again, smaller."""
    tracks = [piece("TX1", range(0, 10)), piece("TX2", range(15, 30)), piece("TX3", range(40, 44), (880.0, 1030.0, 100.0, 30.0))]
    items = [
        TextItem(id="text-1", text="28 MPH", tracks=["TX1"], confidence=0.55),
        TextItem(id="text-2", text="25 MPH", tracks=["TX2"], confidence=0.8, readings=[
            TextValue(text="28 MPH", start=1.5, end=1.9, count=5, confidence=0.7), TextValue(text="25 MPH", start=2.0, end=2.9, count=10, confidence=0.82)]),
        TextItem(id="text-3", text="25mph", tracks=["TX3"], confidence=0.5),
    ]  # fmt: skip
    return tracks, items


def test_a_line_keeps_every_value_in_time_order_and_its_text_is_the_value_read_most():
    tracks, items = speed_line()
    line = C.merge_texts(items, tracks)
    # 28 MPH read 10 times by the first piece and 5 by the second, 0.6 s later: the time between pieces was not seen,
    # so two stretches, not one from 0.0 to 1.9; "25mph" (the same value once normalised) 1.1 s after 25 MPH, as read
    assert [(v.text, v.start, v.end, v.count) for v in line.readings] == [
        ("28 MPH", 0.0, 0.9, 10), ("28 MPH", 1.5, 1.9, 5), ("25 MPH", 2.0, 2.9, 10), ("25mph", 4.0, 4.3, 4)]  # fmt: skip
    assert line.text == "28 MPH" and line.tracks == ["TX1", "TX2", "TX3"] and line.confidence == 0.8 and line.id == "text-1"
    assert C.merge_texts(items[2:], tracks).readings == []  # one value: nothing to list


def test_stretches_of_a_value_from_two_pieces_are_one_only_where_both_pieces_read_it_at_the_same_time():
    tracks = [piece("TX1", range(0, 10)), piece("TX2", range(5, 13)), piece("TX3", range(40, 44))]
    items = [
        TextItem(id="text-1", text="ATM", tracks=["TX1"], confidence=0.6),
        TextItem(id="text-2", text="ATM", tracks=["TX2"], confidence=0.9, readings=[
            TextValue(text="ATM", start=0.5, end=1.0, count=6, confidence=0.9), TextValue(text="ATN", start=1.1, end=1.2, count=2, confidence=0.7)]),
        TextItem(id="text-3", text="ATM", tracks=["TX3"], confidence=0.7),
    ]  # fmt: skip
    line = C.merge_texts(items, tracks)
    # TX1 (0.0-0.9) and TX2 (0.5-1.0) read ATM at once: one stretch 0.0-1.0; TX3 read it again 3 s later: its own
    assert [(v.text, v.start, v.end, v.count) for v in line.readings] == [("ATM", 0.0, 1.0, 16), ("ATN", 1.1, 1.2, 2), ("ATM", 4.0, 4.3, 4)]


def test_a_joined_line_is_assembled_as_one_text_and_single_texts_as_they_were():
    tracks, items = speed_line()
    line = C.Candidate(kind="text", texts=items, text_tracks=tracks, sources=["text-1", "text-2", "text-3"])
    alone = C.Candidate(kind="text", texts=[TextItem(id="text-4", text="EXIT", tracks=["TX9"], confidence=0.9)], text_tracks=[piece("TX9", range(50, 60))], sources=["text-4"])
    C._by_reading(line)
    assert (line.status, line.reason) == ("kept", "글자 인식 신뢰도 0.80")  # its surest piece
    _, texts, checks = C.assemble([line, alone])
    assert [(t.id, t.text, t.tracks) for t in texts] == [("text-1", "28 MPH", ["TX1", "TX2", "TX3"]), ("text-2", "EXIT", ["TX9"])]
    assert texts[1] == alone.texts[0].model_copy(update={"id": "text-2"})
    assert checks[0].text == "28 MPH" and checks[0].sources == ["text-1", "text-2", "text-3"]


def test_a_line_of_several_pieces_is_left_out_only_when_a_second_look_through_its_other_pieces_also_says_no():
    tracks, items = speed_line()

    def made():
        line = C.Candidate(kind="text", texts=items, text_tracks=tracks, sources=["text-1", "text-2", "text-3"], status="uncertain", basis="vlm")
        return [line]

    for second, status in (("no", "excluded"), ("yes", "kept"), ("unclear", "uncertain")):
        seen: list[list[str]] = []

        def look(candidate, second=second):
            seen.append(candidate.sources)
            return {"verdict": "no" if len(seen) == 1 else second, "confidence": 0.9, "observed": f"look {len(seen)}"}

        found = made()
        assert C.check(found, look) == 0
        # the first look is shown the largest box (TX1/TX2 are larger than TX3; TX1 comes first): the second
        # sees the line without that piece
        assert seen == [["text-1", "text-2", "text-3"], ["text-2", "text-3"]]
        assert found[0].status == status and found[0].reason.startswith("1차: look 1 (0.90) · 2차: look 2")
    single = [C.Candidate(kind="text", texts=items[:1], text_tracks=tracks[:1], sources=["text-1"], status="uncertain", basis="vlm")]
    calls = []
    C.check(single, lambda c: calls.append(c) or {"verdict": "no", "confidence": 0.9})
    assert single[0].status == "excluded" and len(calls) == 1  # one piece: one look, as before


def test_plates_alone_are_looked_at_first_and_the_texts_of_a_ruled_out_plate_wait_for_the_lines():
    plate_track = Track(id="TP1", kind="plate", segment="S1", points=[TrackPoint(f=f, t=f / 10, box=(10.0, 10.0, 40.0, 20.0), score=0.9) for f in range(10)])
    inside = piece("TX5", range(0, 10), (12.0, 12.0, 30.0, 14.0))
    text = TextItem(id="text-5", text="O", tracks=["TX5"], confidence=0.3)
    plate = C.Candidate(kind="plate", plate_tracks=[plate_track], texts=[text], text_tracks=[inside], sources=["plate-1", "text-5"], status="uncertain", basis="vlm")
    other = C.Candidate(kind="text", texts=[TextItem(id="text-6", text="A", tracks=["TX6"], confidence=0.3)], text_tracks=[piece("TX6", range(0, 5))],
                        sources=["text-6"], status="uncertain", basis="vlm")
    found = [plate, other]
    looked = []
    C.check(found, lambda c: looked.append(c.kind) or {"verdict": "no", "confidence": 0.9}, only="plate")
    assert looked == ["plate"] and plate.status == "excluded"
    assert [(c.kind, c.sources, c.status) for c in found[1:]] == [("text", ["text-6"], "uncertain"), ("text", ["text-5"], "uncertain")]


def test_a_line_is_covered_where_each_piece_was_read_and_never_bridged_between_pieces():
    timeline = clip()
    a = Track(id="TX1", kind="text", segment="S1", points=[TrackPoint(f=f, t=f / 30, box=SPEED, score=0.9) for f in range(0, 60, 5)])
    b = Track(id="TX2", kind="text", segment="S1", points=[TrackPoint(f=f, t=f / 30, box=SPEED, score=0.9) for f in range(90, 150, 5)])
    line = known([a, b], texts=[TextItem(id="text-1", text="28 MPH", tracks=["TX1", "TX2"])], timeline=timeline)
    assert line.parts_for("text-1", "text") == [[a], [b]]
    each = {**cover_tracks([a], timeline), **cover_tracks([b], timeline)}
    assert cover(line, "text-1", "text", timeline) == dict(sorted(each.items()))
    assert cover_tracks([a, b], timeline).keys() - each.keys()  # one list of tracks would bridge the 1 s between them
    one = known([a], texts=[TextItem(id="text-1", text="28 MPH", tracks=["TX1"])], timeline=timeline)
    assert one.parts_for("text-1", "text") == [[a]]


def test_every_value_a_redacted_line_showed_is_looked_for_on_the_output():
    reader = SceneReader({20: [((60.0, 40.0, 80.0, 12.0), "25 MPH", 0.9)], 30: [((60.0, 40.0, 80.0, 12.0), "61 MPH", 0.9)]})
    check = checker(reader=reader, texts={"D-1": ("속도 표시", ["28 MPH", "25 MPH"])}, text_frames=[20, 30], frame_count=40)
    check.scan(20, small_frame(20), 2.0, never, [])
    check.scan(30, small_frame(30), 2.0, never, [])
    assert [(leak.frame, leak.ref) for leak in check.leaks] == [(20, "D-1")]  # 25 MPH, the second value; 61 MPH was never shown


def test_the_leak_check_is_given_every_value_of_a_line_and_one_text_as_before(monkeypatch):
    from privframe.core.contracts import Decision
    from privframe.core.video.output.redetection import output_checker
    from tests.video.test_core_perception import FakeEmbedder, FakeFaces, FakeReader, asset, profile

    timeline = clip()
    a = Track(id="TX1", kind="text", segment="S1", points=[TrackPoint(f=f, t=f / 30, box=SPEED, score=0.9) for f in range(0, 60, 5)])
    b = Track(id="TX2", kind="text", segment="S1", points=[TrackPoint(f=f, t=f / 30, box=(10.0, 10.0, 60.0, 20.0), score=0.9) for f in range(0, 60, 5)])
    texts = [TextItem(id="text-1", text="28 MPH", tracks=["TX1"], readings=[TextValue(text="28 MPH", start=0, end=1, count=3, confidence=0.9),
                                                                          TextValue(text="25 MPH", start=1, end=2, count=3, confidence=0.9),
                                                                          TextValue(text="5", start=2, end=2, count=1, confidence=0.9)]),
             TextItem(id="text-2", text="EXIT", tracks=["TX2"])]  # fmt: skip
    understanding = known([a, b], texts=texts, timeline=timeline)
    decisions = [Decision(id=f"D-{n}", target_id=f"text-{n}", target_label=f"대상 text-{n}", scope="text", method="mosaic", shape="box", ranges=[(0.0, 2.0)], rationale="")
                 for n in (1, 2)]  # fmt: skip
    made = output_checker(profile(), asset(), understanding, decisions, timeline, faces=FakeFaces({}), embedder=FakeEmbedder({}), reader=FakeReader())  # type: ignore[arg-type]
    assert made.texts == {"D-1": ("대상 text-1", ["28 MPH", "25 MPH"]), "D-2": ("대상 text-2", "EXIT")}  # "5" is too short to look for
    assert np.all(np.array(made.text_frames) >= 0)


def test_a_line_with_several_values_says_every_value_with_every_stretch_and_leaves_none_out():
    from privframe.core.video.observations.understanding import build_targets, values_text

    tracks, items = speed_line()
    line = C.merge_texts(items, tracks)
    note = "(문자 인식 결과로 오인식이 포함될 수 있음, 처음 인식된 순)"
    # every reading as read, times in seconds as the line's 처리 구간 is written (10.5~12)
    assert values_text(line.readings) == f' · 인식된 값 3개{note}: "28 MPH" 0~0.9, 1.5~1.9; "25 MPH" 2~2.9; "25mph" 4~4.3'
    assert values_text([]) == ""
    # a board of notices: a name read once among many is said like every other value, and a value read again is
    # one value with both of its stretches
    board = [TextValue(text=f"안내 {n}", start=2.0 * n, end=2.0 * n + 1.5, count=4, confidence=0.9) for n in range(9)]
    board.insert(5, TextValue(text="홍길동 010-1234-5678", start=9.6, end=9.6, count=1, confidence=0.6))
    board.append(TextValue(text="안내 0", start=20.0, end=21.0, count=3, confidence=0.9))
    said = values_text(board)
    assert said.startswith(f" · 인식된 값 10개{note}: ") and '"홍길동 010-1234-5678" 9.6;' in said
    assert '"안내 0" 0~1.5, 20~21;' in said and said.endswith('"안내 8" 16~17.5')
    target = next(t for t in build_targets(known(tracks, texts=[line])) if t.id == "text-1")
    assert target.label == '글자 "28 MPH"' and target.detail == "화면 속 글자 · 인식 신뢰도 0.80" + values_text(line.readings)
    single = next(t for t in build_targets(known(tracks[:1], texts=[items[0]])) if t.id == "text-1")
    assert single.detail == "화면 속 글자 · 인식 신뢰도 0.55"  # one value: as before


def test_the_ocr_candidates_that_keep_every_reading_are_the_ones_the_analyst_list_treats_so():
    from privframe.core.infra.pipeline import load_catalog
    from privframe.core.infra.settings import CoreSettings
    from privframe.core.video.observations.understanding import READING_OCR

    slot = load_catalog(CoreSettings().pipeline_dir).slot("perception.ocr")
    assert READING_OCR == {c.id for c in slot.candidates if (c.options or {}).get("readings")}
    assert slot.default not in READING_OCR
