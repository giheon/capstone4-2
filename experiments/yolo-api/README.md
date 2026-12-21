# 얼굴·전신·번호판 YOLO 서비스 검수

> 개별 영상 기록을 정리했습니다. 기존 본문의 합산 수치는 당시 전체 실험에서 계산한 값입니다.

현재 일반 업로드는 로컬 추적·인물 그룹핑 v3, 적응형 RapidOCR(읽힌 값 모두 보존), 번호판·OCR 통합과 장면·인물 독립 관찰 V3(사용자가 고친 필드, 인물은 상자 친 크롭만, ADR-0025)를 함께 사용하고, 분석가는 작업 규칙 m2a로 돌며, 법률 검색 임베딩은 KURE-v3이고, 출력 재식별 검사는 끈다(ADR-0026). [현재 서비스 프로필](../../configs/pipeline/profiles/service-yolo-plate-fusion-v9.yaml) · [일반 업로드 기본값](../../configs/pipeline/service.yaml)

[영상 폴더 재배치 전후 회귀 검증](../../data/experiments/video/video-module-layout-20261204/README.md) · [재생성한 R04 가림 영상](../../data/experiments/video/video-module-layout-20261204/R04/masked.mp4)

[번호판·OCR 한 대상 처리 · 검증과 재현 방법](results-plate-ocr-fusion-2026-12-04.md) · [R04 전후 박스 비교 영상](../../data/experiments/video/plate-ocr-fusion-20261204/verified/videos/R04/comparison.mp4) · [영상별 결과](../../data/experiments/video/plate-ocr-fusion-20261204/README.md)

[로컬 추적 v3 후보 · 밀착과 인물 교차 비교](results-local-tracking-v3-2026-12-04.md) · [기존 9편·별도 3편 검출 영상](../../data/experiments/video/local-tracking-v3-20261204/README.md)

[로컬 추적 v2 최종 검수와 재현 방법](results-local-tracking-v2-validation-2026-12-04.md) · [최종 검수 MP4·원응답](../../data/experiments/video/local-tracking-v2-validation-20261204/README.md) · [기존 로컬 추적 v2 실험](../../data/experiments/video/local-tracking-v2-20261204/README.md)

[영상 9편과 영상별 검수 결과](../../data/experiments/video/yolo-api-20261204/README.md) · [검출률·그룹 오류·서비스 출력 비교](results-2026-12-04.md) · [등록 정답과 대조한 결과](../../data/experiments/video/yolo-api-20261204/gold-track-summary.json)

서버 추적 ON 기준 실험에 사용한 프로필은 [service-yolo](../../configs/pipeline/profiles/service-yolo.yaml)다. `PLATE_API_URL`과 `PLATE_API_KEY`는 세 모델이 공유하는 백엔드 설정이다. 이전 로컬 검출 실험은 `baseline-v2`를 명시해 재현할 수 있다.

| 단계 | 검수 내용 |
|---|---|
| 업로드와 전송 | 데이터셋 등록 SHA-256을 확인하고 서비스에 multipart로 업로드한다. 새 케이스에서 장면별 약 12fps로 선택된 축소 프레임을 PNG로 인코딩한다. 세 서버 응답의 ID·원본 프레임 번호·영상 크기·모델 지문과 입력 PNG 해시를 검증한다. |
| 추적과 복원 | 각 장면·검출기마다 새 서버 세션을 만들고 요청 간 동일 세션을 유지한다. 서버 ID, 채택·제외한 검출, 보간점을 캡스톤 T번호까지 추적한다. 원본 가로·세로 좌표와 표시 시각, 인물 그룹 소속을 대조한다. |
| 화면과 동영상 | 서비스 미리보기의 프레임·처리 영역을 조회한다. 각 검수 MP4는 원본 해상도와 표시 시각을 사용한다. 실선은 직접 검출, 점선은 트랙 내부 보간이다. 검출 검수본은 무음이다. |
| 영상 정답 | 데이터셋 규칙인 IoU ≥ 0.3을 사용한다. 같은 종류의 채택 트랙이 같은 원본 프레임에서 표시되는지 보간을 포함해 검사한다. 각 정답 상자의 일치 여부와 가장 가까운 T번호를 기록한다. 얼굴·전신이 함께 주석된 사람은 프레임·종류별 일대일 매칭 후 두 트랙의 그룹이 같은지도 센다. |

기존 로컬 검출과의 비교는 같은 원본 SHA를 가진 [이전 실행의 검출·그룹 결과](../../data/experiments/video/linked-v2-20261204/_prepare)를 같은 코드로 다시 채점한 값이다. 표본 간 보간 위치는 기존 캡스톤과 같이 두 관측의 프레임 순번을 기준으로 계산한다. 프레임 표시 시각을 정확히 보존한 영상에서도 빠른 움직임과 가림은 위치 오차를 만들 수 있다. [로컬 기준선 점수](../../data/experiments/video/yolo-api-20261204/baseline-track-summary.json)

### 서버 추적 OFF · 캡스톤 로컬 추적 실험

얼굴·몸·번호판의 동일 입력 PNG를 세 검출 API에 다시 보내되 `track`을 생략했다. 새 HTTP 원응답의 프레임·클래스·점수·박스와 모델 지문을 보관한 뒤 서비스의 로컬 BoT-SORT, 트랙 필터·보간, SFace 및 얼굴·몸 연결을 적용했다. 이 실험 당시의 서비스 기본값은 서버 추적이었다. [결과·영상별 검수](../../data/experiments/video/yolo-api-tracking-off-20261204/README.md) · [R02 포스터와 실제 인물](../../data/experiments/video/yolo-api-tracking-off-20261204/R02-review.md) · [실험 요약](results-tracking-off-2026-12-04.md)

이 비교는 `data/experiments/video/linked-v2-yolo-20261204/detector/_prepare`의 서버 추적 ON 프레임·모델 지문을 기준으로 한다. 아래는 프로젝트 루트와 새 결과 디렉터리를 기준으로 한 순서다. 검출이 끝난 각 배치의 실제 응답을 보관하며, 중단된 같은 실험은 이 배치들부터 이어갈 수 있다. 영상별 첫 분석가 응답을 받은 후에는 오프라인 검수와 주석 대조를 실행한다.

```sh
run_dir=data/experiments/video/yolo-api-tracking-off-replication
.venv/bin/python experiments/yolo-api/tracking_off.py "$run_dir"
.venv/bin/python experiments/yolo-api/tracking_off_graph.py "$run_dir"
.venv/bin/python experiments/yolo-api/tracking_off_review.py "$run_dir" --wait
.venv/bin/python experiments/linked-v2/recheck.py "$run_dir/verified"
.venv/bin/python experiments/linked-v2/review.py "$run_dir/verified"
.venv/bin/python experiments/yolo-api/tracking_off_index.py "$run_dir"
```

### 추가 입력

| 입력 | 결과 |
|---|---|
| 매장 R01과 차량 R04의 11초 구간, 90° 회전·가변 표시 간격·장면 전환 | [검출 영상](../../data/experiments/video/yolo-api-20261204/probes/rotated-vfr/detections.mp4) · [정답 대조](../../data/experiments/video/yolo-api-20261204/probes/rotated-vfr/validation.json) |
| 같은 조건에서 차량 R04의 맨 앞 구간 사용 | [검출 영상](../../data/experiments/video/yolo-api-20261204/probes/rotated-vfr-early/detections.mp4) · [채택·탈락한 서버 트랙](../../data/experiments/video/yolo-api-20261204/probes/rotated-vfr-early/yolo/track-map.json) |

### 재실행

저장소 루트에서 새 결과 폴더를 지정한다. 실제 모델을 호출하므로 각 서비스의 인증 설정이 필요하다. `run.py`는 R01을 검토·렌더 단계까지 진행하고 나머지 등록 영상은 영상 정보 추출 후 종료한다.

```sh
run_dir=data/experiments/video/yolo-api-new
PRIVFRAME_SERVICE_PROFILE=service-yolo .venv/bin/python experiments/yolo-api/run.py "$run_dir"
.venv/bin/python experiments/yolo-api/review.py "$run_dir"
.venv/bin/python experiments/yolo-api/preview.py "$run_dir"
.venv/bin/python experiments/yolo-api/score_tracks.py "$run_dir"
.venv/bin/python experiments/yolo-api/reassemble.py "$run_dir"
.venv/bin/python experiments/yolo-api/rotated_vfr.py prepare --output "$run_dir/probes/rotated-vfr"
.venv/bin/python experiments/yolo-api/rotated_vfr.py check --output "$run_dir/probes/rotated-vfr"
.venv/bin/python experiments/yolo-api/rotated_vfr.py draw --output "$run_dir/probes/rotated-vfr"
.venv/bin/python experiments/yolo-api/index.py "$run_dir" --snapshot
```
