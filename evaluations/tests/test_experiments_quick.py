"""Offline tests for `experiments.py quick`. A fake Foundry answers from a script; nothing calls Azure."""
import asyncio
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import experiment_report as er
import experiments
import experiments_quick as quick
import scoring_contract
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
            "hosted": (FakeFoundry(kind="hosted"), "is a hosted agent", ()),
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
