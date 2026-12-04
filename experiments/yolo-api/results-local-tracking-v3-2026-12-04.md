# 로컬 추적 v3 · 밀착과 인물 교차 검증

얼굴 트랙이 도중에 다른 사람을 따라가면서 이전 얼굴까지 잘못 묶이던 문제를 줄였다. 기존 9편에서 다른 두 사람이 같은 그룹을 공유한 경우는 **8 → 5건**, 같은 사람의 얼굴과 몸이 같은 그룹에 들어간 경우는 **1,346 → 1,373건**이었다. 한 사람이 여러 추적 ID로 나뉘는 횟수는 늘었다. **서비스 기본은 v2**, v3는 검수·선택용 프로필이다. [영상별 v2·v3 검수](../../data/experiments/video/local-tracking-v3-20261204/README.md) · [합산 원자료](../../data/experiments/video/local-tracking-v3-20261204/summary.json)

## 어떤 처리를 바꿨나

- **밀착한 몸**. 같은 프레임에서 강한 박스와 거의 겹치는 약한 박스는 일단 보류한다. 최근 1초에 두 트랙이 적어도 두 프레임에서 서로 다른 박스로 직접 관측됐고, 약한 박스가 아직 배정되지 않은 트랙의 움직임과 맞으면 일대일로 복구한다. 과거에 한 궤적만 보였다면 중복 박스에서 새 사람을 만들지 않는다. 기존 9편에서 몸의 직접 관측 37개가 추가됐고 기존 직접 관측은 모두 보존됐다. 처음부터 붙어 들어온 사람과 검출기가 박스를 하나만 낸 경우에는 이 복구 근거가 없다. [구현](../../backend/src/privframe/core/video/tracking/local_tracking.py) · [밀착·중복·배율·입력 순서 테스트](../../backend/tests/video/test_part_context_tracking.py)
- **얼굴과 몸의 대응**. 같은 프레임에 직접 검출된 얼굴과 몸을 일대일로 대응시킨다. 양쪽에서 다른 후보와 구별되는 대응이 반복되고, 이전과 새 상대가 같은 화면에서 별개로 보인 기록이 있으면 트랙을 나눈다. 먼저 얼굴을 나눈 뒤 그 얼굴 조각으로 몸 트랙도 다시 확인한다. 동시 출현 근거 없이 몸 ID만 교체된 경우는 그대로 이어간다. 전환 시점을 특정하기 어려운 중간 관측은 별도 조각으로 남긴다. 분할 경계는 좌표 보간, 마스킹 범위, 검수 크롭까지 전달한다. [구간 분할](../../backend/src/privframe/core/video/tracking/part_context.py) · [인물 그룹핑](../../backend/src/privframe/core/video/analysis/person/identity.py)
- **OCR**. 기존 위치·문구 연결기를 유지한다. v3는 장면마다 1초 기준으로 반드시 읽고, 약 0.5초의 중간 후보에서 국소 윤곽이 달라지면 추가로 읽는다. 화면의 작은 부분에 새 글자가 생기는 경우도 포함한다. 비용 우선 비교용으로 같은 연결기를 쓰는 고정 1초 후보도 등록했다. [OCR 샘플링](../../backend/src/privframe/core/video/analysis/text_plate/ocr.py) · [선택 가능한 설정](../../configs/pipeline/catalog.yaml)
- **후보 실험**. 얼굴과 몸을 동시에 분할한 첫 후보는 S01에서 경계가 생긴 조각 30개, 같은 얼굴·몸 161/177, 서로 다른 사람의 그룹 공유 4/480이었다. 얼굴을 먼저 검증한 최종안은 각각 16개, 159/177, 4/480이었다. 얼굴 ID가 바뀌었다는 동일한 증거로 몸까지 동시에 나누는 경우를 줄이기 위해 최종안을 골랐다. S01은 개발 사례다. 두 방식 모두 영상명, 정답 ID, 특정 시각을 런타임 조건으로 쓰지 않는다. [첫 후보 결과](../../data/experiments/video/local-tracking-v3-20261204/trials/initial/videos/S01/comparison.json) · [당시 분할 코드](../../data/experiments/video/local-tracking-v3-20261204/trials/initial/part_context.py)

## 기존 9편

| 정답 주석 기준 | v2 | v3 | 비교 분모 |
|---|---:|---:|---:|
| 다른 두 사람의 그룹 공유 오류 | 8 | 5 | 3,220 인물쌍·프레임 |
| 같은 사람 얼굴·몸 그룹 일치 | 1,346 | 1,373 | 1,410 인물·프레임 |
| 한 얼굴 트랙에 섞인 다른 사람의 관측 | 41 | 26 | 공통 얼굴 관측 1,945 |
| 한 몸 트랙에 섞인 다른 사람의 관측 | 36 | 39 | 공통 몸 관측 1,749 |
| 얼굴 위치 일치 | 2,333 | 2,329 | 2,625 |
| 몸 위치 일치 | 1,755 | 1,755 | 1,758 |
| 번호판 위치 일치 | 489 | 489 | 556 |
| OCR 영역 일치 | 303 | 303 | 313 |
| 같은 사람의 연속 주석 사이 얼굴 ID 교체 | 4 | 18 | 두 방식 공통 1,822구간 |
| 같은 사람의 연속 주석 사이 몸 ID 교체 | 31 | 37 | 두 방식 공통 1,643구간 |

그룹 지표는 질문에 답하기 전의 원그룹이다. 41쌍이 같은 사람으로 새로 연결됐고 14쌍은 갈라졌다. 다른 사람의 그룹 공유는 5쌍을 바로잡고 2쌍이 새로 생겼다. 모든 동일인 질문에 `unknown`을 넣는 별도 재생에서도 다른 사람의 그룹 공유는 **12 → 5건**, 같은 사람의 얼굴·몸 연결은 **1,346 → 1,381건**이었다. 실제 사용자 답변은 달라질 수 있다. [원자료와 분모](../../data/experiments/video/local-tracking-v3-20261204/summary.json) · [S02 답변별 이력](../../data/experiments/video/local-tracking-v3-20261204/videos/S02/unknown-answers.json)

- S01 118번에서 가운데 사람의 얼굴 T8과 몸 T5가 v2에서는 각각 `person-14`와 `person-2`였다. v3에서는 둘 다 `person-2`다. [118번 v2](../../data/experiments/video/local-tracking-v3-20261204/videos/S01/v2-f118.jpg) · [118번 v3](../../data/experiments/video/local-tracking-v3-20261204/videos/S01/v3-f118.jpg)
- S01 570번(19초)에서 v2는 오른쪽 사람의 얼굴과 몸을 서로 다른 그룹에 넣었다. v3에서는 오른쪽 사람은 둘 다 `person-5`, 가운데 사람은 둘 다 `person-2`다. 600·660·690번의 P1/P3 그룹 공유도 해소됐다. 반면 330번의 P1/P4, 1710번의 P2/P5는 새 오류다. [같은 프레임 v2](../../data/experiments/video/local-tracking-v3-20261204/videos/S01/v2-f570.jpg) · [v3](../../data/experiments/video/local-tracking-v3-20261204/videos/S01/v3-f570.jpg) · [개선·악화 전체](../../data/experiments/video/local-tracking-v3-20261204/videos/S01/README.md)
- S02에서 감소한 얼굴 위치 4건은 102·576·642·834번이다. v2에서는 각각 100–103, 570–578, 640–643, 833–835번의 직접 관측을 이은 보간 박스가 정답 위치에 있었다. v3는 해당 경계에서 보간을 멈춘다. 직접 검출은 남지만 경계 사이 얼굴의 위치가 빠질 수 있다. 번호판은 v2와 같은 경로를 사용한다. [S02 검수](../../data/experiments/video/local-tracking-v3-20261204/videos/S02/README.md) · [S05 번호판 864·876번](../../data/experiments/video/local-tracking-v3-20261204/videos/S05/README.md)
- ID 혼용은 한 트랙 내 가장 많이 대응된 정답 인물과 다른 관측 수다. ID 교체는 같은 장면에서 같은 대상의 이웃 주석(1.5초 이내)에 서로 다른 트랙 번호가 붙은 경우다. 이전 BoT-SORT 대비 보고서와 이번 v2 대비 보고서의 공통 관측 분모는 서로 다르다. [채점기](local_tracking/measure.py)

## 별도 영상과 OCR

분할·그룹핑 코드와 설정을 고정한 뒤, 이전 9편에서 빠진 S03 및 MOT15의 TUD 보행자 영상 두 편에 세 YOLO API를 실제 호출했다. S03은 아카이브된 1인 검수 초안이다. TUD는 공식 몸 정답을 사용하며 IoU 0.5로 대조했다. 몸 IDF1은 영상 전체에서 하나의 정답 사람을 하나의 예측 몸 ID에 대응시켜 위치 누락과 ID 혼동을 함께 센 값이다. [평가 계획과 소스 해시](../../data/experiments/video/local-tracking-v3-20261204/freeze.json) · [MOT15 원본 배포](https://motchallenge.net/data/MOT15.zip) · [TrackEval 지표 정의](https://github.com/JonathonLuiten/TrackEval/blob/master/trackeval/metrics/identity.py)

| 별도 영상 | 위치 일치 | 몸 IDF1 | 얼굴·몸 그룹 일치 |
|---|---|---|---|
| S03 | 얼굴 41/77, 몸 15/15로 동일 | — | 3 → 3 / 3 |
| TUD-Campus | 몸 326 → 333 / 359 | 64.66% → 65.29% | 6 → 7 / 7 |
| TUD-Stadtmitte | 몸 1,090 → 1,090 / 1,156 | 80.35% → 80.11% | 9 → 9 / 10 |

TUD 두 편의 같은 사람 얼굴·몸은 보조 검수다. 1초마다 원본과 공식 몸 ID만 보고 판별 가능한 얼굴 중심 28개를 추가로 표시했다. 두 방식 모두 얼굴과 몸을 잡은 17개에서 15 → 16개가 바른 그룹이었다. 점 주석은 단일 검수이며 흐리거나 가려진 얼굴을 제외했다. TUD-Campus에서 같은 몸 ID에 섞인 다른 사람의 관측도 9 → 12건으로 늘었다. [얼굴 점 좌표](local_tracking/tud-face-points.csv) · [Campus 점별 결과](../../data/experiments/video/local-tracking-v3-20261204/videos/TUD-Campus/face-point-check.json) · [Stadtmitte 점별 결과](../../data/experiments/video/local-tracking-v3-20261204/videos/TUD-Stadtmitte/face-point-check.json)

| 실제 RapidOCR 비교 | 고정 0.5초(v2) | 화면 변화 감지(v3) | 고정 1초 |
|---|---:|---:|---:|
| 기존 9편 판독 횟수 | 756 | 753 | 384 |
| 채점 가능 OCR 영역 일치 | 303/313 | 303/313 | 303/313 |
| 정지 배경에서 글자가 잠깐 바뀌는 145프레임 영상의 판독 횟수 | 13 | 8 | 7 |
| 9프레임 노출된 EXIT 47에서 위치·문구가 맞은 프레임 | 1/9 | 1/9 | 0/9 |
| 움직이는 동일 간판 두 개의 위치 일치 | 146/146 | 146/146 | 146/146 |

기존 9편의 OCR 정답 영역은 D01과 S05에만 있다. 화면에 움직임이 많으면 중간 판독이 거의 매번 발생했다. 판독 횟수만으로 처리 시간 단축을 추정할 수 없다. 5프레임 동안 샘플 사이에 표시된 GATE 38은 세 방식 모두 놓쳤다. [짧은 노출과 전체 판독 원문](../../data/experiments/video/local-tracking-v3-20261204/probes/brief-sign/results.json) · [움직이는 간판](../../data/experiments/video/local-tracking-v3-20261204/probes/moving-signs/results.json)

## 서비스와 재현

서비스에서 v3를 선택하려면 시작 환경에 `PRIVFRAME_SERVICE_PROFILE=service-yolo-local-v3`를 지정한다. 이 구성의 설정 해시는 `2a14eeae`이며, v2 기본값의 해시는 `43fed782`다. OCR만 고정 1초로 비교하려면 실험실에서 `perception.ocr`를 `rapidocr-spatial-1s`로 선택한다. [v3 프로필](../../configs/pipeline/profiles/service-yolo-local-v3.yaml) · [서비스 기본 설정](../../configs/pipeline/service.yaml)

- 기존 9편은 저장된 실제 원응답과 입력 PNG SHA를 검증해 재생했다. 기존 프로필의 객체 트랙·인물 그룹·OCR이 보존본과 일치했다. 별도 3편은 새 검출 응답을 두 방식에 공통으로 공급했다. v3 검수 영상 12편의 원본 상대 PTS 13,288개를 모두 대조했다. 추가 90도 회전·가변 프레임 영상은 96프레임 모두 시각이 일치했고, 얼굴 16·몸 16·번호판 4개 주석이 맞았다. [영상별 검수](../../data/experiments/video/local-tracking-v3-20261204/README.md) · [회전·가변 PTS](../../data/experiments/video/local-tracking-v3-20261204/rotated-vfr/validation.json)
- D01을 v3 서비스에 실제 업로드해 HTTP 201, 미리보기와 처리 영역 HTTP 200, 분석가 사용자 응답 대기까지 확인했다. 해당 서비스의 객체 트랙·그룹·OCR 전문이 오프라인 재생과 일치했다. 백엔드 및 몸 연결 회귀 테스트 677개가 통과했다. [서비스 상태](../../data/experiments/video/local-tracking-v3-20261204/http-D01/result.json) · [실제 서비스와 재생 대조](../../data/experiments/video/local-tracking-v3-20261204/http-D01/live-replay.json) · [테스트 로그](../../data/experiments/video/local-tracking-v3-20261204/logs/regression-final.log)

저장소 루트에서 기존 원응답·프록시가 있는 상태로 실행한다. 별도 영상의 최초 수집에는 세 YOLO API 설정이 필요하다. MOT15 배포본의 두 시퀀스는 원본 이미지, seqinfo.ini, gt/gt.txt를 포함한다. 아래 예시는 이번에 보관한 공개 입력을 복사한다. [비교 실행기](local_tracking/v3_study.py) · [동일인 응답·외부 주석·고정 1초 검증](local_tracking/v3_checks.py) · [OCR 통제 영상](local_tracking/v3_ocr_probe.py)

```sh
run_dir=$(mktemp -d data/experiments/video/local-tracking-v3-replay.XXXXXX)
scripts=experiments/yolo-api/local_tracking
py=.venv/bin/python
"$py" "$scripts/v3_report.py" --step freeze --out "$run_dir"
cp -R data/experiments/video/local-tracking-v3-20261204/holdout-source "$run_dir/"
"$py" "$scripts/v3_study.py" capture --out "$run_dir" --ids S03 TUD-Campus TUD-Stadtmitte
for step in compare render; do
  "$py" "$scripts/v3_study.py" "$step" --out "$run_dir" --ids D01 R01 R02 R03 R04 S01 S02 S03 S04 S05 TUD-Campus TUD-Stadtmitte
done
"$py" "$scripts/v3_checks.py" answers --out "$run_dir" --ids D01 R01 R02 R03 R04 S01 S02 S03 S04 S05 TUD-Campus TUD-Stadtmitte
"$py" "$scripts/v3_checks.py" ocr-1s --out "$run_dir" --ids D01 R01 R02 R03 R04 S01 S02 S04 S05
for step in face-points body-idf1; do
  "$py" "$scripts/v3_checks.py" "$step" --out "$run_dir" --ids TUD-Campus TUD-Stadtmitte
done
"$py" "$scripts/v3_ocr_probe.py" --out "$run_dir"
for step in prepare check draw; do
  "$py" experiments/yolo-api/rotated_vfr.py "$step" --profile service-yolo-local-v3 --output "$run_dir/rotated-vfr"
done
PRIVFRAME_SERVICE_PROFILE=service-yolo-local-v3 "$py" experiments/yolo-api/http_upload.py data/datasets/dev-sample/videos/D01.mp4 "$run_dir/http-D01" --expect-profile service-yolo-local-v3
mkdir -p "$run_dir/logs"
"$py" -m pytest -q backend/tests experiments/yolo-api/test_body_handover.py > "$run_dir/logs/regression-final.log"
"$py" "$scripts/v3_report.py" --out "$run_dir"
"$py" "$scripts/v3_report.py" --step seal --out "$run_dir"
```
