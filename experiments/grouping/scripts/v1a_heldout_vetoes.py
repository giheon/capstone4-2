"""stage1 README §20.6 diagnosis (after the held-out was opened, no verdict depends on it): the pre-merges V1a stopped
on MOT17 held-out, as same person (lost) or different people (prevented).

    uv run --project backend python -I experiments/grouping/scripts/v1a_heldout_vetoes.py
"""

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import mixing  # noqa: E402
import mixing_fix  # noqa: E402
from face_canvas import chosen  # noqa: E402
from face_canvas_effect import grouped  # noqa: E402
from privframe.core.video.analysis.person import identity  # noqa: E402

for name in ("MOT17-04", "MOT17-09", "MOT17-11"):
    source = mixing.load(name)
    faces = [t for t in source.tracks if t.kind == "face"]
    features = identity.embed_faces(source.asset, faces, chosen(mixing.FIT))
    try:
        mixing_fix.use("anchor", False)
        mixing_fix.VETOED.clear()
        grouped(source.asset, source.tracks, chosen(mixing.FIT), features, source.truth)
        rows = [mixing_fix.vetoed(a, b, low, source.truth) for a, b, low in mixing_fix.VETOED]
    finally:
        mixing_fix.use(None, None)
        features.clear()
    print(name, dict(Counter(r["kind"] for r in rows)), [(r["kind"], r["lowest_similarity"], r["who"]) for r in rows])
