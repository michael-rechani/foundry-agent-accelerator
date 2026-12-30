import asyncio
import datetime
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

import evaluate_trends as trends
import experiments_api
import lab_evaluations as lab
from app import Settings
from log_capture import CapturedLabLogs
from telemetry import LabTelemetry
from tests.test_lab_evaluations import AGENT, ENDPOINT, HEADERS, MARKER, OTHER, QUESTION, reply
from usage_limits import UsageLimits

NOW = datetime.datetime(2030, 6, 15, 12, 0, tzinfo=datetime.timezone.utc)
WORKSPACE = "00000000-0000-0000-0000-000000000000"


def run_id(day, suffix="abcdef"):
    return f"lab-run-2030{day}120000-{suffix}"


def report(experiment_id, created_at, *, agent="document-intake", rate=0.8, p50=1.5, p95=4.0, cost=0.5,
           cases=5, failed=(), configs=("this-agent",), evidence="live_measured"):
    results = [{
        "config_id": config, "repeats": 1, "case_count": cases,
        "pass_rate": None if rate is None else {"mean": rate, "min": rate, "max": rate},
        "category_pass_rates": {}, "judge_score": None,
        "latency_s": None if p50 is None else {"p50": p50, "p95": p95, "first_reply_p50": None},
        "cold_start_s": None, "tokens": None, "cost_per_100_conversations_usd": cost,
        "failed_cases": [{"case_id": f"case-{n}", "category": "x", "repeat": 1, "reason": reason}
                         for n, reason in enumerate(failed)],
        "router_picks": None,
    } for config in configs]
    document = {
        "schema_version": 1, "experiment_id": experiment_id, "title": "A run", "created_at": created_at,
        "mode": "live", "notes": [], "dataset": {"id": "ref-set", "fingerprint": None, "case_count": cases, "categories": {}},
        "baseline_config_id": configs[0],
        "configs": [{"id": config, "label": config, "agent": agent, "model": "m", "router": None,
                     "reasoning_effort": None, "instructions_version": None, "tools": [], "snapshots": None,
                     "idle_timeout_minutes": None} for config in configs],
        "results": results, "comparisons": [], "limits": [],
    }
    if evidence is not None:
        document["evidence_class"] = evidence
        if evidence != "live_measured":
            document["mode"] = "recorded"
    return document


def write(folder, name, document):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(json.dumps(document), encoding="utf-8")


class FakeLogSource:
    def __init__(self, points=None, error=None):
        self.found, self.error, self.calls = points or [], error, 0

    def points(self, days):
        self.calls += 1
        if self.error:
            raise self.error
        return self.found


def logged(identifier, finished, *, agent="document-intake", rate=0.9):
    return trends.TrendPoint(identifier, trends.aware(finished), agent, "standard", "lab", 5, pass_rate=rate)


class Harness(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.lab_dir = Path(self.folder.name) / "lab"
        self.reference_dir = Path(self.folder.name) / "reference"

    def add_lab_run(self, identifier, created_at, *, agent=AGENT["id"], test_set="standard", cases=5,
                    planned=None, state="done", **numbers):
        write(self.lab_dir / "reports", f"{identifier}.json",
              report(identifier, created_at, agent="foundry-side-name", cases=cases, **numbers))
        write(self.lab_dir / "runs", f"{identifier}.json", {"runId": identifier, "agent": agent, "testSetId": test_set,
              "state": state, "progress": {"done": cases, "total": cases if planned is None else planned}})

    def build(self, *, trend_log=None, clock=NOW, include_partial=True):
        settings = Settings("private", ENDPOINT, ("testserver",), ("https://testserver",), lab_evaluations_enabled=True)

        async def nothing(*args):
            return None

        self.evaluations = lab.LabEvaluations(
            settings, list_agents=nothing, resolve_agent=nothing, turn=nothing, deployment_for=lambda agent: "m",
            uses_tools=lambda agent: False, limits=UsageLimits(200, 1000), directory=self.lab_dir,
            reference_directory=self.reference_dir, trend_log=trend_log)
        self.evaluations.trends_service.clock = lambda: clock
        application = FastAPI()

        @application.middleware("http")
        async def request_ids(request, call_next):
            request.state.request_id = "test-request"
            return await call_next(request)

        application.include_router(self.evaluations.router)
        # The page asks for runs that are not complete too; the API default leaves them out.
        client = AsyncClient(transport=ASGITransport(app=application), base_url="https://testserver", headers=HEADERS,
                             params={"include_partial": "true"} if include_partial else None)
        self.addAsyncCleanup(client.aclose)
        return client


class RouteTests(Harness):
    async def test_nothing_saved_is_an_empty_answer_from_the_lab(self):
        body = (await self.build().get("/api/evaluate/trends")).json()
        self.assertEqual(body, {"source": "lab", "telemetryStatus": "not_configured",
                                "asOf": "2030-06-15T12:00:00+00:00", "agents": [], "points": []})

    async def test_the_lab_header_is_required(self):
        response = await self.build().get("/api/evaluate/trends", headers={"X-Workbench-Request": ""})
        self.assertEqual(response.status_code, 403)

    async def test_bad_parameters_are_refused_in_the_usual_error_shape(self):
        client = self.build()
        for params in ({"days": "0"}, {"days": "366"}, {"days": "-3"}, {"days": "abc"}, {"days": "1.5"}, {"days": ""},
                       {"agent": "x" * 129}, {"agent": "bad\nname"}):
            response = await client.get("/api/evaluate/trends", params=params)
            self.assertEqual(response.status_code, 400, params)
            self.assertEqual(response.json()["error"]["code"], "invalid")
            self.assertEqual(response.json()["request_id"], "test-request")
        for days in ("1", "365"):
            self.assertEqual((await client.get("/api/evaluate/trends", params={"days": days})).status_code, 200)

    async def test_points_are_oldest_first_and_carry_the_scorecard_numbers(self):
        self.add_lab_run(run_id("0613"), "2030-06-13T12:00:00+00:00", rate=0.6, p50=2.0, p95=5.5, cost=1.25,
                         failed=["blocked by the platform content filter; the agent did not answer", "broke a rule"])
        self.add_lab_run(run_id("0610", "000001"), "2030-06-10T12:00:00+00:00")
        write(self.reference_dir, "ref.json", report("ref-report", "2030-06-12T08:00:00", agent="document-intake-agent"))
        body = (await self.build().get("/api/evaluate/trends")).json()
        self.assertEqual([(p["runId"], p["origin"]) for p in body["points"]], [
            (run_id("0610", "000001"), "lab"), ("ref-report", "reference"), (run_id("0613"), "lab")])
        self.assertEqual(body["agents"], ["document-intake", "document-intake-agent"])
        newest = body["points"][2]
        self.assertEqual(newest, {
            "runId": run_id("0613"), "finishedAt": "2030-06-13T12:00:00+00:00", "agent": "document-intake",
            "testSet": "standard", "origin": "lab", "cases": 5, "passRate": 0.6, "typicalReplyMs": 2000.0,
            "slowReplyMs": 5500.0, "costPer100": 1.25, "blocked": 1,
            "plannedCases": 5, "completion": "complete", "hasReport": True,
            # A Lab report without outcome counts is from before errors were counted apart.
            "errored": None, "scoring": "legacy", "scoringMode": "standard", "inconclusive": False,
            # A legacy Lab report has no outcome counts, so its answers can't be counted.
            "model": "m", "instructionsVersion": None, "datasetFingerprint": None, "variant": None, "scored": None, "passed": None})
        self.assertEqual(body["points"][1]["testSet"], "ref-set")
        # A reference report without counts stopped on any error, so every run was scored.
        self.assertEqual((body["points"][1]["scored"], body["points"][1]["passed"]), (5, 4))
        self.assertEqual(body["points"][1]["finishedAt"], "2030-06-12T08:00:00+00:00")

    async def test_runs_not_known_to_be_complete_are_left_out_unless_asked_for(self):
        self.add_lab_run(run_id("0613"), "2030-06-13T12:00:00+00:00")
        self.add_lab_run(run_id("0614"), "2030-06-14T12:00:00+00:00", cases=2, planned=5, state="stopped")
        client = self.build(include_partial=False)
        self.assertEqual([p["runId"] for p in (await client.get("/api/evaluate/trends")).json()["points"]],
                         [run_id("0613")])
        both = (await client.get("/api/evaluate/trends", params={"include_partial": "true"})).json()["points"]
        self.assertEqual([p["completion"] for p in both], ["complete", "partial"])
        self.assertEqual((await client.get("/api/evaluate/trends", params={"include_partial": "yes"})).status_code, 400)

    async def test_missing_measurements_are_null_not_filled_in(self):
        self.add_lab_run(run_id("0613"), "2030-06-13T12:00:00+00:00", rate=None, p50=None, cost=None)
        point = (await self.build().get("/api/evaluate/trends")).json()["points"][0]
        self.assertEqual((point["passRate"], point["typicalReplyMs"], point["slowReplyMs"], point["costPer100"]),
                         (None, None, None, None))
        self.assertEqual((point["cases"], point["blocked"]), (5, 0))

    async def test_legacy_custom_runs_with_the_same_fingerprint_stay_separate(self):
        first, second = run_id("0613"), run_id("0614")
        for identifier in (first, second):
            saved = report(identifier, "2030-06-14T12:00:00+00:00")
            saved["dataset"].update(id="lab-custom-document-intake", fingerprint="a" * 16)
            write(self.lab_dir / "reports", f"{identifier}.json", saved)
        points = (await self.build().get("/api/evaluate/trends")).json()["points"]
        self.assertEqual({p["runId"]: p["testSet"] for p in points}, {
            first: "custom-20300613120000-abcdef", second: "custom-20300614120000-abcdef",
        })
        self.assertFalse(any(point["hasReport"] for point in points))

    async def test_days_and_agent_filter_the_points_but_not_the_agent_list(self):
        self.add_lab_run(run_id("0614"), "2030-06-14T12:00:00+00:00")
        self.add_lab_run(run_id("0601", "000002"), "2030-06-01T12:00:00+00:00")
        self.add_lab_run(run_id("0613", "000003"), "2030-06-13T12:00:00+00:00", agent="other-agent")
        client = self.build()
        week = (await client.get("/api/evaluate/trends", params={"days": "7"})).json()
        self.assertEqual([p["runId"] for p in week["points"]], [run_id("0613", "000003"), run_id("0614")])
        one = (await client.get("/api/evaluate/trends", params={"days": "7", "agent": "other-agent"})).json()
        self.assertEqual([p["runId"] for p in one["points"]], [run_id("0613", "000003")])
        self.assertEqual(one["agents"], ["document-intake", "other-agent"])
        self.assertEqual((await client.get("/api/evaluate/trends", params={"agent": "nobody"})).json()["points"], [])
        self.assertEqual(len((await client.get("/api/evaluate/trends")).json()["points"]), 3)

    async def test_a_reference_report_with_several_setups_gives_one_point_each(self):
        write(self.reference_dir, "ref.json", report("ref-report", "2030-06-12T08:00:00+00:00", configs=("a", "b")))
        body = (await self.build().get("/api/evaluate/trends")).json()
        self.assertEqual([p["runId"] for p in body["points"]], ["ref-report:a", "ref-report:b"])

    async def test_a_command_line_report_is_a_cli_point_whose_completion_is_unknown(self):
        cli = report("cli-report", "2030-06-12T08:00:00+00:00", evidence="live_measured")
        cli["provenance"] = {"runner": experiments_api.CLI_RUNNER}
        write(self.reference_dir, "cli.json", cli)
        point = (await self.build().get("/api/evaluate/trends")).json()["points"][0]
        self.assertEqual((point["origin"], point["hasReport"]), ("cli", True))
        # The report doesn't record how many questions were planned, so a stopped run can't pass as complete.
        self.assertEqual((point["completion"], point["plannedCases"]), ("unknown", None))
        complete_only = await self.build(include_partial=False).get("/api/evaluate/trends")
        self.assertEqual(complete_only.json()["points"], [])

    async def test_a_command_line_report_with_its_plan_is_complete_only_when_it_asked_all_of_it(self):
        def cli(name, asked, planned, planned_repeats=None, repeats=1):
            document = report(name, "2030-06-12T08:00:00+00:00", cases=asked)
            document["provenance"] = {"runner": experiments_api.CLI_RUNNER}
            document["dataset"]["planned_case_count"] = planned
            document["results"][0]["repeats"] = repeats
            if planned_repeats is not None:
                document["dataset"]["planned_repeats"] = planned_repeats
            write(self.reference_dir, f"{name}.json", document)

        cli("finished", 5, 5, 1)
        cli("stopped", 3, 5, 1)
        cli("short-repeats", 5, 5, planned_repeats=3, repeats=2)
        cli("no-repeat-field", 5, 5)
        points = {p["runId"]: (p["completion"], p["plannedCases"])
                  for p in (await self.build().get("/api/evaluate/trends")).json()["points"]}
        self.assertEqual(points, {"finished": ("complete", 5), "stopped": ("partial", 5),
                                  "short-repeats": ("partial", 5), "no-repeat-field": ("complete", 5)})
        complete_only = (await self.build(include_partial=False).get("/api/evaluate/trends")).json()["points"]
        self.assertEqual(sorted(p["runId"] for p in complete_only), ["finished", "no-repeat-field"])

    async def test_an_unreadable_report_is_left_out(self):
        self.add_lab_run(run_id("0613"), "2030-06-13T12:00:00+00:00")
        (self.lab_dir / "reports" / "lab-run-20300612120000-badbad.json").write_text("{not json", encoding="utf-8")
        body = (await self.build().get("/api/evaluate/trends")).json()
        self.assertEqual(len(body["points"]), 1)

    async def test_only_reference_reports_with_measured_evidence_are_plotted(self):
        for name, evidence in (("live", "live_measured"), ("recorded", "recorded_from_live"),
                               ("copied", "transcribed"), ("made-up", "illustrative"), ("unsaid", None)):
            write(self.reference_dir, f"{name}.json", report(name, "2030-06-12T08:00:00+00:00", evidence=evidence))
        self.add_lab_run(run_id("0613"), "2030-06-13T12:00:00+00:00")
        legacy = report(run_id("0614"), "2030-06-14T12:00:00+00:00", evidence=None)
        write(self.lab_dir / "reports", f"{run_id('0614')}.json", legacy)
        points = (await self.build().get("/api/evaluate/trends")).json()["points"]
        self.assertEqual(sorted(p["runId"] for p in points), sorted(["live", "recorded", run_id("0613"), run_id("0614")]))


class CommittedReportTests(unittest.TestCase):
    def test_blocked_counts_come_from_typed_outcomes_when_a_report_has_them(self):
        typed = report("typed", "2030-06-12T08:00:00+00:00", cases=5, rate=0.6,
                       failed=["reworded filter message", "broke a rule"])
        result = typed["results"][0]
        result["failed_cases"][0]["outcome"] = "blocked_content_filter"
        result["outcome_counts"] = {"passed": 3, "failed_check": 1, "blocked_content_filter": 1, "unanswered": 0,
                                    "error_timeout": 0, "error_incomplete": 0, "error_unreachable": 0}
        self.assertEqual(trends.points_from_report(lab.validate_report(typed), "lab")[0].blocked, 1)
        legacy = report("legacy", "2030-06-12T08:00:00+00:00", failed=[lab.BLOCKED_REASON, "broke a rule"])
        self.assertEqual(trends.points_from_report(lab.validate_report(legacy), "lab")[0].blocked, 1)

    @staticmethod
    def timed_out(experiment_id, cases, errors):
        """A Lab report where every answer passed and `errors` questions timed out."""
        document = report(experiment_id, "2030-06-12T08:00:00+00:00", cases=cases, rate=1.0,
                          failed=["the agent did not answer in time"] * errors)
        result = document["results"][0]
        for case in result["failed_cases"]:
            case["outcome"] = "error_timeout"
        result["outcome_counts"] = {"passed": cases - errors, "failed_check": 0, "blocked_content_filter": 0,
                                    "unanswered": 0, "error_timeout": errors, "error_incomplete": 0,
                                    "error_unreachable": 0}
        return lab.validate_report(document)

    def test_an_every_other_timeout_run_is_inconclusive_not_a_perfect_score(self):
        point = trends.points_from_report(self.timed_out("flaky", 10, 5), "lab")[0]
        self.assertEqual((point.pass_rate, point.errored, point.scoring, point.inconclusive), (1.0, 5, "current", True))
        self.assertEqual(point.as_json()["errored"], 5)
        steady = trends.points_from_report(self.timed_out("steady", 10, 1), "lab")[0]
        self.assertEqual((steady.errored, steady.inconclusive), (1, False))

    def test_quick_check_trend_matches_the_report_denominator_and_reliability(self):
        document = report("quick", "2030-06-12T08:00:00+00:00", cases=10, rate=1.0,
                          failed=["blocked by the filter"] * 5 + ["timed out"])
        result = document["results"][0]
        result["scoring_mode"] = "quick_check"
        result["outcome_counts"] = {"passed": 4, "failed_check": 0, "blocked_content_filter": 5, "unanswered": 0,
                                    "error_timeout": 1, "error_incomplete": 0, "error_unreachable": 0}
        for failure, outcome in zip(result["failed_cases"], ["blocked_content_filter"] * 5 + ["error_timeout"],
                                    strict=True):
            failure["outcome"] = outcome
        point, = trends.points_from_report(lab.validate_report(document), "lab")
        self.assertEqual((point.passed, point.scored, point.pass_rate), (4, 4, 1.0))
        self.assertEqual((point.blocked, point.errored, point.inconclusive), (5, 1, True))

    def test_a_lab_report_without_outcome_counts_uses_the_legacy_definition(self):
        old = lab.validate_report(report("old", "2030-06-12T08:00:00+00:00", failed=["broke a rule"]))
        self.assertEqual([(p.errored, p.scoring) for p in trends.points_from_report(old, "lab")], [(None, "legacy")])
        # Offline experiments stop on an error, so a reference report has none and needs no other definition.
        self.assertEqual([(p.errored, p.scoring) for p in trends.points_from_report(old, "reference")],
                         [(0, "current")])

    def test_a_logged_event_without_an_error_count_is_legacy(self):
        row = {"RunId": run_id("0614"), "Agent": "document-intake", "TestSet": "standard", "Cases": 5,
               "FinishedAt": "2030-06-14T09:30:00Z", "Outcome": "done"}
        self.assertEqual(trends.logged_point(row).scoring, "legacy")
        counted = trends.logged_point({**row, "Errored": 3, "Inconclusive": True})
        self.assertEqual((counted.errored, counted.scoring, counted.inconclusive), (3, "current", True))

    def test_runs_of_one_saved_suite_version_share_a_test_set_in_both_paths(self):
        suite = "suite-" + "ab" * 16 + "-v3"
        row = {"Agent": "document-intake", "Cases": 5, "FinishedAt": "2030-06-14T09:30:00Z", "Outcome": "done"}
        logged = [trends.logged_point({**row, "RunId": run_id(day), "TestSet": test_set})
                  for day, test_set in (("0613", suite), ("0614", suite), ("0615", "custom"))]
        self.assertEqual([point.test_set for point in logged], [suite, suite, "custom-20300615120000-abcdef"])
        source = trends.ReportTrendSource(None, "lab", entries=lambda: [
            (dict(report(run_id(day), "2030-06-14T12:00:00+00:00"), dataset=dataset),
             {"agent": "document-intake", "test_set": "custom", "outcome": "done"})
            for day, dataset in (("0613", {"id": suite, "fingerprint": "a" * 16, "case_count": 5, "categories": {}}),
                                 ("0614", {"id": suite, "fingerprint": "a" * 16, "case_count": 5, "categories": {}}),
                                 ("0615", {"id": f"lab-custom-{run_id('0615')}", "fingerprint": None,
                                           "case_count": 5, "categories": {}}))])
        self.assertEqual([point.test_set for point in source.points(30)],
                         [suite, suite, "custom-20300615120000-abcdef"])

    def test_the_committed_sample_and_transcribed_reports_give_no_trend_points(self):
        folder = Path(__file__).resolve().parents[1] / "experiment_reports"
        plotted = {}
        for path in sorted(folder.glob("*.json")):
            checked = lab.validate_report(json.loads(path.read_text(encoding="utf-8")))
            plotted[path.stem] = (checked["evidence_class"], bool(trends.points_from_report(checked, "reference")))
        self.assertEqual(plotted["sample-router-vs-fixed"], ("illustrative", False))
        self.assertEqual(plotted["hosted-router-pin-706"], ("transcribed", False))
        for name, (evidence, has_points) in plotted.items():
            self.assertEqual(has_points, evidence not in trends.UNMEASURED_EVIDENCE, name)


class SetupAndCountTests(unittest.TestCase):
    """Slice 5: a point names the setup it measured and the answers behind its pass rate."""

    def test_outcome_counts_give_the_exact_answers_behind_the_pass_rate(self):
        document = report("r", "2030-06-13T12:00:00+00:00", rate=0.75, cases=5)
        document["results"][0]["outcome_counts"] = {
            "passed": 3, "failed_check": 1, "blocked_content_filter": 0, "unanswered": 0,
            "error_timeout": 1, "error_incomplete": 0, "error_unreachable": 0}
        point = trends.points_from_report(document, "lab")[0]
        # The timeout is not in the pass rate, so 4 answers were scored.
        self.assertEqual((point.scored, point.passed, point.errored), (4, 3, 1))

    def test_a_reference_report_without_counts_gives_whole_passes_or_none(self):
        point = trends.points_from_report(report("r", "2030-06-13T12:00:00+00:00", rate=0.8, cases=5), "reference")[0]
        self.assertEqual((point.scored, point.passed), (5, 4))
        odd = trends.points_from_report(report("r", "2030-06-13T12:00:00+00:00", rate=0.7123, cases=5), "reference")[0]
        self.assertEqual((odd.scored, odd.passed), (None, None))

    def test_each_config_of_a_report_names_its_own_model_instructions_and_questions(self):
        document = report("r", "2030-06-13T12:00:00+00:00", configs=("router", "mini"))
        document["dataset"]["fingerprint"] = "f" * 16
        document["configs"][0].update(model="model-router", instructions_version="sha256:aaaaaaaaaaaa")
        document["configs"][1]["model"] = "unknown"
        first, second = trends.points_from_report(document, "reference")
        self.assertEqual((first.model, first.instructions_version, first.dataset_fingerprint),
                         ("model-router", "sha256:aaaaaaaaaaaa", "f" * 16))
        self.assertEqual((second.model, second.instructions_version), (None, None))

    def test_router_profiles_and_reasoning_effort_are_separate_setups(self):
        folder = Path(__file__).resolve().parents[2] / "evaluations" / "experiments" / "reports"
        pinned = lab.validate_report(json.loads(
            (folder / "router-pin-706-customer-support-escalation.json").read_text(encoding="utf-8")))
        points = trends.points_from_report(pinned, "reference")
        self.assertEqual(len(points), 6)
        self.assertEqual(points[0].variant, None)  # router-default sets no profile
        self.assertEqual(points[1].variant, "router pin:gpt-4.1")
        keys = {(p.model, p.variant, p.instructions_version, p.dataset_fingerprint) for p in points}
        self.assertEqual(len(keys), 6)
        self.assertEqual(points[1].as_json()["variant"], "router pin:gpt-4.1")
        config = {"model": "gpt-5.4", "router": {"mode": "cost", "profile": None}, "reasoning_effort": "high"}
        self.assertEqual(trends.config_variant(config), "router cost, high reasoning")
        self.assertIsNone(trends.config_variant({"model": "gpt-5.4", "router": None, "reasoning_effort": None}))

    def test_a_reference_result_with_no_pass_rate_mean_gives_no_counts_and_does_not_break_trends(self):
        document = report("r", "2030-06-13T12:00:00+00:00", rate=0.8, cases=5)
        result = document["results"][0]
        result["pass_rate"]["mean"] = None
        self.assertEqual(trends.answer_counts(result, "reference"), {})
        self.assertEqual(trends.answer_counts({**result, "pass_rate": {"mean": 0.8}, "case_count": 0}, "reference"), {})
        point = trends.points_from_report(document, "reference")[0]
        self.assertEqual((point.scored, point.passed), (None, None))

    def test_logged_setup_and_counts_are_read_only_when_well_formed(self):
        row = {"RunId": run_id("0614"), "Agent": "document-intake", "TestSet": "standard", "Cases": 5,
               "FinishedAt": "2030-06-14T09:30:00Z", "Outcome": "done", "Errored": 0, "Scored": 5, "Passed": 4,
               "Model": "gpt-5.4", "InstructionsVersion": "sha256:0123456789ab", "DatasetFingerprint": "a" * 16}
        point = trends.logged_point(row)
        self.assertEqual((point.scored, point.passed, point.model, point.instructions_version, point.dataset_fingerprint),
                         (5, 4, "gpt-5.4", "sha256:0123456789ab", "a" * 16))
        bad = trends.logged_point({**row, "Passed": 6, "Model": "bad model!", "InstructionsVersion": "x"})
        self.assertEqual((bad.scored, bad.passed, bad.model, bad.instructions_version), (None, None, None, None))
        # The scoring mode is read only when it is one the Lab writes; older events don't say.
        self.assertIsNone(point.scoring_mode)
        for logged, read in (("quick_check", "quick_check"), ("standard", "standard"), ("other", None)):
            self.assertEqual(trends.logged_point({**row, "ScoringMode": logged}).scoring_mode, read)

    def test_a_lab_report_fingerprints_the_instructions_that_answered(self):
        self.assertRegex(lab.instructions_version({"instructions": "Answer briefly."}), r"\Asha256:[0-9a-f]{12}\Z")
        self.assertNotEqual(lab.instructions_version({"instructions": "Answer briefly."}),
                            lab.instructions_version({"instructions": "Answer at length."}))
        self.assertIsNone(lab.instructions_version({"foundry": True, "version": "3"}))


class MergeTests(Harness):
    async def test_saved_and_logged_partial_runs_retain_counts_but_only_saved_runs_have_reports(self):
        stored, log_only = run_id("0613"), run_id("0614")
        self.add_lab_run(stored, "2030-06-13T12:00:00Z", cases=1, planned=5, state="stopped", rate=1.0)
        event = {"Agent": "document-intake", "TestSet": "standard", "Cases": 1, "PlannedCases": 5,
                 "Outcome": "stopped", "PassRate": 1.0, "FinishedAt": "2030-06-14T12:00:00Z"}
        source = FakeLogSource([trends.logged_point({**event, "RunId": identifier}) for identifier in (stored, log_only)])
        points = (await self.build(trend_log=source).get("/api/evaluate/trends")).json()["points"]
        self.assertEqual([(point["runId"], point["cases"], point["plannedCases"], point["completion"],
                           point["hasReport"]) for point in points],
                         [(stored, 1, 5, "partial", True), (log_only, 1, 5, "partial", False)])

    async def test_the_log_and_the_lab_are_merged_by_run_id(self):
        self.add_lab_run(run_id("0613"), "2030-06-13T12:00:00+00:00", rate=0.6)
        self.add_lab_run(run_id("0615", "000009"), "2030-06-15T11:59:00+00:00")
        source = FakeLogSource([
            logged(run_id("0613"), "2030-06-13T12:00:00+00:00", rate=0.99),
            logged(run_id("0611", "000004"), "2030-06-11T12:00:00+00:00", agent="older-agent")])
        body = (await self.build(trend_log=source).get("/api/evaluate/trends")).json()
        self.assertEqual(body["source"], "telemetry")
        self.assertEqual(body["telemetryStatus"], "connected")
        self.assertEqual([(p["runId"], p["passRate"]) for p in body["points"]], [
            (run_id("0611", "000004"), 0.9), (run_id("0613"), 0.6), (run_id("0615", "000009"), 0.8)])
        self.assertEqual(body["agents"], ["document-intake", "older-agent"])

    async def test_an_endpoint_logged_under_its_hash_joins_the_runs_the_lab_saved(self):
        saved, log_only = run_id("0613"), run_id("0611", "000004")
        self.add_lab_run(saved, "2030-06-13T12:00:00+00:00", agent="endpoint:contoso-claims")
        source = FakeLogSource([logged(log_only, "2030-06-11T12:00:00+00:00",
                                       agent=trends.logged_agent_name("endpoint:contoso-claims"))])
        body = (await self.build(trend_log=source).get("/api/evaluate/trends")).json()
        self.assertEqual([point["runId"] for point in body["points"]], [log_only, saved])
        self.assertEqual(body["agents"], ["endpoint:contoso-claims"])

    async def test_a_failing_log_falls_back_to_the_lab_and_is_not_asked_again_at_once(self):
        self.add_lab_run(run_id("0613"), "2030-06-13T12:00:00+00:00")
        source = FakeLogSource(error=trends.TrendSourceUnavailable("the log query timed out"))
        client = self.build(trend_log=source)
        with self.assertLogs("uvicorn.error", level="WARNING"):
            body = (await client.get("/api/evaluate/trends")).json()
        self.assertEqual((body["source"], len(body["points"])), ("lab", 1))
        self.assertEqual(body["telemetryStatus"], "unavailable")
        await client.get("/api/evaluate/trends")
        self.assertEqual(source.calls, 1)

    async def test_the_workspace_setting_turns_the_reader_on_only_when_it_is_valid(self):
        self.assertIsNone(trends.log_source_from_env({}))
        with self.assertLogs("uvicorn.error", level="WARNING") as captured:
            self.assertIsNone(trends.log_source_from_env({trends.WORKSPACE_ENV: "not-a-workspace"}))
        self.assertNotIn("not-a-workspace", "".join(captured.output))
        self.assertEqual(trends.log_source_from_env({trends.WORKSPACE_ENV: f" {WORKSPACE} "}).workspace_id, WORKSPACE)


class FakeTable:
    def __init__(self, columns, rows):
        self.columns, self.rows = columns, rows


class FakeClient:
    def __init__(self, tables=None, error=None):
        self.tables, self.error, self.queries = tables or [], error, []

    def query_workspace(self, workspace_id, query, **options):
        self.queries.append((workspace_id, query, options))
        if self.error:
            raise self.error
        return type("Result", (), {"tables": self.tables})()


COLUMNS = ["RunId", "Agent", "TestSet", "Cases", "PassRate", "TypicalMs", "SlowMs", "CostPer100", "Blocked", "FinishedAt",
           "PlannedCases", "Outcome"]


class ReaderTests(unittest.TestCase):
    def test_rows_become_points_and_bad_rows_are_dropped(self):
        finished = datetime.datetime(2030, 6, 14, 9, 30, tzinfo=datetime.timezone.utc)
        client = FakeClient([FakeTable(COLUMNS, [
            [run_id("0614"), "document-intake", "standard", 5, 0.8, 1500.0, 4000.0, 0.5, 1, finished, 5, "done"],
            [run_id("0613", "000001"), "document-intake", "custom", 2, None, None, None, None, 0,
             "2030-06-13T08:00:00Z", None, "stopped"],
            ["not-a-run", "document-intake", "standard", 5, 0.8, 1, 1, 1, 0, finished],
            [run_id("0612", "000002"), "bad agent!", "standard", 5, 0.8, 1, 1, 1, 0, finished],
            [run_id("0611", "000003"), "document-intake", "standard", 5, 7.0, -1.0, float("nan"), 1, -2, finished],
            [run_id("0610", "000004"), "document-intake", "standard", 5, 0.8, 1, 1, 1, 0, None],
        ])])
        found = trends.LogAnalyticsTrendSource(WORKSPACE, client=client).points(30)
        self.assertEqual([point.run_id for point in found],
                         [run_id("0614"), run_id("0613", "000001"), run_id("0611", "000003")])
        self.assertEqual(found[0].as_json(), {
            "runId": run_id("0614"), "finishedAt": "2030-06-14T09:30:00+00:00", "agent": "document-intake",
            "testSet": "standard", "origin": "lab", "cases": 5, "passRate": 0.8, "typicalReplyMs": 1500.0,
            "slowReplyMs": 4000.0, "costPer100": 0.5, "blocked": 1,
            "plannedCases": 5, "completion": "complete", "hasReport": False,
            "errored": None, "scoring": "legacy", "scoringMode": None, "inconclusive": False,
            "model": None, "instructionsVersion": None, "datasetFingerprint": None, "variant": None, "scored": None, "passed": None})
        self.assertEqual(found[1].test_set, "custom-20300613120000-000001")
        self.assertEqual((found[1].completion, found[1].planned_cases), ("partial", None))
        self.assertEqual(found[2].completion, "unknown")
        self.assertEqual((found[1].pass_rate, found[1].typical_reply_ms, found[1].cost_per_100), (None, None, None))
        self.assertEqual((found[2].pass_rate, found[2].typical_reply_ms, found[2].slow_reply_ms, found[2].blocked),
                         (None, None, None, 0))
        workspace, query, options = client.queries[0]
        self.assertEqual((workspace, options["timespan"], options["server_timeout"]),
                         (WORKSPACE, datetime.timedelta(days=30), trends.LOG_TIMEOUT_SECONDS))
        self.assertIn(trends.EVENT_NAME, query)

    def test_a_failing_client_is_reported_without_its_message(self):
        client = FakeClient(error=RuntimeError("SECRET-DETAIL"))
        with self.assertRaises(trends.TrendSourceUnavailable) as caught:
            trends.LogAnalyticsTrendSource(WORKSPACE, client=client).points(30)
        self.assertNotIn("SECRET-DETAIL", str(caught.exception))

    def test_configured_component_scopes_the_query_and_accepts_a_fresh_workspace(self):
        component = f"/subscriptions/{WORKSPACE}/resourceGroups/rg-test/providers/Microsoft.Insights/components/appi"
        client = FakeClient()
        reader = trends.log_source_from_env({
            trends.WORKSPACE_ENV: WORKSPACE, trends.COMPONENT_ENV: component,
        }, client=client)
        self.assertEqual(reader.points(30), [])
        query = client.queries[0][1]
        self.assertIn("union isfuzzy=true", query)
        self.assertIn("AppDependencies, AppRequests", query)
        self.assertIn(f'| where _ResourceId =~ "{component}"', query)

    def test_malformed_component_never_falls_back_to_a_workspace_wide_query(self):
        with self.assertLogs("uvicorn.error", level="WARNING"):
            self.assertIsNone(trends.log_source_from_env({
                trends.WORKSPACE_ENV: WORKSPACE, trends.COMPONENT_ENV: 'unexpected"',
            }))

    def test_partial_query_is_unavailable_not_empty(self):
        client = Mock()
        client.query_workspace.return_value = Mock(partial_error=object(), partial_data=[])
        with self.assertRaisesRegex(trends.TrendSourceUnavailable, "incomplete"):
            trends.LogAnalyticsTrendSource(WORKSPACE, client=client).points(30)

    def test_a_missing_query_package_is_a_quiet_fallback(self):
        import sys

        with patch.dict(sys.modules, {"azure.monitor.query": None}):
            with self.assertRaises(trends.TrendSourceUnavailable):
                trends.LogAnalyticsTrendSource(WORKSPACE).points(30)


class SlowClient:
    def query_workspace(self, *args, **options):
        import time
        time.sleep(1)
        return type("Result", (), {"tables": []})()


class ReaderTimeoutTests(unittest.TestCase):
    def test_a_slow_query_gives_up(self):
        reader = trends.LogAnalyticsTrendSource(WORKSPACE, client=SlowClient(), timeout_seconds=-1.5)
        with self.assertRaises(trends.TrendSourceUnavailable):
            reader.points(1)


class EventTests(CapturedLabLogs, unittest.IsolatedAsyncioTestCase):
    """A finished run sends one metadata-only event, and only when telemetry is on."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.exporter = InMemorySpanExporter()
        self.reader = InMemoryMetricReader()
        self.telemetry = LabTelemetry.from_span_processor(SimpleSpanProcessor(self.exporter), metric_reader=self.reader)
        self.addCleanup(self.telemetry.shutdown)

    def evaluations(self, telemetry, turn):
        settings = Settings("private", ENDPOINT, ("testserver",), ("https://testserver",), lab_evaluations_enabled=True)

        async def resolve(identifier):
            return OTHER if identifier == OTHER["id"] else None

        async def agents():
            return [OTHER]

        return lab.LabEvaluations(
            settings, list_agents=agents, resolve_agent=resolve, turn=turn, deployment_for=lambda agent: "gpt-4.1-mini",
            uses_tools=lambda agent: False, limits=UsageLimits(200, 1000), directory=self.folder.name,
            reference_directory=Path(self.folder.name) / "none", telemetry=telemetry, sleep=lambda seconds: asyncio.sleep(0))

    async def run_to_the_end(self, telemetry, test_set="samples", **extra):
        async def turn(agent, prompt):
            return reply("an answer " + MARKER)

        service = self.evaluations(telemetry, turn)
        application = FastAPI()

        @application.middleware("http")
        async def request_ids(request, call_next):
            request.state.request_id = "r"
            return await call_next(request)

        application.include_router(service.router)
        async with AsyncClient(transport=ASGITransport(app=application), base_url="https://testserver",
                               headers=HEADERS) as client:
            started = await client.post("/api/evaluate/runs", json={"agent": OTHER["id"], "testSetId": test_set, **extra})
            identifier = started.json()["runId"]
            for _ in range(400):
                if (await client.get(f"/api/evaluate/runs/{identifier}")).json()["state"] not in ("queued", "running"):
                    break
                await asyncio.sleep(0.01)
        return identifier

    async def test_one_event_per_finished_run_with_ids_counts_and_timings_only(self):
        identifier = await self.run_to_the_end(self.telemetry)
        spans = [span for span in self.exporter.get_finished_spans() if span.name == "evaluate.run.completed"]
        self.assertEqual(len(spans), 1)
        attributes = dict(spans[0].attributes)
        self.assertEqual(attributes, {
            "evaluate.run.id": identifier, "gen_ai.agent.name": OTHER["id"], "evaluate.test_set.id": "samples",
            "evaluate.run.outcome": "done", "evaluate.cases": 1, "evaluate.cases.planned": 1, "evaluate.pass_rate": 1.0,
            "evaluate.reply.typical_ms": 1500.0, "evaluate.reply.slow_ms": 1500.0,
            "evaluate.cost_per_100_usd": attributes["evaluate.cost_per_100_usd"], "evaluate.blocked": 0,
            "evaluate.errored": 0, "evaluate.inconclusive": False, "evaluate.scored": 1, "evaluate.passed": 1,
            "gen_ai.request.model": "gpt-4.1-mini",
            "evaluate.dataset.fingerprint": attributes["evaluate.dataset.fingerprint"],
            "evaluate.scoring_mode": "standard",
            "evaluate.finished_at": attributes["evaluate.finished_at"]})
        self.assertRegex(attributes["evaluate.dataset.fingerprint"], r"\A[0-9a-f]{16}\Z")
        self.assertNotIn(MARKER, repr(spans[0].to_json()))

    async def test_a_custom_question_and_the_reply_never_reach_telemetry(self):
        other_question, expected_point = "A different private question", "A private expected point"
        first = await self.run_to_the_end(self.telemetry, test_set="custom", customQuestions=[QUESTION])
        second = await self.run_to_the_end(self.telemetry, test_set="custom", customQuestions=[
            {"question": other_question, "expectedPoint": expected_point},
        ])
        spans = self.exporter.get_finished_spans()
        data = self.reader.get_metrics_data()
        everything = "".join(span.to_json() for span in spans) + (data.to_json() if data else "")
        self.assertNotIn("an answer", everything)
        for identifier in (first, second):
            saved = (Path(self.folder.name) / "reports" / f"{identifier}.json").read_text(encoding="utf-8")
            dataset = json.loads(saved)["dataset"]
            self.assertEqual(dataset["id"], f"lab-custom-{identifier}")
            self.assertIsNone(dataset["fingerprint"])
            everything += saved
        for secret in (QUESTION, other_question, expected_point, MARKER):
            self.assertNotIn(secret, everything)
        self.assertEqual({span.attributes["evaluate.test_set.id"] for span in spans
                          if span.name == "evaluate.run.completed"}, {"custom"})

    async def test_metrics_use_only_agent_test_set_and_outcome_labels(self):
        await self.run_to_the_end(self.telemetry)
        metrics = {metric.name: metric for scope in self.reader.get_metrics_data().resource_metrics
                   for part in scope.scope_metrics for metric in part.metrics}
        self.assertEqual(set(metrics), {
            "evaluate.runs", "evaluate.reply.duration", "evaluate.cost.per_100_conversations",
            "evaluate.pass_rate", "evaluate.cases"})
        for metric in metrics.values():
            for point in metric.data.data_points:
                self.assertLessEqual(set(point.attributes), {
                    "gen_ai.agent.name", "evaluate.test_set.id", "evaluate.run.outcome", "evaluate.reply.kind",
                    "gen_ai.request.model"})
        self.assertEqual(metrics["evaluate.runs"].data.data_points[0].value, 1)

    async def test_azure_monitor_exports_the_run_as_a_dependency_with_its_properties(self):
        from azure.monitor.opentelemetry.exporter.export.trace._exporter import _convert_span_to_envelope

        identifier = await self.run_to_the_end(self.telemetry)
        span = next(span for span in self.exporter.get_finished_spans() if span.name == trends.EVENT_NAME)
        item = _convert_span_to_envelope(span)
        self.assertEqual(item.data.base_type, "RemoteDependencyData")
        self.assertEqual(item.data.base_data.name, trends.EVENT_NAME)
        fields = item.data.base_data.properties
        self.assertEqual(fields["evaluate.run.id"], identifier)
        self.assertEqual(fields["gen_ai.agent.name"], OTHER["id"])
        self.assertIsNotNone(trends.logged_point({
            "RunId": fields["evaluate.run.id"],
            "Agent": fields["gen_ai.agent.name"],
            "TestSet": fields["evaluate.test_set.id"],
            "FinishedAt": fields["evaluate.finished_at"],
        }))

    def recorded_agent(self, agent):
        """The agent name the log holds for a run, and the one Trends reads back from it (None when it refuses it)."""
        self.exporter.clear()
        self.telemetry.record_evaluation_run(
            run_id=run_id("0613"), agent=agent, test_set="standard", cases=1, pass_rate=1.0, typical_reply_ms=1.0,
            slow_reply_ms=1.0, cost_per_100=1.0, blocked=0, finished_at="2030-06-13T12:00:00Z", outcome="done")
        fields = self.exporter.get_finished_spans()[0].attributes
        point = trends.logged_point({
            "RunId": fields["evaluate.run.id"], "Agent": fields["gen_ai.agent.name"],
            "TestSet": fields["evaluate.test_set.id"], "FinishedAt": fields["evaluate.finished_at"]})
        return fields["gen_ai.agent.name"], point and point.agent

    def test_foundry_agents_and_endpoints_stay_apart_in_the_log_and_in_trends(self):
        longest = f"foundry:{'n' * 64}@{'1' * 55}"
        for agent in ("foundry:sample-travel@2", "foundry:sample-travel@3", longest):
            with self.subTest(agent=agent):
                self.assertEqual(self.recorded_agent(agent), (agent, agent))
        first, second = (self.recorded_agent(f"endpoint:{name}") for name in ("contoso-claims", "fabrikam"))
        self.assertRegex(first[0], r"\Aendpoint-sha256:[0-9a-f]{12}\Z")
        self.assertEqual(first[0], first[1])
        self.assertNotEqual(first, second)
        self.assertEqual(first, self.recorded_agent("endpoint:contoso-claims"))
        for agent in ("foundry:sample-travel", "foundry:Jane Doe@2", "foundry:a@b@c", "foundry:sample@2\n",
                      "endpoint:Why is the sky blue?", "endpoint:Contoso", "person:jane"):
            with self.subTest(agent=agent):
                self.assertEqual(self.recorded_agent(agent)[0], "unknown")

    async def test_nothing_is_sent_when_telemetry_is_off(self):
        await self.run_to_the_end(LabTelemetry.disabled())
        await self.run_to_the_end(None)
        self.assertEqual(self.exporter.get_finished_spans(), ())

    def test_the_event_only_accepts_fixed_shapes(self):
        self.telemetry.record_evaluation_run(
            run_id="a question the person typed", agent="x", test_set="standard", cases=1, pass_rate=1.0,
            typical_reply_ms=1.0, slow_reply_ms=1.0, cost_per_100=1.0, blocked=0, finished_at="now", outcome="done")
        self.assertEqual(self.exporter.get_finished_spans(), ())
        self.telemetry.record_evaluation_run(
            run_id=run_id("0613"), agent="Jane Doe jane@example.com", test_set="Why is the sky blue?", cases=True,
            pass_rate=float("nan"), typical_reply_ms="1500", slow_reply_ms=-1, cost_per_100=None, blocked=2.5,
            finished_at="yesterday", outcome="the reply text")
        attributes = dict(self.exporter.get_finished_spans()[0].attributes)
        self.assertEqual(attributes, {
            "evaluate.run.id": run_id("0613"), "gen_ai.agent.name": "unknown", "evaluate.test_set.id": "unknown",
            "evaluate.run.outcome": "unknown", "evaluate.inconclusive": False})


if __name__ == "__main__":
    unittest.main()

class SavedRunTests(unittest.TestCase):
    def test_planned_cases_count_questions_not_every_repeat(self):
        # #948: a Quick Check with repeats asks each question several times; Trends plans by question.
        meta = {"agent": "foundry:sample@2", "testSetId": "custom", "state": "done", "progress": {"done": 6, "total": 6}}
        self.assertEqual(trends.describe_saved_run({**meta, "repeats": 3})["planned_cases"], 2)
        self.assertEqual(trends.describe_saved_run(meta)["planned_cases"], 6)
