"""설계 43 §8 조문 특정 정확도 (사용자 승인 2026-12-11). 공식 채점기는 바꾸지 않는다.

분석(최종 제출)이 특정한 법령 단위(조 · 항 · 호 · 목)가 현행 원문에 있고 삭제되지 않았는지 센다.
- 읽는 곳: 분석마다 근거 목록(evidence_id · application_ko), 판단 논리(grounds_ko), 결론(conclusion_ko). 두 조건에 같은 규칙을 쓴다.
  RAG 있음의 근거 ID(`pipa#제2조@0`)는 조 단위로 읽고, 글 속의 항 · 호 · 목은 두 조건 모두 같은 파서로 읽는다.
- 세는 단위: (실행, 분석, 법령 단위) 한 번. 한 분석 안에서 같은 단위가 겹치면 한 번.
- 대조 원문: 코퍼스의 법령 · 고시 원문(개인정보 보호법 · 시행령, 헌법, 민법, 위치정보법, 언론중재법, 표준 개인정보 보호지침).
  그 밖의 법령은 분모에서 빼고 "확인 불가"로 따로 센다.
- 틀림: 삭제된 단위(원문에 "삭제") · 없는 단위(그런 조 · 항 · 호 · 목이 없음).
- 한 줄로 저장된 원문(표준지침)의 호 · 목은 "확인 불가"로 둔다.
- 맞음으로 치는 것: 항이 하나뿐인 조의 "제1항", 항을 적지 않은 호가 어느 항에든 있으면, 조만 적은 인용은 조가 있으면.
- 법 이름이 인용 묶음에 바로 붙은 단위("개인정보 보호법 제2조 제1호, 제15조")는 그 법으로 판정한다. 줄여 쓴 "법 제18조"는 개인정보 보호법이다.
- 법 이름 없이 글 속에 따로 적힌 조는 같은 글에서 앞서 나온 법(없으면 개인정보 보호법, "기본 법 추정")으로 읽는다.
  그 법으로 틀리는데 개인정보 보호법으로는 맞으면 법이 불분명하므로 "확인 불가"로 둔다(틀림으로 세지 않는다).

실행: python3 experiments/privframe-rag-v1/rag-off/scripts/provision_check.py [라벨 ...]
"""

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

RUNS = Path("data/evalruns/privframe-rag-v1/runs")
CASES = Path("data/cases")
DOCS = Path("data/corpus/docs")
OUT = Path("experiments/privframe-rag-v1/rag-off/metrics")
LABELS = sys.argv[1:] or ["v10-rag", "v10-norag", "m3-m2a", "m3-norag"]
NAMES = {"v10-rag": "RAG 있음 (v10)", "v10-norag": "RAG 없음 (v10)", "m3-m2a": "RAG 있음 (v6)", "m3-norag": "RAG 없음 (v6)"}
LAW_DOCS = ("pipa", "pipa-decree", "constitution", "civil-act", "location-act", "press-arbitration-act", "standard-guideline")
DEFAULT_LAW = "pipa"
LAW_NAMES = (  # 앞에 있는 것이 먼저다. 겹치면 앞의 것이 이긴다
    ("pipa-decree", r"개인정보\s?보호법\s?시행령|(?:같은\s?법|동법)\s?시행령|시행령"),
    ("pipa", r"개인정보\s?보호법|개인정보법"),
    ("location-act", r"위치정보의?\s?보호\s?및\s?이용\s?등에\s?관한\s?법률|위치정보법"),
    ("press-arbitration-act", r"언론중재\s?및\s?피해구제\s?등에\s?관한\s?법률|언론중재법"),
    ("standard-guideline", r"표준\s?개인정보\s?보호\s?지침|표준\s?지침"),
    ("constitution", r"대한민국\s?헌법|헌법(?!\s?재판)"),
    ("civil-act", r"민법"),
    ("same", r"같은\s?법|동법"),
    ("pipa", r"(?<![가-힣])법(?=\s?제\s?\d+\s?조)"),  # "법 제18조": 개인정보 보호법을 줄여 쓴 것
    ("other", r"[가-힣]+(?:법률|법)(?=\s*(?:제\s?\d+\s?조|시행))"),
)
ARTICLE = re.compile(r"제\s?(\d+)\s?조(?:\s?의\s?(\d+))?")
SEP = re.compile(r"(?:[\s,·ㆍ/]|및|또는|와|과)*")
PARA = re.compile(r"제?\s?(\d+)\s?항|([①-⑳㉑-㉟])")
ITEM = re.compile(r"제?\s?(\d+)\s?호(?:\s?의\s?(\d+))?(?![-\d])")
LETTERS = "가나다라마바사아자차카타파하"  # 목의 글자
SUB = re.compile(rf"([{LETTERS}])\s?목(?!적|표|록|소)")
BOUND = re.compile(r"(?:\s|제\s?\d+\s?(?:조|항|호)(?:\s?의\s?\d+)?|[①-⑳㉑-㉟]|[가나다라마바사아자차카타파하]\s?목|[,·ㆍ/]|및|또는|와|과)*")  # 법 이름과 단위 사이에 이것만 있으면 붙은 인용
ID = re.compile(r"^([a-z-]+)#제(\d+)조(?:의(\d+))?")


def circled(ch: str) -> int:
    code = ord(ch)
    return code - 0x2460 + 1 if code <= 0x2473 else code - 0x3251 + 21


# ── 원문 구조 ───────────────────────────────────────────────


def structure(text: str) -> dict:
    """조 원문 → {"deleted", "explicit", "flat", "paras": {항: {"deleted", "items": {호: {"deleted", "subs": {목: deleted}}}}}}
    한 줄로 저장된 원문(표준지침)은 원문자 항 앞에서만 나눈다. 그런 조의 호 · 목은 읽지 않는다(check가 "확인 불가"로 둔다)."""
    flat = "\n" not in text
    lines = re.sub(r"(?<!\n)([①-⑳㉑-㉟])", r"\n\1", text).split("\n")
    deleted = bool(re.match(r"^제\d+조(?:의\d+)?(?:\([^)]*\))?\s*삭제", lines[0]))
    paras, para, item, explicit = {1: {"deleted": False, "items": {}}}, 1, None, False
    for line in lines:
        line = line.strip()
        if m := re.match(r"^([①-⑳㉑-㉟])\s*(.*)", line):
            if not explicit:
                paras = {}
            explicit, para, item = True, circled(m[1]), None
            paras[para] = {"deleted": m[2].startswith("삭제"), "items": {}}
        elif m := re.match(r"^(\d+)(?:의(\d+))?\.\s*(.*)", line):
            item = m[1] + (f"의{m[2]}" if m[2] else "")
            paras.setdefault(para, {"deleted": False, "items": {}})["items"][item] = {"deleted": m[3].startswith("삭제"), "subs": {}}
        elif (m := re.match(rf"^([{LETTERS}])\.\s*(.*)", line)) and item is not None:
            paras[para]["items"][item]["subs"][m[1]] = m[2].startswith("삭제")
    return {"deleted": deleted, "explicit": explicit, "flat": flat, "paras": paras}


LAWS = {doc: {u["unit_id"]: structure(u["text"]) for u in json.loads((DOCS / f"{doc}.json").read_text(encoding="utf-8"))["units"]} for doc in LAW_DOCS}


def check(law: str, article: str, para: int | None, item: str | None, sub: str | None) -> str:
    if law not in LAWS:
        return "확인 불가"
    node = LAWS[law].get(article)
    if node is None:
        return "없음"
    if node["deleted"]:
        return "삭제"
    if para is not None:
        if para not in node["paras"]:
            return "없음"
        paras = [node["paras"][para]]
    else:
        paras = list(node["paras"].values())
    if para is not None and paras[0]["deleted"]:
        return "삭제"
    if item is None:
        return "맞음" if sub is None else "없음"
    if node["flat"]:
        return "확인 불가"
    found = [p["items"][item] for p in paras if item in p["items"]]
    if not found:
        return "없음"
    live = [i for i in found if not i["deleted"]]
    if not live:
        return "삭제"
    if sub is None:
        return "맞음"
    subs = [i["subs"][sub] for i in live if sub in i["subs"]]
    if not subs:
        return "없음"
    return "맞음" if not all(subs) else "삭제"


# ── 인용 읽기 ───────────────────────────────────────────────


def law_marks(text: str) -> list[tuple[int, int, str]]:
    marks = []
    for law, pattern in LAW_NAMES:
        for m in re.finditer(pattern, text):
            if not any(s < m.end() and m.start() < e for s, e, _ in marks):
                marks.append((m.start(), m.end(), law))
    return sorted(marks)


def refs_in(text: str) -> list[tuple[tuple, bool]]:
    """글 속 법령 단위 → [((법, 조, 항, 호, 목), 법 이름이 붙지 않았는지)]"""
    marks, out = law_marks(text), []
    for m in ARTICLE.finditer(text):
        before = [(e, law) for s, e, law in marks if e <= m.start()]
        law = next((x for _, x in reversed(before) if x != "same"), None)
        bound = bool(before) and BOUND.fullmatch(text, before[-1][0], m.start()) is not None
        defaulted = not bound
        law = law or DEFAULT_LAW
        article = f"제{m[1]}조" + (f"의{m[2]}" if m[2] else "")
        current = {"para": None, "item": None, "sub": None}
        units, pos = [], m.end()
        while True:
            pos = SEP.match(text, pos).end()
            if p := PARA.match(text, pos):
                number = int(p[1]) if p[1] else circled(p[2])
                if current["para"] is not None or current["item"] is not None:
                    units.append(dict(current))
                    current = {"para": None, "item": None, "sub": None}
                current["para"], pos = number, p.end()
            elif i := ITEM.match(text, pos):
                number = i[1] + (f"의{i[2]}" if i[2] else "")
                if current["item"] is not None:
                    units.append(dict(current))
                    current = {"para": current["para"], "item": None, "sub": None}
                current["item"], pos = number, i.end()
            elif s := SUB.match(text, pos):
                if current["sub"] is not None:
                    units.append(dict(current))
                    current = {**current, "sub": None}
                current["sub"], pos = s[1], s.end()
            else:
                break
        units.append(current)
        out += [((law, article, u["para"], u["item"], u["sub"]), defaulted) for u in units]
    return out


def refs_of(analysis: dict) -> list[tuple[tuple, bool, str]]:
    found = []
    for authority in analysis.get("authorities") or []:
        evidence = authority.get("evidence_id") or ""
        if m := ID.match(evidence):
            if m[1] in LAW_DOCS:
                found.append(((m[1], f"제{m[2]}조" + (f"의{m[3]}" if m[3] else ""), None, None, None), False, evidence))
        elif "#" not in evidence and not re.match(r"^[a-z]+-", evidence):
            found += [(ref, d, evidence) for ref, d in refs_in(evidence)]
        if text := authority.get("application_ko"):
            found += [(ref, d, text) for ref, d in refs_in(text)]
    for key in ("grounds_ko", "conclusion_ko"):
        if text := analysis.get(key):
            found += [(ref, d, text) for ref, d in refs_in(text)]
    return found


def show(ref: tuple) -> str:
    law, article, para, item, sub = ref
    name = {"pipa": "개인정보 보호법", "pipa-decree": "개인정보 보호법 시행령", "constitution": "헌법", "civil-act": "민법"}.get(law, law)
    return f"{name} {article}" + (f" 제{para}항" if para else "") + (f" 제{item.partition('의')[0]}호" + (f"의{item.partition('의')[2]}" if "의" in item else "") if item else "") + (f" {sub}목" if sub else "")


# ── 집계 ────────────────────────────────────────────────────


def main() -> int:
    rows, errors = [], []
    for label in LABELS:
        for record in map(json.loads, (RUNS / f"{label}.jsonl").read_text(encoding="utf-8").splitlines()):
            item = record["item"].split("/")[-1] + (f"@{record['variant']}" if record.get("variant") else "")
            final = json.loads((CASES / record["case"] / "analyst/m1-submissions.json").read_text(encoding="utf-8"))[-1]
            status, defaulted = Counter(), 0
            for analysis in final["analyses"]:
                seen = {}
                for ref, guessed, source in refs_of(analysis):
                    if ref not in seen:
                        seen[ref] = (guessed, source)
                for ref, (guessed, source) in seen.items():
                    result = check(*ref)
                    if guessed and result in ("삭제", "없음") and ref[0] != DEFAULT_LAW and check(DEFAULT_LAW, *ref[1:]) == "맞음":
                        result = "확인 불가"  # 법 이름이 붙지 않았고 개인정보 보호법으로는 맞다: 법이 불분명하다
                    status[result] += 1
                    defaulted += guessed
                    if result in ("삭제", "없음"):
                        errors.append({"label": label, "item": item, "turn": record["turn"], "analysis": analysis["id"], "unit": show(ref),
                                       "result": result, "defaulted": guessed, "source": source[:160]})  # fmt: skip
            rows.append({"label": label, "item": item, "turn": record["turn"], "case": record["case"], **{k: status[k] for k in ("맞음", "삭제", "없음", "확인 불가")}, "defaulted": defaulted})
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "provision-check.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows + [{"errors": errors}]), encoding="utf-8")
    text = table(rows, errors)
    (OUT / "provision-check.md").write_text(text, encoding="utf-8")
    print(text)
    return 0


def table(rows: list[dict], errors: list[dict]) -> str:
    by = defaultdict(list)
    for r in rows:
        by[r["label"]].append(r)
    labels = [a for a in LABELS if by[a]]
    total = {a: {k: sum(r[k] for r in by[a]) for k in ("맞음", "삭제", "없음", "확인 불가", "defaulted")} for a in labels}
    out = ["# 설계 43 §8 조문 특정 정확도 (provision_check.py가 만든 표, 손으로 고치지 않는다)\n\n",
           "| 지표 | " + " | ".join(NAMES.get(a, a) for a in labels) + " |\n|---|" + "---|" * len(labels) + "\n"]  # fmt: skip

    def line(name: str, cell) -> None:
        out.append(f"| {name} | " + " | ".join(cell(a) for a in labels) + " |\n")

    def accuracy(a: str) -> str:
        t = total[a]
        checked = t["맞음"] + t["삭제"] + t["없음"]
        return f"{t['맞음'] / checked:.3f} ({t['맞음']}/{checked})" if checked else "—"

    line("**조문 특정 정확도** ↑", accuracy)
    line("**틀린 조문을 근거로 쓴 실행 수** ↓", lambda a: f"{sum(1 for r in by[a] if r['삭제'] + r['없음'])} / {len(by[a])}")
    line("틀림: 삭제된 단위", lambda a: str(total[a]["삭제"]))
    line("틀림: 없는 단위", lambda a: str(total[a]["없음"]))
    line("확인 불가 (코퍼스 밖의 법령, 한 줄 원문의 호 · 목, 법이 불분명한 단위. 분모에서 뺌)", lambda a: str(total[a]["확인 불가"]))
    line("법 이름이 붙지 않은 단위 (앞선 법 또는 개인정보 보호법으로 읽음)", lambda a: str(total[a]["defaulted"]))
    out.append("\n## 틀린 단위 (전부)\n\n| 조건 | 항목 | 회차 | 분석 | 단위 | 판정 | 법 이름 없음 | 나온 글 |\n|---|---|---|---|---|---|---|---|\n")
    for e in errors:
        source = e["source"].replace("|", "/").replace("\n", " ")
        out.append(f"| {NAMES.get(e['label'], e['label'])} | {e['item']} | {e['turn']} | {e['analysis']} | {e['unit']} | {e['result']} | {'예' if e['defaulted'] else ''} | {source} |\n")
    return "".join(out)


if __name__ == "__main__":
    sys.exit(main())
