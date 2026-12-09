"""Design 39 §4: design 38's six conditions recomputed with today's code must equal 38's run-metrics.jsonl (free).
The same check `p6_metrics.py --check38` makes, without the new conditions, so it can run before they end.

Usage (repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/analyst-m3/scripts/p6_check38.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.argv = sys.argv[:1]
sys.path.insert(0, str(HERE))
import p6_common as pc  # noqa: E402
import p6_metrics as pm  # noqa: E402


def main() -> int:
    rows = pm.compute_rows(pc.ARMS_38)
    bad = pm.check38(rows)
    out = pc.R39 / "setup" / "check38.json"
    out.write_text(json.dumps({"runs": len(rows), "different": bad}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"38 여섯 조건 {len(rows)}회 재계산: 다른 실행 {len(bad)} → {out}")
    for b in bad[:20]:
        print("   ", b)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
