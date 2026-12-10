"""Design 42 stage 2: the review guide written again for finished runs, after its instructions or checks changed.

    uv run --no-sync python experiments/review-guide/scripts/regenerate.py <case id> [<case id> ...]

Each new case copies its run up to the review guide (the analysis, the plan and the answers are reused, so only
the guide's model calls are paid) and stops at the review, waiting for the user. The guide's cache keys include
the instructions, so changed instructions write every card again. Open the printed cases in the service on the
same data folder to read the guide and finish the review.
Run it while no other process runs cases of the data folder (a run manager that starts pauses their running cases).
"""

from __future__ import annotations

import argparse
import json
import sys

from privframe.core.infra.settings import CoreSettings
from privframe.service.runner import RunManager

PROFILE = "service-yolo-plate-fusion-v10"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("cases", nargs="+", help="finished runs to write the guide for again")
    parser.add_argument("--profile", default=PROFILE)
    parser.add_argument("--timeout", type=float, default=600)
    args = parser.parse_args(argv)
    manager = RunManager(CoreSettings(), recover=False)
    made = []
    try:
        for case_id in args.cases:
            base = manager.get(case_id)
            title = f"{base.detail.get('title') or base.id} · 검토 안내 다시 쓰기 (설계 42 2단계)"
            case = manager.fork(base, "review_guide", profile_id=args.profile, title=title, kind="eval", notes={"forkOf": base.id, "purpose": "design-42 guide rewrite"})
            manager.begin(case)
            made.append((base, case))
        failed = 0
        for base, case in made:
            status = manager.wait(case, timeout=args.timeout)
            guide = (manager.state(case).get("plan") or {}).get("guide") or {}
            counts = guide.get("counts") or {}
            print(json.dumps({"base": base.id, "case": case.id, "status": status, "counts": counts}, ensure_ascii=False))
            failed += status != "AWAITING_REVIEW"
        return 1 if failed else 0
    finally:
        manager.close()


if __name__ == "__main__":
    sys.exit(main())
