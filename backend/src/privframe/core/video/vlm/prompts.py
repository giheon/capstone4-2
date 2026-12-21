"""On-demand visual inspection instructions."""
from __future__ import annotations

INSPECT_PROMPT = """영상의 일부 프레임입니다. 질문에 보이는 것만으로 답하세요.
질문: {question}
아래 JSON 하나만 답하세요.
{{"answer": "한두 문장의 답", "verdict": "yes|no|unclear", "confidence": 0과 1 사이 숫자}}"""


INSPECT_PROMPT_V1 = """{context}
질문: {question}
그림에 보이는 것만으로 답합니다. 질문이 전제한 것이 그림에서 확인되지 않으면 그렇다고 답하고, 작거나 흐려서 알 수 없으면 unclear로 둡니다.
아래 JSON 하나만 답하세요.
{{"observed": "질문과 관련해 그림에 실제로 보이는 것 한두 문장", "verdict": "yes|no|unclear", "answer": "질문에 대한 답 한두 문장", "confidence": 0과 1 사이 숫자}}"""


INSPECT_CONTEXT_DEFAULT = "영상의 일부 프레임입니다."
