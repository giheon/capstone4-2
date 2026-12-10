# 33. 임베딩 모델 비교: KURE-v1 · KURE-v3 · EVE-Legal · Qwen3-8B · OpenAI 3-large

작성 2026-11-30 · 상태 **측정 끝, 결정 없음**(기본 임베딩은 KURE-v1 그대로)
- **뒤의 결정 (2026-12-10, 사용자):** RAG 실험의 출발점으로 KURE-v3를 쓰기로 했다. v6에서 임베딩만 바꾼 `service-yolo-plate-fusion-v8`(c0a4b510, 색인 `caab0dc50cf9`)을 서비스 기본값으로 했다. 분석가 실행으로는 아직 측정하지 않았다(33.10).
- 요청: "지금 사용하고 있는 청커로 qwen3-embedding-8b, kure-v3, openai-3-large, EVE-Embed-1.1-Legal 임베딩모델로 다 만들어놔."
  - OpenAI는 저장소 `.env`의 키로 부르고, 나머지는 OpenRouter에 있으면 OpenRouter, 없으면 로컬로 돌린다.
- 사용자가 고른 것: 만들고 측정까지 · Qwen 지시문은 도메인 일반 지시문 · 시험 통과 뒤 단위별 커밋.
- 분석가 실행, LLM 호출, 정답 변경은 없다. 유료는 API 임베딩뿐이고 약 $0.30이 들었다.

## 33.1 결론

1. **지금 시스템 설정(hybrid + 리랭커)에서는 임베딩을 바꿔도 분석가가 받는 근거가 거의 같다.**
   - 필수 근거 묶음 168개 가운데 전달된 수는 다섯 모델 모두 71~73개다.
   - 이 차이(3개 이하)는 KURE-v1 자신을 다시 돌렸을 때의 흔들림(1개)과 같은 크기다.
2. **임베딩 자체의 차이는 dense만 쓰고 리랭커를 끈 설정에서만 드러난다.**
   - 순서는 KURE-v3 ≈ Qwen3-8B > KURE-v1 > EVE-Legal > OpenAI 3-large이다.
   - 차이는 주로 조문에서 난다. OpenAI 3-large는 한국어 dense가 확연히 약하다(전달 55, 조문 19/120).
3. **리랭커와 BM25가 임베딩의 차이를 대부분 메운다.** KURE-v1의 고정 질의 recall@8은 dense만이면 11/15, dense + 리랭커면 14/15다.
4. **그래서 ②(검색했지만 전달되지 않음)의 병목은 임베딩보다 질의 표현과 결과 구성 쪽에 가깝다.** 설계 30 §30.7과 같은 방향이다. 가설 수준이다(33.7).
5. **쓸모**
   - 리랭커를 빼거나 dense만 쓰는 구조를 시험한다면, 로컬 무료인 KURE-v3나 API인 Qwen3-8B가 KURE-v1보다 낫다.
   - 지금 구조에서 임베딩 교체는 RAG 단계의 우선순위가 낮다.

## 33.2 모델과 설정 (모델 카드에서 확인)

| 후보 id | 모델 | 실행 | 차원 | 질의 · 문서 접두어 | 확인한 곳 |
|---|---|---|---|---|---|
| `kure-v1` (기준, 서비스 기본) | nlpai-lab/KURE-v1 | 로컬 | 1024 | 없음 | 기존 색인 `83c60240f7fd` |
| `kure-v3` | nlpai-lab/KURE-v3 | 로컬(OpenRouter에 없음) | 2048 | `"query: "` · `"passage: "` | `config_sentence_transformers.json`의 prompts. `default_prompt_name`이 null이라 `encode()`가 스스로 붙이지 않으므로 options로 넣었다 |
| `eve-embed-legal-1.1` | ysmeta/EVE-Embed-1.1-Legal | 로컬(OpenRouter에 없음) | 1024 | 없음 | 카드의 "No instruction prefix is required". CLS 풀링. dragonkue/BGE-m3-ko를 한국어 판례로 미세조정한 모델(카드의 자체 보고) |
| `qwen3-embedding-8b-api` | qwen/qwen3-embedding-8b | OpenRouter API, 제공자 Nebius(bf16) 고정 | 4096 | 질의에만 지시문, 문서에는 없음 | 카드의 `f'Instruct: {task}\nQuery:{query}'` |
| `openai-3-large` | text-embedding-3-large | OpenAI API | 3072 | 없음 | OpenAI 문서 |

- **Qwen3 지시문**(도메인 일반, 평가셋 낱말 없음): `Instruct: Given a question about Korean personal information and portrait-right law, retrieve the statutes, guidelines and decisions that answer it\nQuery:`
  - 대화에서는 "Query: "(공백 있음)로 말했지만, 카드의 공식 형식과 ST 설정의 query 프롬프트가 모두 공백 없이 끝나서 공백 없이 썼다.
- **OpenRouter 제공자 고정**: qwen3-embedding-8b의 제공자는 Nebius(bf16) · DeepInfra · SiliconFlow(fp8) 셋이다. 문서와 질의가 같은 배포에서 임베딩되도록 Nebius 하나로 고정하고 대체 경로를 껐다.
- **로컬 Qwen3-8B**(기존 후보 `qwen3-embedding-8b`)는 쓰지 않았다. API가 있어 16GB 메모리에 올릴 필요가 없었다.

## 33.3 구현

- `core/retrieval.py`: `OpenAIEmbedder`를 `EMBEDDERS["openai-embeddings"]`로 등록했다. 카탈로그에는 이 어댑터 이름이 이미 있었지만 구현이 없었다.
  - OpenAI 호환 `POST {base}/embeddings`를 httpx로 부른다. `openai` 패키지는 설치돼 있지 않다.
  - options
    - `api`: openai(`OPENAI_API_KEY`, 기본) | openrouter(`OPENROUTER_API_KEY`)
    - `query_prefix` · `passage_prefix`: `SentenceTransformerEmbedder`와 같다
    - `provider`: OpenRouter 전용. 순서대로, 대체 없이
    - `batch`: 기본 64
  - 벡터는 L2 정규화한다. 429 · 5xx · 네트워크 오류는 지수 백오프로 6번까지 다시 시도한다.
  - 키가 없으면 `RetrievalError`를 낸다. 오류 메시지에서 키는 지운다.
  - API 색인의 `meta.json`에 `api_usage`(요청 · 글 · 토큰 · 보고된 비용)를 남긴다. 지문에는 들어가지 않는다.
- `core/settings.py`: `openai_api_key`(OPENAI_API_KEY) 필드를 더했다.
- `configs/pipeline/catalog.yaml`
  - `kure-v3`에 접두어 options를 넣었다.
  - 새 후보 셋: `qwen3-embedding-8b-api`, `openai-3-large`, `eve-embed-legal-1.1`
  - 기존 후보의 id · 기본값과 `configs/eval/conditions.yaml`은 그대로다.
- 시험 5개(`tests/test_core_retrieval.py`, MockTransport)
  - 접두어 · 정규화 · 배치 · 순서
  - api에 따른 URL · 키 선택, 키 없음
  - 재시도와 키 비노출
  - 색인 meta의 `api_usage`
  - 모든 `rag.embedding` 후보의 어댑터가 구현돼 있음
- **지문**
  - 기본 프로필(baseline-v2 · claude-api · budget-saver)의 색인 지문은 전후 모두 `83c60240f7fd`이고, `privframe-corpus index`가 다시 만들지 않고 연다.
  - research-max는 kure-v3에 접두어가 들어가 지문이 `5310d40db57b` → `caab0dc50cf9`로 바뀌었다. 만든 적 없는 색인이었고, 이번에 만든 KURE-v3 색인과 사양이 같다.

## 33.4 색인

모두 청커 structured, 코퍼스 service-v1, 조각 3,791개다.

| 임베딩 | 지문 | 차원 | 임베딩 시간 | 비용 |
|---|---|---|---|---|
| KURE-v1 (기존) | `83c60240f7fd` | 1024 | (2026-11-19에 만듦) | 0 |
| KURE-v3 | `caab0dc50cf9` | 2048 | 1,355초(내려받기 포함 1,564초, 다른 작업과 GPU 공유) | 0 |
| EVE-Legal | `fd4f94f7d257` | 1024 | 576초(792초) | 0 |
| Qwen3-8B (OpenRouter) | `f3e358203f6c` | 4096 | 540초 | 1,526,574토큰, 보고된 비용 $0.0153 |
| OpenAI 3-large | `27b022c4ba24` | 3072 | 81초 | 2,150,619토큰, 약 $0.28 |

- 질의 임베딩 비용은 합쳐 1센트가 안 된다.
- EVE-Legal은 `tokenizer_config`의 model_max_length가 384라 긴 조각이 잘린다. 조각 길이는 중앙값 538자, 99%가 1,453자다.

## 33.5 측정 방법

- 색인마다 **같은 질의 문자열**을 자기 모델과 자기 접두어 · 지시문으로 임베딩한다.
- 벡터 저장소는 Chroma hnsw의 cosine 거리다. 벡터가 단위 길이라 내적과 같다.
- BM25(Kiwi)와 리랭커(KURE-Reranker-nano)는 모든 색인에 같다. 그래서 hybrid에서 생기는 차이는 dense 쪽에서만 온다.
- 설정 셋
  - **system**: hybrid-rrf + 리랭커(실행들이 쓴 설정)
  - **dense**: dense만 + 리랭커
  - **dense-norerank**: dense만, 리랭커 없음(임베딩만의 성능)
- **(a) 고정 질의 recall@8**: `privframe-eval retrieval`. privframe-rag-v1 R01~R04(필요 근거 15)와 privframe-v0 S01~S05(30)
- **(b) 재현**: `analysis/privframe-rag-v1/embedding_compare.py`
  - single-intake · single-r5n의 48회(기본 · 변형)에서 실행된 search_law 호출 57번을 그대로 다시 보낸다. 거절된 호출은 뺀다.
  - 필수 근거 묶음 168개(기본 60 / 변형 108)를 세 가지로 센다.
    - (i) **전달**: 다시 보낸 결과에 묶음의 구성원이 있음(채점기의 전달과 같은 판정)
    - (ii) **1단계 상위 20 안**: 그 실행의 어느 질의로든 도구가 뽑는 순위의 상위 20 안
    - (iii) **고정 참조 질의**: 상위 20 안, 그리고 한 질의 검색의 상위 8 안
  - 리랭커 점수는 (질의, 조각) 쌍마다 한 번 계산해 재사용한다(약 36분).
- **검산**: KURE-v1 system 재현을 기록과 대조했다.
  - 같은 실행 46/48, 같은 호출 55/57, 같은 묶음 167/168이다.
  - 다른 1건은 r5n R03@H1(91b2)의 가명 가이드라인이다. 재현에서는 전달되고 기록에서는 전달되지 않았다.
  - 리랭커 점수 재사용을 끄고(`--exact-rerank`) 다시 돌려도 46/48이었고, 묶음 단위 결과는 재사용한 쪽과 완전히 같았다(`embedding-compare.kure-v1-exact.json`).
  - 다르게 나오는 실행은 돌릴 때마다 바뀐다(51b7 ↔ 37e3). 설계 30에서 본 순위 경계의 흔들림이다.
  - 기록상 전달은 71개(기본 32 / 변형 39)다.

## 33.6 결과

### (a) 고정 질의 recall@8 — R01~R04 / S01~S05

| 임베딩 | system | dense + 리랭커 | dense만 |
|---|---|---|---|
| KURE-v1 (기준) | 14/15 · 17/30 | 14/15 · 15/30 | 11/15 · 9/30 |
| KURE-v3 | 14/15 · 16/30 | 14/15 · 18/30 | 13/15 · 17/30 |
| EVE-Legal | 13/15 · 15/30 | 13/15 · 15/30 | 11/15 · 11/30 |
| Qwen3-8B | 13/15 · 16/30 | 14/15 · 16/30 | 12/15 · 15/30 |
| OpenAI 3-large | 13/15 · 15/30 | 12/15 · 13/30 | 7/15 · 8/30 |

- R 세트에서는 모두 R01 제17조를 놓친다. system에서 EVE · Qwen3 · 3-large는 R02 제18조도 놓친다.

### (b-i) 재현한 검색으로 전달된 묶음 — 전체 (기본/변형), 168개 중

| 임베딩 | system | dense + 리랭커 | dense만 |
|---|---|---|---|
| KURE-v1 | 72 (32/40) | 72 (32/40) | 73 (32/41) |
| KURE-v3 | 72 (32/40) | 72 (31/41) | 75 (28/47) |
| EVE-Legal | 72 (32/40) | 68 (31/37) | 69 (28/41) |
| Qwen3-8B | 71 (33/38) | 77 (35/42) | 74 (31/43) |
| OpenAI 3-large | 73 (30/43) | 69 (32/37) | 55 (23/32) |

- 근거 종류는 조문 120 · 지침/안내서 40 · 판례 8이다(결정은 필수 0).
- system에서는 다섯 모두 조문 40~41, 지침 23~25, 판례 7이다.
- dense만의 조문은 KURE-v1 34, KURE-v3 40, EVE 33, Qwen3 38, 3-large 19이다.

### (b-ii) 그 실행의 어느 질의로든 1단계 상위 20 안

리랭커는 상위 20 안에서 순서만 바꾸므로 dense + 리랭커와 dense만의 값이 같다.

| 임베딩 | hybrid | dense | dense의 조문(/120) |
|---|---|---|---|
| KURE-v1 | 141 (53/88) | 131 (50/81) | 90 |
| KURE-v3 | 138 (52/86) | 134 (52/82) | 94 |
| EVE-Legal | 138 (51/87) | 122 (49/73) | 79 |
| Qwen3-8B | 140 (53/87) | 136 (53/83) | 95 |
| OpenAI 3-large | 141 (53/88) | 108 (45/63) | 69 |

### (b-iii) 고정 참조 질의

| 임베딩 | 상위 20 (hybrid / dense) | 상위 8 (system / dense + 리랭커 / dense만) |
|---|---|---|
| KURE-v1 | 148 / 136 | 148 / 148 / 112 |
| KURE-v3 | 148 / 148 | 148 / 148 / 132 |
| EVE-Legal | 148 / 160 | 140 / 140 / 112 |
| Qwen3-8B | 148 / 160 | 140 / 148 / 128 |
| OpenAI 3-large | 152 / 148 | 140 / 120 / 72 |

## 33.7 해석 (가설 수준)

- 1단계 후보(상위 20)에 묶음이 들어오는 수는 hybrid에서 138~141로 모두 같다. BM25가 dense의 빈자리를 채운다.
- 전달(i)이 후보(ii)보다 훨씬 적다(72 대 141). 후보에 있던 묶음이 최종 결과에 들지 못하는 곳은 결과 구성(POOL 20 → 최종 몫)과 질의 표현이다. 임베딩이 아니다.
- 임베딩만 놓고 보면 Qwen3-8B가 1단계 후보를 가장 많이 모으고, KURE-v3가 recall@8과 전달에서 가장 고르다.
- EVE-Legal은 법률 미세조정 모델인데도 KURE-v1보다 낫지 않았다. 384토큰 잘림과, 학습 데이터가 판례라 조문 · 지침 검색과 결이 다른 것이 까닭일 수 있다. 확인하지 않았다.

## 33.8 한계

- 표본이 작다. 항목 · 변형 12개, 고유 묶음 42개다. 실행 수(4)만큼 겹쳐 셌으므로 차이 4는 대략 고유 묶음 1개다.
- 같은 개발 세트다. 질의는 분석가가 KURE-v1 결과를 보며 쓴 것이라 기준 모델에 유리하다.
- 재현은 결과가 달랐다면 분석가가 다르게 검색했을 가능성을 반영하지 못한다.
- "상위 20 안"은 조문 몫이 작아 후하게 나온다.
- Ranker는 표준지침(STD)을 본 검색에서만 순위를 매긴다. 그래서 조문 몫 자리로 들어오는 경로를 놓친다. hybrid의 지침 상위 20이 28/40인데 상위 8은 40/40인 까닭이다.
- EVE-Legal은 384토큰에서 잘린다.

## 33.9 진행 중 생긴 일

- 로컬 두 모델을 임베딩하는 동안 GPU · 메모리가 다른 측정과 겹쳤다. 그래서 KURE-v1 recall 실행 하나를 중간에 끊고 다시 돌렸다. 결과에는 영향이 없다.
- 카탈로그의 KURE-v3 노트는 "접두어 필요"라고만 적혀 있었고 options가 없었다. 그대로 색인을 만들었다면 접두어 없이 임베딩됐을 것이다. 카드에서 확인해 넣었다.

## 33.10 남은 결정 (사용자)

- 기본 임베딩은 바꾸지 않는다(결정할 근거가 없다).
  - **2026-12-10 사용자 결정으로 바뀜:** 분석가 프롬프트를 m2a로 고정하고 RAG 실험으로 넘어가면서, 시스템 설정에서는 차이가 없고 dense만 쓸 때 더 나은 KURE-v3를 기본으로 했다. 프로필 `service-yolo-plate-fusion-v8` = v6 + `rag.embedding: kure-v3`. 이전 분석가 측정(설계 35~39)은 모두 KURE-v1(v6 이하)에서 했으므로, v8의 결과와 바로 비교하려면 검색이 바뀐 것을 조건 차이로 적어야 한다.
- RAG 단계에서 리랭커를 빼거나 dense 비중을 바꾸는 구조를 시험한다면, 임베딩 후보는 KURE-v3(로컬 무료)와 Qwen3-8B API다.

## 산출물

- `data/evalruns/privframe-rag-v1/analysis/embedding-compare.json`, `embedding-compare.kure-v1-exact.json`
- `data/evalruns/privframe-v0/partchecks/retrieval.rag.<id>[.dense[.none]].json` 15개. 실험실 화면이 읽는다. 기존 `retrieval.rag.json`은 그대로다.
- 색인 `data/corpus/index/{caab0dc50cf9, fd4f94f7d257, f3e358203f6c, 27b022c4ba24}`
