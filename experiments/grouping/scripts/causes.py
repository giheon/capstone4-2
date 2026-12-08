"""Why each real person that is split across person groups was not put together (registered videos, frozen v3 tracks).

Diagnosis only (plan §10, stage 0): nothing here sets or tunes a number, and the registered videos are never used to
choose one. For every pair of groups that hold the same real person it records which kind of evidence the plan
relies on exists between them, and what stands in the way. Every criterion used is one the code already has
(`_body_anchors`, `same_body`, `distinct_pairs`, SAME_BODY_IOU, SPLIT/MERGE_SIMILARITY, MAX_GAP_S) or the plan's
3 s window for rule 3.

Positions are raw image coordinates: there is no camera compensation yet, so "same place" is under-counted where the
camera moves. The numbers are upper bounds of what each rule could reach if every candidate were confirmed.

    uv run python experiments/grouping/scripts/causes.py
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

import cv2
import numpy as np

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "pyproject.toml").exists())
sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(ROOT / "experiments/yolo-api/local_tracking"))

import metrics  # noqa: E402
from inputs import IDS, profile, read, write  # noqa: E402
from v3_study import inputs  # noqa: E402
from privframe.core.contracts import IdentityAmbiguity, PersonGroup, Track  # noqa: E402
from privframe.core.video.analysis.person import identity  # noqa: E402
from privframe.core.video.tracking.common import centre, iou  # noqa: E402
from privframe.core.video.tracking.local_tracking import MAX_GAP_S  # noqa: E402

FROZEN = ROOT / "data/experiments/video/local-tracking-v3-20261204"
OUT = ROOT / "experiments/grouping/stage0/causes"
PUBLIC = ROOT / "data/experiments/grouping/public/capture"
CALIBRATION = ("MOT17-02", "MOT17-05", "MOT17-10", "MOT17-13")  # public_data.CALIBRATION; held-out sequences are not read here
PROFILE = "service-yolo-local-v3"
MOVING_WINDOW_S = 3.0  # plan §4.2 rule 3: the longest gap a moving fragment may be handed over


def sibling(a: Track, b: Track) -> bool:
    """`b` continues a chain the v3 tracker cut on purpose right after `a` (plan §4.3)."""
    return (a.kind == b.kind and a.segment == b.segment and a.frame_limits is not None and b.frame_limits is not None
            and a.points[-1].f == a.frame_limits[1] and b.points[0].f == b.frame_limits[0]
            and 0 < b.points[0].t - a.points[-1].t <= MAX_GAP_S)


def labels(rows: list[dict]) -> tuple[dict[str, str], dict[str, int], dict[str, float]]:
    """track -> the real person most of its matched boxes belong to, how many boxes, and their share."""
    votes: dict[str, Counter] = defaultdict(Counter)
    for row in rows:
        if row["individual"] and row["kind"] in ("face", "person") and row["one_to_one_track"]:
            votes[row["one_to_one_track"]][row["target"]] += 1
    truth = {t: min(c, key=lambda k: (-c[k], k)) for t, c in votes.items()}
    return truth, {t: c.total() for t, c in votes.items()}, {t: max(c.values()) / c.total() for t, c in votes.items()}


def together(a: Track, b: Track) -> dict | None:
    """Frames where both tracks have a box: how many, how many clearly apart (IoU < 0.2, as `distinct_pairs`), mean IoU."""
    boxes_b = {p.f: p.box for p in b.points}
    overlaps = [iou(p.box, boxes_b[p.f]) for p in a.points if p.f in boxes_b]
    if not overlaps:
        return None
    return {"frames": len(overlaps), "apart": sum(v < 0.2 for v in overlaps), "mean_iou": round(float(np.mean(overlaps)), 3)}


def handover(a: Track, b: Track) -> dict | None:
    """Two tracks that do not share time, earlier one first: the gap and how their boxes meet (raw image coordinates)."""
    first, second = (a, b) if a.points[-1].t < b.points[0].t else (b, a)
    if not first.points[-1].t < second.points[0].t:
        return None
    last, start = first.points[-1], second.points[0]
    recent = [p for p in first.points if last.t - p.t <= 0.5]
    (x0, y0), (x1, y1) = centre(recent[0].box), centre(last.box)
    (cx, cy), size = centre(start.box), max(1.0, (last.box[3] + start.box[3]) / 2)
    return {
        "from": first.id, "to": second.id, "gap_s": round(start.t - last.t, 2), "iou": round(iou(last.box, start.box), 3),
        "centre_jump_in_box_heights": round(float(np.hypot(cx - x1, cy - y1)) / size, 2),
        "moved_in_last_half_second_in_box_heights": round(float(np.hypot(x1 - x0, y1 - y0)) / max(1.0, last.box[3]), 2),
        "same_segment": first.segment == second.segment,
    }


def relation(a, b, by_id, anchors, votes, apart, features, asked) -> dict:
    """Everything known between two person groups."""
    faces = {g.id: [by_id[t] for t in g.face_tracks] for g in (a, b)}
    bodies = {g.id: [by_id[t] for t in g.body_tracks] for g in (a, b)}
    row: dict = {"a": a.id, "b": b.id, "kinds": ["+".join(k for k, v in (("face", faces[g.id]), ("body", bodies[g.id])) if v) for g in (a, b)]}
    # rule 1: a face of one group repeatedly seen at the head of a body of the other
    row["anchor"] = [{"face": f.id, "body": t.id, "frames": votes[f.id][t.id]}
                     for x, y in ((a, b), (b, a)) for f in faces[x.id] for t in bodies[y.id] if t.id in anchors.get(f.id, ())]
    row["weak_anchor"] = [{"face": f.id, "body": t.id, "frames": votes[f.id][t.id]}
                          for x, y in ((a, b), (b, a)) for f in faces[x.id] for t in bodies[y.id]
                          if votes.get(f.id, {}).get(t.id) and t.id not in anchors.get(f.id, ())]
    row["same_body"] = [[x.id, y.id] for x in bodies[a.id] for y in bodies[b.id] if identity.same_body(x, y)]
    # same kind at the same time
    seen, cuts, gaps = [], [], []
    for kind in (faces, bodies):
        for x in kind[a.id]:
            for y in kind[b.id]:
                shared = together(x, y)
                if shared:
                    seen.append({"tracks": [x.id, y.id], "kind": x.kind, **shared})
                if sibling(x, y) or sibling(y, x):
                    cuts.append([x.id, y.id])
                gap = handover(x, y)
                if gap:
                    gaps.append({"kind": x.kind, **gap})
    row["same_time"] = sorted(seen, key=lambda s: -s["frames"])[:3]
    row["apart_at_same_time"] = any(s["apart"] >= 2 for s in seen) or identity._incompatible(a.body_tracks, b.body_tracks, apart)
    row["coincide_at_same_time"] = any(s["mean_iou"] >= identity.SAME_BODY_IOU for s in seen)
    row["cut_siblings"] = cuts
    row["closest_handover"] = min(gaps, key=lambda g: (g["gap_s"], g["from"], g["to"]), default=None)
    row["same_segment"] = bool({t.segment for t in faces[a.id] + bodies[a.id]} & {t.segment for t in faces[b.id] + bodies[b.id]})
    known = [float(features[x.id] @ features[y.id]) for x in faces[a.id] for y in faces[b.id] if x.id in features and y.id in features]
    row["face_similarity"] = round(float(np.mean(known)), 3) if known else None
    row["faces_with_feature"] = [sum(f.id in features for f in faces[g.id]) for g in (a, b)]
    row["asked"] = frozenset((a.id, b.id)) in asked

    blocks, evidence = [], []
    if not row["same_segment"]:
        blocks.append("다른 컷")
    if cuts:
        blocks.append("v3가 자른 조각")
    if row["apart_at_same_time"]:
        blocks.append("같은 때 다른 자리")
    if row["face_similarity"] is not None and row["face_similarity"] < identity.SPLIT_SIMILARITY:
        blocks.append("얼굴 유사도 0.30 미만")
    if row["anchor"]:
        evidence.append("① 얼굴–몸 연결")
    if row["same_body"]:
        evidence.append("① 몸 겹침(same_body)")
    gap = row["closest_handover"]
    if gap and gap["same_segment"] and gap["iou"] >= identity.SAME_BODY_IOU:
        evidence.append("② 제자리 후보(보정 전)")
    elif gap and gap["same_segment"] and gap["gap_s"] <= MOVING_WINDOW_S:
        evidence.append("③ 짧은 틈 후보")
    row["blocks"], row["evidence"] = blocks, evidence
    if blocks:
        row["why"] = blocks[0]
    elif evidence:
        row["why"] = evidence[0]
    elif row["coincide_at_same_time"]:
        row["why"] = "같은 때 같은 자리인데 연결 근거 없음"
    elif gap is None:
        row["why"] = "종류가 달라 이어 볼 조각 없음" if not seen else "같은 때 애매하게 겹침"
    elif not gap["same_segment"]:
        row["why"] = "다른 컷"
    else:
        row["why"] = f"긴 틈(> {MOVING_WINDOW_S:g}초)·자리 다름(보정 전)"
    if row["face_similarity"] is None and all(faces[g.id] for g in (a, b)):
        row["face_note"] = "얼굴 특징 없음"
    elif row["face_similarity"] is not None:
        value = row["face_similarity"]
        row["face_note"] = ("유사도 0.50 이상" if value >= identity.MERGE_SIMILARITY else "유사도 0.30–0.50" if value >= identity.SPLIT_SIMILARITY else "유사도 0.30 미만")
    return row


def components(nodes: list[str], edges: list[tuple[str, str]]) -> list[list[str]]:
    parent = {n: n for n in nodes}

    def root(n: str) -> str:
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n

    for x, y in edges:
        parent[root(y)] = root(x)
    out: dict[str, list[str]] = defaultdict(list)
    for n in nodes:
        out[root(n)].append(n)
    return list(out.values())


def registered(name: str):
    """A registered video: frozen v3 tracks and groups, truth from the frozen gold matches."""
    asset, _, _, _, _ = inputs(name, FROZEN)
    frozen = FROZEN / "videos" / name / "v3"
    tracks = [Track.model_validate(row) for row in read(frozen / "tracks.json")]
    return asset, tracks, read(frozen / "persons.json"), labels(read(frozen / "matches.json")["rows"])


def public(name: str):
    """A public calibration sequence captured by public_data.py: truth from the dataset's identities."""
    from privframe.core.contracts import VideoAsset

    capture = PUBLIC / name
    matched = {t: row for t, row in read(capture / "truth.json").items() if row["identity"] is not None}
    truth = {t: row["identity"] for t, row in matched.items()}
    return (VideoAsset.model_validate(read(capture / "asset.json")), [Track.model_validate(row) for row in read(capture / "tracks.json")],
            read(capture / "persons.json"), (truth, {t: row["matched"] for t, row in matched.items()}, {t: row["share"] for t, row in matched.items()}))


def study(name: str, source=registered) -> dict:
    asset, tracks, saved, (truth, weight, purity) = source(name)
    chosen = profile(PROFILE)
    faces, bodies = [t for t in tracks if t.kind == "face"], [t for t in tracks if t.kind == "person"]
    by_id = {t.id: t for t in tracks}
    features = identity.embed_faces(asset, faces, chosen) if faces else {}
    # The table describes the frozen groups. Grouping is run again only to report whether it still gives them: the
    # face features of very small faces are not repeatable (see ../README.md), so on S02 it may not.
    again, asked_again = identity.group_identities(asset, tracks, chosen, embed=lambda *_: features)
    then = {frozenset((q["a"], q["b"])): q["similarity"] for q in saved["ambiguities"]}
    now = {frozenset((q.a, q.b)): q.similarity for q in asked_again}
    replay = {"groups": [p.model_dump(mode="json") for p in again] == saved["persons"], "question_pairs": then.keys() == now.keys(),
              "largest_similarity_difference": round(max((abs(then[k] - now[k]) for k in then.keys() & now.keys()), default=0.0), 4)}
    people = [PersonGroup.model_validate(row) for row in saved["persons"]]
    ambiguities = [IdentityAmbiguity.model_validate(row) for row in saved["ambiguities"]]
    anchors, apart, votes = identity._body_anchors(faces, bodies, part_context=True)
    asked = {frozenset((q.a, q.b)) for q in ambiguities}
    groups = [frozenset(p.face_tracks + p.body_tracks) for p in people]

    spread: dict[str, list] = defaultdict(list)
    for person in people:
        for who in sorted({truth[t] for t in person.face_tracks + person.body_tracks if t in truth}):
            spread[who].append(person)
    # groups with no matched gold box: what the rules would try on them cannot be checked against gold
    unlabelled = [p for p in people if not any(t in truth for t in p.face_tracks + p.body_tracks)]
    unchecked = Counter()
    for a, b in combinations(people, 2):
        if a in unlabelled or b in unlabelled:
            row = relation(a, b, by_id, anchors, votes, apart, features, asked)
            if row["evidence"] and not row["blocks"]:
                unchecked[row["evidence"][0]] += 1
    persons, pairs = [], []
    for who, held in sorted(spread.items()):
        if len(held) < 2:
            continue
        found = [relation(a, b, by_id, anchors, votes, apart, features, asked) for a, b in combinations(held, 2)]
        for row in found:
            row["person"] = who
        pairs += found
        ids = [g.id for g in held]
        free = [r for r in found if not r["blocks"]]
        levels = {}
        for label, wanted in (("①", ("①",)), ("①②", ("①", "②")), ("①②③", ("①", "②", "③"))):
            edges = [(r["a"], r["b"]) for r in free if any(e.startswith(wanted) for e in r["evidence"])]
            levels[label] = components(ids, edges)
        final = {g: i for i, part in enumerate(levels["①②③"]) for g in part}
        persons.append({
            "person": who, "groups": ids,
            "tracks": {g.id: [f"{t}({truth.get(t, '?')}{'' if purity.get(t, 1) == 1 else f' {purity[t]:.0%}'})" for t in g.face_tracks + g.body_tracks] for g in held},
            "groups_after": {label: len(parts) for label, parts in levels.items()},
            "left_apart_because": dict(Counter(r["why"] for r in found if final[r["a"]] != final[r["b"]])),
        })
    return {
        "video": name, "profile": PROFILE, "replay": replay,
        "tracks": dict(Counter(t.kind for t in tracks)), "cut_pieces": sum(t.frame_limits is not None for t in tracks),
        "faces_with_feature": [len(features), len(faces)],
        "labelled_tracks": [len(truth), len(faces) + len(bodies)], "tracks_showing_two_people": sorted(t for t, p in purity.items() if p < 1),
        "questions": len(ambiguities), "state": metrics.state(groups, truth),
        "described": metrics.described(groups, truth, weight),
        "persons": persons, "pairs": pairs,
        "unlabelled_groups": [p.id for p in unlabelled], "candidate_links_gold_cannot_check": dict(unchecked),
    }


HEADS = {
    "registered": ["# 등록 8편: 쪼개진 인물의 건별 원인 (진단 전용)", "",
                   "고정된 v3 추적 결과와 그때의 인물 묶음(`data/experiments/video/local-tracking-v3-20261204`)을 그대로 읽어 분석했다.",
                   "\"재현 일치\"는 지금 코드로 묶기를 다시 돌렸을 때 그 묶음과 질문 쌍이 똑같이 나오는지다(얼굴 유사도 칸만 이번 실행의 특징으로 계산했다).",
                   "이 표로 숫자를 정하지 않는다. 위치는 카메라 보정 전 좌표라서 카메라가 움직이는 영상의 \"제자리\"는 실제보다 적게 잡힌다."],
    "public": ["# 공개 조정용 4편(MOT17): 통합 전 상태와 쪼개진 인물의 원인", "",
               "`public_data.py`가 실제 1차 단계(공용 YOLO 서버 → 로컬 추적 v3 → 현재 인물 묶기)로 만든 결과를 데이터셋의 정답 id와 맞춰 분석했다.",
               "조정용 데이터이므로 이후 단계에서 숫자를 정하는 데 쓴다. held-out 3편(MOT17-04·09·11)은 여기서 읽지 않는다.",
               "위치는 카메라 보정 전 좌표다(MOT17-05·10·13은 카메라가 움직인다)."],
}


def report(results: list[dict], kind: str = "registered") -> str:
    lines = [*HEADS[kind],
             "\"묶음 수\" 뒤의 세 칸은 **후보가 모두 확인된다고 가정한 상한**이다(막는 조건이 있는 쌍은 뺐다).", "",
             "## 영상별 현재 상태", "",
             "| 영상 | 묶음 | 정답과 맞춘 실제 인물 | 쪼개진 인물 | 실제 인물당 묶음 | 잘못 묶인 쌍 | 섞인 묶음 | 질문 | VLM 앞 6칸: 중복 / 서로 다른 인물 / 정답 없음 | 두 인물이 섞인 트랙 | 재현 일치 |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        s, d = r["state"], r["described"]
        lines.append(f"| {r['video']} | {s['groups']} | {s['real_objects']} | {s['split_objects']} | {s['groups_per_object'] or '–'} | {s['wrong_pairs']} | "
                     f"{s['mixed_groups']} | {r['questions']} | {d['repeats']} / {d['distinct']} / {d['unlabelled']} | {len(r['tracks_showing_two_people'])} / {r['labelled_tracks'][0]} | {'예' if r['replay']['groups'] and r['replay']['question_pairs'] else '**아니오**'} |")
    lines += ["", "## 쪼개진 인물별", "",
              "| 영상 | 인물 | 묶음 수 | ①까지 | ①②까지 | ①②③까지 | 끝까지 남는 쌍의 이유 (쌍 수) |", "|---|---|---|---|---|---|---|"]
    for r in results:
        for p in r["persons"]:
            why = ", ".join(f"{k} {v}" for k, v in sorted(p["left_apart_because"].items(), key=lambda kv: -kv[1])) or "–"
            after = p["groups_after"]
            lines.append(f"| {r['video']} | {p['person']} | {len(p['groups'])} | {after['①']} | {after['①②']} | {after['①②③']} | {why} |")
    total = Counter()
    for r in results:
        for row in r["pairs"]:
            total[row["why"]] += 1
    lines += ["", "## 같은 인물인 묶음 쌍 전체의 분류", "", "| 분류 (막는 조건이 있으면 그것이 먼저) | 쌍 수 |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in sorted(total.items(), key=lambda kv: -kv[1])]
    faces = Counter(row.get("face_note", "한쪽 이상 얼굴 없음") for r in results for row in r["pairs"])
    lines += ["", "## 같은 인물인 묶음 쌍의 얼굴 유사도", "", "| 구분 | 쌍 수 |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in sorted(faces.items(), key=lambda kv: -kv[1])]
    lines += ["", "## gold로 확인할 수 없는 연결 후보", "",
              "정답 상자와 맞춰지지 않은 묶음(행인, 포스터 얼굴 등)이 낀 쌍 가운데, 막는 조건이 없고 근거 후보가 있는 쌍 수.",
              "이 영상들에서 이런 병합이 일어나면 맞는지 틀리는지 gold로는 알 수 없다(\"판정 불가\").", "",
              "| 영상 | 정답 없는 묶음 / 전체 | ① 얼굴–몸 연결 | ① 몸 겹침 | ② 제자리 후보 | ③ 짧은 틈 후보 |", "|---|---|---|---|---|---|"]
    for r in results:
        c = r["candidate_links_gold_cannot_check"]
        lines.append(f"| {r['video']} | {len(r['unlabelled_groups'])} / {r['state']['groups']} | {c.get('① 얼굴–몸 연결', 0)} | {c.get('① 몸 겹침(same_body)', 0)} | "
                     f"{c.get('② 제자리 후보(보정 전)', 0)} | {c.get('③ 짧은 틈 후보', 0)} |")
    lines += ["", "쌍별 원자료: 같은 폴더의 `<영상>.json` (`pairs`)."]
    return "\n".join(lines) + "\n"


def anchor_links(name: str) -> dict:
    """How many face-body anchor links a calibration sequence has: the sample a check of rule 1's evidence could use.
    Counts only. Whether the two tracks show the same person is not looked at here."""
    _, tracks, _, (truth, _, _) = public(name)
    faces, bodies = [t for t in tracks if t.kind == "face"], [t for t in tracks if t.kind == "person"]
    anchors, _, _ = identity._body_anchors(faces, bodies, part_context=True)
    links = [(face, body) for face, held in anchors.items() for body in held]
    return {"video": name, "face_tracks": len(faces), "faces_with_an_anchor": len(anchors), "links": len(links),
            "links_with_truth_on_both_tracks": sum(face in truth and body in truth for face, body in links),
            "bodies_anchoring_two_or_more_faces": sum(n > 1 for n in Counter(body for _, body in links).values())}


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("--public", action="store_true", help="the public calibration sequences instead of the registered videos")
    cli.add_argument("--anchor-links", action="store_true", help="only count the face-body anchor links of the calibration sequences")
    args = cli.parse_args()
    cv2.setNumThreads(1)
    if args.anchor_links:
        write(OUT.parent / "public/causes/anchor-links.json", [anchor_links(name) for name in CALIBRATION])
        return
    names, source, out = (CALIBRATION, public, OUT.parent / "public/causes") if args.public else (IDS, registered, OUT)
    out.mkdir(parents=True, exist_ok=True)
    results = []
    for name in names:
        result = study(name, source)
        write(out / f"{name}.json", result)
        results.append(result)
        print(name, result["state"], "replay", result["replay"], flush=True)
    (out / "README.md").write_text(report(results, "public" if args.public else "registered"))


if __name__ == "__main__":
    main()
