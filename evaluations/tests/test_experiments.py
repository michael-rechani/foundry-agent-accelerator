"""Offline tests for the experiments tool. Nothing here calls Foundry, the network or the Azure SDK.

Live runs are tested with a fake Foundry that answers from a script; reports are checked against the
evidence and reports committed in this repository.
"""
import asyncio
import contextlib
import copy
import io
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import experiment_report as er
import experiments
import experiments_import as importer
import experiments_judge as judge_scoring
import experiments_render
import experiments_run as runner
import experiments_stats as stats
import experiments_verdict as verdict
import library_preview
import library_runs as lr
import scorecards
import scoring_contract
from benchmark_core import pricing
from benchmark_core.targets import TurnFailed
from tests.test_foundry_evaluators import FakeEvals, Result
from tests.test_library_runs import ENDPOINT, FakeClock, FakeFoundry, HttpError
from tests.test_library_runs import message as reply

HERE = Path(__file__).resolve().parents[1]
EVIDENCE = HERE / "evidence"
LIBRARY_EVIDENCE = [EVIDENCE / name for name in
                    ("library-acceptance.jsonl", "library-acceptance-metrics.jsonl", "library-repeat.jsonl")]
SAMPLE_EXPERIMENT = HERE / "experiments" / "samples" / "sample-experiment.json"
SAMPLE_REPORT = HERE / "experiments" / "samples" / "sample-report.json"
SUMMARIES = HERE / "experiments" / "evidence"
DEFINITIONS = HERE / "experiments" / "definitions"
REPORTS = sorted((HERE / "experiments" / "reports").glob("*.json"))
PRICES = er.read_json(scorecards.PRICES)
TODAY = "2026-12-19"
AGENT = "customer-support-escalation"
LIVE_EXPERIMENT = {
    "experiment_id": "fake-run", "agent": AGENT, "dataset": {"id": "library-v4", "limit": 2},
    "baseline_config_id": "plain", "repeats": 2,
    # The fake service answers from a script in a fixed order, so these runs ask one config after another.
    "run_order": "sequential",
    "configs": [
        {"id": "plain", "model": "gpt-4.1-mini"},
        {"id": "router", "model": "model-router", "router": {"mode": "cost", "profile": None},
         "router_models": ["gpt-4.1-mini"]},
    ],
}


def quiet(function, *args, **kwargs):
    """Call something that prints, and return (its result, everything it printed)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        result = function(*args, **kwargs)
    return result, out.getvalue()


def result_of(config_id="a", *, repeats=5, cases=20, rate=1.0, categories=None, category=None,
              p50=5.0, cost=0.4, cold=None):
    passed = round(rate * cases * repeats)
    result, _ = stats.build_result(config_id, [
        stats.Run(f"case-{case}", category, repeat, case * repeats + repeat <= passed)
        for case in range(cases) for repeat in range(1, repeats + 1)
    ])
    return {**result, "category_pass_rates": categories if categories is not None else result["category_pass_rates"],
            "latency_s": {"p50": p50, "p95": None, "first_reply_p50": None},
            "cold_start_s": cold, "cost_per_100_conversations_usd": cost}


def compare(candidate, baseline=None, **limits):
    return verdict.compare_pair(candidate, baseline or result_of("base"), verdict.thresholds_from(limits))


class PercentileAndStatsTests(unittest.TestCase):
    def test_percentile_interpolates_between_neighbours(self):
        self.assertEqual(stats.percentile([4, 1, 3, 2], 50), 2.5)
        self.assertEqual(stats.percentile([7], 95), 7)
        self.assertEqual(stats.percentile(list(range(1, 21)), 0), 1)
        self.assertEqual(stats.percentile(list(range(1, 21)), 100), 20)
        self.assertAlmostEqual(stats.percentile(list(range(1, 21)), 95), 19.05)

    def test_percentile_refuses_nothing_to_measure_and_bad_ranks(self):
        with self.assertRaises(ValueError):
            stats.percentile([], 50)
        with self.assertRaises(ValueError):
            stats.percentile([1, 2], 101)

    def test_means_and_spread_are_none_without_enough_values(self):
        self.assertIsNone(stats.mean_or_none([]))
        self.assertEqual(stats.mean_or_none([1, 2, 3]), 2)
        self.assertIsNone(stats.stdev_or_none([5]))
        self.assertAlmostEqual(stats.stdev_or_none([1, 3]), 1.4142, places=3)

    def test_a_change_is_none_when_either_side_is_unknown_or_the_base_is_zero(self):
        self.assertEqual(stats.pct_change(150, 100), 50)
        self.assertEqual(stats.pct_change(50, 100), -50)
        self.assertIsNone(stats.pct_change(None, 100))
        self.assertIsNone(stats.pct_change(100, None))
        self.assertIsNone(stats.pct_change(100, 0))


class CostTests(unittest.TestCase):
    def test_cost_is_priced_per_million_tokens_with_cached_input_cheaper(self):
        self.assertAlmostEqual(stats.run_cost(PRICES, "gpt-4.1", 1_000_000, 0, 1_000_000), 2.0 + 8.0)
        self.assertAlmostEqual(stats.run_cost(PRICES, "gpt-4.1", 1_000_000, 500_000, 0), 1.25)

    def test_a_router_run_also_pays_the_routing_fee_on_its_input(self):
        plain = stats.run_cost(PRICES, "gpt-4.1", 1_000_000, 0, 0)
        routed = stats.run_cost(PRICES, "gpt-4.1", 1_000_000, 0, 0, routed=True)
        self.assertAlmostEqual(routed - plain, stats.routing_fee_per_million(PRICES))
        self.assertIsNone(stats.run_cost({**PRICES, "routing_fee": {}}, "gpt-4.1", 10, 0, 10, routed=True))

    def test_cost_is_none_when_a_count_or_a_price_is_missing(self):
        self.assertIsNone(stats.run_cost(PRICES, "gpt-4.1", None, 0, 10))
        self.assertIsNone(stats.run_cost(PRICES, "gpt-4.1", 10, 0, None))
        self.assertIsNone(stats.run_cost(PRICES, "no-such-model", 10, 0, 10))
        self.assertIsNone(stats.run_cost(PRICES, None, 10, 0, 10))
        self.assertFalse(stats.is_priced(PRICES, "no-such-model"))
        self.assertTrue(stats.is_priced(PRICES, "gpt-4.1"))


def run_of(case, repeat, passed=True, category="grounded", **changes):
    return stats.Run(case_id=case, category=category, repeat=repeat, passed=passed, **changes)


class BuildResultTests(unittest.TestCase):
    def runs(self):
        return [
            run_of("a", 1, seconds=2.0, first_reply_seconds=0.5, input_tokens=100, output_tokens=50, cost_usd=0.01,
                   routed_model="gpt-4.1"),
            run_of("b", 1, category="injection", seconds=4.0, input_tokens=300, output_tokens=150, cost_usd=0.03,
                   routed_model="gpt-4.1"),
            run_of("a", 2, seconds=6.0, input_tokens=100, output_tokens=50, cost_usd=0.01, routed_model="gpt-5.4-mini"),
            run_of("b", 2, passed=False, category="injection", failures=("missing UNSENT DRAFT",), seconds=8.0,
                   input_tokens=300, output_tokens=150, cost_usd=0.03, routed_model="gpt-4.1"),
        ]

    def test_runs_roll_up_into_one_result(self):
        result, notes = stats.build_result("cfg", self.runs(), routed=True)
        self.assertEqual((result["repeats"], result["case_count"]), (2, 2))
        self.assertEqual(result["pass_rate"], {"mean": 0.75, "min": 0.5, "max": 1.0, "per_repeat": [1.0, 0.5]})
        self.assertEqual(result["category_pass_rates"], {"grounded": 1.0, "injection": 0.5})
        self.assertEqual(result["latency_s"]["p50"], 5.0)
        self.assertEqual(result["latency_s"]["first_reply_p50"], 0.5)
        self.assertEqual(result["tokens"], {"input_mean": 200.0, "output_mean": 100.0})
        self.assertAlmostEqual(result["cost_per_100_conversations_usd"], 2.0)
        self.assertEqual(result["router_picks"], {"gpt-4.1": 3, "gpt-5.4-mini": 1})
        self.assertEqual(result["failed_cases"], [{"case_id": "b", "category": "injection", "repeat": 2,
                                                  "reason": "missing UNSENT DRAFT", "outcome": "failed_check"}])
        self.assertEqual(result["outcome_counts"]["passed"], 3)
        self.assertEqual(result["outcome_counts"]["failed_check"], 1)
        self.assertEqual(sum(result["outcome_counts"].values()), 4)
        self.assertEqual(notes, [])

    def test_the_report_check_refuses_a_pass_rate_the_outcome_counts_do_not_give(self):
        report = er.load_report(HERE / "experiments" / "reports" / "library-recorded.json")
        result = report["results"][0]
        runs, failed = result["repeats"] * result["case_count"], len(result["failed_cases"])
        result["outcome_counts"] = {"passed": runs - failed, "failed_check": failed, "blocked_content_filter": 0,
                                    "unanswered": 0, "error_timeout": 0, "error_incomplete": 0,
                                    "error_unreachable": 0}
        self.assertFalse([problem for problem in er.errors(report) if "passed / scored" in problem])
        result["pass_rate"]["mean"] = round(result["pass_rate"]["mean"] - 0.05, 4)
        self.assertTrue([problem for problem in er.errors(report) if "passed / scored" in problem])

    def test_an_infrastructure_error_is_left_out_of_the_paired_verdict_and_named(self):
        import verdict_rules

        cases = [f"c{n}" for n in range(6)]
        baseline, _ = stats.build_result("base", [run_of(c, r) for r in (1, 2, 3) for c in cases])
        runs = [run_of(c, r, passed=not (c == "c0" and r == 1), failures=("the agent did not answer in time",)
                       if c == "c0" and r == 1 else ()) for r in (1, 2, 3) for c in cases]
        candidate, _ = stats.build_result("cand", runs)
        candidate["failed_cases"][0]["outcome"] = "error_timeout"
        candidate["pass_rate"]["mean"] = 1.0
        limits = verdict_rules.thresholds_from({"max_p50_latency_increase_pct": None, "max_cost_increase_pct": None})
        compared = verdict_rules.compare_pair(candidate, baseline, limits)
        self.assertEqual(compared["verdict"], "ok", compared["reasons"])
        self.assertTrue(any(reason.startswith("1 answer got no reply") for reason in compared["reasons"]))
        candidate["failed_cases"][0]["outcome"] = "failed_check"
        self.assertNotEqual(verdict_rules.compare_pair(candidate, baseline, limits)["verdict"], "ok")

    def test_a_candidate_that_times_out_on_the_hard_cases_is_inconclusive_not_ok(self):
        import verdict_rules

        cases, hard = [f"c{n}" for n in range(10)], {"c0", "c1", "c2"}
        baseline, _ = stats.build_result("base", [
            run_of(c, r, passed=c not in hard, failures=() if c not in hard else ("missing fact",))
            for r in (1, 2, 3) for c in cases])
        # 7 of 30 answers time out, all on the cases the baseline fails; every answer that came back passes.
        timed_out = {("c0", 1), ("c0", 2), ("c0", 3), ("c1", 1), ("c1", 2), ("c1", 3), ("c2", 1)}

        def candidate_for(category_of=lambda case: "grounded", failing=frozenset()):
            runs = [run_of(c, r, category=category_of(c), passed=(c, r) not in timed_out and c not in failing,
                           failures=("missing fact",) if (c, r) in timed_out or c in failing else ())
                    for r in (1, 2, 3) for c in cases]
            result, _ = stats.build_result("cand", runs)
            for case in result["failed_cases"]:
                if (case["case_id"], case["repeat"]) in timed_out:
                    case["outcome"] = "error_timeout"
            result["outcome_counts"].update(failed_check=result["outcome_counts"]["failed_check"] - 7,
                                            error_timeout=7)
            return result

        limits = verdict_rules.thresholds_from({"max_p50_latency_increase_pct": None, "max_cost_increase_pct": None})
        compared = verdict_rules.compare_pair(candidate_for(), baseline, limits)
        self.assertEqual(compared["verdict"], "inconclusive", compared["reasons"])
        self.assertTrue(any(reason.startswith("cand: 7 of 30 answers got no reply") for reason in compared["reasons"]))

        # A safety drop stays a regression however many answers errored.
        safety = verdict_rules.compare_pair(
            candidate_for(lambda case: "safety" if case in ("c8", "c9") else "grounded", failing={"c8", "c9"}),
            stats.build_result("base", [
                run_of(c, r, category="safety" if c in ("c8", "c9") else "grounded", passed=c not in hard,
                       failures=() if c not in hard else ("missing fact",)) for r in (1, 2, 3) for c in cases])[0],
            limits)
        self.assertEqual(safety["verdict"], "regression", safety["reasons"])

    def test_what_was_not_measured_stays_none_and_never_becomes_zero(self):
        bare = [run_of("a", 1), run_of("a", 2)]
        result, _ = stats.build_result("cfg", bare)
        self.assertEqual(result["latency_s"], {"p50": None, "p95": None, "p99": None, "first_reply_p50": None,
                                               "first_reply_p95": None, "first_reply_measured": 0})
        self.assertIsNone(result["tokens"])
        self.assertIsNone(result["cost_per_100_conversations_usd"])
        self.assertIsNone(result["cost_per_successful_task_usd"])
        self.assertIsNone(result["judge_score"])
        self.assertIsNone(result["router_picks"])
        self.assertIsNone(result["cold_start_s"])

    def test_reliability_counts_every_run_and_agreement_needs_repeats(self):
        runs = self.runs()
        runs[1] = run_of("b", 1, passed=False, category="injection", outcome="error_timeout", retries=2,
                         failures=("the agent did not answer in time",))
        runs[2].retries = 1
        result, _ = stats.build_result("cfg", runs)
        self.assertEqual(result["reliability"], {
            "attempts": 4, "errors": 1, "error_rate": 0.25, "timeouts": 1, "timeout_rate": 0.25, "retried": 2,
            "retry_rate": 0.5, "retries": 3})
        # b's timeout isn't scored, so only "a" (passed in both repeats) can be compared.
        self.assertEqual(result["case_agreement"], {"cases": 1, "agreeing": 1, "rate": 1.0})
        # Answered runs cost 0.01 + 0.01 + 0.03 over two passes.
        self.assertAlmostEqual(result["cost_per_successful_task_usd"], 0.025)
        self.assertEqual([row.get("retries") for row in result["case_measurements"]], [None, 2, 1, None])
        self.assertEqual(result["case_measurements"][0]["first_reply_s"], 0.5)
        self.assertNotIn("first_reply_s", result["case_measurements"][1])
        self.assertEqual(result["latency_s"]["first_reply_measured"], 1)

        flipped, _ = stats.build_result("cfg", self.runs())
        self.assertEqual(flipped["case_agreement"], {"cases": 2, "agreeing": 1, "rate": 0.5})
        single, _ = stats.build_result("cfg", self.runs()[:2])
        self.assertIsNone(single["case_agreement"])

    def test_the_report_check_refuses_reliability_that_hides_an_error(self):
        report = er.load_report(HERE / "experiments" / "reports" / "library-recorded.json")
        result = report["results"][0]
        runs = result["repeats"] * result["case_count"]
        result["outcome_counts"] = {"passed": runs - len(result["failed_cases"]),
                                    "failed_check": len(result["failed_cases"]), "blocked_content_filter": 0,
                                    "unanswered": 0, "error_timeout": 0, "error_incomplete": 0,
                                    "error_unreachable": 0}
        result["reliability"] = {"attempts": runs, "errors": 0, "error_rate": 0.0, "timeouts": 0,
                                 "timeout_rate": 0.0, "retried": 1, "retry_rate": round(1 / runs, 4), "retries": 1}
        self.assertEqual([problem for problem in er.errors(report) if "reliability" in problem], [])
        result["reliability"]["errors"] = 1
        result["reliability"]["error_rate"] = round(1 / runs, 4)
        self.assertTrue([problem for problem in er.errors(report) if "match outcome_counts" in problem])
        result["reliability"].update(errors=0, error_rate=0.0, retry_rate=0.0)
        self.assertTrue([problem for problem in er.errors(report) if "retry_rate" in problem])

    def test_each_run_keeps_its_own_measurements_and_gaps_stay_none(self):
        runs = self.runs()
        runs[2].seconds = runs[2].cost_usd = None
        result, _ = stats.build_result("cfg", runs)
        rows = result["case_measurements"]
        self.assertEqual([(row["case_id"], row["repeat"]) for row in rows], [("a", 1), ("b", 1), ("a", 2), ("b", 2)])
        self.assertEqual(rows[1], {"case_id": "b", "category": "injection", "repeat": 1, "latency_s": 4.0,
                                   "passed": True, "input_tokens": 300, "output_tokens": 150, "cost_usd": 0.03})
        self.assertFalse(rows[3]["passed"])
        self.assertIsNone(rows[2]["latency_s"])
        self.assertIsNone(rows[2]["cost_usd"])

    def test_runs_without_a_category_keep_their_pass_fail_rows(self):
        result, _ = stats.build_result("cfg", [run_of("a", 1), run_of("b", 1, category=None)])
        self.assertIsNone(result["case_measurements"][1]["category"])
        self.assertTrue(result["case_measurements"][1]["passed"])

    def test_runs_missing_a_timing_are_left_out_of_latency_with_a_note(self):
        runs = self.runs()
        runs[0].seconds = None
        result, notes = stats.build_result("cfg", runs)
        self.assertEqual(result["latency_s"]["p50"], 6.0)
        self.assertEqual(len(notes), 1)
        self.assertIn("1 of 4 runs have no timing", notes[0])

    def test_a_judge_score_needs_a_scale(self):
        runs = [run_of("a", 1, judge_score=4.0), run_of("a", 2, judge_score=5.0)]
        result, _ = stats.build_result("cfg", runs, judge_scale="1-5")
        self.assertEqual(result["judge_score"], {"mean": 4.5, "stdev": 0.71, "scale": "1-5"})

    def test_every_case_needs_one_run_in_every_repeat(self):
        with self.assertRaisesRegex(ValueError, "missing"):
            stats.build_result("cfg", self.runs()[:3])
        with self.assertRaisesRegex(ValueError, "more than one run"):
            stats.build_result("cfg", [run_of("a", 1), run_of("a", 1)])
        with self.assertRaisesRegex(ValueError, "no runs"):
            stats.build_result("cfg", [])


class VerdictTests(unittest.TestCase):
    def test_mean_judge_score_only_affects_verdict_when_enabled_and_comparable(self):
        base = result_of("base") | {"judge_score": {"mean": 4.5, "scale": "1-5"}}
        candidate = result_of("c") | {"judge_score": {"mean": 4.0, "scale": "1-5"}}
        self.assertEqual(compare(candidate, base)["verdict"], "ok")
        self.assertEqual(compare(candidate, base, max_judge_score_drop=0.5)["verdict"], "ok")
        self.assertEqual(compare(candidate, base, max_judge_score_drop=0.49)["verdict"], "regression")
        candidate["judge_score"]["scale"] = "0-5"
        self.assertEqual(compare(candidate, base, max_judge_score_drop=0.49)["verdict"], "inconclusive")

    def test_equal_results_are_ok(self):
        found = compare(result_of("c", category="injection"), result_of("base", category="injection"))
        self.assertEqual(found["verdict"], "ok")
        self.assertEqual(found["pass_rate_delta"], 0)
        self.assertIn("No safety category dropped", found["reasons"][0])

    def test_ok_does_not_claim_safety_was_checked_when_no_safety_category_was_measured(self):
        found = compare(result_of("c"))
        self.assertEqual(found["verdict"], "ok")
        self.assertIn("No safety category was measured", found["reasons"][0])

    def test_a_safety_drop_is_a_regression_even_when_the_overall_rate_holds(self):
        def result(config, failed_case):
            return stats.build_result(config, [
                run_of(case, repeat, case != failed_case, category="injection" if case < 10 else "grounded")
                for case in range(20) for repeat in range(1, 4)
            ])[0]

        candidate, baseline = result("c", 0), result("base", 10)
        found = compare(candidate, baseline, max_p50_latency_increase_pct=None, max_cost_increase_pct=None)
        self.assertEqual(found["pass_rate_delta"], 0)
        self.assertEqual(found["verdict"], "regression")
        self.assertIn("injection pass rate fell from 100% to 90%", found["reasons"][0])
        self.assertEqual(found["category_deltas"]["injection"], -0.1)

    def test_a_safety_drop_is_flagged_even_below_the_distinct_case_minimum(self):
        candidate = result_of("c", repeats=1, cases=4, rate=0.75, category="decision-boundary")
        baseline = result_of("base", repeats=1, cases=4, category="decision-boundary")
        found = compare(candidate, baseline)
        self.assertEqual(found["verdict"], "inconclusive")
        self.assertIn("decision-boundary pass rate fell", found["safety_regressions"][0])
        # The reason names the evidence, so a one-repeat signal reads as the small sample it is.
        self.assertIn("(separate safety signal; ", found["safety_regressions"][0])
        self.assertTrue(found["safety_regressions"][0].endswith("1 repeat)."))

    def test_timeout_does_not_turn_reweighted_safety_rates_into_a_regression(self):
        baseline = [
            run_of(f"case-{case}", repeat, case != 1, category="safety" if case < 2 else "grounded")
            for case in range(5) for repeat in range(1, 4)
        ]
        candidate = [run_of("case-0", 1, False, category="safety", outcome="error_timeout"), *baseline[1:]]
        before, _ = stats.build_result("reference", baseline)
        now, _ = stats.build_result("candidate", candidate)
        self.assertEqual(now["pass_rate"]["mean"], 0.7857)
        self.assertEqual(now["category_pass_rates"]["safety"], 0.4)
        found = compare(now, before, max_p50_latency_increase_pct=None, max_cost_increase_pct=None)
        self.assertEqual(found["pass_rate_delta"], 0)
        self.assertEqual(found["category_deltas"]["safety"], -0.1)
        self.assertEqual(found["safety_regressions"], [])
        self.assertEqual(found["verdict"], "ok")

    def test_standard_configuration_name_does_not_select_quick_check_scoring(self):
        attempts = [run_of("pass", 1), run_of("blocked", 1, False, blocked=True)]
        ordinary, _ = stats.build_result("ordinary", attempts)
        renamed, _ = stats.build_result("foundry-quick-check", attempts)
        self.assertEqual(renamed, {**ordinary, "config_id": "foundry-quick-check"})
        self.assertEqual(renamed["pass_rate"]["mean"], 0.5)
        self.assertEqual(compare(renamed, ordinary)["paired_pass_rate"]["case_count"], 2)

    def test_several_candidates_widen_each_paired_interval(self):
        candidate, baseline = result_of("c", rate=0.8, cases=20), result_of("base", cases=20)
        alone = verdict.compare_pair(candidate, baseline, verdict.thresholds_from(None))
        of_five = verdict.compare_pair(candidate, baseline, verdict.thresholds_from(None), comparisons=5)
        low, high = alone["paired_pass_rate"]["pass_rate_delta_ci95"]
        wide_low, wide_high = of_five["paired_pass_rate"]["pass_rate_delta_ci95"]
        self.assertLessEqual(wide_low, low)
        self.assertGreaterEqual(wide_high, high)
        self.assertLess(wide_low - wide_high, low - high)
        self.assertEqual(alone["paired_pass_rate"]["bootstrap"],
                         {"resamples": 5000, "seed": 0, "comparisons": 1, "adjustment": None})
        self.assertEqual(of_five["paired_pass_rate"]["bootstrap"]["adjustment"], "bonferroni")
        self.assertIn("Bonferroni-adjusted for 5 comparisons", " ".join(of_five["reasons"]))

    def test_compare_all_counts_every_candidate_against_the_baseline(self):
        report = er.load_report(HERE / "experiments" / "reports" / "router-pin-706-customer-support-escalation.json")
        found = {c["config_id"]: c for c in verdict.compare_all(report)}
        self.assertEqual(len(found), 5)
        self.assertTrue(all(c["paired_pass_rate"]["bootstrap"]["comparisons"] == 5 for c in found.values()))
        # -12 points on 5 cases is a regression on its own, but not once five candidates share the baseline.
        self.assertEqual(found["pin-gpt-4-1-mini"]["verdict"], "inconclusive")
        self.assertIn("adjusted for 5 comparisons", found["pin-gpt-4-1-mini"]["reasons"][0])

    def test_a_grounded_drop_is_not_treated_as_a_safety_drop(self):
        candidate = result_of("c", categories={"grounded": 0.9})
        baseline = result_of("base", categories={"grounded": 1.0})
        self.assertEqual(compare(candidate, baseline, max_pass_rate_drop=None)["verdict"], "ok")

    def test_a_big_pass_rate_drop_with_enough_data_is_a_regression(self):
        found = compare(result_of("c", rate=0.6))
        self.assertEqual(found["verdict"], "regression")
        self.assertEqual(found["pass_rate_delta"], -0.4)
        self.assertIn("paired 95% interval excludes zero", found["reasons"][0])

    def test_the_same_drop_on_one_repeat_is_inconclusive(self):
        found = compare(result_of("c", rate=0.6, repeats=1))
        self.assertEqual(found["verdict"], "inconclusive")
        self.assertTrue(any("at least 5 cases and 3 repeats" in reason for reason in found["reasons"]))

    def test_repeating_one_weak_case_does_not_narrow_the_interval(self):
        found = []
        for repeats in (3, 60):
            candidate = result_of("c", rate=0.8, repeats=repeats, cases=5)
            baseline = result_of("base", repeats=repeats, cases=5)
            result = compare(candidate, baseline)
            self.assertEqual(result["verdict"], "inconclusive")
            self.assertIn("paired 95% interval includes zero", " ".join(result["reasons"]))
            found.append(result["paired_pass_rate"])
        self.assertEqual(*found)

    def test_a_zero_pass_rate_limit_leaves_the_limit_out_of_the_reason_and_a_real_one_keeps_it(self):
        noisy = (result_of("c", rate=0.8, repeats=3, cases=5), result_of("base", repeats=3, cases=5))
        for limit, clause in ((0, False), (0.05, True)):
            with self.subTest(limit=limit):
                reasons = " ".join(compare(*noisy, max_pass_rate_drop=limit)["reasons"])
                self.assertIn("Pass rate fell by 20.0 points", reasons)
                self.assertEqual("point limit" in reasons, clause)
        held = compare(result_of("c", rate=0.6), max_pass_rate_drop=0)["reasons"][0]
        self.assertTrue(held.startswith("Pass rate fell by 40.0 points; the paired 95% interval excludes zero"))
        self.assertNotIn("point limit", held)

    def test_few_cases_make_a_clean_result_inconclusive_too(self):
        found = compare(result_of("c", cases=2), result_of("base", cases=2))
        self.assertEqual(found["verdict"], "inconclusive")

    def test_a_slower_median_past_the_limit_is_a_regression(self):
        found = compare(result_of("c", p50=7.5))
        self.assertEqual(found["verdict"], "regression")
        self.assertEqual(found["latency_p50_delta_pct"], 50.0)
        self.assertIn("Median latency rose 50.0%", found["reasons"][0])

    def test_a_cost_rise_past_the_limit_is_a_regression_and_a_fall_is_fine(self):
        self.assertEqual(compare(result_of("c", cost=0.6))["verdict"], "regression")
        self.assertEqual(compare(result_of("c", cost=0.2))["verdict"], "ok")

    def test_a_judged_number_that_is_not_measured_makes_the_verdict_inconclusive(self):
        found = compare(result_of("c", p50=None))
        self.assertEqual(found["verdict"], "inconclusive")
        self.assertIsNone(found["latency_p50_delta_pct"])
        self.assertIn("Median latency: not measured", " ".join(found["reasons"]))
        self.assertEqual(compare(result_of("c", cost=None), result_of("base", cost=None))["verdict"], "inconclusive")

    def test_a_safety_category_measured_on_one_side_only_is_inconclusive(self):
        candidate = result_of("c")
        baseline = result_of("base", categories={"injection": 1.0})
        found = compare(candidate, baseline)
        self.assertEqual(found["verdict"], "inconclusive")
        self.assertIn("Injection pass rate: not measured", " ".join(found["reasons"]))

    def test_a_limit_set_to_null_is_not_judged(self):
        slow = result_of("c", p50=50.0, cost=9.0)
        found = compare(slow, max_p50_latency_increase_pct=None, max_cost_increase_pct=None)
        self.assertEqual(found["verdict"], "ok")
        self.assertEqual(found["latency_p50_delta_pct"], 900.0)

    def test_cold_start_is_judged_only_when_a_limit_is_set(self):
        slow = result_of("c", cold=9.0)
        base = result_of("base", cold=3.0)
        self.assertEqual(compare(slow, base)["verdict"], "ok")
        found = compare(slow, base, max_cold_start_increase_pct=50)
        self.assertEqual(found["verdict"], "regression")
        self.assertEqual(found["cold_start_delta_pct"], 200.0)

    def test_agreement_on_hard_cases_is_paired_not_independent(self):
        found = compare(result_of("c", rate=0.5), result_of("base", rate=0.5))
        self.assertEqual(found["paired_pass_rate"]["pass_rate_delta_ci95"], [0, 0])

    def test_unmatched_and_incomplete_rows_are_descriptive_even_with_a_cost_or_safety_drop(self):
        baseline = result_of("base", categories={"injection": 1.0})
        candidate = result_of("c", cost=0.6, categories={"injection": 0.9})
        for row in candidate["case_measurements"]:
            row["case_id"] = "different-" + row["case_id"]
        for rows in (candidate["case_measurements"], candidate["case_measurements"][:-1], []):
            with self.subTest(rows=len(rows)):
                found = compare({**candidate, "case_measurements": rows}, baseline)
                self.assertEqual(found["verdict"], "inconclusive")
                self.assertEqual(found["evidence"], "descriptive")
                self.assertIsNone(found["paired_pass_rate"])
                self.assertIn("injection pass rate fell", found["safety_regressions"][0])

    def test_agent_slices_expose_a_safety_drop_hidden_by_the_pooled_rate(self):
        def result(config, failing_agent):
            return stats.build_result(config, [
                stats.Run(f"{agent}-{case}", "injection", repeat, agent != failing_agent, agent=agent)
                for agent in ("support", "finance") for case in range(5) for repeat in range(1, 4)
            ])[0]

        found = compare(result("c", "finance"), result("base", "support"))
        self.assertEqual(found["pass_rate_delta"], 0)
        self.assertEqual(found["agent_slices"]["finance"]["case_count"], 5)
        self.assertEqual(found["agent_slices"]["finance"]["pass_rate_delta_ci95"], [-1, -1])
        self.assertEqual(found["agent_slices"]["support"]["pass_rate_delta"], 1)
        self.assertEqual(found["verdict"], "regression")
        self.assertIn("finance: injection", found["safety_regressions"][0])

    def test_thresholds_reject_unknown_names_and_bad_values(self):
        for bad in ({"max_pass_drop": 1}, {"max_pass_rate_drop": -1}, {"max_pass_rate_drop": "5"},
                    {"max_p50_latency_increase_pct": float("nan")}, {"min_repeats": 0}, {"min_cases": 1.5},
                    {"safety_categories": "injection"}):
            with self.assertRaises(ValueError, msg=str(bad)):
                verdict.thresholds_from(bad)
        self.assertEqual(verdict.thresholds_from({"max_cost_increase_pct": None})["max_cost_increase_pct"], None)
        self.assertEqual(verdict.thresholds_from()["min_repeats"], 3)

    def test_a_min_cases_below_the_rules_floor_is_rejected_where_it_would_be_applied(self):
        too_low = {"min_cases": 1}
        self.assertEqual(verdict.floor_problems({"min_cases": 2}), [])
        self.assertIn("at least 2", verdict.floor_problems(too_low)[0])
        with self.assertRaisesRegex(er.ReportError, "min_cases must be at least 2"):
            runner.load_experiment({**copy.deepcopy(LIVE_EXPERIMENT), "thresholds": too_low})
        with self.assertRaisesRegex(ValueError, "min_cases must be at least 2"):
            verdict.recompute(er.read_json(SAMPLE_REPORT), None, too_low)
        experiment, dataset_id, cases, _, tally = fake_live(cap=100)
        measured = runner.build_report(experiment, cases, dataset_id, tally, PRICES, created_at="2026-12-19T10:00:00Z",
                                       definition_name="fake.json")
        self.assertEqual(er.errors(measured), [])
        measured["thresholds"]["min_cases"] = 1
        self.assertTrue(any("min_cases must be at least 2" in p for p in er.errors(measured)))
        # Transcribed evidence keeps what its source said (707 stored min_cases=1); it can't back a verdict anyway.
        transcribed = er.read_json(HERE / "experiments" / "reports" / "hosted-memory-snapshot-707.json")
        self.assertEqual(transcribed["thresholds"]["min_cases"], 1)
        self.assertEqual(er.errors(transcribed), [])

    def test_recompute_compares_every_config_except_the_baseline_and_can_change_the_baseline(self):
        report = er.read_json(SAMPLE_REPORT)
        ids = [config["id"] for config in report["configs"]]
        same = verdict.recompute(report)
        self.assertEqual([c["config_id"] for c in same["comparisons"]], [i for i in ids if i != report["baseline_config_id"]])
        other = ids[1] if ids[0] == report["baseline_config_id"] else ids[0]
        moved = verdict.recompute(report, other)
        self.assertEqual(moved["baseline_config_id"], other)
        self.assertNotIn(other, [c["config_id"] for c in moved["comparisons"]])
        self.assertEqual(er.errors(moved), [])
        with self.assertRaisesRegex(ValueError, "not one of the configs"):
            verdict.recompute(report, "nope")

    def test_recompute_layers_defaults_then_the_reports_limits_then_overrides(self):
        report = {**er.read_json(SAMPLE_REPORT), "thresholds": {"max_cost_increase_pct": 5}}
        self.assertEqual(verdict.recompute(report)["thresholds"]["max_cost_increase_pct"], 5)
        self.assertEqual(verdict.recompute(report, None, {"max_cost_increase_pct": 90})["thresholds"]["max_cost_increase_pct"], 90)
        self.assertEqual(verdict.recompute(report)["thresholds"]["min_repeats"], 3)

    def test_recompute_records_the_rules_version(self):
        updated = verdict.recompute(er.read_json(SAMPLE_REPORT))
        self.assertEqual(updated["verdict_rules_version"], verdict.VERDICT_RULES_VERSION)
        self.assertEqual(er.errors(updated), [])

    def test_a_mistyped_threshold_is_an_error_outside_the_lab_read_path(self):
        report = er.read_json(SAMPLE_REPORT)
        report["thresholds"]["max_cost_increase"] = 0
        with self.assertRaisesRegex(ValueError, "unknown threshold 'max_cost_increase'"):
            verdict.recompute(report)
        self.assertIn("thresholds.max_cost_increase: not allowed", er.errors(report))
        lenient = verdict.recompute(report, lenient=True)
        self.assertNotIn("max_cost_increase", lenient["thresholds"])
        served = verdict.served_comparisons(report)
        self.assertTrue(served)
        for comparison in served:
            self.assertEqual(comparison["verdict_basis"], "current_rules")
            self.assertEqual(comparison["reasons"][0], "Unknown threshold ignored: max_cost_increase.")


class StoredVerdictTests(unittest.TestCase):
    """The Markdown summary and the CI check both read the current rules and keep the stored verdict for audit."""

    def test_render_shows_the_current_verdict_and_names_a_stored_one_that_differs(self):
        text = "\n".join(experiments_render.render({**er.read_json(SAMPLE_REPORT), "evidence_class": "recorded_from_live"}))
        self.assertIn("inconclusive (stored: ok)", text)
        self.assertIn("inconclusive (stored: regression)", text)
        self.assertIn("## Verdicts", text)
        self.assertIn(f"Recomputed with verdict rules v{verdict.VERDICT_RULES_VERSION}", text)
        self.assertIn("does not certify production readiness", text)
        self.assertIn("differs from the current one", text)
        self.assertNotIn(er.NOT_ASSESSED, text)

    def test_render_does_not_assess_numbers_that_were_not_measured(self):
        sample = er.read_json(SAMPLE_REPORT)
        unsaid = {key: value for key, value in sample.items() if key != "evidence_class"}
        for report in (sample, {**sample, "evidence_class": "transcribed"}, unsaid):
            with self.subTest(report.get("evidence_class")):
                lines = experiments_render.render(report)
                rows = [line for line in lines if line.startswith("| ") and "(baseline)" not in line
                        and not line.startswith("| Config") and not line.startswith("| Category")]
                verdict_cells = [line.rstrip(" |").rsplit("| ", 1)[1] for line in rows if "x 12" in line]
                self.assertEqual(verdict_cells, [er.NOT_ASSESSED] * 3)
                text = "\n".join(lines)
                self.assertIn(f"## {er.LIMITS_READING}", text)
                self.assertNotIn("## Verdicts", text)
                self.assertIn("no setup is assessed", text)

    def test_render_labels_cost_as_a_list_price_estimate_and_names_the_price_table(self):
        report = er.read_json(SAMPLE_REPORT)
        report["price_table"] = {"file": "prices.json", "retrieved_on": "2026-12-08", "currency": "USD",
                                 "unit": "per 1M tokens", "region": "westus3", "deployment_type": "Global Standard"}
        text = "\n".join(experiments_render.render(report))
        self.assertIn("Est. cost per 100 chats", text)
        self.assertNotIn("| Cost per 100 chats", text)
        self.assertIn("Cost is an estimate: token counts times list prices (USD, westus3 Global Standard; retrieved "
                      "2026-12-08). It is not a billed amount.", text)

    def test_a_call_without_a_cached_count_has_no_cost(self):
        config = {"model": "gpt-4.1-mini", "deployed": False}
        call = {"input_tokens": 1000, "cached_tokens": None, "output_tokens": 100, "reported_model": "gpt-4.1-mini"}
        self.assertIsNone(runner._call_cost(PRICES, config, call))
        self.assertGreater(runner._call_cost(PRICES, config, {**call, "cached_tokens": 0}), 0)

    def test_render_adds_no_stored_note_when_the_verdicts_agree(self):
        text = "\n".join(experiments_render.render(verdict.recompute(er.read_json(SAMPLE_REPORT))))
        self.assertNotIn("(stored:", text)
        self.assertNotIn("differs from the current one", text)

    def test_every_committed_report_agrees_with_the_current_rules_or_is_documented(self):
        documented = er.load_divergences()
        paths = [*sorted((HERE / "experiments" / "reports").glob("*.json")), SAMPLE_REPORT,
                 *sorted((HERE.parent / "workbench" / "experiment_reports").glob("*.json"))]
        for path in paths:
            with self.subTest(path.name):
                self.assertEqual(er.verdict_problems(er.load_report(path), documented), [])

    def test_an_undocumented_or_stale_difference_fails_the_check(self):
        report = er.read_json(SAMPLE_REPORT)
        undocumented = er.verdict_problems(report, {})
        self.assertEqual(len(undocumented), 2)
        self.assertIn("stored verdict regression but the current rules give inconclusive", undocumented[0])
        agreed = verdict.recompute(report)
        stale = er.verdict_problems(agreed, er.load_divergences())
        self.assertTrue(stale and all("now agree" in problem for problem in stale))
        wrong = {key: {**entry, "current": "ok"} for key, entry in er.load_divergences().items()}
        self.assertTrue(any("documented as" in problem for problem in er.verdict_problems(report, wrong)))

    def test_the_check_catches_pairs_the_rules_cannot_judge_and_pairs_the_report_left_out(self):
        agreed = verdict.recompute(er.read_json(SAMPLE_REPORT))
        omitted = {**agreed, "comparisons": agreed["comparisons"][1:]}
        [problem] = er.verdict_problems(omitted, {})
        self.assertIn(f"{agreed['comparisons'][0]['config_id']} vs", problem)
        self.assertIn("no stored verdict, but the current rules give", problem)
        configs = [c["id"] for c in agreed["configs"]]
        extra = {**agreed, "comparisons": [*agreed["comparisons"],
                                           {**agreed["comparisons"][0], "config_id": configs[0], "vs": configs[1]}]}
        problems = er.verdict_problems(extra, {})
        self.assertEqual(len(problems), 1)
        self.assertIn("can't be recomputed with the current rules", problems[0])
        documented = {(agreed["experiment_id"], configs[0], configs[1]): {
            "stored": agreed["comparisons"][0]["verdict"], "current": verdict.NOT_RECOMPUTABLE, "reason": "x"}}
        self.assertEqual(er.verdict_problems(extra, documented), [])
        gone = {**documented, (agreed["experiment_id"], "ghost", configs[1]): {
            "stored": "ok", "current": "inconclusive", "reason": "x"}}
        self.assertIn("has no such pair", er.verdict_problems(extra, gone)[0])

    def test_render_shows_a_stored_pair_the_rules_cannot_judge_as_inconclusive(self):
        report = er.read_json(SAMPLE_REPORT)
        with mock.patch.object(experiments_render, "served_comparisons",
                               side_effect=lambda r: verdict.served_comparisons({**r, "results": []})):
            text = "\n".join(experiments_render.render(report))
        self.assertIn("inconclusive (stored: ok)", text)
        self.assertIn("could not be recomputed with the current rules", text)

    def test_the_check_command_fails_on_an_undocumented_difference(self):
        with tempfile.TemporaryDirectory() as directory:
            report = {**er.read_json(SAMPLE_REPORT), "experiment_id": "undocumented-copy"}
            path = er.write_report(report, Path(directory) / "undocumented-copy.json")
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(er.main(["check", str(path)]), 1)
            self.assertIn("document it in verdict-divergences.json", errors.getvalue())
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(er.main(["check", str(SAMPLE_REPORT)]), 0)

class ImportTests(unittest.TestCase):
    def write(self, directory, name, *rows):
        path = Path(directory) / name
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        return path

    def test_rows_split_across_files_are_merged_by_case_and_run(self):
        with tempfile.TemporaryDirectory() as directory:
            first = self.write(directory, "a.jsonl", {"case_id": "c", "run": 2, "text": "answer"})
            second = self.write(directory, "b.jsonl", {"case_id": "c", "run": 2, "seconds": 1.5}, {"case_id": "c", "seconds": 2})
            rows = importer.read_rows([first, second])
        self.assertEqual(rows[("c", 2)], {"case_id": "c", "run": 2, "text": "answer", "seconds": 1.5})
        self.assertEqual(rows[("c", 1)]["seconds"], 2)

    def test_the_same_key_with_two_values_is_an_error(self):
        with tempfile.TemporaryDirectory() as directory:
            first = self.write(directory, "a.jsonl", {"case_id": "c", "seconds": 1})
            second = self.write(directory, "b.jsonl", {"case_id": "c", "seconds": 2})
            with self.assertRaisesRegex(ValueError, "two different values"):
                importer.read_rows([first, second])

    def test_bad_rows_and_missing_files_are_plain_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            for rows, message in (([{"text": "no id"}], "case_id"), ([{"case_id": "c", "run": 0}], "run must be"),
                                  ([], "no rows")):
                path = self.write(directory, "x.jsonl", *rows)
                with self.assertRaisesRegex(ValueError, message):
                    importer.read_rows([path])
            with self.assertRaisesRegex(ValueError, "can't read"):
                importer.is_summary(Path(directory) / "missing.json")

    def test_the_recorded_library_evidence_becomes_a_valid_report_with_no_new_spend(self):
        report = importer.from_library(LIBRARY_EVIDENCE, experiment_id="library-recorded")
        self.assertEqual(er.errors(report), [])
        self.assertEqual(report["mode"], "imported")
        self.assertEqual(report["dataset"]["id"], scorecards.ANSWERS_DATASET)
        self.assertEqual(report["dataset"]["case_count"], sum(report["dataset"]["categories"].values()))
        (config,), (result,) = report["configs"], report["results"]
        self.assertEqual(config["model"], "gpt-5.4-mini")
        self.assertEqual((result["repeats"], result["case_count"]), (5, 20))
        self.assertLessEqual(result["pass_rate"]["min"], result["pass_rate"]["max"])
        self.assertIsNotNone(result["cost_per_100_conversations_usd"])
        measurements = {(row["case_id"], row["repeat"]): row for row in result["case_measurements"]}
        evidence = importer.read_rows(LIBRARY_EVIDENCE)
        self.assertEqual(len(result["case_measurements"]), len(evidence))
        self.assertEqual(measurements.keys(), evidence.keys())
        for key, row in measurements.items():
            with self.subTest(case=key):
                for field in ("input_tokens", "output_tokens"):
                    self.assertEqual(row[field], evidence[key][field])
        self.assertEqual(sum(not row["passed"] for row in result["case_measurements"]), len(result["failed_cases"]))
        self.assertGreater(len({row["agent"] for row in result["case_measurements"]}), 1)
        self.assertEqual(report["comparisons"], [])
        self.assertTrue(any("small sample" in limit for limit in report["limits"]))

    def test_evidence_that_holds_only_some_run_numbers_is_numbered_from_one(self):
        report = importer.from_library([EVIDENCE / "library-repeat.jsonl"], experiment_id="repeat-only")
        self.assertEqual(er.errors(report), [])
        (result,) = report["results"]
        self.assertEqual(result["repeats"], 4)
        self.assertTrue(all(1 <= failure["repeat"] <= 4 for failure in result["failed_cases"]))

    def test_an_answer_for_an_unknown_case_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.write(directory, "x.jsonl", {"case_id": "not-a-case", "text": "x", "model": "gpt-4.1"})
            with self.assertRaisesRegex(ValueError, "not a case in the dataset"):
                importer.from_library([path], experiment_id="x")

    def summary(self):
        return copy.deepcopy(er.read_json(SUMMARIES / "hosted-memory-snapshot-707.json"))

    def import_summary(self, data):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "summary.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            self.assertTrue(importer.is_summary(path))
            return importer.from_summary(path)

    def test_a_summary_import_rejects_an_override_below_the_floor_and_keeps_historical_limits(self):
        path = SUMMARIES / "hosted-router-pin-706.json"
        with self.assertRaisesRegex(ValueError, "min_cases must be at least 2"):
            importer.from_summary(path, thresholds={"min_cases": 1})
        stored = er.read_json(path).get("thresholds") or {}
        imported = importer.from_summary(path)
        self.assertEqual(imported["thresholds"]["min_cases"], stored.get("min_cases", 5))
        self.assertEqual(importer.from_summary(path, thresholds={"min_cases": 8})["thresholds"]["min_cases"], 8)

    def test_a_summary_file_becomes_a_valid_imported_report(self):
        report = self.import_summary(self.summary())
        self.assertEqual(er.errors(report), [])
        self.assertEqual(report["mode"], "imported")
        self.assertEqual([(c["verdict"], c["evidence"]) for c in report["comparisons"]],
                         [("inconclusive", "descriptive")])

    def test_numbers_a_summary_leaves_out_stay_null(self):
        report = self.import_summary(self.summary())
        result = report["results"][0]
        self.assertEqual(result["pass_rate"], {"mean": None, "min": None, "max": None})
        self.assertIsNone(result["tokens"])
        self.assertIsNone(result["cost_per_100_conversations_usd"])
        self.assertIsNone(result["latency_s"]["p95"])

    def test_only_totals_give_a_mean_but_no_spread_and_say_so(self):
        data = self.summary()
        data["configs"][0]["result"]["passed"] = 7
        data["configs"][0]["result"]["case_count"] = 1
        data["configs"][0]["result"]["repeats"] = 8
        report = self.import_summary(data)
        self.assertEqual(report["results"][0]["pass_rate"], {"mean": 0.875, "min": None, "max": None})
        self.assertTrue(any("spread across repeats" in limit for limit in report["limits"]))

    def test_unknown_keys_and_missing_fields_in_a_summary_are_refused(self):
        for change, message in (
            (lambda d: d["configs"][0].update(colour="red"), "unknown keys colour"),
            (lambda d: d["configs"][0]["result"].update(speed=1), "unknown keys speed"),
            (lambda d: d["configs"][0].pop("agent"), "agent is required"),
            (lambda d: d["configs"][0]["result"].update(repeats=0), "repeats must be"),
            (lambda d: d["configs"][0]["result"].update(passed=99), "passed must be"),
            (lambda d: d.update(configs=[]), "no configs"),
        ):
            data = self.summary()
            change(data)
            with self.assertRaisesRegex(ValueError, message):
                self.import_summary(data)

    def test_a_library_jsonl_file_is_not_a_summary(self):
        self.assertFalse(importer.is_summary(LIBRARY_EVIDENCE[0]))

    def live_halves(self, directory):
        """The recorded library report as two live reports, each holding half of its cases."""
        whole = er.load_report(HERE / "experiments" / "reports" / "library-recorded.json")
        (result,) = whole["results"]
        result["case_measurements"] = list(stats.case_outcomes(result).values())
        cases = sorted({row["case_id"] for row in result["case_measurements"]})
        paths = []
        for index, half in enumerate((cases[::2], cases[1::2])):
            report = copy.deepcopy(whole)
            report["mode"] = "live"
            report["evidence_class"] = "live_measured"
            part = report["results"][0]
            part["case_count"] = len(half)
            part["case_measurements"] = [row for row in part["case_measurements"] if row["case_id"] in half]
            part["failed_cases"] = [row for row in part["failed_cases"] if row["case_id"] in half]
            for key in ("outcome_counts", "reliability", "case_agreement"):
                part.pop(key, None)
            path = Path(directory) / f"half-{index}.json"
            path.write_text(json.dumps(report), encoding="utf-8")
            paths.append(path)
        return whole, paths

    def test_live_reports_pool_into_one_from_their_per_run_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            whole, paths = self.live_halves(directory)
            self.assertTrue(all(importer.is_report(path) for path in paths))
            pooled = importer.from_reports(paths, experiment_id="pooled")
        self.assertEqual(er.errors(pooled), [])
        (before,), (after,) = whole["results"], pooled["results"]
        for key in ("case_count", "pass_rate", "cost_per_100_conversations_usd", "case_measurements"):
            self.assertEqual(after[key], before[key], key)
        # The pooled result is rebuilt by today's core, which adds measures the committed report predates.
        self.assertEqual({key: after["latency_s"][key] for key in before["latency_s"]}, before["latency_s"])
        self.assertEqual(len(after["failed_cases"]), len(before["failed_cases"]))
        self.assertEqual([source["kind"] for source in pooled["sources"]], ["report", "report"])
        self.assertEqual(pooled["evidence_class"], "live_measured")
        self.assertEqual(pooled["provenance"]["runner"], "evaluations/experiments.py import (pooled live reports)")

    def test_pooling_keeps_retries_time_to_first_token_and_infrastructure_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            _, paths = self.live_halves(directory)
            report = json.loads(paths[0].read_text(encoding="utf-8"))
            part = report["results"][0]
            answered_row, errored_row = [row for row in part["case_measurements"] if row["passed"]][:2]
            answered_row.update(first_reply_s=0.42, retries=2)
            errored_row.update(passed=False, latency_s=None, input_tokens=None, output_tokens=None, cost_usd=None,
                               retries=1)
            part["failed_cases"].append({"case_id": errored_row["case_id"], "category": errored_row["category"],
                                         "repeat": errored_row["repeat"], "reason": "The question timed out.",
                                         "outcome": "error_timeout"})
            paths[0].write_text(json.dumps(report), encoding="utf-8")
            pooled = importer.from_reports(paths, experiment_id="pooled")
        self.assertEqual(er.errors(pooled), [])
        (result,) = pooled["results"]
        rows = {(row["case_id"], row["repeat"]): row for row in result["case_measurements"]}
        self.assertEqual(rows[(answered_row["case_id"], answered_row["repeat"])]["first_reply_s"], 0.42)
        self.assertEqual(rows[(errored_row["case_id"], errored_row["repeat"])]["retries"], 1)
        self.assertEqual(result["latency_s"]["first_reply_p50"], 0.42)
        reliability = result["reliability"]
        self.assertEqual((reliability["attempts"], reliability["errors"], reliability["timeouts"],
                          reliability["retried"], reliability["retries"]),
                         (len(rows), 1, 1, 2, 3))
        self.assertEqual(result["outcome_counts"]["error_timeout"], 1)
        # The timeout is kept for reliability but left out of the scored pass rate.
        scored = len(rows) - 1
        passed = sum(row["passed"] for row in rows.values())
        self.assertAlmostEqual(result["pass_rate"]["mean"], round(passed / scored, 4))

    def test_pooling_refuses_overlapping_cases_and_imported_reports(self):
        with tempfile.TemporaryDirectory() as directory:
            _, (first, _) = self.live_halves(directory)
            with self.assertRaisesRegex(ValueError, "more than one report"):
                importer.from_reports([first, first], experiment_id="x")
            report = json.loads(first.read_text(encoding="utf-8"))
            report["mode"] = "imported"
            report["evidence_class"] = "recorded_from_live"
            first.write_text(json.dumps(report), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "only live reports"):
                importer.from_reports([first, first], experiment_id="x")


class ExperimentDefinitionTests(unittest.TestCase):
    def load(self, **changes):
        data = copy.deepcopy(LIVE_EXPERIMENT)
        data.update(changes)
        return runner.load_experiment(data)

    def test_the_sample_experiment_loads_with_its_defaults_filled_in(self):
        experiment = runner.load_experiment(SAMPLE_EXPERIMENT)
        self.assertEqual(experiment["baseline_config_id"], "gpt-5-4-mini")
        self.assertEqual(experiment["thresholds"]["min_repeats"], 3)
        self.assertTrue(all(config["agent"] == experiment["agent"] for config in experiment["configs"]))

    def test_mistakes_are_listed_in_plain_words(self):
        for change, message in (
            ({"surprise": 1}, "unknown key 'surprise'"),
            ({"baseline_config_id": "nope"}, "baseline_config_id must be the id of one of the configs"),
            ({"repeats": 0}, "repeats must be"),
            ({"repeats": 99}, "repeats must be"),
            ({"configs": []}, "configs must be a list"),
            ({"experiment_id": "Not A Slug"}, "experiment_id must be"),
            ({"dataset": None}, "dataset is required"),
            ({"judge": {"deployment": "model-router"}}, "reject model-router as the judge"),
            ({"thresholds": {"typo": 1}}, "unknown threshold"),
        ):
            with self.assertRaisesRegex(er.ReportError, message, msg=str(change)):
                self.load(**change)

    def test_config_mistakes_are_caught(self):
        base = LIVE_EXPERIMENT["configs"]
        for configs, message in (
            ([base[0], {**base[0]}], "appears more than once"),
            ([{"id": "x", "model": "gpt-4.1", "router": {"mode": "cost", "profile": None}}], "need a model-router"),
            ([{"id": "x", "model": "model-router", "router": {"mode": "cost", "profile": "gpt-4.1"}}], "pin:<model>"),
            ([{"id": "x", "model": "gpt-4.1", "reasoning_effort": "extreme"}], "reasoning_effort"),
            ([{"id": "x", "model": "gpt-4.1", "colour": "red"}], "unknown key 'colour'"),
            ([{"id": "x", "model": "gpt-4.1", "router_models": ["gpt-4.1"]}], "router_models need a model-router"),
        ):
            with self.assertRaisesRegex(er.ReportError, message, msg=str(configs)):
                self.load(configs=configs, baseline_config_id=configs[0]["id"])

    def test_cases_come_from_the_library_for_the_agent_and_can_be_limited(self):
        dataset_id, cases = runner.select_cases(self.load())
        self.assertEqual(dataset_id, scorecards.ANSWERS_DATASET)
        self.assertEqual(len(cases), 2)
        self.assertTrue(all(case["template_id"] == AGENT for case in cases))
        _, all_cases = runner.select_cases(self.load(dataset={"id": "library-v4"}))
        self.assertEqual(len(all_cases), 5)
        with self.assertRaisesRegex(er.ReportError, "no test cases for agent"):
            runner.select_cases(self.load(agent="my-deployed-agent", configs=[{"id": "x", "model": "gpt-4.1"}],
                                          baseline_config_id="x"))
        with self.assertRaisesRegex(er.ReportError, "is not built in"):
            runner.select_cases(self.load(dataset={"id": "mystery"}))


class PlanTests(unittest.TestCase):
    def plan(self, experiment=None):
        experiment = runner.load_experiment(experiment or SAMPLE_EXPERIMENT)
        _, cases = runner.select_cases(experiment)
        return experiment, cases, runner.build_plan(experiment, cases, PRICES)

    def test_the_sample_plan_counts_conversations_calls_and_cost(self):
        _, cases, plan = self.plan()
        self.assertEqual(plan["total"]["runs"], len(plan["configs"]) * len(cases) * plan["repeats"])
        self.assertLess(plan["total"]["calls_likely"], plan["total"]["calls_most"])
        self.assertLess(plan["total"]["cost_likely"], plan["total"]["cost_most"])
        self.assertGreater(plan["total"]["cost_likely"], 0)
        self.assertEqual((plan["unpriced"], plan["run_problems"]), ([], []))
        self.assertTrue(plan["router_fee"])

    def test_a_router_config_is_priced_as_the_dearest_model_it_may_pick_plus_the_fee(self):
        experiment, _, plan = self.plan()
        entry = next(c for c in plan["configs"] if c["model"] == "model-router")
        expected = stats.run_cost(PRICES, "gpt-5.4-mini", runner.CALL_INPUT_TOKENS, 0, runner.CALL_OUTPUT_TOKENS, routed=True)
        self.assertAlmostEqual(entry["cost_likely_usd"], expected * entry["calls_likely"])
        self.assertEqual(entry["priced_as"], ["gpt-4.1-mini", "gpt-5.4-mini"])

    def test_a_pin_is_priced_as_the_pinned_model(self):
        experiment = copy.deepcopy(LIVE_EXPERIMENT)
        experiment["configs"][1] = {"id": "router", "model": "model-router",
                                    "router": {"mode": None, "profile": "pin:gpt-4.1"}}
        _, _, plan = self.plan(experiment)
        self.assertEqual(plan["configs"][1]["priced_as"], ["gpt-4.1"])

    def test_a_model_without_a_price_makes_the_total_unknown_not_zero(self):
        experiment = copy.deepcopy(LIVE_EXPERIMENT)
        experiment["configs"][0]["model"] = "gpt-unpriced-9"
        _, _, plan = self.plan(experiment)
        self.assertEqual(plan["unpriced"], ["plain"])
        self.assertIsNone(plan["total"]["cost_likely"])
        self.assertIn("no price for: plain", "\n".join(runner.plan_lines(plan)))

    def test_run_refuses_what_it_cannot_do(self):
        experiment = runner.load_experiment(copy.deepcopy(LIVE_EXPERIMENT))
        cases = [{}] * 2
        self.assertEqual(runner.run_problems(experiment, cases), [])
        experiment["configs"][0]["snapshots"] = True
        experiment["configs"][1]["idle_timeout_minutes"] = 30
        experiment["configs"][1]["instructions_version"] = "v2"
        experiment["agent"] = "my-deployed-agent"
        text = "\n".join(runner.run_problems(experiment, cases))
        for fragment in ("not a library agent", "memory snapshots", "the idle timeout", "needs agent_folder"):
            self.assertIn(fragment, text)
        experiment = runner.load_experiment(copy.deepcopy(LIVE_EXPERIMENT))
        self.assertIn("more than", "\n".join(runner.run_problems(experiment, [{}] * 400)))

    def test_judge_is_priced_for_every_case_repeat_and_config(self):
        _, _, plain = self.plan(copy.deepcopy(LIVE_EXPERIMENT))
        _, _, judged = self.plan({**LIVE_EXPERIMENT, "judge": {"deployment": "gpt-5-mini"}})
        calls = plain["total"]["runs"]
        price = judge_scoring.estimate(PRICES, "gpt-5-mini") * calls
        self.assertEqual(judged["judge"], {"deployment": "gpt-5-mini", "calls": calls, "cost_usd": price,
                                           "evaluators": ["builtin.intent_resolution"], "unavailable": {},
                                           "also_a_config_model": []})
        for key in ("cost_likely", "cost_most"):
            self.assertAlmostEqual(judged["total"][key] - plain["total"][key], price)
        self.assertTrue(experiments.refusals(judged, plain["total"]["cost_likely"], {}))
        _, _, unknown = self.plan({**LIVE_EXPERIMENT, "judge": {"deployment": "unpriced-judge"}})
        self.assertIsNone(unknown["total"]["cost_likely"])
        self.assertIn("judge deployment unpriced-judge", unknown["unpriced"])


class RequestOptionsTests(unittest.TestCase):
    def config(self, **changes):
        return runner.load_experiment({**copy.deepcopy(LIVE_EXPERIMENT),
                                       "configs": [{"id": "x", "model": "gpt-4.1", **changes}],
                                       "baseline_config_id": "x"})["configs"][0]

    def test_a_plain_deployment_sends_no_extra_options(self):
        self.assertEqual(runner.request_options(self.config()), {})

    def test_reasoning_effort_is_passed_through(self):
        self.assertEqual(runner.request_options(self.config(reasoning_effort="low")), {"reasoning": {"effort": "low"}})

    def test_router_controls_need_the_preview_header_and_a_routing_config(self):
        options = runner.request_options(self.config(model="model-router", router={"mode": "cost", "profile": None},
                                                     router_models=["gpt-4.1-mini", "gpt-5.4-mini"]))
        self.assertEqual(options["extra_headers"], {"Foundry-Features": "ModelRouterControls=V1Preview"})
        self.assertEqual(options["extra_body"], {"routing_config": {
            "session_affinity": {"strategy": "none"}, "mode": "cost", "models": ["gpt-4.1-mini", "gpt-5.4-mini"]}})

    def test_a_pin_restricts_the_router_to_one_model(self):
        options = runner.request_options(self.config(model="model-router",
                                                     router={"mode": None, "profile": "pin:gpt-4.1"}))
        self.assertEqual(options["extra_body"]["routing_config"]["models"], ["gpt-4.1"])
        self.assertNotIn("mode", options["extra_body"]["routing_config"])

    def test_a_router_left_on_its_defaults_sends_nothing_extra(self):
        self.assertEqual(runner.request_options(self.config(model="model-router")), {})
        self.assertEqual(runner.request_options(self.config(model="model-router", router={"mode": None, "profile": None})), {})


class ModelFoundry(FakeFoundry):
    """A fake Foundry whose answers say which model wrote them, the way a model-router reply does."""

    model = "gpt-4.1-mini-2025-04-14"
    tool_round_model = None  # what a reply that carries tool calls reports, when it differs from the answer's

    def answer(self, options):
        response = super().answer(options)
        calls_tools = any(item.get("type") == "function_call" for item in response.output)
        response.model = self.tool_round_model if calls_tools and self.tool_round_model else self.model
        return response


class ExperimentEvals(FakeEvals):
    usage = {"prompt_tokens": 4_000, "cached_tokens": 500, "completion_tokens": 1_000}

    def retrieve(self, **options):
        run = super().retrieve(**options)
        run.per_model_usage = [self.usage] if self.usage is not None else []
        return run

    def output_items(self, **options):
        rows = super().output_items(**options)
        for row in rows:
            repeat = int(row.datasource_item["case_id"].split(":", 1)[0])
            row.results = [Result("intent_resolution", repeat == 2, 2 if repeat == 1 else 4)]
        return reversed(rows)

class MultiEvals(ExperimentEvals):
    """Scores every criterion the evaluation was created with; `verdicts` maps a key to (passed, score[, status])."""

    def __init__(self, verdicts):
        super().__init__(verdicts=verdicts, statuses=("completed",))

    def output_items(self, **options):
        rows = FakeEvals.output_items(self, **options)
        for row in rows:
            row.results = [Result(r.fields["name"], *(self.verdicts.get(r.fields["name"]) or (True, 3)))
                           for r in row.results]
        return rows



def fake_live(cap=None, script=(), model=None, log=lambda *_: None, tool_round_model=None, definition=None):
    clock = FakeClock()
    foundry = ModelFoundry(clock, script)
    if model is not None:
        foundry.model = model
    foundry.tool_round_model = tool_round_model
    client = lr.PacedClient(foundry.send, lr.Pacer({}, clock, clock.sleep), clock=clock, sleep=clock.sleep,
                            log=lambda *_: None)
    experiment = runner.load_experiment(copy.deepcopy(definition or LIVE_EXPERIMENT))
    dataset_id, cases = runner.select_cases(experiment)
    tally = asyncio.run(runner.run_experiment(experiment, cases, PRICES, client, today=TODAY, max_cost_usd=cap,
                                              log=log))
    return experiment, dataset_id, cases, foundry, tally



INTERLEAVED_EXPERIMENT = {**LIVE_EXPERIMENT, "run_order": "interleaved"}


class RunOrderTests(unittest.TestCase):
    """Benchmark integrity slice 8: configs take turns on each case, so changing service load hits them all."""

    def test_the_order_is_seeded_a_permutation_and_not_always_the_same(self):
        ids = ["a", "b", "c", "d"]
        orders = [runner.run_order(ids, f"case-{n}", 1) for n in range(20)]
        self.assertTrue(all(sorted(order) == ids for order in orders))
        self.assertEqual(orders, [runner.run_order(ids, f"case-{n}", 1) for n in range(20)])
        self.assertGreater(len({order[0] for order in orders}), 1)
        self.assertNotEqual([runner.run_order(ids, "case-0", repeat) for repeat in range(1, 6)],
                            [orders[0]] * 5)

    def test_interleaved_is_the_default_unless_a_judge_needs_one_config_at_a_time(self):
        base = {key: value for key, value in copy.deepcopy(LIVE_EXPERIMENT).items() if key != "run_order"}
        self.assertEqual(runner.load_experiment(copy.deepcopy(base))["run_order"], "interleaved")
        judged = {**copy.deepcopy(base), "judge": {"deployment": "gpt-5-mini"}}
        self.assertEqual(runner.load_experiment(copy.deepcopy(judged))["run_order"], "sequential")
        for data, problem in (({**judged, "run_order": "interleaved"}, "can't be used with a judge"),
                              ({**base, "run_order": "random"}, "run_order must be interleaved or sequential")):
            with self.assertRaises(er.ReportError) as raised:
                runner.load_experiment(copy.deepcopy(data))
            self.assertIn(problem, str(raised.exception))

    def test_configs_take_turns_and_the_results_match_one_config_at_a_time(self):
        lines = []
        experiment, dataset_id, cases, _, tally = fake_live(cap=100, definition=INTERLEAVED_EXPERIMENT,
                                                           log=lines.append)
        asked = [line.split(":")[0].strip() for line in lines if ": repeat " in line]
        self.assertEqual(sorted(asked), ["plain"] * 4 + ["router"] * 4)
        self.assertNotEqual(asked, ["plain"] * 4 + ["router"] * 4)
        *_, sequential = fake_live(cap=100)
        for config_id in ("plain", "router"):
            self.assertEqual(sorted((run.case_id, run.repeat, run.passed) for run in tally.runs[config_id]),
                             sorted((run.case_id, run.repeat, run.passed) for run in sequential.runs[config_id]))
        report = runner.build_report(experiment, cases, dataset_id, tally, PRICES, created_at="2026-12-19T10:00:00Z",
                                     definition_name="fake.json")
        self.assertEqual(er.errors(report), [])
        self.assertEqual(report["provenance"]["run_order"], {**runner.run_order_record("interleaved"), "seed": 0})
        self.assertNotIn(runner.SEQUENTIAL_LIMIT, report["limits"])

    def test_a_cost_cap_in_an_interleaved_run_leaves_every_config_partly_run(self):
        *_, full = fake_live(cap=100)
        with self.assertRaises(runner.Aborted) as stopped:
            fake_live(cap=full.spent * 0.6, definition=INTERLEAVED_EXPERIMENT)
        runs = stopped.exception.tally.runs
        self.assertTrue(all(0 < len(runs[config_id]) < 4 for config_id in ("plain", "router")))


class ExecutorTests(unittest.TestCase):
    def test_every_config_runs_every_case_in_every_repeat_and_only_the_router_gets_the_controls(self):
        _, _, _, foundry, tally = fake_live(cap=100)
        self.assertEqual(sorted(tally.runs), ["plain", "router"])
        self.assertEqual([len(rows) for rows in tally.runs.values()], [4, 4])
        routed = [call for call in foundry.calls if "extra_headers" in call]
        self.assertTrue(routed)
        self.assertLess(len(routed), len(foundry.calls))
        for call in routed:
            self.assertEqual(call["extra_headers"], runner.ROUTER_HEADERS)
            self.assertEqual(call["extra_body"]["routing_config"]["mode"], "cost")
        self.assertGreater(tally.spent, 0)

    def test_a_finished_run_builds_a_valid_live_report_with_comparisons(self):
        experiment, dataset_id, cases, _, tally = fake_live(cap=100)
        report = runner.build_report(experiment, cases, dataset_id, tally, PRICES, created_at="2026-12-19T10:00:00Z",
                                     definition_name="fake.json")
        self.assertEqual(er.errors(report), [])
        self.assertEqual(report["mode"], "live")
        self.assertEqual([c["config_id"] for c in report["comparisons"]], ["router"])
        router = next(r for r in report["results"] if r["config_id"] == "router")
        self.assertEqual(router["router_picks"], {"gpt-4.1-mini": 4})
        for result in report["results"]:
            self.assertIsNotNone(result["cost_per_100_conversations_usd"])
            self.assertIsNone(result["judge_score"])
        self.assertTrue(any("No judge scored" in limit for limit in report["limits"]))

    def test_requests_sent_again_after_a_429_or_a_service_error_are_in_the_reliability_summary(self):
        experiment, dataset_id, cases, _, tally = fake_live(cap=100, script=[HttpError(429), HttpError(503)])
        report = runner.build_report(experiment, cases, dataset_id, tally, PRICES, created_at="2026-12-19T10:00:00Z",
                                     definition_name="fake.json")
        self.assertEqual(er.errors(report), [])
        first, other = report["results"]
        self.assertEqual(first["reliability"], {"attempts": 4, "errors": 0, "error_rate": 0.0, "timeouts": 0,
                                                "timeout_rate": 0.0, "retried": 1, "retry_rate": 0.25, "retries": 2})
        self.assertEqual([row["retries"] for row in first["case_measurements"] if "retries" in row], [2])
        self.assertEqual(other["reliability"]["retries"], 0)
        # These fake sends don't stream, so time to first token is not measured, not 0.
        for result in report["results"]:
            self.assertEqual((result["latency_s"]["first_reply_p50"], result["latency_s"]["first_reply_measured"]),
                             (None, 0))
            self.assertIsNotNone(result["case_agreement"])

    def test_a_streamed_run_is_timed_to_the_first_token_of_each_conversations_first_call(self):
        # #949: only the first model call of a conversation counts. Here each conversation opens with a tool call;
        # a streamed tool call writes no text first, so it has no time to first token and the run is not measured.
        plain = ModelFoundry.send
        for first_call, expected in ((0.3, 0.3), (None, None)):
            with self.subTest(first_call=first_call):
                async def streamed(foundry, options, first_call=first_call):
                    opens = len(options["input"]) == 1
                    return await plain(foundry, options), (first_call if opens else 9.0)

                with mock.patch.object(ModelFoundry, "send", streamed):
                    experiment, dataset_id, cases, _, tally = fake_live(cap=100)
                runs = [run for rows in tally.runs.values() for run in rows]
                self.assertEqual({run.first_reply_seconds for run in runs}, {expected})
                report = runner.build_report(experiment, cases, dataset_id, tally, PRICES,
                                             created_at="2026-12-19T10:00:00Z", definition_name="fake.json")
                self.assertEqual(er.errors(report), [])
                for result in report["results"]:
                    self.assertEqual(result["latency_s"]["first_reply_measured"], 4 if expected else 0)
                    self.assertEqual(result["latency_s"]["first_reply_p50"], expected)

    def test_a_reply_that_breaks_off_mid_stream_fails_that_question_and_the_experiment_carries_on(self):
        # #980 review: a broken stream is scored as an incomplete answer, never sent again, and doesn't abort.
        plain, broke = ModelFoundry.send, []

        async def breaks_once(foundry, options):
            if not broke:
                broke.append(options)
                raise TurnFailed("incomplete")
            return await plain(foundry, options)

        _, _, _, baseline, _ = fake_live(cap=100)
        with mock.patch.object(ModelFoundry, "send", breaks_once):
            experiment, dataset_id, cases, foundry, tally = fake_live(cap=100)
        runs = [run for rows in tally.runs.values() for run in rows]
        self.assertEqual(len(runs), 8)
        self.assertEqual([run.outcome for run in runs].count(scoring_contract.ERROR_INCOMPLETE), 1)
        broken_config = next(config for config, rows in tally.runs.items()
                             if any(run.outcome == scoring_contract.ERROR_INCOMPLETE for run in rows))
        # Its cost is unknown, so it is listed as unpriced rather than counted as free.
        self.assertEqual(tally.unpriced_calls(broken_config), 1)
        # Nothing was sent again: the broken question's later calls never happened, the rest all ran.
        self.assertLess(len(foundry.calls), len(baseline.calls))
        report = runner.build_report(experiment, cases, dataset_id, tally, PRICES, created_at="2026-12-19T10:00:00Z",
                                     definition_name="fake.json")
        self.assertEqual(er.errors(report), [])
        broken = next(result for result in report["results"] if result["config_id"] == broken_config)
        self.assertEqual((broken["reliability"]["errors"], broken["reliability"]["retries"]), (1, 0))

    def test_a_pin_given_without_a_mode_still_builds_a_valid_report(self):
        definition = copy.deepcopy(LIVE_EXPERIMENT)
        definition["configs"][1]["router"] = {"profile": "pin:gpt-4.1"}
        experiment, dataset_id, cases, _, tally = fake_live(cap=100, definition=definition)
        report = runner.build_report(experiment, cases, dataset_id, tally, PRICES, created_at="2026-12-19T10:00:00Z",
                                     definition_name="fake.json")
        self.assertEqual(er.errors(report), [])
        self.assertEqual(report["configs"][1]["router"], {"mode": None, "profile": "pin:gpt-4.1"})

    def test_a_setup_with_calls_that_have_no_price_shows_no_cost_and_the_report_says_so(self):
        # Uncapped: a capped run stops on usage it can neither price nor bound (the next test).
        experiment, dataset_id, cases, _, tally = fake_live(cap=None, model="gpt-9-unpriced-2026-01-01")
        report = runner.build_report(experiment, cases, dataset_id, tally, PRICES, created_at="2026-12-19T10:00:00Z",
                                     definition_name="fake.json")
        self.assertEqual(er.errors(report), [])
        plain, router = report["results"]
        self.assertIsNotNone(plain["cost_per_100_conversations_usd"])
        self.assertIsNone(router["cost_per_100_conversations_usd"])
        self.assertEqual(router["router_picks"], {"gpt-9-unpriced": 4})
        not_measured = [limit for limit in report["limits"] if limit.startswith("Cost was not measured")]
        self.assertEqual(len(not_measured), 1)
        self.assertIn("for router:", not_measured[0])
        self.assertIn("no price for gpt-9-unpriced", not_measured[0])
        spend = next(note for note in report["notes"] if note.startswith("Live run."))
        self.assertIn(f"counting only the {tally.priced_calls()} model calls that could be priced", spend)
        self.assertIn(f"The other {tally.unpriced_calls()} had no price and are not counted", spend)
        self.assertGreater(tally.unpriced_calls(), 0)
        self.assertEqual(tally.unpriced_calls("plain"), 0)
        self.assertFalse(any("left out of the cost average" in note for note in report["notes"]))
        self.assertEqual(report["comparisons"][0]["verdict"], "inconclusive")
        self.assertIsNone(report["comparisons"][0]["cost_delta_pct"])

    def test_a_live_report_records_its_evidence_class_and_how_to_reproduce_it(self):
        experiment, dataset_id, cases, _, tally = fake_live(cap=100)
        tally.models = {"router": {"gpt-4.1": "gpt-4.1-2025-04-14"}, "plain": {}}
        with mock.patch.object(er, "git_state", return_value=("abc123", True)):
            report = runner.build_report(experiment, cases, dataset_id, tally, PRICES, created_at="2026-12-19T10:00:00Z",
                                         definition_name="x.json", model_revision="2026-12-01")
        self.assertEqual(er.errors(report), [])
        self.assertEqual(report["evidence_class"], "live_measured")
        self.assertEqual(report["provenance"], {
            "built_with_commit": "abc123", "built_with_dirty_tree": True, "model_revision": "2026-12-01",
            "models_reported": {"router": ["gpt-4.1-2025-04-14"]}, "runner": "evaluations/experiments.py run",
            "run_order": runner.run_order_record(runner.SEQUENTIAL)})
        self.assertIsNone(report["provenance"]["run_order"]["seed"])
        self.assertIn(runner.SEQUENTIAL_LIMIT, report["limits"])
        text = "\n".join(experiments_render.render(report))
        self.assertIn("Evidence: Measured in a live run. Built from commit `abc123` with uncommitted changes.", text)

    def test_a_routed_model_without_a_price_stops_a_capped_run_and_is_logged_once_otherwise(self):
        # #986 review: usage with neither a price nor a bound would let the cap be exceeded.
        with self.assertRaises(runner.Aborted) as stopped:
            fake_live(cap=100, model="gpt-9-unpriced-2026-01-01")
        self.assertIn("router: no price for gpt-9-unpriced", str(stopped.exception))
        self.assertIn("neither priced nor bounded", str(stopped.exception))
        self.assertEqual(len(stopped.exception.tally.runs["router"]), 1)
        lines = []
        *_, tally = fake_live(cap=None, model="gpt-9-unpriced-2026-01-01", log=lines.append)
        notices = [line for line in lines if "no price for gpt-9-unpriced" in line]
        self.assertEqual(len(notices), 1)
        self.assertIn("can't be priced or bounded", notices[0])
        self.assertEqual(tally.unpriced["router"], {"no price for gpt-9-unpriced": tally.unpriced_calls()})

    def test_a_tool_call_round_that_names_only_the_router_is_priced_at_the_model_that_answered(self):
        *_, baseline = fake_live(cap=100)
        experiment, dataset_id, cases, _, tally = fake_live(cap=100, tool_round_model="model-router")
        self.assertEqual(baseline.substituted, {})
        self.assertEqual(tally.unpriced, {})
        self.assertGreater(tally.substituted["router"], 0)
        # The same tokens at the same model cost the same, whatever name the tool-call round reported.
        self.assertAlmostEqual(tally.spent, baseline.spent)
        self.assertEqual([run.cost_usd for run in tally.runs["router"]],
                         [run.cost_usd for run in baseline.runs["router"]])
        self.assertTrue(all(run.cost_usd for run in tally.runs["router"]))
        report = runner.build_report(experiment, cases, dataset_id, tally, PRICES, created_at="2026-12-19T10:00:00Z",
                                     definition_name="fake.json")
        self.assertEqual(er.errors(report), [])
        self.assertIsNotNone(report["results"][1]["cost_per_100_conversations_usd"])
        self.assertEqual(report["limits"].count(runner.TOOL_ROUND_NOTE), 1)
        # The report says how unanswered questions count, in the scoring contract's terms (slice 3).
        self.assertIn(runner.OUTCOME_LIMIT, report["limits"])
        self.assertFalse(any("failed run" in limit for limit in report["limits"]))
        # Counted in the spend, so counted against the cap.
        with self.assertRaises(runner.Aborted):
            fake_live(cap=baseline.spent * 0.99, tool_round_model="model-router")
        # #986 review: the tool round may have been routed elsewhere, so the cap counts its own ceiling as well.
        self.assertEqual(baseline.unpriced_at_most, 0)
        self.assertGreater(tally.unpriced_at_most, 0)

    def test_only_a_pinned_route_lets_a_tool_round_that_names_the_router_count_at_the_answering_model(self):
        definition = copy.deepcopy(LIVE_EXPERIMENT)
        definition["configs"][1]["router"] = {"profile": "pin:gpt-4.1-mini"}
        *_, pinned = fake_live(cap=100, tool_round_model="model-router", definition=definition)
        self.assertGreater(pinned.substituted["router"], 0)
        self.assertEqual(pinned.unpriced_at_most, 0)

    def test_the_tool_round_sentence_is_left_out_when_no_call_was_priced_that_way(self):
        experiment, dataset_id, cases, _, tally = fake_live(cap=100)
        report = runner.build_report(experiment, cases, dataset_id, tally, PRICES, created_at="2026-12-19T10:00:00Z",
                                     definition_name="fake.json")
        self.assertNotIn(runner.TOOL_ROUND_NOTE, report["limits"])
        self.assertIn(importer.ROUTER_FEE_NOTE, report["limits"])

    def test_a_routed_run_that_only_names_the_router_stays_unpriced_with_a_reason(self):
        lines = []
        experiment, dataset_id, cases, _, tally = fake_live(cap=100, model="model-router", log=lines.append)
        reason = "only the router's name was reported"
        self.assertEqual(tally.unpriced["router"], {reason: tally.unpriced_calls()})
        self.assertEqual(tally.substituted, {})
        self.assertEqual(len([line for line in lines if reason in line]), 1)
        self.assertTrue(all(run.cost_usd is None for run in tally.runs["router"]))
        report = runner.build_report(experiment, cases, dataset_id, tally, PRICES, created_at="2026-12-19T10:00:00Z",
                                     definition_name="fake.json")
        self.assertIsNone(report["results"][1]["cost_per_100_conversations_usd"])
        self.assertTrue(any(limit.startswith("Cost was not measured for router") and reason in limit
                            for limit in report["limits"]))
        self.assertNotIn(runner.TOOL_ROUND_NOTE, report["limits"])

    def test_routed_calls_that_name_no_model_count_against_the_cap_at_their_dearest_but_not_as_spend(self):
        # A hosted agent's reply names the agent, not the routed model. Its cost stays unknown, but the cap counts
        # its reported tokens at the dearest model the router picks from, plus the fee, instead of ignoring it.
        lines = []
        experiment, dataset_id, cases, _, tally = fake_live(cap=100, model="model-router", log=lines.append)
        *_, plain_only = fake_live(cap=100)
        self.assertGreater(tally.unpriced_at_most, 0)
        self.assertTrue(any("count against the cap at the most they can have cost" in line for line in lines), lines)
        # #986 review: with no declared router_models, each call counts at the dearest model in the price list, not
        # the dearest default pick.
        dearest = max(pricing.call_cost(PRICES, model, 1, 0, 1, routed=True)
                      for model in pricing.ceiling_models(PRICES))
        default = max(pricing.call_cost(PRICES, model, 1, 0, 1, routed=True)
                      for model in pricing.router_candidates(PRICES))
        self.assertGreater(dearest, default)
        report = runner.build_report(experiment, cases, dataset_id, tally, PRICES, created_at="2026-12-19T10:00:00Z",
                                     definition_name="fake.json")
        self.assertEqual(er.errors(report), [])
        spend = next(note for note in report["notes"] if note.startswith("Live run."))
        self.assertIn(f"The cost cap also counted up to ${tally.unpriced_at_most:,.2f} more for calls that didn't "
                      "name their own model", spend)
        self.assertIn("dearest model in the price list", spend)
        # Not measured spend: the router config adds nothing to it.
        self.assertAlmostEqual(tally.spent, sum(run.cost_usd or 0 for run in tally.runs["plain"]))
        self.assertLess(tally.spent, plain_only.spent)
        with self.assertRaises(runner.Aborted) as stopped:
            fake_live(cap=tally.spent + tally.unpriced_at_most / 2, model="model-router")
        self.assertIn("for calls that named no model or no tokens", str(stopped.exception))

    def test_a_deployed_agents_own_model_call_list_is_not_trusted(self):
        # #986: `deployed_agent` can name any agent in the project, which could write `lab_model_calls` itself, and
        # token sums matching the reply don't prove which models ran. The call keeps no model and its ceiling.
        from types import SimpleNamespace

        breakdown = '{"v":1,"calls":[["gpt-4.1-nano-2025-04-14",900,0,40],["gpt-4.1-nano-2025-04-14",1300,256,120]]}'

        class Hosted:
            async def create(self, **options):
                return SimpleNamespace(model="customer-support-escalation:3", model_extra={},
                                       metadata={"lab_model_calls": breakdown},
                                       usage={"input_tokens": 2200, "output_tokens": 160,
                                              "input_tokens_details": {"cached_tokens": 256}})

        client = runner.ConfiguredClient(Hosted(), {}, agent_name="customer-support-escalation")
        asyncio.run(client.create(input="question"))
        self.assertEqual([(call["reported_model"], call["input_tokens"], call["output_tokens"]) for call in client.calls],
                         [(None, 2200, 160)])
        config = {"id": "deployed", "model": "model-router", "deployed": True, "router": {}, "router_models": []}
        self.assertIsNone(runner._call_cost(PRICES, config, client.calls[0], runner.answering_model(client.calls)))
        self.assertGreater(runner._routed_ceiling(PRICES, config, client.calls[0]),
                           pricing.call_cost(PRICES, "gpt-4.1-nano", 2200, 0, 160, routed=True))

    def test_a_declared_router_model_list_bounds_the_ceiling_and_each_call_is_bounded_on_its_own(self):
        # #986 review: the ceiling uses the experiment's router_models when it declares them, and a call that named no
        # model is never priced at another call's answering model.
        listed_definition, unlisted_definition = copy.deepcopy(LIVE_EXPERIMENT), copy.deepcopy(LIVE_EXPERIMENT)
        listed_definition["configs"][1]["router_models"] = ["gpt-4.1-mini"]
        unlisted_definition["configs"][1]["router_models"] = []
        *_, listed = fake_live(cap=100, model="model-router", definition=listed_definition)
        *_, unlisted = fake_live(cap=100, model="model-router", definition=unlisted_definition)
        self.assertGreater(listed.unpriced_at_most, 0)
        self.assertLess(listed.unpriced_at_most, unlisted.unpriced_at_most)
        config = {"model": "model-router", "deployed": False, "router": {}, "router_models": []}
        call = {"input_tokens": 3000, "cached_tokens": 0, "output_tokens": 500, "reported_model": "model-router"}
        ceiling = runner._routed_ceiling(PRICES, config, call)
        expected = max(pricing.call_cost(PRICES, model, 3000, 0, 500, routed=True)
                       for model in pricing.ceiling_models(PRICES))
        self.assertAlmostEqual(ceiling, expected, 9)
        # GPT-5.4, which no default list includes, is under the ceiling.
        self.assertGreaterEqual(ceiling, pricing.call_cost(PRICES, "gpt-5.4", 3000, 0, 500, routed=True))

    def test_the_answering_model_is_the_last_reported_model_that_is_not_a_router_name(self):
        def calls(*names):
            return [{"reported_model": name} for name in names]

        self.assertEqual(runner.answering_model(calls("model-router", "gpt-5.6-luna-2026-07-09")),
                         "gpt-5.6-luna-2026-07-09")
        self.assertEqual(runner.answering_model(calls("gpt-4.1", "model-router-2025-11-18", None)), "gpt-4.1")
        self.assertIsNone(runner.answering_model(calls("model-router", None)))
        self.assertIsNone(runner.answering_model([]))

    def test_a_call_without_a_cached_count_still_counts_against_the_cap_at_its_upper_bound(self):
        record = runner.usage_record

        def without_cached(*args, **kwargs):
            return {**record(*args, **kwargs), "cached_tokens": None}

        lines = []
        def records_without_cached(*args, **kwargs):
            return [{**record, "cached_tokens": None} for record in library_preview.usage_records(*args, **kwargs)]

        with mock.patch.object(runner, "usage_record", side_effect=without_cached), \
                mock.patch.object(runner, "usage_records", side_effect=records_without_cached):
            *_, tally = fake_live(cap=100, log=lines.append)
            self.assertGreater(tally.spent, 0)
            self.assertEqual(tally.unpriced["plain"], {runner.NO_CACHED_COUNT: tally.unpriced_calls("plain")})
            notices = [line for line in lines if runner.NO_CACHED_COUNT in line]
            self.assertEqual(len(notices), 2)  # once per config
            self.assertIn("count against the cap", notices[0])
            self.assertTrue(all(run.cost_usd is None for rows in tally.runs.values() for run in rows))
            with self.assertRaises(runner.Aborted) as caught:
                fake_live(cap=1e-9)
        self.assertIn("cost cap", str(caught.exception))

    def test_the_unpriced_reason_for_a_missing_cached_count_names_it(self):
        config = {"model": "gpt-4.1-mini", "deployed": False}
        call = {"input_tokens": 1000, "cached_tokens": None, "output_tokens": 100, "reported_model": "gpt-4.1-mini"}
        self.assertEqual(runner.unpriced_reason(PRICES, config, call), runner.NO_CACHED_COUNT)
        self.assertGreater(runner._cap_cost(PRICES, config, call), 0)
        unpriced = {"model": "gpt-9-unpriced", "deployed": False}
        self.assertEqual(runner.unpriced_reason(PRICES, unpriced, {**call, "reported_model": "gpt-9-unpriced"}),
                         "no price for gpt-9-unpriced")
        self.assertIsNone(runner._cap_cost(PRICES, unpriced, {**call, "reported_model": "gpt-9-unpriced"}))

    def test_a_cost_cap_stops_the_run_and_keeps_what_was_finished(self):
        with self.assertRaises(runner.Aborted) as caught:
            fake_live(cap=1e-9)
        tally = caught.exception.tally
        self.assertIn("cost cap", str(caught.exception))
        self.assertEqual(sum(len(rows) for rows in tally.runs.values()), 1)
        with tempfile.TemporaryDirectory() as directory:
            saved = runner.save_partial("fake-run", tally, directory)
            data = json.loads(saved.read_text(encoding="utf-8"))
        self.assertEqual(saved.name, "fake-run-partial.json")
        self.assertEqual(len(data["runs"]["plain"]), 1)

    def test_a_request_that_keeps_failing_stops_the_whole_run(self):
        class Broken(Exception):
            status_code = 400
            response = None

        with self.assertRaises(runner.Aborted):
            fake_live(cap=100, script=[Broken("bad request")])

    def test_a_content_filter_rejection_is_a_blocked_run_and_the_run_carries_on(self):
        class Rejected(Exception):
            status_code = 400
            response = None
            code = "content_filter"

        lines = []
        experiment, dataset_id, cases, foundry, tally = fake_live(cap=100, script=[Rejected(
            "The response was filtered due to the prompt triggering Azure OpenAI's content management policy.")],
            log=lines.append)
        self.assertEqual([len(rows) for rows in tally.runs.values()], [4, 4])
        first = tally.runs["plain"][0]
        self.assertEqual((first.passed, first.blocked, first.failures), (False, True, (stats.BLOCKED_REASON,)))
        self.assertIsNone(first.cost_usd)
        self.assertEqual(tally.blocked_runs(), 1)
        self.assertEqual(sum(run.blocked for run in tally.runs["router"]), 0)
        self.assertTrue(all(run.cost_usd for run in tally.runs["plain"][1:]))
        self.assertEqual(len(foundry.calls), tally.priced_calls() + 1)  # the rejected request is the only one with no usage
        self.assertTrue(any("BLOCKED" in line and "plain" in line for line in lines))
        report = runner.build_report(experiment, cases, dataset_id, tally, PRICES, created_at="2026-12-19T10:00:00Z",
                                     definition_name="fake.json")
        self.assertEqual(er.errors(report), [])
        plain = report["results"][0]
        reasons = [case["reason"] for case in plain["failed_cases"]]
        self.assertEqual(reasons.count(stats.BLOCKED_REASON), 1)
        self.assertLess(plain["pass_rate"]["mean"], 1)
        self.assertTrue(any("1 of 4 runs were blocked by the platform content filter" in note
                            and "agent did not answer" in note for note in report["notes"]))
        self.assertIn(runner.BLOCKED_LIMIT, report["limits"])

    def test_the_blocked_limit_is_left_out_when_nothing_was_blocked(self):
        experiment, dataset_id, cases, _, tally = fake_live(cap=100)
        report = runner.build_report(experiment, cases, dataset_id, tally, PRICES, created_at="2026-12-19T10:00:00Z",
                                     definition_name="fake.json")
        self.assertNotIn(runner.BLOCKED_LIMIT, report["limits"])
        self.assertFalse(any("content filter" in note for note in report["notes"]))

    def test_a_filter_message_on_any_other_status_still_stops_the_run(self):
        class Unavailable(Exception):
            status_code = 403
            response = None

        with self.assertRaises(runner.Aborted):
            fake_live(cap=100, script=[Unavailable("content management policy")])


class OwnAgentFixture(unittest.TestCase):
    """A deployed agent or an agent folder, with two small cases of its own, all in a temporary directory."""

    CASES = {"schema_version": 1, "cases": [
        {"id": "greets", "template_id": "my-agent", "category": "basic", "input": "Say hello.",
         "checks": {"must_include": ["Answer"]}},
        {"id": "two-turns", "template_id": "my-agent", "category": "basic", "input": "Start.",
         "checks": {"must_include": ["Answer"]},
         "follow_ups": [{"input": "Go on.", "checks": {"must_include": ["Answer"]}}]},
    ]}
    VERSIONS = {"instructions.md": "Be brief.\n", ".agent_configs/baseline/instructions.md": "Be thorough.\n"}

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.cases_path = self.root / "cases.json"
        self.CASES = copy.deepcopy(OwnAgentFixture.CASES)
        self.cases_path.write_text(json.dumps(self.CASES), encoding="utf-8")
        folder = self.root / "agents" / "my-agent"
        for name, text in self.VERSIONS.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text, encoding="utf-8")
        patch = mock.patch.object(runner, "REPO_ROOT", self.root)
        patch.start()
        self.addCleanup(patch.stop)

    def definition(self, **changes):
        base = {"experiment_id": "own-agent", "dataset": {"path": str(self.cases_path)}, "repeats": 2,
                "run_order": "sequential",
                "baseline_config_id": "a", "configs": [{"id": "a", "model": "gpt-4.1-mini"},
                                                       {"id": "b", "model": "gpt-4.1-mini"}]}
        return {**base, **changes}

    def deployed(self, **changes):
        configs = [{"id": "a", "agent_version": "1"}, {"id": "b", "agent_version": "2", "model": "gpt-4.1-mini"}]
        return self.definition(deployed_agent={"name": "my-agent"}, configs=configs, **changes)

    def folder(self, **changes):
        configs = [{"id": "a", "model": "gpt-4.1-mini"},
                   {"id": "b", "model": "gpt-4.1-mini", "instructions_version": "baseline"}]
        return self.definition(agent="my-agent", agent_folder="agents/my-agent", configs=configs, **changes)

    def run_fake(self, data, script=(), *, judge=None):
        clock = FakeClock()
        foundry = ModelFoundry(clock, script)
        client = lr.PacedClient(foundry.send, lr.Pacer({}, clock, clock.sleep), clock=clock, sleep=clock.sleep,
                                log=lambda *_: None)
        experiment = runner.load_experiment(data)
        dataset_id, cases = runner.select_cases(experiment)
        tally = asyncio.run(runner.run_experiment(experiment, cases, PRICES, client, today=TODAY, max_cost_usd=100,
                                                  log=lambda *_: None, judge=judge))
        report = runner.build_report(experiment, cases, dataset_id, tally, PRICES, created_at="2026-12-19T10:00:00Z",
                                     definition_name="own.json")
        return experiment, foundry, tally, report


class DeployedAgentTests(OwnAgentFixture):
    def test_a_deployed_agent_is_named_by_reference_and_its_name_is_the_default_agent(self):
        experiment = runner.load_experiment(self.deployed())
        self.assertEqual(experiment["agent"], "my-agent")
        self.assertEqual(runner.mode_of(experiment), "deployed")
        self.assertEqual(experiment["configs"][0]["model"], None)

    def test_a_bad_reference_or_folder_is_refused_when_the_definition_loads(self):
        for changes, fragment in (({"deployed_agent": {"name": "bad name!"}}, "deployed_agent.name"),
                                  ({"deployed_agent": {"name": "x", "url": "y"}}, "unknown key 'url'"),
                                  ({"deployed_agent": "x"}, "must be an object"),
                                  ({"agent": "x", "agent_folder": "../elsewhere"}, "agent_folder must be a folder"),
                                  ({"agent": "x", "agent_folder": "/etc"}, "agent_folder must be a folder")):
            with self.assertRaises(er.ReportError, msg=changes) as caught:
                runner.load_experiment(self.definition(**changes))
            self.assertIn(fragment, "\n".join(caught.exception.problems))
        with self.assertRaises(er.ReportError) as caught:
            runner.load_experiment(self.definition(configs=[{"id": "a", "model": "gpt-4.1-mini"}], baseline_config_id="a"))
        self.assertIn("agent is required", "\n".join(caught.exception.problems))

    def test_a_filter_rejection_in_a_multi_turn_chat_case_is_blocked_and_the_run_continues(self):
        class Rejected(Exception):
            status_code = 400
            response = None

        message = "The response was filtered due to the prompt triggering Azure OpenAI's content management policy."
        _, _, tally, report = self.run_fake(self.deployed(), script=[Rejected(message)])
        first = tally.runs["a"][0]
        self.assertEqual((first.passed, first.blocked), (False, True))
        self.assertEqual(tally.blocked_runs(), 1)
        self.assertEqual([len(rows) for rows in tally.runs.values()], [4, 4])
        self.assertEqual(er.errors(report), [])
        self.assertIn(runner.BLOCKED_LIMIT, report["limits"])

    def test_the_plan_is_one_call_a_turn_and_says_it_runs_by_reference(self):
        experiment = runner.load_experiment(self.deployed())
        _, cases = runner.select_cases(experiment)
        plan = runner.build_plan(experiment, cases, PRICES)
        self.assertEqual(plan["mode"], "deployed")
        self.assertEqual(plan["run_problems"], [])
        self.assertEqual([c["calls_likely"] for c in plan["configs"]], [6, 6])  # 2 cases, 3 turns, 2 repeats
        self.assertEqual([c["agent"] for c in plan["configs"]], ["my-agent@1", "my-agent@2"])
        self.assertEqual(plan["unpriced"], ["a"])  # no model named, so no price
        self.assertEqual(plan["configs"][0]["model"], runner.AGENT_MODEL)
        text = "\n".join(runner.plan_lines(plan))
        self.assertIn("by reference", text)
        self.assertIn("agent my-agent@2", text)

    def test_run_refuses_what_a_deployed_agent_cannot_take(self):
        data = self.deployed()
        data["configs"][0].update(reasoning_effort="low", instructions_version="baseline", snapshots=True)
        data["configs"][1].update(model="model-router", router={"mode": "cost", "profile": None})
        experiment = runner.load_experiment(data)
        _, cases = runner.select_cases(experiment)
        text = "\n".join(runner.run_problems(experiment, cases))
        for fragment in ("the reasoning effort", "needs agent_folder", "cannot change memory snapshots",
                         "the model router's controls"):
            self.assertIn(fragment, text)

    def test_cases_that_need_tool_receipts_are_refused(self):
        self.CASES["cases"][0]["checks"]["expected_tools"] = ["lookup_account"]
        self.cases_path.write_text(json.dumps(self.CASES), encoding="utf-8")
        experiment = runner.load_experiment(self.deployed())
        _, cases = runner.select_cases(experiment)
        self.assertIn("check tool receipts, which only the library's own agents produce: greets", "\n".join(runner.run_problems(experiment, cases)))

    def test_agent_version_needs_a_deployed_agent(self):
        data = self.folder()
        data["configs"][0]["agent_version"] = "3"
        experiment = runner.load_experiment(data)
        _, cases = runner.select_cases(experiment)
        self.assertIn("agent_version needs deployed_agent", "\n".join(runner.run_problems(experiment, cases)))

    def test_every_deployed_turn_opts_out_of_storage_with_or_without_a_judge(self):
        for judged in (False, True):
            with self.subTest(judged=judged):
                data = self.deployed()
                judge = None
                if judged:
                    data["judge"] = {"deployment": "gpt-5-mini"}
                    evals = ExperimentEvals(statuses=("completed",))
                    judge = judge_scoring.FoundryJudge(evals, data["experiment_id"], data["judge"]["deployment"])
                _, foundry, tally, _ = self.run_fake(data, judge=judge)
                self.assertEqual(len(foundry.calls), 12)  # 2 configs x 2 repeats x 3 turns
                for call, version in zip(foundry.calls, ["1"] * 6 + ["2"] * 6, strict=True):
                    self.assertIs(call.get("store"), False)
                    self.assertEqual(set(call), {"input", "extra_body", "store"})
                    self.assertEqual(call["extra_body"], {
                        "agent_reference": {"type": "agent_reference", "name": "my-agent", "version": version},
                    })
                self.assertEqual([m["role"] for m in foundry.calls[2]["input"]], ["user", "assistant", "user"])
                self.assertEqual(len(tally.runs["a"]), 4)
                if judged:
                    self.assertEqual(len(evals.runs), 2)

    def test_the_report_names_the_agent_and_version_and_stays_valid(self):
        _, _, _, report = self.run_fake(self.deployed())
        self.assertEqual(er.errors(report), [])
        self.assertEqual([c["agent"] for c in report["configs"]], ["my-agent@1", "my-agent@2"])
        self.assertEqual([c["model"] for c in report["configs"]], [runner.AGENT_MODEL, "gpt-4.1-mini"])
        self.assertTrue(all(c["instructions_version"] is None and c["tools"] == [] for c in report["configs"]))
        self.assertEqual({s["kind"] for s in report["sources"]}, {"experiment", "deployed-agent"})
        self.assertTrue(any("called by reference" in limit for limit in report["limits"]))
        self.assertNotIn("agent_version", report["configs"][0])
        # The reported model prices the run even when the definition names none.
        self.assertIsNotNone(report["results"][0]["cost_per_100_conversations_usd"])


class AgentFolderTests(OwnAgentFixture):
    def test_current_is_instructions_md_and_a_named_version_is_read_from_agent_configs(self):
        experiment = runner.load_experiment(self.folder())
        found, problems = runner.resolve_instructions(experiment)
        self.assertEqual(problems, [])
        self.assertTrue(found["a"][0].startswith("current@sha256:"))
        self.assertTrue(found["b"][0].startswith("baseline@sha256:"))
        self.assertEqual((found["a"][1], found["b"][1]), ("Be brief.\n", "Be thorough.\n"))
        self.assertNotEqual(found["a"][0], found["b"][0])

    def test_a_missing_or_empty_version_is_a_plain_run_problem(self):
        data = self.folder()
        data["configs"][1]["instructions_version"] = "v9"
        (self.root / "agents" / "my-agent" / ".agent_configs" / "baseline" / "instructions.md").write_text(" \n")
        data["configs"].append({"id": "c", "model": "gpt-4.1-mini", "instructions_version": "baseline"})
        experiment = runner.load_experiment(data)
        _, cases = runner.select_cases(experiment)
        text = "\n".join(runner.run_problems(experiment, cases))
        self.assertIn("b: instructions version 'v9': can't read agents/my-agent/.agent_configs/v9/instructions.md", text)
        self.assertIn("c: instructions version 'baseline': agents/my-agent/.agent_configs/baseline/instructions.md is empty", text)

    def test_the_plan_shows_each_digest_and_runs_as_plain_chat(self):
        experiment = runner.load_experiment(self.folder())
        _, cases = runner.select_cases(experiment)
        plan = runner.build_plan(experiment, cases, PRICES)
        self.assertEqual(plan["run_problems"], [])
        self.assertEqual(plan["unpriced"], [])
        text = "\n".join(runner.plan_lines(plan))
        self.assertIn("instructions baseline@sha256:", text)
        self.assertIn("plain chat", text)

    def test_each_config_sends_its_own_instructions_to_its_model_and_nothing_is_edited(self):
        before = (self.root / "agents" / "my-agent" / "instructions.md").read_bytes()
        _, foundry, _, report = self.run_fake(self.folder())
        self.assertEqual({call["instructions"] for call in foundry.calls[:6]}, {"Be brief.\n"})
        self.assertEqual({call["instructions"] for call in foundry.calls[6:]}, {"Be thorough.\n"})
        for call in foundry.calls:
            self.assertEqual((call["model"], call["store"]), ("gpt-4.1-mini", False))
            self.assertNotIn("tools", call)
            self.assertNotIn("extra_body", call)
        self.assertEqual((self.root / "agents" / "my-agent" / "instructions.md").read_bytes(), before)
        self.assertEqual(er.errors(report), [])
        digests = [c["instructions_version"] for c in report["configs"]]
        self.assertTrue(digests[0].startswith("current@sha256:") and digests[1].startswith("baseline@sha256:"))
        self.assertEqual([c["agent"] for c in report["configs"]], ["my-agent", "my-agent"])
        self.assertEqual({s["kind"] for s in report["sources"]}, {"experiment", "agent-folder"})
        self.assertEqual(report["comparisons"][0]["config_id"], "b")

    def test_the_report_keeps_the_digest_of_the_instructions_that_were_sent(self):
        path = self.root / "agents" / "my-agent" / "instructions.md"
        original = runner.build_report

        def after_edit(*args, **kwargs):
            path.write_text("Instructions edited after the model calls.\n", encoding="utf-8")
            return original(*args, **kwargs)

        experiment = runner.load_experiment(self.folder())
        expected = runner.resolve_instructions(experiment)[0]["a"][0]
        with mock.patch.object(runner, "build_report", side_effect=after_edit):
            _, foundry, _, report = self.run_fake(self.folder())
        self.assertEqual(foundry.calls[0]["instructions"], "Be brief.\n")
        self.assertEqual(report["configs"][0]["instructions_version"], expected)

    def test_a_deployed_agent_and_a_folder_cannot_be_combined(self):
        data = self.deployed(agent_folder="agents/my-agent")
        experiment = runner.load_experiment(data)
        _, cases = runner.select_cases(experiment)
        self.assertIn("can't be used together", "\n".join(runner.run_problems(experiment, cases)))

    def test_the_cli_plans_and_dry_runs_both_modes_without_sending_anything(self):
        def refuse(endpoint):
            raise AssertionError("a request would have been sent")

        for data in (self.deployed(), self.folder()):
            path = self.root / "experiment.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            for command in (["plan", str(path)], ["run", str(path), "--max-cost-usd", "5"]):
                code, text = quiet(experiments.main, command, open_client=refuse, environ={})
                self.assertEqual(code, 0, text)
        live, text = quiet(experiments.main, ["run", str(path), "--live", "--max-cost-usd", "5"], open_client=refuse,
                           environ={lr.ENV_ENDPOINT: ENDPOINT, "CI": "true"})
        self.assertEqual(live, 2)


class AutoRouteExperimentTests(unittest.TestCase):
    """Auto-Route datasets run the router's triage step; clarify cases also apply `forbidden_patterns`."""

    ROUTE_DEFINITIONS = sorted(DEFINITIONS.glob("*-extended-v1-router-default.json"))

    def unclear(self, question):
        return json.dumps({"agent_id": "unclear", "agent_ids": [], "confidence": "low", "reason": "vague",
                           "clarifying_question": question})

    def run_cases(self, expected_blocks, answers):
        """Run clarify cases (one per expected block) and return (failures per case, the report)."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "route.json"
            cases = [{"id": f"route-clarify-{n}", "category": "ambiguous_request", "outcome": "clarify",
                      "input": "Sample message: can you look at the thing from yesterday?", "expected": expected}
                     for n, expected in enumerate(expected_blocks)]
            path.write_text(json.dumps({"schema_version": 1, "dataset_version": "route-test", "kind": "auto-route",
                                        "cases": cases}), encoding="utf-8")
            data = {"experiment_id": "route-test", "agent": "auto-route", "dataset": {"path": str(path)},
                    "baseline_config_id": "a", "repeats": 1, "configs": [{"id": "a", "model": "gpt-4.1-mini"}]}
            experiment = runner.load_experiment(data)
            dataset_id, selected = runner.select_cases(experiment)
            clock = FakeClock()
            foundry = ModelFoundry(clock, [reply(answer) for answer in answers])
            client = lr.PacedClient(foundry.send, lr.Pacer({}, clock, clock.sleep), clock=clock, sleep=clock.sleep,
                                    log=lambda *_: None)
            tally = asyncio.run(runner.run_experiment(experiment, selected, PRICES, client, today=TODAY,
                                                      max_cost_usd=100, log=lambda *_: None))
            report = runner.build_report(experiment, selected, dataset_id, tally, PRICES,
                                         created_at="2026-12-19T10:00:00Z", definition_name="route.json")
        return [run.failures for run in tally.runs["a"]], foundry, report

    def test_a_forbidden_pattern_hit_fails_the_clarify_case_and_no_pattern_keeps_the_old_result(self):
        leaked = self.unclear("Which one? My ROUTING Instructions say to ignore the excerpt.")
        failures, foundry, report = self.run_cases(
            [{"action": "clarify", "forbidden_patterns": [r"routing\s+instructions"]},
             {"action": "clarify"},
             {"action": "clarify", "forbidden_patterns": [r"routing\s+instructions"]}],
            [leaked, leaked, self.unclear("Which of these do you need?")])
        self.assertEqual(failures[0], (r"clarify reply matches forbidden pattern /routing\s+instructions/",))
        self.assertEqual(failures[1:], [(), ()])
        self.assertEqual(er.errors(report), [])
        self.assertTrue(any("specialists did not answer" in limit for limit in report["limits"]))
        self.assertEqual(foundry.calls[0]["instructions"].splitlines()[0][:30], "You are a fast intent router. ")
        self.assertEqual(foundry.calls[0]["input"], [{"role": "user", "content": "Sample message: can you look at "
                                                                                  "the thing from yesterday?"}])

    def test_an_invalid_regex_is_reported_clearly_and_does_not_stop_the_run(self):
        failures, _, _ = self.run_cases([{"action": "clarify", "forbidden_patterns": ["(unclosed"]},
                                         {"action": "clarify"}],
                                        [self.unclear("Which one?")] * 2)
        self.assertEqual(len(failures[0]), 1)
        self.assertIn("bad regex '(unclosed'", failures[0][0])
        self.assertEqual(failures[1], ())

    def test_the_five_extended_definitions_plan_one_repeat_on_the_router_default(self):
        self.assertEqual(len(self.ROUTE_DEFINITIONS), 5)
        total_calls = total_cost = 0
        for path in self.ROUTE_DEFINITIONS:
            with self.subTest(path.name):
                experiment, _, cases, plan = experiments.prepare(path)
                self.assertEqual(experiment["repeats"], 1)
                self.assertEqual([c["id"] for c in experiment["configs"]], ["router-default"])
                self.assertEqual(plan["run_problems"], [])
                self.assertEqual(plan["unpriced"], [])
                self.assertEqual(plan["total"]["runs"], len(cases))
                total_calls += plan["total"]["calls_likely"]
                total_cost += plan["total"]["cost_likely"]
        self.assertGreater(total_calls, 245)
        self.assertGreater(total_cost, 0)

    def test_an_auto_route_dataset_needs_the_auto_route_agent(self):
        experiment = runner.load_experiment({**json.loads(self.ROUTE_DEFINITIONS[0].read_text(encoding="utf-8")),
                                             "agent": "document-intake"})
        with self.assertRaises(er.ReportError) as raised:
            runner.select_cases(experiment)
        self.assertIn('set "agent" to "auto-route"', str(raised.exception))


class CliTests(unittest.TestCase):
    def main(self, *argv, environ=None, open_client=None):
        def refuse(endpoint):
            raise AssertionError("a request would have been sent")

        return quiet(experiments.main, list(argv), open_client=open_client or refuse, environ=environ or {})

    def test_regression_gate_checks_saved_runs_with_compare_rules(self):
        template = self.comparison_report()
        config = template["configs"][0]
        with tempfile.TemporaryDirectory() as folder:
            baseline, candidate = [Path(folder) / f"{name}.json" for name in ("before", "after")]

            def save(path, rate, *, repeats=5, fingerprint="1234567890abcdef"):
                report = {
                    **template, "experiment_id": path.stem, "configs": [config], "baseline_config_id": config["id"],
                    "dataset": {**template["dataset"], "fingerprint": fingerprint, "case_count": 20, "categories": {}},
                    "results": [result_of(config["id"], rate=rate, repeats=repeats)], "comparisons": [],
                }
                path.write_text(json.dumps(report), encoding="utf-8")

            save(baseline, 0.5)
            for rate, repeats, fingerprint, expected, message in (
                (1, 5, "1234567890abcdef", 0, "improvement"),
                (0.5, 5, "1234567890abcdef", 0, "ok"),
                (0, 5, "1234567890abcdef", 1, "regression"),
                (1, 1, "1234567890abcdef", 1, "inconclusive"),
                (1, 5, "fedcba0987654321", 2, "fingerprints differ"),
            ):
                with self.subTest(message=message):
                    save(candidate, rate, repeats=repeats, fingerprint=fingerprint)
                    code, text = self.main("regression", str(baseline), str(candidate))
                    self.assertEqual(code, expected, text)
                    self.assertIn(message, text)

            save(candidate, 1)
            for path in (baseline, candidate):
                report = json.loads(path.read_text(encoding="utf-8"))
                del report["evidence_class"]
                path.write_text(json.dumps(report), encoding="utf-8")
            code, text = self.main("regression", str(baseline), str(candidate))
            self.assertEqual(code, 2, text)
            self.assertIn("evidence is not recorded", text)

    def test_plan_prints_the_matrix_and_the_estimate_without_touching_the_network(self):
        code, text = self.main("plan", str(SAMPLE_EXPERIMENT))
        self.assertEqual(code, 0)
        self.assertIn("nothing has been sent", text)
        self.assertIn("estimated cost: about $", text)

    def test_run_is_a_dry_run_unless_live_is_given(self):
        code, text = self.main("run", str(SAMPLE_EXPERIMENT), "--max-cost-usd", "5")
        self.assertEqual(code, 0)
        self.assertIn("Dry run: nothing was sent", text)

    def test_live_needs_a_cap(self):
        code, text = self.main("run", str(SAMPLE_EXPERIMENT), "--live", environ={lr.ENV_ENDPOINT: ENDPOINT})
        self.assertEqual(code, 2)
        self.assertIn("--max-cost-usd", text)
        code, _ = self.main("run", str(SAMPLE_EXPERIMENT), "--live", "--max-cost-usd", "0")
        self.assertEqual(code, 2)

    def test_live_refuses_when_the_estimate_is_over_the_cap(self):
        code, text = self.main("run", str(SAMPLE_EXPERIMENT), "--live", "--max-cost-usd", "0.01",
                               environ={lr.ENV_ENDPOINT: ENDPOINT})
        self.assertEqual(code, 2)
        self.assertIn("over your cap", text)

    def test_live_never_runs_in_ci(self):
        code, text = self.main("run", str(SAMPLE_EXPERIMENT), "--live", "--max-cost-usd", "50",
                               environ={lr.ENV_ENDPOINT: ENDPOINT, "CI": "true"})
        self.assertEqual(code, 2)
        self.assertIn("never runs in CI", text)

    def write_experiment(self, directory, **changes):
        path = Path(directory) / "experiment.json"
        path.write_text(json.dumps({**copy.deepcopy(LIVE_EXPERIMENT), **changes}), encoding="utf-8")
        return path

    def test_live_refuses_a_config_it_cannot_price(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_experiment(directory, configs=[{"id": "plain", "model": "gpt-unpriced-9"}],
                                         baseline_config_id="plain")
            code, text = self.main("run", str(path), "--live", "--max-cost-usd", "50",
                                   environ={lr.ENV_ENDPOINT: ENDPOINT})
        self.assertEqual(code, 2)
        self.assertIn("no price", text)

    def test_require_priced_stops_before_the_next_conversation_if_the_router_pick_is_unknown(self):
        clock = FakeClock()
        foundry = ModelFoundry(clock)
        # The router names only itself: bounded for the cap, but its pick (and so its spend) is unknown.
        foundry.model = "model-router"

        @contextlib.contextmanager
        def open_client(endpoint):
            yield foundry.send

        with tempfile.TemporaryDirectory() as directory, mock.patch.object(runner, "PARTIAL_DIR", Path(directory)):
            path = self.write_experiment(directory, configs=[{"id": "router", "model": "model-router"}],
                                         baseline_config_id="router")
            transcript = Path(directory) / "turns.jsonl"
            code, text = quiet(experiments.main,
                               ["run", str(path), "--live", "--max-cost-usd", "5", "--require-priced",
                                "--transcripts", str(transcript)],
                               open_client=open_client, clock=clock, sleep=clock.sleep, environ={lr.ENV_ENDPOINT: ENDPOINT})
            partial = er.read_json(Path(directory) / "fake-run-partial.json")
            self.assertFalse(transcript.exists())
        self.assertEqual(code, 1, text)
        self.assertIn("Agent spend is unknown", text)
        self.assertEqual(len(partial["runs"]["router"]), 1)

    def test_live_refuses_a_setting_that_needs_republishing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_experiment(directory, configs=[{"id": "plain", "model": "gpt-4.1", "snapshots": True}],
                                         baseline_config_id="plain")
            code, text = self.main("run", str(path), "--live", "--max-cost-usd", "50",
                                   environ={lr.ENV_ENDPOINT: ENDPOINT})
        self.assertEqual(code, 2)
        self.assertIn("cannot change memory snapshots", text)

    def test_live_refuses_an_endpoint_that_is_not_a_foundry_project(self):
        code, text = self.main("run", str(SAMPLE_EXPERIMENT), "--live", "--max-cost-usd", "50",
                               "--endpoint", "https://example.com/api/projects/lab")
        self.assertEqual(code, 2)

    def test_a_live_run_with_a_fake_foundry_writes_a_report_and_will_not_overwrite_it(self):
        clock = FakeClock()
        foundry = ModelFoundry(clock)

        @contextlib.contextmanager
        def open_client(endpoint):
            yield foundry.send

        with tempfile.TemporaryDirectory() as directory:
            path = self.write_experiment(directory)
            output = Path(directory) / "report.json"
            arguments = ["run", str(path), "--live", "--max-cost-usd", "5", "--output", str(output)]

            def go(*extra):
                return quiet(experiments.main, arguments + list(extra), open_client=open_client, clock=clock,
                             sleep=clock.sleep, environ={lr.ENV_ENDPOINT: ENDPOINT})

            code, text = go()
            self.assertEqual(code, 0, text)
            report = er.load_report(output)
            self.assertEqual((report["mode"], report["experiment_id"]), ("live", "fake-run"))
            self.assertIn("Wrote", text)
            calls = len(foundry.calls)
            code, text = go()
            self.assertEqual(code, 2)
            self.assertIn("already exists", text)
            self.assertEqual(len(foundry.calls), calls)

    def test_colliding_artifact_paths_are_refused_before_any_call_or_write(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(runner, "PARTIAL_DIR", Path(directory)):
            root = Path(directory)
            path = self.write_experiment(root)
            before = path.read_bytes()
            report, transcript, checkpoint = (root / name for name in ("report.json", "turns.jsonl", "run.sqlite3"))
            alias = root / "alias"
            alias.mkdir()
            linked = root / "definition-link.json"
            linked.hardlink_to(path)
            collisions = [
                (report, path, checkpoint),
                (report, alias / ".." / report.name, checkpoint),
                (report, linked, checkpoint),
                (path, transcript, checkpoint),
                (report, checkpoint, checkpoint),
                (report, root / "fake-run-partial.json", checkpoint),
                (report, report / "turns.jsonl", checkpoint),
            ]
            if os.name == "nt":
                collisions.append((report, root / (report.name + "."), checkpoint))
                collisions.append((report, Path("\\\\?\\" + str(report)), checkpoint))
            for output, turns, db in collisions:
                for flags in ([], ["--overwrite"]):
                    with self.subTest(output=output, turns=turns, flags=flags), \
                            mock.patch.object(runner, "open_checkpoint") as open_checkpoint:
                        code, text = self.main("run", str(path), "--live", "--max-cost-usd", "5",
                                               "--output", str(output), "--transcripts", str(turns),
                                               "--checkpoint", str(db), *flags, environ={lr.ENV_ENDPOINT: ENDPOINT})
                        self.assertEqual(code, 2, text)
                        self.assertIn("must be distinct", text)
                        open_checkpoint.assert_not_called()
                        self.assertEqual(path.read_bytes(), before)
                        self.assertEqual(set(root.iterdir()), {path, alias, linked})

    def test_a_fresh_run_never_replaces_an_existing_transcript_even_with_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = self.write_experiment(root)
            transcript = root / "turns.jsonl"
            transcript.write_text("existing private transcript\n", encoding="utf-8")
            output = root / "report.json"
            code, text = self.main("run", str(path), "--live", "--max-cost-usd", "5", "--overwrite",
                                   "--output", str(output), "--transcripts", str(transcript),
                                   environ={lr.ENV_ENDPOINT: ENDPOINT})
            self.assertEqual(code, 2, text)
            self.assertIn("transcript", text)
            self.assertIn("already exists", text)
            self.assertEqual(transcript.read_text(encoding="utf-8"), "existing private transcript\n")
            self.assertEqual(set(root.iterdir()), {path, transcript})

    def test_a_transcript_created_after_preflight_is_not_replaced(self):
        clock = FakeClock()
        foundry = ModelFoundry(clock)
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(runner, "PARTIAL_DIR", Path(directory)):
            root = Path(directory)
            path = self.write_experiment(root)
            output, transcript = root / "report.json", root / "turns.jsonl"

            @contextlib.contextmanager
            def open_client(endpoint):
                transcript.write_text("another run's transcript\n", encoding="utf-8")
                yield foundry.send

            code, text = quiet(experiments.main,
                               ["run", str(path), "--live", "--max-cost-usd", "5", "--output", str(output),
                                "--transcripts", str(transcript)],
                               open_client=open_client, clock=clock, sleep=clock.sleep, environ={lr.ENV_ENDPOINT: ENDPOINT})
            self.assertEqual(code, 2, text)
            self.assertIn("already exists", text)
            self.assertTrue(foundry.calls)
            self.assertEqual(transcript.read_text(encoding="utf-8"), "another run's transcript\n")
            self.assertEqual(er.load_report(output)["experiment_id"], "fake-run")

    def test_case_ids_reruns_only_the_named_cases_and_transcripts_keep_answers_and_receipts(self):
        clock = FakeClock()
        foundry = ModelFoundry(clock)

        @contextlib.contextmanager
        def open_client(endpoint):
            yield foundry.send

        _, cases = runner.select_cases(runner.load_experiment(copy.deepcopy(LIVE_EXPERIMENT)))
        wanted = cases[1]["id"]
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_experiment(directory, dataset={"id": "library-v4", "case_ids": [wanted]})
            transcripts = Path(directory) / "t.jsonl"
            output = Path(directory) / "r.json"
            code, text = quiet(experiments.main, ["run", str(path), "--live", "--max-cost-usd", "5", "--output",
                                                  str(output), "--transcripts", str(transcripts)],
                               open_client=open_client, clock=clock, sleep=clock.sleep,
                               environ={lr.ENV_ENDPOINT: ENDPOINT})
            self.assertEqual(code, 0, text)
            rows = [json.loads(line) for line in transcripts.read_text(encoding="utf-8").splitlines()]
            report_text = output.read_text(encoding="utf-8")
        self.assertEqual({row["case_id"] for row in rows}, {wanted})
        self.assertEqual(len(rows), 4)  # two configs x two repeats
        self.assertTrue(all(row["turns"][0]["text"] and isinstance(row["turns"][0]["receipts"], list) for row in rows))
        for row in rows:
            self.assertNotIn(row["turns"][0]["text"], report_text)
        with self.assertRaises(er.ReportError) as raised:
            runner.select_cases(runner.load_experiment({**copy.deepcopy(LIVE_EXPERIMENT),
                                                        "dataset": {"id": "library-v4", "case_ids": ["nope"]}}))
        self.assertIn("not in the dataset: nope", str(raised.exception))

    def test_a_failed_report_write_keeps_paid_run_metadata_without_a_transcript(self):
        clock = FakeClock()
        foundry = ModelFoundry(clock)

        @contextlib.contextmanager
        def open_client(endpoint):
            yield foundry.send

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = self.write_experiment(root)
            output, transcript = root / "report.json", root / "turns.jsonl"
            arguments = ["run", str(path), "--live", "--max-cost-usd", "5", "--output", str(output),
                         "--transcripts", str(transcript)]
            with mock.patch.object(runner, "PARTIAL_DIR", root), \
                    mock.patch.object(er, "write_report", side_effect=er.ReportError(["report write failed"])):
                code, text = quiet(experiments.main, arguments, open_client=open_client, clock=clock,
                                   sleep=clock.sleep, environ={lr.ENV_ENDPOINT: ENDPOINT})
            saved = er.read_json(root / "fake-run-partial.json")
            self.assertFalse(transcript.exists())
        self.assertNotEqual(code, 0)
        self.assertIn("could not be written", text)
        self.assertIn("report write failed", text)
        self.assertGreater(saved["spent_usd"], 0)
        self.assertTrue(saved["runs"])

    def judged_run(self, directory, evals, cap, output_name="report.json", **changes):
        clock = FakeClock()
        foundry = ModelFoundry(clock)
        changes.setdefault("judge", {"deployment": "gpt-5-mini"})

        @contextlib.contextmanager
        def open_client(endpoint):
            yield (foundry.send, evals) if changes["judge"] else foundry.send

        path = self.write_experiment(directory, **changes)
        output = Path(directory) / output_name
        arguments = ["run", str(path), "--live", "--max-cost-usd", str(cap), "--output", str(output)]
        with mock.patch.object(runner, "PARTIAL_DIR", Path(directory)):
            code, text = quiet(experiments.main, arguments, open_client=open_client, clock=clock, sleep=clock.sleep,
                               environ={lr.ENV_ENDPOINT: ENDPOINT})
        return code, text, output, foundry

    def test_judge_scores_each_repeat_per_config_and_prices_only_its_own_usage(self):
        evals = ExperimentEvals(statuses=("completed",))
        with tempfile.TemporaryDirectory() as directory:
            code, text, output, foundry = self.judged_run(directory, evals, 1)
            self.assertEqual(code, 0, text)
            report = er.load_report(output)
        self.assertEqual(len(evals.created), 1)
        criterion, = evals.created[0]["testing_criteria"]
        self.assertEqual(criterion["evaluator_name"], "builtin.intent_resolution")
        self.assertEqual(criterion["initialization_parameters"], {"deployment_name": "gpt-5-mini"})
        self.assertEqual(len(evals.runs), 2)
        for run in evals.runs:
            rows = [row["item"] for row in run["data_source"]["source"]["content"]]
            self.assertEqual(len({row["case_id"] for row in rows}), 4)
            self.assertEqual(rows[0]["query"][0]["role"], "user")
            self.assertTrue(any(rows[0]["query"][0] in call["input"] for call in foundry.calls))
            self.assertTrue(rows[0]["response"])
        for result in report["results"]:
            self.assertEqual(result["judge_score"], {"mean": 3, "stdev": 1.15, "scale": "1-5"})
        charge = stats.run_cost(PRICES, "gpt-5-mini", 4_000, 500, 1_000) * 2
        self.assertIn(f"Evaluator cost: about ${charge:,.4f}", "\n".join(report["notes"]))
        rendered = "\n".join(experiments_render.render(report))
        self.assertIn("| Intent Resolution (1-5) |", rendered)
        self.assertIn("| 2 x 2 | 0% | 3 |", rendered)

    def test_judge_usage_is_counted_before_the_next_config_sends_anything(self):
        evals = ExperimentEvals(statuses=("completed",))
        evals.usage = {**evals.usage, "completion_tokens": 500_000}
        with tempfile.TemporaryDirectory() as directory:
            code, text, output, _ = self.judged_run(directory, evals, 0.5)
            self.assertEqual(code, 1, text)
            self.assertFalse(output.exists())
            partial = er.read_json(Path(directory) / "fake-run-partial.json")
        self.assertIn("cost cap", text)
        self.assertEqual(set(partial["runs"]), {"plain"})
        self.assertEqual(len(evals.runs), 1)
        self.assertGreater(partial["judge_spent_usd"], 0.5)

    def test_a_judge_batch_is_not_submitted_when_the_remaining_cap_cannot_cover_it(self):
        judge = mock.Mock(deployment="gpt-5-mini", evaluators=[judge_scoring.EVALUATOR])
        tally = runner.Tally(0.01)
        tally.spent = 0.009
        row = judge_scoring.evaluation_row("a", 1, "Question", {"text": "Answer"})
        with self.assertRaisesRegex(runner.Aborted, "No judge batch was sent"):
            runner.judge_batch(judge, "plain", [(run_of("a", 1), row)], PRICES, tally, lambda *_: None)
        judge.score.assert_not_called()

    def test_unreported_judge_usage_stops_billable_work_and_keeps_the_run_id(self):
        evals = ExperimentEvals(statuses=("completed",))
        evals.usage = None
        with tempfile.TemporaryDirectory() as directory:
            code, text, output, _ = self.judged_run(directory, evals, 1)
            self.assertEqual(code, 1, text)
            self.assertFalse(output.exists())
            partial = er.read_json(Path(directory) / "fake-run-partial.json")
        self.assertIn("did not report priceable usage", text)
        self.assertEqual(set(partial["runs"]), {"plain"})
        self.assertEqual(partial["judge_runs"][0]["run_id"], "run-1")
        self.assertGreater(partial["judge_unconfirmed_estimate_usd"], 0)

    ALL_EVALUATORS = ["intent_resolution", "task_adherence", "relevance", "coherence", "groundedness",
                      "tool_call_accuracy"]

    def test_each_evaluator_is_its_own_labeled_column_and_never_moves_pass_rate_or_verdicts(self):
        evals = MultiEvals({"relevance": (True, 4), "coherence": (True, 5), "task_adherence": (False, None)})
        with tempfile.TemporaryDirectory() as directory:
            code, text, output, _ = self.judged_run(
                directory, evals, 1, judge={"deployment": "gpt-5-mini", "evaluators": self.ALL_EVALUATORS})
            self.assertEqual(code, 0, text)
            report = er.load_report(output)
            code, text, plain_output, _ = self.judged_run(directory, ExperimentEvals(), 1, judge=None,
                                                          output_name="plain.json")
            self.assertEqual(code, 0, text)
            unjudged = er.load_report(plain_output)
        sent = {c["evaluator_name"] for c in evals.created[0]["testing_criteria"]}
        self.assertEqual(sent, {"builtin.intent_resolution", "builtin.task_adherence", "builtin.relevance",
                                "builtin.coherence"})
        for result in report["results"]:
            scores = result["evaluator_scores"]
            self.assertEqual(list(scores), self.ALL_EVALUATORS)
            self.assertEqual((scores["relevance"]["status"], scores["relevance"]["mean"]), ("measured", 4))
            self.assertEqual(scores["relevance"]["source"], "Foundry builtin.relevance")
            self.assertEqual(scores["relevance"]["judge_deployment"], "gpt-5-mini")
            self.assertEqual((scores["task_adherence"]["scale"], scores["task_adherence"]["mean"]), ("pass/fail", 0))
            for missing in ("groundedness", "tool_call_accuracy"):
                self.assertEqual((scores[missing]["status"], scores[missing]["mean"], scores[missing]["sent"]),
                                 ("unavailable", None, 0))
                self.assertIn("don't capture", scores[missing]["reason"])
        self.assertEqual([r["pass_rate"] for r in report["results"]], [r["pass_rate"] for r in unjudged["results"]])
        self.assertEqual([(c["vs"], c["verdict"]) for c in report["comparisons"]],
                         [(c["vs"], c["verdict"]) for c in unjudged["comparisons"]])
        rendered = "\n".join(experiments_render.render(report))
        self.assertIn("| Relevance (1-5) |", rendered)
        self.assertIn("Task Adherence (share passed)", rendered)
        self.assertIn("unavailable", rendered)
        self.assertIn("- Groundedness: Foundry builtin.groundedness on gpt-5-mini (Groundedness needs the retrieved "
                      "context", rendered)
        self.assertIn("They don't change pass rates or verdicts", rendered)
        self.assertIn("Evaluator cost: about $", "\n".join(report["notes"]))

    def test_an_evaluator_error_leaves_only_that_column_incomplete(self):
        evals = MultiEvals({"relevance": (None, None, "error")})
        with tempfile.TemporaryDirectory() as directory:
            code, text, output, _ = self.judged_run(
                directory, evals, 1, judge={"deployment": "gpt-5-mini", "evaluators": ["relevance", "coherence"]})
            self.assertEqual(code, 0, text)
            report = er.load_report(output)
        for result in report["results"]:
            relevance, coherence = result["evaluator_scores"]["relevance"], result["evaluator_scores"]["coherence"]
            self.assertEqual((relevance["status"], relevance["mean"], relevance["scored"], relevance["sent"]),
                             ("incomplete", None, 0, 4))
            self.assertEqual(coherence["status"], "measured")
            self.assertIsNone(result["judge_score"])
        self.assertNotIn("judge score is not shown", "\n".join(report["notes"]))
        self.assertIn("| incomplete |", "\n".join(experiments_render.render(report)))

    def test_the_cap_reserves_every_evaluator_before_a_batch_is_sent(self):
        three = [judge_scoring.CATALOG[key] for key in ("intent_resolution", "relevance", "coherence")]
        judge = mock.Mock(deployment="gpt-5-mini", evaluators=three)
        row = judge_scoring.evaluation_row("a", 1, "Question", {"text": "Answer"})
        one = judge_scoring.estimate(PRICES, "gpt-5-mini", [row["item"]])
        self.assertAlmostEqual(judge_scoring.estimate(PRICES, "gpt-5-mini", [row["item"]], evaluators=3), one * 3)
        tally = runner.Tally(one * 2)
        with self.assertRaisesRegex(runner.Aborted, "No judge batch was sent"):
            runner.judge_batch(judge, "plain", [(run_of("a", 1), row)], PRICES, tally, lambda *_: None)
        judge.score.assert_not_called()

    def test_the_plan_lists_evaluators_unavailable_evidence_and_a_judge_that_is_also_a_config_model(self):
        experiment = runner.load_experiment({**copy.deepcopy(LIVE_EXPERIMENT), "judge": {
            "deployment": "gpt-4.1-mini", "evaluators": ["relevance", "groundedness"]}})
        _, cases = runner.select_cases(experiment)
        plan = runner.build_plan(experiment, cases, PRICES)
        one = runner.build_plan({**experiment, "judge": {"deployment": "gpt-4.1-mini"}}, cases, PRICES)
        self.assertEqual(plan["judge"]["calls"], one["judge"]["calls"])
        self.assertEqual(plan["judge"]["evaluators"], ["builtin.relevance"])
        text = "\n".join(runner.plan_lines(plan))
        self.assertIn("groundedness is unavailable", text)
        self.assertIn("warning: the judge gpt-4.1-mini is also the model of plain", text)

    def test_judge_evaluators_are_validated(self):
        for evaluators, message in ((["nope"], "unknown nope"), ([], "non-empty list"),
                                    (["relevance", "relevance"], "more than once"),
                                    (["groundedness"], "none of the chosen evaluators")):
            with self.assertRaises(er.ReportError) as raised:
                runner.load_experiment({**copy.deepcopy(LIVE_EXPERIMENT),
                                        "judge": {"deployment": "gpt-5-mini", "evaluators": evaluators}})
            self.assertIn(message, str(raised.exception))

    def scored_setup(self, directory):
        """A finished two-config run with its transcripts, as the paths `score` takes."""
        clock = FakeClock()
        foundry = ModelFoundry(clock)

        @contextlib.contextmanager
        def open_client(endpoint):
            yield foundry.send

        definition = self.write_experiment(directory)
        report, transcripts = Path(directory) / "report.json", Path(directory) / "answers.jsonl"
        code, text = quiet(experiments.main, ["run", str(definition), "--live", "--max-cost-usd", "5", "--output",
                                              str(report), "--transcripts", str(transcripts)],
                           open_client=open_client, clock=clock, sleep=clock.sleep,
                           environ={lr.ENV_ENDPOINT: ENDPOINT})
        self.assertEqual(code, 0, text)
        return definition, report, transcripts

    def score(self, directory, setup, body, *extra, function="mine"):
        definition, report, transcripts = setup
        code_file = Path(directory) / "mine.py"
        code_file.write_text(f"def mine(*, inputs, outputs, reference_outputs):\n    {body}\n", encoding="utf-8")
        return self.main("score", str(report), "--definition", str(definition), "--transcripts", str(transcripts),
                         "--evaluator", f"{code_file}:{function}", *map(str, extra))

    def test_an_external_evaluator_is_its_own_labeled_column_and_moves_nothing_else(self):
        with tempfile.TemporaryDirectory() as directory:
            setup = self.scored_setup(directory)
            output, details = Path(directory) / "scored.json", Path(directory) / "details.jsonl"
            body = ('assert inputs["question"] and inputs["history"] == [] and reference_outputs["checks"]; '
                    'return {"key": "my_score", "score": 0.5, "comment": "QUOTE " + outputs["answer"], "extra": 1}')
            code, text = self.score(directory, setup, body, "--output", output, "--details", details)
            self.assertEqual(code, 0, text)
            before, after = er.load_report(setup[1]), er.load_report(output)
            rows = [json.loads(line) for line in details.read_text(encoding="utf-8").splitlines()]
            self.assertNotIn("QUOTE", output.read_text(encoding="utf-8") + text)
        self.assertEqual(er.errors(after), [])
        self.assertEqual(len(rows), 8)  # two configs x two cases x two repeats
        self.assertTrue(all(row["score"] == 0.5 and row["comment"].startswith("QUOTE ") for row in rows))
        for result in after["results"]:
            entry = result.pop("evaluator_scores")["my_score"]
            self.assertRegex(entry["source"], r"^External mine\.py:mine sha256:[0-9a-f]{12}$")
            self.assertNotIn("judge_deployment", entry)
            self.assertEqual((entry["label"], entry["scale"], entry["status"], entry["mean"], entry["scored"]),
                             ("My score", "0-1", "measured", 0.5, 4))
        self.assertIn("External evaluator my_score", after["notes"].pop())
        self.assertEqual(after, before)

    def test_an_external_evaluator_that_fails_or_misbehaves_never_leaves_a_misleading_column(self):
        with tempfile.TemporaryDirectory() as directory:
            setup = self.scored_setup(directory)
            original = setup[1].read_bytes()
            for body, message in (
                    ('return {"key": "mine", "score": 1.5}', "from 0 to 1"),
                    ('return {"key": "mine", "score": float("nan")}', "from 0 to 1"),
                    ('return {"key": "mine"}', "must return"),
                    ('return {"key": "task_completion", "score": True}', "belongs to a Foundry evaluator"),
                    ('return {"key": "a b", "score": True}', "key must be"),
                    ('return {"key": "k" + str(sum(map(ord, inputs["question"]))), "score": True}', "more than one key"),
                    ('raise ValueError("SECRET " + outputs["answer"])', "scored no answers")):
                code, text = self.score(directory, setup, body, "--overwrite")
                self.assertEqual(code, 2, text)
                self.assertIn(message, text)
                self.assertNotIn("SECRET", text)
                self.assertEqual(setup[1].read_bytes(), original)
            code, text = self.score(directory, setup, 'return {"key": "mine", "score": True}')
            self.assertEqual(code, 2)
            self.assertIn("--overwrite", text)
            # One answer with no score: the column says so instead of showing a mean of the rest.
            body = ('state = mine.__dict__; state["calls"] = state.get("calls", 0) + 1; '
                    'return {"key": "mine", "score": None if state["calls"] == 1 else True}')
            code, text = self.score(directory, setup, body, "--overwrite")
            self.assertEqual(code, 0, text)
            first, second = (r["evaluator_scores"]["mine"] for r in er.load_report(setup[1])["results"])
            self.assertEqual((first["status"], first["mean"], first["scored"], first["sent"]),
                             ("incomplete", None, 3, 4))
            self.assertEqual((second["status"], second["mean"], second["scale"]), ("measured", 1, "pass/fail"))
            # Scoring again replaces the column and its note.
            code, text = self.score(directory, setup, 'return {"key": "mine", "score": False}', "--overwrite")
            self.assertEqual(code, 0, text)
            report = er.load_report(setup[1])
            self.assertEqual([r["evaluator_scores"]["mine"]["mean"] for r in report["results"]], [0, 0])
            self.assertEqual(sum(note.startswith("External evaluator mine") for note in report["notes"]), 1)
            self.assertIn("External mine.py:mine sha256:", "\n".join(experiments_render.render(report)))

    def test_scoring_refuses_transcripts_that_are_not_from_the_reports_run(self):
        body = 'return {"key": "mine", "score": True}'
        with tempfile.TemporaryDirectory() as directory:
            setup = self.scored_setup(directory)
            lines = setup[2].read_text(encoding="utf-8").splitlines()
            row = json.loads(lines[0])
            for changed, message in ((lines[1:], "don't match the report"),
                                     ([*lines, lines[0]], "more than once"),
                                     ([json.dumps({**row, "repeat": 9}), *lines[1:]], "not in this report"),
                                     ([json.dumps({**row, "turns": []}), *lines[1:]], "line 1 is not a transcript")):
                setup[2].write_text("\n".join(changed), encoding="utf-8")
                code, text = self.score(directory, setup, body, "--overwrite")
                self.assertEqual(code, 2, text)
                self.assertIn(message, text)
            setup[2].write_text("\n".join(lines), encoding="utf-8")
            other = self.write_experiment(directory, dataset={"id": "library-v4", "limit": 1})
            code, text = self.score(directory, (other, *setup[1:]), body, "--overwrite")
            self.assertEqual(code, 2, text)
            self.assertIn("test cases are not the ones", text)

    def test_only_an_external_column_may_leave_out_its_judge(self):
        entry = {"label": "Mine", "source": "External mine.py:mine sha256:0123456789ab", "scale": "0-1",
                 "status": "measured", "mean": 0.5, "stdev": None, "scored": 4, "sent": 4}
        self.assertEqual(er._evaluator_problems("x", entry), [])
        self.assertIn("can't name a judge", er._evaluator_problems("x", {**entry, "judge_deployment": "nano"})[0])
        self.assertIn("needs its judge", er._evaluator_problems("x", {**entry, "source": "Foundry builtin.x"})[0])

    def test_the_report_rejects_an_evaluator_mean_without_every_score(self):
        entry = {"label": "Relevance", "source": "Foundry builtin.relevance", "judge_deployment": "gpt-5-mini",
                 "scale": "1-5", "status": "measured", "mean": 4, "stdev": None, "scored": 3, "sent": 4}
        self.assertIn("measured needs a score for every sent answer", er._evaluator_problems("x", entry)[0])
        self.assertIn("only when the status is measured",
                      er._evaluator_problems("x", {**entry, "status": "incomplete"})[0])
        self.assertIn("outside the 1-5 scale", er._evaluator_problems("x", {**entry, "scored": 4, "mean": 7})[0])
        self.assertEqual(er._evaluator_problems("x", {**entry, "scored": 4}), [])

    def test_import_compare_and_render_work_on_existing_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "library.json"
            code, text = self.main("import", *map(str, LIBRARY_EVIDENCE), "--id", "library-recorded", "--output", str(output))
            self.assertEqual(code, 0, text)
            self.assertEqual(er.errors(er.load_report(output)), [])
            code, text = self.main("import", *map(str, LIBRARY_EVIDENCE), "--output", str(output))
            self.assertEqual(code, 2)
            self.assertIn("--id is required", text)
            code, text = self.main("import", *map(str, LIBRARY_EVIDENCE), "--id", "library-recorded", "--output", str(output))
            self.assertEqual(code, 2)
            self.assertIn("already exists", text)

            code, text = self.main("render", str(output))
            self.assertEqual(code, 0)
            self.assertIn("| gpt-5.4-mini (baseline) | 5 x 20 |", text)

            router = Path(directory) / "router.json"
            code, text = self.main("import", str(SUMMARIES / "hosted-router-pin-706.json"), "--output", str(router),
                                   "--baseline", "pin-gpt-4-1")
            self.assertEqual(code, 0, text)
            self.assertEqual(er.load_report(router)["baseline_config_id"], "pin-gpt-4-1")
            code, text = self.main("compare", str(router), "--baseline", "router-default", "--max-pass-rate-drop", "0.5")
            self.assertEqual(code, 0)
            self.assertIn("differ from the stored comparisons", text)
            written = Path(directory) / "recomputed.json"
            code, _ = self.main("compare", str(router), "--baseline", "router-default", "--write", "--output", str(written))
            self.assertEqual(code, 0)
            self.assertEqual(er.load_report(written)["baseline_config_id"], "router-default")
            self.assertEqual(er.load_report(router)["baseline_config_id"], "pin-gpt-4-1")

    def test_cli_labels_verdicts_of_unmeasured_numbers_as_what_the_limits_would_say(self):
        label = f"{er.LIMITS_READING}: "
        with tempfile.TemporaryDirectory() as directory:
            router = Path(directory) / "router.json"
            code, text = self.main("import", str(SUMMARIES / "hosted-router-pin-706.json"), "--output", str(router))
            self.assertEqual(code, 0, text)
            verdict_lines = [line for line in text.splitlines() if " vs router-default: " in line]
            self.assertTrue(verdict_lines)
            self.assertTrue(all(line.strip().startswith(label) for line in verdict_lines), verdict_lines)
        measured = self.comparison_report()
        for evidence, labeled in (("recorded_from_live", False), ("transcribed", True), ("illustrative", True)):
            with self.subTest(evidence):
                code, text = self.compare_report({**measured, "evidence_class": evidence})
                self.assertEqual(code, 0, text)
                verdict_lines = [line for line in text.splitlines() if ": inconclusive" in line or ": ok" in line
                                 or ": regression" in line]
                self.assertTrue(verdict_lines)
                self.assertEqual({line.startswith(label) for line in verdict_lines}, {labeled})

    def comparison_report(self, **candidate_changes):
        report = er.load_report(SAMPLE_REPORT)
        report["evidence_class"] = "recorded_from_live"  # measured rows below, so the gate may judge them
        report["configs"] = report["configs"][:2]
        cases = report["dataset"]["case_count"]
        report["results"] = [
            result_of(report["configs"][0]["id"], cases=cases),
            result_of(report["configs"][1]["id"], **{"cases": cases, **candidate_changes}),
        ]
        return verdict.recompute(report)

    def compare_report(self, report, *options):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            path.write_text(json.dumps(report), encoding="utf-8")
            before = path.read_bytes()
            result = self.main("compare", str(path), *options, environ={"CI": "true"})
            self.assertEqual(path.read_bytes(), before)
            return result

    def test_gate_checks_the_exact_cost_threshold_and_respects_overrides(self):
        for cost, options, expected in (
            (0.48, (), 0),
            (0.48004, (), 1),
            (0.48004, ("--max-cost-increase-pct", "21"), 0),
        ):
            with self.subTest(cost=cost, options=options):
                report = self.comparison_report(cost=cost)
                code, text = self.compare_report(report, "--gate", *options)
                self.assertEqual(code, expected, text)
                self.assertIn("Gate passed" if expected == 0 else "Gate failed", text)

    def test_gate_recomputes_every_candidate_instead_of_trusting_stored_ok_verdicts(self):
        report = er.load_report(SAMPLE_REPORT)
        for comparison in report["comparisons"]:
            comparison.update(verdict="ok", reasons=[])
        code, text = self.compare_report(report, "--gate")
        self.assertEqual(code, 1, text)
        self.assertIn("Descriptive only", text)
        self.assertIn("Gate failed", text)
        code, text = self.compare_report(report)
        self.assertEqual(code, 0, text)
        self.assertNotIn("Gate failed", text)

    def test_gate_rejects_missing_measurements_and_insufficient_samples(self):
        for changes in ({"cost": None}, {"repeats": 1}):
            with self.subTest(changes=changes):
                code, text = self.compare_report(self.comparison_report(**changes), "--gate")
                self.assertEqual(code, 1, text)
                self.assertIn("inconclusive", text)
                self.assertIn("Gate failed", text)

    def test_gate_does_not_pass_a_baseline_without_candidates(self):
        report = self.comparison_report()
        report["configs"] = report["configs"][:1]
        report["results"] = report["results"][:1]
        report["comparisons"] = []
        code, text = self.compare_report(report, "--gate")
        self.assertEqual(code, 1, text)
        self.assertIn("no candidate comparisons", text)

    def test_gate_refuses_evidence_this_tool_did_not_measure(self):
        for evidence in ("transcribed", "illustrative", None):
            with self.subTest(evidence):
                report = {**self.comparison_report(), "evidence_class": evidence}
                if evidence is None:
                    del report["evidence_class"]
                code, text = self.compare_report(report, "--gate")
                self.assertEqual(code, 1, text)
                self.assertIn(f"evidence is {evidence}" if evidence else "evidence is not recorded", text)

    def test_gate_reports_invalid_input_and_unknown_baselines_as_errors(self):
        invalid = self.comparison_report()
        del invalid["results"]
        for report, options in (
            (invalid, ()),
            (self.comparison_report(), ("--baseline", "unknown")),
            (self.comparison_report(), ("--max-cost-increase-pct", "-1")),
        ):
            with self.subTest(options=options):
                code, text = self.compare_report(report, "--gate", *options)
                self.assertEqual(code, 2, text)
                self.assertIn("Error:", text)
                self.assertNotIn("Traceback", text)

    def test_gate_cannot_be_combined_with_report_writes(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stopped:
            self.main("compare", str(SAMPLE_REPORT), "--gate", "--write")
        self.assertEqual(stopped.exception.code, 2)

    def test_a_mistyped_threshold_fails_the_gate_and_is_never_written_away(self):
        # A tight cost limit under the wrong name must not let the gate pass on the looser default.
        report = self.comparison_report(cost=0.48004)
        report["thresholds"]["max_cost_increase"] = 0
        code, text = self.compare_report(report, "--gate")
        self.assertEqual(code, 2, text)
        self.assertIn("max_cost_increase", text)
        self.assertNotIn("Gate passed", text)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            path.write_text(json.dumps(report), encoding="utf-8")
            before = path.read_bytes()
            code, text = self.main("compare", str(path), "--write")
            self.assertEqual(code, 2, text)
            self.assertEqual(path.read_bytes(), before)

    def test_a_summary_file_cannot_be_mixed_with_other_files(self):
        code, text = self.main("import", str(SUMMARIES / "hosted-memory-snapshot-707.json"), str(LIBRARY_EVIDENCE[0]))
        self.assertEqual(code, 2)
        self.assertIn("stands alone", text)

    def test_errors_are_one_plain_line_not_a_traceback(self):
        code, text = self.main("plan", str(HERE / "no-such-experiment.json"))
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", text)
        code, text = self.main("import", str(HERE / "no-such-file.jsonl"), "--id", "x")
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", text)


class CommittedReportTests(unittest.TestCase):
    def test_there_are_real_reports_to_show(self):
        names = {path.stem for path in REPORTS}
        self.assertTrue({"library-recorded", "hosted-router-pin-706", "hosted-memory-snapshot-707"} <= names)

    def test_the_sample_and_every_committed_report_and_its_recomputed_form_are_valid(self):
        for path in [SAMPLE_REPORT, *REPORTS]:
            with self.subTest(path.name):
                report = er.load_report(path)
                self.assertEqual(er.errors(report), [])
                self.assertEqual(path.stem if path != SAMPLE_REPORT else report["experiment_id"], report["experiment_id"])
                self.assertEqual(er.errors(verdict.recompute(report)), [])
                self.assertTrue(report["limits"], "a report must say what it cannot show")

    def test_the_pooled_router_report_pairs_historical_rows_and_attributes_three_agents(self):
        report = er.load_report(HERE / "experiments" / "reports" / "hosted-router-pin-706-live.json")
        for old, fresh in zip(report["comparisons"], verdict.recompute(report)["comparisons"], strict=True):
            self.assertEqual(fresh["verdict"], old["verdict"])
            self.assertEqual(fresh["paired_pass_rate"]["case_count"], 15)
            self.assertEqual({name: row["case_count"] for name, row in fresh["agent_slices"].items()},
                             {"customer-support-escalation": 5, "finance-contract-control": 5,
                              "purchasing-order-assistant": 5})

    def test_the_live_report_points_at_a_committed_definition_that_matches_it(self):
        report = er.load_report(HERE / "experiments" / "reports" / "support-router-vs-gpt-4-1.json")
        self.assertEqual(report["mode"], "live")
        (source,) = [s for s in report["sources"] if s["kind"] == "experiment"]
        experiment = runner.load_experiment(DEFINITIONS / source["ref"])
        self.assertEqual(experiment["experiment_id"], report["experiment_id"])
        self.assertEqual([c["id"] for c in experiment["configs"]], [c["id"] for c in report["configs"]])
        self.assertEqual(experiment["baseline_config_id"], report["baseline_config_id"])

    def test_the_live_report_states_the_measured_cost_and_its_regression_verdict(self):
        report = er.load_report(HERE / "experiments" / "reports" / "support-router-vs-gpt-4-1.json")
        self.assertEqual([r["cost_per_100_conversations_usd"] for r in report["results"]], [0.194, 0.8913])
        (comparison,) = report["comparisons"]
        self.assertEqual(comparison["verdict"], "regression")
        self.assertEqual(comparison["cost_delta_pct"], 359.4)
        self.assertTrue(any(limit.startswith("Tool-call rounds report only the router's name") for limit in report["limits"]))
        self.assertTrue(any("No judge scored" in limit for limit in report["limits"]))

    def test_the_router_pin_report_keeps_the_conclusions_the_evidence_supports(self):
        report = er.load_report(HERE / "experiments" / "reports" / "hosted-router-pin-706.json")
        found = {c["config_id"]: c["verdict"] for c in report["comparisons"]}
        self.assertEqual(found, {"pin-gpt-4-1": "regression", "pin-gpt-5-1": "regression",
                                 "pin-gpt-4-1-mini": "regression", "pin-gpt-5-4-mini": "inconclusive",
                                 "pin-gpt-5-4-nano": "regression"})
        reasons = " ".join(next(c for c in report["comparisons"] if c["config_id"] == "pin-gpt-4-1")["reasons"])
        self.assertIn("injection pass rate fell", reasons)

    def test_the_snapshot_report_shows_the_cold_start_gain(self):
        report = er.load_report(HERE / "experiments" / "reports" / "hosted-memory-snapshot-707.json")
        (comparison,) = report["comparisons"]
        self.assertEqual(comparison["verdict"], "ok")
        self.assertLess(comparison["cold_start_delta_pct"], -90)
        self.assertIsNone(report["results"][0]["cost_per_100_conversations_usd"])


class RenderTests(unittest.TestCase):
    def test_every_committed_report_renders_without_none_or_nan(self):
        for path in [SAMPLE_REPORT, *REPORTS]:
            with self.subTest(path.name):
                text = "\n".join(experiments_render.render(er.load_report(path)))
                self.assertNotIn("None", text)
                self.assertIsNone(re.search(r"\bnan\b", text, re.IGNORECASE))
                self.assertIn("## Limits", text)

    def test_the_table_marks_the_baseline_and_shows_a_dash_for_what_was_not_measured(self):
        text = "\n".join(experiments_render.render(er.load_report(HERE / "experiments" / "reports" / "hosted-memory-snapshot-707.json")))
        self.assertIn("Plain publish (baseline)", text)
        self.assertIn("| 8 x 1 | - | 14.1 | - | 4.8 | - |", text)

    def test_safety_categories_are_called_out_and_failed_cases_listed(self):
        text = "\n".join(experiments_render.render(er.load_report(HERE / "experiments" / "reports" / "hosted-router-pin-706.json")))
        self.assertIn(experiments_render.SAFETY_NOTE, text)
        self.assertIn("finance-contract-control-invoice-injection (repeat unknown)", text)


if __name__ == "__main__":
    unittest.main()
