"""Design 38 §5.1 E0-3: which OpenRouter provider served each analyst model call (free: a metadata lookup).

The provider is not in the LangChain reply (response_metadata.model_provider is always "openrouter"); the reply keeps
OpenRouter's generation id (response_metadata.id = "gen-…"), and GET /api/v1/generation?id=… returns provider_name.
Only the analyst's own calls are looked up (the AI messages of its conversation), not the vision model inside a re-look.

Writes <case>/analyst/providers.json (one row per call) and
38-records/measurement/providers.<labels>.json (per run: providers and counts; per label: the share of calls by provider).

Usage (repository root): uv run --no-sync python experiments/privframe-rag-v1/analyst-m3/scripts/providers.py <label> [...]
The key is read from OPENROUTER_API_KEY (environment, else .env) and never printed.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
sys.path.insert(0, str(HERE))
from paths import CASES, RUNS  # noqa: E402

MEASUREMENT = HERE.parent / "38-records" / "measurement"
ROOT = HERE.parents[3]
KEEP = ("provider_name", "model", "finish_reason", "native_finish_reason", "native_tokens_prompt", "native_tokens_completion", "native_tokens_reasoning", "native_tokens_cached", "latency", "generation_time", "total_cost", "created_at")


def key() -> str:
    value = os.environ.get("OPENROUTER_API_KEY")
    if value:
        return value
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("OPENROUTER_API_KEY="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit("OPENROUTER_API_KEY 없음")


def lookup(generation: str, secret: str) -> dict[str, Any]:
    url = "https://openrouter.ai/api/v1/generation?" + urllib.parse.urlencode({"id": generation})
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {secret}"})
    for attempt in range(4):  # a just-finished generation can be 404 for a short while
        try:
            data = json.load(urllib.request.urlopen(request, timeout=30)).get("data") or {}
            return {k: data.get(k) for k in KEEP}
        except urllib.error.HTTPError as error:
            if error.code in (404, 429, 500, 502, 524, 529) and attempt < 3:
                time.sleep(2 * (attempt + 1))
                continue
            return {"error": f"HTTP {error.code}"}
        except Exception as error:  # noqa: BLE001
            return {"error": type(error).__name__}
    return {"error": "retries"}


def main(labels: list[str]) -> int:
    from m3_records import conversation

    from privframe.core.infra.settings import CoreSettings
    from privframe.service.runner import RunManager

    secret = key()
    manager = RunManager(CoreSettings(), recover=False)  # reads only
    runs: list[dict[str, Any]] = []
    try:
        for label in labels:
            for text in (RUNS / f"{label}.jsonl").read_text(encoding="utf-8").splitlines():
                if not text.strip():
                    continue
                record = json.loads(text)
                rows = []
                for message in conversation(manager.saver, record["case"]):
                    if message.type != "ai":
                        continue
                    generation = str((message.response_metadata or {}).get("id") or "")
                    rows.append({"message": message.id, "generation": generation or None, **(lookup(generation, secret) if generation.startswith("gen-") else {"error": "생성 id 없음"})})
                (CASES / record["case"] / "analyst" / "providers.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
                runs.append({"label": label, "item": record["item"].split("/", 1)[1] + (f"@{record['variant']}" if record.get("variant") else ""), "turn": record["turn"], "case": record["case"],
                             "calls": len(rows), "providers": dict(Counter(str(r.get("provider_name")) for r in rows if not r.get("error"))), "errors": sum(1 for r in rows if r.get("error"))})  # fmt: skip
    finally:
        manager.close()
    share: dict[str, dict[str, Any]] = {}
    for label in labels:
        total = Counter()
        for run in (r for r in runs if r["label"] == label):
            total.update(run["providers"])
        n = sum(total.values())
        share[label] = {"calls": n, "share": {p: round(c / n, 3) for p, c in total.most_common()} if n else {}, "lookupErrors": sum(r["errors"] for r in runs if r["label"] == label)}
    MEASUREMENT.mkdir(parents=True, exist_ok=True)
    out = MEASUREMENT / f"providers.{'+'.join(labels)}.json"
    out.write_text(json.dumps({"labels": labels, "byLabel": share, "runs": runs}, ensure_ascii=False, indent=1), encoding="utf-8")
    for label, row in share.items():
        print(f"{label}: 호출 {row['calls']} · {row['share']} · 조회 실패 {row['lookupErrors']}")
    print(f"→ {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
