# 설계 47 검수 기록

2026-12-20 · macOS Docker Desktop · Langfuse 4.101.0 OSS · Phoenix 23.2.0

[실제 팀 실험실](http://localhost:8047/lab) · [합성 실행의 네 개 trace 링크](http://localhost:8048/lab/runs/exp_1220071217_7476) · [로그인과 실행 방법](../../../../deploy/observability/README.md)

## 같은 실행을 나란히 보기

| 확인할 내용 | PrivFrame 원본 | Langfuse | Phoenix |
|---|---|---|---|
| 모델 호출·비용·평가 점수 | [세 실행의 가림 결정과 계량값](privframe-comparison.json) | [기본 기록](http://localhost:3047/project/privframe-basic/traces/93359550f4f05c8c9231f1f430e82523) · [화면](langfuse-basic.png) | [기본 기록](http://127.0.0.1:6047/redirects/traces/93359550f4f05c8c9231f1f430e82523) · [화면](phoenix-basic.png) |
| 모델 메시지·도구·검색 순위·최종 인용 | [검색 원문](privframe-retrieval.jsonl) · [로컬 케이스 파일](../../../../data/observability/verification/20261220-161213/data/cases/exp_1220071217_7476) | [상세 기록](http://localhost:3047/project/privframe-detail/traces/0878bbae757e5bcba60589e4e0693155) · [화면](langfuse-detail.png) | [상세 기록](http://127.0.0.1:6047/redirects/traces/0878bbae757e5bcba60589e4e0693155) · [화면](phoenix-detail.png) |
| 과거 기록 한 건을 가져온 형태 | [합성 예제와 실제 저장값 대조](archive-example-check.json) | [데이터셋 항목](http://localhost:3047/project/privframe-detail/datasets/cmxvi5w6n0009mh07c2vzqlgp/items) · [화면](langfuse-archived-example.png) | [예제](http://127.0.0.1:6047/datasets/RGF0YXNldDoy/examples) · [화면](phoenix-archived-example.png) |

## 확인한 결과

- **기존 결과 보존.** 동일한 합성 영상·고정 모델 응답·실행 프로필로 꺼짐, 기본, 상세를 각각 실행했다. 모두 얼굴 한 대상과 글자 한 대상을 가렸다. 사람·번호판·장면 점수는 세 번 모두 1·1·0이었다. 장면 점수 0도 기존 평가기가 낸 값을 그대로 옮겼다. 모델 4회, 입력 480토큰, 출력 72토큰, 합성 비용 0.0068달러였다. 비용은 중복 집계를 판별하려고 주입한 값이며 유료 호출은 0회다. [로컬 비교 원문](privframe-comparison.json)
- **원본과 대시보드 대조.** 꺼짐은 외부 trace 0개였다. 기본은 각 플랫폼에 본문 없는 기록 1개였다. 상세는 플랫폼마다 기본 기록 1개와 상세 기록 1개였다. 상세 본문이 있는 관측 23개를 저장했고 기본 기록에서만 비용과 점수 3개를 집계했다. 공개 API로 다시 읽은 검색 1회의 벡터·BM25·순위 결합·리랭킹 결과와 최종 인용 2건이 양쪽 모두 원본과 일치했다. 상세 기록에서 비용·점수는 연결된 기본 기록을 열어 확인한다. [목적지별 6개 기록 대조](native-readback.json) · [실험실 화면](privframe-team-run.png)
- **접근과 보존.** 실제 팀 실험실에서 세 목적지를 조회했고 상단의 Langfuse·Phoenix 링크를 확인했다. 일반 주소의 목적지 목록은 비었고 trace 조회는 403이었다. 실제 서비스 재시작 전후 케이스 스냅샷 1,194개와 실험 스냅샷 8개의 파일 해시가 모두 같았다. 별도 합성 실행의 상세 기록만 만료시켰을 때 양쪽에서 사라지고 기본 기록이 남았다. [팀 메뉴](live-team-navigation.png) · [서비스 대조](live-service-check.json) · [만료 전후](retention-check.json)
- **과거 자료.** M1, M2a, 하네스 비교, 검색 순위, 임베딩 비교에서 실제 보존 파일 한 건씩을 로컬에서 미리 보았다. 두 플랫폼에 게시한 데이터셋 예제는 별도의 합성 자료다. 사용자가 선택할 때만 실제 자료를 가져온다. 플랫폼이 게시 요청을 받은 직후 응답을 잃는 상황도 합성 예제로 재현했다. 만료 시 각 플랫폼에서 자기 예제를 찾아 삭제했고, 공개 API 응답이 200에서 404로 바뀌었다. [실제 파일과 선택 범위](archive-preview.json) · [응답 유실 후 만료 대조](archive-retention-check.json)
- **회귀 테스트.** 백엔드 971개 통과. TypeScript 및 프로덕션 빌드 통과. 마지막 브라우저 전체 시험에서 384개 중 383개는 첫 시도에 통과했고, 1280×720 진행 화면의 정렬 검사 1개는 재시도에 통과했다. 앞선 전체 시험에서 한 번 실패했던 그래프 휠 검사도 단독 재실행과 마지막 전체 시험에서 통과했다.

## 검증 범위

실제 macOS 서비스와 두 자체 호스팅 대시보드를 사용했다. 동일 입력 대조는 로컬 고정 응답으로 수행했다. 클라우드 LangSmith는 전송 형식·본문 차단·API 계약을 테스트했고, 팀 계정의 실제 수신과 화면은 확인하지 않았다. Windows 실행은 이번 검증에 포함되지 않았다. 과거 자료에 없는 절대 시각은 복원할 수 없고, 데이터셋 가져오기에서 시각 없는 측정도 확인할 수 있다. [설계와 운영 제약](../47-observability-integration.md)
