# 캡스톤 4-2 · PrivFrame

영상을 올리면 사람 · 글자 · 번호판 · 위치 정보를 찾고, 개인정보 보호법과 판례를 근거로 무엇을 가릴지 정해 사용자의 검토를 거친 뒤 가린 영상과 보고서를 만드는 시스템입니다. LangGraph로 짠 멀티 에이전트 파이프라인과, 그 파이프라인의 부품을 바꿔 가며 비교하는 실험실로 이루어져 있습니다.

- 현재 코드와 담당 경계: [팀 담당 경계와 연동](docs/development/team-module-boundaries.md)
- 실험·판단 근거: [전체 실험 목록](experiments/README.md) · [분석가·RAG 실험 지도](experiments/privframe-rag-v1/README.md)
- 목표부터 구현까지: [설계·개발 이력](docs/history/design/README.md) · [문서 안내](docs/README.md) · [용어](GLOSSARY.md)
- 실행 조합과 측정 조건: [프로필](configs/pipeline/profiles/) · [후보 등록표](configs/pipeline/catalog.yaml) · [20개 측정 조건](configs/eval/conditions.yaml)
- 기본 서비스 프로필은 `service-yolo-plate-fusion-v10`입니다(데모용, 2026-12-11). v9에 모델이 쓰는 검토 안내(`review.guide: model-v1`)만 켰습니다. 처리 판단마다 설명을 한 번 쓰고, 보고서는 그 글을 규칙으로 싣습니다([설계 42](experiments/review-guide/42-review-guide-plan.md) · [ADR-0027](docs/adr/0027-review-guide-explanations-are-written-by-a-model-and-change-no-judgment.md)). v9는 데모용으로 사용자가 정한 조합이고([설계 41](experiments/output-verify/41-output-verify-plan.md) · [ADR-0026](docs/adr/0026-demo-profile-turns-off-reidentification-and-local-quality-defects-warn.md)), v8에서 두 가지만 바꿨습니다. VLM 지시문은 사용자가 고친 필드 V3이고, 출력 재식별 검사는 끕니다. 출력 검증은 구조 · 화질 · 모자이크 적용만 보고, 화질의 국소 결함은 실패가 아니라 검증 경고로 둡니다. 법률 검색 임베딩은 KURE-v3입니다(사용자 결정 2026-12-10, RAG 실험의 출발점; 비교는 [설계 33](experiments/privframe-rag-v1/embedding/33-embedding-model-comparison.md)). Claude와 영상 VLM은 OpenRouter로, GPT는 OpenAI API로 호출합니다. 팀 YOLO API는 얼굴·전신·번호판의 프레임별 검출을 맡고, 캡스톤이 세 대상과 OCR 글자를 로컬에서 추적하며(로컬 추적 v3 · 적응형 OCR), 번호판과 OCR 후보를 하나의 대상으로 통합합니다. OCR은 한 글자 조각에서 읽힌 값을 모두 보존해 분석가와 출력 누출 검사에 넘깁니다([ADR-0024](docs/adr/0024-grouping-closed-and-ocr-readings-kept.md)). 장면과 인물은 서로 독립적으로 관찰하고, 인물은 전체 프레임 없이 인물에 빨간 상자를 친 크롭만 보냅니다(`independent-v3-boxed-crops`; 상자 친 크롭은 사용자 결정 · [ADR-0025](docs/adr/0025-person-in-boxed-crops-by-user-decision-and-narrow-json-repair.md)). 분석가는 `single/m2a`(임무형 프롬프트 + 대상별 질문 개선, 설계 37; 분석가 프롬프트 실험의 기준으로 쓰려는 사용자 결정)이고 분석 전 사람 확인은 끕니다. 코퍼스는 `service-v1`입니다. 이전 조합은 검토 안내가 규칙 문장이던 `service-yolo-plate-fusion-v9`, VLM 필드 V2에 재식별 검사를 켜던 `service-yolo-plate-fusion-v8`, 임베딩이 KURE-v1이던 `service-yolo-plate-fusion-v6`, 분석가를 OpenRouter로 부르던 `service-yolo-plate-fusion-v5`, 분석가가 `single/r2`이던 `service-yolo-plate-fusion-v4`, 인물에 전체 프레임을 함께 보내던 `service-yolo-plate-fusion-v3`, 판독값 보존 전의 `service-yolo-plate-fusion-v2`, 통합 `service-yolo-plate-fusion`, 로컬 추적 `service-yolo-local-v3` · `service-yolo-local-v2`, 로컬 BoT-SORT `service-yolo-local-botsort`, 서버 추적 `service-yolo`, 로컬 검출 `baseline-v2` 프로필로 남아 있습니다.
- 밀착한 사람의 몸 박스와 얼굴·몸 연결을 개선한 검수용 프로필은 `service-yolo-local-v3`입니다. [v2 비교 결과와 선택 방법](experiments/yolo-api/results-local-tracking-v3-2026-12-04.md)
- 번호판 검출과 OCR이 같은 차량 번호판을 따라가면 하나의 검토 대상과 가림 영역으로 합치는 프로필은 `service-yolo-plate-fusion`입니다. [R04 전후 영상과 다중 차량 검증](experiments/yolo-api/results-plate-ocr-fusion-2026-12-04.md)

## 실행

준비물: [uv](https://docs.astral.sh/uv/)(Python 3.12를 관리), FFmpeg, Node 24.

```bash
brew install uv ffmpeg
cp -n .env.example .env                            # OPENROUTER_API_KEY, PLATE_API_URL, PLATE_API_KEY를 채운다
uv sync --group models                             # 로컬 모델 의존성
uv run privframe-corpus fetch configs/corpus/smoke.yaml && uv run privframe-corpus parse   # 법령 · 판례 · 안내서 원문
uv run privframe-case make-sample                  # 합성 예시 영상 → data/samples/sample.mp4
uv run uvicorn privframe.service.app:app           # 백엔드 http://127.0.0.1:8000
cd frontend && npm install && PRIVFRAME_API=proxy npm run dev   # 화면 http://localhost:5180
```

- 서비스 화면은 `/`, 실험실은 `/lab`입니다.
- 기본 업로드는 장면별로 원본 표시 시각 기준 약 12fps의 축소 프레임을 골라 원본 프레임 번호와 함께 공유 YOLO 서버에 보냅니다. 서버는 얼굴·전신·번호판을 검출하고 캡스톤이 로컬에서 추적합니다. 서버 추적 세션을 사용한 과거 실험은 `service-yolo`로 재현할 수 있습니다. 케이스의 `perception/yolo-api/`에 응답과 트랙 대응표가 저장됩니다.
- OCR, 얼굴 정렬·임베딩, 인물 그룹화는 캡스톤에서 수행합니다. 처음 실행할 때 로컬 모델을 내려받고 코퍼스 색인을 만듭니다.
- `frontend`에서 `npm run build`를 해 두면 백엔드가 `frontend/dist`를 함께 제공하므로 8000 포트 하나로 볼 수 있습니다.

키 없이 볼 때:

```bash
cd frontend && npm run dev                                     # 모의 백엔드로 화면만
PRIVFRAME_FIXTURE=1 uv run uvicorn privframe.service.app:app   # 실제 그래프를 고정 응답으로 (키 · 네트워크 · 모델 불필요)
```

Claude 전용 테스트 프로필은 `.env`의 `OPENROUTER_API_KEY`를 사용합니다. `PRIVFRAME_SERVICE_PROFILE=claude-api uv run uvicorn privframe.service.app:app`으로 실행합니다. 과거 측정 조건에서 직접 API 후보를 지정하면 당시 경로를 사용합니다.

## 명령줄 도구

```bash
uv run privframe-case run <영상>                                    # 화면 없이 한 건 처리 (질문은 터미널에서 답함)
uv run privframe-case run <영상> --profile claude-api --auto        # 질문에 보수적으로 자동 응답
uv run privframe-corpus search "촬영 동의와 공표" -k 5              # 코퍼스 검색 (status · show · index도 있음)
uv run privframe-corpus select configs/corpus/selection.yaml      # 법률 코퍼스 선정: 후보 탐색 → 원문 확보 → 채점 → 수집 목록 (모델 비용이 든다)
uv run privframe-eval check                                       # 평가셋의 정답 파일 검사 (list · import · score · run도 있음. run은 유료이고 프레임을 외부 모델로 보낸다)
uv run privframe-eval detect                                      # 검출기만 정답 프레임에 돌린다: 종류 · 크기 · 분석 해상도별 재현율 (로컬, 무료)
uv run privframe-eval ceiling                                     # 영상 정보 추출의 로컬 단계에 정답의 결정을 입혀 본다: 판단이 완벽할 때의 노출 · 과잉 가림 (로컬, 무료)
uv run privframe-eval ceiling privframe-v0/S05 --set perception.plate_detector=yolo11x-plate-ft   # 부품 하나를 다른 후보로 바꿔 본다 (detect에도 쓴다)
uv run privframe-eval retrieval                                  # 검색 부품의 재현율@8을 데이터별 고정 질의로 잰다 (로컬, 무료. 질의는 privframe-eval queries로 한 번 만들어 고정)
uv run privframe-smoke                                            # 도구 연결 점검 (키가 없는 대상은 건너뜀)
```

## 구조

| 위치 | 내용 |
|---|---|
| `backend/src/privframe/core/video` | 전처리 `preprocess/`, 검출·추적 `tracking/`, 인물·장면·문자/번호판 `analysis/`, 관찰 통합 `observations/`, 렌더·검증 `output/`, 공통 영상 모델 호출 `vlm/` |
| `backend/src/privframe/core/analyst` | 질문 · 사실 · 법률 판단 · 검토 안내 · 감사 |
| `backend/src/privframe/core/rag` | 코퍼스 수집 · 파싱 · 청킹 · 색인 · 검색 · 열람 |
| `backend/src/privframe/core/contracts` | 공통 데이터 규격과 저장 상태 |
| `backend/src/privframe/core/workflow` | 전체 실행 순서 · 연결, 계획 · 검토 연결 · 보고서 |
| `backend/src/privframe/core/infra` | 설정 · 모델 호출 · 비용 · 이벤트 · 저장 · 고정 응답 실행 조립 |
| `backend/src/privframe/service` | 웹 API, 케이스 실행 관리, 실험실(구간 실험 · 영상 데이터셋 · 평가 구조) |
| `backend/src/privframe/harness` | 명령줄 도구 (`privframe-case` · `privframe-corpus` · `privframe-eval` · `privframe-smoke`) |
| `backend/tests` | 구현 영역별 검사, 서비스·하네스 검사, 통합 회귀와 스냅샷 |
| `experiments/privframe-rag-v1` | 실험별 계획·결과·원본 기록·분석 스크립트 (후보 구현은 core에 유지) |
| `docs` | 현재 개발 안내 · 설계 이력 · 의사결정 · 조사 · API 합의 |
| `frontend/src` | 서비스 화면과 실험실 화면 |
| `frontend/mock` | 같은 API를 흉내 내는 모의 백엔드 (키 없이 화면을 볼 때, 화면 테스트) |
| `configs/pipeline` | 부품 카탈로그와 프로필 (실험실에서 고친다) |
| `configs/corpus` · `configs/knowledge` | 코퍼스 수집 목록, 쟁점 분류와 사실 정의 |
| `evalsets` | 평가셋: 시나리오마다 상황 카드와 정답 G1~G5, 채점 규칙. 법률 코퍼스가 아니며 프롬프트에 넣지 않는다 (영상은 `data/datasets/`) |

실행 기록은 `data/`(케이스 · 체크포인트 · 실험 · 코퍼스 · 색인)에, 모델 파일은 `models/`에 생기며 둘 다 git에 올리지 않습니다. 팀이 파인튜닝한 번호판 검출기(`yolo11x-plate-ft`)는 선택 후보이고, 가중치를 받아 `models/`에 두고 한 번 ONNX로 바꿔야 쓸 수 있습니다(방법과 측정은 [설계 23](docs/history/design/23-evaluation-redesign.md)의 11.8절).

담당 파일·입출력 규격·공통 변경의 합의 절차는 [설계 38: 팀 담당 경계와 연동](docs/development/team-module-boundaries.md)에 정리했습니다.

영상 기능별 소스와 프롬프트 위치는 [영상 코드에서 작업할 위치](docs/development/team-module-boundaries.md#387-영상-코드에서-작업할-위치)에서 찾을 수 있습니다.

## 검사

```bash
uv run ruff check backend experiments
uv run --group models pytest                # 고정 응답으로 그래프 전체를 돌린다 (키 불필요)
cd frontend && npm run build                # 타입 검사 + 빌드
npx playwright install chromium && npx playwright test   # 모의 백엔드 + 고정 응답으로 띄운 실제 백엔드
```

## 개인정보

- 사용자가 주는 것은 영상뿐입니다. 프레임은 축소만 해서 그대로 모델에 주므로, 클라우드 VLM을 쓰는 프로필로 처리하면 얼굴이 보이는 프레임이 그 API로 갑니다(전송 전 익명화 없음, [ADR-0016](docs/adr/0016-video-is-the-only-input-no-pre-anonymisation-no-file-metadata.md)).
- 기본 서비스는 얼굴·전신·번호판 검출에도 축소 프레임을 전송합니다. 검출을 기기 안에서 실행하려면 로컬 검출·추적 조합인 `baseline-v2`를 선택하세요. 영상의 외부 전송을 모두 피하려면 장면 설명·인물 속성·시각 재점검·OCR의 실행 위치도 함께 확인해야 합니다.
- 원본 파일의 태그(촬영 위치 좌표 포함)는 보지도 지우지도 않습니다. 출력 파일에 그대로 남습니다.
- 평가셋의 영상(S01~S05)은 공개 데이터셋의 실제 사람이 나오는 영상이고 저장소에 넣지 않습니다. 3건은 라이선스가 확정되지 않았습니다.
- 예시 영상은 합성입니다. 얼굴은 공개 저작물인 NASA 시험 초상 하나뿐이고 이름과 번호판은 지어낸 것입니다.
- 키는 `.env`에만 둡니다.

## GitHub 변경 기록

팀의 [Notion 개발 가이드](https://app.notion.com/p/3e475ad03a308156a8fed250398b93fd)를 따릅니다.

- GitHub Issue에 구현 목적 · 범위 · 완료 조건을 기록하고 Notion 작업 카드에서 연결합니다.
- `main`에 직접 push하지 않습니다. `feat/<area>-<short-name>`, `fix/<area>-<short-name>`, `docs/<short-name>` 같은 작업 브랜치를 사용합니다.
- 커밋은 `feat:`, `fix:`, `refactor:`, `docs:`, `test:`, `chore:` 접두어를 사용합니다.
- PR에는 관련 Issue, 변경된 동작, 로컬 실행 · 검증 결과, 제한을 기록합니다. 최소 1명 리뷰 후 merge하고 작업 브랜치를 삭제합니다.
- 현재 구현은 저장소 문서, 기술 선택 이유는 Notion 의사결정 기록과 ADR, 코드 변경과 검증 근거는 PR에서 관리합니다. 구현하지 않은 것을 완료 기능으로 기록하지 않습니다.

1.0 베이스라인(얼굴 검출 + 문서 RAG, Celery 작업 큐)은 2.0으로 교체하며 저장소에서 지웠습니다. 필요하면 커밋 `c03476e`에서 볼 수 있습니다.
