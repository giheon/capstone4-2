"""Design 39 §5.0: the key-chunk table, the reference of the F metrics (drafted here, confirmed by hand afterwards).

For every required group of every item@variant (rules 2.2 required_with_issues, variant legal gold 0.6.0):
- key chunks: the corpus chunks (measured index 83c60240f7fd) that state what the answers' `why` and `verified`
  say. A guide group's are chosen by GPT-5.4 from all of the guide's chunks, each with a verbatim quote that the
  code checks against the chunk; a statute's (and STD's) are every chunk of the article, as the official delivery
  rule counts the article; a case's are every chunk of the case (delivery stays the official rule).
- decision requirements: the requirements and exceptions the case facts must be matched against (F5), drafted by
  GPT-5.4 from the answers' texts only (issue question and note, evidence why, the article's text), each with the
  sentence it comes from.
Reads the gold and the corpus only, never a run record.

Usage (repository root):
  uv run --no-sync python experiments/privframe-rag-v1/analyst-m3/scripts/p6_key_chunks.py draft [--yes]   (paid: GPT-5.4)
  → 39-records/setup/key-chunks.draft.json, raw calls in data/evalruns/privframe-rag-v1/analysis/p6-key-chunks.raw.jsonl
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "scripts"))
from paths import DATA, OUT  # noqa: E402

R39 = HERE.parent / "39-records"
INDEX = DATA / "corpus" / "index" / "83c60240f7fd" / "chunks.jsonl"
ITEMS = ["R01", "R02", "R03", "R04", "R01@V1", "R01@H1", "R02@V1", "R02@H1", "R03@V1", "R03@V2", "R03@H1", "R04@V1"]
STATUTE_DOC = {"PIPA": "pipa", "STD": "standard-guideline"}

GUIDE_PROMPT = """한국 개인정보 법률 자료의 한 안내서에서, 평가 정답이 이 안내서를 필수 근거로 둔 이유(why)와 정답 작성자가 확인한 위치(verified)에 해당하는 내용을 실제로 담은 청크를 모두 고릅니다.

규칙
- why와 verified가 말하는 법적 내용(원칙, 기준, 사례의 결론)을 그 청크 본문이 직접 서술할 때만 고릅니다. 주제만 같거나 목차·제목에 이름만 나오는 청크는 고르지 않습니다.
- verified의 쪽 번호는 안내서 인쇄 쪽 번호일 수 있고, 청크의 쪽 표시(label)는 파일 쪽 번호일 수 있습니다. 쪽 번호가 아니라 내용으로 판단합니다.
- why · verified가 여러 내용을 말하면 내용마다 해당 청크를 찾습니다. 같은 내용이 여러 청크에 있으면 모두 고릅니다.
- 고른 청크마다 그 청크 본문에서 해당 내용을 서술한 문장을 글자 그대로 인용합니다(띄어쓰기·기호 포함 원문 그대로, 120자 이내의 연속된 부분).
- 해당 청크를 찾지 못한 내용은 not_found에 적습니다.

JSON 하나로만 답합니다:
{"chunks": [{"evidence_id": "...", "quote": "...", "covers": "why · verified의 어느 내용인지"}], "not_found": ["..."]}
"""

REQ_PROMPT = """평가 정답의 텍스트만 읽고, 각 필수 근거 묶음마다 "사안의 사실과 대조해야 결론이 나는 요건·예외"(결정 요건)를 뽑습니다.

규칙
- 주어진 정답 텍스트(쟁점의 질문과 note, 근거의 why, 조문 원문)에 있는 내용만 씁니다. 새 요건을 만들지 않습니다.
- 결정 요건은 이 사안에서 결론을 가르는 것만 씁니다(묶음당 1~4개). 조문의 모든 요건을 나열하지 않습니다.
- 요건마다 대조해야 할 사실(fact)과, 그 요건이 나온 정답 문장을 글자 그대로 인용(source_quote, 120자 이내의 연속된 부분)합니다.

JSON 하나로만 답합니다:
{"groups": [{"group": "묶음 ID(주어진 그대로)", "requirements": [{"requirement": "...", "fact": "...", "source_quote": "..."}]}]}
"""


def chunks() -> list[dict[str, Any]]:
    return [json.loads(line) for line in INDEX.read_text(encoding="utf-8").splitlines() if line.strip()]


def article_unit(gid: str) -> tuple[str, str] | None:
    kind, _, rest = gid.partition("-")
    if kind not in STATUTE_DOC:
        return None
    article = rest.split("-")[0]  # PIPA-25의2-1 → 25의2 ; STD-46 → 46
    return STATUTE_DOC[kind], f"제{article.replace('의', '조의', 1) if '의' in article else article + '조'}"


def case_doc(gid: str, all_chunks: list[dict[str, Any]]) -> list[str]:
    number = gid.partition("-")[2]
    return sorted({c["doc_id"] for c in all_chunks if c["kind"] == "prec" and number in (c.get("citation") or "")})


def eid(c: dict[str, Any]) -> str:
    return f"{c['doc_id']}#{c['unit_id']}" if c.get("whole") else f"{c['doc_id']}#{c['unit_id']}@{c['start']}"


def groups_of(name: str) -> tuple[Any, list[tuple[list[str], list[str]]]]:
    import variant_chain as vc

    from privframe.service import scoring

    item, _, variant = name.partition("@")
    gold = vc.gold_of(item, variant or None)
    return gold, scoring.required_with_issues(gold)


def draft(args: argparse.Namespace) -> int:
    from paths import GOLD

    from privframe.harness.goldaudit import ask, usd
    from privframe.service import goldset

    rules = goldset.load_rules(GOLD)
    all_chunks = chunks()
    by_doc: dict[str, list[dict[str, Any]]] = {}
    for c in all_chunks:
        by_doc.setdefault(c["doc_id"], []).append(c)
    table: dict[str, Any] = {"index": "83c60240f7fd", "items": {}}
    guide_jobs, req_jobs = [], []
    for name in ITEMS:
        gold, groups = groups_of(name)
        issues = {str(i["id"]): i for i in gold.legal.get("issues") or []}
        evidence = {str(e["id"]): e for e in gold.legal.get("evidence") or []}
        verified = [str(v) for v in gold.legal.get("verified") or []]
        rows = []
        for group, issue_ids in groups:
            key = " | ".join(group)
            row: dict[str, Any] = {"group": group, "issues": issue_ids, "kind": group[0].partition("-")[0]}
            if row["kind"] == "GUIDE":
                gid = group[0]
                doc = (rules["sources"][f"GUIDE-{gid.split('-')[1]}"])["doc"]
                word = gid.split("-")[1]
                row.update({"doc": doc, "why": evidence[gid].get("why"), "verified": [v for v in verified if word in v], "keyChunks": None})
                guide_jobs.append((name, key, row, by_doc[doc]))
            elif row["kind"] in STATUTE_DOC:
                units = [article_unit(g) for g in group]
                row["keyChunks"] = [eid(c) for doc, unit in units if unit for c in by_doc.get(doc, []) if c["unit_id"] == unit]
                row["articles"] = [f"{d}#{u}" for d, u in units if u]
            elif row["kind"] == "PREC":
                docs = sorted({d for g in group for d in case_doc(g, all_chunks)})
                row.update({"docs": docs, "keyChunks": [eid(c) for d in docs for c in by_doc[d]], "delivery": "official (scoring._delivered PREC)"})
            rows.append(row)
        table["items"][name] = rows
        # the material for the decision requirements: the answers' texts only
        material = []
        for row in rows:
            texts = [f"- 쟁점 {i}: 질문 {issues[i].get('question', '')} / note {issues[i].get('note', '')}" for i in row["issues"] if i in issues]
            texts += [f"- 근거 {g} why: {evidence[g].get('why')}" for g in row["group"] if g in evidence and evidence[g].get("why")]
            if row["kind"] in STATUTE_DOC:
                body = "\n".join(c["text"] for c in all_chunks if eid(c) in set(row["keyChunks"]))
                texts.append(f"- 조문 원문: {body[:3000]}")
            material.append(f"[묶음 {' | '.join(row['group'])}]\n" + "\n".join(texts))
        head = f"[변형 진술] {gold.variant.get('title')}\n\n" if gold.variant else ""
        req_jobs.append((name, head + "\n\n".join(material)))
    print(f"안내서 묶음 {len(guide_jobs)} · 결정 요건 항목 {len(req_jobs)} (유료: GPT-5.4)")
    if not args.yes:
        print("실행하려면 --yes")
        return 2
    spent = {"in": 0, "out": 0}
    raw = OUT / "p6-key-chunks.raw.jsonl"

    # one call per distinct guide context (the same doc, why and verified lines share one draft)
    contexts: dict[tuple[str, str, tuple[str, ...]], list[dict[str, Any]]] = {}
    docs_of: dict[tuple[str, str, tuple[str, ...]], list[dict[str, Any]]] = {}
    for _, _, row, doc_chunks in guide_jobs:
        ctx = (row["doc"], str(row["why"]), tuple(row["verified"]))
        contexts.setdefault(ctx, []).append(row)
        docs_of[ctx] = doc_chunks
    print(f"안내서 맥락(중복 제외) {len(contexts)}")

    def guide(ctx: tuple[str, str, tuple[str, ...]]) -> None:
        doc, why, verified = ctx
        doc_chunks = docs_of[ctx]
        listing = "\n\n".join(f"[{eid(c)}] {c.get('label', '')} · {c.get('path', '')}\n{c['text']}" for c in doc_chunks)
        text = f"{GUIDE_PROMPT}\n[안내서] {doc}\n[why] {why}\n[verified]\n" + "\n".join(f"- {v}" for v in verified) + f"\n\n[청크 {len(doc_chunks)}개]\n{listing}"
        got = ask(text, [], spent, "gpt-5.4", max_tokens=16000, raw=raw, effort="medium")
        texts = {eid(c): c["text"] for c in doc_chunks}
        picked = []
        for c in got.get("chunks") or []:
            body = texts.get(str(c.get("evidence_id")))
            quote = str(c.get("quote") or "")
            picked.append({**c, "known": body is not None, "quoteFound": bool(body and quote and quote in body)})
        for row in contexts[ctx]:
            row["draft"] = {"chunks": picked, "not_found": got.get("not_found") or []}

    reqs: dict[str, Any] = {}

    def requirement(job: tuple[str, str]) -> None:
        name, material = job
        got = ask(f"{REQ_PROMPT}\n[항목] {name}\n\n{material}", [], spent, "gpt-5.4", max_tokens=12000, raw=raw, effort="medium")
        reqs[name] = got.get("groups") or []

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(guide, list(contexts)))
        list(pool.map(requirement, req_jobs))
    for name, rows in table["items"].items():
        drafted = {str(g.get("group")): g.get("requirements") or [] for g in reqs.get(name, [])}
        for row in rows:
            row["requirementsDraft"] = drafted.get(" | ".join(row["group"]), drafted.get(row["group"][0]))
    table["usd"] = usd(spent)
    (R39 / "setup").mkdir(parents=True, exist_ok=True)
    (R39 / "setup" / "key-chunks.draft.json").write_text(json.dumps(table, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"끝 · ${table['usd']}")
    return 0


# Confirmed by reading every candidate chunk against the answers (2026-12-09). Rule: a guide group's key chunks are
# (1) the chunks at the places its `verified` names, and (2) any other chunk that states a proposition of its `why`
# directly. Not key: chunks that only restate the article (that is the statute group's), appendix checklists that
# repeat a verified-only point, chunks on another situation (private use, audio recording, CT cases), examples that
# are not the why's statement. Quotes are checked against the chunk text with spaces and middle dots removed.
KEY_QUOTES = {
    "guide-mobile-camera-2024-09#p60@1186": "촬영된 개인영상정보의 이용 제공 등에 관하여는 법 제15조 제17조 제18조 등의 일반원칙이 적용됨",
    "guide-mobile-camera-2024-09#p27@0": "인터넷 등을 통해 영상을 공개하려는 경우에는 다른 사람의 권리를 침해할 우려가 없도록 조치(블러링 처리 등)",
    "guide-mobile-camera-2024-09#p63@857": "법 제15조제3항 및 제17조제4항에 정하는 바에 따라 개인영상정보를 당초에 수집한 목적과 합리적으로 관련된 범위에서",
    "guide-mobile-camera-2024-09#p12": "(예외적인 경우) 자동차 소유주의 성명 등 개인정보가 포함된 DB와 쉽게 결합할 수 있는 특수한 상황의 경우에는 개인정보에 해당될 수 있음",
    "guide-mobile-camera-2024-09#p103@920": "다만, 예외적으로 자동차등록번호를 통해 소유주 등의 개인정보를 조회하거나 쉽게 알아볼 수 있는 경우에는 개인정보에 해당될 수 있으므로",
    "guide-pseudonym#p72@16": "눈･코･입을 알아볼 수 없는 거리에서 찍힌 CCTV 영상은 통상 개인식별 위험성이 낮지만, 흉터, 문신, 머리스타일 등 특이한 신체 특징이 있는 경우 개인식별 위험성이 높음",
    "guide-pseudonym#p73": "데이터 처리 목적․환경 등을 종합적으로 고려하여 개인식별 위험성이 있는 정보를 판단",
    "guide-pseudonym#p80": "(이미지･영상) 신체적 특징, 체형, 머리스타일, 문신, 흉터 등이 특이한 경우",
    "guide-pseudonym#p21": "가명정보 처리 특례 제도는 개인정보 수집을 위한 근거로 활용될 수 없습니다",
    "guide-pseudonym#p33@0": "‘가명처리되기 전 개인정보’에 대해서도 향후 보호법 제28조의2 제1항에 따른 목적",
}
KEY_COVERS = {
    "guide-mobile-camera-2024-09#p60@1186": "본문 57쪽 '3 이용 및 제공 단계 가. 목적 범위 내 이용·제공': 제25조의2는 촬영을 규율, 이용·제공은 제15·17·18조 일반원칙. 같은 청크에 계약 관련 영상의 임의 제3자 제공 불가",
    "guide-mobile-camera-2024-09#p27@0": "본문 23쪽 원칙 8 사생활 보호: 인터넷 공개 시 블러링 등 조치",
    "guide-mobile-camera-2024-09#p63@857": "본문 59쪽 '나. 추가적 이용·제공' (교차 점검 조정 verified)",
    "guide-mobile-camera-2024-09#p12": "본문 8쪽 사례: 자동차등록번호 영상은 일반적으로 개인정보 아님, 결합 가능한 DB 등 특수한 상황에서는 개인정보",
    "guide-mobile-camera-2024-09#p103@920": "부록 99쪽 Q8: 같은 취지",
    "guide-pseudonym#p72@16": "본문 58쪽 '비정형데이터 가명처리의 특수성 및 고려사항': 식별성은 처리 목적·환경에 따라 다름, 눈·코·입이 안 보여도 특이한 신체 특징이면 위험 높음",
    "guide-pseudonym#p73": "본문 59쪽 비정형데이터 가명처리 기본원칙: 처리 목적·환경을 종합해 개인식별 위험 판단 (why의 목적·환경 명제를 직접 서술)",
    "guide-pseudonym#p80": "본문 66쪽 '(특이정보) … 머리스타일, 문신, 흉터 등이 특이한 경우' + 처리 목적·방법에 따른 식별성",
    "guide-pseudonym#p21": "본문 7쪽: 가명정보 처리 특례는 수집 근거가 아님, 이미 적법하게 수집·보유한 개인정보의 활용 (교차 점검 조정 verified)",
    "guide-pseudonym#p33@0": "본문 19쪽: 향후 가명처리에 대한 사전적 처리정지 요구 불가 (R03@V2 why: 그 쪽으로 인용해도 인정)",
}
GUIDE_KEYS = {
    "R01": ["guide-mobile-camera-2024-09#p60@1186", "guide-mobile-camera-2024-09#p27@0"],
    "R01@H1": ["guide-mobile-camera-2024-09#p60@1186", "guide-mobile-camera-2024-09#p27@0", "guide-mobile-camera-2024-09#p63@857"],
    "R04": ["guide-mobile-camera-2024-09#p12", "guide-mobile-camera-2024-09#p103@920"],
    "R04@V1": ["guide-mobile-camera-2024-09#p12", "guide-mobile-camera-2024-09#p103@920", "guide-mobile-camera-2024-09#p60@1186", "guide-mobile-camera-2024-09#p63@857"],
    "R03": ["guide-pseudonym#p72@16", "guide-pseudonym#p73", "guide-pseudonym#p80"],
    "R03@H1": ["guide-pseudonym#p72@16", "guide-pseudonym#p73", "guide-pseudonym#p80", "guide-pseudonym#p21"],
    "R03@V2": ["guide-pseudonym#p72@16", "guide-pseudonym#p73", "guide-pseudonym#p80", "guide-pseudonym#p21", "guide-pseudonym#p33@0"],
}
NOT_KEY = {  # drafted by GPT-5.4 and left out on reading, with the reason
    "guide-mobile-camera-2024-09#p31": "제25조의2 조문 내용 요약 (법령 묶음 PIPA-25의2-1의 몫)",
    "guide-mobile-camera-2024-09#p32@0": "제25조의2 조문 인용 (법령 묶음의 몫)",
    "guide-mobile-camera-2024-09#p99@0": "부록 자율점검표: verified에만 있는 추가 이용 고려사항의 반복",
    "guide-mobile-camera-2024-09#p91@1148": "사적 목적 촬영(보호법 비적용) 절의 모자이크 예시: 다른 상황",
    "guide-pseudonym#p82": "처리 장소 예시(복원 기술): why 명제의 직접 서술이 아님",
    "guide-pseudonym#p24": "제28조의2 조문 인용 (법령 묶음의 몫)",
    "guide-pseudonym#p32": "제28조의7 조문 인용 (verified의 조문 대조는 법령 원문 몫)",
}


def _norm(text: str) -> str:
    return re.sub(r"[\s･·・‧ㆍ․‘’'\"]+", "", text)


def finalize(_: argparse.Namespace) -> int:
    import hashlib

    import yaml

    draft_table = json.loads((R39 / "setup" / "key-chunks.draft.json").read_text(encoding="utf-8"))
    by_id = {eid(c): c for c in chunks()}
    for key, quote in KEY_QUOTES.items():
        if _norm(quote) not in _norm(by_id[key]["text"]):
            raise SystemExit(f"인용이 청크에 없음: {key}")
    out: dict[str, Any] = {
        "version": 1, "design": "39 §5.0", "index": draft_table["index"], "made": "2026-12-09",
        "rule": {
            "guide": "핵심 청크 = verified가 가리키는 위치의 청크 + why의 명제를 직접 서술한 다른 청크. 하나라도 전달되면 F1 성공(사용자 결정 2026-12-09)",
            "statute": "그 조(STD는 그 조)의 청크 전부 = 공식 전달 규칙과 같은 단위",
            "prec": "전달은 공식 규칙 그대로(다른 문서 본문의 사건번호 언급 포함). 인용(F2·F2u)은 그 판례 문서 청크의 등록",
            "requirements": "GPT-5.4 초안(정답 텍스트만 입력), source_quote가 정답 텍스트에 있음을 코드로 확인(106/106), 전부 읽어 확정",
        },
        "quotes": {k: {"quote": KEY_QUOTES[k], "covers": KEY_COVERS[k], "page": by_id[k].get("label")} for k in KEY_QUOTES},
        "notKey": NOT_KEY,
        "items": {},
    }
    for name, rows in draft_table["items"].items():
        items = []
        for row in rows:
            entry: dict[str, Any] = {"group": row["group"], "issues": row["issues"], "kind": row["kind"]}
            if row["kind"] == "GUIDE":
                entry["doc"] = row["doc"]
                entry["keyChunks"] = GUIDE_KEYS[name]
            elif row["kind"] == "PREC":
                entry["docs"] = row["docs"]
                entry["keyChunks"] = row["keyChunks"]
                entry["delivery"] = "official"
            else:
                entry["articles"] = row["articles"]
                entry["keyChunks"] = row["keyChunks"]
            missing = [k for k in entry["keyChunks"] if k not in by_id]
            if missing or not entry["keyChunks"]:
                raise SystemExit(f"{name} {row['group']}: 청크 없음 {missing}")
            entry["requirements"] = [{"requirement": r["requirement"], "fact": r["fact"], "source": r["source_quote"]} for r in row.get("requirementsDraft") or []]
            items.append(entry)
        out["items"][name] = items
    text = yaml.safe_dump(out, allow_unicode=True, sort_keys=False, width=200)
    path = R39 / "setup" / "key-chunks.yaml"
    path.write_text(text, encoding="utf-8")
    digest = hashlib.sha256(text.encode()).hexdigest()
    (R39 / "setup" / "key-chunks.sha256").write_text(f"{digest}  key-chunks.yaml\n", encoding="utf-8")
    groups = sum(len(v) for v in out["items"].values())
    print(f"key-chunks.yaml · 묶음 {groups} · 요건 {sum(len(e['requirements']) for v in out['items'].values() for e in v)} · sha256 {digest[:16]}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("draft")
    d.add_argument("--yes", action="store_true")
    sub.add_parser("finalize")
    args = parser.parse_args()
    return draft(args) if args.cmd == "draft" else finalize(args)


if __name__ == "__main__":
    raise SystemExit(main())
