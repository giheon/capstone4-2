"""Shared artifact reuse and atomic case-file helpers; no domain decisions."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from privframe.core.infra import stages
from privframe.core.infra.runtime import CaseContext, emit
from privframe.core.infra.util import write_json


def _dir(ctx: CaseContext, name: str) -> Path:
    path = ctx.workdir / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write(path: Path, value: Any) -> None:
    """Write a JSON file by replacing it, so a file that another case or the artifact store shares is never
    changed in place."""
    write_json(path, value)


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


KEY_SILENT = {("vlm.prompts", "v0")}


def _sig(ctx: CaseContext, *slots: str) -> list[str]:
    """What identifies the chosen candidate of each part, for a step key."""
    out = []
    for slot in slots:
        candidate = ctx.services.part(slot).candidate
        if (slot, candidate.id) not in KEY_SILENT:
            out.append(f"{slot}={candidate.id}|{candidate.adapter}|{candidate.ref}")
    return out


def _inputs(ctx: CaseContext, node: str) -> list[Any]:
    """The parts and parameters a step's result depends on (core/infra/stages.py), as they are in this run."""
    step = stages.STEPS[node]
    return [_sig(ctx, *step.slots), [float(ctx.services.param(name)) for name in step.params]]


def _step(ctx: CaseContext, step: str, key: str, files: list[str], compute: Any, *, node: str | None = None, keep: Any = None) -> dict[str, Any]:
    """Run one step, or take its stored result when the same step was already computed from the same inputs
    (core/infra/artifacts.py), unless this run computes everything again (`ctx.reuse`). `compute()` writes `files`
    under the case directory and returns the state update; `keep(update)` can refuse to store a result that
    should be computed again next time (a failed model call)."""
    store = ctx.artifacts
    if store is not None:
        hit = store.restore(step, key, ctx.workdir) if ctx.reuse else None
        if hit is not None:
            cost = float(hit.get("costUsd") or 0.0)
            spent = f" · ${cost:.4f}" if cost else ""
            emit("state", channel="reuse", writer=node or f"perceive/{step}", summary=f"같은 입력 · 같은 부품으로 계산한 결과를 재사용 (처음 계산 {hit['seconds']:.1f}초{spent})", step=step, key=key, savedSec=hit["seconds"], savedCostUsd=cost, source=hit.get("source"))
            return hit["update"]
        for name in files:
            (ctx.workdir / name).unlink(missing_ok=True)  # never write over a file another case may share
    started, spent_before = time.perf_counter(), ctx.services.cost.spent
    update = compute()
    if store is not None and (keep is None or keep(update)):
        # steps of one case run side by side, so a model call of another step can land in this figure; the
        # stored cost is what the case spent while this step ran
        store.store(step, key, ctx.workdir, files, update, time.perf_counter() - started, ctx.case_id, cost_usd=ctx.services.cost.spent - spent_before)
    return update
