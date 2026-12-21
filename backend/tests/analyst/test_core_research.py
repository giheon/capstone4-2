"""The delegated structure (analyst.structure = delegated; design 21 §8, stage 3): the lead hands research to a
research agent, whose evidence, opened documents and budget use become the run's."""
from types import SimpleNamespace

import pytest
from tests.conftest import manager_for
from langchain_core.messages import HumanMessage, ToolMessage

from privframe.core.analyst import prompts
from privframe.core.analyst.agents import casework, research


@pytest.fixture
def delegated(workspace):
    settings, clip = workspace
    manager = manager_for(settings)
    case = manager.create(clip, "clip.mp4", overrides={"analyst.structure": "delegated", "analyst.rules": "r2"})
    yield manager, case
    manager.close()


def test_a_case_runs_with_the_lead_handing_research_to_the_research_agent(delegated):
    manager, case = delegated
    assert manager.wait(case, 120) == "AWAITING_ANSWERS", case.detail.get("error")
    calls = [e for e in case.events if e["kind"] == "tool.call"]
    lead = [e["tool"] for e in calls if e.get("agent") == "legal_analyst"]
    assert lead[0] == "research" and "search_law" not in lead  # the lead does not search itself
    inner = [e for e in calls if e["tool"] in ("search_law", "report")]
    assert [e["tool"] for e in inner] == ["search_law", "report"] and all(e.get("agent") != "legal_analyst" for e in inner)
    note = next(e["text"] for e in case.events if e["kind"] == "tool.result" and e["tool"] == "research")
    assert note.startswith("조사 노트 · ") and "고정 응답 인용" in note and "실행 전체에서 남은 예산: 질의 11개" in note
    system = [e["text"] for e in case.events if e["kind"] == "message" and e.get("role") == "system"]
    assert any("[조사 맡기기]" in text for text in system) and any(text == prompts.RESEARCH_PROMPT for text in system)
    question = next(q for q in case.detail["questions"] if q["status"] == "pending")
    manager.resume(case, "questions", {question["id"]: "public"}, "공개")
    assert manager.wait(case, 120) == "AWAITING_REVIEW", case.detail.get("error")
    state = manager.state(case)
    cited = {c["id"] for a in state["analyses"] for c in a.get("citations") or []}
    assert cited and cited <= set(state["evidence"])  # what the lead cited is evidence the research agent received
    priced = {e.get("agent") for e in case.events if e["kind"] == "llm"}
    assert {"legal_analyst", "legal_analyst/tools"} <= priced  # the research agent's model calls are counted (under the lead's tools)


def test_what_the_research_calls_spent_and_opened_is_read_from_the_lead_s_messages():
    messages = [
        HumanMessage("[관찰] …"),
        ToolMessage("조사 노트 · A", name="research", tool_call_id="r1", additional_kwargs={"queries": 3, "chunks": 14, "opened": ["prec-1"]}),
        ToolMessage("조사 노트 · B", name="research", tool_call_id="r2", additional_kwargs={"queries": 2, "chunks": 9, "opened": ["pipa", "prec-1"]}),
        ToolMessage("원문", name="get_document", tool_call_id="g1", additional_kwargs={"doc": "detc-2"}),
    ]
    assert research.spent(messages) == (5, 23) and research.opened_by_research(messages) == {"prec-1", "pipa"}


def test_a_note_is_sent_back_once_for_ids_not_received_and_judgments_without_a_comparison():
    evidence = {"pipa#제17조": {"kind": "law"}, "prec-1#판례내용@10": {"kind": "prec"}}
    note = {"findings": [
        {"evidence_id": "pipa#제17조", "role": "rule", "relevance_ko": "", "quote": ""},
        {"evidence_id": "prec-1#판례내용@10", "role": "application", "relevance_ko": "", "quote": "", "comparison": None},
        {"evidence_id": "pipa#제99조", "role": "rule", "relevance_ko": "", "quote": ""},
    ]}  # fmt: skip
    issues = research.check_note(note, evidence)
    assert [i.split(":")[0] for i in issues] == ["prec-1#판례내용@10", "pipa#제99조"]


def test_the_delegated_structure_is_the_single_agent_on_rules_r2_without_its_own_search():
    def deps(structure: str, search: bool = True):
        parts = {"analyst.structure": structure, "analyst.rules": "r1"}
        services = SimpleNamespace(part=lambda name: SimpleNamespace(candidate=SimpleNamespace(id=parts[name])))
        return SimpleNamespace(services=services, search=search)

    assert casework.delegated(deps("delegated")) and casework.rules_of(deps("delegated")) == "r2"
    assert not casework.delegated(deps("single")) and casework.rules_of(deps("single")) == "r1"
    assert not casework.delegated(deps("delegated", search=False))  # nothing to hand over without retrieval
    text = prompts.delegated_system_prompt(question_rounds=3, free_questions=4)
    assert "[조사 맡기기]" in text and "[답을 받은 뒤]" in text and "직접 검색하지 않고" in text
    single = prompts.single_system_prompt(search=True, question_rounds=3, free_questions=4, rules="r2")
    assert text.replace(prompts.DELEGATED_PROMPT_GROUNDED, prompts.SINGLE_PROMPT_GROUNDED).replace(prompts.DELEGATED_PROMPT_RESEARCH, "") == single  # the only differences
