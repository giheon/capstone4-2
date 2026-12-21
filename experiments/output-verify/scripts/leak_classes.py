"""설계 41 · 0a — 저장된 R01~R04 케이스의 출력 검증 기록을 다시 세고, 재식별 검사(D)가 잡은 노출을 정답 상자로 나눈다.

무료 · 읽기 전용. `data/cases/checkpoints.sqlite`는 읽기 전용으로 열고 정답(evalsets)은 읽기만 한다.

- ① 케이스마다 마지막 검증의 행별 판정, 회차 수, 어느 회차에서든 실패한 행
- ② D 노출마다 노출 중심이 어느 정답 대상의 상자 안에 있는지 (G1 must_mask · G2 must_keep · G3 either · G4 없음).
  노출 상자는 기록에 없으므로, 회차마다 새로 더해진 수리 영역(`repairs`)에서 되살린다: 수리 영역은 노출 상자를
  키운 것이라 중심이 같고, 노출 프레임 ± 여유에 걸려 있다. 마지막 회차의 노출(수리 없이 끝난 것)은 상자가 남지
  않아 `--rescan`으로 저장된 최종 출력을 다시 검사해야 얻는다.
- ③ 원인 설명: 노출 중심이 어느 얼굴 트랙 위에 있는지와 depiction으로 (a)~(e)

    uv run --no-sync python experiments/output-verify/scripts/leak_classes.py
"""
from __future__ import annotations

import argparse
import csv
import glob
import json
import re
import sqlite3
import statistics
from collections import Counter, defaultdict
from pathlib import Path

import yaml
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

ROOT = Path(__file__).resolve().parents[3]
CASES = ROOT / "data" / "cases"
GOLD = ROOT / "evalsets" / "privframe-rag-v1"
OUT = ROOT / "experiments" / "output-verify" / "41-records" / "0a"
DATA = ROOT / "data" / "experiments" / "output-verify" / "0a"  # Git에 올리지 않는 원자료(노출 행 전부)
VIDEOS = {"R01.mp4": "R01", "R02.mp4": "R02", "R03.mp4": "R03", "R04.mp4": "R04"}
SCAN = "모자이크한 대상의 노출"
LABEL_CLASS = {"must_mask": "G1", "must_keep": "G2", "either": "G3"}
PRINTED = {"printed", "screen", "illustration", "printed_or_screen"}
ENLARGE = 1.2  # 계획 §1 0a: 보간한 정답 상자를 20 % 키워 다시 본다
TRACK_REACH = 6  # 노출 프레임에서 이만큼(프레임) 안의 트랙 점을 같은 시점으로 본다

serde = JsonPlusSerializer()


def group(check: str) -> str:
    """검증 행 이름 → 계획의 A · B · C · D · 참고. "처리 영역 재식별"은 ADR-0021(2026-11-21)로 없앤 옛 행이다."""
    if "재식별" in check:
        return "옛 재식별"
    if "노출" in check:
        return "D"
    if "모자이크 적용" in check:
        return "C"
    if "PSNR" in check or "SSIM" in check or "화질" in check:
        return "B"
    if "VMAF" in check:
        return "참고"
    return "A"


# ---------------------------------------------------------------- 기록 읽기


def all_cases() -> list[dict]:
    found = []
    for path in sorted(glob.glob(str(CASES / "*" / "case.json"))):
        case = json.loads(Path(path).read_text(encoding="utf-8"))
        name = (case.get("detail", {}).get("video") or {}).get("filename")
        if name in VIDEOS:
            meta = case.get("meta", {})
            found.append({"id": meta.get("id") or Path(path).parent.name, "video": VIDEOS[name], "profile": meta.get("profileId"),
                          "status": case.get("detail", {}).get("status"), "dir": Path(path).parent})  # fmt: skip
    return found


def writes(db: sqlite3.Connection, thread: str, channel: str) -> list:
    rows = db.execute("select type, value from writes where thread_id=? and channel=? order by checkpoint_id, idx", (thread, channel)).fetchall()
    out = []
    for row in rows:
        try:
            out.append(serde.loads_typed(row))
        except Exception:  # noqa: BLE001 — 옛 형식의 쓰기는 건너뛰고 수를 센다
            out.append(None)
    return out


def latest_value(db: sqlite3.Connection, thread: str, channel: str):
    """쓰기에 없으면(분기 케이스가 물려받은 값) 마지막 체크포인트의 채널 값."""
    row = db.execute("select type, checkpoint from checkpoints where thread_id=? order by checkpoint_id desc limit 1", (thread,)).fetchone()
    if row is None:
        return None
    try:
        return serde.loads_typed(row)["channel_values"].get(channel)
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------- 정답


class Gold:
    def __init__(self, video: str):
        decisions = (yaml.safe_load((GOLD / video / "gold_decision.yaml").read_text(encoding="utf-8")) or {}).get("decisions", [])
        self.labels = {str(d["target"]): str(d["label"]) for d in decisions}
        self.scopes = {str(d["target"]): d.get("scope") for d in decisions}  # must_mask일 때 정답이 요구하는 범위
        self.all: dict[int, list[tuple[str, str, tuple[float, float, float, float]]]] = defaultdict(list)
        with open(GOLD / video / "gold_visual.csv", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                if row.get("visible") != "1" or not row.get("w"):
                    continue
                self.all[int(row["frame"])].append((row["target"], row.get("scope") or "", (float(row["x"]), float(row["y"]), float(row["w"]), float(row["h"]))))
        with_face = {t for rows in self.all.values() for t, scope, _ in rows if scope == "face"}
        # 얼굴 노출은 얼굴 상자와 대조한다. 얼굴 상자가 없는 대상(R02 포스터 ignore, R03 P5 전신)만 그 대상의 상자를 쓴다
        self.face_rows = defaultdict(list, {f: [(t, b) for t, scope, b in rows if scope == "face" or t not in with_face] for f, rows in self.all.items()})
        self.boxes = self.face_rows
        self.frames = sorted(self.all)

    def neighbours(self, frame: int) -> tuple[int | None, int | None]:
        before = [f for f in self.frames if f <= frame]
        after = [f for f in self.frames if f >= frame]
        return (before[-1] if before else None), (after[0] if after else None)

    def hits(self, frame: int | None, point: tuple[float, float], scale: float = 1.0) -> set[str]:
        if frame is None:
            return set()
        return {t for t, box in self.boxes[frame] if inside(point, grow(box, scale))}

    def interpolated(self, frame: int, scale: float) -> list[tuple[str, tuple[float, float, float, float]]]:
        before, after = self.neighbours(frame)
        a = dict(self.boxes[before]) if before is not None else {}
        b = dict(self.boxes[after]) if after is not None else {}
        out = []
        for target in set(a) | set(b):
            if target in a and target in b and after != before:
                r = (frame - before) / (after - before)
                box = tuple(a[target][i] + (b[target][i] - a[target][i]) * r for i in range(4))
            else:
                box = a.get(target) or b.get(target)
            out.append((target, grow(box, scale)))
        return out

    def judge(self, frame: int, box: tuple[float, float, float, float]) -> dict:
        """계획 §1 0a의 규칙. 겹치면 must_mask > must_keep > either 순으로 보수적으로 고른다."""
        point = centre(box)
        before, after = self.neighbours(frame)
        nearest = before if after is None or (before is not None and frame - before <= after - frame) else after
        near, h_before, h_after = self.hits(nearest, point), self.hits(before, point), self.hits(after, point)
        ambiguous = before is not None and after is not None and before != after and h_before != h_after
        method = "정답 프레임"
        targets = near if near and not ambiguous else set()
        if not targets:
            targets = {t for t, b in self.interpolated(frame, ENLARGE) if inside(point, b)}
            method = "보간 판정"
        if targets:
            target = sorted(targets, key=lambda t: ["must_mask", "must_keep", "either"].index(self.labels.get(t, "either")) if self.labels.get(t, "either") in ("must_mask", "must_keep", "either") else 9)[0]
            return {"class": LABEL_CLASS.get(self.labels.get(target, ""), "G?"), "target": target, "method": method, "ambiguous": ambiguous}
        touches = [t for t, b in self.interpolated(frame, ENLARGE) if self.labels.get(t) == "must_mask" and overlap(box, b)]
        if touches:
            return {"class": "G1후보", "target": touches[0], "method": "must_mask 상자에 닿음", "ambiguous": ambiguous}
        return {"class": "G4", "target": "", "method": "정답 상자 밖", "ambiguous": ambiguous}

    def judge_text(self, frame: int, box: tuple[float, float, float, float]) -> dict:
        """글자 노출: 정답이 가리라고 한 범위(must_mask의 scope) 안에 있을 때만 G1이다. 대상의 다른 범위 안(예: 얼굴만
        가리라는 사람의 전신 상자 안의 글자)은 정답이 요구하지 않은 자리다."""
        point = centre(box)
        before, after = self.neighbours(frame)
        nearest = before if after is None or (before is not None and frame - before <= after - frame) else after
        rows = [(t, scope, b) for t, scope, b in self.all.get(nearest, []) if inside(point, grow(b, ENLARGE))]
        required = [t for t, scope, _ in rows if self.labels.get(t) == "must_mask" and (scope == self.scopes.get(t) or (self.scopes.get(t) == "full_body" and scope in ("face", "full_body")))]
        if required:
            return {"class": "G1", "target": required[0], "method": "글자 · 요구 범위 안", "ambiguous": False}
        if rows:
            return {"class": "T-비요구", "target": "/".join(sorted({f"{t}.{scope}" for t, scope, _ in rows})), "method": "글자 · 정답이 요구하지 않은 자리", "ambiguous": False}
        return {"class": "T-정답 밖", "target": "", "method": "글자 · 정답 상자 밖", "ambiguous": False}

    def identity(self, points: list[dict]) -> str:
        """시스템 인물의 트랙 점들이 가장 많이 들어가는 정답 대상."""
        votes = Counter()
        for p in points[:: max(1, len(points) // 40)]:
            before, after = self.neighbours(int(p["f"]))
            nearest = before if after is None or (before is not None and p["f"] - before <= after - p["f"]) else after
            for t in self.hits(nearest, centre(p["box"])):
                votes[t] += 1
        return votes.most_common(1)[0][0] if votes else "-"


def grow(box, scale):
    x, y, w, h = box
    return (x + w / 2 - w * scale / 2, y + h / 2 - h * scale / 2, w * scale, h * scale)


def centre(box):
    return (box[0] + box[2] / 2, box[1] + box[3] / 2)


def inside(point, box):
    return box[0] <= point[0] <= box[0] + box[2] and box[1] <= point[1] <= box[1] + box[3]


def overlap(a, b):
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


# ---------------------------------------------------------------- 노출 되살리기


SIM = re.compile(r"([^,:·]+?) 얼굴 \(유사도 ([0-9.]+)\)")


def similarities(note: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for m in SIM.finditer(note or ""):
        label = m.group(1).strip()
        label = label.split(": ")[-1]
        out[label] = max(out.get(label, 0.0), float(m.group(2)))
    return out


def scan_row(rows) -> dict | None:
    return next((r for r in rows or [] if str(r.get("check", "")).startswith(SCAN)), None)


def rebuilt(previous: dict, current: dict) -> list[dict]:
    """한 회차에 새로 더해진 수리 영역을 (결정, 상자)로 묶어 노출 하나씩으로 돌린다."""
    before = {(int(f), tuple(map(float, r[:4])), r[5]) for f, items in (previous or {}).items() for r in items}
    groups: dict[tuple, list[int]] = defaultdict(list)
    for f, items in (current or {}).items():
        for r in items:
            key = (int(f), tuple(map(float, r[:4])), r[5])
            if key not in before:
                groups[(key[1], key[2])].append(int(f))
    found = []
    for (box, ref), frames in groups.items():
        frames.sort()
        runs, run = [], [frames[0]]
        for f in frames[1:]:
            if f == run[-1] + 1:
                run.append(f)
            else:
                runs.append(run)
                run = [f]
        runs.append(run)
        for run in runs:
            found.append({"box": box, "ref": ref, "first": run[0], "last": run[-1]})
    return found


def place_frames(found: list[dict], count: int) -> None:
    """노출 프레임 추정: 잘리지 않은 구간의 가운데. 영상 끝에서 잘린 구간은 다른 구간의 반폭으로 되짚는다."""
    halves = [(x["last"] - x["first"]) / 2 for x in found if x["first"] > 0 and x["last"] < count - 1]
    half = round(statistics.median(halves)) if halves else 0
    for x in found:
        if x["first"] == 0 and x["last"] < count - 1:
            x["frame"] = max(0, x["last"] - half)
        elif x["last"] >= count - 1 and x["first"] > 0:
            x["frame"] = min(count - 1, x["first"] + half)
        else:
            x["frame"] = (x["first"] + x["last"]) // 2


def track_class(understanding: dict, person: str | None, frame: int, box) -> tuple[str, str, str | None, str | None]:
    """(분류, 트랙 주인, 가린 인물의 depiction, 주인의 depiction)."""
    persons = {p["id"]: p for p in understanding.get("persons", [])}
    owner_of = {t: p["id"] for p in understanding.get("persons", []) for t in p.get("face_tracks", [])}
    depiction = {pid: (p.get("attributes") or {}).get("depiction") for pid, p in persons.items()}
    point = centre(box)
    best = None
    for track in understanding.get("tracks", []):
        if track.get("kind") != "face":
            continue
        near = [p for p in track.get("points", []) if abs(int(p["f"]) - frame) <= TRACK_REACH]
        if not near:
            continue
        p = min(near, key=lambda q: abs(int(q["f"]) - frame))
        if inside(point, grow(p["box"], ENLARGE)):
            gap = abs(int(p["f"]) - frame)
            if best is None or gap < best[0]:
                best = (gap, track["id"])
    mine = depiction.get(person) if person else None
    if best is None:
        return "(d) 트랙 밖", "", mine, None
    owner = owner_of.get(best[1], "")
    theirs = depiction.get(owner)
    if owner == person:
        return "(c) 가린 인물 자신의 트랙", owner, mine, theirs
    if mine == "present" and theirs in PRINTED:
        return "(a) 실제 인물 기준 × 인쇄물 트랙", owner, mine, theirs
    if mine in PRINTED and theirs in PRINTED:
        return "(b) 인쇄물 그룹끼리", owner, mine, theirs
    return "(e) 그 밖의 조합", owner, mine, theirs


# ---------------------------------------------------------------- 실행


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(f"file:{CASES / 'checkpoints.sqlite'}?mode=ro", uri=True)
    golds = {v: Gold(v) for v in VIDEOS.values()}
    tally_rows, leak_rows, text_rows, boxless = [], [], [], []
    names = Counter()
    for case in all_cases():
        cid = case["id"]
        rounds = [r for r in writes(db, cid, "verification") if r]
        if not rounds:
            continue
        final = rounds[-1]
        failed_any = {group(r["check"]) for rows in rounds for r in rows if r.get("verdict") == "fail"}
        for row in final:
            names[row["check"]] += 1
            tally_rows.append({"case": cid, "video": case["video"], "profile": case["profile"], "status": case["status"], "rounds": len(rounds),
                               "group": group(row["check"]), "check": row["check"], "verdict": row.get("verdict"),
                               "failedAnyRound": group(row["check"]) in failed_any and row.get("verdict") != "fail"})  # fmt: skip
        for i, rows in enumerate(rounds):
            scan = scan_row(rows)
            if scan and "판독됨" in (scan.get("note") or "") and scan.get("verdict") == "fail":
                text_rows.append({"case": cid, "video": case["video"], "round": i, "note": scan.get("note")})
        repairs = [r for r in writes(db, cid, "repairs") if r is not None]
        last_scan = scan_row(final)
        if last_scan and last_scan.get("verdict") == "fail":
            boxless.append({"case": cid, "video": case["video"], "round": len(rounds) - 1, "note": last_scan.get("note")})
        if not repairs:
            continue
        plans = [p for p in writes(db, cid, "plan") if p]
        plan = plans[-1] if plans else latest_value(db, cid, "plan")
        decisions = {d["id"]: d for d in (plan or {}).get("decisions", [])}
        path = case["dir"] / "understanding.json"
        understanding = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else (latest_value(db, cid, "understanding") or {})
        tracks = {t["id"]: t for t in understanding.get("tracks", [])}
        count = int(json.loads((case["dir"] / "case.json").read_text(encoding="utf-8"))["detail"]["video"].get("frameCount") or 0)
        gold = golds[case["video"]]
        previous: dict = {}
        for i, current in enumerate(repairs):
            found = rebuilt(previous, current)
            place_frames(found, count)
            sims = similarities((scan_row(rounds[i]) or {}).get("note", "")) if i < len(rounds) else {}
            for x in found:
                decision = decisions.get(x["ref"], {})
                person = decision.get("targetId")
                label = decision.get("targetLabel", x["ref"])
                owner_points = [p for t in next((pp.get("face_tracks", []) for pp in understanding.get("persons", []) if pp["id"] == person), []) for p in tracks.get(t, {}).get("points", [])]
                is_text = not str(person or "").startswith("person")
                judged = gold.judge_text(x["frame"], x["box"]) if is_text else gold.judge(x["frame"], x["box"])
                kind, owner, mine, theirs = track_class(understanding, person, x["frame"], x["box"])
                leak_rows.append({"case": cid, "video": case["video"], "profile": case["profile"], "status": case["status"], "round": i,
                                  "frame": x["frame"], "ref": x["ref"], "maskedLabel": label, "maskedPerson": person,
                                  "maskedGold": gold.identity(owner_points) if owner_points else "-", "maskedDepiction": mine,
                                  "similarityMax": sims.get(label, ""), "box": [round(v, 1) for v in x["box"]],
                                  "goldClass": judged["class"], "goldTarget": judged["target"], "goldMethod": judged["method"], "ambiguous": judged["ambiguous"],
                                  "trackClass": kind, "trackOwner": owner, "ownerDepiction": theirs})  # fmt: skip
            previous = current
    write_csv(OUT / "tally.csv", tally_rows)
    DATA.mkdir(parents=True, exist_ok=True)
    write_csv(DATA / "leaks.csv", leak_rows)
    write_csv(OUT / "text_leaks.csv", text_rows)
    write_csv(OUT / "final_round_leaks.csv", boxless)
    summary(tally_rows, leak_rows, text_rows, boxless, names)


def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def summary(tally, leaks, texts, boxless, names) -> None:
    cases = {(r["case"], r["video"]) for r in tally}
    by_video = Counter(v for _, v in cases)
    lines = ["# 0a 결과 — 저장된 R01~R04 케이스의 출력 검증 기록", "", f"케이스 {len(cases)}개 (" + ", ".join(f"{v} {n}" for v, n in sorted(by_video.items())) + ")", ""]
    lines += ["## ① 마지막 검증의 행별 판정 (케이스 수)", "", "| 영상 | 묶음 | pass | fail | info | 앞 회차에서만 실패 |", "|---|---|---:|---:|---:|---:|"]
    agg = defaultdict(Counter)
    for r in tally:
        agg[(r["video"], r["group"])][r["verdict"]] += 1
        if r["failedAnyRound"]:
            agg[(r["video"], r["group"])]["earlier"] += 1
    for (video, grp), c in sorted(agg.items()):
        lines.append(f"| {video} | {grp} | {c['pass']} | {c['fail']} | {c['info']} | {c['earlier']} |")
    lines += ["", "검증 행 이름: " + " · ".join(f"{k} ({v})" for k, v in names.most_common()), ""]
    lines += ["## ② D 노출의 정답 기준 판정 (수리 영역에서 되살린 노출, 마지막 회차 제외)", ""]
    lines += [f"노출 {len(leaks)}건 · 케이스 {len({line_['case'] for line_ in leaks})}개", "", "| 분류 | 노출 수 | 케이스 수 | 판정 방법 |", "|---|---:|---:|---|"]
    for cls in ("G1", "G1후보", "G2", "G3", "G4", "G?", "T-비요구", "T-정답 밖"):
        rows = [line_ for line_ in leaks if line_["goldClass"] == cls]
        if rows:
            how = Counter(line_["goldMethod"] for line_ in rows)
            lines.append(f"| {cls} | {len(rows)} | {len({line_['case'] for line_ in rows})} | " + ", ".join(f"{k} {v}" for k, v in how.items()) + " |")
    lines += ["", "모호(앞뒤 정답 프레임이 엇갈림) " + str(sum(1 for line_ in leaks if line_["ambiguous"])) + "건", ""]
    lines += ["| 가린 대상(정답) → 노출 대상(정답) | 노출 수 |", "|---|---:|"]
    for (a, b), n in Counter((line_["maskedGold"], line_["goldTarget"] or "-") for line_ in leaks).most_common():
        lines.append(f"| {a} → {b} | {n} |")
    lines += ["", "## ③ 원인 설명 (트랙 기준)", "", "| 트랙 분류 | 노출 수 | G1 | G1후보 | G2 | G3 | G4 |", "|---|---:|---:|---:|---:|---:|---:|"]
    for kind, n in Counter(line_["trackClass"] for line_ in leaks).most_common():
        c = Counter(line_["goldClass"] for line_ in leaks if line_["trackClass"] == kind)
        lines.append(f"| {kind} | {n} | {c['G1']} | {c['G1후보']} | {c['G2']} | {c['G3']} | {c['G4']} |")
    lines += ["", "## 글자 검사(OCR) 노출", "", f"{len(texts)}건 (회차 기준)", ""]
    lines += ["## 마지막 회차의 노출 (상자 없음)", "", f"{len(boxless)}케이스. 수리 없이 끝나 상자가 기록에 없다. 저장된 최종 출력을 다시 검사해야 분류할 수 있다.", ""]
    (OUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
