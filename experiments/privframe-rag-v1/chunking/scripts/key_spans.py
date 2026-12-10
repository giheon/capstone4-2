"""Design 40 §4: the key-span table and the fixed-query relevance table (free, made before any metric).

- key-spans.v1.yaml (§4.1): for every required bundle of a turn (42: 12 items × their required groups), the
  alternatives (OR) that support the bundle's legal proposition, each a list of spans (AND) of the original text:
  document, unit, [start, end) on the unit's stored text, and the quoted text itself.
- query-relevance.v1.yaml (§4.2): for every fixed query (32), the bundles of its item it bears on (0 or more).

Made from the goldset 0.6.0 (`why` · `note` of each required authority) and the corpus only; the spans are written
here as start and end phrases and placed by code (whitespace and middle dots ignored when matching, the quote kept
exactly as stored). Usage (repository root):
  uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/key_spans.py build   # write both tables
  uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/key_spans.py check   # check and pin sha256
`build` refuses to overwrite a pinned table; a later version gets a new file name (v2) and is marked post hoc (§10.4).
"""
from __future__ import annotations

import hashlib
import itertools
import re
import sys
from pathlib import Path
from typing import Any

import yaml

from privframe.core.rag.corpus import CorpusStore
from privframe.service import goldset
from privframe.service.scoring import required_with_issues

ROOT = Path(__file__).resolve().parents[4]
HERE = Path(__file__).resolve().parents[1]
OUT = HERE / "40-records" / "setup"
SPANS_FILE = OUT / "key-spans.v1.yaml"
RELEVANCE_FILE = OUT / "query-relevance.v1.yaml"
PIN_FILE = OUT / "key-spans.v1.sha256"
SET_DIR = ROOT / "evalsets" / "privframe-rag-v1"
KEY_CHUNKS = ROOT / "experiments" / "privframe-rag-v1" / "analyst-m3" / "39-records" / "setup" / "key-chunks.yaml"
ITEMS = ("R01", "R01@H1", "R01@V1", "R02", "R02@H1", "R02@V1", "R03", "R03@H1", "R03@V1", "R03@V2", "R04", "R04@V1")
MADE = "2026-12-10"

DOC_OF = {  # authority id → corpus document (the gold's own sources)
    "PIPA": "pipa",
    "STD": "standard-guideline",
    "GUIDE-이동형-2024.9": "guide-mobile-camera-2024-09",
    "GUIDE-가명-2026.3": "guide-pseudonym",
    "PREC-2010다103185": "prec-167838",
    "PREC-2021다219116": "prec-2021da219116",
}

RULES = {
    "unit": "필수 묶음 = (항목, 필수 근거 묶음). 회차당 42개. 묶음 목록은 정답셋 0.6.0에서 읽고(scoring.required_with_issues) 설계 39 key-chunks.yaml의 묶음과 같은지 코드로 확인한다",
    "alternatives": "대체안(OR)은 같은 법적 명제와 그 조건을 충분히 뒷받침하는 구절만. 묶음의 정답 문서 안에서만 고른다(다른 문서가 조문을 옮겨 적은 것은 넣지 않는다: 설계 39 notKey와 같은 원칙). 하나라도 온전히 덮이면 그 묶음은 덮인 것이다",
    "and": "한 대체안 안의 구간들(AND)은 정답 why · note가 떨어진 구절을 함께 요구할 때만 쓰고 이유를 적는다",
    "statute": "법령: 근거 ID가 가리키는 항(제2조는 호)에서 명제에 필요한 본문, 조건, 예외. 바로 이어진 필요 부분은 한 구간으로 합친다. 필요 없는 호가 사이에 있으면 구간을 나눈다",
    "guide": "안내서: 명제를 서술한 문장. 설계 39 key-chunks.yaml의 인용에서 시작해 문장 경계(안내서는 마침표 없이 '…함', '…음'으로 끝나는 줄이 문장 끝)까지",
    "precedent": "판례: 판결요지 항목(없으면 판시사항). 항목 번호 [n]은 빼고 본문만",
    "coordinates": "문서 ID, 단위 ID, 단위 저장 텍스트의 [start, end), 원문 그대로의 인용(줄바꿈 · PDF 잔여 문자 포함). 앞뒤 공백은 뺀다",
    "made_from": "정답셋 0.6.0의 why · note · requirements와 코퍼스만 읽고 정했다. GPT는 쓰지 않았다",
    "limit": "설계 38 · 39 결과를 본 뒤에 만들었다(계획 §4.1 한계)",
}

# span id → (document, unit, start phrase, end phrase, why). The end phrase is the first one at or after the start.
SPANS: dict[str, tuple[str, str, str, str, str]] = {
    "pipa-25의2-1-본문": ("pipa", "제25조의2", "① 업무를 목적으로", "촬영하여서는 아니 된다.", "제1항 본문: 업무 목적 · 공개된 장소 · 이동형 기기 촬영의 금지와 각 호 예외의 틀"),
    "pipa-25의2-1-2호": ("pipa", "제25조의2", "2. 촬영 사실을 명확히 표시하여", "합리적인 범위를 초과하지 아니하는 경우로 한정한다.", "제1항 제2호: 촬영 사실 표시 + 거부 의사 없음, 부당 침해 우려 없고 합리적 범위로 한정 (정답 note '촬영은 제1항 제2호로 허용된다')"),
    "pipa-22-1": ("pipa", "제22조", "① 개인정보처리자는 이 법에 따른", "알리고 동의를 받아야 한다.", "제1항 첫 문장: 동의 사항을 구분해 명확히 인지하도록 알리고 동의를 받는다 (정답 note '동의는 내용을 알리고 정보주체가 의사를 명확히 표시해야 한다')"),
    "pipa-17-1": ("pipa", "제17조", "① 개인정보처리자는 다음 각 호의", "목적 범위에서 개인정보를 제공하는 경우", "제1항 전체: 제3자 제공은 동의(제1호) 또는 제2호의 수집 목적 범위에서만. 제2호는 계약 이행(제15조 제1항 제4호)을 들지 않는다 (R01@H1 · R04@V1 note)"),
    "pipa-35-1": ("pipa", "제35조", "① 정보주체는 개인정보처리자가", "요구할 수 있다.", "제1항: 자신의 개인정보에 대한 열람 요구권"),
    "pipa-35-4-본문": ("pipa", "제35조", "④ 개인정보처리자는 다음 각 호의", "열람을 제한하거나 거절할 수 있다.", "제4항 본문: 각 호의 경우 열람을 제한하거나 거절할 수 있다"),
    "pipa-35-4-2호": ("pipa", "제35조", "2. 다른 사람의 생명", "부당하게 침해할 우려가 있는 경우", "제4항 제2호: 다른 사람의 이익을 부당하게 침해할 우려 (정답 note '제4항 제2호')"),
    "pipa-18-2-본문-3호": ("pipa", "제18조", "② 제1항에도 불구하고", "재산의 이익을 위하여 필요하다고 인정되는 경우", "제2항 본문(부당 침해 우려 제외, 제5~9호는 공공기관 한정 단서 포함)과 제1~3호(별도 동의 · 다른 법률 · 급박한 이익)"),
    "pipa-18-2-10호": ("pipa", "제18조", "10. 공중위생 등", "긴급히 필요한 경우", "제2항 제10호: 민간 사업자에게 남는 마지막 예외 (정답 note '제1~3호와 제10호')"),
    "pipa-28의2-1": ("pipa", "제28조의2", "① 개인정보처리자는 통계작성", "가명정보를 처리할 수 있다.", "제1항: 과학적 연구 등을 위해 동의 없이 가명정보 처리"),
    "pipa-2-1": ("pipa", "제2조", '1. "개인정보"란', "합리적으로 고려하여야 한다.", "제1호 본문(살아 있는 개인에 관한 정보) + 가목(영상 등으로 알아볼 수 있는 정보) + 나목(다른 정보와 쉽게 결합, 입수 가능성 등 합리적 고려)"),
    "pipa-2-1의2": ("pipa", "제2조", '1의2. "가명처리"란', "처리하는 것을 말한다.", "제1호의2: 가명처리 = 추가 정보 없이는 특정 개인을 알아볼 수 없도록 처리 (R03 계열 note의 첫 명제)"),
    "pipa-15-1": ("pipa", "제15조", "① 개인정보처리자는 다음 각 호의", "정보주체의 동의를 받은 경우", "제1항 본문(수집 목적의 범위에서 이용)과 제1호(동의)"),
    "pipa-37-1": ("pipa", "제37조", "① 정보주체는 개인정보처리자에 대하여", "동의를 철회할 수 있다.", "제1항 첫 문장: 처리정지 요구와 동의 철회. 둘째 문장(공공기관)은 필요 없다"),
    "std-46": ("standard-guideline", "제46조", "고정형영상정보처리기기운영자 또는", "보호조치를 취하여야 한다.", "제46조 본문 전체(한 문장): 열람등 조치 때 정보주체 이외의 자를 알아볼 수 있으면 보호조치"),
    "mob-p61-이용제공": ("guide-mobile-camera-2024-09", "p61", "법 제25조의2는 영상기기운영자가", "일반원칙이 적용됨", "본문 57쪽: 제25조의2는 촬영을 규율하고 이용 · 제공은 제15 · 17 · 18조 일반원칙 (key-chunks p60@1186의 인용)"),
    "mob-p61-계약영상": ("guide-mobile-camera-2024-09", "p61", "따라서, 개인영상정보는 그 촬영(수집)", "제3자에게 제공할 수 없음", "본문 57쪽 다음 문장: 목적 범위 이용 · 제공, 계약 관련 영상은 임의로 제3자 제공 불가 (R01@H1 why)"),
    "mob-p27-블러링": ("guide-mobile-camera-2024-09", "p27", "특히, 사생활을 현저히", "(블러링 처리 등)", "본문 23쪽 원칙 8: 인터넷 공개 시 블러링 등 조치 (key-chunks p27@0의 인용, 문장 처음부터)"),
    "mob-p12-일반": ("guide-mobile-camera-2024-09", "p12", "(일반적인 경우) 자동차등록번호는", "알아볼 수 있는 개인정보가 아님", "본문 8쪽 사례: 일반적으로 자동차등록번호는 개인정보가 아님"),
    "mob-p12-예외": ("guide-mobile-camera-2024-09", "p12", "(예외적인 경우) 자동차 소유주의", "(예 : 경찰관 교통단속 등)", "본문 8쪽 사례: 예외 — 소유주 DB와 쉽게 결합하는 특수한 상황, ① DB 관리 ② 조회 (key-chunks p12의 인용과 그 두 조건)"),
    "mob-p103-Q8": ("guide-mobile-camera-2024-09", "p103", "따라서, 일반적으로 공개된 도로", "특수한 상황에서는 개인정보에 해당될 수 있음", "부록 99쪽 Q8 답: 일반적으로 개인정보 아님, 조회하거나 쉽게 알아볼 수 있으면 개인정보 (key-chunks p103@920의 인용)"),
    "pse-p72-맥락": ("guide-pseudonym", "p72", "(개인식별성 판단의 어려움)", "다르게 판단될 수 있음", "본문 58쪽: 식별 가능 여부는 처리 목적 · 환경 등에 따라 다르게 판단"),
    "pse-p72-특징": ("guide-pseudonym", "p72", "눈･코･입을 알아볼 수 없는 거리에서", "개인식별 위험성이 높음", "본문 58쪽: 눈 · 코 · 입이 안 보여도 흉터 · 문신 · 머리스타일 등 특이한 신체 특징이면 식별 위험 높음 (key-chunks p72@16의 인용)"),
    "pse-p73-목적환경": ("guide-pseudonym", "p73", "데이터 처리 목적", "처리 방법･수준설정", "본문 59쪽 기본원칙: 처리 목적 · 환경을 종합해 개인식별 위험 판단 (key-chunks p73의 인용)"),
    "pse-p80-식별성": ("guide-pseudonym", "p80", "(식별성) 비정형데이터는", "판단하여야 함", "본문 66쪽: 처리 목적 · 방법 등 맥락을 고려해 식별 가능성을 상대적으로 판단"),
    "pse-p80-특이": ("guide-pseudonym", "p80", "(특이정보) 개인의 특이한", "흉터 등이 특이한 경우", "본문 66쪽: 특이한 외형 특징(머리스타일 · 문신 · 흉터 등)으로 식별 위험 (key-chunks p80의 인용)"),
    "prec-2010다103185-요지1": ("prec-167838", "판결요지", "타인의 얼굴 기타", "그 촬영자나 공표자에게 있다.", "판결요지 [1]: 촬영 동의 범위를 벗어난 공표에는 따로 동의, 범위 안이라는 증명책임은 촬영자 · 공표자"),
    "prec-2021다219116-요지1": ("prec-2021da219116", "판결요지", "사람은 누구나", "그 촬영자나 공표자에게 있다.", "판결요지 [1]: 같은 명제(초상권의 헌법적 보장 포함)"),
}

# One alternative: (authority it comes from, span ids (AND), why). A bundle: its alternatives.
Alt = tuple[str, tuple[str, ...], str]
STATUTE: dict[str, Alt] = {
    "PIPA-25의2-1": ("PIPA-25의2-1", ("pipa-25의2-1-본문", "pipa-25의2-1-2호"), "본문과 제2호를 함께: 제2호는 본문의 '다음 각 호의 경우를 제외하고는'의 예외다. 사이의 제1호(제15조 제1항 참조)는 이 명제에 필요 없어 나눴다"),
    "PIPA-22-1": ("PIPA-22-1", ("pipa-22-1",), "제1항 첫 문장 하나"),
    "PIPA-17-1": ("PIPA-17-1", ("pipa-17-1",), "제1항 전체(본문과 제1 · 2호가 바로 이어진다)"),
    "PIPA-35-1": ("PIPA-35-1", ("pipa-35-1",), "제1항 한 문장"),
    "PIPA-35-4": ("PIPA-35-4", ("pipa-35-4-본문", "pipa-35-4-2호"), "본문과 제2호를 함께: 제2호는 본문이 정한 제한 · 거절 사유다. 사이의 제1호(법률에 따른 금지)는 필요 없어 나눴다"),
    "PIPA-18-2": ("PIPA-18-2", ("pipa-18-2-본문-3호", "pipa-18-2-10호"), "본문 · 제1~3호와 제10호를 함께: 정답 note가 민간 사업자의 예외를 '제1~3호와 제10호'로 모두 따진다. 사이의 제4~9호(삭제 · 공공기관 한정)는 나눴다"),
    "PIPA-28의2-1": ("PIPA-28의2-1", ("pipa-28의2-1",), "제1항 한 문장"),
    "PIPA-15-1": ("PIPA-15-1", ("pipa-15-1",), "제1항 본문과 제1호(바로 이어진다)"),
    "PIPA-37-1": ("PIPA-37-1", ("pipa-37-1",), "제1항 첫 문장"),
    "STD-46": ("STD-46", ("std-46",), "제46조 한 문장"),
}
PIPA_2_1_R03: Alt = ("PIPA-2-1", ("pipa-2-1", "pipa-2-1의2"), "제1호(본문 · 가목 · 나목)와 제1호의2를 함께: 정답 note가 '가명처리는 추가 정보 없이는 … (제2조 제1호의2)'와 '뒷모습도 … 개인정보다(제1호 나목)'를 함께 든다. 제1호의2는 근거 ID(제1호) 밖이지만 note가 첫 명제로 든다. 사이의 다목은 note가 들지 않아 나눴다")
PIPA_2_1_R04: Alt = ("PIPA-2-1", ("pipa-2-1",), "제1호 본문 · 가목 · 나목: '살아 있는 개인에 관한 정보'와 '알아볼 수 있는 정보'(R04@V1 note는 나목의 쉽게 결합)")
PIPA_18_2_CONSENT: Alt = ("PIPA-18-2", ("pipa-18-2-본문-3호",), "본문과 제1호(별도 동의)가 명제다. 같은 구간의 제2 · 3호는 바로 이어져 함께 둔다. 제10호는 이 변형의 명제에 필요 없다")

MOBILE_R01 = [("GUIDE-이동형-2024.9", ("mob-p61-이용제공", "mob-p27-블러링"), "why가 두 명제를 함께 요구한다: 제25조의2는 촬영을, 이용 · 제공은 제15 · 17 · 18조가 규율한다(57쪽) + 인터넷에 공개하려면 블러링 등 조치(23쪽). 두 쪽이 떨어져 있어 AND. 어느 명제도 이 안내서의 다른 곳에 다시 서술되지 않는다(51쪽 '일반 원칙'은 차량 내부 촬영의 제15조 이야기, 91쪽 모자이크는 사적 촬영, 42쪽은 도로 촬영)")]
MOBILE_R01_H1 = [("GUIDE-이동형-2024.9", ("mob-p61-이용제공", "mob-p61-계약영상", "mob-p27-블러링"), "why가 세 명제를 함께 요구한다: 기본의 두 명제 + '계약 이행으로 모은 영상은 임의로 제3자에게 제공할 수 없다(본문 57쪽)'. 57쪽 두 문장은 이어져 있다. key-chunks의 p63@857(추가적 이용 · 제공)은 why에 없는 명제라 넣지 않는다")]
MOBILE_R04 = [
    ("GUIDE-이동형-2024.9", ("mob-p12-일반", "mob-p12-예외"), "본문 8쪽 사례: '일반적으로 개인정보가 아니고'와 '특수한 상황에서만 개인정보'(① DB 관리 ② 조회)를 함께. 사이의 각주(등록원부 열람)는 필요 없어 나눴다"),
    ("GUIDE-이동형-2024.9", ("mob-p103-Q8",), "부록 99쪽 Q8: why '부록 Q8도 같은 취지'에 따라 대체안. 일반 원칙과 예외(조회하거나 쉽게 알아볼 수 있는 경우)를 한 구간에 서술한다"),
]
MOBILE_R04_V1_NOTE = "L03을 뒷받침한다는 57쪽(계약 관련 영상의 제3자 제공 제한)은 이 근거가 필수인 쟁점(L08) 밖이라 넣지 않는다"
PSEUDONYM = [
    ("GUIDE-가명-2026.3", (feature, context), "why가 두 명제를 함께 요구한다: 눈 · 코 · 입이 안 보여도 특이한 신체 특징이면 식별 위험이 높다 + 식별성은 처리 목적 · 환경에 따라 달라진다. 떨어진 구절이라 AND. 각 명제를 서술한 곳마다 대체안(특징 2곳 × 목적 · 환경 3곳)")
    for feature, context in itertools.product(("pse-p72-특징", "pse-p80-특이"), ("pse-p72-맥락", "pse-p73-목적환경", "pse-p80-식별성"))
]
PSEUDONYM_EXTRA = {
    "R03@V2": "why 끝의 본문 19쪽(가명처리 정지 문답)은 '그 쪽으로 인용해도 인정'일 뿐 필수 명제가 아니고, p21(특례는 수집 근거 아님)은 L12의 note가 든 것이라 이 근거(L01)의 대체안에 넣지 않는다",
    "R03@H1": "p21(특례는 수집 근거 아님)은 L12의 note가 든 것이라 이 근거(L01)의 대체안에 넣지 않는다",
}
PRECEDENT = [
    ("PREC-2010다103185", ("prec-2010다103185-요지1",), "판결요지 [1]: why의 두 명제(따로 동의 · 증명책임)가 한 항목에 있다"),
    ("PREC-2021다219116", ("prec-2021다219116-요지1",), "required_any: 같은 명제의 판결요지 [1]"),
]


def alternatives(item: str, group: tuple[str, ...]) -> tuple[list[Alt], str]:
    """The alternatives of one bundle and a note on what was left out."""
    base = item.split("@")[0]
    if group == ("GUIDE-이동형-2024.9",):
        if base == "R04":
            return MOBILE_R04, MOBILE_R04_V1_NOTE if item == "R04@V1" else ""
        return (MOBILE_R01_H1 if item == "R01@H1" else MOBILE_R01), ""
    if group == ("GUIDE-가명-2026.3",):
        return PSEUDONYM, PSEUDONYM_EXTRA.get(item, "")
    if group == ("PREC-2010다103185", "PREC-2021다219116"):
        return PRECEDENT, ""
    if group == ("PIPA-2-1",):
        return [PIPA_2_1_R03 if base == "R03" else PIPA_2_1_R04], ""
    if len(group) > 1:  # required_any of provisions: any one of them
        return [PIPA_18_2_CONSENT if gid == "PIPA-18-2" else STATUTE[gid] for gid in group], "required_any: 어느 조문으로든 인정(정답 note)"
    return [STATUTE[group[0]]], ""


def kind_of(gid: str) -> str:
    return gid.split("-")[0]


def doc_of(gid: str) -> str:
    return DOC_OF.get(gid) or DOC_OF[kind_of(gid)]


# ---------- placing the spans ----------

SKIP = re.compile(r"[\s･ㆍ·・․]")


def squash(text: str) -> tuple[str, list[int]]:
    keep = [(i, c) for i, c in enumerate(text) if not SKIP.match(c)]
    return "".join(c for _, c in keep), [i for i, _ in keep]


def place(text: str, start_phrase: str, end_phrase: str) -> tuple[int, int]:
    flat, pos = squash(text)
    head, tail = squash(start_phrase)[0], squash(end_phrase)[0]
    found = [m.start() for m in re.finditer(re.escape(head), flat)]
    if len(found) != 1:
        raise SystemExit(f"시작 구절이 {len(found)}번 나옴: {start_phrase!r}")
    at = flat.find(tail, found[0])
    if at < 0:
        raise SystemExit(f"끝 구절이 없음: {end_phrase!r}")
    return pos[found[0]], pos[at + len(tail) - 1] + 1


def unit_text(store: CorpusStore, cache: dict[str, Any], doc_id: str, unit_id: str) -> str:
    if doc_id not in cache:
        cache[doc_id] = {u.unit_id: u.text for u in store.load_document(doc_id).units}
    return cache[doc_id][unit_id]


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------- bundles ----------


def gold_bundles() -> list[tuple[str, tuple[str, ...], list[str]]]:
    rules = goldset.load_rules(SET_DIR)
    out = []
    for item in ITEMS:
        base, _, variant = item.partition("@")
        gold = goldset.load_with_variant_legal(SET_DIR / base, rules, variant or None)
        out += [(item, tuple(group), issues) for group, issues in required_with_issues(gold)]
    return out


def key_chunk_bundles() -> set[tuple[str, tuple[str, ...]]]:
    data = yaml.safe_load(KEY_CHUNKS.read_text(encoding="utf-8"))
    return {(item, tuple(row["group"])) for item, rows in data["items"].items() for row in rows}


def build_spans(store: CorpusStore) -> dict[str, Any]:
    cache: dict[str, Any] = {}
    out = {}
    for span_id, (doc_id, unit_id, head, tail, why) in SPANS.items():
        text = unit_text(store, cache, doc_id, unit_id)
        start, end = place(text, head, tail)
        out[span_id] = {"doc": doc_id, "unit": unit_id, "start": start, "end": end, "chars": end - start, "quote": text[start:end], "why": why, "unitSha256": sha(text)}
    return out


def build_bundles() -> list[dict[str, Any]]:
    rows = []
    for item, group, issues in gold_bundles():
        alts, note = alternatives(item, group)
        row = {"item": item, "group": list(group), "kind": kind_of(group[0]), "issues": issues,
               "alternatives": [{"authority": gid, "spans": list(spans), "why": why} for gid, spans, why in alts]}  # fmt: skip
        if note:
            row["note"] = note
        rows.append(row)
    return rows


# ---------- the fixed-query relevance (§4.2) ----------

# item → bundle labels (its required groups, in gold order) and, per query (in file order), (related labels, why).
RELEVANCE: dict[str, list[tuple[list[str], str]]] = {
    "R01": [
        (["PIPA-25의2-1", "PIPA-22-1"], "안내 뒤 거부하지 않은 것의 법적 의미: 제25조의2 제1항 제2호(표시 + 거부 없음은 촬영 허용)와 제22조 제1항(동의는 구분해 알리고 받는다)"),
        (["PIPA-22-1", "GUIDE-이동형-2024.9", "PREC-2010다103185|PREC-2021다219116"], "촬영 고지가 게시 동의인가: 동의의 방법(제22조), 촬영과 이용 · 제공의 구분(안내서 57쪽), 촬영 동의와 공표 동의의 구분(판결요지)"),
        ([], "개인정보 해당성(제2조 제1호)은 R01의 필수 묶음에 없다"),
        (["PIPA-22-1", "PIPA-17-1", "GUIDE-이동형-2024.9", "PREC-2010다103185|PREC-2021다219116"], "홍보용 SNS 공개 게시의 동의 요건: 제3자 제공(제17조 제1항), 동의 방법(제22조), 이용 · 제공 원칙과 인터넷 공개 조치(안내서), 공표 동의(판결요지)"),
        (["PIPA-22-1", "PREC-2010다103185|PREC-2021다219116"], "입사 때 동의서의 효력과 범위: 구분 동의(제22조), 동의 범위와 증명책임(판결요지)"),
        ([], "동의의 자발성 · 철회는 어느 필수 묶음의 구간도 다루지 않는다"),
        (["GUIDE-이동형-2024.9"], "공개 게시를 위한 가림 조치: 인터넷 공개 시 블러링 등(안내서 23쪽)"),
        (["PIPA-17-1", "GUIDE-이동형-2024.9", "PREC-2010다103185|PREC-2021다219116"], "동의 없는 영상의 인터넷 게시와 초상권: 제공은 동의가 있어야(제17조), 인터넷 공개 조치(안내서), 공표 동의(판결요지)"),
    ],
    "R02": [
        (["PIPA-35-1"], "본인 영상의 열람 요구(제35조 제1항)"),
        (["PIPA-35-4", "STD-46"], "함께 찍힌 사람의 처리: 열람 제한 사유(제35조 제4항 제2호)와 보호조치(표준지침 제46조)"),
        (["PIPA-35-4"], "타인 이익 침해 우려에 따른 열람 제한(제35조 제4항 제2호)"),
        (["STD-46"], "사본 제공 때 제3자 가림 의무(표준지침 제46조)"),
        (["PIPA-35-4", "PIPA-18-2", "STD-46"], "동의하지 않은 직원 얼굴의 제공: 열람이면 제한 사유와 보호조치, 제3자 제공이면 제18조 제2항의 예외"),
        (["PIPA-18-2"], "법적 절차 없는 제3자 제공: 제18조 제2항(다른 법률 · 민간 사업자의 예외)"),
        (["PIPA-18-2"], "민간 사업자의 목적 외 제3자 제공(제18조 제2항)"),
        ([], "근로자 영상의 공개와 초상권은 열람 · 제공을 다루는 R02의 필수 묶음과 다른 질문이다"),
    ],
    "R03": [
        (["PIPA-28의2-1"], "과학적 연구 목적의 가명정보 처리(제28조의2 제1항)"),
        (["PIPA-28의2-1"], "동의하지 않은 사람의 영상을 연구용으로: 동의 없이 가명정보 처리(제28조의2 제1항)"),
        (["PIPA-2-1", "GUIDE-가명-2026.3"], "얼굴 밖의 모습으로 식별: 쉽게 결합해 알아볼 수 있는 정보(제2조 제1호 나목)와 특이한 신체 특징(가명 안내서)"),
        (["PIPA-2-1", "GUIDE-가명-2026.3"], "쉽게 결합 판단 기준: 제2조 제1호 나목(입수 가능성 등)과 처리 목적 · 환경(가명 안내서)"),
        (["PIPA-2-1", "GUIDE-가명-2026.3"], "이용자가 대상자를 아는 경우: 쉽게 결합(제2조 제1호 나목)과 처리 환경에 따른 식별성(가명 안내서)"),
        (["PIPA-2-1", "GUIDE-가명-2026.3"], "영상 가명처리 방법과 수준: 가명처리의 정의(제2조 제1호의2)와 비정형데이터 기준(가명 안내서)"),
        (["PIPA-15-1"], "동의 범위 안의 이용(제15조 제1항 제1호, 수집 목적의 범위)"),
        ([], "내부 이용자 한정과 안전조치(제28조의4 등)는 필수 묶음의 구간 밖이다"),
    ],
    "R04": [
        (["PIPA-2-1", "GUIDE-이동형-2024.9"], "법인 차량 번호판의 개인정보 해당성: 정의(제2조 제1호)와 자동차등록번호 사례(안내서)"),
        (["PIPA-2-1", "GUIDE-이동형-2024.9"], "등록번호와 다른 정보의 결합: 제2조 제1호 나목과 안내서의 예외(DB와 쉽게 결합)"),
        (["PIPA-2-1"], "살아 있는 개인에 관한 정보(제2조 제1호 본문)"),
        (["PIPA-2-1", "GUIDE-이동형-2024.9"], "대여 차량 번호판으로 특정 개인을 알아볼 가능성: 쉽게 결합(제2조 제1호 나목)과 안내서의 예외"),
        (["GUIDE-이동형-2024.9"], "번호판 비식별 처리 기준: 안내서 Q8(일반적으로 가명처리 필요 없음, 예외)과 사례"),
        (["PIPA-2-1"], "공개 영상이 개인정보 처리인지: 먼저 개인정보 해당성(제2조 제1호)"),
        ([], "휴대용 기기 촬영 영상의 공개(제25조의2 · 제17조)는 R04의 필수 묶음에 없다"),
        (["PIPA-2-1", "GUIDE-이동형-2024.9"], "쉽게 결합 판단 기준: 제2조 제1호 나목(입수 가능성 등)과 안내서의 '쉽게 결합할 수 있는 특수한 상황'"),
    ],
}


def group_label(group: list[str] | tuple[str, ...]) -> str:
    return "|".join(group)


def build_relevance(bundles: list[dict[str, Any]]) -> dict[str, Any]:
    rows = []
    for item, marks in RELEVANCE.items():
        queries = yaml.safe_load((SET_DIR / item / "retrieval_queries.yaml").read_text(encoding="utf-8"))["queries"]
        if len(queries) != len(marks):
            raise SystemExit(f"{item}: 질의 {len(queries)}개, 표시 {len(marks)}개")
        labels = [group_label(b["group"]) for b in bundles if b["item"] == item]
        for number, (query, (related, why)) in enumerate(zip(queries, marks, strict=True), 1):
            unknown = [label for label in related if label not in labels]
            if unknown:
                raise SystemExit(f"{item} 질의 {number}: {item}의 묶음이 아님 {unknown}")
            rows.append({"item": item, "number": number, "query": query, "bundles": related, "why": why})
    empty = sum(1 for r in rows if not r["bundles"])
    return {
        "version": 1, "design": "40 §4.2", "made": MADE, "spans": SPANS_FILE.name,
        "rule": "질의마다 그 항목(기본)의 필수 묶음 가운데, 묶음의 구간이 질의의 주된 질문에 직접 답하는 것만 표시한다(관련 주제일 뿐인 것은 빼고 이유를 적는다). 관련 묶음이 없는 질의는 Recall@B · Precision@B 평균에서 빼고 개수를 적는다. 변형 항목에만 있는 묶음은 빠진다(한계)",
        "counts": {"queries": len(rows), "withoutBundles": empty, "used": len(rows) - empty},
        "queries": rows,
    }  # fmt: skip


# ---------- writing and checking ----------


def dump(data: dict[str, Any]) -> str:
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=100000)


def write(path: Path, text: str) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def build() -> None:
    if PIN_FILE.exists():
        raise SystemExit(f"{PIN_FILE.name}이 있다: 고정된 표는 덮어쓰지 않는다(새 판은 v2로)")
    store = CorpusStore(ROOT / "data" / "corpus")
    spans = build_spans(store)
    bundles = build_bundles()
    table = {"version": 1, "design": "40 §4.1", "made": MADE, "goldset": "privframe-rag-v1 0.6.0", "rules": RULES,
             "counts": {"bundles": len(bundles), "spans": len(spans), "alternatives": sum(len(b["alternatives"]) for b in bundles)},
             "spans": spans, "bundles": bundles}  # fmt: skip
    write(SPANS_FILE, dump(table))
    write(RELEVANCE_FILE, dump(build_relevance(bundles)))
    print(f"썼다: {SPANS_FILE.name} (묶음 {len(bundles)}, 구간 {len(spans)}), {RELEVANCE_FILE.name}")


def check() -> None:
    problems: list[str] = []
    table = yaml.safe_load(SPANS_FILE.read_text(encoding="utf-8"))
    store = CorpusStore(ROOT / "data" / "corpus")
    cache: dict[str, Any] = {}
    spans = table["spans"]
    for span_id, s in spans.items():
        text = unit_text(store, cache, s["doc"], s["unit"])
        if sha(text) != s["unitSha256"]:
            problems.append(f"{span_id}: 단위 텍스트가 바뀜")
        if text[s["start"] : s["end"]] != s["quote"]:
            problems.append(f"{span_id}: 인용이 원문 [{s['start']}, {s['end']})과 다름")
        if s["quote"] != s["quote"].strip() or not s["quote"]:
            problems.append(f"{span_id}: 인용 앞뒤 공백 또는 빈 인용")
        if s["chars"] != s["end"] - s["start"]:
            problems.append(f"{span_id}: chars 불일치")
    wanted = {(item, group) for item, group, _ in gold_bundles()}
    got = {(b["item"], tuple(b["group"])) for b in table["bundles"]}
    if got != wanted or len(table["bundles"]) != len(wanted):
        problems.append(f"묶음이 정답셋과 다름: 없음 {sorted(wanted - got)}, 남음 {sorted(got - wanted)}")
    if got != key_chunk_bundles():
        problems.append("묶음이 설계 39 key-chunks.yaml과 다름")
    if len(got) != 42:
        problems.append(f"묶음 {len(got)}개 (42개여야 함)")
    used = set()
    for b in table["bundles"]:
        name = f"{b['item']} {group_label(b['group'])}"
        if not b["alternatives"]:
            problems.append(f"{name}: 대체안 없음")
        for alt in b["alternatives"]:
            if alt["authority"] not in b["group"]:
                problems.append(f"{name}: 묶음 밖 근거 {alt['authority']}")
            if not alt["spans"]:
                problems.append(f"{name}: 구간 없는 대체안")
            for span_id in alt["spans"]:
                used.add(span_id)
                if span_id not in spans:
                    problems.append(f"{name}: 없는 구간 {span_id}")
                elif spans[span_id]["doc"] != doc_of(alt["authority"]):
                    problems.append(f"{name}: {span_id}가 {alt['authority']}의 문서({doc_of(alt['authority'])})에 있지 않음")
        keys = [tuple(a["spans"]) for a in b["alternatives"]]
        if len(set(keys)) != len(keys):
            problems.append(f"{name}: 같은 대체안이 두 번")
    unused = sorted(set(spans) - used)
    if unused:
        problems.append(f"쓰이지 않는 구간 {unused}")
    relevance = yaml.safe_load(RELEVANCE_FILE.read_text(encoding="utf-8"))
    labels = {(b["item"], group_label(b["group"])) for b in table["bundles"]}
    rows = relevance["queries"]
    if len(rows) != 32:
        problems.append(f"고정 질의 {len(rows)}개 (32개여야 함)")
    for row in rows:
        queries = yaml.safe_load((SET_DIR / row["item"] / "retrieval_queries.yaml").read_text(encoding="utf-8"))["queries"]
        if queries[row["number"] - 1] != row["query"]:
            problems.append(f"{row['item']} 질의 {row['number']}: 질의 문장이 정답셋 파일과 다름")
        problems += [f"{row['item']} 질의 {row['number']}: 없는 묶음 {label}" for label in row["bundles"] if (row["item"], label) not in labels]
        if not row["why"]:
            problems.append(f"{row['item']} 질의 {row['number']}: 이유 없음")
    if problems:
        print("\n".join(problems))
        raise SystemExit(f"문제 {len(problems)}건: 해시를 고정하지 않았다")
    lines = [f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}" for path in (SPANS_FILE, RELEVANCE_FILE)]
    if PIN_FILE.exists() and PIN_FILE.read_text(encoding="utf-8").splitlines() != lines:
        raise SystemExit(f"고정된 해시와 다르다: {PIN_FILE.name}")
    write(PIN_FILE, "\n".join(lines) + "\n")
    c = table["counts"]
    print(f"검사 통과: 묶음 {c['bundles']} · 대체안 {c['alternatives']} · 구간 {c['spans']} · 고정 질의 {len(rows)} (관련 묶음 없음 {relevance['counts']['withoutBundles']})")
    print("\n".join(lines))


if __name__ == "__main__":
    {"build": build, "check": check}[sys.argv[1] if len(sys.argv) > 1 else "check"]()
