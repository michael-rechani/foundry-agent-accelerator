"""The shared benchmark engine core (#899): failure taxonomy, pricing, the run loop and the single data files."""

import asyncio
import types
import unittest

import scoring_contract
from benchmark_core import datasets, pricing, runner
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



class Busy(Exception):
    def __init__(self, retry_after=1):
        super().__init__("busy")
        self.retry_after = retry_after


class Halt(Exception):
    """Stands in for a caller's exception that must end the whole run (the CLI's Aborted)."""


class RecordingPolicy(runner.Policy):
    busy_retries = 2
    passes = (Halt,)

    def __init__(self, stop_before=None, stop_after=None):
        self.slept, self.stop_before, self.stop_after, self.busy_seen = [], stop_before, stop_after, []

    def before(self, case, repeat):
        return "cap" if (case["id"], repeat) == self.stop_before else None

    def after(self, attempt):
        return "unavailable" if (attempt.case["id"], attempt.repeat) == self.stop_after else None

    def retry_after(self, problem):
        return problem.retry_after if isinstance(problem, Busy) else None

    def busy(self, problem):
        self.busy_seen.append(type(problem).__name__)
        return "busy"

    async def sleep(self, seconds):
        self.slept.append(seconds)


CASES = [{"id": "a"}, {"id": "b"}]


def loop(answers, policy=None, **options):
    """Run CASES with `answers`: a list of replies or exceptions handed out in order, one per call."""
    asked, answers = [], list(answers)

    async def ask(case, repeat):
        asked.append((case["id"], repeat))
        answer = answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def score(attempt):
        return attempt.failure.outcome if attempt.failure else f"scored {attempt.reply}"

    result = asyncio.run(runner.run_cases(CASES, ask, score, policy=policy, **options))
    return result, asked


class RunLoopTests(unittest.TestCase):
    def test_every_case_is_asked_once_per_repeat_in_order_and_finished_attempts_are_skipped(self):
        result, asked = loop(["1", "2", "3"], repeats=2, finished={("a", 1)})
        self.assertEqual(asked, [("b", 1), ("a", 2), ("b", 2)])
        self.assertEqual([attempt.scored for attempt in result.attempts], ["scored 1", "scored 2", "scored 3"])
        self.assertIsNone(result.stop_reason)

    def test_a_failure_is_scored_as_its_classified_outcome(self):
        result, _ = loop([asyncio.TimeoutError(), TurnFailed("empty_response")])
        self.assertEqual([a.scored for a in result.attempts], [scoring_contract.ERROR_TIMEOUT, scoring_contract.UNANSWERED])
        self.assertFalse(result.attempts[0].answered)
        self.assertIsInstance(result.attempts[0].error, asyncio.TimeoutError)

    def test_the_callers_blocked_test_is_used(self):
        policy = runner.Policy()
        policy.blocked = lambda problem: str(problem) == "filtered"
        result, _ = loop([ValueError("filtered"), "ok"], policy=policy)
        self.assertEqual(result.attempts[0].scored, scoring_contract.BLOCKED)

    def test_a_busy_model_is_retried_then_stops_the_run(self):
        policy = RecordingPolicy()
        result, asked = loop([Busy(3), "ok", Busy(), Busy(), Busy()], policy=policy)
        self.assertEqual(asked, [("a", 1), ("a", 1), ("b", 1), ("b", 1), ("b", 1)])
        self.assertEqual(policy.slept, [3, 1, 1])
        self.assertEqual(([a.scored for a in result.attempts], result.stop_reason), (["scored ok"], "busy"))

    def test_an_http_429_stops_the_run_as_busy_without_scoring(self):
        throttled = Exception("throttled")
        throttled.status_code = 429
        policy = RecordingPolicy()
        result, _ = loop([throttled], policy=policy)
        self.assertEqual((result.attempts, result.stop_reason, policy.busy_seen), ([], "busy", ["Exception"]))

    def test_the_policy_can_stop_before_or_after_a_question(self):
        result, asked = loop(["1"], policy=RecordingPolicy(stop_before=("b", 1)))
        self.assertEqual((asked, result.stop_reason), ([("a", 1)], "cap"))
        result, asked = loop(["1", "2"], policy=RecordingPolicy(stop_after=("a", 1)))
        self.assertEqual((asked, len(result.attempts), result.stop_reason), ([("a", 1)], 1, "unavailable"))

    def test_an_exception_the_caller_passes_or_does_not_classify_ends_the_run(self):
        with self.assertRaises(Halt):
            loop([Halt()], policy=RecordingPolicy())
        policy = runner.Policy()
        policy.classifies = (TurnFailed,)
        with self.assertRaises(KeyError):
            loop([KeyError("bug")], policy=policy)

    def test_the_policy_can_end_the_run_on_an_exception_without_scoring_it(self):
        policy = runner.Policy()
        policy.stop_for = lambda problem: "version_unverified" if isinstance(problem, LookupError) else None
        result, _ = loop([LookupError("other version")], policy=policy)
        self.assertEqual((result.attempts, result.stop_reason), ([], "version_unverified"))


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
