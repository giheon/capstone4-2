# 설계 49 검수 기록

PNG는 팀 로컬 실행 화면이다. 공유 저장소에는 [측정값](checks.json)과 [회귀 검수 결과](inspector-regression-checks.json)가 있다.

2026-12-21 · 보관된 실험 6개를 팀 웹에서 열었다. 신규 계측은 루프백 HTTP 서버의 고정 응답으로 검사했다. 기존 영상을 재실행하거나 유료 모델을 호출하지 않았다.

| 확인 항목 | 대조한 결과 |
|---|---|
| [R04 검출·추적](http://localhost:8047/lab/runs/exp_1208121946_4d59?view=flow&item=e%3A22&frame=145) | 번호판 T1의 135번 프레임은 직접 관측, 145번은 보간이다. 양쪽 모두 선택된 좌표가 원 검출 저장 파일과 같고 PTS가 원본 프레임 표와 같았다. [화면](video-22-detection.png) |
| [R01 감사 거부](http://localhost:8047/lab/runs/eval_1210190615_819a?view=flow&item=e%3A23) | 최초 권고 v1과 최종 계획 v3, F-1의 거부 상태와 저장된 사유를 확인했다. [화면](audit-refused.png) |
| [R02 재렌더 후 검증](http://localhost:8047/lab/runs/eval_1210204510_2d81?view=flow&item=e%3A131) | 1,777프레임 중 가림을 확인한 프레임은 1,773개다. 검증 기록은 444–445번과 450–451번에서 출력이 원본에 가깝다고 판정했다. 최초 렌더·검증 항목에서는 마지막 시도의 결과가 표시되지 않았다. [화면](verification-failure.png) |
| [R01 추론 1](http://localhost:8047/lab/runs/eval_1211175750_a417?view=flow&item=e%3A22) | 기존 검색에서 질의 3개·반환 문서 14건을 확인했다. 비용·근거·원본 도구 반환은 기존 기록에서 읽었다. |
| [R01 보고서](http://localhost:8047/lab/runs/eval_1211175750_a417?view=flow&item=e%3A355) | 계획·검토 안내·사용자 검토·감사·렌더·출력 검증·초 단위 보고서를 각 단계에서 열었다. 자체 채점의 필수 근거 5행을 저장된 점수와 대조했다. [채점 화면](evaluation.png) |
| [R02의 빈 렌더](http://localhost:8047/lab/runs/eval_1211170029_ba15?view=flow&item=e%3A389) · [R03 구형 계획](http://localhost:8047/lab/runs/eval_1209151111_6178?view=flow&item=e%3A93) | 저장된 영역이 0개인 경우와 최초 권고 사본을 보관하지 않은 경우를 각각 확인했다. |
| VLM → 분석가 첫 입력 | R01은 요청 묶음 3개에서 위치가 기록된 항목 149/149, R02는 10개에서 402/402가 해당 줄 원문과 일치했다. 이는 전달값 대조이지 인물 설명 정답률이 아니다. |

## 신규 모델 호출 검수

실제 Anthropic·OpenAI·OpenRouter SDK를 각각 루프백 HTTP 서버에 연결했다. SDK마다 첫 요청과 도구 반환 후의 두 번째 요청을 받아, 서버가 수신한 JSON 객체와 Inspector가 복원한 요청을 비교했다. 세 경로에서 모든 필드와 배열 순서가 일치했다. 같은 도구 정의는 동일한 저장 조각을 참조했다. [변경 입력과 모델 출력 화면](loopback-input-delta.png) · [실제 루프백 두 번째 호출의 복원 결과](loopback-request.json)

추가 검사에서는 503 후 재시도가 하나의 모델 호출 안에서 두 번의 HTTP 시도로 기록되는지, 중단된 스트림에서 부분 응답이 보존되는지, 누적 대화가 압축돼도 직전 호출과 비교되는지, 기록 디렉터리에 쓸 수 없어도 요청과 모델 결과가 같은지 확인했다.

| 검수 | 결과 |
|---|---|
| 백엔드 전체 회귀 | 986개 통과 |
| Inspector Playwright 회귀 | 8개 통과. 실제 루프백 기록의 변경분·전체 입력 열람과 에이전트 작업 목록의 줄바꿈 포함 |
| 실제 웹 검수 | 6개 실행에서 27개 화면 조건 확인. 브라우저 실행 오류 0건. 대표 6개 화면의 axe 자동 검사 위반 0건. [조건별 결과](checks.json) |
| 기존 상세 화면 회귀 | 기존 15개 보기와 모바일 폭 확인. 검색 반환·모델 입력·검증 원문 대조 포함 |
| 빌드·정적 검사 | 프론트엔드 프로덕션 빌드 및 백엔드 Ruff 통과 |

## R01 분석가 작업 목록 레이아웃

최초 22개 화면 검수에서 Legal Analyst 자체를 선택했을 때의 하위 작업 목록을 놓쳤다. 1512px 화면에서 ‘추론 6’의 검색 요약이 화살표용 16px 열에 들어가 한 행이 약 354px로 늘어났다. 제목과 요약이 같은 본문 열을 사용하도록 수정한 뒤 같은 행은 43px가 됐다. [수정 전](agent-desktop-before.png) · [수정 후](agent-desktop.png) · [모바일](agent-phone.png)

실제 R01의 하위 작업 21개를 1512·1024·820·390·320px에서 다시 열었다. 1024·820px에서는 왼쪽 탐색 패널을 최대 너비까지 확장했다. 각 조건에서 요약과 화살표의 겹침, 행·상세 패널의 가로 넘침, 추론 6 선택 후 상세 화면 이동을 검사했다. [항목별 측정 결과](checks.json)

## 재현

저장소 루트에서 백엔드 테스트와 빌드를 수행한다. 실제 보관 실행의 브라우저 검수는 인증된 로컬 팀 입구와 해당 케이스 파일이 있어야 한다. 다른 폴더에 화면을 저장하려면 `PRIVFRAME_INSPECTOR_OUTPUT`을 지정한다.

```sh
.venv/bin/pytest -q backend/tests
npm --prefix frontend run build
cd frontend
PRIVFRAME_E2E_REAL=0 npx playwright test tests/run-inspector.spec.ts tests/inspector-flow.spec.ts --project=mock
PRIVFRAME_INSPECTOR_OUTPUT=/tmp/privframe-49-check node scripts/verify-lineage.mjs
PRIVFRAME_INSPECTOR_OUTPUT=/tmp/privframe-48-regression node scripts/verify-semantic-inspector.mjs
```
