import json
import os
import shutil

import pytest

from privframe.service import inspector


def test_archived_fork_score_and_submission_keep_their_owner(tmp_path):
    parent, child = (tmp_path / name for name in ("base", "fork"))
    for directory in (parent, child):
        (directory / "analyst").mkdir(parents=True)
    (child / "case.json").write_text(json.dumps({"detail": {"forkedFrom": parent.name, "createdAt": "2026-12-10T19:06:15Z"}}))
    for name, body in (("score.json", '{"rulesVersion":"2.2"}'), ("analyst/m1-submissions.json", "[]")):
        path = parent / name
        path.write_text(body)
        os.utime(path, (1700000000, 1700000000))
        shutil.copy2(path, child / name)
    records = {r.kind: r for r in inspector.records(child)}
    assert records["evaluation"].source_case == "base"
    assert records["evaluation"].title == "부모 실행 평가"
    assert records["analyst"].source_case == "base"
    (parent / "score.json").unlink()
    unknown = next(r for r in inspector.records(child) if r.kind == "evaluation")
    assert unknown.title == "채점 출처 미확인"
    assert not unknown.source_case


def test_fork_does_not_copy_run_local_records(workspace):
    from tests.conftest import manager_for

    settings, clip = workspace
    manager = manager_for(settings)
    try:
        base = manager.create(clip, "clip.mp4")
        assert manager.wait(base, 45) == "AWAITING_ANSWERS"
        files = ("score.json", "issue-judge.json", "fact-judge.json", "responder-io.jsonl",
                 "analyst/messages.jsonl", "analyst/retrieval-trace.jsonl", "analyst/inspect/001/input.json")
        for name in files:
            path = base.dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{}")
        fork = manager.fork(base, "perceive", profile_id=base.meta["profileId"], title="new branch")
        assert not [name for name in files if (fork.dir / name).exists()]
        assert (fork.dir / "original.mp4").is_file()
    finally:
        manager.close()


def test_mixed_message_archive_keeps_only_the_identified_child_response(tmp_path):
    base, child = tmp_path / "base", tmp_path / "child"
    for d in (base, child):
        (d / "analyst").mkdir(parents=True)
    (child / "case.json").write_text(json.dumps({"detail": {"forkedFrom": "base", "createdAt": "2026-12-10T00:00:00Z"}}))
    local = {"kind": "llm", "agent": "legal_analyst", "messageId": "new"}
    (child / "events.jsonl").write_text(json.dumps(local))
    messages = [{"type": "ai", "id": msg} for msg in ("older", "new")]
    (child / "analyst/messages.jsonl").write_text("\n".join(map(json.dumps, messages)))
    docs = list(inspector.records(child))
    assert [(r.message, r.ownership) for r in docs] == [("older", "unknown"), ("new", "local")]


def test_explicit_score_owner_survives_a_folder_copy(tmp_path):
    (tmp_path / "case.json").write_text(json.dumps({"meta": {"localRecordOwnership": 1}, "detail": {"forkedFrom": "parent"}}))
    (tmp_path / "score.json").write_text(json.dumps({"provenance": {"caseId": "parent", "evaluator": "goldset"}}))
    item, = inspector.records(tmp_path)
    assert (item.title, item.source_case, item.ownership) == ("부모 실행 평가", "parent", "inherited")


@pytest.mark.parametrize("legacy", [False, True])
def test_review_fork_keeps_checkpoint_submission_and_plan_without_importing_base_logs(workspace, monkeypatch, legacy):
    from tests.analyst.test_core_casework_m2 import to_review

    manager, base = to_review(workspace, "m2a")
    try:
        submitted = json.loads((base.dir / "analyst/m1-submissions.json").read_bytes())[-1]
        plan = manager.state(base)["plan"]
        if legacy:
            original = manager.saver.get_tuple

            def legacy_tuple(config):
                result = original(config)
                if result and config["configurable"]["thread_id"] == base.id:
                    checkpoint = dict(result.checkpoint)
                    for field in ("channel_values", "channel_versions"):
                        checkpoint[field] = {k: v for k, v in checkpoint[field].items() if k != "last_submission"}
                    return result._replace(checkpoint=checkpoint)
                return result

            monkeypatch.setattr(manager.saver, "get_tuple", legacy_tuple)
            (base.dir / "analyst/m1-submissions.json").write_text(json.dumps([submitted, {"analyses": ["later"]}]))
            base.events.append({"seq": base.events[-1]["seq"] + 1, "kind": "node.end", "node": "legal_analyst", "result": "ok"})

        # A later projection in the parent's case detail must not become the new review's input.
        base.detail["plan"] = {**plan, "version": 999}
        fork = manager.fork(base, "await_review", profile_id=base.meta["profileId"], title="review again")
        assert manager.state(fork)["last_submission"] == submitted
        assert fork.detail["plan"] == plan and not (fork.dir / "analyst/m1-submissions.json").exists()
    finally:
        manager.close()


def test_reused_vlm_group_keeps_observation_and_image_with_the_producing_case(tmp_path):
    group = "perception/vlm_v2/scene/S1/attempt"
    folder = tmp_path / group
    (folder / "images").mkdir(parents=True)
    (folder / "input.json").write_text("{}")
    (folder / "result.json").write_text('{"status": "ok", "result": {"scene":"street"}}')
    (folder / "images/0.jpg").write_bytes(b"fixture")
    ledger = tmp_path / "perception/linked_observations.json"
    ledger.write_text(json.dumps({"scenes": [{"request_dir": group, "source_case_id": "origin"}]}))
    saved = list(inspector.records(tmp_path))
    assert {r.title for r in saved} == {"입력 프롬프트", "채택 결과", "이미지 0"}
    assert all(r.source_case == "origin" and r.ownership == "inherited" for r in saved)


def test_fork_captures_its_own_recording_policy(workspace, monkeypatch):
    from tests.conftest import manager_for

    settings, clip = workspace
    manager = manager_for(settings)
    try:
        base = manager.create(clip, "clip.mp4", notes={"fullRecords": True})
        assert manager.wait(base, 45) == "AWAITING_ANSWERS"
        for default in (False, True):
            monkeypatch.setenv("PRIVFRAME_FULL_RECORDS", "1" if default else "0")
            for notes, expected in (({}, default), ({"fullRecords": not default}, not default)):
                child = manager.fork(base, "perceive", profile_id=base.meta["profileId"], title="child", notes=notes)
                assert json.loads((child.dir / "case.json").read_bytes())["meta"]["fullRecords"] is expected
        assert base.meta["fullRecords"] is True
    finally:
        manager.close()
