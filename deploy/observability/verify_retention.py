"""Expire only two detail copies created by this probe in a fresh ledger."""

import json
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

import httpx

from privframe.core.infra.settings import CoreSettings
from privframe.observability import export
from privframe.observability.hub import Hub
from privframe.observability.policy import Recording, Settings
from privframe.observability.trace import stable


def main():
    config = Settings.model_validate_json(Path("data/observability/deployment/observer.json").read_bytes())
    assert set(config.targets) == {"phoenix", "langfuse"} and all(
        urlparse(t.url).hostname in ("127.0.0.1", "localhost") for t in config.targets.values()
    )
    run = uuid.uuid4().hex
    now = time.time_ns()
    ledger = Path("data/observability/verification/retention/observability")
    with httpx.Client(timeout=10, trust_env=False) as client:
        h = Hub(CoreSettings(langsmith_api_key=None), ledger, config=config)
        try:
            h.submit(
                run,
                run,
                Recording(level="detail", destinations=list(config.targets)),
                {"caseId": run},
                now,
                now,
                [],
                "COMPLETED",
            )
            ids = {k: stable(run, k) for k in ("basic", "detail")}

            def present(tier):
                return {d: export.has_root(client, d, t, tier, ids[tier]) for d, t in config.targets.items()}

            for _ in range(60):
                if all(present("basic").values()) and all(present("detail").values()):
                    break
                time.sleep(1)
            before = present("detail")
            assert all(before.values())
            with h.db() as db:
                db.execute(
                    "UPDATE traces SET expires=? WHERE segment=? AND tier='detail'", (time.time() - 1, run)
                )
            h.wake.set()
            for _ in range(180):
                if not any(present("detail").values()):
                    break
                time.sleep(2)
            result = {
                "detailBefore": before,
                "detailAfter": present("detail"),
                "canonicalAfter": present("basic"),
                "createdTraceIds": ids,
            }
            print(json.dumps(result), flush=True)
            assert not any(result["detailAfter"].values()) and all(result["canonicalAfter"].values())
            Path("docs/history/design/47-records/retention-check.json").write_text(
                json.dumps(result, indent=2) + "\n"
            )
        finally:
            h.close()


if __name__ == "__main__":
    main()
