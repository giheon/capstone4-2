"""uv run pytest experiments/grouping/scripts/test_synth.py   (needs the calibration sequences: public_data.py fetch)"""

import hashlib
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent))

import synth  # noqa: E402

pytestmark = pytest.mark.skipif(not (synth.SOURCE / "MOT17-02/img1/000001.jpg").exists(), reason="calibration sequences not fetched")
PAN = next(s for s in synth.SPECS if s.name == "pan-02")
TEXT = next(s for s in synth.SPECS if s.name == "text-pan-10")


def crop(image, box, side=64):
    x, y, w, h = (int(round(v)) for v in box)
    return cv2.resize(cv2.cvtColor(image[max(0, y) : y + h, max(0, x) : x + w], cv2.COLOR_BGR2GRAY), (side, side)).astype(np.float32)


def alike(a, b):
    return float(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED)[0, 0])


def found(image, patch, box, slack=3):
    """Best match of `patch` within `slack` pixels of where the truth puts it (pasting and warping round to pixels)."""
    x, y = int(round(box[0])) - slack, int(round(box[1])) - slack
    h, w = patch.shape[:2]
    area = cv2.cvtColor(image[y : y + h + 2 * slack, x : x + w + 2 * slack], cv2.COLOR_BGR2GRAY)
    return float(cv2.matchTemplate(area, patch, cv2.TM_CCOEFF_NORMED).max())


def whole(clip, box, apart=60):
    """Frames, well apart, where the place is entirely inside the window."""
    out = []
    for f in range(clip["frames"]):
        if synth.inside(synth.project(np.array(clip["camera"][f]), box)) == 1.0 and (not out or f - out[-1] >= apart):
            out.append(f)
    return out


@pytest.fixture(scope="module")
def clip():
    return synth.build(PAN)


@pytest.fixture(scope="module")
def text_clip():
    return synth.build(TEXT)


@pytest.fixture(scope="module")
def still():
    return cv2.imread(str(synth.SOURCE / PAN.sequence / "img1" / f"{PAN.frame:06d}.jpg"))


def test_the_same_seed_gives_the_same_clip(clip):
    assert synth.build(PAN) == clip
    first, second = (hashlib.sha256(b"".join(image.tobytes() for _, image in synth.render(clip, [0, 200]))).hexdigest() for _ in range(2))
    assert first == second


def test_a_place_box_follows_the_pixels_and_a_wrong_camera_does_not(clip, still):
    plain = next(p for p in clip["people"] if p["kind"] == "plain")
    want = crop(still, plain["scene_box"])
    frames = [f for f in whole(clip, plain["scene_box"]) if not any(a <= f / clip["fps"] < b for a, b in plain["hidden"])][:4]
    assert len(frames) >= 2
    for f, image in synth.render(clip, frames):
        right = synth.project(np.array(clip["camera"][f]), plain["scene_box"])
        other = max(range(clip["frames"]), key=lambda g: abs(clip["camera"][g][0][2] - clip["camera"][f][0][2]))
        wrong = synth.project(np.array(clip["camera"][other]), plain["scene_box"])
        assert alike(want, crop(image, right)) > 0.9
        assert alike(want, crop(image, wrong)) < alike(want, crop(image, right)) - 0.3


def test_a_swap_changes_the_picture_at_its_time_and_not_before(clip, still):
    swap = next(e for e in clip["events"] if e["kind"] == "swap")
    box = next(p["scene_box"] for p in clip["people"] if p["place"] == swap["place"])
    want = crop(still, box)
    before, after = int((swap["at"] - 0.2) * clip["fps"]), int((swap["at"] + 0.2) * clip["fps"])
    images = dict(synth.render(clip, [before, after]))
    seen = {f: alike(want, crop(images[f], synth.project(np.array(clip["camera"][f]), box))) for f in (before, after)}
    assert seen[before] > 0.9 and seen[after] < 0.6
    ids = next(p["identities"] for p in clip["people"] if p["place"] == swap["place"])
    assert len(ids) == 2 and ids[0]["id"] != ids[1]["id"] and ids[0]["to"] == swap["at"]


def test_no_fragment_spans_a_swap_or_reaches_into_a_gap(clip):
    people = {p["place"]: p for p in clip["people"]}
    for fragment in clip["fragments"]:
        person = people[fragment["place"]]
        times = [f / clip["fps"] for f in fragment["frames"]]
        owners = {next(i["id"] for i in person["identities"] if i["from"] <= t < i["to"]) for t in times}
        assert owners == {fragment["identity"]}
        assert not any(a <= t < b for t in times for a, b in person["gaps"])
    swap = next(e for e in clip["events"] if e["kind"] == "swap")
    both = {f["identity"] for f in clip["fragments"] if f["place"] == swap["place"]}
    assert len(both) == 2  # the place has fragments of both people: the pair that must not be joined exists


def test_whatever_covers_a_place_is_in_the_truth_and_nothing_else_does(clip, still):
    crossing = next(e for e in clip["events"] if e["kind"] == "crossing")
    person = next(p for p in clip["people"] if p["place"] == crossing["place"])
    assert person["hidden"] and crossing["from"] <= person["hidden"][0][0] and person["hidden"][-1][1] <= crossing["to"] + 1 / clip["fps"]
    for other in clip["people"]:  # every place: like the still when the truth says it is free, unlike it in the middle of a cover
        want = crop(still, other["scene_box"])
        swapped = next((e["at"] for e in clip["events"] if e["kind"] == "swap" and e["place"] == other["place"]), float("inf"))
        free = [f for f in whole(clip, other["scene_box"], 45) if f / clip["fps"] < swapped and not any(a <= f / clip["fps"] < b for a, b in other["hidden"])]
        covered = [int((a + b) / 2 * clip["fps"]) for a, b in other["hidden"] if b - a > 0.5]
        images = dict(synth.render(clip, sorted(set(free + covered))))
        look = {f: alike(want, crop(images[f], synth.project(np.array(clip["camera"][f]), other["scene_box"]))) for f in images}
        assert all(look[f] > 0.9 for f in free), (other["place"], {f: round(look[f], 2) for f in free})
        assert all(look[f] < 0.6 for f in covered if synth.inside(synth.project(np.array(clip["camera"][f]), other["scene_box"])) == 1.0)
    for fragment in clip["fragments"]:  # and a covered place is never detected
        hidden = next(p["hidden"] for p in clip["people"] if p["place"] == fragment["place"])
        assert not any(a <= f / clip["fps"] < b for f in fragment["frames"] for a, b in hidden)


def test_a_people_clip_has_no_text_and_a_text_clip_no_people(clip, text_clip):
    assert not clip["texts"] and clip["people"] and not text_clip["people"] and not text_clip["fragments"] and len(text_clip["texts"]) == 5


def test_screen_text_stays_put_and_scene_text_moves_with_the_camera(text_clip):
    clip = text_clip
    texts = {t["id"]: t for t in clip["texts"]}
    a, b = 0, 240
    assert synth.text_box(clip, texts["screen-fixed"], a) == synth.text_box(clip, texts["screen-fixed"], b)
    sign = [synth.text_box(clip, texts["scene-sign"], f) for f in (a, b)]
    shift = np.array(clip["camera"][b])[:, 2] - np.array(clip["camera"][a])[:, 2]
    assert np.allclose([sign[1][0] - sign[0][0], sign[1][1] - sign[0][1]], shift, atol=1e-6) and np.hypot(*shift) > 30
    assert len({v for v, _, _ in texts["screen-speed"]["values"]}) > 3  # the value really changes
    spans = texts["screen-speed"]["values"]
    assert spans[0][1] == 0.0 and all(x[2] == y[1] for x, y in zip(spans, spans[1:])) and spans[-1][2] == TEXT.seconds


def test_the_rendered_text_is_where_the_truth_says_with_the_value_it_says(text_clip):
    clip = text_clip
    checked = 0
    for f, image in synth.render(clip, [30, 150, 290, 430, 560]):
        for text in clip["texts"]:
            value = synth.text_state(text, f / clip["fps"])[0]
            box = synth.text_box(clip, text, f)
            if synth.inside((box[0] - 4, box[1] - 4, box[2] + 8, box[3] + 8)) < 1.0:
                continue
            patch = cv2.cvtColor(synth.text_patch(value, text["height"], text["dark"]), cv2.COLOR_BGR2GRAY)
            assert found(image, patch, box) > 0.8, (text["id"], f)  # warping blurs sharp strokes by a fraction of a pixel
            other = next((v for v, _, _ in text["values"] if v != value), None)
            if other:  # the line shows this value and not another one of its values
                wrong = cv2.cvtColor(synth.text_patch(other, text["height"], text["dark"]), cv2.COLOR_BGR2GRAY)
                if wrong.shape == patch.shape:
                    assert found(image, wrong, box) < found(image, patch, box) - 0.2, (text["id"], f)
            checked += 1
    assert checked >= 15


def test_text_lines_never_cover_each_other(text_clip):
    clip = text_clip
    for f in range(0, clip["frames"], 15):
        boxes = [b for b in (synth.text_box(clip, text, f) for text in clip["texts"]) if b]
        assert all(synth.overlap(a, b) == 0 for i, a in enumerate(boxes) for b in boxes[i + 1 :]), f


def test_fragments_are_tracks_of_the_contract(clip):
    from privframe.core.contracts import Track

    made = [Track.model_validate(row) for row in synth.tracks(clip, PAN.seed)]
    assert len(made) == len(clip["fragments"]) and all(t.kind == "person" and len(t.points) >= 3 for t in made)
