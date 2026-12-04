"""The check of the analyst's tool calls (design 27 §27.11): what it reports and warns about, on logs shaped like the
recorded ones."""
from __future__ import annotations

import json

from privframe.core.analyst import prompts
from privframe.harness import toolaudit

REFUSED = "Error invoking tool 'search_law' with kwargs (…) with error:\n FIELD: Input should be a valid list\n Please fix the error and try again."
FOUND = "규범 1 — 1건 (질의 1개)\n\n[규범]\n[pipa#제17조] 개인정보 보호법 제17조"


def search(call: str, args: dict, ok: bool = True, text: str = FOUND, agent: str = "legal_analyst") -> list[dict]:
    return [{"kind": "tool.call", "agent": agent, "tool": "search_law", "call": call, "args": json.dumps(args, ensure_ascii=False)},
            {"kind": "tool.result", "agent": agent, "tool": "search_law", "call": call, "ok": str(ok), "text": text}]  # fmt: skip


def test_a_clean_run_has_no_warning_and_a_string_query_is_only_noted():
    audited = toolaudit.audit([*search("a", {"queries": ["동의 없는 제공"]}), *search("b", {"queries": "초상권 공표"})])
    assert toolaudit.warnings(audited) == [] and audited["notRun"] == {} and audited["stringArgs"] == {"search_law.queries": 1}


def test_a_list_argument_sent_as_a_string_and_refused_is_a_warning_even_when_the_search_was_sent_again():
    events = [*search("a", {"queries": ["제공"], "kinds": "law"}, ok=False, text=REFUSED.replace("FIELD", "kinds")), *search("b", {"queries": ["제공"], "kinds": ["law"]})]
    audited = toolaudit.audit(events)
    assert audited["notRun"] == {"search_law:schema": 1} and audited["lostSearches"] == 0
    assert toolaudit.warnings(audited) == ["목록 칸에 문자열이 와서 거절됨: search_law.kinds: Input should be a valid list (sent str)"]
    # the corrected call repeats the refused one's queries: no same-query block may come of it, and none is reported
    assert audited["falseBlocks"] == []


def test_a_block_the_budget_rule_would_not_make_is_found_and_a_real_one_is_not():
    spent = prompts.BUDGET_SEARCHES_SPENT.format(limit=12)
    # what happened in rules r6 before 31feb2d: three strings counted four each, the fourth search was blocked at 3 queries run
    false = toolaudit.audit([*(e for i in range(3) for e in search(f"s{i}", {"queries": f"질의 {i}"})), *search("x", {"queries": ["질의 3"]}, ok=False, text=spent)])
    assert false["falseBlocks"] == [{"why": "searchBudget", "ran": 3, "asked": 1, "limit": 12}] and false["lostSearches"] == 1
    assert toolaudit.warnings(false)[:2] == ["검색 예산의 차단 1건이 예산 규칙과 맞지 않음", "거절되거나 막힌 검색 뒤에 성공한 검색이 없음 (그 검색을 잃음)"]
    real = toolaudit.audit([*(e for i in range(3) for e in search(f"s{i}", {"queries": [f"{i}-{j}" for j in range(4)]})), *search("x", {"queries": ["하나 더"]}, ok=False, text=spent)])
    assert real["falseBlocks"] == [] and toolaudit.warnings(real) == []  # 12 queries ran: the budget was spent, nothing lost


def test_a_same_query_block_is_right_only_for_a_query_that_ran():
    same = prompts.BUDGET_SAME_QUERY
    right = toolaudit.audit([*search("a", {"queries": ["제공"]}), *search("b", {"queries": ["제공"]}, ok=False, text=same)])
    wrong = toolaudit.audit([*search("a", {"queries": ["제공"]}, ok=False, text=REFUSED.replace("FIELD", "queries")), *search("b", {"queries": ["제공"]}, ok=False, text=same)])
    assert right["falseBlocks"] == [] and [b["why"] for b in wrong["falseBlocks"]] == ["sameQuery"]


def test_the_report_of_several_runs_names_the_runs_to_look_at(tmp_path):
    clean, broken = tmp_path / "c1", tmp_path / "c2"
    for folder, events in ((clean, search("a", {"queries": ["제공"]})), (broken, search("a", {"queries": "제공"}, ok=False, text=REFUSED.replace("FIELD", "queries")))):
        folder.mkdir()
        (folder / "events.jsonl").write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events), encoding="utf-8")
    totals, lines = toolaudit.report([("R01", clean), ("R02", broken), ("R03", tmp_path / "none")])
    assert totals["runs"] == 2 and totals["notRun"] == {"search_law:schema": 1}
    assert lines[0] == "R02 c2: 거절되거나 막힌 검색 뒤에 성공한 검색이 없음 (그 검색을 잃음)" and lines[-1] == "R03 none: 이벤트 기록 없음"
    assert "경고 R02 c2" in toolaudit.summary_text(totals, lines)
