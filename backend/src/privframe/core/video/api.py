"""Video interface: original-video seconds and pixels, observation access and visual inspection.

The video.nodes module is the graph-facing interface; it never imports workflow.
"""
from privframe.core.video.access import _asset as asset_from_state
from privframe.core.video.access import _understanding as understanding_from_state
from privframe.core.video.coverage import DEFAULT_SHAPE as DEFAULT_SHAPE
from privframe.core.video.coverage import SCOPES_BY_KIND as SCOPES_BY_KIND
from privframe.core.video.coverage import coverage_gap as coverage_gap
from privframe.core.video.coverage import required_ranges as required_ranges
from privframe.core.video.coverage import visible_ranges as visible_ranges
from privframe.core.video.geometry import TOLERANCE_S as TOLERANCE_S
from privframe.core.video.geometry import seen as seen
from privframe.core.video.inspection import inspection_frames as inspection_frames
from privframe.core.video.io import load_times as load_times
from privframe.core.video.perception.models import _rapidocr as make_text_reader
from privframe.core.video.understanding import CUE_KIND as CUE_KIND
from privframe.core.video.understanding import timecode as timecode
from privframe.core.video.understanding import timeline as timeline
from privframe.core.video.vlm import Vision as Vision
from privframe.core.video.vlm import box_at as box_at

__all__ = [
    "asset_from_state", "understanding_from_state", "seen", "TOLERANCE_S",
    "SCOPES_BY_KIND", "DEFAULT_SHAPE", "visible_ranges", "required_ranges", "coverage_gap",
    "load_times", "Vision", "box_at", "inspection_frames", "timeline", "CUE_KIND", "timecode", "make_text_reader",
]
