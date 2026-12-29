"""Exercise the CLI against a fake service across real process interruptions."""
import contextlib
import copy
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import experiment_report as er
import experiments
import experiments_run as runner
import library_runs as lr
from tests.test_experiments import ENDPOINT, HERE, LIVE_EXPERIMENT, ExperimentEvals, FakeClock, ModelFoundry, quiet

CHILD = """
import contextlib
import os
import sys

from tests.test_experiments import ENDPOINT, ExperimentEvals, FakeClock, ModelFoundry
import experiments
import experiments_run as runner

clock = FakeClock()
foundry = ModelFoundry(clock)
boundary = sys.argv[1]
original = runner.Checkpoint.save

def save(self, tally):
    original(self, tally)
    if boundary == "between":
        os._exit(73)

async def send(options):
    result = await foundry.send(options)
    if boundary == "in-flight" and sum(map(len, active.progress.get("runs", {}).values())) == 1:
        os._exit(73)
    return result

class InterruptedJudge(ExperimentEvals):
    def retrieve(self, **options):
        os._exit(73)

@contextlib.contextmanager
def open_client(_):
    yield (send, InterruptedJudge(statuses=("completed",))) if boundary == "judge" else send

@contextlib.contextmanager
def open_checkpoint(*args, **kwargs):
    global active
    with original_open(*args, **kwargs) as active:
        yield active

runner.Checkpoint.save = save
original_open = runner.open_checkpoint
runner.open_checkpoint = open_checkpoint
sys.exit(experiments.main(sys.argv[2:], open_client=open_client, clock=clock, sleep=clock.sleep,
                          environ={experiments.library_runs.ENV_ENDPOINT: ENDPOINT}))
"""


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        directory = Path(temp.name)
        self.definition = directory / "experiment.json"
        self.output = directory / "report.json"
        self.db = directory / "progress.sqlite3"
        self.definition.write_text(json.dumps(LIVE_EXPERIMENT), encoding="utf-8")
        self.args = ["run", str(self.definition), "--live", "--model-revision", "verified-v1",
                     "--max-cost-usd", "5", "--output", str(self.output), "--checkpoint", str(self.db)]
        patcher = mock.patch.object(runner, "PARTIAL_DIR", directory)
        patcher.start()
        self.addCleanup(patcher.stop)

    def interrupt(self, boundary="between"):
        process = subprocess.run([sys.executable, "-c", CHILD, boundary, *self.args],
                                 cwd=HERE, capture_output=True, timeout=30, text=True, check=False)
        self.assertEqual(process.returncode, 73, process.stdout + process.stderr)
        self.assertFalse(self.output.exists())

    def read_checkpoint(self):
        with contextlib.closing(sqlite3.connect(self.db)) as db:
            identity, progress, pending = db.execute("SELECT identity, progress, pending FROM state").fetchone()
        return json.loads(identity), json.loads(progress), json.loads(pending) if pending else None

    def go(self, *flags, model=None, judge=None):
        clock = FakeClock()
        foundry = ModelFoundry(clock)
        if model:
            foundry.model = model

        @contextlib.contextmanager
        def open_client(endpoint):
            yield (foundry.send, judge) if judge else foundry.send

        code, text = quiet(experiments.main, self.args + list(flags), open_client=open_client,
                           clock=clock, sleep=clock.sleep, environ={lr.ENV_ENDPOINT: ENDPOINT})
        return code, text, foundry.calls

    def test_process_death_preserves_completed_case_and_prices_only_remaining_work(self):
        self.interrupt()
        identity, progress, pending = self.read_checkpoint()
        self.assertIsNone(pending)
        self.assertEqual(identity["model_revision"], "verified-v1")
        self.assertGreater(progress["spent"], 0)
        first, = progress["runs"]["plain"]
        self.assertNotIn("transcripts", progress)
        self.assertNotIn("turns", first)
        self.assertNotIn("text", first)
        experiment, _, cases, _ = experiments.prepare(self.definition)
        with runner.open_checkpoint(self.db, identity, resume=True) as checkpoint:
            tally = checkpoint.tally(None)
        _, _, _, estimate = runner.remaining_work(experiment, cases, experiments.load_prices(), tally)
        code, text, calls = self.go("--resume", "--max-cost-usd", str(estimate - tally.spent / 2))
        self.assertEqual(code, 2, text)
        self.assertIn("Recorded spend", text)
        self.assertEqual(calls, [])

        code, text, resumed = self.go("--resume")
        self.assertEqual(code, 0, text)
        report = er.load_report(self.output)
        _, saved, _ = self.read_checkpoint()
        self.assertEqual(saved["runs"]["plain"][0], first)
        self.assertEqual(sum(map(len, saved["runs"].values())), 8)
        self.assertTrue(resumed)
        self.assertGreater(saved["spent"], progress["spent"])
        self.assertEqual(len(report["results"]), 2)
        self.output.unlink()
        code, text, full = self.go("--checkpoint", str(self.db.with_name("fresh.sqlite3")))
        self.assertEqual(code, 0, text)
        self.assertEqual(resumed, full[progress["priced"]["plain"]:])
        self.assertEqual(er.load_report(self.output)["results"], report["results"])
        self.output.unlink()
        code, text, calls = self.go("--resume")
        self.assertEqual(code, 0, text)
        self.assertEqual(calls, [])
        self.assertEqual(er.load_report(self.output)["results"], report["results"])

    def test_a_resume_counts_the_ceilings_the_cap_already_counted(self):
        # #986: the checkpoint keeps what the cap counted for calls that named no model; a resume must too.
        self.interrupt()
        identity, _, _ = self.read_checkpoint()
        experiment, _, cases, _ = experiments.prepare(self.definition)
        prices = experiments.load_prices()
        with runner.open_checkpoint(self.db, identity, resume=True) as checkpoint:
            tally = checkpoint.tally(None)
            _, _, _, before = runner.remaining_work(experiment, cases, prices, tally)
            tally.unpriced_at_most = 5.0 - tally.spent
            checkpoint.save(tally)
            tally = checkpoint.tally(None)
        _, _, _, after = runner.remaining_work(experiment, cases, prices, tally)
        self.assertAlmostEqual(after - before, tally.unpriced_at_most, 9)
        code, text, calls = self.go("--resume")  # the cap is $5, and spend plus counted ceilings is $5
        self.assertEqual(code, 2, text)
        self.assertIn("the cap counted for calls that named no model", text)
        self.assertEqual(calls, [])

    def test_the_cap_is_checked_before_each_conversation_is_sent(self):
        tally = runner.Tally(1.0)
        tally.unpriced_at_most = 1.0
        policy = runner.ConfigRun.__new__(runner.ConfigRun)
        policy.tally, policy.config = tally, {"id": "plain"}
        with self.assertRaises(runner.Aborted):
            policy.before({"id": "case-1"}, 1)

    def test_in_flight_case_requires_reconciliation_and_is_never_replayed(self):
        self.interrupt("in-flight")
        _, before, pending = self.read_checkpoint()
        code, text, calls = self.go("--resume")
        self.assertEqual(code, 2, text)
        self.assertIn("--interrupted-cost-usd", text)
        self.assertEqual(calls, [])
        charge = 0.125
        code, text, _ = self.go("--resume", "--interrupted-cost-usd", str(charge), "--max-cost-usd", "0.12")
        self.assertEqual(code, 2, text)
        _, reconciled, marker = self.read_checkpoint()
        self.assertIsNone(marker)
        self.assertAlmostEqual(reconciled["spent"], before["spent"] + charge)
        skipped = reconciled["runs"]["plain"][1]
        self.assertEqual((skipped["case_id"], skipped["repeat"]), (pending["case_id"], pending["repeat"]))
        self.assertIn("without resending", skipped["failures"][0])
        self.assertEqual(skipped["outcome"], "error_incomplete")
        code, text, _ = self.go("--resume")
        self.assertEqual(code, 0, text)
        _, complete, _ = self.read_checkpoint()
        self.assertEqual(complete["runs"]["plain"][1], skipped)
        report = er.load_report(self.output)
        self.assertIn("reconciled", " ".join(report["notes"]))
        result = report["results"][0]
        self.assertEqual(result["outcome_counts"]["error_incomplete"], 1)
        self.assertAlmostEqual(result["pass_rate"]["mean"], result["outcome_counts"]["passed"] / 3, places=4)

    def test_changed_scorer_refuses_resume_and_compatible_checkout_is_recorded(self):
        self.interrupt()
        identity, original, _ = self.read_checkpoint()
        checkout = self.definition.parent / "checkout"
        router_source = "workbench/intent_router.py"
        for name in set(runner.SCORING_SOURCES) | {router_source}:
            target = checkout / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(runner.REPO_ROOT / name, target)
        with mock.patch.object(runner, "REPO_ROOT", checkout):
            self.assertEqual(runner.scoring_fingerprint(), identity["scoring_fingerprint"])
            source = checkout / router_source
            text = source.read_text(encoding="utf-8")
            changed = text.replace("Here's who can help in this Lab:", "Choose a specialist:")
            self.assertNotEqual(changed, text)
            source.write_text(changed, encoding="utf-8")
            code, text, calls = self.go("--resume")
        self.assertEqual(code, 2, text)
        self.assertIn("does not match: scoring_fingerprint", text)
        self.assertEqual(calls, [])
        self.assertEqual(self.read_checkpoint()[1], original)

        with mock.patch.object(er, "git_state", return_value=("b" * 40, False)):
            code, text, calls = self.go("--resume")
        self.assertEqual(code, 0, text)
        self.assertTrue(calls)
        provenance = er.load_report(self.output)["provenance"]
        self.assertEqual(provenance["scoring_fingerprint"], identity["scoring_fingerprint"])
        self.assertEqual(provenance["scoring_revisions"],
                         [*identity["scoring_revisions"], {"commit": "b" * 40, "dirty": False}])

    def test_identity_mismatches_refuse_before_calls(self):
        self.interrupt()
        for flags, label in [((), "already exists"), (("--resume", "--model-revision", "verified-v2"), "model_revision")]:
            with self.subTest(label=label):
                code, text, calls = self.go(*flags)
                self.assertEqual(code, 2, text)
                self.assertIn(label, text)
                self.assertEqual(calls, [])
        experiment, dataset, cases, plan = experiments.prepare(self.definition)
        changed = copy.deepcopy(cases)
        changed[0]["category"] = "changed"
        with mock.patch.object(experiments, "prepare", return_value=(experiment, dataset, changed, plan)):
            code, text, calls = self.go("--resume")
        self.assertEqual(code, 2, text)
        self.assertIn("does not match: dataset", text)
        self.assertEqual(calls, [])
        self.definition.write_text(json.dumps({**LIVE_EXPERIMENT, "repeats": 3}), encoding="utf-8")
        code, text, calls = self.go("--resume")
        self.assertEqual(code, 2, text)
        self.assertIn("does not match: configuration", text)
        self.assertEqual(calls, [])

    def test_interrupted_judge_batch_preserves_agent_results_without_replaying_answers(self):
        self.definition.write_text(json.dumps({**LIVE_EXPERIMENT, "judge": {"deployment": "gpt-5-mini"}}),
                                   encoding="utf-8")
        self.interrupt("judge")
        _, before, pending = self.read_checkpoint()
        self.assertEqual(pending["kind"], "judge")
        self.assertEqual(len(before["runs"]["plain"]), 4)
        judge = ExperimentEvals(statuses=("completed",))
        code, text, calls = self.go("--resume", "--interrupted-cost-usd", "0.025", judge=judge)
        self.assertEqual(code, 0, text)
        _, after, _ = self.read_checkpoint()
        self.assertEqual(after["runs"]["plain"], before["runs"]["plain"])
        self.assertEqual(len(judge.runs), 1)
        self.assertEqual(len(calls), after["priced"]["router"])
        report = er.load_report(self.output)
        self.assertIsNone(report["results"][0]["judge_score"])
        self.assertIsNotNone(report["results"][1]["judge_score"])
        self.assertIn("4 checkpointed answers", " ".join(report["notes"]))

    def test_reported_model_drift_invalidates_checkpoint_without_mixing_results(self):
        self.interrupt()
        code, text, _ = self.go("--resume", model="gpt-4.1-mini-2025-05-01")
        self.assertEqual(code, 1, text)
        self.assertIn("reported model changed", text)
        code, text, calls = self.go("--resume", "--interrupted-cost-usd", "0.01")
        self.assertEqual(code, 2, text)
        self.assertIn("cannot be resumed", text)
        self.assertEqual(calls, [])

    def test_shutdown_refusal_uses_configured_utc_cutoff_before_opening_client(self):
        now = datetime(2026, 12, 28, 23, 58, tzinfo=timezone.utc)
        with mock.patch.object(experiments, "datetime", wraps=datetime) as wall_clock:
            wall_clock.now.return_value = now
            code, text, calls = self.go("--shutdown-utc", "00:00", "--shutdown-policy", "refuse")
        self.assertEqual(code, 2, text)
        self.assertIn("2026-12-29 00:00 UTC", text)
        self.assertEqual(calls, [])
        self.assertFalse(self.db.exists())
