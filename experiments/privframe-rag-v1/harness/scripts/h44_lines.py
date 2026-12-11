"""Design 44: the official scorer lines and the provision check of design 43, run for design 44's labels, written under
44-records/metrics/lines.<labels>/ (design 43's own records in rag-off/metrics/ are not touched).

It runs experiments/privframe-rag-v1/rag-off/scripts/rag_metrics.py and provision_check.py as they are, with only
their output folder changed.

Usage (repository root): uv run --no-sync --group models python experiments/privframe-rag-v1/harness/scripts/h44_lines.py LABEL [LABEL ...]
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
SCRIPTS = HERE.parent / "rag-off" / "scripts"


def load(name: str, labels: list[str]):
    sys.argv = [name, *labels]  # both scripts read their labels from the command line when they are imported
    spec = importlib.util.spec_from_file_location(f"h44_{name}", SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(labels: list[str]) -> None:
    out = HERE / "44-records" / "metrics" / f"lines.{'+'.join(labels)}"
    out.mkdir(parents=True, exist_ok=True)
    metrics = load("rag_metrics", labels)
    metrics.OUT = out
    metrics.main()
    provisions = load("provision_check", labels)
    provisions.OUT = out
    provisions.main()
    print("written", out)


if __name__ == "__main__":
    main(sys.argv[1:])
