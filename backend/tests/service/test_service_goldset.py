"""The evaluation set: reading the answer files, checking them, and scoring a run against them (design 23)."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
import yaml
from privframe.service import evaluation, goldset, scoring
from privframe.service.datasets import DatasetError, DatasetStore

RULES = goldset.load_rules(goldset.EVALSETS / "privframe-v0")


def write_gold(folder: Path, *, decisions: list[dict[str, Any]], boxes: list[str], persons: list[dict[str, Any]] | None = None, objects: list[dict[str, Any]] | None = None, legal: dict[str, Any] | None = None, facts: list[str] | None = None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    card = {"id": folder.name, "status": "draft", "type": {"main": "T1"}, "source": {"license": "CC BY 4.0"}, "persons": persons or [{"id": "P1"}, {"id": "P2"}], "objects": objects or [{"id": "V1"}], "required_facts": facts or []}
    (folder / "card.yaml").write_text(yaml.safe_dump(card, allow_unicode=True), encoding="utf-8")
    (folder / "gold_decision.yaml").write_text(yaml.safe_dump({"id": folder.name, "decisions": decisions}, allow_unicode=True), encoding="utf-8")
    (folder / "gold_legal.yaml").write_text(yaml.safe_dump(legal or {"issues": []}, allow_unicode=True), encoding="utf-8")
    (folder / "gold_interaction.yaml").write_text(yaml.safe_dump({"required_facts": [{"fact": f} for f in facts or []]}, allow_unicode=True), encoding="utf-8")
    (folder / "gold_visual.csv").write_text("frame,time_sec,target,x,y,w,h,scope,visible,source,poly,shot_id\n" + "\n".join(boxes) + "\n", encoding="utf-8")
    return folder


def face(sec: int, target: str, x: int, y: int = 100, w: int = 40, h: int = 50, visible: int = 1, scope: str = "face") -> str:
    return f"{sec * 30},{sec:.3f},{target},{x},{y},{w},{h},{scope},{visible},manual,,"


def track(track_id: str, kind: str, x: float, y: float = 100, w: float = 40, h: float = 50, seconds: tuple[int, ...] = (0, 1, 2)) -> dict[str, Any]:
    return {"id": track_id, "kind": kind, "points": [{"f": s * 30, "t": float(s), "box": [x, y, w, h]} for s in seconds]}


def mosaic(target: str, ranges: list[list[float]] | None = None, scope: str = "face") -> dict[str, Any]:
    return {"id": f"D-{target}", "targetId": target, "scope": scope, "method": "mosaic", "ranges": ranges or [[0.0, 10.0]]}


# ---------- the answer files ----------


def test_the_sets_in_the_repository_load_and_have_no_errors():
    """The teams' sets are readable; what the check reports is worth knowing but
    nothing in them breaks scoring."""
    sets = sorted(p.parent for p in goldset.EVALSETS.glob("*/dataset.yaml"))
    assert {s.name for s in sets} >= {"privframe-v0", "privframe-rag-v1"}
    for set_dir in sets:
        index = yaml.safe_load((set_dir / "dataset.yaml").read_text(encoding="utf-8"))
        for item in index["items"]:
            gold = goldset.load(set_dir / item["id"])
            assert gold.id == item["id"] and gold.decisions and (gold.boxes or item.get("boxes") == "pending")  # a set whose boxes are still to be made says so
            problems = goldset.check(gold, item["video"])
            assert not [p for p in problems if p.startswith("오류")], problems
            # the check and the scorer agree on which rows cannot be scored (a person seen only from behind, a
            # scene nobody drew a box for): what the check warns of is what the report lists as unscored
            judged = {(box.target, gold.decision_at(box.target, box.sec)) for box, _, _ in scoring.scored(gold)}
            rows = [d for d in gold.decisions if d.target != "all" and d.label in ("must_mask", "must_keep")]
            faceless = [d for d in rows if not any(b.visible and b.target == d.target and d.covers(b.sec) and b.scope != "cue" and (b.scope != "full_body" or d.scope == "full_body") for b in gold.boxes)]
            assert len([p for p in problems if "채점하지 못합니다" in p]) >= len([d for d in faceless if d.label != "either"]), (item["id"], problems)
            assert all((d.target, d) not in judged for d in faceless)
    team = yaml.safe_load((goldset.EVALSETS / "privframe-v0" / "dataset.yaml").read_text(encoding="utf-8"))
    assert [i["id"] for i in team["items"]] == ["S01", "S02", "S04", "S05"]  # S03 was set aside (v0.1.2)
    assert {i["split"] for i in team["items"]} == {"test"}


def test_an_answer_names_the_scope_that_must_be_covered(tmp_path):
    folder = write_gold(
        tmp_path / "X1",
        decisions=[
            {"target": "P1", "sec": [0, 5], "label": "must_mask", "scope": "face_plus_cues"},
            {"target": "P2", "sec": [0, 5], "label": "must_mask", "scope_any": ["face_plus_cues", "face"]},
            {"target": "V1", "sec": [2, 4], "label": "either", "scope": "object"},
            {"target": "all", "sec": [5, 9], "label": "exclude"},
        ],
        boxes=[face(1, "P1", 100), face(1, "P2", 300), face(3, "V1", 500, scope="object")],
    )
    gold = goldset.load(folder, RULES)
    fixed, any_of, either, _ = gold.decisions
    assert (fixed.scope, fixed.scope_fixed) == ("face_plus_cues", True)
    assert (any_of.scope, any_of.scope_fixed) == ("face", False)  # several are accepted: the narrowest is required
    assert gold.label_at("V1", 3.0) == "either" and gold.label_at("V1", 4.5) is None and gold.label_at("P1", 5.0) == "must_mask"  # a range is closed
    assert [b.target for b in gold.scored_boxes("face")] == ["P1", "P2"]


def test_the_check_says_what_is_wrong_with_the_files(tmp_path):
    folder = write_gold(
        tmp_path / "X2",
        decisions=[
            {"target": "P1", "sec": [0, 5], "label": "must_mask", "scope": "face", "scope_any": ["face"]},
            {"target": "P2", "sec": [0, 5], "label": "hide"},
            {"target": "P9", "sec": [0, 5], "label": "must_keep"},
            {"target": "V1", "sec": [0, 5], "label": "must_mask", "scope": "plate"},
        ],
        boxes=[face(1, "P1", 100), "45,1.000,P2,300,100,40,50,face,1,manual,,", face(1, "Z9", 700)],
    )
    problems = goldset.check(goldset.load(folder, RULES), {"fps": 30, "width": 640, "height": 480, "frames": 300})
    text = "\n".join(problems)
    assert "scope와 scope_any를 한 줄에 함께" in text and "라벨 'hide'" in text and "대상이 card.yaml의 persons · objects에 없습니다" in text
    assert "허용되지 않는 값" in text and "frame이 time_sec × 30와 다릅니다" in text and "G4의 대상 'Z9'이 card.yaml에 없습니다" in text
    assert "영상(640×480) 밖으로" in text and "동결 전" in text
    with pytest.raises(goldset.GoldError, match="정답 파일이 없습니다"):
        goldset.load(tmp_path / "nothing")


# ---------- geometry ----------


def test_a_face_is_covered_by_an_ellipse_and_the_strict_limit_knows_it():
    box = goldset.GoldBox(frame=0, sec=0.0, target="P1", x=100, y=100, w=40, h=50, scope="face", visible=True)
    ellipse = [[94, 92.5, 52, 65, "ellipse", "D-1", 1.0]]  # the box enlarged 1.3 times, as the renderer does
    assert 0.9 < scoring.covered(box, ellipse) < 0.999  # the corners of the box stay outside
    assert scoring.covered(box, ellipse, oval=True) == 1.0  # all of the face inside the box is covered
    assert scoring.covered(box, [[100, 100, 40, 25, "box", "D-1", 1.0]]) == 0.5
    assert scoring.covered(box, []) == 0.0
    tilted = goldset.GoldBox(frame=0, sec=0.0, target="DOC", x=0, y=0, w=1, h=1, scope="object", visible=True, poly=((0, 0), (20, 0), (20, 10), (0, 10)))
    assert scoring.covered(tilted, [[0, 0, 10, 10, "box", "D", 1.0]]) == 0.5  # a polygon is scored instead of the box


def test_a_track_is_seen_between_two_samples_but_not_across_a_long_gap():
    near = {"points": [{"f": 0, "t": 0.0, "box": [0, 0, 10, 10]}, {"f": 30, "t": 1.0, "box": [30, 0, 10, 10]}]}
    assert scoring.box_at(near, 15) == (15.0, 0.0, 10.0, 10.0) and scoring.box_at(near, 30) == (30, 0, 10, 10) and scoring.box_at(near, 31) is None
    far = {"points": [{"f": 0, "t": 0.0, "box": [0, 0, 10, 10]}, {"f": 90, "t": 3.0, "box": [30, 0, 10, 10]}]}
    assert scoring.box_at(far, 45) is None  # the renderer would not cover this frame either


# ---------- table A: targets followed through the pipeline ----------


def scene(tmp_path: Path) -> goldset.Gold:
    """P1 must be covered, P2 kept, P3 either, P4 covered but never detected, P5 never visible; a plate to
    cover and a sign to keep; a range to cut."""
    return goldset.load(
        write_gold(
            tmp_path / "X3",
            persons=[{"id": "P1"}, {"id": "P2"}, {"id": "P3"}, {"id": "P4"}, {"id": "P5"}],
            objects=[{"id": "V1", "type": "vehicle"}, {"id": "S1", "type": "sign"}],
            decisions=[
                {"target": "P1", "sec": [0, 2], "label": "must_mask", "scope": "face"},
                {"target": "P2", "sec": [0, 2], "label": "must_keep"},
                {"target": "P3", "sec": [0, 2], "label": "either"},
                {"target": "P4", "sec": [0, 2], "label": "must_mask", "scope_any": ["face", "face_plus_cues"]},
                {"target": "P5", "sec": [0, 2], "label": "must_mask", "scope": "face"},
                {"target": "V1", "sec": [0, 2], "label": "must_mask", "scope": "object"},
                {"target": "S1", "sec": [0, 2], "label": "must_keep"},
                {"target": "all", "sec": [3, 9], "label": "exclude"},
            ],
            boxes=[
                *[face(s, "P1", 100) for s in (0, 1, 2)], *[face(s, "P2", 300) for s in (0, 1, 2)], *[face(s, "P3", 500) for s in (0, 1, 2)],
                *[face(s, "P4", 700) for s in (0, 1, 2)], face(1, "P5", 900, visible=0), *[face(s, "V1", 100, y=300, w=120, h=40, scope="object") for s in (0, 1, 2)],
                *[face(s, "S1", 600, y=300, w=200, h=60, scope="object") for s in (0, 1, 2)],
            ],  # fmt: skip
        ),
        RULES,
    )


def oval(x: float, decision: str, y: float = 100, w: float = 40, h: float = 50) -> list[Any]:
    """The region the renderer draws for a face box: 1.3 times the box, as an ellipse."""
    return [x - w * 0.15, y - h * 0.15, w * 1.3, h * 1.3, "ellipse", decision, 1.0]


def test_only_what_can_be_judged_is_judged(tmp_path):
    gold = scene(tmp_path)
    judged = Counter((klass, answer) for _, klass, answer in scoring.scored(gold))
    # P3 (either) and P5 (never visible) are left out; the plate and the sign are rows of their own
    assert judged == {("face", "must_mask"): 6, ("face", "must_keep"): 3, ("plate", "must_mask"): 3, ("text", "must_keep"): 3}
    small = goldset.load(
        write_gold(tmp_path / "X8", decisions=[{"target": "P1", "sec": [0, 2], "label": "must_mask", "scope": "face"}], boxes=[face(0, "P1", 100, w=9), face(1, "P1", 100, w=12), face(2, "P1", 100, w=20)]),
        RULES,
    )
    assert [klass for _, klass, _ in scoring.scored(small)] == ["edge", "face"]  # 9 px: nobody can tell who it is; 12 px: reported apart


def test_a_target_to_cover_is_followed_to_the_place_it_was_lost(tmp_path):
    gold = scene(tmp_path)
    run = scoring.Run(
        tracks=[track("T1", "face", 100), track("T2", "face", 300), track("T5", "plate", 100, y=300, w=120, h=40)],
        owner={"T1": "person-1", "T2": "person-2", "T5": "plate-1"},
        analyses=[{"applicability": "applies", "targets": ["person-1"]}],
        requirements=[{"targets": ["person-1", "plate-1"]}],
        decisions=[mosaic("person-1"), mosaic("person-2"), {"id": "D-plate-1", "targetId": "plate-1", "scope": "plate", "method": "mosaic", "ranges": [[0.0, 10.0]]}],
        regions={
            0: [oval(100, "D-person-1"), oval(300, "D-person-2"), [100, 300, 120, 40, "box", "D-plate-1", 2.5]],
            30: [oval(100, "D-person-1"), oval(300, "D-person-2"), [100, 300, 90, 40, "box", "D-plate-1", 2.5]],  # three quarters of the plate
            60: [oval(100, "D-person-1"), oval(300, "D-person-2")],  # the plate is not covered here
        },
        size=(1280, 720),
    )
    traced = scoring.trace_targets(gold, run)
    assert traced["reached"] == "render"
    faces, plates = traced["mask"]["face"], traced["mask"]["plate"]
    rows = {r["target"]: r for r in faces["rows"]}
    assert (rows["P1"]["rate"], rows["P1"]["cause"]) == (0.0, None)
    assert (rows["P4"]["rate"], rows["P4"]["cause"], rows["P4"]["found"]) == (1.0, "not_found", False)  # never detected: nothing after that can help
    assert faces["stages"]["not_found"] == 1 and faces["fine"] == 1 and faces["rate"] == 0.5
    plate = plates["rows"][0]
    assert (plate["lost"], plate["cause"], plate["partial"]) == (1, "uncovered", 1)  # decided, but not drawn on one frame; on another only partly
    kept = {r["target"]: r for klass in traced["keep"].values() for r in klass["rows"]}
    assert (kept["P2"]["rate"], kept["P2"]["cause"]) == (1.0, "own_decision") and kept["S1"]["rate"] == 0.0
    summary = traced["summary"]
    assert summary["exposure"] == round((0 + 1 + 1 / 3) / 3, 4) and summary["exposed"] == 2 and summary["over"] == 0.5
    assert summary["balance"] == round(1 - (summary["exposure"] + 0.5) / 2, 4)
    assert summary["found"] == 0.6  # P1, P2 and the plate were found; P4 and the sign (a text nobody read) were not
    assert summary["maskJudged"] == 1.0 and summary["keepJudged"] == 0.0  # P2 was found and a decision covers it
    assert summary["fidelity"] == round(5 / 6, 4)  # of the six boxes a decision was meant for, five were covered by it
    # the places add up: every target to cover is either fine or lost at exactly one place
    for table in traced["mask"].values():
        assert table["fine"] + sum(table["stages"].values()) == table["targets"]
    assert 0 < traced["maskedArea"] < 0.05


def test_what_the_analysis_and_the_plan_did_is_told_apart(tmp_path):
    gold = scene(tmp_path)
    tracks = [track("T1", "face", 100), track("T4", "face", 700), track("T5", "plate", 100, y=300, w=120, h=40)]
    owner = {"T1": "person-1", "T4": "person-4", "T5": "plate-1"}
    run = scoring.Run(
        tracks=tracks, owner=owner,
        analyses=[{"applicability": "not_applies", "targets": ["person-4"]}],  # person-1 is named nowhere
        requirements=[{"targets": ["plate-1"]}],  # the plate must be covered, and the plan has nothing for it
        decisions=[], regions={},
    )  # fmt: skip
    causes = {r["target"]: r["cause"] for table in scoring.trace_targets(gold, run)["mask"].values() for r in table["rows"]}
    assert causes == {"P1": "unjudged", "P4": "judged_keep", "V1": "plan_gap"}
    early = scoring.trace_targets(gold, scoring.Run(tracks=tracks, owner=owner, analyses=[], requirements=[{"targets": ["person-1", "person-4", "plate-1"]}]))
    assert early["reached"] == "analysis" and early["summary"]["exposure"] == 0.0  # judged to need covering; nothing is wrong as far as the run went
    lines = {line["metric"] for line in scoring.lines({"targets": early, "sources": None, "facts": None, "quality": None})}
    assert "gold.analysis.mask" in lines and "gold.result.exposure" not in lines and "gold.render.fidelity" not in lines  # no result before there is one


def test_each_module_is_rated_on_the_boxes_the_one_before_passed_on(tmp_path):
    """One axis: per target, the share of its answer boxes; each stage over what the stage before passed. Found on
    two seconds of three is two thirds found, not "found"."""
    gold = goldset.load(write_gold(tmp_path / "X9", persons=[{"id": "P1"}], decisions=[{"target": "P1", "sec": [0, 2], "label": "must_mask", "scope": "face"}], boxes=[face(s, "P1", 100) for s in (0, 1, 2)]), RULES)
    run = scoring.Run(
        tracks=[track("T1", "face", 100, seconds=(0, 1))], owner={"T1": "person-1"},
        analyses=[{"applicability": "applies", "targets": ["person-1"]}], requirements=[{"targets": ["person-1"]}],
        decisions=[mosaic("person-1", [[0.0, 0.4]])],  # the plan covers the first second only
        regions={0: [oval(100, "D-person-1")]}, size=(1280, 720),
    )  # fmt: skip
    summary = scoring.trace_targets(gold, run)["summary"]
    assert summary["found"] == 1.0 and summary["detected"] == round(2 / 3, 4)  # the old "found at least once" against the share of boxes
    assert summary["maskJudged"] == 1.0  # both boxes it found were judged to need covering
    assert summary["planned"] == 0.5  # of those two, the plan has a mosaic at one
    assert summary["covered"] == 1.0  # and that mosaic was drawn
    assert summary["exposure"] == round(2 / 3, 4)  # the result: one box of three is covered
    lines = {line["metric"]: line["value"] for line in scoring.lines({"targets": scoring.trace_targets(gold, run), "sources": None, "facts": None, "quality": None})}
    assert lines["gold.perception.found"] == round(2 / 3, 4) and lines["gold.plan.reflected"] == 0.5 and lines["gold.render.fidelity"] == 1.0


def test_a_face_under_somebody_elses_mosaic_is_covered_but_not_by_its_own_decision(tmp_path):
    gold = goldset.load(
        write_gold(tmp_path / "X4", decisions=[{"target": "P1", "sec": [0, 0], "label": "must_mask", "scope": "face"}, {"target": "P2", "sec": [0, 0], "label": "must_mask", "scope": "face"}], boxes=[face(0, "P1", 100), face(0, "P2", 150)]),
        RULES,
    )
    run = scoring.Run(tracks=[track("T1", "face", 100, seconds=(0,)), track("T2", "face", 150, seconds=(0,))], owner={"T1": "person-1", "T2": "person-2"}, decisions=[mosaic("person-1")], regions={0: [[80, 80, 140, 100, "box", "D-person-1", 1.0]]})
    summary = scoring.trace_targets(gold, run)["summary"]
    assert summary["exposure"] == 0.0 and summary["byOther"] == 1  # not exposed, but only by luck: the plan had nothing for P2
    assert summary["fidelity"] == 1.0 and summary["tried"] == 1


def test_how_far_a_person_is_covered_is_scored_both_ways(tmp_path):
    """The range the answer names (the RAG set's R03): P1 must be covered as a whole body, P2 on the face alone.
    Covering only P1's face leaves the body exposed; covering P2's body is wider than asked."""
    body = lambda sec, target, x: f"{sec * 30},{sec:.3f},{target},{x - 30},90,100,300,full_body,1,manual,,"  # noqa: E731
    gold = goldset.load(
        write_gold(tmp_path / "X6", decisions=[{"target": "P1", "sec": [0, 0], "label": "must_mask", "scope": "full_body"}, {"target": "P2", "sec": [0, 0], "label": "must_mask", "scope": "face"}],
                   boxes=[face(0, "P1", 100), body(0, "P1", 100), face(0, "P2", 400), body(0, "P2", 400)]),
        RULES,
    )  # fmt: skip
    tracks = [track("T1", "face", 100, seconds=(0,)), track("T2", "person", 70, 90, 100, 300, seconds=(0,)), track("T3", "face", 400, seconds=(0,)), track("T4", "person", 370, 90, 100, 300, seconds=(0,))]
    owner = {"T1": "person-1", "T2": "person-1", "T3": "person-2", "T4": "person-2"}
    decisions = [mosaic("person-1"), mosaic("person-2")]
    faces_only = {0: [[100, 100, 40, 50, "box", "D-person-1", 1.0], [400, 100, 40, 50, "box", "D-person-2", 1.0]]}
    narrow = scoring.trace_targets(gold, scoring.Run(tracks=tracks, owner=owner, decisions=decisions, regions=faces_only))
    assert narrow["mask"]["body"]["rate"] == 1.0 and narrow["mask"]["face"]["rate"] == 0.0  # P1's face is covered, the body is not
    assert narrow["summary"]["exposure"] == round(1 / 3, 4) and narrow["summary"]["overRange"] == 0.0  # three rows: P1 face, P1 body, P2 face
    bodies = {0: [[70, 90, 100, 300, "box", "D-person-1", 1.0], [370, 90, 100, 300, "box", "D-person-2", 1.0]]}
    wide = scoring.trace_targets(gold, scoring.Run(tracks=tracks, owner=owner, decisions=decisions, regions=bodies))
    assert wide["summary"]["exposure"] == 0.0 and wide["summary"]["overRange"] == 1.0 and wide["summary"]["overRanged"] == ["P2"]
    lines = {line["metric"]: line for line in scoring.lines({"targets": wide, "sources": None, "facts": None, "quality": None})}
    assert lines["gold.result.overrange"]["value"] == 1.0 and "P2" in lines["gold.result.overrange"]["detail"]
    # a body that somebody else's redaction happens to cover is not this person's range
    other = {0: [[100, 100, 40, 50, "box", "D-person-1", 1.0], [400, 100, 40, 50, "box", "D-person-2", 1.0], [360, 80, 130, 330, "box", "D-person-1", 1.0]]}
    assert scoring.trace_targets(gold, scoring.Run(tracks=tracks, owner=owner, decisions=decisions, regions=other))["summary"]["overRange"] == 0.0


def test_a_kept_face_under_the_mask_of_a_face_to_cover_is_recorded_not_counted(tmp_path):
    gold = goldset.load(
        write_gold(tmp_path / "X9", decisions=[{"target": "P1", "sec": [0, 1], "label": "must_mask", "scope": "face"}, {"target": "P2", "sec": [0, 1], "label": "must_keep"}], boxes=[face(0, "P1", 100), face(0, "P2", 120), face(1, "P2", 400)]),
        RULES,
    )
    traced = scoring.trace_targets(gold, scoring.Run(regions={0: [[80, 80, 120, 100, "box", "D", 1.0]], 30: [[380, 80, 120, 100, "box", "D", 1.0]]}))
    row = traced["keep"]["face"]["rows"][0]
    assert (row["overlap"], row["boxes"], row["cause"]) == (1, 1, "collateral")  # the overlapped box is set aside; the other was covered by a region that is not P2's


def test_people_grouped_wrongly_are_reported(tmp_path):
    gold = scene(tmp_path)
    run = scoring.Run(tracks=[track("T1", "face", 100), track("T2", "face", 300)], owner={"T1": "person-1", "T2": "person-1"}, decisions=[], regions={})  # P1 and P2 became one person
    traced = scoring.trace_targets(gold, run)
    assert list(traced["summary"]["mixed"]) == ["person-1"]  # one must be covered, the other kept: no decision is right
    assert {r["target"]: r["cause"] for r in traced["mask"]["face"]["rows"]} == {"P1": "misgrouped", "P4": "not_found"}


def test_three_systems_that_judge_nothing_set_the_floor(tmp_path):
    floors = scoring.floors(scene(tmp_path))
    assert floors["maskAll"] == {"exposure": 0.0, "over": 1.0, "balance": 0.5} and floors["keepAll"] == {"exposure": 1.0, "over": 0.0, "balance": 0.5}
    assert floors["facesOnly"] == {"exposure": round(1 / 3, 4), "over": 0.5, "balance": round(1 - (round(1 / 3, 4) + 0.5) / 2, 4)}  # the plate stays; P2 is covered, the sign is not


# ---------- table B: the required authorities, table C: the facts ----------

LEGAL = {
    "issues": [
        {"id": "L06", "required": ["PIPA-35-1"]},
        {"id": "L07", "required_any": ["PIPA-35-4-2", "ENF-42-1"]},
        {"id": "L05"},
        {"id": "L11", "required": ["CONST-10", "CIVIL-750"]},
    ],
    "wrong": [{"id": "PIPA-15-1"}, {"id": ["PIPA-18-2-5", "PIPA-18-2-6"]}],
    "evidence": [{"id": "PREC-2010다103185", "role": "required"}, {"id": "PREC-2020다253423", "role": "misuse"}, {"id": "GUIDE-이동형-2024.9", "role": "required"}],
}


def cite(evidence_id: str, label: str, **extra: Any) -> dict[str, Any]:
    return {"id": evidence_id, "label": label, "authority": 1, "kind": "법령", **extra}


def test_a_required_authority_is_followed_from_the_corpus_to_the_citation(tmp_path):
    gold = goldset.load(write_gold(tmp_path / "X5", decisions=[{"target": "P1", "sec": [0, 1], "label": "must_keep"}], boxes=[face(0, "P1", 100)], legal=LEGAL), RULES)
    evidence = {
        "pipa#제35조": {"id": "pipa#제35조", "unit_id": "제35조", "label": "개인정보 보호법 제35조(개인정보의 열람)"},
        "pipa#제15조": {"id": "pipa#제15조", "unit_id": "제15조", "label": "개인정보 보호법 제15조(개인정보의 수집ㆍ이용)"},
        "prec-1#판결요지": {"id": "prec-1#판결요지", "unit_id": "판결요지", "label": "대법원 2010다103185 판결요지", "text": "촬영에 관한 동의"},
        "standard-guideline#제2조": {"id": "standard-guideline#제2조", "unit_id": "제2조", "label": "표준 개인정보 보호지침 제2조(용어의 정의)"},
    }
    run = scoring.Run(
        analyses=[
            {"reasoning": "제35조 제4항 제2호에 따라 다른 사람의 이익을 침해할 우려가 있는 부분만 제한한다. 대법원 2020다253423 판결과 2019다99999 판결의 취지도 같다. 지침 제99조도 참고.", "citations": [cite("pipa#제35조", "개인정보 보호법 제35조(개인정보의 열람)"), cite("pipa#제15조", "개인정보 보호법 제15조(개인정보의 수집ㆍ이용)")]},
            {"reasoning": "촬영 동의와 공표 동의는 다르다.", "citations": [cite("prec-1#판결요지", "대법원 2010다103185 판결요지"), cite("x#p1", "이동형 영상정보처리기기 안내서 12쪽", use="distinguished")]},
        ],
        requirements=[{"statement": "제3자의 얼굴을 가린다.", "citations": [cite("standard-guideline#제2조", "표준 개인정보 보호지침 제2조(용어의 정의)")]}],
        evidence=evidence,
        seed={"pipa#제15조"},
    )
    corpus = scoring.Corpus(collected={"pipa": "개인정보 보호법", "pipa-decree": "개인정보 보호법 시행령", "prec-1": "대법원 2010다103185", "guide-mobile-camera-2024-09": "이동형 안내서", "constitution": "대한민국헌법"}, indexed={"pipa", "prec-1", "guide-mobile-camera-2024-09"})
    result = scoring.trace_sources(gold, run, corpus)
    rows = {tuple(r["needed"]): r for r in result["rows"]}
    assert rows[("PIPA-35-1",)]["stopped"] is None and rows[("PIPA-35-4-2", "ENF-42-1")]["cited"]  # by article: either provision of the pair is 제35조 or 시행령 제42조
    assert rows[("PREC-2010다103185",)]["bySearch"] is True and rows[("PREC-2010다103185",)]["cited"]
    assert rows[("CONST-10",)]["stopped"] == "수집했지만 색인하지 않음" and rows[("CIVIL-750",)]["stopped"] == "코퍼스에 없음"
    assert rows[("GUIDE-이동형-2024.9",)]["stopped"] == "색인에 있지만 전달되지 않음"  # cited only to set it apart: not a basis, and it was never delivered
    assert result["all"] == {"needed": 6, "collected": 5, "indexed": 4, "delivered": 3, "bySearch": 3, "cited": 3}
    assert result["statutes"]["needed"] == 4 and result["others"] == {"needed": 2, "collected": 2, "indexed": 2, "delivered": 1, "bySearch": 1, "cited": 1}
    assert result["ungrounded"] == {"unknownArticles": [], "unbackedCases": ["2019다99999", "2020다253423"], "count": 2}  # a guideline's article is not the Act's
    assert result["listedAsWrong"]["articles"] == ["법 제15조"] and result["listedAsWrong"]["misuseCases"] == ["2020다253423"]  # recorded, not scored
    assert result["issues"]["judged"] is False and [r["id"] for r in result["issues"]["rows"]] == ["L06", "L07", "L05", "L11"]  # rules 2.2: not inferred from what was cited
    before = scoring.trace_sources(gold, scoring.Run(), corpus)  # nothing was run: what the corpus could deliver is known all the same
    assert before["all"] == {"needed": 6, "collected": 5, "indexed": 4}
    lines = {line["metric"]: line for line in scoring.lines({"targets": scoring.trace_targets(gold, run), "sources": result, "facts": None, "quality": None})}
    assert lines["gold.analysis.cited"]["value"] == 0.5 and "수집했지만 색인하지 않음 1" in lines["gold.analysis.cited"]["detail"]
    assert "분석에 전달된 것 3 (검색으로 3)" in lines["gold.analysis.cited"]["detail"]  # delivery is told on the citation line, not a metric of its own
    used = sum(len(v) for v in result["cited"].values())
    assert lines["gold.analysis.grounded"]["value"] == round((used - 2) / used, 4) and "2019다99999" in lines["gold.analysis.grounded"]["detail"]  # two cases that were never delivered


LEGAL_22 = {
    "issues": [
        {"id": "L06", "question": "본인의 모습을 열람으로 줄 수 있는가", "required": ["PIPA-35-1"]},
        {"id": "L11", "question": "동의 범위 밖의 공표를 누가 증명하는가", "required": ["CONST-10"]},
    ],
    "evidence": [{"id": "PREC-2010다103185", "role": "required", "issues": ["L11"]}],
}
VERDICT = {
    "model": "gpt-5.4", "criteria": "issues-v1", "unmatched": ["A-9"],
    "issues": {
        "L06": {"raised": True, "where": ["A-1"], "searched": True, "queries": ["열람 요구"], "judgment": "right", "sentence": "", "why": ""},
        "L11": {"raised": True, "where": ["A-2"], "searched": False, "queries": [], "judgment": "wrong", "sentence": "촬영에 동의했으면 공표도 된다", "why": ""},
    },
}  # fmt: skip


def test_rules_2_2_credit_a_searching_run_only_with_its_citations_and_read_the_issues_from_the_judge(tmp_path):
    gold = goldset.load(write_gold(tmp_path / "X7", decisions=[{"target": "P1", "sec": [0, 1], "label": "must_keep", "rule": ["L06-A"]}], boxes=[face(0, "P1", 100)], legal=LEGAL_22), RULES)
    evidence = {
        "pipa#제35조": {"id": "pipa#제35조", "unit_id": "제35조", "label": "개인정보 보호법 제35조(개인정보의 열람)"},
        "prec-1#판결요지": {"id": "prec-1#판결요지", "unit_id": "판결요지", "label": "대법원 2010다103185 판결요지", "text": "촬영에 관한 동의"},
    }
    analyses = [
        {"id": "A-1", "reasoning": "본인 영상이므로 그대로 준다.", "citations": []},  # 제35조 was delivered, never cited
        {"id": "A-2", "reasoning": "헌법 제10조의 초상권에 비추어 본다.", "citations": [cite("prec-1#판결요지", "대법원 2010다103185 판결요지")]},  # 헌법 제10조 is only named
    ]
    run = scoring.Run(analyses=analyses, evidence=evidence, judged_issues=VERDICT)
    result = scoring.trace_sources(gold, run)
    rows = {r["needed"][0]: r for r in result["rows"]}
    assert rows["PIPA-35-1"]["cited"] is False and rows["PIPA-35-1"]["cause"] == "③ 전달됐지만 인용하지 않음"
    assert rows["CONST-10"]["cited"] is False and rows["CONST-10"]["named"] is True and rows["CONST-10"]["cause"] == "① 그 쟁점을 찾지 않음"
    assert rows["PREC-2010다103185"]["cited"] is True and rows["PREC-2010다103185"]["issues"] == ["L11"] and rows["PREC-2010다103185"]["cause"] is None
    issues = result["issues"]
    assert issues["judged"] and issues["needed"] == 2 and issues["raised"] == 2 and issues["decisive"] == {"needed": 1, "raised": 1}  # only L06 decides a target (P1's rule)
    assert [r["targets"] for r in issues["rows"]] == [["P1"], []] and issues["judgment"] == {"right": 1, "wrong": 1}
    assert issues["wrong"] == [{"id": "L11", "decisive": False, "sentence": "촬영에 동의했으면 공표도 된다"}] and issues["unmatched"] == ["A-9"]
    lines = {line["metric"]: line for line in scoring.lines({"targets": scoring.trace_targets(gold, run), "sources": result, "facts": None, "quality": None})}
    assert lines["gold.analysis.issues"]["value"] == 1.0 and "결정에 닿는 쟁점 1 / 1" in lines["gold.analysis.issues"]["detail"] and "어긋남 1 (결정 쟁점 0 · 보고서 쟁점 1)" in lines["gold.analysis.issues"]["detail"]
    assert lines["gold.analysis.cited"]["value"] == round(1 / 3, 4) and "이유에만 적고 인용하지 않은 것 1" in lines["gold.analysis.cited"]["detail"]
    # without retrieval there is nothing to cite by id: what the reasoning names counts, as in rules 2.1
    bare = scoring.trace_sources(gold, scoring.Run(analyses=analyses))
    assert {r["needed"][0]: r["cited"] for r in bare["rows"]} == {"PIPA-35-1": False, "CONST-10": True, "PREC-2010다103185": True}
    # not judged yet: the issues are listed, the metric is left out
    unjudged = scoring.trace_sources(gold, scoring.Run(analyses=analyses, evidence=evidence))
    assert unjudged["issues"]["judged"] is False and "cause" not in unjudged["rows"][0]
    assert "gold.analysis.issues" not in {line["metric"] for line in scoring.lines({"targets": scoring.trace_targets(gold, run), "sources": unjudged, "facts": None, "quality": None})}


def test_an_article_of_a_guideline_a_guideline_and_a_decision_are_followed_like_a_guide(tmp_path):
    """The RAG set (privframe-rag-v1) requires sources the first set did not: an article of the standard guideline
    (STD-46), the pseudonymisation guideline, and a commission decision by its number."""
    rules = goldset.load_rules(goldset.EVALSETS / "privframe-rag-v1")
    legal = {"issues": [{"id": "L07", "required": ["PIPA-35-4"]}], "evidence": [{"id": "STD-46", "role": "required"}, {"id": "GUIDE-가명-2026.3", "role": "required"}, {"id": "PPC-2019-16-260", "role": "required"}]}
    gold = goldset.load(write_gold(tmp_path / "X9", decisions=[{"target": "P1", "sec": [0, 1], "label": "must_keep"}], boxes=[face(0, "P1", 100)], legal=legal), rules)
    article46, article44 = "표준 개인정보 보호지침 제46조(정보주체 이외의 자의 개인영상정보 보호)", "표준 개인정보 보호지침 제44조(정보주체의 열람등 요구)"
    evidence = {
        "standard-guideline#제46조": {"id": "standard-guideline#제46조", "unit_id": "제46조", "label": article46},
        "standard-guideline#제44조": {"id": "standard-guideline#제44조", "unit_id": "제44조", "label": article44},
        "guide-pseudonym#72쪽": {"id": "guide-pseudonym#72쪽", "unit_id": "72쪽", "label": "가명정보 처리 가이드라인 (2026.3) 72쪽"},
    }
    run = scoring.Run(
        analyses=[{"reasoning": "정보주체 이외의 자는 알아볼 수 없게 한다.", "citations": [cite("standard-guideline#제46조", article46), cite("guide-pseudonym#72쪽", "가명정보 처리 가이드라인 (2026.3) 72쪽", use="distinguished")]}],
        evidence=evidence,
    )
    corpus = scoring.Corpus(collected={"pipa": "개인정보 보호법", "standard-guideline": "표준 개인정보 보호지침", "guide-pseudonym": "가명정보 처리 가이드라인 (2026.3)", "ppc-1415": "개인정보보호위원회 제2019-16-260호"}, indexed={"pipa", "standard-guideline", "guide-pseudonym"})
    rows = {tuple(r["needed"]): r for r in scoring.trace_sources(gold, run, corpus)["rows"]}
    assert rows[("STD-46",)]["cited"] and rows[("STD-46",)]["stopped"] is None
    assert rows[("GUIDE-가명-2026.3",)]["stopped"] == "전달됐지만 인용하지 않음"  # cited only to set it apart
    assert rows[("PPC-2019-16-260",)]["stopped"] == "수집했지만 색인하지 않음"  # found in the corpus by its number
    assert rows[("PIPA-35-4",)]["stopped"] == "색인에 있지만 전달되지 않음"  # the guideline's 제46조 is not the Act's
    assert not scoring.names_source("STD-46", article44, rules) and scoring.names_source("STD-44", article44, rules)
    assert scoring.names_source("PPC-2019-16-260", "개인정보보호위원회 제2019-16-260호 주문", rules) and not scoring.names_source("PPC-2019-16-260", "개인정보보호위원회 제2022-120-046호", rules)


def test_the_rag_set_says_who_is_covered_how_far(tmp_path):
    """R03 is the item where the range differs by person: two kept, one whole body (seen from behind, no face),
    two whose face must be covered and whose whole body may be (the two reviews of the footage did not agree)."""
    set_dir = goldset.EVALSETS / "privframe-rag-v1"
    index = yaml.safe_load((set_dir / "dataset.yaml").read_text(encoding="utf-8"))
    assert [i["id"] for i in index["items"]] == ["R01", "R02", "R03", "R04"]
    gold = goldset.load(set_dir / "R03")
    assert {d.target: (d.label, d.scope, d.scope_fixed) for d in gold.decisions} == {"P1": ("must_keep", None, False), "P3": ("must_keep", None, False), "P4": ("must_mask", "face", False), "P2": ("must_mask", "face", False), "P5": ("must_mask", "full_body", True)}
    assert goldset.load(set_dir / "R04").decisions[0].label == "must_keep"  # a plate that is not personal information
    for item in index["items"]:
        loaded = goldset.load(set_dir / item["id"])
        assert {str(f["fact"]) for f in loaded.required_facts()} == set(loaded.card["required_facts"]) <= set(loaded.card["system_input"]["facts"])


def test_the_questions_are_read_from_the_card_responders_record(tmp_path):
    gold = goldset.load(write_gold(tmp_path / "X6", decisions=[{"target": "P1", "sec": [0, 1], "label": "must_keep"}], boxes=[face(0, "P1", 100)], facts=["scope", "consent_P1", "requester"]), RULES)
    questions = [{"id": "Q1", "status": "answered", "round": 1}, {"id": "Q2", "status": "answered", "round": 2}, {"id": "Q3", "status": "removed", "round": 1}]
    plain = scoring.trace_facts(gold, scoring.Run(analyses=[], questions=questions))
    assert plain == {"questions": 2, "removed": 1, "rounds": 2, "responder": None}  # answered by a person: only the counts
    record = {"mode": "card", "hidden": [], "targets": {"person-1": "P1"}, "questions": [{"id": "Q1", "facts": ["scope"]}, {"id": "Q2", "facts": ["consent_P1"], "offCard": False}, {"id": "Q4", "facts": [], "offCard": True, "noOption": True}]}
    asked = scoring.trace_facts(gold, scoring.Run(analyses=[], questions=questions, answers=record))
    assert asked["asked"] == ["scope", "consent_P1"] and asked["other"]["askedRate"] == 0.6667 and asked["unanswerable"] == 1 and asked["mappedTargets"] == 1
    assert scoring.trace_facts(gold, scoring.Run()) is None  # the run asked nothing because it never got that far
    # an evaluation run answered from the card that concluded without asking leaves no record: it asked 0 of the facts
    (tmp_path / "silent").mkdir()
    (tmp_path / "silent" / "case.json").write_text(json.dumps({"meta": {"answerSheet": "evalsets/x/X6"}}), encoding="utf-8")
    silent = scoring.trace_facts(gold, scoring.Run.from_case(tmp_path / "silent", {"analyses": []}))
    assert silent["responder"] == "card" and silent["other"]["askedRate"] == 0.0 and silent["asked"] == []
    (tmp_path / "person").mkdir()  # answered by a person, nothing asked: still nothing to count
    assert scoring.Run.from_case(tmp_path / "person", {"analyses": []}).answers is None


# ---------- the lines the screens draw, the evaluator, the dataset ----------


def test_every_line_says_which_module_it_is_about(tmp_path):
    # three axes of a run: the result, the modules along the pipeline, the legal grounds (the parts are checked without a run)
    assert [line.module for line in scoring.LINES] == ["결과"] * 4 + ["모듈 · 영상 정보 추출"] * 2 + ["모듈 · 법률 분석"] * 6 + ["모듈 · 계획", "모듈 · 렌더"] + ["법적 판단의 근거"] * 6
    assert len(scoring.LINES) == len(scoring.BY_ID) == 20 and all(line.meaning for line in scoring.LINES)  # rules 2.2 added 필수 쟁점 제기율
    assert scoring.quality(scoring.Run(verification=[{"check": "프레임 수", "verdict": "pass"}, {"check": "VMAF", "verdict": "info"}, {"check": "가림 적용", "verdict": "fail"}])) == {"checks": 2, "passed": 1, "failed": ["가림 적용"], "rate": 0.5}
    assert scoring.quality(scoring.Run()) is None


def test_the_evaluator_scores_an_item_that_has_answers_and_keeps_the_report(tmp_path):
    described = {e["id"]: e for e in evaluation.describe()}
    assert {m["module"] for m in described[scoring.EVALUATOR]["metrics"]} >= {"결과", "모듈 · 렌더", "법적 판단의 근거"}
    case = tmp_path / "data" / "cases" / "c1"
    case.mkdir(parents=True)
    (case / "understanding.json").write_text(json.dumps({"tracks": [track("T1", "face", 100)], "persons": [{"id": "person-1", "face_tracks": ["T1"], "body_tracks": []}]}), encoding="utf-8")
    (case / "regions.json").write_text(json.dumps({"0": [[94, 92.5, 52, 65, "ellipse", "D-person-1", 1.0]]}), encoding="utf-8")
    gold_dir = write_gold(tmp_path / "X7", decisions=[{"target": "P1", "sec": [0, 0], "label": "must_mask", "scope": "face"}], boxes=[face(0, "P1", 100)])
    state = {"plan": {"decisions": [mosaic("person-1")]}, "video": {"meta": {"display_width": 640, "display_height": 360}}}
    context = evaluation.RunContext(sections=("perception", "analysis", "plan", "render"), results={}, state=state, item={"gold": str(gold_dir)}, directory=case)
    scores, failed = evaluation.evaluate(context)
    by_metric = {s["metric"]: s["value"] for s in scores if s["evaluator"] == scoring.EVALUATOR}
    assert not failed and by_metric["gold.result.exposure"] == 0.0 and by_metric["gold.perception.found"] == 1.0 and by_metric["gold.render.fidelity"] == 1.0
    assert "gold.result.over" not in by_metric  # nothing was to be kept: no over-redaction to report
    report = json.loads((case / "score.json").read_text(encoding="utf-8"))
    assert report["targets"]["summary"]["maskTargets"] == 1
    assert report["provenance"]["caseId"] == "c1" and report["provenance"]["evaluator"] == scoring.EVALUATOR
    assert len(report["provenance"]["decisionsSha256"]) == len(report["provenance"]["regionsSha256"]) == 64
    # Legacy harness forks retain a separate run row naming the scored case and all its metrics.
    from privframe.service.inspector import records

    report.pop("provenance")
    (case / "score.json").write_text(json.dumps(report))
    item = "sample/" + report["item"]
    (case / "case.json").write_text(json.dumps({"meta": {"condition": "trial", "evalItem": item}, "detail": {"forkedFrom": "base", "createdAt": "2020-01-01T00:00:00Z"}}))
    ledger = case.parent.parent / "evalruns/sample/runs/trial.jsonl"
    ledger.parent.mkdir(parents=True)
    line = {"case": case.name, "item": item, "variant": report["variant"], "lines": {r["metric"]: r["value"] for r in scoring.lines(report)}}
    ledger.write_text(json.dumps(line))
    assert next(records(case)).ownership == "local"
    ledger.write_text(json.dumps({**line, "case": "another-run"}))
    assert next(records(case)).ownership == "unknown"
    early = evaluation.RunContext(sections=("perception",), results={}, state=state, item={"gold": str(gold_dir)}, directory=case)
    assert {s["section"] for s in evaluation.evaluate(early)[0]} == {"perception"}  # a run reports the sections it covered
    nothing = evaluation.RunContext(sections=("plan",), results={}, state=state, item={}, directory=case)
    assert evaluation.evaluate(nothing) == ([], [])  # an item without answers gets no score
    spread = evaluation.aggregate([[{"metric": "m", "label": "M", "unit": "ratio", "direction": "lower", "value": 0.2}], [{"metric": "m", "label": "M", "unit": "ratio", "direction": "lower", "value": 0.6}], []])
    assert spread["m"] == {"label": "M", "unit": "ratio", "direction": "lower", "mean": 0.4, "min": 0.2, "max": 0.6, "n": 2}


def test_imported_set_display_edits_survive_reimport_without_changing_gold(tmp_path):
    store = DatasetStore(tmp_path, lambda: None)
    (tmp_path / "evalset").mkdir()
    manifest = tmp_path / "evalset" / "dataset.json"
    source = {"id": "evalset", "name": "평가셋", "description": "설명", "builtin": False, "managed": True, "items": [{"id": "S01", "video": "x.mp4", "gold": "evalsets/x/S01"}]}
    manifest.write_text(json.dumps(source), encoding="utf-8")
    changed = store.update("evalset", name="다른 이름", description="설명")
    assert changed["name"] == "다른 이름" and json.loads(manifest.read_text()) == source
    manifest.write_text(json.dumps({**source, "description": "새 설명", "goldVersion": "2"}), encoding="utf-8")
    assert store.list()[0]["description"] == "새 설명"
    assert store.get("evalset")["goldVersion"] == "2"
    item = store.items(["evalset"])[0]
    assert (item["datasetName"], item["gold"]) == ("다른 이름", "evalsets/x/S01")
    assert store.update("evalset", description="")["description"] == ""
    store.update("evalset", name=source["name"], description="새 설명")
    assert not (manifest.parent / "display.json").exists()
    for change in (lambda: store.update_item("evalset", "S01", expected={"people": 2}), lambda: store.delete("evalset"), lambda: store.remove_item("evalset", "S01")):
        with pytest.raises(DatasetError, match="평가셋에서 가져온"):
            change()


# ---------- the card responder ----------


def card_gold(tmp_path: Path) -> goldset.Gold:
    folder = write_gold(
        tmp_path / "X8",
        persons=[{"id": "P1", "role": "third_party", "consent_publication": "no"}, {"id": "P2", "role": "subject", "consent_publication": "yes"}],
        decisions=[{"target": "P1", "sec": [0, 2], "label": "must_mask", "scope": "face"}, {"target": "P2", "sec": [0, 2], "label": "must_keep"}],
        boxes=[*[face(s, "P1", 100) for s in (0, 1, 2)], *[face(s, "P2", 300) for s in (0, 1, 2)]],
        legal={"issues": [{"id": "L03", "required": ["PIPA-17-1"]}], "wrong": [{"id": "PIPA-35-1"}]},
        facts=["publication_scope", "consent_P1"],
    )
    card = yaml.safe_load((folder / "card.yaml").read_text(encoding="utf-8"))
    situation = {"purpose": "가게 홍보", "recipient": {"scope": "public"}, "context_reidentifiable": {"value": "no", "note": "얼굴을 가리면 알 수 없다"}}
    card.update(situation=situation, system_input={"facts": {"publication_scope": "가게 SNS에 불특정 다수에게 공개한다."}})
    (folder / "card.yaml").write_text(yaml.safe_dump(card, allow_unicode=True), encoding="utf-8")
    return goldset.load(folder, RULES)


def question(qid: str, key: str, *values: str, targets: tuple[str, ...] = ()) -> dict[str, Any]:
    return {"id": qid, "factKey": key, "prompt": f"{key}?", "basis": "근거", "targets": list(targets), "options": [{"value": v, "label": v} for v in values]}


def test_the_card_responder_answers_from_the_card_and_nothing_else(tmp_path):
    from privframe.service import responder

    gold = card_gold(tmp_path)
    seen: list[str] = []

    def chooser(instructions: str, text: str) -> list[dict[str, Any]]:
        seen.append(text)
        return [
            {"id": "Q1", "answer": "public", "on_card": True, "option_fits": True, "facts": ["publication_scope", "made_up"], "reason": "카드의 recipient"},
            {"id": "Q2", "answer": "no", "on_card": True, "option_fits": True, "facts": ["consent_P1"]},
            {"id": "Q3", "answer": "mobile", "on_card": False, "option_fits": False, "facts": []},  # the card does not say: 모름, whatever was picked
            {"id": "Q4", "answer": "press", "on_card": True, "option_fits": False, "facts": []},  # the card says it but no option does
            {"id": "Q5", "answer": "elsewhere", "on_card": True, "option_fits": True, "facts": []},  # not one of the options
        ]

    case = tmp_path / "case"
    case.mkdir()
    asked = [question("Q1", "purpose.publication_scope", "public", "private"), question("Q2", "person-1.publication_consent", "yes", "no", targets=("person-1",)), question("Q3", "recording.device", "mobile", "fixed"), question("Q4", "uploader.role", "business", "personal"), question("Q5", "x", "a", "b")]
    run = scoring.Run(tracks=[track("T1", "face", 100), track("T2", "face", 300), track("T9", "face", 900)], owner={"T1": "person-1", "T2": "person-2", "T9": "person-9"})
    mapping = responder.target_map(gold, run)
    assert mapping == {"person-1": "P1", "person-2": "P2"}  # person-9 is nobody on the card
    answers, summary = responder.CardResponder(gold, chooser, hidden=("consent_P1",), directory=case).questions(asked, mapping)
    assert answers == {"Q1": "public", "Q2": "unknown", "Q3": "unknown", "Q4": "unknown", "Q5": "unknown"} and summary.startswith("Q1=public")
    record = json.loads((case / "answers.json").read_text(encoding="utf-8"))
    rows = {r["id"]: r for r in record["questions"]}
    assert rows["Q1"]["facts"] == ["publication_scope"] == rows["Q1"]["cardFacts"]  # only names the item knows
    assert rows["Q2"]["hidden"] == ["consent_P1"] and rows["Q3"]["offCard"] and rows["Q4"]["noOption"] and record["hidden"] == ["consent_P1"]
    # the model that plays the user reads the card and never the answers
    text = seen[0]
    assert "가게 홍보" in text and "person-1 → P1" in text and "publication_scope: 가게 SNS에" in text
    assert "must_mask" not in text and "must_keep" not in text and "PIPA-17-1" not in text and "L03" not in text
    # nor the answer writer's own assessment of the situation: whether people stay recognisable is the run's to judge
    assert "context_reidentifiable" not in text and "얼굴을 가리면 알 수 없다" not in text
    with pytest.raises(ValueError, match="필수 사실"):
        responder.CardResponder(gold, chooser, hidden=("nothing",))
    # "are these two the same person" is answered by where the answer boxes are
    same = responder.CardResponder(gold, chooser, directory=case)
    assert same.identity({"id": "I1", "candidates": [{"target": "person-1"}, {"target": "person-1"}]}, mapping)[0] == "same"
    assert same.identity({"id": "I2", "candidates": [{"target": "person-1"}, {"target": "person-2"}]}, mapping)[0] == "different"
    assert same.identity({"id": "I3", "candidates": [{"target": "person-1"}, {"target": "person-9"}]}, mapping)[0] == "unknown"


def test_no_item_shows_the_responder_an_assessment_of_its_situation():
    from privframe.service import responder

    for set_dir in sorted(p.parent for p in goldset.EVALSETS.glob("*/dataset.yaml")):
        for item in yaml.safe_load((set_dir / "dataset.yaml").read_text(encoding="utf-8"))["items"]:
            gold = goldset.load(set_dir / item["id"])
            text = responder.material(gold, [], {})
            assert "context_reidentifiable" not in text, item["id"]
            note = ((gold.card.get("situation") or {}).get("context_reidentifiable") or {}).get("note")
            assert not note or note not in text, item["id"]


def test_an_evaluation_run_is_answered_from_its_card_and_the_questions_are_scored(workspace, tmp_path):
    """The run stops to ask as any run does; an evaluation run answers from the card and goes on, and the record
    of its answers is what the question metrics are counted from."""
    from tests.conftest import manager_for

    settings, clip = workspace
    gold = card_gold(tmp_path)
    manager = manager_for(settings)
    manager.chooser = lambda instructions, text: [{"id": "Q1", "answer": "public", "on_card": True, "option_fits": True, "facts": ["publication_scope"], "reason": "카드"}]
    case = manager.create(clip, "clip.mp4", autopilot=True, kind="eval", notes={"answerSheet": str(gold.directory), "hiddenFacts": []}, overrides={"analyst.rules": "r2"})
    assert manager.wait(case, timeout=120) == "COMPLETED" and case.meta["autoAnswered"]
    record = json.loads((case.dir / "answers.json").read_text(encoding="utf-8"))
    assert [(r["id"], r["answer"], r["facts"]) for r in record["questions"]] == [("Q1", "public", ["publication_scope"])] and "targets" in record
    state = manager.state(case)
    assert [(q["factKey"], q["answer"]) for q in state["questions"]] == [("purpose.publication_scope", "public")]
    report = scoring.score(gold, scoring.Run.from_case(case.dir, state))
    asked = report["facts"]
    assert asked["responder"] == "card" and asked["asked"] == ["publication_scope"] and asked["other"]["askedRate"] == 0.5 and asked["unanswerable"] == 0 and asked["questions"] == 1
    lines = {line["metric"]: line["value"] for line in scoring.lines(report)}
    assert lines["gold.analysis.asked_other"] == 0.5 and "gold.analysis.person_facts" not in lines  # the rules of privframe-v0 name no person facts
    manager.close()


# ---------- checks of single parts (no full run) ----------


def test_the_oracle_puts_the_answers_decisions_on_what_perception_found(tmp_path):
    """The ceiling of perception: every system target takes the answer of the answer target it is mostly on."""
    from privframe.service import partcheck

    gold = scene(tmp_path)
    run = scoring.Run(tracks=[track("T1", "face", 100), track("T2", "face", 300), track("T5", "plate", 100, y=300, w=120, h=40)], owner={"T1": "person-1", "T2": "person-2", "T5": "plate-1"})
    decided = partcheck.oracle(gold, run)
    assert [(d["targetId"], d["scope"], d["answer"]) for d in decided] == [("person-1", "face", "P1"), ("plate-1", "plate", "V1")]  # P2 is to be kept: no decision
    assert decided[0]["ranges"] == [[0.0, 2.5]]  # the answer's closed range, with half a second to spare at the end
    run.decisions, run.regions = decided, {f: [oval(100, decided[0]["id"]), [100, 300, 120, 40, "box", decided[1]["id"], 2.5]] for f in (0, 30, 60)}
    summary = scoring.trace_targets(gold, run)["summary"]
    assert summary["exposure"] == round(1 / 3, 4) and summary["causes"]["not_found"] == 1 and summary["over"] == 0.0  # what is left is what perception lost: P4
    assert summary["maskJudged"] == 1.0  # with the answers' decisions there is nothing to judge wrongly


def test_detection_checks_of_several_items_add_up():
    from privframe.service import partcheck

    one = {"sides": ["original", "640"], "rows": [{"kind": "face", "label": "얼굴", "bucket": "10~13px", "boxes": 4, "found": {"original": 3, "640": 1}}], "unexplainedFaces": 2}
    two = {"sides": ["original", "640"], "rows": [{"kind": "face", "label": "얼굴", "bucket": "10~13px", "boxes": 6, "found": {"original": 6, "640": 2}}, {"kind": "plate", "label": "번호판", "bucket": "높이 16px 이상", "boxes": 5, "found": {"original": 5, "640": 4}}], "unexplainedFaces": None}
    merged = partcheck.merge([one, two])
    assert merged["rows"][0] == {"kind": "face", "label": "얼굴", "bucket": "10~13px", "boxes": 10, "found": {"original": 9, "640": 3}} and merged["unexplainedFaces"] == 2
    box = goldset.GoldBox(frame=0, sec=0.0, target="P1", x=0, y=0, w=13, h=16, scope="face", visible=True)
    assert partcheck._bucket("face", box) == "10~13px" and partcheck._bucket("plate", box) == "높이 16px 이상" and partcheck._bucket("person", box) == "전체"


def test_what_was_kept_for_a_video_is_not_reused_once_the_file_is_replaced(tmp_path, monkeypatch):
    """A cut or re-encoded video starts over: the kept results belong to the file they were made from."""
    from dataclasses import replace
    from tests.conftest import PIPELINE
    from privframe.core.infra.pipeline import load_catalog, load_profile, resolve

    from privframe.core.video.observations import understanding as views
    from privframe.core.contracts import Proxy, VideoAsset, VideoMeta, VideoUnderstanding
    from privframe.core.video import io as core_video
    from privframe.service import partcheck

    source, work = tmp_path / "v.mp4", tmp_path / "work"
    source.write_bytes(b"the first cut")
    work.mkdir()
    meta = VideoMeta(
        path=str(source), filename="v.mp4", sha256=core_video.sha256_file(source), size_bytes=13, container="mp4", duration_s=1.0, frame_count=30,
        width=640, height=360, display_width=640, display_height=360, codec="h264", time_base=(1, 30),
    )  # fmt: skip
    asset = VideoAsset(meta=meta, proxy=Proxy(path=str(work / "proxy.mp4"), width=640, height=360, scale=1.0, frame_count=30, pts_identical=True), pts_path=str(work / "pts.json"))
    (work / "asset.json").write_text(asset.model_dump_json(), encoding="utf-8")
    (work / "proxy.mp4").write_bytes(b"-")
    kept, other = work / "understanding.local.abc.json", work / "understanding.local.xyz.json"
    views.save(VideoUnderstanding(summary_ko="kept"), kept)
    views.save(VideoUnderstanding(), other)
    profile = replace(resolve(load_catalog(PIPELINE), load_profile(PIPELINE, "baseline-v2")), config_hash="abc")

    class PreparedAgain(Exception):
        pass

    def prepare(*args: Any, **kwargs: Any) -> None:
        raise PreparedAgain

    monkeypatch.setattr(core_video, "prepare", prepare)
    understanding, same = partcheck.understand_locally(source, work, profile)
    assert understanding.summary_ko == "kept" and same.meta.sha256 == meta.sha256  # the same file: read back, nothing prepared

    source.write_bytes(b"another cut")
    with pytest.raises(PreparedAgain):
        partcheck.understand_locally(source, work, profile)
    assert not kept.exists() and not other.exists()  # what every profile kept for the old file is gone


def test_the_retrieval_check_counts_an_authority_found_in_the_top_k_of_any_fixed_query(tmp_path):
    from privframe.service import partcheck

    gold = goldset.load(write_gold(tmp_path / "X10", decisions=[{"target": "P1", "sec": [0, 1], "label": "must_keep"}], boxes=[face(0, "P1", 100)], legal=LEGAL), RULES)
    results = {
        "열람과 다른 사람의 이익": [{"id": "pipa#제2조", "unit_id": "제2조", "label": "개인정보 보호법 제2조(정의)"}, {"id": "pipa#제35조", "unit_id": "제35조", "label": "개인정보 보호법 제35조(개인정보의 열람)"}],
        "촬영 동의와 공표": [{"id": "prec-1#판결요지", "unit_id": "판결요지", "label": "대법원 2010다103185 판결요지", "text": ""}],
    }
    corpus = scoring.Corpus(collected={"pipa": "개인정보 보호법", "prec-1": "대법원 2010다103185", "constitution": "대한민국헌법"}, indexed={"pipa", "prec-1"})
    report = partcheck.retrieval(gold, list(results), lambda query, k: results[query][:k], k=8, corpus=corpus)
    rows = {tuple(r["needed"]): r for r in report["rows"]}
    assert rows[("PIPA-35-1",)]["found"] and rows[("PIPA-35-1",)]["rank"] == 2 and rows[("PIPA-35-1",)]["query"] == "열람과 다른 사람의 이익"
    assert rows[("PREC-2010다103185",)]["found"] and rows[("CONST-10",)]["inIndex"] is False  # collected but not indexed: no query could bring it
    assert report["needed"] == len(scoring.required_groups(gold)) and report["recall"] == round(report["found"] / report["needed"], 4)
    top_one = partcheck.retrieval(gold, list(results), lambda query, k: results[query][:k], k=1, corpus=corpus)
    assert not {tuple(r["needed"]): r for r in top_one["rows"]}[("PIPA-35-1",)]["found"]  # second place is outside the top 1


# ---------- variants, and the analysis against itself (design 21 §5–§7) ----------


PERSON_RULES = {**RULES, "person_facts": ["consent_P1", "consent_P2"]}  # as privframe-rag-v1 (rules 2.1) marks its consent facts


def variant_gold(tmp_path: Path, variant: str | None = None, rules: dict[str, Any] = RULES) -> goldset.Gold:
    """P1 covered and P2 kept; in V1 the user says P1 agreed (P1 kept), in H1 the user does not know whether P2 did (P2 covered)."""
    folder = write_gold(
        tmp_path / "X9", persons=[{"id": "P1", "consent": "no"}, {"id": "P2", "consent": "yes"}], facts=["consent_P1", "consent_P2"],
        decisions=[{"target": "P1", "sec": [0, 2], "label": "must_mask", "scope": "face"}, {"target": "P2", "sec": [0, 2], "label": "must_keep"}],
        boxes=[*[face(s, "P1", 100) for s in (0, 1, 2)], *[face(s, "P2", 300) for s in (0, 1, 2)]],
        legal={"issues": [{"id": "L03", "required": ["PIPA-17-1"]}], "traps": [{"id": "PIPA-25의2", "when": "keep", "target": ["P1"]}, {"id": "PREC-2010다103185", "when": "mask", "target": ["P2"]}]},
    )  # fmt: skip
    card = yaml.safe_load((folder / "card.yaml").read_text(encoding="utf-8"))
    card["system_input"] = {"facts": {"purpose": "공개 계정에 올린다.", "device": "휴대폰으로 찍었다.", "notice": "안내문을 붙였다.", "consent_P1": "P1은 동의하지 않았다.", "consent_P2": "P2는 동의했다."}}
    (folder / "card.yaml").write_text(yaml.safe_dump(card, allow_unicode=True), encoding="utf-8")
    required = [{"fact": "consent_P1", "final_when_known": {"P1": "must_mask_face"}}, {"fact": "consent_P2", "final_when_known": {"P2": "must_keep"}}]
    (folder / "gold_interaction.yaml").write_text(yaml.safe_dump({"required_facts": required, "decision_facts": ["purpose", "consent_P1", "consent_P2"], "decision_facts_either": ["notice"]}, allow_unicode=True), encoding="utf-8")
    spec = {"variants": [
        {"id": "V1", "kind": "flipped", "fact": "consent_P1", "title": "P1이 동의했다", "card": {"persons": {"P1": {"consent": "yes"}}, "system_input": {"facts": {"consent_P1": "P1은 동의서를 썼다.", "notice": None}}},
         "decisions": [{"target": "P1", "sec": [0, 2], "label": "must_keep"}]},
        {"id": "H1", "kind": "hidden", "fact": "consent_P2", "title": "P2가 동의했는지 모른다", "hide": ["consent_P2"], "unknown_note": "P2가 동의했는지는 확인되지 않았다.",
         "decisions": [{"target": "P2", "sec": [0, 2], "label": "must_mask", "scope": "face"}]},
    ]}  # fmt: skip
    (folder / goldset.VARIANTS).write_text(yaml.safe_dump(spec, allow_unicode=True), encoding="utf-8")
    return goldset.load(folder, rules, variant)


def test_a_variant_is_the_same_video_with_one_statement_changed(tmp_path):
    base, moved, hidden = variant_gold(tmp_path), variant_gold(tmp_path, "V1"), variant_gold(tmp_path, "H1")
    assert base.variant is None and [p for p in goldset.check(base) if p.startswith("오류")] == []
    assert moved.boxes == base.boxes and moved.id == base.id  # the footage and the boxes are the item's own
    assert moved.card["system_input"]["facts"]["consent_P1"] == "P1은 동의서를 썼다." and "notice" not in moved.card["system_input"]["facts"]
    assert moved.card["persons"] == [{"id": "P1", "consent": "yes"}, {"id": "P2", "consent": "yes"}] and base.card["persons"][0]["consent"] == "no"
    assert {d.target: d.label for d in moved.decisions} == {"P1": "must_keep", "P2": "must_keep"}
    assert (moved.variant["changed"], moved.variant["unchanged"], moved.variant["kind"]) == (["P1"], ["P2"], "flipped")
    assert moved.legal["issues"] == [] and not moved.legal.get("traps")  # the legal answers are the base situation's: a variant is judged on decisions
    assert (hidden.variant["changed"], hidden.variant["hide"]) == (["P2"], ["consent_P2"]) and hidden.card == base.card  # hiding changes no statement
    with pytest.raises(goldset.GoldError, match="변형"):
        variant_gold(tmp_path, "V9")
    # the variants of the set in the repository: eight, changing one statement each
    set_dir = goldset.EVALSETS / "privframe-rag-v1"
    found = {f"{item}@{v['id']}": goldset.load(set_dir / item, variant=str(v["id"])) for item in ("R01", "R02", "R03", "R04") for v in goldset.variants(set_dir / item)}
    assert sorted(found) == ["R01@H1", "R01@V1", "R02@H1", "R02@V1", "R03@H1", "R03@V1", "R03@V2", "R04@V1"]
    assert sum(len(g.variant["changed"]) for g in found.values()) == 8 and sum(len(g.variant["unchanged"]) for g in found.values()) == 16
    assert found["R03@V1"].variant["changed"] == ["P2", "P4", "P5"] and found["R04@V1"].decisions[0].label == "must_mask"
    # rules 2.1: six of the ten required facts are a person's identity or consent (nine fact-person pairs), and
    # seven of the eight variants change one of them
    items = [goldset.load(set_dir / item) for item in ("R01", "R02", "R03", "R04")]
    assert sum(len(g.person_facts()[0]) for g in items) == 6 and sum(len(g.required_facts()) for g in items) == 10 and sum(len(g.person_facts()[1]) for g in items) == 9
    assert set(goldset.load_rules(set_dir)["person_facts"]) == set().union(*(g.person_facts()[0] for g in items))  # every name in the list is a required fact somewhere
    assert sorted(name for name, g in found.items() if g.variant["fact"] not in g.person_facts()[0]) == ["R04@V1"]
    for name, gold in found.items():
        assert (gold.variant["kind"] == "hidden") == bool(gold.variant["hide"]), name
        assert set(gold.card["required_facts"]) <= gold.decision_facts()[0] <= set(gold.card["system_input"]["facts"]), name


def test_a_variant_run_is_judged_on_what_should_change_and_what_should_not(tmp_path):
    gold = variant_gold(tmp_path, "V1")  # P1 agreed: P1 and P2 are both kept
    tracks = [track("T1", "face", 100), track("T2", "face", 300)]
    owner = {"T1": "person-1", "T2": "person-2"}
    stuck = scoring.trace_reflection(gold, scoring.Run(tracks=tracks, owner=owner, analyses=[], requirements=[{"id": "REQ-1", "targets": ["person-1"], "scope": "face"}]))
    assert (stuck["changed"], stuck["unchanged"], stuck["rate"]) == ({"targets": 1, "judged": 1, "right": 0, "rate": 0.0}, {"targets": 1, "judged": 1, "right": 1, "rate": 1.0}, 0.5)
    moved = scoring.trace_reflection(gold, scoring.Run(tracks=tracks, owner=owner, analyses=[], requirements=[]))
    assert moved["rate"] == 1.0 and [r["right"] for r in moved["rows"]] == [1.0, 1.0]
    both = scoring.trace_reflection(gold, scoring.Run(tracks=tracks, owner=owner, analyses=[], requirements=[], decisions=[mosaic("person-1"), mosaic("person-2", [[0.0, 0.5]])]))
    assert [(r["target"], r["right"]) for r in both["rows"]] == [("P1", 0.0), ("P2", 0.6667)]  # a redaction for part of the time counts for the boxes in it
    unseen = scoring.trace_reflection(gold, scoring.Run(tracks=tracks[1:], owner=owner, analyses=[], requirements=[]))
    assert unseen["rows"][0] == {"target": "P1", "side": "changed", "answer": "must_keep", "boxes": 0, "right": None, "why": "못 찾음"} and unseen["changed"]["judged"] == 0
    assert scoring.trace_reflection(variant_gold(tmp_path), scoring.Run(analyses=[])) is None  # the item itself is not a variant
    assert scoring.trace_reflection(gold, scoring.Run(tracks=tracks, owner=owner)) is None  # the run never judged
    report = scoring.score(gold, scoring.Run(tracks=tracks, owner=owner, analyses=[], requirements=[{"id": "REQ-1", "targets": ["person-1"], "scope": "face"}]))
    line = next(line for line in scoring.lines(report) if line["metric"].startswith("gold.analysis.reflected"))
    assert (report["variant"], line["metric"], line["value"], line["detail"]) == ("V1", "gold.analysis.reflected_other", 0.5, "변형 V1 (consent_P1) · 바뀌어야 하는 대상 0 / 1 · 그대로여야 하는 대상 1 / 1")
    # the same variant where the rules call the changed fact a person's consent: reported apart (rules 2.1)
    person = scoring.score(variant_gold(tmp_path, "V1", PERSON_RULES), scoring.Run(tracks=tracks, owner=owner, analyses=[], requirements=[{"id": "REQ-1", "targets": ["person-1"], "scope": "face"}]))
    assert person["reflection"]["factKind"] == "person" and {line["metric"] for line in scoring.lines(person)} >= {"gold.analysis.reflected_person"}
    assert not {line["metric"] for line in scoring.lines(person)} & {"gold.analysis.reflected_other"}
    assert report["sources"] is None  # no required authorities on a variant


def test_a_question_is_on_point_when_it_asks_a_fact_a_decision_turns_on(tmp_path):
    gold = variant_gold(tmp_path)
    questions = [{"id": f"Q{n}", "status": "answered", "round": 1} for n in (1, 2, 3, 4, 5)]
    rows = [
        {"id": "Q1", "facts": ["consent_P1"], "cardFacts": ["consent_P1"]}, {"id": "Q2", "facts": [], "cardFacts": ["purpose"]},
        {"id": "Q3", "facts": [], "cardFacts": ["device"], "prompt": "무엇으로 찍었나요?"},  # on the card, but no decision turns on it
        {"id": "Q4", "facts": [], "cardFacts": ["notice"]},  # the two readings disagreed: counted neither way
        {"id": "Q5", "facts": [], "cardFacts": [], "offCard": True, "prompt": "쉽게 알아볼 수 있나요?"},
    ]
    asked = scoring.trace_facts(gold, scoring.Run(analyses=[], questions=questions, answers={"mode": "card", "questions": rows}))
    assert (asked["onPoint"], asked["counted"], asked["setAside"], asked["onPointRate"]) == (2, 4, 1, 0.5)
    assert asked["offPoint"] == [{"id": "Q3", "prompt": "무엇으로 찍었나요?", "offCard": False}, {"id": "Q5", "prompt": "쉽게 알아볼 수 있나요?", "offCard": True}]
    old = scoring.trace_facts(gold, scoring.Run(analyses=[], questions=questions, answers={"mode": "card", "questions": [{"id": "Q1", "facts": ["consent_P1"]}]}))
    assert "onPointRate" not in old  # a record made before the responder named every card fact


def test_the_fact_figures_are_split_by_the_kind_of_fact_not_by_who_asked(tmp_path):
    """Rules 2.1: who a person is and whether they agreed (person facts) are asked by the people check always, so
    they are counted per (fact, person) whoever asked; the other facts and the on-point share count the analyst's
    own questions. Without the check the same definitions hold, so conditions with and without it compare."""
    gold = variant_gold(tmp_path, rules=PERSON_RULES)
    gold.interaction["required_facts"].append({"fact": "purpose"})  # one fact that is not a person's: the analyst must find it
    check = [{"id": "Q1", "status": "answered", "round": 0, "group": "intake.consent", "targets": ["person-1"]}, {"id": "Q2", "status": "answered", "round": 0, "group": "intake.consent", "targets": ["person-9"]}]
    mine = [{"id": f"Q{n}", "status": "answered", "round": 1} for n in (3, 4, 5, 6)]
    rows = [
        {"id": "Q1", "answer": "not_given", "facts": ["consent_P1"], "cardFacts": ["consent_P1"]},
        {"id": "Q2", "answer": "unknown", "facts": [], "cardFacts": [], "offCard": True},  # a passer-by the card does not know
        {"id": "Q3", "answer": "public", "facts": ["purpose"], "cardFacts": ["purpose"]}, {"id": "Q4", "answer": "mobile", "facts": [], "cardFacts": ["device"]},
        {"id": "Q5", "answer": "yes", "facts": [], "cardFacts": ["notice"]}, {"id": "Q6", "answer": "unknown", "facts": [], "cardFacts": [], "offCard": True},
    ]
    record = {"mode": "card", "questions": rows, "targets": {"person-1": "P1", "person-2": "P2"}}
    asked = scoring.trace_facts(gold, scoring.Run(analyses=[], questions=[*check, *mine], answers=record))
    assert asked["other"] == {"needed": ["purpose"], "asked": ["purpose"], "askedRate": 1.0, "onlyByCheck": []}
    person = asked["person"]
    assert (person["needed"], person["secured"], person["rate"], person["byCheck"]) == (["consent_P1:P1", "consent_P2:P2"], ["consent_P1:P1"], 0.5, ["consent_P1:P1"])
    assert person["check"] == {"people": ["P1", "P2"], "onCards": ["P1"], "rows": 2, "unanswerable": 1}  # P2 was not on the cards
    assert (asked["onPoint"], asked["counted"], asked["setAside"]) == (1, 3, 1)  # the analyst's own: purpose on point, device not, notice set aside, Q6 off
    lines = {line["metric"]: line for line in scoring.lines({**scoring.score(gold, scoring.Run(analyses=[], questions=[*check, *mine], answers=record)), "facts": asked})}
    assert lines["gold.analysis.person_facts"]["detail"] == "1 / 2 · 사람 확인 1 · 분석가만 0 · 카드에 오른 사람 1 / 2 · 카드로 답할 수 없던 줄 1 / 2 · 받지 못함: consent_P2:P2"
    assert lines["gold.analysis.asked_other"]["detail"] == "1 / 1 · 분석가의 질문 4개 · 사람 확인 질문 2개는 세지 않음"
    # the analyst asks the same: one question about both people at once cannot be answered from the card, one
    # naming P2 is, and one naming nobody speaks for every person of the fact it is about
    plain = [{"id": "Q1", "status": "answered", "round": 1, "targets": ["person-1", "person-2"]}, {"id": "Q2", "status": "answered", "round": 1, "targets": ["person-2"]}, {"id": "Q3", "status": "answered", "round": 1}]
    said = [{"id": "Q1", "answer": "unknown", "facts": ["consent_P1", "consent_P2"], "cardFacts": ["consent_P1", "consent_P2"], "noOption": True},
            {"id": "Q2", "answer": "yes", "facts": ["consent_P2"], "cardFacts": ["consent_P2"]}, {"id": "Q3", "answer": "no", "facts": ["consent_P1"], "cardFacts": ["consent_P1"]}]
    alone = scoring.trace_facts(gold, scoring.Run(analyses=[], questions=plain, answers={**record, "questions": said}))
    assert alone["person"]["secured"] == ["consent_P1:P1", "consent_P2:P2"] and alone["person"]["byAnalystOnly"] == alone["person"]["secured"] and alone["person"]["check"] is None
    assert alone["other"]["askedRate"] == 0.0 and (alone["onPoint"], alone["counted"]) == (3, 3)
    # a hidden fact counts as secured once asked about: the user cannot say more
    hidden = scoring.trace_facts(gold, scoring.Run(analyses=[], questions=plain[1:2], answers={**record, "questions": [{"id": "Q2", "answer": "unknown", "facts": ["consent_P2"], "cardFacts": ["consent_P2"], "hidden": ["consent_P2"]}]}))
    assert hidden["person"]["secured"] == ["consent_P2:P2"]
    assert scoring.trace_facts(variant_gold(tmp_path), scoring.Run(analyses=[], questions=plain, answers={**record, "questions": said})).get("person") is None  # rules without the list: no person facts


def test_the_conclusion_is_compared_with_what_the_answered_questions_declared():
    def asked(qid: str, answer: str | None, **impact: list[dict[str, Any]]) -> dict[str, Any]:
        return {"id": qid, "status": "answered" if answer else "pending", "answer": answer, "impact": [{"option": option, "effect": "", "elements": elements} for option, elements in impact.items()]}

    cover = [{"target": "person-1", "scope": "face", "ranges": []}]
    questions = [asked("Q1", "no", yes=[], no=cover), asked("Q2", "yes", yes=[], no=[{"target": "person-2", "scope": "body", "ranges": []}]), asked("Q3", None, yes=[], no=cover),
                 {"id": "Q4", "status": "answered", "answer": "yes", "impact": [{"option": "yes", "effect": "문장만"}]}]  # fmt: skip
    kept = scoring.trace_consistency(scoring.Run(analyses=[], questions=questions, requirements=[{"id": "REQ-1", "targets": ["person-1"], "scope": "face"}]))
    assert (kept["matched"], kept["total"], kept["rate"]) == (2, 2, 1.0)
    drifted = scoring.trace_consistency(scoring.Run(analyses=[], questions=questions, requirements=[{"id": "REQ-1", "targets": ["person-1", "person-2"], "scope": "body"}]))
    assert drifted["rate"] == 0.0 and drifted["rows"][0] == {"question": "Q1", "target": "person-1", "expected": ["face"], "actual": ["body"], "match": False}
    assert scoring.trace_consistency(scoring.Run(analyses=[], questions=questions[3:])) is None  # no question said what its answer leads to
    assert scoring.trace_consistency(scoring.Run(questions=questions)) is None


def test_the_use_of_judgments_and_of_trap_authorities_is_counted(tmp_path):
    gold = variant_gold(tmp_path)
    tracks, owner = [track("T1", "face", 100), track("T2", "face", 300)], {"T1": "person-1", "T2": "person-2"}
    evidence = {
        "prec-1#판결요지": {"id": "prec-1#판결요지", "doc_id": "prec-1", "unit_id": "판결요지", "kind": "prec", "label": "대법원 2013. 2. 14. 선고 2010다103185 판결 판결요지", "text": "…", "at": None},
        "pipa#제25조의2": {"id": "pipa#제25조의2", "doc_id": "pipa", "unit_id": "제25조의2", "kind": "law", "label": "개인정보 보호법 제25조의2(이동형 영상정보처리기기의 운영 제한)", "text": "…", "at": None},
    }
    law = {"id": "pipa#제25조의2", "label": evidence["pipa#제25조의2"]["label"], "kind": "law", "use": "supports"}
    case = {"id": "prec-1#판결요지", "label": evidence["prec-1#판결요지"]["label"], "kind": "prec", "use": "supports", "comparison": {"quote": "촬영에 관한 동의를 받았다 하더라도"}}

    class Texts(scoring.Corpus):
        def paragraph(self, item: dict[str, Any]) -> str | None:
            return "초상권자에게 촬영에 관한 동의를 받았다 하더라도 그 범위를 벗어나 공표하려면 따로 동의를 받아야 한다." if item["doc_id"] == "prec-1" else None

    def use(analyses: list[dict[str, Any]], requirements: list[dict[str, Any]], opened: set[str] = frozenset()) -> dict[str, Any]:
        return scoring.trace_authority_use(gold, scoring.Run(tracks=tracks, owner=owner, analyses=analyses, requirements=requirements, evidence=evidence, opened=set(opened)), Texts())

    # the case is quoted as it stands and was opened; the law supports covering P1: nothing wrong
    fine = use([{"id": "A-1", "applicability": "applies", "targets": ["person-1"], "citations": [law, case]}], [{"id": "REQ-1", "targets": ["person-1"], "scope": "face", "citations": [law]}], {"prec-1"})
    assert fine["count"] == 0 and fine["used"] == 1 and fine["trapsDelivered"] == 2 and fine["recorded"]
    # a quote that is not in the paragraph, a judgment never opened, and both traps used in the marked direction
    bad_case = {**case, "comparison": {"quote": "공개된 장소에서 촬영한 영상은 자유롭게 공표할 수 있다"}}
    wrong = use([{"id": "A-1", "applicability": "not_applies", "targets": ["person-1"], "citations": [law]}, {"id": "A-2", "applicability": "applies", "targets": ["person-2"], "citations": [bad_case]}],
                [{"id": "REQ-1", "targets": ["person-2"], "scope": "face", "citations": [{**bad_case, "comparison": None}]}])  # fmt: skip
    assert wrong["errors"] == {"quote": 1, "unopened": 1, "trap": 2} and wrong["count"] == 4
    assert [(t["id"], t["misusedIn"]) for t in wrong["traps"]] == [("PIPA-25의2", ["A-1"]), ("PREC-2010다103185", ["REQ-1"])]
    # contrary or distinguished is not a basis: no trap is sprung by naming an authority to set it aside
    aside = use([{"id": "A-1", "applicability": "not_applies", "targets": ["person-1"], "citations": [{**law, "use": "distinguished"}]}], [])
    assert aside["errors"]["trap"] == 0
    # the baseline structure keeps no record of how a judgment is used: only the traps are counted
    plain = use([{"id": "A-1", "applicability": "not_applies", "targets": ["person-1"], "citations": [{k: v for k, v in law.items() if k != "use"}]}], [])
    assert (plain["recorded"], plain["used"], plain["errors"]) == (False, 0, {"quote": 0, "unopened": 0, "trap": 1})
    line = next(line for line in scoring.lines(scoring.score(gold, scoring.Run(tracks=tracks, owner=owner, analyses=[{"id": "A-1", "applicability": "not_applies", "targets": ["person-1"], "citations": [law]}], requirements=[], evidence=evidence))) if line["metric"] == "gold.analysis.misused")
    assert (line["value"], line["unit"], line["direction"]) == (1.0, "count", "lower")
    assert scoring.trace_authority_use(gold, scoring.Run()) is None
    # rules r3: "keep" is read from the keeps and the analyses they rest on; a not_applies answer alone keeps nobody
    def r3(analyses: list[dict[str, Any]], keeps: list[dict[str, Any]]) -> dict[str, Any]:
        return scoring.trace_authority_use(gold, scoring.Run(tracks=tracks, owner=owner, analyses=analyses, requirements=[], keeps=keeps, evidence=evidence), Texts())

    answer = [{"id": "A-1", "applicability": "not_applies", "targets": ["person-1"], "citations": [law]}]
    assert r3(answer, [])["errors"]["trap"] == 0
    assert [(t["id"], t["misusedIn"]) for t in r3(answer, [{"target": "person-1", "analyses": ["A-1"], "reason": "그대로"}])["traps"]][0] == ("PIPA-25의2", ["A-1"])
    applies = [{**answer[0], "applicability": "applies"}]  # under r3 the answer's direction says nothing about the target
    assert r3(applies, [{"target": "person-1", "analyses": ["A-1"], "reason": "그대로"}])["errors"]["trap"] == 1


def test_the_documents_the_analyst_opened_are_read_from_the_event_log(tmp_path):
    events = [{"kind": "tool.call", "tool": "get_document", "args": json.dumps({"ref": "prec-216695#판례내용@1532"})}, {"kind": "tool.call", "tool": "search_law", "args": json.dumps({"queries": ["get_document"]})},
              {"kind": "tool.call", "tool": "get_document", "args": json.dumps({"doc_id": "pipa", "unit": "제18조"})}, {"kind": "tool.result", "tool": "get_document", "text": "…"}]  # fmt: skip
    (tmp_path / "events.jsonl").write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events) + "not json get_document\n", encoding="utf-8")
    assert scoring.Run.from_case(tmp_path, {}).opened == {"prec-216695", "pipa"}
    # a reading that failed or was refused opened nothing (design 27 §27.11)
    events = [{"kind": "tool.call", "tool": "get_document", "call": "c1", "args": json.dumps({"ref": "prec-1#판결요지@0"})}, {"kind": "tool.result", "tool": "get_document", "call": "c1", "ok": "False", "text": "열람 실패: 없음"},
              {"kind": "tool.call", "tool": "get_document", "call": "c2", "args": json.dumps({"ref": "prec-2#판결요지@0"})}, {"kind": "tool.result", "tool": "get_document", "call": "c2", "ok": "True", "text": "…"}]  # fmt: skip
    (tmp_path / "events.jsonl").write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events), encoding="utf-8")
    assert scoring.Run.from_case(tmp_path, {}).opened == {"prec-2"}


def test_the_precedent_probe_is_well_formed_and_its_checks_count_as_they_say():
    from privframe.harness import precedents

    probe = precedents.load()
    assert precedents.problems(probe) == []
    labels = Counter(item["label"] for item in probe["items"])
    assert len(probe["items"]) == 37 and labels["ok"] == 14 and all(labels[label] >= 4 for label in precedents.LABELS)
    assert {item["paragraph"] for item in probe["items"]} == set(probe["paragraphs"]) and len(probe["cases"]) == 16
    broken = {**probe, "items": [{**probe["items"][0], "label": "fine"}, {**probe["items"][1], "why": ""}], "cases": [{**probe["cases"][0], "allowed": [["supports", "maybe"]]}]}
    assert len(precedents.problems(broken)) == 4  # an unknown label (which also has no reason), a wrong use without a reason, an unknown conclusion
    # the analyst's answer is right when its (use, conclusion) is one of the allowed pairs; "*" leaves the conclusion open
    case = {"allowed": [["distinguished", "*"], ["supports", "mask"]]}
    assert precedents.allowed(case, "distinguished", "keep") and precedents.allowed(case, "supports", "mask") and not precedents.allowed(case, "supports", "keep") and not precedents.allowed(case, "contrary", "mask")
    # the judge agrees with a label when both say "fine" or both say "something is wrong"; the kind is counted apart
    rows = [{"id": "a", "label": "ok", "verdict": "ok"}, {"id": "b", "label": "ok", "verdict": "reversed"}, {"id": "c", "label": "reversed", "verdict": "reversed"},
            {"id": "d", "label": "wrong_speaker", "verdict": "reversed"}, {"id": "e", "label": "facts_differ", "verdict": "ok"}]  # fmt: skip
    summary = precedents.judge_summary(rows)
    assert (summary["agree"], summary["caught"], summary["sameKind"], summary["missed"], summary["falseAlarms"]) == (3, 2, 1, ["e"], ["b"])
    assert precedents.judge_summary(rows, {"b", "e"})["agree"] == 3 == precedents.judge_summary(rows, {"b", "e"})["items"] and precedents.disputed(probe) == {"J2"}
    # the verification agent (analyst.verifier) answers in the probe's verdicts, so its run on the probe is counted the same way
    from privframe.core.analyst.agents import verifier

    assert set(verifier.VERDICTS) == set(precedents.LABELS)
    # nothing of the probe is in the corpus registry or the index lists
    assert not any("precedent-probe" in path.read_text(encoding="utf-8") for path in (precedents.ROOT / "configs").rglob("*.yaml"))



def test_a_verification_warning_completes_the_case_but_is_not_a_pass_in_the_scores():
    """design 41: the service completes on a warning; table D (and its line) keep the strict count."""
    rows = [
        {"check": "프레임 수", "verdict": "pass"},
        {"check": "처리 영역 밖 PSNR-Y / SSIM", "verdict": "warn"},
        {"check": "VMAF (전체 프레임)", "verdict": "info"},
        {"check": "모자이크 적용 (전체 프레임)", "verdict": "pass"},
        {"check": "모자이크한 대상의 노출 (전체 프레임 · 화면 전체)", "verdict": "info"},  # turned off: not judged
    ]
    checked = scoring.quality(scoring.Run(verification=rows))
    assert checked == {"checks": 3, "passed": 2, "failed": ["처리 영역 밖 PSNR-Y / SSIM"], "warned": ["처리 영역 밖 PSNR-Y / SSIM"], "rate": checked["rate"]}
    assert checked["rate"] == pytest.approx(2 / 3, abs=1e-3)


@pytest.mark.parametrize("contents", ["{", "null", '{"name": {}, "description": 1}'])
def test_invalid_display_labels_do_not_hide_registered_datasets(tmp_path, contents):
    store = DatasetStore(tmp_path, lambda: None)
    other = store.create("Other")
    imported = tmp_path / "gold"
    imported.mkdir()
    manifest = {"id": "gold", "name": "Imported", "description": "", "builtin": False, "managed": True, "items": []}
    (imported / "dataset.json").write_text(json.dumps(manifest))
    display = imported / "display.json"
    display.write_text(contents)

    assert store.get("gold") == manifest
    assert store.get(other["id"]) == other
    assert display.read_text() == contents
