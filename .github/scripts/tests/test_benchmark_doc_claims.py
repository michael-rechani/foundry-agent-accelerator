import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
OVERCLAIMS = re.compile(
    r"\b(?:ready\s+to\s+ship|ship[-\s]+ready|production[-\s]+ready"
    r"|ready\s+for\s+production|right\s+default|no\s+difference"
    r"|small\s+models\s+fail\s+on\s+safety|gains\s+nothing\s+here"
    r"|proven\s+(?:live|safe|equivalent|production[-\s]+ready)"
    r"|guaranteed\s+(?:safe|equivalent|production[-\s]+ready))\b",
    re.IGNORECASE,
)


class BenchmarkDocClaimsTests(unittest.TestCase):
    def test_docs_do_not_use_overstated_claims(self):
        paths = [ROOT / "README.md", ROOT / "evaluations" / "README.md"]
        paths.extend(sorted((ROOT / "docs").rglob("*.md")))
        violations = []
        for path in paths:
            text = path.read_text(encoding="utf-8")
            for match in OVERCLAIMS.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                phrase = " ".join(match.group().split())
                violations.append(f"{path.relative_to(ROOT)}:{line}: {phrase}")
        self.assertFalse(
            violations,
            "State the observed result, sample size, and limits instead:\n"
            + "\n".join(violations),
        )
