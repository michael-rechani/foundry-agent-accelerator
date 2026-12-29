"""Benchmark integrity slice 7: no unsupported readiness or superiority claims in what people read.

A Lab report is a sample of automated checks. It can say a setup stayed within the agreed limits on this sample; it
can't say an agent is ready to ship, proven or the best. This test scans the docs, the Lab's UI strings, the report
text the Python code writes and the committed reports for claims like that. Rephrase a hit in evidence terms, for
example "within limits on this sample (k of n checks passed)" or "no measured pass-rate difference on n cases".
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Each pattern with the evidence-based wording to use instead.
CLAIMS = {
    r"\bready to ship\b": "within limits on this sample",
    r"\bproduction[- ]ready\b|\bready for production\b|\bapproved for production\b": "say what was measured, on what sample",
    r"\bsafe to (?:ship|deploy)\b": "within limits on this sample",
    r"\bright default\b": "the default passed k of n checks at the lowest observed cost on this sample",
    r"\bno difference\b": "no measured pass-rate difference on n cases",
    r"\b(?:is|are|was|been) proven\b|\bproves that\b": "the sample supports / is consistent with",
    r"\bguaranteed to\b": "expected to (with its limits)",
    r"\bthe best model\b": "the highest pass rate measured on this sample",
    r"\b(?:clearly|significantly) better\b": "higher on this sample (with its interval)",
}
PATTERN = re.compile("|".join(f"(?:{claim})" for claim in CLAIMS), re.IGNORECASE)

SCANNED = (
    "README.md",
    "docs/**/*.md",
    "evaluations/**/*.md",
    "workbench/*.md",
    "workbench/frontend/src/**/*.ts",
    "workbench/frontend/src/**/*.tsx",
    "evaluations/*.py",
    "workbench/*.py",
    "workbench/benchmark_core/**/*.py",
    "evaluations/experiments/reports/*.json",
    "workbench/experiment_reports/*.json",
    "workbench/agent_scorecards.json",
)


def scanned_files():
    for pattern in SCANNED:
        for path in sorted(ROOT.glob(pattern)):
            if path.is_file() and "node_modules" not in path.parts:
                yield path


def claims_in(text):
    """(line number, matched text) for every unsupported claim in `text`."""
    return [(number, match.group(0)) for number, line in enumerate(text.splitlines(), 1)
            for match in PATTERN.finditer(line)]


def replacement(found):
    return next(advice for claim, advice in CLAIMS.items() if re.fullmatch(claim, found, re.IGNORECASE))


class ClaimsLintTests(unittest.TestCase):
    def test_docs_ui_and_reports_make_no_unsupported_claims(self):
        hits = [f"{path.relative_to(ROOT).as_posix()}:{number}: {found!r} -> {replacement(found)}"
                for path in scanned_files()
                for number, found in claims_in(path.read_text(encoding="utf-8"))]
        self.assertEqual(hits, [], "Unsupported claims; rephrase in evidence terms:\n" + "\n".join(hits))

    def test_the_scan_covers_docs_ui_code_and_reports(self):
        names = {path.relative_to(ROOT).as_posix() for path in scanned_files()}
        for expected in ("README.md", "docs/experiments.md", "docs/lab-evaluations.md", "evaluations/experiments_render.py",
                         "workbench/lab_evaluations.py", "workbench/frontend/src/evaluate-report/report-model.ts"):
            self.assertIn(expected, names)
        self.assertTrue(any(name.startswith("workbench/experiment_reports/") for name in names))

    def test_the_lint_catches_claims_and_leaves_honest_wording_alone(self):
        caught = ["Ready to ship", "This agent is production-ready.", "The router default is still the right default.",
                  "Quality: no difference.", "It is proven to work.", "gpt-4.1 is clearly better", "the best model"]
        for text in caught:
            self.assertTrue(claims_in(text), text)
        honest = ["Within limits on this sample", "not a guarantee", "This is the part that is not proven",
                  "require no differences", "Treat them as a sample check, not proof of production quality.",
                  "no measured pass-rate difference on 15 cases"]
        for text in honest:
            self.assertEqual(claims_in(text), [], text)
        self.assertEqual(replacement("Ready to ship"), "within limits on this sample")


if __name__ == "__main__":
    unittest.main()
