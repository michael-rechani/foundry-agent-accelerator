"""Offline Terraform contract tests for API Management publisher and public-exposure validation."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
TERRAFORM_VARIABLES = REPO_ROOT / "terraform" / "variables.tf"

SCRUBBED_PREFIXES = ("TF_VAR_", "TF_CLI_ARGS", "ARM_", "AZURE_")
SCRUBBED_EXACT = {"TF_DATA_DIR", "TF_INPUT"}

PUBLISHER_TFTEST_HCL = """\
variables {
  subscription_id = "00000000-0000-0000-0000-000000000000"
}

run "disabled_without_email" {
  command = plan

  variables {
    enable_api_management         = false
    approve_public_api_management = true
  }
}

run "enabled_without_email" {
  command = plan

  variables {
    enable_api_management         = true
    approve_public_api_management = true
  }

  expect_failures = [var.api_management_publisher_email]
}

run "enabled_with_blank_email" {
  command = plan

  variables {
    enable_api_management          = true
    approve_public_api_management  = true
    api_management_publisher_email = ""
  }

  expect_failures = [var.api_management_publisher_email]
}

run "enabled_with_malformed_email" {
  command = plan

  variables {
    enable_api_management          = true
    approve_public_api_management  = true
    api_management_publisher_email = "invalid"
  }

  expect_failures = [var.api_management_publisher_email]
}

run "disabled_with_malformed_email" {
  command = plan

  variables {
    enable_api_management          = false
    approve_public_api_management  = true
    api_management_publisher_email = "invalid"
  }

  expect_failures = [var.api_management_publisher_email]
}

run "enabled_with_valid_email" {
  command = plan

  variables {
    enable_api_management          = true
    approve_public_api_management  = true
    api_management_publisher_email = "owner@example.com"
  }
}

run "enabled_without_public_exposure_approval" {
  command = plan

  variables {
    enable_api_management          = true
    approve_public_api_management  = false
    api_management_publisher_email = "owner@example.com"
  }

  expect_failures = [var.approve_public_api_management]
}

run "disabled_without_public_exposure_approval" {
  command = plan

  variables {
    enable_api_management         = false
    approve_public_api_management = false
  }
}
"""

EXPECTED_RUNS = (
    "disabled_without_email",
    "enabled_without_email",
    "enabled_with_blank_email",
    "enabled_with_malformed_email",
    "disabled_with_malformed_email",
    "enabled_with_valid_email",
    "enabled_without_public_exposure_approval",
    "disabled_without_public_exposure_approval",
)

INVALID_MESSAGE_CASES = (
    (
        "enabled without email",
        {"enable_api_management": "true", "approve_public_api_management": "true"},
        "api_management_publisher_email must be a valid email",
    ),
    (
        "enabled with blank email",
        {
            "enable_api_management": "true",
            "approve_public_api_management": "true",
            "api_management_publisher_email": "",
        },
        "api_management_publisher_email must be a valid email",
    ),
    (
        "enabled with malformed email",
        {
            "enable_api_management": "true",
            "approve_public_api_management": "true",
            "api_management_publisher_email": "invalid",
        },
        "api_management_publisher_email must be a valid email",
    ),
    (
        "disabled with malformed email",
        {
            "enable_api_management": "false",
            "approve_public_api_management": "true",
            "api_management_publisher_email": "invalid",
        },
        "api_management_publisher_email must be a valid email",
    ),
    (
        "enabled without public exposure approval",
        {
            "enable_api_management": "true",
            "approve_public_api_management": "false",
            "api_management_publisher_email": "owner@example.com",
        },
        "approve_public_api_management",
    ),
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


class PublisherValidationTests(unittest.TestCase):
    def test_publisher_validation_via_terraform_test(self) -> None:
        env = _isolated_env()
        with tempfile.TemporaryDirectory(
            prefix="tf-publisher-validation-",
            ignore_cleanup_errors=True,
        ) as temp_dir:
            work_dir = Path(temp_dir)
            shutil.copy2(TERRAFORM_VARIABLES, work_dir / "variables.tf")
            tests_dir = work_dir / "tests"
            tests_dir.mkdir()
            (tests_dir / "publisher_validation.tftest.hcl").write_text(
                PUBLISHER_TFTEST_HCL,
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
                f"Isolated initialization failed:\nSTDOUT:\n{init_result.stdout}\nSTDERR:\n{init_result.stderr}",
            )

            test_result = _run_terraform(["test", "-no-color"], cwd=work_dir, env=env)
            self.assertEqual(
                test_result.returncode,
                0,
                f"Publisher validation terraform test failed:\nSTDOUT:\n{test_result.stdout}\nSTDERR:\n{test_result.stderr}",
            )

            for run_name in EXPECTED_RUNS:
                self.assertIn(
                    f'run "{run_name}"... pass',
                    test_result.stdout,
                    f"Expected Terraform test run {run_name!r} to pass.",
                )

    def test_publisher_validation_error_messages(self) -> None:
        env = _isolated_env()
        with tempfile.TemporaryDirectory(
            prefix="tf-publisher-messages-",
            ignore_cleanup_errors=True,
        ) as temp_dir:
            work_dir = Path(temp_dir)
            shutil.copy2(TERRAFORM_VARIABLES, work_dir / "variables.tf")

            init_result = _run_terraform(
                ["init", "-backend=false", "-input=false", "-no-color"],
                cwd=work_dir,
                env=env,
            )
            self.assertEqual(
                init_result.returncode,
                0,
                f"Isolated initialization failed:\nSTDOUT:\n{init_result.stdout}\nSTDERR:\n{init_result.stderr}",
            )

            for name, variables, expected_message in INVALID_MESSAGE_CASES:
                with self.subTest(case=name):
                    args = [
                        "plan",
                        "-input=false",
                        "-refresh=false",
                        "-no-color",
                        "-var=subscription_id=00000000-0000-0000-0000-000000000000",
                    ]
                    for key, value in variables.items():
                        args.append(f"-var={key}={value}")
                    result = _run_terraform(args, cwd=work_dir, env=env)
                    combined = f"{result.stdout}\n{result.stderr}"
                    self.assertNotEqual(
                        result.returncode,
                        0,
                        f"Expected validation failure for {name}, but plan succeeded:\n{combined}",
                    )
                    self.assertIn(
                        expected_message,
                        combined,
                        f"Unexpected validation failure for {name}:\n{combined}",
                    )


if __name__ == "__main__":
    unittest.main()
