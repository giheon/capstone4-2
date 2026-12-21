import json

from privframe.service.inspector import records
from privframe.service.run_lineage import frame_data


def save(root, name, data):
    path = root / name
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(data))


def track(name, kind, x):
    return {"id": name, "kind": kind, "points": [{"f": 0, "box": [x, 2, 3, 4]}]}


def test_group_exposes_person_body_with_owner_and_excludes_ocr(tmp_path):
    save(tmp_path, "perception/tracks.json", [track("T3", "person", 10), track("TX", "text", 20)])
    save(tmp_path, "perception/persons.json", {"persons": [{"id": "person-1", "body_tracks": ["T3"]}]})
    frame = frame_data(tmp_path, "group", "", "", 0)
    assert [t["id"] for t in frame["tracks"]] == ["T3"]
    assert [(b["id"], b["owners"], b["box"]) for b in frame["boxes"]] == [("T3", ["person-1"], [10, 2, 3, 4])]


def test_assembled_uses_plate_outline_without_substituting_ocr_or_losing_other_targets(tmp_path):
    ocr = track("TX", "text", 5)
    outline = track("outline-T1-1", "plate", 100)
    other = track("TXT", "text", 200)
    save(tmp_path, "understanding.json", {
        "tracks": [ocr, other], "plates": [{"id": "plate-1", "tracks": ["TX"], "outline": [outline]}],
        "texts": [{"id": "text-1", "tracks": ["TXT"]}],
    })
    save(tmp_path, "perception/texts.json", {"tracks": [ocr, other]})
    assembled = frame_data(tmp_path, "assembled", "", "", 0)
    assert {(b["id"], tuple(b["owners"]), b["box"][0]) for b in assembled["boxes"]} == {
        ("outline-T1-1", ("plate-1",), 100), ("TXT", ("text-1",), 200)}
    assert next(b for b in assembled["boxes"] if b["id"] == outline["id"])["source"] == "통합 번호판 외곽"
    assert [b["id"] for b in frame_data(tmp_path, "ocr", "", "", 0)["boxes"]] == ["TX", "TXT"]
    save(tmp_path, "understanding.json", {"tracks": [ocr], "plates": [{"id": "legacy", "tracks": ["TX"]}]})
    assert frame_data(tmp_path, "assembled", "", "", 0)["boxes"][0]["owners"] == ["legacy"]


def test_failed_and_unknown_vlm_status_are_never_adopted(tmp_path):
    for person, result in (("p1", {"status": "failed"}), ("p2", {"status": "ok", "result": {"a": 1}}), ("p3", {})):
        folder = f"perception/vlm_v2/person/{person}/attempt"
        save(tmp_path, f"{folder}/input.json", {})
        save(tmp_path, f"{folder}/result.json", result)
    results = {r.path.parent.parent.name: r.title for r in records(tmp_path) if r.path.name == "result.json"}
    assert results == {"p1": "실패 결과", "p2": "채택 결과", "p3": "상태 미확인 결과"}


def test_inspect_records_keep_siblings_but_never_infer_call_from_folder_order(tmp_path):
    for folder in ["001", "002"]:
        root = tmp_path / "analyst/inspect" / folder
        save(root, "request.json", {"frames": [[2, [0, 0, 1, 1]]]})
        save(root, "result.json", {"status": "ok", "parsed": {}})
        (root / "image-1.jpg").write_bytes(b"jpeg")
        (root / "unrelated.jpg").write_bytes(b"jpeg")
    found = list(records(tmp_path))
    assert {r.request_group for r in found} == {"analyst/inspect/001", "analyst/inspect/002"}
    for folder in ["001", "002"]:
        group = [r for r in found if r.request_group.endswith(folder)]
        assert {r.path.name for r in group} == {"request.json", "result.json", "image-1.jpg"}
        assert all(not r.call and not r.message and not r.tool_ids for r in group)
        assert [r.title for r in group if r.kind == "image"] == ["이미지 1"]


def test_decode_failure_with_only_a_result_belongs_to_its_attempt(tmp_path):
    folder = tmp_path / "perception/vlm_v2/person/person-9/attempt"
    save(folder, "result.json", {"status":"failed","error":"decode"})
    found = list(records(tmp_path))
    assert [(r.title,r.request_group) for r in found] == [("실패 결과",folder.relative_to(tmp_path).as_posix())]
