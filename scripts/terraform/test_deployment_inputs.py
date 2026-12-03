"""Offline Terraform contract tests for workbench deployment input safeguards.

Validates `workbench/infra/deployment-inputs.tf` in an isolated temporary directory
(no Azure credentials, no providers, scrubbed Terraform/Azure environment variables)
using both native `terraform test` runs and exact `terraform plan` error-message
assertions.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
DEPLOYMENT_INPUTS_TF = REPO_ROOT / "workbench" / "infra" / "deployment-inputs.tf"
VALID_DIGEST = "sha256:" + ("a" * 64)

SCRUBBED_PREFIXES = ("TF_VAR_", "TF_CLI_ARGS", "ARM_", "AZURE_")
SCRUBBED_EXACT = {"TF_DATA_DIR", "TF_INPUT"}

DEPLOYMENT_INPUTS_TFTEST_HCL = f"""\
run "missing_deployment_image_rejected" {{
  command = plan

  expect_failures = [var.image_digest]
}}

run "explicit_bootstrap_allowed" {{
  command = plan

  variables {{
    bootstrap_only = true
  }}
}}

run "mutable_tag_rejected" {{
  command = plan

  variables {{
    image_digest = "latest"
  }}

  expect_failures = [var.image_digest]
}}

run "immutable_image_accepted" {{
  command = plan

  variables {{
    image_digest = "{VALID_DIGEST}"
  }}
}}
"""

EXPECTED_RUNS = (
    "missing_deployment_image_rejected",
    "explicit_bootstrap_allowed",
    "mutable_tag_rejected",
    "immutable_image_accepted",
)

PLAN_CASES: tuple[tuple[str, tuple[str, ...], str | None], ...] = (
    ("missing deployment image rejected", (), "image_digest is required"),
    ("explicit bootstrap allowed", ("-var=bootstrap_only=true",), None),
    ("mutable tag rejected", ("-var=image_digest=latest",), "immutable SHA-256"),
    ("immutable image accepted", (f"-var=image_digest={VALID_DIGEST}",), None),
)


def _terraform_bin() -> str:
    return os.environ.get("TERRAFORM_BIN", "terraform")


def _isolated_env() -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(SCRUBBED_PREFIXES) and key not in SCRUBBED_EXACT
    }
    env["TF_INPUT"] = "0"
    return env


def _run_terraform(
    args: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [_terraform_bin(), *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


class DeploymentInputsTests(unittest.TestCase):
    def test_deployment_inputs_via_terraform_test(self) -> None:
        env = _isolated_env()
        with tempfile.TemporaryDirectory(
            prefix="workbench-inputs-test-",
            ignore_cleanup_errors=True,
        ) as temp_dir:
            work_dir = Path(temp_dir)
            shutil.copy2(DEPLOYMENT_INPUTS_TF, work_dir / "deployment-inputs.tf")
            tests_dir = work_dir / "tests"
            tests_dir.mkdir()
            (tests_dir / "deployment_inputs.tftest.hcl").write_text(
                DEPLOYMENT_INPUTS_TFTEST_HCL,
                encoding="utf-8",
            )

            init_result = _run_terraform(
                ["init", "-backend=false", "-input=false", "-no-color"],
                cwd=work_dir,
                env=env,
            )
            self.assertEqual(
                init_result.returncode,
                0,
                f"Initialization failed:\nSTDOUT:\n{init_result.stdout}\nSTDERR:\n{init_result.stderr}",
            )

            test_result = _run_terraform(["test", "-no-color"], cwd=work_dir, env=env)
            self.assertEqual(
                test_result.returncode,
                0,
                f"Deployment inputs terraform test failed:\nSTDOUT:\n{test_result.stdout}\nSTDERR:\n{test_result.stderr}",
            )

            for run_name in EXPECTED_RUNS:
                self.assertIn(
                    f'run "{run_name}"... pass',
                    test_result.stdout,
                    f"Expected Terraform test run {run_name!r} to pass.",
                )

    def test_deployment_inputs_plan_outcomes_and_error_messages(self) -> None:
        env = _isolated_env()
        with tempfile.TemporaryDirectory(
            prefix="workbench-inputs-plan-",
            ignore_cleanup_errors=True,
        ) as temp_dir:
            work_dir = Path(temp_dir)
            shutil.copy2(DEPLOYMENT_INPUTS_TF, work_dir / "deployment-inputs.tf")

            init_result = _run_terraform(
                ["init", "-backend=false", "-input=false", "-no-color"],
                cwd=work_dir,
                env=env,
            )
            self.assertEqual(
                init_result.returncode,
                0,
                f"Initialization failed:\nSTDOUT:\n{init_result.stdout}\nSTDERR:\n{init_result.stderr}",
            )

            for name, extra_args, expected_error in PLAN_CASES:
                with self.subTest(case=name):
                    result = _run_terraform(
                        ["plan", "-input=false", "-refresh=false", "-no-color", *extra_args],
                        cwd=work_dir,
                        env=env,
                    )
                    combined = f"{result.stdout}\n{result.stderr}"
                    if expected_error is None:
                        self.assertEqual(
                            result.returncode,
                            0,
                            f"Unexpected failure for {name}:\n{combined}",
                        )
                    else:
                        self.assertNotEqual(
                            result.returncode,
                            0,
                            f"Expected failure for {name}, but plan succeeded:\n{combined}",
                        )
                        self.assertIn(
                            expected_error,
                            combined,
                            f"Unexpected error for {name}:\n{combined}",
                        )


if __name__ == "__main__":
    unittest.main()
