"""Replay a conservative face-supported body handover against saved YOLO tracks. Source runs are read-only."""
from __future__ import annotations

import argparse
import math
from collections import defaultdict
from copy import deepcopy
from itertools import combinations
from pathlib import Path

from score_tracks import ROOT, check_identity, read, write
from privframe.core.contracts import Track
from privframe.core.video.io import sha256_file
from privframe.core.video.tracking.common import box_at, centre, contains, iou
from privframe.core.video.analysis.person.identity import HANDOVER_SECONDS, SAME_BODY_IOU, same_body
from privframe.service import goldset, partcheck

# Two independent measured boxes on each side guard against a one-frame coincidence.
MIN_DIRECT = 2


def direct(track):
    return {p.f: p for p in track.points if p.score > 0}


def nearest(face_box, bodies):
    x, y = centre(face_box)
    candidates = sorted(
        (math.hypot((x - bx - w / 2) / w, (y - by) / h), tid)
        for tid, (bx, by, w, h) in bodies.items() if contains((bx, by, w, h), (x, y))
    )
    if candidates and (len(candidates) == 1 or candidates[0][0] < candidates[1][0]):
        return candidates[0][1]
    return None


class Evidence:
    def __init__(self, tracks):
        self.by_id = {t.id: t for t in tracks}
        self.direct = {t.id: direct(t) for t in tracks}
        self.faces = defaultdict(dict)
        self.bodies = defaultdict(dict)
        for t in tracks:
            if t.kind in ("face", "person"):
                target = self.faces if t.kind == "face" else self.bodies
                for f, p in self.direct[t.id].items():
                    target[t.segment, f][t.id] = p.box

    def support(self, anchor, orphan, face_ids):
        first, last = sorted((anchor, orphan), key=lambda t: t.start)
        if first.segment != last.segment or not first.start < last.start <= first.end < last.end:
            return None
        overlap = first.end - last.start
        if overlap > HANDOVER_SECONDS:
            return None
        a, b = self.direct[first.id], self.direct[last.id]
        joint = sorted(a.keys() & b.keys())
        if len(joint) < MIN_DIRECT:
            return None
        overlaps = [iou(a[f].box, b[f].box) for f in joint]
        if min(overlaps) < SAME_BODY_IOU:
            return None

        # A different measured face inside the orphan anywhere, or inside either handover box
        # in the comparison window, makes this transition ambiguous.
        window = (last.start - HANDOVER_SECONDS, first.end + HANDOVER_SECONDS)
        candidates = set()
        for body in (anchor, orphan):
            for f, p in self.direct[body.id].items():
                if body.id == orphan.id or window[0] <= p.t <= window[1]:
                    candidates.update(fid for fid, box in self.faces[body.segment, f].items()
                                      if contains(p.box, centre(box)))
        if len(candidates) != 1 or not candidates <= set(face_ids):
            return None
        fid = candidates.pop()
        face = self.direct[fid]
        if any(f not in face or not all(contains(p.box, centre(face[f].box)) for p in (a[f], b[f]))
               or nearest(face[f].box, self.bodies[first.segment, f]) not in {first.id, last.id} for f in joint):
            return None

        def votes(body, points):
            direct_frames = [p.f for p in points if p.f in face]
            if any(nearest(face[f].box, self.bodies[body.segment, f]) != body.id for f in direct_frames):
                return []
            return direct_frames

        # Every jointly measured face/body on each exclusive side must support the same nearest body.
        before = votes(first, (p for p in a.values() if window[0] <= p.t < last.start))
        after = votes(last, (p for p in b.values() if first.end < p.t <= window[1]))
        if min(len(before), len(after)) < MIN_DIRECT:
            return None
        return dict(earlier=first.id, later=last.id, face=fid, overlap_s=round(overlap, 6),
                    joint_frames=joint, joint_iou=overlaps, before=before, after=after)


def reassign(tracks, persons):
    ev = Evidence(tracks)
    proposals = {}
    owners = [p for p in persons if p["face_tracks"]]
    for src in persons:
        if src["face_tracks"] or len(src["body_tracks"]) != 1:
            continue
        orphan = ev.by_id[src["body_tracks"][0]]
        claims = []
        for dst in owners:
            proven = []
            for body_id in dst["body_tracks"]:
                body = ev.by_id[body_id]
                if body.segment != orphan.segment or min(body.end, orphan.end) < max(body.start, orphan.start):
                    continue
                support = ev.support(body, orphan, dst["face_tracks"])
                if support:
                    proven.append(support)
                elif not same_body(body, orphan):
                    break
            else:
                if proven and len({item["face"] for item in proven}) == 1:
                    claims.append(dict(source=src["id"], target=dst["id"], body=orphan.id, evidence=proven))
        if len(claims) == 1:
            proposals[src["id"]] = claims[0]

    # Independent proposals for concurrent orphan bodies cannot both establish ownership.
    conflicts = set()
    for a, b in combinations(proposals.values(), 2):
        ta, tb = ev.by_id[a["body"]], ev.by_id[b["body"]]
        if (a["target"] == b["target"] and ta.segment == tb.segment
                and max(ta.start, tb.start) <= min(ta.end, tb.end)):
            conflicts.update([a["source"], b["source"]])
    accepted = [claim for src, claim in proposals.items() if src not in conflicts]
    result = {p["id"]: deepcopy(p) for p in persons}
    for claim in accepted:
        result[claim["target"]]["body_tracks"].append(claim["body"])
        del result[claim["source"]]
    return list(result.values()), accepted


def collisions(pairs):
    by_frame = defaultdict(lambda: defaultdict(set))
    for pair in pairs:
        for kind in ("face", "person"):
            by_frame[pair["frame"]][pair[kind]["group"]].add(pair["gold_target"])
    return {(frame, a, b) for frame, groups in by_frame.items() for targets in groups.values()
            for a, b in combinations(sorted(targets), 2)}


def annotated_targets(accepted, tracks, labels, threshold):
    """Conservative cross-video-frame check: list every qualifying annotation for each changed track.
    Multiple overlapping labels are retained as a potential conflict rather than selecting the best label."""
    by_id = {t.id: t for t in tracks}
    for claim in accepted:
        ids = {claim["body"]}
        for evidence in claim["evidence"]:
            ids.update((evidence["face"], evidence["earlier"], evidence["later"]))
        hits = {tid: set() for tid in sorted(ids)}
        for tid in hits:
            track = by_id[tid]
            for row in labels:
                if row["kind"] == track.kind and (box := box_at(track, row["frame"])) is not None:
                    if iou(box, row["box"]) >= threshold:
                        hits[tid].add(row["target"])
        claim["gold_targets_per_track"] = {tid: sorted(names) for tid, names in hits.items()}
        claim["all_gold_targets"] = sorted(set().union(*hits.values()))


def compare(run_dir, saved):
    run = read(saved / "run.json")
    workdir = run_dir / "cases" / run["case_id"] / "perception"
    track_file, group_file = workdir / "tracks.json", workdir / "persons.json"
    if not group_file.exists():
        return None
    tracks = [Track.model_validate(t) for t in read(track_file)]
    before = read(group_file)["persons"]
    after, accepted = reassign(tracks, before)
    source = ROOT / run["source"]
    annotations = ROOT / "evalsets" / source.parents[1].name
    gold = goldset.load(annotations / run["id"], goldset.load_rules(annotations))
    labels = [dict(frame=label.frame, kind=partcheck._kind(gold, label), box=label.rect, target=label.target)
              for label in gold.boxes]
    threshold = float(gold.rules["thresholds"]["iou_match"])
    annotated_targets(accepted, tracks, labels, threshold)
    old, new = [check_identity(labels, tracks, groups, threshold) for groups in (before, after)]
    assert [(r["frame"], r["gold_target"]) for r in old] == [(r["frame"], r["gold_target"]) for r in new]
    changed = [{"before": a, "after": b} for a, b in zip(old, new) if a["same_group"] != b["same_group"]]
    return dict(case_id=run["case_id"], input_sha256=run["sha256"], tracks_sha256=sha256_file(track_file),
                persons_sha256=sha256_file(group_file), labels_sha256=sha256_file(gold.directory / "gold_visual.csv"),
                threshold=threshold, groups_before=len(before), groups_after=len(after),
                matched_pairs=len(old), correct_before=sum(r["same_group"] for r in old),
                correct_after=sum(r["same_group"] for r in new), changed_pairs=changed,
                additional_simultaneous_gold_collisions=sorted(collisions(new) - collisions(old)),
                groups_after_memberships=[{k: p[k] for k in ("id", "face_tracks", "body_tracks")} for p in after],
                accepted=accepted)


def main(run_dir, output):
    output.mkdir(parents=True, exist_ok=True)
    summaries, pending = {}, []
    for saved in sorted((run_dir / "videos").iterdir()):
        result = compare(run_dir, saved)
        if result is None:
            pending.append(saved.name)
            continue
        write(output / f"{saved.name}.json", result)
        summaries[saved.name] = {k: result[k] for k in ("groups_before", "groups_after", "matched_pairs",
                                                         "correct_before", "correct_after")}
        summaries[saved.name].update(merges=len(result["accepted"]),
                                     losses=sum(c["before"]["same_group"] for c in result["changed_pairs"]),
                                     extra_collisions=len(result["additional_simultaneous_gold_collisions"]))
    totals = {k: sum(r[k] for r in summaries.values()) for k in next(iter(summaries.values()), {})}
    write(output / "summary.json", dict(videos=summaries, totals=totals, pending=pending,
                                        implementation_sha256=sha256_file(Path(__file__)),
                                        evaluator_sha256=sha256_file(Path(__file__).with_name("score_tracks.py")),
                                        overlap_limit_s=HANDOVER_SECONDS, minimum_iou=SAME_BODY_IOU,
                                        minimum_direct_samples=MIN_DIRECT))
    lines = [
        "# YOLO 몸 트랙 전환 후보 검수", "",
        f"원실행 {run_dir.name}에서 저장한 트랙과 그룹을 복사해 비교했다. 서비스 그룹과 검출 결과 파일은 원실행에 있다.",
        f"검수한 영상 {len(summaries)}편. 남은 영상 {', '.join(pending) or '없음'}.", "",
        "| 영상 | 인물 그룹 기존 → 후보 | 정답 얼굴·몸 쌍 | 그룹 일치 기존 → 후보 | 합친 몸 | 새 오답 | 새 동시 타인 충돌 |",
        "|---|---|---:|---|---:|---:|---:|",
    ]
    for name, result in summaries.items():
        lines.append(f"| [{name}]({name}.json) | {result['groups_before']} → {result['groups_after']} | "
                     f"{result['matched_pairs']} | {result['correct_before']} → {result['correct_after']} | "
                     f"{result['merges']} | {result['losses']} | {result['extra_collisions']} |")
    lines.extend(["", "## 판정 기준", "",
                  "기존 몸 연결과 같은 IoU 0.5, 같은 장면, 0.5초 이내의 교체 구간을 사용한다. "
                  "이미 얼굴이 연결된 그룹과 얼굴이 없는 단일 몸 그룹만 비교한다. "
                  "동시에 직접 검출된 몸 두 박스가 2장 이상 겹치고 각 IoU가 기준을 넘어야 한다. "
                  "동일한 얼굴 트랙이 그 두 박스에 들어가며 교체 전후 각각 2장 이상의 직접 관측에서 "
                  "가장 가까운 몸이 실제로 전환되어야 한다. 다른 얼굴 후보와 충돌하는 연결은 보류한다.", "",
                  "실행 파일은 원 검출 트랙, 장면, 근사, 얼굴 임베딩, VLM·분석가 출력을 고정한 채 "
                  "얼굴·몸 소속만 대조한다. 각 영상 JSON의 accepted에서 직접 근거 프레임과 IoU, 변경 트랙에 "
                  "IoU 기준 이상으로 겹친 모든 정답 대상 ID를 볼 수 있다. changed_pairs에는 달라진 정답 행을 전부 보관한다.", "",
                  "정답 지표는 같은 프레임·종류에서 일대일 IoU 매칭된 얼굴과 몸이 모두 있는 쌍을 대상으로 한다. "
                  "새 동시 타인 충돌은 이 쌍들에서 서로 다른 정답 인물이 같은 그룹으로 처음 모인 프레임을 센다. "
                  "미라벨 인물, 가림, 얼굴 트랙 자체의 ID 변경에 대한 오병합 위험은 남는다.", "",
                  "이 규칙은 R01의 오류를 확인하고 설계했다. R01의 개선을 독립 영상에서 일반화된 정확도로 해석할 수 없다. "
                  "다른 영상의 신규 성공 사례 및 교차·가림이 많은 별도 장면에서 검증 후 서비스 기본값 채택을 판단한다.",
                  "", "[기계 판독용 집계](summary.json)"])
    if (output / "S01-visual-review.md").is_file():
        lines.append("[S01 가림 구간의 실제 프레임 검수](S01-visual-review.md)")
    (output / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(totals, "pending", pending)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    main(args.run_dir, args.output)
