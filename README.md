# 캡스톤 4-2 · PrivFrame

영상을 올리면 사람 · 글자 · 번호판 · 위치 정보를 찾고, 개인정보 보호법과 판례를 근거로 무엇을 가릴지 정해 사용자의 검토를 거친 뒤 가린 영상과 보고서를 만드는 시스템입니다. LangGraph로 짠 멀티 에이전트 파이프라인과, 그 파이프라인의 부품을 바꿔 가며 비교하는 실험실로 이루어져 있습니다.

- 지금 동작하는 범위와 측정 결과: [M4 구축 기록](docs/design/14-m4-build.md) · [M4 보완](docs/design/15-m4-improvements.md) · [실험실 보완](docs/design/16-lab-runs-and-experiment-sets.md)
- 설계 전체와 변경 기록: [docs/design](docs/design/README.md) · 결정 기록 [docs/adr](docs/adr) · 용어 [GLOSSARY.md](GLOSSARY.md) · 기술 조사 [docs/research](docs/research/README.md)
- 평가: 평가팀의 영상 5건과 정답이 `evalsets/`에 있고, 실행을 그 정답으로 채점합니다([평가 재설계](docs/design/23-evaluation-redesign.md), [평가셋 배치](docs/design/22-evaluation-set-and-metrics.md)). 정답은 초안이고 기준선은 아직 재지 않았습니다.
- 법률 코퍼스: 팀 기준으로 선정 · 수집한 목록 v1이 있습니다([수집 기록](docs/design/17-m4-1-corpus-collection.md)). 무엇을 색인할지는 아직 정하지 않아, 서비스는 소량 검증 목록(`configs/corpus/smoke.yaml`)의 색인으로 동작합니다.

## 실행

준비물: [uv](https://docs.astral.sh/uv/)(Python 3.12를 관리), FFmpeg, Node 24.

```bash
brew install uv ffmpeg
cp -n .env.example .env                            # OPENROUTER_API_KEY를 채운다
uv sync --group models                             # 로컬 모델 의존성
uv run privframe-corpus fetch configs/corpus/smoke.yaml && uv run privframe-corpus parse   # 법령 · 판례 · 안내서 원문
uv run privframe-case make-sample                  # 합성 예시 영상 → data/samples/sample.mp4
uv run uvicorn privframe.service.app:app           # 백엔드 http://127.0.0.1:8000
cd frontend && npm install && PRIVFRAME_API=proxy npm run dev   # 화면 http://localhost:5180
```

- 서비스 화면은 `/`, 실험실은 `/lab`입니다.
- 처음 실행할 때 로컬 모델(얼굴 · 사물 검출, OCR, 임베딩 · 리랭커)을 내려받고 코퍼스 색인을 만듭니다.
- `frontend`에서 `npm run build`를 해 두면 백엔드가 `frontend/dist`를 함께 제공하므로 8000 포트 하나로 볼 수 있습니다.

키 없이 볼 때:

```bash
cd frontend && npm run dev                                     # 모의 백엔드로 화면만
PRIVFRAME_FIXTURE=1 uv run uvicorn privframe.service.app:app   # 실제 그래프를 고정 응답으로 (키 · 네트워크 · 모델 불필요)
```

Anthropic API로 돌릴 때: `.env`에 `ANTHROPIC_API_KEY`를 넣고 `PRIVFRAME_SERVICE_PROFILE=claude-api uv run uvicorn privframe.service.app:app`.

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
| `backend/src/privframe/core` | 파이프라인: 케이스 그래프, 에이전트, 영상 정보 추출, 렌더 · 출력 검증, 코퍼스 · 검색 |
| `backend/src/privframe/service` | 웹 API, 케이스 실행 관리, 실험실(구간 실험 · 영상 데이터셋 · 평가 구조) |
| `backend/src/privframe/harness` | 명령줄 도구 (`privframe-case` · `privframe-corpus` · `privframe-eval` · `privframe-smoke`) |
| `frontend/src` | 서비스 화면과 실험실 화면 |
| `frontend/mock` | 같은 API를 흉내 내는 모의 백엔드 (키 없이 화면을 볼 때, 화면 테스트) |
| `configs/pipeline` | 부품 카탈로그와 프로필 (실험실에서 고친다) |
| `configs/corpus` · `configs/knowledge` | 코퍼스 수집 목록, 쟁점 분류와 사실 정의 |
| `evalsets` | 평가셋: 시나리오마다 상황 카드와 정답 G1~G5, 채점 규칙. 법률 코퍼스가 아니며 프롬프트에 넣지 않는다 (영상은 `data/datasets/`) |

실행 기록은 `data/`(케이스 · 체크포인트 · 실험 · 코퍼스 · 색인)에, 모델 파일은 `models/`에 생기며 둘 다 git에 올리지 않습니다. 팀이 파인튜닝한 번호판 검출기(`yolo11x-plate-ft`)는 선택 후보이고, 가중치를 받아 `models/`에 두고 한 번 ONNX로 바꿔야 쓸 수 있습니다(방법과 측정은 [설계 23](docs/design/23-evaluation-redesign.md)의 11.8절).

## 검사

```bash
uv run ruff check backend
uv run --group models pytest                # 고정 응답으로 그래프 전체를 돌린다 (키 불필요)
cd frontend && npm run build                # 타입 검사 + 빌드
npx playwright install chromium && npx playwright test   # 모의 백엔드 + 고정 응답으로 띄운 실제 백엔드
```

## 개인정보

- 사용자가 주는 것은 영상뿐입니다. 프레임은 축소만 해서 그대로 모델에 주므로, 클라우드 VLM을 쓰는 프로필로 처리하면 얼굴이 보이는 프레임이 그 API로 갑니다(전송 전 익명화 없음, [ADR-0016](docs/adr/0016-video-is-the-only-input-no-pre-anonymisation-no-file-metadata.md)).
- 외부 전송을 막는 장치는 없습니다. 실제 인물이 찍힌 영상을 클라우드 모델을 쓰는 프로필로 처리할지는 실행하는 사람이 정합니다. 보내지 않으려면 시각 모델(장면 설명 · 인물 속성 · 시각 재점검 · OCR)을 로컬 후보로 고른 프로필을 쓰세요.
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
