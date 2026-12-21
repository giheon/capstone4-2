"""Person consolidation (core/video/analysis/person/consolidation.py, plan experiments/grouping/plan.md §4, §6).

Scenes are drawn: a textured still (the analysis frame, half the original's size) with a textured object at one
place. Frames are 10 per second.
"""

import random

import cv2
import numpy as np
import pytest

from privframe.core.contracts import IdentityAmbiguity, PersonGroup, Track, TrackPoint, VideoUnderstanding
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
from privframe.core.video.analysis.person import consolidation as con
from privframe.core.video.analysis.person import identity
from privframe.core.video.geometry import Timeline, cover, cover_tracks
from tests.conftest import PIPELINE
from tests.video.test_core_perception import asset

FPS = 10
SCALE = 0.5  # analysis pixels per original pixel (asset() default)
PLACE = (200.0, 120.0, 80.0, 100.0)  # original pixels; (100, 60, 40, 50) in the analysis frame


def textured(seed: int, size=(250, 500)) -> np.ndarray:
    rng = np.random.default_rng(seed)
    image = cv2.GaussianBlur(rng.integers(0, 255, size, dtype=np.uint8), (0, 0), 1.5)
    side = max(4, min(size) // 6)
    for _ in range(40):
        x, y = int(rng.integers(0, size[1] - side)), int(rng.integers(0, size[0] - side))
        cv2.rectangle(image, (x, y), (x + int(rng.integers(2, side)), y + int(rng.integers(2, side))), int(rng.integers(0, 255)), -1)
    return image


def scene(changed_from: int | None = None):
    """Frames reader: the object stays at PLACE all the time, or something else is there from `changed_from` on."""
    background, thing, other = textured(0), textured(1, (50, 40)), textured(2, (50, 40))

    def frames(indices):
        out = {}
        for f in indices:
            image = background.copy()
            image[60:110, 100:140] = other if changed_from is not None and f >= changed_from else thing
            out[f] = image
        return out

    return frames


def track(tid: str, kind: str, frames, box=PLACE, **extra) -> Track:
    """`box` is fixed or a function of the frame."""
    return Track(id=tid, kind=kind, segment="S1", points=[TrackPoint(f=f, t=f / FPS, box=box(f) if callable(box) else box, score=0.9) for f in frames], **extra)


def join(members, tracks, frames, **rules):
    return con.join_groups(members, tracks, times=[f / FPS for f in range(100)], scale=SCALE, frames=frames,
                           apart=rules.get("apart", set()), similarity=rules.get("similarity", {}))


# ---------- evidence ② ----------


def test_a_face_missed_while_it_stayed_in_place_is_joined():
    tracks = [track("F1", "face", range(0, 10)), track("F2", "face", range(25, 35))]
    merged, parts, links = join([(["F1"], []), (["F2"], [])], tracks, scene())
    assert merged == [(["F1", "F2"], [])] and parts == [[0, 1]]
    (link,) = links
    assert link.result == "joined" and link.detail["least"] > 0.9 and link.gap_s == pytest.approx(1.6)


def test_a_place_that_shows_something_else_in_the_gap_is_not_joined():
    tracks = [track("F1", "face", range(0, 10)), track("F2", "face", range(25, 35))]
    merged, parts, links = join([(["F1"], []), (["F2"], [])], tracks, scene(changed_from=15))
    assert len(merged) == 2 and [link.result for link in links] == ["changed"]


def test_a_place_another_fragment_holds_during_the_gap_is_not_joined():
    tracks = [track("F1", "face", range(0, 10)), track("F3", "face", range(12, 20)), track("F2", "face", range(25, 35))]
    merged, _, links = join([(["F1"], []), (["F3"], []), (["F2"], [])], tracks, scene())
    assert len(merged) == 3 and [link.result for link in links] == ["taken"] and links[0].detail["taken_by"] == "F3"


def test_a_place_covered_by_another_tracked_thing_is_unverifiable():
    tracks = [track("F1", "face", range(0, 10)), track("B9", "person", range(12, 20), box=(180.0, 100.0, 120.0, 160.0)), track("F2", "face", range(25, 35))]
    merged, _, links = join([(["F1"], []), ([], ["B9"]), (["F2"], [])], tracks, scene())
    assert len(merged) == 3 and [link.result for link in links] == ["unverifiable:covered"]


def test_a_break_the_tracker_could_bridge_itself_is_left_alone():
    tracks = [track("F1", "face", range(0, 10)), track("F2", "face", range(16, 26))]  # 0.7 s
    merged, parts, links = join([(["F1"], []), (["F2"], [])], tracks, scene())
    assert len(merged) == 2 and links == [] and parts == [[0], [1]]


def test_a_fragment_that_was_walking_when_it_was_lost_is_not_joined():
    """Speed is judged on screen over the last (first) second: here 60 px a second on a 100 px tall box."""
    walking = track("F1", "face", range(0, 10), box=lambda f: (140.0 + 6 * f, 120.0, 80.0, 100.0))
    tracks = [walking, track("F2", "face", range(25, 35))]
    merged, _, links = join([(["F1"], []), (["F2"], [])], tracks, scene())
    assert len(merged) == 2 and [(link.result, link.detail["speed"]) for link in links] == [("moving", 0.6)]


def test_a_thing_at_rest_is_at_rest_while_the_camera_pans():
    """The camera moves 2 analysis pixels a frame (0.4 box heights a second on screen); the thing does not move."""
    canvas, thing = textured(3, (250, 700)), textured(1, (50, 40))
    canvas[60:110, 300:340] = thing

    def panning(indices):
        return {f: canvas[:, 2 * f : 2 * f + 500].copy() for f in indices}

    on_screen = lambda f: (2.0 * (300 - 2 * f), 120.0, 80.0, 100.0)  # noqa: E731  (original pixels)
    tracks = [track("F1", "face", range(0, 10), box=on_screen), track("F2", "face", range(25, 35), box=on_screen)]
    merged, _, links = join([(["F1"], []), (["F2"], [])], tracks, panning)
    assert len(merged) == 1 and links[0].result == "joined" and links[0].detail["speed"] < 0.05


def test_a_fragment_seen_once_cannot_show_it_was_at_rest():
    tracks = [track("F1", "face", [9]), track("F2", "face", range(25, 35))]
    merged, _, links = join([(["F1"], []), (["F2"], [])], tracks, scene())
    assert len(merged) == 2 and [link.result for link in links] == ["unverifiable:short"]


def test_a_picture_the_camera_cannot_be_registered_on_is_unverifiable():
    flat = lambda indices: {f: np.full((250, 500), 128, np.uint8) for f in indices}  # noqa: E731
    tracks = [track("F1", "face", range(0, 10)), track("F2", "face", range(25, 35))]
    merged, _, links = join([(["F1"], []), (["F2"], [])], tracks, flat)
    assert len(merged) == 2 and [link.result for link in links] == ["unverifiable:camera"]


# ---------- never joined, contested, order ----------


def linked(a: int, b: int, x: str, y: str, gap: float) -> con.Link:
    return con.Link(a, b, "person", (x, y), gap, "linked", {"least": 0.95})


def test_groups_that_something_says_are_two_objects_are_never_joined():
    seen_apart = [track("A", "person", range(0, 10), box=(0.0, 0.0, 50.0, 100.0)), track("A2", "person", range(30, 40)),
                  track("B", "person", range(5, 9), box=(400.0, 0.0, 50.0, 100.0))]
    by_id = {t.id: t for t in seen_apart}
    members = [([], ["A", "B"]), ([], ["A2"])]
    assert con.different(members[0], members[1], by_id, set(), {}) == ""
    assert con.different(([], ["A"]), ([], ["B"]), by_id, set(), {}) == "seen apart"
    assert con.different(([], ["A"]), ([], ["A2"]), by_id, {frozenset(("A", "A2"))}, {}) == "held apart"
    cut = [track("C1", "person", range(0, 10), frame_limits=(0, 9)), track("C2", "person", range(20, 30), frame_limits=(20, 40))]
    assert con.different(([], ["C1"]), ([], ["C2"]), {t.id: t for t in cut}, set(), {}) == "cut on purpose"
    faces = {t.id: t for t in (track("F1", "face", range(0, 5)), track("F2", "face", range(20, 25)))}
    assert con.different((["F1"], []), (["F2"], []), faces, set(), {frozenset(("F1", "F2")): 0.2}) == "faces differ"
    assert con.different((["F1"], []), (["F2"], []), faces, set(), {frozenset(("F1", "F2")): 0.4}) == ""


def test_a_group_linked_to_two_groups_that_cannot_be_one_gives_up_all_its_links():
    tracks = [track("A", "person", range(0, 10)), track("B", "person", range(30, 40), box=(0.0, 0.0, 50.0, 100.0)),
              track("C", "person", range(30, 40), box=(400.0, 0.0, 50.0, 100.0)), track("D", "person", range(60, 70)),
              track("E", "person", range(80, 90))]
    by_id = {t.id: t for t in tracks}
    members = [([], ["A"]), ([], ["B"]), ([], ["C"]), ([], ["D"]), ([], ["E"])]
    links = [linked(0, 1, "A", "B", 2.0), linked(0, 2, "A", "C", 2.0), linked(3, 4, "D", "E", 1.4)]
    merged, parts = con.consolidate(members, links, by_id, apart=set(), similarity={})
    assert [link.result for link in links] == ["contested", "contested", "joined"]
    assert parts == [[0], [1], [2], [3, 4]]


def test_the_result_does_not_depend_on_the_order_of_the_links():
    tracks = [track(f"T{i}", "person", range(20 * i, 20 * i + 8)) for i in range(5)]
    by_id = {t.id: t for t in tracks}
    members = [([], [t.id]) for t in tracks]
    links = [linked(i, i + 1, f"T{i}", f"T{i + 1}", 1.2 + 0.1 * i) for i in range(4)]
    first = con.consolidate(members, [con.Link(**vars(link)) for link in links], by_id, apart=set(), similarity={})
    for seed in range(5):
        shuffled = [con.Link(**vars(link)) for link in links]
        random.Random(seed).shuffle(shuffled)
        assert con.consolidate(members, shuffled, by_id, apart=set(), similarity={}) == first
    assert first[1] == [[0, 1, 2, 3, 4]]


# ---------- in the grouping step ----------


def local_profile(face_embedding: str):
    return resolve(load_catalog(PIPELINE), load_profile(PIPELINE, "service-yolo-local-v3"), {"perception.face_embedding": face_embedding})


@pytest.fixture
def ten_fps(monkeypatch):
    monkeypatch.setattr(identity.video, "load_times", lambda _asset: [f / FPS for f in range(100)])


GAP_TRACKS = [track("F1", "face", range(0, 10)), track("F2", "face", range(22, 32))]  # 1.3 s: inside the renderer's bridge


def test_the_candidate_joins_and_the_default_does_not(ten_fps):
    no_features = lambda _asset, faces: {}  # noqa: E731  (faces too small to describe: nothing joins them)
    before, _ = identity.group_identities(asset(), GAP_TRACKS, local_profile("sface"), embed=no_features, frames=scene())
    record: list[dict] = []
    after, _ = identity.group_identities(asset(), GAP_TRACKS, local_profile(identity.CONSOLIDATED), embed=no_features, frames=scene(), record=record)
    assert sorted(p.face_tracks for p in before) == [["F1"], ["F2"]] and all(not p.parts for p in before)
    assert [(p.face_tracks, p.parts) for p in after] == [(["F1", "F2"], [["F1"], ["F2"]])]
    assert [(r["tracks"], r["result"], r["same_group_after"]) for r in record] == [(["F1", "F2"], "joined", True)]
    assert "parts" not in before[0].model_dump()


def unit(similarity: float) -> dict[str, np.ndarray]:
    """Two face features whose cosine similarity is `similarity`."""
    return {"F1": np.array([1.0, 0.0]), "F2": np.array([similarity, float(np.sqrt(1 - similarity**2))])}


@pytest.mark.parametrize(("features", "veto", "groups"), [
    (unit(0.1), False, [["F1", "F2"]]),  # today: one body, so one person, whatever the faces say
    (unit(0.1), True, [["F1"], ["F2"]]),  # the faces say clearly two people: conflicting evidence does not merge
    (unit(0.4), True, [["F1", "F2"]]),  # not clearly different: the body decides, as before
    ({}, True, [["F1", "F2"]]),  # no feature, nothing to contradict the body
])
def test_the_anchor_veto_stops_the_body_pre_merge_only_at_clearly_different_faces(features, veto, groups):
    """experiments/grouping/stage1 §19: P5 leaning over P2 put P5's face at the head of P2's body."""
    frames = {"F1": set(range(0, 10)), "F2": set(range(20, 30))}
    anchors = {"F1": {"B1"}, "F2": {"B1"}}
    found, _ = identity.cluster_faces(["F1", "F2"], features, frames, anchors=anchors, veto=veto)
    assert found == groups


def test_the_veto_candidates_set_their_options_and_only_one_consolidates(ten_fps):
    from privframe.core.video.tracking.common import RUNNABLE

    veto = local_profile("sface-canvas-fit-veto-v1").part("perception.face_embedding").candidate
    both = local_profile("sface-canvas-fit-veto-consolidated-v1").part("perception.face_embedding").candidate
    assert veto.options == {"landmark_canvas": "fit", "anchor_veto": True} and not identity.consolidates(veto)
    assert both.options == {"landmark_canvas": "fit", "anchor_veto": True, "consolidate": True} and identity.consolidates(both)
    assert all(RUNNABLE["perception.face_embedding"](c) for c in (veto, both))
    assert identity.consolidates(local_profile(identity.CONSOLIDATED).part("perception.face_embedding").candidate)
    no_features = lambda _asset, faces: {}  # noqa: E731
    apart, _ = identity.group_identities(asset(), GAP_TRACKS, local_profile("sface-canvas-fit-veto-v1"), embed=no_features, frames=scene())
    joined, _ = identity.group_identities(asset(), GAP_TRACKS, local_profile("sface-canvas-fit-veto-consolidated-v1"), embed=no_features, frames=scene())
    assert sorted(p.face_tracks for p in apart) == [["F1"], ["F2"]]
    assert [(p.face_tracks, p.parts) for p in joined] == [(["F1", "F2"], [["F1"], ["F2"]])]


def test_a_question_about_two_groups_that_were_joined_is_not_asked(ten_fps):
    similar = lambda _asset, faces: {t.id: np.array([1.0, 0.0]) if t.id == "F1" else np.array([0.4, 0.9165]) for t in faces}  # noqa: E731
    _, asked = identity.group_identities(asset(), GAP_TRACKS, local_profile("sface"), embed=similar, frames=scene())
    joined, not_asked = identity.group_identities(asset(), GAP_TRACKS, local_profile(identity.CONSOLIDATED), embed=similar, frames=scene())
    assert len(asked) == 1 and asked[0].tracks is None and not_asked == [] and len(joined) == 1


def test_joining_never_changes_what_is_covered(ten_fps):
    """The joined person is covered exactly where its two groups were; the renderer's bridge between them (1.3 s
    < 1.5 s) is not added."""
    persons, _ = identity.group_identities(asset(), GAP_TRACKS, local_profile(identity.CONSOLIDATED), embed=lambda _a, f: {}, frames=scene())
    understanding = VideoUnderstanding(tracks=GAP_TRACKS, persons=persons)
    timeline = Timeline.build([f / FPS for f in range(100)], 10.0, 1 / 12)
    separately = {}
    for part in GAP_TRACKS:
        for frame, boxes in cover_tracks([part], timeline).items():
            separately.setdefault(frame, []).extend(boxes)
    assert cover(understanding, persons[0].id, "face", timeline) == dict(sorted(separately.items()))
    assert cover_tracks(GAP_TRACKS, timeline).keys() > separately.keys()  # pooled, the gap would be bridged


def test_an_answer_same_joins_only_the_parts_the_question_was_about():
    joined = PersonGroup(id="person-1", face_tracks=["F1", "F2"], parts=[["F1"], ["F2"]])
    other = PersonGroup(id="person-2", face_tracks=["F3"])
    assert identity._answer_parts(joined, other, ("F2", "F3")) == [["F1"], ["F2", "F3"]]
    assert identity._answer_parts(joined, other, None) == [["F1"], ["F2"], ["F3"]]
    tracks = [track("F1", "face", range(0, 10)), track("F2", "face", range(22, 32)), track("F3", "face", range(50, 60))]
    understanding = VideoUnderstanding(
        tracks=tracks, persons=[joined, other],
        ambiguities=[IdentityAmbiguity(id="identity-1", a="person-1", b="person-2", similarity=0.4, at_a=2.2, at_b=5.0, tracks=("F2", "F3"))],
    )  # fmt: skip
    result = identity.apply_identity_answer(understanding, "identity-1", "same")
    assert [(p.id, p.face_tracks, p.parts) for p in result.persons] == [("person-1", ["F1", "F2", "F3"], [["F1"], ["F2", "F3"]])]
