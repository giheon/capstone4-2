# 실험 기록 관리

[법률 분석·RAG 실험](privframe-rag-v1/README.md) · [장면·인물 VLM 연결 실험](linked-v2/README.md) · [서비스 YOLO API 검수](yolo-api/README.md)

## 최근 영상 실험

- **Windows 사용자 영상 출력 검증** · 고정 평가셋 밖 1편에서 CP949 출력 읽기 예외와 AAC 길이 기록 약 41.7ms 차이를 확인했다. UTF-8 모드로 검증을 재개했지만 메타데이터 항목은 실패했다. 제품 코드 수정·검증 기준 변경 전의 결함 기록이다. [조건·수치·후속 검사](video-output/results-windows-ffprobe-aac-duration-2026-12-08.md)
- **글줄 묶기(OCR) · 인물 통합** · 같은 글줄과 같은 사람이 여러 대상으로 쪼개지는 문제. 2026-12-08 종료. 인물 통합과 글줄 묶기는 held-out에서 떨어져 채택하지 않았고(선택 후보로만 남음), OCR 판독값을 모두 보존해 넘기는 것만 서비스 기본값이 됐다([ADR-0024](../docs/adr/0024-grouping-closed-and-ocr-readings-kept.md)). [계획·단계별 기록](grouping/README.md)
- **영상 모듈 재배치 회귀 검증** · 12편에서 로컬 추적 v2·v3를 재생하고, 영상 9편의 분석가 첫 메시지와 R04 가림 출력을 대조했다. [검증 보고서·영상별 기록 (로컬)](../data/experiments/video/video-module-layout-20261204/README.md)
- **번호판·OCR 통합** · 같은 위치에서 검출한 번호판과 글자를 검토 대상 하나로 묶고, 구간별 가림 범위를 비교했다. [결과·재현 방법](yolo-api/results-plate-ocr-fusion-2026-12-04.md)
- **로컬 추적 v3** · 기존 9편과 별도 3편에서 v2·v3의 추적과 인물 그룹을 비교했다. [결과·재현 방법](yolo-api/results-local-tracking-v3-2026-12-04.md)

영상별 원응답·검수 MP4·실행 기록은 [로컬 영상 실험 전체 목록](../data/experiments/video/README.md)에서 찾을 수 있다.

## 분석가 비교 조건 재실행

[평가 조건표](../configs/eval/conditions.yaml)의 `single-r2`는 단일 분석가·규칙 r2·분석 전 사람 확인 끔이고, `single-intake`(r2+)는 규칙 r2에 분석 전 사람 확인(`people-v1`)과 인물 설명 범위(`present6`)를 적용한 당시 조합이다. 평가 도구의 `--condition`으로 해당 조건표의 후보 선택과 파라미터를 적용한다. 역사적 실행을 대조할 때는 보고서의 코드 버전, 설정, 정답 버전과 해당 실행의 원기록을 함께 사용한다. [조건별 기록과 입력 스냅샷](privframe-rag-v1/README.md) · [r2와 r2+ 비교표](privframe-rag-v1/analyst-structure/28-analyst-structure-summary.md#2841-실행-결함이-없는-조건)

## 기록 관리

실험 기록은 판단의 근거다. 성공·실패·미채택 여부와 무관하게 계획, 후보 구현, 설정, 원본 결과, 분석과 결정 이유를 보존한다.

| 자산 | 관리 위치 |
|---|---|
| 실행 가능한 후보 구현 | `backend/src/privframe/core/{video,analyst,rag}/` |
| 후보 등록·실행 조건 | `configs/pipeline/` · `configs/eval/conditions.yaml` |
| 실험별 계획·측정·판단 | 이 폴더의 실험 묶음 |
| 기록 분석·내보내기 코드 | 실험 묶음의 `scripts/` |
| 정답·채점 규칙과 과거 버전 | `evalsets/` (`_reference/`, `_audit/` 포함) |
| 원본 이벤트·상태·체크포인트·영상·색인 | `data/` (Git 밖) |

새 실험에는 목적과 가설, 기준선·후보 ID, 코드 커밋과 미커밋 변경 여부, 설정/데이터/채점 버전, 실행 명령·라벨, 결과 위치, 해석과 채택 상태를 함께 적는다. 이전 실험의 조건과 판단을 새 값으로 덮어쓰지 않는다. 재채점은 원래 규칙·원본 점수를 보존하고 대상 라벨과 변경 이유를 기록한다.

새 영상 실험을 기록할 때는 이 문서의 최근 실험과 로컬 영상 실험 목록에도 결과 링크를 추가한다.

공통 구현은 담당 코드에 한 벌만 두고 실험 문서에서 연결한다. 이전 후보도 실행 조건에서 선택할 수 있게 남긴다. 동일한 파일 내용이 서로 다른 측정 단계의 근거라면 각각 보존한다. 기록을 내보내는 스크립트가 있어도 원본 `data/cases/` 없이는 복원되지 않는 대화가 있으므로 내보낸 기록을 삭제하지 않는다.

Git에는 공유할 수 있는 실험 근거를 보관한다. `data/`와 `models/`는 Git에서 제외되므로 별도 백업이 필요하다. 이번 정리는 두 디렉터리를 이동하거나 삭제하지 않았다.
