"""Rebuild the recorded linked-v2 YOLO comparisons in a fresh directory, using saved inputs."""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

from dataset import ROOT

RUN = "linked-v2-yolo-20261204"
BASELINE = "linked-v2-20261204"
PRIOR_YOLO = "yolo-api-20261204"
REPORTS = ("detector/report.py", "score_registered.py", "evidence_check.py", "report.py")
HELPERS = ("experiments/yolo-api/review.py", "experiments/yolo-api/score_tracks.py")


def recorded_helpers(snapshot: Path, manifest: Path) -> dict[str, bytes]:
    expected = json.loads(manifest.read_text(encoding="utf-8"))["validation_helper"]
    helpers = {}
    with tarfile.open(snapshot) as bundle:
        for name in HELPERS:
            source = bundle.extractfile(name)
            if source is None:
                raise ValueError(f"검수 스냅샷에 {name}이 없습니다.")
            with source:
                content = source.read()
            if hashlib.sha256(content).hexdigest() != expected[name]:
                raise ValueError(f"보관된 검수 실행기의 SHA-256이 다릅니다: {name}")
            helpers[name] = content
    return helpers


def replay(output: Path) -> Path:
    # Archive scripts and recorded paths use the repository layout before video/ was added.
    studies = ROOT / "data/experiments/video"
    archive = studies / RUN
    tree = output / "data/experiments"
    case = tree / RUN
    links = {
        output / "data/datasets": ROOT / "data/datasets",
        output / "data/compare/analyst-first-input-linked-v2.json": (
            ROOT / "data/compare/analyst-first-input-linked-v2.json"
        ),
        output / "evalsets": ROOT / "evalsets",
        output / "pyproject.toml": ROOT / "pyproject.toml",
        tree / BASELINE: studies / BASELINE,
        tree / PRIOR_YOLO: studies / PRIOR_YOLO,
    }
    inputs = ("verified", "receipts", "detector/_prepare", "detector/summary.json",
              "R02-poster.md", "regression.log", "links-qa.json")
    links.update({case / name: archive / name for name in inputs})
    scripts = (*REPORTS, "detector/prepare.py", "detector/validate.py", "detector/gold.py")
    for path in (*links.values(), *(archive / name for name in scripts)):
        if not path.exists():
            raise FileNotFoundError(path)
    if any(output.is_relative_to(studies / name) for name in (RUN, BASELINE, PRIOR_YOLO)):
        raise ValueError("새 출력 경로를 보존된 실험 폴더 밖에 지정하세요.")
    helpers = recorded_helpers(
        studies / PRIOR_YOLO / "final-verification-source.tar.gz", archive / "detector/reproduction.json"
    )

    output.mkdir(parents=True, exist_ok=False)
    for path, target in links.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(target, target_is_directory=target.is_dir())
    for name, content in helpers.items():
        path = output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    for name in scripts:
        shutil.copyfile(archive / name, case / name)
    # Only report generators run here. Their outputs go beside the links, outside the archive.
    for name in REPORTS:
        subprocess.run([sys.executable, str(case / name)], cwd=output, check=True)
    return case / "README.md"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="A new directory for the regenerated comparison and its input links")
    print(replay(parser.parse_args().output.resolve()))
