"""Plate and OCR candidate verification instructions."""
from __future__ import annotations

CANDIDATE_CHECK_PROMPT = """첫 그림은 영상의 한 프레임이고, 빨간 상자는 검출기가 {what}(으)로 잡은 곳입니다. 나머지 그림은 같은 곳을 다른 시각에 주변과 함께 크게 자른 것입니다.
빨간 상자 안에 실제로 {what}이(가) 있는지 그림에 보이는 것만으로 판단해 아래 JSON 하나로 답하세요.
{{"observed": "상자 안과 바로 주변에 보이는 것 한두 문장", "verdict": "yes|no|unclear", "confidence": 0과 1 사이 숫자}}
- yes: 상자 안에 {what}이(가) 있다. 작거나 흐리거나 비스듬해도 그것이면 yes입니다.
- no: 상자 안의 것은 {what}이(가) 아니다. 무엇인지 observed에 적습니다.
- unclear: 그림으로는 가리기 어렵다.
- 그것이 누구의 것인지, 가려야 하는지는 판단하지 않습니다."""


CANDIDATE_WHAT = {"plate": "차량 번호판", "text": "글자"}


PLATE_LETTERING_PROMPT = """첫 그림의 빨간 상자는 OCR이 읽은 글자입니다. 다른 그림은 그 글자를 추적한 위치와 주변입니다.
첫 그림의 글자가 실제 차량 번호판 표면에 쓰여 있고, 제시된 다른 시각에서도 같은 물체의 글자를 따라가는지 확인하세요.
자막, 시각 표시, 광고, 도로 표지처럼 번호판 앞이나 뒤에 별도로 있는 글자라면 no입니다. 한 장면의 단순 겹침으로는 같은 물체인지 정하기 어려우면 unclear입니다.
JSON 하나로 답하세요. {"observed":"시각적 근거","verdict":"yes|no|unclear","confidence":0.0}"""
