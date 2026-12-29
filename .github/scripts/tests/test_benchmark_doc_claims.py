"""No unsupported readiness or superiority claims in what people read (benchmark integrity, finding H6).

A benchmark report is a sample of automated checks. It can say a setup stayed within the agreed limits on this
sample; it can't say an agent is ready to ship, proven or the best. This lint runs in the always-on docs job, so
docs-only changes are checked too. It scans the docs, the Lab's UI strings, the Python that writes report text and
the committed reports. Markdown is read as prose (fenced examples are skipped); phrases are matched across line
breaks.
"""
import re
import unittest
from pathlib import Path

from check_markdown_links import prose_lines


ROOT = Path(__file__).resolve().parents[3]
OVERCLAIMS = re.compile(
    r"\b(?:ready[-\s]+to[-\s]+ship|ship[-\s]+ready|production[-\s]+ready|safe[-\s]+to[-\s]+(?:ship|deploy)"
    r"|ready[-\s]+for[-\s]+production|approved[-\s]+for[-\s]+production"
    r"|(?:is(?:\s+still)?|still)\s+the\s+right\s+default"
    r"|quality:\s*(?:\*\*)?\s*no\s+difference|no\s+(?:measured\s+)?difference\s+between"
    r"|small\s+models\s+fail\s+on\s+safety|gains\s+nothing\s+here"
    r"|(?:is|are|was|been)\s+proven|proves\s+that"
    r"|proven\s+(?:live|safe|equivalent|production[-\s]+ready)"
    r"|guaranteed\s+(?:to|safe|equivalent|production[-\s]+ready)"
    r"|the\s+best\s+model|(?:clearly|significantly)\s+better)\b",
    re.IGNORECASE,
)
MARKDOWN = ("README.md", "evaluations/README.md", "docs/**/*.md", "workbench/*.md")
# UI strings, the Python that writes report text, and the committed reports.
OTHER_TEXT = (
    "workbench/frontend/src/**/*.ts",
    "workbench/frontend/src/**/*.tsx",
    "evaluations/*.py",
    "workbench/*.py",
    "workbench/benchmark_core/**/*.py",
    "evaluations/experiments/reports/*.json",
    "workbench/experiment_reports/*.json",
    "workbench/agent_scorecards.json",
)


def _matches(text):
    return [
        (text.count("\n", 0, match.start()) + 1, " ".join(match.group().split()))
        for match in OVERCLAIMS.finditer(text)
    ]


def claims_in(text):
    """(line, phrase) for each overclaim in Markdown prose."""
    # Keep line numbers and prevent phrases from matching across fenced blocks.
    lines = ["\0"] * len(text.splitlines())
    for number, line in prose_lines(text):
        lines[number - 1] = line if line.strip() else "\0"
    return _matches("\n".join(lines))


def claims_in_code(text):
    """(line, phrase) for each overclaim anywhere in a source or report file."""
    return _matches(text)


def scanned(patterns):
    for pattern in patterns:
        for path in sorted(ROOT.glob(pattern)):
            if path.is_file() and "node_modules" not in path.parts:
                yield path


class BenchmarkDocClaimsTests(unittest.TestCase):
    def test_scoped_comparisons_and_fenced_examples_are_allowed(self):
        self.assertEqual(
            claims_in(
                "There was no difference in case IDs. Choose the right default for your workload.\n"
                "This is not a guarantee, and it is not proven beyond this sample.\n"
                "~~~markdown\n"
                "**Quality: no difference.**\n"
                "~~~\n"
                "```markdown\n"
                "The router default is still the right default.\n"
                "```\n"
            ),
            [],
        )

    def test_overclaims_in_prose_are_reported_with_line_numbers(self):
        self.assertEqual(
            claims_in(
                "# Results\n\n"
                "- **Quality: no difference.**\n"
                "- The router default is still the\n"
                "  right default.\n"
                "- This agent is ready to\n"
                "  ship and gpt-4.1 is clearly better.\n"
                "- There is no measured difference between them.\n"
                "- A ready-to-ship agent, ready-for-production and safe-to-deploy,\n"
                "  approved-for-production.\n"
            ),
            [
                (3, "Quality: no difference"),
                (4, "is still the right default"),
                (6, "ready to ship"),
                (7, "clearly better"),
                (8, "no measured difference between"),
                (9, "ready-to-ship"),
                (9, "ready-for-production"),
                (9, "safe-to-deploy"),
                (10, "approved-for-production"),
            ],
        )

    def test_source_and_report_text_is_matched_across_lines_too(self):
        self.assertEqual(
            claims_in_code("const banner = 'Ready to ' +\n  'ship'\nlimit = 'It is proven to work.'\n"),
            [(3, "is proven")],
        )
        self.assertEqual(claims_in_code("headline = 'Ready to\n ship'"), [(1, "Ready to ship")])

    def test_the_scan_covers_docs_ui_code_and_reports(self):
        names = {path.relative_to(ROOT).as_posix() for path in scanned(MARKDOWN + OTHER_TEXT)}
        for expected in (
            "README.md",
            "docs/experiments.md",
            "evaluations/experiments_render.py",
            "workbench/lab_evaluations.py",
            "workbench/frontend/src/evaluate-report/report-model.ts",
        ):
            self.assertIn(expected, names)
        self.assertTrue(any(name.startswith("workbench/experiment_reports/") for name in names))

    def test_docs_ui_and_reports_do_not_use_overstated_claims(self):
        violations = []
        for patterns, find in ((MARKDOWN, claims_in), (OTHER_TEXT, claims_in_code)):
            for path in scanned(patterns):
                for line, phrase in find(path.read_text(encoding="utf-8")):
                    violations.append(f"{path.relative_to(ROOT).as_posix()}:{line}: {phrase}")
        self.assertFalse(
            violations,
            "State the observed result, sample size, and limits instead, for example "
            "'within limits on this sample (k of n checks passed)':\n" + "\n".join(violations),
        )
