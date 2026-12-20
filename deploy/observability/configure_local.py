"""Provision the second Langfuse project and write team-only settings. Run after bootstrap and compose up."""

import json
import os
import secrets
import subprocess
from pathlib import Path

from bootstrap import ROOT


def private_file(path: Path, text: str):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        file.write(text)


def main():
    config = ROOT / "observer.json"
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
    px = dict(line.split("=", 1) for line in (ROOT / "phoenix.env").read_text().splitlines())
    if not config.exists():
        private_file(
            config,
            json.dumps(
                dict(
                    team_token=secrets.token_urlsafe(32),
                    targets=dict(
                        phoenix=dict(
                            key=px["PHOENIX_ADMIN_SECRET"],
                            url="http://127.0.0.1:6047",
                            basic_project="privframe-basic",
                            detail_project="privframe-detail",
                        ),
                        langfuse=dict(
                            url="http://localhost:3047",
                            basic_project=settings["LANGFUSE_INIT_PROJECT_ID"],
                            detail_project=detail["LANGFUSE_INIT_PROJECT_ID"],
                            key=settings["LANGFUSE_INIT_PROJECT_SECRET_KEY"],
                            public_key=settings["LANGFUSE_INIT_PROJECT_PUBLIC_KEY"],
                            detail_key=detail["LANGFUSE_INIT_PROJECT_SECRET_KEY"],
                            detail_public_key=detail["LANGFUSE_INIT_PROJECT_PUBLIC_KEY"],
                        ),
                    ),
                ),
                indent=2,
            ),
        )
    print(config)


if __name__ == "__main__":
    main()
