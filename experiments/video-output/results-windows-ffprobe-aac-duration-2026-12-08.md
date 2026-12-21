# Windows 사용자 영상의 FFprobe 출력 읽기와 AAC 길이 검증

작성 2026-12-08 · 사용자 노트북의 실제 실행·터미널 출력으로 정리한 결함 기록. **코드 수정·채택 전**이다. UTF-8 모드는 같은 파일의 메타데이터를 읽는 우회책으로 확인했고, 검증을 재개한 뒤에도 AAC 길이 기록 차이로 최종 실행은 실패했다.

R01~R04 밖의 영상 1편에서 나온 입력 호환성 사례다. 고정 평가셋의 정확도·성공률에 합산하지 않는다. RAG 검색이나 법률 판단 성능을 측정한 기록도 아니다.

## 1. 목적과 확인할 가설

| 확인할 것 | 가설·질문 | 이번에 확인한 범위 |
|---|---|---|
| 출력 검증 중 `json.loads(None)` | FFprobe 출력의 문자 디코딩 실패가 앞선 원인인가 | CP949 읽기 스레드 오류와 `ffprobe_json()`의 TypeError를 확인. UTF-8 모드로 같은 렌더 파일 조회 성공 |
| UTF-8 모드 적용 후 최종 실패 | 예외가 사라져도 별도의 출력 보존 검사가 실패하는가 | `verify_output`부터 재개해 메타데이터 검사 실패 확인 |
| 오디오·전체 길이 차이 | 실제 패킷 변경인가, 스트림·컨테이너의 길이 표현 차이인가 | 길이 수치와 실패 항목을 확보. 패킷 직접 덤프·청취·끝부분 PCM 대조는 미수행 |

## 2. 실행 조건과 자료의 범위

| 항목 | 기록 |
|---|---|
| 실제 실행 코드 | `fc107de4b78d5904c2e92e6310baab6cf4b1eb93` (`git log -1`로 사용자 확인) |
| 사용자 작업 브랜치 | `feat/rag-local-test` |
| 이 문서의 코드 대조 기준 | `4f89edc5a5dd73bade06a3fc75699526af9eeabb` |
| 두 커밋의 관련 코드 | `video/preprocess/media.py`, `video/output/render.py`, `video/output/verify.py` 본문 동일 |
| 실행 환경 | Windows, uv 관리 Python 3.12. 정확한 Python 패치·FFmpeg·PyAV 버전은 미수집 |
| 프로필 | `service-yolo-plate-fusion-v4`. 실행의 전체 resolved profile·config hash는 미수집 |
| 케이스 | `case_1208121627_391e` |
| 입력 | 고정 평가셋 밖 사용자 영상 1편(번호판·행인 포함). 공개 보고서에서는 파일 이름을 일반화함 |
| 첨부 원본 식별 | 4,569,389 bytes, SHA-256 `1bc50247417b8c8f1e7b843b99fb911701edeba6abf4fd64d8bc2bc22ecd6c9b` |
| 식별의 한계 | 위 해시는 사용자가 첨부한 원본의 값이다. 노트북 `original.mp4`의 해시는 수집하지 않아 두 파일의 바이트 동일성은 미확인 |
| 원본 영상 특성 | 1920×1080, H.264, 345프레임, 영상 time_base `1/60`, 영상 길이 5.75초, AAC 48kHz |
| 렌더 | `libx264`, CRF 16, slow. 노드 기록상 345프레임 중 345프레임 수정, 21.9초 |
| 작업 트리 변경 | 색인 목록 `service-v1.yaml`의 줄바꿈을 CRLF에서 LF로 변환했고 로컬 `retry_verify.py`를 추가했다. 전체 `git diff`는 미수집 |
| 평가·채점 | 정답 주석과 법률 정답셋 없음. 해당 커밋의 제품 출력 검증을 사용했고 기준을 완화하지 않음 |

첨부 원본·스크린샷·전체 백엔드 로그, 케이스의 이벤트·상태·체크포인트는 Git에 포함하지 않는다. 사용자가 제공한 터미널 출력의 핵심 수치와 오류만 [공유용 발췌 JSON](records/2026-12-08-windows-ffprobe-aac-duration.json)에 옮겼다. 이 JSON은 원본 `events.jsonl`이나 `case.json`의 자동 내보내기가 아니다. 개인 사용자 경로는 생략했다.

## 3. 첫 실행: 렌더 완료, 출력 검증에서 예외

| 이벤트 | 결과 |
|---|---|
| `render_original` 종료 | `ok`, `output` 기록. 렌더 파일 생성 |
| 체크포인트 | step 10, 다음 단계 `verify_output` |
| `verify_output` 종료 | `error` |
| 최종 상태 | `FAILED`, 보고서 단계 미실행 |

백엔드의 subprocess 읽기 스레드에서 다음 오류가 발생했다. 영상 목록 조회(`/api/lab/video-sets`, HTTP 500)의 traceback은 `datasets._described → probe → ffprobe_json → json.loads(out)`를 가리킨다. 검증 시점에도 같은 CP949 읽기 오류가 기록됐고, 실행 이벤트의 최종 예외는 아래 TypeError였다.

```text
Exception in thread ... (_readerthread)
UnicodeDecodeError: 'cp949' codec can't decode byte ...: illegal multibyte sequence
TypeError: the JSON object must be str, bytes or bytearray, not NoneType
```

[media.py의 `_run()`과 `ffprobe_json()`](../../backend/src/privframe/core/video/preprocess/media.py)은 `subprocess.run(..., capture_output=True, text=True)`에 인코딩을 지정하지 않고 `done.stdout`을 `json.loads()`로 전달한다. 이번 환경에서는 문자 디코딩이 먼저 실패해 stdout이 `None`으로 남는 흐름과 부합한다. JSON 원문의 문법 오류나 LLM의 JSON 생성 실패로 분류하지 않는다. 어떤 경로·태그의 문자가 디코딩을 촉발했는지는 바이트 위치까지 대조하지 않았다.

## 4. UTF-8 모드와 검증 재개

### 4.1 실제 확인한 우회책

같은 케이스의 렌더 파일을 찾아 다음과 같이 조회했다. 출력 파일 수는 1개였고 `Probe OK`, `streams: 2`가 반환됐다.

```bat
uv run python -X utf8 -c "from pathlib import Path; from privframe.core.video.io import ffprobe_json; root=Path('data/cases/case_1208121627_391e'); files=list(root.rglob('*.privframe.*')); print('Output files:',len(files)); assert files, '렌더 파일을 찾지 못했습니다'; [print('Probe OK:',p.name,'streams:',len(ffprobe_json(p).get('streams',[]))) for p in files]"
```

백엔드도 아래 명령으로 다시 실행했다. 이후 영상 목록 조회가 정상적으로 표시됐다는 사용자 확인을 받았다. HTTP 응답 본문은 이 기록에 첨부하지 않았다.

```bat
uv run python -X utf8 -m uvicorn privframe.service.app:app --host 127.0.0.1 --port 8000
```

이는 프로세스 실행 옵션으로 확인한 우회다. 저장소의 subprocess 처리 코드를 수정한 것은 아니고, 모든 Windows 파일에 대해 해결됐다고 주장하지 않는다.

### 4.2 기존 결과를 재사용한 재검증

백엔드를 중지하고 로컬 복구 스크립트를 UTF-8 모드로 실행했다. 스크립트는 케이스 상태가 `FAILED`, 체크포인트의 `next`가 정확히 `('verify_output',)`인지 확인하고, `case.json`·`events.jsonl`·SQLite 체크포인트를 백업한 뒤 `RunManager._run(case, None, first=False)`로 이어 갔다. 이전 오류 표시만 지웠고 검증 항목이나 임계값은 바꾸지 않았다.

```text
현재 상태: FAILED
다음 단계: ('verify_output',)
백업 완료. 검증부터 이어갑니다.
최종 상태: FAILED
오류: 출력 검증 실패: 메타·챕터·회전·색 정보
```

`retry_verify.py`는 이 케이스에서 사용한 임시 복구 스크립트이며 저장소의 공식 CLI나 일반 복구 기능이 아니다. 기존 서비스의 `/resume`은 `PAUSED`만 허용한다. 이번에는 같은 케이스의 기존 분석·렌더 결과를 사용했으며, 전체 새 실행이나 RAG 재측정을 하지 않았다. 재개 과정의 전체 이벤트·API 호출·비용은 따로 수집하지 않아 0회·무료로 기재하지 않는다.

## 5. 재검증 결과와 길이 차이

저장된 `verification`에서 `verdict == 'fail'`인 항목은 아래 1개였다.

```text
메타·챕터·회전·색 정보
원본: 스트림 2 · 태그 4 · 챕터 0 · 회전 0° · bt709/bt709/tv
출력: 스트림 2 · 태그 5 · 챕터 0 · 회전 0° · bt709/bt709/tv
다른 항목: audio0.duration_ts, format.duration
허용된 차이: format.tags.compatible_brands, format.tags.encoder,
             format.tags.major_brand, format.tags.minor_version, video.tags.encoder
```

이어서 UTF-8 모드의 `ffprobe_json()`으로 원본과 출력을 읽었다.

| 값 | 원본 | 출력 |
|---|---:|---:|
| 영상 코덱 | h264 | h264 |
| 영상 time_base | 1/60 | 1/60 |
| 영상 start_pts / start_time | 0 / 0.000000 | 0 / 0.000000 |
| 영상 duration_ts | 345 | 345 |
| 영상 duration | 5.750000초 | 5.750000초 |
| 영상 nb_frames | 345 | 345 |
| 오디오 코덱 | aac | aac |
| 오디오 time_base | 1/48000 | 1/48000 |
| 오디오 start_pts / start_time | 0 / 0.000000 | 0 / 0.000000 |
| 오디오 duration_ts | 278480 | 276480 |
| 오디오 duration | 5.801667초 | 5.760000초 |
| 오디오 nb_frames | 272 | 272 |
| format.duration | 5.801667초 | 5.760000초 |

출력 오디오 길이 기록은 원본보다 `2000 / 48000 = 1/24초`, 약 **41.7ms** 짧다. 파일 전체 길이도 같은 정도로 줄었다. `nb_frames`가 같다고 실제 오디오 샘플이 같다는 뜻은 아니다.

[verify.py의 `_facts()`와 `_row_meta()`](../../backend/src/privframe/core/video/output/verify.py)는 위 길이 값을 허용 차이 없이 비교한다. 인코더·먹서 태그 차이는 이미 허용 목록에 들어 있어 이번 실패 원인이 아니다. 오디오 framemd5가 실패 목록에 없다는 것은 확인했지만, 그 행의 전체 pass/info 결과와 패킷 덤프를 별도로 확보하지 않았다. 실제 음성 손실·재생 끝부분·싱크 이상 여부, AAC padding이나 edit list의 영향은 **미확인**이다.

[render.py](../../backend/src/privframe/core/video/output/render.py)는 비디오 외 스트림을 원본 패킷으로 복사한다. 길이 차이가 정확히 어느 단계에서 생겼는지, 운영체제·FFmpeg·PyAV 버전에 의존하는지는 추가 조사 대상이다. 이번 기록만으로 검증을 오탐이라고 정하거나 오디오가 잘렸다고 정하지 않는다.

## 6. 재현·후속 검사

동일 파일을 가진 팀원은 원본·렌더 출력 두 경로를 인수로 주어 메타데이터 비교부터 재현할 수 있다. 아래는 경로를 일반화한 조회 명령이며, 이 두 예시 경로 자체를 실행한 기록은 아니다. 영상을 분석·재렌더하거나 외부 모델을 부르지 않는다.

```bat
uv run python -X utf8 -c "import sys,json; from pathlib import Path; from privframe.core.video.io import ffprobe_json; keys=('codec_type','codec_name','time_base','start_pts','start_time','duration_ts','duration','nb_frames'); [print(json.dumps({'file':Path(p).name,'format_duration':d.get('format',{}).get('duration'),'streams':[{k:s.get(k) for k in keys} for s in d.get('streams',[])]},ensure_ascii=False,indent=2)) for p in sys.argv[1:] for d in [ffprobe_json(Path(p))]]" "C:\path\original.mp4" "C:\path\rendered.mp4"
```

원본 영상·렌더·노트북 체크포인트를 공유하지 않은 상태에서는 제3자가 전체 실행을 재현할 수 없다. 수정 담당은 먼저 환경 버전·작업 트리·입력 해시와 전체 검증 행을 확보하고, 공유 가능한 합성 파일로 실패 조건을 최소화한다.

- **인코딩:** CP949 환경에서 비ASCII 파일 경로·메타데이터를 포함한 FFprobe 출력과 읽기 실패를 재현한다. UTF-8 지정 또는 바이트 JSON 해석 등 처리 방식을 비교하고, 실패 시 `None`이 JSON 함수까지 흐르지 않도록 한다.
- **길이 보존:** `_packets()`의 원본·출력 PTS/DTS/duration/size/hash, 마지막 AAC 패킷, stream/format duration, MP4 edit list와 padding을 대조한다. 청취·PCM 샘플 대조는 별도로 기록한다.
- **검증 기준:** 먼저 길이 보존을 고칠 수 있는지 확인한다. 허용 오차가 필요하면 단위·근거·적용 범위를 정하고 실제 패킷 손실·잘림을 여전히 검출하는 회귀 사례를 함께 둔다. 단순히 `duration`을 허용 목록에 추가하지 않는다.
- **기존 검사:** [test_core_render.py](../../backend/tests/video/test_core_render.py)의 `test_vfr_clip_keeps_frames_timestamps_audio_and_tags` 등과 함께 새 입력 조건을 검사한다. 이번 문서 PR에서는 테스트·lint·유료 실행을 새로 돌리지 않았다.

## 7. 담당과 처리 상태

| 작업 | 담당 경계 | 상태·완료 조건 |
|---|---|---|
| FFprobe 출력 해석·실패 처리 | 영상 `video/preprocess/media.py` | 제품 코드 수정 전. Windows 회귀 재현·오류 처리 확인 필요 |
| AAC 길이 기록 보존 | 영상 `video/output/render.py` | 원인 미확정. 끝부분 패킷·타이밍·컨테이너 비교 필요 |
| 길이 비교 기준 | 영상 `video/output/verify.py`, 통합 조율 | 기준 변경 미승인. [ADR-0002](../../docs/adr/0002-render-from-original-stream.md)의 보존 요구와 함께 검토 |
| 실패 케이스 재개 UX/API | 통합 `service/runner.py` | 이번에는 로컬 복구만 수행. 공식 재시도 기능은 별도 범위 |
| RAG 기록 해석 | RAG·분석가 | 출력 실패를 검색 실패로 집계하지 않음. 검색·열람·근거 활용은 별도 원기록으로 평가 |

담당 경계는 [팀 담당 경계와 연동](../../docs/development/team-module-boundaries.md#381-폴더와-담당)을 따른다. 이번 PR은 발견·우회·재검증 수치·미확인 사항을 보존한다. 렌더 수정이나 검증 완화의 채택을 뜻하지 않는다.
