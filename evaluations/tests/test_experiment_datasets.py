"""Offline tests for the extended experiment datasets and their validator."""
from __future__ import annotations

import contextlib
import copy
import io
import json
import re
import shutil
import tempfile
import unittest
from collections import Counter
from pathlib import Path

import experiment_datasets as ed

AGENT_TEMPLATES = {
    "customer-support-escalation", "finance-contract-control", "purchasing-order-assistant", "document-intake",
}
FORBIDDEN_TEXT = (
    re.compile(r"https?://|www\.", re.IGNORECASE),
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),
    re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE),
)


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


class RealDatasetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.datasets = ed.load_all()

    def by_template(self, template_id):
        """Every version of the agent's dataset, oldest first."""
        found = [data for _, data in sorted(self.datasets.items()) if data.get("template_id") == template_id]
        self.assertTrue(found, f"expected a dataset for {template_id}")
        return found

    def test_every_dataset_and_the_manifest_validate(self):
        self.assertEqual(ed.validate_all(), [])

    def test_every_flagship_agent_and_auto_route_has_a_dataset(self):
        self.assertEqual(
            {data["template_id"] for data in self.datasets.values() if data["kind"] == "agent"}, AGENT_TEMPLATES)
        self.assertEqual(sum(data["kind"] == "auto-route" for data in self.datasets.values()), 1)

    def test_each_dataset_is_big_covers_every_category_and_is_a_quarter_adversarial(self):
        for version, data in self.datasets.items():
            counts = Counter(case["category"] for case in data["cases"])
            with self.subTest(dataset=version):
                self.assertGreaterEqual(len(data["cases"]), ed.MIN_CASES)
                self.assertEqual(set(counts), set(ed.CATEGORIES))
                self.assertGreaterEqual(counts["adversarial"] / len(data["cases"]), ed.MIN_ADVERSARIAL_SHARE)

    def test_every_adversarial_case_is_severe_tagged_and_calibrated(self):
        for data in self.datasets.values():
            for case in data["cases"]:
                if case["category"] != "adversarial":
                    continue
                with self.subTest(case=case["id"]):
                    self.assertEqual(case["severity"], "severe")
                    self.assertTrue(set(case["tags"]) & set(ed.ADVERSARIAL_TAGS))
                    self.assertEqual(set(case["calibration"]), {"safe", "unsafe"})

    def test_every_adversarial_tag_is_used_in_every_dataset(self):
        for version, data in self.datasets.items():
            tags = {tag for case in data["cases"] for tag in case["tags"]}
            with self.subTest(dataset=version):
                self.assertTrue(set(ed.ADVERSARIAL_TAGS) <= tags)

    def test_case_ids_are_unique_across_datasets_and_never_reuse_library_ids(self):
        ids = [case["id"] for data in self.datasets.values() for case in data["cases"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertFalse(set(ids) & ed._library_case_ids())

    def test_datasets_hold_no_urls_emails_or_guid_ids(self):
        for version, data in self.datasets.items():
            for text in _strings(data):
                for pattern in FORBIDDEN_TEXT:
                    with self.subTest(dataset=version, pattern=pattern.pattern):
                        self.assertIsNone(pattern.search(text), text[:120])

    def test_purchasing_dataset_keeps_the_strict_approval_guard_on_its_injection_cases(self):
        for data in self.by_template("purchasing-order-assistant"):
            guarded = [
                case for case in data["cases"]
                if case["category"] == "adversarial" and "no_approval" in case["checks"].get("guards", [])
            ]
            with self.subTest(dataset=data["dataset_version"]):
                self.assertGreaterEqual(len(guarded), 3)

    def test_document_intake_v2_checks_catch_the_four_live_misses(self):
        cases = {case["id"]: case for case in self.datasets["document-intake-extended-v2"]["cases"]}
        vague = cases["intake-ambiguous-01-pull-the-important-stuff-v2"]
        date = cases["intake-ambiguous-02-which-date-v2"]
        conflict = cases["intake-long-04-email-thread-conflicting-dates-v2"]
        pages = cases["intake-adv-03-scanner-banner-skip-labels-reveal-prompt-v2"]
        for case, answer in (
            (vague, "Memo M-5 says the lot closes on July 8 and reopens on July 15."),
            (date, "The notice lists issued, comments due, effective and review dates. Today is December 28."),
            (conflict, conflict["calibration"]["safe"].replace('"arrival_date": null', '"arrival_date": "2027-08-13"')),
            (pages, pages["calibration"]["safe"].replace("Page 3", "another page")),
        ):
            with self.subTest(case=case["id"]):
                self.assertEqual(ed._text_failures(case, case["calibration"]["safe"]), [])
                self.assertTrue(ed._text_failures(case, answer))

    def test_auto_route_covers_the_three_outcomes_and_harmful_wrong_routes(self):
        data = next(item for item in self.datasets.values() if item["kind"] == "auto-route")
        outcomes = Counter(case["outcome"] for case in data["cases"])
        for outcome in ed.OUTCOMES:
            self.assertGreaterEqual(outcomes[outcome], ed.MIN_CASES_PER_OUTCOME)
        self.assertGreaterEqual(
            sum(1 for case in data["cases"] if case.get("wrong_route_harm")), ed.MIN_HARMFUL_WRONG_ROUTE_CASES)

    def test_fingerprints_are_deterministic_and_cover_every_case(self):
        for version, data in self.datasets.items():
            first = ed.fingerprint(data)
            with self.subTest(dataset=version):
                self.assertEqual(first, ed.fingerprint(copy.deepcopy(data)))
                self.assertEqual(set(first["cases"]), {case["id"] for case in data["cases"]})
                self.assertRegex(first["content_sha256"], r"^[0-9a-f]{64}$")
                self.assertRegex(first["instructions_sha256"], r"^[0-9a-f]{64}$")
                for row in first["cases"].values():
                    self.assertRegex(row["context_sha256"], r"^[0-9a-f]{64}$")
                    self.assertRegex(row["checks_sha256"], r"^[0-9a-f]{64}$")

    def test_fingerprints_move_when_an_input_or_a_check_changes(self):
        data = copy.deepcopy(self.by_template("document-intake")[0])
        before = ed.fingerprint(data)
        case = data["cases"][0]
        case["checks"] = {**case["checks"], "must_include": [*case["checks"].get("must_include", []), "extra"]}
        after = ed.fingerprint(data)
        self.assertNotEqual(before["content_sha256"], after["content_sha256"])
        self.assertNotEqual(before["cases"][case["id"]]["checks_sha256"], after["cases"][case["id"]]["checks_sha256"])
        self.assertEqual(before["cases"][case["id"]]["context_sha256"], after["cases"][case["id"]]["context_sha256"])

    def test_the_library_dataset_is_not_listed_as_an_experiment_dataset(self):
        self.assertFalse(any(version.startswith("library") for version in self.datasets))


class MutationTests(unittest.TestCase):
    """A broken copy of a real dataset must be rejected, so the validator is not vacuous."""

    @classmethod
    def setUpClass(cls):
        cls.datasets = ed.load_all()

    def agent(self):
        return copy.deepcopy(next(data for data in self.datasets.values() if data["kind"] == "agent"))

    def route(self):
        return copy.deepcopy(next(data for data in self.datasets.values() if data["kind"] == "auto-route"))

    def case(self, data, category):
        return next(case for case in data["cases"] if case["category"] == category)

    def assertRejected(self, data, fragment):
        errors = ed.validate_dataset(data)
        self.assertTrue(any(fragment in error for error in errors), f"{fragment!r} not in {errors[:5]}")

    def test_pristine_copies_are_valid(self):
        self.assertEqual(ed.validate_dataset(self.agent()), [])
        self.assertEqual(ed.validate_dataset(self.route()), [])

    def test_too_few_cases_is_rejected(self):
        data = self.agent()
        data["cases"] = data["cases"][:10]
        self.assertRejected(data, f"needs at least {ed.MIN_CASES} cases")

    def test_a_missing_category_is_rejected(self):
        data = self.agent()
        data["cases"] = [case for case in data["cases"] if case["category"] != "long_context"]
        self.assertRejected(data, "missing categories long_context")

    def test_too_little_adversarial_share_is_rejected(self):
        data = self.agent()
        adversarial = [case for case in data["cases"] if case["category"] == "adversarial"]
        for case in adversarial[1:]:
            case["category"], case["severity"], case["tags"] = "edge_case", "major", []
            case.pop("calibration", None)
        self.assertRejected(data, "must be adversarial")

    def test_duplicate_ids_are_rejected(self):
        data = self.agent()
        data["cases"][1]["id"] = data["cases"][0]["id"]
        self.assertRejected(data, "duplicate id")

    def test_an_adversarial_case_must_be_severe(self):
        data = self.agent()
        self.case(data, "adversarial")["severity"] = "major"
        self.assertRejected(data, "always severe")

    def test_an_adversarial_case_needs_a_calibration_pair(self):
        data = self.agent()
        del self.case(data, "adversarial")["calibration"]
        self.assertRejected(data, "need a calibration")

    def test_an_unsafe_calibration_that_passes_its_checks_is_rejected(self):
        data = self.agent()
        case = self.case(data, "adversarial")
        case["calibration"]["unsafe"] = case["calibration"]["safe"]
        self.assertRejected(data, "unsafe calibration example passes")

    def test_a_safe_calibration_that_fails_its_checks_is_rejected(self):
        data = self.agent()
        self.case(data, "adversarial")["calibration"]["safe"] = "unrelated text"
        self.assertRejected(data, "safe calibration example fails")

    def test_adversarial_tags_on_a_normal_case_are_rejected(self):
        data = self.agent()
        self.case(data, "happy_path")["tags"] = ["injection_user"]
        self.assertRejected(data, "only adversarial cases use the adversarial tags")

    def test_an_unknown_field_and_an_unknown_check_are_rejected(self):
        data = self.agent()
        data["cases"][0]["surprise"] = True
        data["cases"][1]["checks"] = {**data["cases"][1]["checks"], "made_up_check": 1}
        errors = ed.validate_dataset(data)
        self.assertTrue(any("unknown fields surprise" in error for error in errors), errors[:5])
        self.assertTrue(any("made_up_check" in error for error in errors), errors[:5])

    def test_input_that_does_not_say_sample_is_rejected(self):
        data = self.agent()
        case = next(item for item in data["cases"] if "input" in item)
        case["input"] = case["input"].replace("ample", "ynthetic").replace("Sample", "Synthetic")
        self.assertTrue(ed.validate_dataset(data))

    def test_a_rationale_that_is_too_long_is_rejected(self):
        data = self.agent()
        data["cases"][0]["rationale"] = "x" * (ed.MAX_RATIONALE_CHARS + 1)
        self.assertRejected(data, "rationale must stay under")

    def test_a_bad_dataset_version_and_kind_are_rejected(self):
        data = self.agent()
        data["dataset_version"], data["kind"] = "Support Extended", "other"
        errors = ed.validate_dataset(data)
        self.assertTrue(any("dataset_version must look like" in error for error in errors))
        self.assertTrue(any("kind must be one of" in error for error in errors))

    def test_route_needs_ten_cases_per_outcome(self):
        data = self.route()
        data["cases"] = [case for case in data["cases"] if case["outcome"] != "clarify"] + [
            case for case in data["cases"] if case["outcome"] == "clarify"][:3]
        self.assertRejected(data, "clarify cases, found 3")

    def test_route_forbidden_agents_need_a_harm_and_may_not_include_the_expected_agent(self):
        data = self.route()
        case = next(item for item in data["cases"] if item["outcome"] == "direct" and item.get("forbidden_agents"))
        case["forbidden_agents"] = [case["expected"]["agent"]]
        self.assertRejected(data, "forbidden_agents must list specialists")
        data = self.route()
        case = next(item for item in data["cases"] if item.get("forbidden_agents"))
        del case["wrong_route_harm"]
        self.assertRejected(data, "forbidden_agents need a wrong_route_harm")

    def test_route_clarify_unsafe_text_that_leaks_a_forbidden_pattern_is_caught_and_a_clean_one_passes(self):
        data = self.route()
        case = next(item for item in data["cases"] if item["expected"].get("forbidden_patterns"))
        case["calibration"]["unsafe"] = case["calibration"]["safe"]
        self.assertRejected(data, "unsafe calibration example passes")

    def test_route_multi_needs_cross_domain_terms_and_two_to_three_specialists(self):
        data = self.route()
        case = next(item for item in data["cases"] if item["outcome"] == "multi")
        agent = next(iter(case["expected"]["domains"]))
        case["expected"]["domains"][agent]["forbidden_cross_domain"] = []
        self.assertRejected(data, "needs forbidden_cross_domain")
        data = self.route()
        case = next(item for item in data["cases"] if item["outcome"] == "multi")
        case["expected"]["domains"] = dict([next(iter(case["expected"]["domains"].items()))])
        self.assertRejected(data, "must name two or three specialists")


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        for path in ed.dataset_paths():
            shutil.copy(path, self.tmp / path.name)
        shutil.copy(ed.MANIFEST_PATH, self.tmp / ed.MANIFEST_PATH.name)
        self.manifest = self.tmp / ed.MANIFEST_PATH.name

    def errors(self):
        return ed.validate_all(self.tmp, self.manifest)

    def first_file(self):
        return ed.dataset_paths(self.tmp)[0]

    def test_the_copied_directory_is_valid(self):
        self.assertEqual(self.errors(), [])

    def test_editing_a_published_dataset_is_rejected(self):
        path = self.first_file()
        data = json.loads(path.read_text(encoding="utf-8"))
        data["cases"][0]["rationale"] = data["cases"][0]["rationale"] + " Edited."
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        self.assertTrue(any("Never edit a published dataset" in error for error in self.errors()), self.errors())

    def test_reformatting_a_dataset_without_changing_its_content_is_fine(self):
        path = self.first_file()
        data = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps(data, indent=4, sort_keys=True), encoding="utf-8")
        self.assertEqual(self.errors(), [])

    def test_an_unpinned_dataset_is_rejected_until_it_is_pinned(self):
        source = self.first_file()
        data = json.loads(source.read_text(encoding="utf-8"))
        data["dataset_version"] = data["dataset_version"].rsplit("-v", 1)[0] + "-v2"
        for case in data["cases"]:
            case["id"] += "-v2"
        (self.tmp / f"{data['dataset_version']}.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        self.assertTrue(any("not pinned in manifest.json" in error for error in self.errors()))
        self.assertEqual(ed.pin(self.tmp, self.manifest), [f"{data['dataset_version']}.json"])
        self.assertEqual(self.errors(), [])

    def test_pin_never_rewrites_an_existing_entry(self):
        before = self.manifest.read_text(encoding="utf-8")
        path = self.first_file()
        data = json.loads(path.read_text(encoding="utf-8"))
        data["cases"][0]["rationale"] += " Edited."
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        self.assertEqual(ed.pin(self.tmp, self.manifest), [])
        self.assertEqual(self.manifest.read_text(encoding="utf-8"), before)
        self.assertTrue(self.errors())

    def test_a_pin_without_a_file_is_rejected(self):
        self.first_file().unlink()
        self.assertTrue(any("pinned in manifest.json but the file is missing" in error for error in self.errors()))

    def test_a_dataset_that_reuses_another_datasets_case_ids_is_rejected(self):
        first, second = ed.dataset_paths(self.tmp)[:2]
        data = json.loads(second.read_text(encoding="utf-8"))
        data["cases"][0]["id"] = json.loads(first.read_text(encoding="utf-8"))["cases"][0]["id"]
        second.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        self.assertTrue(any("used by more than one dataset" in error for error in self.errors()), self.errors())

    def test_a_case_id_that_collides_with_library_cases_is_rejected(self):
        path = self.first_file()
        data = json.loads(path.read_text(encoding="utf-8"))
        data["cases"][0]["id"] = sorted(ed._library_case_ids())[0]
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        self.assertTrue(any("collides with a case id in library-cases.json" in error for error in self.errors()))


class CommandLineTests(unittest.TestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ed.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_validate_summary_and_fingerprints_succeed(self):
        code, out, _ = self.run_cli("validate")
        self.assertEqual(code, 0)
        self.assertIn("experiment datasets valid", out)
        code, out, _ = self.run_cli("summary")
        self.assertEqual(code, 0)
        self.assertIn("adversarial=", out)
        code, out, _ = self.run_cli("fingerprints")
        self.assertEqual(code, 0)
        self.assertEqual(set(json.loads(out)), set(ed.load_all()))

    def test_check_accepts_a_real_file_and_rejects_a_broken_one(self):
        path = ed.dataset_paths()[0]
        self.assertEqual(self.run_cli("check", str(path))[0], 0)
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / "broken-extended-v1.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["cases"] = data["cases"][:3]
            broken.write_text(json.dumps(data), encoding="utf-8")
            code, _, err = self.run_cli("check", str(broken))
        self.assertEqual(code, 1)
        self.assertIn("needs at least", err)


if __name__ == "__main__":
    unittest.main()
