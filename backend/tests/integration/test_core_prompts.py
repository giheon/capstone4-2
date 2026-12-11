"""Model texts live in each owner's prompts.py; measured texts stay stable."""
from __future__ import annotations

import privframe.core.infra.prompt_tools as prompt_tools
import ast
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from tests.conftest import PIPELINE
from langchain_core.utils.function_calling import convert_to_openai_tool
from privframe.core.analyst import prompts as P
from privframe.core.analyst.agents import analyst, casework
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve

from privframe import core
from privframe.core.video.analysis.person import prompts as person_prompts
from privframe.core.video.analysis.scene import prompts as scene_prompts
from privframe.core.video.analysis.text_plate import prompts as candidate_prompts
from privframe.core.video.vlm import prompts as inspect_prompts
from privframe.core.rag import prompts as rag_prompts
from privframe.core.workflow import prompts as workflow_prompts
from privframe.harness import prompts as harness_prompts

SRC = Path(core.__file__).parent.parent
PROMPT_MODULES = (P, person_prompts, scene_prompts, candidate_prompts, inspect_prompts, rag_prompts, workflow_prompts, harness_prompts)


def digest(value: object) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def tool_schemas(structure: str, results: str, search: bool, rules: str = "r1") -> list[dict]:
    """The analyst's tools as the model receives them, for one structure, result format and set of rules."""
    chosen = resolve(load_catalog(PIPELINE), load_profile(PIPELINE, "claude-api"), {"analyst.structure": structure, "rag.results": results, "analyst.rules": rules})
    services = SimpleNamespace(part=chosen.part, param=lambda name, default: default, index=lambda: None, store=None)
    deps = analyst.AnalystDeps(services=services, understanding=None, asset=None, vision=None, targets=[], times=[0.0], search=search)
    return [convert_to_openai_tool(t) for t in (casework if structure == "single" else analyst).build_tools(deps)]


def current() -> dict[str, str]:
    """Texts from every owner, assembled prompts and the model-facing tool schemas."""
    texts = {name: getattr(module, name) for module in PROMPT_MODULES for name in dir(module) if name.isupper() and isinstance(getattr(module, name), (str, dict))}
    texts["assembled.single.search"] = P.single_system_prompt(search=True, question_rounds=3, free_questions=4)
    texts["assembled.single.nosearch"] = P.single_system_prompt(search=False, question_rounds=3, free_questions=4)
    texts["assembled.baseline.excerpt-v0"] = P.baseline_system_prompt(True)
    texts["assembled.baseline.structured"] = P.baseline_system_prompt(False)
    for structure, results, search in (("baseline", "excerpt-v0", True), ("baseline", "excerpt-v0", False), ("baseline", "structured", True), ("single", "structured", True), ("single", "structured", False)):
        texts[f"tools.{structure}.{results}.{'search' if search else 'nosearch'}"] = tool_schemas(structure, results, search)
    return {name: digest(value) for name, value in texts.items()}


# The texts as measured (stages 0–2 of experiments/privframe-rag-v1/analyst-structure/21, 2026-11-19~20). A new text gets a new name and a new candidate
# of its part (vlm.prompts, analyst.structure, rag.results); a measured one is not edited. When one is changed on
# purpose, record it in experiments/privframe-rag-v1/analyst-structure/25-prompt-review.md §25.9 and update its value here.
MEASURED = {
    "ANNOTATE_INSTRUCTIONS": "92cc6a190bbd8aed",
    "AUDIT_CUE_PROMPT": "6b379ddd4d19a598",
    "AUDIT_FACTS_PROMPT": "bd67728d792f67e1",
    "AUDIT_FRAME_PROMPT": "dee94d4399adc2aa",
    "AUDIT_LEGAL_PROMPT": "1377daa196585704",
    "BASELINE_ANSWER": "74599d57e448fc23",
    "BASELINE_ANSWERS": "37f8dc302eb46b15",
    "BASELINE_ANSWER_DEFERRED": "17b1c83da453a222",
    "BASELINE_ANSWER_UNKNOWN": "7a696bba2e51bd06",
    "BASELINE_ASK_NONE": "92d6709afbc3f2fd",
    "BASELINE_BRIEF_BUDGET": "1a0703e7b6b51baa",
    "BASELINE_BRIEF_FACT": "aee11a8ddc84270c",
    "BASELINE_BRIEF_FACTS": "ffd65a1ed6166c15",
    "BASELINE_BRIEF_NO_FACTS": "0efd2992e0749e2c",
    "BASELINE_BRIEF_NO_SEED": "dca66e8cf7fb65c4",
    "BASELINE_BRIEF_QUERIES": "b28af7c026c37182",
    "BASELINE_BRIEF_REEVAL": "352d2db8db44b247",
    "BASELINE_BRIEF_SEARCHES": "a2dbd765ca00dcfe",
    "BASELINE_BRIEF_SEED": "76d9cb44df31a77b",
    "BASELINE_BRIEF_VOCABULARY": "db697f615e724766",
    "BASELINE_COVERAGE": "cbdcab7e881c5526",
    "BASELINE_FIELDS": "0eb5646ca3b60733",
    "BASELINE_INSPECT_ANSWER": "7ff1ec785a684ba6",
    "BASELINE_INSPECT_FAILED": "51df3dce2fff0875",
    "BASELINE_NO_RETRIEVAL_NOTE": "757adc6e07f6d6a6",
    "BASELINE_RETURNED": "c5fa8fdeeeaa597d",
    "BASELINE_SYSTEM_PROMPT": "ac113401feeca5ae",
    "BASELINE_TOOLS": "a738419408c0964d",
    "BASELINE_TOOL_LINES": "e811d66ba971b37f",
    "BASELINE_TOOL_LINES_V0": "c38dfceb262d48d3",
    "BUDGET_CHUNKS_SPENT": "1ffab9fac1ce7cb7",
    "BUDGET_SAME_QUERY": "f1492274b13af52e",
    "BUDGET_SEARCHES_SPENT": "67d44390e98c8ad0",
    "BUDGET_TOOLS_SPENT": "14c987dbbb00b346",
    "INSPECT_CONTEXT_DEFAULT": "f9f8923a15fd9046",
    "INSPECT_PROMPT": "c5bfc2578789711c",
    "INSPECT_PROMPT_V1": "660ef0a993184acf",
    "JUDGE_PROMPT": "1ba587e10293c085",
    "LOCATE_ASK": "23de169350c6928c",
    "LOCATE_TIGHT": "9f10536df1a3f1a7",
    # design 44 (experiments/privframe-rag-v1/harness): the completion checks and status notice (B) and the grader with rubric m2a-rubric-v1 (D),
    # frozen before their stages ran
    "M44_CHECK": "05f136f19eaf08e3",
    "M44_CHECKS_RETURNED": "c63f8179b115386d",
    "M44_GRADER_FIELDS": "21143c6f2b0c1e87",
    "M44_GRADER_ISSUE": "e384ef633b66dcbb",
    "M44_GRADER_RETURNED": "f3b49575fef5df35",
    "M44_GRADER_SYSTEM": "f2cf2283e0033515",
    "M44_GRADER_WHERE": "074b3f67f79a2185",
    "M44_PACKET": "2ad1da674896bae7",
    "M44_PACKET_CAP": "fc4d939e9f7bb89c",
    "M44_PACKET_CUT": "133c9f8067a9d16b",
    "M44_PACKET_NONE": "00987131a64e54e6",
    "M44_RUBRIC": "23188a80b0cb4dbe",
    "M44_RUBRIC_NAMES": "5f7f8f13c8627e51",
    "M44_STATUS": "2218d4ba08aeacf9",
    "M44_STATUS_ANSWER": "04663c7a861209de",
    "M44_STATUS_CONFIRMED": "3e18dde154210fee",
    "M44_STATUS_NONE": "72ea3d64ace5bc94",
    "M44_STATUS_UNCONFIRMED": "6285043a44bfe4fb",
    # design 45 (experiments/privframe-rag-v1/harness/45-evidence-supervisor.md): the evidence supervisor D′ (rubric m2a-evidence-v1),
    # frozen before its grader-only probe ran
    "M45_GRADER_FIELDS": "8a5e0ed2d7499515",
    "M45_GRADER_ISSUE": "3e854891c26df170",
    "M45_GRADER_QUOTE": "df6a813c5d95ca02",
    "M45_GRADER_RETURNED": "f053d8956311a5b3",
    "M45_GRADER_SYSTEM": "20455ddeb0719cf1",
    "M45_REGRADE_FIELDS": "c72b1b38289133e1",
    "M45_REGRADE_GAPS": "15f40649839b58ea",
    "M45_REGRADE_SYSTEM": "056b7e6bff1eff4b",
    "M45_RUBRIC": "d9084df63cf779a1",
    "NUDGE_FINALIZE": "1a40d62f2441b19d",
    "PERSON_PROMPT": "0eb07b534609d04f",
    "PERSON_PROMPT_V1": "2989b1bfacecadcf",
    # experiments/vlm-person-input: B0 (independent-v2) and B3 (independent-v2-boxed-crops, ADR-0025)
    "PERSON_PROMPT_V2": "d4ee329c75f98819",
    "PERSON_PROMPT_V2_BOXED_CROPS": "a732790fd14be65b",
    "PLANNER_PROMPT": "041b82d361a95baf",
    "PLANNER_RETRY": "49b0fadb82a75aab",
    "PROBE_ANALYST_TASK": "85d58a5c21f52105",
    "QUERY_PROMPT": "71cd5dd82632d735",
    "RESPONDER_INSTRUCTIONS": "3ccacd93e2eafc96",
    "SAMECHECK_ASK": "13abc2a16c7808df",
    "SCENE_NOTE_V1": "7eaabada48433a11",
    "SCENE_PROMPT": "792f9c5cbb3e4f3b",
    # the scene text of every independent-v2 run (experiments/vlm-fields/baseline.md, 8a85a9d2dc03); V3 is its own name
    "SCENE_PROMPT_V2": "8a85a9d2dc03104c",
    "SHARED_TOOLS": "d7b5925b6b075603",
    "SINGLE_ANSWER": "ce78e531e446b7e5",
    "SINGLE_ANSWERS": "99f26dc259eeb32b",
    "SINGLE_ANSWER_DECLARED": "33b5d40eaf2e9d4a",
    "SINGLE_ANSWER_DEFERRED": "485966e4646d50a3",
    "SINGLE_ANSWER_UNDECLARED": "2bcdf1aff7a2264f",
    "SINGLE_ANSWER_UNKNOWN": "0e4b2023fe94c074",
    "SINGLE_ASK_NONE": "8951f209ca0fb318",
    "SINGLE_BRIEF_BUDGET": "6212a6e620c5ab80",
    "SINGLE_BRIEF_FACT": "f258785e1dce5a55",
    "SINGLE_BRIEF_FACTS": "ffd65a1ed6166c15",
    "SINGLE_BRIEF_NO_FACTS": "0efd2992e0749e2c",
    "SINGLE_BRIEF_REEVAL": "e1e31a931648d3ef",
    "SINGLE_BRIEF_SEARCH_BUDGET": "0c1d4c7bd0959387",
    "SINGLE_FIELDS": "33c81dde99225a67",
    "SINGLE_INSPECT_ANSWER": "5aea77c1f0f5e7c9",
    "SINGLE_INSPECT_CONTEXT_SPAN": "c583e853a96bfcff",
    "SINGLE_INSPECT_CONTEXT_TARGET": "cfbb4aebc3ffa586",
    "SINGLE_INSPECT_FAILED": "57ae5ef9c07ba101",
    "SINGLE_INSPECT_OBSERVED": "f077bb9d31131bcf",
    "SINGLE_NOTICED": "911df981b804cef6",
    "SINGLE_PROMPT_BODY": "53849c3ec8a42801",
    "SINGLE_PROMPT_DECISIONS": "29bfd4c902235d6c",
    "SINGLE_PROMPT_GROUNDED": "e9891333e0f4c589",
    "SINGLE_PROMPT_HEAD": "4018f262f9f47e83",
    "SINGLE_PROMPT_TAIL": "9b55e8125f2b1b9c",
    "SINGLE_PROMPT_UNGROUNDED": "18d9e4040374b16d",
    "SINGLE_QUESTION_SKIPPED": "fd0527e4f9615e23",
    "SINGLE_RETURNED": "b8c0a7a450aa3415",
    "SINGLE_TOOLS": "c45d70f4a0220777",
    "assembled.baseline.excerpt-v0": "021ea51bcfceb554",
    "assembled.baseline.structured": "ac113401feeca5ae",
    "assembled.single.nosearch": "ef740660c0cff5f4",
    "assembled.single.search": "83fb4679fc7bdcb6",
    "tools.baseline.excerpt-v0.nosearch": "6a09274979d4424b",
    "tools.baseline.excerpt-v0.search": "4d954c075b24646b",
    "tools.baseline.structured.search": "9760977ebf301af9",
    "tools.single.structured.nosearch": "c562040577e9be54",
    "tools.single.structured.search": "7a07ebe357b7afaa",
}


def test_the_texts_the_conditions_were_measured_with_are_unchanged():
    now = current()
    changed = sorted(name for name, value in MEASURED.items() if now.get(name) != value)
    assert not changed, f"측정에 쓴 글이 바뀌었습니다: {changed}. 측정한 글은 그대로 두고 새 글은 새 이름과 부품의 새 후보로 더하세요. 일부러 바꿨다면 설계 25의 25.9절에 적고 MEASURED를 고치세요."


def test_the_texts_models_read_are_written_in_owned_prompt_modules():
    """Instructions stay in the declared owners' prompt modules, not execution code."""
    prompt_modules = {
        "core/video/analysis/scene/prompts.py", "core/video/analysis/person/prompts.py",
        "core/video/analysis/text_plate/prompts.py", "core/video/vlm/prompts.py", "core/analyst/prompts.py",
        "core/rag/prompts.py", "core/workflow/prompts.py", "harness/prompts.py",
    }
    elsewhere = []
    for path in sorted(SRC.rglob("*.py")):
        if path.relative_to(SRC).as_posix() in prompt_modules or path.parent.name == "harness" and path.name == "smoke.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:  # module-level text constants
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                text = node.value.value
                if len(text) >= 150 and any("가" <= ch <= "힣" for ch in text):
                    elsewhere.append(f"{path.relative_to(SRC)}:{node.lineno}")
        for node in ast.walk(tree):  # a tool's description is the text the model reads about it
            if isinstance(node, ast.FunctionDef) and any((isinstance(d, ast.Name) and d.id == "tool") or (isinstance(d, ast.Call) and getattr(d.func, "id", "") == "tool") for d in node.decorator_list):
                if ast.get_docstring(node) or not any(isinstance(d, ast.Call) and any(k.arg == "description" for k in d.keywords) for d in node.decorator_list):
                    elsewhere.append(f"{path.relative_to(SRC)}:{node.lineno} @tool {node.name}")
    assert not elsewhere, f"모델이 읽는 글은 담당 영역의 prompts.py에 둡니다: {elsewhere}"


def test_every_field_description_comes_from_the_tables_and_none_is_left_over():
    for module, table in ((casework, P.SINGLE_FIELDS), (analyst, P.BASELINE_FIELDS)):
        for model, fields in table.items():
            declared = getattr(module, model).model_fields
            assert set(fields) <= set(declared), (model, set(fields) - set(declared))
            for name, field in declared.items():
                assert field.description == fields.get(name), (module.__name__, model, name)


def test_a_tool_description_reaches_the_model_in_the_shape_it_was_measured_in():
    """The descriptions were docstrings: the model got the first line as it is and the rest indented by eight spaces."""
    assert prompt_tools.tool_text("첫 줄\n둘째 줄\n\nArgs:\n    q: 질문") == "첫 줄\n        둘째 줄\n\n        Args:\n            q: 질문"
    tools = {t["function"]["name"]: t["function"]["description"] for t in tool_schemas("single", "structured", True)}
    assert tools["inspect_visual"] == prompt_tools.tool_text(P.SINGLE_TOOLS["inspect_visual"]) and tools["search_law"] == prompt_tools.tool_text(P.SHARED_TOOLS["search_law"])
