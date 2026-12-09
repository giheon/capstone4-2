# 설계 38 새 진단 지표 E — 구현과 적용 (계획 §5)

정의는 계획 §5.1 그대로다. 이 문서에는 다음을 적는다.
- 어떻게 셌는지(코드)
- 판정 검증 상태
- 이번 측정에서 값이 어떤 성격이었는지

계산 코드는 `../../scripts/m3_metrics.py`의 `run_metrics`다. 값은 `../analysis/metrics.md`에 있다.

## 검증 상태 한눈에

| 지표 | 판정 | 상태 | 결과 보고에서 |
|---|---|---|---|
| E0 · E1-1 · E1-2 · E1-4 · E1-5 · E4-1 · E-R · E-L | 기록 · 코드 (E4-1 · E-L은 issues-v1 판정을 읽음) | 사용 | 판정에 씀 |
| E2-1 | diag-v1 identity_relation | V4 통과 | 판정에 씀 |
| E2-3 | diag-v1 answer_use | 음성만 검증 (양성 2건, 둘 다 거짓 양성) | 값만 싣는다 |
| E4-2 | diag-v1 extra | 음성만 검증 (양성 0건) | 값만 싣는다 |
| E1-3 · E2-2 ①② | diag-v1 same_fact · key_pair · dedup | 검증 불가 (단위 0개) | 정의상 N/A · 0 |
| E3-1 · E3-2 · E3-3 | diag-v1 unconfirmed · inconsistencies | 검증 미달 | 값과 내 표본값을 나란히, 참고 |

## 지표별 구현

| ID | 어떻게 셌나 | 이번 측정에서 |
|---|---|---|
| E0-1 | 분석가 `llm` 이벤트마다 (tokensIn + cachedIn)/1,000,000 · tokensOut/32,000 · ms/300,000. 조건별 최댓값 · 95백분위. tokensOut ≥ 24,000은 경고 | 경고 0. 출력은 최대 25 %(P5), 입력은 최대 11 %다. stop은 614호출 모두 tool_use |
| E0-2a | 수락된 제출이 없음(`legal_analyst/validate` ok 없음) · 분석 실패 · 스키마 거절(toolaudit `:schema`) | P1 1 · P4 1 · P5 2. 모두 스키마 거절이었고 다시 보내 수락됐다(원인 색인 결함 줄) |
| E0-2b | 출력 잘림(stop max_tokens) · API 오류 · 시간 초과 (case.json detail) | 0 |
| E0-2c | 비용 상한 도달 | 0 (실행당 상한 $1.00, 최대 $0.28) |
| E0-2d | 판정 파일 없음 · 판정 오류 · 빠진 입력 · 응답기 오류 · 채점 없음 | 0 |
| E0-3 | 실행 색인의 경로(`llm.model`) | 144회 모두 "Claude Sonnet 5.5 · Anthropic API"라 차이가 없다. 경로를 바꾸기 전 OpenRouter 제공자 분포는 `providers.*.json`(버린 실행)에 있다 |
| E1-1 | 첫 finalize 직전까지의 `budget` 이벤트 최댓값으로 tool_calls · question_rounds · searches를 다시 만든다. 조각 예산은 이벤트가 없어 `retrieval-trace.jsonl`에서 그 전 검색 호출들의 반환 조각 수를 더했다. 첫 finalize 전 검색이 모두 기록에 있어야 하고, 없으면 "불명확"이다. 미확보 = 끝까지 묻지 않은 필수 사실, 또는 끝까지 전달되지 않은 필수 근거 묶음 | **모든 조건에서 24/24다.** 도구 호출 중앙값 4~5/24, 검색 호출 약 1/12, 질문 라운드 1/3이다. 필수 근거 묶음은 거의 모든 실행에서 하나 이상 전달되지 않는다. 그래서 정의상 1이 되어 조건을 가르지 못한다. 불명확 0 |
| E1-2 | 첫 ask_user 결과 뒤에 search_law · get_document · inspect_visual 호출이 있는 실행 / 답을 받은 실행 | 설명용 |
| E1-3 | 전달되지 않은 줄마다 코드(같은 fact_key · 같은 대상)와 diag-v1 same_fact | 전달되지 않은 줄이 144회에서 0이라 N/A |
| E1-4 | ① 답(모름 포함)을 받은 같은 (bare fact_key, 대상 집합)을 뒤 라운드에서 다시 묻기 ② 공백을 정리한 같은 질의 다시 검색 ③ 인자가 같은 get_document | 0 |
| E1-5 | 마지막 budget 이벤트에서 tool_calls ≥ 24 또는 searches ≥ 12 | 0 |
| E2-1 | diag-v1 identity_relation에서 relation true인 줄 가운데 counterpart false / relation true인 줄 | 분모가 조건마다 크게 다르다(P2 15 · P5 11 vs 다른 조건 53~66). 결과 보고에서 실행당 건수를 함께 싣는다 |
| E2-2 | ① key_pair different + ② dedup different (판정) + ③ 대상 ID가 들어간 fact_key (코드), 실행당 | 모두 0 |
| E2-3 | diag-v1 answer_use misapplied / answer_use 단위 | P3 2건뿐이다. 둘 다 거짓 양성이다(원인 색인: 판정 모델) |
| E3-1 · E3-2 | diag-v1 unconfirmed에서 relies true인 분석 가운데 as_confirmed true · condition false | 검증 미달, 참고 |
| E3-3 | diag-v1 inconsistencies 건수, 실행당 | 검증 미달, 참고. 판정기는 limit_reason을 연결된 결정마다 세어 내 표본보다 3배 많다 |
| E4-1 | `issue-tags.yaml`(측정 전 해시 고정)의 use 태그 필수 쟁점 가운데 제기된 것 / use 태그 필수 쟁점 | 사용 |
| E4-2 | diag-v1 extra unrelated, 실행당 | 0 |
| E-R | ② 묶음마다 그 실행의 `retrieval-trace.jsonl`의 후보 풀(밀집 · 희소 각 80, 융합 · 재정렬 · 결과)에 묶음의 조각이 있으면 ㉮이다. 없고 고정 참조 질의의 풀(`measurement/reference-trace.jsonl`)에 있으면 ㉯, 둘 다 없으면 ㉰다. 묶음의 조각은 색인의 모든 청크를 채점기 `scoring.delivered`로 대조해 정했다. ㉰는 같은 문서의 다른 청크가 그 실행의 풀에 있었는지 함께 적는다 | 참조 질의 기록은 v5 프로필로 만들었다. 색인 지문이 v6와 같다(83c60240f7fd) |
| E-L1 · E-L2 | 결과가 맞은 (실행, 대상) 쌍(사슬 wrong 아님, S6a · S7 중 하나 이상 판정됨) 가운데 S1 · S2 · S5가 거짓이 아닌 쌍, 거기에 S3 · S4까지 거짓이 아닌 쌍 | 사용. 빠진 단계 분포는 metrics.md에 있다 |
| E-T | 결과가 틀린 쌍의 원인 주체 | 원인 색인 `causes.md` |
