"""m3-m2a (RAG 있음) vs m3-norag (RAG 없음): 기존 채점 줄의 평균과 실행 수, 항목별 표. 새 지표는 없다."""
import json
import sys
from collections import defaultdict
from statistics import mean

RUNS = "data/evalruns/privframe-rag-v1/runs/{}.jsonl"
ARMS = sys.argv[1:] or ["m3-m2a", "m3-norag"]


def load(label):
    return [json.loads(line) for line in open(RUNS.format(label))]


rows = {a: load(a) for a in ARMS}
for a, rs in rows.items():
    status = defaultdict(int)
    for r in rs:
        status[r["status"]] += 1
    cost = sum(r["costUsd"] + (r.get("responderUsd") or 0) for r in rs)
    print(f"{a}: {len(rs)}회 {dict(status)} 비용 ${cost:.3f} 평균 {mean(r['seconds'] for r in rs):.0f}초")

keys = sorted({k for rs in rows.values() for r in rs for k in r["lines"]})
print("\n| 줄 | " + " | ".join(f"{a} 평균 (n)" for a in ARMS) + " |")
print("|---|" + "---|" * len(ARMS))
for k in keys:
    cells = []
    for a in ARMS:
        vals = [r["lines"][k] for r in rows[a] if r["lines"].get(k) is not None]
        cells.append(f"{mean(vals):.3f} ({len(vals)})" if vals else "—")
    print(f"| {k} | " + " | ".join(cells) + " |")

focus = [k for k in ("gold.result.exposure", "gold.result.over", "gold.analysis.mask", "gold.analysis.keep", "gold.analysis.cited", "gold.analysis.grounded", "gold.analysis.misused") if k in keys]
print("\n항목별 (회차 평균)")
items = sorted({(r["item"].split("/")[-1] + ("@" + r["variant"] if r["variant"] else "")) for rs in rows.values() for r in rs})
print("| 항목 | " + " | ".join(f"{k.split('.')[-1]} {a.split('-')[-1]}" for k in focus for a in ARMS) + " |")
for it in items:
    cells = []
    for k in focus:
        for a in ARMS:
            vals = [r["lines"].get(k) for r in rows[a] if (r["item"].split("/")[-1] + ("@" + r["variant"] if r["variant"] else "")) == it and r["lines"].get(k) is not None]
            cells.append(f"{mean(vals):.2f}" if vals else "—")
    print(f"| {it} | " + " | ".join(cells) + " |")
