# 설계 38 기록 — 분석가 프롬프트 후보 1~5 비교

- 계획: `../38-analyst-prompt-candidates-plan.md`
- 결과: `../38-analyst-prompt-candidates-results.md`
- 측정: 2026-12-09. 6조건(m3-m2a · m3-p1 … m3-p5) × 항목 12 × 2회 = 144회. 프로필 `service-yolo-plate-fusion-v6`
- 총비용: $49.28 / 상한 $100 (`measurement/logs/cost.md`)

## 폴더

| 위치 | 내용 |
|---|---|
| `setup/` | 측정 전에 고정한 것. 후보 원문과 차이(`candidates-source.md`), 기준 실행(`bases.json`), 관찰 해시(`observations.json`), 코퍼스 지문(`corpus.md`), 쟁점 태그 해시(`issue-tags.sha256`), 코드 상태(`code/`: HEAD, 미커밋 patch, 새 파일 원본 묶음), diag-v1 조정과 V4 검증(`diag-judge-tuning.md`, `v4/`), 응답기 V1 재생(`v1-responder-replay.json`), 지표 목록과 구현(`metric-inventory.md`, `metrics-e.md`, `metrics-w.md`), 기존 스크립트를 고친 점(`script-changes.md`) |
| `measurement/` | 측정 중과 직후의 기록. 실행 색인(`index.md`, `runs.jsonl`), 실행별 내보내기(`export/raw/<조건>/<항목>-<회차>.json`), 근거 본문(`evidence-texts.jsonl`), 원인 색인(`causes/`), 기록 점검표(`checklist.*.json`), 참조 질의 검색 기록(`reference-trace.jsonl`), 판정 검증(`validation/`), 사고 기록(`incidents/`), 로그와 비용 장부(`logs/`) |
| `analysis/` | 지표표(`metrics.md`, `metrics.json`, `run-metrics.jsonl`), 항목별 표(`per-item.md`), 실패 사례(`failure-cases.md`), 물려받은 스크립트 출력과 판정 요약의 사본(`inherited/`) |

## 원본과 스냅숏

- **원본:** `data/cases/<케이스>/` (실행마다), `data/evalruns/privframe-rag-v1/runs/m3-*.jsonl` (본 측정), `m3s-*.jsonl` · `m3s6-*.jsonl` (스모크), `data/evalruns/privframe-rag-v1/analysis/*m3*` (판정 · 스크립트 출력). `data/`는 git에 없다.
- **스냅숏:** `data/snapshots/m3-prompt-candidates-2026-12-09.tgz`
  - 실행 케이스 309개: 본 측정 · 스모크 · 버린 실행 · 사고 기록에 남은 실행. 동영상(`*.mp4`)은 뺐다. 원본 영상은 평가셋에 있고, 렌더 결과는 다시 만들 수 있다.
  - 기준 실행 4개는 동영상까지 통째로 넣었다(계획 §2.2).
  - 실행 기록 `runs/m3*.jsonl`, 분석 폴더의 m3 파일 전부, diag-v1 조정 파일(`diag-judge.tune*`).
  - `.env`와 로컬 설정은 넣지 않았다.
  - 파일 목록과 해시: `measurement/logs/snapshot.md`.

## 재현

모든 명령은 저장소 루트에서 실행한다. 유료 단계에는 표시를 했다.

```zsh
R=experiments/privframe-rag-v1/analyst-m3/38-records
S=experiments/privframe-rag-v1/analyst-m3/scripts

# 1. 기준 실행 (유료: VLM, 약 $0.05). 영상마다 영상 정보 추출까지만 하고 분석 앞에서 멈춘다
uv run --no-sync --group models privframe-eval fork-base privframe-rag-v1/R01 privframe-rag-v1/R02 privframe-rag-v1/R03 privframe-rag-v1/R04 \
  --profile service-yolo-plate-fusion-v5 --out $R/setup/bases.json --yes

# 2. 본 측정 (유료: 분석가 · 응답기, 약 $23). 같은 명령을 다시 실행하면 끝난 실행은 건너뛴다
uv run --no-sync --group models privframe-eval fork-run \
  privframe-rag-v1/R01 privframe-rag-v1/R02 privframe-rag-v1/R03 privframe-rag-v1/R04 \
  privframe-rag-v1/R01@V1 privframe-rag-v1/R01@H1 privframe-rag-v1/R02@V1 privframe-rag-v1/R02@H1 \
  privframe-rag-v1/R03@V1 privframe-rag-v1/R03@V2 privframe-rag-v1/R03@H1 privframe-rag-v1/R04@V1 \
  --bases $R/setup/bases.json --profile service-yolo-plate-fusion-v6 \
  --arm m3-m2a=m2a --arm m3-p1=m2a-p1 --arm m3-p2=m2a-p2 --arm m3-p3=m2a-p3 --arm m3-p4=m2a-p4 --arm m3-p5=m2a-p5 \
  --turns 2 --parallel 3 --max-usd 71 --spent-before 9.10 --log $R/measurement/logs/main-v6.log --yes

# 3. 기록 보완과 점검 (무료): 메시지 내역 · 내보내기 · 점검표
uv run --no-sync python $S/m3_records.py m3-m2a m3-p1 m3-p2 m3-p3 m3-p4 m3-p5

# 4. 판정 (유료: GPT-5.4, 약 $13.4). 쟁점(기본 · 변형) · 사실을 함께, 그다음 diag-v1
zsh $S/judges.sh

# 5. 판정 검증 (V2 · V3는 유료 약 $0.5, 나머지 무료)
python3 $S/v2_sample.py            # 표본 고정 (seed 38)
python3 $S/v2_wobble.py; python3 $S/v3_wobble.py
python3 $S/v2_sheets.py agree; python3 $S/e3_agree.py

# 6. 물려받은 지표 (무료). inherited.sh의 마지막 단계(retrieval_attribution)는 MPS에서 멈춰 따로 다시 돌렸다(아래 주의)
zsh $S/inherited.sh
PRIVFRAME_TORCH_DEVICE=mps uv run --no-sync --group models python experiments/privframe-rag-v1/scripts/retrieval_attribution.py \
  m3-m2a m3-p1 m3-p2 m3-p3 m3-p4 m3-p5

# 7. 새 지표 · 색인 · 표 (무료). 순서대로: 참조 질의 기록 → 지표 → 원인 → 지표(원인 반영) → 실행 색인 → 표
uv run --no-sync --group models python $S/reference_trace.py
uv run --no-sync --group models python $S/m3_metrics.py
uv run --no-sync --group models python $S/m3_causes.py
uv run --no-sync --group models python $S/m3_metrics.py
uv run --no-sync python $S/m3_index.py
python3 $S/m3_tables.py

# 8. 재채점 바이트 검사 (무료)
uv run --no-sync privframe-eval rescore privframe-rag-v1 --label m3-m2a --label m3-p1 --label m3-p2 --label m3-p3 --label m3-p4 --label m3-p5 --check
```

- 1의 프로필이 v5인 이유: 기준 실행은 경로 변경 전에 만들었다. v5와 v6은 분석가 호출 경로만 다르고 영상 정보 추출은 같다(`measurement/incidents/2026-12-09-route-change/`).
- 2의 `--spent-before`와 `--max-usd`는 그때까지 쓴 돈에 맞춘 값이다. 처음부터 다시 잴 때는 새로 계산한다.
- `m3_metrics.py`를 두 번 돌리는 이유: 안전 경고(분석가 원인 노출)를 판정할 때 원인 색인을 읽는다. 원인 색인은 지표 파일을 읽는다.
- **retrieval_attribution 주의 (2026-12-09):**
  - MPS에서 두 번 멈췄다. 두 번 모두 GPU 결과를 CPU로 가져오는 `MTLCommandBuffer waitUntilCompleted`에서 CPU 0 %였다. 원인은 확인하지 못했다.
  - CPU로 돌린 실행은 1시간이 넘어도 끝나지 않아 멈췄다.
  - 작은 MPS 시험(실제 색인 검색 40번)이 통과한 뒤 MPS로 다시 돌려 40분에 끝났다. 재생 결과는 기록과 143/144 같았다.
  - 멈추면 프로세스 상태(U, CPU 시간이 늘지 않음)로 알아본다. `measurement/logs/inherited.log`에 경과가 있다.
  - 이 스크립트의 기본 출력 `retrieval-attribution.json`(설계 30 기록)은 덮어쓰지 않는다. 라벨을 주면 라벨 이름이 붙은 파일에 쓰도록 고쳤다(`setup/script-changes.md`). 백업 `retrieval-attribution.default-2026-11-28.bak.json`(sha256 4ae1c995…)도 있다.

## 한계

- 영상 4편, 조건당 24회, held-out 없음. 큰 차이만 읽는다.
- W는 회차 차이에서 구한 경험적 폭이다. 통계 검정이 아니다.
- facts-v4와 diag-v1의 E3 · E2-3 · E4-2는 검증을 통과하지 못했거나 음성만 검증됐다. 그 지표에 기댄 판단은 참고다.
- 포스터 얼굴 재식별 실패 6건의 원인은 가설이다. 프레임을 직접 보지 않았다.
- 검색 귀속(`retrieval_attribution.py`)은 검색을 다시 돌려서 가른다. 재생 결과가 기록과 다른 실행이 1회 있었다(P1 R02@V1, ① 묶음 2개). ② 분류에는 영향이 없다(결과 문서 §4.1).
