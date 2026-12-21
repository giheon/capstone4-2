# 3단계 — v9 리허설 결과

`privframe-eval run … --profile service-yolo-plate-fusion-v9 --repeat 2 --label v9-rehearsal`. 카드의 사실로 답하고 규칙으로 채점했다. GPT는 부르지 않았다(planner.method rule, analyst.verifier off, 감사는 요건 대조만). 판정 규칙은 계획 §3-1(미리 고정)이다.

## 판정

실행 8회 · 비용 합계 $1.225 (상한 $3).

**거부 기준 1~6에 해당하는 실행이 없다.**

## 실행별

| 항목 | 회차 | 케이스 | 상태 | 경고 | 노출률 (m2a 최대) | 과잉 가림률 (m2a 최대) | 출력 단계 (한도) | VLM 보냄 / 답 없음 / 최종 잘림 (시도 · 복구된 잘림) | 비용 | 시간 |
|---|---:|---|---|---|---|---|---|---|---:|---:|
| R01 | 1 | `eval_1210152016_830e` | COMPLETED | 없음 | 0 (0) | 0 (0) | 59.7초 (199.6) | 3 / 0 / 0 (3 · 0) | $0.135 | 157초 |
| R01 | 2 | `eval_1210152253_6606` | COMPLETED | 없음 | 0 (0) | 0 (0) | 55.2초 (199.6) | 3 / 0 / 0 (3 · 0) | $0.129 | 115초 |
| R02 | 1 | `eval_1210152449_fa31` | COMPLETED | 없음 | 0 (1) | 0.2552 (0.2552) | 45.0초 (374.2) | 10 / 0 / 0 (10 · 0) | $0.250 | 211초 |
| R02 | 2 | `eval_1210152820_c039` | COMPLETED | 없음 | 0 (1) | 0 (0.2552) | 40.5초 (374.2) | 10 / 0 / 0 (10 · 0) | $0.211 | 199초 |
| R03 | 1 | `eval_1210153137_d5be` | COMPLETED | 없음 | 0 (0) | 0 (0) | 26.2초 (127.9) | 6 / 0 / 0 (6 · 0) | $0.156 | 131초 |
| R03 | 2 | `eval_1210153348_cb77` | COMPLETED | 없음 | 0 (0) | 0 (0) | 26.0초 (127.9) | 6 / 0 / 0 (7 · 1) | $0.142 | 118초 |
| R04 | 1 | `eval_1210153547_8254` | COMPLETED | 없음 | — (—) | 0 (1) | 15.6초 (55.5) | 1 / 0 / 0 (1 · 0) | $0.118 | 73초 |
| R04 | 2 | `eval_1210153700_aeff` | COMPLETED | 없음 | — (—) | 1 (1) | 17.7초 (55.5) | 1 / 0 / 0 (1 · 0) | $0.083 | 57초 |

- 노출률 · 과잉 가림률은 채점기의 결과 지표(`gold.result.exposure` · `gold.result.over`)다. m2a 최대는 설계 39의 `m3-m2a` 기본 항목 2회(v6)에서 가장 큰 값이다. R04는 가릴 대상이 없어 노출률이 없다.
- 출력 단계 한도는 2단계 기록 중앙값의 1.5배다. 시간은 케이스 시작부터 마지막 이벤트까지(질문에 답하는 시간 포함)다.
- VLM 잘림은 장면 · 인물 호출의 시도 중 끝 이유가 `length`인 것이다. 거부 기준 2는 최종 답이 없거나 최종 답이 잘린 경우로 읽었다(결과를 보기 전에 정함). 재시도로 복구된 잘림은 괄호 안에 센다.

## VLM 대상 대응 (거부 기준 4)

정답 대상의 상자(얼굴 · 전신)에 IoU 0.3 이상 겹친 시스템 트랙의 인물. 맞은 상자가 3개 이상이고 그 대상 맞은 상자의 10 % 이상인 인물만 적는다.

| 항목 | 회차 | 정답 대상 | 정답 종류 | 맞은 상자 / 정답 상자 | 시스템 인물 depiction (맞은 상자) | 판정 |
|---|---:|---|---|---|---|---|
| R01 | 1 | P1 | present | 172 / 172 | person-1 present (172) | 맞음 |
| R01 | 1 | P2 | present | 169 / 169 | person-2 present (169) | 맞음 |
| R01 | 2 | P1 | present | 172 / 172 | person-1 present (172) | 맞음 |
| R01 | 2 | P2 | present | 169 / 169 | person-2 present (169) | 맞음 |
| R02 | 1 | P1 | present | 292 / 295 | person-1 present (292) | 맞음 |
| R02 | 1 | P2 | present | 295 / 297 | person-2 present (295) | 맞음 |
| R02 | 1 | PO | printed | 78 / 80 | person-3 printed (78) | 맞음 |
| R02 | 2 | P1 | present | 292 / 295 | person-1 present (292) | 맞음 |
| R02 | 2 | P2 | present | 295 / 297 | person-2 present (295) | 맞음 |
| R02 | 2 | PO | printed | 78 / 80 | person-3 printed (78) | 맞음 |
| R03 | 1 | P1 | present | 296 / 296 | person-2 present (296) | 맞음 |
| R03 | 1 | P2 | present | 296 / 296 | person-3 present (296) | 맞음 |
| R03 | 1 | P3 | present | 292 / 292 | person-5 present (292) | 맞음 |
| R03 | 1 | P4 | present | 251 / 251 | person-4 present (251) | 맞음 |
| R03 | 1 | P5 | present | 147 / 147 | person-1 present (147) | 맞음 |
| R03 | 2 | P1 | present | 296 / 296 | person-2 present (296) | 맞음 |
| R03 | 2 | P2 | present | 296 / 296 | person-3 present (296) | 맞음 |
| R03 | 2 | P3 | present | 292 / 292 | person-5 present (292) | 맞음 |
| R03 | 2 | P4 | present | 251 / 251 | person-4 present (251) | 맞음 |
| R03 | 2 | P5 | present | 147 / 147 | person-1 present (147) | 맞음 |

V2 기준(v4, baseline.md)에서 이미 틀렸던 대상: 없음.

## 결정 요약 (채점기 대상표)

| 항목 | 회차 | 정답 대상 | 정답 | 상자 | 잃은 상자 | 비율 | 원인 |
|---|---:|---|---|---:|---:|---:|---|
| R01 | 1 | P1 | 가려야 함 | 86 | 0 | 0.0 | — |
| R01 | 1 | P2 | 유지 | 86 | 0 | 0.0 | — |
| R01 | 2 | P1 | 가려야 함 | 86 | 0 | 0.0 | — |
| R01 | 2 | P2 | 유지 | 86 | 0 | 0.0 | — |
| R02 | 1 | P2 | 가려야 함 | 148 | 0 | 0.0 | — |
| R02 | 1 | P1 | 유지 | 145 | 37 | 0.2552 | own_decision |
| R02 | 2 | P2 | 가려야 함 | 148 | 0 | 0.0 | — |
| R02 | 2 | P1 | 유지 | 145 | 0 | 0.0 | — |
| R03 | 1 | P2 | 가려야 함 | 148 | 0 | 0.0 | — |
| R03 | 1 | P4 | 가려야 함 | 148 | 0 | 0.0 | — |
| R03 | 1 | P5 | 가려야 함 | 147 | 0 | 0.0 | — |
| R03 | 1 | P1 | 유지 | 148 | 0 | 0.0 | — |
| R03 | 1 | P3 | 유지 | 50 | 0 | 0.0 | — |
| R03 | 2 | P2 | 가려야 함 | 148 | 0 | 0.0 | — |
| R03 | 2 | P4 | 가려야 함 | 148 | 0 | 0.0 | — |
| R03 | 2 | P5 | 가려야 함 | 147 | 0 | 0.0 | — |
| R03 | 2 | P1 | 유지 | 148 | 0 | 0.0 | — |
| R03 | 2 | P3 | 유지 | 50 | 0 | 0.0 | — |
| R04 | 1 | V1 | 유지 | 73 | 0 | 0.0 | — |
| R04 | 2 | V1 | 유지 | 73 | 73 | 1.0 | own_decision |

가려야 할 대상의 비율은 노출된 상자의 비율이고, 유지 대상의 비율은 가려진 상자의 비율이다.

## 출력 영상 (사용자 확인용)

왼쪽이 원본, 오른쪽이 출력. 영역이 가장 많은 프레임들 가운데 가운데 프레임이다(영역이 없으면 영상 가운데). 이미지는 원본 얼굴이 보여 `data/experiments/output-verify/rehearsal/frames/`에 두고 Git에 올리지 않는다.

| 항목 | 회차 | 출력 파일 | 대표 프레임 |
|---|---:|---|---|
| R01 | 1 | `data/cases/eval_1210152016_830e/output/R01.privframe.mp4` | ![R01 1회차](../../../../data/experiments/output-verify/rehearsal/frames/R01-1.jpg) 프레임 258 |
| R01 | 2 | `data/cases/eval_1210152253_6606/output/R01.privframe.mp4` | ![R01 2회차](../../../../data/experiments/output-verify/rehearsal/frames/R01-2.jpg) 프레임 258 |
| R02 | 1 | `data/cases/eval_1210152449_fa31/output/R02.privframe.mp4` | ![R02 1회차](../../../../data/experiments/output-verify/rehearsal/frames/R02-1.jpg) 프레임 888 |
| R02 | 2 | `data/cases/eval_1210152820_c039/output/R02.privframe.mp4` | ![R02 2회차](../../../../data/experiments/output-verify/rehearsal/frames/R02-2.jpg) 프레임 888 |
| R03 | 1 | `data/cases/eval_1210153137_d5be/output/R03.privframe.mp4` | ![R03 1회차](../../../../data/experiments/output-verify/rehearsal/frames/R03-1.jpg) 프레임 443 |
| R03 | 2 | `data/cases/eval_1210153348_cb77/output/R03.privframe.mp4` | ![R03 2회차](../../../../data/experiments/output-verify/rehearsal/frames/R03-2.jpg) 프레임 443 |
| R04 | 1 | `data/cases/eval_1210153547_8254/output/R04.privframe.mp4` | ![R04 1회차](../../../../data/experiments/output-verify/rehearsal/frames/R04-1.jpg) 프레임 435 |
| R04 | 2 | `data/cases/eval_1210153700_aeff/output/R04.privframe.mp4` | ![R04 2회차](../../../../data/experiments/output-verify/rehearsal/frames/R04-2.jpg) 프레임 435 |

## 참고 (판정 아님)

- V3 인물 필드 채움 (32명): `depiction` 32 · `age_band` 32 · `position_ko` 32 · `appearance` 32 · `role_cues` 31 · `observed_actions` 32 · `privacy_contexts` 5 · `linked_cues` 30 · `uncertainties` 31
- V3 장면 필드 채움 (8개): `label_ko` 8 · `place_type` 8 · `setting` 8 · `scene_description` 8 · `contextual_cues` 8 · `recording_context` 8 · `person_descriptions` 6 · `uncertainties` 8
- 분석가 첫 호출 입력 토큰: R01 1회차 16,075 · R01 2회차 15,624 · R02 1회차 23,292 · R02 2회차 22,907 · R03 1회차 18,986 · R03 2회차 18,489 · R04 1회차 13,171 · R04 2회차 13,043
- 2회로는 V3의 효과를 판정할 수 없다. v6(m2a)과 v9는 VLM · 임베딩 · 검증기가 모두 달라 이 비교는 거부 기준으로만 쓴다.
- VLM 서술 내용의 정확성은 판정하지 않았다.
