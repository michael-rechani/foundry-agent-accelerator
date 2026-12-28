import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import export_recorded_answers as export
import scorecards

SAMPLE_CASES = {
    case["template_id"]: case["id"]
    for case in scorecards.load_cases()["cases"]
    if case.get("use_sample_input")
}


def evidence_rows(path):
    return scorecards._lines(path)


class ExportTests(unittest.TestCase):
    def test_the_labs_copy_matches_the_recorded_evidence(self):
        self.assertEqual(
            export.OUTPUT.read_text(encoding="utf-8"), export.render(export.build()),
            "Run: python evaluations/export_recorded_answers.py write",
        )

    def test_every_flagship_example_has_a_recorded_answer(self):
        self.assertEqual({entry["template_id"] for entry in export.build()["answers"]}, set(SAMPLE_CASES))
        self.assertEqual(
            {entry["case_id"] for entry in export.build()["answers"]}, set(SAMPLE_CASES.values()),
        )

    def test_each_answer_is_an_unedited_passing_evidence_row_with_its_date_and_model(self):
        cases = {case["id"]: case for case in scorecards.load_cases()["cases"]}
        models = {row["case_id"]: row["model"] for row in evidence_rows(scorecards.METRICS)}
        rows = [(row, models[row["case_id"]]) for row in evidence_rows(scorecards.ANSWERS)]
        rows += [(row, row["model"]) for row in evidence_rows(scorecards.REPEATS)]
        for entry in export.build()["answers"]:
            with self.subTest(entry["case_id"]):
                self.assertEqual(set(entry), {"template_id", "case_id", "recorded_on", "model", "text"})
                match = [
                    row for row, model in rows
                    if row["case_id"] == entry["case_id"] and row["text"] == entry["text"]
                    and row["recorded_on"] == entry["recorded_on"] and model == entry["model"]
                ]
                self.assertEqual(len(match), 1, "the answer must be a recorded row, copied unchanged")
                self.assertTrue(export.score_record(cases[entry["case_id"]], match[0])[0])
                self.assertEqual(cases[entry["case_id"]]["template_id"], entry["template_id"])

    def test_run_one_is_used_when_it_passes_and_a_later_passing_run_when_it_does_not(self):
        case_id = SAMPLE_CASES["purchasing-order-assistant"]
        case = next(c for c in scorecards.load_cases()["cases"] if c["id"] == case_id)
        first = next(row for row in evidence_rows(scorecards.ANSWERS) if row["case_id"] == case_id)
        metrics = next(row for row in evidence_rows(scorecards.METRICS) if row["case_id"] == case_id)
        repeat = next(
            row for row in evidence_rows(scorecards.REPEATS)
            if row["case_id"] == case_id and export.score_record(case, row)[0]
        )
        failing = {**first, "text": "No usable answer."}
        with tempfile.TemporaryDirectory() as folder:
            def files(answers, repeats):
                paths = []
                for name, rows in (("answers", answers), ("metrics", [metrics]), ("repeats", repeats)):
                    path = Path(folder) / f"{name}.jsonl"
                    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
                    paths.append(path)
                return paths

            for answers, repeats, want in (
                ([first], [repeat], first["text"]),
                ([failing], [repeat], repeat["text"]),
                ([failing], [{**repeat, "text": "No usable answer."}], None),
            ):
                answer_file, metrics_file, repeat_file = files(answers, repeats)
                with mock.patch.object(export, "RUNS", (("direct", answer_file),)), \
                        mock.patch.object(export, "METRICS", metrics_file), \
                        mock.patch.object(export, "REPEATS", repeat_file), \
                        mock.patch.object(export, "load_cases", return_value={"cases": [case]}):
                    built = {entry["case_id"]: entry for entry in export.build()["answers"]}
                if want is None:
                    self.assertEqual(built, {}, "a case with no passing answer is left out")
                else:
                    self.assertEqual(built[case_id]["text"], want)

    def test_check_fails_when_the_labs_copy_is_out_of_date(self):
        with tempfile.TemporaryDirectory() as folder:
            stale = Path(folder) / "recorded_answers.json"
            stale.write_text("{}\n", encoding="utf-8")
            with mock.patch.object(export, "OUTPUT", stale), contextlib.redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(export.main(["check"]), 1)
            self.assertIn("out of date", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
