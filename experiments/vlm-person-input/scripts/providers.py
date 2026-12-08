"""Person-VLM attempts by provider: how often each provider's answer was cut, broke the JSON, or failed the schema.

    providers.py            reads every stored person call and writes DATA/stage1/providers.json

Free: only reads stored calls. Sources
- service: data/cases/*/perception/vlm_v2/person (service path, provider not pinned)
- earlier: data/experiments/video/**/perception/vlm_v2/person (12-03~06 experiments, provider not pinned)
- B: DATA/stage1/calls (experiment B, pinned to coreweave/fp8)
S02 · S05 calls are skipped (they are kept for the confirmation stage, design §4.5). Request headers are never read.

An attempt is one HTTP request. Its outcome comes from attempts.jsonl (written by the service's Evidence), its provider
from response-NN.json (`provider`, as OpenRouter names it). Outcome
- ok: accepted
- cut: invalid_response with finish_reason length (the output limit ran out)
- broken_json: invalid_response, finish_reason stop, the text is not JSON (validation error json_invalid)
- schema: invalid_response, finish_reason stop, JSON but the fields do not match
- provider_error: no usable reply (HTTP error, empty body)
- refused: refusal / content_filter
"""
from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from common import DATA, dump  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
SKIP = ("S02", "S05")


def _json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def sources() -> list[tuple[str, str, Path]]:
    """(source, video, person folder) for every stored person-call folder."""
    out = []
    for folder in sorted((ROOT / "data" / "cases").glob("*/perception/vlm_v2/person")):
        meta = (_json(folder.parents[2] / "case.json") or {}).get("meta") or {}
        out.append(("service", Path(meta.get("filename") or "?").stem, folder))
    for folder in sorted((ROOT / "data" / "experiments" / "video").glob("**/perception/vlm_v2/person")):
        video = next((p for p in folder.relative_to(ROOT).parts if len(p) == 3 and p[0] in "RS" and p[1:].isdigit()), "?")
        out.append(("earlier", video, folder))
    for folder in sorted((DATA / "stage1" / "calls").glob("*/*/run*/person")):
        out.append(("B", folder.parts[-4], folder))
    return [s for s in out if s[1] not in SKIP]


def outcome(attempt: dict) -> str:
    status = attempt.get("status")
    if status == "accepted":
        return "ok"
    if status == "invalid_response":
        if attempt.get("finish") == "length":
            return "cut"
        types = {e.get("type") for e in attempt.get("validation_errors") or []}
        return "broken_json" if "json_invalid" in types else "schema"
    return {"provider_error": "provider_error", "refused": "refused"}.get(status, str(status))


def attempts() -> list[dict]:
    rows = []
    for source, video, folder in sources():
        for call in sorted(p for p in folder.glob("*/*") if (p / "attempts.jsonl").exists()):
            for line in (call / "attempts.jsonl").read_text(encoding="utf-8").splitlines():
                attempt = json.loads(line)
                n = attempt["attempt"]
                response = _json(call / f"response-{n:02d}.json") or {}
                try:
                    body = json.loads(response.get("text") or "")
                except ValueError:
                    body = {}
                request = (_json(call / f"request-{n:02d}.json") or {}).get("body") or {}
                fmt = (request.get("response_format") or {})
                rows.append({
                    "source": source, "video": video, "call": str(call.relative_to(ROOT)), "attempt": n,
                    "provider": body.get("provider") if isinstance(body, dict) else None,
                    "model": request.get("model"), "format": fmt.get("type"),
                    "strict": bool((fmt.get("json_schema") or {}).get("strict")),
                    "max_tokens": request.get("max_tokens"), "finish": attempt.get("finish"),
                    "outcome": outcome(attempt), "chars": len(attempt.get("text") or ""),
                })
    return rows


def table(rows: list[dict], key) -> list[dict]:
    groups = defaultdict(list)
    for r in rows:
        groups[key(r)].append(r)
    out = []
    for k, rs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        c = Counter(r["outcome"] for r in rs)
        answered = len(rs) - c["cut"] - c["provider_error"] - c["refused"]
        out.append({"key": k, "attempts": len(rs), **{o: c[o] for o in ("ok", "cut", "broken_json", "schema", "provider_error", "refused")},
                    "cut_rate": round(c["cut"] / len(rs), 3),
                    # among the replies that finished on their own, how many were not usable JSON of the schema
                    "bad_format_rate_of_finished": round((c["broken_json"] + c["schema"]) / answered, 3) if answered else None})
    return out


def main() -> None:
    rows = attempts()
    report = {
        "rows": len(rows),
        "models": Counter(r["model"] for r in rows).most_common(),
        "formats": Counter((r["source"], r["format"], r["strict"]) for r in rows).most_common(),
        "by_source_provider": table(rows, lambda r: (r["source"], r["provider"])),
        "by_provider_unpinned": table([r for r in rows if r["source"] != "B"], lambda r: r["provider"]),
        "by_source": table(rows, lambda r: r["source"]),
        "broken_examples": [r for r in rows if r["outcome"] in ("broken_json", "schema")][:40],
        "attempts": rows,
    }
    out = DATA / "stage1" / "providers.json"
    out.write_text(dump(report), encoding="utf-8")
    print(dump({k: v for k, v in report.items() if k not in ("attempts", "broken_examples")}))


if __name__ == "__main__":
    main()
