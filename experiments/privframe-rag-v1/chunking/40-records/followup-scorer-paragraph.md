# 후속 과제: 채점기의 인용문 단락 찾기가 structured 고정 (설계 40에서 발견, 이번 범위 밖)

- **위치:** `backend/src/privframe/service/scoring.py`의 `Corpus.paragraph`
- **문제:**
  - 근거 ID `doc#unit@start`의 단락을 찾을 때 항상 `structured(document)`로 다시 자른다.
  - 실행이 다른 청커(fixed-600 · fixed-1200)를 썼으면, 그 ID가 가리키는 조각(겹치는 창, 다음 단위까지 `more`)과 다른 글을 본다.
  - 그래서 실행 중 검증기(`casework.paragraph_text`, 실행의 색인 조각)는 통과시킨 인용문을 채점기가 "인용문이 그 단락에 없음"으로 센다.
- **영향 범위:**
  - 서비스 기본 청커(structured)와 article-prefix(같은 자리에서 자름)는 결과가 같다.
  - fixed 청커로 돈 실행의 `authorityUse` 인용문 오류와 `gold.analysis.misused`만 부풀려진다.
- **설계 40에서의 처리:**
  - 공유 코드는 바꾸지 않는다.
  - 분석 스크립트가 실행 자신의 색인 조각(조각 위치표 + 코퍼스)으로 다시 검사한 값을 함께 낸다(`logs/smoke.md` ③).
- **고치는 방법(제안):**
  - `Corpus.paragraph`가 실행 설정의 `rag.chunking`을 받아 그 청커로 자르게 한다(`CHUNKERS[name]`).
  - 그리고 `retrieval.chunk_at`과 같이 시작 위치가 정확히 같은 조각을 먼저 찾게 한다.
  - structured 실행의 결과는 그대로여야 한다(`privframe-eval rescore --all --check`).
