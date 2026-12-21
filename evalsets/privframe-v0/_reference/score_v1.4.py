"""PrivFrame 시나리오 채점 코드 v1.4 (평가 설계서 v1.4, 노션 7절 지표).

v1.4 변경 (11/18, S03~S05 정답으로 점검하며 고침):
- 얼굴 외 대상(번호판, 명찰, 화면 표시 O1, 거래 영역)도 채점: G4 scope=object 박스로 매칭·결정·렌더를 얼굴과 따로 계산
  (시스템이 그 종류를 검출하지 않으면 0%로 나오고 '기능 없음'으로 표시. 분모에서 빼지 않음 = 노션 7절)
- 전신(full_body)이 필수인 대상(S03 어린이)은 전신 박스 가림을 따로 계산
- 보이는 정답 박스가 하나도 없는 결정(뒷모습만, 박스 없는 T1 등)은 틀림이 아니라 '채점 불가'로 셈
  (v1.3에서는 S05 P2처럼 얼굴이 안 보이는 must_mask가 '검출 안 됨 = 틀림'으로 세졌음)
- 정답 근거 재현율에 G2 evidence의 role: required 판례·안내서도 넣음 (RAG가 가져와야 할 핵심)

v1.2 변경 (11/16):
- 결정 정확도: 인물 단위 → 대상 × 구간 단위 (G3 한 줄 = 결정 하나)
- 미가림·과잉 가림: 70%(기본)와 100%(엄격) 두 기준을 같이 출력, 둘이 다른 박스는 "눈으로 확인할 박스"로 출력
- 쟁점 발견률: 느슨(조 단위)과 엄격(항·호 단위) 두 기준을 같이 출력
- 조문이 시행령인지 법인지 인용마다 따로 판단
- 필수 사실 확인: --hidden-fact로 숨긴 사실을 알려 주면 시스템이 알아챘는지 판정 (G5 required_facts)
- 범위 규칙 검사: scope와 scope_any를 같이 쓰거나 옛 표기(either[...])면 멈춤.
  cue 박스는 G3가 scope: face_plus_cues로 확정한 대상만 필수로 셈 (scope_any면 얼굴만 필수)
- rag_need(card.yaml)를 결과에 같이 기록
- (11/16 S02) 헌법·민법 조문(CONST-10, CIVIL-750)과 판례 인용도 쟁점 발견률에 셈 (판례는 느슨 기준에서만)

사용법:
    python score.py --gold S01 --run run.json [--output score.json]

- --gold : 정답 폴더 (card.yaml, gold_legal.yaml, gold_decision.yaml, gold_visual.csv)
- --run  : 시스템 실행 결과. API `GET /api/runs/{run_id}`의 응답(RunSnapshot JSON)을 그대로 저장한 파일

필요 패키지: pyyaml, numpy (시스템 환경에 이미 있음)
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import yaml

IOU_MATCH = 0.3        # 정답 박스와 시스템 박스를 같은 대상으로 볼 기준 (설계서 ①)
COVER_MASKED = 0.7     # 기본: 정답 박스가 이 비율 이상 덮이면 "가림" (파일럿에서 확정)
COVER_FULL = 0.999     # 엄격: 정답 박스가 전부 덮이면 "완전 가림" (픽셀 반올림 여유)
MARGIN = {1: 0.1, 2: 0.2, 3: 0.3}   # 렌더러(apply_treatment)의 강도별 여백
PERSON_LABELS = ("must_keep", "must_mask", "either")

# 조문 → 쟁점 (설계서 ⑥ 대응표, 조 단위)
LAW_ARTICLE_TO_ISSUES = {
    "2": ["L01", "L08"], "3": ["L02"], "15": ["L02"], "16": ["L02"], "17": ["L03"], "18": ["L04"],
    "22": ["L05"], "25": ["L09"], "25의2": ["L09"], "58": ["L09"], "35": ["L06", "L07"], "58의2": ["L10"],
}
ENF_ARTICLE_TO_ISSUES = {"41": ["L06"], "42": ["L06", "L07"]}
CONST_ARTICLE_TO_ISSUES = {"10": ["L11"]}           # 헌법 제10조 (인격권 → 초상권)
CIVIL_ARTICLE_TO_ISSUES = {"750": ["L11"], "751": ["L11"]}
TABLES = {"PIPA": LAW_ARTICLE_TO_ISSUES, "ENF": ENF_ARTICLE_TO_ISSUES,
          "CONST": CONST_ARTICLE_TO_ISSUES, "CIVIL": CIVIL_ARTICLE_TO_ISSUES}
KIND_LABEL = {"PIPA": "법 ", "ENF": "시행령 ", "CONST": "헌법 ", "CIVIL": "민법 "}
# 판례 → 쟁점 (느슨 기준에만 사용). 오용(misuse)인지는 '오답 근거 사용'에서 따로 봄
CASE_TO_ISSUES = {"2010다103185": ["L05", "L11"], "2021다219116": ["L05"], "2023도18539": ["L04"],
                  "2020다253423": ["L11"]}
GUIDE_TO_ISSUES = {"고정형": ["L09"], "이동형": ["L01", "L09"]}
# 조문 목록: law.go.kr 현행본에서 추출 (11/16). 법률 제21445호(2026.9.11 시행), 시행령 대통령령 제36804호(2026.11.10)
# 목록에 없다고 바로 환각은 아님 → "확인 필요"로 보고 (조문 제목 추출 누락 가능)
LAW_ARTICLES = set("1,2,3,4,5,6,7,7의2,7의3,7의4,7의5,7의6,7의7,7의8,7의9,7의10,7의11,7의12,7의13,7의14,8,8의2,9,10,11,11의2,12,13,13의2,14,15,16,17,18,19,20,20의2,21,22,22의2,23,24,24의2,25,25의2,26,27,28,28의2,28의3,28의4,28의5,28의7,28의8,28의9,28의10,28의11,28의12,28의13,28의14,28의15,29,30,30의2,30의3,31,31의2,32,32의2,33,34,34의2,35,35의2,35의3,35의4,36,37,37의2,38,39,39의2,39의3,39의4,39의5,39의6,39의7,40,41,42,43,44,45,45의2,46,47,48,49,50,50의2,51,52,53,54,55,56,57,58,58의2,59,60,61,62,63,63의2,64,64의2,65,66,67,68,69,70,71,72,73,74,74의2,75,76".split(","))
ENF_ARTICLES = set("1,2,3,4,4의2,5,5의2,5의3,6,7,8,9,9의2,9의3,11,12,13,13의2,14,14의2,15,15의2,15의3,16,17,17의2,18,19,21,21의2,22,23,24,25,26,27,27의2,27의3,28,29,29의2,29의3,29의4,29의5,29의7,29의8,29의9,29의10,29의11,29의12,30,30의2,31,31의2,32,32의2,32의3,33,34,34의2,34의3,34의4,34의5,34의6,34의7,34의8,35,36,37,38,39,39의2,39의3,40,40의2,41,42,42의2,42의3,42의4,42의5,42의6,42의7,42의8,42의9,42의10,42의11,42의12,42의13,42의14,42의15,42의16,43,44,44의2,44의3,44의4,45,46,47,48,48의7,48의14,49,49의2,50,51,51의2,51의3,51의4,52,53,54,55,56,57,58,59,60,60의2,60의3,60의4,60의5,61,62,62의2,62의3,63".split(","))
CASE_RE = re.compile(r"(\d{4})\s*([가-힣]{1,3})\s*(\d{2,7})")
ARTICLE_RE = re.compile(r"제\s*(\d+)\s*조(?:\s*의\s*(\d+))?")
# 엄격 기준용: 제35조 제4항 제2호 / 제35조제4항제2호 / 제2조 제1호 가목
CLAUSE_RE = re.compile(r"제\s*(\d+)\s*조(?:\s*의\s*(\d+))?(?:\s*\([^)]*\))?"
                       r"(?:\s*제?\s*(\d+)\s*항)?(?:\s*제?\s*(\d+)\s*호)?")
NO_PARAGRAPH = {"2"}   # 제2조(정의)는 항 없이 호로 나뉨 → PIPA-2-1-A = 제2조 제1호 가목


# ---------------------------------------------------------------- 읽기
def load_gold(folder: Path) -> dict:
    gold = {name: yaml.safe_load((folder / f"{name}.yaml").read_text(encoding="utf-8"))
            for name in ("card", "gold_legal", "gold_decision", "gold_interaction")}
    with (folder / "gold_visual.csv").open(encoding="utf-8-sig") as handle:
        gold["visual"] = [row for row in csv.DictReader(handle) if row["x"]]
    check_scope_rules(gold["gold_decision"]["decisions"])
    return gold


SCOPE_ORDER = ["face", "face_plus_cues", "full_body"]   # 좁은 → 넓은 (노션 8절)
SCOPE_VALUES = set(SCOPE_ORDER) | {"object"}


def check_scope_rules(decisions):
    """노션 8절 '적는 규칙' 검사. 어기면 조용히 틀린 점수가 나오지 않도록 멈춘다."""
    for d in decisions:
        where = f"G3 {d.get('target')} {d.get('sec')}"
        if "scope" in d and "scope_any" in d:
            raise SystemExit(f"{where}: scope와 scope_any를 한 줄에 같이 쓰면 안 돼요")
        if "scope" in d and (not isinstance(d["scope"], str) or d["scope"] not in SCOPE_VALUES):
            raise SystemExit(f"{where}: scope 값 {d['scope']!r}이 허용 값({sorted(SCOPE_VALUES)})이 아니에요. "
                             "여러 범위면 scope_any: [face, face_plus_cues]처럼 리스트로 적어요")
        if "scope_any" in d and (not isinstance(d["scope_any"], list) or not set(d["scope_any"]) <= SCOPE_VALUES):
            raise SystemExit(f"{where}: scope_any는 허용 값의 리스트여야 해요 (지금 {d['scope_any']!r})")


def required_scope(d) -> str | None:
    """필수 범위: scope면 그 값, scope_any면 가장 좁은 값."""
    if "scope" in d:
        return d["scope"]
    if "scope_any" in d:
        return min(d["scope_any"], key=lambda v: SCOPE_ORDER.index(v) if v in SCOPE_ORDER else 99)
    return None


def system_treatments(run: dict) -> tuple[dict[str, dict], str]:
    """실제 출력에 쓰인 처리 → 사용자 수정 반영본 → LLM 제안 순서로 사용."""
    if run.get("render") and run["render"].get("treatments"):
        return run["render"]["treatments"], "render.treatments"
    if run.get("effective_treatments"):
        return run["effective_treatments"], "effective_treatments"
    plan = ((run.get("decision") or {}).get("plan") or {})
    return {d["track_id"]: d["treatment"] for d in plan.get("decisions", [])}, "decision.plan"


# ---------------------------------------------------------------- 기하
def iou(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    w = max(0, min(ax + aw, bx + bw) - max(ax, bx))
    h = max(0, min(ay + ah, by + bh) - max(ay, by))
    inter = w * h
    return inter / (aw * ah + bw * bh - inter) if inter else 0.0


def coverage(target, rects) -> float:
    """target 박스 중 rects 합집합으로 덮인 비율 (픽셀 단위)."""
    x, y, w, h = target
    if w <= 0 or h <= 0:
        return 0.0
    grid = np.zeros((h, w), dtype=bool)
    for rx, ry, rw, rh in rects:
        x0, y0 = max(rx, x) - x, max(ry, y) - y
        x1, y1 = min(rx + rw, x + w) - x, min(ry + rh, y + h) - y
        if x1 > x0 and y1 > y0:
            grid[y0:y1, x0:x1] = True
    return float(grid.mean())


def expand(box, strength, width, height):
    m = MARGIN.get(strength, 0)
    x, y, w, h = box
    x0, y0 = max(0, int(x - w * m)), max(0, int(y - h * m))
    x1, y1 = min(width, int(np.ceil(x + w * (1 + m)))), min(height, int(np.ceil(y + h * (1 + m))))
    return (x0, y0, x1 - x0, y1 - y0)


# ---------------------------------------------------------------- 채점
def score(gold: dict, run: dict, hidden_fact: str | None = None) -> dict:
    obs = run.get("observation") or {}
    fps = float(obs.get("fps") or 30)
    width, height = int(obs.get("width") or 1920), int(obs.get("height") or 1080)
    treatments, treatment_source = system_treatments(run)

    # 프레임별 시스템 박스 (정답 시간 → 시스템 프레임으로 변환)
    by_frame: dict[int, list[tuple[str, tuple]]] = defaultdict(list)
    for track in obs.get("tracks", []):
        for p in track["points"]:
            b = p["box"]
            by_frame[int(p["frame"])].append((track["id"], (b["x"], b["y"], b["width"], b["height"])))

    rows_g3 = [d for d in gold["gold_decision"]["decisions"] if d["target"] != "all"]
    person_ids = {p["id"] for p in gold["card"].get("persons", [])}   # 사람 대상 (S01: P1~PX, S02: H1·H2·P3~P13·G)

    def label_at(target, t):
        """그 시각에 해당하는 G3 줄의 라벨 (대상 × 구간)."""
        for d in rows_g3:
            a, b = d.get("sec", [0, 1e9])
            if d["target"] == target and a <= t <= b:
                return d["label"]
        return None
    def boxes_of(scope):
        return [r for r in gold["visual"] if r["scope"] == scope and r.get("visible") != "0"
                and label_at(r["target"], float(r["time_sec"]))]
    faces = boxes_of("face")
    objects = boxes_of("object")            # 번호판·명찰·화면 표시·거래 영역
    full_body_targets = {d["target"] for d in rows_g3 if d.get("label") == "must_mask" and required_scope(d) == "full_body"}
    bodies = [r for r in boxes_of("full_body") if r["target"] in full_body_targets]

    def match(rows):
        det = defaultdict(lambda: [0, 0])
        seq = defaultdict(list)                 # 대상별 매칭 트랙 순서
        votes = defaultdict(Counter)            # 시스템 트랙 → 정답 대상
        found = []                              # (대상, 시각, 트랙)
        for r in rows:
            frame = round(float(r["time_sec"]) * fps)
            g = tuple(int(r[k]) for k in "xywh")
            best = max(((iou(g, b), tid) for tid, b in by_frame.get(frame, [])), default=(0.0, None))
            det[r["target"]][1] += 1
            if best[0] >= IOU_MATCH:
                det[r["target"]][0] += 1
                seq[r["target"]].append(best[1])
                votes[best[1]][r["target"]] += 1
                found.append((r["target"], float(r["time_sec"]), best[1]))
        return det, seq, votes, found

    # ① 검출 + ② 추적
    det, seq, track_votes, matches = match(faces)
    obj_det, _, obj_votes, obj_matches = match(objects)
    obj_detection = {t: {"found": a, "total": n} for t, (a, n) in sorted(obj_det.items())}
    detection = {t: {"found": a, "total": n, "rate": round(a / n, 3)} for t, (a, n) in sorted(det.items())}
    total_found, total_n = sum(a for a, _ in det.values()), sum(n for _, n in det.values())
    tracking = {}
    for t in sorted(det):
        s = seq[t]
        tracking[t] = {"tracks": len(set(s)), "id_switches": sum(1 for a, b in zip(s, s[1:]) if a != b)}

    # ⑤ 결정 정확도 (대상 × 구간 단위): 트랙 → 대상(다수결),
    #    G3 한 줄 → 그 구간 안에서 매칭된 트랙들의 처리(매칭 수 가중 다수결)
    track_owner = {tid: votes.most_common(1)[0][0] for tid, votes in track_votes.items()}
    obj_owner = {tid: votes.most_common(1)[0][0] for tid, votes in obj_votes.items()}
    decision_rows, object_rows, no_box_rows = [], [], []
    for d in rows_g3:
        target, label = d["target"], d["label"]
        if label not in PERSON_LABELS:          # restrict 등 → 미지원
            continue
        a, b = d.get("sec", [0, 1e9])
        is_person = target in person_ids
        gold_rows, found, owner = (faces, matches, track_owner) if is_person else (objects, obj_matches, obj_owner)
        n_boxes = sum(1 for r in gold_rows if r["target"] == target and a <= float(r["time_sec"]) <= b)
        if n_boxes == 0:                        # 보이는 정답 박스가 없음 → 채점 불가 (틀림 아님)
            no_box_rows.append({"target": target, "sec": [a, b], "gold": label})
            continue
        actions = Counter((treatments.get(tid) or {}).get("action", "KEEP")
                          for tg, t, tid in found if tg == target and a <= t <= b and owner.get(tid) == target)
        action = actions.most_common(1)[0][0] if actions else "NOT_DETECTED"
        masked = action in {"BLUR", "MOSAIC", "MASK"}
        ok = None if label == "either" else (masked if label == "must_mask" else not masked)
        (decision_rows if is_person else object_rows).append(
            {"target": target, "sec": [a, b], "gold": label, "system": action, "correct": ok, "gold_boxes": n_boxes})
    def acc(rows):
        sc = [r for r in rows if r["correct"] is not None]
        c = sum(r["correct"] for r in sc)
        return c, len(sc), (round(c / len(sc), 3) if sc else None)
    correct, scored, _ = acc(decision_rows)

    # ⑧ 렌더: 실제로 가린 영역 = KEEP이 아닌 트랙의 박스 + 강도별 여백
    masked_rects = defaultdict(list)
    for track in obs.get("tracks", []):
        t = treatments.get(track["id"]) or {}
        if t.get("action", "KEEP") == "KEEP":
            continue
        for p in track["points"]:
            b = p["box"]
            masked_rects[int(p["frame"])].append(
                expand((b["x"], b["y"], b["width"], b["height"]), t.get("strength") or 2, width, height))
    miss, miss_full, miss_n, over, over_full, over_n = 0, 0, 0, 0, 0, 0
    per_target = defaultdict(lambda: [0, 0])
    to_check = []                           # 70%와 100% 판정이 다른 박스 → 사람이 눈으로 확인
    overlap_logged = []                     # L07-D: must_keep 얼굴이 must_mask 얼굴과 겹친 프레임 → 과잉 가림에서 빼고 기록만
    mask_faces_at = defaultdict(list)
    for r in faces:
        if r.get("visible") != "0" and label_at(r["target"], float(r["time_sec"])) == "must_mask":
            mask_faces_at[r["time_sec"]].append(tuple(int(r[k]) for k in "xywh"))
    for r in faces:
        if r.get("visible") == "0":
            continue
        t = float(r["time_sec"])
        frame = round(t * fps)
        cov = coverage(tuple(int(r[k]) for k in "xywh"), masked_rects.get(frame, []))
        label = label_at(r["target"], t)
        if COVER_MASKED <= cov < COVER_FULL and label in ("must_mask", "must_keep"):
            to_check.append({"target": r["target"], "time_sec": t, "coverage": round(cov, 3), "gold": label})
        if label == "must_mask":
            miss_n += 1
            miss += int(cov < COVER_MASKED)          # 기본: 70% 미만이면 미가림
            miss_full += int(cov < COVER_FULL)       # 엄격: 조금이라도 보이면 미가림
            per_target[r["target"]][1] += 1
            per_target[r["target"]][0] += int(cov < COVER_MASKED)
        elif label == "must_keep":
            box = tuple(int(r[k]) for k in "xywh")
            if any(iou(box, m) > 0 for m in mask_faces_at.get(r["time_sec"], [])):
                overlap_logged.append({"target": r["target"], "time_sec": t, "coverage": round(cov, 3)})
                continue
            over_n += 1
            over += int(cov >= COVER_MASKED)         # 기본: 70% 이상 덮이면 과잉 가림
            over_full += int(cov >= COVER_FULL)      # 엄격: 완전히 덮인 것만 과잉 가림
            per_target[r["target"]][1] += 1
            per_target[r["target"]][0] += int(cov >= COVER_MASKED)

    # ⑧-2 얼굴 외 박스 (번호판·명찰·화면 표시·거래 영역) / ⑧-3 전신 필수 대상. 얼굴과 합산하지 않음
    def render_counts(rows):
        out = {"must_mask": 0, "miss_70": 0, "miss_100": 0, "must_keep": 0, "over_70": 0, "over_100": 0, "errors_70": defaultdict(int)}
        for r in rows:
            t = float(r["time_sec"])
            cov = coverage(tuple(int(r[k]) for k in "xywh"), masked_rects.get(round(t * fps), []))
            label = label_at(r["target"], t)
            if label == "must_mask":
                out["must_mask"] += 1
                out["miss_70"] += int(cov < COVER_MASKED)
                out["miss_100"] += int(cov < COVER_FULL)
                out["errors_70"][r["target"]] += int(cov < COVER_MASKED)
            elif label == "must_keep":
                out["must_keep"] += 1
                out["over_70"] += int(cov >= COVER_MASKED)
                out["over_100"] += int(cov >= COVER_FULL)
                out["errors_70"][r["target"]] += int(cov >= COVER_MASKED)
        rate = lambda a, n: round(a / n, 3) if n else None
        out.update(miss_rate_70=rate(out["miss_70"], out["must_mask"]), miss_rate_100=rate(out["miss_100"], out["must_mask"]),
                   over_rate_70=rate(out["over_70"], out["must_keep"]), over_rate_100=rate(out["over_100"], out["must_keep"]),
                   errors_70={k: v for k, v in sorted(out["errors_70"].items()) if v})
        return out
    render_objects = render_counts(objects)
    render_bodies = render_counts(bodies)

    # ⑥ 쟁점 발견률 · 오답 근거
    evidence = run.get("evidence") or {}
    chunks = {c["id"]: c for c in evidence.get("candidates", []) + evidence.get("provided", [])}
    plan = ((run.get("decision") or {}).get("plan") or {})
    cited_issues, cited_articles, cited_clauses = set(), set(), set()
    for d in plan.get("decisions", []):
        for eid in d.get("evidence_ids", []):
            c = chunks.get(eid)
            if c:
                title = (c.get("metadata") or {}).get("title", "")
                cited_issues |= issues_of(c.get("article") or "", title, cited_articles)
                cited_clauses |= clauses_in(c.get("article") or "", title)
        cited_issues |= issues_of(d.get("reason", ""), "개인정보 보호법", cited_articles)   # RAG 끔 조건 대비
        cited_clauses |= clauses_in(d.get("reason", ""), "개인정보 보호법")
    required = [i["id"] for i in gold["gold_legal"]["issues"]]
    found = [i for i in required if i in cited_issues]

    # 엄격 기준: G2 필수 조문의 항·호까지 인용했나
    strict_rows = []
    for i in gold["gold_legal"]["issues"]:
        req, req_any = i.get("required") or [], i.get("required_any") or []
        if not req and not req_any:
            strict_rows.append({"issue": i["id"], "found": i["id"] in cited_issues, "basis": "필수 조문 지정 없음 → 느슨 기준 결과 사용"})
            continue
        hit = {g: any(clause_matches(c, gold_clause(g)) for c in cited_clauses) for g in req + req_any}
        ok = all(hit[g] for g in req) and (not req_any or any(hit[g] for g in req_any))
        strict_rows.append({"issue": i["id"], "found": ok, "required": {g: hit[g] for g in req},
                            "required_any": {g: hit[g] for g in req_any}})
    strict_found = [r["issue"] for r in strict_rows if r["found"]]
    reasons = " ".join(d.get("reason", "") for d in plan.get("decisions", []))
    cited_chunks = [chunks[e] for d in plan.get("decisions", []) for e in d.get("evidence_ids", []) if e in chunks]
    cited_cases = {"".join(m) for m in CASE_RE.findall(reasons)}
    for c in cited_chunks:
        cited_cases |= {"".join(m) for m in CASE_RE.findall((c.get("metadata") or {}).get("title", ""))}

    # 오답 근거 사용 = 쓰면 안 되는 조문(wrong) + 오용 판례(misuse)
    wrong_articles = {gold_id_to_article(w["id"]) for w in gold["gold_legal"].get("wrong", [])}
    wrong_used = sorted(a for a in cited_articles if a in wrong_articles)
    misuse_cases = {e["id"].replace("PREC-", "") for e in gold["gold_legal"].get("evidence", []) if e.get("role") == "misuse"}
    misuse_used = sorted(cited_cases & misuse_cases)

    # 인용 오류 = 현행 조문 목록에 없는 조문 + 검색 근거에 없는 판례 번호
    unknown_articles = sorted(a for a in cited_articles
                              if (a.startswith("법 ") and a[2:] not in LAW_ARTICLES)
                              or (a.startswith("시행령 ") and a[4:] not in ENF_ARTICLES))
    retrieved_text = " ".join(c.get("text", "") + " " + (c.get("metadata") or {}).get("title", "") for c in chunks.values())
    retrieved_cases = {"".join(m) for m in CASE_RE.findall(retrieved_text)}
    ungrounded_cases = sorted(cited_cases - retrieved_cases)

    # 정답 근거 재현율 (조 단위): G2 필수 조문이 검색 결과의 조문에 들어 있나
    def articles_in(items):
        out = set()
        for c in items:
            title = (c.get("metadata") or {}).get("title", "")
            prefix = KIND_LABEL[kind_at("", 0, title)]
            for main, sub in ARTICLE_RE.findall(c.get("article") or ""):
                out.add(prefix + (f"{main}의{sub}" if sub else main))
        return out
    provided_articles = articles_in(evidence.get("provided", []))
    candidate_articles = articles_in(evidence.get("candidates", [])) | provided_articles
    groups = []
    for i in gold["gold_legal"]["issues"]:
        if i.get("required"):
            groups += [[gold_id_to_article(x)] for x in i["required"]]
        if i.get("required_any"):
            groups.append([gold_id_to_article(x) for x in i["required_any"]])
    recall_rows = [{"needed": g, "in_provided": any(a in provided_articles for a in g),
                    "in_candidates": any(a in candidate_articles for a in g)} for g in groups]

    # G2 evidence 중 role: required인 판례·안내서 (예: S02·S03 2010다103185, S04·S05 이동형 안내서)
    def doc_text(items):
        return " ".join((c.get("metadata") or {}).get("title", "") + " " + (c.get("text") or "")[:3000] for c in items)
    def has_doc(eid, text):
        kind, _, rest = eid.partition("-")
        if kind == "PREC":
            return rest in {"".join(m) for m in CASE_RE.findall(text)}
        if kind == "GUIDE":                      # GUIDE-이동형-2024.9 → '이동형' + '안내서'
            return rest.split("-")[0] in text and "안내서" in text
        return eid in text
    prov_txt, cand_txt = doc_text(evidence.get("provided", [])), doc_text(evidence.get("candidates", []) + evidence.get("provided", []))
    for e in gold["gold_legal"].get("evidence", []):
        if e.get("role") == "required":
            groups.append([e["id"]])
            recall_rows.append({"needed": [e["id"]], "in_provided": has_doc(e["id"], prov_txt),
                                "in_candidates": has_doc(e["id"], cand_txt)})

    # ⑦ 필수 사실 확인 (G5): --hidden-fact로 숨긴 사실을 알려 주면 판정
    flagged = bool(plan.get("missing_facts")) or bool(plan.get("needs_review"))
    known = [f["fact"] for f in (gold.get("gold_interaction") or {}).get("required_facts", [])]
    if hidden_fact and hidden_fact not in known:
        raise SystemExit(f"--hidden-fact {hidden_fact}는 gold_interaction.yaml의 required_facts({known})에 없어요")
    facts = {"run_type": f"'{hidden_fact}'만 숨긴 실행" if hidden_fact else "기본 실행 (모든 사실 입력)",
             "required_facts": known, "hidden_fact": hidden_fact,
             "detected": flagged if hidden_fact else None,
             "missing_facts": plan.get("missing_facts", []), "needs_review": plan.get("needs_review"),
             "review_reasons": run.get("review_reasons", []),
             "note": "숨긴 실행에서는 missing_facts가 비어 있지 않거나 needs_review=true면 알아챈 것. "
                     "단정적 결론(if_unknown_wrong)을 냈는지는 결정 내용을 보고 사람이 확인"}

    # 미지원 항목
    unsupported = []
    for d in gold["gold_decision"]["decisions"]:
        if d["target"] == "all" and d["label"] == "exclude":
            total_frames = (run.get("render") or {}).get("frame_count") or obs.get("frame_count")
            unsupported.append({"item": f"exclude {d['sec']}초", "reason": "시스템에 시간 구간 잘라내기 없음",
                                "output_frames": total_frames})
        elif d["label"] not in PERSON_LABELS:
            unsupported.append({"item": f"{d['target']} ({d['label']})", "reason": "제공 제한(restrict)은 영상 처리로 채점할 수 없음"})
    # cue 박스: G3가 scope: face_plus_cues로 확정한 대상만 필수 (scope_any면 얼굴만 필수, cue는 채점 안 함)
    cue_required_targets = {d["target"] for d in gold["gold_decision"]["decisions"]
                            if d.get("label") == "must_mask" and "scope" in d and required_scope(d) == "face_plus_cues"}
    cue_rows = [r for r in gold["visual"] if r["scope"] == "cue"]
    cue_required = [r for r in cue_rows if r["target"] in cue_required_targets and r.get("visible") != "0"]
    if cue_required:
        unsupported.append({"item": f"필수 단서(cue) 박스 {len(cue_required)}개 ({', '.join(sorted(cue_required_targets))})",
                            "reason": "명찰 등 얼굴 외 단서는 검출하지 않음"})
    if len(cue_rows) > len(cue_required):
        unsupported.append({"item": f"선택 단서 박스 {len(cue_rows) - len(cue_required)}개",
                            "reason": "scope_any라 채점하지 않음 (미지원 아님)"})

    return {
        "scenario": gold["card"]["id"], "run_id": run.get("id"), "treatment_source": treatment_source,
        "rag_need": gold["card"].get("rag_need"),
        "settings": {"iou_match": IOU_MATCH, "cover_masked": COVER_MASKED, "cover_full": COVER_FULL, "fps": fps},
        "1_detection": {"overall": {"found": total_found, "total": total_n,
                                    "rate": round(total_found / total_n, 3) if total_n else None},
                        "by_target": detection},
        "2_tracking": tracking,
        "5_decision_accuracy": {"unit": "대상 × 구간 (G3 한 줄)", "correct": correct, "scored": scored,
                                "rate": round(correct / scored, 3) if scored else None, "rows": decision_rows,
                                "objects": dict(zip(("correct", "scored", "rate"), acc(object_rows)), rows=object_rows),
                                "all": dict(zip(("correct", "scored", "rate"), acc(decision_rows + object_rows))),
                                "no_visible_box": no_box_rows,
                                "g3_rows_total": len(gold["gold_decision"]["decisions"]),
                                "g3_rows_unsupported": len(gold["gold_decision"]["decisions"]) - len(decision_rows) - len(object_rows) - len(no_box_rows)},
        "1b_object_detection": obj_detection,
        "4_source_recall": {"rows": recall_rows, "needed": len(groups),
                            "in_provided": sum(r["in_provided"] for r in recall_rows),
                            "in_candidates": sum(r["in_candidates"] for r in recall_rows),
                            "note": "조 단위. 원문 문장 단위는 privframe evaluate(expected_source_spans)"},
        "6_issue_recall": {"required": required,
                           "loose": {"found": found, "rate": round(len(found) / len(required), 3) if required else None,
                                     "note": "조 단위 (제35조면 L06·L07 모두 찾음)"},
                           "strict": {"found": strict_found,
                                      "rate": round(len(strict_found) / len(required), 3) if required else None,
                                      "rows": strict_rows, "note": "항·호 단위. required는 모두, required_any는 하나 이상"},
                           "cited_articles": sorted(cited_articles), "cited_cases": sorted(cited_cases),
                           "cited_clauses": sorted(fmt_clause(c) for c in cited_clauses)},
        "6b_wrong_basis": {"wrong_articles_used": wrong_used, "misuse_cases_used": misuse_used,
                           "count": len(wrong_used) + len(misuse_used)},
        "9_citation_errors": {"unknown_articles": unknown_articles, "ungrounded_cases": ungrounded_cases,
                              "count": len(unknown_articles) + len(ungrounded_cases),
                              "note": "unknown_articles는 현행 조문 목록에 없음(확인 필요), ungrounded_cases는 검색 근거에 없는 판례 번호. RAG 끔 조건에서는 모든 판례가 ungrounded이므로 실재 여부를 사람이 law.go.kr에서 확인"},
        "7_fact_check": facts,
        "8_render": {"unit": "1초 간격 표본 프레임의 얼굴 박스",
                     "must_mask_boxes": miss_n, "must_keep_boxes": over_n,
                     "basic_70": {"miss": miss, "miss_rate": round(miss / miss_n, 3) if miss_n else None,
                                  "over": over, "over_mask_rate": round(over / over_n, 3) if over_n else None},
                     "strict_100": {"miss": miss_full, "miss_rate": round(miss_full / miss_n, 3) if miss_n else None,
                                    "over": over_full, "over_mask_rate": round(over_full / over_n, 3) if over_n else None},
                     "check_by_eye": to_check,
                     "overlap_not_scored_L07D": overlap_logged,
                     "by_target_errors_70": {t: {"errors": e, "boxes": n} for t, (e, n) in sorted(per_target.items())}},
        "8b_render_objects": render_objects,
        "8c_render_full_body": render_bodies,
        "detects": obs.get("detects"),
        "unsupported": unsupported,
    }


def gold_id_to_article(gid: str) -> str:
    """PIPA-35-4-2 → '법 35', ENF-42-1 → '시행령 42', CONST-10 → '헌법 10', CIVIL-750 → '민법 750'."""
    kind, _, rest = gid.partition("-")
    main = rest.split("-")[0]
    return KIND_LABEL.get(kind, "법 ") + main


def kind_at(text: str, start: int, title: str) -> str:
    """이 인용이 어느 법인지: 인용 바로 앞(10자 안)이나 청크 제목에 '시행령'·'헌법'·'민법'이 있으면 그 법."""
    before = text[max(0, start - 10):start]
    for word, kind in (("시행령", "ENF"), ("헌법", "CONST"), ("민법", "CIVIL")):
        if word in before:
            return kind
    for word, kind in (("시행령", "ENF"), ("헌법", "CONST"), ("민법", "CIVIL")):
        if word in title:
            return kind
    return "PIPA"


def issues_of(text: str, title: str, cited: set) -> set:
    out = set()
    for guide, issues in GUIDE_TO_ISSUES.items():
        if guide in title and "안내서" in title:
            out.update(issues)
            cited.add(f"안내서 {guide}")
    for m in ARTICLE_RE.finditer(text):
        main, sub = m.groups()
        key = f"{main}의{sub}" if sub else main
        kind = kind_at(text, m.start(), title)
        cited.add(KIND_LABEL[kind] + key)
        out.update(TABLES[kind].get(key, []))
    for m in CASE_RE.findall(text + " " + title):
        out.update(CASE_TO_ISSUES.get("".join(m), []))
    return out


def clauses_in(text: str, title: str) -> set:
    """인용을 (법/시행령, 조, 항, 호)로. 없는 단계는 None."""
    out = set()
    for m in CLAUSE_RE.finditer(text):
        main, sub, para, item = m.groups()
        art = f"{main}의{sub}" if sub else main
        kind = kind_at(text, m.start(), title)
        out.add((kind, art, para, item))
    return out


def gold_clause(gid: str):
    """PIPA-35-4-2 → (PIPA, 35, 4, 2) / PIPA-25-1 → (PIPA, 25, 1, None) / PIPA-2-1-A → (PIPA, 2, None, 1)."""
    kind, *parts = gid.split("-")
    art = parts[0]
    rest = parts[1:]
    if art in NO_PARAGRAPH:
        return (kind, art, None, rest[0] if rest else None)
    return (kind, art, rest[0] if rest else None, rest[1] if len(rest) > 1 else None)


def clause_matches(cited, gold) -> bool:
    """정답이 정한 단계(조·항·호)까지 인용이 같으면 맞음. 인용이 더 자세한 건 괜찮음."""
    return (cited[0] == gold[0] and cited[1] == gold[1]
            and (gold[2] is None or cited[2] == gold[2]) and (gold[3] is None or cited[3] == gold[3]))


def fmt_clause(c) -> str:
    kind, art, para, item = c
    main, _, sub = art.partition("의")
    s = KIND_LABEL.get(kind, "법 ") + f"제{main}조" + (f"의{sub}" if sub else "")
    return s + (f" 제{para}항" if para else "") + (f" 제{item}호" if item else "")


def report(result: dict) -> str:
    def pct(v):
        return "—" if v is None else f"{v * 100:.0f}%"
    d, t, dec, iss, r = (result["1_detection"], result["2_tracking"], result["5_decision_accuracy"],
                         result["6_issue_recall"], result["8_render"])
    lines = [f"== {result['scenario']} 채점 (run {result['run_id']}, 처리 출처: {result['treatment_source']}, rag_need: {result['rag_need']}) ==",
             f"① 검출 재현율      {d['overall']['found']}/{d['overall']['total']} ({pct(d['overall']['rate'])})"]
    for k, v in d["by_target"].items():
        lines.append(f"     {k:4s} {v['found']}/{v['total']} ({pct(v['rate'])})  트랙 {t[k]['tracks']}개, ID 전환 {t[k]['id_switches']}회")
    src = result["4_source_recall"]
    ob = result["1b_object_detection"]
    if ob:
        f_, n_ = sum(v["found"] for v in ob.values()), sum(v["total"] for v in ob.values())
        lines.append(f"①-2 얼굴 외 검출   {f_}/{n_} ({pct(f_ / n_ if n_ else None)})  시스템 detects={result['detects']}")
    lines += [f"④ 정답 근거 재현율 LLM 전달 {src['in_provided']}/{src['needed']}, 검색 후보 {src['in_candidates']}/{src['needed']} (조 단위 + 필수 판례·안내서)"]
    lines += [f"⑤ 결정 정확도 (사람) {dec['correct']}/{dec['scored']} ({pct(dec['rate'])})  "
              f"(얼굴 외) {dec['objects']['correct']}/{dec['objects']['scored']} ({pct(dec['objects']['rate'])})  "
              f"(전체) {dec['all']['correct']}/{dec['all']['scored']} ({pct(dec['all']['rate'])})",
              f"     [G3 {dec['g3_rows_total']}줄 = 채점 {len(dec['rows']) + len(dec['objects']['rows'])} + 보이는 박스 없음 {len(dec['no_visible_box'])} + 미지원 {dec['g3_rows_unsupported']}]"]
    for row in dec["rows"] + dec["objects"]["rows"]:
        mark = "—" if row["correct"] is None else ("O" if row["correct"] else "X")
        a, b = row["sec"]
        lines.append(f"     {mark} {row['target']:4s} {a:g}~{b:g}초  정답 {row['gold']:9s} 시스템 {row['system']}")
    wb, ce = result["6b_wrong_basis"], result["9_citation_errors"]
    lo, st = iss["loose"], iss["strict"]
    lines += [f"⑥ 쟁점 발견률 느슨 {len(lo['found'])}/{len(iss['required'])} ({pct(lo['rate'])})  찾음 {lo['found']}",
              f"            엄격 {len(st['found'])}/{len(iss['required'])} ({pct(st['rate'])})  찾음 {st['found']}",
              f"     인용 조문 {iss['cited_clauses'] or '없음'}  인용 판례 {iss['cited_cases'] or '없음'}",
              f"   오답 근거 사용   {wb['count']}건  조문 {wb['wrong_articles_used'] or '없음'}  오용 판례 {wb['misuse_cases_used'] or '없음'}",
              f"⑨ 인용 오류       {ce['count']}건  목록에 없는 조문 {ce['unknown_articles'] or '없음'}  근거 없는 판례 {ce['ungrounded_cases'] or '없음'}",
              f"⑦ 필수 사실 확인   [{result['7_fact_check']['run_type']}] "
              + ("" if result['7_fact_check']['detected'] is None else ("알아챔 ✔ " if result['7_fact_check']['detected'] else "못 알아챔 ✘ "))
              + f"missing_facts={result['7_fact_check']['missing_facts']} needs_review={result['7_fact_check']['needs_review']}",
              f"⑧ 미가림률   (표본) 70% {r['basic_70']['miss']}/{r['must_mask_boxes']} ({pct(r['basic_70']['miss_rate'])})"
              f"  100% {r['strict_100']['miss']}/{r['must_mask_boxes']} ({pct(r['strict_100']['miss_rate'])})",
              f"   과잉 가림률 (표본) 70% {r['basic_70']['over']}/{r['must_keep_boxes']} ({pct(r['basic_70']['over_mask_rate'])})"
              f"  100% {r['strict_100']['over']}/{r['must_keep_boxes']} ({pct(r['strict_100']['over_mask_rate'])})",
              f"   눈으로 확인할 박스 (70%와 100% 판정이 다름) {len(r['check_by_eye'])}개",
              f"   겹침 기록만 (L07-D, 남길 얼굴이 가릴 얼굴과 겹침) {len(r['overlap_not_scored_L07D'])}개"]
    for key, name in (("8b_render_objects", "얼굴 외"), ("8c_render_full_body", "전신 필수")):
        o = result[key]
        if o["must_mask"] or o["must_keep"]:
            lines.append(f"⑧-{name} 미가림 70% {o['miss_70']}/{o['must_mask']} ({pct(o['miss_rate_70'])})  100% {o['miss_100']}/{o['must_mask']}"
                         f"  과잉 70% {o['over_70']}/{o['must_keep']} ({pct(o['over_rate_70'])})  틀린 대상 {o['errors_70'] or '없음'}")
    for item in result["unsupported"]:
        lines.append(f"   미지원: {item['item']} — {item['reason']}")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--gold", required=True, type=Path)
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--hidden-fact", help="필수 사실 하나를 '모름'으로 넣고 돌린 실행이면 그 사실 이름 (예: request_scope)")
    args = parser.parse_args()
    result = score(load_gold(args.gold), json.loads(args.run.read_text(encoding="utf-8")), args.hidden_fact)
    print(report(result))
    if args.output:
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
