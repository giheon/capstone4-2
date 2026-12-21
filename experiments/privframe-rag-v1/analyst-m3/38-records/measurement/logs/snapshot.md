# 설계 38 스냅숏 (2026-12-09)

| 항목 | 값 |
|---|---|
| 파일 | `data/snapshots/m3-prompt-candidates-2026-12-09.tgz` |
| 크기 | 498,775,439 바이트 |
| sha256 | `cdffe4d23babcd5391a6fd38e07611f6fe8a59521c69c961b8d9b675f02d4697` |
| 파일 수 | 25,726 |
| 만든 스크립트 | `../../../scripts/snapshot.sh` |
| 파일 목록 | `snapshot-files.txt.gz` (tar 안의 경로, `data/` 기준) |
| 케이스 목록 | `snapshot-cases.txt` (실행 케이스 309개) |

## 들어 있는 것

| 부분 | 내용 |
|---|---|
| 실행 케이스 309개 (`cases/`) | 본 측정 144회, 스모크(`m3s-*` 12회 · `m3s6-*` 2회), 사고 기록에 남은 실행(OpenRouter 키 한도로 실패한 줄, 경로 변경으로 뺀 4회, 버린 실행). 동영상(`*.mp4`)은 뺐다 |
| 기준 실행 4개 (`cases/`) | 동영상(원본 · 프록시 8개, 157 MB)까지 통째로 (계획 §2.2) |
| 실행 기록 (`evalruns/privframe-rag-v1/runs/`) | `m3-*.jsonl` · `m3s-*.jsonl` · `m3s6-*.jsonl` |
| 분석 (`evalruns/privframe-rag-v1/analysis/`) | 이름에 m3가 든 파일 전부(판정 요약, 물려받은 스크립트 출력, 검색 귀속), diag-v1 조정 파일(`diag-judge.tune*`), `audit-defects.json`, `m3-v1-replay/` |

## 빠진 것

- `.env`와 로컬 설정 파일. 목록에서 `.env`로 시작하는 파일은 0개다.
- 실행 케이스의 동영상. 원본 영상은 평가셋(`evalsets/privframe-rag-v1/`)에 있고, 렌더 결과는 같은 결정으로 다시 만들 수 있다.
- 새 소스 파일의 원본은 이 스냅숏이 아니라 `../../setup/code/untracked-sources.tgz`에 있다.
