"""A narrow recovery of malformed person-VLM replies, checked on every stored attempt (stage3/README.md §7). Free.

    recover.py selftest     fixed cases: what is recovered and what is not
    recover.py replay       every stored person attempt → DATA/stage3/recovery.json

Nothing here changes service code. The service (vlm/client.py `_ask_encoded`) validates the whole reply text with
`ANSWERS[schema].model_validate_json` and retries on any ValidationError. The proposal keeps that as the first step and
only when it fails with a JSON syntax error on a reply that ended by itself (finish_reason "stop") tries two repairs:

- fence: the whole reply is one Markdown code fence (```json … ```) → its inside.
- duplicate: the reply is one JSON object followed by one or more JSON values that are all equal to it (parsed
  values compared, so spacing and key order do not matter) → the exact text of the first object.

The repaired text then goes through the same `model_validate_json`. Everything else stays a failure: a cut reply
(finish "length"), a tail that differs from the first object, a tail that is not JSON (counted separately as
"repeat-prefix" when it is the start of the same object again), any schema error.
Sources: the service's cases, the 12-03~06 experiments and this experiment's stages 1–3 (request headers never read).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

from common import DATA, dump  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from privframe.core.video.vlm import linked as vlm_v2  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
FENCE = re.compile(r"^```[A-Za-z]*\s*\n?(.*?)\n?\s*```$", re.S)
_DECODER = json.JSONDecoder()


def _values(text: str, start: int) -> list[tuple[Any, str]] | None:
    """Every JSON value (with its exact text) from `start` to the end, separated by whitespace only; None when the
    rest is not that."""
    out, i, n = [], start, len(text)
    while True:
        while i < n and text[i].isspace():
            i += 1
        if i == n:
            return out
        try:
            value, end = _DECODER.raw_decode(text, i)
        except ValueError:
            return None
        out.append((value, text[i:end]))
        i = end


def repair(text: str) -> tuple[str, str | None]:
    """(kind, repaired text or None). kind: none | fence | duplicate | duplicate-different | repeat-prefix |
    trailing-other | not-json. Only fence and duplicate give a text; the caller validates it as before."""
    body = text.strip()
    kind = "none"
    fenced = FENCE.match(body)
    if fenced:
        body, kind = fenced.group(1).strip(), "fence"
    try:
        first, end = _DECODER.raw_decode(body, 0)
    except ValueError:
        return "not-json", None
    if not isinstance(first, dict):
        return "not-json", None
    head = body[:end]
    rest = _values(body, end)
    if rest is None:
        tail = body[end:].strip()
        squeeze = re.sub(r"\s+", "", tail)
        return ("repeat-prefix" if squeeze and re.sub(r"\s+", "", head).startswith(squeeze) else "trailing-other"), None
    if not rest:
        return kind, head
    if all(v == first for v, _ in rest):
        return "duplicate" if kind == "none" else "fence+duplicate", head
    return "duplicate-different", None


def validate(schema: str, text: str) -> tuple[bool, list[str]]:
    try:
        vlm_v2.ANSWERS[schema].model_validate_json(text)
        return True, []
    except ValidationError as error:
        return False, sorted({e["type"] for e in error.errors(include_url=False, include_input=False)})


def proposed(schema: str, text: str, finish: str | None) -> tuple[bool, str]:
    """The proposed parser: (accepted, how). how: strict | fence | duplicate | fence+duplicate | the failure kind."""
    ok, types = validate(schema, text)
    if ok:
        return True, "strict"
    if finish != "stop" or "json_invalid" not in types:
        return False, "cut" if finish == "length" else ("schema" if "json_invalid" not in types else "not-stop")
    kind, repaired = repair(text)
    if repaired is None:
        return False, kind
    ok, _ = validate(schema, repaired)
    return ok, kind if ok else f"{kind}→schema"


# ---------- self test ----------

def selftest() -> None:
    a = json.dumps({"k": 1, "l": [1, 2]}, ensure_ascii=False)
    b = json.dumps({"l": [1, 2], "k": 1}, indent=1)  # same value, other spacing and key order
    cases = [
        (a, ("none", a)),
        ("```json\n" + a + "\n```", ("fence", a)),
        ("```\n" + a + "\n```", ("fence", a)),
        (a + "\n" + a, ("duplicate", a)),
        (a + b, ("duplicate", a)),
        (a + "\n" + a + "\n" + a, ("duplicate", a)),
        ("```json\n" + a + "\n" + a + "\n```", ("fence+duplicate", a)),
        (a + json.dumps({"k": 2, "l": [1, 2]}), ("duplicate-different", None)),
        (a + a[:-5], ("repeat-prefix", None)),
        (a + " trailing words", ("trailing-other", None)),
        (a[:-3], ("not-json", None)),
        ("[1, 2]", ("not-json", None)),
        ("text before " + a, ("not-json", None)),
    ]
    for text, want in cases:
        got = repair(text)
        assert got == want, (text, got, want)
    print(f"selftest: {len(cases)} cases ok")


# ---------- replay ----------

def _json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def call_folders() -> list[tuple[str, Path]]:
    out = [("service", f) for f in sorted((ROOT / "data" / "cases").glob("*/perception/vlm_v2/person/*/*"))]
    out += [("earlier", f) for f in sorted((ROOT / "data" / "experiments" / "video").glob("**/perception/vlm_v2/person/*/*"))]
    for stage, name in (("stage1", "B"), ("stage2", "A"), ("stage3", "C")):
        out += [(name, f) for f in sorted((DATA / stage / "calls").glob("*/*/run*/person/*/*"))]
    return [(s, f) for s, f in out if (f / "attempts.jsonl").exists()]


def replay() -> dict[str, Any]:
    attempts, calls = [], []
    for source, folder in call_folders():
        rows = [json.loads(line) for line in (folder / "attempts.jsonl").read_text(encoding="utf-8").splitlines()]
        request = (_json(folder / "request-01.json") or {}).get("body") or {}
        name = ((request.get("response_format") or {}).get("json_schema") or {}).get("name")
        schema = next((k for k in vlm_v2.ANSWERS if k.replace(".", "_") == name), None)
        if schema is None:
            continue
        old_final = new_final = None
        for a in rows:
            n, text, finish, status = a["attempt"], a.get("text"), a.get("finish"), a.get("status")
            if status in {"provider_error", "refused"} or text is None:
                new = (False, status or "no-text")
            else:
                new = proposed(schema, text, finish)
            old_ok = status == "accepted"
            response = _json(folder / f"response-{n:02d}.json") or {}
            try:
                provider = (json.loads(response.get("text") or "") or {}).get("provider")
            except (ValueError, AttributeError):
                provider = None
            row = {"source": source, "call": str(folder.relative_to(ROOT)), "attempt": n, "provider": provider, "finish": finish,
                   "old": "accepted" if old_ok else status, "new": new[1], "new_ok": new[0], "usd": float(a.get("usd") or 0)}
            if text and new[1] in {"duplicate", "fence+duplicate", "duplicate-different", "repeat-prefix"}:
                fenced = FENCE.match(text.strip())
                body = fenced.group(1).strip() if fenced else text.strip()
                first, end = _DECODER.raw_decode(body, 0)
                rest = _values(body, end) or []
                row["copies"] = 1 + len(rest)
                row["byte_identical"] = bool(rest) and all(raw == body[:end] for _, raw in rest)
                if new[1] == "duplicate-different":
                    row["differs_in"] = sorted({k for v, _ in rest if isinstance(v, dict) for k in set(first) | set(v) if first.get(k) != v.get(k)})
            attempts.append(row)
            if old_ok and old_final is None:
                old_final = n
            if new[0] and new_final is None:
                new_final = n
        later_usd = sum(float(a.get("usd") or 0) for a in rows if new_final is not None and a["attempt"] > new_final)
        calls.append({"source": source, "call": str(folder.relative_to(ROOT)), "attempts": len(rows), "old_final": old_final,
                      "new_final": new_final, "usd_saved": round(later_usd, 6) if old_final != new_final else 0.0})
    by_kind: dict[str, Counter] = defaultdict(Counter)
    for r in attempts:
        if r["old"] != "accepted":
            by_kind[r["source"]][(r["provider"], r["finish"], r["new"])] += 1
    outcome = Counter()
    for c in calls:
        if c["old_final"] is not None and c["new_final"] == c["old_final"]:
            outcome[(c["source"], "same attempt")] += 1
        elif c["old_final"] is not None:
            outcome[(c["source"], "accepted earlier")] += 1
        elif c["new_final"] is not None:
            outcome[(c["source"], "final failure saved")] += 1
        else:
            outcome[(c["source"], "still failed")] += 1
    dup = [r for r in attempts if r["new"] in {"duplicate", "fence+duplicate", "duplicate-different", "repeat-prefix"}]
    return {
        "attempts": len(attempts), "calls": len(calls),
        "accepted_unchanged": sum(r["old"] == "accepted" for r in attempts),
        # an accepted reply goes through the same strict step first, so it must stay accepted (schema drift would show here)
        "accepted_now_rejected": sum(not r["new_ok"] for r in attempts if r["old"] == "accepted"),
        "newly_accepted": Counter(r["new"] for r in attempts if r["old"] != "accepted" and r["new_ok"]).most_common(),
        "still_rejected": Counter(r["new"] for r in attempts if r["old"] != "accepted" and not r["new_ok"]).most_common(),
        "duplicates": {"attempts": len(dup), "kinds": Counter(r["new"] for r in dup).most_common(),
                       "byte_identical": sum(bool(r.get("byte_identical")) for r in dup),
                       "copies": Counter(r.get("copies") for r in dup).most_common(),
                       "providers": Counter((r["provider"], r["new"]) for r in dup).most_common(),
                       "different_fields": Counter(k for r in dup for k in r.get("differs_in", [])).most_common()},
        "by_source_rejected_attempts": {s: [[*k, n] for k, n in c.most_common()] for s, c in sorted(by_kind.items())},
        "call_outcomes": sorted([[*k, n] for k, n in outcome.items()]),
        "usd_saved": round(sum(c["usd_saved"] for c in calls), 4),
        "saved_calls": [c for c in calls if c["old_final"] is None and c["new_final"] is not None],
        "rows": attempts,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    sub.add_parser("replay")
    args = parser.parse_args()
    if args.cmd == "selftest":
        selftest()
        return
    selftest()
    result = replay()
    out = DATA / "stage3" / "recovery.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(dump(result), encoding="utf-8")
    print(dump({k: v for k, v in result.items() if k not in ("rows", "saved_calls", "by_source_rejected_attempts")}))
    print("saved calls:", [(c["source"], c["call"].split("/calls/")[-1] if "/calls/" in c["call"] else c["call"]) for c in result["saved_calls"]])


if __name__ == "__main__":
    main()
