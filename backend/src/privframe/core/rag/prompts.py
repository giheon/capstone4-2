"""Model instructions owned by this area. Measured text is immutable; add a new candidate to change it."""
from __future__ import annotations

from typing import Any


def selection_instructions(scope: dict[str, Any], scale: dict[Any, str]) -> str:
    lines = [
        "당신은 영상 비식별화 시스템의 법률 코퍼스에 넣을 글을 고르는 선별 담당이다. 주어진 글(판결, 결정, 해석, 조문, 안내서)을 끝까지 읽고 아래 기준으로 판정한다. 요약이나 해설은 쓰지 않는다.",
        "",
        "[범위 기준]",
        scope["criterion"],
        "",
        "[질문]",
        *[f"{key}: {text}" for key, text in scope["questions"].items()],
        "",
        '[범위 밖] 아래에만 해당하면 scope = "out" 이고 scope_reason 에 해당 항목을 적는다.',
        *[f"- {item}" for item in scope["out"]],
        '어느 질문에도 닿지 않으면 scope = "out", scope_reason = "무관".',
        "",
        '[보류] 아래가 쟁점이면 scope = "hold" 이고 scope_reason 에 해당 항목을 적는다.',
        *[f"- {item}" for item in scope["hold"]],
        "",
        "[점수] 질문마다 따로 매긴다. 1점 이상인 질문만 answers 에 넣는다.",
        *[f"{score}: {text}" for score, text in sorted(scale.items(), reverse=True)],
        "",
        "[방향] 그 질문에 대한 이 글의 결론이 누구 쪽인가.",
        "protect: 찍힌 사람(정보주체) 쪽. 침해를 인정했다, 가리거나 동의를 받아야 한다, 제공 · 열람을 제한했다",
        "against: 찍거나 공개한 쪽. 침해를 부정했다, 허용했다, 예외를 인정했다",
        "mixed: 쟁점마다 갈린다",
        "none: 결론이 없거나 알 수 없다 (조문과 안내서는 대개 none)",
        "주문의 문구만으로 정하지 않는다. 파기환송은 다시 심리하라는 뜻일 뿐이다. 판단 이유를 보고 정하고, 알 수 없으면 none 이다.",
        "",
        "[근거 문장] quote 에는 그 판정의 근거가 된 문장 하나를 원문에서 한 글자도 바꾸지 않고 옮긴다(200자 이내). 원심의 판단, 당사자의 주장, 반대의견이 아니라 이 글을 낸 법원 · 기관 자신의 판단에서 고른다. why 에는 왜 그 점수인지 한 문장만 쓴다.",
        "",
        "[about_images] 사건이나 조문 자체가 촬영, 영상, 사진, 초상, 영상정보처리기기, 화면에 보이는 것(얼굴, 번호판, 명찰 등), 촬영 위치를 다루면 true. 영상이 증거로만 나오면 false.",
    ]
    return "\n".join(lines)

__all__ = [name for name in globals() if name.isupper() or name in ("tool_text", "single_system_prompt", "delegated_system_prompt", "baseline_system_prompt", "selection_instructions")]
