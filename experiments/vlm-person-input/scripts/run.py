"""Person-VLM calls of the experiment, pinned to one provider (design §4.4).

    run.py providers CASE PERSON [PERSON ...] --tags coreweave/fp8 akashml/fp8 ...
        One B0 request per provider, first attempt only (stage 0): prompt tokens, finish, reasoning tokens,
        latency, cost. Tells which provider to pin.

`call()` is what experiments B and A use: the service's request (same body, same attempt ladder, same evidence
files) with `provider.order = [tag]` and no fallback. Every paid call is appended to DATA/spend.jsonl.
Arms other than B0 need the user's go-ahead (design §8); `call()` refuses them unless `approved=True`.
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
import threading
import time
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

import httpx  # noqa: E402
from common import A_BASE, DATA, StoredCase, a_images, arm_images, arm_prompt, dump, read  # noqa: E402

from privframe.core.infra.runtime import ModelCallError  # noqa: E402
from privframe.core.infra.settings import secret  # noqa: E402
from privframe.core.video.vlm import client as vlm_client  # noqa: E402
from privframe.core.video.vlm import linked as vlm_v2  # noqa: E402
from privframe.core.video.vlm.evidence import Evidence  # noqa: E402

SPEND = DATA / "spend.jsonl"
SCHEMA = "vlm.person.v2.independent"
CONTEXT_HEADER = "\n\n[이번 입력의 이미지 순서 및 관찰 자료]\n"  # vlm/client.py `_describe_v2`


_LEDGER = threading.Lock()


def spent() -> float:
    """Everything the experiment has paid: the base observations (bases.json) and every call in the ledger.
    A line another process is still appending is skipped (it is counted on the next read)."""
    bases = read(DATA / "bases.json") if (DATA / "bases.json").exists() else {}
    total = sum(float(b.get("costUsd") or 0) for b in bases.values())
    if SPEND.exists():
        for line in SPEND.read_text().splitlines():
            try:
                total += float(json.loads(line).get("usd") or 0) if line.strip() else 0
            except json.JSONDecodeError:
                continue
    return total


def log_spend(**row: Any) -> None:
    SPEND.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), **row}, ensure_ascii=False) + "\n"
    with _LEDGER, SPEND.open("a", encoding="utf-8") as handle:  # one write per row; O_APPEND keeps processes apart
        handle.write(line)


@contextmanager
def pinned(tag: str | None):
    """The service's provider preferences plus `order=[tag]`, no fallback. None = the service's own routing."""
    original = vlm_client.provider_preferences
    if tag:
        def preferences(settings):
            return {**original(settings), "order": [tag], "allow_fallbacks": False}
        vlm_client.provider_preferences = preferences
    try:
        yield
    finally:
        vlm_client.provider_preferences = original


def request(case: StoredCase, person_id: str, arm: str) -> tuple[str, list[dict[str, Any]], list[str]]:
    plan = case.plan(person_id)
    experiment_a = arm.startswith("A")  # experiment A: B3's prompt, the arm's images (common.a_images)
    rows, jpegs = (a_images if experiment_a else arm_images)(case, plan, arm)
    prompt = arm_prompt(A_BASE if experiment_a else arm) + CONTEXT_HEADER + vlm_v2.canonical(dict(target_id=person_id, images=rows))
    return prompt, rows, [base64.b64encode(j).decode("ascii") for j in jpegs]


def call(case: StoredCase, person_id: str, arm: str, tag: str | None, out_root: Path, *, label: str,
         approved: bool = False, cap_usd: float, pin: bool = True) -> dict[str, Any]:
    """One description as the service makes it, written in the service's evidence layout under out_root.
    pin=False: the caller already holds `pinned(tag)` for the whole run (threads must not patch it per call);
    `tag` is then only logged."""
    if arm != "B0" and not approved:
        raise SystemExit(f"arm {arm} needs the user's go-ahead (design §8)")
    if spent() >= cap_usd:
        raise SystemExit(f"spend ledger at ${spent():.4f} ≥ cap ${cap_usd}")
    prompt, rows, encoded = request(case, person_id, arm)
    record = Evidence(out_root, "person", person_id)
    part = case.services.part("vlm.person")
    record.inputs(prompt=prompt, encoded=encoded, plan=rows, descriptions=None, eligible_segments=[], schema=SCHEMA,
                  answer_schema=vlm_client.ANSWER_SCHEMAS[SCHEMA], model=part.candidate.ref, adapter=part.candidate.adapter)
    started = time.perf_counter()
    status, result, error = "ok", None, None
    with pinned(tag) if pin else nullcontext():
        try:
            result = case.vision._ask_encoded("vlm.person", prompt, encoded, node="perceive/describe_persons", agent="perceive",
                                              schema=SCHEMA, evidence=record)
        except ModelCallError as exc:
            status, error = "failed", str(exc)
    record.write("result.json", dict(status=status, result=result) if result is not None else dict(status=status, error=error))
    attempts = [json.loads(line) for line in (record.path / "attempts.jsonl").read_text().splitlines()] if (record.path / "attempts.jsonl").exists() else []
    usd = sum(float(a.get("usd") or 0) for a in attempts)
    log_spend(kind="person", label=label, case=case.id, person=person_id, arm=arm, provider=tag, usd=usd, attempts=len(attempts),
              status=status, path=str(record.path.relative_to(DATA)) if record.path.is_relative_to(DATA) else str(record.path))
    return {"path": record.path, "status": status, "usd": usd, "attempts": attempts, "seconds": time.perf_counter() - started}


def provider_probe(case: StoredCase, person_id: str, tags: list[str], cap_usd: float) -> list[dict[str, Any]]:
    """First attempt only (max_tokens 4000), the service body otherwise, once per provider tag."""
    prompt, rows, encoded = request(case, person_id, "B0")
    key = secret(case.services.settings.openrouter_api_key)
    content = [{"type": "text", "text": prompt}] + [{"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{d}"}} for d in encoded]
    part = case.services.part("vlm.person")
    out = []
    for tag in tags:
        if spent() >= cap_usd:
            raise SystemExit(f"spend ledger at ${spent():.4f} ≥ cap ${cap_usd}")
        body = {
            "model": part.candidate.ref,
            "messages": [{"role": "user", "content": content}],
            "response_format": {"type": "json_schema", "json_schema": {"name": SCHEMA.replace(".", "_"), "strict": True,
                                                                        "schema": vlm_client.ANSWER_SCHEMAS[SCHEMA]}},
            "provider": {**vlm_client.provider_preferences(case.services.settings), "order": [tag], "allow_fallbacks": False},
            "reasoning": {"effort": "low"}, "max_tokens": 4000, "usage": {"include": True},
        }
        started = time.perf_counter()
        try:
            response = httpx.post(vlm_client.OPENROUTER_CHAT, json=body, headers={"Authorization": f"Bearer {key}", "X-Title": "PrivFrame"}, timeout=180)
            data = response.json()
        except Exception as exc:  # noqa: BLE001
            out.append({"tag": tag, "error": f"{type(exc).__name__}"})
            continue
        seconds = round(time.perf_counter() - started, 1)
        if response.status_code != 200 or data.get("error"):
            out.append({"tag": tag, "http": response.status_code, "error": str((data.get("error") or {}).get("message"))[:200], "seconds": seconds})
            continue
        usage = data.get("usage") or {}
        choice = (data.get("choices") or [{}])[0]
        text = (choice.get("message") or {}).get("content") or ""
        try:
            vlm_v2.ANSWERS[SCHEMA].model_validate_json(text)
            valid = True
        except Exception:  # noqa: BLE001
            valid = False
        row = {"tag": tag, "provider": data.get("provider"), "prompt_tokens": usage.get("prompt_tokens"),
               "completion_tokens": usage.get("completion_tokens"),
               "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens"),
               "finish": choice.get("finish_reason"), "valid": valid, "seconds": seconds, "usd": usage.get("cost"),
               "answer": text if valid else None}
        log_spend(kind="provider-probe", case=case.id, person=person_id, arm="B0", provider=tag, usd=usage.get("cost") or 0,
                  status=row["finish"])
        out.append(row)
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("providers")
    p.add_argument("case")
    p.add_argument("persons", nargs="+")
    p.add_argument("--tags", nargs="+", required=True)
    p.add_argument("--cap", type=float, default=3.0, help="stage-0 cap on the whole spend ledger (design §8)")
    args = parser.parse_args()
    out = DATA / "stage0"
    out.mkdir(parents=True, exist_ok=True)
    case = StoredCase(args.case)
    result = {pid: provider_probe(case, pid, args.tags, args.cap) for pid in args.persons}
    path = out / "providers.json"
    previous = read(path) if path.exists() else {}
    previous[args.case] = {**previous.get(args.case, {}), **result}
    path.write_text(dump(previous), encoding="utf-8")
    for pid, rows in result.items():
        for r in rows:
            print(pid, {k: v for k, v in r.items() if k != "answer"})
    print(f"spend ledger total ${spent():.4f}")


if __name__ == "__main__":
    main()
