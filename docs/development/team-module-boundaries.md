# 38. 영상 · 분석가 · RAG 담당 경계와 연동

작성 2026-12-03 · 사용자 승인에 따른 구현 기록. 하나의 저장소와 실행 프로그램을 유지하면서 팀원 세 명이 주로 수정하는 파일을 분리한다. 기존 프롬프트, 후보, 기본 프로필, 결과 형식과 처리 동작은 유지한다.

이 문서는 **이번에 승인한 담당 영역 분리**의 기준이다. [설계 31](../history/design/31-codebase-structure-redesign.md)의 후보 등록표 개편, 규칙 변경, 평가 도구 확장까지 구현한 것은 아니다. 이전 설계·실험 문서의 경로는 당시 코드의 기록으로 남긴다.

## 38.1 폴더와 담당

`backend/src/privframe/core/` 아래의 구조다.

```text
core/
├── video/         영상 입력·관찰·좌표·시각 검사·렌더와 영상 프롬프트
├── analyst/       질문·사실·검색 도구 사용·법률 판단·감사와 분석가 프롬프트
├── rag/           수집·파싱·선별·청킹·색인·검색·열람과 선별 프롬프트
├── contracts/     영역 사이에서 주고받는 데이터와 저장 상태
├── workflow/      전체 그래프 조립, 계획, 검토·감사 재개 연결, 보고서
└── infra/         설정·카탈로그·모델 호출·비용·이벤트·저장·실행 서비스 조립
```

| 담당 | 주로 수정할 위치 | 연관 설정·검사 |
|---|---|---|
| 영상 | `video/preprocess/`, `tracking/`, `analysis/{person,scene,text_plate}/`, `observations/`, `output/`, `vlm/`과 공통 프레임·좌표 연산 | `perception.*`, `vlm.*` 후보와 영상·좌표·후보 확인·렌더 검사 |
| 분석가 | `analyst/`의 `agents/`, `intake`, `observations`, `knowledge`, `execution`, `audit`, `prompts`, `fixture` | `analyst.*`, 분석 모델 후보; casework·intake·질문·판단·도구 검증 검사 |
| RAG | `rag/`의 `corpus`, `sources`, `lawgokr`, `parsers`, `selection`, `chunking`, `retrieval`, `knowledge`, `runtime`, `prompts` | `configs/corpus/`, `rag.*` 후보; corpus·parsers·selection·chunking·retrieval 검사 |
| 통합 조율: 분석가 담당 겸임 | `workflow/`, `contracts/`, `infra/`, `service/` 연결, `harness/` 실행 연결 | 카탈로그·프로필·평가 조건, API 및 프런트엔드 계약, 전체 회귀 검사 |

통합 조율은 다른 두 담당의 구현까지 대신 작성한다는 뜻이 아니다. 각 담당이 자신의 구현·검사를 만들고, 연결 변경을 함께 검토한다. 실제 GitHub 계정은 팀에서 배정한다. 이 역할 배정만으로 CODEOWNERS나 브랜치 보호 설정이 생기지는 않는다.

`configs/pipeline/catalog.yaml`, 프로필, `configs/eval/conditions.yaml`은 기존 형식을 유지한다. 담당 후보만 수정하더라도 같은 파일을 건드리므로 설정 변경 PR은 통합 담당과 순서를 맞춘다. 폴더 분리는 충돌을 줄이지만 공통 파일·데이터 의미의 충돌까지 없애지는 않는다.

## 38.2 workflow에 남긴 것과 옮긴 것

`workflow/graph.py`는 그래프를 만들고 노드와 연결을 등록한다. 영상 이해, 사람 확인, 법률 분석, 계획, 검토, 감사, 렌더, 출력 검증과 보고서의 전체 실행 순서를 확인할 때 이 파일부터 본다.

| 이전 위치 | 현재 구현 위치 |
|---|---|
| `graph.py`의 그래프 생성·노드·간선 등록 | `workflow/graph.py` |
| `graph.py`의 영상 단계·동일인 확인·렌더·출력 검증 | `video/nodes.py`가 각 담당 폴더의 `nodes.py`를 공개 |
| `graph.py`의 사람 확인·분석가 호출·분석 결과 변환 | `analyst/execution.py` |
| `graph.py`의 검토 안내·감사 | `analyst/audit.py` |
| `graph.py`의 계획·사용자 검토·감사 확인·보고서 연결 | `workflow/nodes.py` |
| `graph.py`의 저장 상태·reducer / 단계 결과 재사용 | `contracts/state.py` / `infra/steps.py` |
| `knowledge.py`의 근거 ID·검색/열람 표시·시드 읽기 | `rag/knowledge.py` |
| `knowledge.py`의 인용 변환·분석 체크리스트·사실 어휘 | `analyst/knowledge.py` |
| `understanding.py`의 관찰 저장·대상 구성·시간축 | `video/observations/understanding.py` |
| `understanding.py`의 분석가용 관찰 문장 | `analyst/observations.py` |
| 분석 도구의 검사 프레임 선택·좌표 계산 | `video/observations/inspection.py` |
| Planner의 실제 관찰 구간·누락 계산 | `video/observations/coverage.py` |
| `runtime.py`의 검색 색인·모델 캐시·검색 잠금 | `rag/runtime.py`의 `RagSession` |
| `prompts.py` | 각 영역의 `prompts.py`; 평가·응답기 문구는 `harness/prompts.py` |

노드 함수는 기존 `CaseState`, `CaseContext`, `Command`를 받거나 반환한다. interrupt와 재개 목적지 이름도 유지했다. 이 노드 인터페이스를 바꾸면 담당 구현만의 변경으로 볼 수 없으므로 통합 검토가 필요하다.

기존 `core.graph`, `core.domain`, `core.agents.*`, `core.perception.*`, `core.knowledge`, `core.prompts` 등의 호환 import 파일 35개는 후속 정리에서 제거했다. 테스트와 분석 스크립트도 실제 담당 모듈을 직접 참조한다. 공통 코드 12개는 `infra/`로 이동했고, `core/` 루트에는 `__init__.py`만 둔다. 이전 코드 경로를 사용하는 외부 개인 스크립트는 위 표의 현재 경로와 `infra/` 경로로 고쳐야 한다.

`infra/runtime.py`는 영역 서비스를 조립하며, `infra/fixture.py`는 각 영역의 고정 응답 구현을 조립한다. 이 조립 지점의 의존과 일반 영역 사이의 공개 인터페이스 의존을 `backend/tests/integration/test_module_boundaries.py`에서 검사한다.

## 38.3 세 가지 입출력 규격

새 필드나 새 프로토콜을 도입하지 않고 기존 자료형을 `contracts/`로 모았다. 내부 Python 필드와 웹에 보내는 camelCase 별칭도 유지한다. 프런트엔드 타입과 Python 내부 모델은 기존 서비스 변환을 거친다.

### 1. 영상 → 분석가: 관찰

- `contracts/video.py`: `VideoAsset`, `VideoUnderstanding`, `Target`, `IdentityQuestion` 등. 입력은 원본 영상과 선택 프로필, 출력은 장면·트랙·인물 묶음·글자·번호판·검출 확인 결과와 대상 목록이다. 상태에는 관찰 artifact 경로와 요약을 저장한다.
- 시간은 **원본 시간축의 초**, 처리 구간은 **시작 포함·끝 제외**. 상자는 **회전을 반영한 원본 표시 영상의 픽셀 `(x, y, w, h)`** 이다. 프록시 픽셀로 바꿔 넘기지 않는다.
- 인물·트랙·대상 ID와 원본 PTS 대응을 유지한다. 동일인 확인 결과를 반영한 뒤 분석가가 같은 대상 ID를 사용한다.
- 관찰은 관찰로 전달한다. `Fact`는 질문에 답한 내용으로만 만든다. 영상 관찰을 사용자 사실로 바꾸지 않는다.
- 분석가는 `video/api.py`의 관찰 접근·시간축·범위 조회·시각 검사 기능을 사용한다. 검사 프레임 선택 구현은 영상 담당이 수정한다.

### 2. 분석가 ↔ RAG: 검색과 열람

- 호출 형태: `search(query, k=…, kinds=…)`, `search_many(queries, …)`, `linked(text, kind)`, `read(ref, unit=None)`.
- 기존 호출자는 `Services`를 사용하고, 실제 색인 생성·캐시·잠금·검색·열람은 `rag/runtime.py`가 수행한다. 표시·근거 ID 처리는 `rag/api.py`를 통해 사용한다.
- 검색 결과는 `contracts/evidence.py`의 `Evidence`: 문서·단위·조각 ID, 원문, 표시 정보, 종류, 권위, 점수·순위, 단락 위치 등 기존 필드를 유지한다.
- 근거 ID의 `문서#단위`와 단락의 `@위치` 의미를 유지한다. 열람 결과의 `items`, `header`, `citable` 등을 기존 도구가 그대로 해석한다.
- 빈 검색 결과와 `RetrievalError`는 다르다. 열람 가능하더라도 `citable=False`이면 분석가의 인용 원장에 등록하지 않는다.
- PDF OCR은 기존 영상 OCR 구현을 `video.api.make_text_reader`로 재사용한다. RAG가 영상 내부의 비공개 모델 로더를 직접 import하지 않는다.

### 3. 분석가 → 계획 → 영상: 판단과 실행

- 분석 출력은 `Analysis`, `Requirement`, `Keep`, 질문·답변과 미확정 사항. `workflow/planner.py`가 `Plan`과 `Decision`으로 만들고, 영상 담당이 원본에 적용한다.
- 요건·결정의 대상 ID, 범위, 처리 방식, 인용, 연결된 분석 ID를 유지한다. 영상 담당이 법률 판단을 다시 하지 않는다.
- `keeps=None`과 `[]`, `necessity=None`과 `required/recommended`, m2b의 비어 있는 `applicability`는 서로 다른 의미다. 편의상 기본값을 채워 같게 만들지 않는다.
- 범위 검증과 렌더는 동일한 영상 시간축·좌표 계산을 사용한다. 출력 검사 결과는 `VerificationRow`로 반환하며, 노출 시 기존 보정·재렌더 흐름을 유지한다.
- 기존 규칙의 보수적 대체 처리와 m1 계열의 분석 실패 처리는 그대로다. 이번 작업에서 실패 정책이나 서비스 기본 규칙을 바꾸지 않았다.

## 38.4 의존 방향과 PR 규칙

`contracts`는 영역 구현을 import하지 않는다. 영상은 분석가·RAG·workflow를 import하지 않는다. RAG의 영상 의존은 공개 OCR 인터페이스만 사용한다. 분석가는 영상·RAG의 `api.py`를 사용하며 workflow를 import하지 않는다. workflow는 공개 API와 노드 진입점(`video.nodes`, `analyst.execution`, `analyst.audit`)을 조립한다.

`backend/tests/integration/test_module_boundaries.py`가 이 방향과 코퍼스별 색인 캐시 분리를 검사한다. 영역 안에서는 같은 담당의 내부 모듈을 사용할 수 있다. 서비스·CLI·공통 실행 기반은 프로그램 조립 역할을 가진다.

1. 이번 구조 변경을 먼저 통합하고 세 담당 모두 그 커밋에서 분기한다. 이동 전 경로에서 진행 중인 작업은 그 다음에 옮겨 적용한다.
2. 영역 내부 변경은 해당 담당의 코드와 검사 중심으로 PR을 만든다. 다른 담당의 파일을 함께 정리하는 작업은 별도로 분리한다.
3. 입출력 의미·상태·노드 ID를 바꾸면 생산자와 소비자가 변경 전후 예시를 함께 확인한다. 기존 저장 결과를 읽을 방법과 검사도 같은 PR에 포함한다.
4. 공통 설정·workflow·contracts 변경은 통합 담당이 겹치는 PR의 적용 순서를 조율한다. 파일을 모두에게 독점 배정한다는 뜻은 아니다.
5. 담당 검사와 전체 회귀 검사를 통과한 뒤 통합한다. 프롬프트·모델 입력 스냅샷이 달라졌다면 파일 이동으로 취급하지 않고 모델 행동 변경으로 검토한다.

## 38.5 검증 기록

- 변경 전: 백엔드 **573개 통과**, 프런트엔드 빌드 성공. 브라우저 검사는 46개 통과·1개 실패했으며 실패한 mock 구간 실험 검사는 코드 변경 없이 단독 재실행에서 통과했다.
- 변경 후: 백엔드 **580개 통과**(기존 573개와 경계·호환·캐시 검사 7개), 프런트엔드 빌드 성공, 최종 브라우저 검사 **47개 모두 통과**(모의 백엔드 41개 + 실제 백엔드 6개, workers=2).
- 기존 브라우저 실패 원인은 앞선 테스트가 만든 같은 구간의 실험 때문에 신규 양식 대신 기존 실험 안내가 표시되는 것이었다. 해당 테스트가 목록 응답을 확인하고 필요하면 “별도 실험으로 만들기”를 선택하도록 준비 과정을 보완했다. 검사 조건과 제품 코드는 그대로이며, 원인을 재현하는 두 테스트의 연속 실행도 통과했다.
- 변경 전 코드에서 r2 질문, r2 사람 확인, m1 질문, m2b 검토 대기 상태의 SQLite 체크포인트 **4개**를 별도 임시 작업 공간에 보관했다. 같은 응답으로 구 코드의 최종 결과를 확보한 뒤 대기 상태를 복원했다.
- 새 코드로 4개를 재개해 모두 완료했다. 대상·질문·사실·근거·분석·요건·유지·미확정 사항·계획·감사·출력 검증 상태가 같고, 렌더한 모든 프레임의 RGB 픽셀 SHA-256도 같다.
- 프롬프트·모델 입력·저장 결과의 기존 스냅샷 기대값을 변경하지 않았다. 카탈로그·평가 조건·의존성 잠금 파일도 그대로 유지했다.
- 추가 소스 비교: 기존 데이터 모델 31개와 프롬프트 상수·생성 함수 190개의 AST가 동일하다(패키지별 export 목록 제외). 통째로 옮긴 27개 모듈은 import를 제외한 본문이 동일하다. `ruff`, CLI 진입점 3개의 도움말, `git diff --check`도 통과했다.

자동 검사 명령은 저장소 루트 기준이다. 설치된 환경을 사용하도록 `--no-sync`를 명시했다.

```bash
uv run --no-sync ruff check backend experiments
uv run --no-sync pytest -q
cd frontend
npm run build
UV_NO_SYNC=1 npm run test:e2e -- --workers=2
```

검증 범위는 고정 응답 모델을 사용하는 실제 백엔드·영상 처리·상태 저장·브라우저 흐름이다. 외부 유료 모델의 새 추론이나 성능 재측정은 하지 않았다. 기존 모델 입력의 동일성과 실제 외부 모델이 새 요청에 같은 응답을 한다는 주장은 구분한다.


## 38.6 기록과 디렉터리 후속 정리 (2026-12-03)

실험 기록은 채택 여부와 관계없이 보존한다. [실험 지도](../../experiments/privframe-rag-v1/README.md)에서 목적 → 후보 코드·설정 → 원본 결과 → 해석·판단을 따라갈 수 있다. 기존 문서 번호와 실행 라벨은 유지했다.

| 이전 위치 | 현재 위치 |
|---|---|
| `core/` 공통 모듈 12개 | `core/infra/` |
| `backend/tests/test_*.py` | `backend/tests/{video,analyst,rag,workflow,infra,service,harness,integration}/` |
| `backend/analysis/privframe-rag-v1/` | `experiments/privframe-rag-v1/scripts/` |
| 설계 21·25~30·32 | `experiments/privframe-rag-v1/analyst-structure/` |
| 설계 24 / 33 / 34 | 같은 실험 묶음의 `dataset/` / `embedding/` / `corpus-scope/` |
| 설계 35·36과 `36-records/` | `experiments/privframe-rag-v1/analyst-m1/` |
| 설계 37과 `37-records/` | `experiments/privframe-rag-v1/analyst-m2/` |
| 나머지 설계·개발 기록과 다이어그램 | `docs/history/design/` |
| 설계 38 | 이 문서 |
| 루트의 RAG 논문 지도 PDF | `docs/research/references/` |

제거한 것은 이전 import 연결 파일 35개, 호출되지 않는 `service/scoring.py::_owners`, 프로젝트에서 참조하지 않는 일반 환경 설명 사본 `hub_env.md`다. 후보 구현·실험 보고서·원본 실행 기록·옛 정답·보류 설계는 삭제하지 않았다. `evalsets/`의 `_reference/`, `_audit/`도 그대로 보존했다. Git 밖의 `data/`와 `models/`, 사용자 편집기 설정은 유지했다.

과거 문서의 본문·측정값·판정은 유지하고 이동에 필요한 Markdown 링크만 고쳤다. 승인된 모델 입력 문구와 기대 스냅샷을 새 코드에 맞춰 재생성하지 않았다. 현재 분석 스크립트의 실행·출력 경로는 [스크립트 안내](../../experiments/privframe-rag-v1/scripts/README.md)를 따른다.


후속 정리의 최종 검증:

- 백엔드 **581개 통과**. 580개에서 `infra` 의존 경계 검사 1개가 추가됐고, 옛 import 호환 검사는 현재 경로 사용 검사로 바꿨다.
- 브라우저 **47개 통과**(mock 41 · 실제 백엔드 6, workers=2), 프런트엔드 타입 검사·빌드 성공.
- 이전 코드로 만든 대기 체크포인트 4개(r2 질문·사람 확인, m1 질문, m2b 검토)를 다시 복원해 재개했다. 최종 상태와 모든 렌더 프레임의 RGB SHA-256이 이전 결과와 일치했다.
- 실험 원본 209개, 평가셋 134개, 설정 16개, 기존 스냅샷 2개, `uv.lock` 1개: **총 362개 파일의 SHA-256 동일**. 승인 모델 문구 검사는 이동한 원문을 직접 읽어 통과했다.
- 정리 직전 파일 773개의 목록과 대조해 의도하지 않은 누락이 없었다. 설계·ADR·조사·평가 문서의 본문은 링크 목적지 외 변경이 없다(현행 안내로 갱신한 이 문서 제외).
- 실행 소스 108개는 import·설명문·설정의 저장소 루트 계산·확인된 미사용 함수 제거를 제외한 AST가 동일했다.
- M1·M2 대표 라벨을 이전/현재 내보내기 코드로 임시 폴더에 출력한 파일 **60개가 바이트 단위로 동일**했다. 원래 기록은 덮어쓰지 않았다.
- `ruff check backend experiments`, CLI 3종 도움말, 새 안내의 링크 및 이동 때문에 깨진 링크 검사, `git diff --check` 통과.

외부 유료 모델 추론과 새 성능 측정은 실행하지 않았다. 위 결과는 고정 응답 기반 동작·저장 호환성 및 기존 측정 근거의 보존을 확인한 것이다.

## 38.7 영상 코드에서 작업할 위치

2026-12-04부터 영상 단계의 구현은 아래 폴더에서 수정한다. 전체 실행 순서와 재개 지점은 [workflow/graph.py](../../backend/src/privframe/core/workflow/graph.py)에서 확인할 수 있다.

| 변경하려는 기능 | 담당 위치 |
|---|---|
| 원본 메타데이터·PTS 읽기, 프록시 생성, 장면 경계와 키프레임 선정 | [preprocess/](../../backend/src/privframe/core/video/preprocess) |
| 얼굴·몸·번호판 검출, YOLO API, 트랙 연결과 보간 | [tracking/](../../backend/src/privframe/core/video/tracking) |
| 얼굴·몸을 인물 그룹으로 묶기, 인물 선정, 관련 장면과 이미지로 인물 설명 | [analysis/person/](../../backend/src/privframe/core/video/analysis/person) |
| 장면 키프레임으로 독립적인 장면 설명과 장면 안의 임시 인물 ID 생성 | [analysis/scene/](../../backend/src/privframe/core/video/analysis/scene) |
| OCR 판독·글자 추적, 번호판·글자 후보 검증 및 통합 | [analysis/text_plate/](../../backend/src/privframe/core/video/analysis/text_plate) |
| 장면 인물과 추적 그룹의 연결 검증, 동일인 응답 반영, 관찰·대상·처리 가능 구간 구성 | [observations/](../../backend/src/privframe/core/video/observations) |
| 원본에 가림 적용, 출력 재검출·검증·보정 | [output/](../../backend/src/privframe/core/video/output) |
| VLM 전송·재시도·스키마 검증, 이미지와 원응답 증거 저장 | [vlm/](../../backend/src/privframe/core/video/vlm) |

각 단계의 그래프 함수는 해당 폴더의 `nodes.py`에 있다. 장면·인물·후보 검증 프롬프트는 각자의 `prompts.py`에 있다. `linked-v2`에서 인물 설명은 그룹핑과 장면 설명이 모두 끝난 뒤 실행되며, 실제로 보낼 인물 이미지가 있는 장면의 설명을 사용한다. 분석가 첫 메시지의 문장 구성은 [analyst/linked_observations.py](../../backend/src/privframe/core/analyst/linked_observations.py)와 [analyst/execution.py](../../backend/src/privframe/core/analyst/execution.py)가 맡는다.

영상 바깥에서 쓰는 진입점은 [video/api.py](../../backend/src/privframe/core/video/api.py), 그래프가 가져오는 함수는 [video/nodes.py](../../backend/src/privframe/core/video/nodes.py)에 있다. [video/perception.py](../../backend/src/privframe/core/video/perception.py)는 검출·그룹핑·OCR을 호출하거나 저장된 응답으로 재생하는 서비스와 실험에서 쓰는 함수들을 한곳에서 공개한다. 공용 프레임 읽기·샘플링은 [io.py](../../backend/src/privframe/core/video/io.py), 좌표·가림 범위 계산은 [geometry.py](../../backend/src/privframe/core/video/geometry.py), 모델 로딩은 [models.py](../../backend/src/privframe/core/video/models.py)에 있다.

케이스의 `perception/tracks.json`, `perception/vlm_v2/`, `understanding.json`은 기존 경로에서 읽는다. 재배치 전후로 기존 영상 함수·메서드 380개의 계산 본문과 영상 9편의 분석가 첫 메시지 전문을 대조했다. 백엔드 검사 691개와 브라우저 검사 47개가 통과했다.

원래 영상으로 다시 계산한 트랙, 인물 그룹, 동일인 확인 후보는 각각 비교했다. S03의 로컬 v2에서는 두 실행이 같은 54개 그룹을 만들었고 확인 후보만 하나 늘었다. 영상별 대조, 얼굴 특징을 고정한 추가 실험과 R04 출력 영상은 [로컬 회귀 검증 기록](../../data/experiments/video/video-module-layout-20261204/README.md)에 있다.
