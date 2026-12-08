"""From requirements to decisions (core/workflow/planner.py). Plain logic on a made-up understanding; the planner
model is a scripted stand-in.

A 10 s clip at 30 fps analysed on every 5th frame: person-1 (face and body) is there throughout, a name tag
is read from 2.0 to 4.0 s, a plate is tracked from 5.0 to 6.7 s, person-2 was grouped but never tracked.
"""
from tests.conftest import PIPELINE
import pytest
from pydantic import ValidationError

from privframe.core.video.observations import understanding as views
from privframe.core.analyst.agents import analyst
from privframe.core.workflow import planner
from privframe.core.workflow.planner import DecisionOut, PlanOut, coverage_gap, finish_plan, make_plan, required_ranges, rule_plan, validate_plan
from privframe.core.contracts import METHOD_LABEL, SCOPE_LABEL, PersonGroup, Plate, Requirement, TextItem, Track, TrackPoint, VideoUnderstanding
from privframe.core.infra.fixture import as_fixture
from privframe.core.video.geometry import TOLERANCE_S, Timeline, visible_ranges
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
from privframe.core.infra.runtime import CostMeter, ModelCallError, Services
from privframe.core.infra.settings import CoreSettings

TIMELINE = Timeline.build([i / 30 for i in range(300)], 10.0, 5 / 30, [(0, 299)])
WHOLE = [(0.0, 10.0)]
TAG_SEEN, PLATE_SEEN = [(1.667, 4.367)], [(4.667, 7.033)]  # readings and samples held for the pad (ten frames) on both sides


def track(track_id: str, kind: str, frames, box, text: str | None = None) -> Track:
    return Track(id=track_id, kind=kind, segment="S1", points=[TrackPoint(f=f, t=f / 30, box=box, score=0.9) for f in frames], text=text)


@pytest.fixture
def seen() -> VideoUnderstanding:
    understanding = VideoUnderstanding(
        tracks=[
            track("T1", "face", range(0, 300, 5), (400.0, 200.0, 80.0, 100.0)),
            track("T2", "person", range(0, 300, 5), (340.0, 180.0, 200.0, 600.0)),
            track("TX1", "text", (60, 90, 120), (380.0, 420.0, 120.0, 30.0), text="김민지"),
            track("TP1", "plate", range(150, 201, 5), (1500.0, 900.0, 120.0, 40.0)),
        ],
        persons=[PersonGroup(id="person-1", face_tracks=["T1"], body_tracks=["T2"]), PersonGroup(id="person-2", body_tracks=["T9"])],
        texts=[TextItem(id="text-1", text="김민지", kind="nametag", tracks=["TX1"], attached_person="person-1", confidence=0.9)],
        plates=[Plate(id="plate-1", tracks=["TP1"])],
        sample_interval=5 / 30,
    )
    understanding.visible = visible_ranges(understanding, TIMELINE)
    assert understanding.visible == {"person-1:face": WHOLE, "person-1:body": WHOLE, "person-2:face": [], "person-2:body": [], "text-1:text": TAG_SEEN, "plate-1:plate": PLATE_SEEN}
    return understanding


@pytest.fixture
def targets(seen) -> list[dict]:
    return [target.wire() for target in views.build_targets(seen)]


def requirement(identifier: str, target: str, scope: str, ranges=()) -> dict:
    return Requirement(id=identifier, statement=f"{target}을(를) 식별할 수 없게 처리", targets=[target], ranges=list(ranges), derived_from=["A-1"], scope=scope).wire()


def decided(target: str, scope: str, method: str, satisfies=(), ranges=()) -> dict:
    """A decision as the planner passes it around before ids and labels are attached (wire field names)."""
    return {"targetId": target, "scope": scope, "method": method, "shape": planner.DEFAULT_SHAPE.get(scope), "ranges": list(ranges), "satisfies": list(satisfies), "analysisId": None, "rationale": "이유", "risk": "medium"}


def proposed(target: str, scope: str, method: str, satisfies=(), **extra) -> dict:
    """A decision as the model writes it."""
    return {"target_id": target, "scope": scope, "method": method, "satisfies": list(satisfies), "analysis_id": None, "rationale_ko": "이유", "risk": "medium", **extra}


FACE, NAME, PLATE, UNSEEN = (
    requirement("REQ-1", "person-1", "face"),
    requirement("REQ-2", "text-1", "text"),
    requirement("REQ-3", "plate-1", "plate"),
    requirement("REQ-5", "person-2", "face"),
)


# ---------- what can be a target ----------


def test_only_what_is_on_screen_is_a_target_and_a_mosaic_is_the_only_redaction(seen, targets):
    assert [t["id"] for t in targets] == ["person-1", "person-2", "text-1", "plate-1"] and {t["kind"] for t in targets} == {"person", "text", "plate"}
    assert set(METHOD_LABEL) == {"keep", "mosaic"} and "metadata" not in SCOPE_LABEL  # the file's own tags are not looked at
    evidence = {"pipa#제2조": {"id": "pipa#제2조", "authority": 1}}
    analysis = {"id": "A-1", "question_of_law": "제3자 얼굴", "applicability": "applies", "reasoning_ko": "", "evidence_ids": ["pipa#제2조"], "affected_targets": ["person-1"], "depends_on_facts": [], "conservative_assumption": None}

    def submit(target: str, scope: str) -> dict:
        wanted = analyst.RequirementIn(id="REQ-1", statement_ko="가림", targets=[target], scope=scope, derived_from_analysis_ids=["A-1"])
        return {"analyses": [analysis], "requirements": [wanted.model_dump()], "unresolved": []}

    assert analyst.validate_submission(submit("person-1", "face"), evidence, targets) == []
    assert analyst.validate_submission(submit("person-1", "text"), evidence, targets) == ["REQ-1: 대상 person-1에는 scope 'text'를 쓸 수 없습니다 (body · face)."]
    assert analyst.sanitize(submit("person-1", "text"), evidence, targets, [])["requirements"] == []
    for scope in ("region", "metadata"):
        with pytest.raises(ValidationError):
            analyst.RequirementIn(id="REQ-1", statement_ko="x", targets=["person-1"], scope=scope, derived_from_analysis_ids=["A-1"])


# ---------- is a requirement met? ----------


def test_without_retrieval_the_analyst_has_nothing_to_search_and_needs_no_citation(seen, targets):
    """rag.retrieval = none is the run without RAG (design 24): no search, no document reading, no knowledge
    file, and a judgement is accepted without evidence ids because there is nothing to cite."""
    from types import SimpleNamespace

    from privframe.core.rag.retrieval import OFF, support

    chosen = resolve(load_catalog(PIPELINE), load_profile(PIPELINE, "baseline-v2"), {"rag.retrieval": OFF})
    assert chosen.part("rag.retrieval").candidate.id == OFF and support("rag.retrieval", chosen.part("rag.retrieval").candidate)[0] is True
    services = SimpleNamespace(param=lambda name, default: default, store=None, part=chosen.part)

    def tools(search: bool) -> list[str]:
        deps = analyst.AnalystDeps(services=services, understanding=seen, asset=None, vision=None, targets=targets, times=[0.0], search=search)
        return [tool.name for tool in analyst.build_tools(deps)]

    assert tools(True) == ["search_law", "get_document", "inspect_visual", "checklist", "ask_user", "finalize"]
    assert tools(False) == ["inspect_visual", "ask_user", "finalize"]
    bare = {"id": "A-1", "question_of_law": "제3자 얼굴", "applicability": "applies", "reasoning_ko": "제17조 제1항", "evidence_ids": [], "affected_targets": ["person-1"], "depends_on_facts": [], "conservative_assumption": None}
    wanted = analyst.RequirementIn(id="REQ-1", statement_ko="가림", targets=["person-1"], scope="body", derived_from_analysis_ids=["A-1"])
    submission = {"analyses": [bare], "requirements": [wanted.model_dump()], "unresolved": []}
    assert analyst.validate_submission(submission, {}, targets) == ["A-1: 근거 인용이 없습니다. 근거를 찾거나 uncertain으로 두고 보수적 가정을 적으세요."]
    assert analyst.validate_submission(submission, {}, targets, grounded=False) == []
    made_up = {**submission, "analyses": [{**bare, "evidence_ids": ["pipa#제17조"]}]}
    assert "검색·열람 결과에 없는 근거 ID" in analyst.validate_submission(made_up, {}, targets, grounded=False)[0]  # an id nobody gave is still refused


def test_a_requirement_on_screen_is_met_by_mosaics_that_cover_every_frame_it_needs(seen):
    def gap(*decisions: dict, needs: dict = FACE) -> str | None:
        return coverage_gap(needs, needs["targets"][0], list(decisions), seen)

    assert required_ranges(FACE, seen, "person-1") == WHOLE
    assert gap(decided("person-1", "face", "mosaic", ["REQ-1"], WHOLE)) is None
    assert gap(decided("person-1", "body", "mosaic", ["REQ-1"], WHOLE)) is None  # the body includes the face
    assert gap(decided("person-1", "face", "mosaic", ["REQ-1"], [(0.0, 5.0)]), decided("person-1", "face", "mosaic", ["REQ-1"], [(5.0, 10.0)])) is None
    assert gap(decided("person-1", "face", "mosaic", ["REQ-1"], [(TOLERANCE_S, 10.0 - TOLERANCE_S)])) is None  # a rounding of the stored milliseconds
    # "0.0–9.9" leaves the last three frames of a 10 s video uncovered: the requirement is not met
    short = gap(decided("person-1", "face", "mosaic", ["REQ-1"], [(0.0, 9.9)]))
    assert short is not None and "다 덮지 못합니다" in short and "9.9" in short
    assert "다 덮지 못합니다" in gap(decided("person-1", "face", "mosaic", ["REQ-1"], [(0.0, 9.967)]))  # one frame short is short
    assert "다 덮지 못합니다" in gap(decided("person-1", "face", "mosaic", ["REQ-1"], [(0.0, 4.0), (6.0, 10.0)]))
    for useless in (
        decided("person-1", "face", "keep", ["REQ-1"], WHOLE),
        decided("person-1", "face", "mosaic", [], WHOLE),  # not linked to the requirement
        decided("text-1", "text", "mosaic", ["REQ-1"], WHOLE),
    ):
        assert "처리 결정이 없습니다" in gap(useless)
    assert "처리 결정이 없습니다" in gap(decided("person-1", "face", "mosaic", ["REQ-1"], WHOLE), needs={**FACE, "scope": "body"})  # a face mosaic is not the body
    # stated ranges are cut to where the target is visible; outside them nothing is needed
    part = {**NAME, "ranges": [(3.0, 6.0)]}
    assert required_ranges(part, seen, "text-1") == [(3.0, 4.367)]
    assert gap(decided("text-1", "text", "mosaic", ["REQ-2"], [(3.0, 4.367)]), needs=part) is None
    assert gap(needs={**NAME, "ranges": [(8.0, 9.0)]}) is None and gap(needs=UNSEEN) is None  # never visible there: nothing to cover


# ---------- the rule-based plan ----------


def test_the_rule_plan_mosaics_everything_the_requirements_name(seen, targets):
    again = {**requirement("REQ-6", "person-1", "face", [(2.0, 3.0)]), "statement": "같은 얼굴에 대한 두 번째 요건"}
    requirements = [FACE, NAME, PLATE, UNSEEN, again]
    decisions, unsatisfied = rule_plan(requirements, seen)
    by_target = {d["targetId"]: d for d in decisions}
    assert list(by_target) == ["person-1", "text-1", "plate-1"] and len(decisions) == 3
    assert by_target["plate-1"] == {
        "targetId": "plate-1", "scope": "plate", "method": "mosaic", "shape": "box", "ranges": PLATE_SEEN, "satisfies": ["REQ-3"],
        "analysisId": None, "rationale": PLATE["statement"], "risk": "medium",
    }  # fmt: skip
    assert {d["targetId"]: (d["scope"], d["method"], d["shape"], d["ranges"]) for d in decisions} == {
        "person-1": ("face", "mosaic", "ellipse", WHOLE),
        "text-1": ("text", "mosaic", "box", TAG_SEEN),
        "plate-1": ("plate", "mosaic", "box", PLATE_SEEN),
    }
    assert by_target["person-1"]["satisfies"] == ["REQ-1", "REQ-6"]  # one mosaic for both requirements on the same face
    assert unsatisfied == [{"requirementId": "REQ-5", "reason": "person-2의 처리할 영역을 추적하지 못했습니다."}]
    assert validate_plan(decisions, unsatisfied, requirements, targets, seen) == []
    assert rule_plan([], seen) == ([], [])


# ---------- the validator of a proposed plan ----------


def test_a_scope_must_fit_the_kind_of_target(seen, targets):
    requirements = [FACE, PLATE]
    good = [decided("person-1", "face", "mosaic", ["REQ-1"], WHOLE), decided("plate-1", "plate", "mosaic", ["REQ-3"], PLATE_SEEN)]
    assert validate_plan(good, [], requirements, targets, seen) == []
    kept = [decided("person-1", "face", "keep", [], WHOLE), decided("plate-1", "plate", "keep", [], PLATE_SEEN)]
    assert validate_plan(kept, [{"requirementId": "REQ-1", "reason": "x"}, {"requirementId": "REQ-3", "reason": "x"}], requirements, targets, seen) == []
    assert "plate-1: scope 'face'를 쓸 수 없는 대상입니다." in validate_plan([good[0], decided("plate-1", "face", "mosaic", ["REQ-3"], PLATE_SEEN)], [], requirements, targets, seen)
    assert "person-1: scope 'plate'를 쓸 수 없는 대상입니다." in validate_plan([decided("person-1", "plate", "mosaic", ["REQ-1"], WHOLE), good[1]], [], requirements, targets, seen)


def test_the_validator_names_what_else_is_wrong_with_a_plan(seen, targets):
    requirements = [FACE, NAME, UNSEEN]
    good = [decided("person-1", "face", "mosaic", ["REQ-1"], WHOLE), decided("text-1", "text", "mosaic", ["REQ-2"], TAG_SEEN)]
    excused = [{"requirementId": "REQ-5", "reason": "추적 실패"}]
    assert validate_plan(good, excused, requirements, targets, seen) == []
    assert validate_plan(good, [], requirements, targets, seen) == []  # person-2 is never visible: nothing was needed anyway
    assert validate_plan([*good, decided("person-9", "face", "mosaic", ["REQ-1"], WHOLE)], excused, requirements, targets, seen) == ["없는 대상 ID 'person-9'에 대한 결정이 있습니다."]
    # a redaction nobody asked for
    assert validate_plan([*good, decided("plate-1", "plate", "mosaic", [], PLATE_SEEN)], excused, requirements, targets, seen) == [
        "plate-1: 모자이크 결정이 어떤 요건에도 연결되지 않았습니다. 요건이 없으면 keep으로 두세요."
    ]
    assert "text-1: satisfies에 이 대상을 포함하지 않는 요건이 있습니다." in validate_plan([good[0], decided("text-1", "text", "mosaic", ["REQ-1", "REQ-2"], TAG_SEEN)], excused, requirements, targets, seen)
    # a mosaic needs something tracked to draw on
    untracked = validate_plan([*good, decided("person-2", "face", "mosaic", ["REQ-5"], WHOLE)], [], requirements, targets, seen)
    assert untracked == ["person-2: 추적된 영역이 없어 처리할 수 없습니다. unsatisfied에 적으세요."]
    # an uncovered stretch is reported unless the plan says why it cannot be met
    short = [decided("person-1", "face", "mosaic", ["REQ-1"], [(0.0, 9.9)]), *good[1:]]
    assert len(validate_plan(short, excused, requirements, targets, seen)) == 1 and "REQ-1" in validate_plan(short, excused, requirements, targets, seen)[0]
    assert validate_plan(short, [*excused, {"requirementId": "REQ-1", "reason": "x"}], requirements, targets, seen) == []


# ---------- model output → decisions ----------


def test_the_model_chooses_what_to_redact_and_nothing_about_when_or_how():
    assert set(DecisionOut.model_fields) == {"target_id", "scope", "method", "satisfies", "analysis_id", "rationale_ko", "risk"}
    for gone in ("blur", "mask", "pixelate"):
        with pytest.raises(ValidationError):
            DecisionOut.model_validate(proposed("person-1", "face", gone))
    for gone in (proposed("person-1", "face", "remove"), proposed("person-1", "metadata", "mosaic")):  # nothing is done to the file's own tags
        with pytest.raises(ValidationError):
            DecisionOut.model_validate(gone)


def test_decision_ranges_are_the_required_ranges_whatever_the_model_wrote(seen, targets):
    part = requirement("REQ-6", "text-1", "text", [(3.0, 6.0)])
    requirements = [FACE, NAME, PLATE, part]
    out = PlanOut.model_validate({
        "decisions": [
            proposed("person-1", "face", "mosaic", ["REQ-1", "REQ-99"]),  # no ranges at all: the schema has none; and a requirement that does not exist
            proposed("text-1", "text", "mosaic", ["REQ-6"], time_ranges=[[0.0, 9.9]], shape="ellipse", alternatives=["blur"]),  # a model that writes them anyway
            proposed("plate-1", "plate", "keep", [], analysis_id="A-2"),
            proposed("person-1", "body", "mosaic", []),  # linked to nothing
        ],
        "unsatisfied": [{"requirement_id": "REQ-3", "reason": "번호판은 유지"}, {"requirement_id": "REQ-99", "reason": "없는 요건"}],
    })  # fmt: skip
    decisions, unsatisfied = planner._normalize(out, requirements, seen)
    face, tag, plate, body = decisions
    assert face == {"targetId": "person-1", "scope": "face", "method": "mosaic", "shape": "ellipse", "ranges": WHOLE, "satisfies": ["REQ-1"], "analysisId": None, "rationale": "이유", "risk": "medium"}
    assert face["ranges"] == required_ranges(FACE, seen, "person-1")  # to the end of the video, not to "9.9"
    assert (tag["ranges"], tag["shape"]) == ([(3.0, 4.367)], "box") and tag["ranges"] == required_ranges(part, seen, "text-1")
    assert (plate["method"], plate["ranges"], plate["analysisId"]) == ("keep", PLATE_SEEN, "A-2")  # a kept target is listed with all that is visible of it
    assert (body["ranges"], body["satisfies"]) == (WHOLE, [])
    assert unsatisfied == [{"requirementId": "REQ-3", "reason": "번호판은 유지"}]
    assert all(set(d) == {"targetId", "scope", "method", "shape", "ranges", "satisfies", "analysisId", "rationale", "risk"} for d in decisions)
    # what the validator then says: only the unasked body mosaic and the tag requirement nobody took
    assert validate_plan(decisions, unsatisfied, requirements, targets, seen) == [
        "person-1: 모자이크 결정이 어떤 요건에도 연결되지 않았습니다. 요건이 없으면 keep으로 두세요.",
        "REQ-2: 대상 text-1에 대한 처리 결정이 없습니다 (satisfies에 REQ-2을(를) 넣은 결정이 필요).",
    ]
    both = planner._normalize(PlanOut.model_validate({"decisions": [proposed("text-1", "text", "mosaic", ["REQ-2", "REQ-6"])], "unsatisfied": []}), requirements, seen)[0][0]
    assert both["ranges"] == TAG_SEEN  # the union of what its requirements need


def test_a_finished_plan_lists_every_personal_target(seen, targets):
    requirements = [FACE]
    analyses = [{"id": "A-2", "targets": ["plate-1"], "applicability": "not_applies", "reasoning": "본인 차량", "citations": []}]
    decisions = [decided("person-1", "face", "mosaic", ["REQ-1"], WHOLE)]
    plan = finish_plan(decisions, [], requirements, analyses, targets, version=3)
    assert plan.version == 3 and [(d.id, d.target_id, d.scope, d.method) for d in plan.decisions] == [
        ("D-1", "person-1", "face", "mosaic"),  # redactions first, in the order of the targets
        ("D-2", "text-1", "text", "keep"),  # personal and left out by the plan: listed as kept
        ("D-3", "plate-1", "plate", "keep"),
    ]  # person-2 was never visible: there is nothing to decide
    tag, plate = plan.decisions[1:]
    assert (tag.ranges, tag.risk, tag.analysis_id) == (TAG_SEEN, "uncertain", None) and (plate.rationale, plate.risk, plate.analysis_id) == ("본인 차량", "low", "A-2")
    wire = plan.wire()["decisions"]
    assert wire[0]["shape"] == "ellipse" and not any("alternatives" in d for d in wire)
    kept = finish_plan([], [], [], [], targets, version=1).decisions  # without a requirement everything is listed as kept
    assert {d.method for d in kept} == {"keep"} and [d.target_id for d in kept] == ["person-1", "text-1", "plate-1"]


# ---------- the loop around the model ----------


class ScriptedPlanner:
    """Stands in for the planner model: one scripted reply per call."""

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), 0

    def json(self, slot: str, schema, payload: dict):
        assert slot == "llm.planner" and {"requirements", "targets"} <= set(payload)
        self.calls += 1
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return schema.model_validate({"decisions": reply, "unsatisfied": []})


def services_with(model: ScriptedPlanner, method: str = "model") -> Services:
    """The model plan loop by default (planner.method = model); the profiles' default since 2026-11-26 is the rule plan."""
    profile = as_fixture(resolve(load_catalog(PIPELINE), load_profile(PIPELINE, "baseline-v2"), {"planner.method": method}))
    return Services(settings=CoreSettings(_env_file=None), profile=profile, cost=CostMeter(0), fixture=model)


def test_a_plan_that_breaks_the_rules_is_sent_back_and_the_rule_plan_is_the_last_resort(seen, targets):
    requirements = [FACE, NAME]
    right = [proposed("person-1", "face", "mosaic", ["REQ-1"]), proposed("text-1", "text", "mosaic", ["REQ-2"])]
    wrong = [proposed("person-1", "face", "keep", []), proposed("text-1", "text", "mosaic", ["REQ-2"])]  # the face requirement is left unmet
    expected = [("person-1", "face", "mosaic", "ellipse", WHOLE), ("text-1", "text", "mosaic", "box", TAG_SEEN), ("plate-1", "plate", "keep", "box", PLATE_SEEN)]

    def shape_of(plan) -> list[tuple]:
        return [(d.target_id, d.scope, d.method, d.shape, d.ranges) for d in plan.decisions]

    first = ScriptedPlanner(right)
    assert shape_of(make_plan(services_with(first), seen, targets, requirements, [], [])) == expected and first.calls == 1
    retried = ScriptedPlanner(wrong, ModelCallError("시간 초과"), right)  # a rejected plan and a failed call, then a good one
    plan = make_plan(services_with(retried), seen, targets, requirements, [], [], version=2)
    assert shape_of(plan) == expected and retried.calls == 3 and plan.version == 2 and plan.unsatisfied == []
    stubborn = ScriptedPlanner(wrong, wrong, wrong, wrong)
    limit = int(services_with(stubborn).param("planner.max_generations", 3))
    plan = make_plan(services_with(stubborn), seen, targets, requirements, [], [])
    assert stubborn.calls == limit == 3  # no fourth try: the requirements are followed to the letter instead
    assert shape_of(plan) == expected and [d.satisfies for d in plan.decisions[:2]] == [["REQ-1"], ["REQ-2"]]
    assert [d.rationale for d in plan.decisions[:2]] == [FACE["statement"], NAME["statement"]]
    idle = ScriptedPlanner()
    nothing = make_plan(services_with(idle), seen, targets, [], [], [])
    assert idle.calls == 0 and {d.method for d in nothing.decisions} == {"keep"} and [d.target_id for d in nothing.decisions] == ["person-1", "text-1", "plate-1"]


def test_the_rule_plan_is_the_default_and_calls_no_model(seen, targets):
    """planner.method = rule (design 26): the requirements become the decisions as they are; a decision meeting two
    requirements says why for both; a kept target's reason is the analyst's keep (rules r3)."""
    idle = ScriptedPlanner()
    assert as_fixture(resolve(load_catalog(PIPELINE), load_profile(PIPELINE, "claude-api"))).part("planner.method").candidate.id == "rule"
    both = {**FACE, "id": "REQ-3", "statement": "같은 얼굴을 다른 이유로도 가린다."}
    plan = make_plan(services_with(idle, "rule"), seen, targets, [FACE, NAME, both], [], [])
    assert idle.calls == 0
    face = next(d for d in plan.decisions if d.target_id == "person-1")
    assert face.method == "mosaic" and face.satisfies == ["REQ-1", "REQ-3"] and face.rationale == f"{FACE['statement']} 같은 얼굴을 다른 이유로도 가린다."
    analyses = [{"id": "A-2", "question": "번호판이 개인정보인가", "applicability": "not_applies", "reasoning": "법인 차량", "targets": ["plate-1"], "citations": [{"id": "pipa#제2조", "label": "개인정보 보호법 제2조", "use": "supports", "authority": 1, "kind": "law"}]}]
    keeps = [{"target": "plate-1", "analyses": ["A-2"], "reason": "법인 소유 차량의 번호판이라 그대로 둡니다."}]
    kept = make_plan(services_with(idle, "rule"), seen, targets, [FACE, NAME], analyses, [], keeps=keeps)
    plate = next(d for d in kept.decisions if d.target_id == "plate-1")
    assert plate.method == "keep" and plate.rationale == keeps[0]["reason"] and plate.analysis_id == "A-2" and [c.id for c in plate.citations] == ["pipa#제2조"]
    # under r3 with no keep for a target, a not_applies analysis does not make its reason: the answer to a legal question is not a target's conclusion
    plain = make_plan(services_with(idle, "rule"), seen, targets, [FACE, NAME], analyses, [], keeps=[])
    plate = next(d for d in plain.decisions if d.target_id == "plate-1")
    assert plate.method == "keep" and plate.analysis_id is None and plate.risk == "uncertain"

