"""Offline tests for the delete check in deploy.ps1's Invoke-ReviewedApply.

Runs the real function against real Terraform plans of the built-in `terraform_data`
resource, so nothing needs a provider, a remote state or Azure. The typed approval is
always answered with "yes": a refusal here proves that typing `apply` isn't enough.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRUBBED_PREFIXES = ("TF_VAR_", "TF_CLI_ARGS", "ARM_", "AZURE_")
SCRUBBED_EXACT = {"TF_DATA_DIR", "TF_INPUT"}
UNPRINTED_MARKER = "marker-that-must-not-be-printed"

HARNESS = r"""
$ErrorActionPreference = 'Stop'
. $env:TEST_DEPLOY_SCRIPT -Subscription '11111111-2222-3333-4444-555555555555' -TerraformCommand $env:TEST_TERRAFORM
$PlanOnly = [switch]($env:TEST_PLAN_ONLY -eq '1')
$ApproveDelete = @($env:TEST_APPROVE_DELETE | ConvertFrom-Json)
function Confirm-Apply([string]$Label) { Write-Host 'APPROVAL ASKED'; $true }
if ($env:TEST_SHOW_OUTPUT) {
    $realTerraform = $TerraformCommand
    $TerraformCommand = 'Invoke-TerraformWithBrokenShow'
    function Invoke-TerraformWithBrokenShow {
        if ($args -contains 'show') { $global:LASTEXITCODE = [int]$env:TEST_SHOW_EXIT; return $env:TEST_SHOW_OUTPUT }
        & $realTerraform @args
    }
}
# Print the bare message: the default error view wraps text at the console width.
try { Invoke-ReviewedApply $env:TEST_ROOT 'platform' -PlanCheck {
    param($directory, $plan)
    Write-Host 'PLANCHECK RAN'
    Assert-PlatformPlanKeepsExistingGroup $directory $plan
} }
catch { Write-Host $_.Exception.Message; exit 1 }
"""

BEFORE = """
resource "terraform_data" "kept" { input = "one" }
resource "terraform_data" "replaced" { triggers_replace = "one" }
resource "terraform_data" "replaced_first" {
  triggers_replace = "one"
  lifecycle { create_before_destroy = true }
}
resource "terraform_data" "removed" { for_each = toset(["it's"]) }
"""
UPDATE_ONLY = BEFORE.replace('input = "one"', 'input = "two"') + 'resource "terraform_data" "added" {}\n'
REPLACE = BEFORE.replace('triggers_replace = "one"', f'triggers_replace = sensitive("{UNPRINTED_MARKER}")')
DELETE = "\n".join(line for line in BEFORE.splitlines() if '"removed"' not in line)

REMOVED = """terraform_data.removed["it's"]"""


class DeployPlanDeleteTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "root"
        self.scratch = Path(temporary.name) / "scratch"
        self.root.mkdir()
        self.scratch.mkdir()
        self.harness = Path(temporary.name) / "harness.ps1"
        self.harness.write_text(HARNESS, encoding="utf-8")
        self.terraform = os.environ.get("TERRAFORM_BIN", "terraform")
        self.env = {
            key: value
            for key, value in os.environ.items()
            if not key.upper().startswith(SCRUBBED_PREFIXES) and key.upper() not in SCRUBBED_EXACT
        }
        self.write(BEFORE)
        self.run_terraform("init", "-input=false")
        self.run_terraform("apply", "-input=false", "-auto-approve")

    def write(self, config: str) -> None:
        (self.root / "main.tf").write_text(config, encoding="utf-8")

    def run_terraform(self, *arguments: str) -> str:
        result = subprocess.run(
            [self.terraform, f"-chdir={self.root}", *arguments],
            env=self.env, capture_output=True, text=True, encoding="utf-8", timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def state(self) -> str:
        return (self.root / "terraform.tfstate").read_text(encoding="utf-8")

    def deploy(self, *, approve=(), plan_only=False, show_output="", show_exit=0) -> tuple[int, str]:
        result = subprocess.run(
            ["pwsh", "-NoProfile", "-NonInteractive", "-File", str(self.harness)],
            env=self.env | {
                "TEST_DEPLOY_SCRIPT": str(REPO_ROOT / "deploy.ps1"),
                "TEST_TERRAFORM": self.terraform,
                "TEST_ROOT": str(self.root),
                "TEST_APPROVE_DELETE": json.dumps(list(approve)),
                "TEST_PLAN_ONLY": "1" if plan_only else "0",
                "TEST_SHOW_OUTPUT": show_output,
                "TEST_SHOW_EXIT": str(show_exit),
                "TF_CLI_ARGS": "-no-color",
                "NO_COLOR": "1",
                "TMPDIR": str(self.scratch), "TEMP": str(self.scratch), "TMP": str(self.scratch),
            },
            capture_output=True, text=True, encoding="utf-8", timeout=180,
        )
        output = result.stdout + result.stderr
        self.assertIn("PLANCHECK RAN", output)
        self.assertNotIn(UNPRINTED_MARKER, output)
        leftovers = [path.name for path in self.scratch.rglob("*") if path.suffix in {".tfplan", ".json"}]
        self.assertEqual(leftovers, [], "the plan and its JSON must not stay on disk")
        return result.returncode, output

    def assert_refused(self, before: str, code: int, output: str) -> None:
        self.assertNotEqual(code, 0, output)
        self.assertNotIn("APPROVAL ASKED", output)
        self.assertEqual(self.state(), before, "a refused plan must not change anything")

    def test_create_and_update_apply_normally(self) -> None:
        self.write(UPDATE_ONLY)
        code, output = self.deploy()
        self.assertEqual(code, 0, output)
        self.assertNotIn("deletes or replaces", output)
        self.assertIn("terraform_data.added", self.run_terraform("state", "list"))

    def test_output_only_change_applies_normally(self) -> None:
        # Terraform leaves resource_changes out of the JSON when a root has no resources.
        for name in ("terraform.tfstate", "terraform.tfstate.backup"):
            (self.root / name).unlink(missing_ok=True)
        self.write('output "example" { value = "one" }\n')
        code, output = self.deploy()
        self.assertEqual(code, 0, output)

    def test_delete_is_refused(self) -> None:
        self.write(DELETE)
        for plan_only in (False, True):
            with self.subTest(plan_only=plan_only):
                before = self.state()
                code, output = self.deploy(plan_only=plan_only)
                self.assert_refused(before, code, output)
                self.assertIn(f"  delete: {REMOVED}", output)
                self.assertIn("""-ApproveDelete 'terraform_data.removed["it''s"]'""", output)

    def test_replacement_is_refused_in_either_order(self) -> None:
        self.write(REPLACE)
        before = self.state()
        code, output = self.deploy(approve=["terraform_data.replaced"])
        self.assert_refused(before, code, output)
        self.assertIn("  replace: terraform_data.replaced (approved with -ApproveDelete)", output)
        self.assertIn("  replace: terraform_data.replaced_first\n", output.replace("\r\n", "\n"))

    def test_named_deletes_still_need_the_typed_approval(self) -> None:
        self.write(DELETE)
        code, output = self.deploy(approve=[REMOVED])
        self.assertEqual(code, 0, output)
        self.assertIn("APPROVAL ASKED", output)
        self.assertNotIn("terraform_data.removed", self.run_terraform("state", "list"))

    def test_unreadable_plan_is_refused(self) -> None:
        self.write(UPDATE_ONLY)
        head = '"format_version":"1.2","planned_values":{}'
        cases = {
            "show failed": ("{" + head + ',"resource_changes":[]}', 1),
            "not JSON": (f'{{"value": {UNPRINTED_MARKER}', 0),
            "malformed number": ('{"value": 12345678e+}', 0),
            "nested action": (
                "{" + head + ',"resource_changes":[{"address":"a.b","change":{"actions":[["delete"]]}}]}', 0,
            ),
            "not a plan": ('{"format_version":"1.0","values":{}}', 0),
            "no change list": ("{" + head + "}", 0),
            "unknown action": (
                "{" + head + ',"resource_changes":[{"address":"a.b","change":{"actions":["erase"]}}]}', 0,
            ),
        }
        for name, (show_output, show_exit) in cases.items():
            with self.subTest(name):
                before = self.state()
                code, output = self.deploy(show_output=show_output, show_exit=show_exit)
                self.assert_refused(before, code, output)
                self.assertIn("Could not read the saved plan", output)
                self.assertNotIn("12345678e+", output, "a parser error must not quote the plan")

    def test_one_approval_never_covers_a_lookalike_address(self) -> None:
        # PowerShell's -ccontains treats these two addresses as equal.
        approved, lookalike = 'a.b["ops"]', 'a.b["ops\ufe0f"]'
        self.write(UPDATE_ONLY)
        before = self.state()
        code, output = self.deploy(approve=[approved], show_output=json.dumps({
            "format_version": "1.2",
            "planned_values": {},
            "resource_changes": [
                {"address": address, "change": {"actions": ["delete"]}} for address in (approved, lookalike)
            ],
        }))
        self.assert_refused(before, code, output)
        self.assertEqual(output.count("(approved with -ApproveDelete)"), 1)

    def test_override_needs_a_single_stage(self) -> None:
        result = subprocess.run(
            [
                "pwsh", "-NoProfile", "-NonInteractive", "-Command",
                f"try {{ & '{REPO_ROOT / 'deploy.ps1'}' -Subscription 11111111-2222-3333-4444-555555555555 "
                "-Stage lab-foundation, lab -PlanOnly -ApproveDelete a.b } "
                "catch { Write-Host $_.Exception.Message; exit 1 }",
            ],
            env=self.env | {"NO_COLOR": "1"}, capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("-ApproveDelete needs exactly one -Stage", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
