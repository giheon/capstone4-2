# 설계 40 인계 — Windows에서 이어 하기 (2026-12-10)

이 문서는 Windows의 Claude Code 세션이 설계 40(청킹 전략 실험)을 이어 받기 위한 것이다. 먼저 이 문서를 끝까지 읽고, 그다음 [40-chunking-plan.md](40-chunking-plan.md)(v6 승인본)를 **처음부터 끝까지** 읽는다.

## 지금 상태

- **계획:** v6 사용자 승인. 청커 4개(structured · article-prefix · fixed-600 · fixed-1200), 발표용 지표 4개 고정, 실제 M2a 96회, Anthropic 누적 상한 $25, OpenAI $0
- **Mac에서 끝낸 것:**
  - 기준 케이스 4개의 체크포인트 내보내기(`scripts/export_bases.py`)
  - 옮길 자료 묶음 `privframe-40-transfer.zip`(`scripts/make_transfer.py`)
  - 가져오기 도구(`scripts/import_bases.py`). Mac에서 경로가 다른 임시 폴더로 왕복 시험해 네 기준 모두 분기 등록을 통과했다(옛 경로 0, 없는 파일 0).
- **다음:** 계획서 §6의 1단계 중 Windows 부분 → 2단계 → … → 8단계
- **회귀 관문의 "변경 전 커밋":** 이 문서를 처음 넣은 커밋이다. 서비스 코드는 바꾸지 않았다. 해시는 `git log --format=%h -1 -- experiments/privframe-rag-v1/chunking/HANDOFF.md`로 확인한다.

## 지켜야 할 규칙 (Mac 쪽 기억에서 옮김)

Mac의 기억 파일은 이 컴퓨터에 없다. 아래를 이 세션의 기억에도 저장해 두면 다음 세션에서도 이어진다.

- **말:** 답은 항상 한국어로 한다. 한 화면 요약을 먼저 쓰고 쉬운 말로 쓴다. 사용자를 3인칭으로 가리킬 때 성별 대명사를 쓰지 않는다.
- **진행:** 묻지 말고 진행한다. 멈추고 묻는 것은 다음 경우뿐이다.
  - 지우기처럼 되돌리기 어려운 작업
  - 범위 변경
  - 계획서 §11의 멈춤 조건
  - 유료 실행 시작
- **질문과 작업 구분:** 질문을 받으면 아는 것으로 답하고 새로 돌리지 않는다. 작업을 받으면 바로 한다. "말고는 건들지마"는 엄격히 지킨다.
- **비용:**
  - 유료 실행 전에는 무엇을, 몇 회, 예상 비용을 알리고 시작한다.
  - 이번 설계는 **Anthropic만** 쓴다. 상한은 $25이고 스모크, 재시도, 버린 실행을 모두 누적한다.
  - GPT·OpenAI 호출은 금지다.
  - Claude는 Anthropic API로 직접 부른다. OpenRouter는 VLM 전용이고, 이번에는 기준 케이스를 다시 쓰므로 쓸 일이 없다.
- **키:** `.env`에만 둔다(묶음에 들어 있음). 내용을 출력하지 않는다. 있는지만 `grep -c '^ANTHROPIC_API_KEY=' .env`로 확인한다.
- **바꾸지 않는 것:**
  - 정답셋(`evalsets/`, 0.6.0)
  - 분석가 프롬프트(`prompts.py`, 해시를 `backend/tests/integration/test_core_prompts.py`가 고정)
  - 기본 프로필(`configs/pipeline/service.yaml` → v8)과 기존 프로필 해시
  - 기본값 전환은 사용자가 정한다.
- **기준을 지키는 법:**
  - 결과를 보고 기준이나 정답을 바꾸지 않는다. 시스템 출력은 정답을 바꿀 이유가 아니다.
  - 사후 재채점은 계획서 §10.4대로 표시해 따로 둔다.
  - 지표나 설계를 바꿀 때는 채팅에 보여 주고 승인을 받은 뒤 코드로 만든다. ChatGPT의 동의는 사용자의 승인이 아니다.
- **모델이 읽는 글:** 확정된 프롬프트의 용어를 그대로 쓴다.
- **기록:** 접근, 측정, 문제와 해결, 비용을 저장소 문서에 남긴다(포트폴리오용). 기록은 `40-records/`에 둔다(계획서 §10).
- **git:**
  - 커밋·푸시는 요청이 있을 때만 하고, 브랜치는 `feat/corpus-selection-m4-1`(m4-1)이다. 먼저 브랜치를 확인한다.
  - `.env`, 자격 증명, `.claude/settings.local.json`, `samsungfire_masking/`, `.serena/`, `.vscode/`, `data/`는 커밋하지 않는다.
- **기타:**
  - prettier를 실행하지 않는다.
  - 내려받은 파일은 신뢰하지 않는다. 별도 폴더에 두고, 파이썬으로 읽을 때는 `-I`를 쓴다.
  - 얼굴 특징 벡터는 메모리에만 둔다.

## Windows 준비 순서

1. **저장소:** `git pull`로 `feat/corpus-selection-m4-1`을 받는다. 이 문서가 있는 커밋 이후여야 한다.
2. **도구:**
   - [uv](https://docs.astral.sh/uv/)를 설치한다. Python 3.12는 `.python-version`대로 uv가 맞춘다.
   - **FFmpeg**를 설치한다. `ffmpeg`·`ffprobe`가 PATH에 있어야 한다. 분석 뒤 출력 단계가 쓴다.
3. **의존성:** `uv sync --group models --group dev`
4. **CUDA 확인:** `uv run --no-sync python -c "import torch; print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')"`
   - `False`가 나오면 PyPI 기본 torch가 CPU판일 수 있다.
   - 이때는 uv 공식 문서의 PyTorch 안내를 확인한다(Context7 또는 docs.astral.sh). 그다음 **Windows에만 걸리는 표시(marker)**로 CUDA판을 받게 한다. Mac 환경을 깨지 않아야 한다.
   - `pyproject.toml`·`uv.lock`을 바꾸면 이유와 함께 기록한다.
5. **묶음 풀기:** 저장소 루트에서 `python -m zipfile -e <zip 경로> .`를 실행한다(파일 이름은 모두 ASCII라 탐색기로 풀어도 된다). 그러면 다음이 생긴다.
   - `data/corpus/{registry.jsonl, docs/}`, `data/videos/`
   - `data/cases/<기준 4개>/`
   - `data/transfer/40/{bases/, 38-runs/, MANIFEST.json}`
   - `.env`
6. **대조:** `uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/make_transfer.py --check` → 문제 0개, `.env 있음`
7. **기준 케이스 가져오기:** `uv run --no-sync python experiments/privframe-rag-v1/chunking/scripts/import_bases.py --verify` → "이전 확인 통과"
   - 체크포인트 안의 Mac 경로를 이 컴퓨터 경로로 바꿔 `data/cases/checkpoints.sqlite`에 넣는다.
   - 분기를 등록만 해 보고 지운다. 모델은 부르지 않는다.
8. **장치:** `.env`에 `PRIVFRAME_TORCH_DEVICE`가 없으면 `auto`(mps → cuda → cpu)다. CUDA가 잡히면 그대로 둬도 된다. 명시하려면 `.env`에 `PRIVFRAME_TORCH_DEVICE=cuda`를 더한다(키가 아닌 설정).

## 묶음에 있는 것과 없는 것

| 있음 | 용도 |
|---|---|
| `data/corpus/registry.jsonl`, `docs/` (약 53MB) | 색인 만들기, 원문 열람. 색인 목록은 git의 `configs/corpus/index/service-v1.yaml` |
| `data/cases/<기준 4개>/` (약 160MB) | 실제 실행의 출발점(설계 38 기준, 프로필 v5 관찰) |
| `data/transfer/40/bases/` | 그 체크포인트(408KB)와 manifest |
| `data/transfer/40/38-runs/<case>/` (144실행) | 설계 38 실행의 `analyst/`(메시지, 검색 trace, 제출), `score.json`, `case.json` |
| `data/videos/` (34MB) | 해시 대조용 |
| `.env` | 키(사용자 요청으로 포함) |

**질의 세트 출처**
- **선택 세트:** `38-runs`에서 `analyst-m3/38-records/measurement/runs.jsonl`의 `arm`이 `m3-p2`~`m3-p5`인 96실행
- **기록 평가 세트:** git의 `analyst-m3/39-records/runs/{m3-m2a, m3-p1, m3-p6a, m3-p6b, m3-p6c}` 120실행. `m3s-*`는 스모크이므로 제외한다.
  - 설계 39의 `m3-m2a`·`m3-p1`은 설계 38의 같은 48개 케이스를 다시 내보낸 것이다(확인함).

| 없음 | 이유 |
|---|---|
| `data/corpus/index/` | 2단계에서 4개를 새로 만든다. KURE-v3·리랭커 모델(약 2.7GB)은 처음 쓸 때 Hugging Face에서 내려받는다 |
| `data/corpus/raw`, `inbox`, `selection` | 수집·선정 도구용이라 이번 실험에 쓰지 않는다 |
| 설계 38·39의 나머지 케이스 전체 | 그래서 계획서 §12의 `privframe-eval rescore privframe-rag-v1 --all --check`는 Mac 전용이다. Windows에서는 건너뛴다 |

## 진행 순서 (계획서 §6 요약)

1. **1단계 Windows 부분 (무료):**
   - 코드(§7)와 테스트(§8)
   - 호출 목록 2개
   - 구간표 `key-spans.v1.yaml`와 관련 묶음 표: 만든 뒤 검사하고 해시를 고정한다. 그 전에는 어떤 지표도 계산하지 않는다.
   - 기존 테스트 전체 통과, 프로필 해시 15개와 m2a 문구 해시가 그대로인지 확인
2. **2단계:** 색인 4개, 결정성 검사, 회귀 관문(변경 전 커밋 = 위의 인계 커밋), 조각 위치표
3. **3~4단계:** 공통 설정 선정 → 오프라인 청킹 비교 (무료)
4. **5단계 (유료):** 시작 전에 비용을 알린다. `--dry`로 조건별 색인 지문을 확인하고, 스모크(`--limit 4`) 뒤 96회를 돈다.
5. **6~8단계:** 교차 재생(재생 도구 검증 먼저) → 종합 판정 → 결과 문서

**멈춤 조건:** 계획서 §11. 멈추면 무엇이 왜 멈췄는지와 다음 선택지를 한국어로 짧게 보고한다.
