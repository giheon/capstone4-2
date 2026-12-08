"""uv run pytest experiments/grouping/scripts/test_metrics.py"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import metrics as m  # noqa: E402

F = frozenset
TRUTH = {"a1": "A", "a2": "A", "a3": "A", "b1": "B", "b2": "B", "c1": "C", "u1": None}


def test_a_merge_is_wrong_when_one_new_pair_is_wrong():
    assert m.judge(m.Merge(F({"a1"}), F({"a2"})), TRUTH) == "right"
    assert m.judge(m.Merge(F({"a1", "a2"}), F({"a3", "b1"}), via=("a1", "a3")), TRUTH) == "wrong:mixed"
    assert m.judge(m.Merge(F({"a1"}), F({"b1"}), via=("a1", "b1")), TRUTH) == "wrong:evidence"


def test_pairs_already_inside_a_group_are_not_the_merges_fault_but_new_ones_are():
    # [A,B] + [C]: the group count of mixed groups stays 1, the merge is still wrong (plan §2-3)
    assert m.judge(m.Merge(F({"a1", "b1"}), F({"c1"}), via=("a1", "c1")), TRUTH) == "wrong:evidence"
    assert m.judge(m.Merge(F({"a1", "b1"}), F({"a2"}), via=("a1", "a2")), TRUTH) == "wrong:mixed"


def test_an_unverifiable_merge_is_never_right():
    assert m.judge(m.Merge(F({"a1"}), F({"u1"})), TRUTH) == "unknown"
    rate = m.wrong_merge_rate([m.Merge(F({"a1"}), F({"u1"}), video="v")], {"v": TRUTH})
    assert rate["checked"] == 0 and rate["unknown"] == 1 and rate["observed"] is None
    assert m.passes(rate) == "undecided"


def test_upper_bound_matches_the_plan_numbers():
    assert 0.029 < m.binomial_upper(0, 100) < 0.030  # "0/100의 95 % 상한은 약 3 %"
    assert m.binomial_upper(1, 150) > 0.03 > m.binomial_upper(1, 160)  # "1건이면 약 160건"
    assert m.binomial_upper(0, 0) == 1.0 and m.binomial_upper(5, 5) == 1.0


def test_pass_needs_enough_merges_and_a_single_bad_video_raises_the_bound():
    truth = {"v1": {f"x{i}": "X" for i in range(200)}, "v2": {"p": "P", "q": "Q", **{f"y{i}": "Y" for i in range(40)}}}
    good = [m.Merge(F({f"x{i}"}), F({f"x{i + 100}"}), video="v1") for i in range(100)]
    assert m.passes(m.wrong_merge_rate(good[:50], truth)) == "undecided"  # 0 of 50: bound 5.8 %
    assert m.passes(m.wrong_merge_rate(good, truth)) == "pass"
    mixed = good + [m.Merge(F({"p"}), F({"q"}), video="v2")] + [m.Merge(F({f"y{i}"}), F({f"y{i + 20}"}), video="v2") for i in range(20)]
    rate = m.wrong_merge_rate(mixed, truth)
    assert rate["wrong"] == 1 and rate["by_video"]["v2"] == {"wrong": 1, "checked": 21}
    assert rate["upper95"] == max(rate["upper95_binomial"], rate["upper95_by_video"])
    assert rate["upper95_by_video"] > rate["observed"]


def test_state_counts_pairs_not_groups():
    one = [F({"a1", "b1"}), F({"c1"}), F({"a2"})]
    two = [F({"a1", "b1", "c1"}), F({"a2"})]
    assert m.state(one, TRUTH)["mixed_groups"] == m.state(two, TRUTH)["mixed_groups"] == 1
    assert (m.state(one, TRUTH)["wrong_pairs"], m.state(two, TRUTH)["wrong_pairs"]) == (1, 3)
    assert m.state(one, TRUTH)["groups_per_object"] == round(4 / 3, 3)


def test_resolution_is_strict_and_keeps_the_undecided_in_the_denominator():
    before = [F({"a1"}), F({"a2"}), F({"a3"}), F({"b1"}), F({"b2"}), F({"c1"})]
    partly = [F({"a1", "a2"}), F({"a3"}), F({"b1", "b2"}), F({"c1"})]
    result = m.resolution(before, partly, TRUTH)
    assert (result["split_before"], result["resolved"], result["rate"]) == (2, 1, 0.5)
    assert result["groups_of_split_objects"] == [5, 3] and result["still_split"] == {"A": 2}
    assert m.resolution(before, before, TRUTH)["rate"] == 0.0


def test_described_counts_repeats_and_distinct_people():
    order = [F({"a1"}), F({"a2"}), F({"b1"}), F({"u1"}), F({"a3", "b2"})]
    assert m.described(order, TRUTH) == {"slots": 5, "repeats": 2, "distinct": 2, "unlabelled": 1}
    assert m.described([F({"a1", "a2", "a3"}), F({"b1", "b2"}), F({"c1"})], TRUTH)["distinct"] == 3


def test_controls_move_the_metrics():
    before = [F({"a1"}), F({"a2"}), F({"a3"}), F({"b1"}), F({"b2"}), F({"c1"})]
    after, merges = m.merge_all(before, "v")
    rate = m.wrong_merge_rate(merges, {"v": TRUTH})
    assert rate["wrong"] == 3 and rate["checked"] == 5  # every merge from the first B on is wrong
    assert m.state(after, TRUTH)["wrong_pairs"] == 3 * 2 + 3 * 1 + 2 * 1
    assert m.resolution(before, after, TRUTH)["rate"] == 1.0  # resolution alone would call merge-all perfect
    assert m.resolution(before, before, TRUTH)["rate"] == 0.0 and m.wrong_merge_rate([], {"v": TRUTH})["observed"] is None
    _, random_merges = m.merge_random(before, 4, seed=1, video="v")
    assert len(random_merges) == 4 and m.wrong_merge_rate(random_merges, {"v": TRUTH})["wrong"] >= 1


def test_value_record():
    true = [("30", 0.0, 4.0), ("31", 4.0, 6.0), ("30", 6.0, 8.0)]
    assert m.value_record(true, true) == {"true_values": 2, "recorded_values": 2, "recall": 1.0, "invented": 0.0, "time_overlap": 1.0}
    got = [("30", 0.0, 5.0), ("3O", 5.0, 6.0)]
    result = m.value_record(true, got)
    assert (result["recall"], result["invented"]) == (0.5, 0.5)
    assert result["time_overlap"] == round(4.0 / 7.0, 4)  # "30": shown 0-4 and 6-8, recorded 0-5


def test_representative_accuracy_is_exact_match():
    assert m.representative_accuracy([("ATM", "ATM"), ("ATN", "ATM")]) == {"targets": 2, "exact": 1, "rate": 0.5}


def test_a_merge_of_pure_tracks_across_objects_is_a_grouping_error_and_one_through_a_mixed_track_is_inherited():
    truth = {"a": "A", "b": "B", "m": "A"}
    votes = {"a": {"A": 10}, "b": {"B": 10}, "m": {"A": 6, "B": 4}}  # m: the tracker switched from A to B
    assert m.origin(m.Merge(F({"a"}), F({"b"})), truth, votes) == "grouping"
    assert m.origin(m.Merge(F({"m"}), F({"b"})), truth, votes) == "inherited"
    # right by the majority label, yet m's 4 B boxes are newly joined with a's 10 A boxes: the strict box count says so
    right = m.Merge(F({"m"}), F({"a"}), video="v")
    assert m.judge(right, truth) == "right" and m.box_pairs(right, votes) == (40, 100)
    split = m.split_errors([right, m.Merge(F({"a"}), F({"b"}), video="v")], {"v": truth}, {"v": votes})
    assert split["right_carrying_a_mixed_track"] == 1 and split["wrong_grouping"] == 1 and split["wrong_inherited"] == 0
    assert split["box_pairs_wrongly_joined"] == 40 + 100 and split["box_pair_share_wrong"] == round(140 / 200, 4)


def test_impurity_separates_the_trackers_switches_from_the_groupings_mistakes():
    votes = {"m": {"A": 6, "B": 4}, "a": {"A": 10}, "b": {"B": 3}}
    assert m.impurity([F({"m", "a"})], votes) == {"boxes": 20, "not_main_tracking": 4, "not_main_grouping": 0}
    assert m.impurity([F({"m", "a", "b"})], votes) == {"boxes": 23, "not_main_tracking": 4, "not_main_grouping": 3}
