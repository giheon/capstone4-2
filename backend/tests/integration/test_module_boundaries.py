"""Keep team ownership enforceable while checking the callers and shared infrastructure."""
from __future__ import annotations

import ast
from importlib import import_module
from importlib.util import resolve_name
from pathlib import Path
from types import SimpleNamespace

import pytest
from tests.conftest import PIPELINE
from privframe import core
from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
from privframe.core.infra.runtime import CostMeter, Services
from privframe.core.infra.settings import CoreSettings

CORE = Path(core.__file__).parent
OWNERS = {"video", "analyst", "rag", "workflow", "contracts", "infra"}
PUBLIC = {
    "video": set(),
    "rag": {"video.api"},  # PDF OCR reuses the video team's reader through its public interface.
    "analyst": {"video.api", "rag.api"},
    "workflow": {"video.api", "video.nodes", "analyst.api", "analyst.execution", "analyst.audit", "rag.api"},
    "contracts": set(),
    "infra": {"rag.corpus", "rag.retrieval", "rag.runtime", "video.tracking.common", "video.fixture", "analyst.fixture"},
}
LEGACY = {
    "domain", "graph", "prompts", "knowledge", "understanding", "agents", "perception",
    "intake", "geometry", "vlm", "render", "verify", "report", "sources", "lawgokr",
    "parsers", "casetext", "corpus", "selection", "chunking", "retrieval",
}


def imported_modules(path: Path):
    parts = path.relative_to(CORE).with_suffix("").parts
    package = "privframe.core." + ".".join(parts[:-1])
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom):
            base = resolve_name("." * node.level + (node.module or ""), package) if node.level else node.module
            # Include imported names so `from core import graph` and `from video import api` are checked too.
            for alias in node.names:
                yield node.lineno, f"{base}.{alias.name}"


@pytest.mark.parametrize("owner", sorted(OWNERS))
def test_domains_follow_the_declared_dependency_direction(owner):
    violations = []
    for path in sorted((CORE / owner).rglob("*.py")):
        for line, module in imported_modules(path):
            if not module.startswith("privframe.core."):
                continue
            relative = module.removeprefix("privframe.core.")
            dependency = relative.split(".")[0]
            permitted = dependency not in LEGACY
            if owner == "contracts":
                permitted = dependency == "contracts"
            elif dependency in OWNERS - {owner, "contracts", "infra"}:
                permitted = any(relative == api or relative.startswith(api + ".") for api in PUBLIC[owner])
            if not permitted:
                violations.append(f"{path.relative_to(CORE)}:{line} -> {module}")
    assert not violations, "\n".join(violations)


def test_only_owned_packages_remain_and_callers_use_current_imports():
    assert {p.name for p in CORE.glob("*.py")} == {"__init__.py"}
    roots = [CORE.parent, CORE.parents[2] / "tests", CORE.parents[3] / "experiments"]
    violations = []
    for root in roots:
        for path in root.rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and not node.level:
                    names = [f"{node.module}.{a.name}" for a in node.names]
                for name in names:
                    if name.startswith("privframe.core."):
                        area = name.removeprefix("privframe.core.").split(".")[0]
                        if area not in OWNERS:
                            violations.append(f"{path}:{node.lineno} -> {name}")
    assert not violations, "\n".join(violations)


def test_video_graph_entry_points_use_the_stage_implementations():
    from privframe.core.video import nodes

    stages = {
        "preprocess": ("ingest", "ingest_probe", "proxy_step"),
        "tracking": ("detect_track",),
        "analysis.person": ("group_identities", "describe_persons", "describe_more_persons"),
        "analysis.scene": ("describe_segments",),
        "analysis.text_plate": ("ocr", "check_candidates"),
        "observations": ("assemble", "route_identity", "await_identity"),
        "output": ("render_original", "verify_output"),
    }
    for stage, names in stages.items():
        owner = import_module(f"privframe.core.video.{stage}.nodes")
        for name in names:
            assert getattr(nodes, name) is getattr(owner, name)


def test_rag_runtime_reuses_models_but_keeps_corpora_separate(tmp_path, monkeypatch):
    """Moving the index cache out of Services must retain per-profile/corpus sharing."""
    from privframe.core.rag import runtime

    monkeypatch.setattr(runtime, "_INDEXES", {})
    monkeypatch.setattr(runtime, "build_index", lambda store, spec, **kwargs: SimpleNamespace(directory=store.root / "index"))
    profile = resolve(load_catalog(PIPELINE), load_profile(PIPELINE, "claude-api"))
    settings = CoreSettings(data_dir=tmp_path)
    a = Services(settings, profile, CostMeter(0))
    b = Services(settings, profile, CostMeter(0))
    other = Services(settings, profile, CostMeter(0), corpus_dir=tmp_path / "other")
    assert a.index() is a.index() is b.index()
    assert a.index() is not other.index()
