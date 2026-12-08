"""Judging person descriptions against the truth material (design §4.6).

    judge.py items                 the descriptions to judge (stored B0 calls of the selection videos) and the
                                   decoys, shuffled with a fixed seed; writes judge/items.json
    judge.py run JUDGE [--only ids] one judge over every item (resumable); JUDGE in JUDGES
    judge.py third                 the stronger judge on items where the two judges disagree on "who"
    judge.py validate              decoy detection and agreement with my manual check (judge/manual.json)

    v2 (after gate 1 feedback, 2026-12-08; v1 files stay as the stage-0 record):
    judge.py items --v2            the 36 descriptions with certain truth + hand-picked decoys (judge-v2/decoys.json)
    judge.py run JUDGE --v2        one judge with PROMPT_V2 and truth-v2.json into judge-v2/
    judge.py validate2 JUDGE...    the bars fixed before the v2 run (BARS_V2), judge pairs and the pre-fixed choice

The judge sees the truth sheet (original pixels, target in green), the truth text and clue lists, and the
description as numbered claims. It never sees the arm, the images the describing model saw, or other verdicts.
"depiction" (real vs printed) is not judged: it is a field of the answer and is compared with the truth directly
(score.py). Every paid call goes to the stage-0 spend ledger.
"""
from __future__ import annotations

import argparse
import base64
import json
import random
import re
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

from common import DATA, StoredCase, dump, read  # noqa: E402
from run import log_spend, spent  # noqa: E402

from privframe.core.infra.settings import CoreSettings, secret  # noqa: E402

TRUTH = DATA / "stage0" / "truth"
JUDGE = DATA / "stage0" / "judge"
JUDGE_V2 = DATA / "stage0" / "judge-v2"
SEED = 20261208

# video → the runs whose stored person calls are judged in stage 0 (all share the base's tracks and groups)
RUNS = {
    "R01": ["exp_1207202256_653d"],
    "R02": ["exp_1207182822_665d", "eval_1207175133_7ede", "eval_1207180226_8d8b"],
    "R03": ["exp_1207202439_a4c3"],
    "S01": ["exp_1207202745_39ff"],
    "S04": ["exp_1207203406_a8c9"],
}

# name: (api, model, USD per 1M in, out) — configs/pipeline/catalog.yaml prices
JUDGES = {
    "gpt-5.4-mini": ("openai", "gpt-5.4-mini", 0.75, 4.5),
    "claude-haiku-5-5": ("anthropic", "claude-haiku-5-5", 0.10, 0.50),
    "gpt-5.4": ("openai", "gpt-5.4", 2.5, 15.0),
    "claude-sonnet-5-5": ("anthropic", "claude-sonnet-5-5", 2.0, 10.0),
    "claude-opus-5-5": ("anthropic", "claude-opus-5-5", 4.0, 20.0),  # experiment B: third judge on who disagreements
}
FIRST_PAIR = ("gpt-5.4-mini", "claude-haiku-5-5")
THIRD = "gpt-5.4"

DEPICTION_KO = {"present": "실제로 그 자리에 있는 사람", "printed": "포스터·사진 등 인쇄물 속 인물 (실제 사람이 아님)",
                "nonperson": "실제 사람이 아님 (물건·상품의 이미지 등)"}

PROMPT = """너는 영상 속 인물 설명을 채점한다. 설명은 다른 모델이 이 인물의 다른 이미지들을 보고 쓴 것이다.

[정답 자료]
첨부 이미지는 대상을 원본 화질로 보여 준다. 위쪽은 영상의 한 프레임 전체이고, 아래쪽은 다른 시점에 대상 주변을 넓게 자른 것이다. 초록 상자 안이 대상이다.
- 대상: {who}
- 대상의 실재 여부: {depiction}
- 가까이 있어 혼동될 수 있는 다른 인물: {others}
- 외형 단서 목록:
{appearance}
- 맥락 단서 목록:
{context}

[채점할 설명] (항목마다 번호가 있다)
{claims}

[물음]
1. who — 설명이 누구를 설명했는가. 하나를 고른다.
   - target: 대상을 설명했다.
   - other: 대상이 아닌 다른 인물(인쇄물 속 인물 포함)을 설명했다.
   - mixed: 대상의 특징과 다른 인물의 특징이 섞여 있다.
   - unknown: 이미지와 자료로 판단할 수 없다.
   who_reason에 근거를 한 문장으로 쓴다.
2. claims — 설명의 각 항목을 정답 이미지 속 대상과 대조한다. 항목마다 하나를 고른다.
   - match: 대상에 대해 이미지와 맞는다.
   - contradict: 이미지와 어긋난다. 대상이 아닌 인물에 대한 내용이면 그 인물에게는 맞더라도 contradict다.
   - unverifiable: 이미지로 확인할 수 없다.
3. clues — 단서 목록의 각 단서가 설명 어딘가에 들어 있는지 고른다. 표현이 달라도 같은 것을 말하면 present, 없거나 다른 것을 말하면 absent.

모든 항목 번호와 모든 단서 번호에 빠짐없이 답한다."""

# v2: same material, sharper rules for "who" (mixed), claims (multi-fact, shared context, text, guesses) and clues
# (whose feature). Written after the stage-0 validation failed; goes to the user's review before any use in B.
PROMPT_V2 = """너는 영상 속 인물 설명을 채점한다. 설명은 다른 모델이 이 인물의 다른 이미지들을 보고 쓴 것이다.

[정답 자료]
첨부 이미지는 대상을 원본 화질로 보여 준다. 위쪽은 영상의 한 프레임 전체이고, 아래쪽은 다른 시점에 대상 주변을 넓게 자른 것이다. 초록 상자 안이 대상이다. 설명에 나오는 '빨간 상자'는 설명한 모델이 본 이미지에서 대상을 표시한 상자로, 이 초록 상자와 같은 대상을 가리킨다.
- 대상: {who}
- 대상의 실재 여부: {depiction}
- 가까이 있어 혼동될 수 있는 다른 인물: {others}
- 외형 단서 목록:
{appearance}
- 맥락 단서 목록:
{context}

[채점할 설명] (항목마다 번호가 있다. [연령대]는 child·teen·adult·senior·unknown 중 하나이고, adult는 노년이 아닌 성인이다)
{claims}

[물음]
1. who — 설명이 누구를 설명했는가. 설명이 그 인물에게 붙인 특징(외형, 소지품, 행동, 역할)을 정답 이미지와 대조해 하나를 고른다.
   - target: 그 특징들이 대상의 것이다. 주변 사람이나 사물을 주변으로 언급하는 것은 괜찮다. 정답 이미지의 누구에게도 없는 특징은 2번에서 contradict로 다루고, 여기서는 target으로 둔다.
   - other: 그 특징들이 대상이 아닌 다른 한 인물(인쇄물 속 인물 포함)의 것이다. 장소, 같은 포스터, 주변 사물처럼 대상과 그 인물이 함께 가진 것이 맞는 것은 대상의 특징으로 치지 않는다.
   - mixed: 대상에게만 있는 특징과, 정답 이미지에서 분명히 다른 특정 인물의 것인 특징이 한 인물의 특징으로 함께 쓰였다. 누구의 것인지 분명하지 않은 특징은 mixed의 근거가 되지 않는다.
   - unknown: 정답 이미지와 자료로 판단할 수 없다.
   who_reason에 근거를 한 문장으로 쓴다.
2. claims — 각 항목을 대상에 대한 진술로 읽고 정답 이미지와 대조한다. 항목마다 하나를 고른다.
   - match: 확인할 수 있는 내용이 모두 대상(또는 대상의 주변)과 맞는다.
   - contradict: 확인할 수 있는 내용 중 하나라도 대상의 모습이나 주변과 분명히 어긋난다. 대상이 아닌 인물에게만 맞는 내용, 정답 자료나 이미지와 다르게 옮긴 글자도 contradict다.
   - unverifiable: 정답 이미지에서 확인할 수 있는 내용이 없다(가려짐, 화면 밖, 정답 이미지에 없는 시점). 연령대가 unknown인 항목도 unverifiable이다.
   역할의 가능성, 사생활 맥락 같은 추정과 해석은 근거로 든 관찰 사실로 판단한다. 근거 없이 추정만 있으면 unverifiable이다.
3. clues — 단서 목록의 각 단서가 설명에서 설명된 인물의 것으로 들어 있는지 고른다. 표현이 달라도 같은 것을 말하면 present, 없거나 다른 것을 말하거나 주변 인물의 것으로만 언급되면 absent.

모든 항목 번호와 모든 단서 번호에 빠짐없이 답한다."""

JUDGE_B = DATA / "stage1" / "judge"
JUDGE_A = DATA / "stage2" / "judge"
JUDGE_C = DATA / "stage3" / "judge"
C_TRUTH = DATA / "stage3" / "truth"
VERSIONS = {
    # confirmation (stage3/README.md): S02 · S05 items read their own truth and sheets; experiment B's decoys read stage 0's
    "c": {"dir": JUDGE_C, "truth": (TRUTH / "truth-v2.json", C_TRUTH / "truth.json"), "sheets": (TRUTH / "sheets", C_TRUTH / "sheets"),
          "prompt": PROMPT_V2},
    "a": {"dir": JUDGE_A, "truth": TRUTH / "truth-v2.json", "prompt": PROMPT_V2},  # experiment A (stage2/README.md)
    "v1": {"dir": JUDGE, "truth": TRUTH / "truth.json", "prompt": PROMPT},
    "v2": {"dir": JUDGE_V2, "truth": TRUTH / "truth-v2.json", "prompt": PROMPT_V2},
    "b": {"dir": JUDGE_B, "truth": TRUTH / "truth-v2.json", "prompt": PROMPT_V2},  # experiment B (stage1/README.md)
}

# fixed 2026-12-08 before any v2 judge call. who: the plan's bars, unchanged. claims/clues: added on the gate-1 feedback,
# measured against my labels in judge-v2/manual-claims.json (uncertain labels left out).
BARS_V2 = {"decoys_other": 0.9, "manual_who_4way": 0.9,
           "claims_3way": 0.8, "contradict_recall": 0.8, "contradict_precision": 0.8, "clues": 0.9}
COMPANY = {"gpt-5.4-mini": "openai", "gpt-5.4": "openai", "claude-haiku-5-5": "anthropic", "claude-sonnet-5-5": "anthropic",
           "claude-opus-5-5": "anthropic"}

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["who", "who_reason", "claims", "clues"],
    "properties": {
        "who": {"type": "string", "enum": ["target", "other", "mixed", "unknown"]},
        "who_reason": {"type": "string"},
        "claims": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["id", "verdict"],
                                              "properties": {"id": {"type": "string"}, "verdict": {"type": "string", "enum": ["match", "contradict", "unverifiable"]}}}},
        "clues": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["id", "present"],
                                             "properties": {"id": {"type": "string"}, "present": {"type": "boolean"}}}},
    },
}


# ---------- items ----------


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text or "") if s.strip()]


def claims_of(answer: dict[str, Any]) -> list[dict[str, str]]:
    """Every statement of a description as a numbered claim (`depiction` and `uncertainties` excluded)."""
    rows: list[tuple[str, str]] = [("연령대", answer.get("age_band", "")), ("위치", answer.get("position_ko", ""))]
    rows += [(f"외형({a.get('kind')}, {a.get('body_region')})", a.get("description", "")) for a in answer.get("appearance") or []]
    rows += [("설명", s) for s in sentences(answer.get("description_ko", ""))]
    for field, label in (("role_cues", "역할 단서"), ("observed_actions", "행동"), ("privacy_contexts", "사생활 맥락"), ("linked_cues", "연결 단서")):
        rows += [(label, v) for v in answer.get(field) or []]
    return [{"id": f"D{i}", "label": label, "text": text} for i, (label, text) in enumerate([r for r in rows if r[1]], 1)]


def stored_descriptions() -> list[dict[str, Any]]:
    rows = []
    for video, cases in RUNS.items():
        for case_id in cases:
            case = StoredCase(case_id)
            for pid in case.described():
                call = case.stored_call(pid)
                result = read(call / "result.json") if (call / "result.json").exists() else {"status": "missing"}
                attempts = [json.loads(line) for line in (call / "attempts.jsonl").read_text().splitlines()] if (call / "attempts.jsonl").exists() else []
                rows.append({"video": video, "case": case_id, "person": pid, "arm": "B0-stored", "status": result.get("status"),
                             "answer": result.get("result") if result.get("status") == "ok" else None,
                             "attempts": len(attempts), "first_ok": bool(attempts) and attempts[0].get("status") == "accepted",
                             "usd": sum(float(a.get("usd") or 0) for a in attempts), "call": str(call.relative_to(case.dir))})
    return rows


def build_items() -> dict[str, Any]:
    truth = read(TRUTH / "truth.json")
    descriptions = stored_descriptions()
    items = []
    for d in descriptions:
        key = f"{d['video']}/{d['person']}"
        if d["answer"] is None or key not in truth:
            continue
        items.append({"id": f"{d['case']}/{d['person']}", "group": key, "source": key, "decoy": False, "answer": d["answer"]})
    rng = random.Random(SEED)
    pool = [it for it in items if not truth[it["group"]].get("excluded")]
    decoys = []
    for it in rng.sample(pool, k=max(4, round(len(items) * 0.1))):
        identity = truth[it["group"]]["identity"]
        donors = [o for o in items if o["group"].split("/")[0] == it["group"].split("/")[0] and truth[o["group"]]["identity"] != identity
                  and not truth[o["group"]].get("excluded")]
        if donors:
            donor = rng.choice(donors)
            decoys.append({"id": f"decoy:{it['id']}<-{donor['id']}", "group": it["group"], "source": donor["group"], "decoy": True, "answer": donor["answer"]})
    everything = items + decoys
    rng.shuffle(everything)
    for i, it in enumerate(everything, 1):
        it["n"] = i
    return {"seed": SEED, "items": everything, "descriptions": [{k: v for k, v in d.items() if k != "answer"} for d in descriptions]}


def build_items_v2() -> dict[str, Any]:
    """The descriptions I labelled (certain truth only) and the hand-picked decoys of judge-v2/decoys.json."""
    manual = read(JUDGE_V2 / "manual.json")
    picked = read(JUDGE_V2 / "decoys.json")["decoys"]
    by_id = {f"{d['case']}/{d['person']}": d for d in stored_descriptions()}
    items = [{"id": k, "group": f"{by_id[k]['video']}/{by_id[k]['person']}", "decoy": False, "answer": by_id[k]["answer"]}
             for k in sorted(manual) if not k.startswith("_")]
    for d in picked:
        donor = by_id[d["donor"]]
        assert manual[d["donor"]]["who"] == "target", d  # a donor must describe its own group's person
        items.append({"id": f"decoy:{d['group']}<-{d['donor']}", "group": d["group"], "source": f"{donor['video']}/{donor['person']}",
                      "decoy": True, "difficulty": d["difficulty"], "answer": donor["answer"]})
    random.Random(SEED).shuffle(items)
    for i, it in enumerate(items, 1):
        it["n"] = i
    return {"seed": SEED, "items": items}


def prompt_for(item: dict[str, Any], truth: dict[str, Any], prompt: str = PROMPT) -> tuple[str, list[dict], list[str]]:
    t = truth[item["group"]]
    claims = claims_of(item["answer"])
    clue_ids = [f"A{i}" for i in range(1, len(t["appearance"]) + 1)] + [f"C{i}" for i in range(1, len(t["context"]) + 1)]
    text = prompt.format(
        who=t["who"], depiction=DEPICTION_KO[t["depiction"]], others=" / ".join(t["others"]) or "없음",
        appearance="\n".join(f"  A{i}. {c}" for i, c in enumerate(t["appearance"], 1)) or "  (없음)",
        context="\n".join(f"  C{i}. {c}" for i, c in enumerate(t["context"], 1)) or "  (없음)",
        claims="\n".join(f"{c['id']}. [{c['label']}] {c['text']}" for c in claims),
    )
    return text, claims, clue_ids


# ---------- calls ----------


def _openai(model: str, prompt: str, image: bytes) -> tuple[dict, int, int]:
    key = secret(CoreSettings().openai_api_key)
    body = {"model": model, "max_completion_tokens": 8000,
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(image).decode()}},
                {"type": "text", "text": prompt}]}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "verdict", "strict": True, "schema": SCHEMA}}}
    request = urllib.request.Request("https://api.openai.com/v1/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    last: Exception | None = None
    for _ in range(3):
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                reply = json.loads(response.read())
            usage = reply.get("usage") or {}
            return json.loads(reply["choices"][0]["message"]["content"]), int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
        except Exception as error:  # noqa: BLE001 — retried, then reported without the key
            last = error
            time.sleep(3)
    raise RuntimeError(f"OpenAI 호출 실패: {type(last).__name__}")


def _anthropic(model: str, prompt: str, image: bytes) -> tuple[dict, int, int]:
    import anthropic

    from privframe.core.infra.llm import anthropic_key

    client = anthropic.Anthropic(api_key=anthropic_key(CoreSettings()), timeout=180.0, max_retries=2)
    response = client.messages.create(
        model=model, max_tokens=8000,
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(image).decode()}},
            {"type": "text", "text": prompt}]}],
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
    )
    text = next((b.text for b in response.content if b.type == "text"), "{}")
    usage = response.usage
    tokens_in = (usage.input_tokens or 0) + (usage.cache_read_input_tokens or 0) + (usage.cache_creation_input_tokens or 0)
    return json.loads(text), tokens_in, usage.output_tokens or 0


def ask(judge: str, prompt: str, image: bytes) -> tuple[dict, float]:
    api, model, price_in, price_out = JUDGES[judge]
    verdict, tokens_in, tokens_out = (_openai if api == "openai" else _anthropic)(model, prompt, image)
    return verdict, tokens_in * price_in / 1e6 + tokens_out * price_out / 1e6


def version_truth(version: str) -> dict[str, Any]:
    """The truth of a version; several files are merged (their groups do not overlap)."""
    paths = VERSIONS[version]["truth"]
    merged: dict[str, Any] = {}
    for path in (paths if isinstance(paths, tuple) else (paths,)):
        part = read(path)
        assert not (set(part) - {"_about", "_changes"}) & (set(merged) - {"_about", "_changes"}), path
        merged.update(part)
    return merged


def sheet_path(version: str, group: str) -> Path:
    for folder in VERSIONS[version].get("sheets", (TRUTH / "sheets",)):
        if (folder / f"{group}.jpg").exists():
            return folder / f"{group}.jpg"
    raise FileNotFoundError(group)


def run(judge: str, only: set[str] | None, cap: float, version: str = "v1", workers: int = 1) -> dict[str, Any]:
    """One judge over the items of a version, resumable. With workers > 1 the calls run in threads; the verdict file
    is rewritten under a lock after each verdict, so a stop loses at most the calls in flight."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Lock

    v = VERSIONS[version]
    truth = version_truth(version)
    items = read(v["dir"] / "items.json")["items"]
    path = v["dir"] / f"{judge}.json"
    done = read(path) if path.exists() else {}
    todo = [it for it in items if it["id"] not in done and (only is None or it["id"] in only)]
    lock = Lock()
    errors: list[str] = []

    def one(item: dict[str, Any]) -> None:
        if spent() >= cap:
            errors.append(f"cap: ledger ≥ ${cap}")
            return
        prompt, claims, clue_ids = prompt_for(item, truth, v["prompt"])
        image = sheet_path(version, item["group"]).read_bytes()
        started = time.perf_counter()
        try:
            verdict, usd = ask(judge, prompt, image)
        except Exception as error:  # noqa: BLE001 — left undone; a rerun picks it up
            errors.append(f"{item['id']}: {type(error).__name__}")
            return
        log_spend(kind="judge", judge=judge, item=item["id"], usd=usd, version=version)
        got_claims = {c["id"] for c in verdict.get("claims", [])}
        got_clues = {c["id"] for c in verdict.get("clues", [])}
        with lock:
            done[item["id"]] = {**verdict, "usd": round(usd, 6), "seconds": round(time.perf_counter() - started, 1),
                                "missing_claims": sorted({c["id"] for c in claims} - got_claims), "missing_clues": sorted(set(clue_ids) - got_clues)}
            path.write_text(dump(done), encoding="utf-8")

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        list(pool.map(one, todo))
    if errors:
        print(f"{judge}: {len(errors)} not judged — {errors[:5]}")
    return done


# ---------- validation ----------


def validate(pair: tuple[str, str]) -> dict[str, Any]:
    items = {it["id"]: it for it in read(JUDGE / "items.json")["items"]}
    manual = read(JUDGE / "manual.json") if (JUDGE / "manual.json").exists() else {}
    out: dict[str, Any] = {}
    verdicts = {j: read(JUDGE / f"{j}.json") for j in pair if (JUDGE / f"{j}.json").exists()}
    for judge, v in verdicts.items():
        decoys = [i for i in items.values() if i["decoy"] and i["id"] in v]
        caught = [i for i in decoys if v[i["id"]]["who"] == "other"]
        checked = [k for k in manual if k in v]
        agree = [k for k in checked if v[k]["who"] == manual[k]["who"]]
        out[judge] = {
            "decoys": len(decoys), "decoys_caught": len(caught), "decoy_rate": round(len(caught) / max(1, len(decoys)), 3),
            "decoys_missed": [i["id"] for i in decoys if i not in caught],
            "manual_checked": len(checked), "manual_agree": len(agree), "manual_rate": round(len(agree) / max(1, len(checked)), 3),
            "manual_disagree": [{"id": k, "judge": v[k]["who"], "manual": manual[k]["who"], "reason": v[k]["who_reason"]} for k in checked if k not in agree],
            "passes": len(caught) / max(1, len(decoys)) >= 0.9 and len(agree) / max(1, len(checked)) >= 0.9,
            "usd": round(sum(x.get("usd", 0) for x in v.values()), 4),
        }
    if len(verdicts) == 2:
        a, b = (verdicts[j] for j in pair)
        both = [k for k in a if k in b and not items[k]["decoy"]]
        out["who_agreement"] = round(sum(a[k]["who"] == b[k]["who"] for k in both) / max(1, len(both)), 3)
        out["who_disagree"] = [k for k in both if a[k]["who"] != b[k]["who"]]

        def per_item(v, k, field, key):
            return {x["id"]: x[key] for x in v[k].get(field, [])}
        sample = random.Random(SEED + 1).sample(both, k=max(1, round(len(both) * 0.3)))
        claim_pairs = [(per_item(a, k, "claims", "verdict"), per_item(b, k, "claims", "verdict")) for k in sample]
        clue_pairs = [(per_item(a, k, "clues", "present"), per_item(b, k, "clues", "present")) for k in sample]
        claim_n = sum(len(set(x) & set(y)) for x, y in claim_pairs)
        clue_n = sum(len(set(x) & set(y)) for x, y in clue_pairs)
        out["sample_30pct"] = {
            "items": len(sample),
            "claim_agreement": round(sum(x[i] == y[i] for x, y in claim_pairs for i in set(x) & set(y)) / max(1, claim_n), 3),
            "clue_agreement": round(sum(x[i] == y[i] for x, y in clue_pairs for i in set(x) & set(y)) / max(1, clue_n), 3),
        }
    return out


def _rate(hits: int, n: int) -> float | None:
    return round(hits / n, 3) if n else None


def validate_v2(judges: list[str]) -> dict[str, Any]:
    """Every bar of BARS_V2 per judge, the cross-company pairs, and the choice by the rule fixed before the run:
    both judges of a pair pass the "who" bars → the cheapest such pair; its primary judge (all claims and clues) is
    the cheaper one that also passes the claim and clue bars."""
    items = {it["id"]: it for it in read(JUDGE_V2 / "items.json")["items"]}
    manual = {k: v for k, v in read(JUDGE_V2 / "manual.json").items() if not k.startswith("_")}
    ref = {k: v for k, v in read(JUDGE_V2 / "manual-claims.json").items() if not k.startswith("_")}
    verdicts = {j: read(JUDGE_V2 / f"{j}.json") for j in judges if (JUDGE_V2 / f"{j}.json").exists()}
    out: dict[str, Any] = {"bars": BARS_V2, "judges": {}, "pairs": {}}
    misassigned = {"other", "mixed"}

    def three(who: str) -> str:
        return "misassigned" if who in misassigned else who

    for judge, v in verdicts.items():
        decoys = [i for i in items.values() if i["decoy"]]
        by_level = {lvl: [i for i in decoys if i["difficulty"] == lvl] for lvl in ("easy", "hard")}
        real = [k for k in manual if k in v]
        target = [k for k in real if manual[k]["who"] == "target"]
        other = [k for k in real if manual[k]["who"] != "target"]
        row: dict[str, Any] = {
            "judged": len(v), "usd": round(sum(x.get("usd", 0) for x in v.values()), 4),
            "decoys_other": _rate(sum(v[i["id"]]["who"] == "other" for i in decoys), len(decoys)),
            "decoys_by_level": {lvl: f"{sum(v[i['id']]['who'] == 'other' for i in ds)}/{len(ds)}" for lvl, ds in by_level.items()},
            "decoys_misassigned_ref": _rate(sum(v[i["id"]]["who"] in misassigned for i in decoys), len(decoys)),
            "decoys_missed": [{"id": i["id"], "who": v[i["id"]]["who"], "reason": v[i["id"]]["who_reason"]} for i in decoys if v[i["id"]]["who"] != "other"],
            "manual_who_4way": _rate(sum(v[k]["who"] == manual[k]["who"] for k in real), len(real)),
            "manual_who_3way_ref": _rate(sum(three(v[k]["who"]) == three(manual[k]["who"]) for k in real), len(real)),
            "target_kept": f"{sum(v[k]['who'] == 'target' for k in target)}/{len(target)}",
            "other_caught": f"{sum(v[k]['who'] in misassigned for k in other)}/{len(other)}",
            "manual_disagree": [{"id": k, "judge": v[k]["who"], "manual": manual[k]["who"], "reason": v[k]["who_reason"]} for k in real if v[k]["who"] != manual[k]["who"]],
        }
        n = agree = c_ref = c_hit = c_judge = 0
        clue_n = clue_agree = 0
        for k, r in ref.items():
            if k not in v:
                continue
            got = {c["id"]: c["verdict"] for c in v[k].get("claims", [])}
            for cid, want in r["claims"].items():
                if cid in r["uncertain_claims"] or cid not in got:
                    continue
                n += 1
                agree += got[cid] == want
                c_ref += want == "contradict"
                c_judge += got[cid] == "contradict"
                c_hit += want == "contradict" and got[cid] == "contradict"
            gclue = {c["id"]: c["present"] for c in v[k].get("clues", [])}
            for cid, want in r["clues"].items():
                if cid in r["uncertain_clues"] or cid not in gclue:
                    continue
                clue_n += 1
                clue_agree += gclue[cid] == want
        row |= {"claims_n": n, "claims_3way": _rate(agree, n), "contradict_recall": _rate(c_hit, c_ref),
                "contradict_precision": _rate(c_hit, c_judge), "contradict_counts": f"ref {c_ref}, judge {c_judge}, both {c_hit}",
                "clues_n": clue_n, "clues": _rate(clue_agree, clue_n)}
        row["who_pass"] = all((row[b] or 0) >= BARS_V2[b] for b in ("decoys_other", "manual_who_4way"))
        row["claims_clues_pass"] = all((row[b] or 0) >= BARS_V2[b] for b in ("claims_3way", "contradict_recall", "contradict_precision", "clues"))
        out["judges"][judge] = row

    for a in verdicts:
        for b in verdicts:
            if COMPANY[a] != "anthropic" or COMPANY[b] != "openai":
                continue
            va, vb = verdicts[a], verdicts[b]
            real = [k for k in items if not items[k]["decoy"] and k in va and k in vb]
            claim_pairs = [({c["id"]: c["verdict"] for c in va[k]["claims"]}, {c["id"]: c["verdict"] for c in vb[k]["claims"]}) for k in real]
            clue_pairs = [({c["id"]: c["present"] for c in va[k]["clues"]}, {c["id"]: c["present"] for c in vb[k]["clues"]}) for k in real]
            cn = sum(len(set(x) & set(y)) for x, y in claim_pairs)
            ln = sum(len(set(x) & set(y)) for x, y in clue_pairs)
            out["pairs"][f"{a} + {b}"] = {
                "who_4way": _rate(sum(va[k]["who"] == vb[k]["who"] for k in real), len(real)),
                "who_3way": _rate(sum(three(va[k]["who"]) == three(vb[k]["who"]) for k in real), len(real)),
                "who_disagree": [k for k in real if three(va[k]["who"]) != three(vb[k]["who"])],
                "claims_3way": _rate(sum(x[i] == y[i] for x, y in claim_pairs for i in set(x) & set(y)), cn),
                "claims_contradict_binary": _rate(sum((x[i] == "contradict") == (y[i] == "contradict") for x, y in claim_pairs for i in set(x) & set(y)), cn),
                "clues": _rate(sum(x[i] == y[i] for x, y in clue_pairs for i in set(x) & set(y)), ln),
                "usd_per_item": round((out["judges"][a]["usd"] + out["judges"][b]["usd"]) / max(1, len(items)), 4),
                "both_who_pass": out["judges"][a]["who_pass"] and out["judges"][b]["who_pass"],
            }
    passing = sorted((p for p in out["pairs"].items() if p[1]["both_who_pass"]), key=lambda p: p[1]["usd_per_item"])
    if passing:
        name, _ = passing[0]
        members = sorted(name.split(" + "), key=lambda j: out["judges"][j]["usd"])
        primary = next((j for j in members if out["judges"][j]["claims_clues_pass"]), None)
        out["choice"] = {"pair": name, "primary_for_claims_and_clues": primary,
                         "note": None if primary else "neither judge of the pair passes the claim/clue bars — the user decides how the wrong-claims and clue metrics are used"}
    else:
        out["choice"] = {"pair": None, "note": "no cross-company pair passes the who bars — stop and report"}
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("items")
    i.add_argument("--v2", action="store_true")
    r = sub.add_parser("run")
    r.add_argument("judge", choices=sorted(JUDGES))
    r.add_argument("--only", nargs="*")
    r.add_argument("--cap", type=float, default=3.0)
    r.add_argument("--v2", action="store_true")
    t = sub.add_parser("third")
    t.add_argument("--cap", type=float, default=3.0)
    v = sub.add_parser("validate")
    v.add_argument("--pair", nargs=2, default=list(FIRST_PAIR))
    v2 = sub.add_parser("validate2")
    v2.add_argument("judges", nargs="+", choices=sorted(JUDGES))
    args = parser.parse_args()
    JUDGE.mkdir(parents=True, exist_ok=True)
    if args.cmd == "items" and args.v2:
        built = build_items_v2()
        (JUDGE_V2 / "items.json").write_text(dump(built), encoding="utf-8")
        print(len(built["items"]), "items,", sum(i["decoy"] for i in built["items"]), "decoys")
    elif args.cmd == "items":
        built = build_items()
        (JUDGE / "items.json").write_text(dump(built), encoding="utf-8")
        print(len(built["items"]), "items,", sum(i["decoy"] for i in built["items"]), "decoys,",
              sum(d["status"] != "ok" for d in built["descriptions"]), "final failures of", len(built["descriptions"]), "calls")
    elif args.cmd == "run":
        done = run(args.judge, set(args.only) if args.only else None, args.cap, "v2" if args.v2 else "v1")
        print(args.judge, len(done), "verdicts", f"ledger ${spent():.4f}")
    elif args.cmd == "validate2":
        report = validate_v2(args.judges)
        (JUDGE_V2 / "validation.json").write_text(dump(report), encoding="utf-8")
        print(dump(report))
    elif args.cmd == "third":
        report = validate(FIRST_PAIR)
        disagree = set(report.get("who_disagree", []))
        done = run(THIRD, disagree, args.cap) if disagree else {}
        print(THIRD, len(disagree), "disagreements judged", f"ledger ${spent():.4f}", len(done))
    else:
        report = validate(tuple(args.pair))
        (JUDGE / "validation.json").write_text(dump(report), encoding="utf-8")
        print(dump(report))


if __name__ == "__main__":
    main()
