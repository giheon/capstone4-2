from collections import Counter

import cv2
import numpy as np
import pytest

from privframe.core.contracts import PersonGroup, VideoUnderstanding
from privframe.core.video import geometry
from privframe.core.video.observations import inspection
from privframe.core.video.tracking import part_context
from privframe.core.video.analysis.text_plate import ocr as text
from privframe.core.video.tracking.local_tracking import MotionTracker, finish
from privframe.core.video.tracking.detection import Sample
from tests.video.test_core_perception import asset


@pytest.mark.parametrize("scale,reverse", [(1.0, False), (2.0, True)])
def test_overlapping_people_keep_both_observations_without_reviving_a_lone_duplicate(scale, reverse):
    boxes = [tuple(v * scale for v in (x, 10.0, 60.0, 90.0)) for x in (20.0, 29.0)]
    for count in (1, 2):
        legacy, current = MotionTracker("person"), MotionTracker("person", preserve_overlap=True)
        for f in range(5):
            detections = [(boxes[0], 0.90)]
            if count == 2 or f == 3:
                detections.append((boxes[1], 0.41 if f == 3 else 0.88))
            for tracker in (legacy, current):
                tracker.feed(f, f / 12, list(reversed(detections)) if reverse else detections)
        assert len(current.result()) == count
        assert sorted([p.box for p in chain] for chain in current.result()) == sorted(
            [[b] * 5 for b in boxes[:count]]
        )
        assert sum(len(c) for c in legacy.result()) == count * 5 - (count == 2)


def samples(kind, positions, times):
    dims = (15.0, 18.0) if kind == "face" else (60.0, 110.0)
    return [
        Sample(2 * i, times[2 * i], (x, 7.0 if kind == "face" else 0.0, *dims), 0.93)
        for i, x in enumerate(positions)
        if x is not None
    ]


def test_split_preserves_each_direct_observation_and_stops_redaction_and_inspection_at_the_boundary():
    # An unknown point between incompatible owners remains a separate piece. Asymmetric PTS, unlabelled original frames.
    times = [i / 26 + (i % 2) * 0.006 for i in range(18)]
    face = samples("face", [22.0, 22.0, 22.0, None, 70.0, None, 142.0, 142.0, 142.0], times)
    bodies = [samples("person", [x] * 9, times) for x in (0.0, 120.0)]
    assert part_context.shot_cuts([face], bodies) == {("face", 0): [3, 4]}

    class Saved:
        def __init__(self, chains):
            self.chains = chains

        def result(self):
            return self.chains

    tracks = finish(
        {("S1", "face"): Saved([face]), ("S1", "person"): Saved(bodies)},
        {"S1": list(range(0, 18, 2))},
        times,
        asset(width=240, height=160),
        part_context=True,
    )
    pieces = [t for t in tracks if t.kind == "face"]
    assert [t.frame_limits for t in pieces] == [(0, 4), (8, 8), (12, 17)]
    assert Counter(p.f for tr in pieces for p in tr.points if p.score) == Counter(p.f for p in face)
    timeline = geometry.Timeline.build(times, 0.8, 0.1)
    first = pieces[0]
    u = VideoUnderstanding(
        tracks=pieces,
        persons=[PersonGroup(id="P", face_tracks=[first.id])],
        provenance={"perception.tracker": "local-motion-v3"},
    )
    assert max(geometry.cover(u, "P", "face", timeline)) == 4
    assert inspection._union(u, "P", 5) is None


def test_fragmented_partner_without_simultaneity_and_an_ambiguous_overlap_do_not_prove_a_switch():
    times = [f / 24 for f in range(20)]
    face = samples("face", [22.0] * 9, times)
    prior = samples("person", [0.0, 0.0, 0.0, 0.0, None, None, None, None, None], times)
    later = samples("person", [None, None, None, None, None, 0.0, 0.0, 0.0, 0.0], times)
    assert not part_context.shot_cuts([face], [prior, later])
    assert (
        list(
            part_context.direct_pairs(
                [("face", (20, 7, 15, 18))],
                [("left", (0, 0, 60, 110)), ("right", (2, 0, 60, 110))],
                margin=part_context.PART_MARGIN,
            )
        )
        == []
    )


def test_sustained_face_change_can_split_a_switching_body_after_the_faces_are_checked():
    times = [f / 24 for f in range(20)]
    faces = [samples("face", [x] * 8, times) for x in (22.0, 142.0)]
    body = samples("person", [0.0] * 4 + [120.0] * 4, times)
    assert part_context.shot_cuts(faces, [body]) == {("person", 0): [4]}


def test_ocr_keeps_sparse_mandatory_reads_and_sees_a_short_lived_word_when_the_global_scene_is_still():
    times = [f / 12 for f in range(37)]
    order, mandatory = text._ocr_plan(times, list(range(37)), 0.5, 1.0)
    assert mandatory == {0, 12, 24, 36} and order == [0, 6, 12, 18, 24, 30, 36]
    image = np.full((240, 400, 3), 22, np.uint8)
    sign = image.copy()
    cv2.putText(sign, "EXIT", (170, 160), cv2.FONT_HERSHEY_SIMPLEX, 0.75, (240, 240, 240), 2)
    assert text._local_change(text._edge_map(image), text._edge_map(sign))
    assert not text._local_change(text._edge_map(image), text._edge_map(image + 6))
