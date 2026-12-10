"""설계 41 · 3단계 — v9 리허설(R01~R04 × 2회)을 계획 §3-1의 거부 기준으로 판정한다 (무료, 기록만 읽음).

실행 자체는 유료이고 이 스크립트 밖에서 돌렸다:

    uv run --no-sync privframe-eval run privframe-rag-v1/R01 privframe-rag-v1/R02 privframe-rag-v1/R03 privframe-rag-v1/R04 \\
        --profile service-yolo-plate-fusion-v9 --repeat 2 --label v9-rehearsal --max-usd 2.7 --yes

판정 (계획 §3-1, 미리 고정. 하나라도 해당하면 멈춤):
  1. FAILED가 있다 (경고는 허용하고 목록으로 낸다)
  2. VLM 응답이 끝내 없거나(형식 오류 미복구) 최종 답이 출력 한도에서 잘렸다. 재시도로 복구된 잘림은 목록으로만 낸다
     (결과를 보기 전 2026-12-11에 정한 해석: V2 기준 R02에도 복구된 잘림이 1번 있었다)
  3. 노출률이 같은 항목의 설계 39 m2a(v6) 기록 최대값보다 높다
  4. VLM 대상 대응이 깨졌다: 정답 대상에 맞춘 시스템 인물의 depiction이 정답 종류(R02 PO = 인쇄물, 그 밖 = 실제 인물)와
     다르다. V2 기준(experiments/vlm-fields/baseline.md, v4)에서 이미 틀렸던 대상은 "기존과 같음"으로 따로 적는다
  5. 출력 단계(렌더 + 검증) 시간이 기록 중앙값(2단계 summary.md)의 1.5배를 넘는다
  6. 과잉 가림률이 같은 항목의 m2a 기록 최대값보다 높다

    uv run --no-sync --group models python experiments/output-verify/scripts/rehearsal.py
"""
from __future__ import annotations

import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import av
import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from replay_output import output_stage  # noqa: E402

from privframe.service.scoring import box_at, iou  # noqa: E402

CASES = ROOT / "data" / "cases"
RUNS = ROOT / "data" / "evalruns" / "privframe-rag-v1" / "runs"
GOLD = ROOT / "evalsets" / "privframe-rag-v1"
OUT = ROOT / "experiments" / "output-verify" / "41-records" / "rehearsal"
FRAMES = ROOT / "data" / "experiments" / "output-verify" / "rehearsal" / "frames"  # 가리지 않은 원본 프레임이라 Git에 올리지 않는다
FRAMES_LINK = "../../../../data/experiments/output-verify/rehearsal/frames"
LABEL, M2A = "v9-rehearsal", "m3-m2a"
BASELINE = ROOT / "data" / "experiments" / "vlm-fields" / "cases.json"
RECORD_MEDIAN = {"R01": 133.1, "R02": 249.5, "R03": 85.3, "R04": 37.0}  # 41-records/replay/summary.md §3, 기록 전체 중앙값 (초)
PRINTED = {("R02", "PO")}  # 정답에서 인쇄물인 대상
IOU = 0.3  # scoring.yaml iou_match
PERSON_FIELDS = ("depiction", "age_band", "position_ko", "appearance", "role_cues", "observed_actions", "privacy_contexts", "linked_cues", "uncertainties")
SCENE_FIELDS = ("label_ko", "place_type", "setting", "scene_description", "contextual_cues", "recording_context", "person_descriptions", "uncertainties")


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path.exists() else []


# ---------------------------------------------------------------- VLM 대상 대응


def correspondence(case_dir: Path, item: str) -> list[dict]:
    """정답 대상마다: 그 대상의 정답 상자에 IoU 0.3 이상으로 겹친 시스템 트랙의 인물과 그 depiction. 얼굴 상자는 얼굴 트랙,
    전신 상자는 몸 트랙과 맞춘다. 채점하지 않는 상자(`ignore`, R02 포스터 PO)는 어느 트랙과도 맞춘다."""
    und = read(case_dir / "understanding.json")
    owner = {t: p["id"] for p in und.get("persons") or [] for t in [*p.get("face_tracks", []), *p.get("body_tracks", [])]}
    depiction = {p["id"]: (p.get("attributes") or {}).get("depiction") for p in und.get("persons") or []}
    tracks = [t for t in und.get("tracks") or [] if t.get("points") and t["id"] in owner]
    votes: dict[str, Counter] = defaultdict(Counter)
    boxes = Counter()
    for row in csv.DictReader((GOLD / item / "gold_visual.csv").open(encoding="utf-8-sig")):
        if row["visible"] != "1" or row["scope"] not in ("face", "full_body", "ignore") or not row["x"]:
            continue
        frame, rect = int(row["frame"]), (float(row["x"]), float(row["y"]), float(row["w"]), float(row["h"]))
        boxes[row["target"]] += 1
        best = (0.0, None)
        for track in tracks:
            if not track["points"][0]["f"] <= frame <= track["points"][-1]["f"]:
                continue
            kind_ok = row["scope"] == "ignore" or (track["kind"] == "face") == (row["scope"] == "face")
            box = box_at(track, frame) if kind_ok else None
            if box is not None and (score := iou(rect, box)) > best[0]:
                best = (score, track["id"])
        if best[0] >= IOU:
            votes[row["target"]][owner[best[1]]] += 1
    out = []
    for target in sorted(boxes):
        expected = "printed" if (item, target) in PRINTED else "present"
        matched = sum(votes[target].values())
        persons = [(pid, n) for pid, n in votes[target].most_common() if n >= max(3, 0.1 * matched)]
        wrong = [pid for pid, _ in persons if depiction.get(pid) and depiction[pid] != expected]
        out.append({"target": target, "expected": expected, "boxes": boxes[target], "matched": matched,
                    "persons": [{"id": pid, "boxes": n, "depiction": depiction.get(pid)} for pid, n in persons], "wrong": wrong})  # fmt: skip
    return out


# ---------------------------------------------------------------- VLM 응답


def vlm_calls(case_dir: Path) -> dict:
    """장면 · 인물 VLM 호출: 보낸 수, 답이 없는 수(복구 실패), 시도 수, 출력 한도에서 잘린 시도 수."""
    ledger = read(case_dir / "understanding.json").get("linked_observations") or {}
    rows = [*(ledger.get("scenes") or []), *(ledger.get("people") or [])]
    sent = [r for r in rows if r.get("request_dir")]
    missing = [r.get("person_id") or r.get("segment_id") or "?" for r in sent if r.get("status") != "described"]
    attempts, truncated = [], []
    for r in sent:
        tried = jsonl(case_dir / r["request_dir"] / "attempts.jsonl")
        attempts += tried
        if tried and tried[-1].get("finish") == "length":
            truncated.append(r.get("person_id") or r.get("segment_id") or "?")
    return {"sent": len(sent), "missing": missing, "attempts": len(attempts), "length": sum(a.get("finish") == "length" for a in attempts),
            "truncated": truncated, "failedAttempts": sum(a.get("status") != "accepted" for a in attempts)}  # fmt: skip


def fill(case_dir: Path) -> tuple[Counter, int, Counter, int]:
    und = read(case_dir / "understanding.json")
    people = [p.get("attributes") or {} for p in und.get("persons") or [] if p.get("attributes")]
    scenes = [s.get("description") or {} for s in und.get("segments") or [] if s.get("description")]
    filled = lambda objs, fields: Counter(f for o in objs for f in fields if o.get(f) not in (None, "", [], {}))  # noqa: E731
    return filled(people, PERSON_FIELDS), len(people), filled(scenes, SCENE_FIELDS), len(scenes)


# ---------------------------------------------------------------- 대표 프레임


def frame_pair(case_dir: Path, target: Path) -> int | None:
    """영역이 가장 많은 프레임들 가운데 가운데 프레임에서 원본 | 출력을 나란히 (긴 변 640). 영역이 없으면 영상 가운데 프레임."""
    regions = read(case_dir / "regions.json") if (case_dir / "regions.json").exists() else {}
    outputs = sorted((case_dir / "output").glob("*.mp4")) if (case_dir / "output").exists() else []
    if not outputs:
        return None
    if regions:
        most = max(len(items) for items in regions.values())
        frames = sorted(int(f) for f, items in regions.items() if len(items) == most)
        index = frames[len(frames) // 2]
    else:
        with av.open(str(case_dir / "original.mp4")) as container:
            index = (container.streams.video[0].frames or 2) // 2
    pictures = []
    for path in (case_dir / "original.mp4", outputs[0]):
        with av.open(str(path)) as container:
            for i, frame in enumerate(container.decode(video=0)):
                if i == index:
                    image = frame.to_ndarray(format="bgr24")
                    scale = 640 / max(image.shape[:2])
                    pictures.append(cv2.resize(image, (round(image.shape[1] * scale), round(image.shape[0] * scale))))
                    break
    cv2.imwrite(str(target), np.concatenate([pictures[0], np.full((pictures[0].shape[0], 8, 3), 255, np.uint8), pictures[1]], axis=1), [cv2.IMWRITE_JPEG_QUALITY, 85])
    return index


# ---------------------------------------------------------------- 판정


def main() -> None:
    runs = [r for r in jsonl(RUNS / f"{LABEL}.jsonl") if not r.get("variant")]
    m2a = defaultdict(lambda: {"exposure": [], "over": []})
    for r in jsonl(RUNS / f"{M2A}.jsonl"):
        if not r.get("variant"):
            lines = r.get("lines") or {}
            for key in ("exposure", "over"):
                if lines.get(f"gold.result.{key}") is not None:
                    m2a[r["item"].split("/")[1]][key].append(lines[f"gold.result.{key}"])
    baseline_wrong = set()
    for item, entry in read(BASELINE).items():
        for row in correspondence(CASES / entry["case"], item):
            baseline_wrong |= {(item, row["target"])} if row["wrong"] else set()
    FRAMES.mkdir(parents=True, exist_ok=True)

    lines = ["# 3단계 — v9 리허설 결과", "",
             f"`privframe-eval run … --profile service-yolo-plate-fusion-v9 --repeat 2 --label {LABEL}`. 카드의 사실로 답하고 규칙으로 채점했다. "
             "GPT는 부르지 않았다(planner.method rule, analyst.verifier off, 감사는 요건 대조만). 판정 규칙은 계획 §3-1(미리 고정)이다.", ""]  # fmt: skip
    stops: list[str] = []
    table = ["| 항목 | 회차 | 케이스 | 상태 | 경고 | 노출률 (m2a 최대) | 과잉 가림률 (m2a 최대) | 출력 단계 (한도) | VLM 보냄 / 답 없음 / 최종 잘림 (시도 · 복구된 잘림) | 비용 | 시간 |", "|---|---:|---|---|---|---|---|---|---|---:|---:|"]
    vlm_rows, decision_rows, frame_rows = [], [], []
    person_fill, scene_fill, persons_n, scenes_n = Counter(), Counter(), 0, 0
    analyst_in = []
    for r in sorted(runs, key=lambda r: (r["item"], r.get("turn", 0))):
        item, case_dir = r["item"].split("/")[1], CASES / r["case"]
        case = read(case_dir / "case.json")
        warnings = case["detail"].get("warnings") or []
        lines_ = r.get("lines") or {}
        exposure, over = lines_.get("gold.result.exposure"), lines_.get("gold.result.over")
        max_exposure, max_over = max(m2a[item]["exposure"], default=None), max(m2a[item]["over"], default=None)
        events = jsonl(case_dir / "events.jsonl")
        stage = output_stage(events)
        wall = max((e.get("t") or 0 for e in events), default=0) / 1000
        limit = RECORD_MEDIAN[item] * 1.5
        calls = vlm_calls(case_dir)
        tag = f"{item} {r.get('turn')}회차"
        if r["status"] != "COMPLETED":
            stops.append(f"1. {tag}: {r['status']} — {case['detail'].get('error')}")
        if calls["missing"] or calls["truncated"]:
            stops.append(f"2. {tag}: VLM 답 없음 {calls['missing']} · 최종 답이 잘림 {calls['truncated']}")
        if exposure is not None and max_exposure is not None and exposure > max_exposure:
            stops.append(f"3. {tag}: 노출률 {exposure:g} > m2a 최대 {max_exposure:g}")
        if stage["outputSec"] > limit:
            stops.append(f"5. {tag}: 출력 단계 {stage['outputSec']:.1f}초 > 한도 {limit:.1f}초")
        if over is not None and max_over is not None and over > max_over:
            stops.append(f"6. {tag}: 과잉 가림률 {over:g} > m2a 최대 {max_over:g}")
        for row in correspondence(case_dir, item):
            known = (item, row["target"]) in baseline_wrong
            if row["wrong"] and not known:
                stops.append(f"4. {tag}: 정답 {row['target']}({row['expected']})에 맞은 인물 {row['wrong']}의 depiction이 다름")
            vlm_rows.append(f"| {item} | {r.get('turn')} | {row['target']} | {row['expected']} | {row['matched']} / {row['boxes']} | "
                            + (", ".join(f"{p['id']} {p['depiction'] or '설명 없음'} ({p['boxes']})" for p in row["persons"]) or "맞은 인물 없음")
                            + f" | {'틀림' + (' (기존과 같음)' if known else ' (새로)') if row['wrong'] else '맞음'} |")  # fmt: skip
        fmt = lambda v: "—" if v is None else f"{v:g}"  # noqa: E731
        table.append(f"| {item} | {r.get('turn')} | `{r['case']}` | {r['status']} | {', '.join(warnings) or '없음'} | {fmt(exposure)} ({fmt(max_exposure)}) | {fmt(over)} ({fmt(max_over)}) | "
                     f"{stage['outputSec']:.1f}초 ({limit:.1f}) | {calls['sent']} / {len(calls['missing'])} / {len(calls['truncated'])} ({calls['attempts']} · {calls['length'] - len(calls['truncated'])}) | ${r.get('costUsd') or 0:.3f} | {wall:.0f}초 |")  # fmt: skip
        score = read(case_dir / "score.json") if (case_dir / "score.json").exists() else {}
        targets = score.get("targets") or {}
        for side, word in (("mask", "가려야 함"), ("keep", "유지")):
            for kind in (targets.get(side) or {}).values():
                for row in kind.get("rows") or []:
                    decision_rows.append(f"| {item} | {r.get('turn')} | {row['target']} | {word} | {row.get('boxes')} | {row.get('lost')} | {row.get('rate')} | {row.get('cause') or '—'} |")
        pf, n_p, sf, n_s = fill(case_dir)
        person_fill.update(pf), scene_fill.update(sf)
        persons_n, scenes_n = persons_n + n_p, scenes_n + n_s
        first = next((e for e in events if e.get("kind") == "llm" and e.get("agent") == "legal_analyst"), None)
        if first:
            analyst_in.append((tag, first.get("tokensIn")))
        picture = FRAMES / f"{item}-{r.get('turn')}.jpg"
        index = frame_pair(case_dir, picture)
        outputs = sorted((case_dir / "output").glob("*.mp4")) if (case_dir / "output").exists() else []
        frame_rows.append(f"| {item} | {r.get('turn')} | `data/cases/{r['case']}/output/{outputs[0].name}` | " + (f"![{tag}]({FRAMES_LINK}/{picture.name}) 프레임 {index}" if index is not None else "출력 없음") + " |")

    total = sum(r.get("costUsd") or 0 for r in runs)
    lines += ["## 판정", "", f"실행 {len(runs)}회 · 비용 합계 ${total:.3f} (상한 $3).", ""]
    lines += (["**멈춤 사유가 있다.**", ""] + [f"- {s}" for s in stops]) if stops else ["**거부 기준 1~6에 해당하는 실행이 없다.**"]
    lines += ["", "## 실행별", "", *table, "",
              "- 노출률 · 과잉 가림률은 채점기의 결과 지표(`gold.result.exposure` · `gold.result.over`)다. m2a 최대는 설계 39의 `m3-m2a` 기본 항목 2회(v6)에서 가장 큰 값이다. R04는 가릴 대상이 없어 노출률이 없다.",
              "- 출력 단계 한도는 2단계 기록 중앙값의 1.5배다. 시간은 케이스 시작부터 마지막 이벤트까지(질문에 답하는 시간 포함)다.", "- VLM 잘림은 장면 · 인물 호출의 시도 중 끝 이유가 `length`인 것이다. 거부 기준 2는 최종 답이 없거나 최종 답이 잘린 경우로 읽었다(결과를 보기 전에 정함). 재시도로 복구된 잘림은 괄호 안에 센다.", "",
              "## VLM 대상 대응 (거부 기준 4)", "",
              "정답 대상의 상자(얼굴 · 전신)에 IoU 0.3 이상 겹친 시스템 트랙의 인물. 맞은 상자가 3개 이상이고 그 대상 맞은 상자의 10 % 이상인 인물만 적는다.", "",
              "| 항목 | 회차 | 정답 대상 | 정답 종류 | 맞은 상자 / 정답 상자 | 시스템 인물 depiction (맞은 상자) | 판정 |", "|---|---:|---|---|---|---|---|", *vlm_rows, "",
              f"V2 기준(v4, baseline.md)에서 이미 틀렸던 대상: {sorted(baseline_wrong) or '없음'}.", "",
              "## 결정 요약 (채점기 대상표)", "",
              "| 항목 | 회차 | 정답 대상 | 정답 | 상자 | 잃은 상자 | 비율 | 원인 |", "|---|---:|---|---|---:|---:|---:|---|", *decision_rows, "",
              "가려야 할 대상의 비율은 노출된 상자의 비율이고, 유지 대상의 비율은 가려진 상자의 비율이다.", "",
              "## 출력 영상 (사용자 확인용)", "", "왼쪽이 원본, 오른쪽이 출력. 영역이 가장 많은 프레임들 가운데 가운데 프레임이다(영역이 없으면 영상 가운데). 이미지는 원본 얼굴이 보여 `data/experiments/output-verify/rehearsal/frames/`에 두고 Git에 올리지 않는다.", "",
              "| 항목 | 회차 | 출력 파일 | 대표 프레임 |", "|---|---:|---|---|", *frame_rows, "",
              "## 참고 (판정 아님)", "",
              f"- V3 인물 필드 채움 ({persons_n}명): " + " · ".join(f"`{f}` {person_fill[f]}" for f in PERSON_FIELDS),
              f"- V3 장면 필드 채움 ({scenes_n}개): " + " · ".join(f"`{f}` {scene_fill[f]}" for f in SCENE_FIELDS),
              "- 분석가 첫 호출 입력 토큰: " + " · ".join(f"{t} {n:,}" for t, n in analyst_in),
              "- 2회로는 V3의 효과를 판정할 수 없다. v6(m2a)과 v9는 VLM · 임베딩 · 검증기가 모두 달라 이 비교는 거부 기준으로만 쓴다.",
              "- VLM 서술 내용의 정확성은 판정하지 않았다."]  # fmt: skip
    text = "\n".join(lines) + "\n"
    (OUT / "README.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    sys.exit(main())
