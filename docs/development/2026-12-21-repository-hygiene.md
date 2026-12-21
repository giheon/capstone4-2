# 저장소 정리와 main 통합 검증

2026-12-21 · 조사 기준은 원격 main `a16a432`, 통합 개발선 `feat/corpus-selection-m4-1`의 `91a4ed4`다. 아래 작업은 공유 이력을 보존하는 방식으로 진행했다.

| 순서 | 작업 | 검증 근거 |
|---|---|---|
| 1 | 설계 46의 임시 worktree 6개를 Git 밖에 백업하고 검증 후 종료 | 체크포인트 6개를 Git bundle로 보존했다. 작업 폴더별 전체 파일, 인덱스 패치, 파일 명세와 체크섬을 저장했다. 6개 모두 새 저장소에 복원해 경로·파일 내용·모드·심볼릭 링크·인덱스 트리·Git 상태가 같은지 검사했다. |
| 2 | 코퍼스 전문가 검수의 범위 복구 | [#11](https://github.com/giheon/capstone4-2/pull/11)은 `86cb12a → 62b01d1` 1커밋·22파일의 Draft다. [이슈 #3](https://github.com/giheon/capstone4-2/issues/3)에서 새 검수본을 연결하고 [#5](https://github.com/giheon/capstone4-2/pull/5)는 원래 본문을 보존한 채 병합 없이 종료했다. 전문가 의견은 대기 중이다. |
| 3 | Windows 검증 보고서의 충돌 해소 | [#10](https://github.com/giheon/capstone4-2/pull/10)의 소스 브랜치에서 실험 목록의 양쪽 항목을 보존했다. `57b3108`에서 PR 차이는 3파일이며 측정 JSON·보고서의 blob은 원래 `eb00faf`와 같다. [#9](https://github.com/giheon/capstone4-2/issues/9)의 코드 결함은 별도로 추적한다. |
| 4 | 기존 main과 미채택 연구에 고정 참조 부여 | 원격 주석 태그 `baseline/main-before-m4-1`은 `a16a432`, `research/chunking-40`은 `60c2489`를 가리킨다. [실험 색인](../../experiments/privframe-rag-v1/README.md)에 당시 Windows 측정 결과와 재현 경로를 연결했다. |
| 5 | 무료 검사와 공개 자료 기준 적용 | [Fixture checks](../../.github/workflows/fixture-checks.yml)는 기존 프로필·코퍼스·계획 테스트 및 프론트 빌드·모의 Inspector 테스트를 실행한다. 실제 입력 영상, 모델 호출, 팀 인증 설정을 사용하지 않는다. 공개 파일과 로컬 산출물 기준은 [AGENTS.md](../../AGENTS.md)에 있다. |

## 작업 폴더 보존 결과

| 작업 폴더 | 추적 파일 변경 | 미추적 파일 | 공개 결과와 같은 경로·내용인 미추적 파일 |
|---|---:|---:|---:|
| answers | 10 | 55 | 54 |
| audit | 10 | 19 | 17 |
| home | 14 | 56 | 54 |
| lab | 25 | 19 | 18 |
| result | 12 | 32 | 27 |
| 최종 검수 | 0 | 1 | 0 |

비교 기준은 공개 설계 46 커밋 `cde7e70` 및 조사 시작점 `91a4ed4`다. 마지막 행은 개발 의존성 폴더로 연결되는 심볼릭 링크다. 복구 도구·전체 명세·고유 자료는 비공개 백업에 있다. 원본을 제거하기 직전에 각 파일과 인덱스를 다시 대조했다. Git 객체 정리는 별도 보류 상태다.

## 브랜치 종료 후보

| 브랜치 | 기술적 확인 | 결정 |
|---|---|---|
| `feat/person-aware-workflow` | [#2](https://github.com/giheon/capstone4-2/pull/2)의 head `c03476e`가 그대로 남아 있다. main과 M4-1 모두에 포함된다. | 종료 후보 |
| `feat/local-tracking-v2` | [#6](https://github.com/giheon/capstone4-2/pull/6)의 head `77d0575`와 원격 태그 `video-local-tracking-v2`가 일치한다. | 종료 후보 |
| `feat/local-tracking-v3` | [#7](https://github.com/giheon/capstone4-2/pull/7)의 head는 `f166d64`다. 이후 21개 커밋을 포함한 현재 끝점 `271566f`까지 M4-1의 조상임을 확인했다. | 종료 후보 |

조사 시점에 세 브랜치를 사용하는 로컬 worktree·열린 PR·공개 팀 포크의 동명 브랜치는 없었다. 다른 컴퓨터의 로컬 작업은 GitHub에서 확인할 수 없다. 팀 사용 여부와 원격 삭제 승인을 분리한다. 검수 PR의 base, 전문가 검수 기준, 연구용 브랜치는 유지한다.

## main 이행 절차

1. 원격 `main` 및 M4-1의 SHA를 고정한다. `git merge-tree --write-tree BASE HEAD`의 결과가 `HEAD^{tree}`와 같은지 확인한다. 이 저장소의 기존 main 트리는 공통 조상 `c03476e`와 동일하므로 이행 결과는 M4-1 전체와 같아야 한다.
2. GitHub에서 실제 통합 대상의 fixture 검사와 충돌 여부를 확인한다. 전문가 검수 #11, Windows 결함 #9, 별도 보관한 실험 40의 상태를 함께 검토한다. M4-1에 포함되지 않은 PR #10은 별도의 통합 대상이다.
3. 승인 시 두 SHA를 다시 확인하고 일반 병합으로 양쪽의 부모 이력을 보존한다. 예상 트리와 병합 결과를 대조한 뒤 개발 기준 안내를 `main`으로 바꾼다. 기존 main의 파일과 이력은 기준 태그에서 열람할 수 있다.
