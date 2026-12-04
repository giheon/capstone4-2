# 번호판과 OCR을 한 검토 대상으로 통합

R04에서는 차량 번호판 한 장이 기존 v3에서 두 항목으로 나뉘었다. 같은 검출 자료로 통합 후에는 14.5초 동안 `plate-1` 하나가 남는다. 실제 서비스에 원본을 다시 올렸을 때도 분석가와 검토 화면이 같은 ID를 받았다. [전후 박스 비교 영상](../../data/experiments/video/plate-ocr-fusion-20261204/verified/videos/R04/comparison.mp4) · [최종 모자이크](../../data/experiments/video/plate-ocr-fusion-20261204/verified/videos/R04/fusion/masked.mp4) · [분석가의 실제 첫 메시지](../../data/experiments/video/plate-ocr-fusion-20261204/verified/http-R04/analyst-first-message.txt)

| R04 측정 | 기존 v3 | 통합 |
|---|---:|---:|
| 번호판 검토 항목 / 별도 글자 항목 | 2 / 0 | 1 / 0 |
| 번호판 주석과 위치가 일치한 곳 | 73/73 | 73/73 |
| 모자이크 영역이 정확히 하나인 원본 프레임 | 423/870 | 870/870 |
| 주석 영역의 95% 이상을 가린 곳 | 71/73 | 72/73 |
| 주석 영역 전체를 가린 곳 | 26/73 | 68/73 |
| 주석 프레임에서 평균 가린 화면 면적 | 4.01% | 4.31% |

위치 일치는 검토 대상 박스와 정답 박스의 IoU가 0.30 이상인 경우다. 가림은 모든 번호판에 모자이크 결정을 주고, 실제 렌더러가 정한 사각형이 정답 영역에서 덮은 픽셀 비율을 측정했다. R04의 새 영상에서 792번 프레임은 92.4%로 가장 낮았다. [주석별 원자료](../../data/experiments/video/plate-ocr-fusion-20261204/verified/videos/R04/fusion/annotations.json) · [같은 시각의 이전·신규 가림 영역](../../data/experiments/video/plate-ocr-fusion-20261204/verified/videos/R04/README.md)

## 판정과 가림

- **번호판만 추적되는 구간**은 기존 검출·후보 확인을 사용한다. **두 모델이 같은 표면을 따라가는 구간**은 한 번호판으로 묶는다. 같은 장면 안에서 실제 판독 시각, 글자가 번호판 안에 들어가는 비율, 박스 크기와 위치가 시간에 따라 함께 변하는지 확인한다. 한 번만 겹치거나 일반 문구이면 전체 프레임 재검출이나 원본 이미지 확인 등 추가 근거가 필요하다.
- **번호판이 드문드문 잡혀도 OCR이 계속 따라간 경우** 앞뒤 검출 조각이 같은 글자 궤적에 대응하면 한 ID를 유지한다. 글자와 번호판을 함께 본 지점에서 상하좌우 여백을 구한다. 중간에는 글자 위치에서 번호판 외곽을 추정하고, 두 외곽이 일치하는 프레임에서는 양쪽이 지지하는 가장자리를 함께 덮는다. 연결 근거가 끊기거나 장면이 바뀌면 그 사이를 임의로 채우지 않는다.
- **OCR만 번호판처럼 읽힌 경우** 차량 검출에 의존하지 않는 전체 프레임 번호판 모델로 일부 시각을 다시 본다. 영상 모델이 실제 번호판인지도 확인한다. 일반 글자로 확인되면 글자로 보존하고, 판별이 어려우면 하나의 ‘번호판 여부 확인’ 항목으로 전달한다. 확정된 번호판의 원 검출·OCR 트랙은 별도로 보존한다. [R04 원천 트랙과 병합 근거](../../data/experiments/video/plate-ocr-fusion-20261204/verified/videos/R04/fusion/candidates.json)

## 검증 범위와 남은 오류

기존 9편과 별도 3편에서 v3의 동일한 YOLO·OCR·인물 그룹 자료로 전후를 비교했다. 실제 VLM 확인은 같은 영상·모델·지시와 동일한 프레임 및 크롭 요청일 때만 저장된 응답을 재사용했다. 번호판 위치 정답이 있는 영상은 아래 4편이다. 다른 8편에서는 두 방식 모두 번호판 검토 항목이 0개였다. [12편 검수 목록](../../data/experiments/video/plate-ocr-fusion-20261204/README.md)

| 영상 | 주석 수 | 위치 일치 · 이전 → 통합 | 한 주석에 여러 검토 ID가 겹침 · 이전 → 통합 |
|---|---:|---:|---:|
| R04 · 차량 근접 촬영 | 73 | 73 → 73 | 7 → 0 |
| S04 · 여러 차량 | 201 | 187 → 188 | 75 → 27 |
| S05 · 도로 주행 | 279 | 274 → 274 | 0 → 0 |
| D01 · 화면에 적힌 번호 | 3 | 0 → 0 | 0 → 0 |

- S04에서 남은 27건 중 26건은 두 항목 모두 차량 API의 번호판 트랙을 포함했다. 1건은 OCR에서 확인한 항목과 API 항목이 겹쳤다. 예를 들어 66번 프레임의 경우 같은 주석 위에 전체 번호판 트랙과 폭이 좁은 별도 번호판 트랙이 남는다. S04·S05에서 서로 다른 번호판 정답이 동시에 있는 105프레임에 대해 하나의 검토 ID가 양쪽 정답과 일치한 사례는 관측되지 않았다. [S04 후보와 주석](../../data/experiments/video/plate-ocr-fusion-20261204/verified/videos/S04/README.md) · [S05 후보와 주석](../../data/experiments/video/plate-ocr-fusion-20261204/verified/videos/S05/README.md)
- R04는 대표 OCR 판독이 `BND 3210`, 정답 기록은 `BNQ 3210`이다. 이번 변경은 대상과 가림 외곽을 통합한다. D01은 화면에 적힌 번호를 일반 글자로 남겨 번호판 위치로 채점하면 0/3이다. [R04 검토 목록](../../data/experiments/video/plate-ocr-fusion-20261204/verified/http-R04/targets.json) · [D01의 실제 시각 확인 응답](../../data/experiments/video/plate-ocr-fusion-20261204/verified/videos/D01/looks.jsonl)
- S05의 OCR 단독 후보 두 개는 같은 이미지 요청을 다시 보냈을 때 시각 모델의 번호판 판정이 바뀌었다. 같은 요청의 실제 응답을 고정해 비교한 이유다. [개발 중 비교와 응답 원문](../../data/experiments/video/plate-ocr-fusion-20261204/trials.md)
- R04의 기록에서 원격 번호판 검출을 **한 번만 남기거나 전부 제거**해도, OCR과 전체 프레임 재검출로 두 경우 모두 번호판 한 항목·위치 일치 73/73이었다. 반대로 OCR을 빼고 떨어져 있는 번호판 트랙 두 개를 모두 넣으면 두 항목으로 남았다. [검출원별 결과](../../data/experiments/video/plate-ocr-fusion-20261204/verified/ablations/R04/comparison.json) · [재검출한 프레임과 좌표](../../data/experiments/video/plate-ocr-fusion-20261204/verified/ablations/R04/whole-frame.json)
- 실제 R04 업로드(HTTP 201)에서 분석가 질문 대기까지 진행했다. 검토 화면의 모자이크 미리보기 요청(HTTP 200)과 따로 저장한 검수용 MP4의 가림 영역을 원본 시각 870개에서 대조했다. 좌표 차이의 최댓값은 반환 자리수에 따른 0.144픽셀이었다. [서비스 기록](../../data/experiments/video/plate-ocr-fusion-20261204/verified/http-R04/result.json) · [좌표 대조](../../data/experiments/video/plate-ocr-fusion-20261204/verified/http-R04/render-check.json)

## 실행과 재현

서비스 기본 프로필은 `service-yolo-local-v2`다. 새 프로필은 v3의 추적 설정을 쓰며 `perception.candidate_check`에서 통합을 선택한다. 팀의 번호판 API와 별도로 전체 프레임 재검출에는 `models/yolo11x_plate-detect.onnx`를 쓴다. 이 가중치가 없으면 확인 실패를 기록하고 사용 가능한 검출과 원본 시각 확인으로 계속한다. [서비스 프로필](../../configs/pipeline/profiles/service-yolo-plate-fusion.yaml) · [소스·설정·가중치 지문](../../data/experiments/video/plate-ocr-fusion-20261204/provenance.json)

```sh
PRIVFRAME_SERVICE_PROFILE=service-yolo-plate-fusion uv run uvicorn privframe.service.app:app
```

다른 경로에 같은 비교를 다시 생성할 때는 저장한 VLM 응답을 선택적으로 재사용할 수 있다. `--reuse-looks`를 생략하면 새로 질의한다. 결과 생성기는 기존 봉인 폴더에 덮어쓰지 않는다.

```sh
run=data/experiments/video/plate-ocr-fusion-rerun
saved=data/experiments/video/plate-ocr-fusion-20261204/verified
study=experiments/yolo-api/local_tracking/plate_fusion_study.py
uv run "$study" --out "$run/verified" --ids R04 --movie --reuse-looks "$saved"
uv run "$study" --out "$run/verified" --ids D01 R01 R02 R03 S01 S02 S03 S04 S05 TUD-Campus TUD-Stadtmitte --reuse-looks "$saved"
uv run "$study" --out "$run/verified" --ids R04 --review-video
uv run "$study" --out "$run/verified" --ids R04 --source-ablation
PRIVFRAME_SERVICE_PROFILE=service-yolo-plate-fusion uv run experiments/yolo-api/http_upload.py data/datasets/privframe-rag-v1/videos/R04.mp4 "$run/verified/http-R04" --expect-profile service-yolo-plate-fusion --expect-single-plate
uv run experiments/yolo-api/local_tracking/plate_fusion_report.py --out "$run"
```
