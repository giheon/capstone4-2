# 개발 환경 및 데이터 안내

[프로젝트 개요](../../README.md) · [팀 담당 모듈과 입출력 계약](team-module-boundaries.md) · [실험 기록](../../experiments/README.md)

## 실행 모드

| 모드 | 용도 | 구성 |
| --- | --- | --- |
| 프론트엔드 데모 | 카페 인터뷰 예시로 화면 탐색 | Vite + 모의 백엔드. [실행 명령](../../README.md#로컬-데모) |
| 고정 응답 실행 | 실제 그래프의 단계 전환과 결과 검증 | FastAPI + fixture. 외부 모델 호출 없이 실행 |
| 실제 영상 분석 | 업로드 영상의 검출·법률 분석·렌더링 | FastAPI + 모델·검출 API + 로컬 모델·코퍼스 |

### 고정 응답 실행

준비 도구는 Python 3.12, [uv](https://docs.astral.sh/uv/), FFmpeg, Node.js 24. 아래 명령은 저장소 루트 기준.

```sh
uv sync --locked
uv run privframe-case make-sample
PRIVFRAME_FIXTURE=1 uv run uvicorn privframe.service.app:app
```

별도 터미널에서 프론트엔드와 백엔드 연결.

```sh
cd frontend
npm ci
PRIVFRAME_API=proxy npm run dev
```

서비스 [localhost:5180](http://localhost:5180/), 실험실 [localhost:5180/lab](http://localhost:5180/lab). 단일 포트 사용 시 `frontend`에서 `npm run build` 후 FastAPI에서 정적 파일 제공([localhost:8000](http://localhost:8000/)).

### 실제 영상 분석

스크립트 예시는 macOS·Linux 셸 기준. macOS에서 uv·FFmpeg 설치 명령은 `brew install uv ffmpeg`.

```sh
cp -n .env.example .env
uv sync --locked --group models
```

[환경 변수 예시](../../.env.example)를 기준으로 .env 설정. 기본 프로필의 Claude·Qwen은 OpenRouter, GPT 감사 모델은 OpenAI, 얼굴·전신·번호판 검출은 팀 YOLO API 사용.

| 설정 | 용도 |
| --- | --- |
| `OPENROUTER_API_KEY`, `OPENAI_API_KEY` | 모델 호출 |
| `PLATE_API_URL`, `PLATE_API_KEY` | 팀 검출 서버 |
| `LAW_OC` | 국가법령정보 API를 통한 자료 수집 |

기본 법률 검색에는 [서비스 코퍼스 목록](../../configs/corpus/index/service-v1.yaml)에 해당하는 원문·색인 필요. 팀 로컬 자료는 `data/`, 모델 가중치는 `models/`에 보관. 아래 smoke 목록은 수집·파싱 연결 확인용 소량 자료.

```sh
uv run privframe-corpus fetch configs/corpus/smoke.yaml
uv run privframe-corpus parse
uv run privframe-case make-sample
uv run uvicorn privframe.service.app:app
```

프론트엔드 연결은 고정 응답 실행과 동일. 최초 사용 시 로컬 모델 다운로드 및 필요한 색인 생성. Claude 전용 프로필 선택은 `PRIVFRAME_SERVICE_PROFILE=claude-api`, 팀 관측 환경은 [Langfuse·Phoenix 실행 안내](../../deploy/observability/README.md) 참고.

## 분석 프로필

| 부품 | 서비스 기본값과 검증 자료 |
| --- | --- |
| 검출·추적 | 팀 YOLO 서버의 얼굴·전신·번호판 검출 → 로컬 추적 v3 및 적응형 OCR → [번호판·OCR 중복 통합](../../experiments/yolo-api/results-plate-ocr-fusion-2026-12-04.md). [추적 v2·v3 비교](../../experiments/yolo-api/results-local-tracking-v3-2026-12-04.md) |
| 장면·인물 VLM | 장면과 인물의 독립 관찰. 인물 입력은 [빨간 박스로 대상을 표시한 크롭](../adr/0025-person-in-boxed-crops-by-user-decision-and-narrow-json-repair.md). [OCR 판독값 보존 기준](../adr/0024-grouping-closed-and-ocr-readings-kept.md) |
| 법률 검색·분석 | service-v1 코퍼스, KURE-v3 임베딩, 하이브리드 검색과 리랭킹, single/m2a 분석가 |
| 검토·출력 | [모델 기반 검토 안내](../adr/0027-review-guide-explanations-are-written-by-a-model-and-change-no-judgment.md), 구조·화질·모자이크 적용 검증. [데모 프로필의 재식별 검사와 화질 경고 기준](../adr/0026-demo-profile-turns-off-reidentification-and-local-quality-defects-warn.md) |

[기본값 지정](../../configs/pipeline/service.yaml) · [v10 설정 전문](../../configs/pipeline/profiles/service-yolo-plate-fusion-v10.yaml) · [이전 프로필](../../configs/pipeline/profiles/) · [후보 등록표](../../configs/pipeline/catalog.yaml) · [평가 조건](../../configs/eval/conditions.yaml)

## 명령줄 도구

| 용도 | 명령 예시 |
| --- | --- |
| 터미널 영상 처리 | `uv run privframe-case run video.mp4` · 질문 자동 응답 옵션 `--auto` |
| 법률 근거 검색 | `uv run privframe-corpus search "촬영 동의와 공표" -k 5` |
| 코퍼스 선정 실험 | `uv run privframe-corpus select configs/corpus/selection.yaml` · 모델 비용 발생 |
| 정답 파일 검사 | `uv run privframe-eval check` |
| 검출 재현율·노출·과잉 가림 평가 | `uv run privframe-eval detect` · `uv run privframe-eval ceiling` |
| 검출기 교체 실험 | `uv run privframe-eval ceiling privframe-v0/S05 --set perception.plate_detector=yolo11x-plate-ft` · [가중치 및 ONNX 준비](../history/design/23-evaluation-redesign.md) |
| 고정 질의 검색 평가 | `uv run privframe-eval queries`로 질의 고정 후 `uv run privframe-eval retrieval` |
| 도구 연결 점검 | `uv run privframe-smoke` · 키가 설정된 대상만 검사 |

평가셋의 상황 카드·정답은 채점 자료로 관리. `privframe-eval run`은 실제 모델 호출과 영상 프레임 외부 전송을 포함하는 유료 실행.

## 검증

```sh
uv run ruff check backend experiments
uv run --group models pytest

cd frontend
npm ci
npm run build
npx playwright install chromium
npx playwright test
```

[PR 기본 검사](../../.github/workflows/fixture-checks.yml) · [실험실 실행·평가 도구](../../experiments/privframe-rag-v1/scripts/README.md)

## 영상·인증 정보 취급

- **프레임 전송** — 기본 프로필은 약 12fps의 축소 프레임을 팀 검출 서버에 전송. 클라우드 VLM에는 얼굴이 보이는 프레임 또는 크롭을 사전 익명화 없이 전송. [입력 정책](../adr/0016-video-is-the-only-input-no-pre-anonymisation-no-file-metadata.md)
- **로컬 검출** — `baseline-v2` 선택 가능. 영상의 외부 전송을 피하려면 검출기 외에 장면·인물·시각 재확인·OCR의 실행 위치까지 확인 필요.
- **파일 메타데이터** — 위치 좌표를 포함한 원본 파일 태그는 처리 대상에서 제외. 출력에 원본 태그 유지.
- **평가 영상** — S01~S05 영상은 Git 밖에서 관리. 기존 평가 영상 중 3건은 라이선스 미확정. 로컬 샘플 생성기의 예시는 합성 영상으로, NASA 공개 초상과 가상의 이름·번호판 사용.
- **로컬 보관** — 인증 키는 `.env`, 케이스·체크포인트·영상·색인은 `data/`, 모델은 `models/`, 작업 산출물은 `output/`에 보관.

## 변경 검토

작업 브랜치에서 PR 작성 → 관련 이슈·변경 동작·검증 결과 연결 → 팀원 1명 이상 리뷰 후 `main` 병합. 실험의 기준 커밋과 검수 자료는 [팀 담당 경계](team-module-boundaries.md)와 [연구 기록 관리 기준](../../experiments/README.md)에 따라 보존.

[협업 기준](../../AGENTS.md) · [팀 개발 가이드](https://app.notion.com/p/3e475ad03a308156a8fed250398b93fd) · [1.0 기준점](https://github.com/giheon/capstone4-2/tree/baseline/main-before-m4-1)
