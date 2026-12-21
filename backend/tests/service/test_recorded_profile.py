"""Case restarts and checkpoint reuse keep the pipeline choices the case actually ran."""

import json
import shutil

import pytest
import yaml

from privframe.core.infra.fixture import Fixture
from privframe.service.datasets import DatasetStore
from privframe.service.experiments import ExperimentError, ExperimentManager
from privframe.service.runner import Case, RunError, RunManager, components
from tests.conftest import PIPELINE, SERVICE_DEFAULT


@pytest.fixture
def runs(workspace, tmp_path):
    settings, clip = workspace
    directory = tmp_path / "pipeline"
    shutil.copytree(PIPELINE, directory)
    settings.pipeline_dir = directory
    manager = RunManager(settings)
    try:
        yield manager, clip
    finally:
        manager.close()


def change_profile(manager, *, change_params=False):
    path = manager.settings.pipeline_dir / "profiles" / f"{SERVICE_DEFAULT}.yaml"
    spec = yaml.safe_load(path.read_text())
    spec["selections"]["llm.analyst"] = "claude-sonnet-5-5-api"
    if change_params:
        spec["params"]["rag.top_k"] += 1
    path.write_text(yaml.safe_dump(spec))


@pytest.mark.parametrize("with_grader", [True, False])
def test_legacy_run_start_restores_direct_claude_after_the_profile_migration(runs, with_grader):
    manager, _ = runs
    direct = {
        "llm.analyst": "claude-sonnet-5-5-api",
        "llm.grader": "claude-sonnet-5-5-api",
        "llm.review_guide": "claude-sonnet-5-5-api",
        "llm.report": "claude-haiku-5-5-api",
    }
    original = manager.resolve_profile(SERVICE_DEFAULT, direct, {"case.cost_cap_usd": 3})
    meta = {
        "id": "old",
        "profileId": original.id,
        "profileName": original.name,
        "configHash": original.config_hash,
        "overrides": {},
        "params": {"case.cost_cap_usd": 3},
    }
    case = Case(manager.cases_dir / "old", meta, {})
    case.events = [
        {
            "kind": "run.start",
            "configHash": original.config_hash,
            "components": [c for c in components(original) if with_grader or c["slot"] != "llm.grader"],
        }
    ]
    assert manager.resolve_profile(SERVICE_DEFAULT, params=meta["params"]).config_hash != original.config_hash
    restored = manager.profile_of(case)
    assert restored.config_hash == original.config_hash
    assert restored.part("llm.analyst").candidate.adapter == "anthropic"
    assert restored.part("llm.grader").candidate.adapter == "anthropic"


def test_unstarted_case_keeps_all_profile_choices_and_params_on_disk(runs):
    manager, clip = runs
    original = manager.resolve_profile(SERVICE_DEFAULT)
    case = manager.create(clip, "clip.mp4", profile_id=SERVICE_DEFAULT, start=False)
    change_profile(manager, change_params=True)
    assert manager.resolve_profile(SERVICE_DEFAULT).config_hash != original.config_hash
    stored = json.loads((case.dir / "case.json").read_text())
    restored = manager.profile_of(Case(case.dir, stored["meta"], stored["detail"]))
    assert restored.config_hash == original.config_hash
    assert restored.params == original.params
    assert restored.part("llm.analyst") == original.part("llm.analyst")


def test_unreproducible_legacy_profile_refuses_resume_before_recording_the_answer(runs, monkeypatch):
    manager, _ = runs
    original = manager.resolve_profile(SERVICE_DEFAULT, params={"rag.top_k": 7})
    case = Case(
        manager.cases_dir / "old",
        {
            "id": "old",
            "profileId": original.id,
            "profileName": original.name,
            "configHash": original.config_hash,
        },
        {"status": "AWAITING_ANSWERS", "costCapUsd": 1, "costUsd": 0},
    )
    case.events = [
        {"kind": "run.start", "configHash": original.config_hash, "components": components(original)}
    ]
    waiting = {"payload": "questions", "id": "wait", "node": "await_answers"}
    case.waiting = waiting
    monkeypatch.setattr(manager, "_answered", lambda *args: pytest.fail("accepted a different profile"))
    with pytest.raises(RunError) as error:
        manager.resume(case, "questions", {}, "대답")
    assert error.value.status == 409
    assert case.waiting is waiting and case.status == "AWAITING_ANSWERS"


def test_fork_preview_compares_the_profile_that_produced_the_checkpoint(runs, tmp_path, monkeypatch):
    manager, clip = runs
    case = manager.create(clip, "clip.mp4", profile_id=SERVICE_DEFAULT, start=False)
    datasets = DatasetStore(tmp_path / "datasets", lambda: (clip, {}))
    experiments = ExperimentManager(manager, datasets, tmp_path / "experiments")
    monkeypatch.setattr(experiments, "_reaches", lambda *args: True)
    request = {"from": "plan", "baseProfile": SERVICE_DEFAULT, "datasets": ["sample"], "source": case.id}
    assert experiments.preview(request)["runs"][0]["start"] == "fork"

    change_profile(manager)
    plan = experiments.preview(request)
    assert plan["runs"][0]["candidates"] == []
    assert "법률 분석" in plan["problems"][0]


@pytest.mark.parametrize("fixture", [False, True])
def test_experiment_refuses_append_and_queued_runs_after_its_base_profile_changes(
    runs, tmp_path, monkeypatch, fixture
):
    manager, clip = runs
    if fixture:
        manager.fixture = Fixture()
    datasets = DatasetStore(tmp_path / "datasets", lambda: (clip, {}))
    experiments = ExperimentManager(manager, datasets, tmp_path / "experiments")
    monkeypatch.setattr(experiments, "_ensure_worker", lambda *args: None)
    request = {"from": "perception", "baseProfile": SERVICE_DEFAULT, "datasets": ["sample"]}
    started = experiments.start(request)
    experiment = experiments._find(started["id"])
    queued = experiment["runs"][0]
    plan, make = experiments._begin(experiment, queued)

    change_profile(manager)
    assert experiments.preview({"experiment": started["id"], "datasets": ["sample"]})["problems"]
    with pytest.raises(ExperimentError):
        experiments.launch(started["id"], {"datasets": ["sample"]})
    with pytest.raises(ExperimentError):
        experiments._begin(experiment, queued)
    assert len(experiment["runs"]) == 1
    assert experiments.preview(request)["problems"] == []

    # The profile may have changed after planning but before the case was registered.
    case = make()
    monkeypatch.setattr(manager, "begin", lambda *args: pytest.fail("began a mismatched case"))
    with pytest.raises(ExperimentError):
        experiments._started(queued, plan, case)
    assert manager.list() == [] and not case.dir.exists()


def test_unreproducible_paused_case_keeps_its_cap(runs):
    manager, _ = runs
    original = manager.resolve_profile(SERVICE_DEFAULT, params={"rag.top_k": 7})
    meta = {"id": "old", "profileId": original.id, "configHash": original.config_hash}
    case = Case(manager.cases_dir / "old", meta, {"status": "PAUSED", "costCapUsd": 1, "costUsd": 0})
    with pytest.raises(RunError):
        manager.proceed(case, cost_cap_usd=3)
    assert case.detail["costCapUsd"] == 1
