# privframe-rag-v1 실험 지도

법률 분석 구조와 RAG 후보를 같은 평가셋에서 비교해 온 기록이다. 아래 문서의 기존 번호·실행 라벨·측정 커밋을 그대로 유지했다. 전체 시간순 이력은 [설계 이력](../../docs/history/design/README.md), 보존 원칙은 [실험 기록 관리](../README.md)에 있다.

| 묶음 | 목적과 기록 | 현재 기록된 판단 |
|---|---|---|
| [dataset/](dataset/) | [24: 평가셋 구성](dataset/24-rag-evalset.md), 상황·정답·측정 방법 | 정답과 채점 규칙 원본은 [evalsets/privframe-rag-v1](../../evalsets/privframe-rag-v1/) |
| [analyst-structure/](analyst-structure/) | [21: 최초 계획과 과정](analyst-structure/21-legal-casework-plan.md), [28: r1~r5n 종합](analyst-structure/28-analyst-structure-summary.md), [29·30: 변형 검증](analyst-structure/30-variant-process-evaluation-results.md), [32: r5p](analyst-structure/32-r5n-prompt-review-and-r5p.md) | 보류된 21 초안과 미채택 r5p를 포함해 보존 |
| [embedding/](embedding/) | [33: 임베딩 모델 비교](embedding/33-embedding-model-comparison.md) | 측정 완료·결정 없음, 기본 KURE-v1 유지 |
| [corpus-scope/](corpus-scope/) | [34: 코퍼스 범위 v2 계획](corpus-scope/34-corpus-scope-v2-plan.md) | 보류 |
| [analyst-m1/](analyst-m1/) | [35: 계획](analyst-m1/35-analyst-m1-implementation-plan.md), [승인 프롬프트](analyst-m1/35-appendix-a-m1-prompt.md), [모델 입력 명세](analyst-m1/35-appendix-b-m1-model-facing-drafts.md), [36: 구현·측정](analyst-m1/36-analyst-m1-build-and-measurement.md), [실행 목록](analyst-m1/36-records/measurement/index.md) | 측정 미통과·미채택, 후보 구현 보존 |
| [analyst-m2/](analyst-m2/) | [37: 질문 개선·limits 제거](analyst-m2/37-analyst-m2-questions-and-limits-plan.md), [실행 목록](analyst-m2/37-records/measurement/index.md) | 측정·분석 완료, 채택 여부는 확정하지 않음 |
| [analyst-r2o/](analyst-r2o/) | [기타 직접 입력·선택지 검증과 파일럿 측정](analyst-r2o/r2o-build-and-measurement.md) | R02·R03·R03@V2 과잉 가림 감소, 지침 수정 후 R04 번호판 보존, 채택 여부 미정 |
| [chunking/](chunking/) | [40: 청킹 전략 실험 계획 v6](chunking/40-chunking-plan.md), [Windows 인계](chunking/HANDOFF.md), [측정 결과와 재현 자료](https://github.com/giheon/capstone4-2/blob/60c2489bd2a36f1ac184e4d49369f11d34ff40be/experiments/privframe-rag-v1/chunking/40-chunking-results.md) | Windows 측정 완료. 후보 미채택, structured 유지. 재현 태그 `research/chunking-40` |
| [scripts/](scripts/README.md) | 이전 21개 분석·내보내기 스크립트 | 실행 위치만 이동, 원본 실행 자료는 `data/` 유지 |

## 후보 코드와 실행 조건

설정의 이름을 기준으로 문서와 코드를 연결한다. 실험마다 코드를 복사해 두지 않는다.

| 조건·부품 | 구현과 설정 |
|---|---|
| 기준선·single·multi, r1~r7 및 r5n/r5p | [analyst/agents](../../backend/src/privframe/core/analyst/agents/) · [분석가 프롬프트](../../backend/src/privframe/core/analyst/prompts.py) |
| `single-m1`, `single-m1-intake`, `single-m2a`, `single-m2b` | [casework_m1.py](../../backend/src/privframe/core/analyst/agents/casework_m1.py) · [실행 연결](../../backend/src/privframe/core/analyst/execution.py) |
| `rag.embedding`, 청킹·검색·열람 | [RAG 구현](../../backend/src/privframe/core/rag/) · [후보 등록표](../../configs/pipeline/catalog.yaml) |
| 전체 19개 측정 조건 | [conditions.yaml](../../configs/eval/conditions.yaml) (구성·측정 라벨·버전) |
| 모델에 실제로 전달하는 입력 | [모델 입력 스냅샷](../../backend/tests/snapshots/model-inputs.json) · [프롬프트 회귀 검사](../../backend/tests/integration/test_core_prompts.py) |

현재 코드는 모든 후보를 포함하지만 과거 측정을 실행한 코드 버전과 같다는 뜻은 아니다. 정확한 재현에는 해당 보고서의 측정 커밋과 설정·데이터·채점 버전을 함께 사용한다.

## 원본 결과를 읽는 순서

1. 계획·보고서에서 목적, 조건, 판정 기준과 결론을 읽는다.
2. `36-records/measurement/index.md` 또는 `37-records/measurement/index.md`에서 실행 라벨·케이스·회차를 찾는다.
3. 해당 실행의 Markdown에서 질문·도구 호출·응답·제출을 확인하고 `runs/*.jsonl`의 점수와 대조한다.
4. `analysis/`, `logs/`, `verification/`에서 해석·실패 원인·중단/재개·재채점 검증을 확인한다.
5. 더 자세한 원본 상태·이벤트는 보고서에 기록된 `data/cases/`, `data/evalruns/`, `data/snapshots/`에서 확인한다. 이 자료는 Git에 포함되지 않는다.

M1의 `36-records/` 100개와 M2의 `37-records/` 109개 파일을 원문 그대로 이동했다. 각 묶음의 관찰 텍스트와 중복되어 보이는 로그도 실험별 근거로 남겼다.
