"""Evaluation runs that start from one fixed observation per video (design 38 §2.2).

`fork-base` runs perception once per video with a profile and stops after it: the base runs. `fork-run` starts each
evaluation run from its video's base run, in front of the analysis section (RunManager.fork), with one analyst rule
set per arm. Everything before the analysis (the observation the analyst is given) is the same for every run of a
video; the analyst, its searches, its questions, the card responder's answers, the plan and the render run anew.

A run is recorded and scored as `privframe-eval run` records it (data/evalruns/<set>/runs/<label>.jsonl), with the
base case, the arm's rule set and the turn. The schedule is fixed before the first run (turn 1: items in order, the
arms of item i rotated by i; turn 2: the same list backwards) and a run already in the label files is not run again,
so a stopped measurement is continued by calling the command again. New runs stop starting when the money spent so
far plus one run's cap for each run that may be going at once reaches --max-usd.
"""
from __future__ import annotations

import argparse
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from privframe.core.infra import stages
from privframe.core.infra.settings import ROOT, CoreSettings
from privframe.core.infra.util import now_iso, write_json
from privframe.harness.evalset import _index, _score_into, _set_dir, _video
from privframe.service import goldset

ANALYSIS = tuple(stages.BY_ID["analysis"].entry)  # where every run starts: in front of the analysis section


def _items(names: list[str]) -> list[tuple[str, str, str | None]]:
    """(set, item, variant) of names written <set>/<item>[@<variant>]."""
    out = []
    for name in names:
        set_name, _, rest = name.partition("/")
        item_id, _, variant = rest.partition("@")
        set_dir = _set_dir(set_name)
        if not any(i["id"] == item_id for i in _index(set_dir)["items"]):
            raise SystemExit(f"{set_name}에 항목 {item_id}이(가) 없습니다.")
        if variant and variant not in {str(v.get("id")) for v in goldset.variants(set_dir / item_id)}:
            raise SystemExit(f"{set_name}/{item_id}에 변형 {variant}이(가) 없습니다.")
        out.append((set_name, item_id, variant or None))
    return out


def schedule(items: list[tuple[str, str, str | None]], arms: list[tuple[str, str]], turns: int) -> list[dict[str, Any]]:
    """The order of the runs, fixed before the first one: turn 1 goes through the items in order and runs the arms of
    the i-th item rotated by i; turn 2 is the same list backwards; further turns alternate."""
    first = []
    for i, (set_name, item_id, variant) in enumerate(items):
        rotated = arms[i % len(arms) :] + arms[: i % len(arms)]
        first += [{"set": set_name, "item": item_id, "variant": variant, "label": label, "rules": rules} for label, rules in rotated]
    jobs = []
    for turn in range(1, turns + 1):
        jobs += [{**job, "turn": turn} for job in (first if turn % 2 else list(reversed(first)))]
    return jobs


def _done(settings: CoreSettings, set_name: str, label: str) -> set[tuple[str, str | None, int]]:
    path = settings.data_dir / "evalruns" / set_name / "runs" / f"{label}.jsonl"
    if not path.exists():
        return set()
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return {(r["item"].split("/", 1)[1], r.get("variant"), int(r["turn"])) for r in rows}


def _spent_in(settings: CoreSettings, set_name: str, labels: list[str]) -> float:
    """What the runs already in the label files cost (the analyst run and the card responder)."""
    total = 0.0
    for label in labels:
        path = settings.data_dir / "evalruns" / set_name / "runs" / f"{label}.jsonl"
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    row = json.loads(line)
                    total += float(row.get("costUsd") or 0) + float(row.get("responderUsd") or 0)
    return total


def responder_usd(directory: Path) -> float:
    path = directory / "responder-io.jsonl"
    if not path.exists():
        return 0.0
    return sum(float(json.loads(line).get("costUsd") or 0) for line in path.read_text(encoding="utf-8").splitlines() if line.strip())


# ---------- base runs ----------


def bases(args: argparse.Namespace) -> int:
    """Perception once per video of the given items, stopped after it. Writes {item: case} to --out."""
    from privframe.service.runner import RunManager

    settings = CoreSettings()
    out = Path(args.out)
    known = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
    videos = {}
    for set_name, item_id, _ in _items(args.items):
        videos.setdefault(item_id, set_name)
    wanted = [(s, i) for i, s in videos.items() if i not in (known.get("bases") or {})]
    print(f"기준 실행: {', '.join(i for _, i in wanted) or '없음(이미 있음)'} · 프로필 {args.profile} · 영상 정보 추출까지만 (유료: VLM)")
    if not wanted:
        return 0
    if not args.yes:
        print("  실행하려면 --yes 를 붙여 다시 부르세요.")
        return 2
    manager = RunManager(settings, max_parallel=1)
    result = {"profile": args.profile, "at": now_iso(), "bases": dict(known.get("bases") or {})}
    try:
        for set_name, item_id in wanted:
            set_dir = _set_dir(set_name)
            item = next(i for i in _index(set_dir)["items"] if i["id"] == item_id)
            video = _video(settings, _index(set_dir)["id"], item)
            case = manager.create(video, video.name, profile_id=args.profile, title=f"{item_id} 기준 실행 (설계 38)", kind="eval", stop=stages.stop_at("perception"), notes={"m3Base": True, "evalItem": f"{set_name}/{item_id}", FULL: True})
            status = manager.wait(case, timeout=args.timeout)
            asked = case.waiting is not None or bool(case.detail.get("identity"))
            row = {"case": case.id, "status": status, "costUsd": round(float(case.detail.get("costUsd") or 0), 4), "configHash": case.meta["configHash"], "videoSha256": case.meta.get("sha256"), "askedBeforeAnalysis": asked}
            result["bases"][item_id] = row
            print(f"  {item_id}: {case.id} {status} · ${row['costUsd']:.4f}" + (" · 분석 전 질문 있음" if asked else ""), flush=True)
            write_json(out, result, indent=1)
    finally:
        manager.close()
    bad = [i for i, r in result["bases"].items() if r["status"] != "COMPLETED" or r["askedBeforeAnalysis"]]
    if bad:
        print(f"기준 실행이 끝나지 않았거나 분석 전에 물었습니다: {bad}. 본 실행을 시작하지 않습니다.")
        return 1
    return 0


FULL = "fullRecords"


# ---------- runs ----------


def run(args: argparse.Namespace) -> int:
    from privframe.service.runner import RunManager

    settings = CoreSettings()
    base_file = json.loads(Path(args.bases).read_text(encoding="utf-8"))
    base_of = {item: row["case"] for item, row in base_file["bases"].items()}
    profile = args.profile or base_file["profile"]
    arms = [tuple(pair.split("=", 1)) for pair in args.arm]
    items = _items(args.items)
    missing = sorted({i for _, i, _ in items} - set(base_of))
    if missing:
        raise SystemExit(f"기준 실행이 없는 항목: {missing}")
    params = {"case.cost_cap_usd": float(args.run_cap)} if args.run_cap else None
    labels = [label for label, _ in arms]
    set_names = sorted({s for s, _, _ in items})
    done = {(label, s): _done(settings, s, label) for label in labels for s in set_names}
    jobs = [j for j in schedule(items, arms, args.turns) if (j["item"], j["variant"], j["turn"]) not in done[(j["label"], j["set"])]]
    if args.limit:
        jobs = jobs[: args.limit]
    spent0 = float(args.spent_before or 0) + sum(_spent_in(settings, s, labels) for s in set_names)
    cap = float(args.run_cap or 1.0)
    print(f"분기 실행 {len(jobs)}회 남음 · 조건 {', '.join(f'{a}={r}' for a, r in arms)} · 회차 {args.turns} · 동시 {args.parallel} · 프로필 {profile}")
    print(f"  지금까지 ${spent0:.2f} · 상한 ${args.max_usd:.2f} · 실행당 상한 ${cap:.2f} (새 실행은 쓴 돈 + {args.parallel} × ${cap:.2f}가 상한에 닿으면 시작하지 않음)")
    if args.dry:
        for job in jobs:
            print(f"  {job['turn']} {job['item']}{'@' + job['variant'] if job['variant'] else ''} {job['label']}")
        return 0
    if not args.yes:
        print("  실행하려면 --yes 를 붙여 다시 부르세요.")
        return 2
    manager = RunManager(settings, max_parallel=args.parallel)
    lock = threading.Lock()
    tally: dict[str, Any] = {"spent": spent0, "capped": False, "failed": 0, "n": 0}
    log = Path(args.log) if args.log else None

    def note(text: str) -> None:
        print(text, flush=True)
        if log is not None:
            with lock, log.open("a", encoding="utf-8") as out:
                out.write(f"{now_iso()} {text}\n")

    def one(job: dict[str, Any]) -> None:
        with lock:
            if tally["spent"] + args.parallel * cap >= args.max_usd:
                if not tally["capped"]:
                    note(f"비용 상한에 닿아 새 실행을 시작하지 않습니다 (쓴 돈 ${tally['spent']:.2f} + {args.parallel} × ${cap:.2f} ≥ ${args.max_usd:.2f}).")
                tally["capped"] = True
                return
        set_dir = _set_dir(job["set"])
        index = _index(set_dir)
        gold = goldset.load(set_dir / job["item"], goldset.load_rules(set_dir), job["variant"])
        base = manager.get(base_of[job["item"]])
        name = job["item"] + (f"@{job['variant']}" if job["variant"] else "")
        notes = {"answerSheet": str((set_dir / job["item"]).relative_to(ROOT)), "variant": job["variant"], "hiddenFacts": [], "evalItem": f"{job['set']}/{job['item']}", "condition": job["label"], FULL: True, "m3": {"turn": job["turn"], "base": base.id, "rules": job["rules"]}}
        started = time.time()
        case = manager.fork(base, ANALYSIS, profile_id=profile, overrides={"analyst.rules": job["rules"]}, params=params, title=f"{name} 평가 실행 · {job['label']} · {job['turn']}회차", kind="eval", notes=notes, answer_itself=True)
        manager.begin(case)
        try:
            status = manager.wait(case, timeout=args.timeout)
        except TimeoutError:
            status = "TIMEOUT"
            if case.running:
                manager.pause(case)
        cost = float(case.detail.get("costUsd", 0) or 0)
        answered = responder_usd(case.dir)
        record: dict[str, Any] = {
            "label": job["label"], "item": f"{job['set']}/{job['item']}", "variant": job["variant"], "turn": job["turn"], "case": case.id, "status": status,
            "costUsd": round(cost, 4), "responderUsd": round(answered, 5), "overrides": {"analyst.rules": job["rules"]}, "params": params or {}, "hidden": [], "profile": profile,
            "goldVersion": str(index.get("version")), "base": base.id, "configHash": case.meta.get("configHash"), "seconds": round(time.time() - started, 1), "at": now_iso(),
        }  # fmt: skip
        if status != "COMPLETED":
            record["error"] = str(case.detail.get("error") or case.detail.get("pauseReason") or status)
        _score_into(record, gold, case.dir, manager.state(case), settings)
        with lock:
            tally["spent"] += cost + answered
            tally["n"] += 1
            if status != "COMPLETED":
                tally["failed"] += 1
            out = settings.data_dir / "evalruns" / job["set"] / "runs"
            out.mkdir(parents=True, exist_ok=True)
            with (out / f"{job['label']}.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        note(f"{tally['n']}/{len(jobs)} {job['label']} {name} {job['turn']}회차 · {case.id}: {status} · ${cost:.3f} (+응답기 ${answered:.4f}) · 누적 ${tally['spent']:.2f}" + (f" · {record['error']}" if status != "COMPLETED" else ""))

    try:
        with ThreadPoolExecutor(max_workers=args.parallel) as pool:
            list(pool.map(one, jobs))
    finally:
        manager.close()
    note(f"끝: 실행 {tally['n']} · 끝까지 못 간 것 {tally['failed']} · 누적 ${tally['spent']:.2f}" + (" · 비용 상한으로 멈춤" if tally["capped"] else ""))
    return 3 if tally["capped"] else (1 if tally["failed"] else 0)


def register(commands: Any) -> None:
    base = commands.add_parser("fork-base", help="설계 38: 영상마다 영상 정보 추출까지만 한 번 돌려 기준 실행을 만든다 (유료: VLM)")
    base.add_argument("items", nargs="+", help="<평가셋>/<항목>[@<변형>] (영상마다 하나)")
    base.add_argument("--profile", required=True)
    base.add_argument("--out", required=True, help="기준 실행 목록 JSON")
    base.add_argument("--timeout", type=float, default=3600)
    base.add_argument("--yes", action="store_true")
    base.set_defaults(run=bases)
    fork = commands.add_parser("fork-run", help="설계 38: 기준 실행에서 분석 단계 앞부터 분기해 조건마다 평가 실행을 돌린다 (유료)")
    fork.add_argument("items", nargs="+", help="<평가셋>/<항목>[@<변형>]")
    fork.add_argument("--bases", required=True, help="fork-base가 쓴 기준 실행 목록 JSON")
    fork.add_argument("--arm", action="append", required=True, metavar="라벨=규칙", help="조건 하나: 실행 기록 라벨과 analyst.rules 후보 (여러 번)")
    fork.add_argument("--profile", help="없으면 기준 실행의 프로필")
    fork.add_argument("--turns", type=int, default=2)
    fork.add_argument("--parallel", type=int, default=3)
    fork.add_argument("--run-cap", type=float, help="실행당 비용 상한 (case.cost_cap_usd). 없으면 프로필 값($1.00)")
    fork.add_argument("--max-usd", type=float, required=True, help="전체 상한. 쓴 돈 + 동시 실행 수 × 실행당 상한이 닿으면 새 실행을 시작하지 않는다")
    fork.add_argument("--spent-before", type=float, default=0.0, help="라벨 기록 밖에서 이미 쓴 돈 (기준 실행 · 판정 · 검증)")
    fork.add_argument("--limit", type=int, help="남은 일정 가운데 앞에서부터 이만큼만 (스모크 · 중간 점검)")
    fork.add_argument("--timeout", type=float, default=2400)
    fork.add_argument("--log", help="진행 기록 파일")
    fork.add_argument("--dry", action="store_true", help="일정만 보여 준다")
    fork.add_argument("--yes", action="store_true")
    fork.set_defaults(run=run)
