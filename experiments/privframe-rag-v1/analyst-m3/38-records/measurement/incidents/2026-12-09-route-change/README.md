# 2026-12-09 모델 호출 경로 변경 — 분석가를 Anthropic API로, 본 측정을 v6에서 처음부터

## 무슨 일

- **사용자 결정 (2026-12-09):** "오픈라우터는 vlm에만 사용하고 나머진 클로드, 오픈ai api로."
- 지금까지 설계 38의 분석가(Claude Sonnet 5.5)는 v5 프로필의 `llm.analyst: claude-sonnet-5.5`를 따라 OpenRouter를 거쳤다. 해당하는 실행은 V5 스모크 12회와 본 측정 1차 4회다.
  - 계획서 §1에 "설계 36·37과 다른 점: 분석가 경로 Anthropic 직접 → OpenRouter"라고 한 줄 적었을 뿐, 사용자에게 따로 확인받지 않았다.
- **경로 차이가 행동 차이로 이어진다.** `core/infra/llm.py`는 분석가의 `effort="medium"`을 Anthropic 경로에만 보낸다. OpenRouter 경로는 이 값을 보내지 않는다. 그래서 OpenRouter로 돈 실행은 설계 35~37(Anthropic 직접, effort medium)과 추론 설정이 달랐다.
  - OpenRouter 호출 기록을 조회한 결과 모두 "Claude Platform on AWS"가 처리했다. 모델은 같다.

## 바꾼 것

| 무엇 | 전 | 후 |
|---|---|---|
| 서비스 기본 프로필 | `service-yolo-plate-fusion-v5` (fe981c3e) | `service-yolo-plate-fusion-v6` (108bce49) |
| `llm.analyst` | `claude-sonnet-5.5` (OpenRouter) | `claude-sonnet-5-5-api` (Anthropic API) |
| `llm.planner` (규칙 계획이라 호출 안 함) | `gpt-5.4` (OpenRouter) | `gpt-5.4-api` (OpenAI API, 새 후보) |
| `llm.review_guide` (호출 안 함) | `claude-sonnet-5.5` (OpenRouter) | `claude-sonnet-5-5-api` |
| `llm.auditor` (호출 안 함) | `gemini-3.1-pro` (OpenRouter) | `gpt-5.4-api` (분석가와 다른 회사, 설계 §5.6) |
| `llm.report` (호출 안 함) | `solar-pro4` (OpenRouter) | `claude-haiku-5-5-api` |
| VLM 셋 | qwen3.6-35b-a3b (OpenRouter) | 그대로 |

- v6의 나머지 선택과 값은 v5와 같다. 영상 처리 부품도 같으므로 V0 기준 실행(v5)에서 분기해도 관찰은 v6과 같다.
- **코드:** `llm.py`에 `openai` 경로(ChatOpenAI)를 더했다. 카탈로그에는 어댑터 `openai`와 후보 `gpt-5.4-api`(llm.planner · llm.auditor)를 더했다.
  - 이를 위해 의존성 `langchain-openai>=1.7,<1.8`을 더했다. 1.8은 langchain-core 1.9를 요구한다. 1.7로 묶으면 기존 패키지는 하나도 바뀌지 않는다(`uv lock` 결과: 추가 3개 langchain-openai 1.7.4 · openai 3.66.0 · tiktoken 0.14.0, 변경 0).
- 기존 프로필 해시는 모두 그대로다(v4 68d378fd, v5 fe981c3e). 테스트가 고정한다.

## 측정에 미치는 영향

- OpenRouter로 끝낸 본 측정 4회(R01 1회차: m2a · p1 · p2 · p3)는 **측정값에서 뺀다.** 144회 전부를 v6 경로에서 다시 잰다.
  - 원본: `m3-*.jsonl.original`
  - 옮긴 행: `openrouter-rows.jsonl`
  - 실행 폴더는 지우지 않았다.
- V5 스모크 12회와 V4 판정 검증은 그대로 둔다. V4는 판정 모델(GPT-5.4)과 라벨의 일치를 잰 것이라, 분석가 경로와 무관하다.
- 한도 여유(E0-1)와 기록 점검표는 경로에 따라 다를 수 있다. 그래서 v6 경로로 짧은 스모크 2회를 따로 돈다. 이 2회는 본 측정에 넣지 않는다.
- E0-3(제공자 분포): 분석가는 Anthropic API 하나라 조건 간 차이가 없다. VLM 다시 보기만 OpenRouter를 거친다.
- 분석 스크립트 주의: 멈춤 사유 이름이 경로마다 다르다. OpenRouter는 `tool_calls` · `length`, Anthropic은 `tool_use` · `max_tokens`다. E0-1 · E0-2b는 둘 다 읽는다.

## v6 경로 스모크 2회 (2026-12-09T03:3xZ)

| 라벨 | 항목 | 실행 | 비용 (+응답기) | 모델 호출 | 최대 출력 | 최대 입력 | 최대 시간 | 질문 묶음 · 검색 · 재확인 |
|---|---|---|---|---|---|---|---|---|
| m3s6-m2a | R03 | eval_1209033239_a8b7 | $0.144 (+$0.0011) | 4 | 2,495 | 37,748 | 17.2 s | 1 · 1 · 0 |
| m3s6-p5 | R02@H1 | eval_1209033239_cf0c | $0.256 (+$0.0012) | 5 | 3,269 | 57,019 | 21.9 s | 1 · 1 · 0 |

- **기록 점검표:** 2회 모두 통과(`../../checklist.m3s6-m2a+m3s6-p5.json`).
- **입력 같음:** v5 스모크(m3s-m2a · m3s-p5)와 합쳐 돌려도 통과했다. 같은 영상이면 첫 사람 메시지 해시가 하나였다(R03 1, R02 1). 시스템 문구 해시도 조건별로 같다(m2a c9e2216c5a010e24, m2a-p5 11e2f3c72d1ef1c2). 경로만 바뀌었고 분석가가 받는 입력은 같다.
- **한도 여유:** 출력 3.3k/32k, 시간 22 s/300 s. 잘림 · 시간 초과 없음. 실행당 $0.80 이상이 없어 비용 상한 규칙(§6.2)은 걸리지 않는다.
- **행동 차이(관찰):** 같은 항목·조건의 OpenRouter 스모크와 비교하면 조사량이 크게 줄었다.
  - R03 m2a: 모델 호출 8 → 4, 검색 2 → 1, 질문 묶음 2 → 1, 최대 출력 9.0k → 2.5k
  - R02@H1 p5: 모델 호출 7 → 5, 검색 2 → 1, 재확인 2 → 0
  - 원인으로 가장 그럴듯한 것은 effort medium이 이번에는 실제로 전달된 것이다. 실행 2회뿐이라 확정하지 않는다. 본 측정에서 같은 조건끼리 비교하므로 후보 비교의 타당성에는 영향이 없다. 다만 설계 37 이전의 OpenRouter 기반 수치와는 직접 비교하지 않는다.

## 본 측정 다시 시작 (2026-12-09)

```
cd backend && R=$PWD/../experiments/privframe-rag-v1/analyst-m3/38-records && \
nohup uv run --no-sync --group models privframe-eval fork-run \
  privframe-rag-v1/R01 privframe-rag-v1/R02 privframe-rag-v1/R03 privframe-rag-v1/R04 \
  privframe-rag-v1/R01@V1 privframe-rag-v1/R01@H1 privframe-rag-v1/R02@V1 privframe-rag-v1/R02@H1 \
  privframe-rag-v1/R03@V1 privframe-rag-v1/R03@V2 privframe-rag-v1/R03@H1 privframe-rag-v1/R04@V1 \
  --bases $R/setup/bases.json --profile service-yolo-plate-fusion-v6 \
  --arm m3-m2a=m2a --arm m3-p1=m2a-p1 --arm m3-p2=m2a-p2 --arm m3-p3=m2a-p3 --arm m3-p4=m2a-p4 --arm m3-p5=m2a-p5 \
  --turns 2 --parallel 3 --max-usd 71 --spent-before 9.10 \
  --log $R/measurement/logs/main-v6.log --yes > $R/measurement/logs/main-v6.out 2>&1 &
```

- `--spent-before 9.10` = V0 · V1 · V4 조정 · V5 스모크 $7.35 + 1차에서 중간에 멈춘 2회 $0.143 + 빼낸 OpenRouter 4회 $1.203 + v6 스모크 $0.403.
- `--max-usd 71`: 실행기 누계에는 판정 비용(쓴 것 $2.05, 남은 것 약 $27)이 없다. 누계 $71이면 총액이 약 $100이다.
- 같은 명령을 다시 실행하면 label 파일에 있는 실행은 건너뛴다.
