"""Grouping metrics (plan §9.1). Pure functions: no video, no model, no file access.

Vocabulary
- track: a tracker fragment (id).  truth[track] = the real object it shows, or None when it could not be matched.
- group: a set of tracks the system treats as one target.
- merge: one step of consolidation that joined two groups. `a` and `b` are the two groups *as they were at that step*,
  `via` the two tracks whose evidence caused it (one from each side).

Nothing here counts leniently: an unverifiable merge is never counted as correct, an undecided pair stays in the
denominator of the resolution rate, and a wrong merge is wrong when a single newly joined pair is wrong.
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass
from itertools import combinations

from scipy.stats import beta

Truth = dict[str, str | None]
Groups = list[frozenset[str]]


@dataclass(frozen=True)
class Merge:
    a: frozenset[str]
    b: frozenset[str]
    evidence: str = ""
    via: tuple[str, str] | None = None
    video: str = ""


# ---------- one merge ----------


def judge(merge: Merge, truth: Truth) -> str:
    """'wrong:evidence' | 'wrong:mixed' | 'right' | 'unknown'.

    wrong: at least one newly joined pair of tracks shows two different real objects.
      wrong:evidence - the two tracks the evidence was about are themselves different objects.
      wrong:mixed    - the evidence pair is fine (or not labelled); the damage comes from other members.
    unknown: no newly joined pair has both tracks labelled, so the merge cannot be checked.
    """
    labelled = [(x, y) for x in merge.a for y in merge.b if truth.get(x) is not None and truth.get(y) is not None]
    if not labelled:
        return "unknown"
    if all(truth[x] == truth[y] for x, y in labelled):
        return "right"
    if merge.via and all(truth.get(t) is not None for t in merge.via) and truth[merge.via[0]] != truth[merge.via[1]]:
        return "wrong:evidence"
    return "wrong:mixed"


# ---------- wrong-merge rate with its uncertainty ----------


def binomial_upper(wrong: int, total: int, confidence: float = 0.95) -> float:
    """One-sided exact (Clopper-Pearson) upper bound: 0 of 100 gives about 0.03."""
    if total == 0:
        return 1.0
    return 1.0 if wrong >= total else float(beta.ppf(confidence, wrong + 1, total - wrong))


def resampled_upper(by_video: dict[str, tuple[int, int]], confidence: float = 0.95, draws: int = 5000, seed: int = 0) -> float:
    """Upper bound when whole videos are resampled: merges inside one video are not independent."""
    videos = sorted(by_video)
    if not videos:
        return 1.0
    rng = random.Random(seed)
    rates = []
    for _ in range(draws):
        picked = [by_video[rng.choice(videos)] for _ in videos]
        total = sum(n for _, n in picked)
        if total:
            rates.append(sum(w for w, _ in picked) / total)
    if not rates:
        return 1.0
    rates.sort()
    return rates[min(len(rates) - 1, int(confidence * len(rates)))]


def wrong_merge_rate(merges: list[Merge], truth_by_video: dict[str, Truth]) -> dict:
    """Observed rate, sample size and 95 % upper bound (the larger of the binomial and the per-video resampled one).
    Unverifiable merges are reported and excluded from the rate; they are not counted as right."""
    verdicts = [(m, judge(m, truth_by_video[m.video])) for m in merges]
    counts = Counter(v for _, v in verdicts)
    wrong = counts["wrong:evidence"] + counts["wrong:mixed"]
    checked = wrong + counts["right"]
    by_video: dict[str, list[int]] = {}
    for merge, verdict in verdicts:
        if verdict != "unknown":
            row = by_video.setdefault(merge.video, [0, 0])
            row[0] += verdict.startswith("wrong")
            row[1] += 1
    per_video = {k: (w, n) for k, (w, n) in by_video.items()}
    upper = max(binomial_upper(wrong, checked), resampled_upper(per_video)) if checked else None
    partly = sum(1 for m, v in verdicts if v == "right" and any(truth_by_video[m.video].get(t) is None for t in m.a | m.b))
    return {
        "merges": len(merges), "checked": checked, "wrong": wrong, "wrong_evidence": counts["wrong:evidence"],
        "wrong_mixed": counts["wrong:mixed"], "unknown": counts["unknown"], "right_with_unlabelled_members": partly,
        "observed": round(wrong / checked, 4) if checked else None,
        "upper95_binomial": round(binomial_upper(wrong, checked), 4) if checked else None,
        "upper95_by_video": round(resampled_upper(per_video), 4) if checked else None,
        "upper95": round(upper, 4) if upper is not None else None,
        "by_video": {k: {"wrong": w, "checked": n} for k, (w, n) in sorted(per_video.items())},
    }


# ---------- tracking errors versus grouping errors ----------
#
# A track's truth is the object most of its matched boxes show; some tracks also hold boxes of another object (the
# tracker switched). Those boxes are the tracker's error and no grouping can remove them, but a merge that joins such
# a track carries them along. `votes[track]` = {object: matched boxes}. The approved wrong-merge rate above stays the
# pass bar; the numbers here only say where its errors come from and what the majority label hides.

Votes = dict[str, dict[str, int]]
PURE = 0.8  # a track is "mixed" when less than this share of its matched boxes shows its main object


def share(votes: dict[str, int]) -> float | None:
    total = sum(votes.values())
    return max(votes.values()) / total if total else None


def origin(merge: Merge, truth: Truth, votes: Votes) -> str:
    """For a merge `judge` calls wrong: 'grouping' when two tracks that both mostly show one object (share >= PURE)
    are joined across two different objects, 'inherited' when every wrongly joined pair involves a mixed track."""
    wrong = [(x, y) for x in merge.a for y in merge.b
             if truth.get(x) is not None and truth.get(y) is not None and truth[x] != truth[y]]
    clean = lambda t: (share(votes.get(t, {})) or 0.0) >= PURE  # noqa: E731
    return "grouping" if any(clean(x) and clean(y) for x, y in wrong) else "inherited"


def box_pairs(merge: Merge, votes: Votes) -> tuple[int, int]:
    """(pairs of matched boxes the merge newly puts in one group that show two different objects, all such pairs).
    Strict: it counts every box, not only each track's majority."""
    different = total = 0
    for x in merge.a:
        for y in merge.b:
            vx, vy = votes.get(x, {}), votes.get(y, {})
            nx, ny = sum(vx.values()), sum(vy.values())
            total += nx * ny
            different += nx * ny - sum(n * vy.get(who, 0) for who, n in vx.items())
    return different, total


def split_errors(merges: list[Merge], truth_by_video: dict[str, Truth], votes_by_video: dict[str, Votes]) -> dict:
    """Next to `wrong_merge_rate`: wrong merges by origin, right merges that carry a mixed track along, and the
    box-level share of wrongly co-grouped boxes over all checked merges."""
    out = Counter()
    different = total = 0
    for merge in merges:
        truth, votes = truth_by_video[merge.video], votes_by_video[merge.video]
        verdict = judge(merge, truth)
        if verdict == "unknown":
            continue
        if verdict.startswith("wrong"):
            out["wrong_" + origin(merge, truth, votes)] += 1
        elif any((share(votes.get(t, {})) or 1.0) < PURE for t in merge.a | merge.b if truth.get(t) is not None):
            out["right_carrying_a_mixed_track"] += 1
        d, n = box_pairs(merge, votes)
        different, total = different + d, total + n
    return {**{k: out[k] for k in ("wrong_grouping", "wrong_inherited", "right_carrying_a_mixed_track")},
            "box_pairs_wrongly_joined": different, "box_pairs_joined": total,
            "box_pair_share_wrong": round(different / total, 4) if total else None}


def impurity(groups: Groups, votes: Votes) -> dict:
    """Matched boxes that do not show their group's main object, split by where the mistake was made:
    'tracking' - the box is not of its own track's main object (the tracker switched);
    'grouping' - the box is of its track's main object, but that track's object is not the group's."""
    out = Counter()
    for group in groups:
        counts = Counter()
        for track in group:
            counts.update(votes.get(track, {}))
        if not counts:
            continue
        main = min(counts, key=lambda k: (-counts[k], k))
        for track in group:
            v = votes.get(track, {})
            if not v:
                continue
            own = min(v, key=lambda k: (-v[k], k))
            for who, n in v.items():
                out["boxes"] += n
                if who != main:
                    out["tracking" if who != own else "grouping"] += n
    return {"boxes": out["boxes"], "not_main_tracking": out["tracking"], "not_main_grouping": out["grouping"]}


def passes(rate: dict, observed_at_most: float = 0.01, upper_at_most: float = 0.03) -> str:
    """Plan §9.3-1. 'pass' | 'fail' | 'undecided' (too few merges to show the upper bound)."""
    if not rate["checked"]:
        return "undecided"
    if rate["observed"] > observed_at_most:
        return "fail"
    return "pass" if rate["upper95"] <= upper_at_most else "undecided"


# ---------- state of a grouping ----------


def groups_of(groups: Groups, truth: Truth) -> dict[str, set[int]]:
    """real object -> the groups (by index) that hold at least one of its tracks."""
    found: dict[str, set[int]] = {}
    for index, group in enumerate(groups):
        for track in group:
            if truth.get(track) is not None:
                found.setdefault(truth[track], set()).add(index)
    return found


def wrong_pairs(groups: Groups, truth: Truth) -> int:
    """Pairs of tracks inside one group that show two different real objects."""
    return sum(1 for group in groups for x, y in combinations(sorted(group), 2)
               if truth.get(x) is not None and truth.get(y) is not None and truth[x] != truth[y])


def state(groups: Groups, truth: Truth) -> dict:
    spread = groups_of(groups, truth)
    split = {who: len(ids) for who, ids in spread.items() if len(ids) > 1}
    return {
        "groups": len(groups), "real_objects": len(spread), "split_objects": len(split),
        "groups_per_object": round(sum(len(ids) for ids in spread.values()) / len(spread), 3) if spread else None,
        "wrong_pairs": wrong_pairs(groups, truth),
        "mixed_groups": sum(1 for g in groups if len({truth[t] for t in g if truth.get(t) is not None}) > 1),
        "unlabelled_groups": sum(1 for g in groups if all(truth.get(t) is None for t in g)),
    }


def resolution(before: Groups, after: Groups, truth: Truth) -> dict:
    """Of the real objects that were split before, the share that is exactly one group after (strict).
    Objects left undecided stay in the denominator."""
    was, now = groups_of(before, truth), groups_of(after, truth)
    split = [who for who, ids in was.items() if len(ids) > 1]
    solved = [who for who in split if len(now[who]) == 1]
    return {
        "split_before": len(split), "resolved": len(solved),
        "rate": round(len(solved) / len(split), 4) if split else None,
        "groups_of_split_objects": [sum(len(was[w]) for w in split), sum(len(now[w]) for w in split)],
        "still_split": {who: len(now[who]) for who in split if len(now[who]) > 1},
    }


def described(order: list[frozenset[str]], truth: Truth, weight: dict[str, int] | None = None, slots: int = 6) -> dict:
    """The person-VLM input: the first `slots` groups. A slot repeats when the real person it mostly shows was
    already the main person of an earlier slot. `distinct` must not go down when groups are consolidated."""
    seen: list[str] = []
    repeats = unknown = 0
    for group in order[:slots]:
        votes = Counter()
        for track in group:
            if truth.get(track) is not None:
                votes[truth[track]] += (weight or {}).get(track, 1)
        if not votes:
            unknown += 1
            continue
        who = min(votes, key=lambda k: (-votes[k], k))
        repeats += who in seen
        seen.append(who)
    return {"slots": min(slots, len(order)), "repeats": repeats, "distinct": len(set(seen)), "unlabelled": unknown}


# ---------- controls: the metrics must move when the grouping is plainly bad ----------


def merge_all(groups: Groups, video: str = "") -> tuple[Groups, list[Merge]]:
    merges, whole = [], frozenset()
    for group in groups:
        if whole:
            merges.append(Merge(whole, group, "control:all", video=video))
        whole |= group
    return ([whole] if whole else []), merges


def merge_random(groups: Groups, count: int, seed: int = 0, video: str = "") -> tuple[Groups, list[Merge]]:
    """`count` merges of groups picked at random (no evidence at all)."""
    rng = random.Random(seed)
    live, merges = list(groups), []
    for _ in range(min(count, len(live) - 1)):
        i, j = sorted(rng.sample(range(len(live)), 2))
        merges.append(Merge(live[i], live[j], "control:random", video=video))
        live[i] |= live[j]
        del live[j]
    return live, merges


# ---------- text ----------

Span = tuple[str, float, float]  # value, start, end (seconds)


def value_record(true: list[Span], recorded: list[Span]) -> dict:
    """How well the recorded values of one text line match what was really shown (synthetic clips, known truth).
    recall: true values that were recorded.  invented: recorded values that were never shown.
    time_overlap: for values in both, intersection / union of their time."""
    def by_value(spans: list[Span]) -> dict[str, list[tuple[float, float]]]:
        out: dict[str, list[tuple[float, float]]] = {}
        for value, start, end in spans:
            out.setdefault(value, []).append((start, end))
        return out

    def length(ranges: list[tuple[float, float]]) -> float:
        total, last = 0.0, float("-inf")
        for start, end in sorted(ranges):
            start = max(start, last)
            if end > start:
                total += end - start
                last = end
        return total

    truth, got = by_value(true), by_value(recorded)
    shared = truth.keys() & got.keys()
    inter = union = 0.0
    for value in shared:
        a, b = length(truth[value]), length(got[value])
        both = a + b - length(truth[value] + got[value])
        inter += both
        union += a + b - both
    return {
        "true_values": len(truth), "recorded_values": len(got),
        "recall": round(len(shared) / len(truth), 4) if truth else None,
        "invented": round(len(got.keys() - truth.keys()) / len(got), 4) if got else None,
        "time_overlap": round(inter / union, 4) if union else None,
    }


def representative_accuracy(pairs: list[tuple[str, str]]) -> dict:
    """(representative string, true string) per text target that could be matched: exact equality only."""
    return {"targets": len(pairs), "exact": sum(a == b for a, b in pairs),
            "rate": round(sum(a == b for a, b in pairs) / len(pairs), 4) if pairs else None}
