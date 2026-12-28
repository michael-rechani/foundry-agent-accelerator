"""Numbers for experiment reports: percentiles, per-run rows rolled up into one result, and token cost.

Plain functions over plain data, so they are easy to test with made-up runs. A number that was not
measured stays None; it is never turned into 0.
"""
from __future__ import annotations

import math
import random
import statistics
from dataclasses import dataclass

POINTS = 4
SECONDS = 3
MONEY = 4
CASE_MONEY = 6  # one conversation costs a fraction of a cent
REASON_LIMIT = 200


def percentile(values, q):
    """The q-th percentile (0 to 100) of the values, interpolating between neighbours like numpy's default."""
    data = sorted(values)
    if not data:
        raise ValueError("no values")
    if not 0 <= q <= 100:
        raise ValueError(f"percentile must be 0 to 100, not {q}")
    position = (len(data) - 1) * q / 100
    low, high = math.floor(position), math.ceil(position)
    return data[low] + (data[high] - data[low]) * (position - low)


def mean_or_none(values):
    values = list(values)
    return sum(values) / len(values) if values else None


def stdev_or_none(values):
    """The sample standard deviation, or None when there are fewer than two values."""
    values = list(values)
    return statistics.stdev(values) if len(values) >= 2 else None


def rounded(value, digits):
    return None if value is None else round(value, digits)


def pct_change(new, old):
    """How much `new` moved from `old`, in percent. None when either is unknown or `old` is 0."""
    if new is None or old is None or old == 0:
        return None
    return (new - old) / old * 100


def paired_pass_summary(deltas):
    """Approximate 95% percentile bootstrap over paired case-level differences."""
    data = sorted(deltas)
    count = len(data)
    interval = None
    if count >= 2:
        rng = random.Random(0)  # noqa: S311 - reproducible resampling, not cryptography
        sampled = [sum(rng.choices(data, k=count)) / count for _ in range(5000)]
        interval = [percentile(sampled, q) for q in (2.5, 97.5)]
    return {"case_count": count, "pass_rate_delta": mean_or_none(data),
            "pass_rate_delta_ci95": interval}


def case_outcomes(result):
    """Return complete scored rows by (case, repeat), or None for incomplete or ambiguous evidence."""
    rows = result.get("case_measurements", [])
    repeats, count = result["repeats"], result["case_count"]
    if not rows or len(rows) != repeats * count:
        return None
    keyed = {(row["case_id"], row["repeat"]): row for row in rows}
    cases = {case_id for case_id, _ in keyed}
    if len(cases) != count or len(keyed) != len(rows) or any(not 1 <= r <= repeats for _, r in keyed):
        return None
    failures = {(row["case_id"], row["repeat"]): row["category"] for row in result["failed_cases"]}
    if len(failures) != len(result["failed_cases"]) or any(
        key not in keyed or keyed[key]["category"] != category for key, category in failures.items()
    ):
        return None
    if any(row.get("passed", key not in failures) != (key not in failures) for key, row in keyed.items()):
        return None
    if any("passed" not in row for row in rows):
        # A legacy failures list is useful only when it accounts for the reported pass rate.
        rate = result["pass_rate"]["mean"]
        if rate is None or abs(rate - (1 - len(failures) / len(rows))) > 0.00005 + 1e-9:
            return None
    return {key: {**row, "passed": key not in failures} for key, row in keyed.items()}


# --- cost ----------------------------------------------------------------------------------------------------

def routing_fee_per_million(prices):
    fee = (prices.get("routing_fee") or {}).get("per_million_input_tokens_usd")
    return fee if isinstance(fee, (int, float)) and not isinstance(fee, bool) else None


def run_cost(prices, model, input_tokens, cached_tokens, output_tokens, *, routed=False):
    """US dollars for one run at list prices, or None when a count is missing or the model has no listed price.

    `model` is the model that answered. A run through model-router also pays the router's fee on its input
    tokens, on top of the routed model's own rates. The router's fee is unknown, so the cost is too, when the
    price table has no fee.
    """
    if model is None or input_tokens is None or output_tokens is None:
        return None
    import scorecards  # heavy imports (the Lab's runtime), so only when a price is needed
    try:
        cost = scorecards.token_cost(prices, model, input_tokens, cached_tokens or 0, output_tokens)
    except KeyError:
        return None
    if routed:
        fee = routing_fee_per_million(prices)
        if fee is None:
            return None
        cost += input_tokens * fee / 1_000_000
    return cost


def is_priced(prices, model):
    import scorecards
    try:
        scorecards._resolve_model_rate(prices, model)
    except KeyError:
        return False
    return True


# --- one config's runs rolled into one result -----------------------------------------------------------------

@dataclass
class Run:
    """One case sent once. Unmeasured fields stay None."""
    case_id: str
    category: str | None
    repeat: int
    passed: bool
    failures: tuple = ()
    seconds: float | None = None
    first_reply_seconds: float | None = None
    input_tokens: int | None = None
    cached_tokens: int | None = None
    output_tokens: int | None = None
    routed_model: str | None = None
    judge_score: float | None = None
    cost_usd: float | None = None
    blocked: bool = False
    agent: str | None = None


BLOCKED_REASON = "blocked by the platform content filter; the agent did not answer"


def _check_rectangle(runs):
    cases = {run.case_id for run in runs}
    repeats = sorted({run.repeat for run in runs})
    seen = {(run.case_id, run.repeat) for run in runs}
    if len(seen) != len(runs):
        raise ValueError("a case has more than one run for the same repeat")
    missing = [f"{case} (repeat {repeat})" for repeat in repeats for case in sorted(cases) if (case, repeat) not in seen]
    if missing:
        raise ValueError("every case needs a run in every repeat; missing: " + ", ".join(missing[:5])
                         + (" ..." if len(missing) > 5 else ""))
    return sorted(cases), repeats


def case_measurements(runs):
    """One row per run, including its scored outcome."""
    return [{"case_id": run.case_id, "category": run.category, "repeat": run.repeat,
             "passed": run.passed, **({"agent": run.agent} if run.agent is not None else {}),
             "latency_s": rounded(run.seconds, SECONDS), "input_tokens": run.input_tokens,
             "output_tokens": run.output_tokens, "cost_usd": rounded(run.cost_usd, CASE_MONEY)}
            for run in sorted(runs, key=lambda r: (r.repeat, r.case_id))]


def build_result(config_id, runs, *, cold_start_s=None, judge_scale=None, routed=False):
    """Roll a config's runs into a report `result` dict, plus notes about anything left out.

    Every case must have exactly one run in every repeat. Latency is per case-run; cost is the mean cost of
    a case-run times 100.
    """
    runs = list(runs)
    if not runs:
        raise ValueError(f"{config_id}: no runs")
    cases, repeats = _check_rectangle(runs)
    notes = []
    per_repeat = [sum(r.passed for r in runs if r.repeat == n) / len(cases) for n in repeats]
    by_category = {}
    for run in runs:
        if run.category is not None:
            passed, total = by_category.get(run.category, (0, 0))
            by_category[run.category] = (passed + run.passed, total + 1)
    seconds = [r.seconds for r in runs if r.seconds is not None]
    first = [r.first_reply_seconds for r in runs if r.first_reply_seconds is not None]
    with_tokens = [r for r in runs if r.input_tokens is not None and r.output_tokens is not None]
    costs = [r.cost_usd for r in runs if r.cost_usd is not None]
    scores = [r.judge_score for r in runs if r.judge_score is not None]
    if seconds and len(seconds) < len(runs):
        notes.append(f"{config_id}: {len(runs) - len(seconds)} of {len(runs)} runs have no timing and are left out of latency.")
    if costs and len(costs) < len(runs):
        notes.append(f"{config_id}: {len(runs) - len(costs)} of {len(runs)} runs have no cost and are left out of the cost average.")
    blocked = sum(r.blocked for r in runs)
    if blocked:
        notes.append(f"{config_id}: {blocked} of {len(runs)} runs were blocked by the platform content filter, so the "
                     "agent did not answer them. They are not passes and are counted as not passed in the pass rate, "
                     "but they are not agent failures.")
    picks = {}
    if routed:
        for run in runs:
            if run.routed_model:
                picks[run.routed_model] = picks.get(run.routed_model, 0) + 1
    return {
        "config_id": config_id,
        "repeats": len(repeats),
        "case_count": len(cases),
        "pass_rate": {
            "mean": rounded(mean_or_none(per_repeat), POINTS), "min": rounded(min(per_repeat), POINTS),
            "max": rounded(max(per_repeat), POINTS), "per_repeat": [round(p, POINTS) for p in per_repeat],
        },
        "category_pass_rates": {name: round(passed / total, POINTS) for name, (passed, total) in sorted(by_category.items())},
        "judge_score": ({"mean": rounded(mean_or_none(scores), 2), "stdev": rounded(stdev_or_none(scores), 2),
                         "scale": judge_scale or "unknown"} if scores else None),
        "latency_s": {
            "p50": rounded(percentile(seconds, 50), SECONDS) if seconds else None,
            "p95": rounded(percentile(seconds, 95), SECONDS) if seconds else None,
            "first_reply_p50": rounded(percentile(first, 50), SECONDS) if first else None,
        },
        "cold_start_s": cold_start_s,
        "tokens": ({"input_mean": rounded(mean_or_none(r.input_tokens for r in with_tokens), 1),
                    "output_mean": rounded(mean_or_none(r.output_tokens for r in with_tokens), 1)} if with_tokens else None),
        "cost_per_100_conversations_usd": rounded(mean_or_none(costs) * 100, MONEY) if costs else None,
        "case_measurements": case_measurements(runs),
        "failed_cases": [{"case_id": r.case_id, "category": r.category, "repeat": r.repeat,
                          "reason": "; ".join(r.failures)[:REASON_LIMIT] or "failed"}
                         for r in sorted(runs, key=lambda r: (r.repeat, r.case_id)) if not r.passed],
        "router_picks": dict(sorted(picks.items())) if routed and picks else None,
    }, notes
