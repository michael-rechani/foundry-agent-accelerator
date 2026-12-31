"""The command-line Quick Check scores like the Lab's and writes a report the Evaluate page reads.

Both run the same replies; the outcomes, check rate, cost, notes and limits must match, apart from where each was
run. Fakes only: nothing calls Azure.
"""
import argparse
import asyncio
import contextlib
import importlib.util
import json
import sys
from pathlib import Path
from unittest.mock import patch

import evaluate_trends
import experiments_api
from benchmark_core import datasets, pricing
from safety_errors import ContentFilterBlocked
from tests import test_lab_evaluations as lab_tests

ROOT = Path(__file__).resolve().parents[2]
MODEL = "gpt-4.1-mini"
QUESTIONS = [{"question": "What are the Saturday hours?", "expectedPoint": "9am"},
             {"question": "Can I return a tent?", "expectedPoint": "30 days"},
             {"question": "How do I reset my password?", "expectedPoint": ""},
             {"question": "Do you ship to Canada?", "expectedPoint": ""},
             {"question": "Who handles damaged orders?", "expectedPoint": ""}]


def load_quick():
    with patch.object(sys, "path", [str(ROOT / "evaluations"), *sys.path]):
        spec = importlib.util.spec_from_file_location("parity_experiments_quick", ROOT / "evaluations" / "experiments_quick.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
    return module


def replies():
    usage = {"input_tokens": 1200, "cached_tokens": 0, "output_tokens": 100, "reported_model": MODEL}
    # The first two were streamed, so they carry a time to first token; the others weren't measured.
    return [("completed", "Open 9AM to 5pm", dict(usage), None, 0.4),
            ("completed", "Returns within 14 days", dict(usage), None, 0.6),
            ("completed", "  ", dict(usage), None),
            ("incomplete", "Partly: 1-2 weeks", dict(usage), "max_output_tokens"),
            ContentFilterBlocked()]


def routed_replies():
    """Four replies through a model router: two models, a date suffix, and one that names only the router."""
    def usage(model):
        return {"input_tokens": 1200, "cached_tokens": 0, "output_tokens": 100, "reported_model": model}
    return [("completed", "Open 9AM to 5pm", usage("gpt-5-mini-2025-08-07"), None),
            ("completed", "Returns within 30 days", usage("gpt-5.4-nano"), None),
            ("completed", "Reset it from the sign-in page", usage("gpt-5-mini"), None),
            ("completed", "Yes, we ship to Canada", usage("model-router-2025-11-18"), None),
            ("completed", "Never asked", usage("gpt-5-mini"), None)]


def breakdown_replies():
    """Hosted-shaped replies that carry their own `lab_model_calls` list adding up to their usage, read the way both
    gateways read a Quick Check reply (library_preview.usage_records, not as the Lab's own runtime)."""
    from types import SimpleNamespace

    import library_preview

    def reply(text):
        response = SimpleNamespace(
            model="sample:2", model_extra={},
            metadata={"lab_model_calls": '{"v":1,"calls":[["gpt-4.1-nano",900,0,40],["gpt-4.1-nano",1300,256,120]]}'},
            usage={"input_tokens": 2200, "output_tokens": 160, "input_tokens_details": {"cached_tokens": 256}})
        return ("completed", text, library_preview.usage_records(response, agent_name="sample"), None)
    return [reply("Open 9AM to 5pm"), reply("Returns within 30 days")]


def repeated_replies():
    """Two questions asked three times: the first passes every time, the second only in repeats 1 and 3."""
    usage = {"input_tokens": 1200, "cached_tokens": 0, "output_tokens": 100, "reported_model": MODEL}
    return [("completed", "Open 9AM to 5pm", dict(usage), None), ("completed", "Within 30 days", dict(usage), None),
            ("completed", "Open 9am", dict(usage), None), ("completed", "Ask a store", dict(usage), None),
            ("completed", "9am to 5pm", dict(usage), None), ("completed", "30 days, unused", dict(usage), None)]


def cut_short_replies():
    """Repeat 2's first answer names no model, so it can't be priced and the run stops part way through repeat 2."""
    usage = {"input_tokens": 1200, "cached_tokens": 0, "output_tokens": 100, "reported_model": MODEL}
    return [("completed", "Open 9AM to 5pm", dict(usage), None), ("completed", "Within 30 days", dict(usage), None),
            ("completed", "Open 9am", {**usage, "reported_model": None}, None),
            ("completed", "Never asked", dict(usage), None)]


def unfinished_replies():
    """Repeat 1's second answer names no model, so the run stops before any repeat has asked every question."""
    usage = {"input_tokens": 1200, "cached_tokens": 0, "output_tokens": 100, "reported_model": MODEL}
    return [("completed", "Open 9AM to 5pm", dict(usage), None),
            ("completed", "Within 30 days", {**usage, "reported_model": None}, None),
            ("completed", "Never asked", dict(usage), None)]


class FakeFoundry:
    def __init__(self, model=MODEL, script=replies):
        self.model, self.replies = model, script()

    @contextlib.contextmanager
    def open(self, endpoint):
        yield self

    async def version(self, name, version):
        return {"version": version, "kind": "prompt", "model": self.model, "uses_tools": False}

    async def ask(self, name, version, prompt):
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply


class QuickCheckParityTests(lab_tests.Harness):
    async def run_both(self, model, script, *, questions=QUESTIONS, repeats=1, cap=1.0):
        """(Lab report, CLI exit code, CLI report or None, CLI report path) for the same scripted replies.

        Sets self.lab_run (the finished Lab run), self.headline (the Lab's run-list headline) and self.said (the
        CLI's printed lines)."""
        gateway = lab_tests.FoundryQuickCheckTests.gateway(self, model)
        gateway.quick_check_agent.side_effect = script()
        client = self.build(foundry_gateway=gateway, cap=cap)
        started = await self.start(client, "foundry:sample@2", "custom", customQuestions=questions,
                                   **({"repeats": repeats} if repeats > 1 else {}))
        self.assertEqual(started.status_code, 202, started.text)
        self.lab_run = await self.finished(client, started.json()["runId"])
        lab_report = self.lab_run.get("report")
        self.headline = (await client.get("/api/evaluate/runs")).json()[0]["headline"]

        quick = load_quick()
        output = Path(self.folder.name) / "cli" / "report.json"
        args = argparse.Namespace(
            agent="sample", version="2", quick_questions=quick.QuestionList(), questions_file=None, model=None,
            live=True, max_cost_usd=cap, endpoint=lab_tests.ENDPOINT, timeout=30.0, output=output, overwrite=False,
            repeats=repeats)
        args.quick_questions.items = [dict(item) for item in questions]
        self.said = []
        ask_all, self.cli_tally = quick.ask_all, None

        async def keep_tally(*given, **options):
            self.cli_tally = await ask_all(*given, **options)
            return self.cli_tally

        with patch.object(quick.library_runs, "say", lambda text, **_: self.said.append(text)), \
                patch.object(quick, "ask_all", keep_tally):
            code = await asyncio.to_thread(quick.command_quick, args, open_client=FakeFoundry(model, script).open,
                                           environ={})
        cli_report = json.loads(output.read_text(encoding="utf-8")) if output.exists() else None
        return lab_report, code, cli_report, output

    async def test_command_line_and_lab_score_the_same_replies_the_same(self):
        lab_report, code, cli_report, output = await self.run_both(MODEL, replies)
        self.assertEqual(code, 0)

        lab_result, cli_result = lab_report["results"][0], cli_report["results"][0]
        for key in ("config_id", "outcome_counts", "pass_rate", "category_pass_rates", "failed_cases",
                    "cost_per_100_conversations_usd", "case_count", "reliability", "case_agreement",
                    "cost_per_successful_task_usd"):
            self.assertEqual(cli_result[key], lab_result[key], key)
        for result in (lab_result, cli_result):
            # Only streamed replies are timed to their first token; the rest stay unmeasured, never 0.
            self.assertEqual((result["latency_s"]["first_reply_p50"], result["latency_s"]["first_reply_measured"]),
                             (0.5, 2))
            self.assertEqual([row.get("first_reply_s") for row in result["case_measurements"]],
                             [0.4, 0.6, None, None, None])
            self.assertEqual(result["reliability"], {
                "attempts": 5, "errors": 0, "error_rate": 0.0, "timeouts": 0, "timeout_rate": 0.0, "retried": 0,
                "retry_rate": 0.0, "retries": 0})
            self.assertIsNone(result["case_agreement"])
        self.assertEqual(cli_report["notes"][1:], lab_report["notes"][1:])
        self.assertEqual(cli_report["limits"], lab_report["limits"])
        self.assertEqual(cli_report["dataset"]["categories"], lab_report["dataset"]["categories"])
        self.assertEqual(cli_report["title"], lab_report["title"])

        # The Evaluate page reads it as measured live evidence from this command.
        read = experiments_api.ExperimentReports(output.parent).reports()
        self.assertEqual(len(read), 1)
        listed = next(iter(read.values()))
        self.assertEqual(listed["evidence_class"], "live_measured")
        self.assertEqual(listed["provenance"]["runner"], "evaluations/experiments.py quick")
        self.assertNotIn("Saturday", output.read_text(encoding="utf-8"))
        self.assertIn("Answered by: gpt-4.1-mini (4 of 4).", cli_report["notes"])
        self.assertEqual(lab_report["provenance"]["models_reported"], {"foundry-quick-check": [MODEL]})
        self.assertEqual(lab_report["provenance"]["runner"], "Lab Evaluate page")
        self.assertIsNone(lab_result["router_picks"])

    async def test_repeats_measure_case_agreement_the_same_way_on_both(self):
        # #948: each question asked three times, a new conversation each time.
        lab_report, code, cli_report, _ = await self.run_both(MODEL, repeated_replies, questions=QUESTIONS[:2],
                                                              repeats=3)
        self.assertEqual(code, 0)
        lab_result, cli_result = lab_report["results"][0], cli_report["results"][0]
        for key in ("outcome_counts", "pass_rate", "case_count", "repeats", "reliability", "case_agreement",
                    "failed_cases", "cost_per_100_conversations_usd", "cost_per_successful_task_usd"):
            self.assertEqual(cli_result[key], lab_result[key], key)
        self.assertEqual((lab_result["repeats"], lab_result["case_count"]), (3, 2))
        self.assertEqual(lab_result["case_agreement"], {"cases": 2, "agreeing": 1, "rate": 0.5})
        self.assertEqual(lab_result["pass_rate"]["per_repeat"], [1.0, 0.5, 1.0])
        self.assertEqual([row["repeat"] for row in lab_result["case_measurements"]], [1, 1, 2, 2, 3, 3])
        self.assertEqual([(row["repeat"], row["case_id"]) for row in lab_result["failed_cases"]],
                         [(2, "your-question-2")])
        self.assertEqual(lab_result["reliability"]["attempts"], 6)
        self.assertIn("2 of 2 questions were asked 3 of 3 planned times each, in a new conversation every time.",
                      lab_report["notes"])
        self.assertEqual(cli_report["notes"][1:], lab_report["notes"][1:])
        self.assertEqual(lab_report["dataset"], {**cli_report["dataset"], "id": lab_report["dataset"]["id"]})
        self.assertEqual(lab_report["dataset"]["case_count"], 2)

    async def test_a_repeat_cut_short_is_left_out_of_the_scores_on_both(self):
        lab_report, code, cli_report, _ = await self.run_both(MODEL, cut_short_replies, questions=QUESTIONS[:2],
                                                              repeats=2)
        self.assertEqual(code, 1)
        for report in (lab_report, cli_report):
            result = report["results"][0]
            self.assertEqual((result["repeats"], result["case_count"], result["reliability"]["attempts"]), (1, 2, 2))
            self.assertIsNone(result["case_agreement"])
            # The plan is recorded, so Trends counts the run as stopped, not complete (#946).
            self.assertEqual((report["dataset"]["planned_case_count"], report["dataset"]["planned_repeats"]), (2, 2))
            self.assertEqual(evaluate_trends.cli_plan(experiments_api.validate_report(report), result), (2, "stopped"))
            self.assertIn("2 of 2 questions were asked 1 of 2 planned times each, in a new conversation every time.",
                          report["notes"])
            self.assertIn("Repeat 2 stopped after 1 of 2 questions. That answer is left out of the scores so every "
                          "question counts the same number of times, but its cost is in the run's spend.",
                          report["notes"])
        self.assertEqual(cli_report["notes"][1:], lab_report["notes"][1:])
        # The summaries count what the report scores, not the left-out answer.
        self.assertTrue(self.headline.startswith("2 of 2 checked"), self.headline)
        self.assertTrue(any(line.startswith("2 of 2 checked.") for line in self.said), self.said)

    async def test_a_run_stopped_before_any_repeat_finished_scores_nothing_but_keeps_its_spend(self):
        # Three questions, two repeats, stopped in repeat 1: a one-question report at 100% would overstate it.
        lab_report, code, cli_report, _ = await self.run_both(MODEL, unfinished_replies, questions=QUESTIONS[:3],
                                                              repeats=2)
        self.assertIsNone(lab_report)
        self.assertIsNone(cli_report)
        self.assertEqual(code, 1)
        self.assertEqual((self.lab_run["state"], self.lab_run["progress"]["done"]), ("stopped", 2))
        self.assertGreater(self.lab_run["spentUsd"], 0)
        self.assertTrue(any(line.startswith("No repeat finished, so nothing was scored and no report was written. "
                                            "Spent about $0.0") for line in self.said), self.said)

    async def test_a_quick_checked_agents_own_model_call_list_is_ignored_and_counted_at_its_ceiling(self):
        # #986: a Quick Check target may be any project agent, which could list cheaper models than it used, so its
        # list isn't trusted: the answer names no model. Its tokens still bound its cost, so both count that ceiling
        # against the cap and go on (#985), and say the cost as "at most".
        lab_report, code, cli_report, _ = await self.run_both("model-router", breakdown_replies,
                                                              questions=QUESTIONS[:2])
        self.assertEqual(code, 0)
        prices = datasets.load_json(datasets.PRICES_PATH)
        ceiling = 2 * max(pricing.call_cost(prices, model, 2200, 0, 160, routed=True)
                          for model in pricing.ceiling_models(prices))
        # #990: a bound is shown rounded up, never to the nearest.
        shown = pricing.round_up(ceiling, 4)
        self.assertGreater(shown, round(ceiling, 4))
        for report in (lab_report, cli_report):
            result = report["results"][0]
            self.assertEqual(result["case_count"], 2)
            self.assertEqual([item["cost_usd"] for item in result["case_measurements"]], [None, None])
            self.assertFalse(result["router_picks"])
            self.assertIn(f"Spent at most ${shown:,.4f} at list prices.", " ".join(report["notes"]))
            self.assertIn(pricing.CEILING_ASSUMPTION, " ".join(report["notes"]))
        self.assertIsNone(self.lab_run["stopReason"])
        self.assertEqual((self.lab_run["unknownCostQuestions"], self.cli_tally.unknown_count), (2, 2))
        self.assertEqual(self.lab_run["costAtMostUsd"], pricing.round_up(ceiling, 6))
        self.assertAlmostEqual(self.cli_tally.at_most, ceiling, 9)
        self.assertIn(f"cost at most ${shown:,.4f}", self.headline)
        self.assertTrue(any(line.startswith(f"Spent at most ${shown:,.4f} at list prices.") for line in self.said))

    async def test_a_ceiling_plus_the_next_reservation_is_admitted_only_within_the_cap(self):
        # #990: after an answer counted at its ceiling, the next question is sent only when that ceiling plus the next
        # question's reservation fits under the cap, the same on both. Exactly at the cap it fits.
        prices = datasets.load_json(datasets.PRICES_PATH)
        unnamed = {"input_tokens": 3000, "cached_tokens": 0, "output_tokens": 6000, "reported_model": None}
        named = {"input_tokens": 1200, "cached_tokens": 0, "output_tokens": 100, "reported_model": "gpt-5-mini"}
        first_ceiling = pricing.call_cost_at_most(prices, "model-router", unnamed, require_reported_model=True)
        exact = pricing.call_cost(prices, "gpt-5-mini", 1200, 0, 100, routed=True)
        reservation = lab_tests.lab.estimate(prices, "model-router", 1, False, foundry=True)["usdAtMost"]
        self.assertEqual(load_quick().worst_case(prices, "model-router", 1, False)["usdAtMost"], reservation)
        self.assertGreater(first_ceiling, reservation)  # so the two-question preflight fits under either cap

        def script():
            return [("completed", "Open 9am", [dict(unnamed)], None), ("completed", "Open 9am", [dict(named)], None)]

        boundary = first_ceiling + reservation
        for name, cap, asked in (("just below", boundary - 1e-9, 1), ("exactly at", boundary, 2)):
            with self.subTest(name):
                (Path(self.folder.name) / "cli" / "report.json").unlink(missing_ok=True)
                lab_report, code, cli_report, _ = await self.run_both("model-router", script,
                                                                      questions=QUESTIONS[:2], cap=cap)
                for report in (lab_report, cli_report):
                    self.assertEqual(report["results"][0]["case_count"], asked)
                self.assertEqual(self.lab_run["progress"]["done"], asked)
                self.assertEqual(len(self.cli_tally.attempts), asked)
                if asked == 1:
                    self.assertEqual(self.lab_run["stopReason"], "cost_cap")
                    self.assertEqual(code, 1)
                    self.assertAlmostEqual(self.cli_tally.at_most, first_ceiling, 12)
                else:
                    self.assertIsNone(self.lab_run["stopReason"])
                    self.assertEqual(code, 0)
                    self.assertAlmostEqual(self.cli_tally.at_most, first_ceiling + exact, 12)
                    self.assertEqual(self.lab_run["costAtMostUsd"], pricing.round_up(first_ceiling + exact, 6))

    async def test_an_answer_whose_cost_cant_be_bounded_stops_both(self):
        # A model with no list price, or an answer with no token counts, has no ceiling: the cap can't hold.
        def unbounded(usage):
            return lambda: [("completed", "Open 9AM to 5pm", [usage], None),
                            ("completed", "Never asked", [{"input_tokens": 10, "cached_tokens": 0, "output_tokens": 5,
                                                           "reported_model": "gpt-5-mini"}], None)]

        for name, usage in (("unpriced model", {"input_tokens": 1200, "cached_tokens": 0, "output_tokens": 100,
                                                "reported_model": "made-up-model"}),
                            ("no token counts", {"input_tokens": None, "cached_tokens": None, "output_tokens": None,
                                                 "reported_model": "gpt-5-mini"})):
            with self.subTest(name):
                (Path(self.folder.name) / "cli" / "report.json").unlink(missing_ok=True)
                lab_report, code, cli_report, _ = await self.run_both("model-router", unbounded(usage),
                                                                      questions=QUESTIONS[:2])
                self.assertEqual(code, 1)
                for report in (lab_report, cli_report):
                    self.assertEqual(report["results"][0]["case_count"], 1)
                    self.assertFalse(any("at most" in note for note in report["notes"]))
                self.assertEqual(self.lab_run["stopReason"], "unpriced_usage")
                self.assertIsNone(self.lab_run["costAtMostUsd"])
                self.assertIsNone(self.cli_tally.at_most)

    async def test_a_router_records_which_model_answered_and_prices_it_with_the_router_fee(self):
        lab_report, code, cli_report, output = await self.run_both("model-router", routed_replies, cap=10.0)
        # The reply that named only the router can't be priced, but its tokens bound it, so the run goes on (#985).
        self.assertEqual(code, 0)
        for report in (lab_report, cli_report):
            result = report["results"][0]
            self.assertEqual(result["router_picks"], {"gpt-5-mini": 3, "gpt-5.4-nano": 1})
            self.assertEqual(report["provenance"]["models_reported"],
                             {"foundry-quick-check": ["gpt-5-mini", "gpt-5.4-nano"]})
            self.assertIn("Answered by: gpt-5-mini (3 of 5), gpt-5.4-nano (1 of 5), not reported (1 of 5).",
                          report["notes"])
            self.assertEqual(result["case_count"], 5)
            # The answering model's rate plus the router's per-input-token fee; unknown when no model was reported.
            prices = datasets.load_json(datasets.PRICES_PATH)
            costs = [item["cost_usd"] for item in result["case_measurements"]]
            self.assertAlmostEqual(costs[0], pricing.call_cost(prices, "gpt-5-mini", 1200, 0, 100, routed=True), 6)
            self.assertAlmostEqual(costs[1], pricing.call_cost(prices, "gpt-5.4-nano", 1200, 0, 100, routed=True), 6)
            self.assertIsNone(costs[3])
        self.assertEqual(lab_report["results"][0]["router_picks"], cli_report["results"][0]["router_picks"])
        # The reply that named only the router counts against the cap at the dearest model in the price list plus the
        # fee, from its own tokens, the same on both (the deployment's model list is unknown).
        dearest = max(pricing.call_cost(prices, model, 1200, 0, 100, routed=True)
                      for model in pricing.ceiling_models(prices))
        self.assertEqual((self.lab_run["unknownCostQuestions"], self.cli_tally.unknown_count), (1, 1))
        self.assertEqual(self.lab_run["unknownCostEstimateUsd"], pricing.round_up(dearest, 6))
        self.assertAlmostEqual(self.cli_tally.unknown_worst, dearest, 9)
        self.assertEqual(cli_report["notes"][1:], lab_report["notes"][1:])
        saved = output.read_text(encoding="utf-8")
        for text in ("Open 9AM", "30 days", "sign-in page", "Canada", "Never asked"):
            self.assertNotIn(text, saved)
            self.assertNotIn(text, json.dumps(lab_report))
