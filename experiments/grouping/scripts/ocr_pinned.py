"""Stage 4 with the observation pinned (user decision 2026-12-08, after the pilot pair): conditions A and B start
from ONE perception of each video, so the scene and person descriptions, who was described, the candidate checks
and the identity answers are the same in every run; only the way the OCR readings reach the analyst differs.

Why: with `vlm.prompts` independent-v2 the scene and person descriptions are asked again on every run (they bypass
the step store), so the pilot's A and B read different person descriptions (stage4/README.md §7).

How, without changing the service (the user's condition): this script only calls what the evaluation command
calls (RunManager.create / fork, the card responder through the case notes, the scorer) and, for condition A,
rewrites the forked case's own copy of the observation with the service's own code:
- `base`: one run per video with B's OCR (every reading kept), answered from the item's card like an evaluation
  run, stopped in front of `intake` (after perception and any identity answer).
- `run`: per turn, two forks of that base at `intake`, B as it is and A with the readings taken out. A's texts are
  put together again from the stored candidate rows and the texts without readings (candidates.from_json +
  assemble, as the assemble step does), its provenance names the plain OCR, and its targets are rebuilt with
  understanding.build_targets. Before a pair starts, the two observations are compared (they may differ only in
  the texts' readings and the OCR name; the targets only in a text's detail and values). The pair runs side by
  side and is scored like `privframe-eval run` (records in runs/ocr-pinned-a.jsonl, ocr-pinned-b.jsonl).
- `derive-check`: the A derivation on the pilot pair, free: the pilot's A ran the plain OCR for real, so everything
  that does not come from a vision model's words must equal what the derivation gives from the pilot's B.

    uv run --project backend python experiments/grouping/scripts/ocr_pinned.py derive-check <A case> <B case>
    uv run --project backend python experiments/grouping/scripts/ocr_pinned.py base R02 R04 --yes
    uv run --project backend python experiments/grouping/scripts/ocr_pinned.py run R02 R04 --turns 3 --yes
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
import threading
from pathlib import Path
from typing import Any

from privframe.core.contracts import TextItem, Track
from privframe.core.infra.settings import ROOT, CoreSettings
from privframe.core.infra.util import now_iso, write_atomic
from privframe.core.video.analysis.text_plate import candidates
from privframe.core.video.observations import understanding as views
from privframe.harness.evalset import _index, _score_into, _set_dir, _video
from privframe.service import goldset

SET = "privframe-rag-v1"
READING, PLAIN = "rapidocr-spatial-adaptive-readings", "rapidocr-spatial-adaptive"
# The profile the stage was measured on (the service default then). Named so that A stays "plain OCR" after the default
# moved to service-yolo-plate-fusion-v3, which is this profile with READING (ADR-0024).
PROFILE = "service-yolo-plate-fusion-v2"
LABELS = {"A": "ocr-pinned-a", "B": "ocr-pinned-b"}
ENTRY = "intake"
OUT = ROOT / "experiments" / "grouping" / "stage4" / "pinned"
BASES = OUT / "bases.json"
TIMEOUT = 2400.0


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=1, default=str)


# ---------- condition A from a perception that kept every reading ----------

def plain(directory: Path) -> tuple[Any, list[dict[str, Any]]]:
    """The case's observation as the plain OCR would have left it, and its targets."""
    understanding = views.load(directory / "understanding.json")
    stored = _json(directory / "perception" / "texts.json")
    text_tracks = [Track.model_validate(t) for t in stored["tracks"]]
    texts = [TextItem.model_validate({**t, "readings": []}) for t in stored["texts"]]
    tracks = [Track.model_validate(t) for t in _json(directory / "perception" / "tracks.json")]
    rows = _json(directory / "perception" / "candidates.json")  # the service checks candidates (plate-ocr-fusion)
    _, again, _ = candidates.assemble(candidates.from_json(rows, tracks, text_tracks, texts))
    by_id = {t.id: t for t in again}
    if sorted(by_id) != sorted(t.id for t in understanding.texts):
        raise SystemExit(f"{directory.name}: 다시 맞춘 글자 대상이 다릅니다 {sorted(by_id)} / {[t.id for t in understanding.texts]}")
    for text in understanding.texts:
        rebuilt = by_id[text.id]
        # kind and attached_person are set after assembling (perception.attach_text: track places and the text, not readings)
        if (rebuilt.text, rebuilt.tracks, rebuilt.confidence) != (text.text, text.tracks, text.confidence):
            raise SystemExit(f"{directory.name}: {text.id}가 판독값을 빼고 다시 맞췄을 때 달라집니다")
        text.readings = list(rebuilt.readings)  # empty unless the plain OCR's own line joining kept several values
    understanding.provenance["perception.ocr"] = PLAIN
    return understanding, _built(understanding)


def _built(understanding: Any) -> list[dict[str, Any]]:
    """Targets as the checkpoint holds them: `wire()` gives ranges as tuples, the stored state has them as lists
    (found on the first pinned pair: the only difference, isolate-R02-1.json of the stopped attempt)."""
    return json.loads(json.dumps([t.wire() for t in views.build_targets(understanding)]))


def _texts_without_readings(directory: Path) -> dict[str, Any]:
    stored = _json(directory / "perception" / "texts.json")
    return {**stored, "texts": [{k: v for k, v in t.items() if k != "readings"} for t in stored["texts"]]}


def _diff(a: Any, b: Any, path: str = "") -> list[str]:
    if isinstance(a, dict) and isinstance(b, dict):
        return [d for k in sorted(set(a) | set(b)) for d in _diff(a.get(k), b.get(k), f"{path}/{k}")]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in _diff(x, y, f"{path}/{i}")]
    return [] if a == b else [path]


VLM_WORDS = ("/reason", "/verificationNote")  # what a vision model wrote in its own words (a check's reason)


def derive_check(case_a: str, case_b: str) -> dict[str, Any]:
    cases = CoreSettings().data_dir / "cases"
    natural = views.load(cases / case_a / "understanding.json")
    derived, targets = plain(cases / case_b)
    n, d = natural.model_dump(mode="json"), derived.model_dump(mode="json")
    out: dict[str, Any] = {"A": case_a, "B": case_b, "fields": {}}
    for key in ("tracks", "texts", "plates", "ambiguities", "provenance", "sample_interval", "visible", "checks"):
        out["fields"][key] = [p for p in _diff(n[key], d[key], key) if not p.endswith(VLM_WORDS)]
    natural_targets = {t["id"]: t for t in _built(natural)}
    out["targets"] = {}
    for target in targets:
        mine, theirs = target, natural_targets.get(target["id"])
        if target["kind"] == "person":  # a person's detail and cues are the person model's words, asked again each run
            mine, theirs = {k: target.get(k) for k in ("id", "ranges", "tracks")}, {k: (theirs or {}).get(k) for k in ("id", "ranges", "tracks")}
        out["targets"][target["id"]] = [p for p in _diff(theirs, mine) if not p.endswith(VLM_WORDS)]
    out["textsJson"] = _diff(_json(cases / case_a / "perception" / "texts.json"), _texts_without_readings(cases / case_b))
    out["same"] = not any(out["fields"].values()) and not any(out["targets"].values()) and not out["textsJson"]
    return out


# ---------- the runs ----------

def _item(name: str) -> tuple[Path, dict[str, Any], dict[str, Any], Path]:
    set_dir = _set_dir(SET)
    index = _index(set_dir)
    item = next((i for i in index["items"] if i["id"] == name), None)
    if item is None:
        raise SystemExit(f"{SET}에 항목 {name}이(가) 없습니다.")
    return set_dir, index, item, _video(CoreSettings(), index["id"], item)


def _notes(set_dir: Path, name: str, label: str) -> dict[str, Any]:
    """What makes a run answer from the item's situation card (runner._card_responder), as `privframe-eval run`."""
    return {"answerSheet": str((set_dir / name).relative_to(ROOT)), "variant": None, "hiddenFacts": [], "evalItem": f"{SET}/{name}", "condition": label}


def base(names: list[str]) -> int:
    from privframe.service.runner import RunManager

    bases = _json(BASES) if BASES.exists() else {}
    manager = RunManager(CoreSettings(), max_parallel=1)
    try:
        for name in names:
            set_dir, _, _, video = _item(name)
            case = manager.create(video, video.name, profile_id=PROFILE, overrides={"perception.ocr": READING}, autopilot=True, kind="exp", title=f"{name} 고정 관찰 기준 (4단계)",
                                  stop={"before": [ENTRY]}, experiment="grouping-stage4-pinned", notes=_notes(set_dir, name, "ocr-pinned-base"))  # fmt: skip
            status = manager.wait(case, timeout=TIMEOUT)
            snapshot = manager.checkpoint_before(case, ENTRY)
            bases[name] = {"case": case.id, "status": status, "costUsd": round(float(case.detail.get("costUsd") or 0), 4), "at": now_iso(), "entryReached": snapshot is not None}
            print(f"{name}: 기준 {case.id} · {status} · ${bases[name]['costUsd']:.4f} · {ENTRY} 앞 체크포인트 {'있음' if snapshot else '없음'}", flush=True)
            OUT.mkdir(parents=True, exist_ok=True)
            write_atomic(BASES, _dump(bases))
    finally:
        manager.close()
    return 0 if all(b["entryReached"] for b in bases.values()) else 1


def _prepare_plain(manager: Any, case: Any) -> list[dict[str, Any]]:
    """Condition A in the forked case: its own copy of the observation and its checkpoint's targets. Every file is
    replaced, never written into (a fork shares large files with its base by hard link)."""
    understanding, targets = plain(case.dir)
    views.save(understanding, case.dir / "understanding.json")
    write_atomic(case.dir / "perception" / "texts.json", json.dumps(_texts_without_readings(case.dir), ensure_ascii=False))
    (case.dir / "perception" / "ocr_readings.json").unlink(missing_ok=True)
    config = {"configurable": {"thread_id": case.id, "checkpoint_ns": ""}}
    saved = manager.saver.get_tuple(config)
    checkpoint = copy.deepcopy(saved.checkpoint)
    checkpoint["channel_values"]["targets"] = targets
    manager.saver.put(config, checkpoint, saved.metadata, checkpoint["channel_versions"])
    case.detail["targets"] = copy.deepcopy(targets)
    case.save()
    return targets


def isolate(manager: Any, a: Any, b: Any) -> dict[str, Any]:
    """The pair before it starts: the two observations and the two checkpoints' targets."""
    ua, ub = (views.load(c.dir / "understanding.json").model_dump(mode="json") for c in (a, b))
    for side in (ua, ub):
        for text in side["texts"]:
            text.pop("readings", None)
    understanding = [p for p in _diff(ua, ub) if p != "/provenance/perception.ocr"]
    ta, tb = ({t["id"]: t for t in manager.saver.get_tuple({"configurable": {"thread_id": c.id, "checkpoint_ns": ""}}).checkpoint["channel_values"]["targets"]} for c in (a, b))
    targets = [p for p in _diff(ta, tb) if not (p.split("/")[1].startswith("text-") and p.split("/")[2] in ("detail", "values"))]
    rebuilt_b = {t["id"]: t for t in _built(views.load(b.dir / "understanding.json"))}
    return {"A": a.id, "B": b.id, "understanding": understanding, "targets": targets, "bTargetsAsBuilt": _diff(tb, rebuilt_b),
            "isolated": not understanding and not targets and not _diff(tb, rebuilt_b)}  # fmt: skip


def run(names: list[str], turns: int, first: int) -> int:
    from privframe.service.runner import RunManager

    settings = CoreSettings()
    bases = _json(BASES)
    manager = RunManager(settings, max_parallel=2)
    lock = threading.Lock()
    spent = {"A": 0.0, "B": 0.0}
    try:
        for turn in range(first, first + turns):
            for name in names:
                set_dir, index, _, _ = _item(name)
                gold = goldset.load(set_dir / name, goldset.load_rules(set_dir), None)
                root = manager.get(bases[name]["case"])
                pair = {}
                for side, label in LABELS.items():
                    overrides = {} if side == "A" else {"perception.ocr": READING}
                    pair[side] = manager.fork(root, ENTRY, profile_id=root.meta["profileId"], overrides=overrides, title=f"{name} 평가 실행 · {label}", kind="eval",
                                              notes={**_notes(set_dir, name, label), "autopilot": True, "pinnedBase": root.id})  # fmt: skip
                _prepare_plain(manager, pair["A"])
                check = isolate(manager, pair["A"], pair["B"])
                write_atomic(OUT / f"isolate-{name}-{turn}.json", _dump(check))
                if not check["isolated"]:
                    for case in pair.values():
                        manager.discard(case)
                    print(f"{name} {turn}: 두 조건의 관찰이 OCR 전달 형식 밖에서 다릅니다 → 멈춤 ({OUT / f'isolate-{name}-{turn}.json'})")
                    return 1
                for case in pair.values():
                    manager.begin(case)

                def finish(side: str) -> None:
                    case = pair[side]
                    try:
                        status = manager.wait(case, timeout=TIMEOUT)
                    except TimeoutError:
                        status = "TIMEOUT"
                        if case.running:
                            manager.pause(case)
                    cost = float(case.detail.get("costUsd", 0) or 0)
                    record: dict[str, Any] = {"label": LABELS[side], "item": f"{SET}/{name}", "variant": None, "turn": turn, "case": case.id, "status": status, "costUsd": round(cost, 4),
                                              "overrides": case.meta.get("overrides") or {}, "hidden": [], "profile": None, "goldVersion": str(index.get("version")), "at": now_iso(),
                                              "pinnedBase": root.id}  # fmt: skip
                    if status != "COMPLETED":
                        record["error"] = str(case.detail.get("error") or case.detail.get("pauseReason") or status)
                    _score_into(record, gold, case.dir, manager.state(case), settings)
                    with lock:
                        spent[side] += cost
                        out = settings.data_dir / "evalruns" / SET / "runs"
                        out.mkdir(parents=True, exist_ok=True)
                        with (out / f"{LABELS[side]}.jsonl").open("a", encoding="utf-8") as handle:
                            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                        print(f"  {name} {turn} {side} · {case.id}: {status} · ${cost:.4f} · 누적 A ${spent['A']:.2f} B ${spent['B']:.2f}", flush=True)

                workers = [threading.Thread(target=finish, args=(side,)) for side in pair]
                for worker in workers:
                    worker.start()
                for worker in workers:
                    worker.join()
    finally:
        manager.close()
    print(f"끝 · A ${spent['A']:.2f} · B ${spent['B']:.2f}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="4단계 · 관찰을 고정한 OCR 전달 형식 비교")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("derive-check")
    check.add_argument("a")
    check.add_argument("b")
    for name in ("base", "run"):
        sub = commands.add_parser(name)
        sub.add_argument("items", nargs="+")
        sub.add_argument("--yes", action="store_true", help="모델을 부른다 (유료)")
        if name == "run":
            sub.add_argument("--turns", type=int, default=3)
            sub.add_argument("--first", type=int, default=1)
    args = parser.parse_args(argv)
    if args.command == "derive-check":
        result = derive_check(args.a, args.b)
        OUT.mkdir(parents=True, exist_ok=True)
        write_atomic(OUT / "derive-check.json", _dump(result))
        print(_dump({k: v for k, v in result.items()}))
        return 0 if result["same"] else 1
    if not args.yes:
        print("모델을 부릅니다(유료). --yes 를 붙여 다시 부르세요.")
        return 2
    return base(args.items) if args.command == "base" else run(args.items, args.turns, args.first)


if __name__ == "__main__":
    sys.exit(main())
