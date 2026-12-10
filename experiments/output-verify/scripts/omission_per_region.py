"""설계 41 2단계 진단: 화소 누락에서 C(모자이크 적용)가 놓친 이유를 결정별로 잰다 (제품 코드 변경 없음).

replay_output.py omission과 같은 방식으로 결정 하나의 영역을 프레임 구간에서 빼고 렌더한 뒤, 그 구간의 프레임마다
지금의 판정(프레임의 모든 영역을 합친 마스크 하나로 비교)과 결정별 판정을 나란히 낸다.

    uv run --no-sync --group models python experiments/output-verify/scripts/omission_per_region.py \
        exp_1210134223_f5c8 D-1 883 892 <스크래치 폴더> > experiments/output-verify/41-records/replay/omission_per_region.txt
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import av
import cv2

from privframe.core.infra.settings import CoreSettings
from privframe.core.video.api import asset_from_state
from privframe.core.video.geometry import regions_from_json
from privframe.core.video.output import render as R
from privframe.core.video.output.render import PIX_FMTS, plane_views, region_mask
from privframe.service.runner import RunManager



def _mosaic_applied(original, output, regions, mask, pix_fmt, rotation) -> bool:
    """2단계 당시의 C 화소 판정 그대로 (verify.py, 설계 41 2단계 수정 전): 프레임의 모든 영역을 합친 마스크 하나로 비교."""
    wanted = original.copy()
    R.redact_planes([wanted], regions, pix_fmt, rotation)
    return cv2.norm(wanted, output, cv2.NORM_L2SQR, mask) <= cv2.norm(original, output, cv2.NORM_L2SQR, mask)


CASE, REF, FRAMES = sys.argv[1], sys.argv[2], range(int(sys.argv[3]), int(sys.argv[4]) + 1)
scratch = Path(sys.argv[5])
manager = RunManager(CoreSettings(), max_parallel=1, recover=False)
try:
    case = manager.get(CASE)
    asset = asset_from_state(manager.state(case))
    regions = regions_from_json(json.loads((case.dir / "regions.json").read_text(encoding="utf-8")))
    cut = {f: [r for r in items if not (r.ref == REF and f in FRAMES)] for f, items in regions.items()}
    target = scratch / "omitted.mp4"
    R.render(asset.meta, target, cut, R.encoder_for("x264-crf16", asset.meta))
    with av.open(asset.meta.path) as src, av.open(str(target)) as out:
        a, b = src.streams.video[0], out.streams.video[0]
        pix_fmt = a.codec_context.pix_fmt
        depth = PIX_FMTS.get(pix_fmt, (8, 1, 1))[0]
        for i, (fa, fb) in enumerate(zip(src.decode(a), out.decode(b))):
            if i > FRAMES[-1]:
                break
            if i not in FRAMES:
                continue
            ya, yb = plane_views(fa, depth)[0], plane_views(fb, depth)[0]
            here = regions.get(i) or []
            union = region_mask(here, pix_fmt, asset.meta.rotation, a.width, a.height)
            by_ref = defaultdict(list)
            for r in here:
                by_ref[r.ref].append(r)
            parts = []
            for ref, rs in sorted(by_ref.items()):
                m = region_mask(rs, pix_fmt, asset.meta.rotation, a.width, a.height)
                wanted = ya.copy()
                R.redact_planes([wanted], rs, pix_fmt, asset.meta.rotation)
                to_mosaic = cv2.norm(wanted, yb, cv2.NORM_L2SQR, m)
                to_original = cv2.norm(ya, yb, cv2.NORM_L2SQR, m)
                parts.append(f"{ref} 면적 {int(m.sum()):,} · 모자이크까지 {to_mosaic:.3g} · 원본까지 {to_original:.3g} → {'적용' if to_mosaic <= to_original else '미적용'}")
            print(i, "합친 판정", "적용" if _mosaic_applied(ya, yb, here, union, pix_fmt, asset.meta.rotation) else "미적용", "|", " | ".join(parts), flush=True)
    target.unlink(missing_ok=True)
finally:
    manager.close()
