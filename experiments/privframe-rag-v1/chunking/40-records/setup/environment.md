# 설계 40 — Windows 환경 기록

## 2026-12-10 준비 (HANDOFF 준비 순서)

**기기:** Windows 11 Pro 10.0.26300, RTX 3060 12GB(드라이버 610.60, CUDA UMD 13.3), uv 0.13.13, Python 3.12

| 순서 | 결과 |
|---|---|
| 저장소 | `feat/corpus-selection-m4-1`, HEAD 98a24ed(인계 커밋). 사용자 지시로 설계 40은 실험이 끝날 때까지 새 브랜치 `feat/chunking-experiment-40`(98a24ed에서 갈라짐)에서 관리한다. Mac의 플래너·검증기·리뷰어 작업은 다른 브랜치에서 하고, 둘 다 끝나면 머지한다 |
| 묶음 풀기 | `privframe-40-transfer.zip` 2,935항목. 풀기 전에 경로 검사: 모두 `data/` 또는 `.env`, 절대·상위 경로 0. 기존 `data/`·`.env` 없음(덮어쓰기 없음) |
| `make_transfer.py --check` | 파일 2,933개 확인 · 문제 0개 · `.env` 있음 |
| `import_bases.py --verify` | 기준 4개(R01~R04) 각각 체크포인트 13 · 쓰기 42 넣음. 분기 등록 · 상태 안 경로 5개 · 옛 경로 0 · 없는 파일 0 → **이전 확인 통과** |
| 키 | `ANTHROPIC_API_KEY` 있음(내용 출력 안 함). `PRIVFRAME_TORCH_DEVICE` 없음 → `auto` |
| FFmpeg | winget `Gyan.FFmpeg`(ffmpeg.org가 안내하는 Windows 빌드) 9.1 설치. PATH는 새 셸부터 적용 |
| 콘솔 인코딩 | 한국어 출력이 cp949로 깨진다. `PYTHONUTF8=1`을 주고 실행한다 |

### CUDA torch 설치 (`pyproject.toml` · `uv.lock` 변경)

- **문제:** 잠금 파일의 torch 2.15.0은 PyPI판이다. PyPI의 Windows 바퀴는 CPU 전용이다.
- **PyTorch 색인 확인:** torch 2.15.0 Windows cp312 CUDA판은 `cu132`만 있다(cu126~cu131 없음). torchvision 0.29.2+cu132 있음.
- **변경 (uv 공식 PyTorch 안내의 표시(marker) 방식):**
  - `models` 그룹에 `torch==2.15.0`, `torchvision==0.29.2`를 이름만 올린다(이미 sentence-transformers·rfdetr가 끌어오는 같은 버전). uv의 `sources`는 직접 선언한 의존성에만 적용되기 때문이다.
  - `[tool.uv.sources]`: `sys_platform == 'win32'`일 때만 `pytorch-cu132`(explicit) 색인.
  - 처음에 선언 자체를 win32로 한정했더니 uv가 torch를 cu132판 하나로 바꿔 macOS 바퀴가 빠졌다. 선언은 모든 플랫폼에 두고 색인만 나누어 해결했다.
  - `[[tool.uv.dependency-metadata]]` opencv-python 5.0.0.93: 이 패키지는 소스 배포만 있고 설치되지 않는다(`sys_platform == 'never'` override). 다시 잠글 때 메타데이터를 얻으려고 Windows에서 빌드하다 실패해서, 잠금 파일에 이미 적힌 메타데이터(의존성 numpy)를 그대로 적었다(uv 문서의 해당 기능).
- **잠금 파일 대조:** 변경 전후 (이름, 버전, 출처) 목록을 비교. 추가 2개(`torch 2.15.0+cu132`, `torchvision 0.29.2+cu132`, Windows 전용)뿐이고 다른 패키지 변화 0. 비Windows torch 항목에 macOS arm64 · Linux 바퀴가 그대로 남음.
- `uv sync --group models --group dev` → `torch==2.15.0+cu132` 설치됨.

### 막힘: 스마트 앱 컨트롤 (계획서 §11 "CUDA를 쓸 수 없음")

- `import torch` → `OSError [WinError 4551]` (애플리케이션 제어 정책이 파일을 차단).
- 레지스트리 `CI\Policy\VerifiedAndReputablePolicyState = 1`(켜짐), `SmartAppControlState = On`.
- CodeIntegrity 로그(이벤트 3077, 정책 ID `{0283ac0f-fff1-49ae-ada1-8a933130cad6}`)로 차단된 파일:
  - `torch\lib\caffe2_nvrtc.dll`, `torch\lib\torch_python.dll`
  - `av\filter\graph.pyd` (PyAV, 영상 입출력)
- 정상 로드: numpy, kiwipiepy, chromadb, onnxruntime, cv2, bm25s, scipy, pydantic_core.
- 스마트 앱 컨트롤은 파일별 예외를 둘 수 없다. 사용자 결정을 기다린다.
- **해결 (같은 날):** 사용자가 선택지 A(WSL2 대신 스마트 앱 컨트롤 끄기)를 골라 직접 껐다(`VerifiedAndReputablePolicyState = 0`). 이후 확인:
  - `torch 2.15.0+cu132`, `cuda.is_available() = True`, RTX 3060, compute capability (8, 6), 빌드 아키텍처에 `sm_86` 포함, GPU 행렬곱 정상
  - PyAV 19.0.2(`av.filter.graph` 포함), sentence-transformers 6.2.0 로드 정상
  - 정밀도 기본값(바꾸지 않음): `torch.backends.cuda.matmul.allow_tf32 = False`, `float32_matmul_precision = highest` → 임베딩·리랭커의 행렬곱은 FP32. `cudnn.allow_tf32 = True`는 PyTorch 기본값이고 합성곱에만 쓰인다(트랜스포머 인코더에는 해당 없음)
### 줄바꿈 (색인 지문이 Mac과 달랐던 원인)

- **증상:** structured + KURE-v3 색인 지문이 `db483119f831`로 나와 Mac v3 색인 지문 `caab0dc50cf9`(계획서 §2)와 달랐다.
- **원인:** 색인 지문에는 색인 목록 `configs/corpus/index/service-v1.yaml`의 **바이트** sha256이 들어간다(`retrieval.py:120`, `:423`). 이 컴퓨터 Git의 시스템 설정 `core.autocrlf=true` 때문에 작업 폴더의 텍스트 파일이 CRLF로 꺼내져 해시가 바뀌었다.
- **확인:** 목록을 LF로 바꿔 계산하면 지문이 정확히 `caab0dc50cf9` → 코퍼스 문서와 색인 설정은 Mac과 같다.
- **조치:**
  - 이 저장소에만 `git config --local core.autocrlf false`를 설정했다.
  - 작업 폴더의 추적 파일 3,766개를 LF로 바꿨다. 줄바꿈만 다른 파일만 고쳐 썼고, 내용 차이가 있던 내 수정 파일 3개는 수정 내용을 지킨 채 줄바꿈만 바꿨다.
  - `git add --renormalize`로 git이 저장하는 파일 상태(stat) 정보를 새로 고쳤다. 스테이징된 내용 변화 0, 남은 변경은 내 수정 파일뿐이다.
  - CRLF로 저장소에 들어 있는 15개(`gold_visual.csv` 등)는 건드리지 않았다.
- **효과:** 지문(structured `caab0dc50cf9`)과 앞으로 고정할 구간표 해시가 Mac에서도 같게 재현된다.

- **GitHub:** 이 컴퓨터에 GitHub 로그인이 없어 처음 푸시는 시간 초과로 실패했다. 사용자가 로그인한 뒤 `feat/chunking-experiment-40`이 원격 브랜치를 따라간다.

## 기존 테스트 실패 (변경 전부터, 2026-12-10 확인)

`tests/rag/test_core_selection.py`의 두 테스트는 변경 전 커밋(98a24ed worktree)에서도 실패한다. 설계 40 변경과 관계없다.

| 테스트 | 증상 |
|---|---|
| `test_judgments_a_person_obtained_are_picked_up_from_the_inbox` | Windows 경로 구분자. 변경 전 · 후 모두 실패 |
| `test_the_list_reproduces_…` · `api stops answering [0.2]` | 때때로 실패. Windows 임시 파일 잠금(PermissionError) 또는 시간 의존. 변경 전 · 후 모두 나타남 |

- 프롬프트 해시(`test_core_prompts`)와 프로필 해시(`test_core_pipeline`)는 통과했다(30개).
