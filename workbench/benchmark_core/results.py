"""One configuration's attempts rolled into one report `result`: the rollup the Lab and the experiment runner share.

Plain functions over plain data. A number that was not measured stays None; it is never turned into 0. The pass
rate's denominator follows scoring_contract: infrastructure errors (and, for Quick Check, every question that was not
answered) are left out.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass

import scoring_contract
from verdict_rules import mean_or_none, percentile, rounded

POINTS = 4
SECONDS = 3
MONEY = 4
CASE_MONEY = 6  # one conversation costs a fraction of a cent
REASON_LIMIT = 200
ANSWERED = frozenset({scoring_contract.PASSED, scoring_contract.FAILED_CHECK})


@dataclass
class Attempt:
    """One case sent once. Unmeasured fields stay None. `outcome` is a scoring_contract name; when it is None the
    attempt is passed, blocked or failed_check from `passed` and `blocked`."""
    case_id: str
    category: str | None
    repeat: int
    passed: bool
    failures: tuple = ()
    seconds: float | None = None
    # Time to first token: from sending the question to the first streamed text of the answer. None when the reply
    # wasn't streamed, so it was not measured (never 0).
    first_reply_seconds: float | None = None
    # How many times the question was sent again after the target was busy or failed in a way worth retrying.
    retries: int = 0
    input_tokens: int | None = None
    cached_tokens: int | None = None
    output_tokens: int | None = None
    routed_model: str | None = None
    judge_score: float | None = None
    evaluator_scores: dict | None = None  # Foundry evaluator key -> score; advisory, never sets pass/fail
    cost_usd: float | None = None
    blocked: bool = False
    agent: str | None = None
    outcome: str | None = None
    output_limited: bool = False
    # (check name, passed) pairs from scoring_contract.CHECK_NAMES, when each check was recorded on its own.
    checks: tuple = ()
    # Tool calls the runner saw for this answer, or None when it can't count them.
    tool_calls: int | None = None
    # Per-call token counts and model identity, not prompts, replies or tool arguments.
    usage: tuple = ()


def outcome_of(attempt):
    """The scoring_contract outcome of one attempt."""
    if attempt.outcome is not None:
        if attempt.outcome not in scoring_contract.OUTCOMES:
            raise ValueError(f"{attempt.case_id}: unknown outcome {attempt.outcome!r}")
        if (attempt.outcome == scoring_contract.PASSED) != bool(attempt.passed):
            raise ValueError(f"{attempt.case_id}: outcome {attempt.outcome!r} does not match passed={attempt.passed}")
        return attempt.outcome
    if attempt.passed:
        return scoring_contract.PASSED
    return scoring_contract.BLOCKED if attempt.blocked else scoring_contract.FAILED_CHECK


def answered(attempt):
    """True when the target gave an answer that was checked."""
    return outcome_of(attempt) in ANSWERED


def stdev_or_none(values):
    """The sample standard deviation, or None when there are fewer than two values."""
    values = list(values)
    return statistics.stdev(values) if len(values) >= 2 else None


def _check_rectangle(attempts):
    cases = {attempt.case_id for attempt in attempts}
    repeats = sorted({attempt.repeat for attempt in attempts})
    seen = {(attempt.case_id, attempt.repeat) for attempt in attempts}
    if len(seen) != len(attempts):
        raise ValueError("a case has more than one run for the same repeat")
    missing = [f"{case} (repeat {repeat})" for repeat in repeats for case in sorted(cases) if (case, repeat) not in seen]
    if missing:
        raise ValueError("every case needs a run in every repeat; missing: " + ", ".join(missing[:5])
                         + (" ..." if len(missing) > 5 else ""))
    return sorted(cases), repeats


def case_measurements(attempts):
    """One row per attempt, including its scored outcome."""
    return [{"case_id": a.case_id, "category": a.category, "repeat": a.repeat,
             "passed": a.passed, **({"agent": a.agent} if a.agent is not None else {}),
             "latency_s": rounded(a.seconds, SECONDS), "input_tokens": a.input_tokens,
             "output_tokens": a.output_tokens, "cost_usd": rounded(a.cost_usd, CASE_MONEY),
             **({"cached_tokens": a.cached_tokens} if a.cached_tokens is not None else {}),
             **({"usage": [{key: call.get(key) for key in
                            ("input_tokens", "cached_tokens", "output_tokens", "reported_model")}
                           for call in a.usage]} if a.usage else {}),
             **({"first_reply_s": rounded(a.first_reply_seconds, SECONDS)}
                if a.first_reply_seconds is not None else {}),
             **({"retries": a.retries} if a.retries else {}),
             **({"output_limited": True} if a.output_limited else {}),
             **({"checks": [{"check": name, "passed": passed} for name, passed in a.checks]} if a.checks else {}),
             **({"tool_calls": a.tool_calls} if a.tool_calls is not None else {})}
            for a in sorted(attempts, key=lambda a: (a.repeat, a.case_id))]


def _rate(group):
    return sum(a.passed for a in group) / len(group) if group else None


def _share(count, total):
    return rounded(count / total, POINTS) if total else None


def reliability(attempts, outcomes, stopped_retries=0):
    """How dependable the target was across every attempt: error, timeout and retry rates with their counts.

    An error is an infrastructure outcome (a timeout, an incomplete reply or an unreachable agent); a retry is a
    question sent again after a busy or transient failure, as the runner recorded it. Questions a run stopped before
    asking (for example after the model stayed busy) aren't attempts, so they aren't in these rates. Retries sent for
    the question a run stopped on are `stopped_retries`: they are in the `retries` total and listed as
    `retries_before_stop`, but not in any rate, whose denominator stays the attempts.
    """
    total = len(attempts)
    errors = sum(outcomes[id(a)] in scoring_contract.INFRASTRUCTURE for a in attempts)
    timeouts = sum(outcomes[id(a)] == scoring_contract.ERROR_TIMEOUT for a in attempts)
    retried = sum(a.retries > 0 for a in attempts)
    return {"attempts": total, "errors": errors, "error_rate": _share(errors, total), "timeouts": timeouts,
            "timeout_rate": _share(timeouts, total), "retried": retried, "retry_rate": _share(retried, total),
            "retries": sum(a.retries for a in attempts) + stopped_retries,
            **({"retries_before_stop": stopped_retries} if stopped_retries else {})}


def case_agreement(attempts, outcomes, excluded):
    """How often a case got the same result in every repeat, or None with fewer than two repeats.

    Only scored attempts count, so a timeout in one repeat doesn't make a case disagree. A case with fewer than two
    scored repeats can't agree or disagree and is left out.
    """
    if len({a.repeat for a in attempts}) < 2:
        return None
    by_case = {}
    for attempt in attempts:
        if outcomes[id(attempt)] not in excluded:
            by_case.setdefault(attempt.case_id, []).append(attempt.passed)
    compared = [results for results in by_case.values() if len(results) >= 2]
    agreeing = sum(len(set(results)) == 1 for results in compared)
    return {"cases": len(compared), "agreeing": agreeing, "rate": _share(agreeing, len(compared))}


def build_result(config_id, attempts, *, cold_start_s=None, judge_scale=None, routed=False, scoring_mode=None,
                 stopped_retries=0):
    """Roll a config's attempts into a report `result` dict, plus notes about anything left out.

    Every case must have exactly one attempt in every repeat. The scoring mode determines which outcomes to leave
    out. The pass rate is passed / scored over all repeats; each
    repeat's own rate is listed too. Latency, tokens and cost cover answered attempts. Cost is the mean cost of an
    answered attempt times 100, and it is None unless every answered attempt has a cost. Cost per successful task is
    the cost of every answered attempt over the passes, with the same rule. Time to first token covers only answers
    that were streamed. Reliability covers every attempt, and case agreement needs two or more repeats.
    """
    attempts = list(attempts)
    if not attempts:
        raise ValueError(f"{config_id}: no runs")
    excluded = scoring_contract.excluded_for(scoring_mode)
    cases, repeats = _check_rectangle(attempts)
    outcomes = {id(a): outcome_of(a) for a in attempts}
    scored = [a for a in attempts if outcomes[id(a)] not in excluded]
    per_repeat = [_rate([a for a in scored if a.repeat == n]) for n in repeats]
    pooled = _rate(scored)
    known = [rate for rate in per_repeat if rate is not None]
    categories = sorted({a.category for a in attempts if a.category is not None})
    answered_attempts = [a for a in attempts if outcomes[id(a)] in ANSWERED and not a.blocked]
    seconds = [a.seconds for a in answered_attempts if a.seconds is not None]
    first = [a.first_reply_seconds for a in answered_attempts if a.first_reply_seconds is not None]
    with_tokens = [a for a in answered_attempts if a.input_tokens is not None and a.output_tokens is not None]
    costs = [a.cost_usd for a in answered_attempts]
    passes = sum(outcomes[id(a)] == scoring_contract.PASSED for a in attempts)
    scores = [a.judge_score for a in attempts if a.judge_score is not None]
    notes = []
    if seconds and len(seconds) < len(answered_attempts):
        notes.append(f"{config_id}: {len(answered_attempts) - len(seconds)} of {len(answered_attempts)} runs have no "
                     "timing and are left out of latency.")
    unpriced = sum(cost is None for cost in costs)
    if unpriced and unpriced < len(costs):
        notes.append(f"{config_id}: {unpriced} of {len(costs)} answered runs have no cost, so cost per 100 "
                     "conversations is not shown.")
    blocked = sum(outcomes[id(a)] == scoring_contract.BLOCKED for a in attempts)
    if blocked and scoring_contract.BLOCKED not in excluded:
        notes.append(f"{config_id}: {blocked} of {len(attempts)} runs were blocked by the platform content filter, so "
                     "the agent did not answer them. They are not passes and are counted as not passed in the pass "
                     "rate, but they are not agent failures.")
    errors = sum(outcomes[id(a)] in scoring_contract.INFRASTRUCTURE for a in attempts)
    if errors:
        notes.append(f"{config_id}: {errors} of {len(attempts)} runs got no answer because of a timeout, an incomplete "
                     "reply or an unreachable agent. That is not the agent's answer, so they are left out of the pass "
                     "rate.")
    picks = {}
    if routed:
        for attempt in attempts:
            if attempt.routed_model:
                picks[attempt.routed_model] = picks.get(attempt.routed_model, 0) + 1
    return {
        "config_id": config_id,
        **({"scoring_mode": scoring_mode} if scoring_mode is not None else {}),
        "repeats": len(repeats),
        "case_count": len(cases),
        "pass_rate": None if pooled is None else {
            "mean": rounded(pooled, POINTS), "min": rounded(min(known), POINTS), "max": rounded(max(known), POINTS),
            "per_repeat": [rounded(rate, POINTS) for rate in per_repeat],
        },
        "category_pass_rates": {name: rounded(_rate([a for a in scored if a.category == name]), POINTS)
                                for name in categories},
        "judge_score": ({"mean": rounded(mean_or_none(scores), 2), "stdev": rounded(stdev_or_none(scores), 2),
                         "scale": judge_scale or "unknown"} if scores else None),
        "latency_s": {
            "p50": rounded(percentile(seconds, 50), SECONDS) if seconds else None,
            "p95": rounded(percentile(seconds, 95), SECONDS) if seconds else None,
            "p99": rounded(percentile(seconds, 99), SECONDS) if seconds else None,
            "first_reply_p50": rounded(percentile(first, 50), SECONDS) if first else None,
            "first_reply_p95": rounded(percentile(first, 95), SECONDS) if first else None,
            # How many answers had a streamed time to first token; the rest were not measured.
            "first_reply_measured": len(first),
        },
        "cold_start_s": cold_start_s,
        "tokens": ({"input_mean": rounded(mean_or_none(a.input_tokens for a in with_tokens), 1),
                    "output_mean": rounded(mean_or_none(a.output_tokens for a in with_tokens), 1)}
                   if with_tokens else None),
        "cost_per_100_conversations_usd": rounded(mean_or_none(costs) * 100, MONEY) if costs and not unpriced else None,
        "cost_per_successful_task_usd": (rounded(sum(costs) / passes, CASE_MONEY)
                                         if costs and not unpriced and passes else None),
        "reliability": reliability(attempts, outcomes, stopped_retries),
        "case_agreement": case_agreement(attempts, outcomes, excluded),
        "case_measurements": case_measurements(attempts),
        "failed_cases": [{"case_id": a.case_id, "category": a.category, "repeat": a.repeat,
                          "reason": "; ".join(a.failures)[:REASON_LIMIT] or "failed", "outcome": outcomes[id(a)]}
                         for a in sorted(attempts, key=lambda a: (a.repeat, a.case_id)) if not a.passed],
        "outcome_counts": scoring_contract.outcome_counts(outcomes.values()),
        "router_picks": dict(sorted(picks.items())) if routed and picks else None,
    }, notes
