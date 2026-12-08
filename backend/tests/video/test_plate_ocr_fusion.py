"""Observable ownership, frame geometry and confirmation for the optional plate/OCR profile."""

from __future__ import annotations

from privframe.core.contracts import Decision, TextItem, Track, TrackPoint, VideoUnderstanding
from privframe.core.video.geometry import Timeline, build_regions, cover, visible_ranges
from privframe.core.video.analysis.text_plate import candidates, plate_fusion
from privframe.core.video.observations.understanding import build_targets

SIZE = (900, 500)
TIMES = [i / 10 for i in range(161)]


def outline(t):
    return (30 + 7 * t, 140, 130 + t, 40)


def letters(t):
    x, y, w, h = outline(t)
    return (x + 0.1 * w, y + 0.1 * h, 0.8 * w, 0.8 * h)


def tracks(name, kind, frames, box, *, times=TIMES, segment="S1"):
    return Track(
        id=name,
        kind=kind,
        segment=segment,
        points=[TrackPoint(f=f, t=times[f], box=box(times[f]), score=0.9) for f in frames],
    )


def reading(track, value="AB 1234", kind="other"):
    return TextItem(id="text-" + track.id, text=value, kind=kind, tracks=[track.id], confidence=0.93)


def assemble(plates, ocr, items, **kwargs):
    cs = plate_fusion.consolidate(plates, ocr, items, TIMES, SIZE, **kwargs)
    data = candidates.to_json(cs)
    restored = candidates.from_json(data, plates, ocr, items)
    p, t, checks = candidates.assemble(restored)
    u = VideoUnderstanding(
        plates=p,
        texts=t,
        checks=checks,
        tracks=[*plates, *ocr, *(t for c in restored for t in c.supplemental)],
    )
    clock = Timeline.build(TIMES, 16.1, 0.1)
    u.visible = visible_ranges(u, clock)
    return cs, u, clock


def test_two_plate_fragments_become_one_review_target_and_one_full_outline():
    items = [tracks("a", "plate", range(8, 22), outline), tracks("b", "plate", range(90, 111), outline)]
    text = tracks("x", "text", range(0, 151, 5), letters)
    cs, u, clock = assemble(items, [text], [reading(text)])
    assert len(cs) == 1 and cs[0].status == "kept"
    assert u.plates[0].tracks == ["a", "b", "x"]
    assert [t.id for t in build_targets(u)] == ["plate-1"]
    boxes = cover(u, "plate-1", "plate", clock)
    for f in (0, 12, 55, 98, 145):
        assert len(boxes[f]) == 1
        assert all(abs(a - b) < 1e-6 for a, b in zip(boxes[f][0], outline(TIMES[f])))
    assert [t.id for t in u.tracks] == ["a", "b", "x"]
    decision = Decision(
        id="d",
        target_id="plate-1",
        target_label="번호판",
        scope="plate",
        method="mosaic",
        ranges=u.visible["plate-1:plate"],
        rationale="검수",
    )
    assert all(len(rs) == 1 for rs in build_regions(u, [decision], clock, width=900, height=500).values())


def test_single_detector_observation_requires_independent_visible_support():
    p = tracks("p", "plate", [50], outline)
    text = tracks("x", "text", range(0, 101, 5), letters)

    def check(kind, boxed, crops):
        assert kind == "plate_lettering" and boxed[0] == 50 and {f for f, _ in crops} == {0, 100}
        return {"verdict": "yes", "confidence": 0.9}

    cs, u, _ = assemble([p], [text], [reading(text)], verify_link=check)
    assert len(u.plates) == 1 and not u.texts and cs[0].fusion["links"]["text-x"]["visual"]["frame"] == 50
    for reply in ("no", "unclear"):
        _, u, _ = assemble(
            [p], [text], [reading(text)], verify_link=lambda *args: {"verdict": reply, "confidence": 1}
        )
        assert u.plates[0].tracks == ["p"] and len(u.texts) == 1


def test_full_frame_confirmation_independent_of_vehicle_and_ocr_only_rejection_restores_text():
    text = tracks("x", "text", range(0, 101, 5), letters)
    cs, u, _ = assemble([], [text], [reading(text)], recheck=lambda f: [(outline(TIMES[f]), 0.92)])
    assert len(cs) == 1 and len(cs[0].supplemental) == 3
    assert u.plates[0].outline and not u.texts and u.plates[0].tracks[-1] == "x"
    assert all(u.track(t) for t in u.plates[0].tracks)
    cs, u, _ = assemble([], [text], [reading(text)])
    assert build_targets(u)[0].label.startswith("번호판 여부 확인")
    candidates.check(cs, lambda _: {"verdict": "no", "confidence": 0.97, "observed": "간판"})
    p, ts, log = candidates.assemble(
        candidates.from_json(candidates.to_json(cs), [], [text], [reading(text)])
    )
    assert not p and len(ts) == 1 and {c.status for c in log} == {"excluded", "kept"}


def test_two_simultaneous_cars_cannot_merge_via_one_ambiguous_text_or_its_fragments():
    frames = range(0, 91, 5)
    a = tracks("a", "plate", frames, outline)
    b = tracks("b", "plate", frames, lambda t: (outline(t)[0] + 24, *outline(t)[1:]))
    text = tracks("x", "text", frames, lambda t: (letters(t)[0] + 12, *letters(t)[1:]))
    _, u, _ = assemble([a, b], [text], [reading(text)])
    assert len(u.plates) == 2 and len(u.texts) == 1 and all(len(p.tracks) == 1 for p in u.plates)


def test_identical_text_in_another_scene_and_caption_crossing_stay_separate():
    p = tracks("p", "plate", range(21), outline)
    cut = tracks("q", "plate", range(100, 121), outline, segment="S2")
    x = tracks("x", "text", range(0, 121, 5), letters)
    caption = tracks("y", "text", [5, 10], letters)
    _, u, _ = assemble([p, cut], [x, caption], [reading(x), reading(caption, kind="caption")])
    assert len(u.plates) == 2 and len(u.texts) == 1
    assert {tuple(p.tracks) for p in u.plates} == {("p", "x"), ("q",)}


def test_interpolation_alone_does_not_bridge_occluded_gap_or_an_ocr_position_jump():
    p, q = tracks("p", "plate", range(11), outline), tracks("q", "plate", range(90, 101), outline)
    for frames, box in [
        ([0, 5, 10, 90, 95, 100], letters),
        (range(0, 101, 5), lambda t: letters(t) if t < 5 else (750, 50, 90, 30)),
    ]:
        text = tracks("x", "text", frames, box)
        _, u, _ = assemble([q, p], [text], [reading(text)])
        assert len(u.plates) == 2 and len(u.texts) == 1


def test_vfr_interpolation_uses_original_times_and_legacy_serialization_stays_identical():
    ts = [0, 0.02, 0.11, 0.18, 0.36, 0.5]
    p = tracks("p", "plate", [0, 5], outline, times=ts)
    x = tracks("x", "text", [0, 5], letters, times=ts)
    found = plate_fusion.consolidate([p], [x], [reading(x)], ts, SIZE)
    for pt in found[0].outline[0].points:
        assert pt.t == ts[pt.f] and abs(pt.box[0] - outline(pt.t)[0]) < 1e-6
    old = candidates.consolidate([p], [x], [reading(x)])
    assert (
        "fusion" not in candidates.to_json(old)[0]
        and "outline" not in candidates.assemble(old)[0][0].model_dump()
    )


def test_estimated_outline_keeps_both_consistent_edges_and_rejects_distant_ocr():
    p = plate_fusion.PathEvidence(tracks("p", "plate", [3, 7], lambda _: (30, 15, 100, 40)))
    x = plate_fusion.PathEvidence(tracks("x", "text", [3, 7], lambda _: (50, 18, 78, 32)))
    # At both a direct and an interpolated frame, the lettering-derived right edge extends past the detector.
    for f in (3, 5):
        assert plate_fusion._frame_outline([p], [(x, (0, 0, 0.25, 0))], f, TIMES[f], SIZE) == (
            30,
            15,
            117.5,
            40,
        )
    unrelated = plate_fusion.PathEvidence(tracks("y", "text", [3, 7], lambda _: (200, 18, 78, 32)))
    assert plate_fusion._frame_outline([p], [(unrelated, (1, 1, 1, 1))], 5, TIMES[5], SIZE) == (
        30,
        15,
        100,
        40,
    )


def test_single_variant_needs_same_time_and_place_and_prefers_repeated_reading():
    plate = tracks("p", "plate", range(30), outline)
    stable = tracks("x", "text", range(0, 11, 5), letters)
    other = tracks("y", "text", [8], letters)
    late = tracks("z", "text", [25], letters)
    _, u, _ = assemble(
        [plate],
        [stable, other, late],
        [
            reading(stable).model_copy(update={"confidence": 0.75}),
            reading(other, "AB 1231"),
            reading(late, "AB 1230"),
        ],
    )
    assert u.plates[0].text == "AB 1234" and set(u.plates[0].tracks) == {"p", "x", "y"}
    assert [t.tracks for t in u.texts] == [["z"]]


def test_auxiliary_only_inconclusive_returns_one_uncertain_target():
    x = tracks("x", "text", [5], letters)
    cs, _, _ = assemble(
        [],
        [x],
        [reading(x)],
        recheck=lambda f: [(outline(TIMES[f]), 0.45)],
        verify_link=lambda *args: {"verdict": "unclear", "confidence": 0.4},
    )
    candidates.check(cs, lambda c: {"verdict": "unclear", "confidence": 0.4})
    p, txt, log = candidates.assemble(cs)
    assert len(p) == 1 and not txt and log[0].status == "uncertain"


def test_persistent_overlay_requires_visual_confirmation_even_in_an_untyped_ocr_track():
    p = tracks("p", "plate", range(31), outline)
    x = tracks("x", "text", range(0, 31, 5), letters)
    seen = []

    def reject(kind, boxed, crops):
        seen.append((kind, boxed[0]))
        return {"verdict": "no", "confidence": 0.97}

    _, u, _ = assemble([p], [x], [reading(x, "LIVE")], verify_link=reject)
    assert [k for k, _ in seen] == ["plate_lettering"]
    assert u.plates[0].tracks == ["p"] and u.texts[0].text == "LIVE"
