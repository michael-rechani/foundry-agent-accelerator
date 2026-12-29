"""The shared benchmark engine core (#899): failure taxonomy, pricing and the single data files."""

import asyncio
import types
import unittest

import scoring_contract
from benchmark_core import datasets, pricing
from benchmark_core.targets import TurnFailed, classify_failure


class ClassifyFailureTests(unittest.TestCase):
    def outcome(self, problem, **kwargs):
        found = classify_failure(problem, is_blocked=lambda error: getattr(error, "blocked", False), **kwargs)
        return found and found.outcome

    def test_each_failure_kind_has_its_own_outcome(self):
        blocked = Exception("filtered")
        blocked.blocked = True
        self.assertEqual(self.outcome(blocked), scoring_contract.BLOCKED)
        self.assertEqual(self.outcome(asyncio.TimeoutError()), scoring_contract.ERROR_TIMEOUT)
        self.assertEqual(self.outcome(TurnFailed("empty_response")), scoring_contract.UNANSWERED)
        self.assertEqual(self.outcome(TurnFailed("response_too_large")), scoring_contract.UNANSWERED)
        self.assertEqual(self.outcome(TurnFailed("incomplete_response")), scoring_contract.ERROR_INCOMPLETE)
        self.assertEqual(self.outcome(ConnectionError("reset")), scoring_contract.ERROR_UNREACHABLE)

    def test_a_busy_model_is_not_an_outcome_so_the_caller_can_retry(self):
        self.assertIsNone(self.outcome(types.SimpleNamespace(status_code=429, args=())))

    def test_a_problem_that_names_its_outcome_and_reason_keeps_them(self):
        problem = Exception("stopped")
        problem.outcome, problem.plain_reason = scoring_contract.UNANSWERED, "the reply was empty"
        found = classify_failure(problem, is_blocked=lambda error: False)
        self.assertEqual((found.outcome, found.reason), (scoring_contract.UNANSWERED, "the reply was empty"))


class PricingTests(unittest.TestCase):
    PRICES = {"models": {"gpt-5.4": {"input": 2.0, "cached_input": 0.5, "output": 8.0}}}

    def test_dated_and_four_digit_version_suffixes_find_the_base_price(self):
        for name in ("gpt-5.4", "gpt-5.4-2026-03-05", "gpt-5.4-0305"):
            self.assertIsNotNone(pricing.find_rate(self.PRICES["models"], name), name)

    def test_a_missing_cached_count_makes_the_cost_unknown_not_zero(self):
        self.assertIsNone(pricing.call_cost(self.PRICES, "gpt-5.4", 1000, None, 10))
        record = {"input_tokens": 1000, "output_tokens": 10, "reported_model": "gpt-5.4"}
        self.assertIsNone(pricing.conversation_cost(self.PRICES, "gpt-5.4", [record]))
        self.assertIsNone(pricing.conversation_cost(self.PRICES, "gpt-5.4", [{**record, "cached_tokens": None}]))
        self.assertIsNotNone(pricing.conversation_cost(self.PRICES, "gpt-5.4", [{**record, "cached_tokens": 0}]))

    def test_cost_is_unknown_rather_than_clamped_when_cached_exceeds_input(self):
        self.assertIsNone(pricing.call_cost(self.PRICES, "gpt-5.4", 100, 200, 10))
        self.assertAlmostEqual(pricing.call_cost(self.PRICES, "gpt-5.4", 1_000_000, 0, 0), 2.0)


class DataFileTests(unittest.TestCase):
    def test_the_lab_and_the_cli_read_the_one_copy_of_each_data_file(self):
        self.assertTrue(datasets.CASES_PATH.is_file())
        self.assertTrue(datasets.PRICES_PATH.is_file())
        self.assertEqual(datasets.CASES_PATH.parent.name, "data")


if __name__ == "__main__":
    unittest.main()
