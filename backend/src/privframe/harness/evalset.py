"""The evaluation sets from the command line (design 23).

    uv run privframe-eval list                               # the sets under evalsets/ and what each item holds
    uv run privframe-eval check [privframe-v0]               # what is wrong with the answer files
    uv run privframe-eval import privframe-v0 [--videos DIR] # make it a video dataset the Lab can run (data/datasets/<set>/)
    uv run privframe-eval detect [privframe-v0/S01 ...]      # the detectors alone on the answer frames (local, free)
    uv run privframe-eval detect --kinds plate --set perception.plate_detector=yolo11x-plate-ft   # another candidate
    uv run privframe-eval ceiling [privframe-v0/S01 ...]     # local perception + the answers' own decisions (local, free)
    uv run privframe-eval queries privframe-v0 --yes         # write the fixed search queries of each item from its situation (one paid call per item)
    uv run privframe-eval retrieval [privframe-v0/S01 ...]   # recall@8 of the search part on those queries (local, free)
    uv run privframe-eval score <case id> privframe-v0/S01   # score a finished case against an item's answers
    uv run privframe-eval run privframe-v0/S01 --profile claude-api --yes   # an evaluation run (paid; frames go to the models)
    uv run privframe-eval run privframe-v0/S01 --hide third_party_consent --yes   # the same with one key fact answered "모름"
    uv run privframe-eval run privframe-rag-v1/R01@V1 --condition single --yes    # a variant: the same video, one statement of the user changed

The answers stay in the repository (evalsets/<set>/); `import` only writes the dataset's index and, when given a
folder, copies the videos into the data directory. `list`, `check`, `import`, `detect`, `ceiling`, `retrieval` and
`score` send nothing anywhere and call no model outside this machine. `run` and `queries` call a model and refuse to
start without --yes. The part checks (`detect`, `retrieval`) also keep their latest result under
data/evalruns/<set>/partchecks/, which the Lab shows.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import yaml

from privframe.core.infra.settings import ROOT, CoreSettings
from privframe.core.infra.util import now_iso, write_json
from privframe.core.video.io import VideoError, probe, sha256_file
from privframe.harness.prompts import QUERY_PROMPT  # §5.2
from privframe.service import goldset, scoring
from privframe.service.responder import ASSESSMENTS


def _sets() -> list[Path]:
    return sorted(p.parent for p in goldset.EVALSETS.glob("*/dataset.yaml"))


def _index(set_dir: Path) -> dict[str, Any]:
    return yaml.safe_load((set_dir / "dataset.yaml").read_text(encoding="utf-8"))


def _set_dir(name: str) -> Path:
    path = goldset.EVALSETS / name
    if not (path / "dataset.yaml").exists():
        raise SystemExit(f"평가셋이 없습니다: {name} (있는 것: {', '.join(p.name for p in _sets()) or '없음'})")
    return path


def _video(settings: CoreSettings, set_id: str, item: dict[str, Any]) -> Path:
    return settings.data_dir / "datasets" / set_id / "videos" / item["video"]["file"]


def list_sets(args: argparse.Namespace) -> int:
    for set_dir in _sets():
        index = _index(set_dir)
        print(f"{index['id']} · {index['name']} · v{index['version']} · {index['status']} · 항목 {len(index['items'])}건")
        rules = goldset.load_rules(set_dir)
        for item in index["items"]:
            gold = goldset.load(set_dir / item["id"], rules)
            info = goldset.describe(gold)
            decisions = " · ".join(f"{label} {count}" for label, count in info["decisions"].items())
            boxes = " · ".join(f"{scope} {count}" for scope, count in info["boxes"].items())
            print(f"  {item['id']} [{item.get('split')}] {item['title']}")
            print(f"      유형 {info['type']} {info['tags']} · RAG 필요 {info['ragNeed']} · 쟁점 {', '.join(info['issues'])}")
            print(f"      결정 {len(gold.decisions)}개 ({decisions}) · 박스 {len(gold.boxes)}개 ({boxes}) · 물어야 하는 사실 {', '.join(info['requiredFacts'])}")
            for variant in info["variants"]:
                print(f"      변형 {item['id']}@{variant['id']} [{variant['kind']}] {variant['title']}")
    return 0


def check(args: argparse.Namespace) -> int:
    settings = CoreSettings()
    errors = 0
    for set_dir in [_set_dir(args.set)] if args.set else _sets():
        index = _index(set_dir)
        rules = goldset.load_rules(set_dir)
        print(f"== {index['id']} (v{index['version']} · {index['status']})")
        for item in index["items"]:
            video = _video(settings, index["id"], item)
            facts = dict(item["video"])
            notes = []
            if not video.exists():
                notes.append(f"주의: 영상이 없습니다 ({video.relative_to(settings.data_dir.parent) if video.is_relative_to(settings.data_dir.parent) else video}). import --videos 로 넣습니다.")
            elif sha256_file(video) != item["video"]["sha256"]:
                notes.append("오류: 영상 파일이 목록에 적힌 것과 다릅니다 (sha256 불일치).")
            try:
                problems = [*notes, *goldset.check(goldset.load(set_dir / item["id"], rules), facts)]
            except goldset.GoldError as error:
                problems = [f"오류: {error}"]
            errors += sum(1 for p in problems if p.startswith("오류"))
            print(f"  {item['id']}: " + ("문제 없음" if not problems else f"오류 {sum(1 for p in problems if p.startswith('오류'))} · 주의 {sum(1 for p in problems if p.startswith('주의'))}"))
            for problem in problems:
                print(f"      {problem}")
    return 1 if errors else 0


def import_set(args: argparse.Namespace) -> int:
    """Write data/datasets/<set>/dataset.json so the Lab lists the set's videos and experiments can run them.
    Each item points at its answers in the repository (`gold`); the evaluator reads them from there."""
    settings = CoreSettings()
    set_dir = _set_dir(args.set)
    index = _index(set_dir)
    target = settings.data_dir / "datasets" / index["id"]
    (target / "videos").mkdir(parents=True, exist_ok=True)
    items = []
    for item in index["items"]:
        video = _video(settings, index["id"], item)
        if args.videos and not video.exists():
            source = Path(args.videos) / item["video"]["file"]
            if source.exists():
                shutil.copyfile(source, video)
        if not video.exists():
            print(f"  {item['id']}: 영상이 없어 건너뜁니다 ({video.name})")
            continue
        if sha256_file(video) != item["video"]["sha256"]:
            raise SystemExit(f"{item['id']}: 영상 파일이 목록에 적힌 것과 다릅니다 (sha256 불일치). 정답의 박스와 프레임이 이 영상에 맞지 않을 수 있습니다.")
        try:
            meta, _ = probe(video, video.name)
        except VideoError as error:
            raise SystemExit(f"{item['id']}: 영상을 읽을 수 없습니다 ({error})") from error
        items.append({
            "id": item["id"], "title": f"{item['id']} · {item['title']}", "filename": video.name, "video": str(video), "expected": None, "origin": None,
            "durationSec": round(meta.duration_s, 2), "width": meta.display_width, "height": meta.display_height, "frames": meta.frame_count, "sha256": meta.sha256,
            "gold": str((set_dir / item["id"]).relative_to(ROOT)), "split": item.get("split"),
        })  # fmt: skip
        print(f"  {item['id']}: {meta.display_width}×{meta.display_height} · {meta.frame_count:,}프레임 · {meta.duration_s:.1f}초")
    dataset = {
        "id": index["id"], "name": index["name"], "description": index["description"], "builtin": False, "managed": True, "createdAt": now_iso(),
        "goldSet": str(set_dir.relative_to(ROOT)), "goldVersion": str(index["version"]), "goldStatus": index["status"], "items": items,
    }  # fmt: skip
    write_json(target / "dataset.json", dataset, indent=1)
    print(f"{index['id']}: 항목 {len(items)}건을 {target / 'dataset.json'} 에 적었습니다.")
    return 0


def score(args: argparse.Namespace) -> int:
    from privframe.service.runner import RunManager

    settings = CoreSettings()
    set_name, _, item_id = args.item.partition("/")
    item_id, _, variant = item_id.partition("@")
    set_dir = _set_dir(set_name)
    gold = goldset.load(set_dir / item_id, goldset.load_rules(set_dir), variant or None)
    manager = RunManager(settings)
    try:
        case = manager.get(args.case)
        run = scoring.Run.from_case(case.dir, manager.state(case))
    finally:
        manager.close()
    report = scoring.score(gold, run, scoring.Corpus.from_store(settings.data_dir / "corpus"))
    if args.output:
        Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{gold.id} × {args.case} (정답 {gold.status} · 규칙 {report['rulesVersion']})")
    _print_lines(report)
    return 0


CONDITIONS = ROOT / "configs" / "eval" / "conditions.yaml"


def load_condition(name: str, path: Path | None = None) -> dict[str, Any]:
    """One named condition: the base profile, every part's choice and the parameter values it was measured with."""
    data = yaml.safe_load((path or CONDITIONS).read_text(encoding="utf-8")) or {}
    found = (data.get("conditions") or {}).get(name)
    if found is None:
        raise SystemExit(f"조건 '{name}'이(가) {CONDITIONS.relative_to(ROOT)}에 없습니다 (있는 것: {', '.join(data.get('conditions') or {})}).")
    return {"profile": str(found.get("profile") or data.get("profile") or "claude-api"), "selections": {str(k): str(v) for k, v in (found.get("selections") or {}).items()},
            "params": {str(k): float(v) for k, v in {**(data.get("params") or {}), **(found.get("params") or {})}.items()}}  # fmt: skip


def run(args: argparse.Namespace) -> int:
    """Run the pipeline on items as evaluation runs: the questions are answered from the item's situation card
    (service/responder.py), the plan is approved as it is, and the result is scored. This calls the profile's
    models and sends frames of the video to them, so it says what it will do and waits for --yes.

    `--set part=candidate` swaps parts of the profile (a comparison condition), `--repeat` runs each item several
    times, and `--label` names the condition: every run is appended to data/evalruns/<set>/runs/<label>.jsonl.
    Steps whose inputs did not change (perception of the same video) are taken from the step store."""
    from privframe.service.runner import RunManager

    settings = CoreSettings()
    overrides = dict(pair.split("=", 1) for pair in args.set or [])
    params: dict[str, float] | None = None
    if args.condition:  # a measured condition, part by part (configs/eval/conditions.yaml): the same run whatever the profiles say today
        named = load_condition(args.condition)
        args.profile = args.profile or named["profile"]
        overrides = {**named["selections"], **overrides}
        params = named["params"]
        args.label = args.label or args.condition
    hidden = [h for h in (args.hide or [])]
    picked = []
    for name in args.items:
        set_name, _, item_id = name.partition("/")
        item_id, _, variant = item_id.partition("@")  # <item>@<variant>: the same video with one statement of the user changed
        set_dir = _set_dir(set_name)
        index = _index(set_dir)
        item = next((i for i in index["items"] if i["id"] == item_id), None)
        if item is None:
            raise SystemExit(f"{set_name}에 항목 {item_id}이(가) 없습니다.")
        if variant and variant not in {str(v.get("id")) for v in goldset.variants(set_dir / item_id)}:
            raise SystemExit(f"{set_name}/{item_id}에 변형 {variant}이(가) 없습니다.")
        video = _video(settings, index["id"], item)
        if not video.exists():
            raise SystemExit(f"영상이 없습니다: {video}. privframe-eval import {set_name} --videos <폴더> 로 넣으세요.")
        picked.append((set_name, set_dir, index, item, video, variant))
    print(f"항목 {', '.join(i['id'] + (f'@{v}' if v else '') for _, _, _, i, _, v in picked)} · 항목마다 {args.repeat}회 · 프로필 {args.profile or '(서비스 기본)'} · 바꾼 부품 {overrides or '없음'} · 숨기는 사실 {', '.join(hidden) or '없음'}")
    print("  이 실행은 프로필의 모델을 부르고(유료), 영상의 프레임을 그 모델의 서비스로 보냅니다.")
    if not args.yes:
        print("  실행하려면 --yes 를 붙여 다시 부르세요.")
        return 2
    parallel = max(1, int(getattr(args, "parallel", 1) or 1))
    # one process, several runs at once: the runner's own slots (as the service runs two cases), one search index for
    # all. Never a second process: a run manager that starts marks every unfinished case of the folder as paused
    from privframe.core.infra.util import new_id
    from privframe.observability.policy import Recording, load as load_observer

    recording = None
    level = getattr(args, "record_level", None)
    destinations = getattr(args, "record_to", None)
    if level is not None or destinations is not None:
        configured = load_observer(settings)
        recording = Recording(
            level=level or configured.service.level,
            destinations=destinations if destinations is not None else configured.service.destinations,
        )
        for destination in recording.destinations:
            target = configured.targets.get(destination)
            if target is None or (recording.level == "detail" and not target.detail_project):
                raise SystemExit("해당 기록 수준을 지원하는 목적지를 설정하세요.")
    manager = RunManager(settings, max_parallel=parallel)
    policy = recording or manager.observer.policy()
    batch = new_id("evalbatch") if policy.level != "off" else None
    # in order, item by item (as measured until 2026-11-27); in parallel, every item's first run before any second one,
    # so two runs do not do the first perception of one video at the same time (the step store keeps one, both pay)
    first = int(getattr(args, "turn_from", 1) or 1)  # --turn-from: a label run in blocks keeps its turns apart (design 37 §3)
    turns = range(first, first + args.repeat)
    jobs = [(entry, turn) for entry in picked for turn in turns] if parallel == 1 else [(entry, turn) for turn in turns for entry in picked]
    lock = threading.Lock()
    tally: dict[str, Any] = {"spent": 0.0, "failed": 0, "report": None, "capped": False, "cases": []}

    def one(job: tuple[tuple[Any, ...], int]) -> None:
        (set_name, set_dir, index, item, video, variant), turn = job
        item_id = item["id"]
        name = item_id + (f"@{variant}" if variant else "")
        with lock:
            if args.max_usd is not None and tally["spent"] >= args.max_usd:
                if not tally["capped"]:
                    print(f"  비용 상한 ${args.max_usd:.2f}에 닿아 멈춥니다 (쓴 돈 ${tally['spent']:.2f}).")
                tally["capped"] = True
                return
        gold = goldset.load(set_dir / item_id, goldset.load_rules(set_dir), variant or None)
        item_key = f"{set_name}/{name}"
        notes = {
            "answerSheet": str((set_dir / item_id).relative_to(ROOT)),
            "variant": variant or None,
            "hiddenFacts": hidden,
            "evalItem": f"{set_name}/{item_id}",
            "condition": args.label,
        }
        if recording is not None:
            notes["observability"] = recording.model_dump()
        if batch:
            notes.update(experiment=batch, datasetItem=item_key, labRun=f"{batch}/{item_key}/{turn}", variantId=args.label or "base")
        title = f"{name} 평가 실행" + (f" · {args.label}" if args.label else "")
        if hidden:
            title += f" (숨김: {', '.join(hidden)})"
        case = manager.create(
            video, video.name, profile_id=args.profile, overrides=overrides or None,
            params=params, autopilot=True, title=title, kind="eval", notes=notes,
        )
        try:
            status = manager.wait(case, timeout=args.timeout)
        except TimeoutError:
            # recorded like any other run that did not finish, and the runs after it go on (it used to end the command
            # without a record); the case is told to stop at its next step so that it spends no more
            status = "TIMEOUT"
            if case.running:
                manager.pause(case)
        cost = float(case.detail.get("costUsd", 0) or 0)
        record: dict[str, Any] = {"label": args.label, "item": f"{set_name}/{item_id}", "variant": variant or None, "turn": turn, "case": case.id, "status": status, "costUsd": round(cost, 4), "overrides": overrides, "hidden": hidden, "profile": args.profile, "goldVersion": str(index.get("version")), "at": now_iso()}
        if status != "COMPLETED":
            record["error"] = str(case.detail.get("error") or case.detail.get("pauseReason") or status)
        # A run that stopped at the output check still judged, planned and rendered: the item was run as
        # given, so it is scored like any other run (a failed run left out hides the worst judgements).
        report = _score_into(record, gold, case.dir, manager.state(case), settings)
        manager.observer.scores(case.id, [{"evaluator":"gold", "metric":key, "value":v} for key,v in (record.get("lines") or {}).items() if isinstance(v,(float,int))], record["at"])
        with lock:
            tally["spent"] += cost
            tally["cases"].append((name, case.dir))
            print(f"  {name} {turn}/{first + args.repeat - 1} · 케이스 {case.id}: {status} · 비용 ${cost:.4f} · 누적 ${tally['spent']:.2f}", flush=True)
            if status != "COMPLETED":
                tally["failed"] += 1
                print(f"    끝까지 가지 못했습니다: {record['error']}")
            tally["report"] = report
            if args.label:
                out = settings.data_dir / "evalruns" / set_name / "runs"
                out.mkdir(parents=True, exist_ok=True)
                with (out / f"{args.label}.jsonl").open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    try:
        if parallel == 1:
            for job in jobs:
                one(job)
                if tally["capped"]:
                    return 3
        else:
            with ThreadPoolExecutor(max_workers=parallel) as pool:
                list(pool.map(one, jobs))
            if tally["capped"]:
                return 3
    finally:
        manager.close()
    spent, failed, report = tally["spent"], tally["failed"], tally["report"]
    print(f"실행 {len(picked) * args.repeat}회 · 끝까지 못 간 것 {failed} · 비용 ${spent:.2f}")
    from privframe.harness import toolaudit

    print(toolaudit.summary_text(*toolaudit.report(tally["cases"])))
    if report is not None and len(picked) * args.repeat == 1:
        _print_lines(report)
    return 1 if failed else 0


def _corpus_of(settings: CoreSettings, profile_id: str | None, overrides: dict[str, str]) -> str | None:
    """The index list a run searched (its rag.corpus part), to tell "not in the index" from "in it but not found"."""
    from privframe.core.infra.pipeline import load_catalog, load_profile, resolve, service_profiles

    try:
        catalog = load_catalog(settings.pipeline_dir)
        chosen = resolve(catalog, load_profile(settings.pipeline_dir, profile_id or service_profiles(settings.pipeline_dir)["default"]), overrides)
        return chosen.part("rag.corpus").candidate.id
    except Exception:  # noqa: BLE001 - an unreadable profile leaves the registry's view
        return None


def _score_into(record: dict[str, Any], gold: goldset.Gold, directory: Path, state: dict[str, Any], settings: CoreSettings) -> dict[str, Any] | None:
    """Score one run as far as it got, keep the report beside the case and put the metric values in its record.
    A run that never produced anything to score keeps its record without values and says why."""
    try:
        report = _scored(record, gold, directory, state, settings)
    except Exception as error:  # noqa: BLE001 - a broken run must not stop the runs after it
        record["scoreError"] = f"{type(error).__name__}: {error}"
        return None
    write_json(directory / "score.json", report, indent=1)
    record["lines"] = _lines_of(report)
    record.pop("scoreError", None)
    return report


def _scored(record: dict[str, Any], gold: goldset.Gold, directory: Path, state: dict[str, Any], settings: CoreSettings) -> dict[str, Any]:
    """The report of one recorded run under the scorer as it is now. Reads only."""
    corpus = scoring.Corpus.from_store(settings.data_dir / "corpus", _corpus_of(settings, record.get("profile"), record.get("overrides") or {}))
    return scoring.score(gold, scoring.Run.from_case(directory, state), corpus)


def _report_text(report: dict[str, Any]) -> str:
    """A report as it is kept beside its case (score.json)."""
    return json.dumps(report, ensure_ascii=False, indent=1)


def _lines_of(report: dict[str, Any]) -> dict[str, Any]:
    return {line["metric"]: line["value"] for line in scoring.lines(report)}


def _scored_under(directory: Path) -> str | None:
    """The rules version a run was last scored under (its score.json), None when it has none yet."""
    path = directory / "score.json"
    if not path.exists():
        return None
    try:
        version = json.loads(path.read_text(encoding="utf-8")).get("rulesVersion")
    except (OSError, ValueError):
        return None
    return None if version is None else str(version)


def rescore(args: argparse.Namespace) -> int:
    """Score the recorded runs of a set again with the scorer as it is now (free: reads the case folders).
    Used when the scoring changes, and for runs recorded before failed runs were scored.

    Records are measurements, so nothing is rewritten by default (design 28, 2026-11-28: a rescore without labels
    once moved 100 records kept under rules 2.1 to 2.2). The labels are named with --label, or every label with
    --all and --yes. A run last scored under other rules than the current ones keeps its score unless
    --upgrade-rules is given, whichever labels were named.

    --check writes nothing: it scores each run again and says whether the report and the record's metric values
    come out as they are kept, byte for byte. A change of shared code that is not meant to move a score is checked
    with it (design 35 §6); runs kept under other rules are left out, as they are when rescoring."""
    checking = getattr(args, "check", False)
    from privframe.service.runner import RunManager

    settings = CoreSettings()
    set_dir = _set_dir(args.set_name)
    folder = settings.data_dir / "evalruns" / set_dir.name / "runs"
    known = sorted(p.stem for p in folder.glob("*.jsonl"))
    if not args.label and not args.all:
        print("다시 채점할 조건을 --label 로 주세요(여러 번 줄 수 있다). 모든 조건은 --all --yes 로 다시 채점한다.")
        print(f"  있는 조건: {', '.join(known) or '없음'}")
        return 2
    if args.label and args.all:
        print("--label 과 --all 은 함께 쓰지 않는다.")
        return 2
    missing = [label for label in args.label or [] if label not in known]
    if missing:
        print(f"기록이 없는 조건: {', '.join(missing)} (있는 것: {', '.join(known) or '없음'})")
        return 2
    current = str(goldset.load_rules(set_dir).get("version"))
    files = [folder / f"{label}.jsonl" for label in args.label] if args.label else [folder / f"{label}.jsonl" for label in known]
    if args.all and not args.yes and not checking:
        print(f"모든 조건 {len(files)}개의 기록을 지금의 채점기(규칙 {current})로 다시 씁니다: {', '.join(known)}")
        print("  다른 규칙으로 채점된 기록은 --upgrade-rules 없이는 그대로 둔다. 실행하려면 --yes 를 붙여 다시 부르세요.")
        return 2
    manager = RunManager(settings, recover=False)  # reads only: a measurement may be running beside it
    if checking:
        try:
            return _recheck(files, manager, set_dir, current, settings)
        finally:
            manager.close()
    try:
        for path in files:
            records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
            scored, kept = 0, Counter()
            for record in records:
                if args.missing and record.get("lines"):
                    continue
                case = manager.get(record["case"])
                before = _scored_under(case.dir)
                if before is not None and before != current and not args.upgrade_rules:
                    kept[before] += 1
                    continue
                item_id = record["item"].partition("/")[2]
                gold = goldset.load(set_dir / item_id, goldset.load_rules(set_dir), record.get("variant") or None)
                scored += _score_into(record, gold, case.dir, manager.state(case), settings) is not None
            if scored:
                path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
            note = f" {sum(kept.values())}건은 채점 규칙 {' · '.join(sorted(kept))}로 남겨 뒀습니다(올리려면 --upgrade-rules)." if kept else ""
            print(f"{path.name}: 기록 {len(records)}건 중 {scored}건을 다시 채점했습니다.{note}")
    finally:
        manager.close()
    return 0


def _recheck(files: list[Path], manager: Any, set_dir: Path, current: str, settings: CoreSettings) -> int:
    """rescore --check: every run kept under the current rules scored again and compared with what is kept. Nothing
    is written. 1 when a report or a record's metric values would come out differently, 0 when all are the same."""
    same = moved = left = 0
    for path in files:
        records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        differing: list[str] = []
        counted = 0
        for record in records:
            case = manager.get(record["case"])
            kept = case.dir / "score.json"
            if _scored_under(case.dir) != current or not kept.exists():
                left += 1  # scored under other rules, or never scored: not a record of the current scorer
                continue
            counted += 1
            gold = goldset.load(set_dir / record["item"].partition("/")[2], goldset.load_rules(set_dir), record.get("variant") or None)
            try:
                report = _scored(record, gold, case.dir, manager.state(case), settings)
                saved = kept.read_text(encoding="utf-8")
                if "provenance" not in json.loads(saved):
                    report.pop("provenance", None)  # pre-provenance reports still compare on their original fields
                unchanged = _report_text(report) == saved and _lines_of(report) == record.get("lines")
            except Exception as error:  # noqa: BLE001 - a run that can no longer be scored is a difference
                unchanged = False
                differing.append(f"{record['case']} ({type(error).__name__}: {error})")
            else:
                if not unchanged:
                    differing.append(record["case"])
        same, moved = same + counted - len(differing), moved + len(differing)
        print(f"{path.name}: {counted}건 중 {counted - len(differing)}건이 그대로입니다." + (f" 달라지는 것: {', '.join(differing)}" if differing else ""))
    print(f"합계: 그대로 {same}건 · 달라짐 {moved}건 · 대조하지 않음 {left}건(채점 규칙이 다르거나 채점이 없는 기록). 아무것도 쓰지 않았습니다.")
    return 1 if moved else 0


def _percent(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:.0f}%"


def _print_targets(traced: dict[str, Any]) -> None:
    """Table A: one row per kind of target, the place each lost target was lost at, and the summary."""
    stops = {"가릴 대상": ("mask", scoring.MASK_STAGES, "가려짐", "평균 노출률"), "남길 대상": ("keep", scoring.KEEP_STAGES, "남음", "평균 과잉 가림률")}
    for title, (side, stages, fine, rate) in stops.items():
        for row in traced[side].values():
            if not row["targets"]:
                continue  # only rows that are set aside for having too few boxes
            lost = " · ".join(f"{name} {row['stages'][stage]}" for stage, name in stages.items() if row["stages"][stage])
            print(f"    {title} · {row['label']}: 대상 {row['targets']} (박스 {row['boxes']}) → {fine} {row['fine']}" + (f" · {lost}" if lost else "") + f" · {rate} {_percent(row['rate'])}")
    s = traced["summary"]
    print(f"    요약: 평균 노출률 {_percent(s['exposure'])} (노출 {s['exposed']} / {s['maskTargets']}) · 평균 과잉 가림률 {_percent(s['over'])} ({s['overdone']} / {s['keepTargets']}) · 균형 점수 {'—' if s['balance'] is None else format(s['balance'], '.2f')} · 발견율 {_percent(s['found'])}")
    if s["byOther"] or s["partial"]:
        print(f"    참고: 다른 대상의 모자이크에 덮여 가려진 박스 {s['byOther']} · 70~99%만 덮인 박스 {s['partial']}")
    thin = s.get("thin") or {}
    if thin.get("mask") or thin.get("keep"):
        print(f"    채점 보류 (박스 {thin['least']}개 미만, 위 값에 넣지 않음): 가릴 대상 {thin['mask']} (그중 노출 {thin['maskExposed']}, 평균 노출률 {_percent(thin['maskRate'])}) · 남길 대상 {thin['keep']} (그중 가려짐 {thin['keepOverdone']})")


def _print_floors(floors: dict[str, Any]) -> None:
    names = {"maskAll": "전부 가림", "keepAll": "전부 남김", "facesOnly": "얼굴만 전부 가림"}
    print("    비교의 바닥: " + " · ".join(f"{names[key]} (노출 {_percent(row['exposure'])}, 과잉 {_percent(row['over'])}, 균형 {'—' if row['balance'] is None else format(row['balance'], '.2f')})" for key, row in floors.items()))


def _print_lines(report: dict[str, Any]) -> None:
    print(f"  대상 추적표 (실행이 간 곳: {report['targets']['reached']})")
    _print_targets(report["targets"])
    _print_floors(report["floors"])
    module = None
    for line in sorted(scoring.lines(report), key=lambda line: [m.module for m in scoring.LINES].index(line["module"])):
        if line["module"] != module:
            module = line["module"]
            print(f"  [{module}]")
        value = f"{line['value'] * 100:.1f}%" if line["unit"] == "ratio" else f"{line['value']:g}"
        print(f"    {line['label']}: {value}" + (f"  ({line['detail']})" if line["detail"] else ""))


def _items(names: list[str]) -> list[tuple[Path, dict[str, Any], dict[str, Any]]]:
    """(set directory, the set's index, the item) for `set/item` names; every item of every set when none is given."""
    out = []
    for name in names or [f"{p.name}/{item['id']}" for p in _sets() for item in _index(p)["items"]]:
        set_name, _, item_id = name.partition("/")
        set_dir = _set_dir(set_name)
        index = _index(set_dir)
        for item in index["items"]:
            if not item_id or item["id"] == item_id:
                out.append((set_dir, index, item))
    return out


def _profile(settings: CoreSettings, profile_id: str | None, params: dict[str, float] | None = None, swaps: list[str] | None = None) -> Any:
    """The profile with parts swapped (`--set part=candidate`) and settings changed, as a part check wants it."""
    from privframe.core.infra.pipeline import load_catalog, load_profile, resolve

    overrides = dict(swap.split("=", 1) for swap in swaps or [])
    return resolve(load_catalog(settings.pipeline_dir), load_profile(settings.pipeline_dir, profile_id or "claude-api"), overrides=overrides or None, params=params or None)


def detect(args: argparse.Namespace) -> int:
    """The detectors alone on the answer frames: recall per kind, size and analysis resolution."""
    from privframe.service import partcheck

    settings = CoreSettings()
    profile = _profile(settings, args.profile, swaps=args.set)
    sides = tuple(None if s == partcheck.ORIGINAL else int(s) for s in args.sides.split(","))
    reports = []
    for set_dir, index, item in _items(args.items):
        video = _video(settings, index["id"], item)
        if not video.exists():
            print(f"{item['id']}: 영상이 없어 건너뜁니다")
            continue
        gold = goldset.load(set_dir / item["id"], goldset.load_rules(set_dir))
        report = partcheck.detection(gold, video, profile, sides, tuple(args.kinds.split(",")))
        reports.append(report)
        _print_detection(f"{item['id']} · 정답 프레임 {report['frames']}장", report)
    if len(reports) > 1:
        _print_detection(f"합계 {len(reports)}건", partcheck.merge(reports))
    if args.output and reports:
        Path(args.output).write_text(json.dumps({"items": reports, "all": partcheck.merge(reports)}, ensure_ascii=False, indent=1), encoding="utf-8")
    if reports:
        kinds = args.kinds.split(",")
        _keep_partcheck(settings, "detect", "-".join(kinds) + ("." + ".".join(s.split("=", 1)[1] for s in args.set) if args.set else ""),
                        {"check": "detect", "kinds": kinds, "profile": args.profile or "claude-api", "swaps": args.set or [], "parts": _parts(profile, kinds), "items": [r["item"] for r in reports], "all": partcheck.merge(reports)})
    return 0


PART_SLOTS = {"face": "perception.face_detector", "person": "perception.object_detector", "plate": "perception.plate_detector", "text": "perception.ocr"}


def _parts(profile: Any, kinds: list[str]) -> dict[str, str]:
    """The candidate each checked part was, by label."""
    out = {}
    for kind in kinds:
        slot = PART_SLOTS.get(kind)
        if slot:
            part = profile.part(slot).candidate
            out[kind] = str(getattr(part, "label", None) or part.id)
    return out


def _keep_partcheck(settings: CoreSettings, check: str, name: str, body: dict[str, Any]) -> None:
    """The latest result of a part check, where the Lab reads it (GET /api/lab/partchecks)."""
    folder = settings.data_dir / "evalruns" / "privframe-v0" / "partchecks"
    folder.mkdir(parents=True, exist_ok=True)
    write_json(folder / f"{check}.{name}.json", {**body, "at": now_iso()}, indent=1)


QUERY_MODEL = "claude-opus-5-5"


def queries(args: argparse.Namespace) -> int:
    """Write each item's fixed search queries, from its situation card only (never from the answers), with one
    model call per item. The file is kept and edited by hand afterwards if need be; this does not overwrite it."""
    import anthropic

    from privframe.core.infra.llm import anthropic_key

    settings = CoreSettings()
    picked = _items(args.items)
    print(f"항목 {len(picked)}건 · 모델 {QUERY_MODEL} · 항목마다 1회 호출 (상황 카드의 글만 보냄, 영상 · 정답은 보내지 않음)")
    if not args.yes:
        print("만들려면 --yes 를 붙여 다시 부르세요.")
        return 2
    client = anthropic.Anthropic(api_key=anthropic_key(settings), timeout=120.0, max_retries=3)
    keys = ("initial_request", "situation", "persons", "objects")
    for set_dir, _, item in picked:
        path = set_dir / item["id"] / "retrieval_queries.yaml"
        if path.exists() and not args.force:
            print(f"{item['id']}: 이미 있어 건너뜁니다 ({path.name}, 다시 만들려면 --force)")
            continue
        card = yaml.safe_load((set_dir / item["id"] / "card.yaml").read_text(encoding="utf-8"))
        shown = {k: card[k] for k in keys if k in card}
        if isinstance(shown.get("situation"), dict):  # the answer writer's own assessments are not what a user would say (service/responder.py)
            shown["situation"] = {k: v for k, v in shown["situation"].items() if k not in ASSESSMENTS}
        situation = yaml.safe_dump(shown, allow_unicode=True, sort_keys=False)
        response = client.messages.create(model=QUERY_MODEL, max_tokens=4000, messages=[{"role": "user", "content": f"{QUERY_PROMPT}\n\n[상황]\n{situation}"}],
                                          output_config={"effort": "low", "format": {"type": "json_schema", "schema": {"type": "object", "additionalProperties": False, "required": ["queries"], "properties": {"queries": {"type": "array", "items": {"type": "string"}}}}}})  # fmt: skip
        made = json.loads(next(b.text for b in response.content if b.type == "text"))["queries"]
        usd = response.usage.input_tokens * 4 / 1e6 + response.usage.output_tokens * 20 / 1e6
        header = (f"# 검색 재현율@8에 쓰는 고정 질의 ({item['id']}). 상황 카드(card.yaml)의 initial_request · situation · persons · objects만 보고\n"
                  f"# {QUERY_MODEL}가 {now_iso()[:10]}에 한 번 만들었다(정답 파일은 보지 않음). 고쳐 써도 된다. 다시 만들려면 privframe-eval queries --force\n")  # fmt: skip
        path.write_text(header + yaml.safe_dump({"model": QUERY_MODEL, "queries": made}, allow_unicode=True, sort_keys=False), encoding="utf-8")
        print(f"{item['id']}: 질의 {len(made)}개 · ${usd:.3f}")
        for q in made:
            print(f"    - {q}")
    return 0


def retrieval(args: argparse.Namespace) -> int:
    """Recall@k of the search part (rag.*) on each item's fixed queries: a required authority counts as found when
    it is in the top k of at least one query. Local; the index is the one the profile's search parts build."""
    from privframe.harness.corpus import open_index
    from privframe.service import partcheck

    settings = CoreSettings()
    overrides = dict(s.split("=", 1) for s in args.set or [])
    index = open_index(settings, args.profile, overrides or None)
    profile = _profile(settings, args.profile, swaps=args.set)
    k = int(args.k)
    corpus = scoring.Corpus.from_store(settings.data_dir / "corpus", index.spec.corpus)

    def search(query: str, top: int) -> list[dict[str, Any]]:
        # what the search tool gives for this one query (retrieval.search_many: two chunks a document, places for statutes)
        return [{"id": e.evidence_id or f"{e.doc_id}#{e.unit_id}", "unit_id": e.unit_id, "label": f"{e.citation} {e.label}", "text": e.text} for e in index.search_many([query], k=top)]

    reports = []
    for set_dir, _, item in _items(args.items):
        path = set_dir / item["id"] / "retrieval_queries.yaml"
        if not path.exists():
            print(f"{item['id']}: 고정 질의가 없습니다 (privframe-eval queries 로 만드세요)")
            continue
        fixed = [str(q) for q in (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("queries") or []]
        report = partcheck.retrieval(goldset.load(set_dir / item["id"], goldset.load_rules(set_dir)), fixed, search, k, corpus)
        reports.append(report)
        print(f"{item['id']} · 질의 {report['queries']}개 · 필수 근거 {report['needed']}개 중 위쪽 {k}건에 든 것 {report['found']} ({_percent(report['recall'])})")
        for row in report["rows"]:
            print(f"    {'O' if row['found'] else 'X'} {' 또는 '.join(row['needed'])}" + (f" · {row['rank']}위 · \"{row['query']}\"" if row["found"] else " · 색인에 없음" if row["inIndex"] is False else ""))
    if reports:
        needed, found = sum(r["needed"] for r in reports), sum(r["found"] for r in reports)
        print(f"합계 · 필수 근거 {needed}개 중 {found} ({_percent(found / needed if needed else None)})")
        parts = {slot: str(getattr(profile.part(slot).candidate, "label", None) or profile.part(slot).candidate.id) for slot in ("rag.embedding", "rag.retrieval", "rag.reranker")}
        _keep_partcheck(settings, "retrieval", "rag" + ("." + ".".join(s.split("=", 1)[1] for s in args.set) if args.set else ""),
                        {"check": "retrieval", "k": k, "profile": args.profile or "claude-api", "swaps": args.set or [], "parts": parts, "needed": needed, "found": found, "recall": round(found / needed, 4) if needed else None, "notInIndex": sum(r["notInIndex"] for r in reports), "items": reports})
    return 0


def _print_detection(title: str, report: dict[str, Any]) -> None:
    names = {"original": "원본 해상도"}
    print(f"{title} · 검출 재현율 (" + " / ".join(names.get(s, f"짧은 변 {s}px") for s in report["sides"]) + ")")
    for row in report["rows"]:
        found = " / ".join(f"{row['found'][s]} ({_percent(row['found'][s] / row['boxes'])})" for s in report["sides"])
        print(f"    {row['label']} · {row['bucket']}: 정답 박스 {row['boxes']} → {found}")
    if report.get("unexplainedFaces") is not None:
        print(f"    정답 얼굴 박스가 없는 얼굴 검출(원본 해상도, 점수 0.6 이상, 프레임 단위): {report['unexplainedFaces']}")


def ceiling(args: argparse.Namespace) -> int:
    """Local perception, then the answers' own decisions on what it found: table A at its best."""
    from privframe.service import partcheck

    settings = CoreSettings()
    params = {key: value for key, value in (("perception.proxy_short_side", args.short_side), ("perception.analysis_fps", args.fps)) if value}
    profile = _profile(settings, args.profile, params, args.set)
    reports = []
    for set_dir, index, item in _items(args.items):
        video = _video(settings, index["id"], item)
        if not video.exists():
            print(f"{item['id']}: 영상이 없어 건너뜁니다")
            continue
        gold = goldset.load(set_dir / item["id"], goldset.load_rules(set_dir))
        workdir = settings.data_dir / "evalruns" / index["id"] / item["id"] / f"local-{int(profile.params.get('perception.proxy_short_side', 640))}"
        report = partcheck.ceiling(gold, video, workdir, profile)
        reports.append(report)
        (workdir / f"ceiling.{profile.config_hash}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        tracks = " · ".join(f"{kind} {n}" for kind, n in sorted(report["tracks"].items()))
        swapped = f" · {' · '.join(args.set)}" if args.set else ""
        print(f"{item['id']} · 영상 정보 추출의 상한 (분석 해상도 {report['analysis']['shortSide']:g}px · {report['analysis']['fps']:g}fps{swapped} · 트랙 {tracks} · 시스템 대상 {report['systemTargets']})")
        _print_targets(report["targets"])
        for klass, split in report["targets"].get("notFound", {}).items():
            print(f"    못 찾은 박스 · {scoring.CLASS_LABEL[klass]}: 그 프레임에서 검출기도 못 찾음 {split['detector']} · 검출은 됐는데 대상으로 남지 않음 {split['afterDetection']}")
        _print_floors(report["floors"])
    if args.output and reports:
        Path(args.output).write_text(json.dumps(reports, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="privframe-eval", description="평가셋(영상 + 상황 카드 + 정답)을 다룬다.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="평가셋과 항목을 보여 준다").set_defaults(run=list_sets)
    detector = commands.add_parser("detect", help="검출기만 정답 프레임에 돌린다 (로컬, 무료): 종류 · 크기 · 분석 해상도별 재현율")
    detector.add_argument("items", nargs="*", help="<평가셋>/<항목>. 없으면 전부")
    detector.add_argument("--profile", help="검출기를 고를 프로필 (기본 claude-api)")
    detector.add_argument("--sides", default="original,960,640", help="분석 해상도: original 또는 짧은 변의 픽셀 수, 쉼표로")
    detector.add_argument("--kinds", default="face,person,plate,text", help="face · person · plate · text 가운데, 쉼표로")
    detector.add_argument("--set", action="append", metavar="부품=후보", help="프로필의 부품을 다른 후보로 바꿔 본다 (예: perception.plate_detector=yolo11x-plate-ft). 여러 번 쓸 수 있다")
    detector.add_argument("--output", help="결과를 JSON으로 저장할 파일")
    detector.set_defaults(run=detect)
    top = commands.add_parser("ceiling", help="영상 정보 추출의 로컬 단계에 정답의 결정을 입혀 본다 (로컬, 무료): 판단이 완벽할 때의 노출 · 과잉 가림")
    top.add_argument("items", nargs="*", help="<평가셋>/<항목>. 없으면 전부")
    top.add_argument("--profile", help="부품을 고를 프로필 (기본 claude-api)")
    top.add_argument("--short-side", type=float, help="분석 해상도 (프로필의 값을 바꿔 본다)")
    top.add_argument("--fps", type=float, help="분석 간격 (프로필의 값을 바꿔 본다)")
    top.add_argument("--set", action="append", metavar="부품=후보", help="프로필의 부품을 다른 후보로 바꿔 본다. 여러 번 쓸 수 있다")
    top.add_argument("--output", help="결과를 JSON으로 저장할 파일")
    top.set_defaults(run=ceiling)
    writer = commands.add_parser("queries", help="항목마다 검색 재현율용 고정 질의를 상황 카드만 보고 만든다 (모델 호출, 유료)")
    writer.add_argument("items", nargs="*", help="<평가셋>/<항목>. 없으면 전부")
    writer.add_argument("--yes", action="store_true", help="모델을 부른다")
    writer.add_argument("--force", action="store_true", help="이미 있는 파일도 다시 만든다")
    writer.set_defaults(run=queries)
    finder = commands.add_parser("retrieval", help="검색 부품의 재현율@k를 고정 질의로 잰다 (로컬, 무료)")
    finder.add_argument("items", nargs="*", help="<평가셋>/<항목>. 없으면 전부")
    finder.add_argument("--profile", help="검색 부품을 고를 프로필 (기본 claude-api)")
    finder.add_argument("--k", default=8, help="위쪽 몇 건까지 볼지 (분석가가 받는 수와 같게 8)")
    finder.add_argument("--set", action="append", metavar="부품=후보", help="검색 부품을 다른 후보로 바꿔 본다")
    finder.set_defaults(run=retrieval)
    checker = commands.add_parser("check", help="정답 파일의 형식과 파일 사이의 어긋남을 검사한다")
    checker.add_argument("set", nargs="?")
    checker.set_defaults(run=check)
    importer = commands.add_parser("import", help="평가셋을 실험실의 영상 데이터셋으로 만든다")
    importer.add_argument("set")
    importer.add_argument("--videos", help="영상 파일(<항목>.mp4)이 있는 폴더. 주면 데이터 폴더로 복사한다")
    importer.set_defaults(run=import_set)
    scorer = commands.add_parser("score", help="끝난 케이스를 한 항목의 정답으로 채점한다")
    scorer.add_argument("case")
    scorer.add_argument("item", help="<평가셋>/<항목> 또는 <평가셋>/<항목>@<변형> (예: privframe-v0/S01)")
    scorer.add_argument("--output", help="전체 채점 내역을 적을 JSON 파일")
    scorer.set_defaults(run=score)
    again = commands.add_parser("rescore", help="기록된 평가 실행을 지금의 채점기로 다시 채점한다 (무료)")
    again.add_argument("set_name", help="평가셋 (예: privframe-rag-v1)")
    again.add_argument("--label", action="append", help="다시 채점할 조건의 이름 (여러 번 줄 수 있다). 이것이나 --all 이 있어야 한다")
    again.add_argument("--all", action="store_true", help="모든 조건을 다시 채점한다 (--yes 가 함께 있어야 한다)")
    again.add_argument("--yes", action="store_true", help="--all 의 확인")
    again.add_argument("--upgrade-rules", action="store_true", help="지금과 다른 채점 규칙으로 채점된 기록도 지금의 규칙으로 다시 쓴다 (없으면 그대로 둔다)")
    again.add_argument("--missing", action="store_true", help="채점 값이 없는 기록만")
    again.add_argument("--check", action="store_true", help="아무것도 쓰지 않고, 다시 채점한 결과가 보관된 것과 글자 단위로 같은지만 대조한다 (--all 에 --yes 가 필요 없다)")
    again.set_defaults(run=rescore)
    runner = commands.add_parser("run", help="한 항목을 평가 실행으로 돌린다 (카드의 사실로 답하고, 끝나면 채점한다)")
    runner.add_argument("items", nargs="+", help="<평가셋>/<항목> 또는 <평가셋>/<항목>@<변형> (여러 개)")
    runner.add_argument("--profile", help="프로필 ID (없으면 서비스 기본)")
    runner.add_argument("--set", action="append", metavar="부품=후보", help="프로필의 부품을 다른 후보로 바꿔 돌린다 (예: rag.seed=disabled). 여러 번 쓸 수 있다")
    runner.add_argument("--condition", help="측정한 조건의 이름 (configs/eval/conditions.yaml). 그 조건의 부품과 값으로 돌린다")
    runner.add_argument("--repeat", type=int, default=1, help="항목마다 돌리는 횟수")
    runner.add_argument("--turn-from", type=int, default=1, help="첫 회차의 번호. 한 조건을 묶음으로 나눠 돌릴 때 회차가 겹치지 않게 한다 (설계 37)")
    runner.add_argument("--label", help="이 조건의 이름. 실행마다 data/evalruns/<평가셋>/runs/<이름>.jsonl 에 한 줄씩 남긴다")
    runner.add_argument("--max-usd", type=float, help="쓴 돈이 이 값을 넘으면 다음 실행을 시작하지 않는다")
    runner.add_argument("--hide", action="append", help="'모름'으로 답할 필수 사실의 이름 (여러 번 줄 수 있다)")
    runner.add_argument("--timeout", type=float, default=3600)
    runner.add_argument("--parallel", type=int, default=1, help="한 프로세스 안에서 동시에 돌리는 실행 수 (기본 1: 차례대로). 모든 항목의 첫 실행을 먼저 시작한다. 같은 폴더에 다른 평가 실행 프로세스를 함께 띄우지 않는다")
    runner.add_argument("--yes", action="store_true", help="모델 호출과 프레임 전송을 확인하고 실행한다")
    runner.add_argument("--record-level", choices=["off","basic","detail"],help="외부 관측 기록 수준")
    runner.add_argument("--record-to", action="append",choices=["langsmith","langfuse","phoenix"],help="외부 관측 목적지 (여러 번 사용 가능)")
    runner.set_defaults(run=run)
    from privframe.harness import candidatecheck, forkrun

    candidatecheck.register(commands)
    forkrun.register(commands)
    args = parser.parse_args(argv)
    return int(args.run(args))


if __name__ == "__main__":
    sys.exit(main())
