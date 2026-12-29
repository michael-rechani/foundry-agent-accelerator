import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import experiment_report as er

SAMPLE = er.HERE / "experiments" / "samples" / "sample-report.json"


def sample():
    return copy.deepcopy(er.read_json(SAMPLE))


class ContractTests(unittest.TestCase):
    def test_sample_report_fits_the_contract(self):
        self.assertEqual(er.errors(sample()), [])

    def test_every_committed_report_fits_the_contract(self):
        for path in sorted((er.HERE / "experiments").rglob("reports/*.json")):
            with self.subTest(report=path.name):
                er.load_report(path)

    def test_every_committed_report_says_what_kind_of_evidence_it_holds(self):
        paths = [*sorted((er.HERE / "experiments" / "reports").glob("*.json")), SAMPLE,
                 *sorted((er.HERE.parent / "workbench" / "experiment_reports").glob("*.json"))]
        for path in paths:
            with self.subTest(report=path.name):
                self.assertEqual(er.evidence_problems(er.load_report(path)), [])
        missing = sample()
        del missing["evidence_class"]
        self.assertIn("evidence_class is missing", er.evidence_problems(missing)[0])

    def test_pooled_evidence_is_only_as_strong_as_its_weakest_source(self):
        self.assertEqual(er.weakest_evidence(["live_measured", "transcribed", "recorded_from_live"]), "transcribed")
        self.assertEqual(er.weakest_evidence(["live_measured"]), "live_measured")

    def test_git_state_is_unknown_rather_than_guessed_when_git_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(er.git_state(Path(directory)), (None, None))
        commit, dirty = er.git_state()
        self.assertRegex(commit or "", r"^[0-9a-f]{40}$")
        self.assertIsInstance(dirty, bool)

    def test_contract_keys_are_all_required(self):
        schema = er.load_schema()
        self.assertEqual(set(schema["required"]), {
            "schema_version", "experiment_id", "title", "created_at", "mode", "notes", "dataset",
            "baseline_config_id", "configs", "results", "comparisons", "limits"})
        defs = schema["$defs"]
        self.assertEqual(set(defs["config"]["required"]), {
            "id", "label", "agent", "model", "router", "reasoning_effort", "instructions_version", "tools",
            "snapshots", "idle_timeout_minutes"})
        self.assertEqual(set(defs["result"]["required"]), {
            "config_id", "repeats", "case_count", "pass_rate", "category_pass_rates", "judge_score", "latency_s",
            "cold_start_s", "tokens", "cost_per_100_conversations_usd", "failed_cases", "router_picks"})
        self.assertEqual(set(defs["comparison"]["required"]), {
            "config_id", "vs", "pass_rate_delta", "latency_p50_delta_pct", "cost_delta_pct", "verdict", "reasons"})

    def test_unmeasured_numbers_may_be_null(self):
        report = sample()
        result = report["results"][0]
        result["pass_rate"] = {"mean": None, "min": None, "max": None}
        result["latency_s"] = {"p50": None, "p95": None, "first_reply_p50": None}
        result["judge_score"] = result["tokens"] = result["router_picks"] = None
        result["cold_start_s"] = result["cost_per_100_conversations_usd"] = None
        report["comparisons"] = []
        self.assertEqual(er.errors(report), [])

    def test_optional_measurements_are_unique_per_case_and_repeat(self):
        report = sample()
        result = report["results"][0]
        row = {"case_id": "case-1", "category": "conflict", "repeat": 1, "latency_s": 1.2,
               "input_tokens": 20, "output_tokens": 0, "cost_usd": None}
        result["case_measurements"] = [row, dict(row, repeat=2)]
        self.assertEqual(er.errors(report), [])
        for invalid in ({"repeat": 1}, {"repeat": result["repeats"] + 1}, {"input_tokens": 2.5}, {"cost_usd": -1}):
            result["case_measurements"][1] = dict(row, repeat=2) | invalid
            with self.subTest(invalid):
                self.assertTrue(any("case_measurements" in error for error in er.errors(report)))

    def test_extra_keys_are_allowed(self):
        report = sample()
        report["something_new"] = {"a": 1}
        report["results"][0]["extra"] = True
        self.assertEqual(er.errors(report), [])

    def test_schema_problems_name_the_path(self):
        cases = {
            "wrong version": (lambda r: r.update(schema_version=2), "schema_version"),
            "bad mode": (lambda r: r.update(mode="simulated"), "mode"),
            "bad time": (lambda r: r.update(created_at="2027-01-12 09:30"), "created_at"),
            "bad id": (lambda r: r.update(experiment_id="../escape"), "experiment_id"),
            "missing key": (lambda r: r.pop("limits"), "limits"),
            "rate above 1": (lambda r: r["results"][0]["pass_rate"].update(mean=1.2), "results[0].pass_rate.mean"),
            "string number": (lambda r: r["results"][0]["latency_s"].update(p50="7.9"), "results[0].latency_s.p50"),
            "bool as number": (lambda r: r["results"][0]["latency_s"].update(p50=True), "results[0].latency_s.p50"),
            "bad verdict": (lambda r: r["comparisons"][0].update(verdict="fine"), "comparisons[0].verdict"),
            "nan": (lambda r: r["results"][0]["latency_s"].update(p50=float("nan")), "results[0].latency_s.p50"),
            "missing config key": (lambda r: r["configs"][0].pop("snapshots"), "configs[0]"),
        }
        for name, (change, where) in cases.items():
            with self.subTest(name):
                report = sample()
                change(report)
                problems = er.errors(report)
                self.assertTrue(problems, name)
                self.assertTrue(any(where in problem for problem in problems), problems)

    def test_cross_field_rules(self):
        cases = {
            "unknown baseline": (lambda r: r.update(baseline_config_id="nope"), "baseline_config_id"),
            "duplicate config": (lambda r: r["configs"].append(copy.deepcopy(r["configs"][0])), "more than once"),
            "result for unknown config": (lambda r: r["results"][0].update(config_id="ghost"), "ghost"),
            "config without result": (lambda r: r["results"].pop(), "no result for config"),
            "categories do not add up": (lambda r: r["dataset"]["categories"].update(grounded=9), "add up"),
            "unknown category rate": (lambda r: r["results"][0]["category_pass_rates"].update(mystery=1.0), "mystery"),
            "min above mean": (lambda r: r["results"][0]["pass_rate"].update(min=0.99), "out of order"),
            "p50 above p95": (lambda r: r["results"][0]["latency_s"].update(p50=99), "p50 is above p95"),
            "per_repeat length": (lambda r: r["results"][0]["pass_rate"].update(per_repeat=[1.0]), "per_repeat"),
            "self comparison": (lambda r: r["comparisons"][0].update(vs=r["comparisons"][0]["config_id"]), "itself"),
            "unexplained verdict": (lambda r: r["comparisons"][0].update(reasons=[]), "needs at least one reason"),
            "repeat past repeats": (lambda r: r["results"][0]["failed_cases"][0].update(repeat=9), "past"),
            "live evidence in a recorded report": (lambda r: r.update(evidence_class="live_measured"),
                                                   "needs mode live"),
            "a live report that claims weaker evidence": (lambda r: r.update(mode="live"), "must be live_measured"),
            "unknown evidence class": (lambda r: r.update(evidence_class="simulated"), "evidence_class"),
            "provenance with a non-bool dirty flag": (
                lambda r: r.update(provenance={"built_with_dirty_tree": "yes"}), "built_with_dirty_tree"),
        }
        for name, (change, text) in cases.items():
            with self.subTest(name):
                report = sample()
                change(report)
                problems = er.errors(report)
                self.assertTrue(any(text in problem for problem in problems), (name, problems))


class FileTests(unittest.TestCase):
    def test_write_then_load_round_trips_and_refuses_to_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "nested" / "report.json"
            report = sample()
            er.write_report(report, path)
            self.assertEqual(er.load_report(path), report)
            self.assertTrue(path.read_text(encoding="utf-8").endswith("}\n"))
            with self.assertRaises(er.ReportError):
                er.write_report(report, path)
            report["title"] = "Changed"
            er.write_report(report, path, overwrite=True)
            self.assertEqual(er.load_report(path)["title"], "Changed")
            self.assertEqual([p.name for p in path.parent.iterdir()], ["report.json"])

    def test_write_refuses_an_invalid_report_and_leaves_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "report.json"
            report = sample()
            report["mode"] = "guess"
            with self.assertRaises(er.ReportError):
                er.write_report(report, path)
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_write_does_not_replace_a_report_created_during_the_save(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "report.json"
            mkstemp = tempfile.mkstemp

            def create_competing_report(*args, **kwargs):
                path.write_text("another run's report\n", encoding="utf-8")
                return mkstemp(*args, **kwargs)

            with mock.patch.object(tempfile, "mkstemp", side_effect=create_competing_report):
                with self.assertRaisesRegex(er.ReportError, "already exists"):
                    er.write_report(sample(), path)
            self.assertEqual(path.read_text(encoding="utf-8"), "another run's report\n")
            self.assertEqual(list(Path(folder).iterdir()), [path])

    def test_read_json_rejects_duplicate_keys_nan_and_bad_json(self):
        with tempfile.TemporaryDirectory() as folder:
            for name, text in {"dup": '{"a": 1, "a": 2}', "nan": '{"a": NaN}', "bad": "{"}.items():
                path = Path(folder) / f"{name}.json"
                path.write_text(text, encoding="utf-8")
                with self.subTest(name), self.assertRaises(er.ReportError):
                    er.read_json(path)
            with self.assertRaises(er.ReportError):
                er.read_json(Path(folder) / "missing.json")

    def test_report_path_keeps_ids_inside_the_directory(self):
        self.assertEqual(er.report_path("my-run.1", Path("out")), Path("out") / "my-run.1.json")
        for bad in ("../x", "a/b", "A", "", ".hidden", None, "x" * 65):
            with self.subTest(bad), self.assertRaises(er.ReportError):
                er.report_path(bad)

    def test_fingerprint_ignores_key_order(self):
        self.assertEqual(er.fingerprint({"a": 1, "b": [1, 2]}), er.fingerprint({"b": [1, 2], "a": 1}))
        self.assertNotEqual(er.fingerprint({"a": 1}), er.fingerprint({"a": 2}))
        self.assertTrue(er.fingerprint({}).startswith("sha256:"))

    def test_agrees_with_jsonschema_when_it_is_installed(self):
        try:
            import jsonschema
        except ImportError:
            self.skipTest("jsonschema is not installed")
        validator = jsonschema.Draft202012Validator(er.load_schema(), format_checker=jsonschema.FormatChecker())
        self.assertEqual(list(validator.iter_errors(sample())), [])
        broken = sample()
        broken["results"][0]["pass_rate"]["mean"] = 2
        self.assertTrue(list(validator.iter_errors(broken)))
        self.assertTrue(er.schema_errors(broken))
        json.dumps(er.load_schema())


if __name__ == "__main__":
    unittest.main()
