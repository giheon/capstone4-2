# 검사 위치

`video/`, `analyst/`, `rag/`, `workflow/`, `infra/`는 같은 이름의 구현 영역을 검사한다. `service/`는 API와 실행 관리, `harness/`는 평가 도구, `integration/`은 영역 경계·기존 모델 입력·저장 결과·전체 흐름을 검사한다.

공통 고정 응답과 임시 작업 공간은 `conftest.py`, 기존 측정 기대값은 `snapshots/`에 둔다. 개별 검사와 전체 검사는 저장소 루트에서 실행한다.

```sh
uv run --no-sync pytest backend/tests/analyst -q
uv run --no-sync pytest -q
uv run --no-sync ruff check backend experiments
```

파일 이동 때문에 스냅샷 기대값이나 승인된 프롬프트를 바꾸지 않는다. 영역 간 의존 규칙은 `integration/test_module_boundaries.py`로 검사한다.
