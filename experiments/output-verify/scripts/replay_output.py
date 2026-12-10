"""설계 41 · 2단계 — 저장된 케이스를 v9 검증기로 다시 렌더 · 검증한다 (무료, 모델 호출 없음).

각 기준 케이스를 렌더 직전의 첫 체크포인트(수리 전)에서 분기해 `service-yolo-plate-fusion-v9`로 렌더 → 출력 검증 → 보고서를
다시 돌린다(RunManager.fork, kind exp, experiment verify-41). 렌더 앞 단계는 다시 돌지 않는다. 보고서 단계는 모델을 부르지 않는다.
기준 케이스는 건드리지 않는다.

    uv run --no-sync --group models python experiments/output-verify/scripts/replay_output.py sample     # 표본 고정
    uv run --no-sync --group models python experiments/output-verify/scripts/replay_output.py run        # 재생 (이어서 돌릴 수 있음)
    uv run --no-sync --group models python experiments/output-verify/scripts/replay_output.py omission   # 의도적 가림 누락 시험
    uv run --no-sync --group models python experiments/output-verify/scripts/replay_output.py report     # 결과 문서

`--tag c2`처럼 주면 results-c2.jsonl · omission-c2.json · summary-c2.md에 따로 쓴다(같은 표본을 코드가 바뀐 뒤 다시 돌릴 때).

표본 (계획 §3, 미리 고정): R01~R04 최신 각 5건 · B 실패 3건 · R02 D 실패 케이스 전부. 겹치면 한 번만 돈다.
"""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
CASES = ROOT / "data" / "cases"
OUT = ROOT / "experiments" / "output-verify" / "41-records"
SAMPLE = OUT / "setup" / "sample.json"
RESULTS = OUT / "replay" / "results.jsonl"
OMISSION = OUT / "replay" / "omission.json"
SUMMARY = OUT / "replay" / "summary.md"
V9 = "service-yolo-plate-fusion-v9"
EXPERIMENT = "verify-41"
VIDEOS = {"R01.mp4": "R01", "R02.mp4": "R02", "R03.mp4": "R03", "R04.mp4": "R04"}
OUTPUT_NODES = ("render_original", "verify_output")
QUALITY = "처리 영역 밖 PSNR-Y / SSIM"
APPLIED = "모자이크 적용 (전체 프레임)"
SCAN = "모자이크한 대상의 노출 (전체 프레임 · 화면 전체)"
SCAN_OLD = "처리 영역 재식별 (얼굴 대조 · 글자 재인식)"  # D의 옛 행 이름 (11월 케이스)
STRUCTURE = ("프레임 수", "PTS 목록", "오디오 framemd5", "메타·챕터·회전·색 정보", "픽셀 포맷 · 프로파일")


def group_of(check: str) -> str:
    if check.startswith(STRUCTURE):
        return "A"
    return {QUALITY: "B", APPLIED: "C", SCAN: "D", SCAN_OLD: "D"}.get(check, "참고" if check.startswith("VMAF") else "기타")


# ---------------------------------------------------------------- 기록 읽기


def read_case(directory: Path) -> dict:
    return json.loads((directory / "case.json").read_text(encoding="utf-8"))


def events(directory: Path) -> list[dict]:
    path = directory / "events.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def output_stage(evs: list[dict]) -> dict:
    """출력 단계(렌더 + 출력 검증) 노드의 실행 횟수와 걸린 시간(초). 노드 시작 · 끝을 task로 짝짓는다."""
    started, seconds, count = {}, Counter(), Counter()
    for e in evs:
        if e.get("node") not in OUTPUT_NODES:
            continue
        if e["kind"] == "node.start":
            started[e.get("task")] = (e["node"], e["t"])
            count[e["node"]] += 1
        elif e["kind"] == "node.end" and e.get("task") in started:
            node, t0 = started.pop(e["task"])
            seconds[node] += (e["t"] - t0) / 1000
    return {"renders": count["render_original"], "verifies": count["verify_output"], "renderSec": round(seconds["render_original"], 1),
            "verifySec": round(seconds["verify_output"], 1), "outputSec": round(sum(seconds.values()), 1), "complete": not started}  # fmt: skip


def last_verification(db: Any, thread: str) -> list[dict] | None:
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

    serde = JsonPlusSerializer()
    row = db.execute("select type, checkpoint from checkpoints where thread_id=? order by checkpoint_id desc limit 1", (thread,)).fetchone()
    if row is None:
        return None
    try:
        values = serde.loads_typed(row)["channel_values"]
    except Exception:  # noqa: BLE001 - 옛 형식
        return None
    return values.get("verification"), values.get("repair_rounds", 0)


def r0n_cases() -> list[dict]:
    found = []
    for path in sorted(CASES.glob("*/case.json")):
        case = json.loads(path.read_text(encoding="utf-8"))
        video = VIDEOS.get((case.get("detail", {}).get("video") or {}).get("filename"))
        if video and case.get("meta", {}).get("experiment") != EXPERIMENT:
            found.append({"id": path.parent.name, "video": video, "dir": path.parent, "case": case})
    return found


# ---------------------------------------------------------------- 표본


def sample(_: argparse.Namespace) -> None:
    tally = list(csv.DictReader((OUT / "0a" / "tally.csv").open(encoding="utf-8")))
    failed = {group: sorted({r["case"] for r in tally if r["group"] == group and r["verdict"] == "fail"}) for group in ("B", "D")}
    chosen: dict[str, dict] = {}
    rendered = []
    every = r0n_cases()
    video_of = {c["id"]: c["video"] for c in every}
    for c in every:
        stage = output_stage(events(c["dir"]))
        status = c["case"]["detail"].get("status")
        if stage["renders"] and stage["complete"] and status in ("COMPLETED", "FAILED"):
            rendered.append((c["case"]["detail"].get("createdAt") or "", c))
    by_video = defaultdict(list)
    for created, c in sorted(rendered, key=lambda x: x[0], reverse=True):
        by_video[c["video"]].append(c)
    for video in sorted(by_video):
        for c in by_video[video][:5]:
            chosen.setdefault(c["id"], {"base": c["id"], "video": video, "groups": []})["groups"].append("최신 5")
    for group, label in (("B", "B 실패"), ("D", "D 실패")):
        for cid in failed[group]:
            chosen.setdefault(cid, {"base": cid, "video": video_of.get(cid) or "?", "groups": []})["groups"].append(label)
    SAMPLE.parent.mkdir(parents=True, exist_ok=True)
    rows = sorted(chosen.values(), key=lambda r: (r["video"], r["base"]))
    SAMPLE.write_text(json.dumps({"fixedAt": time.strftime("%Y-%m-%d %H:%M"), "profile": V9, "rule": "R01~R04 최신 각 5건(렌더까지 끝난 케이스, createdAt 기준) · 0a 재집계의 B 실패 · D 실패(마지막 검증) 전부",
                                  "cases": rows}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")  # fmt: skip
    print(f"표본 {len(rows)}건:", Counter(r["video"] for r in rows), Counter(g for r in rows for g in r["groups"]))


# ---------------------------------------------------------------- 재생


def run(args: argparse.Namespace) -> None:
    import sqlite3

    from privframe.core.infra.settings import CoreSettings
    from privframe.service.runner import RunError, RunManager

    picked = json.loads(SAMPLE.read_text(encoding="utf-8"))["cases"]
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    done = {json.loads(line)["base"] for line in RESULTS.read_text(encoding="utf-8").splitlines() if line.strip()} if RESULTS.exists() else set()
    manager = RunManager(CoreSettings(), max_parallel=1, recover=False)
    db = sqlite3.connect(f"file:{CASES / 'checkpoints.sqlite'}?mode=ro", uri=True)
    try:
        for row in picked:
            if row["base"] in done or (args.only and row["base"] not in args.only):
                continue
            base_dir = CASES / row["base"]
            base_case = read_case(base_dir)
            stored = last_verification(db, row["base"]) or (None, 0)
            record = {**row, "baseStatus": base_case["detail"].get("status"), "baseError": base_case["detail"].get("error"), "baseProfile": base_case["meta"].get("profileId"),
                      "baseStage": output_stage(events(base_dir)), "baseRepairRounds": stored[1] or 0,
                      "baseVerdicts": {r["check"]: r["verdict"] for r in (stored[0] or [])}}  # fmt: skip
            try:
                base = manager.get(row["base"])
                case = manager.fork(base, "render_original", profile_id=V9, title=f"설계 41 재생 · {row['video']} · {row['base']}", kind="exp", experiment=EXPERIMENT)
            except (RunError, KeyError) as error:
                record.update(skipped=f"분기할 수 없음: {getattr(error, 'detail', None) or error}")
                print(row["base"], "건너뜀:", record["skipped"], flush=True)
                append(record)
                continue
            started = time.perf_counter()
            manager.begin(case)
            status = manager.wait(case, timeout=args.timeout)
            evs = events(case.dir)
            state = manager.state(case)
            verification = state.get("verification") or []
            retries = [e["summary"] for e in evs if e.get("kind") == "state" and e.get("channel") == "verification_retry"]
            outputs = sorted(p.name for p in (case.dir / "output").glob("*")) if (case.dir / "output").exists() else []
            record.update(
                replay=case.id, status=status, error=case.detail.get("error"), warnings=case.detail.get("warnings") or [], wallSec=round(time.perf_counter() - started, 1),
                stage=output_stage(evs), repairRounds=state.get("repair_rounds", 0), repairs=bool(state.get("repairs")), retries=retries, outputs=outputs,
                verification=[{"check": r["check"], "verdict": r["verdict"], "output": r["output"], "note": r.get("note")} for r in verification],
                regionFrames=len(json.loads((case.dir / "regions.json").read_text(encoding="utf-8"))) if (case.dir / "regions.json").exists() else None,
            )  # fmt: skip
            print(row["base"], "→", case.id, status, record["stage"], "재렌더" if retries else "", record["warnings"] or "", flush=True)
            append(record)
    finally:
        manager.close()


def append(record: dict) -> None:
    with RESULTS.open("a", encoding="utf-8") as out:
        out.write(json.dumps(record, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- 의도적 가림 누락


def omission(args: argparse.Namespace) -> None:
    """재생한 v9 케이스(R01 · R02 각 1건)의 영역에서 결정 하나를 10프레임 빼고 렌더해 C가 잡는지 본다.

    좌표 누락: 렌더 · 검증 모두 뺀 영역 (계획의 기대 프레임은 그대로) → "영역 없음"으로 짚어야 한다.
    화소 누락: 렌더만 뺀 영역, 검증에는 전체 영역 → "원본에 가까움"으로 짚어야 한다.
    """
    from privframe.core.contracts import Decision
    from privframe.core.infra.settings import CoreSettings
    from privframe.core.video.api import asset_from_state, understanding_from_state
    from privframe.core.video.geometry import expected_frames, regions_from_json
    from privframe.core.video.observations import understanding as views
    from privframe.core.video.output import render as R
    from privframe.core.video.output import verify as V
    from privframe.service.runner import RunManager

    results = [json.loads(line) for line in RESULTS.read_text(encoding="utf-8").splitlines() if line.strip()]
    manager = RunManager(CoreSettings(), max_parallel=1, recover=False)
    scratch = Path(args.scratch)
    scratch.mkdir(parents=True, exist_ok=True)
    out = []
    try:
        for video in ("R01", "R02"):
            pick = next(r for r in results if r["video"] == video and r.get("status") == "COMPLETED" and "최신 5" in r["groups"] and r.get("regionFrames"))
            case = manager.get(pick["replay"])
            state = manager.state(case)
            asset, understanding = asset_from_state(state), understanding_from_state(state)
            decisions = [Decision.model_validate(d) for d in state["plan"]["decisions"]]
            expected = expected_frames(understanding, decisions, views.timeline(asset, understanding))
            regions = regions_from_json(json.loads((case.dir / "regions.json").read_text(encoding="utf-8")))
            frames_of = defaultdict(list)
            for frame, items in regions.items():
                for region in items:
                    frames_of[region.ref].append(frame)
            ref = max(frames_of, key=lambda k: len(frames_of[k]))  # the decision with the most frames
            span = sorted(set(frames_of[ref]))
            middle = span[len(span) // 2 - 5 : len(span) // 2 + 5]
            cut = {f: [r for r in items if not (r.ref == ref and f in middle)] for f, items in regions.items()}
            others = sorted({r.ref for f in middle for r in regions.get(f, []) if r.ref != ref})
            encoder = R.encoder_for("x264-crf16", asset.meta)
            target = scratch / f"{video}-omitted.mp4"
            R.render(asset.meta, target, cut, encoder)
            entry = {"video": video, "case": case.id, "base": pick["base"], "decision": ref, "label": next((d.target_label for d in decisions if d.id == ref), ref),
                     "frames": [middle[0], middle[-1]], "framesCount": len(middle), "otherRegionsOnThoseFrames": others}  # fmt: skip
            for kind, given in (("좌표 누락", cut), ("화소 누락", regions)):
                rows = V.verify(asset.meta, target, given, expected=expected, vmaf=False, unchecked=V.SCAN_OFF)
                row = next(r for r in rows if r.check == APPLIED)
                entry[kind] = {"verdict": row.verdict, "original": row.original, "output": row.output, "note": row.note, "otherFails": [r.check for r in rows if r.verdict == "fail" and r.check != APPLIED]}
                print(video, kind, row.verdict, row.output, "|", row.note, flush=True)
            target.unlink(missing_ok=True)
            out.append(entry)
    finally:
        manager.close()
        shutil.rmtree(scratch, ignore_errors=True)
    OMISSION.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- 결과 문서


def region_diff(base: str, replay: str) -> dict:
    """기준 케이스와 재생 케이스의 regions.json 비교: 재생에만 있는 영역(추가 모자이크) 수와 기준에만 있는 영역의 결정별 수."""
    a = json.loads((CASES / base / "regions.json").read_text(encoding="utf-8"))
    b = json.loads((CASES / replay / "regions.json").read_text(encoding="utf-8"))
    added, dropped = 0, Counter()
    for frame in set(a) | set(b):
        old, new = [json.dumps(x) for x in a.get(frame, [])], [json.dumps(x) for x in b.get(frame, [])]
        added += sum(x not in old for x in new)
        dropped.update(json.loads(x)[5] for x in old if x not in new)
    return {"same": a == b, "added": added, "dropped": dict(dropped)}


def pct(a: float, b: float) -> str:
    return f"{(1 - a / b) * 100:.0f} %" if b else "—"


def report(_: argparse.Namespace) -> None:
    results = [json.loads(line) for line in RESULTS.read_text(encoding="utf-8").splitlines() if line.strip()]
    ran = [r for r in results if not r.get("skipped")]
    skipped = [r for r in results if r.get("skipped")]
    omitted = json.loads(OMISSION.read_text(encoding="utf-8")) if OMISSION.exists() else []
    # record-wide medians of the output stage, every R0n case that rendered (the recorded runs, before design 41)
    record_times = defaultdict(list)
    for c in r0n_cases():
        stage = output_stage(events(c["dir"]))
        if stage["renders"] and stage["complete"]:
            record_times[c["video"]].append(stage["outputSec"])
    lines = ["# 2단계 결과 — 저장된 케이스 재생 (v9 검증기)", "",
             f"표본 {len(results)}건 · 재생 {len(ran)}건 · 건너뜀 {len(skipped)}건. 프로필 `{V9}`, 렌더 직전 첫 체크포인트(수리 전)에서 분기. 모델 호출 없음.", ""]  # fmt: skip

    lines += ["## 1. 최종 실패율 — 기존 대비", "", "| 영상 | 재생 | 기존 FAILED | 재생 FAILED | 재생 경고(완료) |", "|---|---:|---:|---:|---:|"]
    for video in sorted({r["video"] for r in ran}) + ["전체"]:
        rows = [r for r in ran if video in ("전체", r["video"])]
        lines.append(f"| {video} | {len(rows)} | {sum(r['baseStatus'] == 'FAILED' for r in rows)} | {sum(r['status'] == 'FAILED' for r in rows)} | {sum(bool(r['warnings']) for r in rows)} |")
    cause = Counter(" + ".join(sorted({group_of(c) for c, v in r["baseVerdicts"].items() if v == "fail"})) for r in ran if r["baseStatus"] == "FAILED")
    paused = [r for r in ran if r["baseStatus"] not in ("FAILED", "COMPLETED")]
    lines += ["", "기존 FAILED 케이스의 실패 묶음(케이스 수): " + (" · ".join(f"{k} {v}" for k, v in cause.most_common()) or "없음") + ". "
              + "".join(f"{r['base']}는 기준이 {r['baseStatus']}(마지막 검증은 {', '.join(sorted({group_of(c) for c, v in r['baseVerdicts'].items() if v == 'fail'})) or '실패 없음'} 실패)라 FAILED 수에 들지 않는다. " for r in paused), ""]  # fmt: skip

    lines += ["## 2. 자동 보정 · 재렌더 횟수", "", "| 영상 | 재생 | 기존 렌더 합 | 기존 보정 회차 합 | 재생 렌더 합 (노드) | 재생 보정 회차 합 | 노드 안 재렌더 |", "|---|---:|---:|---:|---:|---:|---:|"]
    for video in sorted({r["video"] for r in ran}) + ["전체"]:
        rows = [r for r in ran if video in ("전체", r["video"])]
        lines.append(f"| {video} | {len(rows)} | {sum(r['baseStage']['renders'] for r in rows)} | {sum(r['baseRepairRounds'] for r in rows)} | {sum(r['stage']['renders'] for r in rows)} | {sum(r['repairRounds'] for r in rows)} | {sum(bool(r['retries']) for r in rows)} |")
    lines += ["", "노드 안 재렌더는 화질 행이 기준에 못 미쳤을 때 검증 노드 안에서 한 번 더 렌더한 횟수다(렌더 노드 수에는 들지 않는다).", ""]
    diffs = {r["base"]: region_diff(r["base"], r["replay"]) for r in ran}
    differ = [(r, diffs[r["base"]]) for r in ran if not diffs[r["base"]]["same"]]
    lines += [f"출력 영역 비교 (`regions.json`, 기준 ↔ 재생): 같음 {len(ran) - len(differ)}건 · 다름 {len(differ)}건. "
              f"다른 건은 모두 기준의 보정 회차가 있던 케이스이고, 재생에만 있는 영역(추가 모자이크) 합 {sum(d['added'] for _, d in differ)}개, "
              f"기준에만 있는 영역은 보정이 더한 것으로 결정별 합 {dict(sum((Counter(d['dropped']) for _, d in differ), Counter()))}개다. "
              f"다른 건의 기준 보정 회차: {dict(Counter(r['baseRepairRounds'] for r, _ in differ))}.", ""]  # fmt: skip

    lines += ["## 3. 출력 단계(렌더 + 출력 검증) 소요 시간", "",
              "| 영상 | 짝 비교 건수 | 기존 중앙값 (초) | 재생 중앙값 (초) | 단축률 | 기록 전체 중앙값 (초, 건수) | 재생 중앙값 ≤ 기록 중앙값 |", "|---|---:|---:|---:|---:|---:|---|"]  # fmt: skip
    for video in sorted({r["video"] for r in ran}):
        rows = [r for r in ran if r["video"] == video and r["baseStage"]["complete"] and r["baseStage"]["renders"]]
        before = statistics.median(r["baseStage"]["outputSec"] for r in rows) if rows else 0
        after = statistics.median(r["stage"]["outputSec"] for r in rows) if rows else 0
        everything = statistics.median(record_times[video]) if record_times[video] else 0
        lines.append(f"| {video} | {len(rows)} | {before:.1f} | {after:.1f} | {pct(after, before)} | {everything:.1f} ({len(record_times[video])}) | {'예' if after <= everything else '아니오'} |")
    lines += ["", "| 영상 | 재생 렌더 중앙값 | 재생 검증 중앙값 | 기존 렌더 중앙값 | 기존 검증 중앙값 |", "|---|---:|---:|---:|---:|"]
    for video in sorted({r["video"] for r in ran}):
        rows = [r for r in ran if r["video"] == video and r["baseStage"]["renders"]]
        med = lambda key, side: statistics.median(r[side][key] for r in rows) if rows else 0  # noqa: E731
        lines.append(f"| {video} | {med('renderSec', 'stage'):.1f} | {med('verifySec', 'stage'):.1f} | {med('renderSec', 'baseStage'):.1f} | {med('verifySec', 'baseStage'):.1f} |")
    lines += ["", "기존 시간은 그때의 기록(보정 회차 포함, 당시 기계 부하 그대로)이다. 재생은 한 번에 1건씩 돌렸다.", ""]

    lines += ["## 4. 최초 출력과 재렌더 출력의 검증 결과", ""]
    redone = [r for r in ran if r["retries"]]
    if redone:
        lines += ["| 기준 케이스 | 재생 케이스 | 비교와 채택 | 최종 화질 판정 |", "|---|---|---|---|"]
        for r in redone:
            quality = next((v for v in r["verification"] if v["check"] == QUALITY), {})
            lines.append(f"| {r['base']} | {r['replay']} | {' / '.join(r['retries'])} | {quality.get('verdict')} |")
    else:
        lines.append("재생한 모든 케이스에서 첫 출력의 화질 행이 통과해, 노드 안 재렌더가 한 번도 일어나지 않았다.")
    b_rows = [r for r in ran if "B 실패" in r["groups"]]
    if b_rows:
        lines += ["", "기존 B 실패 케이스:", "", "| 기준 케이스 | 기존 화질 판정 | 재생 화질 판정 · 출력 | 재렌더 |", "|---|---|---|---|"]
        for r in b_rows:
            quality = next((v for v in r["verification"] if v["check"] == QUALITY), {})
            lines.append(f"| {r['base']} | {r['baseVerdicts'].get(QUALITY)} | {quality.get('verdict')} · {quality.get('output')} | {'있음' if r['retries'] else '없음'} |")
    lines.append("")

    lines += ["## 5. 의도적 가림 누락 시험", ""]
    if omitted:
        lines += ["| 영상 | 케이스 | 뺀 결정 · 프레임 | 같은 프레임의 다른 영역 | 종류 | C 판정 | C 출력 | C 메모 |", "|---|---|---|---|---|---|---|---|"]
        for o in omitted:
            for kind in ("좌표 누락", "화소 누락"):
                k = o[kind]
                lines.append(f"| {o['video']} | {o['case']} | {o['decision']} ({o['label']}) · {o['frames'][0]}–{o['frames'][1]} ({o['framesCount']}프레임) | {', '.join(o['otherRegionsOnThoseFrames']) or '없음'} | {kind} | {k['verdict']} | {k['output']} | {k['note']} |")
    else:
        lines.append("아직 돌리지 않았다.")
    lines.append("")

    lines += ["## 6. 건너뛴 케이스", ""]
    lines += [f"- {r['base']} ({r['video']}, {', '.join(r['groups'])}): {r['skipped']}" for r in skipped] or ["없음"]
    lines.append("")

    lines += ["## 7. 통과 기준 (계획 §3, 미리 고정)", ""]
    a_ok = all(all(v["verdict"] != "fail" for v in r["verification"] if group_of(v["check"]) == "A") for r in ran)
    c_ok = all(all(v["verdict"] != "fail" for v in r["verification"] if group_of(v["check"]) == "C") for r in ran)
    c_caught = bool(omitted) and all(o[k]["verdict"] == "fail" for o in omitted for k in ("좌표 누락", "화소 누락"))
    no_repair = all(r["repairRounds"] == 0 and not r["repairs"] and region_diff(r["base"], r["replay"])["added"] == 0 for r in ran)
    b_ok = all(next((v["verdict"] for v in r["verification"] if v["check"] == QUALITY), "fail") in ("pass", "warn") for r in ran)
    times_ok = all(
        statistics.median(r["stage"]["outputSec"] for r in ran if r["video"] == v) <= (statistics.median(record_times[v]) if record_times[v] else float("inf"))
        for v in {r["video"] for r in ran}
    )
    checks = [
        ("1. FAILED 0건, 모든 출력 디코드(A 통과)", sum(r["status"] == "FAILED" for r in ran) == 0 and a_ok),
        ("2. 실제 재생의 C 모두 통과 · 일부러 뺀 경우 모두 실패", c_ok and c_caught),
        ("3. 수리 0 · 추가 모자이크 0", no_repair),
        ("4. 영상별 출력 단계 중앙값 ≤ 기록 중앙값", times_ok),
        ("5. B: 모두 통과하거나 재렌더 · 경고로 해결", b_ok),
    ]
    lines += [f"- {name}: {'충족' if ok else '미충족'}" for name, ok in checks]
    strict = sum(all(v["verdict"] in ("pass", "info") for v in r["verification"]) for r in ran)
    lines += [f"- 6. 서비스 완료율 {sum(r['status'] == 'COMPLETED' for r in ran)} / {len(ran)} · 엄격 검증 통과(경고 = 미통과, A·B·C만) {strict} / {len(ran)}. "
              "D가 빠져 분모가 줄었으므로 기존 통과율과 나란히 놓고 개선으로 읽지 않는다.", ""]  # fmt: skip
    SUMMARY.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


def main() -> None:
    global RESULTS, OMISSION, SUMMARY
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", default="")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("sample")
    p = sub.add_parser("run")
    p.add_argument("--timeout", type=float, default=3600)
    p.add_argument("--only", nargs="*")
    p = sub.add_parser("omission")
    p.add_argument("--scratch", required=True)
    sub.add_parser("report")
    args = parser.parse_args()
    if args.tag:
        RESULTS, OMISSION, SUMMARY = (path.with_name(f"{path.stem}-{args.tag}{path.suffix}") for path in (RESULTS, OMISSION, SUMMARY))
    {"sample": sample, "run": run, "omission": omission, "report": report}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
