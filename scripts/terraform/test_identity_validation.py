"""Offline Terraform contract tests for Entra deploy/recording identities and GitHub environments.

Runs `terraform/identity/tests/identity.tftest.hcl` in an isolated temporary directory
with scrubbed Terraform, Azure, and GitHub environment variables so local tfvars,
backend state, or shell credentials never leak into mocked contract tests.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
IDENTITY_DIR = REPO_ROOT / "terraform" / "identity"
IDENTITY_TEST_FILE = IDENTITY_DIR / "tests" / "identity.tftest.hcl"

SCRUBBED_PREFIXES = ("TF_VAR_", "TF_CLI_ARGS", "ARM_", "AZURE_")
SCRUBBED_EXACT = {
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "TF_DATA_DIR",
    "TF_INPUT",
    "TF_PLUGIN_CACHE_DIR",
}

EXPECTED_RUNS = (
    "deploy_identity_trusts_one_repository_environment",
    "deployer_permissions_and_assignments_are_scoped",
    "runner_starter_is_limited_to_one_vm",
    "recording_requires_a_reviewer_and_one_foundry_account",
    "environments_only_allow_main",
    "environment_variables_are_the_expected_nonsecret_names",
    "custom_environment_names_follow_the_credentials",
    "organization_subject_uses_the_organization_id",
    "explicit_subject_overrides_are_respected",
    "recording_needs_a_reviewer",
    "recording_can_be_disabled",
    "reject_invalid_subscription",
    "reject_invalid_repository",
    "reject_invalid_owner_type",
)


def _terraform_bin() -> str:
    return os.environ.get("TERRAFORM_BIN", "terraform")


def _isolated_env() -> tuple[dict[str, str], Path | None]:
    caller_plugin_cache = os.environ.get("TF_PLUGIN_CACHE_DIR")
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(SCRUBBED_PREFIXES) and key not in SCRUBBED_EXACT
    }
    env["TF_INPUT"] = "0"
    env["ARM_USE_CLI"] = "false"
    env["ARM_USE_MSI"] = "false"
    env["ARM_USE_OIDC"] = "false"

    cached_providers = IDENTITY_DIR / ".terraform" / "providers"
    plugin_dir: Path | None = None
    if caller_plugin_cache:
        env["TF_PLUGIN_CACHE_DIR"] = caller_plugin_cache
    elif cached_providers.is_dir():
        plugin_dir = cached_providers
    return env, plugin_dir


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


class IdentityValidationTests(unittest.TestCase):
    def test_identity_roles_and_github_environment_boundaries_via_terraform_test(self) -> None:
        self.assertTrue(
            IDENTITY_TEST_FILE.is_file(),
            f"Missing native Terraform test file: {IDENTITY_TEST_FILE}",
        )

        env, plugin_dir = _isolated_env()

        with tempfile.TemporaryDirectory(
            prefix="tf-identity-contracts-",
            ignore_cleanup_errors=True,
        ) as temp_dir:
            work_dir = Path(temp_dir)
            for tf_file in sorted(IDENTITY_DIR.glob("*.tf")):
                shutil.copy2(tf_file, work_dir / tf_file.name)

            lock_file = IDENTITY_DIR / ".terraform.lock.hcl"
            if lock_file.is_file():
                shutil.copy2(lock_file, work_dir / lock_file.name)

            tests_dir = work_dir / "tests"
            tests_dir.mkdir()
            shutil.copy2(IDENTITY_TEST_FILE, tests_dir / IDENTITY_TEST_FILE.name)

            init_args = ["init", "-backend=false", "-input=false", "-no-color"]
            if plugin_dir is not None:
                init_args.append(f"-plugin-dir={plugin_dir}")

            init_result = _run_terraform(init_args, cwd=work_dir, env=env)
            self.assertEqual(
                init_result.returncode,
                0,
                f"Isolated identity test initialization failed:\nSTDOUT:\n{init_result.stdout}\nSTDERR:\n{init_result.stderr}",
            )

            test_result = _run_terraform(["test", "-no-color"], cwd=work_dir, env=env)
            self.assertEqual(
                test_result.returncode,
                0,
                f"Identity role or environment contract tests failed:\nSTDOUT:\n{test_result.stdout}\nSTDERR:\n{test_result.stderr}",
            )

            for run_name in EXPECTED_RUNS:
                self.assertIn(
                    f'run "{run_name}"... pass',
                    test_result.stdout,
                    f"Expected Terraform test run {run_name!r} to pass.",
                )


if __name__ == "__main__":
    unittest.main()
