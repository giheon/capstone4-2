"""두 조건이 인용한 근거의 종류 · 쓰임 · 판례 실재(코퍼스 등록부 기준). 최종 제출(m1-submissions.json의 마지막)을 읽는다.
RAG 있음은 근거 ID의 문서로 등록부의 종류를 읽고, RAG 없음은 분석가가 적은 인용 표기에서 종류를 추정한다(casework_m1.recalled).
실행: uv run --no-sync python experiments/privframe-rag-v1/rag-off/scripts/authority_kinds.py [라벨 ...] (기본 v10-rag v10-norag, 이름이 norag로 끝나면 검색 없음)"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

from privframe.core.analyst.agents.casework_m1 import recalled

REGISTRY = {json.loads(line)["doc_id"]: json.loads(line) for line in open("data/corpus/registry.jsonl")}
CASE = re.compile(r"(\d{2,4}\s?[가-힣]{1,3}\s?\d{2,})")


def kind_of(evidence_id: str, searched: bool) -> str:
    if not searched:
        return recalled(evidence_id)["kind"]
    doc = evidence_id.split("#")[0]
    return REGISTRY.get(doc, {}).get("kind") or ("law" if doc in ("pipa", "pipa-enf") else doc.split("-")[0])


for label in sys.argv[1:] or ["v10-rag", "v10-norag"]:
    searched = not label.endswith("norag")
    runs = [json.loads(line) for line in open(f"data/evalruns/privframe-rag-v1/runs/{label}.jsonl")]
    kinds, uses, analyses, cases = Counter(), Counter(), 0, []
    for run in runs:
        final = json.loads((Path("data/cases") / run["case"] / "analyst/m1-submissions.json").read_text())[-1]
        for analysis in final["analyses"]:
            analyses += 1
            for authority in analysis.get("authorities") or []:
                kind = kind_of(authority["evidence_id"], searched)
                kinds[kind] += 1
                uses[authority["use"]] += 1
                if not searched and kind in ("prec", "detc"):
                    cases += [m.replace(" ", "") for m in CASE.findall(authority["evidence_id"])]
    print(f"== {label}: 분석 {analyses}, 근거 {sum(kinds.values())}")
    print("   종류:", dict(kinds.most_common()), "| 쓰임:", dict(uses))
    if cases:
        found = [c for c in cases if any(c in (v.get("citation") or "") or c in (v.get("title") or "") for v in REGISTRY.values())]
        print(f"   판례 {len(cases)}건 중 코퍼스에 있음 {len(found)}건:", Counter(cases).most_common())
