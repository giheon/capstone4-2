"""Design 42 stage 2: a finished run continued from its review, so a person can change a decision in the service
screen and the report shows first recommendation → user change → audit → final.

    uv run --no-sync python experiments/review-guide/scripts/user_change.py <case id>

The new case copies the run up to the review (the review guide's text included: nothing before the review runs
again, so this calls no model) and waits there for the user. Start the service on the same data folder and open
the printed case to change a decision; the audit, render, check and report that follow are local.
Run it while no other process runs cases of the data folder (a run manager that starts pauses their running cases).
"""

from __future__ import annotations

import argparse
import sys

from privframe.core.infra.settings import CoreSettings
from privframe.service.runner import RunManager

PROFILE = "service-yolo-plate-fusion-v10"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("case", help="the finished run to continue from its review")
    parser.add_argument("--profile", default=PROFILE)
    args = parser.parse_args(argv)
    manager = RunManager(CoreSettings(), recover=False)
    try:
        base = manager.get(args.case)
        title = f"{base.detail.get('title') or base.id} · 검토에서 사용자 변경 (설계 42 2단계)"
        case = manager.fork(base, "await_review", profile_id=args.profile, title=title, kind="eval", notes={"forkOf": base.id, "purpose": "design-42 user change"})
        manager.begin(case)
        status = manager.wait(case, timeout=300)
        print(f"{case.id}: {status}" + (" — 서비스 화면에서 열어 결정을 바꾸세요." if status == "AWAITING_REVIEW" else ""))
        return 0 if status == "AWAITING_REVIEW" else 1
    finally:
        manager.close()


if __name__ == "__main__":
    sys.exit(main())
