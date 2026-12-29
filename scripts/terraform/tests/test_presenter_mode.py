"""Offline Terraform contract tests for private presenter mode in `workbench/infra/main.tf`.

Verifies:
1. The Container Apps environment stays private and internal (`internal_load_balancer_enabled = true`
   and `public_network_access = "Disabled"`).
2. Extracted real variables, `agent_creation_model` local, Container App environment settings,
   conditional operator-key env selector, and Container App precondition enforce every
   keyless presenter-mode and operator-key rule via native `terraform test`.
3. Invalid configurations fail with the exact Container App precondition error message.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[3]
WORKBENCH_INFRA_MAIN = REPO_ROOT / "workbench" / "infra" / "main.tf"
WORKBENCH_INFRA_ENTRA = REPO_ROOT / "workbench" / "infra" / "entra-auth.tf"

SCRUBBED_PREFIXES = ("TF_VAR_", "TF_CLI_ARGS", "ARM_", "AZURE_")
SCRUBBED_EXACT = {"TF_DATA_DIR", "TF_INPUT"}

# These contracts cover a Lab without Microsoft Entra sign-in, which is on by default.
PRESENTER_MODE_TFTEST_HCL = """\
variables {
  entra_auth_enabled = false
}

run "presenter_mode_defaults_off" {
  command = plan

  assert {
    condition = (
      terraform_data.settings.input.WORKBENCH_MODE == "private" &&
      terraform_data.settings.input.WORKBENCH_PRIVATE_PRESENTER_MODE == "false" &&
      terraform_data.settings.input.WORKBENCH_AGENT_CREATION_ENABLED == "false" &&
      terraform_data.settings.input.WORKBENCH_AGENT_CREATION_MODEL == "model-router" &&
      length(terraform_data.settings.input.key_environment) == 0
    )
    error_message = "Presenter mode and agent creation must default off with model-router and no operator-key env."
  }
}

run "creation_requires_a_key_by_default" {
  command = plan

  variables {
    agent_creation_enabled = true
    agent_creation_model   = "demo-model"
  }

  expect_failures = [terraform_data.settings]
}

run "default_router_still_requires_a_key" {
  command = plan

  variables {
    agent_creation_enabled = true
  }

  expect_failures = [terraform_data.settings]
}

run "presenter_mode_permits_keyless_creation" {
  command = plan

  variables {
    agent_creation_enabled = true
    agent_creation_model   = "demo-model"
    private_presenter_mode = true
  }

  assert {
    condition = (
      terraform_data.settings.input.WORKBENCH_MODE == "private" &&
      terraform_data.settings.input.WORKBENCH_PRIVATE_PRESENTER_MODE == "true" &&
      terraform_data.settings.input.WORKBENCH_AGENT_CREATION_ENABLED == "true" &&
      terraform_data.settings.input.WORKBENCH_AGENT_CREATION_MODEL == "demo-model" &&
      length(terraform_data.settings.input.key_environment) == 0
    )
    error_message = "Presenter mode must permit keyless agent creation with an explicit model."
  }
}

run "presenter_mode_permits_the_default_router" {
  command = plan

  variables {
    agent_creation_enabled = true
    private_presenter_mode = true
  }

  assert {
    condition = (
      terraform_data.settings.input.WORKBENCH_MODE == "private" &&
      terraform_data.settings.input.WORKBENCH_PRIVATE_PRESENTER_MODE == "true" &&
      terraform_data.settings.input.WORKBENCH_AGENT_CREATION_ENABLED == "true" &&
      terraform_data.settings.input.WORKBENCH_AGENT_CREATION_MODEL == "model-router" &&
      length(terraform_data.settings.input.key_environment) == 0
    )
    error_message = "Presenter mode must permit keyless agent creation with the default Model Router."
  }
}

run "presenter_mode_still_requires_a_model" {
  command = plan

  variables {
    agent_creation_enabled = true
    private_presenter_mode = true
    agent_creation_model   = ""
  }

  expect_failures = [terraform_data.settings]
}

run "operator_key_still_works_without_presenter_mode" {
  command = plan

  variables {
    agent_creation_enabled       = true
    agent_creation_model         = "demo-model"
    agent_creation_key_secret_id = "https://unit-test.vault.azure.net/secrets/verifier"
  }

  assert {
    condition = (
      terraform_data.settings.input.WORKBENCH_MODE == "private" &&
      terraform_data.settings.input.WORKBENCH_PRIVATE_PRESENTER_MODE == "false" &&
      terraform_data.settings.input.WORKBENCH_AGENT_CREATION_ENABLED == "true" &&
      terraform_data.settings.input.WORKBENCH_AGENT_CREATION_MODEL == "demo-model" &&
      length(terraform_data.settings.input.key_environment) == 1
    )
    error_message = "Operator key must continue enabling agent creation without presenter mode."
  }
}

run "operator_key_permits_the_default_router" {
  command = plan

  variables {
    agent_creation_enabled       = true
    agent_creation_key_secret_id = "https://unit-test.vault.azure.net/secrets/verifier"
  }

  assert {
    condition = (
      terraform_data.settings.input.WORKBENCH_MODE == "private" &&
      terraform_data.settings.input.WORKBENCH_PRIVATE_PRESENTER_MODE == "false" &&
      terraform_data.settings.input.WORKBENCH_AGENT_CREATION_ENABLED == "true" &&
      terraform_data.settings.input.WORKBENCH_AGENT_CREATION_MODEL == "model-router" &&
      length(terraform_data.settings.input.key_environment) == 1
    )
    error_message = "Operator key must permit agent creation with the default Model Router."
  }
}

run "presenter_mode_preserves_an_existing_verifier" {
  command = plan

  variables {
    agent_creation_enabled       = true
    agent_creation_model         = "demo-model"
    private_presenter_mode       = true
    agent_creation_key_secret_id = "https://unit-test.vault.azure.net/secrets/verifier"
  }

  assert {
    condition = (
      terraform_data.settings.input.WORKBENCH_MODE == "private" &&
      terraform_data.settings.input.WORKBENCH_PRIVATE_PRESENTER_MODE == "true" &&
      terraform_data.settings.input.WORKBENCH_AGENT_CREATION_ENABLED == "true" &&
      terraform_data.settings.input.WORKBENCH_AGENT_CREATION_MODEL == "demo-model" &&
      length(terraform_data.settings.input.key_environment) == 1
    )
    error_message = "Presenter mode must preserve an existing operator-key verifier env binding."
  }
}
"""

EXPECTED_RUNS = (
    "presenter_mode_defaults_off",
    "creation_requires_a_key_by_default",
    "default_router_still_requires_a_key",
    "presenter_mode_permits_keyless_creation",
    "presenter_mode_permits_the_default_router",
    "presenter_mode_still_requires_a_model",
    "operator_key_still_works_without_presenter_mode",
    "operator_key_permits_the_default_router",
    "presenter_mode_preserves_an_existing_verifier",
)

INVALID_MESSAGE_CASES = (
    (
        "creation requires a key by default",
        ["-var=entra_auth_enabled=false", "-var=agent_creation_enabled=true", "-var=agent_creation_model=demo-model"],
    ),
    (
        "default Router still requires a key",
        ["-var=entra_auth_enabled=false", "-var=agent_creation_enabled=true"],
    ),
    (
        "presenter mode still requires a model",
        [
            "-var=entra_auth_enabled=false",
            "-var=agent_creation_enabled=true",
            "-var=private_presenter_mode=true",
            "-var=agent_creation_model=",
        ],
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


def _extract_block(hcl_text: str, header: str) -> str:
    pattern = rf"^{re.escape(header)}\s*\{{"
    match = re.search(pattern, hcl_text, flags=re.MULTILINE)
    if match is None:
        raise AssertionError(f"Missing Terraform block: {header}")
    start = match.start()
    brace_start = hcl_text.find("{", match.start())
    depth = 0
    for idx in range(brace_start, len(hcl_text)):
        ch = hcl_text[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return hcl_text[start : idx + 1]
    raise AssertionError(f"Unbalanced braces in Terraform block: {header}")


def _extract_agent_creation_model_local(hcl_text: str) -> str:
    locals_block = _extract_block(hcl_text, "locals")
    match = re.search(r"(?m)^\s*agent_creation_model\s*=\s*", locals_block)
    if match is None:
        raise AssertionError("Missing resolved agent creation model.")
    expr_start = match.end()
    paren_start = locals_block.find("(", expr_start)
    if paren_start == -1:
        line_end = locals_block.find("\n", expr_start)
        return locals_block[expr_start : line_end if line_end != -1 else len(locals_block)].strip()
    depth = 0
    for idx in range(paren_start, len(locals_block)):
        ch = locals_block[idx]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return locals_block[expr_start : idx + 1].strip()
    raise AssertionError("Unbalanced parentheses in agent_creation_model local.")


def _build_presenter_harness(source: str, entra_source: str) -> tuple[str, str]:
    variables = [
        _extract_block(source, f'variable "{name}"')
        for name in (
            "agent_creation_enabled",
            "private_presenter_mode",
            "agent_creation_model",
            "agent_creation_key_secret_id",
        )
    ]
    variables.extend(
        _extract_block(entra_source, f'variable "{name}"')
        for name in (
            "entra_auth_enabled",
            "enable_creation_key_break_glass",
        )
    )

    container_app = _extract_block(source, 'resource "azurerm_container_app" "this"')
    guard = re.search(
        r'precondition\s*\{\s*condition\s*=\s*(?P<condition>!var\.agent_creation_enabled[^\r\n]+)\s*error_message\s*=\s*(?P<message>"[^"\r\n]+")',
        container_app,
        flags=re.DOTALL,
    )
    if guard is None:
        raise AssertionError("Missing Container App creation precondition.")

    creation_model = _extract_agent_creation_model_local(source)

    key_environment = re.search(
        r'dynamic\s+"env"\s*\{\s*for_each\s*=\s*(?P<selector>[^\r\n]+)\s*content\s*\{\s*name\s*=\s*"WORKBENCH_CREATION_KEY_SHA256"\s*secret_name\s*=\s*"agent-creation-key-verifier"',
        container_app,
        flags=re.DOTALL,
    )
    if key_environment is None:
        raise AssertionError("Missing conditional operator-key environment setting.")

    env_settings: list[str] = []
    for name in (
        "WORKBENCH_MODE",
        "WORKBENCH_AGENT_CREATION_ENABLED",
        "WORKBENCH_PRIVATE_PRESENTER_MODE",
        "WORKBENCH_AGENT_CREATION_MODEL",
    ):
        match = re.search(rf"(?m)^\s*{name}\s*=\s*(?P<value>[^\r\n]+)", container_app)
        if match is None:
            raise AssertionError(f"Missing Container App environment setting: {name}")
        env_settings.append(f"    {name} = {match.group('value').strip()}")

    harness_tf = (
        "\n\n".join(variables)
        + "\n\n"
        + "locals {\n"
        + "  platform_outputs = {}\n"
        + f"  agent_creation_model = {creation_model}\n"
        + "}\n\n"
        + 'resource "terraform_data" "settings" {\n'
        + "  input = {\n"
        + "\n".join(env_settings)
        + "\n"
        + f"    key_environment = {key_environment.group('selector').strip()}\n"
        + "  }\n"
        + "  lifecycle {\n"
        + "    precondition {\n"
        + f"      condition     = {guard.group('condition').strip()}\n"
        + f"      error_message = {guard.group('message').strip()}\n"
        + "    }\n"
        + "  }\n"
        + "}\n"
    )
    expected_message = guard.group("message").strip().strip('"')
    return harness_tf, expected_message


class PrivatePresenterModeTests(unittest.TestCase):
    def test_container_app_environment_stays_private_and_internal(self) -> None:
        source = WORKBENCH_INFRA_MAIN.read_text(encoding="utf-8")
        environment_block = _extract_block(source, 'resource "azurerm_container_app_environment" "this"')
        self.assertRegex(
            environment_block,
            r"(?m)^\s*internal_load_balancer_enabled\s*=\s*true\s*$",
            "The Container Apps environment must remain internal.",
        )
        self.assertRegex(
            environment_block,
            r'(?m)^\s*public_network_access\s*=\s*"Disabled"\s*$',
            "The Container Apps environment must disable public network access.",
        )

    def test_presenter_mode_contracts_via_terraform_test(self) -> None:
        source = WORKBENCH_INFRA_MAIN.read_text(encoding="utf-8")
        entra_source = WORKBENCH_INFRA_ENTRA.read_text(encoding="utf-8")
        harness_tf, _ = _build_presenter_harness(source, entra_source)
        env = _isolated_env()

        with tempfile.TemporaryDirectory(
            prefix="tf-presenter-mode-",
            ignore_cleanup_errors=True,
        ) as temp_dir:
            work_dir = Path(temp_dir)
            (work_dir / "main.tf").write_text(harness_tf, encoding="utf-8")
            tests_dir = work_dir / "tests"
            tests_dir.mkdir()
            (tests_dir / "presenter_mode.tftest.hcl").write_text(
                PRESENTER_MODE_TFTEST_HCL,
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
                f"Presenter mode terraform test failed:\nSTDOUT:\n{test_result.stdout}\nSTDERR:\n{test_result.stderr}",
            )

            for run_name in EXPECTED_RUNS:
                self.assertIn(
                    f'run "{run_name}"... pass',
                    test_result.stdout,
                    f"Expected Terraform test run {run_name!r} to pass.",
                )

    def test_invalid_cases_report_container_app_precondition_message(self) -> None:
        source = WORKBENCH_INFRA_MAIN.read_text(encoding="utf-8")
        entra_source = WORKBENCH_INFRA_ENTRA.read_text(encoding="utf-8")
        harness_tf, expected_message = _build_presenter_harness(source, entra_source)
        normalized_expected = re.sub(r"\s+", " ", expected_message).strip()
        env = _isolated_env()

        with tempfile.TemporaryDirectory(
            prefix="tf-presenter-messages-",
            ignore_cleanup_errors=True,
        ) as temp_dir:
            work_dir = Path(temp_dir)
            (work_dir / "main.tf").write_text(harness_tf, encoding="utf-8")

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

            for case_name, var_args in INVALID_MESSAGE_CASES:
                with self.subTest(case=case_name):
                    result = _run_terraform(
                        ["plan", "-input=false", "-refresh=false", "-no-color", *var_args],
                        cwd=work_dir,
                        env=env,
                    )
                    combined = f"{result.stdout}\n{result.stderr}"
                    normalized_output = re.sub(r"\s+", " ", combined)
                    self.assertNotEqual(
                        result.returncode,
                        0,
                        f"Expected validation failure for {case_name}, but plan succeeded:\n{combined}",
                    )
                    self.assertIn(
                        normalized_expected,
                        normalized_output,
                        f"Unexpected validation failure for {case_name}:\n{combined}",
                    )


if __name__ == "__main__":
    unittest.main()
