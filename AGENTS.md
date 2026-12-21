# PrivFrame 협업 기준

- 작업을 시작할 때 대상 브랜치와 upstream을 확인한다. 통합 이행 기간의 개발 기준은 `feat/corpus-selection-m4-1`이다. `main` 전환을 완료하는 PR에서 이 안내를 갱신한다.
- 담당 영역과 공통 설정 변경 순서는 [팀 담당 경계](docs/development/team-module-boundaries.md)를 따른다. 계약 변경은 생산자·소비자가 함께 검토하고 기존 저장 결과의 호환성을 검사한다. 프론트엔드 작업은 [제품](frontend/PRODUCT.md), [디자인](frontend/DESIGN.md), [용어](GLOSSARY.md)를 참고한다.
- 커밋은 독립적으로 검토할 수 있는 변경 단위로 만든다. `fix(video): …`, `eval(rag): …`처럼 유형과 범위를 쓴다. 구현과 회귀 테스트를 함께 두고, 대량 측정 자료는 같은 PR 안에서 별도 커밋으로 구분한다. 공유한 이력과 실험에서 참조한 SHA를 보존한다.
- PR에는 기준 브랜치, 검수 대상, 실행한 검사와 남은 한계를 적는다. 재현 보고·부분 반영은 `Refs #번호`, 이슈의 완료 조건을 충족한 변경은 `Closes #번호`로 연결한다. 전문가 검수와 팀 코드 리뷰 결과는 각각 기록한다.
- 실험은 [기록 관리 규칙](experiments/README.md)에 따라 커밋·데이터·프로필·채점 버전과 명령을 남긴다. 실패·미채택 결과와 과거 점수도 보존한다. 현재 안내는 [문서 색인](docs/README.md), 당시 결정은 설계 이력과 ADR에서 관리한다.
- 공개 커밋에는 공유 가능한 코드·합성 fixture·선별한 측정값만 담는다. 원본 영상·인물 이미지·인증 키·실제 실행 전문·로컬 백업은 Git 밖에 둔다. 팀 제공 원본은 `data/`, 가중치는 `models/`, 로컬 출력은 `output/`을 쓴다. 별도 위치에 받은 자료·개인 IDE 설정은 `.git/info/exclude`로 관리한다. 스테이징은 경로 단위로 하고 실제 diff를 확인한다.
- PR 기본 검사는 [Fixture checks](.github/workflows/fixture-checks.yml)를 따른다. 변경 범위에 따라 관련 검사와 [로컬 검증](README.md)을 추가한다. 실제 모델 호출·민감 영상은 기본 CI에서 제외한다.
- 브랜치 종료, worktree 정리, 실험 기준점 보존, 통합 이행은 [repository-hygiene 스킬](.agents/skills/repository-hygiene/SKILL.md)을 사용한다.
