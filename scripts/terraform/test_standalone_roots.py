"""Offline native `terraform test` runner for standalone Terraform roots.

Executes `terraform init -backend=false`, `terraform validate`, and `terraform test`
(using `mock_provider` and `command = plan`) for each standalone Terraform root that
ships native `tests/*.tftest.hcl` suites:
- `terraform/bastion`
- `terraform/monitoring`
- `addons/knowledge-search/terraform`

Each root is copied to an isolated temporary directory so running unit tests never
leaves `.terraform/` or `.terraform.lock.hcl` artifacts in the repository tree, and
reuses cached providers from `<root>/.terraform/providers` or
`terraform/.terraform/providers` when available.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
TERRAFORM_DIR = REPO_ROOT / "terraform"
SUCCESS_PATTERN = re.compile(r"Success!\s+(\d+)\s+passed,\s+0\s+failed\.")

STANDALONE_ROOTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "bastion": (
        "terraform/bastion",
        ("registry.terraform.io/azure/azapi",),
    ),
    "monitoring": (
        "terraform/monitoring",
        ("registry.terraform.io/azure/azapi",),
    ),
    "knowledge_search": (
        "addons/knowledge-search/terraform",
        ("registry.terraform.io/hashicorp/azurerm",),
    ),
}


def _terraform_bin() -> str:
    return os.environ.get("TERRAFORM_BIN", "terraform")


def _run_terraform(args: list[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [_terraform_bin(), *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=False,
    )


def _cached_provider_dir(root_dir: Path, required_providers: tuple[str, ...]) -> Path | None:
    candidates = (
        root_dir / ".terraform" / "providers",
        TERRAFORM_DIR / ".terraform" / "providers",
    )
    for cache_dir in candidates:
        if not cache_dir.is_dir():
            continue
        if all((cache_dir / Path(*provider.split("/"))).is_dir() for provider in required_providers):
            return cache_dir
    return None


class StandaloneRootsTerraformTests(unittest.TestCase):
    def _run_standalone_root(self, key: str) -> None:
        relative_root, required_providers = STANDALONE_ROOTS[key]
        root_dir = REPO_ROOT / Path(*relative_root.split("/"))
        self.assertTrue(root_dir.is_dir(), f"Terraform root directory missing: {relative_root}")

        test_files = sorted((root_dir / "tests").glob("*.tftest.hcl"))
        self.assertTrue(
            test_files,
            f"Expected at least one native tests/*.tftest.hcl file under {relative_root}.",
        )

        with tempfile.TemporaryDirectory(
            prefix=f"tf-standalone-{key}-",
            ignore_cleanup_errors=True,
        ) as temp_dir:
            work_dir = Path(temp_dir)
            shutil.copytree(
                root_dir,
                work_dir,
                dirs_exist_ok=True,
                ignore=shutil.ignore_patterns(".terraform", ".terraform.lock.hcl"),
            )

            base_init_args = ["init", "-backend=false", "-input=false", "-no-color"]
            cached_providers = _cached_provider_dir(root_dir, required_providers)
            if cached_providers is not None:
                init_result = _run_terraform(
                    [*base_init_args, f"-plugin-dir={cached_providers}"],
                    cwd=work_dir,
                )
                if init_result.returncode != 0:
                    shutil.rmtree(work_dir / ".terraform", ignore_errors=True)
                    (work_dir / ".terraform.lock.hcl").unlink(missing_ok=True)
                    init_result = _run_terraform(base_init_args, cwd=work_dir)
            else:
                init_result = _run_terraform(base_init_args, cwd=work_dir)

            self.assertEqual(
                init_result.returncode,
                0,
                f"terraform init failed for {relative_root}:\n"
                f"STDOUT:\n{init_result.stdout}\nSTDERR:\n{init_result.stderr}",
            )

            validate_result = _run_terraform(["validate", "-no-color"], cwd=work_dir)
            self.assertEqual(
                validate_result.returncode,
                0,
                f"terraform validate failed for {relative_root}:\n"
                f"STDOUT:\n{validate_result.stdout}\nSTDERR:\n{validate_result.stderr}",
            )

            test_result = _run_terraform(["test", "-no-color"], cwd=work_dir)
            self.assertEqual(
                test_result.returncode,
                0,
                f"terraform test failed for {relative_root}:\n"
                f"STDOUT:\n{test_result.stdout}\nSTDERR:\n{test_result.stderr}",
            )

            match = SUCCESS_PATTERN.search(test_result.stdout)
            self.assertIsNotNone(
                match,
                f"Unexpected terraform test summary for {relative_root}:\n{test_result.stdout}",
            )
            assert match is not None
            self.assertGreater(
                int(match.group(1)),
                0,
                f"Expected at least one executed test run for {relative_root}:\n{test_result.stdout}",
            )

    def test_bastion_native_tftest(self) -> None:
        self._run_standalone_root("bastion")

    def test_monitoring_native_tftest(self) -> None:
        self._run_standalone_root("monitoring")

    def test_knowledge_search_native_tftest(self) -> None:
        self._run_standalone_root("knowledge_search")


if __name__ == "__main__":
    unittest.main()
