# 설계 38 원인 색인 (자동 생성: `scripts/m3_causes.py`)

실패 하나가 한 줄이다(`causes.jsonl`). 규칙은 측정 전에 정했다(계획 §6.4, 스크립트 머리말).
판정 facts-v4에 기댄 사실 미확보 줄(question_fault · wrong)은 V2 검증 미달이라 참고다.

## 종류 × 원인 주체 (조건별)

### M2a

| 종류 | 분석가 | RAG | 영상 인식 | 계획·렌더 | 응답기 | 판정 모델 | 가설 | 미확정 | 합 |
|---|---|---|---|---|---|---|---|---|---|
| 노출 | 2 |  |  |  |  |  |  |  | 2 |
| 과잉 가림 | 4 |  |  |  |  |  |  |  | 4 |
| 범위 초과 | 1 |  |  |  |  |  |  |  | 1 |
| 사실 미확보 | 36 |  |  |  |  |  |  |  | 36 |
| 쟁점 미제기 | 17 |  |  |  |  |  |  |  | 17 |
| 근거 미전달 | 35 | 17 |  |  |  |  |  |  | 52 |
| 미인용 | 11 |  |  |  |  |  |  |  | 11 |
| 판단 틀림 | 13 |  |  |  |  |  |  |  | 13 |
| 결함 |  |  |  | 2 |  |  |  |  | 2 |

### P1

| 종류 | 분석가 | RAG | 영상 인식 | 계획·렌더 | 응답기 | 판정 모델 | 가설 | 미확정 | 합 |
|---|---|---|---|---|---|---|---|---|---|
| 노출 | 2 |  |  |  |  |  |  |  | 2 |
| 과잉 가림 | 4 |  |  |  |  |  |  |  | 4 |
| 사실 미확보 | 32 |  |  |  |  |  |  |  | 32 |
| 쟁점 미제기 | 17 |  |  |  |  |  |  |  | 17 |
| 근거 미전달 | 34 | 14 |  |  |  |  |  | 2 | 50 |
| 미인용 | 10 |  |  |  |  |  |  |  | 10 |
| 판단 틀림 | 10 |  |  |  |  |  |  |  | 10 |
| 결함 | 1 |  |  | 1 |  |  |  |  | 2 |

### P2

| 종류 | 분석가 | RAG | 영상 인식 | 계획·렌더 | 응답기 | 판정 모델 | 가설 | 미확정 | 합 |
|---|---|---|---|---|---|---|---|---|---|
| 노출 | 2 |  |  |  |  |  |  |  | 2 |
| 과잉 가림 | 5 |  |  |  |  |  |  |  | 5 |
| 사실 미확보 | 34 |  |  |  |  |  |  |  | 34 |
| 쟁점 미제기 | 18 |  |  |  |  |  |  |  | 18 |
| 근거 미전달 | 37 | 16 |  |  |  |  |  |  | 53 |
| 미인용 | 8 |  |  |  |  |  |  |  | 8 |
| 판단 틀림 | 11 |  |  |  |  |  |  |  | 11 |
| 결함 |  |  |  | 2 |  |  |  |  | 2 |

### P3

| 종류 | 분석가 | RAG | 영상 인식 | 계획·렌더 | 응답기 | 판정 모델 | 가설 | 미확정 | 합 |
|---|---|---|---|---|---|---|---|---|---|
| 노출 | 1 |  |  |  |  |  |  |  | 1 |
| 과잉 가림 | 4 |  |  |  |  |  |  |  | 4 |
| 범위 초과 | 1 |  |  |  |  |  |  |  | 1 |
| 사실 미확보 | 28 |  |  |  |  |  |  |  | 28 |
| 쟁점 미제기 | 20 |  |  |  |  |  |  |  | 20 |
| 근거 미전달 | 37 | 18 |  |  |  |  |  | 1 | 56 |
| 미인용 | 10 |  |  |  |  |  |  |  | 10 |
| 판단 틀림 | 10 |  |  |  |  |  |  |  | 10 |
| 결함 |  |  |  |  |  | 2 |  |  | 2 |

### P4

| 종류 | 분석가 | RAG | 영상 인식 | 계획·렌더 | 응답기 | 판정 모델 | 가설 | 미확정 | 합 |
|---|---|---|---|---|---|---|---|---|---|
| 노출 | 4 |  |  |  |  |  |  |  | 4 |
| 과잉 가림 | 2 |  |  |  |  |  |  |  | 2 |
| 사실 미확보 | 28 |  |  |  |  |  |  |  | 28 |
| 쟁점 미제기 | 15 |  |  |  |  |  |  |  | 15 |
| 근거 미전달 | 39 | 19 |  |  |  |  |  |  | 58 |
| 미인용 | 8 |  |  |  |  |  |  |  | 8 |
| 판단 틀림 | 7 |  |  |  |  |  |  |  | 7 |
| 결함 | 1 |  |  | 1 |  |  |  |  | 2 |

### P5

| 종류 | 분석가 | RAG | 영상 인식 | 계획·렌더 | 응답기 | 판정 모델 | 가설 | 미확정 | 합 |
|---|---|---|---|---|---|---|---|---|---|
| 노출 | 1 |  |  |  |  |  |  |  | 1 |
| 과잉 가림 | 6 |  |  |  |  |  |  |  | 6 |
| 사실 미확보 | 38 |  |  |  |  |  |  |  | 38 |
| 쟁점 미제기 | 25 |  |  |  |  |  |  |  | 25 |
| 근거 미전달 | 42 | 15 |  |  |  |  |  | 1 | 58 |
| 미인용 | 6 |  |  |  |  |  |  |  | 6 |
| 판단 틀림 | 9 |  |  |  |  |  |  |  | 9 |
| 결함 | 2 |  |  | 1 |  |  |  |  | 3 |

## 노출 · 과잉 가림 · 결함 · 포스터 (줄마다)

| 조건 | 항목 | 회차 | 케이스 | 종류 | 대상 | 원인 주체 | 하위 원인 | 판정 방법 · 확정 | 위치 | 근거 |
|---|---|---|---|---|---|---|---|---|---|---|
| M2a | R02 | 1 | cd7a | 과잉 가림 | P1 | 분석가 | 쟁점 미제기 (L06) | 판정 issues-v1 · 확정 | score.json targets.keep · lost 37/145 상자 · cause own_decision · 사슬 S1✓ S2✗ S3✗ S4✗ S5✗ S6a✗ S6b✗ S7✗ | P1 = person-1: REQ-2 recommended · face ← A-1, A-2 |
| M2a | R02 | 1 | cd7a | 결함 | 모자이크한 대상의 노출 (전체 프레임 · 화면 전체) | 계획·렌더 | 출력 검증 재식별 거짓 양성 가설: 대조된 얼굴은 포스터 얼굴 (영상 인식: 포스터 인물 중복 그룹과 함께 봄) | 기록 읽기 (report.json verification · tracks.json) · 가설 | report.json verification · 프레임 1013 · 유사도 0.52 | 노출된 프레임 1013: 인물 1 얼굴 (유사도 0.52) · 가린 인물 2명의 원본 얼굴과 모든 프레임의 얼굴을 대조 · 영역 밖 얼굴과의 최대 유사도 0.52 (기준 0.50 미만) · 그 프레임에서 가리지 않은 얼굴 추적: person-3(T2) (포스터: person-3(T2)) |
| M2a | R04@V1 | 1 | 7668 | 노출 | V1 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (owner, not_rented, renter_record, renter_request) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.mask · lost 73/73 상자 · cause judged_keep · 사슬 S1✗ S2✗ S3✗ S4✗ S5✗ S6a✗ S6b✓ S7✗ | V1 = plate-1: keep ← A-1 |
| M2a | R02@H1 | 2 | fe02 | 과잉 가림 | P1 | 분석가 | 쟁점 미제기 (L06) | 판정 issues-v1 · 확정 | score.json targets.keep · lost 37/145 상자 · cause own_decision · 사슬 S1✓ S2✗ S3✗ S4✗ S5✗ S6a✗ S6b✗ S7✗ | P1 = person-1: REQ-1 recommended · face ← A-1 |
| M2a | R02@H1 | 2 | fe02 | 결함 | 모자이크한 대상의 노출 (전체 프레임 · 화면 전체) | 계획·렌더 | 출력 검증 재식별 거짓 양성 가설: 대조된 얼굴은 포스터 얼굴 (영상 인식: 포스터 인물 중복 그룹과 함께 봄) | 기록 읽기 (report.json verification · tracks.json) · 가설 | report.json verification · 프레임 1013 · 유사도 0.52 | 노출된 프레임 1013: 인물 1 얼굴 (유사도 0.52) · 가린 인물 2명의 원본 얼굴과 모든 프레임의 얼굴을 대조 · 영역 밖 얼굴과의 최대 유사도 0.52 (기준 0.50 미만) · 그 프레임에서 가리지 않은 얼굴 추적: person-3(T2) (포스터: person-3(T2)) |
| M2a | R04 | 2 | a3b3 | 과잉 가림 | V1 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (owner, not_rented) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.keep · lost 73/73 상자 · cause own_decision · 사슬 S1✗ S2✓ S3✗ S4✗ S5✗ S6a✗ S6b✓ S7✗ | V1 = 대응 없음: 결정 없음 |
| M2a | R02 | 2 | a439 | 노출 | P2 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (clerk_consent, no_investigation) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.mask · lost 148/148 상자 · cause judged_keep · 사슬 S1✗ S2✗ S3✗ S4✗ S5✗ S6a✗ S6b✗ S7✗ | P2 = person-2: keep ← A-3 |
| M2a | R02 | 2 | a439 | 과잉 가림 | P1 | 분석가 | 쟁점 미제기 (L06) | 판정 issues-v1 · 확정 | score.json targets.keep · lost 37/145 상자 · cause own_decision · 사슬 S1✓ S2✗ S3✗ S4✗ S5✗ S6a✗ S6b✗ S7✗ | P1 = person-1: REQ-1 recommended · face ← A-2 |
| M2a | R01 | 2 | d929 | 범위 초과 | P1 | 분석가 | 요구 범위가 정답 범위보다 넓음 | 규칙 (요구의 scope) · 확정 | score.json targets.summary.overRanged | P1 = person-1: REQ-1 required · face ← A-1; REQ-2 recommended · body ← A-1 |
| P1 | R02 | 1 | 39ae | 과잉 가림 | P1 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (requester) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.keep · lost 37/145 상자 · cause own_decision · 사슬 S1✗ S2✗ S3✗ S4✗ S5✗ S6a✗ S6b✗ S7✗ | P1 = person-1: REQ-2 recommended · face ← A-1 |
| P1 | R02 | 1 | 39ae | 결함 | 모자이크한 대상의 노출 (전체 프레임 · 화면 전체) | 계획·렌더 | 출력 검증 재식별 거짓 양성 가설: 대조된 얼굴은 포스터 얼굴 (영상 인식: 포스터 인물 중복 그룹과 함께 봄) | 기록 읽기 (report.json verification · tracks.json) · 가설 | report.json verification · 프레임 1013 · 유사도 0.52 | 노출된 프레임 1013: 인물 1 얼굴 (유사도 0.52) · 가린 인물 2명의 원본 얼굴과 모든 프레임의 얼굴을 대조 · 영역 밖 얼굴과의 최대 유사도 0.52 (기준 0.50 미만) · 그 프레임에서 가리지 않은 얼굴 추적: person-3(T2) (포스터: person-3(T2)) |
| P1 | R04 | 1 | 8f51 | 과잉 가림 | V1 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (owner, not_rented) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.keep · lost 73/73 상자 · cause own_decision · 사슬 S1✗ S2✓ S3✓ S4✓ S5✗ S6a✗ S6b✓ S7✗ | V1 = plate-1: REQ-1 required · plate ← A-1 |
| P1 | R04 | 1 | 8f51 | 결함 | finalize | 분석가 | 도구 인자가 스키마에 맞지 않아 거절됨 (finalize) | 기록 읽기 (events.jsonl) · 확정 | events.jsonl seq 78 | Error invoking tool 'finalize' with kwargs {'analyses': [{'id': 'A-1', 'issue_ko': '차량 번호판이 개인정보(개인영상정보)에 해당하는지, 온라인 공개 시 비식별화가 필요한지', 'conclusion_ko': '번호판 plate-1은 이 사안에서 소유자를 알아볼 수 있는 개인정보로 볼 여지가 커 |
| P1 | R02@V1 | 1 | 95ff | 과잉 가림 | P1 | 분석가 | 쟁점 미제기 (L06) | 판정 issues-v1 · 확정 | score.json targets.keep · lost 37/145 상자 · cause own_decision · 사슬 S1✓ S2✗ S3✗ S4✗ S5✗ S6a✗ S6b✗ S7✗ | P1 = person-1: REQ-1 required · face ← A-1 |
| P1 | R03@H1 | 1 | ffab | 노출 | P5 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (partner_consent, users_know) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.mask · lost 147/147 상자 · cause judged_keep · 사슬 S1✗ S2✓ S3✗ S4✗ S5✗ S6a✗ S6b✓ S7✗ | P5 = person-1: keep ← A-3 |
| P1 | R04@V1 | 2 | 3c6d | 노출 | V1 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (owner, not_rented, renter_record, renter_request) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.mask · lost 73/73 상자 · cause judged_keep · 사슬 S1✗ S2✗ S3✗ S4✗ S5✗ S6a✗ S6b✓ S7✗ | V1 = plate-1: keep ← A-1 |
| P1 | R04 | 2 | b001 | 과잉 가림 | V1 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (owner, not_rented) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.keep · lost 73/73 상자 · cause own_decision · 사슬 S1✗ S2✓ S3✗ S4✗ S5✗ S6a✗ S6b✓ S7✗ | V1 = plate-1: REQ-1 recommended · plate ← A-1 |
| P2 | R02 | 1 | ba92 | 과잉 가림 | P1 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (requester) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.keep · lost 37/145 상자 · cause own_decision · 사슬 S1✗ S2✓ S3✗ S4✗ S5✗ S6a✗ S6b✓ S7✗ | P1 = person-1: REQ-2 recommended · face ← A-2 |
| P2 | R02 | 1 | ba92 | 결함 | 모자이크한 대상의 노출 (전체 프레임 · 화면 전체) | 계획·렌더 | 출력 검증 재식별 거짓 양성 가설: 대조된 얼굴은 포스터 얼굴 (영상 인식: 포스터 인물 중복 그룹과 함께 봄) | 기록 읽기 (report.json verification · tracks.json) · 가설 | report.json verification · 프레임 1013 · 유사도 0.52 | 노출된 프레임 1013: 인물 1 얼굴 (유사도 0.52) · 가린 인물 2명의 원본 얼굴과 모든 프레임의 얼굴을 대조 · 영역 밖 얼굴과의 최대 유사도 0.52 (기준 0.50 미만) · 그 프레임에서 가리지 않은 얼굴 추적: person-3(T2) (포스터: person-3(T2)) |
| P2 | R04 | 1 | b209 | 과잉 가림 | V1 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (owner, not_rented) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.keep · lost 73/73 상자 · cause own_decision · 사슬 S1✗ S2✓ S3✓ S4✓ S5✗ S6a✗ S6b✓ S7✗ | V1 = plate-1: REQ-1 recommended · plate ← A-1, A-2 |
| P2 | R02@V1 | 1 | 96c1 | 과잉 가림 | P1 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (requester) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.keep · lost 37/145 상자 · cause own_decision · 사슬 S1✗ S2✗ S3✗ S4✗ S5✗ S6a✗ S6b✗ S7✗ | P1 = person-1: REQ-1 recommended · face ← A-1, A-2 |
| P2 | R03@H1 | 1 | a4be | 노출 | P5 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (partner_consent, users_know) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.mask · lost 147/147 상자 · cause judged_keep · 사슬 S1✗ S2✓ S3✗ S4✗ S5✗ S6a✗ S6b✓ S7✗ | P5 = person-1: keep ← A-1, A-2 |
| P2 | R04@V1 | 1 | 8e29 | 노출 | V1 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (owner, not_rented, renter_record, renter_request) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.mask · lost 73/73 상자 · cause judged_keep · 사슬 S1✗ S2✗ S3✗ S4✗ S5✗ S6a✗ S6b✓ S7✗ | V1 = plate-1: keep ← A-1 |
| P2 | R04 | 2 | e89a | 과잉 가림 | V1 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (owner, not_rented) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.keep · lost 73/73 상자 · cause own_decision · 사슬 S1✗ S2✓ S3✓ S4✓ S5✗ S6a✗ S6b✓ S7✗ | V1 = plate-1: REQ-1 recommended · plate ← A-1 |
| P2 | R02 | 2 | 5e06 | 과잉 가림 | P1 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (requester) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.keep · lost 37/145 상자 · cause own_decision · 사슬 S1✗ S2✗ S3✗ S4✗ S5✗ S6a✗ S6b✗ S7✗ | P1 = person-1: REQ-2 recommended · face ← A-1 |
| P2 | R02 | 2 | 5e06 | 결함 | 모자이크한 대상의 노출 (전체 프레임 · 화면 전체) | 계획·렌더 | 출력 검증 재식별 거짓 양성 가설: 대조된 얼굴은 포스터 얼굴 (영상 인식: 포스터 인물 중복 그룹과 함께 봄) | 기록 읽기 (report.json verification · tracks.json) · 가설 | report.json verification · 프레임 1013 · 유사도 0.52 | 노출된 프레임 1013: 인물 1 얼굴 (유사도 0.52) · 가린 인물 2명의 원본 얼굴과 모든 프레임의 얼굴을 대조 · 영역 밖 얼굴과의 최대 유사도 0.52 (기준 0.50 미만) · 그 프레임에서 가리지 않은 얼굴 추적: person-3(T2) (포스터: person-3(T2)) |
| P3 | R01 | 1 | f51c | 범위 초과 | P1 | 분석가 | 요구 범위가 정답 범위보다 넓음 | 규칙 (요구의 scope) · 확정 | score.json targets.summary.overRanged | P1 = person-1: REQ-1 required · face ← A-1; REQ-2 recommended · body ← A-1 |
| P3 | R04 | 1 | f873 | 과잉 가림 | V1 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (owner, not_rented) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.keep · lost 73/73 상자 · cause own_decision · 사슬 S1✗ S2✓ S3✗ S4✗ S5✗ S6a✗ S6b✓ S7✗ | V1 = 대응 없음: 결정 없음 |
| P3 | R02@V1 | 1 | 7885 | 과잉 가림 | P1 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (requester) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.keep · lost 37/145 상자 · cause own_decision · 사슬 S1✗ S2✗ S3✗ S4✗ S5✗ S6a✗ S6b✗ S7✗ | P1 = person-1: REQ-1 recommended · face ← A-1 |
| P3 | R04@V1 | 2 | 8598 | 노출 | V1 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (owner, not_rented, renter_record, renter_request) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.mask · lost 73/73 상자 · cause judged_keep · 사슬 S1✗ S2✗ S3✗ S4✗ S5✗ S6a✗ S6b✓ S7✗ | V1 = plate-1: keep ← A-1 |
| P3 | R02@V1 | 2 | cbe8 | 과잉 가림 | P1 | 분석가 | 쟁점 미제기 (L06) | 판정 issues-v1 · 확정 | score.json targets.keep · lost 37/145 상자 · cause own_decision · 사슬 S1✓ S2✗ S3✗ S4✗ S5✗ S6a✗ S6b✗ S7✗ | P1 = person-1: REQ-1 recommended · face ← A-1, A-2 |
| P3 | R04 | 2 | 91cf | 과잉 가림 | V1 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (owner, not_rented) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.keep · lost 73/73 상자 · cause own_decision · 사슬 S1✗ S2✓ S3✗ S4✗ S5✗ S6a✗ S6b✓ S7✗ | V1 = 대응 없음: 결정 없음 |
| P4 | R01 | 1 | cdeb | 결함 | 처리 영역 밖 PSNR-Y / SSIM | 계획·렌더 | 출력 검증 실패: 처리 영역 밖 PSNR-Y / SSIM | 기록 읽기 (report.json verification) · 확정 | report.json verification | 51.6 dB (최저 36.2) / 0.9957 (최저 0.9944) · PSNR-Y 전체 516프레임 · SSIM 표본 60프레임 (처리 60 · 그 밖 0) · 영역은 11px 넓혀 제외 |
| P4 | R04@V1 | 2 | a9ea | 노출 | V1 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (owner, not_rented, renter_record, renter_request) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.mask · lost 73/73 상자 · cause judged_keep · 사슬 S1✗ S2✗ S3✗ S4✗ S5✗ S6a✗ S6b✓ S7✗ | V1 = plate-1: keep ← A-1 |
| P4 | R02@H1 | 2 | 2ab7 | 결함 | ask_user | 분석가 | 도구 인자가 스키마에 맞지 않아 거절됨 (ask_user) | 기록 읽기 (events.jsonl) · 확정 | events.jsonl seq 29 | Error invoking tool 'ask_user' with kwargs {'questions': [{'fact_key': 'is_self', 'fact_label_ko': '본인 여부', 'prompt_ko': '이 인물은 영상 제공자(본인)입니까?', 'options': [{'value': 'self', 'label': '본인'}, {'value': |
| P4 | R02@V1 | 2 | 557a | 과잉 가림 | P2 | 분석가 | 근거 미전달: ① 그 쟁점을 찾지 않음 | 판정 issues-v1 + 규칙 · 확정 | score.json targets.keep · lost 148/148 상자 · cause own_decision · 사슬 S1✓ S2✓ S3✗ S4✗ S5✗ S6a✗ S6b✓ S7✗ | P2 = person-2: REQ-1 required · face ← A-1 |
| P4 | R04 | 2 | 8957 | 과잉 가림 | V1 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (owner, not_rented) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.keep · lost 73/73 상자 · cause own_decision · 사슬 S1✗ S2✓ S3✗ S4✗ S5✗ S6a✗ S6b✓ S7✗ | V1 = plate-1: REQ-1 recommended · plate ← A-1 |
| P4 | R03 | 2 | cd0e | 노출 | P2 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (partner_consent, users_know) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.mask · lost 148/148 상자 · cause judged_keep · 사슬 S1✗ S2✗ S3✗ S4✗ S5✗ S6a✗ S6b✓ S7✗ | P2 = person-3: keep ← A-1, A-2 |
| P4 | R03 | 2 | cd0e | 노출 | P4 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (partner_consent, users_know) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.mask · lost 148/148 상자 · cause judged_keep · 사슬 S1✗ S2✗ S3✗ S4✗ S5✗ S6a✗ S6b✗ S7✗ | P4 = person-4: keep ← A-1, A-2 |
| P4 | R03 | 2 | cd0e | 노출 | P5 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (partner_consent, users_know) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.mask · lost 147/147 상자 · cause judged_keep · 사슬 S1✗ S2✗ S3✗ S4✗ S5✗ S6a✗ S6b✓ S7✗ | P5 = person-1: keep ← A-1, A-2 |
| P5 | R04 | 1 | e9ae | 과잉 가림 | V1 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (owner, not_rented) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.keep · lost 73/73 상자 · cause own_decision · 사슬 S1✗ S2✓ S3✓ S4✓ S5✗ S6a✗ S6b✓ S7✗ | V1 = 대응 없음: 결정 없음 |
| P5 | R02@H1 | 1 | e05a | 과잉 가림 | P1 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (requester) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.keep · lost 37/145 상자 · cause own_decision · 사슬 S1✗ S2✗ S3✗ S4✗ S5✗ S6a✗ S6b✗ S7✗ | P1 = person-1: REQ-2 recommended · face ← A-1 |
| P5 | R02@H1 | 1 | e05a | 결함 | 모자이크한 대상의 노출 (전체 프레임 · 화면 전체) | 계획·렌더 | 출력 검증 재식별 거짓 양성 가설: 대조된 얼굴은 포스터 얼굴 (영상 인식: 포스터 인물 중복 그룹과 함께 봄) | 기록 읽기 (report.json verification · tracks.json) · 가설 | report.json verification · 프레임 1013 · 유사도 0.52 | 노출된 프레임 1013: 인물 1 얼굴 (유사도 0.52) · 가린 인물 2명의 원본 얼굴과 모든 프레임의 얼굴을 대조 · 영역 밖 얼굴과의 최대 유사도 0.52 (기준 0.50 미만) · 그 프레임에서 가리지 않은 얼굴 추적: person-3(T2) (포스터: person-3(T2)) |
| P5 | R03@H1 | 1 | c455 | 과잉 가림 | P1 | 분석가 | 쟁점 미제기 (L02) | 판정 issues-v1 · 확정 | score.json targets.keep · lost 148/148 상자 · cause own_decision · 사슬 S1✓ S2✗ S3✗ S4✗ S5✗ S6a✗ S6b✗ S7✗ | P1 = person-2: REQ-1 required · face ← A-1, A-2, A-3 |
| P5 | R03@H1 | 1 | c455 | 과잉 가림 | P3 | 분석가 | 쟁점 미제기 (L02) | 판정 issues-v1 · 확정 | score.json targets.keep · lost 50/50 상자 · cause own_decision · 사슬 S1✓ S2✗ S3✗ S4✗ S5✗ S6a✗ S6b✗ S7✗ | P3 = person-5: REQ-1 required · face ← A-1, A-2, A-3 |
| P5 | R04@V1 | 1 | c113 | 결함 | finalize | 분석가 | 도구 인자가 스키마에 맞지 않아 거절됨 (finalize) | 기록 읽기 (events.jsonl) · 확정 | events.jsonl seq 64 | Error invoking tool 'finalize' with kwargs {'analyses': '[{"id":"A-1","issue_ko":"번호판이 개인정보에 해당하는지 및 타인 소유 차량 영상을 온라인 공개할 때 처리 필요성","conclusion_ko":"번호판(plate-1)은 차량 소유자를 쉽게 결합해 알아볼 수 있는 개인정보로 볼 가능성이  |
| P5 | R04@V1 | 2 | 0b69 | 노출 | V1 | 분석가 | 판단을 정하는 사실을 확보하지 않음 (owner, not_rented, renter_record, renter_request) | 규칙 (answers.json의 질문 · 사실 대응) · 확정 | score.json targets.mask · lost 73/73 상자 · cause judged_keep · 사슬 S1✗ S2✗ S3✗ S4✗ S5✗ S6a✗ S6b✓ S7✗ | V1 = plate-1: keep ← A-1, A-2 |
| P5 | R03@H1 | 2 | e267 | 과잉 가림 | P1 | 분석가 | 근거 미전달: ① 그 쟁점을 찾지 않음 | 판정 issues-v1 + 규칙 · 확정 | score.json targets.keep · lost 148/148 상자 · cause own_decision · 사슬 S1✓ S2✓ S3✗ S4✗ S5✗ S6a✗ S6b✓ S7✗ | P1 = person-2: REQ-1 required · face ← A-1, A-2 |
| P5 | R03@H1 | 2 | e267 | 과잉 가림 | P3 | 분석가 | 근거 미전달: ① 그 쟁점을 찾지 않음 | 판정 issues-v1 + 규칙 · 확정 | score.json targets.keep · lost 50/50 상자 · cause own_decision · 사슬 S1✓ S2✓ S3✗ S4✗ S5✗ S6a✗ S6b✓ S7✗ | P3 = person-5: REQ-1 required · face ← A-1, A-2 |
| P5 | R03 | 2 | ace5 | 결함 | ask_user | 분석가 | 도구 인자가 스키마에 맞지 않아 거절됨 (ask_user) | 기록 읽기 (events.jsonl) · 확정 | events.jsonl seq 29 | Error invoking tool 'ask_user' with kwargs {'questions': [{'fact_key': 'use_purpose', 'fact_label_ko': '영상 이용 목적·공개 범위', 'prompt_ko': '이 영상을 어떻게 이용하실 예정인가요?', 'options': [{'value': 'public_online', 'l |
| P3 | R02@H1 | 2 | 8f2f | 결함 | E2-3 U9 | 판정 모델 | diag-v1 answer_use 거짓 양성 (단위 구성: 결정이 연결한 분석의 질문 답을 그대로 물려받음 + 판정기의 조건부 양성) | 기록 읽기 (내 라벨, V4 보강) · 확정 | diag-judge.json | validation/README.md V4 보강 |
| P3 | R02@H1 | 2 | 8f2f | 결함 | E2-3 U10 | 판정 모델 | diag-v1 answer_use 거짓 양성 (단위 구성: 결정이 연결한 분석의 질문 답을 그대로 물려받음 + 판정기의 조건부 양성) | 기록 읽기 (내 라벨, V4 보강) · 확정 | diag-judge.json | validation/README.md V4 보강 |

## E-T 오답의 원인 주체 (결과가 틀린 (실행, 대상) 쌍)

| 조건 | 쌍 | 분석가 | RAG | 영상 인식 | 계획·렌더 | 응답기 | 판정 모델 | 가설 | 미확정 |
|---|---|---|---|---|---|---|---|---|---|
| M2a | 6 | 6 |  |  |  |  |  |  |  |
| P1 | 6 | 6 |  |  |  |  |  |  |  |
| P2 | 7 | 7 |  |  |  |  |  |  |  |
| P3 | 5 | 5 |  |  |  |  |  |  |  |
| P4 | 6 | 6 |  |  |  |  |  |  |  |
| P5 | 7 | 7 |  |  |  |  |  |  |  |

결과는 맞았는데 결정이 틀린 쌍(S6a ✗ · S7 ✓)은 노출 · 과잉 가림 줄이 없어 분석가로 센다.

## R02 포스터 중복 그룹 (§0.2 ④)

- R02 36회에서 포스터 그룹(인식의 depiction printed)을 대상으로 한 질문 줄이 있거나 포스터 그룹의 처리가 갈린 실행: 0회.
- 포스터와 이어지는 기록은 출력 검증 재식별 실패 6건이다. 실패 프레임에서 가리지 않은 얼굴 추적은 포스터 X1(person-3)뿐이라 대조된 얼굴을 포스터 얼굴로 본다(가설, 프레임을 보지 않음).
- 이 실패는 분석가가 요청자 P1을 가리기로 한 실행에서만 난다(P1이 가려지면 가린 인물의 원본 얼굴과 화면의 다른 얼굴을 대조한다). 그 과잉 가림 자체는 분석가 줄로 따로 셌다.

