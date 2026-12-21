# Run Inspector 독립 검수 후속 수정

2026-12-21 · 설계 46–49 · 기준 커밋 `a09d3a9` → 제품 코드 `ae2f215`. [독립 검수 원본](49-inspector-review.md) · [저장된 대조 수치](49-records/inspector-regression-checks.json) · [설계 49](49-run-lineage.md) · [전후 화면 및 검증 자료](../../../output/inspector-review-fixes/README.md)

## R01 추론 2에서 확인할 수 있는 것

분석가 호출 #35의 그래프 입력은 세 메시지다. 첫 호출과 공통인 영상 관찰 하나를 접어 두고, 새로 추가된 `search_law` 요청과 그 반환을 바로 표시한다. 검색 질의는 3개이며 반환 14건은 규범 3건, 해석 8건, 참고 3건이다. 도구 실행 결과 #30과 대화에 추가된 #31의 본문 11,517자가 같다. 응답 쪽에는 체크포인트에서 찾은 `ask_user`의 실제 질문 4개를 표시한다. 사용자 답변은 다음 회차에서 확인할 수 있다. 입력 27,560토큰, 캐시 입력 15,616토큰, 출력 1,037토큰은 원래 모델 이벤트의 측정값이다. [수정 전 화면](../../../output/inspector-review-fixes/history/R01-35-before.png) · [수정 후 화면](../../../output/inspector-review-fixes/history/R01-35-after.png) · [모델 이벤트와 대조된 대화](../../../output/inspector-review-fixes/history/R01-35-evidence.json) · [다음 회차](../../../output/inspector-review-fixes/design48/after-after-answer.png)

입력과 응답은 **각각** 출처를 판정한다. 보관된 SDK 요청과 애플리케이션이 수신한 응답, 지문·메시지 ID로 확인한 그래프 대화, 시간순 관련 이벤트를 구별한다. 과거 호출의 비교 키가 없으면 앞서 기록된 메시지·인자·반환을 보여주고, 같은 회차의 도구 실행은 따로 표시한다. 체크포인트 화면은 미들웨어 적용 전 대화이며, 텍스트와 도구 요청 외의 생략 블록 수를 표시한다. R01 #35의 당시 HTTP 요청 전문이나 시스템 지시·도구 정의 전체는 이 기록에서 확인할 수 없다. [조회 코드](../../../backend/src/privframe/service/model_history.py) · [표시 코드](../../../frontend/src/lab/inspector/ModelHistory.tsx)

| 과거 실험 | 케이스 | 분석가 호출 | 최종 조회 결과 |
|---|---:|---:|---|
| 하네스 · 설계 44 | 132 | 903 | 903회에서 입력 메시지 수·지문, AI 응답 ID 대조 |
| 하네스 · 설계 45 | 48 | 461 | 461회에서 같은 대조 통과 |
| 분석가 M1 · 설계 36 | 74 | 321 | 321회에 이전 관련 이벤트 제공. 호출별 입력·응답 미확정 |
| 분석가 M2 · 설계 37 | 74 | 312 | 312회에 이전 관련 이벤트 제공. 호출별 입력·응답 미확정 |

각 행은 해당 실험 폴더 안에서 케이스를 중복 제거한 집계다. 호출 수는 조건별 집계이며 모델 정확도를 뜻하지 않는다. 검사기는 보관된 케이스의 실제 이벤트와 읽기 전용 체크포인트에서 웹과 같은 조회 함수를 호출한다. [검사 스크립트](49-records/check-archived-model-history.py) · [집계 원본](../../../output/inspector-review-fixes/history/archive-results.json)

## 결함별 수정과 대조

| 결함 | 수정 전 관찰 → 수정 후 확인 | 자료 |
|---|---|---|
| 호출 이력과 시간 순서 | 첫 요청 외에는 본문이 비었다. 이제 같은 실행·분석가의 입력 지문과 메시지 수, 응답의 AI 메시지 ID를 따로 확인한다. 같은 내용이 여러 체크포인트에 있어도 한 번만 표시하고, 충돌하거나 확인되지 않은 자료를 본문으로 채택하지 않는다. | [R01 원 이벤트](../../../data/cases/eval_1211175750_a417/events.jsonl) · [구형 M1의 관련 기록](../../../output/inspector-review-fixes/design48/after-m1-related-events.png) |
| 입력·응답 한쪽만 보관된 호출 | 한쪽 SDK 자료가 반대쪽의 체크포인트·이벤트 조회까지 가렸다. 누락된 쪽만 다음 출처를 조회하고, AI 응답과 도구 메시지를 구분한다. 원문·관련 인자를 중복 표시하지 않는다. | [브라우저 대조](../../../output/inspector-review-fixes/capture/partial-wire-independent-sources.png) · [회귀 사례](../../../frontend/tests/model-capture-evidence.spec.ts) |
| 재개·병렬 호출과 중복 ID | 질문 응답 후 재개한 요청은 비교 기준을 잃었고, 병렬 요청은 참조한 대화를 직전 호출로 표시할 수 있었다. 확인된 직전 요청과 참조한 요청을 구분한다. 같은 분석가의 병렬 실행에서는 새 호출·메시지·도구 반환에 기록한 실행 식별자로 범위를 좁힌다. 같은 인스턴스의 중복 응답과 다른 인스턴스에서 재사용한 응답 ID를 구분한다. | [재개](../../../output/inspector-review-fixes/capture/resumed-sdk-delta.png) · [병렬 수정 전](../../../output/inspector-review-fixes/capture/parallel-reference-before.png) · [병렬 수정 후](../../../output/inspector-review-fixes/capture/parallel-reference.png) |
| 같은 도구 ID의 반환·빈 스트림 | 같은 ID의 서로 다른 반환이 사라지고, 빈 스트림은 호출자가 오류를 받았는데도 대기 중으로 남았다. 동일 반환의 재전달만 중복 제거하고 내용·상태가 달라지면 남긴다. 본문 조각 없이 끝난 동기·비동기 스트림은 호출자의 오류 상태로 닫는다. | [서로 다른 반환](../../../output/inspector-review-fixes/capture/same-id-tool-results.png) · [빈 스트림](../../../output/inspector-review-fixes/capture/empty-stream-error.png) |
| 상세 기록 설정·비용 귀속 | 상세 기록을 끄면 구조화 응답의 비용 이벤트가 콜백 부모·시각을 잃었다. 요청 본문 보관과 독립적으로 상관 ID를 보존하고, 실행과 분기는 각자 시작할 때 결정한 기록 설정을 쓴다. 모의 SDK 응답을 이용한 두 조건 모두 비용 이벤트 한 건과 원래 부모·시각을 확인했다. | [콜백과 비용 이벤트](../../../output/inspector-review-fixes/capture/structured-cost-correlation.json) · [기록을 끈 화면](../../../output/inspector-review-fixes/capture/structured-cost-off.png) |
| 분기·재사용 자료의 귀속 | 부모 D-1은 얼굴 가림 516프레임, 감사 분기의 D-1은 유지·렌더 영역 0개였는데 같은 점수가 양쪽에 자체 평가로 표시됐다. 명시한 출처, 분기 계보, 기존 파일과 실행 증거를 대조한다. 옛 채점 사본 88쌍 중 87쌍은 직전 부모, 1쌍은 그 이전 조상으로 추적됐다. 출처를 확정할 자료가 부족하면 미확인으로 남긴다. 재사용된 영상 관찰도 생성 실행을 표시한다. 신규 점수 파일에는 실행·계획·영역의 출처 메타데이터를 함께 쓴다. | [부모 원자료](../../../data/cases/eval_1210185818_1626/regions.json) · [분기 원자료](../../../data/cases/eval_1210190615_819a/regions.json) · [88쌍 귀속](../../../output/inspector-review-fixes/ownership/archive-scores.json) · [수정 전](../../../output/inspector-review-fixes/baseline/inherited-score.png) · [수정 후](../../../output/inspector-review-fixes/ownership/branch.png) |
| 검토 대기·재생 | 대기 중인 #22에 승인 문구가 표시됐고, 다른 분기의 #6에는 #28에서 확정된 v3가 보였다. 검토 종료 여부를 이벤트로 확인하고, 재생 위치를 두 보기가 공유한다. #22에는 v1 권고 5개와 대기 상태, #6에는 당시의 대기 정보만 표시한다. | [대기 전](../../../output/inspector-review-fixes/baseline/waiting-review.png) · [후](../../../output/inspector-review-fixes/ownership/waiting.png) · [재생 전](../../../output/inspector-review-fixes/baseline/replay-6.png) · [후](../../../output/inspector-review-fixes/ownership/replay-6.png) |
| 검색 순위 → 반환 → 인용 | R02 제17조가 잘못된 `@0`에 연결됐다. 실제 반환 헤더를 기준으로 제17조는 전체 조항, 제2조는 실제 부분 ID `@0`으로 연결한다. 본문에 언급된 조문은 직접 반환과 구분한다. 제17조에서 #39와 최종 판단 A-6을 확인했다. | [원 검색 순위](../../../data/cases/eval_1211170029_ba15/analyst/retrieval-trace.jsonl) · [수정 전](../../../output/inspector-review-fixes/rag-video/R02-rank-before.png) · [수정 후](../../../output/inspector-review-fixes/rag-video/R02-rank-after.png) |
| 도구 화면과 근거 탭의 후속 요청 확인 | 두 화면이 다른 범위의 요청을 찾아 결론이 달랐다. 같은 조회 기준으로 도구 호출 ID·반환 본문을 대조한다. OpenAI Responses의 `function_call_output`, 여러 HTTP 시도, 과거 빈 색인을 포함한다. ID가 같고 본문이 다른 경우와 **모델 출력에만** 있는 근거는 모델 입력으로 인정하지 않는다. | [R02 원반환을 넣은 로컬 검수](../../../output/inspector-review-fixes/rag-video/responses-browser-api.json) · [도구 상세](../../../output/inspector-review-fixes/rag-video/responses-tool-after.png) · [근거 탭](../../../output/inspector-review-fixes/rag-video/responses-evidence-after.png) |
| 몸 트랙·번호판 외곽·프레임 탐색 | R01 인물 묶음의 선택지에 얼굴만 보였고 R04의 통합 번호판에는 OCR 박스가 보였다. R01에서 몸 T3·T4를 각 소유 인물과 함께 선택할 수 있고 R04에서 866프레임의 `outline-T1-1`을 읽는다. 프레임 입력은 편집을 마친 값으로 조회한다. 145를 타이핑하면 조회 한 번, 실제 PTS 37120과 원 좌표가 나온다. | [몸 전](../../../output/inspector-review-fixes/baseline/body.png) · [후](../../../output/inspector-review-fixes/rag-video/R01-body-after.png) · [번호판 전](../../../output/inspector-review-fixes/baseline/plate-outline.png) · [후](../../../output/inspector-review-fixes/rag-video/R04-outline-after.png) · [145번 대조](../../../output/inspector-review-fixes/rag-video/browser-checks.json) |
| VLM 실패·영상 재확인 | 실패한 person-9가 채택 결과로 보였다. 보관 상태로 실패와 채택을 구분하고 입력 파일 없이 종료된 시도도 남긴다. R02의 재확인 3건은 요청·응답·이미지 9장을 실제 보관 묶음으로 열 수 있다. 호출 ID가 없는 묶음에는 특정 모델 호출로의 링크를 만들지 않는다. | [실패 원자료](../../../data/cases/eval_1208011937_673d/perception/vlm_v2/person/person-9/e477ded525cd427ea1ad537c2cbe816d/result.json) · [수정 전](../../../output/inspector-review-fixes/baseline/failed-vlm.png) · [수정 후](../../../output/inspector-review-fixes/rag-video/R02-failed-vlm-after.png) · [재확인](../../../output/inspector-review-fixes/rag-video/R02-recheck-after.png) |

## 검증 범위

- 실제 보관 자료는 읽기 전용 조회 또는 격리 사본으로 대조했다. 검토 대기·거부, 계획·감사, 렌더·출력 검증·보고서까지 Chromium에서 30개 조건을 확인했다. R01 149개, R02 402개 관찰의 첫 입력 위치·값을 대조했다. 별도 검사에서 17개 상세 보기와 모바일 화면을 열었다. [필드별 일치 수](../../../output/inspector-review-fixes/ownership/observation-coverage.json) · [단계별 기록](../../../output/inspector-review-fixes/ownership/lineage-checked/checks.json) · [상세 화면 검수](../../../output/inspector-review-fixes/design48/after-checks.json)
- 과거 자료에 없는 병렬 SDK 응답·빈 스트림·재시도·기록 설정 A/B는 로컬 테스트 서버 또는 합성 요청으로 재현했다. 이는 해당 조건의 회귀 검사다. 과거 실험에서 이 오류가 몇 번 발생했는지는 측정하지 않았다. 외부 대시보드의 수신·렌더와 실제 공급자 과금은 이번 검수 범위 밖이다.
- 결함별 실패 테스트를 먼저 실행하고 수정 후 같은 반례를 다시 검사했다. 독립 검수에서는 커밋 파일만 추출한 사본의 백엔드·Chromium 회귀와 실제 R01·감사 분기·person-9 화면을 다시 확인했다. 마지막 병렬 대화 범위 변경 후 M1·M2 633개 호출의 과거 형식 조회 결과가 변경 전과 동일했다. [실패·통과 로그](../../../output/inspector-review-fixes/tests)
- 전체 백엔드 테스트 **1,019개 통과**, 프론트엔드 타입 검사 및 프로덕션 빌드 통과. Chromium Playwright **396개 통과**(모의 API 및 실제 FastAPI fixture 포함). 여러 Vite 검수 서버를 동시에 실행했던 중간 검사에서는 React Flow를 여는 두 화면에서 React 로딩 오류가 났다. 임시 서버를 종료한 후 전체를 다시 실행했다. 최종 실행은 워커 3개·테스트 제한 120초로 약 9분 42초가 걸렸다. [전체 브라우저 로그](../../../output/inspector-review-fixes/tests/pf49-release-full-browser.log)

사용한 기존 자료는 재채점하거나 덮어쓰지 않았다. 모델 호출·비용 관련 수치는 과거 측정값 또는 테스트 응답값이며, 이번 검수에서 유료 모델 호출은 0회다. 로컬 스크린샷과 원자료 발췌본은 실행자가 직접 열람할 수 있도록 `output/inspector-review-fixes/`에 보관한다.

### 대조 재현

프로젝트 루트에서 `.venv/bin/python docs/history/design/49-records/check-archived-model-history.py`를 실행하면 보관된 네 실험의 집계가 표준 출력으로 나온다. 브라우저 스크립트는 실행 종료 상태의 케이스 사본과 SQLite 체크포인트를 읽는 팀 전용 테스트 서버에서 실행했다. `frontend/`에서 `PRIVFRAME_INSPECTOR_ORIGIN`을 해당 서버로 지정하고 검수별 `PRIVFRAME_INSPECTOR_OUTPUT`을 새 디렉터리로 설정하면 화면과 대조 결과를 다시 저장할 수 있다. [상세 화면 검사](../../../frontend/scripts/verify-semantic-inspector.mjs) · [단계·재생 검사](../../../frontend/scripts/verify-lineage.mjs) · [RAG·영상 검사](../../../frontend/scripts/verify-review-evidence.mjs)

## 누적 변경 재검수

- R01 추론 2에서 검색 질의 3개와 반환 근거 14건, 후속 질문 4개를 보관 기록과 대조했다. 이전 회차와 동일한 메시지와 이번 회차에 추가된 메시지를 구분하는 동작도 확인했다.
- R01 #35에서 키보드로 다음 호출을 열면 #36의 탐색 버튼에 초점이 유지된다. 실행 개요로 돌아오면 처음 선택한 행으로 초점이 복원된다. 데스크톱 1440px과 모바일 390px에서 확인했다.
- 데이터셋 표가 화면보다 넓을 때만 키보드로 표를 선택해 좌우로 스크롤할 수 있다. 서비스 홈, 데이터셋, R01 상세를 320·390·1440px에서 확인했고 아홉 조건에서 페이지 가로 넘침과 axe 위반은 0건이었다.
- 호출 전문 표시는 합성 루프백 응답으로도 재현할 수 있다. [합성 요청·응답](49-records/loopback-request.json) · [브라우저 회귀 테스트](../../../frontend/tests/run-inspector.spec.ts)

최종 회귀에서는 백엔드 테스트 1,040개와 Playwright 테스트 399개가 통과했다. 프론트엔드 프로덕션 빌드도 성공했다. 실제 팀 화면에서 Inspector 17개 보기와 모바일 화면을 확인했고, 단계별 자료를 대조하는 30개 화면 조건에서 브라우저 오류는 0건이었다.
