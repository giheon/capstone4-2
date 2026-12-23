# PrivFrame

**법적 근거 기반 영상 비식별화 · 에이전트 시스템**

- 영상 속 개인정보 분석 및 법령·판례·안내서에 근거한 대상별 처리 범위 제안
- 사용자 검토를 거쳐 모자이크 처리 영상과 판단 근거 보고서 제공

## 시스템 구성

```mermaid
flowchart LR
    V["입력 영상"] --> P["영상 정보 추출"]
    P --> A["법률 분석"]
    A --> H["계획 검토 · 감사"]
    H --> O["렌더 · 검증"]
    O --> F["처리 영상 · 보고서"]
    K["법률 코퍼스"] <-->|검색 · 열람| A
    A <-->|질문 · 답변| U["사용자"]
    U -.-> H
    classDef agent fill:#e9edfb,stroke:#4564d5,color:#203c9f
    class A,H agent
```

| 구성 요소 | 역할 |
| :--- | :--- |
| **영상 정보 추출** | 장면 분할, 객체 검출·추적, 인물 그룹화, OCR 및 장면·인물 VLM을 통해 관찰 정보 구성 |
| **법률 RAG** | 법령·판례·안내서 코퍼스에서 구조 기반 청킹, 벡터·키워드 검색, 순위 결합 및 리랭킹 |
| **법률 분석 에이전트** | 영상 관찰과 법적 근거를 바탕으로 쟁점 분석, 필요한 사실관계 질문, 대상별 처리 판단 |
| **계획 · 감사** | 대상·구간별 처리 계획 구성, 사용자 수정 및 별도 감사 에이전트의 권고 반영 |
| **렌더 · 검증** | 원본 영상에 모자이크 적용, 출력 검사, 영상 및 보고서 생성 |

## 서비스와 실험실

### 서비스 · `/`

- **대상별 판단** — 인물·글자·번호판의 처리 권고, 판단 이유, 법적 근거 확인
- **계획 검토** — 영상 타임라인에서 유지·모자이크, 처리 범위와 구간 수정 및 감사 확인
- **최종 결과** — 처리 영상, 초 단위 처리 내역, 법률 근거와 출력 검증을 담은 HTML·PDF·JSON 보고서

### 실험실 · `/lab`

- **실행 분석** — Run Inspector에서 단계별 산출물, 모델·도구 호출, 근거 추적, 소요 시간·토큰·비용 확인
- **실험 설계** — 프로필별 모델·프롬프트·RAG·하네스 조합 변경, 체크포인트를 활용한 구간 실험
- **품질 평가** — 평가셋 기준으로 판단 정확도, 개인정보 노출·과잉 모자이크, 근거 전달·인용 성능 비교

[전체 실험 기록](experiments/README.md) · [분석가·RAG 실험](experiments/privframe-rag-v1/README.md) · [Run Inspector](docs/history/design/49-run-lineage.md)

## 실행

**화면 체험** — Node.js 24 권장 · API 키 및 AI 모델 불필요

```bash
git clone https://github.com/giheon/capstone4-2.git
cd capstone4-2/frontend
npm ci
npm run dev
```

[서비스 열기](http://localhost:5180/) · [실험실 열기](http://localhost:5180/lab)

기본 모드: 모의 백엔드 사용 (실제 영상 분석 없음)

<details>
<summary><b>실제 백엔드 실행</b></summary>

준비: Python 3.12, [uv](https://docs.astral.sh/uv/), FFmpeg, Node.js 24

저장소 루트에서 실행:

```bash
cp -n .env.example .env
uv sync --locked --group models
uv run privframe-case make-sample
```

- [환경 변수](.env.example): OpenRouter·OpenAI API 키 및 팀 YOLO 서버 주소·키 설정
- [서비스 코퍼스](configs/corpus/index/service-v1.yaml): 원문·색인 및 로컬 모델 자료 준비

```bash
uv run uvicorn privframe.service.app:app
```

별도 터미널에서 프론트엔드 연결:

```bash
cd frontend
npm ci
PRIVFRAME_API=proxy npm run dev
```

- 고정 응답 실행: `PRIVFRAME_FIXTURE=1 uv run uvicorn privframe.service.app:app` (외부 호출 없음)
- 단일 포트 실행: 프론트엔드 빌드 후 백엔드 8000 포트에서 화면 제공

[서비스 기본 프로필](configs/pipeline/service.yaml) · [환경 변수](.env.example) · [관측 플랫폼 연동](deploy/observability/README.md)

</details>

<details>
<summary><b>개발 검사 및 명령줄 도구</b></summary>

```bash
uv run ruff check backend experiments
uv run --group models pytest
cd frontend
npm ci
npm run build
npx playwright install chromium
npx playwright test
```

저장소 루트에서 명령 확인: `uv run privframe-case --help` · `uv run privframe-corpus --help` · `uv run privframe-eval --help`

실제 모델 호출 시 API 비용 발생 가능

</details>

## 기술 및 코드

| 영역 | 기술 |
| :--- | :--- |
| Frontend | React · TypeScript · Vite |
| Backend & Agents | Python · FastAPI · LangChain · LangGraph |
| Video | YOLO · OpenCV · RapidOCR · VLM · FFmpeg |
| Retrieval | Chroma · KURE · BM25 · RRF · Reranker |
| Observability | LangSmith · Langfuse · Phoenix · 자체 Run Inspector |

| 코드 및 문서 | 내용 |
| :--- | :--- |
| [`backend/src/privframe/core`](backend/src/privframe/core/) | 영상 처리, 법률 분석, RAG, 실행 그래프 및 공통 계층 |
| [`frontend`](frontend/) | 서비스 · 실험실 UI |
| [`configs`](configs/) | 모델 후보, 실행 프로필, 코퍼스 및 평가 설정 |
| [`evalsets`](evalsets/) · [`experiments`](experiments/) | 정답셋, 측정 조건, 연구 결과 |
| [`docs`](docs/README.md) | 개발 가이드, 설계 이력, 기술 의사결정, [팀 담당 경계](docs/development/team-module-boundaries.md) |
| [`AGENTS.md`](AGENTS.md) | 코드 변경 · 검증 · 저장소 관리 기준 |
