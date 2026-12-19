"""Offline checks that the Validate workflow's scope job cannot make the Python check pass by failing."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VALIDATE = (ROOT / ".github" / "workflows" / "validate.yml").read_text(encoding="utf-8")
JOB_HEADING = re.compile(r"^  ([A-Za-z][\w-]*):[ \t]*$", re.MULTILINE)


def job(name):
    body = VALIDATE.split("\njobs:\n", 1)[1]
    headings = list(JOB_HEADING.finditer(body))
    for index, match in enumerate(headings):
        if match.group(1) == name:
            end = headings[index + 1].start() if index + 1 < len(headings) else len(body)
            return body[match.end():end]
    raise AssertionError(f"No {name} job")


class ValidateWorkflowTests(unittest.TestCase):
    def test_the_python_check_fails_unless_the_scope_job_succeeded(self):
        python = job("python")
        self.assertRegex(python, r"(?m)^    needs: \[changes, python-tests\]$")
        self.assertIn("if: ${{ always() }}", python)
        self.assertIn("SCOPE_RESULT: ${{ needs.changes.result }}", python)
        self.assertIn('[ "$SCOPE_RESULT" != "success" ]', python)

    def test_the_python_matrix_may_only_be_skipped_for_a_docs_only_change(self):
        python = job("python")
        self.assertIn("CODE_CHANGED: ${{ needs.changes.outputs.code }}", python)
        self.assertIn('[ "$CODE_CHANGED" != "false" ]', python)

    def test_the_scope_job_fails_when_it_cannot_list_files_and_counts_renamed_paths(self):
        scope = job("changes")
        self.assertIn("--jq '.[] | .filename, (.previous_filename // empty)'", scope)
        self.assertRegex(scope, r"\) \|\| \{\n\s+echo \"::error::Could not list the changed files")
        self.assertIn("exit 1", scope)


if __name__ == "__main__":
    unittest.main()
