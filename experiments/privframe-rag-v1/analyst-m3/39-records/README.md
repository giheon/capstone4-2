# 설계 39 기록 — 분석가 프롬프트 후보 P6a · P6b · P6c 비교

- 계획: `../39-analyst-prompt-p6-plan.md` (v3, 2026-12-09 승인)
- 결과: `../39-analyst-prompt-p6-results.md`
- 측정: 2026-12-09. 새 3조건(m3-p6a · m3-p6b · m3-p6c) × 항목 12 × 2회 = 72회. 프로필 `service-yolo-plate-fusion-v6`
  - M2a · P1은 설계 38의 기록 48회를 다시 쓴다. 다시 재지 않았다.
  - 새 진단 지표는 다섯 조건 120회에 같게 적용했다.
- 총비용: $61.29 / 상한 $70 (`measurement/logs/cost.md`)

## 폴더

| 위치 | 내용 |
|---|---|
| `setup/` | 측정 전에 고정한 것 |
| | 후보 원문과 차이: `candidates-source.md` |
| | 핵심 청크표: `key-chunks.yaml`, 해시 `key-chunks.sha256`, GPT 초안 `key-chunks.draft.json` |
| | 비교 가능성 C1~C7: `comparability.md`, `.json` |
| | 38 지표 재계산 대조: `check38.json` |
| | 코드 상태: `code/` (HEAD, 미커밋 patch, 새 파일 목록) |
| | 새 지표 구현 명세: `metrics-fgh.md` |
| | 지표별 W: `metrics-w.md` |
| `measurement/` | 측정 중과 직후의 기록 |
| | 실행 색인: `index.md`, `runs.jsonl` |
| | 기록 점검표: `checklist.*.json` |
| | 원인 · 묶음 · 창 색인: `causes/` |
| | 판정 검증: `validation/` (시트, 라벨, 키, 일치표, 재판정 흔들림) |
| | diag-v2 입력 덤프 (조정 때 본 것): `diag-v2-dump/` |
| | 로그, 비용 장부, 스냅숏 기록: `logs/` |
| `analysis/` | 지표표: `metrics.md`, `metrics.json`, `run-metrics.jsonl` |
| | 규칙 지표 줄 (아홉 조건): `rules/<조건>.jsonl` |
| | 항목별 표: `per-item.md` |
| | 실패 사례: `failure-cases.md` |
| | ①②③ 세부 분석: `rag-vs-analyst.md` |
| `runs/` | 실행별 내보내기 126개 (판정한 다섯 조건 120회와 스모크 6회) |
| | `<조건>/<항목>-t<회차>/transcript.md`: 호출마다 앵커(`#call-NN`)가 있다. 도구 인자 전문, 검색 · 열람 반환 전문, 질문 · 답, 모든 제출(반려 포함)을 담는다 |
| | 같은 폴더에 `evidence.json`(근거 ID마다 반환한 호출, 처음 입력에 들어간 모델 호출, 핵심 청크 여부)과 `timeline.json`, `questions.json`, `submissions.json`, `rules.json`, `judges.json`, `retrieval-trace.jsonl`이 있다 |
| | 크기와 해시: `runs/index.json` |

## 원본과 스냅숏

- **원본:** 다음은 git에 없다.
  - 실행마다: `data/cases/<케이스>/`
  - 본 측정: `data/evalruns/privframe-rag-v1/runs/m3-p6*.jsonl`
  - 스모크: `m3s-p6*.jsonl`
  - 판정 요약과 스크립트 출력: `data/evalruns/privframe-rag-v1/analysis/*m3-p6*`
- **판정 원문:** 케이스 폴더마다 있다.
  - diag-v2: `diag-v2.json`, `.raw.jsonl`
  - diag-v2 재판정: `diag-v2-rejudge.json`
  - 재판정: `issue-judge.r39.json`, `fact-judge.r39.json`
  - diag-v2 조정: `diag-v2-tune*.json`
- **스냅숏:** `data/snapshots/m3-p6-2026-12-10.tgz`. 넣은 것과 해시는 `measurement/logs/snapshot.md`에 있다.

## 재현

모든 명령은 저장소 루트에서 실행한다. 유료 단계에는 표시를 했다.

```zsh
R=experiments/privframe-rag-v1/analyst-m3
S=$R/scripts
I=privframe-rag-v1

# 0. 비교 가능성 C1~C7 (무료). C5 검색 재생은 MPS로 돌렸다(38 README의 MPS 주의)
PRIVFRAME_TORCH_DEVICE=mps uv run --no-sync --group models python $S/p6_comparability.py
uv run --no-sync --group models python $S/p6_check38.py          # 38 지표를 지금 코드로 다시 계산해 38 기록과 대조

# 1. 핵심 청크표 (유료: GPT-5.4 약 $2.8). 초안 → 내가 원문과 대조해 확정 → 해시 고정
uv run --no-sync python $S/p6_key_chunks.py draft --yes
uv run --no-sync python $S/p6_key_chunks.py finalize

# 2. 규칙 지표와 기록 내보내기를 38 아홉 조건에 먼저 (무료)
uv run --no-sync python $S/p6_rules.py m3-m2a m3-p1 m3-p2 m3-p3 m3-p4 m3-p5
uv run --no-sync python $S/p6_export.py m3-m2a m3-p1

# 3. diag-v2 조정 (유료, 38 P2~P5 기록만) — 경과는 setup/metrics-fgh.md §5

# 4. 스모크 (유료: 분석가 약 $1.2)
uv run --no-sync --group models privframe-eval fork-run $I/R03 $I/R02@H1 \
  --bases $R/38-records/setup/bases.json --profile service-yolo-plate-fusion-v6 \
  --arm m3s-p6a=m2a-p6a --arm m3s-p6b=m2a-p6b --arm m3s-p6c=m2a-p6c \
  --turns 1 --parallel 3 --max-usd 70 --spent-before 2.80 --log $R/39-records/measurement/logs/smoke.log --yes

# 5. diag-v2를 38 M2a · P1 48회에 (유료: GPT-5.4 약 $10.3)
uv run --no-sync python $S/p6_diag.py m3-m2a m3-p1 --yes

# 6. 본 측정 72회 (유료: 분석가 · 응답기 약 $12.5). 같은 명령을 다시 실행하면 끝난 실행은 건너뛴다
uv run --no-sync --group models privframe-eval fork-run \
  $I/R01 $I/R02 $I/R03 $I/R04 $I/R01@V1 $I/R01@H1 $I/R02@V1 $I/R02@H1 $I/R03@V1 $I/R03@V2 $I/R03@H1 $I/R04@V1 \
  --bases $R/38-records/setup/bases.json --profile service-yolo-plate-fusion-v6 \
  --arm m3-p6a=m2a-p6a --arm m3-p6b=m2a-p6b --arm m3-p6c=m2a-p6c \
  --turns 2 --parallel 3 --max-usd 70 --spent-before 9.0 --log $R/39-records/measurement/logs/main.log --yes

# 7. 판정 (유료: GPT-5.4 약 $24.6). 메시지 기록 → 쟁점 · 사실 → 다시 채점 → 규칙 지표 · 내보내기 · 점검 → diag-v1 → diag-v2
zsh $S/judges39.sh

# 8. 물려받은 스크립트 (무료). 판정과 다시 채점이 끝난 뒤
zsh $S/after39.sh

# 9. 재판정 (유료: issues $0.23 · facts $0.30 · diag-v2 $6.6). 표본은 seed 39로 고정했다
python3 $S/p6_rejudge.py sample
L=$PWD/$R/39-records/measurement/logs
CI=$(uv run --no-sync python $S/p6_rejudge.py cases issues | tail -1)
CF=$(uv run --no-sync python $S/p6_rejudge.py cases facts | tail -1)
CD=$(uv run --no-sync python $S/p6_rejudge.py cases diag | tail -1)
(cd backend && eval "uv run --no-sync --group models python -m privframe.harness.issuejudge judge --label m3-p6a --label m3-p6b --label m3-p6c --file issue-judge.r39.json $CI --yes")
(cd backend && eval "uv run --no-sync --group models python -m privframe.harness.factjudge judge --label m3-p6a --label m3-p6b --label m3-p6c --file fact-judge.r39.json --tag r39 $CF --yes")
eval "uv run --no-sync python $S/p6_diag.py m3-m2a m3-p1 m3-p6a m3-p6b m3-p6c $CD --file diag-v2-rejudge.json --workers 4 --yes"
uv run --no-sync python $S/p6_rejudge.py wobble

# 10. diag-v2 검증 (무료). 시트 → Claude 블라인드 라벨(하위 에이전트, labels/) → 비교
uv run --no-sync python $S/p6_validity.py sheets --stage a --share 0.4 m3-m2a m3-p1
uv run --no-sync python $S/p6_validity.py sheets --stage b --share 0.6 m3-p6a m3-p6b m3-p6c
uv run --no-sync python $S/p6_validity.py agree

# 11. 지표 · 원인 · 색인 (무료). 지표 줄 → 원인 색인(지표 줄을 읽음) → 지표 전체 → 실행 색인
uv run --no-sync --group models python $S/p6_metrics.py --rows-only
uv run --no-sync --group models python $S/p6_causes.py
uv run --no-sync --group models python $S/p6_metrics.py
uv run --no-sync python $S/p6_index.py
python3 $S/p6_tables.py                                         # 항목별 표와 실패 목록 (failure-cases.md의 생성 칸만)

# 12. 재채점 바이트 검사 (무료)
uv run --no-sync privframe-eval rescore privframe-rag-v1 --all --check

# 13. 스냅숏
zsh $S/snapshot39.sh
```

- **6의 `--spent-before`:** 그때까지 쓴 돈에 동시에 돌던 diag-v2 몫을 더한 값이다. 처음부터 다시 잴 때는 새로 계산한다.
- **6은 두 번 시작했다.** 첫 시도는 세션이 끊기며 3회가 렌더 단계에서 멈췄다. 그 3회는 기록에 들어가지 않았고, 비용 장부 5번에 있다. 두 번째는 세션과 떨어진 프로세스(`nohup … & disown`)로 돌렸다.
- **7의 다시 채점 단계는 나중에 더했다.**
  - 첫 실행에는 이 단계가 없어 `score.json`과 기록의 지표 값에 쟁점 판정이 들어가지 않았다.
  - 2026-12-10에 따로 돌렸다(`logs/rescore-new.out`). 8을 다시 돌렸고, 처음 출력은 `logs/pre-rescore/`에 남겼다.
  - 자세한 것은 `setup/metrics-fgh.md` §0에 있다.
- **10의 라벨:** 조건과 판정을 가린 시트를 하위 에이전트들이 붙였다. 사람 검증이 아니다(`measurement/validation/README.md`).
- **retrieval_attribution은 돌리지 않았다.** 그 재생은 이번에 C5 검사로 M2a · P1에만 썼다. E-R은 `m3_metrics`가 기록된 후보 풀로 계산한다.

## 한계

- 영상 4편, 조건당 24회, held-out 없음. 큰 차이만 읽는다.
- W는 회차 차이에서 구한 경험적 폭이다. 통계 검정이 아니다.
- M2a · P1은 38 때(2026-12-09 03~06시 UTC), 새 조건은 14~16시 UTC에 쟀다. 제공자 쪽 모델 변화는 확인할 수 없다.
- diag-v2 검증은 Claude 블라인드 라벨이다. 분석가(Sonnet 5.5)와 같은 회사 모델이다.
- 핵심 청크표는 38 결과를 본 상태에서 만들었다. 정답 · 코퍼스 원문만 썼고, 항목마다 원문 인용을 남겼다.
