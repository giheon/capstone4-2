# PrivFrame

**법령·판례에 근거한 영상 비식별화**

영상 속 누구를, 어느 구간에서, 왜 가릴지 검토하는 도구. 사람·글자·번호판별로 유지 또는 모자이크를 제안하고, 사용자가 확정한 계획에 따라 처리 영상과 판단 근거 보고서 생성.

[로컬 데모](#로컬-데모) · [개발 환경](docs/development/local-run.md) · [실험 기록](experiments/README.md) · [설계 이력](docs/history/design/README.md)

[![카페 인터뷰 계획 검토 화면. 왼쪽은 대상별 영상 타임라인, 오른쪽은 선택한 직원 얼굴의 처리 구간과 판단 근거](docs/history/design/46-records/stage7/s4-review-1440x900.png)](docs/history/design/46-records/stage7/s4-review-1440x900.png)

*카페 인터뷰 예시 · 공개에 동의한 인터뷰이의 얼굴은 유지, 카운터 직원의 얼굴은 5–38초 구간 모자이크.*

## 로컬 데모

Node.js 24 환경에서 합성 카페 인터뷰로 계획 검토·감사·결과 보고서까지 체험. API 키 없이 실행 가능한 모의 백엔드 사용.

```sh
cd frontend
npm ci
npm run dev
```

[서비스 열기](http://localhost:5180/) → **예시 영상 사용** → **분석 시작**　·　[실험실 열기](http://localhost:5180/lab)

실제 영상 처리에 필요한 모델·API 설정과 프레임 전송 범위는 [개발 환경 및 데이터 안내](docs/development/local-run.md) 참고.

## 서비스 처리 흐름

**영상 분석 → 법률 판단 → 계획 검토 → 감사 → 출력**

얼굴·전신·번호판 추적과 OCR로 처리 대상 식별. 공개 범위나 촬영 동의처럼 영상에서 확인하기 어려운 사실은 사용자 질문으로 보완. 검토 화면에서 대상별 법적 근거를 확인하고 모자이크 구간을 직접 조정.

## 실험실

Run Inspector에서 개별 실행의 모델 입출력, 도구 호출, 검색 근거, 소요 시간과 비용 추적. 같은 평가 조건에서 모델·프롬프트·검색 전략을 바꿔 결과 비교.

| 분석 주제 | 실험·설계 기록 |
| --- | --- |
| 같은 번호판의 중복 검출 | [번호판 검출기와 OCR 통합 전후 비교](experiments/yolo-api/results-plate-ocr-fusion-2026-12-04.md) |
| 청크 분할 방식에 따른 필수 근거 전달률 | [청킹 전략 4종 비교와 기존 방식 유지 근거](https://github.com/giheon/capstone4-2/blob/60c2489bd2a36f1ac184e4d49369f11d34ff40be/experiments/privframe-rag-v1/chunking/40-chunking-results.md) |
| 분석가 호출별 입력과 도구 응답 | [모델 입력과 단계별 산출물 추적](docs/history/design/49-run-lineage.md) |

[서비스 기본 프로필](configs/pipeline/service.yaml) · [평가셋](evalsets/) · [팀 담당 모듈](docs/development/team-module-boundaries.md) · [전체 문서](docs/README.md)
