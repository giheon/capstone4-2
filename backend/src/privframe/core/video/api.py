"""Video interface: original-video seconds and pixels, observation access and visual inspection.

The video.nodes module is the graph-facing interface; it never imports workflow.
"""
from privframe.core.video.observations.access import _asset as asset_from_state
from privframe.core.video.observations.access import _understanding as understanding_from_state
from privframe.core.video.observations.coverage import DEFAULT_SHAPE as DEFAULT_SHAPE
from privframe.core.video.observations.coverage import SCOPES_BY_KIND as SCOPES_BY_KIND
from privframe.core.video.observations.coverage import coverage_gap as coverage_gap
from privframe.core.video.observations.coverage import required_ranges as required_ranges
from privframe.core.video.observations.coverage import visible_ranges as visible_ranges
from privframe.core.video.geometry import TOLERANCE_S as TOLERANCE_S
from privframe.core.video.geometry import seen as seen
from privframe.core.video.observations.inspection import inspection_frames as inspection_frames
from privframe.core.video.io import load_times as load_times
from privframe.core.video.models import _rapidocr as make_text_reader
from privframe.core.video.observations.understanding import CUE_KIND as CUE_KIND
from privframe.core.video.observations.understanding import body_track_ranges as body_track_ranges
from privframe.core.video.observations.understanding import TEXT_KIND_LABEL as TEXT_KIND_LABEL
from privframe.core.video.observations.understanding import keeps_readings as keeps_readings
from privframe.core.video.observations.understanding import timecode as timecode
from privframe.core.video.observations.understanding import value_stretches as value_stretches
from privframe.core.video.observations.understanding import timeline as timeline
from privframe.core.video.vlm import Vision as Vision
from privframe.core.video.vlm import box_at as box_at

__all__ = [
    "asset_from_state", "understanding_from_state", "seen", "TOLERANCE_S",
    "SCOPES_BY_KIND", "DEFAULT_SHAPE", "visible_ranges", "required_ranges", "coverage_gap",
    "load_times", "Vision", "box_at", "inspection_frames", "timeline", "body_track_ranges", "CUE_KIND", "timecode", "make_text_reader",
    "TEXT_KIND_LABEL", "keeps_readings", "value_stretches",
]
