# YOLO API 전환 후 장면·인물 VLM 재측정 · 2026-12-04

> 개별 영상 기록을 정리했습니다. 기존 본문의 합산 수치는 당시 전체 실험에서 계산한 값입니다.

등록 영상 9편을 얼굴·몸·번호판 YOLO API 및 서버 추적으로 다시 처리하고, 동일한 linked-v2 프롬프트로 분석가 첫 응답까지 기록했다. [영상별 검출 영상·장면/인물 입력·출력·첫 메시지](../../data/experiments/video/linked-v2-yolo-20261204/README.md) · [R02 손님·포스터 실물 대조](../../data/experiments/video/linked-v2-yolo-20261204/R02-poster.md)

| 항목 | 결과 |
| --- | --- |
| 세 YOLO 모델 입력 | 원본 12,512프레임 중 4,478장씩, HTTP 1,692배치, 독립 추적 세션 30개 |
| 영상 정렬 | 검수 MP4 9편의 12,512프레임 전체를 디코딩해 원본 표시 시각과 일치함을 확인 |
| VLM | 장면 9/10개, 인물 37/40개 유효 출력. 재시도 포함 88회 호출 |
| 분석가 | 9/9편에서 첫 응답 수신. 채택 관찰값 1,323/1,323개가 첫 메시지와 일치 |
| 첫 호출 입력 토큰 | 이전 로컬 검출 221,780 → YOLO 222,547 (+767, 9편 합계) |
| 등록 주석과 일치한 박스 | 얼굴 2,056 → 2,180/2,625, 몸 1,726 → 1,752/1,758, 번호판 367 → 475/556 |
| 동일인 얼굴·몸 원그룹 | 두 방식 모두 검출한 공통 주석 1,300개에서 1,235 → 1,111개로 감소 |

R02에서 포스터 왼쪽 얼굴은 단일 트랙으로 이어졌지만 인물 VLM이 이를 실제 손님으로 설명했다. 실제 손님과 직원의 몸도 각각 두 그룹으로 나뉘었다. 공급자의 최종 응답을 채택할 수 없었던 대상은 R01 인물 3, S02 장면 S1 및 인물 6, S04 인물 7이다. 실패한 요청도 원문과 함께 보관했다. [실패 대상과 원기록](../../data/experiments/video/linked-v2-yolo-20261204/README.md#재시도-이후에도-설명을-받지-못한-대상) · [토큰과 증거 비교](../../data/experiments/video/linked-v2-yolo-20261204/evidence-comparison.md)

## 저장된 결과 재생

저장된 검출·분석가 응답으로 검출 검수, 등록 주석 비교, 관찰 전달 검사, 최종 인덱스를 다시 만든다. 새 출력 폴더에 만든 인덱스는 보관된 원자료를 직접 가리킨다. 공급자 응답은 기존 기록을 읽는다.

```sh
.venv/bin/python experiments/linked-v2/replay_yolo_reports.py data/experiments/video/linked-v2-yolo-report-replay
```

## 재실행

검출 준비기는 실행할 디렉터리를 기준으로 전용 캐시를 만든다. 프로젝트 루트에서 비어 있는 새 실험 폴더에 보관된 준비기를 복사한 다음 아래 순서로 실행한다. 실제 서버 및 모델 인증 설정은 서비스와 같다.

```sh
run_dir=data/experiments/video/linked-v2-yolo-replication
mkdir -p "$run_dir/detector"
cp data/experiments/video/linked-v2-yolo-20261204/detector/prepare.py "$run_dir/detector/"
.venv/bin/python "$run_dir/detector/prepare.py" R01 R02 R03 R04 S01 S02 S04 S05
.venv/bin/python experiments/linked-v2/run.py "$run_dir/verified" --profile service-yolo --prepared-from "$run_dir/detector" --wait-prepared
.venv/bin/python experiments/linked-v2/recheck.py "$run_dir/verified"
.venv/bin/python experiments/linked-v2/review.py "$run_dir/verified"
```

같은 원본 SHA·프로필로 준비한 검출·그룹·OCR 파일만 해당 실험의 그래프에 전달한다. 장면·인물 VLM과 분석가 첫 호출은 매번 실행한다. 이 실험에서는 동일인 질문에 ‘모름’, 신원·동의 설문은 미응답을 사용했다. 당시 소스와 실패한 시도도 별도로 보관했다. [코드·설정 스냅샷](../../data/experiments/video/linked-v2-yolo-20261204/verified/provenance.json) · [서버 응답·프레임 검증](../../data/experiments/video/linked-v2-yolo-20261204/detector/README.md)
