"""Rules m1 (design 35): the candidate goes to code that knows it and runs as nothing else, the parts it cannot run
with stop the run, its tool inputs carry the confirmed descriptions, and the scripted stand-in speaks its form."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from conftest import PIPELINE
from langchain_core.messages import HumanMessage, ToolMessage
from langchain_core.tools import StructuredTool

from privframe.core import prompts as P
from privframe.core.agents import analyst, casework, casework_m1
from privframe.core.domain import Analysis, Decision, Question, QuestionOption, Requirement
from privframe.core.fixture import FixtureAnalyst
from privframe.core.pipeline import load_catalog, load_profile, resolve


def services(**selections: str) -> SimpleNamespace:
    chosen = resolve(load_catalog(PIPELINE), load_profile(PIPELINE, "claude-api"), {slot.replace("_", "."): value for slot, value in selections.items()})
    return SimpleNamespace(part=chosen.part, param=lambda name, default: default, index=lambda: None, store=None)


def deps(**selections: str) -> analyst.AnalystDeps:
    return analyst.AnalystDeps(services=services(**selections), understanding=None, asset=None, vision=None, targets=[], times=[0.0], search=True)


# ---------- the candidate and its dispatch ----------


def test_every_rules_candidate_of_the_catalog_goes_to_code_that_knows_it():
    """A candidate the catalog has and the code does not know used to run as r1 without a word (design 35 §5.1)."""
    slot = next(s for s in load_catalog(PIPELINE).slots if s.id == "analyst.rules")
    ids = [c.id for c in slot.candidates]
    assert sorted(ids) == sorted([*casework.RULES, casework_m1.RULES]) and slot.default == "r2"
    for rules in casework.RULES:
        assert casework.rules_of(deps(analyst_structure="single", analyst_rules=rules)) == rules
        assert P.single_system_prompt(search=True, question_rounds=3, free_questions=4, rules=rules)


def test_rules_the_single_agent_does_not_know_stop_instead_of_running_as_r1():
    with pytest.raises(ValueError, match="m1"):
        casework.rules_of(deps(analyst_structure="single", analyst_rules="m1"))
    for unknown in ("m1", "r9"):
        with pytest.raises(ValueError, match=unknown):
            P.single_system_prompt(search=True, question_rounds=3, free_questions=4, rules=unknown)
    # the delegated structure is written on r2 and runs with it whatever the part says: as before
    assert casework.rules_of(deps(analyst_structure="delegated", analyst_rules="r5")) == "r2"


@pytest.mark.parametrize(
    ("selections", "named"),
    [
        ({"analyst_structure": "delegated"}, "analyst.structure = delegated"),
        ({"analyst_structure": "baseline"}, "analyst.structure = baseline"),
        ({"analyst_structure": "single", "analyst_verifier": "claims-v1"}, "analyst.verifier = claims-v1"),
        ({"analyst_structure": "single", "rag_retrieval": "none"}, "rag.retrieval = none"),
    ],
)
def test_rules_m1_stop_with_a_part_they_are_not_written_for(selections, named):
    with pytest.raises(casework_m1.Unsupported, match=named):
        casework_m1.check_supported(services(analyst_rules="m1", **selections))


def test_rules_m1_run_with_the_single_agent_retrieval_and_no_verification_agent():
    casework_m1.check_supported(services(analyst_rules="m1", analyst_structure="single"))
    casework_m1.check_supported(services(analyst_rules="m1", analyst_structure="single", analyst_intake="people-v1"))


# ---------- the contract: new fields say nothing under the other rules ----------


def test_the_fields_added_for_rules_m1_are_absent_from_what_the_other_rules_store():
    """A new field with a value by default would appear in every stored result of the measured rules."""
    analysis = Analysis(id="A-1", question="q", applicability="applies", reasoning="r").wire()
    requirement = Requirement(id="REQ-1", statement="s", targets=["person-1"]).wire()
    decision = Decision(id="D-1", target_id="person-1", target_label="인물 1", scope="face", method="mosaic", ranges=[(0.0, 1.0)], rationale="r").wire()
    question = Question(id="Q1", fact_key="k", round=1, prompt="p", options=[QuestionOption(value="a", label="A")], basis="b").wire()
    assert "conclusion" not in analysis and "necessity" not in requirement and "necessity" not in decision and "answerText" not in question
    assert Analysis(id="A-1", question="q", applicability="settled", reasoning="r", conclusion="c").wire()["conclusion"] == "c"
    assert Requirement(id="REQ-1", statement="s", targets=["person-1"], necessity="recommended").wire()["necessity"] == "recommended"


# ---------- the scripted stand-in (FR-13) speaks the form of rules m1 ----------

BRIEF = "\n".join([P.M1_OBSERVATION["head"], P.M1_OBSERVATION["targets"], "- person-1 (인물 1)", "    처리 가능 범위: 얼굴(face) · 전신(body)", "- text-1 (명찰): 김민지 · 등장 구간 0.0~2.0초 · 처리 가능 범위: 글자(text)"])


def m1_tools() -> list[StructuredTool]:
    noop = lambda **kwargs: ""  # noqa: E731
    return [
        StructuredTool.from_function(noop, name="search_law", description=P.M1_TOOLS["search_law"]),
        StructuredTool.from_function(noop, name="ask_user", description=P.M1_TOOLS["ask_user"], args_schema=casework_m1.AskIn),
        StructuredTool.from_function(noop, name="finalize", description=P.M1_TOOLS["finalize"], args_schema=casework_m1.FinalizeIn),
    ]


def call_of(model: FixtureAnalyst, messages: list) -> dict:
    return model._generate(messages).generations[0].message.tool_calls[0]


def test_the_stand_in_searches_asks_per_person_and_submits_in_the_form_of_rules_m1():
    model = FixtureAnalyst().bind_tools(m1_tools())
    assert model.mission
    messages: list = [HumanMessage(BRIEF)]
    search = call_of(model, messages)
    assert (search["name"], list(search["args"])) == ("search_law", ["queries"])
    messages.append(ToolMessage("규범 1 — 1건\n\n[규범]\n[pipa#제17조] 개인정보 보호법 제17조", name="search_law", tool_call_id=search["id"]))

    ask = call_of(model, messages)
    asked = casework_m1.AskIn.model_validate(ask["args"]).questions
    assert ask["name"] == "ask_user" and [(q.fact_key, q.targets) for q in asked] == [("purpose.publication_scope", []), ("consent.this_use", ["person-1"])]
    answers = [
        P.M1_ANSWER.format(question="Q1", key="purpose.publication_scope", target="", prompt=asked[0].prompt_ko, answer="불특정 다수에게 공개"),
        P.M1_ANSWER.format(question="Q2", key="consent.this_use", target=P.M1_ANSWER_TARGET.format(target="person-1"), prompt=asked[1].prompt_ko, answer=P.M1_ANSWER_UNKNOWN),
    ]
    messages.append(ToolMessage(P.M1_ANSWERS.format(lines="\n".join(answers)), name="ask_user", tool_call_id=ask["id"]))

    final = call_of(model, messages)
    submitted = casework_m1.FinalizeIn.model_validate(final["args"])
    assert final["name"] == "finalize" and submitted.limits == []
    assert [(a.id, [x.evidence_id for x in a.authorities], a.affected_targets, a.question_ids) for a in submitted.analyses] == [("A-1", ["pipa#제17조"], ["person-1", "text-1"], ["Q1", "Q2"])]
    assert [(d.targets, d.treatment, [(m.scope, m.necessity) for m in d.masks]) for d in submitted.decisions] == [(["person-1"], "mask", [("face", "required")]), (["text-1"], "mask", [("text", "required")])]


def test_the_stand_in_keeps_everything_when_the_video_stays_private_and_states_what_it_could_not_settle():
    model = FixtureAnalyst(ask=False).bind_tools(m1_tools())
    held = [HumanMessage(BRIEF + "\n\n" + P.M1_BRIEF_ANSWERS.format(lines=P.M1_ANSWER.format(question="Q1", key="purpose.publication_scope", target="", prompt="…", answer="공개하지 않고 보관(다른 사람에게 보여 주지 않음)"))), ToolMessage("검색 결과가 없음(질의 1개).", name="search_law", tool_call_id="fx-1")]  # fmt: skip
    kept = casework_m1.FinalizeIn.model_validate(call_of(model, held)["args"])
    assert [(d.treatment, d.masks) for d in kept.decisions] == [("keep", []), ("keep", [])]
    assert [(limit.kind, limit.about_analyses) for limit in kept.limits] == [("uncertainty", ["A-1"])] and kept.analyses[0].authorities == []  # no authority: said as an uncertainty linked to the analysis
    unanswered = casework_m1.FinalizeIn.model_validate(call_of(model, [HumanMessage(BRIEF), held[1]])["args"])
    assert [d.treatment for d in unanswered.decisions] == ["mask", "mask"] and len(unanswered.limits) == 2


def test_the_stand_in_can_send_a_first_submission_that_cites_an_unknown_id():
    model = FixtureAnalyst(ask=False, bad_first_submission=True).bind_tools(m1_tools())
    found = ToolMessage("[pipa#제17조] 개인정보 보호법 제17조", name="search_law", tool_call_id="fx-1")
    first = call_of(model, [HumanMessage(BRIEF), found])
    assert first["args"]["analyses"][0]["authorities"][0]["evidence_id"] == "unknown#없는근거"
    again = call_of(model, [HumanMessage(BRIEF), found, ToolMessage(P.M1_RETURNED.format(issues="- …", left=2), name="finalize", tool_call_id=first["id"])])
    assert again["args"]["analyses"][0]["authorities"][0]["evidence_id"] == "pipa#제17조"
