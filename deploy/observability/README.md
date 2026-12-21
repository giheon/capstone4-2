# 팀 관측 화면 실행

실험실에서 실행과 채점을 수행하고 팀 헤더에서 Langfuse와 Phoenix를 새 탭으로 연다. [설계와 데이터 흐름](../../docs/history/design/47-observability-integration.md) · [검증 화면](../../docs/history/design/47-records/README.md)

## 로컬에서 열기

| 화면 | 주소 | 로컬 검증 계정 |
|---|---|---|
| 인증된 팀 실험실 | [localhost:8047/lab](http://localhost:8047/lab) | `team`, 비밀번호는 `data/observability/deployment/team.password` |
| 합성 실행 검수 | [localhost:8048/lab](http://localhost:8048/lab) | 위와 같은 팀 계정, 이 컴퓨터의 검수 환경 |
| Langfuse | [localhost:3047](http://localhost:3047) | `team@privframe.local`, 비밀번호는 같은 디렉토리의 `.env` 중 `LANGFUSE_INIT_USER_PASSWORD` |
| Phoenix | [127.0.0.1:6047](http://127.0.0.1:6047) | `admin@localhost`, 화면 검증을 마친 설치의 비밀번호는 같은 디렉토리의 `phoenix-team.password`. 신규 설치의 첫 로그인은 `phoenix.env`의 `PHOENIX_DEFAULT_ADMIN_INITIAL_PASSWORD` |

이 주소들은 브라우저가 열린 컴퓨터 기준이다. 개발자용 예제는 Docker 포트를 루프백에 바인딩한다. 팀 서버에서는 팀 인증·TLS가 적용된 서비스 주소로 연결하고, 브라우저용 주소를 설정 파일의 `ui`로 지정한다. 백엔드 권한 토큰과 수집기 API 키는 서버에 둔다.

## 재현

프로젝트 루트에서 실행한다. macOS와 Windows의 Docker Desktop 및 프로젝트 Python 환경을 사용한다. 생성 파일은 Git에서 제외된 `data/observability/deployment`에 놓인다. Windows는 해당 디렉토리에 팀 개발 계정만 접근하도록 파일 ACL을 관리한다.

```sh
uv run python deploy/observability/bootstrap.py
docker compose --env-file data/observability/deployment/.env -f data/observability/deployment/compose.yaml --profile phoenix --profile langfuse up -d
uv run python deploy/observability/configure_local.py
```

`bootstrap.py`는 고정 버전의 공식 Compose 파일과 체크섬을 사용한다. 관측에 쓰는 서비스만 열고 DB·캐시·오브젝트 저장소 포트는 외부에 게시하지 않는다. Compose에 전용 환경 파일을 명시해 관측 서버용 인증 정보를 읽는다. Langfuse web·worker 4.101.0, Phoenix 23.2.0을 검증했다.

- Phoenix만 쓸 때는 첫 Compose 명령에서 `--profile phoenix`만 주고 `configure_local.py --platform phoenix`를 실행한다. 백엔드 설정 파일은 `observer-phoenix.json`이다.
- Langfuse만 쓸 때는 `--profile langfuse`와 `configure_local.py --platform langfuse`를 사용한다. 설정 파일은 `observer-langfuse.json`이다.
- 두 플랫폼을 사용할 때의 설정 파일은 `observer.json`이다. `PRIVFRAME_OBSERVABILITY_CONFIG`를 이 파일의 **절대 경로**로 설정한 뒤 백엔드를 시작한다. 프로젝트 `.env`에서도 이 설정을 읽는다. 예제 설정에서 일반 서비스의 외부 기록은 꺼져 있다.

`optional_services.py`는 두 플랫폼이 구성된 개발 환경에 팀 입구와 OpenTelemetry Collector를 추가한다. 팀 입구의 기본 연결 대상은 호스트의 백엔드 8000과 프론트엔드 5180이다. 처음 생성하기 전에 `PRIVFRAME_TEAM_API`·`PRIVFRAME_TEAM_FRONTEND`로 바꿀 수 있다. 이 컴퓨터의 8047은 실제 팀 실험실이고, 별도 8048은 8247·5247의 합성 데이터 검수 환경을 가리킨다. 현재 실제 백엔드는 전용 `observer-service.json`을 사용한다. 일반 실행은 기존 LangSmith 프로젝트에 기본 수치만 보내고 팀 실험에서는 세 목적지를 고를 수 있다. 이 작업 공간에서는 Git에서 제외된 프로젝트 `.env`에 그 경로를 지정해 다음 재시작에도 같은 설정을 읽는다.

```sh
uv run python deploy/observability/optional_services.py
cd data/observability/deployment
docker compose --profile team --profile collector up -d team-entry collector
```

Collector 경유를 선택하려면 백엔드에 `observer-collector.json`을 지정한다. 기본·상세와 목적지별 수신 포트 4347~4350을 분리해 상세 본문을 다른 목적지로 복제하지 않는다. Collector의 재시도·전송 대기열을 끄고 PrivFrame의 영수증과 대기열 한 곳에서 처리한다. 직접 전송과 Collector 경유 모두 같은 OTLP/HTTP protobuf를 사용한다. 점수와 삭제는 플랫폼별 공식 API로 처리한다.

## 기록 설정

구간 실험의 **새 실험**과 **실행 추가**에 있는 **외부 실행 기록**에서 고른다. 꺼짐·기본·상세와 목적지 복수 선택을 지원한다. 일반 서비스의 기본 기록을 바꾸려면 서버 설정 파일에 `"service": {"level": "basic", "destinations": ["phoenix"]}`를 넣는다. 기본값은 `basic_days=90`, `detail_days=30`, `queue_hours=24`이고 단위는 이름에 표시되어 있다. 팀 상세 기록에는 실제 텍스트가 들어가므로 목적지의 프로젝트 권한을 팀으로 설정한다.

명시적 설정 파일이 없고 기존 LangSmith 키가 있으면 기존 프로젝트에 기본 수준으로 연결한다. 명시적 설정 파일을 사용할 때는 사용할 목적지를 그 파일의 `targets`에 열거한다. LangSmith의 경우 API 주소·키·프로젝트 이름을 설정하고, 상세 기록을 쓸 경우 별도 상세 프로젝트를 지정한다. 실행 링크에는 `basic_project_ui` 및 `detail_project_ui`로 해당 프로젝트의 실제 LangSmith 웹 주소를 지정할 수 있다. 과거 LangSmith trace는 이전처럼 해당 프로젝트에서 열람한다.

평가 CLI에서는 기존 `privframe-eval run` 명령에 `--record-level detail --record-to phoenix --record-to langfuse`를 덧붙일 수 있다. 평가 자체의 모델 호출·기존 실행 확인 옵션은 원래 명령을 따른다.

## 과거 측정값 열기

```sh
uv run python -m privframe.observability.archive experiments/privframe-rag-v1/analyst-m1/36-records/measurement/runs/single-m1.jsonl --row 1 --case-files
uv run python -m privframe.observability.archive data/evalruns/privframe-rag-v1/analysis/embedding-compare.json --pointer /results/kure-v1.system
```

기본 동작은 선택한 행과 보존 파일 종류를 표시하는 미리보기다. 해당 항목을 게시하려면 한 목적지를 명시해 `--destination phoenix --send` 또는 `--destination langfuse --send`를 추가한다. `--format dataset`은 관측 원문을 예제 입력의 `observedRecord`에 담는다. `--format trace`는 실제 절대 시각이 있는 관측·점수를 가져온다. 기존 모델을 다시 호출하지 않는다. 원본을 수정하지 않으며, 같은 선택을 재전송할 때는 전용 장부의 영수증을 확인한다.

## 점검

```sh
uv run python deploy/observability/verify_fixture.py
uv run python deploy/observability/readback.py <생성된-comparison.json>
node deploy/observability/screens.mjs <생성된-comparison.json>
uv run python deploy/observability/verify_retention.py
```

첫 명령은 위의 루프백 설정 파일을 `PRIVFRAME_OBSERVABILITY_CONFIG`에 지정하고 실행한다. 합성 영상과 로컬 고정 응답만 사용한다. 마지막 명령은 자신이 발행한 합성 상세 trace의 만료 시각만 앞당긴다. 영수증 상태가 `unknown`이면 대시보드의 조회 결과를 대조하며 trace POST를 반복하지 않는다.
