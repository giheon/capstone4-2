# 번호판 검출 API 명세 (YOLO11x 파인튜닝 모델)

작성 2026-11-20 · PrivFrame 파이프라인 쪽에서 필요한 입력 · 출력 형식을 정리한 문서입니다. 이 문서만 보고 서버를 만들 수 있게 썼습니다.

## 1. 한눈에

- **무엇**: 팀이 파인튜닝한 번호판 검출 모델(YOLO11x)을 HTTP API로 띄웁니다. 이미지 여러 장을 받아 장마다 번호판 박스를 돌려줍니다.
- **프레임은 클라이언트(PrivFrame 백엔드)가 쪼갭니다.** API는 영상 파일을 받지 않고 **프레임 이미지 묶음**을 받습니다. 이유는 2절에 있습니다.
- **업로드 형식**: `application/json`. 이미지는 JPEG(또는 PNG)를 base64로 넣습니다.
- **상태 없음**: 요청 하나가 독립입니다. 세션, 영상 ID, 프레임 간 추적은 서버에 없습니다. 추적과 후처리는 PrivFrame이 합니다.
- **엔드포인트 3개**

| 메서드 · 경로 | 하는 일 |
|---|---|
| `POST /v1/detect` | 이미지 1~32장 → 장마다 번호판 박스 목록 |
| `GET /v1/model` | 지금 올라와 있는 모델과 설정 (가중치 해시, 입력 크기, 한도) |
| `GET /health` | 살아 있는지, 모델이 올라왔는지 |

- **박스 좌표**: `[x, y, w, h]`. 왼쪽 위 모서리와 크기이고, **보낸 이미지의 픽셀 단위**입니다(원점은 왼쪽 위). 정규화 값(0~1)이나 `x1,y1,x2,y2`, 중심 좌표가 아닙니다.

## 2. 누가 어떻게 부르나

PrivFrame은 영상 하나를 받아 사람 얼굴과 번호판을 찾아 가리는 파이프라인입니다. 지금은 이 모델을 로컬 CPU에서 돌리는데 프레임당 0.4~0.7초가 걸려(99초 영상에 9분), GPU 서버의 API로 옮기려는 것입니다.

**호출 흐름**

1. PrivFrame이 영상을 직접 디코딩하고, 분석 간격(기본 초당 12장)으로 프레임을 고릅니다.
2. 고른 프레임을 줄여서(기본: 짧은 변 640px) JPEG으로 만들고, 16~32장씩 묶어 `POST /v1/detect`를 순서대로 부릅니다.
3. 돌려받은 박스를 자기 프레임 번호에 붙여 추적하고 가립니다.
4. 결과 영상을 만든 뒤 검증 단계에서 같은 API를 한 번 더 부릅니다(가린 영역 안에서 번호판이 아직 검출되는지 확인. 이때의 점수 하한은 0.25).

**프레임을 서버가 아니라 클라이언트가 쪼개는 이유**

- 박스는 PrivFrame이 가진 프레임 번호 · 시각 표와 정확히 맞아야 합니다. 서버가 영상을 따로 디코딩하면 가변 프레임레이트, 회전 정보, 디코더 차이로 프레임 번호가 어긋날 수 있고, 어긋나면 엉뚱한 프레임을 가리게 됩니다.
- 보내는 양이 훨씬 적습니다. 원본(4K 17초 영상이 33MB)이 아니라 줄인 프레임 중 일부만 보냅니다.
- 같은 엔드포인트를 영상 처리, 결과 검증, 프레임 한 장짜리 점검에 그대로 씁니다.
- 서버가 영상 파일을 저장하거나 관리할 일이 없습니다.

**분량** (지금 다루는 영상 8개 기준)

| 항목 | 값 |
|---|---|
| 한 번에 처리하는 영상 | 1개 (동시에 많아야 2개) |
| 영상 길이 | 14.5~99초 |
| 원본 해상도 | 대부분 1920×1080, 일부 3840×2160 |
| 영상 하나에서 보내는 프레임 수 | 174~1,188장 (길이 × 초당 12장. 설정에 따라 초당 5~30장) |
| 보내는 프레임의 크기 | 보통 1138×640 (짧은 변 640px). 설정에 따라 짧은 변 360~1080px. 검출기만 따로 점검할 때는 원본 해상도(최대 3840×2160)로 보내기도 함 |
| 프레임 한 장의 JPEG 크기 | 약 60~200KB (4K 원본이면 1~2MB) |
| 요청 하나 | 이미지 16~32장, JSON 본문 약 2~8MB |
| 영상 하나의 요청 수 | 약 6~75번 (+ 검증 때 가린 영역이 있는 프레임만큼 한 번 더, 같은 크기) |

## 3. 모델

| 항목 | 값 |
|---|---|
| 모델 | YOLO11x를 번호판 데이터(Roboflow 병합, 흐림 증강)로 파인튜닝한 것 |
| 공개 위치 | `huggingface.co/yojun313/yolo11x-car-plate-detection` |
| 가중치 파일 | `yolo11x_plate-detect.pt` (114MB) |
| 가중치 SHA-256 | `a36c308fa8469b4fc26a54db1230f665f8de3290012a11bae81893877e145aee` (PrivFrame이 받아 둔 파일의 값. 같은 파일인지 확인용) |
| 클래스 | 1개: `0 = License_Plate` |
| 팀 자체 시험 (13,053장, IoU 0.5) | 정밀도 0.973 · 재현율 0.990 |
| 라이선스 | AGPL-3.0 (Ultralytics로 학습한 가중치) |

**추론 설정** (PrivFrame이 이 모델을 측정한 조건입니다. 결과가 같아야 하므로 그대로 맞춰 주세요)

| 항목 | 값 | 설명 |
|---|---|---|
| 입력 크기 `imgsz` | 1024 | 이미지의 **긴 변**을 1024로 맞추고 비율을 유지합니다 |
| 여백 (letterbox) | 가로 · 세로를 32의 배수로 올림, 회색(114)으로 채움 | Ultralytics `predict`의 기본 동작과 같습니다 |
| 색 | RGB, 0~1 | |
| 점수 하한 `conf` | 0.2 (요청의 `min_score`로 바꿀 수 있음) | PrivFrame이 0.25~0.3에서 다시 거르므로 **낮은 점수의 박스도 돌려줘야 합니다** |
| NMS IoU | 0.5 | 겹친 박스를 하나로 |
| 이미지당 최대 박스 | 300 | |
| TTA(augment) | 끔 | |

Ultralytics로 띄운다면 다음과 같습니다.

```python
results = model.predict(images, imgsz=1024, conf=min_score, iou=0.5, max_det=300, augment=False, verbose=False)
```

**서버에서 하지 않는 것**: 박스 모양 · 크기로 거르기, 프레임 사이의 추적이나 보간, 번호판 글자 읽기(OCR), 이미지 저장. 모델이 낸 박스를 NMS까지만 해서 그대로 돌려줍니다.

## 4. 엔드포인트

### 4.1 `POST /v1/detect`

**요청** (`Content-Type: application/json`)

```json
{
  "images": [
    {"id": "f000120", "data": "<JPEG 바이트의 base64>"},
    {"id": "f000123", "data": "<JPEG 바이트의 base64>"}
  ],
  "options": {"min_score": 0.2, "iou": 0.5, "imgsz": 1024}
}
```

| 필드 | 필수 | 설명 |
|---|---|---|
| `images` | O | 1~32개 |
| `images[].id` | O | 클라이언트가 붙이는 이름(프레임 번호 등). 요청 안에서 겹치지 않는 문자열, 64자 이하. 서버는 뜻을 해석하지 않고 그대로 돌려줍니다 |
| `images[].data` | O | JPEG 또는 PNG 파일 바이트의 표준 base64. `data:image/jpeg;base64,` 같은 머리말 없이 |
| `options` | – | 없으면 전부 기본값 |
| `options.min_score` | – | 이 점수 이상의 박스만 돌려줌. 기본 0.2, 범위 0.01~1 |
| `options.iou` | – | NMS IoU. 기본 0.5, 범위 0.1~0.9 |
| `options.imgsz` | – | 입력 크기(긴 변). 기본 1024. 32의 배수, 320~1920 |

요청 JSON Schema:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "DetectRequest",
  "type": "object",
  "additionalProperties": false,
  "required": ["images"],
  "properties": {
    "images": {
      "type": "array",
      "minItems": 1,
      "maxItems": 32,
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": ["id", "data"],
        "properties": {
          "id": {"type": "string", "minLength": 1, "maxLength": 64},
          "data": {"type": "string", "contentEncoding": "base64", "description": "JPEG 또는 PNG 파일 바이트"}
        }
      }
    },
    "options": {
      "type": "object",
      "additionalProperties": false,
      "properties": {
        "min_score": {"type": "number", "minimum": 0.01, "maximum": 1, "default": 0.2},
        "iou": {"type": "number", "minimum": 0.1, "maximum": 0.9, "default": 0.5},
        "imgsz": {"type": "integer", "minimum": 320, "maximum": 1920, "multipleOf": 32, "default": 1024}
      }
    }
  }
}
```

**응답** (`200 OK`, `application/json`)

```json
{
  "model": {"id": "yolo11x-plate-ft", "weights_sha256": "a36c308f…145aee", "imgsz": 1024},
  "results": [
    {
      "id": "f000120",
      "width": 1138,
      "height": 640,
      "detections": [
        {"box": [412.5, 301.0, 96.2, 31.8], "score": 0.913, "class_id": 0, "class_name": "License_Plate"},
        {"box": [880.1, 322.4, 41.0, 14.6], "score": 0.274, "class_id": 0, "class_name": "License_Plate"}
      ]
    },
    {"id": "f000123", "width": 1138, "height": 640, "detections": []}
  ],
  "timing_ms": {"total": 412.3, "inference": 371.0}
}
```

지켜야 하는 규칙:

1. `results`는 요청의 `images`와 **길이와 순서가 같고**, 항목마다 요청의 `id`를 그대로 돌려줍니다.
2. `box`는 `[x, y, w, h]`입니다. `x, y`는 박스의 왼쪽 위 모서리, `w, h`는 너비와 높이입니다. 단위는 **디코딩한 그 이미지의 픽셀**이고 원점은 왼쪽 위입니다. 모델 입력 크기(1024)의 좌표가 아니라 원래 이미지 크기로 되돌린 값이어야 합니다. 소수로 돌려주고, 이미지 밖으로 나가지 않게 자릅니다.
3. `width`, `height`는 서버가 디코딩한 이미지의 크기입니다(클라이언트가 좌표 기준을 확인하는 데 씁니다).
4. `detections`는 점수가 높은 순서입니다. 찾은 것이 없으면 빈 배열입니다(`null`이나 필드 생략이 아님).
5. `score`는 0~1입니다.
6. 이미지 하나라도 읽을 수 없으면 요청 전체를 `400`으로 돌려줍니다(5절). 일부만 성공한 응답은 만들지 않습니다.
7. 같은 요청에는 같은 응답을 냅니다(무작위 요소 없음).

응답 JSON Schema:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "DetectResponse",
  "type": "object",
  "required": ["model", "results"],
  "properties": {
    "model": {
      "type": "object",
      "required": ["id", "weights_sha256", "imgsz"],
      "properties": {
        "id": {"type": "string"},
        "weights_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
        "imgsz": {"type": "integer"}
      }
    },
    "results": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["id", "width", "height", "detections"],
        "properties": {
          "id": {"type": "string"},
          "width": {"type": "integer", "minimum": 1},
          "height": {"type": "integer", "minimum": 1},
          "detections": {
            "type": "array",
            "items": {
              "type": "object",
              "required": ["box", "score", "class_id", "class_name"],
              "properties": {
                "box": {
                  "type": "array",
                  "description": "[x, y, w, h] 보낸 이미지의 픽셀, 원점 왼쪽 위",
                  "prefixItems": [{"type": "number", "minimum": 0}, {"type": "number", "minimum": 0}, {"type": "number", "exclusiveMinimum": 0}, {"type": "number", "exclusiveMinimum": 0}],
                  "minItems": 4,
                  "maxItems": 4
                },
                "score": {"type": "number", "minimum": 0, "maximum": 1},
                "class_id": {"type": "integer", "const": 0},
                "class_name": {"type": "string", "const": "License_Plate"}
              }
            }
          }
        }
      }
    },
    "timing_ms": {
      "type": "object",
      "properties": {"total": {"type": "number"}, "inference": {"type": "number"}}
    }
  }
}
```

호출 예:

```bash
curl -s -X POST "$BASE_URL/v1/detect" \
  -H "Authorization: Bearer $API_KEY" -H "Content-Type: application/json" \
  -d "{\"images\": [{\"id\": \"test\", \"data\": \"$(base64 < frame.jpg | tr -d '\n')\"}]}"
```

### 4.2 `GET /v1/model`

PrivFrame은 실행마다 어떤 모델로 처리했는지를 기록합니다. 가중치나 설정이 바뀌면 이 응답이 달라져야 합니다.

```json
{
  "id": "yolo11x-plate-ft",
  "source": "huggingface.co/yojun313/yolo11x-car-plate-detection",
  "weights_file": "yolo11x_plate-detect.pt",
  "weights_sha256": "a36c308fa8469b4fc26a54db1230f665f8de3290012a11bae81893877e145aee",
  "classes": {"0": "License_Plate"},
  "defaults": {"imgsz": 1024, "min_score": 0.2, "iou": 0.5, "max_det": 300},
  "limits": {"max_images": 32, "max_request_bytes": 33554432, "max_image_side": 4096},
  "runtime": {"framework": "ultralytics 8.x", "device": "cuda:0", "precision": "fp32"},
  "server_version": "1.0.0"
}
```

| 필드 | 설명 |
|---|---|
| `weights_sha256` | 서버가 올린 가중치 파일의 SHA-256. 서버 시작 때 계산합니다 |
| `limits` | 서버가 실제로 적용하는 한도. 클라이언트가 묶음 크기를 여기에 맞춥니다 |
| `runtime.precision` | `fp32` 또는 `fp16`. 반정밀도를 쓰면 점수가 조금 달라지므로 적어 주세요 |

### 4.3 `GET /health`

```json
{"status": "ok", "model_loaded": true}
```

모델을 올리는 중이면 `503`과 `{"status": "loading", "model_loaded": false}`를 돌려줍니다. 인증 없이 부를 수 있어도 됩니다.

## 5. 오류

오류는 모두 같은 꼴의 JSON으로 돌려줍니다.

```json
{"error": {"code": "invalid_image", "message": "이미지를 읽을 수 없습니다.", "details": {"id": "f000123"}}}
```

| HTTP | `code` | 언제 |
|---|---|---|
| 400 | `invalid_request` | JSON이 아니거나 필수 필드가 없거나 값이 범위를 벗어남, `id`가 겹침 |
| 400 | `invalid_image` | base64를 풀 수 없거나 이미지로 읽을 수 없음, 한 변이 한도보다 큼. `details.id`에 어느 이미지인지 |
| 401 | `unauthorized` | 키가 없거나 틀림 |
| 413 | `too_large` | 이미지가 32장보다 많거나 본문이 한도보다 큼 |
| 503 | `model_not_ready` | 모델을 올리는 중이거나 잠시 처리할 수 없음. 가능하면 `Retry-After` 헤더 |
| 500 | `internal` | 그 밖의 서버 오류 |

오류 JSON Schema:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "ErrorResponse",
  "type": "object",
  "required": ["error"],
  "properties": {
    "error": {
      "type": "object",
      "required": ["code", "message"],
      "properties": {
        "code": {"enum": ["invalid_request", "invalid_image", "unauthorized", "too_large", "model_not_ready", "internal"]},
        "message": {"type": "string"},
        "details": {"type": "object"}
      }
    }
  }
}
```

클라이언트는 `503`과 시간 초과에 두 번까지 다시 보냅니다. 요청이 상태를 바꾸지 않으므로 다시 보내도 안전해야 합니다.

## 6. 한도와 성능

| 항목 | 값 |
|---|---|
| 요청당 이미지 | 최대 32장 |
| 요청 본문 | 최대 32MB |
| 이미지 한 변 | 최대 4096px |
| 동시 요청 | 2개까지는 실패 없이 처리 (줄을 세워도 됨). 넘치면 `503` |
| 목표 속도 | 1138×640 이미지 32장 묶음을 2초 안에 (장당 약 60ms 이하). 지금 CPU는 장당 400~700ms |
| 응답 시간 상한 | 요청 하나에 30초. 클라이언트의 대기 시간은 60초 |
| 모델 올리기 | 서버를 시작할 때 올립니다. 첫 요청에서 올리지 않습니다 |

묶음 안의 이미지는 한꺼번에 추론해 주세요(배치). 한 요청의 이미지는 보통 크기가 모두 같습니다.

## 7. 보안과 개인정보

- 프레임에는 사람 얼굴과 번호판이 그대로 들어 있습니다. **받은 이미지를 디스크에 저장하지 않고, 로그에 이미지나 base64를 남기지 않습니다.** 로그에는 요청 수, 이미지 수, 걸린 시간, 박스 수 정도만 남깁니다.
- 인증: `Authorization: Bearer <키>` 헤더. 키는 서버의 환경 변수로 받습니다. 외부에서 닿는 주소라면 HTTPS로 엽니다. 내부망에서만 쓴다면 그렇게 알려 주세요.
- CORS는 필요 없습니다. 브라우저가 아니라 PrivFrame 백엔드(Python)가 부릅니다.

## 8. 확인 방법

서버가 뜨면 PrivFrame 쪽에서 다음을 확인합니다.

| # | 확인 | 기대 |
|---|---|---|
| 1 | `GET /health` | `200`, `model_loaded: true` |
| 2 | `GET /v1/model` | `weights_sha256`이 3절의 값과 같음, `classes`가 `{"0": "License_Plate"}` |
| 3 | 번호판이 있는 프레임 한 장 | 박스가 1개 이상이고, PrivFrame의 로컬 실행(같은 가중치, `imgsz` 1024) 결과와 박스 IoU 0.9 이상 · 점수 차 0.03 이하 |
| 4 | 같은 프레임을 1138×640과 1920×1080으로 각각 보냄 | 박스 좌표가 각 이미지의 크기에 맞게 나옴 (좌표를 원래 크기로 되돌리는지 확인) |
| 5 | 번호판이 없는 프레임 | `detections: []` |
| 6 | 이미지 32장 묶음 | `results`가 32개이고 순서와 `id`가 요청과 같음 |
| 7 | 깨진 base64 한 장을 섞어 보냄 | `400 invalid_image`, `details.id`가 그 이미지 |
| 8 | 이미지 33장 | `413 too_large` |
| 9 | `min_score` 0.2와 0.8 | 0.8일 때 점수 0.8 미만의 박스가 없음 |
| 10 | 같은 요청을 두 번 | 응답의 박스와 점수가 같음 |

## 9. 서버가 준비되면 알려 주실 것

- 기본 주소(`BASE_URL`)와 API 키를 전달하는 방법
- 내부망 전용인지, 외부에서 닿는지
- GPU 종류와 실제로 적용한 한도(`GET /v1/model`의 `limits`와 같게)
- `fp16`을 쓰는지

## 10. 이번 범위가 아닌 것

- 영상 파일을 받는 엔드포인트 (2절의 이유로 만들지 않습니다)
- 번호판 글자 인식, 얼굴 · 사람 검출 (다른 모델이 맡습니다)
- 결과를 저장하거나 나중에 조회하는 기능
