"""The run without retrieval (design 43): m2a under rag.retrieval none, the contrast to the measured m2a runs.

The analyst has no tool to search or open the corpus and names its authorities from what it knows. m2a's text
changes only where it speaks of searching; the check accepts a citation as written and still asks for support;
the contract keeps each citation as the analyst wrote it, for the scorer to match against the corpus afterwards."""
from __future__ import annotations

import privframe.core.video.geometry as geometry
import difflib
import hashlib
import json
from types import SimpleNamespace

import pytest
from tests.analyst.test_core_casework_m1 import CARD, good, services
from tests.workflow.test_core_planner import seen, targets  # noqa: F401 - person-1 (face and body), person-2 (never tracked), a name tag, a plate

from privframe.core.analyst import prompts as P
from privframe.core.analyst.agents import analyst, casework_m1

LAW_TEXT = "개인정보 보호법 제17조제1항"
CASE_TEXT = "대법원 2014. 7. 24. 선고 2012다49933 판결"


def off(rules: str = "m2a"):
    return services(analyst_rules=rules, analyst_structure="single", rag_retrieval="none")


def run_deps(seen, targets, *, retrieval: str | None = "none") -> analyst.AnalystDeps:  # noqa: F811
    given = services(analyst_rules="m2a", analyst_structure="single", **({"rag_retrieval": retrieval} if retrieval else {}))
    given.index = lambda: SimpleNamespace(chunk_at=lambda doc, unit, at: SimpleNamespace(lead="", text="…"))
    return analyst.AnalystDeps(services=given, understanding=seen, asset=SimpleNamespace(meta=SimpleNamespace(duration_s=10.0)), vision=None, targets=targets, times=[0.0, 10.0], allow_questions=True, search=retrieval is None)


def recalled_submission() -> dict:
    submission = good()
    submission["analyses"][0]["authorities"] = [
        {"evidence_id": f"  {LAW_TEXT} ", "use": "supports"},
        {"evidence_id": CASE_TEXT, "use": "distinguished", "comparison": {"issue_ko": "a", "holding_ko": "b", "material_facts_ko": "c", "same_ko": "d", "different_ko": "e", "quote": "요지: 공개된 장소의 촬영"}},
    ]
    return submission


# ---------- which run reads which text ----------


def test_only_m2a_runs_without_retrieval_and_reads_the_text_written_for_it():
    casework_m1.check_supported(off())
    rules = casework_m1.rules_of(off())
    assert (rules.id, rules.prompt, rules.fields, rules.rename, rules.limits, rules.searching) == ("m2a", P.M2A_NO_SEARCH_SYSTEM_PROMPT, P.M2A_NO_SEARCH_FIELDS, True, True, False)
    assert casework_m1.rules_of(services(analyst_rules="m2a", analyst_structure="single")) is casework_m1.RULESETS["m2a"]  # with retrieval: the measured m2a
    for other in ("m1", "m2b", "m2a-p1"):
        with pytest.raises(casework_m1.Unsupported, match="rag.retrieval = none"):
            casework_m1.check_supported(off(other))


def test_the_text_differs_from_m2a_only_where_it_speaks_of_searching():
    old, new = P.M2_SYSTEM_PROMPT.split("\n"), P.M2A_NO_SEARCH_SYSTEM_PROMPT.split("\n")
    changes = [(tag, old[i1:i2], new[j1:j2]) for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes() if tag != "equal"]
    assert [(tag, len(a), len(b)) for tag, a, b in changes] == [("delete", 2, 0), ("replace", 1, 1), ("replace", 3, 3)]
    assert changes[0][1] == P._M1_TOOL_LIST_SEARCH.strip().split("\n")
    assert changes[1][2] == [P.NO_SEARCH_CORPUS] and changes[2][2] == [P.NO_SEARCH_FIRST_LAW_BULLET, P.NO_SEARCH_AUTHORITY_BULLET, P.NO_SEARCH_EXPLORE_BULLET]
    assert not any(word in P.M2A_NO_SEARCH_SYSTEM_PROMPT for word in ("search_law", "get_document", "코퍼스", "탐색"))
    changed = {f"{m}.{f}" for m, fields in P.M2A_NO_SEARCH_FIELDS.items() for f, text in fields.items() if text != P.M2A_FIELDS[m][f]}
    assert {m: set(f) for m, f in P.M2A_NO_SEARCH_FIELDS.items()} == {m: set(f) for m, f in P.M2A_FIELDS.items()}
    assert changed == {"AuthorityIn.evidence_id", "AuthorityIn.use", "ComparisonIn.quote"}


def test_the_text_the_runs_were_made_with_is_unchanged():
    digest = lambda value: hashlib.sha256((value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)).encode("utf-8")).hexdigest()[:16]  # noqa: E731
    assert (digest(P.M2A_NO_SEARCH_SYSTEM_PROMPT), digest(P.M2A_NO_SEARCH_FIELDS)) == ("a93c9168916df75a", "371b190085f14919"), "설계 43의 RAG 없음 실행에 쓴 글이 바뀌었습니다. 새 글은 새 이름으로 더하세요."


# ---------- what the analyst is given ----------


def test_the_run_without_retrieval_has_no_tool_to_search_or_open_and_no_search_budget(seen, targets):  # noqa: F811
    deps_ = run_deps(seen, targets)
    tools = {t.name: t for t in casework_m1.build_tools(deps_)}
    assert list(tools) == ["inspect_visual", "ask_user", "finalize"]
    schema = json.dumps(tools["finalize"].tool_call_schema.model_json_schema(), ensure_ascii=False)
    assert P.NO_SEARCH_EVIDENCE_ID in schema and P.NO_SEARCH_QUOTE in schema
    assert casework_m1.MissionControl(deps_).prompt == P.M2A_NO_SEARCH_SYSTEM_PROMPT
    assert [t.name for t in casework_m1.build_tools(run_deps(seen, targets, retrieval=None))] == ["search_law", "get_document", "inspect_visual", "ask_user", "finalize"]
    budget = P.M1_BRIEF_SEARCH.split(":")[0]
    state = {"targets": targets, "questions": []}
    assert budget not in casework_m1.brief(state, seen, off(), 10.0, asking=True)
    assert budget in casework_m1.brief(state, seen, services(analyst_rules="m2a", analyst_structure="single"), 10.0, asking=True)


# ---------- the check ----------


def test_a_citation_written_from_memory_is_accepted_and_support_is_still_asked_for(seen, targets):  # noqa: F811
    state = {"evidence": {}, "questions": [CARD]}
    assert casework_m1.validate(recalled_submission(), state, run_deps(seen, targets)) == []
    # the same submission with retrieval on: nothing of it is registered
    assert f"A-1: 근거로 등록되지 않은 ID임(  {LAW_TEXT} )." in casework_m1.validate(recalled_submission(), state, run_deps(seen, targets, retrieval=None))
    blank = recalled_submission()
    blank["analyses"][0]["authorities"][0]["evidence_id"] = " "
    assert casework_m1.validate(blank, state, run_deps(seen, targets)) == ["A-1: evidence_id가 비어 있음."]
    unsupported = recalled_submission()
    unsupported["analyses"][0]["authorities"][0]["use"] = "contrary"
    assert casework_m1.validate(unsupported, state, run_deps(seen, targets)) == ["A-1: supports 근거가 없음."]


# ---------- what the rest of the case is handed ----------


def test_a_citation_written_from_memory_is_kept_as_written_with_the_kind_read_from_its_words(seen, targets):  # noqa: F811
    timeline = geometry.Timeline.build([i / 30 for i in range(300)], 10.0, seen.sample_interval, [])
    analyses, requirements, _, _ = casework_m1.to_contract(recalled_submission(), {}, seen, timeline, [CARD], searched=False)
    assert [(c["id"], c["label"], c["kind"], c["authority"], c["use"]) for c in analyses[0]["citations"]] == [
        (f"recalled:{LAW_TEXT}", LAW_TEXT, "법령", 1, "supports"),
        (f"recalled:{CASE_TEXT}", CASE_TEXT, "판례", 2, "distinguished"),
    ]
    assert analyses[0]["citations"][1]["comparison"]["quote"] == "요지: 공개된 장소의 촬영"
    assert [c["id"] for c in requirements[0]["citations"]] == [f"recalled:{LAW_TEXT}"]  # the mask of A-1 rests on what A-1 cites in support
    searched, requirements, _, _ = casework_m1.to_contract(recalled_submission(), {}, seen, timeline, [CARD])
    assert searched[0]["citations"] == [] and requirements[0]["citations"] == []  # with retrieval, an id not registered is no citation, as before


@pytest.mark.parametrize(
    ("text", "kind", "grade"),
    [
        ("개인정보 보호법 제17조제1항", "law", 1),  # an article number is not a case number
        ("민법 제750조", "law", 1),
        ("대법원 2014. 7. 24. 선고 2012다49933 판결", "prec", 2),
        ("98다12345", "prec", 2),
        ("헌법재판소 2005. 5. 26. 99헌마513", "detc", 2),
        ("2020헌마123", "detc", 2),
        ("개인정보보호위원회 2021. 4. 28. 결정 제2021-007-072호", "ppc", 2),
        ("법제처 법령해석 19-0123", "expc", 2),
        ("표준 개인정보 보호지침 제2조", "admrul", 1),
        ("영상정보처리기기 개인정보보호 가이드라인", "guideline", 3),
        ("개인정보 보호 법령 및 지침·고시 해설서", "guideline", 3),
        ("개인정보 분쟁조정위원회 조정결정", "mediation", 3),
    ],
)
def test_the_kind_and_grade_of_a_citation_are_read_from_its_words_as_the_corpus_grades_them(text, kind, grade):
    item = casework_m1.recalled(text)
    assert (item["kind"], item["authority"], item["id"], item["label"]) == (kind, grade, f"recalled:{text}", text)
