from tests.conftest import LAB_HASHES, PIPELINE, SERVICE_DEFAULT
from pathlib import Path

import pytest

from privframe.core.infra.pipeline import ProfileSpec, config_hash, list_profiles, load_catalog, load_profile, resolve, service_profiles
from privframe.core.infra.settings import CoreSettings


# values the Lab shows for the same files (frontend/mock/pipeline.ts); the two sides must agree
CLAUDE_API = {"claude-opus-5-5-api": "claude-opus-5-5", "claude-sonnet-5-5-api": "claude-sonnet-5-5", "claude-haiku-5-5-api": "claude-haiku-5-5"}
LLM_SLOTS = ("llm.analyst", "llm.planner", "llm.review_guide", "llm.auditor", "llm.report")
VLM_SLOTS = ("vlm.scene", "vlm.person", "vlm.inspect")


@pytest.mark.parametrize("profile_id", sorted(LAB_HASHES))
def test_config_hash_matches_the_lab(profile_id: str):
    resolved = resolve(load_catalog(PIPELINE), load_profile(PIPELINE, profile_id))
    assert resolved.config_hash == LAB_HASHES[profile_id]


def test_every_profile_has_a_hash_the_lab_was_asked_for():
    assert sorted(list_profiles(PIPELINE)) == sorted(LAB_HASHES)


def test_current_profiles_route_claude_through_openrouter():
    catalog = load_catalog(PIPELINE)
    for profile_id in list_profiles(PIPELINE):
        profile = resolve(catalog, load_profile(PIPELINE, profile_id))
        for slot, part in profile.parts.items():
            assert part.candidate.adapter != "anthropic", (profile_id, slot)
    grader = catalog.slot("llm.grader")
    assert grader.candidate(grader.default).adapter == "openrouter"
    assert grader.hash_baseline == "claude-sonnet-5-5-api"


def test_integral_floats_hash_like_javascript_numbers():
    assert config_hash({"a": "x"}, {"p": 1.0}) == config_hash({"a": "x"}, {"p": 1})


def test_a_part_hashed_only_when_changed_keeps_the_older_hashes():
    """verify.reidentify came after the profiles up to v8: at its default it stays out of the hash (design 41)."""
    catalog = load_catalog(PIPELINE)
    late = ("verify.reidentify", "review.guide", "analyst.harness", "llm.grader")  # review.guide: design 42 · analyst.harness, llm.grader: design 44
    assert not any(catalog.slot(slot).hashed_at_default for slot in late)
    assert all(slot.hashed_at_default for slot in catalog.slots if slot.id not in late)
    v8 = load_profile(PIPELINE, "service-yolo-plate-fusion-v8")
    assert resolve(catalog, v8, {"verify.reidentify": "repair"}).config_hash == LAB_HASHES["service-yolo-plate-fusion-v8"]
    assert resolve(catalog, v8, {"verify.reidentify": "off"}).config_hash == "8b2e13fb"  # the Lab's value for the same choice


def test_the_demo_profile_v9_is_v8_with_two_parts_changed():
    catalog = load_catalog(PIPELINE)
    v8 = resolve(catalog, load_profile(PIPELINE, "service-yolo-plate-fusion-v8"))
    v9 = resolve(catalog, load_profile(PIPELINE, "service-yolo-plate-fusion-v9"))
    changed = {slot: (v8.part(slot).candidate.id, v9.part(slot).candidate.id) for slot in v8.parts if v8.part(slot).candidate.id != v9.part(slot).candidate.id}
    assert changed == {"vlm.prompts": ("independent-v2-boxed-crops", "independent-v3-boxed-crops"), "verify.reidentify": ("repair", "off")}
    assert v9.params == v8.params


def test_the_demo_profile_v10_is_v9_with_the_model_review_guide():
    """Design 42: the review guide written by a model is one part, and nothing else changes."""
    catalog = load_catalog(PIPELINE)
    v9 = resolve(catalog, load_profile(PIPELINE, "service-yolo-plate-fusion-v9"))
    v10 = resolve(catalog, load_profile(PIPELINE, "service-yolo-plate-fusion-v10"))
    changed = {slot: (v9.part(slot).candidate.id, v10.part(slot).candidate.id) for slot in v9.parts if v9.part(slot).candidate.id != v10.part(slot).candidate.id}
    assert changed == {"review.guide": ("rule", "model-v1")} and v10.params == v9.params
    assert v10.part("llm.review_guide").candidate.adapter == "openrouter"


def test_the_effort_high_profile_is_v10_with_the_harness_effort_only():
    """Design 44 E: only the analyst harness part changes, and the effort it passes is high."""
    catalog = load_catalog(PIPELINE)
    v10 = resolve(catalog, load_profile(PIPELINE, "service-yolo-plate-fusion-v10"))
    high = resolve(catalog, load_profile(PIPELINE, "service-yolo-plate-fusion-v10-effort-high"))
    changed = {slot: (v10.part(slot).candidate.id, high.part(slot).candidate.id) for slot in v10.parts if v10.part(slot).candidate.id != high.part(slot).candidate.id}
    assert changed == {"analyst.harness": ("langchain-v1", "langchain-v1-effort-high")} and high.params == v10.params
    assert high.part("analyst.harness").candidate.options["effort"] == "high" and v10.part("analyst.harness").candidate.options["effort"] == "medium"


def test_the_controls_profile_is_the_effort_high_profile_with_the_checks_only():
    """Design 44 B, stacked on E (adopted): only the harness part changes; effort stays high."""
    catalog = load_catalog(PIPELINE)
    high = resolve(catalog, load_profile(PIPELINE, "service-yolo-plate-fusion-v10-effort-high"))
    checked = resolve(catalog, load_profile(PIPELINE, "service-yolo-plate-fusion-v10-effort-high-checks"))
    changed = {slot: (high.part(slot).candidate.id, checked.part(slot).candidate.id) for slot in high.parts if high.part(slot).candidate.id != checked.part(slot).candidate.id}
    assert changed == {"analyst.harness": ("langchain-v1-effort-high", "langchain-v1-effort-high-controls")} and checked.params == high.params
    assert checked.part("analyst.harness").candidate.options == {"effort": "high", "controls": "k1-k3", "grader": "off"}


@pytest.mark.parametrize(("profile_id", "base_id", "harness", "options"), [
    ("service-yolo-plate-fusion-v10-high-checks-grader", "service-yolo-plate-fusion-v10-effort-high-checks", "langchain-v1-effort-high-controls-grader", {"effort": "high", "controls": "k1-k3", "grader": "m2a-rubric-v1"}),
    ("service-yolo-plate-fusion-v10-effort-high-grader", "service-yolo-plate-fusion-v10-effort-high", "langchain-v1-effort-high-grader", {"effort": "high", "controls": "off", "grader": "m2a-rubric-v1"}),
    ("service-yolo-plate-fusion-v10-checks-evidence", "service-yolo-plate-fusion-v10-effort-high-checks", "langchain-v1-effort-high-controls-evidence", {"effort": "high", "controls": "k1-k3", "grader": "m2a-evidence-v1"}),
    ("service-yolo-plate-fusion-v10-high-checks-no-k2", "service-yolo-plate-fusion-v10-effort-high-checks", "langchain-v1-effort-high-controls-no-k2", {"effort": "high", "controls": "k1-k3-no-k2", "grader": "off"}),
])
def test_the_grader_profiles_add_only_the_grader(profile_id, base_id, harness, options):
    """Design 44 D on top of the adopted stage (B adopted or not), and design 45's D′ (the evidence supervisor on B)
    and B′ (B without K2): only the harness part changes."""
    catalog = load_catalog(PIPELINE)
    base = resolve(catalog, load_profile(PIPELINE, base_id))
    graded = resolve(catalog, load_profile(PIPELINE, profile_id))
    changed = {slot for slot in base.parts if base.part(slot).candidate.id != graded.part(slot).candidate.id}
    assert changed == {"analyst.harness"} and graded.params == base.params
    assert graded.part("analyst.harness").candidate.id == harness and graded.part("analyst.harness").candidate.options == options
    assert graded.part("llm.grader").candidate.id == "claude-sonnet-5.5"


def test_missing_parts_take_the_catalog_default():
    catalog = load_catalog(PIPELINE)
    resolved = resolve(catalog, ProfileSpec(id="draft", name="draft"))
    for slot in catalog.slots:
        assert resolved.part(slot.id).candidate.id == slot.default


def test_every_profile_and_service_pointer_refers_to_known_entries():
    catalog = load_catalog(PIPELINE)
    profiles = list_profiles(PIPELINE)
    assert set(service_profiles(PIPELINE).values()) <= set(profiles)
    assert service_profiles(PIPELINE)["default"] == SERVICE_DEFAULT
    service = resolve(catalog, load_profile(PIPELINE, SERVICE_DEFAULT))
    assert {slot: service.part(slot).candidate.id for slot in (
        "perception.tracker", "perception.ocr", "perception.candidate_check", "vlm.prompts", "analyst.intake", "analyst.rules", "verify.reidentify",
    )} == {
        "perception.tracker": "local-motion-v3",
        "perception.ocr": "rapidocr-spatial-adaptive-readings",  # every reading kept for the analyst and the leak check (ADR-0024)
        "perception.candidate_check": "plate-ocr-fusion",
        "vlm.prompts": "independent-v3-boxed-crops",  # the user's person fields V3, in boxed crops only (ADR-0025, v9 2026-12-11)
        "analyst.intake": "off",
        "analyst.rules": "m2a",  # the base of the analyst prompt experiments, by the user's decision (2026-12-09)
        "verify.reidentify": "off",  # the demo profile v9: no re-identification check on the output (ADR-0026)
    }
    for profile_id in profiles:
        spec = load_profile(PIPELINE, profile_id)
        for slot_id, candidate_id in spec.selections.items():
            assert catalog.slot(slot_id).candidate(candidate_id) is not None, f"{profile_id}: {slot_id}={candidate_id}"


def test_override_swaps_one_part(tmp_path: Path):
    catalog = load_catalog(PIPELINE)
    base = load_profile(PIPELINE, "baseline-v2")
    forked = resolve(catalog, base, {"llm.analyst": "gemini-3.8-flash"})
    assert forked.part("llm.analyst").candidate.tier == "efficient"
    assert forked.config_hash != resolve(catalog, base).config_hash


def test_claude_models_can_be_called_on_the_anthropic_api_directly():
    catalog = load_catalog(PIPELINE)
    adapter = catalog.adapters["anthropic"]
    assert (adapter.kind, adapter.label, adapter.lookup) == ("api", "Anthropic API (직접)", None)
    for slot_id in (*LLM_SLOTS, *VLM_SLOTS):
        slot = catalog.slot(slot_id)
        assert "anthropic" in slot.adapters, slot_id
        direct = {c.id: c for c in slot.candidates if c.adapter == "anthropic"}
        assert {identifier: c.ref for identifier, c in direct.items()} == CLAUDE_API, slot_id
        for candidate in direct.values():  # priced, so that a run can be costed without a billed amount from the route
            assert candidate.price and candidate.price[0] > 0 and candidate.price[1] > candidate.price[0]
            assert set(slot.requires) <= set(candidate.caps), (slot_id, candidate.id)
        assert slot.candidate(slot.default).adapter != "anthropic"  # nothing changes for a profile that does not ask for it


def test_the_claude_api_profile_swaps_only_the_api_models_of_the_baseline():
    catalog = load_catalog(PIPELINE)
    baseline, claude = resolve(catalog, load_profile(PIPELINE, "baseline-v2")), resolve(catalog, load_profile(PIPELINE, "claude-api"))
    changed = {slot for slot in baseline.parts if baseline.part(slot).candidate.id != claude.part(slot).candidate.id}
    model_slots = {*LLM_SLOTS, *VLM_SLOTS, "llm.grader"}
    assert changed == {*VLM_SLOTS, "llm.planner", "llm.auditor", "llm.report"}
    for slot in model_slots:
        part = claude.part(slot)
        assert part.candidate.adapter == "openrouter"
        assert part.candidate.ref.startswith("anthropic/claude-")
    assert {key: value for key, value in claude.params.items() if key != "case.cost_cap_usd"} == {key: value for key, value in baseline.params.items() if key != "case.cost_cap_usd"}


def test_cost_caps_of_the_catalog_and_the_profiles():
    catalog = load_catalog(PIPELINE)
    cap = next(p for p in catalog.params if p.id == "case.cost_cap_usd")
    assert (cap.default, cap.min, cap.max, cap.step, cap.unit) == (1.0, 0, 20.0, 0.25, "USD")
    assert "0이면 상한 없음" in cap.label
    caps = {profile_id: resolve(catalog, load_profile(PIPELINE, profile_id)).params["case.cost_cap_usd"] for profile_id in list_profiles(PIPELINE)}
    assert caps == {"baseline-v2": 1, "budget-saver": 0.3, "claude-api": 3, "research-max": 3, "service-yolo": 1, "service-yolo-local-botsort": 1, "service-yolo-local-v2": 1, "service-yolo-local-v3": 1, "service-yolo-plate-fusion": 1, "service-yolo-plate-fusion-linked-v2": 1, "service-yolo-plate-fusion-v2": 1, "service-yolo-plate-fusion-v3": 1, "service-yolo-plate-fusion-v4": 1, "service-yolo-plate-fusion-v5": 1, "service-yolo-plate-fusion-v6": 1, "service-yolo-plate-fusion-v6-rag-off": 1, "service-yolo-plate-fusion-v7": 1, "service-yolo-plate-fusion-v8": 1, "service-yolo-plate-fusion-v9": 1, "service-yolo-plate-fusion-v10-rag-off": 1, "service-yolo-plate-fusion-v10-effort-high": 1, "service-yolo-plate-fusion-v10-effort-high-checks": 1, "service-yolo-plate-fusion-v10-high-checks-grader": 1, "service-yolo-plate-fusion-v10-effort-high-grader": 1, "service-yolo-plate-fusion-v10-checks-evidence": 1, "service-yolo-plate-fusion-v10-high-checks-no-k2": 1, SERVICE_DEFAULT: 1}
    assert all(cap.min <= value <= cap.max for value in caps.values())
    assert resolve(catalog, ProfileSpec(id="draft", name="draft")).params["case.cost_cap_usd"] == 1


def test_an_empty_entry_in_the_environment_counts_as_not_set(monkeypatch, tmp_path):
    for name in ("ANTHROPIC_API_KEY", "OPENROUTER_API_KEY", "OPENAI_API_KEY", "LANGSMITH_API_KEY", "LAW_OC", "GEMINI_API_KEY", "GOOGLE_API_KEY", "PLATE_API_URL", "PLATE_API_KEY"):
        monkeypatch.setenv(name, "")  # as `NAME=` in a copied .env.example leaves it
    settings = CoreSettings(_env_file=None)
    assert settings.anthropic_api_key is None and settings.openrouter_api_key is None
    assert settings.present() == {"OPENROUTER_API_KEY": False, "ANTHROPIC_API_KEY": False, "OPENAI_API_KEY": False, "LANGSMITH_API_KEY": False, "LAW_OC": False, "GEMINI_API_KEY": False, "PLATE_API_URL": False, "PLATE_API_KEY": False}
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    settings = CoreSettings(_env_file=None)
    assert settings.anthropic_api_key.get_secret_value() == "sk-ant-test" and settings.present()["ANTHROPIC_API_KEY"] is True
    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=\nOPENROUTER_API_KEY=sk-or-file\n", encoding="utf-8")
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    monkeypatch.delenv("OPENROUTER_API_KEY")
    from_file = CoreSettings(_env_file=env)
    assert from_file.anthropic_api_key is None and from_file.openrouter_api_key.get_secret_value() == "sk-or-file"
