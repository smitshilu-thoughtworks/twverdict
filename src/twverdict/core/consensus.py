"""Panel consensus.

Each judge contributes one verdict per record: a label, or None when the judge
failed (parse failure or request error). The denominator is ALWAYS the full
panel size, so a failed judge counts against consensus rather than being
silently dropped - a strict panel should look strict.

Rules:
  unanimous      every judge gave the same valid label
  majority       the top label has more than half of all judges
  fraction: f    the top label has at least f of all judges (and is not tied)
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from twverdict.config.schema import FractionAgreement


@dataclass
class ConsensusResult:
    label: str | None
    reached: bool
    support: float  # share of the panel that voted for the top label
    votes: dict[str, int] = field(default_factory=dict)
    failed_judges: int = 0


def describe_rule(rule: Any) -> str:
    if isinstance(rule, FractionAgreement):
        return f"fraction >= {rule.fraction:g}"
    return str(rule)


def required_fraction(rule: Any) -> float | None:
    """Minimum share for the top label; None means 'all judges' (unanimous)."""
    if rule == "unanimous":
        return None
    if rule == "majority":
        return 0.5  # strictly greater than, handled in compute_consensus
    if isinstance(rule, FractionAgreement):
        return rule.fraction
    raise ValueError(f"unknown agreement rule: {rule!r}")


def compute_consensus(verdicts: list[str | None], rule: Any) -> ConsensusResult:
    n = len(verdicts)
    if n == 0:
        return ConsensusResult(None, False, 0.0)
    valid = [v for v in verdicts if v is not None]
    failed = n - len(valid)
    votes = Counter(valid)
    if not votes:
        return ConsensusResult(None, False, 0.0, {}, failed)

    ranked = votes.most_common()
    top_label, top_count = ranked[0]
    tied = len(ranked) > 1 and ranked[1][1] == top_count
    support = top_count / n

    if rule == "unanimous":
        reached = top_count == n
    elif rule == "majority":
        reached = top_count > n / 2
    else:
        frac = required_fraction(rule)
        assert frac is not None
        reached = support >= frac - 1e-12 and not tied

    return ConsensusResult(
        label=top_label if reached else None,
        reached=reached,
        support=support,
        votes=dict(votes),
        failed_judges=failed,
    )
