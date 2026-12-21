# VLM 필드 V3 (사용자 수정안, 2026-12-09)

[baseline.md](baseline.md)의 V2 필드를 사용자가 고친 안이다. 새 후보 `vlm.prompts: independent-v3-boxed-crops`와 새 프로필 `service-yolo-plate-fusion-v7`(설정 해시 `11929141`)로 넣었다. v7은 v6에서 이 칸 하나만 다르다. 서비스 기본값은 그대로 v6(`108bce49`)이다. **아직 측정하지 않았다.**

## 바뀐 것

| 모듈 | 필드 | 변경 |
|---|---|---|
| 인물 | `description_ko` | 삭제 (JSON · 작성 기준) |
| 인물 | `appearance[].kind` | 삭제. 항목은 `description` · `body_region` · `visual_salience` |
| 인물 | `visual_salience` | 작성 기준 교체: 정의 + high / ordinary / unclear + "선명하다는 이유만으로 high 아님" |
| 인물 | `position_ko` | JSON 정의와 작성 기준 교체: 크롭 기준 상대 위치, 크롭 내 위치를 원본 위치로 해석하지 않음 |
| 인물 | `privacy_contexts` | JSON 정의와 작성 기준 교체: 그 인물과 직접 관련된 상황만, 다른 필드 반복 금지, 해당성 판단 금지 |
| 장면 | `privacy_contexts` | 삭제 (JSON · 작성 기준) |
| 장면 | `setting` | 작성 기준에 한 문장 추가. JSON 정의는 그대로 |
| 장면 | `contextual_cues` | JSON 정의와 작성 기준 교체: 특정 · 연결 단서, 일반 사물 나열 금지 |
| 장면 | `recording_context` | JSON 정의와 작성 기준 교체: 카메라 · 촬영 관련만, 연출 여부 단정 금지 추가 |

이미지(장면 축소본 최대 8장, 인물은 상자 친 크롭 최대 3장), 모델, 공통 원칙, 그 밖의 필드는 V2와 같다. V3 글은 V2 글에서 위 문장만 바꿔 만든다(`prompt_tools.revised`: 바꿀 문장이 정확히 한 번 있어야 하며, 없으면 불러올 때 실패한다).

| 글 | 해시 |
|---|---|
| `PERSON_PROMPT_V3_BOXED_CROPS` | `d6a89f070b20` |
| `SCENE_PROMPT_V3` | `51b46a4fab19` |
| (그대로) `PERSON_PROMPT_V2_BOXED_CROPS` · `SCENE_PROMPT_V2` | `a732790fd14b` · `8a85a9d2dc03` |

## 뒤에 미치는 것

- **분석가 입력:** 필드를 받은 그대로 싣는 방식이라 빠진 필드는 줄이 없어진다. 이름표(`LABELS`)와 관찰 머리말은 바꾸지 않았다. 그래서 v6과 v7의 분석가 입력은 VLM 답만 다르다.
- **처리 대상의 단서 목록 (Lab 화면 "알아볼 단서"):** V2는 `옷: 검은 티셔츠`처럼 종류를 앞에 붙였다. V3 항목에는 종류가 없어 설명만 쓴다. "그 밖:"을 붙이지 않는다.
- **처리 대상 설명:** `description_ko`가 없어 연령대(와 "얼굴은 검출되지 않음")만 남는다.
- **지식 신호 `sensitive`:** 장면 `privacy_contexts`가 없어져 인물 `privacy_contexts`에서만 켜진다.
- **분석가 확인 알림:** `visual_salience`가 high인 단서를 다루지 않았다는 알림은 값이 그대로라 같게 동작한다.

## 확인한 것 (무료)

- 기존 프로필 15개의 설정 해시 그대로, 기존 응답 스키마 9개의 해시 그대로
- `uv run --no-sync ruff check backend experiments` 통과, `pytest` 828건 통과 (새 테스트 `backend/tests/video/test_vlm_fields_v3.py`)
- `privframe-eval rescore privframe-rag-v1 --all --check`: 그대로 553 · 달라짐 6. 달라진 6건(`m3s-*` 스모크)은 이번 변경을 빼고 돌려도 같게 나와서 이전부터 있던 차이다

## 측정하려면

`scripts/run.py`의 `PROFILE`을 `service-yolo-plate-fusion-v7`로 바꿔 R01~R04를 다시 받는다. 유료이며 VLM만 부른다. 기준 실행은 $0.0532였다. `report.py`는 V2 글 이름과 해시를 적게 돼 있으므로, V3 결과를 쓰려면 그 부분을 고쳐야 한다.

- 2026-12-10: 데모 프로필 `service-yolo-plate-fusion-v9`(해시 `2d28f4e6`)에 들어갔다. v8에서 바꾼 칸은 두 개다: 이 V3 필드, 그리고 출력 재식별 검사 끔. 리허설 결과는 설계 41 기록(`experiments/output-verify/41-records/`)에 둔다.
- 2026-12-11: v9 리허설 8회(R01~R04 × 2)에서 VLM 답 누락 · 최종 잘림 · 대상 대응 오류가 없었다. 인물 `privacy_contexts`는 32명 중 5명만 채워졌다(`41-records/rehearsal/README.md`). 2회라서 V3의 효과는 판정하지 않았다.

