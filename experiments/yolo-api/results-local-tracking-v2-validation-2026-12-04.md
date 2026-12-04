# 로컬 추적 v2 · 최종 검수 · 2026-12-04

최종 검수 산출물의 별도 보관본이다. 실행 당시의 원응답·검출 영상·측정값·코드 스냅샷을 보존했다. 복사한 파일의 지문과 최초 저장 위치를 기록했다. [보관 기록](../../data/experiments/video/local-tracking-v2-validation-20261204/archive.json) · [기존 실험 기록](results-local-tracking-v2-2026-12-04.md)

캡스톤의 기본 업로드 프로필을 `service-yolo-local-v2`로 바꿨다. 얼굴·몸·번호판 API는 검출만 하고, 캡스톤이 각 대상의 ID를 부여한다. OCR 판독과 추적도 로컬에서 실행한다. 검수 영상에서 실선은 직접 관측, 점선은 두 관측 사이의 보간이다. [9편의 새 영상·이전 영상·실제 요청과 응답](../../data/experiments/video/local-tracking-v2-validation-20261204/README.md) · [집계 원본](../../data/experiments/video/local-tracking-v2-validation-20261204/summary.json)

## 같은 원검출로 비교한 결과

| 대상 | 이전 로컬 BoT-SORT·기존 OCR | 새 로컬 추적 | 양쪽이 모두 맞춘 연속 구간에서의 ID 교체 |
|---|---:|---:|---:|
| 얼굴 | 1,814/2,625 (69.1%) | 2,333/2,625 (88.9%) | 15 → 0 / 1,516구간 |
| 몸 | 1,749/1,758 (99.5%) | 1,755/1,758 (99.8%) | 41 → 27 / 1,633구간 |
| 번호판 | 424/556 (76.3%) | 489/556 (87.9%) | 5 → 2 / 395구간 |
| OCR 글자 영역 | 303/313 (96.8%) | 303/313 (96.8%) | 0 → 0 / 82구간 |

위치는 원본의 주석 프레임에서 평가했다. 얼굴·몸·번호판은 예측 박스와 정답의 IoU가 0.3 이상일 때, OCR은 글자 박스들이 정답 영역 면적의 50% 이상을 덮을 때 일치로 센다. ID 교체는 같은 장면·같은 개별 대상의 1.5초 이내 이웃 주석에 두 방식 모두 일대일로 대응한 경우다. 새 방식만 잡은 구간까지 포함하면 새 ID 교체는 얼굴 6/1,827, 몸 31/1,643, 번호판 2/454, OCR 0/86이다. [채점 코드](local_tracking/measure.py)

- **S05 번호판**은 221 → 273건, R04는 24 → 34건이었다. 예전에 빠졌던 S05의 V04는 원본 864번 프레임에서 로컬 트랙 T10의 보간으로 복원됐고 정답과 IoU 0.865였다. [S05 영상](../../data/experiments/video/local-tracking-v2-validation-20261204/videos/S05/detections.mp4) · [864번 프레임 대조](../../data/experiments/video/local-tracking-v2-validation-20261204/videos/S05/focus.json)
- **얼굴과 몸의 원그룹**은 양쪽 모두 검출한 개별 인물·프레임 1,302쌍에서 1,243 → 1,254쌍이 같았다. 38쌍 개선, 27쌍 악화다. R02는 공통 291쌍 모두 일치했다. R02 얼굴 1건은 1,608번 프레임에서 IoU 0.30006 → 0.29858로 기준 바로 아래에 걸렸다. 과거의 95.4%는 당시 실행의 분모로 집계한 수치이며 이 표는 두 방식에 공통인 표본만 사용했다. [R02 주석 대조](../../data/experiments/video/local-tracking-v2-validation-20261204/videos/R02/README.md)
- **군중 속 다른 두 사람이 원그룹을 공유한 오류**는 공통 2,801 인물쌍·프레임에서 3 → 8건으로 늘었다. S01에서 2 → 6건, S02에서 1 → 2건이었다. 예를 들어 S01의 570·600번에서 P1의 몸 T5와 P3의 얼굴 T22가 같은 그룹에 들어갔다. 반면 이전에 최종 `person-11`로 합쳐진 S01의 세 사람은 118번 프레임에서 `person-1·2·3`으로 분리됐고, 동일인 질문에 모두 `unknown`을 넣은 오프라인 재생 후에도 분리됐다. 이 답변 시뮬레이션과 답변 전 원그룹 점수는 따로 기록했다. [S01 118번 검수](../../data/experiments/video/local-tracking-v2-validation-20261204/videos/S01/focus.json) · [S01 오류 프레임·ID](../../data/experiments/video/local-tracking-v2-validation-20261204/videos/S01/group-conflicts.json) · [S02 오류 프레임·ID](../../data/experiments/video/local-tracking-v2-validation-20261204/videos/S02/group-conflicts.json)
- **OCR**은 기존 영상 중 D01·S05에 채점 가능한 영역 주석이 있었다. 판독 간격 1초·0.5초와 기존·신규 연결 규칙 네 조합 모두 303/313이었다. 단일 글자 트랙의 IoU 일대일 일치는 291 → 292, 9편 판독 프레임은 384 → 756이다. 별도 통제 영상은 D01의 실제 ‘하늘 카페’ 간판을 두 위치에서 반대 방향으로 움직여 만들었다. 실제 RapidOCR을 실행한 73프레임에서 두 표지의 위치 일치가 62/146 → 146/146이었다. 정규 영상의 문자 인식률이나 모든 간판의 개선율로 해석할 수 있는 측정은 아니다. [D01 네 조건](../../data/experiments/video/local-tracking-v2-validation-20261204/videos/D01/ocr-ablation.json) · [S05 네 조건](../../data/experiments/video/local-tracking-v2-validation-20261204/videos/S05/ocr-ablation.json) · [통제 영상 이전](../../data/experiments/video/local-tracking-v2-validation-20261204/probes/ocr-two-signs/service-yolo-local-botsort/detections.mp4) · [통제 영상 신규](../../data/experiments/video/local-tracking-v2-validation-20261204/probes/ocr-two-signs/service-yolo-local-v2/detections.mp4)

기존 9편으로 후보를 선택하고 평가했다. 얼굴 ID가 다른 사람으로 이어지는 문제도 남았다. 양쪽이 잡은 얼굴 주석 1,619건에서 각 트랙에 가장 많이 대응한 사람과 다른 사람으로 주석된 관측은 6 → 21건이었다. 이 지표는 한 ID가 여러 사람에 걸쳐 쓰였는지 측정하며, 위 표의 이웃 주석 사이 ID 교체와 별도로 집계한다. 주석 프레임의 얼굴 예측 중 개별 박스와 일대일로 대응하지 않은 수는 332 → 811이다. 전체 사람·글자를 빠짐없이 표시한 정밀도용 주석이나 독립 평가셋이 없어서 이 수에서 오탐률을 산출하기는 어렵다.

두 사례의 같은 시각을 영상에서 직접 추출했다. S01의 이전 영상에는 당시 자동 응답 후의 처리 그룹, 새 영상에는 답변 전의 원그룹이 표시된다. 앞쪽 세 몸은 분리됐지만 가운데 사람의 얼굴 T8은 `person-14`, 몸 T5는 `person-2`로 갈라져 있다. [S01 이전 118번](../../data/experiments/video/local-tracking-v2-validation-20261204/videos/S01/previous-f118.jpg) · [S01 신규 118번](../../data/experiments/video/local-tracking-v2-validation-20261204/videos/S01/current-f118.jpg) · [S05 이전 864번](../../data/experiments/video/local-tracking-v2-validation-20261204/videos/S05/previous-f864.jpg) · [S05 신규 864번](../../data/experiments/video/local-tracking-v2-validation-20261204/videos/S05/current-f864.jpg)

## 구현과 후보 실험

12fps 분석 표본, 장면 경계, 프록시 단변 640, YOLO 모델과 점수 하한을 고정했다. 같은 장면에서 박스의 이동·크기로 다음 위치를 예측하고, 한 프레임에 각 관측이 한 트랙에만 연결되도록 배정한다. 몸은 옷 색상과 중복 박스 억제, 번호판은 그 프레임에 검출된 차 안에서의 상대 위치를 더 쓴다. 서버 차량 배열 순번은 다음 프레임으로 넘기지 않는다. OCR은 문구 유사도·위치·이동을 함께 쓴다. 장면이 바뀌면 추적을 새로 시작하고, 보간에는 원본 표시 시각, 좌표 복원에는 가로·세로 각각의 실제 배율을 적용한다. [객체 추적](../../backend/src/privframe/core/video/tracking/local_tracking.py) · [OCR](../../backend/src/privframe/core/video/analysis/text_plate/ocr.py)

얼굴·몸·번호판 순으로 API 검출 점수 하한은 0.50·0.35·0.30이다. **한 번만 보인 박스**를 그대로 남기는 기준은 0.82·0.85·0.72다. 더 낮은 점수도 0.34초 안에 위치가 맞는 두 번째 관측이 있으면 살린다. 몸은 최소 한 관측이 0.50 이상이어야 한다. 두 번 연결된 트랙은 최대 1초까지 다음 검출을 기다린다. 새 정책의 실제 값은 실행 기록의 `local_policy`에 있다. `live-check.json`의 `signature`는 과거 서버 어댑터의 기준값도 담는 공통 캐시 지문이다. [실행 설정 원본](../../data/experiments/video/local-tracking-v2-validation-20261204/provenance.json)

| 실험 순서 | 바꾼 점 | 몸 ID 교체 / 1,633 | 같은 얼굴·몸 그룹 / 1,302 | 다른 사람 그룹 공유 / 2,801 |
|---|---|---:|---:|---:|
| 이전 로컬 | BoT-SORT와 기존 그룹핑 | 41 | 1,243 | 3 |
| motion-only | 박스 위치·속도와 약한 반복 관측 사용 | 63 | 1,223 | 5 |
| initial | 몸 색상과 번호판의 차량 상대 위치 추가 | 62 | 1,180 | 7 |
| deduplicated | 같은 프레임의 거의 겹치는 검출 정리 | 27 | 1,204 | 9 |
| anchored | 한 몸에서 반복 관측한 얼굴 조각을 연결 | 27 | 1,235 | 7 |
| direct → 서비스 기본값 | 얼굴과 몸이 실제로 함께 관측된 표로 몸을 배정하고, 따로 보이는 몸의 병합을 제한 | 27 | 1,254 | 8 |

최종 후보에는 동일인 질문을 만들 때와 사용자가 답한 뒤 남은 질문을 갱신할 때의 충돌 검사도 들어간다. 이 검사는 원그룹을 만든 뒤 실행한다. 번호판 위치 일치는 움직임만 사용했을 때 487건, 차량 단서를 사용했을 때 489건이었다. 후보별 프레임 대조, 첫 후보의 실제 API 응답과 고정 소스도 남겼다. `trials/initial`에 보존한 첫 실행 파일의 내부 `arm: full`은 그 시점의 전체 후보를 뜻한다. [후보별·영상별 비교](../../data/experiments/video/local-tracking-v2-validation-20261204/trials/README.md) · [보존한 두 후보의 재실행 대조](../../data/experiments/video/local-tracking-v2-validation-20261204/probes/candidate-replay/result.json) · [그룹핑과 동일인 응답 처리](../../backend/src/privframe/core/video/analysis/person/identity.py)

## 어떤 경로를 검증했나

- 등록 원본 9편에서 이전과 동일한 4,478개 PNG를 세 API에 각각 다시 보냈다. 1,692개 배치 모두 서버 추적 요청과 응답 ID가 없었다. 세 모델의 모든 프레임별 원응답이 이전 서버 OFF 실행과 같았고, 이를 오프라인으로 재생해 만든 최종 객체 트랙도 실제 서비스 함수가 만든 트랙과 같았다. OCR은 원본 프록시에서 직접 읽고 이전 OCR 결과도 9편 전부 재생 대조했다. [요청·응답 및 결과](../../data/experiments/video/local-tracking-v2-validation-20261204/README.md)
- 검수 MP4 9편의 전체 12,512프레임에서 원본 상대 표시 시각을 대조했다. 직접 관측점은 실제 입력 이미지의 박스·점수와, 보간점은 소속 장면과 시각을 대조했다. 90° 회전과 가변 프레임 간격을 함께 넣은 96프레임 영상에서도 얼굴 16개·몸 16개·번호판 4개 주석이 일치했다. [회전·가변 프레임 검증](../../data/experiments/video/local-tracking-v2-validation-20261204/probes/rotated-vfr/validation.json)
- 기본 설정의 D01 서비스 업로드는 HTTP 201, 처리 영역·미리보기는 각각 200이었고 법률 분석 후 사용자 응답 대기까지 도달했다. 9편 비교의 대상은 영상 추적·그룹핑이며, D01의 서비스 검증 범위는 응답 대기까지다. 백엔드 테스트 657개가 통과했다. [실제 서비스 응답](../../data/experiments/video/local-tracking-v2-validation-20261204/probes/http-D01-final/result.json) · [회귀 테스트 로그](../../data/experiments/video/local-tracking-v2-validation-20261204/service-regression.log)
- 이전 BoT-SORT 프로필로 9편을 다시 실행해 기존 객체 트랙 390개, 인물 원그룹과 OCR 전체를 대조했다. S02 반복 실행 중 한 결과에서 동일인 질문 57번의 유사도가 0.380 → 0.381로 달라지고 75·76번 질문의 순서가 바뀌었다. 두 질문의 인물쌍·근거 프레임은 같았고, 마지막 재실행에서는 질문 순서와 점수도 일치했다. [S02 최종 대조](../../data/experiments/video/local-tracking-v2-validation-20261204/videos/S02/legacy-replay.json) · [차이가 난 시도의 전문](../../data/experiments/video/local-tracking-v2-validation-20261204/trials/legacy-verification/S02-unequal-groups.json)

## 재현

| 선택할 프로필 | 실행되는 방식 | 설정 해시 |
|---|---|---|
| `service-yolo-local-v2` | 현재 기본값, YOLO 서버 OFF + 로컬 v2 + OCR 0.5초 | `43fed782` |
| `service-yolo-local-botsort` | 이전 YOLO 서버 OFF + 로컬 BoT-SORT + OCR 1초 | `eadaca43` |
| `service-yolo` | 이전 YOLO 서버 추적 ON + OCR 1초 | `3c3a7915` |
| `baseline-v2` | API 교체 전 로컬 검출기 구성 | `6b162a00` |

서비스 시작 시 `PRIVFRAME_SERVICE_PROFILE`에 프로필 ID를 넣으면 이전 구성을 선택할 수 있다. 과거 실험의 세부 오버라이드와 VLM 설정까지 재생할 때는 각 실험의 실행기를 사용한다. 등록 영상, 저장된 프록시·PTS와 이전 stateless 응답 아카이브를 둔 프로젝트 루트에서 아래 순서로 실행한다. `live.py`에는 실제 YOLO 서비스 인증이 필요하다. 결과 경로를 새로 지정하면 원기록을 보존할 수 있다. [이전 실행기](README.md) · [모델·설정·버전·소스 SHA](../../data/experiments/video/local-tracking-v2-validation-20261204/provenance.json) · [측정 당시 소스 스냅샷](../../data/experiments/video/local-tracking-v2-validation-20261204/source.tar.gz)

```sh
run_dir=$(mktemp -d data/experiments/video/local-tracking-v2-replication.XXXXXX)
scripts=experiments/yolo-api/local_tracking
.venv/bin/python "$scripts/inputs.py" --out "$run_dir"
.venv/bin/python "$scripts/live.py" --out "$run_dir/live"
.venv/bin/python "$scripts/replay.py" --out "$run_dir" --legacy-check-only
.venv/bin/python "$scripts/replay.py" --out "$run_dir" --render
.venv/bin/python "$scripts/ocr_ablation.py" --out "$run_dir"
.venv/bin/python "$scripts/ocr_probe.py" --out "$run_dir"
for step in prepare check draw; do
  .venv/bin/python experiments/yolo-api/rotated_vfr.py "$step" --profile service-yolo-local-v2 --output "$run_dir/probes/rotated-vfr"
done
.venv/bin/python experiments/yolo-api/http_upload.py data/datasets/dev-sample/videos/D01.mp4 "$run_dir/probes/http-D01-final" --expect-profile service-yolo-local-v2
.venv/bin/python -m pytest -q backend/tests > "$run_dir/service-regression.log"
.venv/bin/python "$scripts/report.py" --out "$run_dir"
```

중간 후보는 `replay.py --arm <후보> --out "$run_dir"`로 재생한다. 실행기가 `motion-only·initial`에는 보존한 첫 추적기를, `anchored`에는 당시 그룹핑 코드를 자동 선택한다. 원영상·원응답·MP4가 들어 있는 `data/experiments/video`는 로컬 보관 경로다. 후보 소스는 실험 실행기 옆에도 보존했다. [첫 추적기](local_tracking/candidates/initial_tracker.py) · [중간 그룹핑](local_tracking/candidates/anchored_identity.py)
