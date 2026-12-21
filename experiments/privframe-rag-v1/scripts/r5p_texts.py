"""Design 32: the analyst's texts under rules r5n and r5p, side by side, for review (free, no model call).

What the analyst reads, from the code itself: the assembled system prompt, the people-check note of the first
message, the submit tool's description and the two field descriptions r5p changes, and the keep rejection. The
other tools (search_law, get_document, inspect_visual, ask_user) are the same under both rules
(tests/test_core_casework.py checks it). Writes experiments/privframe-rag-v1/analyst-structure/32-appendix-r5n-r5p-texts.md.

Usage (from repository root): uv run --no-sync python experiments/privframe-rag-v1/scripts/r5p_texts.py"""
from __future__ import annotations

import difflib
from paths import EXPERIMENT

from privframe.core.analyst import execution as graph
from privframe.core.analyst import intake
from privframe.core.analyst import prompts

OUT = EXPERIMENT / "analyst-structure" / "32-appendix-r5n-r5p-texts.md"
STATE = {"questions": [{"id": "Q1", "group": "intake.consent", "status": "answered"}], "intake": {"detail": {"others": [{"target": "person-9"}]}}}
T4_R5N = "keeps {target}: 불확실(uncertain)한 분석만으로는 그대로 둘 수 없습니다. 판단을 내리지 못했으면 알아볼 수 없게 하는 요건을 두고 가정을 적으세요."


def texts(rules: str) -> dict[str, str]:
    r5p = rules == "r5p"
    fields = prompts.SINGLE_R5P_FIELDS if r5p else prompts.SINGLE_R3_FIELDS
    return {
        "시스템 프롬프트": prompts.single_system_prompt(search=True, question_rounds=3, free_questions=4, rules=rules),
        "첫 메시지의 사람 확인 주석 (묻지 않은 사람 person-9가 있을 때)": graph._intake_note(STATE, rules).strip(),
        "제출 도구(finalize) 설명": (prompts.SINGLE_R5P_TOOLS if r5p else prompts.SINGLE_R3_TOOLS)["finalize"],
        "analyses[].applicability 칸 설명": fields["AnalysisIn"]["applicability"],
        "keeps[].analysis_ids 칸 설명": fields["KeepIn"]["analysis_ids"],
        "유지가 정하지 못한 분석에만 기댈 때의 되돌림 문장": (prompts.SINGLE_R5P_KEEPS_UNCERTAIN if r5p else T4_R5N).format(target="{대상}"),
    }


def main() -> None:
    before, after = texts("r5n"), texts("r5p")
    out = [
        "# 설계 32 부록: r5n · r5p 분석가 입력 원문 (코드에서 뽑음)",
        "",
        "`experiments/privframe-rag-v1/scripts/r5p_texts.py`가 만든 파일이다. 손으로 고치지 않는다.",
        "",
        "- 질문 묶음은 3번, 근거 없는 첫 묶음 질문은 4개, 검색은 켬. 측정 조건과 같다.",
        "- 검색 · 열람 · 영상 재확인 · 질문 도구는 두 규칙이 같다(`tests/test_core_casework.py`).",
        f"- 사람 확인 카드의 동의 질문: \"{intake.CONSENT_PROMPT}\"",
        "",
        "## 1. 바뀐 곳 (r5n → r5p)",
        "",
    ]
    for name in before:
        diff = [line for line in difflib.unified_diff(before[name].splitlines(), after[name].splitlines(), lineterm="", n=0) if line[:3] not in ("+++", "---") and not line.startswith("@@")]
        out += [f"### {name}", "", "```diff", *diff, "```", ""] if diff else [f"### {name}", "", "같음.", ""]
    for rules, items in (("r5p", after), ("r5n", before)):
        out += [f"## {'2' if rules == 'r5p' else '3'}. {rules} 전체 원문", ""]
        for name, text in items.items():
            out += [f"### {name}", "", "```", text, "```", ""]
    OUT.write_text("\n".join(out), encoding="utf-8")
    print("→", OUT)


if __name__ == "__main__":
    main()
