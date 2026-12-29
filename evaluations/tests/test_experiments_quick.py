"""Offline tests for `experiments.py quick`. A fake Foundry answers from a script; nothing calls Azure."""
import asyncio
import contextlib
import io
import json
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from openai.types.responses import Response

import experiment_report as er
import experiments
import experiments_quick as quick
import scoring_contract
from benchmark_core import streaming
from safety_errors import ContentFilterBlocked

ENDPOINT = "https://contoso.services.ai.azure.com/api/projects/outdoor"
MODEL = "gpt-4.1-mini"
SAMPLE = Path(__file__).resolve().parents[1] / "experiments" / "samples" / "quick-check-questions.csv"
SECRET_QUESTIONS = ("What are the Saturday opening hours?", "Can I return a tent after 20 days?",
                    "How do I reset my rewards password?", "Do you ship to Canada?", "Who handles damaged orders?")
SECRET_REPLY = "Our Saturday hours are 9am to 5pm, said the agent"


def usage(model=MODEL, tokens=200):
    return {"input_tokens": tokens, "output_tokens": 50, "cached_tokens": 0, "reported_model": model}


class Problem(Exception):
    def __init__(self, status=None):
        super().__init__("refused")
        self.status_code = status


class ClientAuthenticationError(Exception):
    pass


class FakeFoundry:
    """`version` returns `definition`; each `ask` takes the next scripted reply (a tuple, or an exception to raise)."""

    def __init__(self, replies=(), *, kind="prompt", model=MODEL, tools=None, version_error=None):
        self.replies = list(replies)
        self.definition = {"version": "2", "definition": {"kind": kind, "model": model, "tools": tools}}
        self.version_error = version_error
        self.asked, self.opened = [], []

    @contextlib.contextmanager
    def open(self, endpoint):
        self.opened.append(endpoint)
        yield self

    async def version(self, name, version):
        if self.version_error:
            raise self.version_error
        return quick.quick_check.describe_version(self.definition)

    async def ask(self, name, version, prompt):
        self.asked.append((name, version))
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply


class FakeAgents:
    """The sync SDK's `project.agents` for one hosted agent: sessions start ready and pinned as asked, unless told."""

    def __init__(self, *, served="2", model_setting=MODEL, pinned=None, create_seconds=0, metadata=None):
        self.definition = {"version": "2", "metadata": metadata or {}, "definition": {
            "kind": "hosted", "environment_variables": {"FOUNDRY_MODEL_NAME": model_setting} if model_setting else {}}}
        rules = [{"agent_version": item, "traffic_percentage": 100 // len(served)} for item in served.split(",")]
        self.record = {"agent_endpoint": {"version_selector": {"version_selection_rules": rules}}}
        self.pinned, self.create_seconds = pinned, create_seconds
        self.pins, self.deleted = [], []

    def get_version(self, agent_name, agent_version):
        return self.definition

    def get(self, name):
        return self.record

    def create_session(self, name, *, version_indicator):
        self.pins.append(version_indicator.agent_version)
        time.sleep(self.create_seconds)  # a slow call keeps running in its thread after the question gives up
        return {"agent_session_id": f"session-{len(self.pins)}", "status": "active",
                "version_indicator": {"agent_version": self.pinned or version_indicator.agent_version}}

    def get_session(self, name, session_id):
        raise AssertionError("sessions start ready in these tests")

    def delete_session(self, name, session_id):
        self.deleted.append(session_id)


class FakeHostedProject:
    """A project whose OpenAI client returns real `Response` objects, so the CLI's real FoundryClient runs end to end.

    `replies` hold (reported model, session echo) per question: echo "same" names the session asked in, None names
    none, and any other string names that session instead.
    """

    def __init__(self, replies, *, clock=None, reply_metadata=None, **agents):
        self.agents = FakeAgents(**agents)
        self.replies = list(replies)
        self.reply_metadata = reply_metadata
        self.requests, self.opened = [], []
        # Streamed asks (quick_check.HOSTED_STREAMING) go through the async SDK; `clock` times their first words.
        self.clock = clock or types.SimpleNamespace(now=0.0)

    def create(self, **request):
        self.requests.append(request)
        return self.reply(request)

    async def create_streamed(self, **request):
        self.requests.append(request)
        final, start = self.reply(request), self.clock.now
        return AsyncStream([(start + 0.25, types.SimpleNamespace(type="response.output_text.delta", delta="Our")),
                            (start + 0.5, types.SimpleNamespace(type="response.completed", response=final))],
                           clock=self.clock)

    @contextlib.asynccontextmanager
    async def get_async_openai_client(self, *, agent_name, timeout, max_retries):  # noqa: ASYNC109 - the SDK's
        yield types.SimpleNamespace(responses=types.SimpleNamespace(create=self.create_streamed))

    def reply(self, request):
        model, echo = self.replies.pop(0)
        session = request["extra_body"]["agent_session_id"] if echo == "same" else echo
        # construct() builds the typed reply without strict validation, as the OpenAI client does.
        return Response.construct(**{
            "id": "resp-example", "status": "completed", "model": model,
            "output": [{"id": "msg-example", "type": "message", "role": "assistant", "status": "completed",
                        "content": [{"type": "output_text", "text": SECRET_REPLY, "annotations": []}]}],
            "usage": {"input_tokens": 200, "input_tokens_details": {"cached_tokens": 0}, "output_tokens": 50,
                      "total_tokens": 250},
            **({"agent_session_id": session} if session else {}),
            **({"metadata": self.reply_metadata} if self.reply_metadata else {}),
        })

    @contextlib.contextmanager
    def get_openai_client(self, *, agent_name, timeout, max_retries):
        yield types.SimpleNamespace(responses=types.SimpleNamespace(create=self.create))

    @contextlib.contextmanager
    def open(self, endpoint):
        self.opened.append(endpoint)
        yield quick.FoundryClient(self, async_client=types.SimpleNamespace(), async_project=types.SimpleNamespace(
            get_openai_client=self.get_async_openai_client))


def answered(text, *, model=MODEL, tokens=200):
    return ("completed", text, usage(model, tokens), None)


def run(argv, foundry=None, environ=None):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = experiments.main(["quick", *argv], open_client=foundry.open if foundry else None,
                                environ={} if environ is None else environ)
    return code, out.getvalue(), err.getvalue()


def questions(count=5, expect=("9am", "", "", "", "")):
    argv = []
    for number in range(count):
        argv += ["--question", SECRET_QUESTIONS[number]]
        if expect[number]:
            argv += ["--expect", expect[number]]
    return argv


class AsyncStream:
    """An async event stream like the SDK's: `events` are yielded in order; `hang` waits forever after them."""

    def __init__(self, events, *, clock=None, hang=False):
        self.events, self.clock, self.hang = list(events), clock, hang
        self.closed = False

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self.events:
            at, event = self.events.pop(0)
            if self.clock is not None:
                self.clock.now = at
            return event
        if self.hang:
            await asyncio.Event().wait()
        raise StopAsyncIteration

    async def close(self):
        self.closed = True


class StreamingAskTest(unittest.TestCase):
    """The command line asks a Prompt agent with a streamed reply on the async SDK, so time to first token comes from
    the stream and a cancelled question closes its stream at once."""

    FINAL = Response.construct(**{
        "id": "resp-example", "status": "completed", "model": MODEL,
        "output": [{"id": "msg-example", "type": "message", "role": "assistant", "status": "completed",
                    "content": [{"type": "output_text", "text": SECRET_REPLY, "annotations": []}]}],
        "usage": {"input_tokens": 200, "input_tokens_details": {"cached_tokens": 0}, "output_tokens": 50,
                  "total_tokens": 250}})

    def client(self, stream, requests):
        async def create(**request):
            requests.append(request)
            return stream

        return quick.FoundryClient(None, async_client=types.SimpleNamespace(responses=types.SimpleNamespace(
            create=create)))

    def test_the_reply_is_streamed_and_timed_to_its_first_words(self):
        clock, requests = types.SimpleNamespace(now=10.0), []
        stream = AsyncStream([(10.1, types.SimpleNamespace(type="response.created")),
                              (10.35, types.SimpleNamespace(type="response.output_text.delta", delta="Our")),
                              (11.0, types.SimpleNamespace(type="response.completed", response=self.FINAL))],
                             clock=clock)
        with patch.object(streaming, "CLOCK", lambda: clock.now):
            status, text, used, reason, first_token = asyncio.run(
                self.client(stream, requests).ask("contoso-support", "2", "Hi?"))
        self.assertEqual((status, text, [record["reported_model"] for record in used], reason), ("completed", SECRET_REPLY, [MODEL], None))
        self.assertAlmostEqual(first_token, 0.35)
        self.assertTrue(requests[0]["stream"])
        self.assertTrue(stream.closed)

    def test_cancelling_a_question_closes_its_stream_at_once(self):
        stream = AsyncStream([(0, types.SimpleNamespace(type="response.output_text.delta", delta="Our"))], hang=True)
        client = self.client(stream, [])

        async def cancel_midway():
            asking = asyncio.create_task(client.ask("contoso-support", "2", "Hi?"))
            await asyncio.sleep(0.01)
            asking.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await asking
            return stream.closed

        self.assertTrue(asyncio.run(cancel_midway()))

    def test_the_async_clients_open_and_close_on_an_evaluations_only_install(self):
        # The async Azure SDK needs aiohttp, which only evaluations/requirements.txt brings to this install. Opening
        # the clients sends nothing; a missing package fails here with an ImportError.
        client = quick.FoundryClient(None, endpoint=ENDPOINT)

        async def open_and_close():
            opened = await client._async_responses()
            self.assertTrue(callable(opened.responses.create))
            await client.aclose()

        asyncio.run(open_and_close())
        self.assertIsNone(client.async_client)

    def test_a_streamed_question_that_times_out_is_closed_and_counted_at_its_worst_case(self):
        stream = AsyncStream([(0, types.SimpleNamespace(type="response.output_text.delta", delta="Our"))], hang=True)
        prices = quick.datasets.load_json(quick.PRICES_PATH)
        args = types.SimpleNamespace(agent="contoso-support", version="2")
        cases = quick.quick_check.cases([{"question": "Hi?", "expectedPoint": ""}])
        tally = asyncio.run(quick.ask_all(self.client(stream, []), args, cases, MODEL, False, prices, 1.0,
                                          clock=time.perf_counter, seconds_allowed=0.05))
        self.assertTrue(stream.closed)
        self.assertEqual([attempt.outcome for attempt in tally.attempts], [scoring_contract.ERROR_TIMEOUT])
        self.assertEqual(tally.spent, 0.0)
        self.assertEqual(tally.unknown_worst, quick.worst_case(prices, MODEL, 1, False)["usdAtMost"])

class QuickCheckCliTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.output = Path(folder.name) / "report.json"

    def live(self, foundry, *extra, count=5, expect=("9am", "", "", "", ""), cap="1"):
        return run(["--agent", "contoso-support", "--version", "2", *questions(count, expect), "--live",
                    "--max-cost-usd", cap, "--endpoint", ENDPOINT, "--output", str(self.output), *extra], foundry)

    def report(self):
        return json.loads(self.output.read_text(encoding="utf-8"))

    def test_plan_is_offline_and_prints_no_question_text(self):
        foundry = FakeFoundry()
        code, out, _ = run(["--agent", "contoso-support", "--version", "2", *questions(), "--model", MODEL], foundry)
        self.assertEqual(code, 0)
        self.assertEqual(foundry.opened, [])
        self.assertIn("contoso-support@2", out)
        self.assertIn("answer contains (literal text): 1; answer present: 4", out)
        self.assertIn("Nothing was sent", out)
        for secret in SECRET_QUESTIONS:
            self.assertNotIn(secret, out)

    def test_repeats_scale_the_plan_and_each_repeat_is_reported(self):
        # #948: the worst case covers every time a question is asked, and the report scores every repeat.
        _, once, _ = run(["--agent", "contoso-support", "--version", "2", *questions(2, ("9am", "")), "--model", MODEL])
        code, out, _ = run(["--agent", "contoso-support", "--version", "2", *questions(2, ("9am", "")), "--model",
                            MODEL, "--repeats", "3"])
        self.assertEqual(code, 0)
        self.assertIn("each asked 3 times, in a new conversation every time", out)
        money = [float(text.split("at most $")[1].split(" ")[0]) for text in (once, out)]
        # #990: each is the plan's unrounded bound rounded up, so it never says less than the bound.
        prices = quick.datasets.load_json(quick.PRICES_PATH)
        self.assertEqual(money, [quick.pricing.round_up(quick.worst_case(prices, MODEL, turns, False)["usdAtMost"], 4)
                                 for turns in (2, 6)])

        foundry = FakeFoundry([answered("Open 9am"), answered("fine"), answered("closed"), answered("fine")])
        code, out, _ = self.live(foundry, "--repeats", "2", count=2, expect=("9am", ""))
        self.assertEqual(code, 0)
        self.assertIn("2 questions x 2 repeats", out)
        self.assertIn("repeat 2, question 1: failed check", out)
        result = self.report()["results"][0]
        self.assertEqual((result["repeats"], result["case_count"]), (2, 2))
        self.assertEqual(result["case_agreement"], {"cases": 2, "agreeing": 1, "rate": 0.5})

    def test_sample_questions_file_plans(self):
        code, out, _ = run(["--agent", "contoso-outdoor-support", "--version", "2", "--questions-file", str(SAMPLE)])
        self.assertEqual(code, 0)
        self.assertIn("5 questions", out)
        self.assertIn("answer contains (literal text): 3; answer present: 2", out)

    def test_arguments_are_refused_in_plain_words(self):
        cases = {
            "version": (["--agent", "a"] + questions(1), "Pin the version with --version"),
            "name": (["--agent", "bad name!", "--version", "1"] + questions(1), "--agent must be"),
            "none": (["--agent", "a", "--version", "1"], "at least one --question"),
            "too many": (["--agent", "a", "--version", "1"] + questions(5) + ["--question", "six"], "between 1 and 5"),
            "long": (["--agent", "a", "--version", "1", "--question", "x" * 1001], "longer than 1000"),
            "repeats": (["--agent", "a", "--version", "1", "--repeats", "6"] + questions(1), "--repeats must be"),
            "no repeats": (["--agent", "a", "--version", "1", "--repeats", "0"] + questions(1), "--repeats must be"),
        }
        for name, (argv, words) in cases.items():
            with self.subTest(name):
                code, _, err = run(argv)
                self.assertEqual(code, 2)
                self.assertIn(words, err)

    def test_questions_file_needs_the_documented_header(self):
        bad = self.output.with_suffix(".csv")
        bad.write_text("prompt,answer\nhello,hi\n", encoding="utf-8")
        code, _, err = run(["--agent", "a", "--version", "1", "--questions-file", str(bad)])
        self.assertEqual(code, 2)
        self.assertIn("needs a header row with a question column", err)

    def test_questions_file_rows_must_match_the_header(self):
        bad = self.output.with_suffix(".csv")
        for name, body in {
            "unquoted comma": "question,expected_point\nWhat time,9am\nCan I return it, if worn,30 days\n",
            "short row": "question,expected_point\nWhat time,9am\nCan I return it\n",
        }.items():
            with self.subTest(name):
                bad.write_text(body, encoding="utf-8")
                code, _, err = run(["--agent", "a", "--version", "1", "--questions-file", str(bad)])
                self.assertEqual(code, 2)
                self.assertIn("Line 3 of", err)
                self.assertIn("double quotes", err)
                self.assertNotIn("return", err)

    def test_live_is_refused_in_ci_and_without_a_cap(self):
        foundry = FakeFoundry()
        code, _, err = run(["--agent", "a", "--version", "1", *questions(1), "--live", "--max-cost-usd", "1",
                            "--endpoint", ENDPOINT], foundry, environ={"CI": "true"})
        self.assertEqual(code, 2)
        self.assertIn("never runs in CI", err)
        code, _, err = run(["--agent", "a", "--version", "1", *questions(1), "--live", "--endpoint", ENDPOINT], foundry)
        self.assertEqual(code, 2)
        self.assertIn("--max-cost-usd", err)
        self.assertEqual(foundry.opened, [])

    def test_version_problems_stop_before_any_question(self):
        cases = {
            "unsupported": (FakeFoundry(kind="workflow"), "can't be pinned by Quick Check", ()),
            "unpriced": (FakeFoundry(model="no-such-model"), "has no list price", ()),
            "over cap": (FakeFoundry(), "over your cap", ("--max-cost-usd", "0.0001")),
            "mismatch": (FakeFoundry(), "uses gpt-4.1-mini, not gpt-5", ("--model", "gpt-5")),
            "forbidden": (FakeFoundry(version_error=Problem(403)), "Azure AI User role", ()),
            "signed out": (FakeFoundry(version_error=ClientAuthenticationError()), "Run az login", ()),
            "missing": (FakeFoundry(version_error=Problem(404)), "no agent contoso-support with version 2", ()),
        }
        for name, (foundry, words, extra) in cases.items():
            with self.subTest(name):
                code, _, err = self.live(foundry, *extra)
                self.assertEqual(code, 2)
                self.assertIn(words, err)
                self.assertEqual(foundry.asked, [])
                self.assertFalse(self.output.exists())

    def test_mixed_answers_score_with_the_labs_rules_and_keep_no_text(self):
        foundry = FakeFoundry([
            answered(SECRET_REPLY),                                   # expected point "9am" found
            answered("We accept returns within 30 days."),            # expected point "30 days" missing below
            answered("   "),                                          # empty answer: unanswered
            ("incomplete", "Partial answer: 1-2 weeks to Canada", usage(), "max_output_tokens"),
            ContentFilterBlocked(),
        ])
        code, out, _ = self.live(foundry, expect=("9am", "14 days", "", "", ""))
        self.assertEqual(code, 0)
        report = self.report()
        result = report["results"][0]
        counts = result["outcome_counts"]
        self.assertEqual(counts[scoring_contract.PASSED], 2)
        self.assertEqual(counts[scoring_contract.FAILED_CHECK], 1)
        self.assertEqual(counts[scoring_contract.UNANSWERED], 1)
        self.assertEqual(counts[scoring_contract.BLOCKED], 1)
        self.assertEqual(result["config_id"], scoring_contract.QUICK_CHECK_CONFIG)
        self.assertEqual(report["title"], "contoso-support@2: Quick Check — indicative")
        self.assertEqual(report["evidence_class"], "live_measured")
        self.assertEqual(report["provenance"]["runner"], quick.RUNNER)
        self.assertEqual(report["provenance"]["models_reported"], {scoring_contract.QUICK_CHECK_CONFIG: [MODEL]})
        self.assertIn("Checks used: answer contains (literal text): 2; answer present: 1.", report["notes"])
        self.assertTrue(any("output limit" in limit for limit in report["limits"]))
        self.assertIn("2 of 3 checked", out)
        er.validate(report)
        saved = self.output.read_text(encoding="utf-8")
        for secret in (*SECRET_QUESTIONS, SECRET_REPLY, "30 days", "Partial answer", "9am", "14 days"):
            self.assertNotIn(secret, saved)
            self.assertNotIn(secret, out)
        self.assertEqual(foundry.asked, [("contoso-support", "2")] * 5)

    def test_hosted_version_is_asked_in_pinned_sessions_that_are_deleted(self):
        project = FakeHostedProject([(MODEL, "same"), (f"{MODEL}-2025-04-14", "same")])
        code, out, _ = run(["--agent", "contoso-support", "--version", "2", *questions(2, ("9am", "")), "--live",
                            "--max-cost-usd", "1", "--endpoint", ENDPOINT, "--output", str(self.output)], project)
        self.assertEqual(code, 0)
        self.assertIn("hosted, a new pinned session per question", out)
        self.assertEqual(project.agents.pins, ["2", "2"])
        self.assertEqual(project.agents.deleted, ["session-1", "session-2"])
        self.assertEqual([request["extra_body"] for request in project.requests],
                         [{"agent_session_id": "session-1"}, {"agent_session_id": "session-2"}])
        for request in project.requests:
            self.assertIs(request["store"], False)
        report = self.report()
        self.assertEqual(report["results"][0]["outcome_counts"][scoring_contract.PASSED], 2)
        self.assertTrue(any("new session pinned to this hosted version" in limit for limit in report["limits"]))
        self.assertTrue(any("Agent-managed tools" in limit for limit in report["limits"]))
        self.assertNotIn(SECRET_REPLY, self.output.read_text(encoding="utf-8"))

    def test_hosted_versions_that_cant_be_attributed_are_refused_before_sending(self):
        plain, tools = (quick.worst_case(quick.datasets.load_json(quick.PRICES_PATH), MODEL, 1, uses)["usdAtMost"]
                        for uses in (False, True))
        cases = {
            "split traffic": ({"served": "1,2"}, "splits its traffic between versions", "1"),
            "other version": ({"served": "3"}, "sends new sessions to version 3", "1"),
            "no model setting": ({"model_setting": None}, "doesn't name its model in FOUNDRY_MODEL_NAME", "1"),
            "budgeted with tools": ({}, "over your cap", f"{(plain + tools) / 2:.8f}"),
        }
        for name, (agents, words, cap) in cases.items():
            with self.subTest(name):
                project = FakeHostedProject([], **agents)
                code, _, err = run(["--agent", "contoso-support", "--version", "2", *questions(1, ("",)), "--live",
                                    "--max-cost-usd", cap, "--endpoint", ENDPOINT, "--output", str(self.output)],
                                   project)
                self.assertEqual(code, 2)
                self.assertIn(words, err)
                self.assertEqual(project.agents.pins, [])
                self.assertFalse(self.output.exists())

    def test_hosted_answers_that_cant_be_verified_stop_the_run_and_sessions_are_deleted(self):
        cases = {
            "no session echo": ([(MODEL, "same"), (MODEL, None)], {}, ["session-1", "session-2"]),
            "another session": ([(MODEL, "same"), (MODEL, "session-9")], {}, ["session-1", "session-2", "session-9"]),
            "another model": ([(MODEL, "same"), ("gpt-4o", "same")], {}, ["session-1", "session-2"]),
            "pinned elsewhere": ([(MODEL, "same")], {"pinned": "1"}, ["session-1"]),
        }
        for name, (replies, agents, deleted) in cases.items():
            with self.subTest(name):
                self.output.unlink(missing_ok=True)
                project = FakeHostedProject(replies, **agents)
                code, _, err = run(["--agent", "contoso-support", "--version", "2", *questions(3, ("", "", "")),
                                    "--live", "--max-cost-usd", "1", "--endpoint", ENDPOINT,
                                    "--output", str(self.output)], project)
                self.assertEqual(code, 1)
                self.assertEqual(project.agents.deleted, deleted)
                if agents:
                    self.assertFalse(self.output.exists())
                    self.assertIn(quick.STOP_NOTES["version_unverified"], err)
                    self.assertEqual(project.requests, [])
                else:
                    report = self.report()
                    self.assertIn(quick.STOP_NOTES["version_unverified"], report["notes"])
                    self.assertEqual(report["dataset"]["case_count"], 1)
                    self.assertEqual(report["provenance"]["models_reported"],
                                     {scoring_contract.QUICK_CHECK_CONFIG: [MODEL]})

    def test_hosted_replies_are_streamed_and_timed_only_when_hosted_streaming_is_on(self):
        # #949: off until a live check confirms streamed replies still name their session; then each is timed.
        for streamed in (False, True):
            with self.subTest(streamed=streamed):
                self.output.unlink(missing_ok=True)
                clock = types.SimpleNamespace(now=10.0)
                project = FakeHostedProject([(MODEL, "same"), (MODEL, "same")], clock=clock)
                with (patch.object(quick.quick_check, "HOSTED_STREAMING", streamed),
                      patch.object(streaming, "CLOCK", lambda clock=clock: clock.now)):
                    code, _, _ = run(["--agent", "contoso-support", "--version", "2", *questions(2, ("", "")),
                                      "--live", "--max-cost-usd", "1", "--endpoint", ENDPOINT,
                                      "--output", str(self.output)], project)
                self.assertEqual(code, 0)
                self.assertEqual([bool(request.get("stream")) for request in project.requests], [streamed] * 2)
                self.assertEqual(project.agents.deleted, ["session-1", "session-2"])
                result = self.report()["results"][0]
                self.assertEqual([row.get("first_reply_s") for row in result["case_measurements"]],
                                 [0.25, 0.25] if streamed else [None, None])
                self.assertEqual(result["latency_s"]["first_reply_measured"], 2 if streamed else 0)

    def test_a_streamed_hosted_reply_that_doesnt_name_its_session_is_never_scored(self):
        project = FakeHostedProject([(MODEL, "same"), (MODEL, None)])
        with patch.object(quick.quick_check, "HOSTED_STREAMING", True):
            code, _, _ = run(["--agent", "contoso-support", "--version", "2", *questions(3, ("", "", "")), "--live",
                              "--max-cost-usd", "1", "--endpoint", ENDPOINT, "--output", str(self.output)], project)
        self.assertEqual(code, 1)
        self.assertEqual(project.agents.deleted, ["session-1", "session-2"])
        report = self.report()
        self.assertIn(quick.STOP_NOTES["version_unverified"], report["notes"])
        self.assertEqual(report["dataset"]["case_count"], 1)

    def test_hosted_router_picks_are_recorded_and_priced_with_the_router_fee(self):
        # A hosted agent whose FOUNDRY_MODEL_NAME is a model router: its pick answers, it isn't a mismatch (#956).
        project = FakeHostedProject([("gpt-5-mini-2025-08-07", "same"), ("gpt-5.4-nano", "same")],
                                    model_setting="model-router")
        code, out, _ = run(["--agent", "contoso-support", "--version", "2", *questions(2, ("", "")), "--live",
                            "--max-cost-usd", "10", "--endpoint", ENDPOINT, "--output", str(self.output)], project)
        self.assertEqual(code, 0)
        report = self.report()
        result = report["results"][0]
        self.assertEqual(result["router_picks"], {"gpt-5-mini": 1, "gpt-5.4-nano": 1})
        self.assertIn("Answered by: gpt-5-mini (1 of 2), gpt-5.4-nano (1 of 2).", out)
        prices = quick.datasets.load_json(quick.PRICES_PATH)
        self.assertEqual([round(row["cost_usd"], 6) for row in result["case_measurements"]],
                         [round(quick.pricing.call_cost(prices, model, 200, 0, 50, routed=True), 6)
                          for model in ("gpt-5-mini", "gpt-5.4-nano")])
        self.assertEqual(project.agents.deleted, ["session-1", "session-2"])
        self.assertNotIn(SECRET_REPLY, self.output.read_text(encoding="utf-8"))

    def test_a_lab_agents_per_call_models_are_priced_only_on_the_labs_runtime_build(self):
        # #985: a Lab agent on a router names no model itself; its runtime lists each call's model in its metadata,
        # which is read only when the version records the digest of this checkout's runtime build.
        build = "a" * 64
        calls = '{"v":1,"calls":[["gpt-5-mini-2025-08-07",150,0,30],["gpt-5.4-nano",50,0,20]]}'
        prices = quick.datasets.load_json(quick.PRICES_PATH)
        cost = sum(quick.pricing.call_cost(prices, model, tokens_in, 0, tokens_out, routed=True)
                   for model, tokens_in, tokens_out in (("gpt-5-mini", 150, 30), ("gpt-5.4-nano", 50, 20)))
        for name, lab, digest, trusted in (("trusted", {"contoso-support"}, build, True),
                                           ("another build", {"contoso-support"}, "b" * 64, False),
                                           ("not a Lab agent", {"other"}, build, False)):
            with self.subTest(name):
                self.output.unlink(missing_ok=True)
                project = FakeHostedProject([("", "same"), ("", "same")], model_setting="model-router",
                                            metadata={"source_sha256": digest}, reply_metadata={"lab_model_calls": calls})
                with (patch.object(quick, "lab_agents", return_value=lab),
                      patch.object(quick.quick_check, "lab_runtime_digest", return_value=build)):
                    code, _, _ = run(["--agent", "contoso-support", "--version", "2", *questions(2, ("", "")), "--live",
                                      "--max-cost-usd", "10", "--endpoint", ENDPOINT, "--output", str(self.output)],
                                     project)
                report = self.report()
                if trusted:
                    self.assertEqual(code, 0)
                    self.assertEqual([row["cost_usd"] for row in report["results"][0]["case_measurements"]],
                                     [round(cost, 6)] * 2)
                    self.assertEqual(project.agents.deleted, ["session-1", "session-2"])
                else:
                    # The reply's own list isn't read, so its one record names no model. Its tokens still bound its
                    # cost, so it counts at that ceiling and the run goes on, its cost said as "at most" (#985).
                    self.assertEqual(code, 0)
                    self.assertEqual([row["cost_usd"] for row in report["results"][0]["case_measurements"]],
                                     [None, None])
                    self.assertTrue(any(note.startswith("Spent at most $") for note in report["notes"]))
                    self.assertEqual(project.agents.deleted, ["session-1", "session-2"])

    def test_lab_agents_are_the_names_the_lab_calls(self):
        self.assertIn("customer-support-escalation-agent", quick.lab_agents())

    def test_a_routers_verified_model_list_bounds_the_cli_reservation_and_ceiling(self):
        # #992: WORKBENCH_ROUTER_MODELS, as the Lab reads it, bounds an unnamed routed call and the reservation by the
        # router's own models, so a cap the whole price list would refuse is enough.
        prices = quick.datasets.load_json(quick.PRICES_PATH)
        subset = ["gpt-4.1-mini", "gpt-5-mini"]
        whole = quick.worst_case(prices, "model-router", 2, True)["usdAtMost"]
        listed = quick.worst_case(prices, "model-router", 2, True, subset)["usdAtMost"]
        self.assertLess(listed, whole)
        cap = str((whole + listed) / 2)
        argv = ["--agent", "contoso-support", "--version", "2", *questions(2, ("", "")), "--live",
                "--max-cost-usd", cap, "--endpoint", ENDPOINT, "--output", str(self.output)]
        project = FakeHostedProject([("", "same"), ("", "same")], model_setting="model-router")
        code, _, err = run(argv, project)
        self.assertEqual(code, 2)
        self.assertIn("over your cap", err)
        environ = {"WORKBENCH_ROUTER_MODELS": json.dumps({"model-router": subset})}
        code, out, _ = run(argv, FakeHostedProject([("", "same"), ("", "same")], model_setting="model-router"),
                           environ)
        self.assertEqual(code, 0, out)
        report = self.report()
        self.assertTrue(any(note.startswith("Spent at most $") for note in report["notes"]))
        self.assertIn(quick.pricing.LISTED_CEILING, " ".join(report["notes"]))
        code, _, err = run(argv, project, {"WORKBENCH_ROUTER_MODELS": '{"model-router": []}'})
        self.assertEqual(code, 2)
        self.assertIn("WORKBENCH_ROUTER_MODELS must be", err)

    def test_a_hosted_session_created_after_its_question_timed_out_is_still_deleted(self):
        project = FakeHostedProject([], create_seconds=0.2)
        code, _, _ = run(["--agent", "contoso-support", "--version", "2", *questions(3, ("", "", "")), "--live",
                          "--max-cost-usd", "1", "--endpoint", ENDPOINT, "--output", str(self.output),
                          "--timeout", "0.05"], project)
        self.assertEqual(code, 1)
        self.assertIn(quick.STOP_NOTES["unavailable"], self.report()["notes"])
        self.assertEqual(project.agents.pins, ["2", "2"])
        self.assertEqual(project.agents.deleted, ["session-1", "session-2"])
        self.assertEqual(project.requests, [])

    def test_a_session_still_being_created_when_the_cli_shuts_down_is_deleted(self):
        # Stop twice while the session is being made, then let asyncio.run shut down without waiting for the
        # question: shutdown cancels every task once more, and the slow create keeps running in its thread.
        project = FakeHostedProject([], create_seconds=0.2)

        async def stop_twice():
            asking = asyncio.create_task(quick.FoundryClient(project).ask_hosted("contoso-support", "2", "Hi?"))
            await asyncio.sleep(0.05)
            asking.cancel()
            await asyncio.sleep(0.01)
            asking.cancel()
            await asyncio.sleep(0.01)
            self.assertFalse(asking.done())

        asyncio.run(stop_twice())
        self.assertEqual(project.agents.pins, ["2"])
        self.assertEqual(project.agents.deleted, ["session-1"])
        self.assertEqual(project.requests, [])

    def test_a_throttled_service_is_asked_again_and_the_retry_is_reported(self):
        # #950: the CLI waits as the Lab does, a bounded number of times, and records each retry.
        throttled = Problem(429)
        throttled.response = types.SimpleNamespace(headers={"retry-after": "3"})
        foundry = FakeFoundry([throttled, answered("Open 9am"), answered("fine")])
        waits = []

        async def sleep(policy, seconds):
            waits.append(seconds)

        with patch.object(quick.QuickCheckPolicy, "sleep", sleep):
            code, _, _ = self.live(foundry, count=2, expect=("9am", ""))
        self.assertEqual(code, 0)
        self.assertEqual(waits, [3.0])
        result = self.report()["results"][0]
        self.assertEqual([row.get("retries") for row in result["case_measurements"]], [1, None])
        self.assertEqual((result["reliability"]["retried"], result["reliability"]["retries"]), (1, 1))

    def test_a_service_that_stays_throttled_stops_the_run_as_busy(self):
        foundry = FakeFoundry([Problem(429)] * (quick.quick_check.BUSY_RETRIES + 1) + [answered("never asked")])

        async def sleep(policy, seconds):
            pass

        with patch.object(quick.QuickCheckPolicy, "sleep", sleep):
            code, _, err = self.live(foundry, count=2, expect=("", ""))
        self.assertEqual(code, 1)
        self.assertIn(quick.STOP_NOTES["busy"], err)
        self.assertEqual(len(foundry.replies), 1)

    def test_stopping_while_waiting_to_retry_charges_no_worst_case_and_keeps_the_retries(self):
        # Ctrl+C during the second wait: one retry was sent, nothing is in flight, so no worst case is charged.
        asked = []

        class Client:
            async def ask(self, agent, version, prompt):
                asked.append(prompt)
                raise Problem(429)

        waits = []

        async def sleep(policy, seconds):
            waits.append(seconds)
            if len(waits) == 2:
                raise KeyboardInterrupt

        prices = quick.datasets.load_json(quick.PRICES_PATH)
        cases = quick.quick_check.cases([{"question": "First?", "expectedPoint": ""}])
        with patch.object(quick.runner.Policy, "sleep", sleep):
            tally = asyncio.run(quick.ask_all(Client(), types.SimpleNamespace(agent="contoso-support", version="2"),
                                              cases, "gpt-4.1-mini", False, prices, 1.0, clock=time.perf_counter,
                                              seconds_allowed=5))
        self.assertEqual((tally.stop_reason, tally.unknown_count, tally.stopped_retries), ("user", 0, 1))
        self.assertEqual(len(asked), 2)

    def test_retries_for_the_question_a_busy_stop_ended_are_in_the_reliability_total(self):
        foundry = FakeFoundry([answered("fine")] + [Problem(429)] * (quick.quick_check.BUSY_RETRIES + 1))

        async def sleep(policy, seconds):
            pass

        with patch.object(quick.QuickCheckPolicy, "sleep", sleep):
            code, _, _ = self.live(foundry, count=2, expect=("", ""))
        self.assertEqual(code, 1)
        reliability = self.report()["results"][0]["reliability"]
        self.assertEqual((reliability["attempts"], reliability["retried"], reliability["retries"],
                          reliability["retries_before_stop"]),
                         (1, 0, quick.quick_check.BUSY_RETRIES, quick.quick_check.BUSY_RETRIES))

    def test_two_unreachable_answers_in_a_row_stop_the_run(self):
        foundry = FakeFoundry([answered("fine"), TimeoutError(), Problem(500), answered("never asked")])
        code, out, _ = self.live(foundry, expect=("", "", "", "", ""))
        self.assertEqual(code, 1)
        report = self.report()
        self.assertIn(quick.STOP_NOTES["unavailable"], report["notes"])
        self.assertEqual(report["dataset"]["case_count"], 3)
        self.assertEqual(len(foundry.replies), 1)

    def test_a_refused_sign_in_mid_run_stops_and_keeps_what_was_answered(self):
        foundry = FakeFoundry([answered("fine"), Problem(403), answered("never asked")])
        code, _, _ = self.live(foundry, expect=("", "", "", "", ""))
        self.assertEqual(code, 1)
        report = self.report()
        self.assertIn(quick.STOP_NOTES["permission"], report["notes"])
        self.assertEqual(report["dataset"]["case_count"], 1)

    def test_an_answer_without_priceable_usage_stops_the_run(self):
        foundry = FakeFoundry([("completed", "fine", {"input_tokens": 10, "output_tokens": 5}, None),
                               answered("never asked")])
        code, _, _ = self.live(foundry, expect=("", "", "", "", ""))
        self.assertEqual(code, 1)
        report = self.report()
        self.assertIn(quick.STOP_NOTES["unpriced_usage"], report["notes"])
        self.assertIsNone(report["results"][0]["cost_per_100_conversations_usd"])

    def test_a_router_pick_with_no_list_price_stops_before_the_next_question(self):
        # #986: tokens of an unlisted model can be neither priced nor bounded, so the cap can't be kept.
        foundry = FakeFoundry([answered("fine", model="no-such-model-2026-01-01"), answered("never asked")],
                              model="model-router")
        code, _, _ = self.live(foundry, expect=("", "", "", "", ""), cap="10")
        self.assertEqual(code, 1)
        report = self.report()
        self.assertIn(quick.STOP_NOTES["unpriced_usage"], report["notes"])
        self.assertEqual(len(foundry.asked), 1)

    def test_exact_cap_for_one_or_more_questions_uses_unrounded_estimates(self):
        model = "gpt-4.1-nano"
        for count, rounded, exact in ((1, "0.0019", "0.0019384"), (3, "0.0058", "0.0058152")):
            with self.subTest(count=count):
                foundry = FakeFoundry([answered("9am", model=model)] * count, model=model)
                code, _, text = self.live(foundry, count=count, cap=rounded)
                self.assertEqual(code, 2, text)
                self.assertIn("over your cap", text)
                self.assertEqual(foundry.asked, [])
                code, _, text = self.live(foundry, count=count, cap=exact)
                self.assertEqual(code, 0, text)
                self.assertEqual(len(foundry.asked), count)
                self.output.unlink()

    def test_unpriced_reservation_keeps_its_full_estimate(self):
        model = "gpt-4.1-nano"
        prices = quick.datasets.load_json(quick.PRICES_PATH)
        policy = quick.QuickCheckPolicy(FakeFoundry(), None, model, False, prices, 0.0058,
                                       clock=None, seconds_allowed=30, hosted=False)
        policy.tally.add_cost(None, policy.worst)
        policy.tally.add_cost(None, policy.worst)
        self.assertAlmostEqual(policy.tally.counted, 0.0038768)
        self.assertEqual(policy.before(None, None), "cost_cap")

    def test_the_cap_stops_the_run_once_spend_reaches_it(self):
        foundry = FakeFoundry([answered("fine", tokens=5_000_000), answered("never asked")])
        code, _, _ = self.live(foundry, expect=("", "", "", "", ""))
        self.assertEqual(code, 1)
        self.assertIn(quick.STOP_NOTES["cost_cap"], self.report()["notes"])

    def test_stopping_keeps_the_answers_so_far(self):
        foundry = FakeFoundry([answered("fine"), asyncio.CancelledError()])
        code, _, _ = self.live(foundry, expect=("", "", "", "", ""))
        self.assertEqual(code, 1)
        report = self.report()
        self.assertIn(quick.STOP_NOTES["user"], report["notes"])
        self.assertEqual(report["dataset"]["case_count"], 1)

    def test_an_existing_report_is_not_replaced_without_overwrite(self):
        self.output.write_text("{}", encoding="utf-8")
        foundry = FakeFoundry([answered("fine")])
        code, _, err = self.live(foundry, count=1, expect=("",))
        self.assertEqual(code, 2)
        self.assertIn("--overwrite", err)
        self.assertEqual(foundry.opened, [])


if __name__ == "__main__":
    unittest.main()
