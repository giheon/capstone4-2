# 장면과 인물 VLM 연결 검증

로컬 검출 기준선은 `baseline-v2`, 얼굴·몸·번호판 YOLO API 비교 실험은 `service-yolo`를 사용한다. 두 실험 모두 `vlm.prompts=linked-v2`를 선택한다. 모델에게 실제 전달한 장면·인물 관찰이 첫 법률 분석 요청에 어떻게 남는지 확인하는 실험이다. 기존 프로필에서 측정한 법률 판단 점수와 별도로 기록한다.

[영상별 탐지 영상·프롬프트·출력·분석가 첫 메시지](../../data/experiments/video/linked-v2-20261204/verified/README.md) · [2026-12-04 실험 결과 보고서](results-2026-12-04.md)

[YOLO API 재측정 결과와 재실행 조건](results-yolo-2026-12-04.md) · [YOLO 영상별 입력·출력과 첫 메시지](../../data/experiments/video/linked-v2-yolo-20261204/README.md)

보관된 YOLO 응답과 주석으로 보고서를 다시 만드는 명령은 [저장된 결과 재생](results-yolo-2026-12-04.md#저장된-결과-재생)에 있다.

로컬 검출 기준선은 프로젝트 루트에서 아래와 같이 실행한다. 등록된 9개 영상이 기본 대상이다. 새 실험에는 비어 있는 결과 경로를 사용한다. 같은 결과 경로에서 실패한 영상을 다시 실행하면 새 시도 디렉터리에 저장한다.

```sh
RUN=data/experiments/video/linked-v2-replication
.venv/bin/python experiments/linked-v2/run.py "$RUN"
.venv/bin/python experiments/linked-v2/review.py "$RUN"
```

- `dataset.py`는 등록부와 파일 SHA-256을 대조한다. 선택적으로 `dataset.py "$RUN"`으로 기존 프로필의 검출·OCR을 미리 계산하고 진행 중에 `run.py "$RUN" --wait-prepared`를 실행할 수 있다. 동일 SHA 별칭은 한 영상으로 기록한다.
- `run.py`는 실제 서비스 그래프와 모델을 사용한다. 사람의 신원·동의 질문은 미응답으로 진행한다. 동일인 확인은 ‘모름’으로 기록한다. 분석가 첫 호출에서 모델 응답을 받은 순간 측정을 끝낸다.
- `review.py`는 공급자 응답 본문과 채택된 JSON, 통합 관찰의 값, 실제 모델에 전달한 HumanMessage의 해당 값을 단계별로 대조한다. 빈 배열도 센다. 첫 메시지와 분석가 응답은 같은 모델 호출 ID로 연결한다. 영상별 README에서 원본 JPEG, 호출별 요청·응답, 미채택 응답, 매핑 근거, 전체 통합 결과를 열 수 있다.
- 공급자 요청의 이미지 참조는 함께 저장한 JPEG로 복원할 수 있다. 데이터와 요청 원문은 Git 밖의 실행 디렉터리에 두고 실행 당시 소스, 설정, 라이브러리 버전 및 해시를 함께 보존한다.

`recheck.py "$RUN"`은 저장한 영상 모델 응답으로 현재 코드의 인물 선정·병합·매핑·분석가 관찰문을 재계산해 실호출 결과와 대조한다. 모델 재호출은 하지 않는다. 특정 영상을 다시 실측할 때는 `run.py "$RUN" --repeat --ids R02`처럼 지정한다. 요청 JPEG와 공급자 응답을 포함한 이전 시도, 코드 스냅샷, 최신 시도를 각각 보존한다.

첫 분석 메시지 범위의 측정이므로 RAG 검색, 최종 법률 판단, 렌더링에 관한 성능 점수는 산출하지 않는다.
