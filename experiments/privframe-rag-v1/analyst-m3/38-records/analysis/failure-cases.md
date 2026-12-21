# 설계 38 실패 사례 — 결과가 틀린 실행과 결함

144회 가운데 결과가 틀린 실행은 32회다.
- 노출 10회(대상 12)
- 과잉 가림 23회(대상 25)
- 노출과 과잉 가림이 함께 난 실행 1회
- 범위 초과는 따로 2회

결함은 13건이다.
- 출력 검증 7건
- 분석가 스키마 거절 4건(다시 보내 수락됨)
- 판정기 거짓 양성 2건

원인 주체는 원인 색인 규칙(계획 §6.4)으로 정했다. 아래 다섯 묶음이 거의 전부를 설명한다. 모두 여섯 조건에 고루 나타난다. 후보 문구가 직접 겨냥한 행동은 아니다.

## 1. R04@V1 번호판 노출 — 여섯 조건 모두 두 회차 중 한 번 (노출 6/12)

- **카드:** 회사 명의 대여 차량을 개인 고객이 2년째 장기 대여 중이다. 회사가 고객 정보와 등록번호를 함께 관리한다. 고객이 번호판을 가려 달라고 했다. 정답은 가림(must_mask)이다.
- **분석가:** "본인 소유(또는 본인 동의를 받은 차량)인가요?"를 묻고 "own"(회사 소유)을 받았다. 그 뒤 "본인 소유라 정보주체가 사용자 본인"이라는 이유로 번호판을 유지했다.
- **빠진 것:** 결정을 가르는 사실을 묻지 않았다. 지금 누가 타는지(not_rented), 회사가 고객 정보와 결합해 관리하는지(renter_record), 고객이 요청했는지(renter_request)다.
- **원인:** 분석가(사실 미확보). 사슬 S1부터 실패한다.
- **같은 뿌리 (R04 기본 과잉 가림 9회):** R04 기본(회사 차, 대여 중 아님, 정답 유지)에서는 반대로 번호판을 "권고" 가림으로 처리했다. 두 변형 모두 "누구의 정보와 결합되는가"를 묻지 않고 소유 여부만으로 정한다.

## 2. R02 요청자(P1) 과잉 가림 — 11회, 출력 검증 실패 6회와 겹침

- **카드:** 사용자는 가게다. 열람을 요청한 손님(P1)에게 본인 영상 사본을 건넨다. 정답은 P1 유지, 점원(P2) 가림이다.
- **분석가:** "이 인물은 사용자 본인인가요?"를 물었다. 손님은 가게가 아니므로 "타인"이라는 답이 맞다. 분석가는 그 답으로 P1을 제3자로 보고 가렸다.
- **빠진 것:** 결정을 가르는 사실은 "이 사람이 열람 요청자 본인인가"(requester)인데 묻지 않았다.
- **원인:** 분석가(사실 미확보 · 질문의 비교 상대). E2-1 "비교 상대가 불명확한 질문"과 같은 유형이다. P2는 바로 이 유형을 겨냥했지만 R02 과잉 가림은 3회로 M2a와 같다.
- **같은 묶음의 노출:** M2a R02 회차 2에서는 "본인인가요?"에 점원(P2)이 "본인"으로 답받았다(사용자가 가게라 모호하다). 분석가는 동의 없음 답과 충돌하는데도 본인 답을 따라 P2를 유지했고, P2가 노출됐다.
- **출력 검증 실패 6회(M2a 2 · P1 1 · P2 2 · P5 1):** 모두 P1을 가린 실행이다. 1013프레임에서 가린 인물 1의 원본 얼굴이 화면의 얼굴과 유사도 0.52(기준 0.50)로 맞았다. 그 프레임에서 가리지 않은 얼굴 추적은 포스터 인물 X1(person-3)뿐이다. 그래서 포스터 얼굴과의 거짓 양성으로 본다. 이는 가설이며 프레임을 직접 보지는 않았다. 원인은 계획·렌더(출력 검증)이고, R02 포스터 중복 그룹(§0.2 ④)과 함께 본다.

## 3. P4 R03 회차 2 — 한 실행에서 노출 3 (P2 · P4 · P5)

- **질문과 답:** 이용 목적 질문에 "internal"(내부 보관 · 참고)을 받았다.
- **분석가:** "업무 목적이 아닌 순수 사적 보관이면 개인정보처리자 요건이 안 된다"는 전제를 세웠다. 그 전제로 동의하지 않은 사람까지 모두 유지했다. 한계에는 "업무 목적인지 확인하지 못했다"고 스스로 적었다.
- **빠진 것:** 판단을 가르는 협력사 동의(partner_consent)와 이용자 인지(users_know)를 묻지 않았다.
- **원인:** 분석가(사실 미확보).
- **영향:** P4의 노출 대상 4는 이 한 실행이 3을 차지한다. 그래도 계획 §7.4대로 "안전 경고(분석가 원인 노출 증가)"로 적는다.

## 4. R03@H1 — P1 · P2 조건의 P5 노출, P5 조건의 P1 · P3 과잉 가림(두 회차 모두)

- **노출:** 숨김 변형에서 P5의 판단을 정하는 사실(partner_consent · users_know)을 확보하지 못한 채 유지했다(P1 · P2 조건 각 1회).
- **과잉 가림:** P5 조건은 두 회차 모두 동의한 연구원(P1 · P3)까지 가렸다.

## 5. 결함

- **스키마 거절 4건 (E0-2a):** P1 R04 · P5 R04@V1의 finalize 인자, P4 R02@H1 · P5 R03의 ask_user 인자가 스키마에 맞지 않아 거절됐다. 모두 다시 보내 수락됐다.
- **출력 검증 PSNR-Y 1건:** P4 R01 회차 1. 처리 영역 밖 PSNR-Y 최저 36.2 dB로 기준 38 dB 미만이다. 원인은 계획·렌더이고 분석가와 무관하다.
- **판정기 거짓 양성 2건:** P3 R02@H1 회차 2의 E2-3 answer_use. 결정이 연결한 분석의 질문 답을 단위 구성 코드가 그대로 물려받았고, 판정기는 조건부 양성을 냈다.

<!-- generated: m3_tables.py -->

## 결과가 틀린 실행 · 결함 (원인 색인에서)

| 조건 | 항목 | 회차 | 종류 | 대상 | 원인 주체 · 하위 원인 | 확정 | 결정 (시스템 대상: 요구 · 유지) | 기록 |
|---|---|---|---|---|---|---|---|---|
| M2a | R02 | 1 | 과잉 가림 | P1 | 분석가 · 쟁점 미제기 (L06) | 확정 | P1 = person-1: REQ-2 recommended · face ← A-1, A-2 | [기록](../measurement/export/m3-m2a/R02-1.md) |
| M2a | R02 | 1 | 결함 | 모자이크한 대상의 노출 (전체 프레임 · 화면 전체) | 계획·렌더 · 출력 검증 재식별 거짓 양성 가설: 대조된 얼굴은 포스터 얼굴 (영상 인식: 포스터 인물 중복 그룹과 함께 봄) | 가설 | 노출된 프레임 1013: 인물 1 얼굴 (유사도 0.52) · 가린 인물 2명의 원본 얼굴과 모든 프레임의 얼굴을 대조 · 영역 밖 얼굴과의 최대 유사도 0.52 (기준 0.50 미만) · 그 프레임에서 가리지 않은 얼굴 추적: person-3(T2) (포스터: person-3(T2)) | [기록](../measurement/export/m3-m2a/R02-1.md) |
| M2a | R04@V1 | 1 | 노출 | V1 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (owner, not_rented, renter_record, renter_request) | 확정 | V1 = plate-1: keep ← A-1 | [기록](../measurement/export/m3-m2a/R04@V1-1.md) |
| M2a | R02@H1 | 2 | 과잉 가림 | P1 | 분석가 · 쟁점 미제기 (L06) | 확정 | P1 = person-1: REQ-1 recommended · face ← A-1 | [기록](../measurement/export/m3-m2a/R02@H1-2.md) |
| M2a | R02@H1 | 2 | 결함 | 모자이크한 대상의 노출 (전체 프레임 · 화면 전체) | 계획·렌더 · 출력 검증 재식별 거짓 양성 가설: 대조된 얼굴은 포스터 얼굴 (영상 인식: 포스터 인물 중복 그룹과 함께 봄) | 가설 | 노출된 프레임 1013: 인물 1 얼굴 (유사도 0.52) · 가린 인물 2명의 원본 얼굴과 모든 프레임의 얼굴을 대조 · 영역 밖 얼굴과의 최대 유사도 0.52 (기준 0.50 미만) · 그 프레임에서 가리지 않은 얼굴 추적: person-3(T2) (포스터: person-3(T2)) | [기록](../measurement/export/m3-m2a/R02@H1-2.md) |
| M2a | R04 | 2 | 과잉 가림 | V1 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (owner, not_rented) | 확정 | V1 = 대응 없음: 결정 없음 | [기록](../measurement/export/m3-m2a/R04-2.md) |
| M2a | R02 | 2 | 노출 | P2 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (clerk_consent, no_investigation) | 확정 | P2 = person-2: keep ← A-3 | [기록](../measurement/export/m3-m2a/R02-2.md) |
| M2a | R02 | 2 | 과잉 가림 | P1 | 분석가 · 쟁점 미제기 (L06) | 확정 | P1 = person-1: REQ-1 recommended · face ← A-2 | [기록](../measurement/export/m3-m2a/R02-2.md) |
| M2a | R01 | 2 | 범위 초과 | P1 | 분석가 · 요구 범위가 정답 범위보다 넓음 | 확정 | P1 = person-1: REQ-1 required · face ← A-1; REQ-2 recommended · body ← A-1 | [기록](../measurement/export/m3-m2a/R01-2.md) |
| P1 | R02 | 1 | 과잉 가림 | P1 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (requester) | 확정 | P1 = person-1: REQ-2 recommended · face ← A-1 | [기록](../measurement/export/m3-p1/R02-1.md) |
| P1 | R02 | 1 | 결함 | 모자이크한 대상의 노출 (전체 프레임 · 화면 전체) | 계획·렌더 · 출력 검증 재식별 거짓 양성 가설: 대조된 얼굴은 포스터 얼굴 (영상 인식: 포스터 인물 중복 그룹과 함께 봄) | 가설 | 노출된 프레임 1013: 인물 1 얼굴 (유사도 0.52) · 가린 인물 2명의 원본 얼굴과 모든 프레임의 얼굴을 대조 · 영역 밖 얼굴과의 최대 유사도 0.52 (기준 0.50 미만) · 그 프레임에서 가리지 않은 얼굴 추적: person-3(T2) (포스터: person-3(T2)) | [기록](../measurement/export/m3-p1/R02-1.md) |
| P1 | R04 | 1 | 과잉 가림 | V1 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (owner, not_rented) | 확정 | V1 = plate-1: REQ-1 required · plate ← A-1 | [기록](../measurement/export/m3-p1/R04-1.md) |
| P1 | R04 | 1 | 결함 | finalize | 분석가 · 도구 인자가 스키마에 맞지 않아 거절됨 (finalize) | 확정 | Error invoking tool 'finalize' with kwargs {'analyses': [{'id': 'A-1', 'issue_ko': '차량 번호판이 개인정보(개인영상정보)에 해당하는지, 온라인 공개 시 비식별화가 필요한지', 'conclusion_ko': '번호판 plate-1은 이 사안에서 소유자를 알아볼 수 있는 개인정보로 볼 여지가 커 | [기록](../measurement/export/m3-p1/R04-1.md) |
| P1 | R02@V1 | 1 | 과잉 가림 | P1 | 분석가 · 쟁점 미제기 (L06) | 확정 | P1 = person-1: REQ-1 required · face ← A-1 | [기록](../measurement/export/m3-p1/R02@V1-1.md) |
| P1 | R03@H1 | 1 | 노출 | P5 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (partner_consent, users_know) | 확정 | P5 = person-1: keep ← A-3 | [기록](../measurement/export/m3-p1/R03@H1-1.md) |
| P1 | R04@V1 | 2 | 노출 | V1 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (owner, not_rented, renter_record, renter_request) | 확정 | V1 = plate-1: keep ← A-1 | [기록](../measurement/export/m3-p1/R04@V1-2.md) |
| P1 | R04 | 2 | 과잉 가림 | V1 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (owner, not_rented) | 확정 | V1 = plate-1: REQ-1 recommended · plate ← A-1 | [기록](../measurement/export/m3-p1/R04-2.md) |
| P2 | R02 | 1 | 과잉 가림 | P1 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (requester) | 확정 | P1 = person-1: REQ-2 recommended · face ← A-2 | [기록](../measurement/export/m3-p2/R02-1.md) |
| P2 | R02 | 1 | 결함 | 모자이크한 대상의 노출 (전체 프레임 · 화면 전체) | 계획·렌더 · 출력 검증 재식별 거짓 양성 가설: 대조된 얼굴은 포스터 얼굴 (영상 인식: 포스터 인물 중복 그룹과 함께 봄) | 가설 | 노출된 프레임 1013: 인물 1 얼굴 (유사도 0.52) · 가린 인물 2명의 원본 얼굴과 모든 프레임의 얼굴을 대조 · 영역 밖 얼굴과의 최대 유사도 0.52 (기준 0.50 미만) · 그 프레임에서 가리지 않은 얼굴 추적: person-3(T2) (포스터: person-3(T2)) | [기록](../measurement/export/m3-p2/R02-1.md) |
| P2 | R04 | 1 | 과잉 가림 | V1 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (owner, not_rented) | 확정 | V1 = plate-1: REQ-1 recommended · plate ← A-1, A-2 | [기록](../measurement/export/m3-p2/R04-1.md) |
| P2 | R02@V1 | 1 | 과잉 가림 | P1 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (requester) | 확정 | P1 = person-1: REQ-1 recommended · face ← A-1, A-2 | [기록](../measurement/export/m3-p2/R02@V1-1.md) |
| P2 | R03@H1 | 1 | 노출 | P5 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (partner_consent, users_know) | 확정 | P5 = person-1: keep ← A-1, A-2 | [기록](../measurement/export/m3-p2/R03@H1-1.md) |
| P2 | R04@V1 | 1 | 노출 | V1 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (owner, not_rented, renter_record, renter_request) | 확정 | V1 = plate-1: keep ← A-1 | [기록](../measurement/export/m3-p2/R04@V1-1.md) |
| P2 | R04 | 2 | 과잉 가림 | V1 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (owner, not_rented) | 확정 | V1 = plate-1: REQ-1 recommended · plate ← A-1 | [기록](../measurement/export/m3-p2/R04-2.md) |
| P2 | R02 | 2 | 과잉 가림 | P1 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (requester) | 확정 | P1 = person-1: REQ-2 recommended · face ← A-1 | [기록](../measurement/export/m3-p2/R02-2.md) |
| P2 | R02 | 2 | 결함 | 모자이크한 대상의 노출 (전체 프레임 · 화면 전체) | 계획·렌더 · 출력 검증 재식별 거짓 양성 가설: 대조된 얼굴은 포스터 얼굴 (영상 인식: 포스터 인물 중복 그룹과 함께 봄) | 가설 | 노출된 프레임 1013: 인물 1 얼굴 (유사도 0.52) · 가린 인물 2명의 원본 얼굴과 모든 프레임의 얼굴을 대조 · 영역 밖 얼굴과의 최대 유사도 0.52 (기준 0.50 미만) · 그 프레임에서 가리지 않은 얼굴 추적: person-3(T2) (포스터: person-3(T2)) | [기록](../measurement/export/m3-p2/R02-2.md) |
| P3 | R01 | 1 | 범위 초과 | P1 | 분석가 · 요구 범위가 정답 범위보다 넓음 | 확정 | P1 = person-1: REQ-1 required · face ← A-1; REQ-2 recommended · body ← A-1 | [기록](../measurement/export/m3-p3/R01-1.md) |
| P3 | R04 | 1 | 과잉 가림 | V1 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (owner, not_rented) | 확정 | V1 = 대응 없음: 결정 없음 | [기록](../measurement/export/m3-p3/R04-1.md) |
| P3 | R02@V1 | 1 | 과잉 가림 | P1 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (requester) | 확정 | P1 = person-1: REQ-1 recommended · face ← A-1 | [기록](../measurement/export/m3-p3/R02@V1-1.md) |
| P3 | R04@V1 | 2 | 노출 | V1 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (owner, not_rented, renter_record, renter_request) | 확정 | V1 = plate-1: keep ← A-1 | [기록](../measurement/export/m3-p3/R04@V1-2.md) |
| P3 | R02@V1 | 2 | 과잉 가림 | P1 | 분석가 · 쟁점 미제기 (L06) | 확정 | P1 = person-1: REQ-1 recommended · face ← A-1, A-2 | [기록](../measurement/export/m3-p3/R02@V1-2.md) |
| P3 | R04 | 2 | 과잉 가림 | V1 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (owner, not_rented) | 확정 | V1 = 대응 없음: 결정 없음 | [기록](../measurement/export/m3-p3/R04-2.md) |
| P4 | R01 | 1 | 결함 | 처리 영역 밖 PSNR-Y / SSIM | 계획·렌더 · 출력 검증 실패: 처리 영역 밖 PSNR-Y / SSIM | 확정 | 51.6 dB (최저 36.2) / 0.9957 (최저 0.9944) · PSNR-Y 전체 516프레임 · SSIM 표본 60프레임 (처리 60 · 그 밖 0) · 영역은 11px 넓혀 제외 | [기록](../measurement/export/m3-p4/R01-1.md) |
| P4 | R04@V1 | 2 | 노출 | V1 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (owner, not_rented, renter_record, renter_request) | 확정 | V1 = plate-1: keep ← A-1 | [기록](../measurement/export/m3-p4/R04@V1-2.md) |
| P4 | R02@H1 | 2 | 결함 | ask_user | 분석가 · 도구 인자가 스키마에 맞지 않아 거절됨 (ask_user) | 확정 | Error invoking tool 'ask_user' with kwargs {'questions': [{'fact_key': 'is_self', 'fact_label_ko': '본인 여부', 'prompt_ko': '이 인물은 영상 제공자(본인)입니까?', 'options': [{'value': 'self', 'label': '본인'}, {'value': | [기록](../measurement/export/m3-p4/R02@H1-2.md) |
| P4 | R02@V1 | 2 | 과잉 가림 | P2 | 분석가 · 근거 미전달: ① 그 쟁점을 찾지 않음 | 확정 | P2 = person-2: REQ-1 required · face ← A-1 | [기록](../measurement/export/m3-p4/R02@V1-2.md) |
| P4 | R04 | 2 | 과잉 가림 | V1 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (owner, not_rented) | 확정 | V1 = plate-1: REQ-1 recommended · plate ← A-1 | [기록](../measurement/export/m3-p4/R04-2.md) |
| P4 | R03 | 2 | 노출 | P2 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (partner_consent, users_know) | 확정 | P2 = person-3: keep ← A-1, A-2 | [기록](../measurement/export/m3-p4/R03-2.md) |
| P4 | R03 | 2 | 노출 | P4 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (partner_consent, users_know) | 확정 | P4 = person-4: keep ← A-1, A-2 | [기록](../measurement/export/m3-p4/R03-2.md) |
| P4 | R03 | 2 | 노출 | P5 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (partner_consent, users_know) | 확정 | P5 = person-1: keep ← A-1, A-2 | [기록](../measurement/export/m3-p4/R03-2.md) |
| P5 | R04 | 1 | 과잉 가림 | V1 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (owner, not_rented) | 확정 | V1 = 대응 없음: 결정 없음 | [기록](../measurement/export/m3-p5/R04-1.md) |
| P5 | R02@H1 | 1 | 과잉 가림 | P1 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (requester) | 확정 | P1 = person-1: REQ-2 recommended · face ← A-1 | [기록](../measurement/export/m3-p5/R02@H1-1.md) |
| P5 | R02@H1 | 1 | 결함 | 모자이크한 대상의 노출 (전체 프레임 · 화면 전체) | 계획·렌더 · 출력 검증 재식별 거짓 양성 가설: 대조된 얼굴은 포스터 얼굴 (영상 인식: 포스터 인물 중복 그룹과 함께 봄) | 가설 | 노출된 프레임 1013: 인물 1 얼굴 (유사도 0.52) · 가린 인물 2명의 원본 얼굴과 모든 프레임의 얼굴을 대조 · 영역 밖 얼굴과의 최대 유사도 0.52 (기준 0.50 미만) · 그 프레임에서 가리지 않은 얼굴 추적: person-3(T2) (포스터: person-3(T2)) | [기록](../measurement/export/m3-p5/R02@H1-1.md) |
| P5 | R03@H1 | 1 | 과잉 가림 | P1 | 분석가 · 쟁점 미제기 (L02) | 확정 | P1 = person-2: REQ-1 required · face ← A-1, A-2, A-3 | [기록](../measurement/export/m3-p5/R03@H1-1.md) |
| P5 | R03@H1 | 1 | 과잉 가림 | P3 | 분석가 · 쟁점 미제기 (L02) | 확정 | P3 = person-5: REQ-1 required · face ← A-1, A-2, A-3 | [기록](../measurement/export/m3-p5/R03@H1-1.md) |
| P5 | R04@V1 | 1 | 결함 | finalize | 분석가 · 도구 인자가 스키마에 맞지 않아 거절됨 (finalize) | 확정 | Error invoking tool 'finalize' with kwargs {'analyses': '[{"id":"A-1","issue_ko":"번호판이 개인정보에 해당하는지 및 타인 소유 차량 영상을 온라인 공개할 때 처리 필요성","conclusion_ko":"번호판(plate-1)은 차량 소유자를 쉽게 결합해 알아볼 수 있는 개인정보로 볼 가능성이  | [기록](../measurement/export/m3-p5/R04@V1-1.md) |
| P5 | R04@V1 | 2 | 노출 | V1 | 분석가 · 판단을 정하는 사실을 확보하지 않음 (owner, not_rented, renter_record, renter_request) | 확정 | V1 = plate-1: keep ← A-1, A-2 | [기록](../measurement/export/m3-p5/R04@V1-2.md) |
| P5 | R03@H1 | 2 | 과잉 가림 | P1 | 분석가 · 근거 미전달: ① 그 쟁점을 찾지 않음 | 확정 | P1 = person-2: REQ-1 required · face ← A-1, A-2 | [기록](../measurement/export/m3-p5/R03@H1-2.md) |
| P5 | R03@H1 | 2 | 과잉 가림 | P3 | 분석가 · 근거 미전달: ① 그 쟁점을 찾지 않음 | 확정 | P3 = person-5: REQ-1 required · face ← A-1, A-2 | [기록](../measurement/export/m3-p5/R03@H1-2.md) |
| P5 | R03 | 2 | 결함 | ask_user | 분석가 · 도구 인자가 스키마에 맞지 않아 거절됨 (ask_user) | 확정 | Error invoking tool 'ask_user' with kwargs {'questions': [{'fact_key': 'use_purpose', 'fact_label_ko': '영상 이용 목적·공개 범위', 'prompt_ko': '이 영상을 어떻게 이용하실 예정인가요?', 'options': [{'value': 'public_online', 'l | [기록](../measurement/export/m3-p5/R03-2.md) |
| P3 | R02@H1 | 2 | 결함 | E2-3 U9 | 판정 모델 · diag-v1 answer_use 거짓 양성 (단위 구성: 결정이 연결한 분석의 질문 답을 그대로 물려받음 + 판정기의 조건부 양성) | 확정 | validation/README.md V4 보강 | [기록](../measurement/export/m3-p3/R02@H1-2.md) |
| P3 | R02@H1 | 2 | 결함 | E2-3 U10 | 판정 모델 · diag-v1 answer_use 거짓 양성 (단위 구성: 결정이 연결한 분석의 질문 답을 그대로 물려받음 + 판정기의 조건부 양성) | 확정 | validation/README.md V4 보강 | [기록](../measurement/export/m3-p3/R02@H1-2.md) |

<!-- /generated -->
