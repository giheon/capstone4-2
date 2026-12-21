# 설계 38 — 물려받은 스크립트에 고친 것 (계획 §4 "고쳐 적용")

**원칙:** 지표의 정의는 바꾸지 않았다. 고친 것은 다음 두 가지뿐이다.
- 라벨을 받아 다른 파일에 쓰게 한 것
- 판정을 다시 돌릴 때 앞의 요약을 덮지 않게 한 것

기본 라벨로 돌리면 예전과 같은 파일에 같은 내용을 쓴다.

## 고친 파일

| 파일 | 무엇을 | 왜 | 기본 동작 |
|---|---|---|---|
| `experiments/privframe-rag-v1/scripts/m2_responder_check.py` | 명령줄 라벨을 받는다(`sys.argv[1:] or LABELS`). 라벨이 기본과 다르면 `m2-responder-check.<라벨들>.json`에 쓴다 | 이전에는 37의 라벨이 코드에 박혀 있어 m3 조건에 돌릴 수 없었다 | 그대로 |
| `experiments/privframe-rag-v1/scripts/retrieval_attribution.py` | 라벨이 기본과 다르면 `retrieval-attribution.<라벨들>.json`에 쓴다 | 이전에는 출력 이름이 하나로 고정이라 m3 조건으로 돌리면 2026-11-28의 기록(설계 30 후속)을 덮었다 | 그대로 |
| `backend/src/privframe/harness/issuejudge.py` | `judge --case`(여러 번)로 판정할 케이스를 좁힌다 | V3(판정 흔들림)에서 회차 1 기본 실행 24회만 다시 판정했다 | 그대로 |
| 같은 파일 | `--file`이 기본(`issue-judge.json`)이 아니면 요약 이름에 그 파일 이름을 붙인다(`issue-judge.<라벨들>.v3.json`) | 이전에는 재판정의 요약이 첫 판정의 요약을 덮었다 | 그대로 |
| 같은 파일 | 판정 원문을 케이스에 `<판정 파일>.raw.jsonl`로 남긴다 | 계획 §6.3 "판정: 해석값만 → `*.raw.jsonl`" | 원문 파일이 하나 더 생길 뿐 판정은 같다 |

**retrieval_attribution의 덮어쓰기 위험과 결과:**
- m3 조건의 첫 실행(`inherited.sh`)은 고치기 전 코드로 시작했다. 끝까지 갔다면 고정 이름 파일을 덮었을 것이다. 그래서 먼저 원본을 `retrieval-attribution.default-2026-11-28.bak.json`으로 보관했다(sha256 앞자리 `4ae1c995701ab2b4`).
- 첫 실행은 MPS에서 멈춰 아무것도 쓰지 않은 채 중단했다.
- 이후 실행은 모두 고친 코드로 돌렸다. MPS 재시도도 멈춰서 CPU로 돌렸고, CPU는 오래 걸려 멈췄다. 마지막 MPS 실행이 끝났다.
- 새 출력은 처음부터 `retrieval-attribution.m3-m2a+m3-p1+m3-p2+m3-p3+m3-p4+m3-p5.json`에 쓰였다. 고정 이름 파일은 한 번도 바뀌지 않았다(끝난 뒤 sha256 `4ae1c995…` 확인).
- 기록: `../measurement/logs/inherited.log`, 경위는 `../README.md` "retrieval_attribution 주의"

## 고치지 않고 그대로 쓴 것

| 파일 | 확인한 것 |
|---|---|
| `m1_criteria.py` · `m1_diagnostics.py` | 이미 라벨을 받고 m 계열 상태(`questions` · `requirements` · `keeps` · `unresolved`)를 읽는다 |
| `variant_chain.py` | 이미 라벨을 받는다. S6a · S6b가 m 계열 필드(`derivedFrom` · `keeps[].analyses`)를 읽는다. 기본 실행 72회의 다시 계산한 보고서가 `score.json`과 같다(회귀 없음) |
| `funnel.py` · `ladder.py` · `r4_causes.py` · `audit_defects.py` | 라벨을 받는다. `audit_defects.py`는 세트의 모든 기록을 감사하고, m3 조건 줄은 `logs/inherited-audit.out`에 있다 |
| `m1_export.py` | `--to=analyst-m3/38-records/measurement/export`로 썼다 |

## 이번에 새로 만든 스크립트 (`analyst-m3/scripts/`)

| 스크립트 | 하는 일 |
|---|---|
| `m3_records.py` | 실행 기록 보강(메시지 전문, 입력 해시 재구성)과 기록 점검표 |
| `diag_judge.py` | 새 판정 diag-v1(E1-3 · E2 · E3 · E4-2) |
| `reference_trace.py` | 고정 참조 질의의 검색 기록(E-R) |
| `providers.py` | E0-3 제공자 분포. 경로를 바꾼 뒤에는 분석가가 모두 Anthropic API다 |
| `v1_responder_replay.py` · `v2_sample.py` · `v2_sheets.py` · `v2_wobble.py` · `v3_wobble.py` · `v4_agree.py` · `e3_sheets.py` · `e3_agree.py` | 응답기와 판정의 검증 V1~V4, E3 표본값 |
| `judges.sh` · `inherited.sh` | 판정과 물려받은 스크립트를 차례로 돌리는 셸 |
| `m3_metrics.py` | 실행마다 모든 지표 → 조건 값 → W → 판독 → 후보 정리(§7) |
| `m3_causes.py` | 원인 색인(§6.4) |
| `m3_index.py` | 실행 색인, 원문 묶음, 근거 본문(§6.3 · §6.4) |
