"""What the model receives under every measured condition (configs/eval/conditions.yaml), pinned in
tests/snapshots/model-inputs.json: the parts the condition resolves to, the analyst's system prompt, every tool as
it is sent to the Anthropic API (name, description, input schema), the first message for a fixed made-up case, and
under the delegated structure the research agent's prompt, tools and brief.

A change of code or configuration that leaves this test green leaves the measured conditions' model inputs as
they were, so their records stay comparable without running them again. Changing a measured input on purpose is
not done (a new rule gets a new name); a newly measured condition is added with
PRIVFRAME_UPDATE_SNAPSHOTS=1 uv run --no-sync pytest tests/integration/test_model_inputs.py.

Not covered: the baseline structure's first message (it carries the seed bundle read from the index), and what
the tools return (covered by their own tests)."""

import difflib
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import yaml
from tests.conftest import PIPELINE
from langchain_anthropic.chat_models import convert_to_anthropic_tool
from privframe.core.analyst import prompts
from privframe.core.analyst.agents import analyst, casework, casework_m1, research
from privframe.core.analyst import execution as graph
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
from privframe.core.rag.retrieval import OFF as RETRIEVAL_OFF
from privframe.harness.evalset import CONDITIONS, load_condition
from tests.workflow.test_core_planner import (  # noqa: F401 - the made-up understanding: person-1 (face and body), a name tag, a plate
    seen,
    targets,
)

SNAPSHOT = Path(__file__).parents[1] / "snapshots" / "model-inputs.json"
UPDATE = os.environ.get("PRIVFRAME_UPDATE_SNAPSHOTS") == "1"


def measured() -> list[str]:
    conditions = yaml.safe_load(CONDITIONS.read_text(encoding="utf-8"))["conditions"]
    return [name for name, condition in conditions.items() if condition.get("measured")]


def model_inputs(name: str, seen, targets, monkeypatch) -> dict:  # noqa: F811
    named = load_condition(name)
    chosen = resolve(load_catalog(PIPELINE), load_profile(PIPELINE, named["profile"]), named["selections"], named["params"])
    services = SimpleNamespace(part=chosen.part, param=lambda key, default: chosen.params.get(key, default), index=lambda: None, store=SimpleNamespace(load_document=lambda doc: None))
    search = chosen.part("rag.retrieval").candidate.id != RETRIEVAL_OFF
    deps = analyst.AnalystDeps(services=services, understanding=seen, asset=None, vision=None, targets=targets, times=[0.0], search=search)
    out: dict = {"resolved": {slot: part.candidate.id for slot, part in sorted(chosen.parts.items())}, "params": dict(sorted(chosen.params.items()))}

    def tools(built: list) -> dict:
        return {t.name: convert_to_anthropic_tool(t) for t in built}

    rules = chosen.part("analyst.rules").candidate.id
    if casework_m1.is_mission(rules):  # rules m1 (design 35) and m2a · m2b (design 37): their own prompt, tools and first message
        casework_m1.check_supported(services)
        out["system"] = casework_m1.RULESETS[rules].prompt
        out["tools"] = tools(casework_m1.build_tools(deps))
        card = {"id": "Q1", "factKey": "person-1.consent", "round": 0, "prompt": "이번에 하려는 이 영상의 이용에 이 사람이 동의했나요?", "options": [{"value": "given", "label": "받음"}, {"value": "no", "label": "동의하지 않음"}], "status": "answered", "answer": "no", "targets": ["person-1"], "group": "intake.consent"}
        state = {"targets": targets, "questions": [card], "intake": {"detail": {"others": [{"target": "person-9"}]}}}
        out["brief"] = casework_m1.brief(state, seen, services, 10.0, asking=True)
    elif chosen.part("analyst.structure").candidate.id in casework.STRUCTURES:
        out["system"] = casework.CaseworkControl(deps).prompt
        out["tools"] = tools(casework.build_tools(deps))
        monkeypatch.setattr(graph, "_asset", lambda state: SimpleNamespace(meta=SimpleNamespace(duration_s=10.0)))
        state = {
            "targets": targets,
            "questions": [{"id": "Q1", "group": "intake.consent", "status": "answered"}],
            "intake": {"detail": {"others": [{"target": "person-9"}]}},
        }
        facts = [{"questionId": "Q1", "key": "person-1.consent", "value": "no", "valueLabel": "동의하지 않음"}]
        out["brief"] = graph._casework_brief(state, seen, facts, services, search)
        if casework.delegated(deps):
            out["researchSystem"] = prompts.RESEARCH_PROMPT
            out["researchTools"] = tools(research.build_tools(deps))
            out["researchBrief"] = prompts.RESEARCH_BRIEF
    else:
        out["system"] = analyst.system_prompt(chosen.part("rag.results").candidate.id)
        out["tools"] = tools(analyst.build_tools(deps))
    return out


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def pinned(inputs: dict, texts: dict) -> dict:
    """Large values by digest (kept once in `texts`), small ones as they are, so a diff shows what moved."""
    out: dict = {}
    for key, value in inputs.items():
        if key in ("resolved", "params"):
            out[key] = value
        elif isinstance(value, dict):  # tools by name
            out[key] = {}
            for tool_name, definition in value.items():
                texts[digest(definition)] = definition
                out[key][tool_name] = digest(definition)
        else:
            texts[digest(value)] = value
            out[key] = digest(value)
    return out


def show(saved: dict, texts: dict, new_texts: dict, key: str, old: str, new: str) -> str:
    before, after = saved["texts"].get(old), new_texts.get(new)
    as_lines = lambda v: (v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, indent=1, sort_keys=True)).splitlines()  # noqa: E731
    return "\n".join(list(difflib.unified_diff(as_lines(before or ""), as_lines(after or ""), "measured", "now", lineterm="", n=1))[:40])


def test_every_measured_condition_sends_the_model_what_it_sent_when_measured(seen, targets, monkeypatch):  # noqa: F811
    texts: dict = {}
    now = {name: pinned(model_inputs(name, seen, targets, monkeypatch), texts) for name in measured()}
    if UPDATE:
        SNAPSHOT.parent.mkdir(exist_ok=True)
        SNAPSHOT.write_text(json.dumps({"conditions": now, "texts": dict(sorted(texts.items()))}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return
    saved = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert sorted(now) == sorted(saved["conditions"]), "measured conditions differ from the snapshot (a newly measured one is added with PRIVFRAME_UPDATE_SNAPSHOTS=1)"
    problems = []
    for name, inputs in now.items():
        then = saved["conditions"][name]
        for key in sorted(set(inputs) | set(then)):
            if key in ("resolved", "params"):
                if inputs.get(key) != then.get(key):
                    moved = {k: (then.get(key, {}).get(k), inputs.get(key, {}).get(k)) for k in set(inputs.get(key, {})) | set(then.get(key, {})) if then.get(key, {}).get(k) != inputs.get(key, {}).get(k)}
                    problems.append(f"{name} · {key}: {moved}")
            elif isinstance(inputs.get(key), dict) or isinstance(then.get(key), dict):
                for tool_name in sorted(set(inputs.get(key) or {}) | set(then.get(key) or {})):
                    old, new = (then.get(key) or {}).get(tool_name), (inputs.get(key) or {}).get(tool_name)
                    if old != new:
                        problems.append(f"{name} · {key} · {tool_name}\n" + show(saved, texts, texts, key, old, new))
            elif inputs.get(key) != then.get(key):
                problems.append(f"{name} · {key}\n" + show(saved, texts, texts, key, then.get(key), inputs.get(key)))
    assert not problems, "\n\n".join(problems)


def test_the_snapshot_keeps_only_the_texts_it_refers_to():
    saved = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    used = {d for inputs in saved["conditions"].values() for key, value in inputs.items() if key not in ("resolved", "params") for d in (value.values() if isinstance(value, dict) else [value])}
    assert used == set(saved["texts"])
