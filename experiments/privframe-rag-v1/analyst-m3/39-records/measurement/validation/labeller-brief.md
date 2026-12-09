# diag-v2 블라인드 라벨 지침 (설계 39 §5.4)

라벨러는 Claude 하위 에이전트다(사람 검증 아님). 판정 모델 GPT-5.4와 다른 회사 모델이지만, 분석가(Claude Sonnet 5.5)와는 같은 회사 모델이다. 이 한계는 결과 문서에 적는다.

## 받는 것

- 시트 파일 `sheets/S###.md`. 판정 모델이 받은 것과 같은 지시, 같은 자료, 같은 판단 단위가 들어 있다.
- 시트에는 판정 결과, 조건 이름, 케이스 ID가 없다.

## 하는 것

1. 맡은 시트만 읽는다. 다른 파일은 열지 않는다. 케이스 폴더, 판정 파일(`diag-v2*.json`), `key.json`, 스크립트, 다른 라벨이 모두 여기에 든다.
2. 시트의 [물음] 정의대로 단위마다 판정한다. 주어진 글에 적힌 것만 근거로 삼는다.
3. 판정 모델과 같은 JSON 형식으로 `labels/S###.json`에 쓴다.
   - 단위마다 결정 칸을 모두 채운다: f3 `main`·`others`, f4 `reading`·`use_fit`·`right_use`, f5 `status`·`fact_in_record`, f6 `followups`(각 `call`·`source_id`·`used`), ga `needed`·`actual`·`appropriate`·`misused`, gb `substantive`(각 `what`·`supported`·`direction`)·`wrong_before`·`corrected`, h1 `class`.
   - `why`는 한 문장으로 적는다.
   - 인용 칸(`quote` 등)은 짧게 적거나 비워도 된다.
   - 판단할 수 없으면 정의에 있는 `undecidable`이나 `unclear`를 쓴다. 억지로 고르지 않는다.
4. 조건을 추측하지 않는다. 결과가 좋아 보이게 하거나 나빠 보이게 하려 하지 않는다.
