"""The shared benchmark engine core (#899): failure taxonomy, pricing, the run loop and the single data files."""

import asyncio
import datetime
import time
import types
import unittest
from unittest.mock import patch

import httpx
import openai

import scoring_contract
from benchmark_core import datasets, evaluators, pricing, quick_check, results, runner, streaming
from benchmark_core.targets import TurnFailed, classify_failure
from safety_errors import ContentFilterBlocked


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

    def test_retries_are_recorded_on_the_attempt_and_a_timeout_after_them_is_classified(self):
        policy = RecordingPolicy()
        result, asked = loop([Busy(), Busy(), "ok", Busy(), asyncio.TimeoutError()], policy=policy)
        self.assertEqual(asked, [("a", 1)] * 3 + [("b", 1)] * 2)
        self.assertEqual([(a.retries, a.scored) for a in result.attempts],
                         [(2, "scored ok"), (1, scoring_contract.ERROR_TIMEOUT)])
        rollup, _ = results.build_result("cfg", [
            results.Attempt(case_id=a.case["id"], category=None, repeat=1, passed=a.answered, retries=a.retries,
                            outcome=None if a.answered else a.failure.outcome, seconds=1.0 if a.answered else None)
            for a in result.attempts])
        self.assertEqual(rollup["reliability"], {"attempts": 2, "errors": 1, "error_rate": 0.5, "timeouts": 1,
                                                 "timeout_rate": 0.5, "retried": 2, "retry_rate": 1.0, "retries": 3})

    def test_a_callers_own_pacing_is_not_counted_as_a_retry(self):
        class Pacing(RecordingPolicy):
            def retried(self, problem):
                return False

        result, _ = loop([Busy(), "ok", "ok"], policy=Pacing())
        self.assertEqual([a.retries for a in result.attempts], [0, 0])


class Event(dict):
    """A streamed Responses API event, as the SDK's typed events read through attributes."""
    __getattr__ = dict.get


class StreamingTests(unittest.TestCase):
    """Time to first token comes from a streamed reply: the first text, not the first event or the whole reply."""

    FINAL = types.SimpleNamespace(status="completed", output_text="Open 9am")

    class Stream:
        """An async event stream like the SDK's; `fail` is raised after the events, as a dropped connection would."""

        def __init__(self, events, fail=None):
            self.events, self.fail, self.closed = iter(events), fail, False

        def __aiter__(self):
            return self

        async def __anext__(self):
            try:
                return next(self.events)
            except StopIteration:
                if self.fail is not None:
                    raise self.fail from None
                raise StopAsyncIteration from None

        async def close(self):
            self.closed = True

    def events(self, clock, *, text=True, final="response.completed"):
        def at(moment, event):
            clock.now = moment
            return Event(event)

        yield at(0.1, {"type": "response.created"})
        yield at(0.4, {"type": "response.output_item.added"})
        if text:
            yield at(0.7, {"type": "response.output_text.delta", "delta": ""})
            yield at(0.9, {"type": "response.output_text.delta", "delta": "Open"})
            yield at(1.5, {"type": "response.output_text.delta", "delta": " 9am"})
        if final:
            yield at(2.0, {"type": final, "response": self.FINAL})

    def clock(self):
        clock = types.SimpleNamespace(now=0.0)
        return clock, lambda: clock.now

    def read(self, events, *, fail=None, started=0.0, clock=lambda: 1.0):
        stream = self.Stream(events, fail)
        try:
            return asyncio.run(streaming.read_stream(stream, started=started, clock=clock))
        finally:
            self.assertTrue(stream.closed)

    def test_the_first_text_starts_the_clock_closes_the_stream_and_returns_the_final_reply(self):
        clock, read = self.clock()
        response, first = self.read(self.events(clock), clock=read)
        self.assertIs(response, self.FINAL)
        self.assertAlmostEqual(first, 0.9)

    def test_a_reply_with_no_text_has_no_time_to_first_token_not_zero(self):
        clock, read = self.clock()
        response, first = self.read(self.events(clock, text=False), clock=read)
        self.assertIs(response, self.FINAL)
        self.assertIsNone(first)

    def test_a_first_token_the_clock_cannot_tell_from_the_start_is_not_measured(self):
        # A coarse clock (time.monotonic ticks every ~16 ms on Windows) can read the same before and after.
        for reading in (5.0, 4.9):
            with self.subTest(reading=reading):
                _, first = self.read(self.events(types.SimpleNamespace(now=0)), started=5.0, clock=lambda reading=reading: reading)
                self.assertIsNone(first)
        self.assertIs(streaming.CLOCK, time.perf_counter)

    def test_a_stream_without_a_final_reply_is_an_incomplete_answer(self):
        for events in ([Event(type="response.created")], [Event(type="error", message="quoted question")],
                       [Event(type="error", code="server_error", message="quoted question")]):
            with self.subTest(events=events), self.assertRaises(TurnFailed) as raised:
                self.read(events)
            self.assertEqual(classify_failure(raised.exception).outcome, scoring_contract.ERROR_INCOMPLETE)
            self.assertNotIn("quoted", str(raised.exception))

    def test_a_content_filter_error_event_is_blocked_not_incomplete(self):
        for event in (Event(type="error", code="content_filter", message="quoted question"),
                      Event(type="error", code="ResponsibleAIPolicyViolation"),
                      Event(type="error", error={"code": "content_filter"})):
            with self.subTest(event=event), self.assertRaises(ContentFilterBlocked) as raised:
                self.read([Event(type="response.created"), event])
            self.assertEqual(classify_failure(raised.exception).outcome, scoring_contract.BLOCKED)
            self.assertNotIn("quoted", str(raised.exception))

    def test_a_connection_dropped_mid_stream_is_incomplete_and_a_timeout_is_a_timeout_never_sent_again(self):
        request = httpx.Request("POST", "https://example.invalid/openai/v1/responses")
        started = [Event(type="response.created"), Event(type="response.output_text.delta", delta="Open")]
        for dropped in (httpx.RemoteProtocolError("peer closed connection"), httpx.ReadError("reset"),
                        openai.APIConnectionError(request=request), ConnectionResetError()):
            with self.subTest(dropped=type(dropped).__name__), self.assertRaises(TurnFailed) as raised:
                self.read(started, fail=dropped)
            self.assertEqual(classify_failure(raised.exception).outcome, scoring_contract.ERROR_INCOMPLETE)
        for slow in (httpx.ReadTimeout("slow"), openai.APITimeoutError(request=request), TimeoutError()):
            # #980 review: a TurnFailed, so no caller retries a reply that may be billed, but still a timeout.
            with self.subTest(slow=type(slow).__name__), self.assertRaises(streaming.StreamTimedOut) as raised:
                self.read(started, fail=slow)
            self.assertIsInstance(raised.exception, (TurnFailed, TimeoutError))
            self.assertEqual(classify_failure(raised.exception).outcome, scoring_contract.ERROR_TIMEOUT)

    def test_reading_stops_at_the_final_event_so_a_later_break_keeps_the_finished_reply(self):
        # #980 review: a transport error after response.completed must not discard the Response and its usage.
        request = httpx.Request("POST", "https://example.invalid/openai/v1/responses")
        clock, read = self.clock()
        for late in (httpx.RemoteProtocolError("peer closed connection"), openai.APITimeoutError(request=request)):
            with self.subTest(late=type(late).__name__):
                response, first = self.read(self.events(clock), fail=late, clock=read)
                self.assertIs(response, self.FINAL)
                self.assertAlmostEqual(first, 0.9)

    def test_an_incomplete_final_reply_is_returned_for_the_usual_reading(self):
        clock, read = self.clock()
        response, _ = self.read(self.events(clock, final="response.incomplete"), clock=read)
        self.assertIs(response, self.FINAL)

    def test_the_blocking_reader_times_and_classifies_like_the_async_one(self):
        # experiments.py run reads its streamed replies in a worker thread (#949).
        class Blocking:
            def __init__(self, events, fail=None):
                self.events, self.fail, self.closed = events, fail, False

            def __iter__(self):
                yield from self.events
                if self.fail is not None:
                    raise self.fail

            def close(self):
                self.closed = True

        def read(events, fail=None, clock=lambda: 1.0):
            stream = Blocking(events, fail)
            try:
                return streaming.read_stream_sync(stream, started=0.0, clock=clock)
            finally:
                self.assertTrue(stream.closed)

        clock, reading = self.clock()
        self.assertEqual(read(self.events(clock), clock=reading)[1], 0.9)
        self.assertIsNone(read(self.events(clock, text=False), clock=reading)[1])
        started = [Event(type="response.created"), Event(type="response.output_text.delta", delta="Open")]
        with self.assertRaises(TurnFailed):
            read(started, fail=httpx.RemoteProtocolError("peer closed connection"))
        with self.assertRaises(streaming.StreamTimedOut):
            read(started, fail=httpx.ReadTimeout("slow"))
        clock.now = 0.0
        self.assertIs(read(self.events(clock), fail=httpx.ReadError("late"), clock=reading)[0], self.FINAL)
        with self.assertRaises(ContentFilterBlocked):
            read([*started, Event(type="error", code="content_filter")])

class PricingTests(unittest.TestCase):
    PRICES = {"models": {"gpt-5.4": {"input": 2.0, "cached_input": 0.5, "output": 8.0}}}

    def test_an_unknown_cost_is_bounded_by_its_reported_tokens(self):
        # A hosted agent on model-router names the agent, not the model; its cost is unknown but has a ceiling.
        prices = {"routing_fee": {"per_million_input_tokens_usd": 0.14}, "models": {
            "cheap": {"input": 0.1, "output": 0.4, "routed_by_default": True},
            "dear": {"input": 2.0, "cached_input": 0.5, "output": 10.0, "routed_by_default": True},
            "not-a-default": {"input": 50.0, "output": 50.0}}}
        hosted = {"input_tokens": 3795, "cached_tokens": 0, "output_tokens": 1016, "reported_model": None}
        self.assertIsNone(pricing.conversation_cost(prices, "model-router", [hosted]))
        # #986 review: a deployment's model list is unknown, so the ceiling is the dearest model in the price list,
        # not the dearest default pick; a known candidate set narrows it.
        dearest = (3795 * (50.0 + 0.14) + 1016 * 50.0) / 1_000_000
        self.assertAlmostEqual(pricing.cost_at_most(prices, "model-router", [hosted, hosted]), 2 * dearest, 9)
        self.assertAlmostEqual(pricing.cost_at_most(prices, "model-router", [hosted], candidates=["cheap", "dear"]),
                               (3795 * (2.0 + 0.14) + 1016 * 10.0) / 1_000_000, 9)
        self.assertIsNone(pricing.cost_at_most(prices, "model-router", [hosted], candidates=["dear", "unlisted"]))
        # Known costs stay exact; a known model with no cached count is priced as if nothing was cached.
        picked = {**hosted, "reported_model": "cheap"}
        self.assertEqual(pricing.cost_at_most(prices, "model-router", [picked]),
                         pricing.conversation_cost(prices, "model-router", [picked]))
        self.assertAlmostEqual(pricing.cost_at_most(prices, "dear", [{**hosted, "cached_tokens": None}]),
                               (3795 * 2.0 + 1016 * 10.0) / 1_000_000, 9)
        # No ceiling without token counts, a price, a router fee, or (when it is required) a reported model.
        for deployment, record, kwargs in (("model-router", {**hosted, "output_tokens": None}, {}),
                                           ("model-router", {**hosted, "reported_model": "unlisted"}, {}),
                                           ("dear", hosted, {"require_reported_model": True}),
                                           ("model-router", hosted, {"prices": {**prices, "routing_fee": None}})):
            with self.subTest(deployment=deployment, record=record, kwargs=kwargs):
                table = kwargs.pop("prices", prices)
                self.assertIsNone(pricing.cost_at_most(table, deployment, [record], **kwargs))
        self.assertIsNone(pricing.cost_at_most(prices, "model-router", []))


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


class HostedModelCheckTests(unittest.TestCase):
    """A hosted reply's reported model is checked against the agent's configured model, or its router (#956)."""

    PRICES = datasets.load_json(datasets.PRICES_PATH)

    def usage(self, model):
        return {"input_tokens": 1000, "cached_tokens": 0, "output_tokens": 100, "reported_model": model}

    def test_only_a_lab_agent_on_the_labs_runtime_build_has_its_model_call_list_trusted(self):
        # #985: the same agents review() trusts, and only on a version the Lab's own runtime build published.
        build = "a" * 64
        hosted = {"kind": "hosted", "runtime_digest": build}
        self.assertTrue(quick_check.runs_lab_runtime("support", hosted, {"support"}, build))
        for name, version, digest in (("support", {**hosted, "kind": "prompt"}, build), ("stranger", hosted, build),
                                      ("support", {**hosted, "runtime_digest": "b" * 64}, build),
                                      ("support", {**hosted, "runtime_digest": None}, None),
                                      ("support", hosted, None)):
            with self.subTest(name=name, version=version, digest=digest):
                self.assertFalse(quick_check.runs_lab_runtime(name, version, {"support"}, digest))
        # The digest is read from either key the Lab's publishers write, and only when it looks like one.
        for metadata, read in (({"source_sha256": build}, build), ({"workbench_runtime_hash": build}, build),
                               ({"source_sha256": "not-a-digest"}, None), ({}, None)):
            with self.subTest(metadata=metadata):
                version = quick_check.describe_version({"definition": {"kind": "hosted"}, "metadata": metadata})
                self.assertEqual(version.get("runtime_digest"), read)

    def test_a_router_pick_is_the_answering_model_and_is_priced_with_the_router_fee(self):
        for picked in (pricing.router_candidates(self.PRICES)[0], "gpt-5-mini-2025-08-07", "model-router"):
            with self.subTest(picked=picked):
                quick_check.check_hosted_model(self.PRICES, "model-router", self.usage(picked))
        pick = pricing.router_candidates(self.PRICES)[0]
        routed = pricing.conversation_cost(self.PRICES, "model-router", [self.usage(pick)],
                                           require_reported_model=True)
        self.assertAlmostEqual(routed - pricing.call_cost(self.PRICES, pick, 1000, 0, 100),
                               1000 * pricing.routing_fee_per_million(self.PRICES) / 1_000_000)
        self.assertEqual(quick_check.answering_model([self.usage("gpt-5-mini-2025-08-07")]), "gpt-5-mini")
        self.assertIsNone(pricing.conversation_cost(self.PRICES, "model-router", [self.usage("model-router")],
                                                    require_reported_model=True))

    def test_a_fixed_model_still_refuses_another_model_and_a_missing_one_is_left_to_the_unpriced_stop(self):
        with self.assertRaises(quick_check.HostedModelMismatch) as raised:
            quick_check.check_hosted_model(self.PRICES, "gpt-4.1-mini", self.usage("gpt-4.1"))
        self.assertAlmostEqual(raised.exception.cost, pricing.call_cost(self.PRICES, "gpt-4.1", 1000, 0, 100))
        with self.assertRaises(quick_check.HostedModelMismatch):
            quick_check.check_hosted_model(self.PRICES, "gpt-4.1-mini", self.usage("model-router"))
        for reported in (None, "", "gpt-4.1-mini-2025-04-14", "GPT-4.1-mini"):
            with self.subTest(reported=reported):
                quick_check.check_hosted_model(self.PRICES, "gpt-4.1-mini", self.usage(reported))


class BusyWaitTests(unittest.TestCase):
    """How long a Quick Check waits before asking a throttled service again (#950)."""

    def throttled(self, status=429, **headers):
        response = types.SimpleNamespace(headers={name.replace("_", "-"): value for name, value in headers.items()})
        return types.SimpleNamespace(status_code=status, response=response)

    def test_the_service_hint_is_honored_within_bounds(self):
        for headers, wait in (({"retry_after_ms": "2500"}, 2.5), ({"retry_after": "3"}, 3.0),
                              ({"retry_after_ms": "10", "retry_after": "9"}, 1.0), ({"retry_after": "600"}, 20.0),
                              ({"retry_after": "soon"}, quick_check.BUSY_WAIT_DEFAULT), ({}, 5.0)):
            with self.subTest(headers=headers):
                self.assertEqual(quick_check.busy_wait(self.throttled(**headers), uses_tools=False), wait)

    def test_an_http_date_hint_is_timed_from_now_in_utc_within_bounds(self):
        now = datetime.datetime(2026, 10, 21, 7, 28, 0, tzinfo=datetime.timezone.utc)
        for header, wait in (("Wed, 21 Oct 2026 07:28:07 GMT", 7.0), ("Wed, 21 Oct 2026 07:30:00 GMT", 20.0),
                             ("Wed, 21 Oct 2026 07:27:00 GMT", 1.0), ("Wed, 21 Oct 2026 07:28:03 -0000", 3.0),
                             ("Not a date at all", quick_check.BUSY_WAIT_DEFAULT)):
            with self.subTest(header=header):
                self.assertEqual(quick_check.busy_wait(self.throttled(retry_after=header), uses_tools=False, now=now),
                                 wait)
        # retry-after-ms is a number only; a date there is ignored in favor of Retry-After.
        self.assertEqual(quick_check.busy_wait(self.throttled(retry_after_ms="Wed, 21 Oct 2026 07:28:09 GMT",
                                                              retry_after="4"), uses_tools=False, now=now), 4.0)

    def test_only_a_429_without_tools_is_asked_again(self):
        self.assertIsNone(quick_check.busy_wait(self.throttled(), uses_tools=True))
        for status in (500, 503, None):
            with self.subTest(status=status):
                self.assertIsNone(quick_check.busy_wait(self.throttled(status), uses_tools=False))
        self.assertIsNone(quick_check.busy_wait(TimeoutError(), uses_tools=False))


class DataFileTests(unittest.TestCase):
    def test_the_lab_and_the_cli_read_the_one_copy_of_each_data_file(self):
        self.assertTrue(datasets.CASES_PATH.is_file())
        self.assertTrue(datasets.PRICES_PATH.is_file())
        self.assertEqual(datasets.CASES_PATH.parent.name, "data")


class FakeFoundryEvals:
    """Foundry's evaluations API, offline: the run for `failing` evidence is refused with a 403."""

    def __init__(self, failing):
        self.failing, self.bodies = failing, {}
        self.evals = types.SimpleNamespace(create=self.create, runs=types.SimpleNamespace(
            create=self.run, retrieve=self.retrieve, output_items=types.SimpleNamespace(list=self.items)))

    async def create(self, **body):
        eval_id = f"eval-{len(self.bodies)}"
        self.bodies[eval_id] = body
        return types.SimpleNamespace(id=eval_id)

    async def run(self, eval_id, **body):
        mapping = self.bodies[eval_id]["testing_criteria"][0]["data_mapping"]
        if self.failing in mapping:
            problem = Exception("forbidden")
            problem.status_code = 403
            raise problem
        self.bodies[eval_id]["rows"] = [entry["item"] for entry in body["data_source"]["source"]["content"]]
        return types.SimpleNamespace(id=f"run-{eval_id}")

    async def retrieve(self, run_id, eval_id):
        return types.SimpleNamespace(id=run_id, status="completed",
                                     per_model_usage=[{"prompt_tokens": 1000, "completion_tokens": 100}])

    async def items(self, run_id, eval_id):
        keys = [criterion["name"] for criterion in self.bodies[eval_id]["testing_criteria"]]
        for row in self.bodies[eval_id]["rows"]:
            yield types.SimpleNamespace(datasource_item={"case_id": row["case_id"]},
                                        results=[{"name": key, "score": 4, "passed": True} for key in keys])


class NeverEndingEvals(FakeFoundryEvals):
    """A Foundry run that keeps its status, recording what the Lab asked to cancel."""

    def __init__(self, *, status="in_progress", cancel="works", slow_create=False):
        super().__init__("none")
        self.status, self.behavior, self.slow_create = status, cancel, slow_create
        self.polled, self.canceled, self.creating = [], [], asyncio.Event()
        self.all_polled = asyncio.Event()
        self.evals.runs.cancel = self.cancel

    async def run(self, eval_id, **body):
        self.creating.set()
        if self.slow_create:
            await asyncio.sleep(0.02)
        return await super().run(eval_id, **body)

    async def retrieve(self, run_id, eval_id):
        self.polled.append(run_id)
        if len(set(self.polled)) == 3:
            self.all_polled.set()
        return types.SimpleNamespace(id=run_id, status=self.status, per_model_usage=[])

    async def cancel(self, run_id, *, eval_id, **_):
        self.canceled.append((run_id, eval_id))
        if self.behavior == "hangs":
            await asyncio.sleep(60)
        if self.behavior == "slow to give up":
            try:
                await asyncio.sleep(60)
            finally:
                await asyncio.sleep(0.5)
        if self.behavior == "fails":
            raise RuntimeError("Foundry refused")


class EvaluatorTests(unittest.TestCase):
    ROWS = [evaluators.row("1:a", "Question?", "Answer.", items=[
        {"type": "function_call", "call_id": "c1", "name": "lookup", "arguments": "{}"},
        {"type": "function_call_output", "call_id": "c1", "output": "Policy 7 applies."}],
        definitions=[{"type": "function", "name": "lookup"}])]

    def test_a_stop_asks_foundry_to_cancel_every_run_it_started(self):
        async def stopped():
            fake = NeverEndingEvals()
            task = asyncio.create_task(evaluators.score(
                fake, name="t", judge="judge", rows=self.ROWS, evaluators=list(evaluators.CATALOG.values()),
                metadata={}, sleep=lambda _: asyncio.sleep(0)))
            await fake.all_polled.wait()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            return fake

        fake = asyncio.run(stopped())
        self.assertEqual(sorted(fake.canceled), sorted((f"run-{eval_id}", eval_id) for eval_id in fake.bodies))
        self.assertEqual(len(fake.canceled), 3)

    def test_a_stop_while_the_run_is_being_created_still_cancels_it(self):
        async def stopped():
            fake = NeverEndingEvals(slow_create=True)
            task = asyncio.create_task(self.relevance(fake))
            await fake.creating.wait()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            return fake

        self.assertEqual(asyncio.run(stopped()).canceled, [("run-eval-0", "eval-0")])

    def test_a_timeout_cancels_the_run_and_stays_a_timeout_whatever_the_cancel_does(self):
        for behavior in ("works", "fails", "hangs", "slow to give up"):
            with self.subTest(cancel=behavior), patch.object(evaluators, "CANCEL_SECONDS", 0.05):
                fake = NeverEndingEvals(cancel=behavior)
                found, seconds = asyncio.run(self.timed(self.relevance(fake, wait_seconds=0)))
                self.assertEqual(found.failed, {"relevance": "timeout"})
                self.assertEqual(fake.canceled, [("run-eval-0", "eval-0")])
                self.assertLess(seconds, 0.4)

    def test_a_run_that_finished_is_not_canceled(self):
        fake = NeverEndingEvals(status="completed")
        asyncio.run(self.relevance(fake))
        self.assertEqual((len(fake.polled), fake.canceled), (1, []))

    async def timed(self, work):
        started = time.monotonic()
        return await work, time.monotonic() - started

    def relevance(self, fake, **options):
        return evaluators.score(fake, name="t", judge="judge", rows=self.ROWS, metadata={},
                                evaluators=[evaluators.CATALOG["relevance"]], sleep=lambda _: asyncio.sleep(0), **options)

    ITEMS = [{"type": "function_call", "call_id": "c1", "name": "lookup", "arguments": "{}"},
             {"type": "function_call_output", "call_id": "c1", "output": "Policy 7 applies. " * 20}]

    def test_one_failed_evidence_group_leaves_the_others_scored_and_its_cost_unknown(self):
        rows = [evaluators.row("1:a", "Question?", "Answer.", items=self.ITEMS,
                               definitions=[{"type": "function", "name": "lookup"}]),
                evaluators.row("1:b", "Question?", "Answer.")]
        chosen = list(evaluators.CATALOG.values())
        found = asyncio.run(evaluators.score(FakeFoundryEvals("context"), name="t", judge="judge", rows=rows,
                                             evaluators=chosen, metadata={}, sleep=lambda _: asyncio.sleep(0)))
        self.assertEqual(found.failed, {"groundedness": "permission"})
        self.assertEqual([[e.key for e in group] for group, _ in found.unreported], [["groundedness"]])
        self.assertEqual(len(found.usage), 2)
        entries = evaluators.rollup(chosen, "judge", rows, 2, found)
        self.assertEqual(entries["groundedness"]["status"], "incomplete")
        self.assertIsNone(entries["groundedness"]["mean"])
        self.assertEqual((entries["relevance"]["status"], entries["relevance"]["mean"]), ("measured", 4))
        self.assertEqual((entries["tool_call_accuracy"]["status"], entries["tool_call_accuracy"]["sent"]),
                         ("measured", 1))

    def test_more_rows_than_one_foundry_run_takes_are_sent_in_batches_and_all_scored(self):
        rows = [evaluators.row(f"1:{index}", "Question?", "Answer.") for index in range(evaluators.MAX_ROWS + 5)]
        fake = FakeFoundryEvals("none")
        chosen = [evaluators.CATALOG["relevance"]]
        found = asyncio.run(evaluators.score(fake, name="t", judge="judge", rows=rows, evaluators=chosen,
                                             metadata={}, sleep=lambda _: asyncio.sleep(0)))
        self.assertEqual(sorted(len(body["rows"]) for body in fake.bodies.values()), [5, evaluators.MAX_ROWS])
        entry = evaluators.rollup(chosen, "judge", rows, len(rows), found)["relevance"]
        self.assertEqual((entry["status"], entry["scored"], entry["sent"]), ("measured", len(rows), len(rows)))

    def test_the_worst_case_covers_every_evaluator_and_unpriced_usage_is_unknown(self):
        prices = datasets.load_json(datasets.PRICES_PATH)
        each = evaluators.call_at_most(prices, "gpt-4.1-nano")
        chosen = evaluators.possible(uses_tools=False)
        self.assertEqual(evaluators.answer_at_most(prices, "gpt-4.1-nano", chosen), each * 4)
        self.assertIsNone(evaluators.call_at_most(prices, "no-such-model"))
        self.assertIsNone(evaluators.usage_cost(prices, "gpt-4.1-nano", [{"prompt_tokens": None}]))

if __name__ == "__main__":
    unittest.main()
