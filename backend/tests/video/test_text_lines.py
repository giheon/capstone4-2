"""Text lines (core/video/analysis/text_plate/lines.py, plan experiments/grouping/plan.md §5).

Frames are drawn: a textured scene (analysis pixels) seen through a fixed or panning window, a text box at one
place. Frames are 10 per second; every frame is an analysis frame and the camera grid is every fifth.
"""

import numpy as np

from privframe.core.contracts import Track, TrackPoint
from privframe.core.video.analysis.text_plate import lines
from tests.video.test_consolidation import textured

FPS = 10
TIMES = [f / FPS for f in range(200)]
GRID = [list(range(0, 200, 5))]
ANALYSIS = {"S1": list(range(200))}
TEXT = (300.0, 100.0, 60.0, 20.0)  # where the text is in the scene (or on the screen)


def fragment(name: str, frames, box=TEXT, **extra) -> lines.Fragment:
    """Readings at `frames`; `box` fixed or a function of the frame."""
    return lines.Fragment(name, "S1", [(f, f / FPS, box(f) if callable(box) else box) for f in frames], **extra)


def window(pan: float = 0.0, changed: tuple[int, int] | None = None, panel_speed: float = 0.0):
    """Frames reader: a 250x500 window onto a 250x900 scene, moving `pan` pixels a frame. `changed`: the
    surroundings of TEXT are painted over in these frames. `panel_speed`: a textured panel with the text moves this
    many pixels a frame across a still scene."""
    scene, other, panel = textured(3, (250, 900)), textured(4, (60, 180)), textured(5, (60, 180))

    def frames(indices):
        out = {}
        for f in indices:
            canvas = scene.copy()
            if changed and changed[0] <= f < changed[1]:
                canvas[80:140, 240:420] = other
            if panel_speed:
                x = int(150 + panel_speed * f)
                if x + 180 <= canvas.shape[1]:
                    canvas[80:140, x : x + 180] = panel
            out[f] = canvas[:, int(pan * f) : int(pan * f) + 500].copy()
        return out

    return frames


def run(fragments, frames, **numbers):
    found = lines.evidence(fragments, frames=frames, grid=GRID, analysis=ANALYSIS, times=TIMES, tracked=lambda f: [])
    return lines.join(fragments, found, **numbers)


def test_same_place_takes_a_shorter_value_and_a_part_of_the_line_but_not_the_next_row_or_a_neighbour():
    assert lines.same_place((864, 1028, 143, 34), (884, 1028, 105, 35))  # 28MPH, then 4MPH
    assert lines.same_place((100, 50, 40, 20), (100, 50, 200, 20))  # "Anad" within "Anadolu Meydani"
    assert not lines.same_place((100, 50, 60, 20), (100, 75, 60, 20))  # the next row
    assert not lines.same_place((100, 50, 60, 20), (170, 50, 60, 20))  # the next word on the row
    assert not lines.same_place((100, 50, 60, 20), (100, 50, 60, 40))  # twice as tall


def test_a_screen_overlay_is_one_line_while_the_camera_pans_and_its_value_changes():
    on_screen = (300.0, 200.0, 60.0, 20.0)
    a, b = fragment("TX1", range(0, 30, 5), on_screen), fragment("TX2", range(60, 90, 5), (306.0, 200.0, 48.0, 20.0))
    groups, links = run([a, b], window(pan=2.0))
    assert groups == [[0, 1]] and [(k.kind, k.result) for k in links if k.result == "joined"] == [("screen", "joined")]
    assert next(k for k in links if k.kind == "screen").detail["background_moved"] == 2.5  # inside each: 50 px, 20 px tall


def test_a_sign_drifting_with_the_scene_is_not_a_screen_line_however_far_the_camera_moves_in_the_gap():
    # A street sign read three times while the camera creeps (10 px, within the place tolerance), then another text
    # read once at that spot of the picture 15 s later, after the camera moved 150 px: the gap was not seen, and while
    # the sign was seen the background hardly moved (a fragment's own stillness and movement prove a screen text).
    def sign(f):
        return (TEXT[0] - 1.0 * f, TEXT[1], TEXT[2], TEXT[3])

    a, b = fragment("TX1", (0, 5, 10), sign), fragment("TX2", (160,), sign(0))
    found = lines.evidence([a, b], frames=window(pan=1.0), grid=GRID, analysis=ANALYSIS, times=TIMES, tracked=lambda f: [])
    screen = next(k for k in found if k.kind == "screen")
    assert screen.detail["background_moved"] == 0.5 and lines.decide(screen) == "unverifiable:background-still"
    assert lines.join([a, b], found)[0] == [[0], [1]]


def test_a_text_sliding_out_of_the_picture_does_not_look_still():
    # The camera pans; a text leaves by the left edge, its box cut there (x = 0, narrowing): in the picture the cut box
    # stays put while the background moves, which would prove a screen text. Another text read once at that spot
    # later must not join it.
    def leaving(f):
        return (0.0, 100.0, 80.0 - 2.0 * f, 20.0)

    a, b = fragment("TX1", (0, 5, 10, 15), leaving), fragment("TX2", (40,), (5.0, 100.0, 40.0, 20.0))
    found = lines.evidence([a, b], frames=window(pan=2.0), grid=GRID, analysis=ANALYSIS, times=TIMES, tracked=lambda f: [])
    assert next(k for k in found if k.kind == "screen").result == "unverifiable:read-once"
    assert lines.join([a, b], found)[0] == [[0], [1]]


def test_two_tightly_stacked_rows_are_not_one_place():
    # OCR boxes are padded: two rows of 20 px text, 14 px apart, give boxes whose centres differ by 0.4 of a height.
    assert not lines.same_place((100, 50, 120, 20), (100, 58, 120, 20))
    assert lines.same_place((100, 50, 120, 20), (100, 55, 120, 20))  # a reading jittering by a quarter of a height


def test_a_text_still_in_the_picture_with_a_still_background_is_not_a_screen_line_by_itself():
    a, b = fragment("TX1", range(0, 30, 5)), fragment("TX2", range(60, 90, 5))
    found = lines.evidence([a, b], frames=window(changed=(40, 50)), grid=GRID, analysis=ANALYSIS, times=TIMES, tracked=lambda f: [])
    screen = next(k for k in found if k.kind == "screen")
    assert lines.decide(screen) == "unverifiable:background-still"
    groups, links = lines.join([a, b], found)  # and the scene evidence sees the surroundings change in the gap
    assert groups == [[0], [1]] and next(k for k in links if k.kind == "scene").result == "changed"


def test_a_sign_is_one_line_across_a_gap_with_a_fixed_camera_and_with_a_panning_one():
    for pan in (0.0, 2.0):
        def place(f, pan=pan):
            return (TEXT[0] - pan * f, TEXT[1], TEXT[2], TEXT[3])

        a, b = fragment("TX1", range(0, 30, 5), place), fragment("TX2", range(70, 100, 5), place)
        groups, links = run([a, b], window(pan=pan))
        joined = [k for k in links if k.result == "joined"]
        assert groups == [[0, 1]] and joined and joined[0].kind == "scene", (pan, [(k.kind, k.result, k.detail) for k in links])


def test_followed_evidence_is_not_looked_for_unless_turned_on():
    def on_panel(f):
        return (150 + 3.0 * f + 60, 100.0, 60.0, 20.0)

    a, b = fragment("TX1", range(0, 20, 5), on_panel), fragment("TX2", range(35, 60, 5), on_panel)
    groups, links = run([a, b], window(panel_speed=3.0))
    assert groups == [[0], [1]] and not [k for k in links if k.kind == "followed"]


def test_a_panel_moving_across_the_scene_is_followed_and_a_still_sign_is_not_taken_for_it(monkeypatch):
    monkeypatch.setattr(lines, "FOLLOW", True)

    def on_panel(f):
        return (150 + 3.0 * f + 60, 100.0, 60.0, 20.0)

    a, b = fragment("TX1", range(0, 20, 5), on_panel), fragment("TX2", range(35, 60, 5), on_panel)
    groups, links = run([a, b], window(panel_speed=3.0))
    assert groups == [[0, 1]] and [k.kind for k in links if k.result == "joined"] == ["followed"]
    # a text that stays where the panel's text was when it was last read: not where the panel went
    still = fragment("TX3", range(35, 60, 5), on_panel(15))
    groups, links = run([a, still], window(panel_speed=3.0))
    assert groups == [[0], [1]]


def test_texts_read_in_one_frame_at_two_places_are_never_one_line_and_a_text_where_both_were_takes_neither():
    left, right = fragment("TX1", range(0, 30, 5), (190.0, 100.0, 50.0, 20.0)), fragment("TX2", range(0, 30, 5), (260.0, 100.0, 50.0, 20.0))
    wide = fragment("TX3", range(40, 60, 5), (190.0, 100.0, 120.0, 20.0))  # both, read later as one box
    assert lines.apart(left, right) and lines.never({0}, {1}, [left, right, wide])
    groups, links = run([left, right, wide], window())
    assert groups == [[0], [1], [2]]
    assert sorted(k.result for k in links if k.kind == "scene") == ["contested", "contested"]  # evidence to both: neither


def test_two_fragments_read_once_each_cannot_show_they_stay_put():
    a, b = fragment("TX1", [10]), fragment("TX2", [60])
    groups, links = run([a, b], window())
    assert groups == [[0], [1]] and {k.result for k in links if k.kind in ("screen", "scene")} == {"unverifiable:read-once"}


def test_a_name_tag_is_one_line_on_one_body_and_never_with_a_text_off_it():
    body = Track(id="T1", kind="person", segment="S1", points=[TrackPoint(f=f, t=f / FPS, box=(250.0, 40.0, 160.0, 200.0), score=0.9) for f in range(200)])
    a = fragment("TX1", range(0, 30, 5), body="T1")
    b = fragment("TX2", range(60, 90, 5), body="T1")
    off = fragment("TX3", range(120, 150, 5), (100.0, 180.0, 60.0, 20.0))
    found = lines.evidence([a, b, off], frames=window(changed=(40, 50)), grid=GRID, analysis=ANALYSIS, times=TIMES, tracked=lambda f: [],
                           bodies={"T1": body})
    groups, links = lines.join([a, b, off], found)
    assert groups == [[0, 1], [2]] and any(k.kind == "person" and k.result == "joined" for k in links)
    assert lines.on_body(fragment("TX9", range(0, 30, 5)), [body]) == "T1"
    assert lines.never({0, 1}, {2}, [a, b, off])


def test_a_fragment_with_evidence_to_a_tag_and_to_a_sign_where_the_tag_was_joins_neither():
    body = Track(id="T1", kind="person", segment="S1", points=[TrackPoint(f=f, t=f / FPS, box=(250.0, 40.0, 160.0, 200.0), score=0.9) for f in range(100)])
    a, b = fragment("TX1", range(0, 30, 5), body="T1"), fragment("TX2", range(60, 90, 5), body="T1")
    sign = fragment("TX3", range(120, 150, 5))  # the same place of the picture once the body is gone
    found = lines.evidence([a, b, sign], frames=window(changed=(40, 50)), grid=GRID, analysis=ANALYSIS, times=TIMES, tracked=lambda f: [],
                           bodies={"T1": body})
    groups, links = lines.join([a, b, sign], found)
    assert groups == [[0], [1], [2]] and {k.result for k in links if k.result in ("joined", "contested")} == {"contested"}


def test_the_result_does_not_depend_on_the_order_of_the_fragments():
    on_screen = (300.0, 200.0, 60.0, 20.0)
    made = [fragment("TX1", range(0, 30, 5), on_screen), fragment("TX2", range(60, 90, 5), on_screen), fragment("TX3", range(120, 150, 5), on_screen)]
    ids = lambda fs, groups: sorted(sorted(fs[i].id for i in g) for g in groups)  # noqa: E731
    first = ids(made, run(made, window(pan=2.0))[0])
    again = list(reversed(made))
    assert ids(again, run(again, window(pan=2.0))[0]) == first == [["TX1", "TX2", "TX3"]]


def test_flat_surroundings_are_not_evidence():
    flat = np.full((250, 500), 120, np.uint8)
    assert lines.band(flat, TEXT) is None
