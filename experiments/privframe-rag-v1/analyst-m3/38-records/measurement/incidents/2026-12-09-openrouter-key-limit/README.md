# 2026-12-09 본 측정 1차 — OpenRouter 키 한도로 멈춤

## 무슨 일

- 본 측정 144회를 동시 3으로 시작했다(2026-12-08T19:27Z). 처음 4회는 끝났다.
- 그 뒤 OpenRouter 키의 총 사용 한도 $50에 닿았다. 남은 140회는 첫 모델 호출에서 실패했다.
  - `PaymentRequiredResponseError` 121회: "requires more credits, or fewer max_tokens… You requested up to 32000 tokens, but can only afford 24283~29792"
  - `ForbiddenResponseError` 19회: "Key limit exceeded (total limit) $50.04 of $50.00 used; does not reset. Limit: Per-API key limit."
- 2회는 몇 번 호출한 뒤 실패해 돈을 썼다: cb48 $0.0933, 9bfc $0.0493.
- 키 상태 조회(무료, 2026-12-09): 키 한도 $50, 남은 한도 $0, 사용 $50.04. 계정 크레딧 총 $100, 사용 $50.04이므로 계정 잔액은 약 $49.96이다.

## 분류

- 계획 §5 E0-2b **실행 환경 결함(한도)** 이다. 분석가 수행 실패가 아니다.
- 후보 비교에는 넣지 않는다. 같은 조건으로 다시 돌린다.

## 끝난 4회는 그대로 쓴다

| 조건 | 항목 · 회차 | 실행 | 비용 |
|---|---|---|---|
| m3-p2 | R01 · 1 | eval_1208192758_a037 | $0.272 |
| m3-m2a | R01 · 1 | eval_1208192758_eeeb | $0.263 |
| m3-p1 | R01 · 1 | eval_1208192758_0d12 | $0.437 |
| m3-p3 | R01 · 1 | eval_1208193239_ddbd | $0.231 |

- 네 실행의 기록 전체에 한도 오류 문자열("Key limit exceeded", "PaymentRequired", "requires more credits")이 없다. ddbd는 한도에 닿은 동안에도 돌았지만, 그 안의 호출은 모두 성공했다.
- 기록 점검표(m3_records)는 본 측정이 끝난 뒤 144회 전체에 돌린다.

## 한 일 (데이터)

- `data/evalruns/privframe-rag-v1/runs/m3-*.jsonl`에서 이 140행을 옮겼다. 실행기는 label 파일에 있는 행을 "끝난 것"으로 보기 때문이다(`forkrun._done`).
  - 원본: `m3-*.jsonl.original`
  - 옮긴 행: `failed-rows.jsonl`
- 실패한 실행 폴더(`data/cases/eval_*`)는 지우지 않았다. 위 파일의 `case`로 찾을 수 있다.
- `--dry`로 확인했다: "분기 실행 140회 남음 · 지금까지 $8.69".

## 다시 시작하려면

1. 사용자가 OpenRouter에서 키 한도를 올리거나 없앤다. 남은 140회는 약 $37~$54이다. 사용 $50.04 위로 최소 $60 여유, 곧 한도 $110 이상이 필요하다.
2. 계정 잔액($49.96)이 높은 추정치($54)에 모자라므로, 크레딧을 $20 이상 충전한다.
3. 아래 명령으로 다시 시작한다. 비용 상한은 $86에서 $71로 낮췄다(`../../logs/cost.md`).

```
cd backend && R=$PWD/../experiments/privframe-rag-v1/analyst-m3/38-records && \
nohup uv run --no-sync --group models privframe-eval fork-run \
  privframe-rag-v1/R01 privframe-rag-v1/R02 privframe-rag-v1/R03 privframe-rag-v1/R04 \
  privframe-rag-v1/R01@V1 privframe-rag-v1/R01@H1 privframe-rag-v1/R02@V1 privframe-rag-v1/R02@H1 \
  privframe-rag-v1/R03@V1 privframe-rag-v1/R03@V2 privframe-rag-v1/R03@H1 privframe-rag-v1/R04@V1 \
  --bases $R/setup/bases.json \
  --arm m3-m2a=m2a --arm m3-p1=m2a-p1 --arm m3-p2=m2a-p2 --arm m3-p3=m2a-p3 --arm m3-p4=m2a-p4 --arm m3-p5=m2a-p5 \
  --turns 2 --parallel 3 --max-usd 71 --spent-before 7.49 \
  --log $R/measurement/logs/main.log --yes > $R/measurement/logs/main-2.out 2>&1 &
```

## 측정에 미치는 영향

- 끝난 4회는 모두 R01 1회차이고, 남은 140회는 나중에 돈다. 기준 실행(인식)은 고정이다. 분석가 모델 · 프로필 · 검색 색인은 바뀌지 않는다. 따라서 시간이 벌어진 것 말고는 조건이 같다.
- 시간 차이로 OpenRouter 제공자 배정이 달라질 수 있다. E0-3(제공자 분포)에서 1차 4회와 2차를 나눠서도 본다.
