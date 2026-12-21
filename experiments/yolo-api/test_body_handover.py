"""Counterexamples for the offline experiment. No server, embeddings or service changes."""
from copy import deepcopy

import pytest

from body_handover import reassign
from privframe.core.contracts import Track, TrackPoint


def make_track(tid, kind, frames, xywh, *, segment="S1"):
    return Track(id=tid, kind=kind, segment=segment, points=[
        TrackPoint(f=f, t=f / 10, box=xywh, score=.95) for f in frames])


def setup(overlap=3):
    face = make_track("f", "face", range(20), (35, 10, 12, 12))
    first = make_track("b1", "person", range(11), (0, 0, 80, 100))
    second = make_track("b2", "person", range(11 - overlap, 20), (4, 0, 80, 100))
    groups = [dict(id="A", face_tracks=["f"], body_tracks=["b1"]),
              dict(id="B", face_tracks=[], body_tracks=["b2"])]
    return [face, first, second], groups


def test_unique_face_supports_handover_without_modifying_prior_assignment():
    tracks, groups = setup()
    original = deepcopy(groups)
    new, proposals = reassign(tracks, groups)
    assert new == [dict(id="A", face_tracks=["f"], body_tracks=["b1", "b2"])]
    assert groups == original
    assert proposals[0]["evidence"][0]["joint_frames"] == [8, 9, 10]


@pytest.mark.parametrize("mode", ["different_scene", "long", "competitor", "owned", "interpolated", "missing_face",
                                  "tied_boxes", "unassigned_context", "weak_iou", "contained"])
def test_ambiguous_or_unsupported_handover_is_left_alone(mode):
    tracks, groups = setup(9 if mode == "long" else 3)
    face, first, second = tracks
    if mode == "different_scene":
        second.segment = "S2"
    elif mode == "competitor":
        # Even a rival appearing only after the actual handover invalidates this orphan-wide claim.
        tracks.append(make_track("rival", "face", [18], (45, 10, 10, 10)))
        groups.append(dict(id="C", face_tracks=["rival"], body_tracks=[]))
    elif mode == "owned":
        groups[1]["face_tracks"] = ["other"]
    elif mode == "interpolated":
        for p in second.points:
            if p.f in (8, 9):
                p.score = 0
    elif mode == "missing_face":
        face.points = [p for p in face.points if p.f >= 9]
    elif mode == "tied_boxes":
        for p in second.points:
            p.box = first.points[0].box
    elif mode == "unassigned_context":
        tracks.append(make_track("b3", "person", [11, 12, 13], (1, 0, 80, 100)))
    elif mode == "weak_iou":
        for p in second.points:
            p.box = (30, 0, 80, 100)
    elif mode == "contained":
        second.points = [p for p in second.points if p.f <= first.points[-1].f]
    assert reassign(tracks, groups) == (groups, [])


def test_existing_multi_body_group_is_kept_together():
    tracks, groups = setup()
    tracks.append(make_track("b3", "person", range(18, 20), (4, 0, 80, 100)))
    groups[1]["body_tracks"].append("b3")
    assert reassign(tracks, groups) == (groups, [])
