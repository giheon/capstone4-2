"""Dataset inventory and optional preparation using the production cache keys."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATASETS = ROOT / "data/datasets"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    tmp.replace(path)


def inventory():
    by_hash = {}
    registered = {}
    for registry in sorted(DATASETS.glob("*/dataset.json")):
        for item in read(registry)["items"]:
            path = registry.parent / "videos" / item["filename"]
            registered[path] = item
    registered_paths = sorted(registered, key=lambda p: p.stem)
    extra_paths = sorted(
        set(DATASETS.rglob("*.mp4")) - set(registered), key=lambda p: ("_incoming" in p.parts, p.stem)
    )
    for path in [*registered_paths, *extra_paths]:
        with path.open("rb") as src:
            digest = hashlib.file_digest(src, "sha256").hexdigest()
        item = registered.get(path, {})
        if item.get("sha256") and digest != item["sha256"]:
            raise ValueError(f"Dataset hash mismatch: {path}")
        row = by_hash.setdefault(
            digest, {"id": path.stem, "sha256": digest, "registered": bool(item), "paths": []}
        )
        row["paths"].append(str(path.relative_to(ROOT)))
    return list(by_hash.values())


LOCAL_YOLO_STUDY = "service-yolo-local-botsort"


def context(row, workdir, linked=False, *, profile_id="baseline-v2", artifact_root=None):
    from privframe.core.infra.artifacts import ArtifactStore
    from privframe.core.infra.pipeline import load_catalog, load_profile, resolve
    from privframe.core.infra.runtime import CaseContext, CostMeter, Services
    from privframe.core.infra.settings import CoreSettings

    settings = CoreSettings()
    overrides = {"vlm.prompts": "linked-v2"} if linked else {}
    if profile_id == LOCAL_YOLO_STUDY:
        overrides["perception.tracker"] = "botsort"
    profile = resolve(
        load_catalog(settings.pipeline_dir),
        load_profile(settings.pipeline_dir, "service-yolo" if profile_id == LOCAL_YOLO_STUDY else profile_id),
        overrides,
    )
    services = Services(settings, profile, CostMeter(profile.params["case.cost_cap_usd"]))
    workdir.mkdir(parents=True, exist_ok=True)
    return CaseContext(
        "linked-v2-" + row["id"],
        workdir,
        services,
        None if profile_id == LOCAL_YOLO_STUDY else ArtifactStore(artifact_root or settings.data_dir / "artifacts"),
        reuse=profile_id != LOCAL_YOLO_STUDY,
    )


def upload(row):
    path = ROOT / row["paths"][0]
    return {"upload": {"path": str(path), "filename": path.name}}


def prepare(row, output):
    from langgraph.runtime import Runtime
    from privframe.core.video import nodes

    workdir = output / "_prepare" / row["id"]
    if (workdir / "ready.json").exists():
        return
    ctx = context(row, workdir)
    state = upload(row)
    for step in (
        nodes.ingest,
        nodes.ingest_probe,
        nodes.proxy_step,
        nodes.detect_track,
        nodes.group_identities,
        nodes.ocr,
    ):
        print(row["id"], step.__name__, flush=True)
        update = step(state, Runtime(context=ctx))
        state.setdefault("perception", {}).update(update.pop("perception", {}))
        state.update(update)
    write(workdir / "ready.json", {"sha256": row["sha256"], "perception": state["perception"]})


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("output", type=Path)
    cli.add_argument("--include-archive", action="store_true")
    args = cli.parse_args()
    rows = inventory()
    write(args.output / "inventory.json", rows)
    for row in rows:
        if row["registered"] or args.include_archive:
            try:
                prepare(row, args.output)
            except Exception:
                write(
                    args.output / "_prepare" / row["id"] / "failure.json", {"error": traceback.format_exc()}
                )
                print(row["id"], traceback.format_exc(), flush=True)
