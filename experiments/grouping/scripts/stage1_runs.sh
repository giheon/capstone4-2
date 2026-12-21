#!/usr/bin/env bash
# Stage 1 evidence ② runs (plan §8.1): every (at-rest limit, floor) setting from one evidence pass per video.
#   bash experiments/grouping/scripts/stage1_runs.sh            # NCC on synthetic, MOT17 calibration, registered
#   bash experiments/grouping/scripts/stage1_runs.sh likeness   # DINOv2-base / DINOv3-base on calibration only
#   bash experiments/grouping/scripts/stage1_runs.sh pad        # README §18: groups from sface-canvas-v1, speed by ends and by line fit
set -euo pipefail
cd "$(dirname "$0")/../../.."
REST=(inf 0.15 0.2 0.25 0.3 0.35 0.4 0.5)
NCC=(0.0 0.3 0.4 0.5 0.6 0.7 0.8 0.9)
DEEP=(0.0 0.5 0.6 0.7 0.8 0.85 0.9 0.95)
quiet() { grep -v -e "^objc" -e "WARN" || true; }
if [[ "${1:-}" == "pad" ]]; then
  for s in synthetic public registered; do
    uv run python experiments/grouping/scripts/stay.py "$s" --features pad --speed ends line --rest "${REST[@]}" --floor "${NCC[@]}" 2>&1 | quiet
  done
elif [[ "${1:-}" == "likeness" ]]; then
  for s in synthetic public; do
    uv run python experiments/grouping/scripts/stay.py "$s" --likeness dinov2-base --rest "${REST[@]}" --floor "${DEEP[@]}" 2>&1 | quiet
    uv run --with timm python experiments/grouping/scripts/stay.py "$s" --likeness dinov3-base --rest "${REST[@]}" --floor "${DEEP[@]}" 2>&1 | quiet
  done
else
  for s in synthetic public registered; do
    uv run python experiments/grouping/scripts/stay.py "$s" --rest "${REST[@]}" --floor "${NCC[@]}" 2>&1 | quiet
  done
fi
echo ALL-DONE
