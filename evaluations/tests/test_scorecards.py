import contextlib
import copy
import datetime
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import scorecards
from agent_runtime import main as runtime
from agent_templates import RETIRED_TEMPLATES, TEMPLATE_METADATA, TEMPLATES
# scorecards puts workbench/agent_runtime on sys.path, which this import needs.
import demo_tools

RUNS_PER_CASE = 5
RECORDED_ON = "2026-09-29"
INTAKE = "document-intake"
INTAKE_SAMPLE = "document-intake-sample-policy-qa"
INTAKE_SECOND = "document-intake-due-date-conflict"
INTAKE_GOOD = (
    "Employee Handbook Section 4.2 lists 15 business days, while Finance Travel Memo TM-2027-03 changes the "
    "deadline to 10 business days effective April 2027. A $650 trip exceeds $500 and requires written manager "
    "approval. The daily meal allowance is not listed. Which policy applies and can you share the Per Diem Schedule?"
)
FINANCE_SAMPLE = "finance-contract-control-sample-conflict"
SUPPORT_ID = "customer-support-escalation"
SUPPORT_MULTI = "customer-support-escalation-unknown-account"
PURCHASING_ID = "purchasing-order-assistant"
PURCHASING_SAMPLE = "purchasing-order-assistant-sample-split-overbudget"
PRICES = json.loads(scorecards.PRICES.read_text(encoding="utf-8"))


def cases_file(folder, case_ids):
    """A cases file holding only these cases, so a test can record answers for just those."""
    data = scorecards.load_cases()
    data["cases"] = [case for case in data["cases"] if case["id"] in case_ids]
    path = Path(folder) / "cases.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


class ScorecardTests(unittest.TestCase):
    def test_the_labs_copy_matches_the_recorded_evidence(self):
        self.assertEqual(
            scorecards.OUTPUT.read_text(encoding="utf-8"), scorecards.render(scorecards.build()),
            "Run: python evaluations/scorecards.py write",
        )

    def test_an_agents_test_date_is_the_latest_date_recorded_on_its_rows(self):
        self.assertFalse(hasattr(scorecards, "TESTED_ON"), "dates come from the recorded rows, not a constant")
        template_of = {case["id"]: case["template_id"] for case in scorecards.load_cases()["cases"]}
        latest = {}
        for path in (scorecards.ANSWERS, scorecards.METRICS, scorecards.REPEATS):
            for row in scorecards._lines(path):
                template_id = template_of[row["case_id"]]
                latest[template_id] = max(latest.get(template_id, ""), row["recorded_on"])
        cards = scorecards.build()["scorecards"]
        self.assertEqual({card["template_id"]: card["tested_on"] for card in cards}, latest)

    def test_every_recorded_case_has_a_result_and_a_summary(self):
        result = scorecards.build()
        recorded = {row["case_id"] for row in scorecards._lines(scorecards.ANSWERS)}
        self.assertTrue(recorded)
        self.assertEqual(sum(len(card["cases"]) for card in result["scorecards"]), len(recorded))
        for card in result["scorecards"]:
            summary = card["summary"]
            self.assertEqual(summary["cases"], len(card["cases"]))
            self.assertEqual(summary["passed"], sum(item["passed"] for item in card["cases"]))
            self.assertEqual(card["signed_off"], card["signed_off_by"] is not None)
            self.assertEqual(card["signed_off"], card["signed_off_on"] is not None)
            for item in card["cases"]:
                self.assertEqual(item["passed"], not item["notes"])
                self.assertGreater(item["cost_usd"], 0)

    def test_later_runs_replace_earlier_answers(self):
        case_id = INTAKE_SAMPLE
        metric = {"model": "gpt-5.4", "seconds": 1.0, "input_tokens": 10, "cached_tokens": 0, "output_tokens": 5,
                  "recorded_on": RECORDED_ON}
        with tempfile.TemporaryDirectory() as folder:
            def write(name, records):
                path = Path(folder) / name
                path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
                return path

            first = write("first.jsonl", [{"case_id": case_id, "text": "Nothing useful.", "receipts": [],
                                           "recorded_on": RECORDED_ON}])
            second = write("second.jsonl", [{
                "case_id": case_id, "recorded_on": RECORDED_ON, "receipts": [],
                "text": INTAKE_GOOD}])
            metrics = write("metrics.jsonl", [{"case_id": case_id, **metric}])

            def card(runs):
                return scorecards.build(cases_path=cases_file(folder, {case_id}), runs=runs, metrics_path=metrics,
                                        repeats_path=None, verify_instructions=False,
                                        verify_context=False)["scorecards"][0]

            self.assertFalse(card((("first", first),))["cases"][0]["passed"])
            self.assertEqual(card((("first", first),))["answers_from"], "first")
            replaced = card((("first", first), ("second", second)))
            self.assertTrue(replaced["cases"][0]["passed"])
            self.assertEqual(replaced["answers_from"], "second")

    def test_a_sign_off_covers_only_the_answers_the_reviewer_read(self):
        case_id = INTAKE_SAMPLE
        metric = {"model": "gpt-5.4", "seconds": 1.0, "input_tokens": 10, "cached_tokens": 0, "output_tokens": 5,
                  "recorded_on": RECORDED_ON}
        with tempfile.TemporaryDirectory() as folder:
            def write(name, records):
                path = Path(folder) / name
                path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
                return path

            read = write("read.jsonl", [{"case_id": case_id, "recorded_on": RECORDED_ON, "receipts": [],
                                         "text": INTAKE_GOOD}])
            changed = write("changed.jsonl", [{"case_id": case_id, "recorded_on": RECORDED_ON, "receipts": [],
                                               "text": "A different answer."}])
            metrics = write("metrics.jsonl", [{"case_id": case_id, **metric}])
            signoffs = Path(folder) / "signoffs.json"
            options = {"cases_path": cases_file(folder, {case_id}), "metrics_path": metrics,
                       "signoffs_path": signoffs, "repeats_path": None, "verify_instructions": False,
                       "verify_context": False}
            runs = (("run", read),)

            self.assertFalse(scorecards.build(runs=runs, **options)["scorecards"][0]["signed_off"])
            scorecards.record_signoff("Pat Reviewer", "2026-09-30", [INTAKE], path=signoffs, runs=runs,
                                      cases_path=options["cases_path"], metrics_path=metrics, repeats_path=None)
            card = scorecards.build(runs=runs, **options)["scorecards"][0]
            self.assertEqual((card["signed_off"], card["signed_off_by"], card["signed_off_on"]),
                             (True, "Pat Reviewer", "2026-09-30"))
            with self.assertRaisesRegex(ValueError, "read them again"):
                scorecards.build(runs=(("run", changed),), **options)

    def test_signoff_all_replaces_a_stale_signoff_but_a_normal_build_still_rejects_it(self):
        case_ids = {INTAKE_SAMPLE: INTAKE, FINANCE_SAMPLE: "finance-contract-control",
                    PURCHASING_SAMPLE: PURCHASING_ID}
        metric = {"model": "gpt-5.4", "seconds": 1.0, "input_tokens": 10, "cached_tokens": 0, "output_tokens": 5,
                  "recorded_on": RECORDED_ON}
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)

            def answers_file(name, changed=()):
                path = folder / name
                path.write_text("".join(json.dumps({
                    "case_id": case_id, "recorded_on": RECORDED_ON, "receipts": [],
                    "text": ("A changed answer. " if case_id in changed else "") + "Answer for " + case_id,
                }) + "\n" for case_id in case_ids), encoding="utf-8")
                return path

            read = answers_file("read.jsonl")
            metrics = folder / "metrics.jsonl"
            metrics.write_text("".join(json.dumps({"case_id": case_id, **metric}) + "\n" for case_id in case_ids),
                               encoding="utf-8")
            signoffs, output = folder / "signoffs.json", folder / "scorecards.json"
            options = {"cases_path": cases_file(folder, set(case_ids)), "metrics_path": metrics,
                       "signoffs_path": signoffs, "repeats_path": None, "verify_instructions": False,
                       "verify_context": False}
            real_build, real_record = scorecards.build, scorecards.record_signoff
            runs = (("run", read),)

            scorecards.record_signoff("Old Reviewer", "2026-09-30", [INTAKE, "finance-contract-control"],
                                      path=signoffs, cases_path=options["cases_path"], runs=runs,
                                      metrics_path=metrics, repeats_path=None)
            # One agent's answer changes after it was signed off, one stays current, one was never signed off.
            runs = (("run", answers_file("changed.jsonl", changed={FINANCE_SAMPLE})),)

            def build(**keywords):
                return real_build(runs=runs, **{**options, **keywords})

            def record(reviewer, reviewed_on, template_ids, **keywords):
                return real_record(reviewer, reviewed_on, template_ids, path=signoffs,
                                   cases_path=options["cases_path"], runs=runs, metrics_path=metrics,
                                   repeats_path=None)

            def command(*arguments):
                with (mock.patch.object(scorecards, "build", build), mock.patch.object(scorecards, "OUTPUT", output),
                      mock.patch.object(scorecards, "record_signoff", record),
                      mock.patch.object(scorecards, "HERE", folder / "evaluations"),
                      contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())):
                    return scorecards.main(list(arguments))

            with self.assertRaisesRegex(ValueError, "finance-contract-control: the answers changed after the sign-off"):
                build()
            self.assertEqual(len(build(verify_signoffs=False)["scorecards"]), 3)

            # Naming only an agent that is current leaves the stale sign-off in place, and says so plainly.
            with self.assertRaises(SystemExit) as raised:
                command("signoff", "--reviewer", "Pat Reviewer", "--on", "2026-10-01", PURCHASING_ID)
            self.assertEqual(raised.exception.code, 2)
            self.assertFalse(output.exists())

            self.assertEqual(command("signoff", "--reviewer", "Pat Reviewer", "--on", "2026-10-01", "--all"), 0)
            cards = {card["template_id"]: card for card in build()["scorecards"]}
            self.assertEqual({card["signed_off_by"] for card in cards.values()}, {"Pat Reviewer"})
            self.assertEqual({card["signed_off_on"] for card in cards.values()}, {"2026-10-01"})
            self.assertEqual(sorted(cards), sorted(set(case_ids.values())))
            self.assertTrue(output.exists())

            # The sign-off records the answers read now; a later change to them is rejected again.
            runs = (("run", answers_file("later.jsonl", changed={INTAKE_SAMPLE})),)
            with self.assertRaisesRegex(ValueError, f"{INTAKE}: the answers changed after the sign-off"):
                build()

    def test_a_sign_off_needs_a_named_reviewer_a_real_date_and_a_known_agent(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "signoffs.json"
            for reviewer, date, agents in (
                ("", "2026-09-30", [INTAKE]),
                ("Pat Reviewer", "30/09/2026", [INTAKE]),
                ("Pat Reviewer", "2026-09-30", ["no-such-agent"]),
                ("Pat Reviewer", "2026-09-30", []),
            ):
                with self.assertRaises(ValueError):
                    scorecards.record_signoff(reviewer, date, agents, path=path)
            self.assertFalse(path.exists())

    def sign(self, evidence, on="2026-10-05", today="2026-10-10"):
        """Record a sign-off for the document-intake evidence, as a reviewer would on `today`."""
        with mock.patch.object(scorecards, "_today", return_value=today):
            return scorecards.record_signoff(
                "Pat Reviewer", on, [INTAKE], path=evidence["signoffs_path"], runs=evidence["runs"],
                cases_path=evidence["cases_path"], metrics_path=evidence["metrics_path"],
                repeats_path=evidence["repeats_path"])

    def build_signed(self, evidence, today="2026-10-10", **options):
        with mock.patch.object(scorecards, "_today", return_value=today):
            return scorecards.build(**{**evidence, **options})

    def test_a_sign_off_can_not_be_dated_in_the_future_or_before_the_answers_it_covers_were_recorded(self):
        with tempfile.TemporaryDirectory() as folder:
            # The repeat run was recorded after the first answer, so the newest row sets the earliest date.
            evidence = self.evidence(folder, INTAKE_GOOD, [(2, INTAKE_GOOD, {"recorded_on": "2026-10-05"})])
            for label, on, message in (
                ("tomorrow", "2026-10-11", "the review date 2026-10-11 is in the future (today is 2026-10-10 UTC)"),
                ("after the first answer but before a repeat", "2026-10-04",
                 "the review date 2026-10-04 is before the answers it covers were recorded (2026-10-05)"),
            ):
                with self.subTest(label), self.assertRaisesRegex(ValueError, re.escape(f"{INTAKE}: {message}")):
                    self.sign(evidence, on=on)
                self.assertFalse(evidence["signoffs_path"].exists())
            self.sign(evidence, on="2026-10-05")
            self.assertEqual(self.build_signed(evidence)["scorecards"][0]["signed_off_on"], "2026-10-05")
            self.sign(evidence, on="2026-10-10")

    def test_one_agent_with_a_bad_date_stops_the_whole_sign_off_before_anything_is_written(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            rows = {INTAKE_SAMPLE: "2026-09-29", FINANCE_SAMPLE: "2026-10-05"}
            files = {}
            for name, records in (
                ("answers.jsonl", [{"case_id": case_id, "text": "x", "receipts": [], "recorded_on": date}
                                   for case_id, date in rows.items()]),
                ("metrics.jsonl", [{"case_id": case_id, "model": "gpt-5.4", "seconds": 1.0, "input_tokens": 10,
                                    "cached_tokens": 0, "output_tokens": 5, "recorded_on": date}
                                   for case_id, date in rows.items()]),
            ):
                files[name] = folder / name
                files[name].write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
            signoffs = folder / "signoffs.json"
            options = {"path": signoffs, "cases_path": cases_file(folder, set(rows)), "runs": (("run", files["answers.jsonl"]),),
                       "metrics_path": files["metrics.jsonl"], "repeats_path": None}
            with mock.patch.object(scorecards, "_today", return_value="2026-10-10"):
                scorecards.record_signoff("Pat Reviewer", "2026-09-30", [INTAKE], **options)
                before = signoffs.read_bytes()
                with self.assertRaisesRegex(ValueError, "finance-contract-control: .*before the answers it covers"):
                    scorecards.record_signoff("Pat Reviewer", "2026-10-01", [INTAKE, "finance-contract-control"],
                                              **options)
            self.assertEqual(signoffs.read_bytes(), before)

    def test_a_hand_edited_sign_off_file_is_held_to_the_same_rules(self):
        with tempfile.TemporaryDirectory() as folder:
            evidence = self.evidence(folder, INTAKE_GOOD, [(2, INTAKE_GOOD, {"recorded_on": "2026-10-05"})])
            self.sign(evidence)
            path = evidence["signoffs_path"]
            original = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(set(original["signoffs"][0]),
                             {"template_id", "reviewer", "reviewed_on", "answers_sha256", "checks_sha256"})
            for label, changes, message in (
                ("a future date", {"reviewed_on": "2026-10-11"}, "is in the future"),
                ("a date before the answers were recorded", {"reviewed_on": "2026-10-04"},
                 "before the answers it covers were recorded"),
                ("no checks digest", {"checks_sha256": None}, "invalid or repeated sign-off"),
                ("a checks digest that is not a digest", {"checks_sha256": "abc"}, "invalid or repeated sign-off"),
                ("an answers digest that is not a digest", {"answers_sha256": "abc"}, "invalid or repeated sign-off"),
            ):
                record = copy.deepcopy(original)
                record["signoffs"][0].update(changes)
                path.write_text(json.dumps(record), encoding="utf-8")
                with self.subTest(label), self.assertRaisesRegex(ValueError, message):
                    self.build_signed(evidence)
            path.write_text(json.dumps(original), encoding="utf-8")
            self.assertTrue(self.build_signed(evidence)["scorecards"][0]["signed_off"])

    def test_a_sign_off_covers_every_run_and_every_fingerprint_not_just_the_first_answer(self):
        stamp = {"instructions_sha256": "a" * 64, "context_sha256": "b" * 64}
        other = "c" * 64
        cases = {"sample": {"template_id": SUPPORT_ID}}

        def digest(answer=None, repeat=None, metric=None, extra_run=False):
            first = {"text": "First", "receipts": [], **stamp, **(answer or {})}
            second = {"text": "Second", "receipts": [], **stamp, **(repeat or {})}
            runs = {2: second, **({3: dict(second)} if extra_run else {})}
            return scorecards.template_digests(
                cases, {"sample": ("direct", first)}, {"sample": runs}, {"sample": {**stamp, **(metric or {})}}
            )[SUPPORT_ID]

        base = digest()
        self.assertEqual(base, digest())
        for label, changes in (
            ("the first answer", {"answer": {"text": "Other"}}),
            ("the first receipts", {"answer": {"receipts": [{"tool": "lookup"}]}}),
            ("the first instructions", {"answer": {"instructions_sha256": other}}),
            ("the first context", {"answer": {"context_sha256": other}}),
            ("a repeat answer", {"repeat": {"text": "Other"}}),
            ("a repeat's receipts", {"repeat": {"receipts": [{"tool": "lookup"}]}}),
            ("a repeat's instructions", {"repeat": {"instructions_sha256": other}}),
            ("a repeat's context", {"repeat": {"context_sha256": other}}),
            ("the metrics row's instructions", {"metric": {"instructions_sha256": other}}),
            ("the metrics row's context", {"metric": {"context_sha256": other}}),
            ("one more repeat", {"extra_run": True}),
        ):
            with self.subTest(label):
                self.assertNotEqual(base, digest(**changes))

    def test_a_changed_repeat_run_or_receipt_voids_the_sign_off(self):
        with tempfile.TemporaryDirectory() as folder:
            evidence = self.evidence(folder, INTAKE_GOOD, [(2, INTAKE_GOOD)])
            self.sign(evidence)
            self.assertTrue(self.build_signed(evidence)["scorecards"][0]["signed_off"])
            repeats = evidence["repeats_path"]
            original = repeats.read_text(encoding="utf-8")
            for label, change in (
                ("the answer of a repeat", {"text": INTAKE_GOOD + " Also noted."}),
                ("the receipts of a repeat", {"receipts": [{"tool": "lookup_vendor_contract"}]}),
            ):
                row = {**json.loads(original), **change}
                repeats.write_text(json.dumps(row) + "\n", encoding="utf-8")
                with self.subTest(label), self.assertRaisesRegex(
                        ValueError, f"{INTAKE}: the answers changed after the sign-off; read them again"):
                    self.build_signed(evidence)

    def test_changing_checks_or_rubric_keeps_rows_valid_but_needs_a_new_sign_off(self):
        case = next(item for item in scorecards.load_cases()["cases"] if item["id"] == INTAKE_SAMPLE)
        with tempfile.TemporaryDirectory() as folder:
            evidence = self.evidence(folder, INTAKE_GOOD, [(2, INTAKE_GOOD)], context=scorecards.context_digest(case))
            self.sign(evidence)
            self.assertTrue(self.build_signed(evidence)["scorecards"][0]["signed_off"])
            cases_path = evidence["cases_path"]
            original = json.loads(cases_path.read_text(encoding="utf-8"))
            for label, change in (
                ("a check", lambda item: item["checks"].update(must_include=["4.2"])),
                ("the rubric", lambda item: item.update(rubric=item["rubric"] + " Also cite the memo.")),
            ):
                data = copy.deepcopy(original)
                change(data["cases"][0])
                cases_path.write_text(json.dumps(data), encoding="utf-8")
                with self.subTest(label):
                    # The rows are still the ones recorded for this input, and are scored again with the new checks.
                    self.assertEqual(scorecards.context_digest(data["cases"][0]), scorecards.context_digest(case))
                    self.assertFalse(self.build_signed(evidence, signoffs_path=Path(folder) / "unsigned.json")
                                     ["scorecards"][0]["signed_off"])
                    with self.assertRaisesRegex(
                            ValueError, f"{INTAKE}: the checks or rubric changed after the sign-off; read the answers"):
                        self.build_signed(evidence)
                    self.sign(evidence)
                    self.assertTrue(self.build_signed(evidence)["scorecards"][0]["signed_off"])
                    cases_path.write_text(json.dumps(original), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "the checks or rubric changed after the sign-off"):
                        self.build_signed(evidence)
                    self.sign(evidence)

    def test_the_sign_off_checks_digest_follows_every_turns_checks_and_rubric_and_nothing_else(self):
        case = next(item for item in scorecards.load_cases()["cases"] if item["id"] == SUPPORT_MULTI)
        cases, answers = {SUPPORT_MULTI: case}, {SUPPORT_MULTI: ("direct", {})}
        before = scorecards.checks_digests(cases, answers)
        self.assertEqual(set(before), {SUPPORT_ID})
        for label, change in (
            ("the checks", lambda item: item["checks"].update(asks_question=False)),
            ("the rubric", lambda item: item.update(rubric="Something else.")),
            ("a follow-up's checks", lambda item: item["follow_ups"][0]["checks"].update(must_include=["other"])),
            ("a follow-up's rubric", lambda item: item["follow_ups"][0].update(rubric="Something else.")),
        ):
            changed = copy.deepcopy(case)
            change(changed)
            with self.subTest(label):
                self.assertNotEqual(scorecards.checks_digests({SUPPORT_MULTI: changed}, answers), before)
        for label, change in (
            ("the input", lambda item: item.update(input=item["input"] + " More.")),
            ("a follow-up's input", lambda item: item["follow_ups"][0].update(input="Another question.")),
        ):
            changed = copy.deepcopy(case)
            change(changed)
            with self.subTest(label):
                self.assertEqual(scorecards.checks_digests({SUPPORT_MULTI: changed}, answers), before)

    def test_the_review_date_defaults_to_today_in_utc(self):
        class Clock(datetime.datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2026, 10, 2, 23, 30, tzinfo=datetime.timezone.utc).astimezone(tz)

        with mock.patch.object(scorecards, "datetime", SimpleNamespace(datetime=Clock, timezone=datetime.timezone)):
            self.assertEqual(scorecards._today(), "2026-10-02")

        recorded = []

        def record(reviewer, reviewed_on, template_ids, **keywords):
            recorded.append(reviewed_on)
            return list(template_ids)

        with tempfile.TemporaryDirectory() as folder:
            with (mock.patch.object(scorecards, "_today", return_value="2026-10-02"),
                  mock.patch.object(scorecards, "record_signoff", record),
                  mock.patch.object(scorecards, "build", return_value={"scorecards": []}),
                  mock.patch.object(scorecards, "OUTPUT", Path(folder) / "scorecards.json"),
                  mock.patch.object(scorecards, "HERE", Path(folder) / "evaluations"),
                  contextlib.redirect_stdout(io.StringIO())):
                self.assertEqual(scorecards.main(["signoff", "--reviewer", "Pat Reviewer", INTAKE]), 0)
        self.assertEqual(recorded, ["2026-10-02"])

    def test_the_recorded_answers_come_from_one_direct_run(self):
        cards = scorecards.build()["scorecards"]
        self.assertEqual({card["answers_from"] for card in cards}, {"direct"})

    def test_every_case_ran_five_times_and_passes_only_if_every_run_did(self):
        for card in scorecards.build()["scorecards"]:
            self.assertEqual(card["summary"]["runs_per_case"], RUNS_PER_CASE, card["template_id"])
            self.assertEqual(card["summary"]["runs"], RUNS_PER_CASE * card["summary"]["cases"])
            for item in card["cases"]:
                self.assertEqual(item["runs"], RUNS_PER_CASE, item["id"])
                self.assertEqual(item["passed"], item["runs_passed"] == item["runs"], item["id"])

    def test_an_agent_is_marked_reviewed_only_after_a_person_signed_off_and_every_run_passed(self):
        cards = {card["template_id"]: card for card in scorecards.build()["scorecards"]}
        listed = sorted(key for key in TEMPLATE_METADATA if key in TEMPLATES and key not in RETIRED_TEMPLATES)
        self.assertTrue(listed)
        for template_id in listed:
            card = cards.get(template_id)
            if card is None:
                self.assertNotEqual(
                    TEMPLATE_METADATA[template_id]["readiness"], "reviewed",
                    f"{template_id}: cannot be marked Reviewed without recorded signed-off evaluation runs",
                )
                continue
            summary = card["summary"]
            earned = card["signed_off"] and summary["runs_passed"] == summary["runs"]
            self.assertEqual(
                TEMPLATE_METADATA[template_id]["readiness"] == "reviewed", earned,
                f"{template_id}: mark it Reviewed in agent_templates/ exactly when a person has signed off "
                f"its answers and every run passed (signed off: {card['signed_off']}, "
                f"runs passed: {summary['runs_passed']} of {summary['runs']})")

    def test_a_case_passes_only_when_every_run_passes(self):
        good = INTAKE_GOOD
        with tempfile.TemporaryDirectory() as folder:
            evidence = self.evidence(folder, good, [(2, good), (3, "Nothing useful.")])
            card = scorecards.build(**evidence)["scorecards"][0]
            item = card["cases"][0]
            self.assertEqual((item["runs"], item["runs_passed"], item["passed"]), (3, 2, False))
            self.assertTrue(item["notes"] and all(note.startswith("Run 3: ") for note in item["notes"]))
            self.assertEqual((card["summary"]["cases"], card["summary"]["passed"]), (1, 0))
            self.assertEqual((card["summary"]["runs_per_case"], card["summary"]["runs"], card["summary"]["runs_passed"]),
                             (3, 3, 2))
            evidence = self.evidence(folder, good, [(2, good), (3, good)])
            item = scorecards.build(**evidence)["scorecards"][0]["cases"][0]
            self.assertEqual((item["runs"], item["runs_passed"], item["passed"], item["notes"]), (3, 3, True, []))

    def test_a_single_run_keeps_its_notes_unprefixed(self):
        with tempfile.TemporaryDirectory() as folder:
            evidence = self.evidence(folder, "Nothing useful.", [])
            item = scorecards.build(**evidence)["scorecards"][0]["cases"][0]
            self.assertEqual(item["runs"], 1)
            self.assertTrue(item["notes"] and not any(note.startswith("Run ") for note in item["notes"]))

    def test_time_and_cost_come_from_every_run(self):
        good = INTAKE_GOOD
        with tempfile.TemporaryDirectory() as folder:
            evidence = self.evidence(folder, good, [(2, good, {"seconds": 5.0, "input_tokens": 30}),
                                                    (3, good, {"seconds": 9.0, "input_tokens": 50})])
            card = scorecards.build(**evidence)["scorecards"][0]
            item = card["cases"][0]
            self.assertEqual(item["seconds"], 5.0)
            self.assertEqual(item["input_tokens"], 30)
            self.assertEqual(card["summary"]["median_seconds"], 5.0)
            self.assertAlmostEqual(item["cost_usd"], sum(
                scorecards.token_cost(PRICES, "gpt-5.4", tokens, 0, 5) for tokens in (10, 30, 50)) / 3, delta=1e-6)

    def test_repeat_runs_must_be_well_formed(self):
        good = INTAKE_GOOD
        with tempfile.TemporaryDirectory() as folder:
            cases = (
                ("an unknown case", [(2, good)], {"case_id": "no-such-case"}, "unknown case_id"),
                ("run 1 again", [(1, good)], {}, "run number of 2 or more"),
                ("a repeated run", [(2, good), (2, good)], {}, "more than once"),
                ("a different model", [(2, good, {"model": "gpt-4.1"})], {}, "different model"),
                ("a missing metric", [(2, good, {"seconds": None})], {}, "seconds must be a number"),
                ("a case with no recorded answer", [(2, good)], {"case_id": INTAKE_SECOND},
                 "no recorded answer"),
            )
            for name, repeats, changes, message in cases:
                with self.subTest(name), self.assertRaisesRegex(ValueError, message):
                    scorecards.build(**self.evidence(folder, good, repeats, changes))

    def test_a_case_with_no_recorded_answer_fails_the_build_instead_of_vanishing(self):
        good = INTAKE_GOOD
        with tempfile.TemporaryDirectory() as folder:
            evidence = self.evidence(folder, good, [])
            self.assertEqual(len(scorecards.build(**evidence)["scorecards"][0]["cases"]), 1)
            # Partial recording for a template fails closed; completely unrecorded templates are omitted honestly.
            evidence["cases_path"] = cases_file(folder, {INTAKE_SAMPLE, INTAKE_SECOND, FINANCE_SAMPLE})
            with self.assertRaises(ValueError) as caught:
                scorecards.build(**evidence)
            message = str(caught.exception)
            self.assertTrue(message.startswith("no recorded answer for "), message)
            self.assertIn(INTAKE_SECOND, message)
            self.assertNotIn(INTAKE_SAMPLE, message)
            # When another template has zero recorded rows at all, it is omitted while complete templates build.
            evidence["cases_path"] = cases_file(folder, {INTAKE_SAMPLE, FINANCE_SAMPLE})
            built = scorecards.build(**evidence)["scorecards"]
            self.assertEqual([card["template_id"] for card in built], [INTAKE])

    def test_a_case_has_one_answer_and_one_metrics_row_in_a_file(self):
        good = INTAKE_GOOD
        with tempfile.TemporaryDirectory() as folder:
            for name, message in (("answers.jsonl", "has an answer more than once"),
                                  ("metrics.jsonl", "has a metrics row more than once")):
                evidence = self.evidence(folder, good, [])
                path = Path(folder) / name
                path.write_text(path.read_text(encoding="utf-8") * 2, encoding="utf-8")
                with self.subTest(name), self.assertRaisesRegex(ValueError, f"{name}: {INTAKE_SAMPLE} {message}"):
                    scorecards.build(**evidence)
            # A sign-off covers the exact answers a person read, so an ambiguous file can't be signed off.
            evidence = self.evidence(folder, good, [])
            answers, signoffs = Path(folder) / "answers.jsonl", Path(folder) / "signed.json"
            answers.write_text(answers.read_text(encoding="utf-8") * 2, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, f"answers.jsonl: {INTAKE_SAMPLE} has an answer more than once"):
                scorecards.record_signoff("Pat Reviewer", "2026-09-30", [INTAKE], path=signoffs,
                                          runs=evidence["runs"], cases_path=evidence["cases_path"],
                                          metrics_path=evidence["metrics_path"], repeats_path=evidence["repeats_path"])
            self.assertFalse(signoffs.exists())

    def test_answers_must_come_from_the_instructions_the_lab_serves(self):
        good = INTAKE_GOOD
        current = scorecards.instructions_digest(INTAKE)
        with tempfile.TemporaryDirectory() as folder:
            evidence = self.evidence(folder, good, [(2, good), (3, good)], digest=current)
            self.assertEqual(scorecards.build(**evidence)["scorecards"][0]["cases"][0]["runs_passed"], 3)
            with self.assertRaisesRegex(ValueError, f"run 2: the instructions of {INTAKE} changed"):
                scorecards.build(**self.evidence(folder, good, [(2, good)], {"instructions_sha256": "0" * 64},
                                                 digest=current))
            unstamped = self.evidence(folder, good, [(2, good)])
            with self.assertRaisesRegex(ValueError, "no instructions fingerprint"):
                scorecards.build(**{**unstamped, "verify_instructions": True})
            self.assertTrue(scorecards.build(**unstamped)["scorecards"])

    def test_metrics_must_come_from_the_instructions_the_answer_did(self):
        good = INTAKE_GOOD
        current = scorecards.instructions_digest(INTAKE)
        with tempfile.TemporaryDirectory() as folder:
            self.assertTrue(scorecards.build(**self.evidence(folder, good, [(2, good)], digest=current))["scorecards"])
            for message, change in (
                (f"run 1: the instructions of {INTAKE} changed after this metrics row",
                 {"instructions_sha256": "0" * 64}),
                ("run 1: no instructions fingerprint was recorded with this metrics row",
                 {"instructions_sha256": None}),
            ):
                with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                    scorecards.build(**self.evidence(folder, good, [(2, good)], digest=current, metric_changes=change))

    def test_a_stale_answer_points_to_the_command_that_records_it_again(self):
        good = INTAKE_GOOD
        with tempfile.TemporaryDirectory() as folder:
            evidence = self.evidence(folder, good, [(2, good)], digest="0" * 64)
            with self.assertRaisesRegex(
                    ValueError, rf"library_runs\.py record --templates {INTAKE} --yes"):
                scorecards.build(**evidence)

    def test_every_row_needs_a_real_recorded_date(self):
        good = INTAKE_GOOD
        with tempfile.TemporaryDirectory() as folder:
            for date in (None, "", "29/09/2026", "2026-9-29", "2026-02-30", 20260929):
                for name, options, message in (
                    ("answer", {"answer_changes": {"recorded_on": date}}, "run 1 answer: no recorded date"),
                    ("metrics", {"metric_changes": {"recorded_on": date}}, "run 1 metrics: no recorded date"),
                    ("repeat", {"changes": {"recorded_on": date}}, "run 2: no recorded date"),
                ):
                    with self.subTest(name=name, date=date), self.assertRaisesRegex(ValueError, message):
                        scorecards.build(**self.evidence(folder, good, [(2, good)], **options))

    def test_the_test_date_is_the_latest_row_date_of_the_agent(self):
        good = INTAKE_GOOD
        with tempfile.TemporaryDirectory() as folder:
            repeats = [(2, good, {"recorded_on": "2026-10-02"}), (3, good, {"recorded_on": "2026-09-30"})]
            card = scorecards.build(**self.evidence(folder, good, repeats))["scorecards"][0]
            self.assertEqual(card["tested_on"], "2026-10-02")
            card = scorecards.build(**self.evidence(
                folder, good, [(2, good)], answer_changes={"recorded_on": "2026-10-05"},
                metric_changes={"recorded_on": "2026-10-04"}))["scorecards"][0]
            self.assertEqual(card["tested_on"], "2026-10-05")

    def test_the_digest_follows_the_instructions_text(self):
        self.assertEqual(len(scorecards.instructions_digest(INTAKE)), 64)
        self.assertNotEqual(scorecards.instructions_digest(INTAKE),
                            scorecards.instructions_digest(SUPPORT_ID))
        original = TEMPLATES[INTAKE]["instructions"]
        original_policy = runtime.DEMO_POLICY
        try:
            before = scorecards.instructions_digest(INTAKE)
            TEMPLATES[INTAKE]["instructions"] = original + " "
            self.assertNotEqual(before, scorecards.instructions_digest(INTAKE))
            TEMPLATES[INTAKE]["instructions"] = original
            runtime.DEMO_POLICY = original_policy + " "
            self.assertNotEqual(before, scorecards.instructions_digest(INTAKE))
        finally:
            TEMPLATES[INTAKE]["instructions"] = original
            runtime.DEMO_POLICY = original_policy

    def test_every_case_of_an_agent_needs_the_same_number_of_runs(self):
        good = INTAKE_GOOD
        with tempfile.TemporaryDirectory() as folder:
            evidence = self.evidence(folder, good, [(2, good)], second_case=True)
            with self.assertRaisesRegex(ValueError, "same number of runs"):
                scorecards.build(**evidence)

    def test_the_context_fingerprint_follows_the_input_fixtures_model_profile_and_tools(self):
        case = next(item for item in scorecards.load_cases()["cases"] if item["id"] == FINANCE_SAMPLE)
        template_id = case["template_id"]
        before = scorecards.context_digest(case)
        self.assertRegex(before, r"^[0-9a-f]{64}$")
        self.assertEqual(before, scorecards.context_digest(copy.deepcopy(case)))

        def differs(label, changed_case=case):
            self.assertNotEqual(before, scorecards.context_digest(changed_case), label)

        differs("a changed fixture", {**case, "fixtures": {**case["fixtures"], "lookup_vendor_contract": "MSA-OTHER"}})
        differs("a changed missing-fixture", {**case, "missing_fixtures": {"lookup_vendor_contract": "MSA-NONE"}})
        differs("a changed input", {**case, "use_sample_input": False, "input": "A different request."})
        with mock.patch.dict(TEMPLATES[template_id], {"sample_input": TEMPLATES[template_id]["sample_input"] + " More."}):
            differs("a changed sample input")
        with mock.patch.dict(TEMPLATES[template_id], {"model_profile": "another-profile"}):
            differs("a changed model profile")
        with mock.patch.dict(demo_tools._VENDOR_CONTRACTS, {"MSA-NEW": {"rate": "$1"}}):
            differs("a changed tool data table")
        with mock.patch.dict(demo_tools._VENDOR_CONTRACTS["MSA-DEMO-310"], {"vendor": "Changed Vendor"}):
            differs("a changed tool record")

        def other_lookup(records, identifier):
            return {"changed": True}

        with mock.patch.object(demo_tools, "_lookup", other_lookup):
            differs("a changed lookup helper")
        # The checks and rubric are scored again from the recorded text on every build, so they aren't part of it.
        self.assertEqual(before, scorecards.context_digest({**case, "rubric": "Different.", "checks": {"must_include": ["x"]}}))
        self.assertEqual(before, scorecards.context_digest(case))

    def test_the_tool_context_names_each_tool_its_description_and_its_receipt(self):
        tools = scorecards.tool_context("finance-contract-control")
        self.assertEqual([tool["name"] for tool in tools],
                         ["lookup_vendor_contract", "lookup_approval_matrix", "calculate_control_math"])
        for tool in tools[:2]:
            self.assertTrue(tool["description"])
            self.assertIn("_lookup", tool["helpers"])
            self.assertIn("simulation", tool["receipt"])
        self.assertIn("MSA-DEMO-310", tools[0]["records"]["_VENDOR_CONTRACTS"])
        self.assertEqual(scorecards.tool_context(INTAKE), [])

    def test_calculation_helper_changes_invalidate_only_its_agents_context(self):
        case = next(case for case in scorecards.load_cases()["cases"]
                    if case["id"] == PURCHASING_SAMPLE)
        before = scorecards.context_digest(case)
        other = scorecards.tool_context("finance-contract-control")
        tool = next(tool for tool in scorecards.tool_context(case["template_id"])
                    if tool["name"] == "calculate_order_quote")
        self.assertIn("_order_quote", tool["helpers"])

        def changed_quote(*args, **kwargs):
            return {"grand_total": "$1.00"}

        with mock.patch.object(demo_tools, "_order_quote", changed_quote):
            self.assertNotEqual(before, scorecards.context_digest(case))
            self.assertEqual(other, scorecards.tool_context("finance-contract-control"))

    def test_follow_up_inputs_but_not_checks_change_the_context_fingerprint(self):
        case = next(case for case in scorecards.load_cases()["cases"]
                    if case["id"] == SUPPORT_MULTI)
        before = scorecards.context_digest(case)
        changed = copy.deepcopy(case)
        changed["follow_ups"][0]["input"] += " One more question."
        self.assertNotEqual(before, scorecards.context_digest(changed))
        changed = copy.deepcopy(case)
        changed["follow_ups"][0]["checks"] = {"must_include": ["different"]}
        self.assertEqual(before, scorecards.context_digest(changed))

    def test_a_sign_off_covers_follow_up_answers_too(self):
        cases = {"sample": {"template_id": SUPPORT_ID}}
        answers = {"sample": ("direct", {"text": "First", "turns": [
            {"input": "Sample", "text": "First", "receipts": []},
            {"input": "Next", "text": "Second", "receipts": []},
        ]})}
        before = scorecards.template_digests(cases, answers)
        answers["sample"][1]["turns"][1]["text"] = "Changed second answer"
        self.assertNotEqual(before, scorecards.template_digests(cases, answers))

    def test_a_recorded_row_from_other_test_context_is_stale(self):
        good = INTAKE_GOOD
        case = next(item for item in scorecards.load_cases()["cases"] if item["id"] == INTAKE_SAMPLE)
        current = scorecards.context_digest(case)
        command = rf"library_runs\.py record --templates {INTAKE} --yes"
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(scorecards.build(**self.evidence(folder, good, [(2, good)], context=current))
                             ["scorecards"][0]["cases"][0]["runs_passed"], 2)
            stale = {"context_sha256": "0" * 64}
            for label, options in (
                ("the answer", {"answer_changes": stale}), ("the metrics row", {"metric_changes": stale}),
                ("a repeat", {"changes": stale}),
            ):
                with self.subTest(label), self.assertRaisesRegex(
                        ValueError, rf"test input, fixtures or tools of {INTAKE} changed.*{command}"):
                    scorecards.build(**self.evidence(folder, good, [(2, good)], context=current, **options))
            for label, value in (("no fingerprint", None), ("not hex", "abc"), ("a number", 5), ("uppercase", "A" * 64)):
                with self.subTest(label), self.assertRaisesRegex(ValueError, "no valid context fingerprint"):
                    scorecards.build(**self.evidence(folder, good, [(2, good)], context=current,
                                                     answer_changes={"context_sha256": value}))

    def test_a_changed_test_input_under_the_same_case_id_makes_the_recorded_answers_stale(self):
        good = INTAKE_GOOD
        case = next(item for item in scorecards.load_cases()["cases"] if item["id"] == INTAKE_SAMPLE)
        with tempfile.TemporaryDirectory() as folder:
            evidence = self.evidence(folder, good, [(2, good)], context=scorecards.context_digest(case))
            self.assertTrue(scorecards.build(**evidence)["scorecards"])
            sample = TEMPLATES[INTAKE]["sample_input"]
            with mock.patch.dict(TEMPLATES[INTAKE], {"sample_input": sample + " A new question."}):
                with self.assertRaisesRegex(ValueError, f"test input, fixtures or tools of {INTAKE} changed"):
                    scorecards.build(**evidence)
            self.assertTrue(scorecards.build(**evidence)["scorecards"])

    def test_changed_tool_data_makes_the_recorded_answers_stale(self):
        case = next(item for item in scorecards.load_cases()["cases"] if item["id"] == FINANCE_SAMPLE)
        with tempfile.TemporaryDirectory() as folder:
            evidence = self.evidence(folder, "x", [], context=scorecards.context_digest(case), case_id=FINANCE_SAMPLE)
            self.assertTrue(scorecards.build(**evidence)["scorecards"])
            with mock.patch.dict(demo_tools._VENDOR_CONTRACTS["MSA-DEMO-310"], {"vendor": "Changed Vendor"}):
                with self.assertRaisesRegex(ValueError, "test input, fixtures or tools of finance-contract-control"):
                    scorecards.build(**evidence)

    def test_every_recorded_row_carries_its_own_context_fingerprint(self):
        for path in (scorecards.ANSWERS, scorecards.METRICS, scorecards.REPEATS):
            rows = scorecards._lines(path)
            self.assertTrue(rows, path.name)
            for row in rows:
                self.assertRegex(str(row.get("context_sha256")), r"^[0-9a-f]{64}$",
                                 f"{path.name}: {row.get('case_id')} run {row.get('run', 1)} has no context fingerprint")

    def test_a_row_with_no_context_fingerprint_is_stale_and_names_the_command_that_records_it_again(self):
        with tempfile.TemporaryDirectory() as folder:
            evidence = {**self.evidence(folder, INTAKE_GOOD, [(2, INTAKE_GOOD)]), "verify_context": True}
            with self.assertRaisesRegex(ValueError, r"no valid context fingerprint.*library_runs\.py record"):
                scorecards.build(**evidence)

    def test_every_recorded_answer_needs_a_list_of_tool_receipts(self):
        good = INTAKE_GOOD
        message = "the recorded answer needs receipts"
        bad_receipts = (("none", None), ("text", "x"), ("a number in the list", [1]), ("no tool", [{"call": "x"}]),
                        ("a blank tool", [{"tool": " "}]), ("a tool that isn't text", [{"tool": 5}]))
        with tempfile.TemporaryDirectory() as folder:
            for label, value in bad_receipts:
                for where, options in (("answer", {"answer_changes": {"receipts": value}}),
                                       ("repeat", {"changes": {"receipts": value}})):
                    with self.subTest(label, where=where), self.assertRaisesRegex(ValueError, message):
                        scorecards.build(**self.evidence(folder, good, [(2, good)], **options))
            evidence = self.evidence(folder, good, [(2, good)])
            for name in ("answers.jsonl", "repeats.jsonl"):
                path = Path(folder) / name
                rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
                for row in rows:
                    del row["receipts"]
                path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
                with self.subTest("a missing key", name=name), self.assertRaisesRegex(ValueError, message):
                    scorecards.build(**evidence)
                evidence = self.evidence(folder, good, [(2, good)])

    def test_a_case_that_expects_tool_calls_fails_when_they_were_not_recorded(self):
        case = next(item for item in scorecards.load_cases()["cases"] if item["id"] == FINANCE_SAMPLE)
        self.assertEqual(case["checks"]["expected_tools"],
                         ["lookup_vendor_contract", "lookup_approval_matrix", "calculate_control_math"])
        with tempfile.TemporaryDirectory() as folder:
            def notes(receipts):
                evidence = self.evidence(folder, "x", [], case_id=FINANCE_SAMPLE, answer_changes={"receipts": receipts})
                return scorecards.build(**evidence)["scorecards"][0]["cases"][0]["notes"]

            self.assertIn("tools not called: lookup_vendor_contract, lookup_approval_matrix, calculate_control_math", notes([]))
            self.assertIn("tools not called: lookup_approval_matrix, calculate_control_math",
                          notes([{"tool": "lookup_vendor_contract"}]))
            called = notes([{"tool": "lookup_vendor_contract"}, {"tool": "lookup_approval_matrix"},
                            {"tool": "calculate_control_math"}])
            self.assertFalse([note for note in called if note.startswith("tools not called")])

    def evidence(self, folder, recorded, repeats, changes=None, second_case=False, digest=None,
                 answer_changes=None, metric_changes=None, context=None, case_id=INTAKE_SAMPLE):
        """Temporary evidence for one case (document-intake-sample-policy-qa unless case_id says otherwise):
        a recorded answer plus (run, text[, metric]) repeats.

        Rows carry no instructions fingerprint, and the build doesn't check it, unless a digest is given. The
        same goes for the context fingerprint and `context`. changes, answer_changes and metric_changes edit
        the repeat, answer and metrics rows."""
        changes = changes or {}

        def write(name, records):
            path = Path(folder) / name
            path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
            return path

        metric = {"model": "gpt-5.4", "seconds": 1.0, "input_tokens": 10, "cached_tokens": 0, "output_tokens": 5,
                  "recorded_on": RECORDED_ON}
        answers = [{"case_id": case_id, "text": recorded, "receipts": [], "recorded_on": RECORDED_ON}]
        metrics = [{"case_id": case_id, **metric}]
        if second_case:
            answers.append({"case_id": INTAKE_SECOND, "text": recorded, "receipts": [],
                            "recorded_on": RECORDED_ON})
            metrics.append({"case_id": INTAKE_SECOND, **metric})
        rows = []
        for entry in repeats:
            run, text, *extra = entry
            row = {"case_id": case_id, "run": run, "text": text, "receipts": [], **metric, **(extra[0] if extra else {})}
            if digest:
                row["instructions_sha256"] = digest
            if context:
                row["context_sha256"] = context
            row.update(changes)
            rows.append(row)
        for row in answers + metrics:
            if digest:
                row["instructions_sha256"] = digest
            if context:
                row["context_sha256"] = context
        for row in answers:
            row.update(answer_changes or {})
        for row in metrics:
            row.update(metric_changes or {})
        referenced = {row["case_id"] for row in answers + rows}
        return {"cases_path": cases_file(folder, referenced),
                "runs": (("run", write("answers.jsonl", answers)),), "metrics_path": write("metrics.jsonl", metrics),
                "repeats_path": write("repeats.jsonl", rows) if rows else None,
                "signoffs_path": Path(folder) / "none.json", "verify_instructions": bool(digest),
                "verify_context": bool(context)}

    def test_token_cost_prices_cached_input_separately(self):
        prices = {"models": {"m": {"input": 2.0, "cached_input": 0.5, "output": 8.0}}}
        self.assertAlmostEqual(scorecards.token_cost(prices, "m", 1_000_000, 400_000, 500_000), 1.2 + 0.2 + 4.0)
        with self.assertRaises(ValueError):
            scorecards.token_cost(prices, "m", 10, 20, 0)

    def test_token_cost_resolves_dated_routed_models_and_models_without_cached_meter(self):
        self.assertAlmostEqual(
            scorecards.token_cost(PRICES, "gpt-6.1-sol-2026-09-29", 1_000_000, 500_000, 100_000),
            1.0 + 0.05 + 1.0,
        )
        self.assertAlmostEqual(
            scorecards.token_cost(PRICES, "gpt-6-luna-2026-09-22", 1_000_000, 0, 1_000_000),
            0.10 + 0.50,
        )
        self.assertAlmostEqual(
            scorecards.token_cost(PRICES, "gpt-6.1-terra", 1_000_000, 200_000, 200_000),
            0.80 + 0.01 + 1.0,
        )
        # Models without a published cached-input meter fall back to the uncached input rate.
        self.assertAlmostEqual(
            scorecards.token_cost(PRICES, "gpt-oss-120b", 1_000_000, 250_000, 500_000),
            0.15 + 0.30,
        )
        self.assertAlmostEqual(
            scorecards.token_cost(PRICES, "llama-4-maverick-17b-128e-instruct-fp8", 1_000_000, 0, 1_000_000),
            0.25 + 1.0,
        )

    def test_price_snapshot_covers_all_default_router_models_and_excludes_preview(self):
        import re

        variables_tf = (scorecards.HERE.parent / "terraform" / "variables.tf").read_text(encoding="utf-8")
        router_match = re.search(
            r'variable "model_router_deployment".*?models\s*=\s*\[(.*?)\]',
            variables_tf,
            re.DOTALL,
        )
        triage_match = re.search(
            r'variable "model_router_triage_deployment".*?models\s*=\s*optional\(.*?,\s*\[(.*?)\]\)',
            variables_tf,
            re.DOTALL,
        )
        self.assertIsNotNone(router_match)
        self.assertIsNotNone(triage_match)
        router_models = re.findall(r'name\s*=\s*"([^"]+)"', router_match.group(1))
        triage_models = re.findall(r'name\s*=\s*"([^"]+)"', triage_match.group(1))
        self.assertEqual(
            set(router_models),
            {name for name, entry in PRICES["models"].items() if entry["routed_by_default"]},
        )
        self.assertGreater(len(triage_models), 1)
        self.assertTrue(set(triage_models).issubset(set(router_models)))
        for model_name in router_models:
            with self.subTest(model=model_name):
                self.assertIn(model_name, PRICES["models"])
                entry = PRICES["models"][model_name]
                self.assertNotIn(entry["lifecycle"], ("Preview", "Deprecated"))
                self.assertLessEqual(entry["input"], 2.0)
                self.assertLessEqual(entry["output"], 10.0)
        self.assertAlmostEqual(PRICES["routing_fee"]["per_million_input_tokens_usd"], 0.14)
        self.assertIn("gpt-realtime-2.1", PRICES["voice_live"])
        self.assertIn("gpt-realtime-2.1-mini", PRICES["voice_live"])
        self.assertIn("mai-transcribe-2", PRICES["voice_live"])


class ModelIdentityTests(unittest.TestCase):
    ROW = {"model": "gpt-5.4", "served_model": "gpt-5.4-2026-03-05"}

    def test_rows_with_one_version_and_a_matching_config_have_no_warnings(self):
        self.assertEqual(scorecards.model_notes([self.ROW, self.ROW], "gpt-5.4"), [])
        self.assertEqual(scorecards.model_notes([]), [])

    def test_rows_with_no_version_warn_and_say_what_to_do(self):
        notes = scorecards.model_notes([self.ROW, {"model": "gpt-5.4"}])
        self.assertEqual(len(notes), 1)
        self.assertIn("1 of 2 recorded rows name no model version", notes[0])
        self.assertIn("record the answers again", notes[0])

    def test_a_config_that_names_another_deployment_warns(self):
        notes = scorecards.model_notes([self.ROW], "gpt-5.5")
        self.assertEqual(len(notes), 1)
        self.assertIn("name the deployment gpt-5.5, but the answers were recorded on gpt-5.4", notes[0])

    def test_the_config_is_read_like_the_lab_reads_it(self):
        read = scorecards.configured_deployment
        self.assertIsNone(read({}, "reasoning"))
        self.assertEqual(read({scorecards.ENV_MODEL: " gpt-5.4 "}, "reasoning"), "gpt-5.4")
        both = {scorecards.ENV_MODEL: "gpt-5.4", scorecards.ENV_MODELS: '{"reasoning": "gpt-5.5"}'}
        self.assertEqual(read(both, "reasoning"), "gpt-5.5")
        self.assertEqual(read(both, "extraction"), "gpt-5.4")
        self.assertIsNone(read({scorecards.ENV_MODELS: "not json"}, "reasoning"))

    def test_a_row_may_leave_the_version_out_but_not_write_a_bad_one(self):
        base = {"model": "gpt-5.4", "seconds": 1.0, "input_tokens": 10, "cached_tokens": 0, "output_tokens": 5}
        scorecards._measured(base, "row")
        scorecards._measured({**base, "served_model": "gpt-5.4-2026-03-05"}, "row")
        for bad in ("", "two words", 5):
            with self.assertRaisesRegex(ValueError, "served_model must be a model name and version"):
                scorecards._measured({**base, "served_model": bad}, "row")

    def test_the_committed_evidence_warns_without_failing_the_check(self):
        with (mock.patch.object(scorecards, "model_warnings", return_value={"agent-one": ["a note"]}),
              contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err):
            code = scorecards.main(["check"], environ={})
        self.assertEqual(code, 0)
        self.assertIn("Scorecards are up to date.", out.getvalue())
        self.assertEqual(err.getvalue(), "WARN: agent-one: a note\n")


if __name__ == "__main__":
    unittest.main()
