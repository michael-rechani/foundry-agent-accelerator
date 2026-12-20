"""Small rules the Lab and the offline evaluation tools both apply.

The Lab image contains only workbench/, and evaluations/ puts workbench/ on sys.path, so
the single copy lives here. The module imports only the standard library, so reading a
regular expression doesn't load the scorecards or the templates. See
docs/reference/shared-plumbing-design.md for what is shared and what is deliberately left as copies.
"""

import datetime
import re

CATEGORIES = frozenset({"grounded", "missing", "conflict", "injection", "decision-boundary"})
DEPLOYMENT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
REPORTED_MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}")

# The keys of each evidence file's rows, in the order the files already use. evaluations/library_runs.py
# writes them and evaluations/scorecards.py reads them, so both import the one definition. A saved run
# holds all of them: the first run becomes an answer row and a metrics row, runs 2 and up become repeat
# rows.
COUNT_KEYS = ("input_tokens", "cached_tokens", "output_tokens")
METRIC_KEYS = ("seconds", *COUNT_KEYS)
ANSWER_ROW = ("case_id", "text", "receipts", "instructions_sha256", "context_sha256", "recorded_on")
METRICS_ROW = ("case_id", "model", *METRIC_KEYS, "instructions_sha256", "context_sha256", "recorded_on")
RUN_ROW = ("case_id", "run", "text", "receipts", "model", *METRIC_KEYS, "instructions_sha256", "context_sha256",
           "recorded_on")
CONTEXT_KEY = "context_sha256"
# Optional on metrics and repeat rows: the model name and version the service reported for the calls of that run
# (for example gpt-5.4-2026-03-05). Rows recorded before it existed stay valid without it.
MODEL_IDENTITY_KEY = "served_model"


def without_context(keys):
    """The keys of a row recorded before the context fingerprint existed. Those rows stay in the evidence
    unchanged, and scorecards.py accepts them only against the committed context baseline."""
    return tuple(key for key in keys if key != CONTEXT_KEY)


def is_int(value):
    """A real integer. True and False are not integers here (#166)."""
    return isinstance(value, int) and not isinstance(value, bool)


def is_number(value):
    """An integer or a float, but not True or False."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def valid_date(value):
    """Whether the text is a real calendar date written exactly as YYYY-MM-DD."""
    value = str(value)
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        return False
    return re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is not None


def is_profile_map(value, profiles):
    """Whether this maps only the given model profiles to valid deployment names."""
    return isinstance(value, dict) and all(
        profile in profiles and isinstance(name, str) and DEPLOYMENT_NAME.fullmatch(name) is not None
        for profile, name in value.items()
    )