"""Video perception (design §7, FR-03): deterministic tools that turn a video into segments, tracks of faces,
people, licence plates and text, person groups, and text attached to people.

    segments = find_segments(asset, times, profile)
    tracks = detect_and_track(asset, times, segments, profile)
    text_tracks, texts = recognize_text(asset, times, segments, profile)
    persons, ambiguities = group_identities(asset, tracks, profile)
    attach_text(tracks + text_tracks, persons, texts)

Around redaction: `face_finder` (every face of a frame, at a low threshold) and `output_checker` (is
anything that was redacted still identifiable in the rendered output, inside the mosaics or anywhere else?).

Every function reads its model from the profile's perception.* parts and raises PerceptionError for a part
this backend cannot run. The default YOLO profile sends sampled proxy frames for detection and tracks locally.
"""
from privframe.core.video.tracking.common import PerceptionCancelled, PerceptionError, Progress
from privframe.core.video.analysis.person.identity import (
    MERGE_SIMILARITY,
    SPLIT_SIMILARITY,
    apply_identity_answer,
    group_identities,
)
from privframe.core.video.preprocess.segments import find_segments
from privframe.core.video.analysis.text_plate.ocr import OCR_INTERVAL_S, attach_text, read_text, recognize_text
from privframe.core.video.tracking.detection import detect_and_track
from privframe.core.video.output.redetection import (
    IDENTIFIABLE_SIMILARITY,
    Leak,
    OutputChecker,
    face_finder,
    output_checker,
    redetector,
)

__all__ = [
    "IDENTIFIABLE_SIMILARITY",
    "MERGE_SIMILARITY",
    "Leak",
    "OutputChecker",
    "OCR_INTERVAL_S",
    "SPLIT_SIMILARITY",
    "PerceptionCancelled",
    "PerceptionError",
    "Progress",
    "apply_identity_answer",
    "attach_text",
    "detect_and_track",
    "face_finder",
    "find_segments",
    "group_identities",
    "read_text",
    "recognize_text",
    "output_checker",
    "redetector",
]
