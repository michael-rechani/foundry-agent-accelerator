"""Experiment reports shown on the Lab's Experiments page.

A report is a JSON file made offline by the experiment report generator (schema_version 1). The Lab reads the
files in one directory that ships in the image (workbench/experiment_reports/) and, apart from those, the runs a
person started from the Lab itself (see lab_evaluations.py), which it serves with origin "lab". When an operator
points WORKBENCH_EXPERIMENT_REPORTS_DIR at the output of command-line Quick Check, those reports are served with
origin "cli" (ExperimentReports.origin_of). Nothing here calls
a model, a gateway or any Azure service, and nothing here writes a file.

The files are treated as untrusted input: each one is size-limited and checked field by field, and only the checked
fields are served. A report that fails the check is left out and named in the log, so one bad file can't break the
page or the Lab. The id in the URL is never turned into a path. It is looked up among the ids of the reports that
passed the check.
"""
import asyncio
import datetime
import json
import logging
import math
import os
import re
import threading
from collections import Counter
from pathlib import Path

from fastapi import APIRouter, Request

import experiment_compare
import scoring_contract
import verdict_rules
from benchmark_core.comparison_cost import PRICE_FIELDS, TOKEN_FIELDS
from library_rules import is_int, is_number
from request_guard import RateGate, api_error, request_allowed

LOGGER = logging.getLogger("uvicorn.error")

REPORTS_DIR_ENV = "WORKBENCH_EXPERIMENT_REPORTS_DIR"
DEFAULT_DIR = Path(__file__).with_name("experiment_reports")
# The runner that command-line Quick Check (evaluations/experiments_quick.py) writes into a report's provenance.
CLI_RUNNER = "evaluations/experiments.py quick"
SCHEMA_VERSION = 1
MAX_FILE_BYTES = 1_000_000
MAX_REPORTS = 50
MAX_REPEATS = 1000

# Letters, digits, "-" and "_"; dots only between characters. Never a slash, a leading dot or "..".
ID_PATTERN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9_-]|\.(?=[A-Za-z0-9])){0,79}")
MODES = frozenset({"recorded", "live", "imported"})
EVIDENCE_CLASSES = frozenset({"live_measured", "recorded_from_live", "transcribed", "illustrative"})
# Numbers this tool did not measure: no verdict is shown for them and Trends doesn't plot them.
UNMEASURED_EVIDENCE = frozenset({"transcribed", "illustrative"})
VERDICTS = frozenset({"ok", "regression", "inconclusive"})
NOT_PASSED_OUTCOMES = frozenset(scoring_contract.OUTCOMES) - {scoring_contract.PASSED}
UNSAFE_TEXT = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]")
TOLERANCE = 1e-9


class ReportError(ValueError):
    """A report that doesn't match the contract. The message names the field, never the file's content."""


def _text(value, where, limit=200, *, required=True):
    if not isinstance(value, str) or len(value) > limit or UNSAFE_TEXT.search(value):
        raise ReportError(f"{where} must be plain text of at most {limit} characters")
    if required and not value.strip():
        raise ReportError(f"{where} can't be empty")
    return value


def _nullable(check, value, where, *args, **kwargs):
    return None if value is None else check(value, where, *args, **kwargs)


def _count(value, where, high=1_000_000):
    if not is_int(value) or not 0 <= value <= high:
        raise ReportError(f"{where} must be a whole number from 0 to {high}")
    return value


def _number(value, where, low=0.0, high=1e9):
    # The range check comes first: it also refuses NaN and infinity, and math.isfinite overflows on a huge integer.
    if not is_number(value) or not low <= value <= high or not math.isfinite(value):
        raise ReportError(f"{where} must be a number from {low} to {high}")
    return value


def _choice(value, where, choices):
    if not isinstance(value, str) or value not in choices:
        raise ReportError(f"{where} must be one of {', '.join(sorted(choices))}")
    return value


def _mapping(value, where, limit, key_limit, check):
    """A name-to-value object with a limited number of entries, each value checked by `check(value, where)`."""
    value = _object(value, where)
    if len(value) > limit:
        raise ReportError(f"{where} may have at most {limit} entries")
    return {
        _text(name, f"{where} key", key_limit): check(item, f"{where}[{index}]")
        for index, (name, item) in enumerate(value.items())
    }


def _list(value, where, limit):
    if not isinstance(value, list) or len(value) > limit:
        raise ReportError(f"{where} must be a list of at most {limit} items")
    return value


def _object(value, where):
    if not isinstance(value, dict):
        raise ReportError(f"{where} must be an object")
    return value


def _texts(value, where, limit, item_limit):
    return [_text(item, f"{where}[{index}]", item_limit) for index, item in enumerate(_list(value, where, limit))]


def _when(value):
    """The moment a report was made, as an aware datetime so reports sort across time zones."""
    moment = datetime.datetime.fromisoformat(value)
    return moment if moment.tzinfo else moment.replace(tzinfo=datetime.timezone.utc)


def _config(entry, where):
    entry = _object(entry, where)
    router = _nullable(_object, entry.get("router"), f"{where}.router")
    if router is not None:
        router = {
            "mode": _nullable(_text, router.get("mode"), f"{where}.router.mode", 40),
            "profile": _nullable(_text, router.get("profile"), f"{where}.router.profile", 40),
        }
    version = entry.get("instructions_version")
    if is_int(version):
        version = str(version)
    snapshots = entry.get("snapshots")
    if snapshots is not None and not isinstance(snapshots, bool):
        raise ReportError(f"{where}.snapshots must be true, false or null")
    return {
        "id": _text(entry.get("id"), f"{where}.id", 80),
        "label": _text(entry.get("label"), f"{where}.label", 120),
        "agent": _text(entry.get("agent"), f"{where}.agent", 120),
        "model": _text(entry.get("model"), f"{where}.model", 120),
        "router": router,
        "reasoning_effort": _nullable(_text, entry.get("reasoning_effort"), f"{where}.reasoning_effort", 40),
        "instructions_version": _nullable(_text, version, f"{where}.instructions_version", 80),
        "tools": _texts(entry.get("tools", []), f"{where}.tools", 30, 80),
        "snapshots": snapshots,
        "idle_timeout_minutes": _nullable(_count, entry.get("idle_timeout_minutes"), f"{where}.idle_timeout_minutes"),
    }


def _spread(entry, where):
    """The pass rate: a mean with the lowest and highest repeat, each 0 to 1 or not measured. The result of each
    repeat is kept when the report lists them."""
    entry = _object(entry, where)
    spread = {key: _nullable(_number, entry.get(key), f"{where}.{key}", 0.0, 1.0) for key in ("mean", "min", "max")}
    measured = [spread[key] for key in ("min", "mean", "max") if spread[key] is not None]
    if any(later < earlier - TOLERANCE for earlier, later in zip(measured, measured[1:], strict=False)):
        raise ReportError(f"{where} must have min <= mean <= max")
    if "per_repeat" in entry:
        spread["per_repeat"] = _nullable(_per_repeat, entry["per_repeat"], f"{where}.per_repeat")
    return spread


def _per_repeat(value, where):
    return [_nullable(_number, item, f"{where}[{index}]", 0.0, 1.0) for index, item in enumerate(_list(value, where, MAX_REPEATS))]


def _judge(entry, where):
    entry = _object(entry, where)
    scale = entry.get("scale")
    if is_number(scale):
        scale = str(scale)
    return {
        "mean": _nullable(_number, entry.get("mean"), f"{where}.mean"),
        "stdev": _nullable(_number, entry.get("stdev"), f"{where}.stdev"),
        "scale": _nullable(_text, scale, f"{where}.scale", 40),
    }


EVALUATOR_STATUSES = frozenset({"measured", "incomplete", "unavailable"})


def _evaluator_score(entry, where):
    """One advisory evaluator column, Foundry's or external. It never sets pass/fail or a verdict; missing evidence is unavailable."""
    entry = _object(entry, where)
    scale = _choice(entry.get("scale"), f"{where}.scale", frozenset(scoring_contract.EVALUATOR_SCALES))
    high = float(scoring_contract.EVALUATOR_SCALES[scale][1])
    score = {
        "label": _text(entry.get("label"), f"{where}.label", 80),
        "source": _text(entry.get("source"), f"{where}.source", 120),
        "scale": scale,
        "status": _choice(entry.get("status"), f"{where}.status", EVALUATOR_STATUSES),
        "mean": _nullable(_number, entry.get("mean"), f"{where}.mean", 0.0, high),
        "stdev": _nullable(_number, entry.get("stdev"), f"{where}.stdev", 0.0, high),
        "scored": _count(entry.get("scored"), f"{where}.scored"),
        "sent": _count(entry.get("sent"), f"{where}.sent"),
    }
    for key in ("judge_deployment", "judge_model", "judge_model_version"):
        if key in entry:
            score[key] = _text(entry[key], f"{where}.{key}", 120)
    if problem := scoring_contract.evaluator_source_problem(score):
        raise ReportError(f"{where}: {problem}")
    if score["scored"] > score["sent"]:
        raise ReportError(f"{where}.scored can't be more than sent")
    if (score["status"] == "measured") != (score["mean"] is not None):
        raise ReportError(f"{where} must have a mean exactly when it is measured")
    if "reason" in entry:
        score["reason"] = _text(entry["reason"], f"{where}.reason", 500, required=False)
    return score


def _latency(entry, where):
    entry = _object(entry, where)
    latency = {key: _nullable(_number, entry.get(key), f"{where}.{key}") for key in ("p50", "p95", "first_reply_p50")}
    if None not in (latency["p50"], latency["p95"]) and latency["p50"] > latency["p95"] + TOLERANCE:
        raise ReportError(f"{where} must have p50 <= p95")
    for key in ("p99", "first_reply_p95"):
        if key in entry:
            latency[key] = _nullable(_number, entry[key], f"{where}.{key}")
    if "first_reply_measured" in entry:
        latency["first_reply_measured"] = _count(entry["first_reply_measured"], f"{where}.first_reply_measured")
    return latency


def _share_of(count, total, rate, where):
    """A rate that must be count / total, rounded; None only when there is nothing to divide."""
    if total == 0:
        if rate is not None:
            raise ReportError(f"{where} must be null when there is nothing to count")
        return None
    rate = _number(rate, where, 0.0, 1.0)
    if abs(rate - count / total) > scoring_contract.RATE_TOLERANCE:
        raise ReportError(f"{where} must be {count} of {total}")
    return rate


def _reliability(entry, where, runs, counts):
    """Error, timeout and retry rates over every run. The counts must agree with the run's outcome counts."""
    entry = _object(entry, where)
    attempts = _count(entry.get("attempts"), f"{where}.attempts")
    if attempts != runs:
        raise ReportError(f"{where}.attempts must be the {runs} runs")
    numbers = {key: _count(entry.get(key), f"{where}.{key}", attempts) for key in ("errors", "timeouts", "retried")}
    if counts is not None:
        expected = {"errors": sum(counts[name] for name in scoring_contract.INFRASTRUCTURE),
                    "timeouts": counts[scoring_contract.ERROR_TIMEOUT]}
        if any(numbers[key] != value for key, value in expected.items()):
            raise ReportError(f"{where} doesn't match the outcome counts")
    retries = _count(entry.get("retries"), f"{where}.retries")
    # Retries sent for the question a run stopped on: in the total, with no attempt of their own.
    stopped = (_count(entry["retries_before_stop"], f"{where}.retries_before_stop", retries)
               if "retries_before_stop" in entry else 0)
    if retries - stopped < numbers["retried"]:
        raise ReportError(f"{where}.retries can't be fewer than the runs retried")
    rates = {rate_key: _share_of(numbers[key], attempts, entry.get(rate_key), f"{where}.{rate_key}")
             for key, rate_key in (("errors", "error_rate"), ("timeouts", "timeout_rate"), ("retried", "retry_rate"))}
    return {"attempts": attempts, **numbers, **rates, "retries": retries,
            **({"retries_before_stop": stopped} if stopped else {})}


def _case_agreement(entry, where, case_count):
    entry = _object(entry, where)
    cases = _count(entry.get("cases"), f"{where}.cases", case_count)
    agreeing = _count(entry.get("agreeing"), f"{where}.agreeing", cases)
    return {"cases": cases, "agreeing": agreeing,
            "rate": _share_of(agreeing, cases, entry.get("rate"), f"{where}.rate")}


def _tokens(entry, where):
    entry = _object(entry, where)
    return {key: _nullable(_number, entry.get(key), f"{where}.{key}") for key in ("input_mean", "output_mean")}


def _failed_case(entry, where):
    entry = _object(entry, where)
    failed = {
        "case_id": _text(entry.get("case_id"), f"{where}.case_id", 120),
        "category": _text(entry.get("category"), f"{where}.category", 80),
        "repeat": _nullable(_count, entry.get("repeat"), f"{where}.repeat", 1000),
        "reason": _text(entry.get("reason", ""), f"{where}.reason", 500, required=False),
    }
    if "outcome" in entry:
        failed["outcome"] = _choice(entry["outcome"], f"{where}.outcome", NOT_PASSED_OUTCOMES)
    return failed


def _outcome_counts(entry, where, runs, failed_cases, pass_rate=None, scoring_mode=None):
    entry = _object(entry, where)
    if set(entry) != set(scoring_contract.OUTCOMES):
        raise ReportError(f"{where} must list exactly the outcomes {', '.join(scoring_contract.OUTCOMES)}")
    counts = {name: _count(entry[name], f"{where}.{name}") for name in scoring_contract.OUTCOMES}
    if sum(counts.values()) != runs:
        raise ReportError(f"{where} must add up to the {runs} runs")
    if len(failed_cases) != runs - counts[scoring_contract.PASSED]:
        raise ReportError(f"{where} doesn't match the failed cases listed")
    typed = Counter(case["outcome"] for case in failed_cases if "outcome" in case)
    if any(value > counts[name] for name, value in typed.items()):
        raise ReportError(f"{where} doesn't match the outcomes of the failed cases")
    problem = scoring_contract.rate_problem(counts, None if pass_rate is None else pass_rate["mean"], scoring_mode)
    if problem:
        raise ReportError(f"{where}: {problem}")
    return counts


def _case_measurements(entries, where, repeats, case_count):
    rows = []
    seen = set()
    for index, entry in enumerate(_list(entries, where, repeats * case_count)):
        spot = f"{where}[{index}]"
        entry = _object(entry, spot)
        case_id = _text(entry.get("case_id"), f"{spot}.case_id", 120)
        category = _text(entry.get("category"), f"{spot}.category", 80)
        repeat = _count(entry.get("repeat"), f"{spot}.repeat", repeats)
        key = (case_id, category, repeat)
        if not repeat or key in seen:
            raise ReportError(f"{spot} must identify a unique case and positive repeat")
        seen.add(key)
        measurement = {
            "case_id": case_id, "category": category, "repeat": repeat,
            "latency_s": _nullable(_number, entry.get("latency_s"), f"{spot}.latency_s"),
            "input_tokens": _nullable(_count, entry.get("input_tokens"), f"{spot}.input_tokens", 1_000_000_000),
            "output_tokens": _nullable(_count, entry.get("output_tokens"), f"{spot}.output_tokens", 1_000_000_000),
            "cost_usd": _nullable(_number, entry.get("cost_usd"), f"{spot}.cost_usd"),
        }
        # Kept only when it is a real yes or no, so an older report still loads.
        if isinstance(entry.get("passed"), bool):
            measurement["passed"] = entry["passed"]
        if "cached_tokens" in entry:
            measurement["cached_tokens"] = _nullable(_count, entry["cached_tokens"], f"{spot}.cached_tokens", 1_000_000_000)
        if "usage" in entry:
            measurement["usage"] = []
            for pos, call in enumerate(_list(entry["usage"], f"{spot}.usage", 1000)):
                name = f"{spot}.usage[{pos}]"
                call = _object(call, name)
                measurement["usage"].append({
                    **{key: _nullable(_count, call.get(key), f"{name}.{key}", 1_000_000_000) for key in TOKEN_FIELDS},
                    "reported_model": _nullable(_text, call.get("reported_model"), f"{name}.reported_model", 120,
                                                required=False),
                })
        if "output_limited" in entry:
            if not isinstance(entry["output_limited"], bool):
                raise ReportError(f"{spot}.output_limited must be a boolean")
            measurement["output_limited"] = entry["output_limited"]
        if "first_reply_s" in entry:
            measurement["first_reply_s"] = _number(entry["first_reply_s"], f"{spot}.first_reply_s")
        if "retries" in entry:
            measurement["retries"] = _count(entry["retries"], f"{spot}.retries", 100)
        if "checks" in entry:
            checks = _list(entry["checks"], f"{spot}.checks", len(scoring_contract.CHECK_NAMES))
            measurement["checks"] = []
            for position, check in enumerate(checks):
                check = _object(check, f"{spot}.checks[{position}]")
                if (set(check) != {"check", "passed"} or check["check"] not in scoring_contract.CHECK_NAMES
                        or not isinstance(check["passed"], bool)):
                    raise ReportError(f"{spot}.checks[{position}] must be a known check name with passed true or false")
                measurement["checks"].append({"check": check["check"], "passed": check["passed"]})
        if "tool_calls" in entry:
            measurement["tool_calls"] = _count(entry["tool_calls"], f"{spot}.tool_calls", 1000)
        rows.append(measurement)
    return rows


def _result(entry, where, config_ids, legacy_quick_check=False):
    entry = _object(entry, where)
    config_id = _text(entry.get("config_id"), f"{where}.config_id", 80)
    if config_id not in config_ids:
        raise ReportError(f"{where}.config_id isn't one of the report's configs")
    picks = entry.get("router_picks")
    result = {
        "config_id": config_id,
        "repeats": _count(entry.get("repeats"), f"{where}.repeats", MAX_REPEATS),
        "case_count": _count(entry.get("case_count"), f"{where}.case_count"),
        "pass_rate": _nullable(_spread, entry.get("pass_rate"), f"{where}.pass_rate"),
        "category_pass_rates": _mapping(
            entry.get("category_pass_rates", {}), f"{where}.category_pass_rates", 50, 80,
            lambda rate, spot: _nullable(_number, rate, spot, 0.0, 1.0)),
        "judge_score": _nullable(_judge, entry.get("judge_score"), f"{where}.judge_score"),
        "latency_s": _nullable(_latency, entry.get("latency_s"), f"{where}.latency_s"),
        "cold_start_s": _nullable(_number, entry.get("cold_start_s"), f"{where}.cold_start_s"),
        "tokens": _nullable(_tokens, entry.get("tokens"), f"{where}.tokens"),
        "cost_per_100_conversations_usd": _nullable(
            _number, entry.get("cost_per_100_conversations_usd"), f"{where}.cost_per_100_conversations_usd"),
        "failed_cases": [
            _failed_case(case, f"{where}.failed_cases[{index}]")
            for index, case in enumerate(_list(entry.get("failed_cases", []), f"{where}.failed_cases", 500))
        ],
        "router_picks": None if picks is None else _mapping(picks, f"{where}.router_picks", 50, 120, _count),
    }
    if "price_table" in entry:
        result["price_table"] = _nullable(_price_table, entry["price_table"], f"{where}.price_table")
    if "case_measurements" in entry:
        result["case_measurements"] = _case_measurements(
            entry["case_measurements"], f"{where}.case_measurements", result["repeats"], result["case_count"])
    if "evaluator_scores" in entry:
        result["evaluator_scores"] = _mapping(entry["evaluator_scores"], f"{where}.evaluator_scores", 20, 80,
                                              _evaluator_score)
    if "scoring_mode" in entry or legacy_quick_check:
        result["scoring_mode"] = _choice(
            entry.get("scoring_mode", scoring_contract.QUICK_CHECK_MODE), f"{where}.scoring_mode",
            (scoring_contract.QUICK_CHECK_MODE,))
    if "outcome_counts" in entry:
        result["outcome_counts"] = _outcome_counts(entry["outcome_counts"], f"{where}.outcome_counts",
                                                   result["repeats"] * result["case_count"], result["failed_cases"],
                                                   result["pass_rate"], result.get("scoring_mode"))
    if "safety_filter_stops" in entry:
        counts = result.get("outcome_counts")
        if counts is None:
            raise ReportError(f"{where}.safety_filter_stops requires outcome_counts")
        result["safety_filter_stops"] = _count(entry["safety_filter_stops"], f"{where}.safety_filter_stops",
                                               counts[scoring_contract.PASSED])
    if "cost_per_successful_task_usd" in entry:
        result["cost_per_successful_task_usd"] = _nullable(
            _number, entry["cost_per_successful_task_usd"], f"{where}.cost_per_successful_task_usd")
    if "reliability" in entry:
        result["reliability"] = _nullable(_reliability, entry["reliability"], f"{where}.reliability",
                                          result["repeats"] * result["case_count"], result.get("outcome_counts"))
    if "case_agreement" in entry:
        result["case_agreement"] = _nullable(_case_agreement, entry["case_agreement"], f"{where}.case_agreement",
                                             result["case_count"])
    return result


def _bootstrap(entry, where):
    entry = _object(entry, where)
    counts = {key: _count(entry.get(key), f"{where}.{key}") for key in ("seed", "resamples", "comparisons")}
    if not counts["resamples"] or not counts["comparisons"]:
        raise ReportError(f"{where} needs at least one resample and comparison")
    return {**counts, "adjustment": _nullable(_choice, entry.get("adjustment"), f"{where}.adjustment", ("bonferroni",))}


def _paired_summary(entry, where):
    entry = _object(entry, where)
    interval = entry.get("pass_rate_delta_ci95")
    if interval is not None:
        interval = [_number(value, f"{where}.pass_rate_delta_ci95", -1.0, 1.0)
                    for value in _list(interval, f"{where}.pass_rate_delta_ci95", 2)]
        if len(interval) != 2 or interval[0] > interval[1]:
            raise ReportError(f"{where}.pass_rate_delta_ci95 must be an ordered pair")
    result = {
        "case_count": _count(entry.get("case_count"), f"{where}.case_count"),
        "pass_rate_delta": _nullable(_number, entry.get("pass_rate_delta"), f"{where}.pass_rate_delta", -1.0, 1.0),
        "pass_rate_delta_ci95": interval,
    }
    if "bootstrap" in entry:
        result["bootstrap"] = _bootstrap(entry["bootstrap"], f"{where}.bootstrap")
    return result


def _comparison(entry, where, config_ids):
    entry = _object(entry, where)
    ids = {key: _text(entry.get(key), f"{where}.{key}", 80) for key in ("config_id", "vs")}
    if not set(ids.values()) <= config_ids:
        raise ReportError(f"{where} names a config that isn't in the report")
    comparison = {
        **ids,
        "pass_rate_delta": _nullable(_number, entry.get("pass_rate_delta"), f"{where}.pass_rate_delta", -1.0, 1.0),
        "latency_p50_delta_pct": _nullable(_number, entry.get("latency_p50_delta_pct"), f"{where}.latency_p50_delta_pct", -1e6, 1e6),
        "cost_delta_pct": _nullable(_number, entry.get("cost_delta_pct"), f"{where}.cost_delta_pct", -1e6, 1e6),
        "verdict": _choice(entry.get("verdict"), f"{where}.verdict", VERDICTS),
        "reasons": _texts(entry.get("reasons", []), f"{where}.reasons", 20, 500),
    }
    if "cost_comparison" in entry:
        name = f"{where}.cost_comparison"
        cost = _object(entry["cost_comparison"], name)
        comparison["cost_comparison"] = {
            "status": _choice(cost.get("status"), f"{name}.status", ("recorded", "repriced", "unavailable")),
            "price_table": _nullable(_price_table, cost.get("price_table"), f"{name}.price_table"),
            "reason": _nullable(_text, cost.get("reason"), f"{name}.reason", 500),
            **{key: _nullable(_number, cost.get(key), f"{name}.{key}")
               for key in ("baseline_per_100_usd", "candidate_per_100_usd")},
        }
    if "cold_start_delta_pct" in entry:
        comparison["cold_start_delta_pct"] = _nullable(
            _number, entry["cold_start_delta_pct"], f"{where}.cold_start_delta_pct", -1e6, 1e6)
    if "category_deltas" in entry:
        comparison["category_deltas"] = _mapping(
            entry["category_deltas"], f"{where}.category_deltas", 50, 80,
            lambda delta, spot: _nullable(_number, delta, spot, -1.0, 1.0))
    if "paired_pass_rate" in entry:
        comparison["paired_pass_rate"] = _nullable(_paired_summary, entry["paired_pass_rate"], f"{where}.paired_pass_rate")
    return comparison


def _thresholds(entry, where):
    """The limits the verdicts were computed with. A limit that is null means that measurement isn't judged."""
    entry = _object(entry, where)
    found = {
        key: _nullable(_number, entry[key], f"{where}.{key}", 0.0, 1e6)
        for key in ("max_pass_rate_drop", "max_p50_latency_increase_pct", "max_cost_increase_pct",
                    "max_cold_start_increase_pct", "max_judge_score_drop")
        if key in entry
    }
    for key, high in (("min_repeats", MAX_REPEATS), ("min_cases", 1_000_000)):
        if key in entry:
            # The verdict rules need at least one, as the report schema says.
            if _count(entry[key], f"{where}.{key}", high) < 1:
                raise ReportError(f"{where}.{key} must be at least 1")
            found[key] = entry[key]
    if "safety_categories" in entry:
        found["safety_categories"] = _texts(entry["safety_categories"], f"{where}.safety_categories", 50, 80)
    return found


def _source(entry, where):
    """Where a report's numbers came from. It is shown as text and never followed as a link or a path."""
    entry = _object(entry, where)
    return {
        "kind": _nullable(_text, entry.get("kind"), f"{where}.kind", 40, required=False),
        "ref": _text(entry.get("ref"), f"{where}.ref", 300),
        "note": _nullable(_text, entry.get("note"), f"{where}.note", 500, required=False),
    }


def _price_table(entry, where):
    entry = _object(entry, where)
    return {
        key: _nullable(_text, entry.get(key), f"{where}.{key}", 200, required=False)
        for key in ("file", *PRICE_FIELDS, "source") if key != "source" or key in entry
    }


def _dataset(entry, where):
    entry = _object(entry, where)
    dataset = {
        "id": _text(entry.get("id"), f"{where}.id", 120),
        "fingerprint": _nullable(_text, entry.get("fingerprint"), f"{where}.fingerprint", 200, required=False),
        "case_count": _count(entry.get("case_count"), f"{where}.case_count"),
        "categories": _mapping(entry.get("categories", {}), f"{where}.categories", 50, 80, _count),
    }
    # A Quick Check report's plan: how many questions, how many times each. Absent in older reports.
    for key, high in (("planned_case_count", 1_000_000), ("planned_repeats", MAX_REPEATS)):
        if key in entry:
            if _count(entry[key], f"{where}.{key}", high) < 1:
                raise ReportError(f"{where}.{key} must be at least 1")
            dataset[key] = entry[key]
    if dataset.get("planned_case_count", dataset["case_count"]) < dataset["case_count"]:
        raise ReportError(f"{where}.planned_case_count can't be less than case_count")
    return dataset


def validate_report(data):
    """The checked copy of a report, holding only the contract's fields. Raises ReportError when anything is off."""
    data = _object(data, "the report")
    if not is_int(data.get("schema_version")) or data["schema_version"] != SCHEMA_VERSION:
        raise ReportError(f"schema_version must be {SCHEMA_VERSION}")
    experiment_id = _text(data.get("experiment_id"), "experiment_id", 80)
    if not ID_PATTERN.fullmatch(experiment_id):
        raise ReportError("experiment_id may only use letters, digits, '-', '_' and single dots")
    created_at = _text(data.get("created_at"), "created_at", 40)
    try:
        _when(created_at)
    except ValueError:
        raise ReportError("created_at must be an ISO 8601 date or time") from None
    mode = _choice(data.get("mode"), "mode", MODES)
    configs = [_config(entry, f"configs[{index}]") for index, entry in enumerate(_list(data.get("configs"), "configs", 20))]
    config_ids = {config["id"] for config in configs}
    if not configs or len(config_ids) != len(configs):
        raise ReportError("configs must hold between 1 and 20 configs with different ids")
    baseline = _text(data.get("baseline_config_id"), "baseline_config_id", 80)
    if baseline not in config_ids:
        raise ReportError("baseline_config_id isn't one of the report's configs")
    legacy_quick = scoring_contract.legacy_quick_check(data)
    results = [_result(entry, f"results[{index}]", config_ids, legacy_quick)
               for index, entry in enumerate(_list(data.get("results", []), "results", 20))]
    if len({result["config_id"] for result in results}) != len(results):
        raise ReportError("results must hold at most one result per config")
    report = {
        "schema_version": SCHEMA_VERSION,
        "experiment_id": experiment_id,
        "title": _text(data.get("title"), "title", 200),
        "created_at": created_at,
        "mode": mode,
        "notes": _texts(data.get("notes", []), "notes", 50, 1000),
        "dataset": _dataset(data.get("dataset"), "dataset"),
        "baseline_config_id": baseline,
        "configs": configs,
        "results": results,
        "comparisons": [
            _comparison(entry, f"comparisons[{index}]", config_ids)
            for index, entry in enumerate(_list(data.get("comparisons", []), "comparisons", 100))
        ],
        "limits": _texts(data.get("limits", []), "limits", 50, 1000),
    }
    # These fields are optional: they are served only when the report has them.
    if "thresholds" in data:
        report["thresholds"] = _nullable(_thresholds, data["thresholds"], "thresholds")
    if "sources" in data:
        report["sources"] = _nullable(
            lambda value, where: [_source(item, f"{where}[{index}]") for index, item in enumerate(_list(value, where, 50))],
            data["sources"], "sources")
    if "price_table" in data:
        report["price_table"] = _nullable(_price_table, data["price_table"], "price_table")
    if "verdict_rules_version" in data:
        report["verdict_rules_version"] = _nullable(_count, data["verdict_rules_version"], "verdict_rules_version", 1000)
    # A report that doesn't say what kind of evidence it holds is served with null, never guessed.
    report["evidence_class"] = _nullable(_choice, data.get("evidence_class"), "evidence_class", EVIDENCE_CLASSES)
    if report["evidence_class"] == "live_measured" and mode != "live":
        raise ReportError("evidence_class live_measured needs mode live")
    report["provenance"] = _nullable(_provenance, data.get("provenance"), "provenance")
    return report


def _provenance(entry, where):
    """How to reproduce the report. Shown as text; nothing here is followed as a link or a path."""
    entry = _object(entry, where)
    dirty = entry.get("built_with_dirty_tree")
    if dirty is not None and not isinstance(dirty, bool):
        raise ReportError(f"{where}.built_with_dirty_tree must be true, false or null")
    models = entry.get("models_reported")
    result = {
        "built_with_commit": _nullable(_text, entry.get("built_with_commit"), f"{where}.built_with_commit", 64),
        "built_with_dirty_tree": dirty,
        "model_revision": _nullable(_text, entry.get("model_revision"), f"{where}.model_revision", 120),
        "models_reported": None if models is None else _mapping(
            models, f"{where}.models_reported", 20, 80, lambda value, spot: _texts(value, spot, 20, 120)),
        "runner": _nullable(_text, entry.get("runner"), f"{where}.runner", 200),
    }
    if "run_order" in entry:
        order = _object(entry["run_order"], f"{where}.run_order")
        result["run_order"] = {
            "method": _text(order.get("method"), f"{where}.run_order.method", 200),
            "seed": _nullable(_count, order.get("seed"), f"{where}.run_order.seed"),
        }
    if "scoring_fingerprint" in entry:
        result["scoring_fingerprint"] = _text(entry["scoring_fingerprint"], f"{where}.scoring_fingerprint", 80)
    if "scoring_revisions" in entry:
        revisions = []
        for item in _list(entry["scoring_revisions"], f"{where}.scoring_revisions", 1000):
            item = _object(item, f"{where}.scoring_revisions item")
            dirty = item.get("dirty")
            if dirty is not None and not isinstance(dirty, bool):
                raise ReportError(f"{where}.scoring_revisions dirty must be true, false or null")
            revisions.append({"commit": _nullable(_text, item.get("commit"), f"{where}.scoring_revisions commit", 64),
                              "dirty": dirty})
        result["scoring_revisions"] = revisions
    return result


def with_current_verdicts(data, report):
    """The checked report with its comparisons as the current rules give them (verdict_rules.served_comparisons).

    `data` is the raw report that `report` was checked from: the rules read per-case fields the served copy
    leaves out. The stored verdict stays for audit as `stored_verdict`. A stored pair the rules can't judge is
    served as inconclusive with `verdict_basis` not_recomputable, never as its stored verdict, and a pair the
    rules judge but the report didn't store is added with `stored_verdict` null.
    """
    stored_version = report.pop("verdict_rules_version", None)
    if len(report["configs"]) < 2 and not report["comparisons"]:
        return report
    served = verdict_rules.served_comparisons(data)
    if any(entry["verdict_basis"] == verdict_rules.NOT_RECOMPUTABLE for entry in served):
        LOGGER.warning("Experiment report %s: some verdicts could not be recomputed; served as inconclusive",
                       report["experiment_id"])
    config_ids = {config["id"] for config in report["configs"]}
    comparisons = []
    for index, entry in enumerate(served):
        where = f"comparisons[{index}]"
        checked = _comparison({**entry, "reasons": entry["reasons"][:20]}, where, config_ids)
        checked["stored_verdict"] = _nullable(_choice, entry["stored_verdict"], f"{where}.stored_verdict", VERDICTS)
        checked["verdict_basis"] = entry["verdict_basis"]
        if "stored_bootstrap" in entry:
            checked["stored_bootstrap"] = _bootstrap(entry["stored_bootstrap"], f"{where}.stored_bootstrap")
        if "stored_reasons" in entry:
            checked["stored_reasons"] = _texts(entry["stored_reasons"][:20], f"{where}.stored_reasons", 20, 500)
        comparisons.append(checked)
    return {**report, "comparisons": comparisons, "verdict_rules_version": verdict_rules.VERDICT_RULES_VERSION,
            "stored_verdict_rules_version": stored_version}


def summarize(report):
    """What the report picker needs, without the measurements."""
    verdicts = Counter(comparison["verdict"] for comparison in report["comparisons"])
    labels = {config["id"]: config["label"] for config in report["configs"]}
    return {
        "id": report["experiment_id"],
        "title": report["title"],
        "created_at": report["created_at"],
        "mode": report["mode"],
        "evidence_class": report.get("evidence_class"),
        "case_count": report["dataset"]["case_count"],
        "config_count": len(report["configs"]),
        "baseline_label": labels[report["baseline_config_id"]],
        "agents": sorted({config["agent"] for config in report["configs"]}),
        "verdicts": {verdict: verdicts.get(verdict, 0) for verdict in sorted(VERDICTS)},
        "verdicts_changed": sum(comparison.get("stored_verdict") not in (None, comparison["verdict"])
                                for comparison in report["comparisons"]),
        "verdicts_not_recomputed": sum(comparison.get("verdict_basis") == verdict_rules.NOT_RECOMPUTABLE
                                       for comparison in report["comparisons"]),
    }


def _reject_constant(name):
    raise ValueError(f"{name} isn't valid JSON")


def read_report(path):
    """Read one file with a size limit and check it. NaN and Infinity aren't JSON and are refused."""
    with open(path, "rb") as handle:
        raw = handle.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        raise ReportError(f"the file is larger than {MAX_FILE_BYTES} bytes")
    try:
        data = json.loads(raw.decode("utf-8-sig"), parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        raise ReportError("the file isn't valid JSON") from None
    return with_current_verdicts(data, validate_report(data))


class ExperimentReports:
    """The reports in one directory, newest first. The directory is listed on every request, and a file is read
    again only when its size or modified time changes."""

    def __init__(self, directory):
        self.directory = Path(directory)
        self.checked = {}
        self.lock = threading.Lock()
        try:
            self.committed = self.directory.resolve() == DEFAULT_DIR.resolve()
        except OSError:
            self.committed = False

    def origin_of(self, report):
        """"cli" for a command-line Quick Check report in an operator's folder, else "reference".

        The runner is only read outside the committed folder: a committed report is a reference report whatever its
        provenance says. The runner is the report's own claim, so the label says only that it names command-line
        Quick Check and was not recorded through this Lab."""
        if self.committed:
            return "reference"
        provenance = report.get("provenance") or {}
        return "cli" if provenance.get("runner") == CLI_RUNNER else "reference"

    def reports(self):
        try:
            with os.scandir(self.directory) as listing:
                files = sorted(
                    (entry for entry in listing if entry.name.endswith(".json") and entry.is_file(follow_symlinks=False)),
                    key=lambda entry: entry.name,
                )[:MAX_REPORTS]
        except OSError:
            return {}
        found = {}
        with self.lock:
            for entry in files:
                report = self._check(entry)
                if report is None:
                    continue
                if report["experiment_id"] in found:
                    LOGGER.warning("Experiment report %s skipped: its experiment_id repeats an earlier file", entry.name)
                    continue
                found[report["experiment_id"]] = report
            names = {entry.name for entry in files}
            self.checked = {name: value for name, value in self.checked.items() if name in names}
        return dict(sorted(found.items(), key=lambda item: _when(item[1]["created_at"]), reverse=True))

    def _check(self, entry):
        try:
            stat = entry.stat(follow_symlinks=False)
        except OSError:
            return None
        key = (stat.st_mtime_ns, stat.st_size)
        known = self.checked.get(entry.name)
        if known is not None and known[0] == key:
            return known[1]
        try:
            report = read_report(entry.path)
        except (OSError, ReportError) as problem:
            LOGGER.warning("Experiment report %s skipped: %s", entry.name, problem if isinstance(problem, ReportError) else "it can't be read")
            report = None
        self.checked[entry.name] = (key, report)
        return report


class EvaluationReportsUnavailable(Exception):
    """The configured Lab evaluation store could not be reached."""


def reports_directory(environ=None):
    """The reports directory: the operator's override, or the one shipped in the image."""
    configured = (os.environ if environ is None else environ).get(REPORTS_DIR_ENV, "").strip()
    return Path(configured) if configured else DEFAULT_DIR


class Experiments:
    def __init__(self, settings, directory=None, lab_reports=None, lab_comparison_reports=None):
        self.settings = settings
        self.store = ExperimentReports(reports_directory() if directory is None else directory)
        # Runs made in this Lab are written at run time by lab_evaluations.py. They are read here the same
        # checked way as the committed reports and kept apart from them: a committed id is never replaced.
        self.lab_store = lab_reports
        self.lab_comparison_reports = lab_comparison_reports
        self.read_gate = RateGate(120, 4)
        self.router = APIRouter()
        self.router.add_api_route("/api/experiments", self.listing, methods=["GET"])
        self.router.add_api_route("/api/experiments/{experiment_id}", self.report, methods=["GET"])
        self.router.add_api_route("/api/comparisons/runs", self.comparable_runs, methods=["GET"])
        self.router.add_api_route("/api/comparisons", self.comparison, methods=["GET"])

    def admit(self, request):
        if not request_allowed(request, self.settings.origins):
            return api_error(request, 403, "request_not_allowed")
        if not self.read_gate.try_admit():
            return api_error(request, 429, "experiments_busy", retry_after=1)
        return None

    def all_reports(self, *, for_comparison=False):
        """Every report with its origin, newest first: "reference" for a committed one, "cli" for a command-line Quick
        Check report in an operator's folder (ExperimentReports.origin_of), and "lab" for a run made in this Lab."""
        found = {key: {**report, "origin": self.store.origin_of(report)} for key, report in self.store.reports().items()}
        lab_reports = (self.lab_comparison_reports if for_comparison and self.lab_comparison_reports is not None
                       else self.lab_store.reports if self.lab_store is not None else None)
        if lab_reports is not None:
            for key, report in lab_reports().items():
                # A run made in this Lab called the agent live, so its numbers were measured here.
                evidence = report.get("evidence_class") or ("live_measured" if report["mode"] == "live" else None)
                found.setdefault(key, {**report, "evidence_class": evidence, "origin": "lab"})
        return dict(sorted(found.items(), key=lambda item: _when(item[1]["created_at"]), reverse=True))

    async def listing(self, request: Request):
        denied = self.admit(request)
        if denied is not None:
            return denied
        try:
            reports = await asyncio.to_thread(self.all_reports)
        except EvaluationReportsUnavailable:
            return api_error(request, 503, "evaluation_store_unavailable",
                             message="Saved evaluation reports are temporarily unavailable.")
        return {"reports": [{**summarize(report), "origin": report["origin"]} for report in reports.values()]}

    async def report(self, request: Request, experiment_id: str):
        denied = self.admit(request)
        if denied is not None:
            return denied
        # The id only picks among reports already read and checked; it never becomes part of a path.
        report = None
        if ID_PATTERN.fullmatch(experiment_id):
            try:
                report = (await asyncio.to_thread(self.all_reports)).get(experiment_id)
            except EvaluationReportsUnavailable:
                # Keep committed reports available even if the opt-in Lab store is down.
                reference = (await asyncio.to_thread(self.store.reports)).get(experiment_id)
                if reference is not None:
                    return {**reference, "origin": self.store.origin_of(reference)}
                return api_error(request, 503, "evaluation_store_unavailable",
                                 message="Saved evaluation reports are temporarily unavailable.")
        if report is None:
            return api_error(request, 404, "experiment_not_found")
        return report

    async def comparable_runs(self, request: Request):
        """Every saved report the Compare step can pick, newest first, each with why it can't be compared if not."""
        denied = self.admit(request)
        if denied is not None:
            return denied
        try:
            reports = await asyncio.to_thread(self.all_reports, for_comparison=True)
        except EvaluationReportsUnavailable:
            return api_error(request, 503, "evaluation_store_unavailable",
                             message="Saved evaluation reports are temporarily unavailable.")
        return {"runs": [experiment_compare.run_summary(report) for report in reports.values()]}

    async def comparison(self, request: Request):
        """Two to four saved runs side by side, judged with the verdict rules the Analyze step serves.

        `ids` lists the runs (comma-separated) and `baseline` names one of them (the first by default). Runs that
        didn't ask the same questions get status "mismatch" with the reasons, and no verdict."""
        denied = self.admit(request)
        if denied is not None:
            return denied
        ids = [item for item in request.query_params.get("ids", "").split(",") if item]
        baseline = request.query_params.get("baseline") or (ids[0] if ids else "")
        if (not experiment_compare.MIN_RUNS <= len(ids) <= experiment_compare.MAX_RUNS
                or len(set(ids)) != len(ids) or not all(ID_PATTERN.fullmatch(item) for item in ids)):
            return api_error(request, 400, "invalid_comparison",
                             message=f"Pick {experiment_compare.MIN_RUNS} to {experiment_compare.MAX_RUNS} "
                                     "different saved runs.")
        if baseline not in ids:
            return api_error(request, 400, "invalid_comparison", message="The baseline must be one of the runs.")
        try:
            reports = await asyncio.to_thread(self.all_reports, for_comparison=True)
        except EvaluationReportsUnavailable:
            return api_error(request, 503, "evaluation_store_unavailable",
                             message="Saved evaluation reports are temporarily unavailable.")
        if any(item not in reports for item in ids):
            return api_error(request, 404, "experiment_not_found")
        return await asyncio.to_thread(comparison_response, [reports[item] for item in ids], baseline)


def comparison_response(picked, baseline):
    """What GET /api/comparisons serves for these served reports: the merged report with verdicts recomputed the
    way Analyze serves them, or the reasons the runs can't be compared."""
    runs = [experiment_compare.run_summary(report) for report in picked]
    found = experiment_compare.compare(picked, baseline)
    if found["status"] == "mismatch":
        return {"status": "mismatch", "baseline": baseline, "runs": runs, "reasons": found["reasons"]}
    merged = found["report"]
    origins = {report.get("origin") for report in picked}
    # Question and answer text is shown only for reference reports, so a mix is served as the Lab's.
    origin = origins.pop() if len(origins) == 1 else "lab"
    served = with_current_verdicts(merged, validate_report(merged))
    quality = found["quality"]
    return {"status": "matched", "baseline": baseline, "runs": runs, "paired": found["paired"],
            **({"quality": quality} if quality else {}), "report": {**served, "origin": origin}}


def experiments_router(settings, directory=None, lab_reports=None, lab_comparison_reports=None):
    """The read-only routes. They exist in every mode."""
    return Experiments(settings, directory, lab_reports, lab_comparison_reports).router
