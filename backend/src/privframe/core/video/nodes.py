"""Graph entry points for video stages. Execution order is defined in workflow.graph."""
from privframe.core.video.analysis.person.nodes import (
    ALL_AT_MOST,
    SIX,
    describe_more,
    describe_more_persons,
    describe_persons,
    group_identities,
)
from privframe.core.video.analysis.scene.nodes import describe_segments
from privframe.core.video.analysis.text_plate.nodes import check_candidates, ocr
from privframe.core.video.observations.nodes import assemble, await_identity, route_identity
from privframe.core.video.output.nodes import MAX_REPAIRS, RENDER_STEPS, render_original, verify_output
from privframe.core.video.preprocess.nodes import ingest, ingest_probe, proxy_step
from privframe.core.video.tracking.nodes import detect_track

__all__ = [
    "ALL_AT_MOST",
    "MAX_REPAIRS",
    "RENDER_STEPS",
    "SIX",
    "assemble",
    "await_identity",
    "check_candidates",
    "describe_more",
    "describe_more_persons",
    "describe_persons",
    "describe_segments",
    "detect_track",
    "group_identities",
    "ingest",
    "ingest_probe",
    "ocr",
    "proxy_step",
    "render_original",
    "route_identity",
    "verify_output",
]
