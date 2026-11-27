"""The issue judge (scoring rules 2.2): what it reads of a run, how its reply is kept, and how it is held to hand labels."""
from __future__ import annotations

import json
from pathlib import Path

import yaml

from privframe.harness import issuejudge
from privframe.service import goldset


def gold(tmp_path: Path) -> goldset.Gold:
    folder = tmp_path / "X1"
    folder.mkdir()
    (folder / "card.yaml").write_text(yaml.safe_dump({"id": "X1", "persons": [{"id": "P1"}]}), encoding="utf-8")
    (folder / "gold_decision.yaml").write_text(yaml.safe_dump({"id": "X1", "decisions": []}), encoding="utf-8")
    legal = {"issues": [{"id": "L05", "question": "침묵이 동의인가", "note": "아니다"}, {"id": "L09", "question": "촬영이 허용되는가", "note": "허용된다"}], "wrong_conclusion": [{"text": "침묵은 동의다"}]}
    (folder / "gold_legal.yaml").write_text(yaml.safe_dump(legal, allow_unicode=True), encoding="utf-8")
    (folder / "gold_interaction.yaml").write_text("required_facts: []\n", encoding="utf-8")
    (folder / "gold_visual.csv").write_text("frame,time_sec,target,x,y,w,h,scope,visible,source,poly,shot_id\n", encoding="utf-8")
    return goldset.load(folder, {})


def test_the_judge_reads_the_results_and_every_search_of_a_run(tmp_path):
    events = [
        {"kind": "tool.call", "agent": "legal_analyst", "tool": "search_law", "args": json.dumps({"queries": ["게시 동의 방법"], "issue": "동의의 방법"})},
        {"kind": "tool.call", "agent": "legal_analyst", "tool": "research", "args": {"issue": "촬영의 허용", "find": "이동형 기기 촬영 요건"}},
        {"kind": "tool.call", "agent": "legal_analyst/tools", "tool": "search_law", "args": {"queries": ["이동형 영상정보처리기기 업무 목적"]}},
        {"kind": "tool.call", "agent": "legal_analyst", "tool": "finalize", "args": "{}"},
    ]
    state = {"analyses": [{"id": "A-1", "applicability": "applies", "targets": ["person-1"], "question": "손님 얼굴을 게시해도 되는가", "reasoning": "동의가 없다"}], "requirements": [{"id": "REQ-1", "targets": ["person-1"], "scope": "face", "statement": "가린다"}]}
    seen = issuejudge.material(state, events)
    assert [s["by"] for s in seen["searches"]] == ["analyst", "handed_over", "research_agent"] and seen["searches"][0]["issue"] == "동의의 방법"
    text = issuejudge.judge_input(gold(tmp_path), seen)
    assert "- L05: 침묵이 동의인가\n  정답의 판단: 아니다" in text and "[정답이 틀렸다고 적은 결론]\n- 침묵은 동의다" in text
    assert "분석가 · 쟁점: 동의의 방법: 게시 동의 방법" in text and "조사 맡김 · 쟁점: 촬영의 허용: 이동형 기기 촬영 요건" in text
    # `queries` sent as one string is one query, not one per character (design 27 §27.10)
    one = issuejudge.material(state, [{"kind": "tool.call", "agent": "legal_analyst", "tool": "search_law", "args": json.dumps({"queries": "게시 동의 방법"})}])
    (tmp_path / "one").mkdir()
    assert one["searches"][0]["queries"] == ["게시 동의 방법"] and "- 분석가: 게시 동의 방법" in issuejudge.judge_input(gold(tmp_path / "one"), one)
    # a search that did not run (refused by the tool's schema, blocked by a budget) is not read as a search (design 27 §27.11)
    tried = [
        {"kind": "tool.call", "agent": "legal_analyst", "tool": "search_law", "call": "a", "args": {"queries": ["거절된 질의"], "kinds": "law"}},
        {"kind": "tool.result", "agent": "legal_analyst", "tool": "search_law", "call": "a", "ok": "False", "text": "Error invoking tool 'search_law' with kwargs …"},
        {"kind": "tool.call", "agent": "legal_analyst", "tool": "search_law", "call": "b", "args": {"queries": ["예산에 막힌 질의"]}},
        {"kind": "tool.result", "agent": "legal_analyst", "tool": "search_law", "call": "b", "ok": "False", "text": "검색 예산(질의 12개)이 끝났습니다."},
        {"kind": "tool.call", "agent": "legal_analyst", "tool": "search_law", "call": "c", "args": {"queries": ["실행된 질의"]}},
        {"kind": "tool.result", "agent": "legal_analyst", "tool": "search_law", "call": "c", "ok": "True", "text": "규범 1 — 1건"},
    ]
    assert [s["queries"] for s in issuejudge.material(state, tried)["searches"]] == [["실행된 질의"]]


def test_a_reply_is_kept_per_issue_and_several_readings_are_put_to_a_vote(tmp_path):
    g = gold(tmp_path)
    reply = {"issues": [{"id": "L05", "raised": True, "searched": True, "judgment": "wrong", "sentence": "침묵은 동의다"}, {"id": "L99", "raised": True}], "unmatched": ["A-3"]}
    kept = issuejudge.parse(reply, g)
    assert kept["issues"]["L05"]["judgment"] == "wrong" and kept["issues"]["L05"]["sentence"] == "침묵은 동의다"
    assert kept["issues"]["L09"] is None and kept["unmatched"] == ["A-3"]  # an issue the reply left out is not judged; one not in the answers is dropped
    not_raised = issuejudge.parse({"issues": [{"id": "L05", "raised": False, "judgment": "right"}, {"id": "L09", "raised": True, "judgment": "maybe"}]}, g)
    assert not_raised["issues"]["L05"]["judgment"] is None and not_raised["issues"]["L09"]["judgment"] == "invalid"
    a = issuejudge.parse({"issues": [{"id": "L05", "raised": True, "searched": False, "judgment": "right"}, {"id": "L09", "raised": False}], "unmatched": ["A-3", "A-4"]}, g)
    b = issuejudge.parse({"issues": [{"id": "L05", "raised": False, "searched": True}, {"id": "L09", "raised": False}], "unmatched": ["A-3"]}, g)
    c = issuejudge.parse({"issues": [{"id": "L05", "raised": True, "searched": True, "judgment": "unclear"}, {"id": "L09", "raised": True, "judgment": "right"}], "unmatched": ["A-3"]}, g)
    voted = issuejudge.majority([a, b, c])
    assert voted["issues"]["L05"]["raised"] is True and voted["issues"]["L05"]["searched"] is True and voted["issues"]["L09"]["raised"] is False
    assert voted["issues"]["L05"]["judgment"] == "right" and voted["unmatched"] == ["A-3"]  # a judgment tie goes to the first reading
    tie = issuejudge.majority([a, b])
    assert tie["issues"]["L05"]["raised"] is True  # a tie goes to the first reading


def test_the_judge_is_held_to_hand_labels_issue_by_issue():
    labels = {"case-1": {"item": "R01", "L05": {"raised": False, "searched": False}, "L09": {"raised": True, "searched": True, "judgment": "right"}}, "case-2": {"item": "R01", "L05": {"raised": True, "searched": True, "judgment": "wrong"}}}
    verdicts = {
        "case-1": {"issues": {"L05": {"raised": True, "searched": False, "judgment": "right"}, "L09": {"raised": True, "searched": True, "judgment": "unclear"}}},
        "case-2": None,
    }
    result = issuejudge.agreement(labels, verdicts)
    assert result["pairs"] == 3 and result["judged"] == 2
    assert result["raised"]["agree"] == 1 and result["raised"]["off"] == ["R01 se-1 L05: 표 False · 판정 True"]
    assert result["searched"] == {"pairs": 2, "agree": 2, "off": []}
    assert result["judgment"]["pairs"] == 1 and result["judgment"]["agree"] == 0  # judged only where both call the issue raised
