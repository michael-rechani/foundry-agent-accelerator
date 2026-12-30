import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from httpx import ASGITransport, AsyncClient

import experiment_compare
import experiments_api
import verdict_rules
from app import Settings, create_app
from benchmark_core.results import Attempt, build_result
from experiments_api import REPORTS_DIR_ENV, validate_report
from log_capture import CapturedLabLogs
from tests.test_experiments_api import PAGE, sample, write

CASES = [(f"case-{index}", "grounded" if index % 2 else "injection") for index in range(1, 7)]


def run(run_id, failed=(), *, repeats=1, dataset="lab-library-support", fingerprint="abc123", label="Support agent",
        seconds=1.0, cost=0.001, created="2025-06-01T10:00:00Z", errors=(), config_id="this-agent", scoring_mode=None,
        provenance=None):
    """A checked single-setup report, the shape a saved Lab run has. `failed` and `errors` name failing cases."""
    attempts = []
    for repeat in range(1, repeats + 1):
        for case_id, category in CASES:
            error = case_id in errors
            passed = case_id not in failed and not error
            attempts.append(Attempt(
                case_id=case_id, category=category, repeat=repeat, passed=passed,
                failures=() if passed else ("timed out" if error else "missed the expected point",),
                seconds=None if error else seconds, input_tokens=None if error else 100,
                output_tokens=None if error else 20, cost_usd=None if error else cost,
                outcome="error_timeout" if error else None))
    result, _ = build_result(config_id, attempts, scoring_mode=scoring_mode)
    report = {
        "schema_version": 1, "experiment_id": run_id, "title": f"{label}: run in this Lab", "created_at": created,
        "mode": "live", "notes": [], "limits": [f"Limit for {run_id}."],
        "dataset": {"id": dataset, "fingerprint": fingerprint, "case_count": len(CASES),
                    "categories": {"grounded": 3, "injection": 3}},
        "baseline_config_id": config_id,
        "configs": [{"id": config_id, "label": label, "agent": "support", "model": "gpt-4.1-mini", "router": None,
                     "reasoning_effort": None, "instructions_version": None, "tools": [], "snapshots": None,
                     "idle_timeout_minutes": None}],
        "results": [result], "comparisons": [], "evidence_class": "live_measured",
        **({"provenance": provenance} if provenance else {}),
    }
    return {**validate_report(report), "origin": "lab"}


COMPARE_FIXTURE = Path(__file__).resolve().parents[1] / "frontend" / "tests" / "fixtures" / "comparisons.json"


def fixture():
    """The responses the frontend tests and the Pages tour replay: saved Lab runs of standard test sets."""
    support = {"dataset": "lab-library-support-agent", "fingerprint": "3f9a1c2b7d4e5f60"}
    v1 = run("lab-run-support-v1", ["case-5"], repeats=3, label="Support agent v1", seconds=1.2, cost=0.0012,
             created="2025-06-02T09:00:00Z", **support)
    v2 = run("lab-run-support-v2", ["case-1"], repeats=3, label="Support agent v2", seconds=1.3, cost=0.0009,
             created="2025-06-04T15:30:00Z", **support)
    v3 = run("lab-run-support-v3", ["case-1", "case-3", "case-5"], repeats=3, label="Support agent v3",
             seconds=1.9, cost=0.0010, created="2025-06-04T17:05:00Z", **support)
    mini = run("lab-run-support-mini", ["case-1", "case-3"], label="Support agent v2 (mini model)", seconds=0.8,
               cost=0.0004, created="2025-06-05T11:15:00Z", **support)
    sales = run("lab-run-sales", label="Sales agent", dataset="lab-library-sales-agent",
                fingerprint="9b8a7c6d5e4f3a21", created="2025-06-03T08:45:00Z")
    custom = run("lab-run-custom", label="Support agent (my questions)", dataset="lab-custom-lab-run-custom",
                 fingerprint=None, created="2025-06-01T13:20:00Z")
    every = sorted([v1, v2, v3, mini, sales, custom], key=lambda report: report["created_at"], reverse=True)
    for report in every:
        report["completion"] = "complete"
    return {
        "runs": {"runs": [experiment_compare.run_summary(report) for report in every]},
        "matched": experiments_api.comparison_response([v1, v2], v1["experiment_id"]),
        "inconclusive": experiments_api.comparison_response([v1, mini], v1["experiment_id"]),
        "three": experiments_api.comparison_response([v1, v2, v3], v1["experiment_id"]),
        "mismatch": experiments_api.comparison_response([v1, sales], v1["experiment_id"]),
    }


class MatchingTests(unittest.TestCase):
    def test_runs_of_the_same_test_set_and_fingerprint_are_compared(self):
        self.assertEqual(experiment_compare.match_problems([run("a"), run("b"), run("c")]), [])

    def test_different_test_sets_are_named_and_not_judged(self):
        found = experiment_compare.compare([run("a"), run("b", dataset="lab-library-sales")], "a")
        self.assertEqual(found["status"], "mismatch")
        self.assertIn("different test sets (lab-library-sales, lab-library-support)", found["reasons"][0])
        self.assertNotIn("report", found)

    def test_different_versions_of_one_saved_suite_are_named(self):
        found = experiment_compare.compare(
            [run("a", dataset="suite-returns-v3"), run("b", dataset="suite-returns-v2")], "a")
        self.assertEqual(found["status"], "mismatch")
        self.assertIn("different versions of the same saved suite (v2, v3)", found["reasons"][0])
        same = experiment_compare.match_problems([run("a", dataset="suite-returns-v3"),
                                                  run("b", dataset="suite-returns-v3")])
        self.assertEqual(same, [])

    def test_the_same_name_with_another_fingerprint_is_refused(self):
        reasons = experiment_compare.match_problems([run("a"), run("b", fingerprint="def456")])
        self.assertEqual(len(reasons), 1)
        self.assertIn("fingerprints differ", reasons[0])

    def test_a_custom_set_without_a_fingerprint_can_never_match(self):
        custom = [run("a", dataset="lab-custom-a", fingerprint=None),
                  run("b", dataset="lab-custom-a", fingerprint=None)]
        reasons = experiment_compare.match_problems(custom)
        self.assertEqual(len(reasons), 2)
        self.assertIn("no test-set fingerprint", reasons[0])
        self.assertIn("Custom questions are not stored", experiment_compare.run_summary(custom[0])["unavailable"])

    def test_multi_setup_reports_quick_checks_and_unmeasured_numbers_are_not_comparable(self):
        self.assertIn("already compares several setups",
                      experiment_compare.run_summary(validate_report(sample()))["unavailable"])
        quick = run("q", config_id="foundry-quick-check")
        self.assertIn("Quick Check", experiment_compare.run_summary(quick)["unavailable"])
        transcribed = {**run("t"), "evidence_class": "transcribed"}
        self.assertIn("not measured", experiment_compare.run_summary(transcribed)["unavailable"])
        self.assertIsNone(experiment_compare.run_summary(run("a"))["unavailable"])

    def test_a_quick_check_is_refused_by_its_scoring_mode_whatever_its_setup_id(self):
        suite = {"dataset": "suite-returns-v2", "fingerprint": "f00d"}
        quick = run("q", scoring_mode="quick_check", **suite)
        self.assertIn("Quick Check", experiment_compare.run_summary(quick)["unavailable"])
        found = experiment_compare.compare([run("a", **suite), quick], "a")
        self.assertEqual(found["status"], "mismatch")
        self.assertIn("Quick Check", found["reasons"][0])
        lab = {"built_with_commit": None, "built_with_dirty_tree": None, "model_revision": None,
               "models_reported": None, "runner": "Lab Evaluate page"}
        legacy = run("l", provenance=lab, **suite)
        self.assertIn("Quick Check", experiment_compare.run_summary(legacy)["unavailable"])
        self.assertEqual(experiment_compare.match_problems([run("a", **suite), run("b", **suite)]), [])


class VerdictTests(unittest.TestCase):
    def served(self, reports, baseline):
        found = experiment_compare.compare(reports, baseline)
        self.assertEqual(found["status"], "matched")
        merged = found["report"]
        served = experiments_api.with_current_verdicts(merged, validate_report(merged))
        return found, served

    def test_the_merged_report_puts_the_baseline_first_with_one_setup_per_run(self):
        found, served = self.served([run("a", label="Old"), run("b", label="New")], "b")
        self.assertEqual([config["id"] for config in served["configs"]], ["b", "a"])
        self.assertEqual([config["label"] for config in served["configs"]], ["New", "Old"])
        self.assertEqual(served["baseline_config_id"], "b")
        self.assertEqual([(c["config_id"], c["vs"]) for c in served["comparisons"]], [("a", "b")])
        self.assertEqual(served["limits"], ["Limit for b.", "Limit for a."])

    def test_identical_labels_are_told_apart_by_date(self):
        _, served = self.served([run("a"), run("b", created="2025-06-02T09:30:00Z")], "a")
        self.assertEqual([config["label"] for config in served["configs"]],
                         ["Support agent · 2025-06-01 10:00", "Support agent · 2025-06-02 09:30"])

    def test_the_verdicts_are_exactly_the_rules_verdicts(self):
        reports = [run("a", repeats=3), run("b", ["case-1", "case-2", "case-3"], repeats=3),
                   run("c", repeats=3, seconds=1.05)]
        found, served = self.served(reports, "a")
        expected = verdict_rules.compare_all(found["report"], "a", verdict_rules.thresholds_from())
        self.assertEqual([(c["config_id"], c["verdict"], c["reasons"]) for c in served["comparisons"]],
                         [(c["config_id"], c["verdict"], c["reasons"]) for c in expected])
        verdicts = {c["config_id"]: c["verdict"] for c in served["comparisons"]}
        self.assertEqual(verdicts, {"b": "regression", "c": "ok"})
        self.assertTrue(all(c["verdict_basis"] == "current_rules" and c["stored_verdict"] is None
                            for c in served["comparisons"]))
        self.assertEqual(found["paired"]["b"]["evidence"], "paired")
        self.assertEqual(found["paired"]["b"]["adjusted_for"], 2)
        low, high = found["paired"]["b"]["pass_rate_delta_ci95"]
        self.assertLess(low, 0)
        self.assertLessEqual(low, high)

    def test_a_single_repeat_pass_rate_drop_is_not_enough_for_a_verdict(self):
        _, served = self.served([run("a"), run("b", ["case-1", "case-3", "case-5"])], "a")
        comparison = served["comparisons"][0]
        self.assertEqual(comparison["verdict"], "inconclusive")
        self.assertTrue(any("are needed for numeric verdicts" in reason for reason in comparison["reasons"]))

    def test_too_many_errors_make_the_comparison_inconclusive(self):
        found, served = self.served(
            [run("a", repeats=3), run("b", repeats=3, errors=("case-1", "case-2"))], "a")
        comparison = served["comparisons"][0]
        self.assertEqual(comparison["verdict"], "inconclusive")
        self.assertTrue(any("too many to judge" in reason for reason in comparison["reasons"]))

    def test_quality_deltas_need_both_runs_measured_by_the_same_judge_and_never_change_a_verdict(self):
        def scored(report, **means):
            entries = {}
            for key, (mean, judge, *version) in means.items():
                entries[key] = {"label": key.title(), "source": f"Foundry builtin.{key}", "judge_deployment": judge,
                                "judge_model": "gpt-5-mini", "judge_model_version": (version or ["2025-08-07"])[0],
                                "scale": "1-5", "mean": mean, "stdev": None, "scored": 6 if mean else 0, "sent": 6,
                                "status": "measured" if mean is not None else "incomplete"}
                if version == [None]:
                    del entries[key]["judge_model_version"]
            report["results"][0]["evaluator_scores"] = entries
            return report

        plain, _ = self.served([run("a", repeats=3), run("b", repeats=3)], "a")
        found, served = self.served([scored(run("a", repeats=3), relevance=(3.5, "nano"), coherence=(4, "nano"),
                                            intent_resolution=(4, "nano"), groundedness=(4, "nano"),
                                            task_adherence=(4, "nano", None)),
                                     scored(run("b", repeats=3), relevance=(4.25, "nano"), coherence=(4.5, "mini"),
                                            intent_resolution=(None, "nano"),
                                            groundedness=(4.5, "nano", "2026-01-01"),
                                            task_adherence=(4, "nano", None))], "a")
        quality = found["quality"]["b"]
        self.assertEqual((quality["relevance"]["baseline"], quality["relevance"]["delta"]), (3.5, 0.75))
        self.assertIsNone(quality["coherence"]["delta"])
        self.assertIn("different deployments", quality["coherence"]["reason"])
        self.assertIsNone(quality["intent_resolution"]["delta"])
        self.assertIn("not measured in both runs", quality["intent_resolution"]["reason"])
        # Same deployment name, but its model version changed (or isn't known): no delta.
        for key in ("groundedness", "task_adherence"):
            self.assertIsNone(quality[key]["delta"])
            self.assertIn("different or unknown judge models or versions", quality[key]["reason"])
        self.assertEqual(plain["quality"], {})
        self.assertEqual([c["verdict"] for c in served["comparisons"]], ["ok"])


class FixtureTests(unittest.TestCase):
    def test_the_frontend_fixture_is_what_the_routes_serve(self):
        expected = json.dumps(fixture(), indent=2, ensure_ascii=False) + "\n"
        if os.environ.get("UPDATE_COMPARE_FIXTURE"):
            COMPARE_FIXTURE.write_text(expected, encoding="utf-8")
        self.assertEqual(COMPARE_FIXTURE.read_text(encoding="utf-8"), expected,
                         "Regenerate with UPDATE_COMPARE_FIXTURE=1 python -m unittest tests.test_experiment_compare")


class RouteTests(CapturedLabLogs, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        for name, report in (("a", run("a", repeats=3)), ("b", run("b", ["case-1"], repeats=3)),
                             ("c", run("c", dataset="lab-library-sales"))):
            write(self.folder.name, f"{name}.json", {key: value for key, value in report.items() if key != "origin"})
        write(self.folder.name, "sample.json", sample())
        self.site = tempfile.TemporaryDirectory()
        self.addCleanup(self.site.cleanup)
        (Path(self.site.name) / "static").mkdir()
        (Path(self.site.name) / "static" / "index.html").write_text(PAGE, encoding="utf-8")
        patcher = patch.dict(os.environ, {REPORTS_DIR_ENV: self.folder.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.gateway = AsyncMock()

    def client(self):
        settings = Settings("preview", "", ("localhost",), ("http://localhost",), unfinished_agents=True)
        with patch("app.ROOT", Path(self.site.name)):
            application = create_app(settings, self.gateway)
        return AsyncClient(transport=ASGITransport(app=application), base_url="http://localhost",
                           headers={"X-Workbench-Request": "1"})

    def tearDown(self):
        self.assertEqual([call for call in self.gateway.mock_calls if not call[0].startswith("__")], [])
        super().tearDown()

    async def test_the_picker_lists_every_report_with_why_it_cannot_be_compared(self):
        async with self.client() as client:
            response = await client.get("/api/comparisons/runs")
        self.assertEqual(response.status_code, 200, response.text)
        runs = {item["id"]: item for item in response.json()["runs"]}
        self.assertEqual(set(runs), {"a", "b", "c", "sample-router-vs-fixed"})
        self.assertIsNone(runs["a"]["unavailable"])
        self.assertEqual((runs["a"]["dataset_id"], runs["a"]["fingerprint"]), ("lab-library-support", "abc123"))
        self.assertIn("several setups", runs["sample-router-vs-fixed"]["unavailable"])

    async def test_matching_runs_come_back_as_one_report_with_the_rules_verdicts(self):
        async with self.client() as client:
            response = await client.get("/api/comparisons", params={"ids": "a,b", "baseline": "a"})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["status"], "matched")
        self.assertEqual([item["id"] for item in body["runs"]], ["a", "b"])
        self.assertEqual(body["report"]["origin"], "reference")
        self.assertEqual(body["report"]["comparisons"][0]["config_id"], "b")
        self.assertEqual(body["paired"]["b"]["evidence"], "paired")
        self.assertEqual(response.headers["cache-control"], "no-store")

    async def test_runs_that_asked_different_questions_get_reasons_and_no_report(self):
        async with self.client() as client:
            body = (await client.get("/api/comparisons", params={"ids": "a,c"})).json()
        self.assertEqual(body["status"], "mismatch")
        self.assertEqual(body["baseline"], "a")
        self.assertNotIn("report", body)
        self.assertIn("different test sets", body["reasons"][0])

    async def test_bad_requests_are_refused_before_anything_is_compared(self):
        async with self.client() as client:
            for params in ({"ids": "a"}, {"ids": "a,b,c,sample-router-vs-fixed,d"}, {"ids": "a,a"},
                           {"ids": "a,../b"}, {"ids": "a,b", "baseline": "c"}, {}):
                with self.subTest(params):
                    response = await client.get("/api/comparisons", params=params)
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(response.json()["error"], "invalid_comparison")
            self.assertEqual((await client.get("/api/comparisons", params={"ids": "a,zz"})).status_code, 404)

    async def test_the_lab_header_is_required(self):
        async with self.client() as client:
            for path in ("/api/comparisons/runs", "/api/comparisons?ids=a,b"):
                response = await client.get(path, headers={"X-Workbench-Request": ""})
                self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
