# PrivFrame

영상 속 사람·글자·번호판의 모자이크 여부와 처리 구간을 법령·판례에 근거해 제안하는 웹앱

![PrivFrame 실험실 실행 화면. 중앙의 파이프라인 그래프, 오른쪽의 단계별 실행 요약, 하단의 작업 타임라인](docs/history/design/47-records/privframe-team-run.png)

## 주요 기능

- **영상 분석** · 얼굴·전신·번호판 추적, 화면 속 문자 인식(OCR)
- **비식별화** · 대상별 법적 근거와 처리 구간 검토, 모자이크 영상과 보고서 생성
- **실험실** · 모델·도구 호출 추적, 검색 근거 확인, 실험 결과 비교

## 로컬 데모

Node.js 24 · API 키 없이 실행

```sh
cd frontend
npm ci
npm run dev
```

[서비스](http://localhost:5180/) · [실험실](http://localhost:5180/lab)

## 문서

[개발 환경](docs/development/local-run.md) · [실험 기록](experiments/README.md) · [설계 이력](docs/history/design/README.md)
