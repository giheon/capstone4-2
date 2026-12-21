# Run Inspector · 유형별 화면 검수

| 실제 실행 | 개편 전 | 개편 후 | 확인할 점 |
|---|---|---|---|
| R01 첫 분석 모델 | [이전](before-model.png) | [현재](after-model.png) | 첫 요청 본문, 종료 사유, 같은 모델 단계의 도구로 이동 |
| R01 법령 검색 | [이전](before-search.png) | [현재](after-search.png) · [모바일](after-mobile.png) | 질의 3개 → 검색 실행 → 반환 문서 14개 → 문서별 본문·인용 |
| R02 인물 VLM | [이전](before-vision.png) | [현재](after-vision.png) | 전송한 이미지 3장, 프레임·시각·트랙, 입력 프롬프트와 채택 결과 |
| R02 실행 개요 | [이전](before-overview.png) | [현재](after-overview.png) | 모델·VLM·도구·검색의 실행 구간을 같은 시간축에서 비교 |

[반환 이벤트](after-return.png) · [도구 메시지](after-tool-message.png) · [검색 순위](after-rank.png) · [사용자 질문·답변](after-questions.png) · [검증 실패](after-validation.png) · [상태 변경](after-state.png)

### 원본 기록과 대조한 항목

- R01 첫 모델 호출의 입력 해시와 전송 직전 보관한 단일 사용자 메시지의 해시가 일치한다. 실행 ID, 노드, 캡처 지점, 첫 호출 여부도 확인한다. 시스템 지시와 도구 정의는 해당 캡처에서 열 수 있다. 같은 실행의 후속 호출은 입력 전문을 독립적으로 확인할 수 있는지 구분한다. [첫 입력](after-model.png) · [후속 호출](after-uncaptured.png)
- R01의 검색 요청, 실행 작업, 반환값을 구분했다. 30번 이벤트는 검색 반환이고 31번은 이를 대화에 기록한 Tool Message다. 같은 도구 작업에 속하고 이름·에이전트·본문이 일치할 때 해당 반환값으로 연결한다. 반환 원문 전문과 질의 배열을 디스크의 이벤트에 대조했다.
- 모델 응답 ID와 도구 요청 ID가 함께 있는 보관 실행에서 실제 모델 → 도구 연결을 확인했다. 원문이 없는 실행에서는 같은 모델 단계에서 기록된 호출을 그 범위로 표시한다. 반환 이후 모델 링크는 동일 에이전트의 측정된 시작 시각으로 고른다. 특정 문서를 읽거나 판단에 사용했는지는 해당 입력 또는 인용 기록에서 별도로 확인한다. [응답 ID로 확인한 ask_user](after-linked-model.png) · [실제 Assistant 응답의 Tool Call 블록](after-response-blocks.png)
- 검색 순위는 각 질의의 벡터·BM25·결합·리랭킹을 분리했다. 등락은 같은 후보의 결합 순위와 리랭킹 순위가 둘 다 있을 때 계산한다. 글자·점수·배열이 축약된 기록은 보관 범위로 표시하고, 검색 반환을 문서로 분리하기 어려우면 원문을 연다.
- 상태 채널에 요약만 보관된 경우 이전 요약과 현재 요약을 나란한 두 행으로 제시한다. 저장되지 않은 상태 객체의 필드 변경을 추정하지 않는다.
- 브라우저 1차 검수 후 같은 단계의 도구 링크를 모델 응답 바로 아래에 배치했고, 반환 이벤트를 선택했을 때 시각·원문·상태가 해당 반환 이벤트를 가리키도록 수정했다. 재생·검색·원문 확대·시간축·근거 탐색은 기존 통합 검수로 확인했다.

### 참고한 화면과 구현

| 참고 자료 | 검토한 요소 | 적용 |
|---|---|---|
| [LangSmith 트레이스](https://docs.langchain.com/langsmith/view-traces) | 대화 흐름, 선택한 실행의 입력·출력, 검색 결과 강조 | 흐름과 메시지 전문을 독립적으로 탐색 |
| [Langfuse 유형](https://langfuse.com/docs/observability/features/observation-types) · [ToolCallCard](https://github.com/langfuse/langfuse/blob/8c2cdc7bff426524d636f3081d38ab3bcb3bf10a/web/src/components/ChatMessages/ToolCallCard.tsx) | 유형별 표식, 도구명·인자 | 트리와 상세의 공통 유형, 인자명과 값의 정렬 |
| [Phoenix의 실제 트레이스](https://arize.com/blog/add-observability-to-your-open-agent-spec-agents-with-arize-phoenix/) · [SpanDetails](https://github.com/Arize-ai/phoenix/blob/36bb7c62e11529ba3da34dd34190d05020f89b7c/js/app/src/pages/trace/SpanDetails.tsx) | 생성·도구·근거의 문맥과 선택 상세 | 법률 문서별 반환·출처·인용 및 검색 순위 |
| [Weave Trace view](https://docs.coreweave.com/products/wandb/weave/guides/tracking/trace-tree) | 선택한 호출의 문맥과 여러 표현 방식 | 호출 선택 유지, 원문 보조 보기 |
| [AgentOps 트리](https://github.com/AgentOps-AI/agentops/blob/main/docs/images/session-tree.png) · [대시보드](https://github.com/AgentOps-AI/agentops/tree/main/app/dashboard) | 에이전트·작업·LLM의 유형과 상세 | 단계·모델·도구의 위계, 사용자 개입의 독립적 표식 |
| [Grafana traces](https://grafana.com/docs/grafana/latest/visualizations/explore/trace-integration/) · [Jaeger UI](https://www.jaegertracing.io/docs/2.23/features/) · [SpanBar](https://github.com/jaegertracing/jaeger-ui/blob/190b9d2d20a6035209b549fc05d78f23e3d2514b/packages/jaeger-ui/src/components/TracePage/TraceTimelineViewer/SpanBar.tsx) | 공통 시간축, 구간과 이벤트의 차이, 원문 속성 펼침 | 유형별 호출 시간축, 원문 접기와 직접 확대 |
| [데이터 시각화 가이드](https://github.com/anthropics/knowledge-work-plugins/blob/cda82fc853026cda5cfac488ea6d931cf5c89859/data/skills/data-visualization/SKILL.md) | 공통 축, 직접 표기, 색 이외의 단서 | 시간축에 유형과 횟수를 병기하고 순위 등락에는 방향과 수치 표시 |

### 재검수

인증된 로컬 팀 서버에서 읽기 전용 Playwright를 실행한다. 스크립트는 보관한 케이스와 비교하고 스크린샷·브라우저 오류·가로 넘침·axe 결과를 저장한다. 신규 캡처를 다른 위치에 저장하려면 `PRIVFRAME_INSPECTOR_OUTPUT`을 지정한다. 자동화된 접근성 검사와 동작 검증을 수행했으며 사용자 대상 탐색 시간 연구는 수행하지 않았다. [상세별 검수 결과](after-checks.json) · [기존 탐색 기능 검수 결과](regression-checks.json)

```sh
cd frontend
node scripts/verify-semantic-inspector.mjs
```
