# 31. 코드베이스 구조 정비 설계 (검수 대기)

작성 2026-11-28 · 상태 **설계 · 검수 대기**. 읽기만 해서 만들었다. 코드 · 설정 · 기록은 하나도 바꾸지 않았다. 검수 전에는 리팩토링하지 않는다.

- 근거: 백엔드 · 프런트엔드 · 설정 · 평가셋 · 문서의 전수 조사 두 건(읽기 전용, 2026-11-28)과 그 위의 확인.
  - LOC, 줄 번호, import 그래프(ast로 계산), 후보가 동작이 되는 경로, 저장 형식을 조사했다.
- 출발점이 된 이전 논의
  - 외부 제안: 큰 디렉터리 개편, 후보 레지스트리, 후보별 파일 `strategies/r1.py …`, 명명 · 용어 정리.
  - 1차 검토: 후보가 안 보이는 원인은 디렉터리가 아니라 규칙의 뜻이 흩어진 것 · 계보와 상태의 부재 · 용어다.
  - 합의: 전수 조사 뒤에 판단하고, 기존 원칙도 다시 본다.
- 제약
  - 동작 · 프롬프트 · 서비스 기본값 · 실험 조건을 바꾸지 않는다.
  - 미채택 후보를 포함한 모든 후보를 재현할 수 있어야 한다.
  - 기준 구조(r2 + 사람 확인 / r5n)가 아직 정해지지 않았으므로, 어느 쪽이든 받아들일 수 있어야 한다.
  - 프롬프트 엔지니어링과 유료 실험은 하지 않는다.

## 31.1 결론

| 안 | 판단 | 까닭 (증거) |
|---|---|---|
| (A) 지금 배치 그대로, 후보 등록표만 | 부족 | 안전장치의 빈틈 · 기록 출처 · 문서 상태는 그대로 남는다 |
| **(B) 단계별 정비: 안전장치 → 등록표 → 용어 · 문서 → 응집도가 낮은 큰 파일만 쪼갬 → RAG 확장 준비** | **권함** | 이득이 큰 곳(규칙의 뜻, 기록 출처, 사라진 안전장치)은 파일을 옮기지 않고 고칠 수 있다. 옮겨서 이득이 분명한 곳만 옮긴다 |
| (C) 큰 디렉터리 개편 · 후보별 파일 | 권하지 않음 | 규칙의 차이는 불 값 여섯 개다. r4 · r5는 r3과 코드가 같고 r7은 r6의 인자 순서만 다르다. 후보별 파일은 약 350줄의 복제나 7단 상속이 된다. RAG 하위 패키지는 10~40줄짜리 클래스 하나씩이 된다. 테스트 35개 · 분석 스크립트 5개 · 진입점 · 문서 216곳이 깨진다. 계층은 이미 순환이 없다 |

- **ID는 바꾸지 않는다.** 부품 · 후보 · 조건 ID를 바꾸면 동작이 바뀐다.
  - 규칙 ID(r2 · r3 · r6)는 모델이 읽는 도구 설명 안에 들어 있다.
  - 설정 해시가 바뀐다.
  - 조건 이름은 `data/`의 기록 라벨이다.
  - 그래서 이름 정리는 화면 표시 이름 · 문서 · 비공개 식별자에서만 한다.
- **기준 구조를 정하지 않아도 된다.** 두 구조는 등록표의 두 줄이다. 기준은 설정 값 하나(카탈로그 기본값 / 서비스 프로필 / RAG 실험의 기준 조건)로 정한다. 코드는 어느 쪽이 기준인지 모른다.

## 31.2 지금의 구조 (사실)

### 31.2.1 계층과 크기

```
backend/src/privframe/            24,920 LOC   (테스트 8,141 · 분석 스크립트 1,699)
├── core/        14,488   파이프라인 · 에이전트 · RAG · 지각 · 렌더 · 프롬프트
│   ├── agents/   2,036   analyst ⚑ · casework ⚑ · research · verifier · planner
│   └── perception/ 1,865
├── service/      6,157   app ⚑ (라우트 59) · runner · experiments · pipeline_store · scoring ⚑ · goldset …
└── harness/      4,274   evalset · smoke · issuejudge · goldaudit · toolaudit · precedents · annotate …

의존: core ← service ← harness   (위로 향하는 import 0, 최상위 순환 0, 함수 안 지연 순환 2)
```

- ADR-0005는 "harness와 service는 core만 부른다"고 적었다. 실제로는 harness가 service(goldset · scoring · runner · responder · partcheck)에 기댄다. 문서를 실제에 맞춘다.
- 응집도가 낮은 파일(⚑)

| 파일 | LOC | 섞인 책임 |
|---|---|---|
| `core/graph.py` | 1,103 | 단계 저장소 키 · 지각 노드 · 사람 확인 · **분석가 어댑터 두 구조(575–769)** · 계획 · 검토 · 렌더 · 보고 · 그래프 조립 |
| `core/agents/analyst.py` | 676 | **공용 에이전트 기반**(상태 · 의존 · 예산 · 검색 · 질의 정리)과 **기준(baseline) 구조 전용**(스키마 · 게이트 · 검증 · 체크리스트) |
| `core/agents/casework.py` | 784 | 단일 · 위임 구조의 스키마 · 게이트 · 검증 · 정리 · 도구, 규칙별 분기 |
| `core/prompts.py` | 1,087 | 파이프라인 글(§1–4) + 평가 도구 글(§5) + 코퍼스 선별 글(§6) |
| `service/scoring.py` | 1,387 | 상자 기하 · 대상 추적 · 조문 이름 맞춤 · 쟁점 · 근거 · 사실 · 반영 · 근거 사용 · 줄 서식 |
| `service/app.py` | 852 | 라우터 네 개(cases · runs · lab · meta)와 요청 모델 21개 |
| `core/retrieval.py` | 710 | 등록표 · 색인 · 검색 + 도구의 열람 표시(read · outline) |

### 31.2.2 후보가 동작이 되는 길

```
catalog.yaml ──parse──▶ Catalog ──resolve(profile, overrides)──▶ ResolvedProfile ──▶ Services.part(slot).candidate
                                   └─ 모르는 ID는 슬롯 기본값으로 조용히 바뀜 (pipeline.py:261)
분기 방식 네 가지
  ① 후보 ID 등록표: CHUNKERS · TOKENIZERS · STORES · MODES        (rag.chunking · bm25 · store · retrieval)
  ② 어댑터 등록표 + ref: EMBEDDERS · RERANKERS · llm · vlm · 지각   (rag.embedding · reranker · 모델 부품)
  ③ 실행 가능 판정: RUNNABLE · retrieval.support · support          (실험실 점검만)
  ④ 코드 속 ID 비교: 분석가 부품 전부(아래), rag.results · seed · corpus, planner.method …
```

**분석가 규칙의 뜻이 흩어진 곳** (지금)

```
casework.py:52-57   LATER ─ TWO_LAYERS ─ EXPLAINED ─ NO_ISSUE ─ TARGETLESS ─ QUERIES_FIRST   (튜플 6개)
prompts.py:226-228  bodies = {...}  ·  R5 머리글 규칙 목록(EXPLAINED와 같은 집합을 다시 적음)
                    └─ 모르는 ID → r1 글 (조용히)
casework.py:68      rules_of: 위임 구조는 "r2"로 고정
fixture.py:45-49    규칙이 아니라 도구 스키마를 보고 맞춤
규칙 하나 추가 = 5~6개 파일 (r5n: casework · prompts · fixture · test · conditions · catalog)
```

### 31.2.3 후보의 계보 · 상태가 있는 곳 (지금)

| 무엇 | 어디 | 문제 |
|---|---|---|
| 계보 | 카탈로그 note 산문("규칙 N + …"), 조건 note, 설계 28 §28.1 표, 코드 튜플 | 기계로 읽을 수 있는 것은 스냅샷의 `resolved`뿐이다 |
| 채택 상태 | 카탈로그 `default`, 설계 28 "판정" 칸, ADR, 조건 YAML 주석(`multi`) | 148개 note 가운데 결정 문서를 대는 것은 24개다. `status`는 `planned`만 알아듣는다 |
| 측정 기록 | `conditions.yaml`의 `measured`(꼴이 정해지지 않은 문자열) | 도구 판(T0/T1/T2) 칸이 없고, 기록 라벨(`-fix` · `-t2`)은 조건이 아니다 |
| **r5n의 상태** | 카탈로그 · 조건 · 설계 27 · 28 · ADR-0023: "RAG 단계 실험 기준"(정해진 것처럼). 설계 30: 결정 없음. 사용자: 아직 정하지 않음 | **서로 다르다. 31.6의 결정이 필요하다** |

### 31.2.4 안전장치의 빈틈

| 모델이 받는 것 | 지금 고정하는 것 |
|---|---|
| 측정 조건 14개의 시스템 글 · 도구 스키마 · 첫 메시지 · 풀린 부품 | `test_model_inputs` + 스냅샷 |
| 측정한 프롬프트 상수 90개 | `test_core_prompts`의 MEASURED(**이름으로**) |
| 판정 지시문 | 해시 시험 |
| **실행 중 글**: 답 뒤 알림(`SINGLE_R2_ANSWERS`), 게이트 사유(`SINGLE_R5_GATE_SAME`), 검증 · 정리 · 알림 메시지 | **없음** |
| **다른 단계의 지시문**: 후보 확인(`CANDIDATE_CHECK_PROMPT`, 측정 조건이 씀), 사람 확인 선택(`INTAKE_SELECT_PROMPT`), 검증 에이전트, 조사 노트 | **없음** |
| 스키마 클래스의 설명문 · 이름(모델에 스키마 설명 · 제목으로 감) | 스냅샷으로만. "글은 한 파일" 시험은 잡지 못한다 |
| `.replace()`로 만든 글(R6 · R5N 본문) | 바꿀 문장이 없어도 아무 말이 없다 |

### 31.2.5 저장 데이터와 호환성

- JSON 기록(case.json · events.jsonl · score.json · issue-judge*.json · report.json)에는 파이썬 모듈 경로가 없다.
- 체크포인트(SqliteSaver): 그래프 상태는 dict다. 모듈을 옮겨도 직렬화에는 영향이 없을 것이다. 다만 데이터베이스를 직접 열어 확인하지는 않았다.
- **이름에 민감한 것**
  - 그래프 노드 이름
  - 에이전트 이름 `legal_analyst`와 미들웨어 이름 `validate` (체크포인트 네임스페이스)
  - `STATE_VERSION`
  - 후보 ID: `resolve`가 모르는 ID를 조용히 바꾼다.
  - 후보 `ref`: 단계 저장소 키에 들어간다.
- **기록에 없는 것**: 어느 색인 판(지문)과 검색 설정으로 돌았는지. 설계 30 §30.7.0에서 재현을 결과로만 확인할 수 있었다.
- API: 라우트 59개. 응답은 형이 없는 dict다. 프런트엔드 `contract.ts`(911줄)가 손으로 맞춘다.

### 31.2.6 중복과 비공개 이름의 교차 사용

| 중복 | 합칠 수 있나 |
|---|---|
| `_args`(issuejudge · toolaudit), `_merge_dict`(graph · analyst) | 같다. 합친다 |
| JSON 읽기(`graph._read` · `scoring._json` · 30곳 안팎의 인라인) | 실패 처리가 다르다. 하나의 도움 함수에 두 모드로 |
| `iou`(세 곳) | 0 처리만 다르다. 합칠 때 결과가 같은지 시험한다 |
| `box_at`(세 곳) | **뜻이 다르다. 합치지 않는다**(점수가 바뀐다) |
| 검색 질의 정리(`analyst._queries` 대 `issuejudge.searches`) | **일부러 다르다. 합치지 않는다**(판정 입력이 바뀐다) |
| 실행에 쓴 코퍼스 목록(`scoring.Corpus.for_case` · `evalset._corpus_of`) | 하나로 합친다 |

- 다른 모듈의 비공개 이름을 가져다 쓰는 곳
  - 패키지 안: `research` → `analyst._queries` · `_searched_before` · `_blocked` · `_executed`, `casework` → `analyst._inspection_frames`, `toolaudit` → `analyst._queries`, `selection` → `parsers._body` 외, `candidatecheck` · `annotate` → `evalset._*`
  - 분석 스크립트 5개: `evalset._corpus_of`, `scoring._json` · `_delivered` · `_corpus_doc`, `issuejudge._gold` · `_args`

## 31.3 개편 뒤의 구조

### 31.3.1 디렉터리 (전 → 후)

```
전                                         후 (★ 바뀜 · ☆ 새로 · 나머지 그대로)
backend/src/privframe/                     backend/src/privframe/
├── core/                                  ├── core/
│   ├── agents/                            │   ├── agents/
│   │   ├── analyst.py   (공용+기준 구조)  │   │   ├── base.py        ☆ 공용 에이전트 기반(상태·예산·검색·질의 정리, 공개 이름)
│   │   │                                  │   │   ├── analyst.py     ★ 기준(baseline) 구조만 + 공용 이름 다시 내보냄
│   │   ├── casework.py                    │   │   ├── casework.py    ★ 규칙 튜플 → rules.RULES 조회
│   │   │                                  │   │   ├── rules.py       ☆ 분석가 규칙 등록표(규칙마다 한 줄)
│   │   ├── research.py · verifier.py      │   │   ├── research.py · verifier.py · planner.py
│   │   └── planner.py                     │   │   └── adapters.py    ☆ graph.py의 분석가 어댑터(두 구조의 첫 메시지·계약 변환)
│   ├── graph.py   (1,103)                 │   ├── graph.py      ★ 노드 · 그래프 조립만 (노드 이름 그대로)
│   ├── prompts.py (1,087)                 │   ├── prompts/      ★ 한 곳에 세 파일 (글은 바꾸지 않음)
│   │                                      │   │   ├── __init__.py   파이프라인 글 다시 내보냄 (from privframe.core import prompts 그대로)
│   │                                      │   │   ├── pipeline.py   §1–4
│   │                                      │   │   ├── evaluation.py §5 판정 · 응답기 · 정답 점검
│   │                                      │   │   └── selection.py  §6 코퍼스 선별
│   ├── retrieval.py · chunking.py …       │   ├── retrieval.py · chunking.py … (그대로, 31.5에서 다시 판단)
│   └── …                                  │   └── …
├── service/                               ├── service/
│   ├── app.py (라우터 4)                  │   ├── app.py        ★ 앱 조립만
│   │                                      │   ├── routes/       ☆ cases.py · runs.py · lab.py · meta.py (경로 그대로)
│   └── …                                  │   └── …
├── harness/                               ├── harness/
│   └── …                                  │   ├── replay.py     ☆ 기록된 질의를 다른 검색 후보로 다시 넣기(31.5)
│                                          │   └── …
backend/analysis/privframe-rag-v1/         backend/analysis/privframe-rag-v1/   ★ 비공개 이름 대신 공개 이름
configs/pipeline/catalog.yaml              configs/pipeline/catalog.yaml        ★ 후보마다 lineage · decision 칸 더함(ID · 기본값 그대로)
configs/eval/conditions.yaml               configs/eval/conditions.yaml         ★ measured의 꼴을 정함(도구 판 · 기록 라벨 · 결정 문서)
docs/                                      docs/
├── design/ 01–31 · README                 ├── design/  (번호 · 경로 그대로) ★ 문서마다 맨 위에 상태 줄(현재 · 기록 · 대체됨)
│                                          ├── current/system.md      ☆ 지금의 시스템을 처음부터 끝까지(기본 파이프라인 · 후보 · 기준)
│                                          ├── candidates.md          ☆ 등록표에서 만든 후보 목록(손으로 고치지 않음, 시험이 최신인지 확인)
├── adr/ 0001–0023                         ├── adr/  ★ 머리에 superseded-by · updated 칸
GLOSSARY.md                                GLOSSARY.md ★ 용어 12개 더함, 충돌 정리(31.4)
```

- **옮기지 않는 것**
  - `core` · `service` · `harness`의 경계: 순환이 없다.
  - RAG 모듈들: 31.5에서 다시 판단한다.
  - `scoring.py`: 크지만 하나의 채점 규칙(2.2)이다. 쪼개면 분석 스크립트 · 시험의 결합이 늘어난다.
  - 평가셋 폴더: 경로가 정답 격리 규칙(설계 29.2)과 6개 이상의 모듈에 박혀 있다.
  - 문서 번호와 경로: 링크 197곳과 코드 속 문서 번호 인용 182곳이 기대고 있다.
- **"글은 한 파일" 원칙의 재검토**
  - 원칙의 목적은 둘이다. 모델이 읽는 글을 한 곳에서 검토하는 것, 측정한 글을 고정하는 것.
  - 파일 하나를 패키지 하나(`core/prompts/`)로 바꿔도 두 목적은 그대로다.
  - 바뀌는 것은 소비처(파이프라인 · 평가 도구 · 선별)가 갈린다는 점뿐이다. 그래서 단위를 "한 파일"에서 "한 패키지"로 바꾸기를 권한다.
  - 상수 이름 · 글 · 해시는 그대로다. `from privframe.core import prompts` 경로도 그대로 쓸 수 있게 한다.

### 31.3.2 후보 관리: 등록표 하나, 나머지는 만들어 냄

```
                    ┌────────────────── configs/pipeline/catalog.yaml (사람이 쓰는 원본) ──────────────────┐
                    │ 후보: id · label · short · adapter · ref · note  (그대로)                               │
                    │      + lineage:  {based_on: r5, changes: "검색의 issue 묶음을 뺌"}            ☆        │
                    │      + decision: {state: undecided|adopted|service_default|rejected|                    │
                    │                          kept_for_reproduction|option|unimplemented, docs: [...]}  ☆   │
                    └───────────────┬─────────────────────────────────────────────────┬────────────────────┘
                                    │                                                 │
    core/agents/rules.py ☆          │ 시험: 카탈로그의 analyst.rules ID = RULES의 키    │ configs/eval/conditions.yaml
    RULES = {                       │       (모르는 ID는 시험에서 실패)                  │  measured: {at, gold, tools: T2,
      "r2":  Rule(later=True, body="R2"),                                             │    records: [single-r5n], docs: [...]} ★
      "r5n": Rule(later=True, two_layers=True, explained=True,                         │
                  search_issue=False, head="R5", body="R5N"),                          ▼
      … }                           └───────────▶  tools/candidates (생성기) ──▶ docs/candidates.md ☆
                                                    · 후보마다 계보 · 상태 · 구현 위치(ref) · 조건 · 기록 · 결정 문서
                                                    · 조건 사이의 차이는 스냅샷의 resolved에서 계산(한 부품만 다름)
                                                    · 시험: 만든 파일이 최신이 아니면 실패
```

- **새 칸을 쓰는 까닭**
  - 두 파서(`core/pipeline.py`, `mock/pipeline.ts`)는 모르는 칸을 버린다. 그래서 새 칸을 더해도 동작 · 해시 · 실험실 화면이 그대로다.
  - 기존 `status`는 `planned`만 알아들어서 다른 값을 쓰면 버려진다. 그래서 쓰지 않는다.
  - 실험실 화면에 보이게 하려면 계약 · 목업 · 백엔드 파서를 함께 넓혀야 한다. 그것은 뒤 단계에서, 따로 승인받는다.
  - 실험실에서 카탈로그를 쓰는 두 경로가 새 칸을 지우지 않는지 시험으로 확인한다(조사에서 확인하지 못한 점).
- **`decision.state`의 값**
  - `undecided` · `service_default` · `adopted` · `rejected` · `kept_for_reproduction` · `option` · `unimplemented`
  - r2 + 사람 확인은 `service_default`, r5n은 `undecided`(RAG 실험 기준 후보). 31.6에서 결정을 받는다.
  - `unimplemented`: 카탈로그에 있지만 코드가 없는 후보(contextual · qdrant-local · openai-3-small 등)다. 지금은 실험실에서 고를 수 있어 보이고, 실행 중에야 실패한다.
- **규칙 등록표 `rules.py`**
  - 규칙마다 한 줄에 다음 칸을 둔다: 답 뒤 재검토, 두 층 제출, 설명, 검색 issue, 대상 없음, 질의 먼저, 머리글, 본문, 질문 스키마, 제출 스키마.
  - 튜플 여섯 개와 `prompts.py`의 중복 목록, 모르는 ID의 r1 대체를 없앤다.
  - 새 규칙은 한 줄과 글 상수만 더하면 된다.
  - 동작이 그대로인지는 스냅샷 · 규칙 시험(`test_core_casework`의 32개)이 확인한다.
  - 위임 구조의 r2 고정은 등록표에 `delegated_rules: "r2"`로 적는다.

### 31.3.3 파일별 변경 내역 (단계별)

| 단계 | 파일 | 변경 | 동작 | 검증 |
|---|---|---|---|---|
| **0 안전장치** | `tests/test_core_prompts.py` | 실행 중 글 · 다른 단계 지시문 · 스키마 설명문을 MEASURED에 더함(해시) | 그대로 | 시험 자체 |
| | `tests/test_model_inputs.py` | 시험 묶음에 사람 확인 · 후보 확인 입력을 더함 | 그대로 | 스냅샷 다시 생성 1회 |
| | `core/prompts.py` | `.replace()`로 만든 R6 · R5N 본문에 assert | 그대로 | 해시 |
| | `tests/test_core_pipeline.py` | 조건 · 프로필의 모든 후보 ID가 카탈로그에 있는지 확인 | 그대로 | — |
| | `tests/` 새 시험 | API 라우트 목록(경로 · 메서드 59개) 스냅샷 | 그대로 | — |
| | `tests/` 새 시험 | 옛 사례의 체크포인트 · 상태 읽기(사례 몇 개를 고정해 `manager.state`) | 그대로 | — |
| **1 등록표** | `core/agents/rules.py` ☆ · `casework.py` · `prompts.py` | 튜플 → `RULES` | 모르는 규칙 ID: r1 대체 → 오류 (알려진 ID는 그대로) | 스냅샷 · 규칙 시험 · 재채점 160회 |
| | `configs/pipeline/catalog.yaml` | lineage · decision 칸(ID · 기본값 · note 그대로) | 그대로 | 해시 · e2e 47 |
| | `configs/eval/conditions.yaml` | measured를 구조화(값은 옮겨 적기만) | 그대로(코드가 안 읽음) | 스냅샷(resolved) |
| | `tools/candidates` ☆ · `docs/candidates.md` ☆ | 후보 목록 생성기와 최신 시험 | — | 시험 |
| **2 용어 · 문서** | `GLOSSARY.md` | 용어 12개, 충돌 정리(31.4) | — | — |
| | `docs/current/system.md` ☆ · `docs/design/*` 머리 · `docs/adr/*` 머리 | 지금의 시스템 문서, 상태 줄, superseded-by | — | 끊긴 링크 검사 |
| | README · 설계 README · ADR-0005 · 0022 · 0023 · 설계 24–28 상태 줄 | 낡은 서술 고침(31.4.3) | — | — |
| | 끊긴 참조 · 옮긴 경로 | 문서 속 1.0 경로 · `analysis/*.py` 경로 · 낡은 줄 번호 | — | 링크 검사 |
| | 프런트엔드 화면 표시 이름 | "모델 후보" → "부품 카탈로그" 등(ID는 그대로) | 화면 글만 | e2e |
| **3 응집도** | `core/agents/base.py` ☆ · `analyst.py` | 공용 기반과 기준 구조를 나눔, 비공개 이름을 공개로(옛 이름은 다시 내보냄) | 그대로 | 스냅샷 · 전체 시험 |
| | `core/agents/adapters.py` ☆ · `graph.py` | 분석가 어댑터를 옮김(노드 이름 그대로). 시험의 monkeypatch 대상도 옮김 | 그대로 | 스냅샷 · 체크포인트 시험 |
| | `core/prompts/` ★ | 세 파일로(상수 · 글 그대로) | 그대로 | 해시 · 스냅샷 |
| | `service/routes/` ☆ · `app.py` | 라우터 네 개를 나눔 | 그대로 | 라우트 스냅샷 · e2e |
| | `harness/issuejudge.py` · `toolaudit.py` · `core/util.py` | `_args` · `_merge_dict` · JSON 읽기를 하나로 | 그대로 | 재채점 · 분석 산출물 바이트 비교 |
| | `scoring.py` · `evalset.py` | 실행의 코퍼스 목록 구하기를 하나로 | 그대로 | 재채점 160회 |
| | `backend/analysis/*` | 공개 이름으로 | 그대로 | 산출물 바이트 비교(이미 있는 방법) |
| | `docs/adr/0005` | 실제 계층(core ← service ← harness)으로 | — | — |
| **4 RAG 준비** | `core/events.py` · `runner.py` | `run.start`에 색인 지문 · 검색 설정(청킹 판, 임베딩 · 리랭커 ref, top_k, 풀)을 **더함** | 기록만 늘어남 | 옛 기록 읽기 시험 |
| | `scoring.py:123, 131` | 문단 찾기가 `structured`를 박아 둔 것 → 실행의 청킹 후보 | 그대로(지금 기록은 모두 structured) | 재채점 |
| | `harness/replay.py` ☆ | 기록된 질의를 검색 후보 조합에 다시 넣고 채점(설계 27.13 · 30.7) | 새 도구 | 지금 색인으로 기록 재현(47/48) |
| | `core/stages.py` · `mock/stage.ts` | 분석 구간의 부품 목록을 백엔드 · 목업이 같게. `analyst.verifier`를 넣을지 정함 | 실험실에서 고를 수 있는 것이 달라짐 | **따로 승인** |

## 31.4 명명과 용어

### 31.4.1 원칙

- 식별자(부품 · 후보 · 조건 · 노드 · 에이전트 이름)는 바꾸지 않는다. 바꾸는 것은 화면의 표시 이름 · 문서 · 비공개 식별자뿐이다.
- 모델이 읽는 이름(스키마 클래스 이름 · `_ko`로 끝나는 칸)은 바꾸지 않는다.
- 새 이름은 다음을 따른다.
  - 모듈 이름은 하는 일로 짓는다(`casework`처럼 쓰는 사람만 아는 이름은 새로 만들지 않는다).
  - 다른 모듈에서 쓰는 함수는 `_` 없이 둔다.
  - "끔"을 나타내는 후보 ID는 새로 만들 때 `off` 하나로 쓴다. 기존 `none` · `disabled`는 그대로 둔다.

### 31.4.2 용어 충돌과 정리 (GLOSSARY에 더할 것)

| 지금 | 뜻이 둘 이상 | 정리 |
|---|---|---|
| 기준 구조 | r2 + 사람 확인 · r5n · `baseline` 구조 · `baseline-v2` 프로필 · Glossary의 Baseline | **서비스 기본 구조**(지금 r2 + 사람 확인), **실험 기준 조건**(RAG 실험이 대는 조건, 미정), **기준선 구조**(`analyst.structure=baseline`, 0–1단계) |
| 규칙 | 분석가 작업 규칙 r1–r7 · 채점 규칙 2.1/2.2 · 규칙 계획(planner.method=rule) · 선별 규칙 D1–D13 | **작업 규칙**(analyst.rules), **채점 규칙**, **규칙 계획**, **선별 기준** |
| 변형 / variant | 시나리오 변형(V1 · H1) · 실험실 조합(`variant`, base · v1) | 문서: **변형**은 시나리오 변형만, 실험실 것은 **조합**. 코드 ID는 그대로 두고 Glossary에 적는다 |
| T1 | 도구 판 T0–T2 · 평가 항목 유형 T1–T4 · v0 "T1 풍경" | 도구 판은 **도구 판 T0–T2**로만 쓴다 |
| D1 … | 도구 결함 D1–D9 · 코퍼스 선별 D1–D13 · 다이어그램 D1–D10 | **결함 D1–D9**, **선별 D1–D13** |
| S1 … | 판단 사슬 S1–S7 · v0 항목 S01–S05 | **사슬 단계 S1–S7** |
| 후보 | 카탈로그 후보 · 지각 검출 후보 · 코퍼스 후보 | **부품 후보** · **검출 후보** · **코퍼스 후보** |
| 단계 | 실험 단계 · RAG 단계 · 계획의 단계 · 파이프라인 단계 | **실험 단계**(번호), **파이프라인 단계**(노드) |
| 사람 확인 / identity | 사람 확인(코드 `intake`) · 신원(사람 묶음 확인, 코드 `identity`) | 그대로 두고 대응을 적는다 |

- 새로 더할 용어: 작업 규칙, 조건, 기록 라벨, 도구 판, 실행 결함, issue 묶음, 두 층 제출, 판정 대상, 사슬 단계, 흔들림(±2), 원인 ①②③, 채점 규칙 2.1/2.2.
- Glossary의 Analysis · Keep · Legal Explanation은 r3/r5 동작을 일반 정의로 적었다. "작업 규칙에 따라 다르다"로 고친다.

### 31.4.3 낡은 서술 (2단계에서 고침)

- README: "기준선은 아직 재지 않았습니다", smoke.yaml 색인.
- 설계 README: ADR 범위 "0001~0018", 변경 기록이 11-21에서 멈춤.
- 설계 24–27의 상태 줄, 설계 21 §12.6 "진행 중", "부품 27개"(실제 36개), `/facts` 경로.
- ADR-0023: 마지막 줄(27.14.1에서 이미 정함), 제목의 2항(채택하지 않음).
- ADR-0022: 제목이 서비스 구조(r2, 한 층)를 말하지 않는다.
- Glossary: 대상의 파일 메타데이터(ADR-0016에서 뺌), 계획자의 기본(지금은 규칙 계획).
- 카탈로그 규칙의 `ref`가 `prompts.py`와 `casework.py`로 섞여 있다. 등록표로 하나로 맞춘다.
- 카탈로그 기본값 `analyst.max_question_rounds`는 2인데, 모든 프로필 · 조건은 3이다. 기본값을 고치면 동작이 바뀌므로, **고치지 않고 적어 둔다**.
- 표본 수 불일치: 판례 시험 `probe.yaml`은 37개인데, ADR-0020 · 설계 28은 36/36을 인용한다.

## 31.5 RAG 실험의 확장성

- **지금 새 검색 후보를 더하는 길** (예: 청킹 하나)
  1. 함수를 더하고 `CHUNKERS`와 `VERSIONS`(색인 지문)에 넣는다.
  2. 카탈로그에 넣는다.
  3. 조건을 더하고 스냅샷을 다시 만든다.
  4. 채점의 문단 찾기가 `structured`를 박아 둔 것을 확인한다.
- 등록표는 이미 있으므로, 디렉터리를 옮겨서 얻는 것은 적다.
- **실제로 막는 것**
  - 실행 기록이 색인 지문과 검색 설정을 남기지 않는다(31.3.3의 4단계).
  - 실행의 코퍼스 목록을 구하는 구현이 둘이다.
  - 분석가와 RAG를 나눠 재는 도구가 분석 스크립트에만 있다. 설계 30 §30.7이 보였듯 ①·②의 귀속이 섞이므로, 기록된 질의를 고정해 다시 넣는 하네스 명령이 RAG 실험의 뼈대다.
  - 코드 없는 후보가 고를 수 있어 보인다(`unimplemented` 표시).
- **`rag/` 패키지** (corpus · parsers · sources · lawgokr · casetext · chunking · retrieval · knowledge · selection, 약 3.6k LOC)
  - 응집은 있다. 그러나 후보가 잘 보이게 하는 데는 거의 도움이 되지 않는다.
  - 시험 7개, 분석 스크립트 2–3개, 문서 경로가 깨진다.
  - **RAG 실험 설계가 이 모듈들을 넓게 고친다고 정해질 때, 그 첫 작업으로 옮기기를 권한다.** 지금은 보류한다.

## 31.6 결정해 주실 것

| # | 결정 | 권하는 것 |
|---|---|---|
| 1 | 정비 범위 | (B) 0 → 1 → 2 → 3 → 4 순서. 단계마다 검수 |
| 2 | r5n의 상태 표기 | 카탈로그 · 조건 · 설계 27 · 28 · ADR-0023의 "RAG 단계 실험 기준(정해짐)"을 **"실험 기준 후보, 미정"**으로 고친다. 서비스 기본은 r2 + 사람 확인 그대로 |
| 3 | "글은 한 파일" → "한 패키지" | 바꾼다(상수 · 글 · 해시 · import 경로 그대로) |
| 4 | 모르는 규칙 ID를 r1로 대체하던 것을 오류로 | 바꾼다. 알려진 ID의 동작은 그대로이고, 시험이 확인한다 |
| 5 | 실험실이 분석 구간에서 `analyst.verifier`를 다루게 할지, 백엔드 · 목업 목록 맞추기 | 동작이 바뀌므로 4단계에서 따로 정한다 |
| 6 | `rag/` 패키지 | 보류. RAG 실험 설계에서 정한다 |
| 7 | `run.start`에 색인 지문 · 검색 설정 더하기 | 더한다. 기록만 늘고 동작은 그대로다 |

## 31.7 진행 방식과 충돌 피하기

- 단계마다 git worktree에서 따로 하고 커밋을 나눈다. 단계마다 아래를 모두 통과시킨다.
  - 스냅샷 · 해시 · 전체 시험(지금 465개) · e2e 47
  - 재채점 160회 바이트 동일
  - 분석 산출물(structure_summary · variant_chain) 바이트 동일
  - 옛 체크포인트 읽기 · 라우트 스냅샷
- 프롬프트 작업과의 순서
  - 0 · 2단계는 같은 파일을 거의 건드리지 않아 함께 해도 된다.
  - 1 · 3단계는 `casework.py` · `prompts.py`를 바꾼다. 같은 시기에 프롬프트를 구현하지 않는다.
  - 프롬프트 작업이 먼저면, 새 규칙을 포함해 옮긴다. 정비가 먼저면, 새 규칙은 등록표 한 줄로 더한다.
- RAG 실험과의 순서: 4단계가 RAG 실험의 준비다. RAG 실험은 따로 지시를 받은 뒤 시작한다.
- 비용: 모두 무료다. 모델 호출이 없다.
