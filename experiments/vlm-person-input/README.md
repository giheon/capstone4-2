# 인물 VLM 입력 실험 (B → A)

인물 설명 VLM에 무엇을 어떤 화질로 보낼지 정하는 실험. 설계는 [design.md](design.md) (2026-12-08 승인본 §4).

**상태 (2026-12-08):**

- 0단계 완료([stage0/README.md](stage0/README.md)). 판정 방법 v2 재검증([stage0/judge-v2.md](stage0/judge-v2.md)).
- **실험 B 완료**([stage1/README.md](stage1/README.md)). 미리 정한 규칙으로는 B0 유지다. B3가 R02 포스터 오지정을 없앴지만 규칙 4 · 5.3에 걸렸다.
- **검수 2:** B3를 잠정 후보로 올렸다(규칙 결과가 아닌 예외). S02 · S05 확인 전에 실험 A를 B3 위에서 돌린다.
- **실험 A 완료**([stage2/README.md](stage2/README.md)). 규칙은 실행 전에 고정했다. 통과한 요인이 없어 최종 후보는 B3 그대로다(해상도 요인은 이번 실험에서 채택 기준을 충족하지 못함).
- **검수 3:** 선택 (1). 실험 A를 닫고 B3로 S02 · S05 확인 단계를 진행했다([stage3/README.md](stage3/README.md), 규칙은 실행 전에 고정).
- **확인 단계: 미끼 기준 미달로 채점을 멈췄다. 결론 없음.** 원인은 내 미끼 구성의 잘못이다(S05 미끼 2개가 판정 지시문의 정의상 답할 수 없음). 원자료로는 B3가 블랙박스 영상에서 맥락 단서를 크게 잃었다(80 % → 33 %). 결론을 낼 방법과 B3 채택 여부는 사용자가 정한다(stage3 §10).
- JSON 응답 복구안(울타리 + 같은 답 반복)을 저장된 시도 1,263건에 재생했다. 받아들인 응답은 바뀐 것이 없고, 66건을 새로 받아들인다(stage3 §8).
- **4단계 (사용자 결정, 2026-12-08): B3를 서비스 기본값으로 채택했다**(`service-yolo-plate-fusion-v4`, [ADR-0025](../../docs/adr/0025-person-in-boxed-crops-by-user-decision-and-narrow-json-repair.md)). 실험의 채택 규칙은 통과하지 못했고, 위 기록과 판정은 그대로 둔다. 확인 단계는 결론 없음 그대로다. JSON 복구안도 서비스에 넣었다. 서비스 요청이 측정한 B3와 바이트 단위로 같은 것(33건), 복구가 받아들이던 응답을 바꾸지 않는 것(962건)을 확인했다. R0n 통합 확인(24회)은 [stage4/README.md](stage4/README.md). 규칙을 넘은 실행이 둘(R02 B3 출력 검증 실패, R03 B3 비용 상한 멈춤) 있었다. 작동한 장치(출력 검사의 포스터 오인, 비용 이중 계산 버그)가 이번 변경 전부터 있던 것이라 기본값을 그대로 두었다. B3가 그 빈도에 영향을 줬는지는 가르지 못했다. 가림 · 남김 판단이 모두 맞은 실행은 B0 · B3 모두 7/12다. 유지 여부는 사용자가 정한다. 후속으로 비용 이중 계산과 서비스 경로의 분석가 출력 한도(6,000 → 측정 경로와 같은 16,000)를 고치고 v4로 다시 확인했다(stage4 §8). 12회 모두 완료됐고 미리 정한 규칙 F1~F4 안이다.
- 0~3단계 동안 서비스 기본값은 바꾸지 않았다. 4단계에서 사용자 결정으로 바꿨다.

영상별 실호출 기록(보낸 이미지 · 지시문 · 원응답 · 판정 · 분석가 첫 메시지): [data/experiments/vlm-person-input/README.md](../../data/experiments/vlm-person-input/README.md)

## 폴더

| 위치 | 내용 |
|---|---|
| `scripts/common.py` | 저장된 케이스를 서비스와 같은 방식으로 읽기, 조건(B0 · B1 · B3)별 이미지와 지시문, 실험 A의 요인(확대 · 상한 1536 · 품질 95) 이미지 |
| `scripts/inputs.py` | B0 이미지 · 지시문이 서비스 저장분과 바이트 단위로 같은지 확인, 조건별 미리보기 |
| `scripts/base.py` | 기준 관찰 만들기 (프로필 v3, 분석가 앞에서 멈춤). S02 · S05는 `--confirmation`일 때만, 따로 `stage3/bases.json`에 |
| `scripts/probe.py` | 무료 측정: 네 모듈의 입력, 축소본 · 원본 768 경로 차이, 첫 메시지 길이 |
| `scripts/run.py` | 업체를 고정한 인물 VLM 호출, 업체별 확인, 지출 장부 |
| `scripts/truth.py` | 대상 인물 표, 정답 보기 이미지, 단서 초안. `--confirmation`이면 S02 · S05를 `stage3/` 아래에 |
| `scripts/judge.py` | 눈가림 판정 (미끼 포함), 판정 모델 검증 |
| `scripts/score.py` | 지표 (전체 · R0n · S0n) |
| `scripts/stage1.py` | 실험 B: 252회 호출(업체 고정, 이어 하기), 판정 항목, 판정, 세 번째 판정 |
| `scripts/score_b.py` | 실험 B 채점: [stage1/README.md](stage1/README.md) §3의 규칙 그대로 |
| `scripts/stage2.py` | 실험 A: 요인별 이미지 만들기 · A0 재현 확인(무료), 호출(업체 고정, 입력이 A0와 같은 묶음은 건너뜀), 판정 항목, 판정 |
| `scripts/score_a.py` | 실험 A 채점: [stage2/README.md](stage2/README.md) §3의 질문 1 · 2 그대로, 참고 수치 |
| `scripts/stage3.py` | 확인 단계: B0 재현 확인(무료), 호출(B0 · B3 × 3회, 업체 고정), 판정 항목(같은 영상 미끼 포함), 판정 |
| `scripts/score_c.py` | 확인 단계 채점: [stage3/README.md](stage3/README.md) §3의 C1~C6과 결론 세 가지, 사례 목록 |
| `scripts/recover.py` | JSON 응답 복구안(울타리 · 같은 객체 반복만)의 자체 시험과, 저장된 모든 인물 시도의 재생 (무료, 서비스 코드는 바꾸지 않음) |
| `scripts/stage4.py` | 4단계: 새 기본값이 측정한 B3 요청을 그대로 만드는지(무료), 서비스 복구 코드의 재생(무료, 인물 · 장면), R0n 통합 실행(유료, `privframe-eval run`)과 미리 정한 규칙의 채점 |
| `scripts/report.py` | 영상별 실호출 기록(보낸 이미지 · 지시문 · 원응답 · 판정 · 분석가 첫 메시지)을 md로 만든다 (무료) |
| `scripts/providers.py` | 저장된 인물 VLM 시도를 업체별로 센다: 잘림, 깨진 JSON, 필드 불일치 (무료, [stage1/README.md](stage1/README.md) §12) |
| `data/experiments/vlm-person-input/` | 데이터 (Git에 올리지 않음): `bases.json`, `spend.jsonl`, `stage0/…`, `stage1/…`. **[실호출 기록 README](../../data/experiments/vlm-person-input/README.md)** — 영상별 문서는 `videos/<영상>/README.md` |

## 재현

```bash
P=experiments/vlm-person-input/scripts
uv run --no-sync python $P/inputs.py check exp_1207182822_665d eval_1207175133_7ede eval_1207180226_8d8b
uv run --no-sync python $P/base.py R01 R03 S01 S04            # 유료 (약 $0.11)
uv run --no-sync python $P/probe.py paths <기준 케이스들>
uv run --no-sync python $P/probe.py modules <케이스들> --inspect <분석가 실행들>
uv run --no-sync python $P/probe.py first-message <케이스들>
uv run --no-sync python $P/run.py providers exp_1207182822_665d person-1 person-9 --tags coreweave/fp8 ...   # 유료
uv run --no-sync python $P/truth.py population && uv run --no-sync python $P/truth.py views
uv run --no-sync python $P/truth.py draft                      # 유료 (단서 초안)
uv run --no-sync python $P/judge.py items
uv run --no-sync python $P/judge.py run gpt-5.4-mini && uv run --no-sync python $P/judge.py run claude-haiku-5-5   # 유료
uv run --no-sync python $P/judge.py third && uv run --no-sync python $P/judge.py validate
uv run --no-sync python $P/score.py
# 판정 방법 v2 재검증 (stage0/judge-v2.md)
uv run --no-sync python $P/judge.py items --v2
uv run --no-sync python $P/judge.py run claude-sonnet-5-5 --v2 --cap 3.60   # 유료. gpt-5.4, claude-haiku-5-5도 같다
uv run --no-sync python $P/judge.py validate2 claude-sonnet-5-5 claude-haiku-5-5 gpt-5.4
# 실험 B (stage1/README.md)
uv run --no-sync python $P/stage1.py calls                 # 유료 (252회, 이어 하기 가능)
uv run --no-sync python $P/stage1.py items
uv run --no-sync python $P/stage1.py judge claude-sonnet-5-5 && uv run --no-sync python $P/stage1.py judge gpt-5.4   # 유료
uv run --no-sync python $P/stage1.py third                 # 유료 (Opus 5.5, 대상 판정이 갈린 것만)
uv run --no-sync python $P/score_b.py
uv run --no-sync python $P/report.py                       # 무료: 영상별 기록 md
uv run --no-sync python $P/providers.py                    # 무료: 업체별 잘림 · 형식 오류
# 실험 A (stage2/README.md)
uv run --no-sync python $P/stage2.py inputs                # 무료: 요인별 이미지, A0 = B3 확인
uv run --no-sync python $P/stage2.py calls                 # 유료 (210회, 이어 하기 가능)
uv run --no-sync python $P/stage2.py items
uv run --no-sync python $P/stage2.py judge claude-sonnet-5-5 && uv run --no-sync python $P/stage2.py judge gpt-5.4   # 유료
uv run --no-sync python $P/stage2.py third                 # 유료
uv run --no-sync python $P/score_a.py && uv run --no-sync python $P/report.py
# 확인 단계 (stage3/README.md)
uv run --no-sync python $P/base.py --confirmation S02 S05  # 유료 (기준 관찰)
uv run --no-sync python $P/truth.py population --confirmation && uv run --no-sync python $P/truth.py views --confirmation
uv run --no-sync python $P/truth.py draft --confirmation --cap 21.5   # 유료 (단서 초안)
uv run --no-sync python $P/stage3.py check                 # 무료: B0 재현, 지시문 해시
uv run --no-sync python $P/stage3.py calls                 # 유료
uv run --no-sync python $P/stage3.py items
uv run --no-sync python $P/stage3.py judge claude-sonnet-5-5 && uv run --no-sync python $P/stage3.py judge gpt-5.4   # 유료
uv run --no-sync python $P/stage3.py third                 # 유료
uv run --no-sync python $P/score_c.py
uv run --no-sync python $P/recover.py replay               # 무료: 응답 복구안 재생

# 4단계 (stage4/README.md)
uv run --no-sync python $P/stage4.py images                # 무료: 새 기본값의 요청 = 측정한 B3
uv run --no-sync python $P/stage4.py replay                # 무료: 서비스 복구 코드 재생
uv run --no-sync python $P/stage4.py run --yes             # 유료: R01~R04 × B0 · B3 × 3회
uv run --no-sync python $P/stage4.py score                 # 무료: 통합 확인 규칙
```

정답(`stage0/truth/truth.json`, `truth-v2.json`), 내 대조(`stage0/judge/manual.json`, `judge-v2/manual.json`), 내 묘사 · 단서 정답(`judge-v2/manual-claims.json`), v2 미끼(`judge-v2/decoys.json`), B 미끼(`stage1/decoys.json`), 확인 단계의 정답 · 내 대조 · 같은 영상 미끼(`stage3/truth/truth.json`, `stage3/manual.json`, `stage3/decoys.json`)는 손으로 쓴 파일이라 스크립트가 만들지 않는다.
