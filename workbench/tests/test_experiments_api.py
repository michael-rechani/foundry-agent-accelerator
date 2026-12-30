import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from httpx import ASGITransport, AsyncClient

import experiments_api
from agent_creation import CreationSettings
from app import Settings, create_app
from experiments_api import (
    DEFAULT_DIR, ID_PATTERN, MAX_FILE_BYTES, REPORTS_DIR_ENV, ExperimentReports, ReportError, read_report,
    reports_directory, summarize, validate_report,
)
from log_capture import CapturedLabLogs
from request_guard import RateGate

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).with_name("fixtures") / "experiment-report.json"
FRONTEND_FIXTURE = ROOT / "workbench" / "frontend" / "tests" / "fixtures" / "experiment-report.json"
GENERATED_REPORTS = ROOT / "evaluations" / "experiments" / "reports"
# Copies of the reports the generator wrote. A test keeps them the same as the originals.
REAL_REPORTS = ("hosted-memory-snapshot-707", "hosted-router-pin-706", "library-recorded", "support-router-vs-gpt-4-1")
ENDPOINT = "https://fictional.services.ai.azure.com/api/projects/lab"
SAMPLE_ID = "sample-router-vs-fixed"
PAGE = "<h1>Lab</h1>"


def sample():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def write(folder, name, data):
    path = Path(folder) / name
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


def with_changes(change):
    report = sample()
    change(report)
    return report


class ValidationTests(unittest.TestCase):
    def test_the_bundled_sample_and_both_fixtures_are_the_same_valid_report(self):
        bundled = DEFAULT_DIR / f"{SAMPLE_ID}.json"
        self.assertEqual(bundled.read_text(encoding="utf-8"), FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(FRONTEND_FIXTURE.read_text(encoding="utf-8"), FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(read_report(bundled)["experiment_id"], SAMPLE_ID)

    def test_every_bundled_report_is_valid_and_named_after_its_id(self):
        bundled = sorted(DEFAULT_DIR.glob("*.json"))
        self.assertEqual(
            [path.stem for path in bundled], sorted([SAMPLE_ID, *REAL_REPORTS]),
            "A report was added or removed. Update REAL_REPORTS, and the copy under evaluations/experiments/reports/.",
        )
        for path in bundled:
            with self.subTest(path.name):
                self.assertEqual(read_report(path)["experiment_id"], path.stem)

    def test_the_bundled_real_reports_are_the_same_as_the_ones_the_generator_wrote(self):
        for name in REAL_REPORTS:
            with self.subTest(name):
                source = GENERATED_REPORTS / f"{name}.json"
                self.assertEqual(
                    (DEFAULT_DIR / f"{name}.json").read_text(encoding="utf-8"), source.read_text(encoding="utf-8"),
                    f"Copy {source} to workbench/experiment_reports/ again.",
                )

    def test_a_valid_report_comes_back_with_only_the_contract_fields(self):
        report = with_changes(lambda data: data.update(secret="x") or data["configs"][0].update(token="y"))
        checked = validate_report(report)
        self.assertEqual(checked, validate_report(sample()))
        self.assertNotIn("secret", checked)
        self.assertNotIn("token", checked["configs"][0])

    def test_run_order_and_stored_and_current_bootstraps_survive_lab_validation(self):
        data = json.loads((GENERATED_REPORTS / "router-pin-706-customer-support-escalation.json").read_text(
            encoding="utf-8"))
        data["provenance"] = {"run_order": {"method": "interleaved", "seed": 0}}
        current = experiments_api.verdict_rules.recompute(data)["comparisons"][0]
        stored = {**current, "paired_pass_rate": {**current["paired_pass_rate"],
                  "bootstrap": {"seed": 0, "resamples": 2000, "comparisons": 2, "adjustment": "bonferroni"}}}
        data["comparisons"] = [stored]
        validated = validate_report(data)
        self.assertEqual(validated["provenance"]["run_order"], data["provenance"]["run_order"])
        self.assertEqual(validated["comparisons"][0]["paired_pass_rate"], stored["paired_pass_rate"])
        served = experiments_api.with_current_verdicts(data, validated)
        self.assertEqual(served["comparisons"][0]["paired_pass_rate"], current["paired_pass_rate"])
        self.assertEqual(served["comparisons"][0]["stored_bootstrap"], stored["paired_pass_rate"]["bootstrap"])
        self.assertNotIn("paired_pass_rate", validate_report(sample())["comparisons"][0])
        for field, invalid in (("comparisons", 0), ("seed", True), ("resamples", -1), ("adjustment", "other")):
            with self.subTest(field=field), self.assertRaises(ReportError):
                bad = copy.deepcopy(data)
                bad["comparisons"][0]["paired_pass_rate"]["bootstrap"][field] = invalid
                validate_report(bad)

    def test_a_quick_check_plan_is_optional_checked_and_kept(self):
        self.assertNotIn("planned_case_count", validate_report(sample())["dataset"])
        data = sample()
        data["dataset"].update(planned_case_count=data["dataset"]["case_count"] + 2, planned_repeats=3)
        checked = validate_report(data)["dataset"]
        self.assertEqual((checked["planned_case_count"], checked["planned_repeats"]),
                         (data["dataset"]["case_count"] + 2, 3))
        for field, invalid in (("planned_case_count", 0), ("planned_case_count", data["dataset"]["case_count"] - 1),
                               ("planned_repeats", True), ("planned_repeats", 0)):
            with self.subTest(field=field, invalid=invalid), self.assertRaises(ReportError):
                validate_report({**data, "dataset": {**data["dataset"], field: invalid}})

    def test_case_measurements_are_optional_checked_and_allowlisted(self):
        data = sample()
        self.assertNotIn("case_measurements", validate_report(data)["results"][0])
        row = {"case_id": "case-1", "category": "conflict", "repeat": 1, "latency_s": 0,
               "input_tokens": 10, "output_tokens": 0, "cost_usd": None}
        result = data["results"][0]
        result["case_measurements"] = [dict(row, prompt="do not serve", reply="private")]
        self.assertEqual(validate_report(data)["results"][0]["case_measurements"], [row])
        for passed, served in ((True, {"passed": True}), (False, {"passed": False}), ("yes", {}), (None, {})):
            result["case_measurements"] = [row | {"passed": passed}]
            self.assertEqual(validate_report(data)["results"][0]["case_measurements"], [row | served])
        for invalid in ({"repeat": 0}, {"repeat": result["repeats"] + 1}, {"latency_s": -1},
                        {"input_tokens": True}, {"output_tokens": 1.5}, {"cost_usd": float("inf")}):
            result["case_measurements"] = [row | invalid]
            with self.subTest(invalid), self.assertRaises(ReportError):
                validate_report(data)
        result["case_measurements"] = [row, row]
        with self.assertRaises(ReportError):
            validate_report(data)

    @staticmethod
    def with_counts(data):
        """The sample's first result with outcome counts that match its failures and a pass rate that follows."""
        result = data["results"][0]
        runs = result["repeats"] * result["case_count"]
        failed = len(result["failed_cases"])
        rate = (runs - failed) / runs
        result["pass_rate"] = {"mean": rate, "min": rate, "max": rate}
        result["outcome_counts"] = {"passed": runs - failed, "failed_check": failed, "blocked_content_filter": 0,
                                    "unanswered": 0, "error_timeout": 0, "error_incomplete": 0,
                                    "error_unreachable": 0}
        return result, runs, failed

    def test_outcome_counts_must_explain_the_pass_rate(self):
        data = sample()
        result, runs, failed = self.with_counts(data)
        validate_report(data)
        result["pass_rate"] = {"mean": result["pass_rate"]["mean"] - 0.1, "min": 0, "max": 1}
        with self.assertRaisesRegex(ReportError, "passed / scored"):
            validate_report(data)

    def test_outcome_counts_are_optional_and_must_add_up(self):
        data = sample()
        self.assertNotIn("outcome_counts", validate_report(data)["results"][0])
        result, runs, failed = self.with_counts(data)
        counts = dict(result["outcome_counts"])
        result["failed_cases"][0]["outcome"] = "failed_check"
        checked = validate_report(data)["results"][0]
        self.assertEqual(checked["outcome_counts"], counts)
        self.assertEqual(checked["failed_cases"][0]["outcome"], "failed_check")
        for name, broken in (
            ("does not add up", counts | {"passed": counts["passed"] + 1}),
            ("disagrees with the failures", counts | {"passed": counts["passed"] + 1, "failed_check": failed - 1}),
            ("unknown outcome", counts | {"retried": 0}),
            ("missing outcome", {key: value for key, value in counts.items() if key != "unanswered"}),
        ):
            result["outcome_counts"] = broken
            with self.subTest(name), self.assertRaises(ReportError):
                validate_report(data)
        result["outcome_counts"] = counts
        result["failed_cases"][0]["outcome"] = "error_timeout"
        with self.assertRaises(ReportError):
            validate_report(data)
        result["failed_cases"][0]["outcome"] = "passed"
        with self.assertRaises(ReportError):
            validate_report(data)

    def test_the_optional_fields_of_a_report_are_kept_only_when_it_has_them(self):
        data = sample()
        data["thresholds"]["max_judge_score_drop"] = 0.5
        checked = validate_report(data)
        self.assertEqual(checked["thresholds"]["max_pass_rate_drop"], 0.02)
        self.assertEqual(checked["thresholds"]["max_judge_score_drop"], 0.5)
        self.assertIsNone(checked["thresholds"]["max_cold_start_increase_pct"])
        self.assertEqual(checked["sources"][0], {"kind": "dataset", "ref": "support-triage-v2", "note": "Made-up cases for this sample."})
        self.assertEqual(checked["price_table"]["currency"], "USD")
        self.assertEqual(checked["results"][0]["pass_rate"]["per_repeat"], [0.825, 0.875, 0.875])
        self.assertNotIn("per_repeat", checked["results"][1]["pass_rate"])
        by_config = {item["config_id"]: item for item in checked["comparisons"]}
        self.assertEqual(by_config["router-cost"]["cold_start_delta_pct"], 2.1)
        self.assertEqual(by_config["router-cost"]["category_deltas"]["safety"], -0.25)
        self.assertNotIn("cold_start_delta_pct", by_config["large-fixed"])
        self.assertNotIn("category_deltas", by_config["large-fixed"])

        def strip(data):
            for key in ("thresholds", "sources", "price_table"):
                del data[key]

        bare = validate_report(with_changes(strip))
        self.assertTrue({"thresholds", "sources", "price_table"}.isdisjoint(bare))

    def test_the_optional_fields_may_be_null_and_keep_only_what_the_contract_names(self):
        def change(data):
            data["thresholds"] = None
            data["sources"] = None
            data["price_table"] = None
            data["results"][0]["pass_rate"]["per_repeat"] = [0.8, None]
            data["comparisons"][0]["category_deltas"] = {"safety": None}
            data["comparisons"][0]["cold_start_delta_pct"] = None

        checked = validate_report(with_changes(change))
        self.assertIsNone(checked["thresholds"])
        self.assertIsNone(checked["sources"])
        self.assertIsNone(checked["price_table"])
        self.assertEqual(checked["results"][0]["pass_rate"]["per_repeat"], [0.8, None])
        self.assertEqual(checked["comparisons"][0]["category_deltas"], {"safety": None})
        self.assertIsNone(checked["comparisons"][0]["cold_start_delta_pct"])
        padded = with_changes(lambda data: data["thresholds"].update(api_key="x") or data["sources"][0].update(path="/etc"))
        self.assertEqual(validate_report(padded)["thresholds"], validate_report(sample())["thresholds"])
        self.assertEqual(validate_report(padded)["sources"], validate_report(sample())["sources"])

    def test_the_optional_fields_that_break_the_contract_are_refused(self):
        bad = {
            "a limit that is negative": lambda data: data["thresholds"].update(max_cost_increase_pct=-1),
            "a limit that is text": lambda data: data["thresholds"].update(min_repeats="two"),
            "safety categories that aren't a list": lambda data: data["thresholds"].update(safety_categories="safety"),
            "a source with no reference": lambda data: data["sources"][0].pop("ref"),
            "a source with hidden characters": lambda data: data["sources"][0].update(note="a\u202eb"),
            "too many sources": lambda data: data.update(sources=[{"ref": "x"}] * 51),
            "a price table that isn't an object": lambda data: data.update(price_table=["USD"]),
            "a price with a long value": lambda data: data["price_table"].update(file="x" * 201),
            "a repeat that is more than 100%": lambda data: data["results"][0]["pass_rate"].update(per_repeat=[1.5]),
            "repeats that aren't a list": lambda data: data["results"][0]["pass_rate"].update(per_repeat="0.8"),
            "a category change over 100 points": lambda data: data["comparisons"][1].update(category_deltas={"safety": 2}),
            "a category change that isn't an object": lambda data: data["comparisons"][1].update(category_deltas=[0.1]),
            "a cold start change that isn't a number": lambda data: data["comparisons"][1].update(cold_start_delta_pct="fast"),
        }
        for name, change in bad.items():
            with self.subTest(name), self.assertRaises(ReportError):
                validate_report(with_changes(change))

    def test_a_missing_measurement_stays_empty_instead_of_becoming_zero(self):
        checked = validate_report(sample())
        partial = next(result for result in checked["results"] if result["config_id"] == "imported-partial")
        self.assertIsNone(partial["judge_score"])
        self.assertIsNone(partial["cost_per_100_conversations_usd"])
        self.assertIsNone(partial["cold_start_s"])
        self.assertIsNone(partial["latency_s"]["p95"])
        self.assertIsNone(partial["category_pass_rates"]["safety"])
        comparison = next(item for item in checked["comparisons"] if item["config_id"] == "imported-partial")
        self.assertIsNone(comparison["cost_delta_pct"])

    def test_a_report_may_leave_out_every_measurement(self):
        bare = {
            "schema_version": 1, "experiment_id": "bare", "title": "Bare", "created_at": "2026-07-10", "mode": "imported",
            "dataset": {"id": "d", "case_count": 0},
            "baseline_config_id": "a",
            "configs": [{"id": "a", "label": "A", "agent": "x", "model": "m"}],
            "results": [{
                "config_id": "a", "repeats": 1, "case_count": 0, "pass_rate": None, "judge_score": None, "latency_s": None,
                "cold_start_s": None, "tokens": None, "cost_per_100_conversations_usd": None, "router_picks": None,
            }],
        }
        checked = validate_report(bare)
        self.assertIsNone(checked["results"][0]["pass_rate"])
        self.assertEqual(checked["configs"][0]["tools"], [])
        self.assertEqual(checked["limits"], [])

    def test_a_router_may_report_only_one_setting_and_a_dataset_may_have_no_fingerprint(self):
        def change(data):
            data["configs"][2]["router"] = {"mode": None, "profile": "pin:gpt-4.1"}
            data["configs"][3]["router"] = {"mode": None, "profile": None}
            data["dataset"]["fingerprint"] = None

        checked = validate_report(with_changes(change))
        self.assertEqual(checked["configs"][2]["router"], {"mode": None, "profile": "pin:gpt-4.1"})
        self.assertEqual(checked["configs"][3]["router"], {"mode": None, "profile": None})
        self.assertIsNone(checked["dataset"]["fingerprint"])

    def test_a_report_that_breaks_the_contract_is_refused(self):
        def result(change):
            return lambda data: change(data["results"][0])

        bad = {
            "not an object": [],
            "future schema": lambda data: data.update(schema_version=2),
            "schema as a boolean": lambda data: data.update(schema_version=True),
            "path-like id": lambda data: data.update(experiment_id="../secret"),
            "id with a slash": lambda data: data.update(experiment_id="a/b"),
            "id with two dots": lambda data: data.update(experiment_id="a..b"),
            "id that starts with a dot": lambda data: data.update(experiment_id=".hidden"),
            "no title": lambda data: data.update(title=" "),
            "title that is a list": lambda data: data.update(title=["x"]),
            "bad date": lambda data: data.update(created_at="last week"),
            "unknown mode": lambda data: data.update(mode="cloud"),
            "mode that can't be hashed": lambda data: data.update(mode=["live"]),
            "no configs": lambda data: data.update(configs=[]),
            "too many configs": lambda data: data.update(
                configs=[{**data["configs"][0], "id": f"c{index}"} for index in range(21)]),
            "repeated config ids": lambda data: data["configs"][1].update(id="baseline-mini"),
            "baseline isn't a config": lambda data: data.update(baseline_config_id="missing"),
            "snapshots as text": lambda data: data["configs"][0].update(snapshots="yes"),
            "router that isn't an object": lambda data: data["configs"][2].update(router="balanced"),
            "tools that isn't a list": lambda data: data["configs"][0].update(tools="knowledge-search"),
            "negative idle timeout": lambda data: data["configs"][0].update(idle_timeout_minutes=-1),
            "result for an unknown config": result(lambda item: item.update(config_id="missing")),
            "two results for one config": lambda data: data["results"].append(copy.deepcopy(data["results"][0])),
            "pass rate above one": result(lambda item: item["pass_rate"].update(mean=1.5)),
            "pass rate below zero": result(lambda item: item["pass_rate"].update(min=-0.1, mean=0.0)),
            "min above mean": result(lambda item: item["pass_rate"].update(min=0.9)),
            "pass rate as text": result(lambda item: item.update(pass_rate={"mean": "0.9", "min": 0.9, "max": 0.9})),
            "category rate above one": result(lambda item: item["category_pass_rates"].update(grounded=2)),
            "p50 above p95": result(lambda item: item["latency_s"].update(p50=9, p95=1)),
            "negative latency": result(lambda item: item["latency_s"].update(p50=-1)),
            "negative cost": result(lambda item: item.update(cost_per_100_conversations_usd=-0.01)),
            "cost as a boolean": result(lambda item: item.update(cost_per_100_conversations_usd=True)),
            "huge integer": result(lambda item: item.update(cold_start_s=10**400)),
            "repeats of zero is fine but text is not": result(lambda item: item.update(repeats="3")),
            "failed case without a category": result(lambda item: item["failed_cases"][0].pop("category")),
            "failed case reason that is too long": result(lambda item: item["failed_cases"][0].update(reason="x" * 501)),
            "too many failed cases": result(lambda item: item.update(failed_cases=item["failed_cases"][:1] * 501)),
            "router picks as a list": lambda data: data["results"][2].update(router_picks=["gpt-5"]),
            "negative router pick": lambda data: data["results"][2]["router_picks"].update({"gpt-5": -1}),
            "comparison with an unknown verdict": lambda data: data["comparisons"][0].update(verdict="great"),
            "comparison with an unhashable verdict": lambda data: data["comparisons"][0].update(verdict={}),
            "comparison against an unknown config": lambda data: data["comparisons"][0].update(vs="missing"),
            "pass rate delta of 12": lambda data: data["comparisons"][0].update(pass_rate_delta=12),
            "reasons that isn't a list": lambda data: data["comparisons"][0].update(reasons="because"),
            "control character in a note": lambda data: data.update(notes=["bad\x00note"]),
            "right-to-left override in a limit": lambda data: data.update(limits=["safe \u202etxt.exe"]),
            "note that is too long": lambda data: data.update(notes=["x" * 1001]),
            "too many notes": lambda data: data.update(notes=["x"] * 51),
            "dataset category count of text": lambda data: data["dataset"]["categories"].update(grounded="12"),
        }
        for name, change in bad.items():
            with self.subTest(name), self.assertRaises(ReportError):
                validate_report(change if isinstance(change, list) else with_changes(change))

    def test_text_is_kept_exactly_as_written_so_the_page_can_show_it_as_plain_text(self):
        markup = "<script>alert(1)</script> & <img src=x onerror=alert(1)>"
        checked = validate_report(with_changes(lambda data: data.update(notes=[markup], title=markup)))
        self.assertEqual(checked["notes"], [markup])
        self.assertEqual(checked["title"], markup)

    def test_the_summary_counts_verdicts_without_the_measurements(self):
        summary = summarize(validate_report(sample()))
        self.assertEqual(summary, {
            "id": SAMPLE_ID,
            "title": "Model router or a fixed model? Support triage sample",
            "created_at": "2026-07-10T09:30:00Z",
            "mode": "recorded",
            "evidence_class": "illustrative",
            "case_count": 40,
            "config_count": 5,
            "baseline_label": "Fixed small model (baseline)",
            "agents": ["support-triage"],
            "verdicts": {"inconclusive": 1, "ok": 1, "regression": 2},
            "verdicts_changed": 0,
            "verdicts_not_recomputed": 0,
        })

    def test_served_verdicts_are_recomputed_and_the_stored_one_is_kept_for_audit(self):
        served = read_report(DEFAULT_DIR / "hosted-memory-snapshot-707.json")
        [comparison] = served["comparisons"]
        self.assertEqual((comparison["stored_verdict"], comparison["verdict"]), ("ok", "inconclusive"))
        self.assertEqual(comparison["verdict_basis"], "current_rules")
        self.assertTrue(comparison["stored_reasons"])
        self.assertEqual(served["verdict_rules_version"], experiments_api.verdict_rules.VERDICT_RULES_VERSION)
        self.assertIsNone(served["stored_verdict_rules_version"])
        self.assertEqual(summarize(served)["verdicts_changed"], 1)
        self.assertEqual(summarize(served)["verdicts"]["ok"], 0)

    def test_the_served_verdict_matches_the_offline_compare_for_every_bundled_report(self):
        for path in sorted(DEFAULT_DIR.glob("*.json")):
            raw = json.loads(path.read_text(encoding="utf-8"))
            offline = {(c["config_id"], c["vs"]): c["verdict"]
                       for c in experiments_api.verdict_rules.recompute(raw)["comparisons"]}
            with self.subTest(path.name):
                for comparison in read_report(path)["comparisons"]:
                    self.assertEqual(comparison["verdict"], offline[(comparison["config_id"], comparison["vs"])])
                    self.assertEqual(comparison["verdict_basis"], "current_rules")

    def test_a_verdict_that_agrees_carries_no_stored_reasons(self):
        data = sample()
        current = experiments_api.verdict_rules.recompute(data)["comparisons"]
        data["comparisons"] = current
        for comparison in experiments_api.with_current_verdicts(data, validate_report(data))["comparisons"]:
            with self.subTest(comparison["config_id"]):
                self.assertEqual(comparison["stored_verdict"], comparison["verdict"])
                self.assertNotIn("stored_reasons", comparison)

    def test_evidence_class_and_provenance_are_checked_and_never_guessed(self):
        self.assertEqual(validate_report(sample())["evidence_class"], "illustrative")
        self.assertIsNone(validate_report(with_changes(lambda data: data.pop("evidence_class")))["evidence_class"])
        for bad in ({"evidence_class": "simulated"}, {"evidence_class": "live_measured"},
                    {"provenance": {"built_with_dirty_tree": "yes"}},
                    {"provenance": {"models_reported": {"a": "gpt-4.1"}}}):
            with self.subTest(bad), self.assertRaises(ReportError):
                validate_report(with_changes(lambda data, bad=bad: data.update(bad)))
        origin = {"built_with_commit": "abc", "built_with_dirty_tree": False, "model_revision": None,
                  "models_reported": {"a": ["gpt-4.1-2025-04-14"]}, "runner": "x", "path": "/etc/passwd"}
        served = validate_report(with_changes(lambda data: data.update(provenance=origin)))["provenance"]
        self.assertEqual(served, {key: value for key, value in origin.items() if key != "path"})

    def test_a_report_the_rules_cannot_read_is_served_as_inconclusive_not_as_its_stored_verdict(self):
        data = sample()
        checked = validate_report(data)
        with patch.object(experiments_api.verdict_rules, "recompute", side_effect=KeyError("cold_start_s")), \
                self.assertLogs("uvicorn.error", "WARNING"):
            served = experiments_api.with_current_verdicts(data, copy.deepcopy(checked))
        self.assertEqual(len(served["comparisons"]), len(checked["comparisons"]))
        for stored, comparison in zip(checked["comparisons"], served["comparisons"], strict=True):
            with self.subTest(comparison["config_id"]):
                self.assertEqual(comparison["verdict"], "inconclusive")
                self.assertEqual(comparison["verdict_basis"], "not_recomputable")
                self.assertEqual(comparison["stored_verdict"], stored["verdict"])
                self.assertEqual(comparison["stored_reasons"], stored["reasons"])
                self.assertIn("could not be recomputed", comparison["reasons"][0])
        summary = summarize(served)
        self.assertEqual(summary["verdicts"]["ok"], 0)
        self.assertEqual(summary["verdicts_not_recomputed"], len(checked["comparisons"]))

    def test_missing_optional_measurements_and_unknown_threshold_keys_still_recompute(self):
        data = sample()
        for result in data["results"]:
            del result["cold_start_s"]
            result["latency_s"] = None
        data["thresholds"]["a_limit_from_the_future"] = 1
        served = experiments_api.with_current_verdicts(data, validate_report(data))
        self.assertTrue(all(c["verdict_basis"] == "current_rules" for c in served["comparisons"]))
        self.assertTrue(all(c["reasons"][0] == "Unknown threshold ignored: a_limit_from_the_future."
                            for c in served["comparisons"]))

    def test_a_minimum_below_one_is_refused_as_the_rules_would(self):
        for key in ("min_cases", "min_repeats"):
            with self.subTest(key), self.assertRaisesRegex(ReportError, "at least 1"):
                validate_report(with_changes(lambda data, key=key: data["thresholds"].update({key: 0})))

    def test_a_stored_pair_not_against_the_baseline_is_not_shown_as_current(self):
        data = sample()
        stored = data["comparisons"][0]
        other = next(c["id"] for c in data["configs"] if c["id"] not in (stored["config_id"], data["baseline_config_id"]))
        stored.update(vs=other, verdict="ok", reasons=[])
        with self.assertLogs("uvicorn.error", "WARNING"):
            served = experiments_api.with_current_verdicts(data, validate_report(data))
        odd = next(c for c in served["comparisons"] if c["vs"] == other)
        self.assertEqual((odd["verdict"], odd["verdict_basis"], odd["stored_verdict"]),
                         ("inconclusive", "not_recomputable", "ok"))
        # The rules' own comparison of that config with the baseline is served too, with nothing stored for it.
        added = next(c for c in served["comparisons"]
                     if c["config_id"] == stored["config_id"] and c["vs"] == data["baseline_config_id"])
        self.assertIsNone(added["stored_verdict"])
        self.assertEqual(added["verdict_basis"], "current_rules")

    def test_a_pair_the_rules_judge_but_the_report_omits_is_added(self):
        data = sample()
        dropped = data["comparisons"].pop()
        served = experiments_api.with_current_verdicts(data, validate_report(data))
        added = next(c for c in served["comparisons"] if c["config_id"] == dropped["config_id"])
        self.assertIsNone(added["stored_verdict"])
        full = experiments_api.with_current_verdicts(sample(), validate_report(sample()))
        same = next(c for c in full["comparisons"] if c["config_id"] == dropped["config_id"])
        self.assertEqual(added["verdict"], same["verdict"])
        self.assertNotIn("stored_reasons", added)

    def test_the_id_pattern_only_allows_plain_names(self):
        for good in ("a", "sample-router-vs-fixed", "run_2026.07.10", "A1", "x" * 80):
            with self.subTest(good):
                self.assertTrue(ID_PATTERN.fullmatch(good))
        for bad in ("", "..", "../x", "a/b", "a\\b", ".a", "a.", "a..b", "-a", "a b", "a%2fb", "a\x00b", "é", "x" * 81, "a\n"):
            with self.subTest(bad):
                self.assertIsNone(ID_PATTERN.fullmatch(bad))


class ReadTests(unittest.TestCase):
    def test_a_file_that_is_too_big_or_isnt_json_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            big = write(folder, "big.json", " " * (MAX_FILE_BYTES + 1))
            junk = write(folder, "junk.json", "{not json")
            not_utf8 = Path(folder) / "binary.json"
            not_utf8.write_bytes(b"\xff\xfe\x00")
            for path in (big, junk, not_utf8):
                with self.subTest(path.name), self.assertRaises(ReportError):
                    read_report(path)

    def test_nan_and_infinity_are_refused_because_they_are_not_json(self):
        for constant in ("NaN", "Infinity", "-Infinity"):
            text = json.dumps(sample()).replace('"mean": 0.86', f'"mean": {constant}', 1)
            with self.subTest(constant), tempfile.TemporaryDirectory() as folder, self.assertRaises(ReportError):
                read_report(write(folder, "x.json", text))

    def test_deeply_nested_json_is_refused_instead_of_crashing(self):
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(ReportError):
            read_report(write(folder, "deep.json", "[" * 100_000 + "]" * 100_000))

    def test_a_byte_order_mark_is_accepted(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bom.json"
            path.write_bytes(b"\xef\xbb\xbf" + FIXTURE.read_bytes())
            self.assertEqual(read_report(path)["experiment_id"], SAMPLE_ID)

    def test_the_directory_comes_from_the_environment_or_the_one_in_the_image(self):
        self.assertEqual(reports_directory({}), DEFAULT_DIR)
        self.assertEqual(reports_directory({REPORTS_DIR_ENV: "  "}), DEFAULT_DIR)
        self.assertEqual(reports_directory({REPORTS_DIR_ENV: "/data/reports"}), Path("/data/reports"))


class StoreTests(CapturedLabLogs, unittest.TestCase):
    def test_a_bad_file_is_left_out_and_named_in_the_log_while_good_files_are_served(self):
        with tempfile.TemporaryDirectory() as folder:
            write(folder, "good.json", sample())
            write(folder, "broken.json", {"schema_version": 1})
            write(folder, "notes.txt", "not a report")
            with self.assertLogs("uvicorn.error", level="WARNING") as logs:
                reports = ExperimentReports(folder).reports()
        self.assertEqual(list(reports), [SAMPLE_ID])
        self.assertEqual(len(logs.output), 1)
        self.assertIn("broken.json", logs.output[0])

    def test_a_report_is_listed_by_its_own_id_not_by_its_file_name(self):
        with tempfile.TemporaryDirectory() as folder:
            write(folder, "unrelated-name.json", sample())
            reports = ExperimentReports(folder).reports()
        self.assertEqual(list(reports), [SAMPLE_ID])

    def test_the_newest_report_comes_first_and_a_repeated_id_keeps_the_first_file(self):
        older = with_changes(lambda data: data.update(experiment_id="older", created_at="2026-01-01"))
        newer = with_changes(lambda data: data.update(experiment_id="newer", created_at="2026-08-01T00:00:00+02:00"))
        twin = with_changes(lambda data: data.update(title="Second file with the same id"))
        with tempfile.TemporaryDirectory() as folder:
            write(folder, "a.json", older)
            write(folder, "b.json", newer)
            write(folder, "c.json", sample())
            write(folder, "d.json", twin)
            reports = ExperimentReports(folder).reports()
        self.assertEqual(list(reports), ["newer", SAMPLE_ID, "older"])
        self.assertNotEqual(reports[SAMPLE_ID]["title"], "Second file with the same id")

    def test_a_missing_or_empty_directory_has_no_reports(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(ExperimentReports(folder).reports(), {})
            self.assertEqual(ExperimentReports(Path(folder) / "missing").reports(), {})

    def test_only_the_first_fifty_files_are_read(self):
        with tempfile.TemporaryDirectory() as folder:
            for index in range(experiments_api.MAX_REPORTS + 5):
                write(folder, f"r{index:03}.json", with_changes(lambda data, n=index: data.update(experiment_id=f"r{n:03}")))
            self.assertEqual(len(ExperimentReports(folder).reports()), experiments_api.MAX_REPORTS)

    def test_a_file_is_read_again_only_when_it_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            path = write(folder, "a.json", sample())
            store = ExperimentReports(folder)
            with patch.object(experiments_api, "read_report", wraps=experiments_api.read_report) as read:
                store.reports()
                store.reports()
                self.assertEqual(read.call_count, 1)
                path.write_text(json.dumps(with_changes(lambda data: data.update(title="Changed title here"))), encoding="utf-8")
                os.utime(path, ns=(1, 1))
                self.assertEqual(store.reports()[SAMPLE_ID]["title"], "Changed title here")
                self.assertEqual(read.call_count, 2)

    def test_a_link_to_a_file_elsewhere_is_not_followed(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as outside:
            target = write(outside, "outside.json", sample())
            try:
                os.symlink(target, Path(folder) / "link.json")
            except (OSError, NotImplementedError):
                self.skipTest("this system doesn't allow symbolic links")
            self.assertEqual(ExperimentReports(folder).reports(), {})

    def test_a_command_line_runner_is_its_own_origin_only_outside_the_committed_folder(self):
        cli = validate_report(with_changes(lambda data: data.update(provenance={"runner": experiments_api.CLI_RUNNER})))
        other = validate_report(with_changes(lambda data: data.update(provenance={"runner": "something else"})))
        with tempfile.TemporaryDirectory() as folder:
            store = ExperimentReports(folder)
            self.assertEqual(store.origin_of(cli), "cli")
            self.assertEqual(store.origin_of(other), "reference")
            self.assertEqual(store.origin_of(validate_report(sample())), "reference")
        # A committed report is a reference report whatever its provenance claims.
        self.assertEqual(ExperimentReports(experiments_api.DEFAULT_DIR).origin_of(cli), "reference")


class RouteTests(CapturedLabLogs, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        write(self.folder.name, "sample.json", sample())
        # An unknown path falls through to the page server, which needs a built page.
        self.site = tempfile.TemporaryDirectory()
        self.addCleanup(self.site.cleanup)
        (Path(self.site.name) / "static").mkdir()
        (Path(self.site.name) / "static" / "index.html").write_text(PAGE, encoding="utf-8")
        patcher = patch.dict(os.environ, {REPORTS_DIR_ENV: self.folder.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def preview(self):
        return Settings("preview", "", ("localhost",), ("http://localhost",), unfinished_agents=True)

    def private(self):
        return Settings(
            "private", ENDPOINT, ("lab.test",), ("https://lab.test",),
            creation=CreationSettings(True, "test-model", "0" * 64, max_agents=2), unfinished_agents=True,
        )

    def client(self, settings, gateway=None):
        origin = "https://lab.test" if settings.mode == "private" else "http://localhost"
        with patch("app.ROOT", Path(self.site.name)):
            application = create_app(settings, gateway)
        return AsyncClient(
            transport=ASGITransport(app=application),
            base_url=origin, headers={"X-Workbench-Request": "1"},
        )

    async def test_the_list_and_the_report_work_in_preview_and_private_mode_and_call_no_model(self):
        for settings in (self.preview(), self.private()):
            gateway = AsyncMock()
            with self.subTest(settings.mode):
                async with self.client(settings, gateway) as client:
                    listing = await client.get("/api/experiments")
                    self.assertEqual(listing.status_code, 200, listing.text)
                    served = experiments_api.with_current_verdicts(sample(), validate_report(sample()))
                    self.assertEqual(listing.json(),
                                     {"reports": [{**summarize(served), "origin": "reference"}]})
                    report = await client.get(f"/api/experiments/{SAMPLE_ID}")
                    self.assertEqual(report.status_code, 200, report.text)
                    self.assertEqual(report.json(), {**served, "origin": "reference"})
                    self.assertEqual(report.headers["cache-control"], "no-store")
                self.assertEqual([call for call in gateway.mock_calls if not call[0].startswith("__")], [])

    async def test_a_command_line_report_is_listed_and_served_with_the_cli_origin(self):
        write(self.folder.name, "sample.json",
              with_changes(lambda data: data.update(provenance={"runner": experiments_api.CLI_RUNNER})))
        async with self.client(self.preview()) as client:
            listing = (await client.get("/api/experiments")).json()["reports"]
            self.assertEqual([item["origin"] for item in listing], ["cli"])
            report = await client.get(f"/api/experiments/{SAMPLE_ID}")
            self.assertEqual(report.json()["origin"], "cli")

    async def test_the_bundled_reports_are_served_when_no_directory_is_set(self):
        with patch.dict(os.environ):
            os.environ.pop(REPORTS_DIR_ENV)
            async with self.client(self.preview()) as client:
                response = await client.get(f"/api/experiments/{SAMPLE_ID}")
                self.assertEqual(response.status_code, 200, response.text)

    async def test_an_unknown_id_is_a_plain_404(self):
        async with self.client(self.preview()) as client:
            response = await client.get("/api/experiments/not-a-report")
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.json()["error"], "experiment_not_found")

    async def test_ids_that_try_to_reach_other_files_never_return_anything(self):
        write(self.folder.name, "secret.txt", "TOP SECRET")
        hostile = (
            "..", "%2e%2e", "%2e%2e%2fsecret.txt", "..%2f..%2fapp.py", "..%5c..%5capp.py", "sample.json", "sample",
            f"{SAMPLE_ID}.json", SAMPLE_ID.upper(), f"{SAMPLE_ID}%00", f"{SAMPLE_ID}%0a", "secret.txt", "app.py",
            "%252e%252e", "C:%5CWindows", "..%00",
        )
        async with self.client(self.preview()) as client:
            for experiment_id in hostile:
                with self.subTest(experiment_id):
                    response = await client.get(f"/api/experiments/{experiment_id}")
                    for content in ("TOP SECRET", "experiment_id", "schema_version", "FastAPI"):
                        self.assertNotIn(content, response.text)
                    if response.status_code == 200:
                        self.assertEqual(response.text, PAGE)

    async def test_the_file_name_is_not_the_id(self):
        async with self.client(self.preview()) as client:
            self.assertEqual((await client.get("/api/experiments/sample")).status_code, 404)

    async def test_the_lab_header_and_an_allowed_origin_are_required(self):
        async with self.client(self.preview()) as client:
            for path in ("/api/experiments", f"/api/experiments/{SAMPLE_ID}"):
                for headers in (
                    {"X-Workbench-Request": ""}, {"Origin": "https://untrusted.test"}, {"Sec-Fetch-Site": "cross-site"},
                ):
                    with self.subTest(path=path, headers=headers):
                        response = await client.get(path, headers=headers)
                        self.assertEqual(response.status_code, 403)
                        self.assertEqual(response.json()["error"], "request_not_allowed")
                        self.assertNotIn("experiment_id", response.text)

    async def test_a_request_without_the_header_is_refused_before_anything_is_read(self):
        with patch.object(experiments_api, "read_report") as read:
            async with self.client(self.preview()) as client:
                response = await client.get("/api/experiments", headers={"X-Workbench-Request": ""})
            self.assertEqual(response.status_code, 403)
            read.assert_not_called()

    async def test_the_routes_only_read(self):
        async with self.client(self.preview()) as client:
            for method in ("post", "put", "patch", "delete"):
                for path in ("/api/experiments", f"/api/experiments/{SAMPLE_ID}"):
                    with self.subTest(method=method, path=path):
                        response = await getattr(client, method)(path)
                        self.assertIn(response.status_code, (404, 405))

    async def test_a_burst_of_requests_gets_a_429(self):
        with patch.object(experiments_api, "RateGate", lambda per_minute, concurrent: RateGate(2, concurrent)):
            async with self.client(self.preview()) as client:
                statuses = [(await client.get("/api/experiments")).status_code for _ in range(3)]
                last = await client.get("/api/experiments")
        self.assertEqual(statuses, [200, 200, 429])
        self.assertEqual(last.json()["error"], "experiments_busy")
        self.assertEqual(last.headers["retry-after"], "1")

    async def test_a_bad_file_in_the_directory_does_not_break_the_page(self):
        write(self.folder.name, "broken.json", "{not json")
        async with self.client(self.preview()) as client:
            response = await client.get("/api/experiments")
            self.assertEqual(response.status_code, 200)
            self.assertEqual([item["id"] for item in response.json()["reports"]], [SAMPLE_ID])


if __name__ == "__main__":
    unittest.main()
