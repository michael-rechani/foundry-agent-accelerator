"""What happened to each question, and which of those outcomes a pass rate counts.

The one copy of the outcome names. Lab runs (lab_evaluations.py) and experiment reports
(evaluations/experiments_stats.py) both record `outcome_counts` with these names, so a reader can see every
denominator behind a pass rate. Trends reads the counts instead of matching reason text.

A run's pass rate is passed / (every outcome except the infrastructure errors). A question the content filter
blocked, or one the agent answered with nothing, stays in the denominator as not passed. A timeout, an incomplete
reply or an unreachable agent is not the agent's answer, so it is counted apart and left out of the rate.
Quick Check, which checks only answers that came back, also leaves out blocked and unanswered questions.
"""
from __future__ import annotations

from collections import Counter

PASSED = "passed"
FAILED_CHECK = "failed_check"
BLOCKED = "blocked_content_filter"
UNANSWERED = "unanswered"
ERROR_TIMEOUT = "error_timeout"
ERROR_INCOMPLETE = "error_incomplete"
ERROR_UNREACHABLE = "error_unreachable"

OUTCOMES = (PASSED, FAILED_CHECK, BLOCKED, UNANSWERED, ERROR_TIMEOUT, ERROR_INCOMPLETE, ERROR_UNREACHABLE)
INFRASTRUCTURE = frozenset({ERROR_TIMEOUT, ERROR_INCOMPLETE, ERROR_UNREACHABLE})
# The outcomes Quick Check leaves out of its check rate: it checks only answers that came back.
NOT_CHECKED = INFRASTRUCTURE | {BLOCKED, UNANSWERED}

LABELS = {
    PASSED: "passed",
    FAILED_CHECK: "did not pass a check",
    BLOCKED: "blocked by the content filter",
    UNANSWERED: "no answer text",
    ERROR_TIMEOUT: "timed out",
    ERROR_INCOMPLETE: "incomplete reply",
    ERROR_UNREACHABLE: "agent unreachable",
}


def outcome_counts(outcomes):
    """Every outcome name with its count, zeros included, so two reports always list the same keys."""
    found = Counter(outcomes)
    unknown = set(found) - set(OUTCOMES)
    if unknown:
        raise ValueError(f"unknown outcome {sorted(unknown)[0]!r}")
    return {name: found[name] for name in OUTCOMES}


def scored(counts, excluded=INFRASTRUCTURE):
    """The pass-rate denominator: every counted outcome except the excluded ones."""
    return sum(value for name, value in counts.items() if name not in excluded)


def pass_rate(counts, excluded=INFRASTRUCTURE):
    """passed / scored, or None when nothing was scored."""
    denominator = scored(counts, excluded)
    return counts[PASSED] / denominator if denominator else None


def describe(counts):
    """A short plain list of the non-zero outcomes, in contract order: '3 passed, 1 timed out'."""
    return ", ".join(f"{counts[name]} {LABELS[name]}" for name in OUTCOMES if counts.get(name))
