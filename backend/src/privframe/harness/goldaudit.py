"""Independent checks of an evaluation set's answers (docs/design/21 §4.6). Paid: frames of the evaluation
videos and the situation cards go to a model of ANOTHER family than the pipeline's (OpenAI), which is shown
neither the system's output nor the answers.

What this is for: the answer boxes were drawn by the pipeline's own detectors and judged by the pipeline's own
vision model, and the legal answers were written by a model of the analyst's family. A second, unrelated look
says where to look again. It never changes an answer: a difference is a place for a person (or me) to open the
original frame or the original text.

    uv run --no-sync --group models python -m privframe.harness.goldaudit frames privframe-rag-v1 --per-item 15
    uv run --no-sync --group models python -m privframe.harness.goldaudit cues privframe-rag-v1
    uv run --no-sync --group models python -m privframe.harness.goldaudit legal privframe-rag-v1 --pack <yaml>
    uv run --no-sync --group models python -m privframe.harness.goldaudit legal privframe-rag-v1 --pack <yaml> --variants
    uv run --no-sync --group models python -m privframe.harness.goldaudit facts privframe-rag-v1 --pack <yaml>

Results go to data/evalruns/<set>/audit/<check>.json with the token use.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import yaml

from privframe.core.infra.settings import ROOT, CoreSettings
from privframe.harness.prompts import AUDIT_CUE_PROMPT as CUE_PROMPT
from privframe.harness.prompts import AUDIT_FACTS_PROMPT as FACTS_PROMPT
from privframe.harness.prompts import AUDIT_FRAME_PROMPT as FRAME_PROMPT
from privframe.harness.prompts import AUDIT_LEGAL_BLIND_PROMPT as LEGAL_BLIND_PROMPT
from privframe.harness.prompts import AUDIT_LEGAL_PROMPT as LEGAL_PROMPT  # §5.4
from privframe.harness.prompts import AUDIT_LEGAL_REVIEW_PROMPT as LEGAL_REVIEW_PROMPT
from privframe.service import goldset
from privframe.service.partcheck import frames as read_frames

MODEL, PRICE_IN, PRICE_OUT = "gpt-5.4", 2.5, 15.0  # USD per 1M tokens (configs/pipeline/catalog.yaml lists the same model at this price)
LONG_EDGE = 1568


def _key() -> str:
    """The OpenAI key from the environment or the repository's .env (it is not one of the service's settings)."""
    value = os.environ.get("OPENAI_API_KEY", "")
    if not value and (ROOT / ".env").exists():
        for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
            if line.startswith("OPENAI_API_KEY="):
                value = line.split("=", 1)[1].strip().strip("\"'")
    if not value:
        raise SystemExit("OPENAI_API_KEY가 없습니다 (.env).")
    return value


def _jpeg(image: np.ndarray) -> str:
    height, width = image.shape[:2]
    scale = min(1.0, LONG_EDGE / max(width, height))
    if scale < 1:
        image = cv2.resize(image, (round(width * scale), round(height * scale)), interpolation=cv2.INTER_AREA)
    return base64.b64encode(cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()).decode()


def ask(prompt: str, images: list[np.ndarray], spent: dict[str, int], model: str = MODEL, max_tokens: int = 4000, raw: Path | None = None, effort: str | None = None) -> dict[str, Any]:
    """One call. The reply is one JSON object. `raw`, when given, gets one line per call: the whole input text, the
    reply as written and its usage (design 38 B4). The reading of the reply is the same. `effort` sets the reasoning
    effort; without it the request is the one the earlier judges were measured with (no reasoning_effort sent)."""
    content: list[dict[str, Any]] = [{"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{_jpeg(image)}"}} for image in images]
    content.append({"type": "text", "text": prompt})
    body = {"model": model, "messages": [{"role": "user", "content": content}], "response_format": {"type": "json_object"}, "max_completion_tokens": max_tokens}
    if effort is not None:
        body["reasoning_effort"] = effort
    request = urllib.request.Request("https://api.openai.com/v1/chat/completions", data=json.dumps(body).encode(), headers={"Authorization": f"Bearer {_key()}", "Content-Type": "application/json"})
    last: Exception | None = None
    for attempt in range(5):
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                reply = json.loads(response.read())
            break
        except Exception as error:  # noqa: BLE001 — a network error is retried, then reported without the key
            last = error
            # judges run several calls at once: a rate limit or a busy server is waited out, not retried at once
            headers = getattr(error, "headers", None)
            wait = headers.get("Retry-After") if headers is not None else None
            if attempt < 4:
                time.sleep(min(60.0, float(wait)) if wait and str(wait).replace(".", "", 1).isdigit() else 2.0 * 2**attempt)
    else:
        raise RuntimeError(f"OpenAI 호출 실패: {type(last).__name__}")
    usage = reply.get("usage") or {}
    spent["in"] += int(usage.get("prompt_tokens") or 0)
    spent["out"] += int(usage.get("completion_tokens") or 0)
    text = reply["choices"][0]["message"]["content"] or "{}"
    if raw is not None:
        row = {"at": time.time(), "model": model, "effort": effort, "maxTokens": max_tokens, "images": len(images), "prompt": prompt, "reply": text, "finish": reply["choices"][0].get("finish_reason"), "usage": usage}
        with raw.open("a", encoding="utf-8") as out:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
    return json.loads(text)


def usd(spent: dict[str, int]) -> float:
    return round(spent["in"] * PRICE_IN / 1e6 + spent["out"] * PRICE_OUT / 1e6, 3)


def _set(name: str) -> tuple[Path, dict[str, Any], Path, Path]:
    settings = CoreSettings()
    set_dir = ROOT / "evalsets" / name
    index = yaml.safe_load((set_dir / "dataset.yaml").read_text(encoding="utf-8"))
    out = settings.data_dir / "evalruns" / name / "audit"
    out.mkdir(parents=True, exist_ok=True)
    return set_dir, index, settings.data_dir / "datasets" / name / "videos", out


def frames(args: argparse.Namespace) -> int:
    """Counts of people, visible faces and plates on frames spread over each item, from the picture alone,
    against the counts the answers have on those frames."""
    set_dir, index, videos, out = _set(args.set)
    spent, rows = {"in": 0, "out": 0}, []
    for item in index["items"]:
        gold = goldset.load(set_dir / item["id"], goldset.load_rules(set_dir))
        answered = sorted({b.frame for b in gold.boxes})
        picks = [answered[round(i * (len(answered) - 1) / max(args.per_item - 1, 1))] for i in range(args.per_item)] if len(answered) > args.per_item else answered
        images = dict(read_frames(videos / item["video"]["file"], set(picks)))
        people = gold.person_ids

        def one(frame: int, item_id: str = item["id"], gold: goldset.Gold = gold, people: set[str] = people, images: dict[int, np.ndarray] = images) -> dict[str, Any]:
            seen = ask(FRAME_PROMPT, [images[frame]], spent, args.model)
            here = [b for b in gold.boxes if b.frame == frame]
            answer = {
                "people": len({b.target for b in here if b.target in people and b.scope in ("face", "full_body")}),
                "faces": len({b.target for b in here if b.scope == "face" and b.visible}),
                "plates": len({b.target for b in here if b.scope == "object" and b.visible}),
            }
            real = [p for p in seen.get("people") or [] if not p.get("printed_or_on_screen")]
            model = {
                "people": len([p for p in real if not p.get("mostly_hidden")]), "peopleWithHidden": len(real),
                "faces": len([p for p in real if p.get("face_visible")]), "plates": len([p for p in seen.get("plates") or [] if p.get("readable")]),
                "platesAny": len(seen.get("plates") or []), "printed": len([p for p in seen.get("people") or [] if p.get("printed_or_on_screen")]),
            }
            differs = [k for k in ("faces", "plates") if model[k] != answer[k]] + (["people"] if not (model["people"] <= answer["people"] <= model["peopleWithHidden"]) and gold.person_ids and any(b.scope == "full_body" for b in gold.boxes) else [])
            return {"item": item_id, "frame": frame, "answer": answer, "model": model, "differs": differs, "seen": seen}

        with ThreadPoolExecutor(max_workers=6) as pool:
            rows += list(pool.map(one, picks))
        print(f"  {item['id']}: {len(picks)}프레임 · 다른 곳 {sum(1 for r in rows if r['item'] == item['id'] and r['differs'])} · ${usd(spent):.2f}", flush=True)
    (out / "frames.json").write_text(json.dumps({"model": args.model, "spent": spent, "usd": usd(spent), "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    for row in rows:
        if row["differs"]:
            print(f"    다시 볼 곳: {row['item']} {row['frame']}번 프레임 · {', '.join(row['differs'])} · 정답 {row['answer']} · 본 것 {row['model']}")
    print(f"프레임 {len(rows)}장 · 다른 곳 {sum(1 for r in rows if r['differs'])}장 · 비용 ${usd(spent):.2f} → {out / 'frames.json'}")
    return 0


def cues(args: argparse.Namespace) -> int:
    """What is left of each person's appearance with the face covered, described from crops alone."""
    set_dir, index, videos, out = _set(args.set)
    spent, rows = {"in": 0, "out": 0}, []
    for item in index["items"]:
        gold = goldset.load(set_dir / item["id"], goldset.load_rules(set_dir))
        wanted: dict[str, list[goldset.GoldBox]] = {}
        for person in sorted(gold.person_ids):
            boxes = [b for b in gold.boxes if b.target == person and b.scope == "full_body" and b.visible]
            if boxes:
                wanted[person] = [boxes[round(i * (len(boxes) - 1) / 2)] for i in range(3)] if len(boxes) >= 3 else boxes
        if not wanted:
            continue
        images = dict(read_frames(videos / item["video"]["file"], {b.frame for boxes in wanted.values() for b in boxes}))
        for person, boxes in wanted.items():
            crops = []
            for b in boxes:
                image = images[b.frame]
                mx, my = int(b.w * 0.08), int(b.h * 0.08)
                crops.append(image[max(0, b.y - my) : b.y + b.h + my, max(0, b.x - mx) : b.x + b.w + mx])
            rows.append({"item": item["id"], "person": person, "frames": [b.frame for b in boxes], "seen": ask(CUE_PROMPT, crops, spent, args.model)})
            print(f"  {item['id']} {person}: 눈에 띄는 특징 {[f.get('description') for f in rows[-1]['seen'].get('features') or [] if f.get('stands_out')]}", flush=True)
    (out / "cues.json").write_text(json.dumps({"model": args.model, "spent": spent, "usd": usd(spent), "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"인물 {len(rows)}명 · 비용 ${usd(spent):.2f} → {out / 'cues.json'}")
    return 0


def _texts(pack: dict[str, Any], item_id: str) -> list[str]:
    corpus = CoreSettings().data_dir / "corpus" / "docs"
    texts = []
    for doc_id, units in (pack.get(item_id) or {}).items():
        document = json.loads((corpus / f"{doc_id}.json").read_text(encoding="utf-8"))
        for unit in document["units"]:
            if unit["unit_id"] in units or unit["label"] in units:
                texts.append(f"■ {document['record'].get('citation') or document['record']['title']} {unit['label']}\n{unit['text'][:6000]}")
    return texts


def _targets(card: dict[str, Any]) -> list[str]:
    return [f"- {p['id']}: {p.get('name', '')}. {p.get('desc', '')}" for p in card.get("persons") or []] + [f"- {o['id']}: {o.get('name', '')} (번호판 {o.get('plate')})" for o in card.get("objects") or [] if o.get("plate")]


def _situation(gold: goldset.Gold) -> str:
    """What the user states and who is on screen, as a variant states it (a hidden fact left out and said to be
    unconfirmed). Nothing of the answers: no decision, no legal note, no evaluation note of the card."""
    card, hide = gold.card, set((gold.variant or {}).get("hide") or [])
    stated = [text for name, text in ((card.get("system_input") or {}).get("facts") or {}).items() if name not in hide] + ([gold.variant["unknownNote"]] if hide else [])
    facts = "\n".join(f"- {text}" for text in stated)
    return f"[상황]\n요청: {card.get('initial_request')}\n{facts}\n\n[대상]\n" + "\n".join(_targets(card))


def legal(args: argparse.Namespace) -> int:
    """Per-target decisions made from the card and a pack of original texts, with no role given to any text.
    With --variants: the same for every variant of every item (the card as the variant states it; a hidden fact
    is left out and said to be unconfirmed)."""
    set_dir, index, _, out = _set(args.set)
    pack = yaml.safe_load(Path(args.pack).read_text(encoding="utf-8"))
    spent, rows = {"in": 0, "out": 0}, []
    for item in index["items"]:
        names = [str(v["id"]) for v in goldset.variants(set_dir / item["id"])] if args.variants else [None]
        texts = _texts(pack, item["id"])
        for variant in names:
            gold = goldset.load(set_dir / item["id"], goldset.load_rules(set_dir), variant)
            prompt = f"{LEGAL_PROMPT}\n\n{_situation(gold)}\n\n[근거 자료]\n" + "\n\n".join(texts)
            seen = ask(prompt, [], spent, args.model)
            mine = {d.target: ("keep" if d.label == "must_keep" else {"face": "mask_face", "full_body": "mask_whole_body", "object": "mask_plate"}.get(d.scope or "", "mask") + ("" if d.scope_fixed or d.label != "must_mask" else "+")) for d in gold.decisions if d.label in ("must_keep", "must_mask")}
            theirs = {str(d.get("target")): str(d.get("decision")) for d in seen.get("decisions") or []}
            differs = [t for t, answer in mine.items() if not (theirs.get(t) == answer.rstrip("+") or (answer.endswith("+") and str(theirs.get(t, "")).startswith("mask")))]
            name = item["id"] + (f"@{variant}" if variant else "")
            rows.append({"item": item["id"], "variant": variant, "answer": mine, "model": theirs, "differs": differs, "seen": seen, "texts": len(texts)})
            print(f"  {name}: 정답 {mine}\n         본 것 {theirs}  → 다른 곳 {differs or '없음'}", flush=True)
    where = out / ("legal-variants.json" if args.variants else "legal.json")
    where.write_text(json.dumps({"model": args.model, "spent": spent, "usd": usd(spent), "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(rows)}건 · 비용 ${usd(spent):.2f} → {where}")
    return 0


def draft_of(directory: Path, variant: str, drafted_file: Path | None = None) -> dict[str, Any]:
    """The answers under review for one variant: every target's decision (the item's decisions with the
    variant's laid over them) and the variant's legal answers as drafted (variants_legal.yaml, or the given copy
    of an earlier draft)."""
    base = yaml.safe_load((directory / "gold_decision.yaml").read_text(encoding="utf-8")).get("decisions") or []
    spec = next(v for v in goldset.variants(directory) if str(v.get("id")) == variant)
    moved = {str(d["target"]): d for d in spec.get("decisions") or []}
    keys = ("target", "label", "scope", "scope_any", "note")
    decisions = [{k: d[k] for k in keys if k in d} for d in [moved.get(str(b["target"]), b) for b in base]]
    drafted = yaml.safe_load((drafted_file or directory / goldset.VARIANTS_LEGAL).read_text(encoding="utf-8"))
    legal = next(v for v in drafted.get("variants") or [] if str(v.get("id")) == variant)
    issue_keys = ("id", "question", "note", "status", "raise", "decides", "required", "required_any")
    return {
        "decisions": decisions,
        "issues": [{k: i[k] for k in issue_keys if k in i} for i in legal.get("issues") or []],
        "evidence": [{k: e[k] for k in ("id", "role", "issues", "required_any", "why") if k in e} for e in legal.get("evidence") or []],
        "supporting": legal.get("supporting") or [],
        "wrong": legal.get("wrong") or [],
        "traps": legal.get("traps") or [],
        "wrong_conclusion": legal.get("wrong_conclusion") or [],
    }


def blind_prompt(gold: goldset.Gold, texts: list[str]) -> str:
    return f"{LEGAL_BLIND_PROMPT}\n\n{_situation(gold)}\n\n[근거 자료]\n" + "\n\n".join(texts)


def review_prompt(gold: goldset.Gold, texts: list[str], draft: dict[str, Any]) -> str:
    shown = yaml.safe_dump(draft, allow_unicode=True, sort_keys=False, width=200)
    return f"{LEGAL_REVIEW_PROMPT}\n\n{_situation(gold)}\n\n[정답 초안]\n{shown}\n[근거 자료]\n" + "\n\n".join(texts)


def _variant_checks(args: argparse.Namespace, stage: str) -> int:
    """Design 29 §29.9: the two stages of the cross-check of the variants' legal answers. `blind` judges every
    variant from the card and the texts alone; `review` reads the draft (decisions and legal answers) against the
    same texts. A call is not started when the spend so far plus the mean cost of a call would pass --max-usd."""
    set_dir, index, _, out = _set(args.set)
    where = out / (getattr(args, "out", None) or f"legal-variants-{stage}.json")
    if where.exists():  # before any call: a check's record is never overwritten
        raise SystemExit(f"{where}가 이미 있습니다. 다른 이름을 --out 으로 주세요(지난 점검의 기록은 덮어쓰지 않는다).")
    pack = yaml.safe_load(Path(args.pack).read_text(encoding="utf-8"))
    spent, rows, stopped = {"in": 0, "out": 0}, [], []
    every = [(item["id"], str(spec["id"])) for item in index["items"] for spec in goldset.variants(set_dir / item["id"])]
    order = [tuple(name.split("@", 1)) for name in getattr(args, "only", None) or []] or every  # --only: these, in this order
    for item_id, variant in order:
        name = f"{item_id}@{variant}"
        mean = usd(spent) / len(rows) if rows else 0.0
        if usd(spent) + mean > args.max_usd:
            stopped.append(name)
            continue
        texts = _texts(pack, item_id)
        gold = goldset.load(set_dir / item_id, goldset.load_rules(set_dir), variant)
        drafts = getattr(args, "draft_dir", None)  # --draft-dir: review an earlier draft kept as <item>.yaml
        prompt = blind_prompt(gold, texts) if stage == "blind" else review_prompt(gold, texts, draft_of(set_dir / item_id, variant, Path(drafts) / f"{item_id}.yaml" if drafts else None))
        before = usd(spent)
        try:
            seen, error = ask(prompt, [], spent, args.model, max_tokens=16000), None
        except Exception as failure:  # noqa: BLE001 - one failed call leaves the others
            seen, error = {}, f"{type(failure).__name__}: {failure}"
        rows.append({"item": item_id, "variant": variant, "seen": seen, "error": error, "texts": len(texts), "usd": round(usd(spent) - before, 4)})
        print(f"  {name}: {'실패 ' + error if error else '받음'} · ${usd(spent) - before:.3f} (누적 ${usd(spent):.2f})", flush=True)
    where.write_text(json.dumps({"model": args.model, "stage": stage, "pack": str(args.pack), "draft": getattr(args, "draft_dir", None), "spent": spent, "usd": usd(spent), "stopped": stopped, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(rows)}건" + (f" · 상한으로 멈춤 {stopped}" if stopped else "") + f" · 비용 ${usd(spent):.2f} → {where}")
    return 0


def legal_blind(args: argparse.Namespace) -> int:
    """Stage 1: every variant judged from the card and the texts alone, with no answer shown."""
    return _variant_checks(args, "blind")


def legal_review(args: argparse.Namespace) -> int:
    """Stage 2: the drafted answers of every variant read against the texts, neither to defend nor to oppose them."""
    return _variant_checks(args, "review")


def facts(args: argparse.Namespace) -> int:
    """Which of the card's facts a decision can turn on, read from the card and the original texts alone,
    against the list the answers have (gold_interaction.yaml `decision_facts`)."""
    set_dir, index, _, out = _set(args.set)
    pack = yaml.safe_load(Path(args.pack).read_text(encoding="utf-8"))
    spent, rows = {"in": 0, "out": 0}, []
    for item in index["items"]:
        gold = goldset.load(set_dir / item["id"], goldset.load_rules(set_dir))
        card = gold.card
        stated = (card.get("system_input") or {}).get("facts") or {}
        listed = "\n".join(f"- {name}: {text}" for name, text in stated.items())
        prompt = f"{FACTS_PROMPT}\n\n[상황의 사실]\n요청: {card.get('initial_request')}\n{listed}\n\n[대상]\n" + "\n".join(_targets(card)) + "\n\n[근거 자료]\n" + "\n\n".join(_texts(pack, item["id"]))
        seen = ask(prompt, [], spent, args.model)
        theirs = {str(f.get("name")) for f in seen.get("facts") or [] if f.get("decisive")}
        mine, _ = gold.decision_facts()
        differs = sorted((mine ^ theirs) & set(stated))
        rows.append({"item": item["id"], "answer": sorted(mine), "model": sorted(theirs), "differs": differs, "seen": seen})
        print(f"  {item['id']}: 정답 {sorted(mine)}\n       본 것 {sorted(theirs)}  → 다른 곳 {differs or '없음'}", flush=True)
    (out / "facts.json").write_text(json.dumps({"model": args.model, "spent": spent, "usd": usd(spent), "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"항목 {len(rows)}건 · 비용 ${usd(spent):.2f} → {out / 'facts.json'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name, function in (("frames", frames), ("cues", cues), ("legal", legal), ("facts", facts), ("legal-blind", legal_blind), ("legal-review", legal_review)):
        sub = commands.add_parser(name, help=(function.__doc__ or "").splitlines()[0])
        sub.add_argument("set")
        sub.add_argument("--model", default=MODEL)
        if name == "frames":
            sub.add_argument("--per-item", type=int, default=15)
        if name in ("legal", "facts", "legal-blind", "legal-review"):
            sub.add_argument("--pack", required=True, help="항목별로 줄 원문: {항목: {문서 ID: [단위 ID 또는 표제]}}")
        if name in ("legal-blind", "legal-review"):
            sub.add_argument("--max-usd", type=float, required=True, help="쓴 돈에 호출 한 번의 평균을 더해 이 값을 넘으면 다음 호출을 하지 않는다")
            sub.add_argument("--only", nargs="+", help="이 변형들만, 적은 순서대로 (예: R03@V2 R02@V1)")
            sub.add_argument("--out", help="결과 파일 이름 (기본 legal-variants-<단계>.json, 이미 있으면 멈춘다)")
        if name == "legal-review":
            sub.add_argument("--draft-dir", help="검토할 초안의 사본 폴더(<항목>.yaml). 없으면 지금의 variants_legal.yaml")
        if name == "legal":
            sub.add_argument("--variants", action="store_true", help="항목의 변형(variants.yaml)마다 점검한다")
        sub.set_defaults(run=function)
    args = parser.parse_args(argv)
    return int(args.run(args))


if __name__ == "__main__":
    sys.exit(main())
