"""Numbers for experiment reports. The rollup and the prices live in the shared engine core (workbench/benchmark_core),
which the Lab uses too; this module keeps the names the experiment tools import.
"""
from __future__ import annotations

import sys
from pathlib import Path

WORKBENCH_DIR = Path(__file__).resolve().parents[1] / "workbench"
if str(WORKBENCH_DIR) not in sys.path:
    sys.path.insert(0, str(WORKBENCH_DIR))

from benchmark_core.pricing import call_cost, is_priced, routing_fee_per_million  # noqa: E402,F401
from benchmark_core.results import (  # noqa: E402,F401
    CASE_MONEY,
    MONEY,
    POINTS,
    REASON_LIMIT,
    SECONDS,
    Attempt,
    build_result,
    case_measurements,
    outcome_of,
    stdev_or_none,
)
from benchmark_core.targets import BLOCKED_REASON  # noqa: E402,F401

# The verdict rules and the helpers they use live with the Lab, which recomputes verdicts with them.
from verdict_rules import (  # noqa: E402,F401
    case_outcomes,
    mean_or_none,
    paired_pass_summary,
    pct_change,
    percentile,
    rounded,
)

Run = Attempt
run_outcome = outcome_of


def run_cost(prices, model, input_tokens, cached_tokens, output_tokens, *, routed=False):
    """US dollars for one run at list prices, or None when a count is missing or the model has no listed price."""
    return call_cost(prices, model, input_tokens, cached_tokens, output_tokens, routed=routed)
