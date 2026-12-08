# privframe-rag-v1 분석 스크립트

설계 21 · 26 · 27 · 28에 적힌 수치를 기록에서 다시 내는 스크립트다. 대부분 저장된 실행을 읽어 분석한다. `embedding_compare.py`는 로컬 모델을 사용하며 API 임베딩 후보를 지정하면 질의 임베딩 비용이 든다.

- 읽는 것: `data/evalruns/privframe-rag-v1/runs/<라벨>.jsonl`, `data/cases/<케이스>/`(git 밖)
- 쓰는 것: `data/evalruns/privframe-rag-v1/analysis/`(`miss_causes.py`와 `stage2*.py`는 그 위 폴더)
- 경로는 `paths.py` 한 곳에서 정한다.

저장소 루트에서 돌린다.

```sh
L=(single single-r2 single-intake multi single-r3 single-r4 single-r3-fix single-r4-fix single-r5 single-r5-t2 single-r5n single-r6 single-r6-t2 single-r7)
uv run --no-sync --group models python experiments/privframe-rag-v1/scripts/stage2b.py $L
uv run --no-sync --group models python experiments/privframe-rag-v1/scripts/ladder.py privframe-rag-v1 $L
uv run --no-sync --group models python experiments/privframe-rag-v1/scripts/funnel.py $L
uv run --no-sync --group models python experiments/privframe-rag-v1/scripts/r4_causes.py $L
uv run --no-sync --group models python experiments/privframe-rag-v1/scripts/audit_defects.py
uv run --no-sync --group models python experiments/privframe-rag-v1/scripts/structure_summary.py   # 설계 28의 표
```

| 스크립트 | 무엇을 내나 | 쓰인 곳 |
|---|---|---|
| `stage2.py` · `stage2b.py` | 채점 2.1의 사실 지표, 결과, 질문, 검색 행동 (조건별) | 설계 21 §12.4 ~ 12.8, 설계 28 |
| `replay_validator.py` | 고친 제출 검증기였다면 되돌렸을 2단계 실행 | 설계 21 §12.5 |
| `miss_causes.py` | 필수 근거가 인용에 닿지 못한 까닭(①②③, 검색 재현) | 설계 21 §12.9 |
| `ladder.py` | 채점 2.2의 쟁점 · 근거 · 결과 · 비용 사다리 | 설계 26, 27, 28 |
| `r4_causes.py` | 검색 꼴, 도구 순서, 분석의 꼴(과정 지표) | 설계 26 §26.6, 27 |
| `funnel.py` | 필수 근거마다 검색함 · 전달 · 열람 · 인용 (진단) | 설계 27 §27.8.3 |
| `audit_defects.py` | 모든 기록의 도구 결함(D1 ~ D9)과 실행 결함 | 설계 27 §27.11 |
| `rejudge_compare.py` | 재판정 전후의 판정 변화와 판정 모델의 흔들림 | 설계 27 §27.12 |
| `structure_summary.py` | 위 산출물을 합친 조건 14개의 모든 지표 | 설계 28 |
| `variant_chain.py` | 두 구조(r2 + 사람 확인 · r5n)의 기본 · 변형 주 지표, 대상별 판단 사슬 S1 ~ S7, R02@V1 민감도 판. 변형은 검수한 변형 법률 정답과 `issue-judge.29.json`으로 센다 | 설계 29 · 30 |
| `retrieval_attribution.py` | ①·②의 귀속 재검토: 쟁점별 제기 · 검색, ① 묶음의 질의와 근거 순위, ②의 분해(결과 구성 · 질의 표현 · 검색기 · 코퍼스), 검색 재현의 동일성, 틀린 쌍의 근거 상태. 로컬 색인만 쓴다(약 20분) | 설계 30 §30.7 |
| `embedding_compare.py` | 임베딩 모델마다 만든 색인(청커 structured · 코퍼스 service-v1 동일)으로 single-intake · single-r5n 48회의 검색 호출을 다시 보낸 결과: 필수 근거 묶음이 (i) 전달됨 · (ii) 그 실행의 어느 질의로든 상위 20위 안 · (iii) 고정 참조 질의로 상위 20위 안 · 8위 안. 기본/변형, 근거 종류별, 설정 3가지(hybrid+리랭커 · dense+리랭커 · dense 리랭커 없음), KURE-v1 대비 얻은 것 · 잃은 것. KURE-v1 시스템 설정은 기록된 결과를 재현하는지 대조한다. 색인은 미리 `privframe-corpus index --set rag.embedding=<id>`로 만든다(스크립트는 만들지 않음). API 임베딩 모델은 질의 임베딩만 유료(1센트 미만). 리랭커 점수는 (질의, 조각) 쌍마다 한 번 계산해 재사용한다(약 36분). `--exact-rerank`로 끈 KURE-v1 결과(`embedding-compare.kure-v1-exact.json`)와 묶음 단위로 같았다 | 설계 33 |
| `r5p_texts.py` | 작업 규칙 r5n · r5p에서 분석가가 읽는 글의 전후 원문과 차이(코드에서 뽑음) → `experiments/privframe-rag-v1/analyst-structure/32-appendix-r5n-r5p-texts.md` | 설계 32 |
| `uncertainty_audit.py` | 질문(물었는지 · 전달 · 게이트 · 근거를 든 질문, 사다리), uncertain 분석(결정 관련 · 사실/근거 부족 키워드), 검증 T4 뒤의 경로, 새 근거 없는 이름표 바꾸기, 동의한 사람의 uncertain, 틀린 쌍의 표시 여부 · 다툼 대상. 라벨을 주면 그 조건만 센다 | 설계 32 §32.3.1 · 32.8 |

2026-11-28에 `data/evalruns/privframe-rag-v1/analysis/`에서 이 자리로 옮겼다. 옮긴 뒤 다시 돌린 산출물은 옮기기 전과 바이트 단위로 같았다.

**재채점은 라벨을 준다.** 2026-11-28에 라벨 없이 재채점했다가, 채점 2.1로 남겨 둔 기록 100건(`single` · `single-r2` · `base-*` · `evid-noseed`)이 2.2로 바뀌어 백업에서 되돌린 일이 있었다. 그 뒤로 `privframe-eval rescore`는 다음과 같이 막는다.
- `--label` 이나 `--all --yes` 가 없으면 아무것도 쓰지 않는다.
- 지금과 다른 채점 규칙으로 채점된 기록은 `--upgrade-rules` 없이는 그대로 둔다(라벨을 줘도, `--all` 이어도).

2.2 조건 12개(160회)만 다시 채점하면 기록과 바이트 단위로 같다.

```sh
args=(); for l in single-intake multi single-r3 single-r4 single-r3-fix single-r4-fix single-r5 single-r5-t2 single-r5n single-r6 single-r6-t2 single-r7; do args+=(--label $l); done
uv run --no-sync --group models privframe-eval rescore privframe-rag-v1 $args
```

2026-12-03에 `backend/analysis/privframe-rag-v1/`에서 현재 위치로 이동했다. 과거 실험 본문의 명령은 당시 경로이며, 현재 실행 명령은 위 예시를 따른다. 출력 경로 `data/`는 유지한다.

`m1_export.py`는 라벨별 원본 JSONL과 전체 대화를 내보낸다. 기본 목적지는 `analyst-m1/36-records/measurement`; M2 기록은 `--to=analyst-m2/37-records/measurement`를 쓴다(실험 폴더 기준). 기존 측정의 내보내기를 재실행하면 파일이 덮어써지므로 새 측정에는 별도 디렉터리를 지정한다.
