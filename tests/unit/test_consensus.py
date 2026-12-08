import pytest

from twverdict.config.schema import FractionAgreement
from twverdict.core.consensus import compute_consensus


def test_unanimous():
    assert compute_consensus(["a", "a", "a"], "unanimous").label == "a"
    r = compute_consensus(["a", "a", "b"], "unanimous")
    assert not r.reached and r.label is None and r.votes == {"a": 2, "b": 1}


def test_failed_judge_counts_against_consensus():
    r = compute_consensus(["a", "a", None], "unanimous")
    assert not r.reached and r.failed_judges == 1
    r = compute_consensus(["a", "a", None], "majority")
    assert r.reached and r.label == "a"


def test_majority_needs_more_than_half_of_panel():
    assert compute_consensus(["a", "a", "b", "c"], "majority").reached is False  # 2/4 is not > half
    assert compute_consensus(["a", "a", "a", "b"], "majority").label == "a"


@pytest.mark.parametrize(
    "votes,fraction,expected",
    [
        (["a"] * 4 + ["b"], 0.8, "a"),
        (["a"] * 3 + ["b"] * 2, 0.8, None),
        (["a", "a", "b", "b"], 0.5, None),  # tie at the threshold: no consensus
        (["a", "a", "b", "c"], 0.5, "a"),
    ],
)
def test_fraction(votes, fraction, expected):
    r = compute_consensus(votes, FractionAgreement(fraction=fraction))
    assert r.label == expected


def test_all_failed_or_empty():
    assert not compute_consensus([None, None], "majority").reached
    assert not compute_consensus([], "unanimous").reached
