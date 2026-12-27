"""Offline contract tests for the off-by-default code-interpreter add-on package."""

import json
import re
import unittest

import addon_manifest
from addon_manifest import ADDONS_DIRECTORY, RUNBOOK_HEADINGS, load_add_ons

PACKAGE_DIR = ADDONS_DIRECTORY / "code-interpreter"
MANIFEST_PATH = PACKAGE_DIR / "addon.json"
RUNBOOK_PATH = PACKAGE_DIR / "DEPLOY.md"
BOOTSTRAP_PATH = PACKAGE_DIR / "bootstrap.md"
ACCEPTANCE_PATH = PACKAGE_DIR / "acceptance.json"
FLAGSHIP_AGENTS = (
    "customer-support-escalation",
    "finance-contract-control",
    "document-intake",
    "purchasing-order-assistant",
)
DISALLOWED_CARD_WORDS = re.compile(r"\b(?:fictional|made-up|simulated|contoso)\b", re.IGNORECASE)


def load_code_interpreter():
    return next(item for item in load_add_ons(ADDONS_DIRECTORY) if item.id == "code-interpreter")


class CodeInterpreterManifestTests(unittest.TestCase):
    def test_manifest_loads_as_built_in_tool_without_terraform_package(self):
        add_on = load_code_interpreter()
        self.assertEqual(add_on.id, "code-interpreter")
        self.assertEqual(add_on.kind, "built-in-tool")
        self.assertEqual(add_on.order, 5)
        self.assertIn(54, add_on.tracking)
        self.assertIsNone(add_on.package)
        self.assertEqual(list(PACKAGE_DIR.rglob("*.tf")), [])

    def test_card_preserves_preview_badges_and_off_by_default_disclosure(self):
        card = load_code_interpreter().card
        self.assertNotIn("pilot", card)
        self.assertNotIn("approval", card)
        self.assertRegex(card["summary"], r"^[^.!?]+\.$")
        self.assertIn("session", " ".join(card["cost"]).lower())
        self.assertIn("off by default", " ".join(card["needs"]).lower())
        self.assertIn("managed identity", card["safety"].lower())
        self.assertIn("private network", card["safety"].lower())
        self.assertIn("no outbound internet access", card["safety"].lower())
        for filename in ("DEPLOY.md", "bootstrap.md", "acceptance.json"):
            self.assertIn(filename, card["note"])

    def test_card_uses_lab_wording_without_disallowed_terms(self):
        card = load_code_interpreter().card
        values = []
        for value in card.values():
            if isinstance(value, list):
                values.extend(value)
            else:
                values.append(value)
        self.assertIsNone(DISALLOWED_CARD_WORDS.search("\n".join(values)))


class CodeInterpreterPackageFilesTests(unittest.TestCase):
    def test_package_files_exist_and_satisfy_manifest_file_validators(self):
        for path in (MANIFEST_PATH, RUNBOOK_PATH, BOOTSTRAP_PATH, ACCEPTANCE_PATH):
            self.assertTrue(path.is_file(), f"Missing package file: {path.name}")
        addon_manifest._runbook(RUNBOOK_PATH)
        addon_manifest._bootstrap(BOOTSTRAP_PATH)
        addon_manifest._acceptance(ACCEPTANCE_PATH, "code-interpreter")

    def test_runbook_covers_required_sections_guardrails_costs_and_rollback(self):
        text = RUNBOOK_PATH.read_text(encoding="utf-8")
        headings = {line[3:].strip().lower() for line in text.splitlines() if line.startswith("## ")}
        for heading in RUNBOOK_HEADINGS:
            self.assertIn(heading.lower(), headings)
        normalized = " ".join(text.split())
        self.assertIn("approves the saved plan", normalized)
        for required_phrase in (
            "CODE_INTERPRETER_ENABLED",
            "off by default",
            "DefaultAzureCredential",
            "public_network_access: disabled",
            "local_auth: disabled",
            "public_ip: none",
            "no outbound internet access",
            "ASI05",
            "per session",
            "rollback",
        ):
            self.assertIn(required_phrase.lower(), normalized.lower(), f"DEPLOY.md missing {required_phrase!r}")

    def test_bootstrap_aligns_with_four_flagships_and_human_boundaries(self):
        text = BOOTSTRAP_PATH.read_text(encoding="utf-8")
        for agent_id in FLAGSHIP_AGENTS:
            self.assertIn(agent_id, text)
        for invariant in (
            "CODE_INTERPRETER_ENABLED",
            "calculate_control_math",
            "calculate_sla_elapsed",
            "calculate_order_quote",
            "decimal.Decimal",
            "UNSENT DRAFT",
            "split-order",
            "null",
            "ASI05",
            "DefaultAzureCredential",
        ):
            self.assertIn(invariant, text, f"bootstrap.md missing {invariant!r}")

    def test_acceptance_cases_cover_offline_gating_readonly_safety_and_rollback(self):
        document = json.loads(ACCEPTANCE_PATH.read_text(encoding="utf-8"))
        self.assertEqual(document["schema_version"], 1)
        self.assertEqual(document["add_on"], "code-interpreter")
        cases = document["cases"]
        offline = [case for case in cases if not case["live"]]
        live = [case for case in cases if case["live"]]
        self.assertGreaterEqual(len(offline), 2)
        self.assertGreaterEqual(len(live), 4)

        by_id = {case["id"]: case for case in cases}
        for case_id in (
            "disabled-by-default-gating",
            "readonly-boundaries-and-package-contracts-offline",
            "finance-variance-verification-enabled",
            "document-intake-table-transform-preserves-blanks",
            "no-external-egress-or-silent-mutation",
            "rollback-disables-code-interpreter-cleanly",
        ):
            self.assertIn(case_id, by_id)

        combined = json.dumps(document).lower()
        for expected in (
            "off by default",
            "read-only",
            "unsent draft",
            "outbound internet",
            "rollback",
            "finance-contract-control",
            "document-intake",
        ):
            self.assertIn(expected, combined)


if __name__ == "__main__":
    unittest.main()
