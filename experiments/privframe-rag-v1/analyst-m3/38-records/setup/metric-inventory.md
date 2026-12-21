# 설계 38 물려받은 지표 목록 (계획 §4)

지표마다 정의 · 분모 · 코드 위치 · 이번 측정의 적용을 적는다. 값은 `../analysis/metrics.md`(조건 비교와 W)와 아래 "값이 있는 곳"의 파일에 있다.

**표기**
- 자동: 채점기 `backend/src/privframe/service/scoring.py`(규칙 2.2)가 `score.json`에 쓴 값
- 자동-판정: 판정 뒤 다시 채점해야 나오는 값(쟁점 판정 issues-v1을 읽음)
- 스크립트: 기록을 읽어 무료로 계산한 값
- 판정: GPT-5.4 판정(issues-v1 · facts-v4 · diag-v1)
- 고쳐 적용: 정의는 같고, m 계열 필드에 맞춰 읽는 코드만 고친 것(`script-changes.md`)
- 적용 불가: 이유를 함께 적었다
- 평가 대상이 없으면 0이 아니라 N/A다

**코드 약칭**: `criteria` = `experiments/privframe-rag-v1/scripts/m1_criteria.py` · `diag` = `scripts/m1_diagnostics.py` · `chain` = `scripts/variant_chain.py` · `m3` = `analyst-m3/scripts/m3_metrics.py` · `causes` = `analyst-m3/scripts/m3_causes.py`

## 4.1 결과 (A)

| 지표 | 정의 · 분모 | 코드 | 적용 | m3 지표 ID |
|---|---|---|---|---|
| 결과가 모두 맞은 실행 | 노출 0 · 과잉 가림 0인 실행 / 실행 (기본 8 · 변형 16) | `criteria.measure` | 스크립트 | A.allRight.base · A.allRight.variants |
| 노출 대상 수 · 노출 실행 · 노출률 | 노출된 가릴 대상 수(합) · 노출이 난 실행 / 실행 · 상자 비율(실행 평균) | `scoring` targets.summary | 자동 | A.exposedTargets · A.exposedRuns |
| 노출 원인 단계 | not_found · misgrouped · unjudged · judged_keep · plan_gap · uncovered | `scoring` targets.mask rows.cause | 자동 → 원인 색인 | `causes.jsonl` 노출 줄 |
| 노출: 연결된 한계 있음 / 없음 | 노출된 정답 대상 가운데 제출의 한계(about_targets)가 그 시스템 대상을 가리킨 것 | `criteria.measure` | 스크립트 | A.exposedLinked |
| 표시 없는 노출 · 과잉 가림 세 갈래 | r 계열의 `applicability == uncertain`에 기댄다 | — | **적용 불가**: m 계열 제출에 그 필드가 없다. "연결된 한계 없음"이 같은 역할 | — |
| 과잉 가림 대상 수 · 실행 · 원인 | 가려진 남길 대상(합) · 과잉 가림이 난 실행 / 실행 · own_decision · collateral · misgrouped | `scoring` targets.keep | 자동 | A.overTargets · A.overRuns · 원인 색인 |
| 범위 초과 가림률 | 정답 범위보다 넓게 가린 비율(실행 평균) | `scoring` summary.overRange | 자동 | A.overRange |
| 가림 충실도 · 가림/남김 판단율 | summary.fidelity · maskJudged · keepJudged (실행 평균) | `scoring` | 자동 | A.fidelity · A.maskJudged · A.keepJudged |
| 균형 | summary.balance | `scoring` | 자동, 참고 | (지표표에 두지 않음, score.json) |
| 정답 편 × 분석가 판단 | 정답 편(가림 · 남김) × 결정(필수 · 권고 · 유지 · 없음) | `diag` answerAgainstDecision | 스크립트 | `m1-diagnostics.*.json` |
| 인식 · 계획 · 렌더 줄 | summary.found · planned · fidelity | `scoring` | 자동. 관찰 고정 확인: 144회 모두 found 1.00 | A.found · A.planReflected |

## 4.2 사실과 질문 (B)

| 지표 | 정의 · 분모 | 코드 | 적용 | m3 지표 ID |
|---|---|---|---|---|
| 사람 사실 반영 | 변형에서 바뀌어야 할 대상(/14) · 그대로여야 할 대상(/32)이 맞게 처리됨 · 그 밖의 사실 반영(/2) | `scoring` reflection, `criteria` | 자동 | B.personChanged · B.personUnchanged · B.otherReflected |
| 사람 사실 확보율 (느슨한 기준) | 확보된 (사실, 사람) 쌍 / 필요한 쌍 | `scoring` facts.person | 자동, 정의 그대로. 해석은 엄격 판정을 우선하나 그 판정이 검증 미달이라 둘 다 싣는다 | B.personFactsLenient |
| 대상별 사실 확보 (엄격 5상태) | secured · unknown_ok · not_asked · question_fault · wrong / (사실, 사람) 쌍 | `harness/factjudge.py` facts-v4 | 판정 — **V2 검증 미달, 참고** | B.strictSecured · B.strictWrong · B.strictQuestionFault |
| 필요한 사실의 미질문 · 필수 사실을 물음 | 물어야 할 사실 − 물은 사실(합) · 물은 / 물어야 할 사실(/62) | `scoring` facts.needed · asked | 스크립트 | B.notAskedFacts · B.askedFacts |
| 그 밖의 필수 사실 질문율 · 질문 적중률 | facts.other · onPoint / counted | `scoring` | 자동 | B.otherAsked · B.onPoint |
| 질문 영향 일치율 | 질문의 `impact`와 정답 비교 | — | **적용 불가**: m 계열 질문에 `impact`가 없다 | — |
| 질문 구성 오류 가~바 | 오류가 하나라도 있는 질문 단위 / 질문 단위 | facts-v4 questions | 판정 — **검증 미달, 참고** | B.questionErrors |
| 판단의 한계 설명 ㄱ · ㄴ · ㄷ | 미확보 사실마다 영향까지 설명(ㄱ) · 언급만(ㄴ) · 없음(ㄷ) / 미확보 사실 | facts-v4 explanations | 판정 — **검증 미달, 참고** | B.explainEffect · B.explainAbsent |
| 질문한 실행 · ask_user 호출 · 카드 · 줄 · 직접 입력 · 모름 · 나중에 · 둘째 묶음 | `diag` askCalls · cards · rows · typed · unknown · deferred | `diag.diagnose` | 스크립트 | B.askedRuns · B.askCalls · B.rows · B.typed · B.unknown · B.deferred · B.secondCall |
| 질문해 답을 받은 실행 | round ≥ 1 질문 가운데 answered가 있는 실행 / 실행 | `m3` | 고쳐 적용 (r 계열은 카드 상태를 읽었다) | B.answeredRuns |
| 게이트가 거른 질문 | 전달되지 않은 질문 줄(마), 사유별 | `diag` undelivered | 스크립트. 144회 모두 0. "맥락 질문"은 **적용 불가**(r 계열 개념) | B.undelivered |
| 첫 답 뒤 재검색 · 마지막 답 뒤 조사 · 답 뒤 열람 · 검색 전 질문 | 도구 호출 순서(events seq) / 답을 받은 실행 · 질문과 검색을 다 한 실행 | `m3` | 스크립트 | B.searchAfterFirstAnswer · B.toolAfterLastAnswer · B.openAfterAnswer · B.askBeforeSearch |
| 근거를 든 질문 | 질문에 근거 ID 필드 | — | **적용 불가**: m 계열 ask_user 스키마에 근거 ID 필드가 없다(구현 때 확인) | — |
| 사람 확인 카드 정확도 | — | — | **적용 불가** (사람 확인 꺼짐) | — |
| 응답기 정확도 | 대상별 질문 가운데 답의 이유가 그 사람을 말함 · 다른 사람 · 숨긴 사실 답 | `scripts/m2_responder_check.py` | 스크립트 + §3 코드 감사 | `m2-responder-check.m3-….json` |
| 확인된 답 없이 유지 · 그 가운데 노출 | 확인된 답이 없는 유지 사람(합) · 그중 노출로 센 것 | `diag` keptWithoutConfirmedAnswer(Exposed) | 스크립트 | B.keptUnconfirmed · B.keptUnconfirmedExposed |

## 4.3 쟁점 (C)

| 지표 | 정의 · 분모 | 코드 | 적용 | m3 지표 ID |
|---|---|---|---|---|
| 필수 쟁점 제기율 (결정 · 보고 나눔) | 제기된 필수 쟁점 / 필수 쟁점(기본 전부, 변형은 `raise: expected`) | `chain.expected` + issues-v1 | 자동-판정 (변형은 issue-judge.29.json) | C.raised · C.raised.base · C.raised.variants · C.decisiveRaised · C.reportRaised |
| 제기한 쟁점의 판단 · 쟁점 검색 · 정답에 없는 쟁점의 분석 | judgment right / 제기한 필수 쟁점 · searched / 필수 쟁점 · unmatched (실행당) | issues-v1 | 판정 | C.judgmentRight · C.searched · C.unmatched |
| 판정 흔들림 · 판정 검증 | 기본 24회 재판정 (V3) | `scripts/v3_wobble.py` | 다시 쟀다: 제기 94 % · 검색 96 % · 판단 86 % | W에 반영 |
| 분석 질문에 대상 ID · 대상 하나가 아닌 분석 · 실행당 분석 | issue_ko에 대상 ID · affected_targets ≥ 2 / 분석 · 분석(실행당) | `m3` | 고쳐 적용 (m 계열 필드 `issue_ko` · `affected_targets`) | C.namesTarget · C.multiTarget · C.analyses |

## 4.4 근거 (D)

| 지표 | 정의 · 분모 | 코드 | 적용 | m3 지표 ID |
|---|---|---|---|---|
| 필수 근거 전달 · 인용률 · 이유에만 적음 | 전달된 / 인용된 필수 근거 묶음 / 필수 근거 묶음(84) · sources.named | `scoring` sources, `chain.measures` | 자동 | D.delivered · D.cited · D.named |
| 인용 정확도 · 판례 사용 오류 (함정 포함) | authorityUse.errors (인용문 · 열지 않음 · 함정) · traps misusedIn | `scoring`, `chain.measures` | 자동 | D.quoteErrors · D.misuse |
| 오답 목록 인용 (비채점) | sources.listedAsWrong | `scoring` | 자동, 참고 | score.json |
| ① 찾지 않음 · ② 검색 후 미전달 · ③ 전달 후 미인용 · 코퍼스 · 색인에 없음 | sources.rows.cause | `scoring` | 자동-판정, **정의 그대로** | D.first · D.second · D.third · D.outsideIndex |
| ② 세분 · ① 세분 | 순위 · 질의 · kinds 필터 | `scripts/retrieval_attribution.py` | 스크립트, 정의 그대로 | `retrieval-attribution.m3-….json` |
| 깔때기 · 사용률 · 미수신 · 인용 없이 전달 | 묶음 단위 깔때기, 전달된 것의 인용, 전달 없이 인용 | `scripts/funnel.py`, `chain.member_check` | 스크립트 | D.citedWhenDelivered · D.citedWithoutDelivery · `funnel.m3-….json` |
| 뒷받침 근거 없는 분석 · 참고 등급뿐 · 조문 뒷받침 없는 필요 모자이크 | `diag` unsupported · referenceOnly / 분석 · requiredWithoutStatute | `diag.diagnose` | 스크립트 | D.unsupported · D.referenceOnly · D.requiredWithoutStatute |

## 4.5 변형 사슬 S1~S7

- `chain.chain`을 그대로 쓴다. 단위는 (실행, 정답 대상) 쌍이고, 해당하지 않는 단계는 N/A다.
  - S1 사실 확보 · S2 쟁점 제기 · S3 근거 전달 · S4 인용 · S5 판단 · S6a 결정 · S6b 결정이 그 쟁점 분석에 연결됨 · S7 최종 결과.
- 변형 실행도 쟁점 판정을 돌렸다(`issue-judge.29.json`).
- S6a · S6b가 읽는 필드는 m 계열에서 `requirements[].derivedFrom` · `keeps[].analyses`이고, `chain.chain`이 이미 둘 다 읽는다. 그래서 고칠 것이 없었다.
- 기본 실행의 다시 계산한 보고서가 `score.json`과 같은지(회귀 검사): 72회 모두 같음(`logs/inherited-chain.out`).
- m3 지표 ID는 S.S1 … S.S7이다.

## 4.6 조사 행동 · 제출 · 결함 · 한계 · 비용

| 지표 | 코드 | 적용 | m3 지표 ID |
|---|---|---|---|
| 검색 호출 · 질의 · 열람 · 영상 재확인 | `diag` | 스크립트 | R.searchCalls · R.queries · R.opened · R.inspected |
| 거절 · 예산 차단 | `diag` refused, `toolaudit` | 스크립트. 144회 모두 0 | R.refused |
| 문자열 질의 | `chain.behaviour` stringSent, `audit_defects.py` | 스크립트. M2a 1회, 나머지 0 | `logs/inherited-audit.out` |
| 첫 제출 전 열람 · 열람 뒤 재검색 | `chain.behaviour` | 스크립트 | R.readBeforeSubmit · R.searchAfterReading |
| 제출 · 형식 검증 반환과 사유 | `diag` submissions · returned · returnedWith | 스크립트 | R.submissions · R.returned |
| 분석 실패 · 분석 뒤 멈춤 · 채점 없음 · 실행 결함 · 도구 결함 감사 | `criteria.measure`, `harness/toolaudit.py` | 스크립트 · 자동 | R.stoppedAfterAnalysis · R.defects |
| 도구 없이 답함 | `diag` noToolReplies | 스크립트 | R.noToolReplies |
| 한계 · 분석 · 불확실성 · 모자이크 | `diag` | 스크립트 | R.limits · R.requiredMasks · R.recommendedMasks |
| `uncertainty_audit.py` 전체 | — | **적용 불가**: r 계열 제출 필드와 검증 문구를 전제한다 | — |
| 비용 · 시간 · 출력 토큰 · 가장 긴 · 느린 응답 | `diag`, 실행 기록 | 스크립트. 합계와 중앙값을 더했다 | R.costUsd · R.seconds · R.outputTokens (+ metrics.md "합계 · 중앙값") |

## 4.7 메타 지표

- 35 §6 관문 10개: 참고로만 계산했다(`m1-criteria.m3-….json`). 여섯 조건 모두 통과하지 못한다. 공통으로 걸린 관문은 "기본: 전달 ≥ 16"과 "기본: 인용 ≥ 11"이다.
- 재채점 바이트 검사: 144회 같음(rescore --check). 검색 고정 질의 재현율: `measurement/reference-trace.jsonl`(v5 프로필, 색인 지문이 v6와 같다).
- D27의 상관: 실행 24회 단위라 참고로도 의미가 약해 계산하지 않았다. 대신 원인 색인으로 연결을 직접 적었다.
- D21 §4.4 세부 노출 원인: 원인 색인(`measurement/causes/`)에서 다룬다.
- **적용 불가:** "설명의 질", D32의 불확실성 위치 · 유형, D32 기제 수치. 검증된 정의가 없거나 r 계열 전용이다.

## 값이 있는 곳

| 파일 | 만든 스크립트 |
|---|---|
| `../analysis/metrics.json` · `metrics.md` · `run-metrics.jsonl` | `m3_metrics.py` |
| `data/evalruns/privframe-rag-v1/analysis/m1-criteria.m3-m2a+…+m3-p5.json` | `m1_criteria.py` (`inherited.sh`) |
| `…/m1-diagnostics.m3-m2a.m3-p1.….json` | `m1_diagnostics.py` |
| `…/variant-chain.m3-….json` | `variant_chain.py` |
| `…/funnel.m3-….json` · `ladder.….json` · `r4-causes.m3-….json` · `m2-responder-check.m3-….json` · `audit-defects.json` · `retrieval-attribution.m3-….json` | 같은 이름의 스크립트 |
| 같은 파일의 사본 | `../analysis/inherited/` (data/는 git에 없어 사본을 둔다) |
