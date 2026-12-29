"""The experiment verdict rules, re-exported from workbench/verdict_rules.py.

The Lab image ships only workbench/, and it recomputes verdicts when it serves a report. Keeping the rules there
means the Lab, `experiments.py compare` and the Markdown summary use one copy and can't disagree.
"""
from __future__ import annotations

import experiments_stats  # noqa: F401 - puts workbench/ on sys.path
from verdict_rules import (  # noqa: F401
    DEFAULT_THRESHOLDS,
    LIMIT_KEYS,
    NOT_RECOMPUTABLE,
    VERDICT_RULES_VERSION,
    case_agent,
    compare_all,
    compare_pair,
    floor_problems,
    recompute,
    served_comparisons,
    thresholds_from,
)
