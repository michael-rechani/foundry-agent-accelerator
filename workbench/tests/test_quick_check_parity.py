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

import experiments_api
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
    return [("completed", "Open 9AM to 5pm", dict(usage), None),
            ("completed", "Returns within 14 days", dict(usage), None),
            ("completed", "  ", dict(usage), None),
            ("incomplete", "Partly: 1-2 weeks", dict(usage), "max_output_tokens"),
            ContentFilterBlocked()]


class FakeFoundry:
    def __init__(self):
        self.replies = replies()

    @contextlib.contextmanager
    def open(self, endpoint):
        yield self

    async def version(self, name, version):
        return {"version": version, "kind": "prompt", "model": MODEL, "uses_tools": False}

    async def ask(self, name, version, prompt):
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply


class QuickCheckParityTests(lab_tests.Harness):
    async def test_command_line_and_lab_score_the_same_replies_the_same(self):
        gateway = lab_tests.FoundryQuickCheckTests.gateway(self, MODEL)
        gateway.quick_check_agent.side_effect = replies()
        client = self.build(foundry_gateway=gateway)
        started = await self.start(client, "foundry:sample@2", "custom", customQuestions=QUESTIONS)
        self.assertEqual(started.status_code, 202, started.text)
        lab_report = (await self.finished(client, started.json()["runId"]))["report"]

        quick = load_quick()
        output = Path(self.folder.name) / "cli" / "report.json"
        args = argparse.Namespace(
            agent="sample", version="2", quick_questions=quick.QuestionList(), questions_file=None, model=None,
            live=True, max_cost_usd=1.0, endpoint=lab_tests.ENDPOINT, timeout=30.0, output=output, overwrite=False)
        args.quick_questions.items = [dict(item) for item in QUESTIONS]
        code = await asyncio.to_thread(quick.command_quick, args, open_client=FakeFoundry().open, environ={})
        self.assertEqual(code, 0)
        cli_report = json.loads(output.read_text(encoding="utf-8"))

        lab_result, cli_result = lab_report["results"][0], cli_report["results"][0]
        for key in ("config_id", "outcome_counts", "pass_rate", "category_pass_rates", "failed_cases",
                    "cost_per_100_conversations_usd", "case_count"):
            self.assertEqual(cli_result[key], lab_result[key], key)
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
