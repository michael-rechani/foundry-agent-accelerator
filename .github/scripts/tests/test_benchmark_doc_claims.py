import re
import unittest
from pathlib import Path

from check_markdown_links import prose_lines


ROOT = Path(__file__).resolve().parents[3]
OVERCLAIMS = re.compile(
    r"\b(?:ready\s+to\s+ship|ship[-\s]+ready|production[-\s]+ready"
    r"|ready\s+for\s+production|(?:is(?:\s+still)?|still)\s+the\s+right\s+default"
    r"|quality:\s*(?:\*\*)?\s*no\s+difference"
    r"|small\s+models\s+fail\s+on\s+safety|gains\s+nothing\s+here"
    r"|proven\s+(?:live|safe|equivalent|production[-\s]+ready)"
    r"|guaranteed\s+(?:safe|equivalent|production[-\s]+ready))\b",
    re.IGNORECASE,
)


def claims_in(text):
    # Keep line numbers and prevent phrases from matching across fenced blocks.
    lines = ["\0"] * len(text.splitlines())
    for number, line in prose_lines(text):
        lines[number - 1] = line if line.strip() else "\0"
    prose = "\n".join(lines)
    return [
        (prose.count("\n", 0, match.start()) + 1, " ".join(match.group().split()))
        for match in OVERCLAIMS.finditer(prose)
    ]


class BenchmarkDocClaimsTests(unittest.TestCase):
    def test_scoped_comparisons_and_fenced_examples_are_allowed(self):
        self.assertEqual(
            claims_in(
                "There was no difference in case IDs. Choose the right default for your workload.\n"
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
            ),
            [(3, "Quality: no difference"), (4, "is still the right default")],
        )

    def test_docs_do_not_use_overstated_claims(self):
        paths = [ROOT / "README.md", ROOT / "evaluations" / "README.md"]
        paths.extend(sorted((ROOT / "docs").rglob("*.md")))
        violations = []
        for path in paths:
            text = path.read_text(encoding="utf-8")
            for line, phrase in claims_in(text):
                violations.append(f"{path.relative_to(ROOT)}:{line}: {phrase}")
        self.assertFalse(
            violations,
            "State the observed result, sample size, and limits instead:\n"
            + "\n".join(violations),
        )
