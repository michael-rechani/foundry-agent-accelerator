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

import math
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal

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

QUICK_CHECK_CONFIG = "foundry-quick-check"
QUICK_CHECK_MODE = "quick_check"
# Errors hide flakiness: past this share of the questions asked, or when fewer than MIN_SCORED answers are left to
# score, a run with errors is inconclusive. Its pass rate is shown with that label and is never compared.
MAX_ERROR_SHARE = 0.10
MIN_SCORED = 5
# How far a stored pass rate may sit from passed / scored. Reports round rates to four places.
RATE_TOLERANCE = 0.0005 + 1e-9

LABELS = {
    PASSED: "passed",
    FAILED_CHECK: "did not pass a check",
    BLOCKED: "blocked by the content filter",
    UNANSWERED: "no answer text",
    ERROR_TIMEOUT: "timed out",
    ERROR_INCOMPLETE: "incomplete reply",
    ERROR_UNREACHABLE: "agent unreachable",
}

# An evaluator column whose `source` starts with this came from the user's own code, not a Foundry evaluator. It has
# no judge deployment, because the Lab can't know what that code used.
EXTERNAL_PREFIX = "External "
# Each evaluator scale with its lowest and highest mean. pass/fail is the share that passed.
EVALUATOR_SCALES = {"1-5": (1, 5), "0-1": (0, 1), "pass/fail": (0, 1)}

# The only check names a report may record for one answer, each with pass or fail. They name a kind of check, never
# its expected text or anything the answer said. The first two are Quick Check's; the rest are case_scoring's.
CHECK_NAMES = (
    "expected_point", "answer_present", "must_include", "must_include_any", "must_match", "must_not_match",
    "must_not_claim", "guards", "asks_question", "expected_tools", "expected_verified_tools",
    "expected_quote_result", "expected_calculator_result", "expected_calculator_lines",
    "expected_calculator_reconciliation",
)


def format_percent(fraction):
    """A rate as a percentage with one decimal, rounded half up, and a trailing .0 dropped: 0.875 -> '87.5%',
    1.0 -> '100%'. The one rounding rule for pass rates; the Lab UI's formatPercent (format-percent.ts) matches it.

    It rounds the shortest decimal form of the number (its repr) directly, with no rounding in between, so a value
    just below a tie (0.874499999) rounds down and one on a tie (0.8745) rounds up.
    """
    value = (Decimal(repr(fraction)) * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    shown = f"{value.copy_abs() if value.is_zero() else value:f}"  # -0.0 and -0.0004 show as 0%, as in the UI
    return (shown[:-2] if shown.endswith(".0") else shown) + "%"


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


def excluded_for(scoring_mode):
    """The outcomes a result's pass rate leaves out: Quick Check checks only answers that came back."""
    return NOT_CHECKED if scoring_mode == QUICK_CHECK_MODE else INFRASTRUCTURE


def legacy_quick_check(report):
    """Recognize saved Quick Checks from before results recorded their scoring mode."""
    provenance = report.get("provenance")
    return len(report.get("configs", ())) == 1 and isinstance(provenance, dict) and provenance.get("runner") in (
        "Lab Evaluate page", "evaluations/experiments.py quick")


def errored(counts):
    """The questions that got no answer because of an infrastructure error."""
    return sum(counts[name] for name in sorted(INFRASTRUCTURE))


def inconclusive(counts, excluded=INFRASTRUCTURE):
    """Whether errors leave too little to read the pass rate as a result. A run with no errors never is."""
    return too_many_errors(errored(counts), sum(counts.values()), scored(counts, excluded))


def too_many_errors(errors, attempted, scored_count):
    """The one threshold: any error with fewer than MIN_SCORED scored, or errors over MAX_ERROR_SHARE of attempts."""
    if not errors:
        return False
    return scored_count < MIN_SCORED or errors > MAX_ERROR_SHARE * attempted


def rate_problem(counts, mean, scoring_mode):
    """Why a stored pass-rate mean doesn't follow from the counts, or None when it does."""
    expected = pass_rate(counts, excluded_for(scoring_mode))
    if expected is None:
        return None if mean is None else "pass_rate is set, but no answer was scored"
    if mean is None or abs(mean - expected) > RATE_TOLERANCE:
        return f"pass_rate.mean must be passed / scored = {expected:.4f}, not {mean}"
    return None


def external_score(value):
    """(scale, number) for a score from an external evaluator: true or false is pass/fail, and a number is 0 to 1."""
    if isinstance(value, bool):
        return "pass/fail", int(value)
    if not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError("an external evaluator's score must be true, false or a number from 0 to 1")
    return "0-1", value


def evaluator_source_problem(entry):
    """Why an evaluator column's source and judge don't fit together, or None. Only external columns have no judge."""
    external = entry["source"].startswith(EXTERNAL_PREFIX)
    if external == ("judge_deployment" in entry):
        return ("an external evaluator can't name a judge deployment" if external
                else "a Foundry evaluator needs its judge deployment")
    return None


def describe(counts):
    """A short plain list of the non-zero outcomes, in contract order: '3 passed, 1 timed out'."""
    return ", ".join(f"{counts[name]} {LABELS[name]}" for name in OUTCOMES if counts.get(name))
