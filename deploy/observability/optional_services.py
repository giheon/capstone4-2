"""Add an authenticated local team entry and four isolated OTLP receivers to the generated compose project."""

import json
import os
import secrets
import subprocess

import yaml

from bootstrap import ROOT
from configure_local import private_file


def main():
    cfg = json.loads((ROOT / "observer.json").read_text())
    override = {"services": {}}
    collectors = {"receivers": {}, "exporters": {}, "service": {"pipelines": {}}}
    published = []
    port = 4347
    for name in ("phoenix", "langfuse"):
        for tier in ("basic", "detail"):
            route = name + "_" + tier
            receiver, exporter = "otlp/" + route, "otlp_http/" + route
            target = cfg["targets"][name]
            collectors["receivers"][receiver] = {"protocols": {"http": {"endpoint": f"0.0.0.0:{port}"}}}
            headers = {
                "Authorization": "Bearer "
                + target.get("detail_key" if tier == "detail" and name == "langfuse" else "key", "")
            }
            if name == "langfuse":
                headers.update(
                    {"langfuse-project-id": target[tier + "_project"], "x-langfuse-ingestion-version": "4"}
                )
            endpoint = (
                "http://phoenix:6006/v1/traces"
                if name == "phoenix"
                else "http://langfuse-web:3000/api/public/otel/v1/traces"
            )
            collectors["exporters"][exporter] = {
                "traces_endpoint": endpoint,
                "headers": headers,
                "retry_on_failure": {"enabled": False},
                "sending_queue": {"enabled": False},
            }
            collectors["service"]["pipelines"]["traces/" + route] = {
                "receivers": [receiver],
                "exporters": [exporter],
            }
            published.append(f"127.0.0.1:{port}:{port}")
            target[tier + "_receiver"] = f"http://127.0.0.1:{port}/v1/traces"
            port += 1
    coll = ROOT / "collector.yaml"
    if not coll.exists():
        private_file(coll, yaml.safe_dump(collectors))
    forwarded = ROOT / "observer-collector.json"
    if not forwarded.exists():
        private_file(forwarded, json.dumps(cfg, indent=2))
    override["services"]["collector"] = {
        "image": "otel/opentelemetry-collector-contrib:0.167.0",
        "profiles": ["collector"],
        "volumes": ["./collector.yaml:/etc/otelcol-contrib/config.yaml:ro"],
        "ports": published,
    }
    # Caddy consumes the password through stdin; only its bcrypt hash enters the private Caddyfile.
    pw = ROOT / "team.password"
    if not pw.exists():
        private_file(pw, secrets.token_urlsafe(28))
    caddy = ROOT / "Caddyfile"
    if not caddy.exists():
        digest = subprocess.run(
            ["docker", "run", "--rm", "-i", "caddy:2.10.2-alpine", "caddy", "hash-password"],
            input=pw.read_text() + "\n",
            text=True,
            capture_output=True,
            check=True,
        ).stdout.strip()
        api = os.getenv("PRIVFRAME_TEAM_API", "host.docker.internal:8000")
        spa = os.getenv("PRIVFRAME_TEAM_FRONTEND", "host.docker.internal:5180")
        private_file(
            caddy,
            """{
    auto_https off
    admin off
}
:8047 {
    basic_auth {
        team %s
    }
    handle /api/* {
        reverse_proxy %s {
            header_up -Authorization
            header_up X-PrivFrame-Team %s
        }
    }
    handle {
        reverse_proxy %s {
            header_up -Authorization
            header_up -X-PrivFrame-Team
        }
    }
}
"""
            % (digest, api, cfg["team_token"], spa),
        )
    override["services"]["team-entry"] = {
        "image": "caddy:2.10.2-alpine",
        "profiles": ["team"],
        "ports": ["127.0.0.1:8047:8047"],
        "volumes": ["./Caddyfile:/etc/caddy/Caddyfile:ro"],
    }
    (ROOT / "compose.override.yaml").write_text(yaml.safe_dump(override, sort_keys=False))


if __name__ == "__main__":
    main()
