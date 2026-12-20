"""Generate private local settings and a loopback-only, independently runnable compose project."""

import hashlib
import os
import re
import secrets
from pathlib import Path
from urllib.request import urlopen

import yaml

ROOT = Path(__file__).resolve().parents[2] / "data" / "observability" / "deployment"
RELEASE = "4.101.0"
UPSTREAM = f"https://raw.githubusercontent.com/langfuse/langfuse/v{RELEASE}/docker-compose.yml"


def main():
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    upstream = urlopen(UPSTREAM, timeout=30).read()
    if (
        hashlib.sha256(upstream).hexdigest()
        != "a1abd7f9985171529fc61e473bbf447dfb49f3cc1c49a8573fca0427d86357ee"
    ):
        raise SystemExit("Unexpected upstream compose contents")
    # Replace the public example passwords with required variables from the generated private .env.
    template = upstream.decode("utf8")
    required = (
        "DATABASE_URL",
        "SALT",
        "ENCRYPTION_KEY",
        "NEXTAUTH_SECRET",
        "CLICKHOUSE_PASSWORD",
        "REDIS_AUTH",
        "POSTGRES_PASSWORD",
        "MINIO_ROOT_PASSWORD",
        "LANGFUSE_INIT_USER_PASSWORD",
        "LANGFUSE_INIT_PROJECT_SECRET_KEY",
        "LANGFUSE_S3_EVENT_UPLOAD_SECRET_ACCESS_KEY",
        "LANGFUSE_S3_MEDIA_UPLOAD_SECRET_ACCESS_KEY",
        "LANGFUSE_S3_BATCH_EXPORT_SECRET_ACCESS_KEY",
    )
    for variable in required:
        template = re.sub(
            r"\$\{" + variable + r":-[^}]*}",
            "${" + variable + ":?missing observability env file}",
            template,
        )
    compose = yaml.safe_load(template)
    for name, service in compose["services"].items():
        service["profiles"] = ["langfuse"]
        service.pop("ports", None)
        service["restart"] = "unless-stopped"
    del compose["services"]["langfuse-ai-gateway"]
    compose["services"]["langfuse-web"]["environment"]["AUTH_DISABLE_SIGNUP"] = "true"
    compose["services"]["langfuse-web"]["ports"] = ["127.0.0.1:3047:3000"]
    compose["services"]["phoenix"] = {
        "image": "arizephoenix/phoenix:version-23.2.0",
        "profiles": ["phoenix"],
        "ports": ["127.0.0.1:6047:6006"],
        "volumes": ["phoenix_auth_data:/mnt/data"],
        "env_file": ["phoenix.env"],
        "environment": {"PHOENIX_WORKING_DIR": "/mnt/data", "PHOENIX_TELEMETRY_ENABLED": "false"},
    }
    compose["volumes"]["phoenix_auth_data"] = {}
    px = ROOT / "phoenix.env"
    if not px.exists():
        with os.fdopen(os.open(px, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write("PHOENIX_ENABLE_AUTH=true\n")
            for key in ("PHOENIX_SECRET", "PHOENIX_ADMIN_SECRET", "PHOENIX_DEFAULT_ADMIN_INITIAL_PASSWORD"):
                f.write(f"{key}=P7z{secrets.token_hex(32)}\n")
    compose["name"] = "privframe-observability"
    (ROOT / "compose.yaml").write_text(yaml.safe_dump(compose, sort_keys=False), encoding="utf8")
    env = ROOT / ".env"
    if not env.exists():
        pg, storage = secrets.token_hex(20), secrets.token_hex(20)
        cfg = dict(
            LANGFUSE_IMAGE_TAG=RELEASE,
            NEXTAUTH_URL="http://localhost:3047",
            TELEMETRY_ENABLED="false",
            POSTGRES_PASSWORD=pg,
            DATABASE_URL=f"postgresql://postgres:{pg}@postgres:5432/postgres",
            MINIO_ROOT_PASSWORD=storage,
            LANGFUSE_INIT_ORG_ID="privframe",
            LANGFUSE_INIT_ORG_NAME="PrivFrame",
            LANGFUSE_INIT_PROJECT_ID="privframe-basic",
            LANGFUSE_INIT_PROJECT_NAME="PrivFrame basic",
            LANGFUSE_INIT_USER_EMAIL="team@privframe.local",
            LANGFUSE_INIT_USER_NAME="PrivFrame Team",
            LANGFUSE_INIT_PROJECT_SECRET_KEY="sk-lf-" + secrets.token_hex(24),
            LANGFUSE_INIT_PROJECT_PUBLIC_KEY="pk-lf-" + secrets.token_hex(16),
        )
        for key in ("EVENT_UPLOAD", "MEDIA_UPLOAD", "BATCH_EXPORT"):
            cfg[f"LANGFUSE_S3_{key}_SECRET_ACCESS_KEY"] = storage
        for key in (
            "SALT",
            "ENCRYPTION_KEY",
            "NEXTAUTH_SECRET",
            "CLICKHOUSE_PASSWORD",
            "REDIS_AUTH",
            "LANGFUSE_INIT_USER_PASSWORD",
        ):
            cfg[key] = secrets.token_hex(32)
        with os.fdopen(os.open(env, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:
            out.writelines(f"{k}={v}\n" for k, v in cfg.items())
    print(ROOT)


if __name__ == "__main__":
    main()
