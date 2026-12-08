"""The texts of rules m1 are the user's confirmed texts (design 35): appendix A is the system prompt and the tool
descriptions, appendix B every other text the model reads. core/analyst/prompts.py holds copies; these tests hold the copies
to the appendices character by character, and pin them, so that a text is changed only by changing the confirmed
document on purpose (with the user's approval) and then the pin."""
from __future__ import annotations

import hashlib
import json
import re

from tests.conftest import ROOT

from privframe.core.analyst import prompts as P
from privframe.core.analyst.agents import casework_m1

DESIGN = ROOT / "experiments" / "privframe-rag-v1" / "analyst-m1"
A = (DESIGN / "35-appendix-a-m1-prompt.md").read_text(encoding="utf-8")
B = (DESIGN / "35-appendix-b-m1-model-facing-drafts.md").read_text(encoding="utf-8")
A_SHA = "c034a12fe725ca7c"  # the confirmed prompt as the user approved it on 2026-12-02


def digest(value: object) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def section(text: str, start: str, end: str | None = None) -> str:
    body = text.split(start, 1)[1]
    return body.split(end, 1)[0] if end else body


def table(text: str) -> list[list[str]]:
    """The body rows of the markdown tables in a piece of the document, as cells."""
    rows = [line[2:-2].split(" | ") for line in text.splitlines() if line.startswith("| ") and line.endswith(" |")]
    return [row for row in rows if not set(row[0]) <= set("-")]


def test_the_confirmed_prompt_file_is_the_one_the_user_approved():
    assert hashlib.sha256(A.encode("utf-8")).hexdigest()[:16] == A_SHA, "부록 A(확정 프롬프트)가 바뀌었습니다. 편집기의 자동 정렬이 고쳤다면 되돌리세요."


def test_the_system_prompt_and_the_tool_descriptions_are_appendix_a_to_the_letter():
    prompt, tools = A.split("\n# 도구 설명 (Tool Descriptions)\n")
    assert prompt.startswith("# 시스템 프롬프트\n")
    assert P.M1_SYSTEM_PROMPT == prompt.removeprefix("# 시스템 프롬프트\n").strip("\n")
    described = {}
    for block in re.split(r"(?m)^## ", tools)[1:]:  # "## search_law — 법률 문헌 검색": the heading names the tool, the text under it is its description
        heading, _, body = block.partition("\n")
        described[heading.split(" — ")[0]] = body.strip("\n")
    assert P.M1_TOOLS == described and list(described) == ["search_law", "get_document", "inspect_visual", "ask_user", "finalize"]


def fields_of_appendix_b() -> dict[str, dict[str, str]]:
    ask = {row[0].strip("`"): row[-1] for row in table(section(B, "## B.1 ", "## B.2 ")) if row[0].startswith("`")}
    b3 = section(B, "## B.3 ", "## B.4 ")
    parts = re.split(r"\*\*`(analyses\[\]|analyses\[\]\.authorities\[\]|decisions\[\]|limits\[\])`", b3)
    named = {"top": parts[0], **dict(zip(parts[1::2], parts[2::2]))}
    rows = {name: {row[0].strip("`"): row[-1] for row in table(text) if row[0].startswith("`")} for name, text in named.items()}
    pick = lambda source, prefix, keys: {key: source[prefix + key] for key in keys}  # noqa: E731
    return {
        "AskIn": pick(ask, "", ["questions"]),
        "QuestionIn": pick(ask, "", ["fact_key", "fact_label_ko", "prompt_ko", "options", "purpose_ko", "targets"]),
        "OptionIn": pick(ask, "options[].", ["value", "label", "detail"]),
        "FinalizeIn": pick(rows["top"], "", ["analyses", "decisions", "limits"]),
        "AnalysisIn": pick(rows["analyses[]"], "", ["id", "issue_ko", "conclusion_ko", "grounds_ko", "authorities", "affected_targets", "question_ids"]),
        "AuthorityIn": pick(rows["analyses[].authorities[]"], "", ["evidence_id", "use", "application_ko", "comparison"]),
        "ComparisonIn": pick(rows["analyses[].authorities[]"], "comparison.", ["issue_ko", "holding_ko", "material_facts_ko", "same_ko", "different_ko", "quote"]),
        "DecisionIn": pick(rows["decisions[]"], "", ["targets", "treatment", "masks", "reason_ko", "analysis_ids", "cues"]),
        "MaskIn": pick(rows["decisions[]"], "masks[].", ["scope", "time_ranges", "necessity"]),
        "LimitIn": pick(rows["limits[]"], "", ["kind", "statement_ko", "why_ko", "about_analyses", "about_targets", "question_ids"]),
    }


def test_the_field_descriptions_are_the_tables_of_appendix_b_to_the_letter():
    confirmed = fields_of_appendix_b()
    assert P.M1_FIELDS == confirmed
    described = sum(len(row) for name in ("## B.1 ", "## B.3 ") for row in [[r for r in table(section(B, name, "## B.2 " if name == "## B.1 " else "## B.4 ")) if r[0].startswith("`")]])
    assert sum(len(fields) for fields in confirmed.values()) == described == 45  # no row of the tables is left out


def test_every_input_field_carries_its_confirmed_description_and_no_description_is_left_over():
    for model, fields in P.M1_FIELDS.items():
        declared = getattr(casework_m1, model).model_fields
        assert set(declared) == set(fields), (model, set(declared) ^ set(fields))
        for name, field in declared.items():
            assert field.description == fields[name], (model, name)


# ---------- the sentences and templates: each one, with the document's placeholders put in, is in appendix B ----------

LINE = {"question": "{질문 ID}", "key": "{fact_key}", "prompt": "{질문}"}
TARGET = P.M1_ANSWER_TARGET.format(target="{대상 ID}")


def filled_gate() -> dict[str, str]:
    values = {"limit": "{n}", "question": "{질문 ID}", "prompt": "{질문}", "answer": "{답변}", "value": "{value}", "target": "{대상 ID}"}
    return {key: text.format(**values) for key, text in P.M1_GATE.items()}


def filled_invalid() -> dict[str, str]:
    values = {"analysis": "{분석 ID}", "evidence": "{근거 ID}", "target": "{대상 ID}", "item": "{대상 ID}", "kind": "{종류}", "where": "{위치}", "id": "{ID}", "scope": "{scope}", "start": "{시작}", "end": "{종료}", "length": "{길이}", "field": "{필드}", "n": "{n}"}
    return {key: text.format(**values) for key, text in P.M1_INVALID.items()}


def test_the_reasons_a_question_is_not_delivered_are_the_nine_of_appendix_b():
    confirmed = [row[1] for row in table(section(B, "전달되지 않은 사유", "## B.3 "))[1:]]
    assert sorted(filled_gate().values()) == sorted(confirmed) and len(confirmed) == 9


def test_the_validation_sentences_are_the_nineteen_rows_of_appendix_b():
    rows = [row[1] for row in table(section(B, "검사와 사유", "## B.5 "))[1:]]
    assert len(rows) == 19
    confirmed = []
    for cell in rows:  # one row holds two sentences about the same place: "…: A. / B."
        first, *others = cell.split(" / ")
        confirmed += [first, *(first.split(": ")[0] + ": " + other for other in others)]
    assert sorted(filled_invalid().values()) == sorted(confirmed) and len(confirmed) == 20


def test_the_other_runtime_sentences_are_the_nine_of_appendix_b():
    confirmed = [row[1] for row in table(section(B, "## B.6 ", "영상 재확인의 결과"))[1:]]
    now = [
        P.M1_SEARCH_NONE.format(queries="{n}"), P.M1_SEARCH_FAILED.format(error="{오류}"), P.M1_SEARCH_SAME, P.M1_SEARCH_SPENT.format(limit="{n}"), P.M1_CHUNKS_SPENT.format(limit="{n}"),
        P.M1_READ_FAILED.format(error="{오류}"), P.M1_INSPECT_FAILED.format(error="{오류}"), P.M1_TOOLS_SPENT.format(limit="{n}"), P.M1_NO_TOOL_CALL,
    ]  # fmt: skip
    assert now == confirmed


def test_what_ask_user_and_finalize_return_is_laid_out_as_in_appendix_b():
    line = lambda answer, target=TARGET: P.M1_ANSWER.format(**LINE, target=target, answer=answer)  # noqa: E731
    answers = [
        line("{선택지}"), line(P.M1_ANSWER_DETAIL.format(label="{선택지}", detail="{선택지의 보충 설명}")), line(P.M1_ANSWER_UNKNOWN),
        line(P.M1_ANSWER_OTHER.format(text="{사용자 입력}"), target=""), line(P.M1_ANSWER_LATER),
    ]  # fmt: skip
    undelivered = P.M1_UNDELIVERED.format(lines=P.M1_UNDELIVERED_LINE.format(key="{fact_key}", target=TARGET, reason="{사유}"))
    assert "```\n" + P.M1_ANSWERS.format(lines="\n".join(answers)) + "\n\n" + undelivered + "\n```" in B
    assert f"`{P.M1_ANSWERS_NONE}`" in B
    issue = P.M1_ISSUE.format(issue="{위치}: {사유}")
    assert "```\n" + P.M1_RETURNED.format(issues=issue + "\n" + issue, left="{n}") + "\n```" in B


def test_the_first_message_is_laid_out_as_in_appendix_b():
    limits = [
        P.M1_BRIEF_SEARCH.format(queries="{12}", chunks="{60}"), P.M1_BRIEF_ASK.format(calls="{3}", questions="{6}", targets="{8}"),
        P.M1_BRIEF_TOOLS.format(tools="{24}"), P.M1_BRIEF_RESUBMIT.format(resubmissions="{2}"),
    ]  # fmt: skip
    answers = [P.M1_ANSWER.format(**LINE, target=TARGET, answer="{답변}"), P.M1_ANSWER.format(**LINE, target="", answer="{답변}")]
    message = "\n\n".join(["{관찰 정보}", P.M1_BRIEF_ANSWERS.format(lines="\n".join(answers)), P.M1_BRIEF_UNASKED.format(people="{대상 ID 목록}"), P.M1_BRIEF_LIMITS.format(lines="\n".join(limits))])
    assert "```\n" + message + "\n```" in B
    assert f"`{P.M1_BRIEF_NO_ANSWERS}`" in B and f"`{P.M1_BRIEF_ASK_OFF}`" in B
    changed = P.M1_BRIEF_CHANGED.format(**LINE, target=TARGET, before="{이전 답변}", after="{변경된 답변}")
    assert "```\n" + P.M1_BRIEF_REEVAL.format(changed=changed, previous="{이전 실행의 finalize 입력 전체(analyses, decisions, limits)}") + "\n```" in B


def test_the_observation_is_laid_out_as_in_appendix_b():
    o = P.M1_OBSERVATION
    cue = o["cue"].format(kind="{종류}", description="{설명}", distinctive="{예 | 아니오 | 불확실}")
    detail = " · ".join(["{설명}", o["attached"].format(person="{인물 대상 ID}"), o["confidence"].replace("{confidence:.2f}", "{0.00}")])
    lines = [
        o["head"],
        o["video"].format(length="{길이}", scenes="{n}", persons="{n}", texts="{n}", plates="{n}"),
        o["scenes"],
        o["scene"].format(id="{장면 ID}", start="{시작}", end="{종료}", label="{라벨}", place="{…}", activity="{…}", people="{n}", minors="{있음 | 없음 | 판단 불가}", flags="{…}", awareness="{…}", text="{…}"),
        o["targets"],
        o["person"].format(id="{대상 ID}", label="{라벨}"),
        o["person_spans"].format(face="{구간}", body="{구간}"),
        o["person_look"].format(look="{…}"),
        o["person_cues"].format(cues=cue + " · …"),
        o["person_roles"].format(roles="{…}"),
        o["person_scopes"].format(scopes=" · ".join([P.M1_SCOPES["face"], P.M1_SCOPES["body"]])),
        o["other"].format(id="{대상 ID}", label="{라벨}", detail=detail, spans="{구간}", scope=P.M1_SCOPES["text"]),
        o["excluded"],
        o["candidate"].format(kind="{종류}", start="{시작}", end="{종료}", text="{읽힌 글자}", reason="{이유}"),
    ]
    assert "```\n" + "\n".join(lines) + "\n```" in B
    assert P.M1_SCOPES["plate"] in B and P.M1_NO_SCOPE in B and P.M1_DEPICTION["present"] in B


def test_the_result_of_a_visual_check_is_laid_out_as_in_appendix_b():
    result = P.M1_INSPECT_RESULT.format(observed="{관찰 결과}", answer="{질문에 대한 답변}", verdict="{yes | no | unclear}", confidence=0).replace("신뢰도: 0.00", "신뢰도: {0.00}")
    block = "\n".join([P.M1_INSPECT_FRAMES.format(times="{시점 목록}") + P.M1_INSPECT_AROUND.format(target="{대상 ID}"), P.M1_INSPECT_MOVED, result])
    assert "```\n" + block + "\n```" in B


# The confirmed texts as they were approved (2026-12-02). A text of rules m1 is changed by changing the appendix
# with the user's approval, then this value; never the other way round.
CONFIRMED = {
    "M1_ANSWER": "fce59bd9dacf3064",
    "M1_ANSWERS": "99f26dc259eeb32b",
    "M1_ANSWERS_NONE": "49cba0431b3477a6",
    "M1_ANSWER_DETAIL": "630a7124fb75b68c",
    "M1_ANSWER_LATER": "736a72181ab0d99c",
    "M1_ANSWER_OTHER": "ac5f6f5d080247cc",
    "M1_ANSWER_TARGET": "d251deef3405f900",
    "M1_ANSWER_UNKNOWN": "0e4b2023fe94c074",
    "M1_BRIEF_ANSWERS": "50aae2a09700e76e",
    "M1_BRIEF_ASK": "7c44e799bd44909e",
    "M1_BRIEF_ASK_OFF": "f058250088efc4a7",
    "M1_BRIEF_CHANGED": "eabb66eb384929b0",
    "M1_BRIEF_LIMITS": "4f56e3877b7e9277",
    "M1_BRIEF_NO_ANSWERS": "00987131a64e54e6",
    "M1_BRIEF_REEVAL": "587064bb62af6bfc",
    "M1_BRIEF_RESUBMIT": "7bc1bbd6713dd9f5",
    "M1_BRIEF_SEARCH": "f90569b859f86330",
    "M1_BRIEF_TOOLS": "129a16606e91b497",
    "M1_BRIEF_UNASKED": "c85e5f7feb4317cc",
    "M1_CHUNKS_SPENT": "b85443bd79e79ddb",
    "M1_DEPICTION": "50270a685c00d125",  # stage 2: the two other values of the label, by the substitution the appendix confirms for the first (사람 → 인물, 그 자리에 → 현장에)
    "M1_FIELDS": "76deea235e38dec6",
    "M1_GATE": "019722cae436d334",
    "M1_INSPECT_AROUND": "745efe01ba32afdd",
    "M1_INSPECT_FAILED": "9d3f98a5bffab86a",
    "M1_INSPECT_FRAMES": "2f9fe9014ad677d9",
    "M1_INSPECT_MOVED": "a835aeb2dad2eddb",
    "M1_INSPECT_RESULT": "1bcec45c9de6e317",
    "M1_INVALID": "ff0ace676bb6e883",
    "M1_ISSUE": "7801847d565b5755",
    "M1_KIND": "058413110eb73632",
    "M1_NO_SCOPE": "93833836acb27aba",
    "M1_NO_TOOL_CALL": "3f8d2db4d07ee34a",
    "M1_OBSERVATION": "d3640480f9e3159b",
    "M1_READ_FAILED": "f217770dc9ea96ca",
    "M1_RETURNED": "4a4db50907ac2342",
    "M1_SCOPES": "07d7470045ac18af",
    "M1_SEARCH_FAILED": "a0435828916891f2",
    "M1_SEARCH_NONE": "176a3c711bc61d45",
    "M1_SEARCH_SAME": "ed6a5aac9ceaf8b9",
    "M1_SEARCH_SPENT": "ecf31426a4fe705d",
    "M1_SYSTEM_PROMPT": "12d4659e897af116",
    "M1_TOOLS": "8a588bfb25c7fa4d",
    "M1_TOOLS_SPENT": "aff576b6e566a62b",
    "M1_UNDELIVERED": "fd3051467f2fd93d",
    "M1_UNDELIVERED_LINE": "1796eae3204a4735",
}


def test_the_confirmed_texts_are_unchanged():
    now = {name: digest(getattr(P, name)) for name in dir(P) if name.startswith("M1_")}
    assert now == CONFIRMED, {name: value for name, value in now.items() if CONFIRMED.get(name) != value} or sorted(set(CONFIRMED) - set(now))
