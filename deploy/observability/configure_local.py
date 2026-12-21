"""Provision the second Langfuse project and write team-only settings. Run after bootstrap and compose up."""

import argparse
import json
import os
import secrets
import subprocess
import time

import httpx
from pathlib import Path

from bootstrap import ROOT


def private_file(path: Path, text: str):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        file.write(text)


def wait_for_project(values, seconds=90):
    headers = {
        "Authorization": "Bearer " + values["LANGFUSE_INIT_PROJECT_SECRET_KEY"],
        "langfuse-project-id": values["LANGFUSE_INIT_PROJECT_ID"],
    }
    deadline = time.monotonic() + seconds
    with httpx.Client(timeout=2, trust_env=False) as client:
        while time.monotonic() < deadline:
            try:
                if client.get(
                    "http://localhost:3047/api/public/v2/observations", headers=headers, params={"limit": 1}
                ).is_success:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(1)
    raise SystemExit("Langfuse project initialization timed out; check the local web and worker logs.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", choices=["both", "phoenix", "langfuse"], default="both")
    platform = parser.parse_args().platform
    config = ROOT / ("observer.json" if platform == "both" else f"observer-{platform}.json")
    if platform == "phoenix":
        px = dict(line.split("=", 1) for line in (ROOT / "phoenix.env").read_text().splitlines())
        if not config.exists():
            private_file(
                config,
                json.dumps(
                    {
                        "team_token": secrets.token_urlsafe(32),
                        "targets": {
                            "phoenix": {
                                "url": "http://127.0.0.1:6047",
                                "key": px["PHOENIX_ADMIN_SECRET"],
                                "basic_project": "privframe-basic",
                                "detail_project": "privframe-detail",
                            }
                        },
                    },
                    indent=2,
                ),
            )
        print(config)
        return
    env = ROOT / ".env"
    settings = dict(line.split("=", 1) for line in env.read_text().splitlines() if line)
    detail_env = ROOT / "detail.env"
    if not detail_env.exists():
        detail = dict(
            settings,
            LANGFUSE_INIT_PROJECT_ID="privframe-detail",
            LANGFUSE_INIT_PROJECT_NAME="PrivFrame detail",
            LANGFUSE_INIT_PROJECT_PUBLIC_KEY="pk-lf-" + secrets.token_hex(18),
            LANGFUSE_INIT_PROJECT_SECRET_KEY="sk-lf-" + secrets.token_hex(24),
        )
        private_file(detail_env, "".join(f"{k}={v}\n" for k, v in detail.items()))
    detail = dict(line.split("=", 1) for line in detail_env.read_text().splitlines() if line)
    wait_for_project(settings)
    subprocess.run(
        [
            "docker",
            "compose",
            "--env-file",
            str(detail_env),
            "--profile",
            "langfuse",
            "up",
            "-d",
            "langfuse-web",
        ],
        cwd=ROOT,
        check=True,
    )
    wait_for_project(detail)
    px = dict(line.split("=", 1) for line in (ROOT / "phoenix.env").read_text().splitlines())
    if not config.exists():
        targets = {
            "langfuse": dict(
                url="http://localhost:3047",
                basic_project=settings["LANGFUSE_INIT_PROJECT_ID"],
                detail_project=detail["LANGFUSE_INIT_PROJECT_ID"],
                key=settings["LANGFUSE_INIT_PROJECT_SECRET_KEY"],
                detail_key=detail["LANGFUSE_INIT_PROJECT_SECRET_KEY"],
            )
        }
        if platform == "both":
            targets["phoenix"] = dict(
                key=px["PHOENIX_ADMIN_SECRET"],
                url="http://127.0.0.1:6047",
                basic_project="privframe-basic",
                detail_project="privframe-detail",
            )
        private_file(
            config, json.dumps({"team_token": secrets.token_urlsafe(32), "targets": targets}, indent=2)
        )
    print(config)


if __name__ == "__main__":
    main()
