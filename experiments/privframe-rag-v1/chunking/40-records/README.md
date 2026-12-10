# 설계 40 기록 — 청킹 전략 실험 (실험은 한 번, 채점은 여러 번)

- **승인본:** [`../40-chunking-plan.md`](../40-chunking-plan.md) (v6)
- **결과 문서:** [`../40-chunking-results.md`](../40-chunking-results.md)
- **실행 환경:** Windows 11 · RTX 3060 12 GB · Python 3.12 · KURE-v3 임베딩 · KURE-Reranker-nano
- **비용:** Anthropic만 썼고, 누계는 [`logs/cost.md`](logs/cost.md)에 있다. GPT · OpenAI는 쓰지 않았다.

## 폴더

| 폴더 | 내용 |
|---|---|
| `setup/` | 환경, 색인 통계(`indexes.json`), 결정성 · 회귀 관문(`determinism.md`, `regression-*.json`), 저장소 압축(`store-compaction.json`) |
| `setup/` (계속) | 구간표 v1과 관련 묶음 표(해시 고정 `key-spans.v1.sha256`), 조각 위치표(`chunk-positions/`), 호출 목록(`calls-*.jsonl`), 구현 해석(`metric-implementation.md`), 승인본 정정(`plan-corrections.md`), 정답 수정 메모(`goldset-memo.md`) |
| `replay/<세트>/<청커>-<설정>/` | 재생 전달 원장 `ledger.jsonl.gz`, 호출 요약 `calls.jsonl.gz`, 서비스 trace `trace.jsonl.gz`, `meta.json`(커밋, 설정, 색인 지문, 입력 해시) |
| `runs/m40b-<청커>/` | 실제 실행 원본(실행마다 메시지 · 첫 입력 · trace · 제출 · 응답기 · 점수 · 사건 기록 · 읽기용 전사본)과 실제 실행 원장 `ledger.jsonl.gz` |
| `verdicts/<세트>/` | 판정표(한 줄 = 실행 × 묶음 × 대체안 × 구간). 원장과 구간표에서 다시 만든다 |
| `analysis/` | 공통 설정(3단계), 오프라인 비교(4단계, `offline/step4.md`), 실제 실행(5단계, `live/step5.md`), 공식 전달률(`official-w20-s25.json`), 지연(`latency-w20-s25.json`) |
| `cross/` | 교차 재생(6단계, `step6.md`): 재생 도구 검증(`verify.json`)과 4×4 행렬(`step6-w20-s25.json`) |
| `logs/` | 비용, 실제 실행 로그, 스모크 기록 |
| 후속 과제 | `followup-chroma-determinism.md`, `followup-scorer-paragraph.md` (이번 범위 밖) |

## 다시 만들기 (저장소 루트에서)

```
# 색인(2단계) · 위치표
PYTHONUTF8=1 HF_HUB_OFFLINE=1 uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/build_indexes.py [청커 …]
uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/positions.py

# 회귀 관문
PYTHONUTF8=1 HF_HUB_OFFLINE=1 uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/replay.py --regress [--sample 40]

# 재생(무료, GPU): 세트마다 structured-w20-s25를 먼저 돌린다(B를 정한다)
PYTHONUTF8=1 HF_HUB_OFFLINE=1 uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/replay_ledger.py \
  --set <selection|record-eval|fixed|new> --chunker <structured|article-prefix|fixed-600|fixed-1200> --setting w20-s25 --no-memo

# 새 세트(6단계)는 이번에 묶음으로 재생해 합쳤다(5단계 도중 끝난 실행부터, replay/new/*/meta.json의 assembled).
# 위 replay_ledger.py --set new 한 번과 같은 파일이 나온다(호출마다 독립 · --no-memo). 묶음 방식:
PYTHONUTF8=1 HF_HUB_OFFLINE=1 uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/replay_parts.py calls p1 --min 8   # 끝난 실행의 호출
PYTHONUTF8=1 HF_HUB_OFFLINE=1 uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/replay_parts.py replay p1 <청커>  # structured 먼저
uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/replay_parts.py done p1
uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/replay_parts.py rest rest      # export_calls.py new 뒤: 남은 호출
uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/replay_parts.py merge          # replay/new/<청커>-w20-s25

# 집계(무료, CPU)
uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/span_cover.py compare --set selection --view service --base structured-w20-s25 --new structured-w40-s25 --name 3a-w40-vs-w20   # 3단계
uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/offline.py --setting w20-s25 --name step4-w20-s25
uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/export_runs.py m40b-structured m40b-unit m40b-fixed-600 m40b-fixed-1200
uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/export_calls.py new
uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/cross.py verify
uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/cross.py matrix --name step6-w20-s25
uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/live.py --name step5
uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/official.py --name w20-s25
uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/latency.py --name w20-s25 --chunker <청커>
```

- 결과 파일은 덮어쓰지 않는다. 같은 이름이 있으면 멈추거나 시각을 붙인 새 이름으로 쓴다.

## 재채점 (무료: 원장 + 위치표 + 구간표만)

```
# 본 결과 재현 확인: 구간표 v1 · 기본 옵션이 본 결과와 판정표까지 완전히 같아야 한다
uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/rescore.py --check

# 사후 재채점 예 (analysis/rescore-<이름>/에 사전 등록 값과 나란히 쓴다)
uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/rescore.py --kinds statute --name statute-only --reason "법령 한정"
uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/rescore.py --min-ratio 0.8 --name partial-80 --reason "일부 회수 인정"
uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/rescore.py --merge <묶음 통합.yaml> --name merged --reason "…"
uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/rescore.py --spans experiments/privframe-rag-v1/chunking/40-records/setup/key-spans.v2.yaml --name v2 --reason "…"
```

- 사후 재채점은 "사후 재채점"으로 표시된다.
- 7단계 채택 판정은 사전 등록 값으로만 한다(§10.4).

## 테스트

```
uv run --no-sync python -m pytest -q experiments/privframe-rag-v1/chunking/scripts/
cd backend && uv run --no-sync --group models python -m pytest -q tests/rag tests/harness
```

- Windows에서는 `pytest.exe` 실행기가 멈춘다. `python -m pytest`로 돌린다.

## 한계

- 모든 세트가 같은 4개 시나리오(12항목)다. 일반화 검증이 아니다.
- 구간표는 설계 38 · 39 결과를 본 뒤 만들었다. 해시는 결과 전에 고정했다.
- 교차 재생은 출처 편향을 **완화**할 뿐 없애지 못한다. 질의는 모두 m2a 프롬프트 하나에서 나왔다.
- 실제 실행은 청커당 24회(12항목 × 2회)다. 차이는 설계 38의 W로 읽는다.
- 채점기의 인용문 단락 찾기는 structured로 고정돼 있다. fixed 청커의 `score.json` 인용문 오류는 부풀려져 있다(`logs/smoke.md` ③). 분석은 실행 자신의 색인으로 다시 검사한 값을 함께 낸다.
- 크기(실측): 실행 원본 · 원장 · 판정표의 크기는 결과 문서에 적는다.
