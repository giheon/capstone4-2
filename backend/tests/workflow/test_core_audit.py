"""The deterministic audit (core/analyst/audit.py) and the fix it applies (core/workflow/nodes.py), on the made-up
understanding of the planner tests: person-1 (face and body) is there throughout, person-2 was never tracked."""
from types import SimpleNamespace

from tests.workflow.test_core_planner import requirement, seen, targets  # noqa: F401 - fixtures

from privframe.core.analyst.audit import auditor
from privframe.core.video.observations import understanding as views
from privframe.core.workflow.nodes import _apply_fix
from privframe.core.workflow.planner import rule_plan

BOTH = {**requirement("REQ-1", "person-1", "face"), "targets": ["person-1", "person-2"]}  # one requirement, one target of it untracked


def audit(tmp_path, understanding, targets, requirements, decisions, unsatisfied):  # noqa: F811
    path = tmp_path / "understanding.json"
    views.save(understanding, path)
    state = {"understanding": {"path": str(path)}, "plan": {"decisions": decisions, "unsatisfied": unsatisfied}, "requirements": requirements, "targets": targets}
    services = SimpleNamespace(part=lambda slot: SimpleNamespace(candidate=SimpleNamespace(adapter="fixture")))
    command = auditor(state, SimpleNamespace(context=SimpleNamespace(services=services)))
    return command.goto, command.update["findings"], command.update.get("finding_fixes") or {}


def test_a_requirement_excused_for_an_untracked_target_is_still_checked_on_its_other_targets(tmp_path, seen, targets):  # noqa: F811
    """Under the rules that do not say required or recommended, the whole requirement used to be passed over once
    one of its targets had nothing tracked: a review that released the other target was not caught."""
    decisions, unsatisfied = rule_plan([BOTH], seen)
    assert [(d["targetId"], d["method"]) for d in decisions] == [("person-1", "mosaic")] and [u["requirementId"] for u in unsatisfied] == ["REQ-1"]
    assert audit(tmp_path, seen, targets, [BOTH], decisions, unsatisfied)[:2] == ("render_original", [])  # the plan as made meets it
    released = [{**decisions[0], "method": "keep"}]
    goto, findings, fixes = audit(tmp_path, seen, targets, [BOTH], released, unsatisfied)
    assert goto == "await_audit_confirm" and [(f["type"], f["targetId"]) for f in findings] == [("requirement_unmet", "person-1")]
    assert fixes == {"F-1": {"target": "person-1", "scope": "face", "requirement": "REQ-1", "ranges": [(0.0, 10.0)]}}


def test_a_requirement_the_plan_excused_for_its_own_reason_is_passed_over_as_before(tmp_path, seen, targets):  # noqa: F811
    """A model plan may say why it does not meet a requirement whose target is tracked (planner validator): the
    audit does not turn that into a finding."""
    face = requirement("REQ-1", "person-1", "face")
    goto, findings, _ = audit(tmp_path, seen, targets, [face], [], [{"requirementId": "REQ-1", "reason": "계획이 밝힌 이유"}])
    assert (goto, findings) == ("render_original", [])
    unseen = requirement("REQ-5", "person-2", "face")  # nothing tracked at all: nothing to check
    assert audit(tmp_path, seen, targets, [unseen], [], [{"requirementId": "REQ-5", "reason": "추적 실패"}])[:2] == ("render_original", [])


def test_the_fix_restores_the_decision_that_was_made_for_the_requirement():
    """Rules m1: a required and a recommended mask of the same target and scope are two decisions. The fix of a
    required one used to change whichever came first."""
    advised = {"targetId": "person-1", "scope": "face", "method": "mosaic", "ranges": [[5.0, 8.0]], "satisfies": ["REQ-2"], "necessity": "recommended"}
    needed = {"targetId": "person-1", "scope": "face", "method": "keep", "ranges": [[0.0, 3.0]], "satisfies": ["REQ-1"], "necessity": "required"}
    decisions = [dict(advised), dict(needed)]
    _apply_fix(decisions, {"target": "person-1", "scope": "face", "requirement": "REQ-1", "ranges": [(0.0, 3.0)]}, {"targetLabel": "인물 1", "recommendation": "", "citations": []})
    assert decisions[0] == advised  # the recommended mask is as the review left it
    assert (decisions[1]["method"], decisions[1]["ranges"], decisions[1]["satisfies"], decisions[1]["source"]) == ("mosaic", [[0.0, 3.0]], ["REQ-1"], "auditor")
    # no decision of its own yet (the other rules: one decision per target and scope): the one there is takes it, as before
    only = [dict(advised)]
    _apply_fix(only, {"target": "person-1", "scope": "face", "requirement": "REQ-1", "ranges": [(0.0, 3.0)]}, {"targetLabel": "인물 1", "recommendation": "", "citations": []})
    assert len(only) == 1 and only[0]["satisfies"] == ["REQ-1", "REQ-2"] and only[0]["ranges"] == [[0.0, 3.0], [5.0, 8.0]]
