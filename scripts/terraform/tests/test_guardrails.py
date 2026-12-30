"""Offline Terraform contract tests for the Foundry RAI guardrails baseline (#482).

Native `terraform test` directly on the root `terraform/` module currently fails in
Terraform 1.16.4 because `mock_provider` does not support `ephemeral` resources
(`ephemeral.azurerm_key_vault_secret.jumpbox_admin` and AVM storage account keys).
This suite combines:
1. Native `terraform test` (with `mock_provider "azapi"`) over the real
   `terraform/guardrails.tf`, `terraform/model-router.tf`, `terraform/variables.tf`,
   `terraform/modules/model-router/`, and the exact `local.ai_model_deployments`
   expression from `terraform/main.tf` against a minimal `module "ai_foundry"` stub.
2. Live DAG verification via `terraform -chdir=terraform graph -type=plan` on the
   unmodified root `terraform/` directory to prove zero cycles and exact
   policy-before-deployment ordering.
"""

from __future__ import annotations

from collections import deque
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[3]
TERRAFORM_DIR = REPO_ROOT / "terraform"
EDGE_PATTERN = re.compile(r'"([^"]+)"\s*->\s*"([^"]+)"')


def _terraform_bin() -> str:
    return os.environ.get("TERRAFORM_BIN", "terraform")


def _run_terraform(args: list[str], *, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [_terraform_bin(), *args],
        cwd=str(cwd) if cwd is not None else None,
        capture_output=True,
        text=True,
        check=False,
    )


def _extract_ai_model_deployments_locals_block(main_tf_text: str) -> str:
    """Extract the balanced `locals { ... }` block that defines `ai_model_deployments`."""
    search_pos = 0
    while True:
        marker = re.search(r"(?m)^locals\s*\{", main_tf_text[search_pos:])
        if marker is None:
            raise AssertionError("Could not find locals block defining ai_model_deployments in terraform/main.tf")
        block_start = search_pos + marker.start()
        brace_start = search_pos + marker.end() - 1
        depth = 0
        idx = brace_start
        while idx < len(main_tf_text):
            ch = main_tf_text[idx]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    block = main_tf_text[block_start : idx + 1]
                    if re.search(r"\bai_model_deployments\s*=", block):
                        return block
                    search_pos = idx + 1
                    break
            idx += 1
        else:
            raise AssertionError("Unbalanced braces while parsing locals block in terraform/main.tf")


def _extract_block(hcl_text: str, header_pattern: str) -> str:
    match = re.search(header_pattern, hcl_text, flags=re.MULTILINE)
    if match is None:
        raise AssertionError(f"Could not find block matching {header_pattern!r}")
    start = match.start()
    brace_start = hcl_text.find("{", match.start())
    if brace_start == -1:
        raise AssertionError(f"Missing opening brace for block matching {header_pattern!r}")
    depth = 0
    for idx in range(brace_start, len(hcl_text)):
        ch = hcl_text[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return hcl_text[start : idx + 1]
    raise AssertionError(f"Unbalanced braces for block matching {header_pattern!r}")


def _parse_graph_edges(dot_output: str) -> dict[str, set[str]]:
    edges: dict[str, set[str]] = {}
    for source, target in EDGE_PATTERN.findall(dot_output):
        edges.setdefault(source, set()).add(target)
    return edges


def _depends_on(edges: dict[str, set[str]], start_node: str, target_node: str) -> bool:
    visited: set[str] = set()
    queue: deque[str] = deque([start_node])
    while queue:
        node = queue.popleft()
        if node == target_node:
            return True
        if node in visited:
            continue
        visited.add(node)
        queue.extend(edges.get(node, ()))
    return False


HARNESS_VERSIONS_TF = """\
terraform {
  required_version = "~> 1.16.4"

  required_providers {
    azapi = {
      source  = "Azure/azapi"
      version = "~> 2.12.0"
    }
  }
}
"""

HARNESS_STUB_MAIN_TF = """\
locals {
  tags = {
    environment = "dev"
    project     = "foundry-agent-lab"
  }
}

module "ai_foundry" {
  source               = "./stub-ai-foundry"
  ai_model_deployments = local.ai_model_deployments
}
"""

STUB_AI_FOUNDRY_TF = """\
variable "ai_model_deployments" {
  type = any
}

output "ai_foundry_id" {
  value = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-aifnd-dev/providers/Microsoft.CognitiveServices/accounts/aif-aifnd-dev"
}

output "ai_model_deployments" {
  value = var.ai_model_deployments
}
"""

GUARDRAILS_TFTEST_HCL = """\
mock_provider "azapi" {
  mock_data "azapi_resource" {
    defaults = {
      name = "model-router"
      output = {
        properties = {
          routing = {
            mode = "balanced"
            models = [
              { format = "OpenAI", name = "gpt-4o-mini", version = "2024-07-18" },
              { format = "OpenAI", name = "gpt-4.1-nano", version = "2025-04-14" },
              { format = "OpenAI", name = "gpt-4.1-mini", version = "2025-04-14" },
              { format = "OpenAI", name = "gpt-4.1", version = "2025-04-14" },
              { format = "OpenAI", name = "gpt-5-mini", version = "2025-08-07" },
              { format = "OpenAI", name = "gpt-5.1", version = "2025-11-13" },
              { format = "OpenAI", name = "gpt-5.4-nano", version = "2026-03-17" },
              { format = "OpenAI", name = "gpt-5.4-mini", version = "2026-03-17" },
              { format = "OpenAI", name = "gpt-5.6-luna", version = "2026-07-09" },
              { format = "OpenAI", name = "gpt-6-luna", version = "2026-09-22" },
              { format = "OpenAI", name = "gpt-6-sol", version = "2026-09-22" },
              { format = "OpenAI", name = "gpt-6.1-sol", version = "2026-09-29" },
              { format = "OpenAI", name = "gpt-6.1-terra", version = "2026-10-26" },
              { format = "OpenAI-OSS", name = "gpt-oss-120b", version = "1" },
              { format = "Meta", name = "Llama-4-Maverick-17B-128E-Instruct-FP8", version = "1" },
              { format = "DeepSeek", name = "DeepSeek-V3.2", version = "1" },
              { format = "DeepSeek", name = "DeepSeek-V4.1-Flash", version = "2026-09-10" },
              { format = "xAI", name = "grok-4.6", version = "1" },
              { format = "xAI", name = "grok-4-1-fast-reasoning", version = "1" },
            ]
          }
        }
      }
    }
  }
}

variables {
  subscription_id = "11111111-2222-3333-4444-555555555555"
}

run "baseline_policy_and_default_deployments" {
  command = plan

  assert {
    condition = (
      var.model_router_deployment.routing_mode == "balanced" &&
      length(var.model_router_deployment.models) == 17 &&
      !anytrue([for model in var.model_router_deployment.models : contains(["gpt-5", "gpt-5-nano"], model.name)])
    )
    error_message = "The default Router must stay balanced across the 17 remaining models without the two retiring GPT-5 variants."
  }

  assert {
    condition = (
      azapi_resource.foundry_rai_policy.type == "Microsoft.CognitiveServices/accounts/raiPolicies@2024-10-01" &&
      azapi_resource.foundry_rai_policy.name == "lab-baseline" &&
      azapi_resource.foundry_rai_policy.parent_id == module.ai_foundry.ai_foundry_id &&
      azapi_resource.foundry_rai_policy.tags == tomap(local.tags) &&
      azapi_resource.foundry_rai_policy.body.properties.basePolicyName == "Microsoft.DefaultV2" &&
      azapi_resource.foundry_rai_policy.body.properties.mode == "Blocking" &&
      length(azapi_resource.foundry_rai_policy.body.properties.contentFilters) == 12
    )
    error_message = "lab-baseline must use Microsoft.CognitiveServices/accounts/raiPolicies@2024-10-01 in Blocking mode based on Microsoft.DefaultV2 with 12 explicit filters and standard tags."
  }

  assert {
    condition = alltrue(flatten([
      for category in ["Hate", "Sexual", "Selfharm", "Violence"] : [
        for source in ["Prompt", "Completion"] : (
          length([
            for filter in azapi_resource.foundry_rai_policy.body.properties.contentFilters : filter
            if filter.name == category &&
            filter.source == source &&
            filter.enabled == true &&
            filter.blocking == true &&
            try(filter.severityThreshold, null) == "Medium"
          ]) == 1
        )
      ]
    ]))
    error_message = "All four harm categories (Hate, Sexual, Selfharm, Violence) must enforce Medium severity blocking on both Prompt and Completion."
  }

  assert {
    condition = alltrue([
      for expected in [
        { name = "Jailbreak", source = "Prompt", blocking = true },
        { name = "Indirect Attack", source = "Prompt", blocking = true },
        { name = "Protected Material Text", source = "Completion", blocking = true },
        { name = "Protected Material Code", source = "Completion", blocking = false },
      ] : length([
        for filter in azapi_resource.foundry_rai_policy.body.properties.contentFilters : filter
        if filter.name == expected.name &&
        filter.source == expected.source &&
        filter.enabled == true &&
        filter.blocking == expected.blocking &&
        !contains(keys(filter), "severityThreshold")
      ]) == 1
    ])
    error_message = "Direct and indirect prompt shields and protected text must block; protected code must annotate only. All four must be enabled binary filters on the correct source."
  }

  assert {
    condition = (
      length(module.ai_foundry.ai_model_deployments) == 0 &&
      module.model_router.rai_policy_name == "lab-baseline" &&
      module.model_router_triage.rai_policy_name == null &&
      module.model_router_triage.model_router_deployment_name == null
    )
    error_message = "Default router-only configuration must deploy no fixed primary model, leave opt-in triage Router disabled, and bind lab-baseline to Model Router."
  }
}

run "opt_in_triage_router_uses_cost_mode_and_lab_baseline" {
  command = plan

  variables {
    model_router_triage_deployment = {}
  }

  assert {
    condition = (
      module.model_router_triage.rai_policy_name == "lab-baseline" &&
      var.model_router_triage_deployment.deployment_name == "model-router-triage" &&
      var.model_router_triage_deployment.sku_name == "GlobalStandard" &&
      var.model_router_triage_deployment.capacity == 10 &&
      var.model_router_triage_deployment.routing_mode == "cost" &&
      length(var.model_router_triage_deployment.models) == 6 &&
      !anytrue([for model in var.model_router_triage_deployment.models : contains(["gpt-5", "gpt-5-nano"], model.name)])
    )
    error_message = "Opt-in triage Model Router must default to cost mode, six nonretiring models, capacity 10, GlobalStandard, and bind lab-baseline."
  }
}

run "reject_triage_router_name_collision_with_primary_router" {
  command = plan

  variables {
    model_router_triage_deployment = {
      deployment_name = "MODEL-ROUTER"
    }
  }

  expect_failures = [var.model_router_triage_deployment]
}

run "additional_deployments_bind_lab_baseline" {
  command = plan

  variables {
    model_deployment = {
      deployment_name = "gpt-4.1"
      format          = "OpenAI"
      name            = "gpt-4.1"
      version         = "2025-04-14"
      sku_name        = "GlobalStandard"
      capacity        = 10
    }
    additional_model_deployments = {
      "gpt-4-1-mini" = {
        format   = "OpenAI"
        name     = "gpt-4.1-mini"
        version  = "2025-04-14"
        sku_name = "GlobalStandard"
        capacity = 10
      }
      "o4-mini" = {
        format   = "OpenAI"
        name     = "o4-mini"
        version  = "2025-04-16"
        sku_name = "GlobalStandard"
        capacity = 10
      }
    }
  }

  assert {
    condition = (
      length(module.ai_foundry.ai_model_deployments) == 3 &&
      alltrue([for deployment in values(module.ai_foundry.ai_model_deployments) : deployment.rai_policy_name == "lab-baseline"]) &&
      module.model_router.rai_policy_name == "lab-baseline"
    )
    error_message = "Every primary, additional, and Model Router deployment must bind lab-baseline."
  }
}

run "disabled_router_keeps_fixed_deployments_guarded" {
  command = plan

  variables {
    model_deployment = {
      deployment_name = "gpt-4.1"
      format          = "OpenAI"
      name            = "gpt-4.1"
      version         = "2025-04-14"
      sku_name        = "GlobalStandard"
      capacity        = 10
    }
    model_router_deployment = null
  }

  assert {
    condition = (
      azapi_resource.foundry_rai_policy.name == "lab-baseline" &&
      module.ai_foundry.ai_model_deployments["primary"].rai_policy_name == "lab-baseline" &&
      module.model_router.rai_policy_name == null
    )
    error_message = "Disabling Model Router must keep lab-baseline bound to the primary deployment."
  }
}
"""


class FoundryGuardrailsContractTests(unittest.TestCase):
    def test_root_module_wires_ai_model_deployments_and_router_policy(self) -> None:
        main_tf = (TERRAFORM_DIR / "main.tf").read_text(encoding="utf-8")
        ai_foundry_block = _extract_block(main_tf, r'^module\s+"ai_foundry"\s*\{')
        self.assertRegex(
            ai_foundry_block,
            r"(?m)^\s*ai_model_deployments\s*=\s*local\.ai_model_deployments\s*$",
            'module "ai_foundry" must consume local.ai_model_deployments.',
        )

        router_tf = (TERRAFORM_DIR / "model-router.tf").read_text(encoding="utf-8")
        router_block = _extract_block(router_tf, r'^module\s+"model_router"\s*\{')
        self.assertRegex(
            router_block,
            r"(?m)^\s*rai_policy_name\s*=\s*azapi_resource\.foundry_rai_policy\.name\s*$",
            'module "model_router" must bind azapi_resource.foundry_rai_policy.name.',
        )
        triage_block = _extract_block(router_tf, r'^module\s+"model_router_triage"\s*\{')
        self.assertRegex(
            triage_block,
            r"(?m)^\s*rai_policy_name\s*=\s*azapi_resource\.foundry_rai_policy\.name\s*$",
            'module "model_router_triage" must bind azapi_resource.foundry_rai_policy.name.',
        )

    def test_guardrails_policy_and_deployment_bindings_via_terraform_test(self) -> None:
        main_tf = (TERRAFORM_DIR / "main.tf").read_text(encoding="utf-8")
        deployments_locals_block = _extract_ai_model_deployments_locals_block(main_tf)

        with tempfile.TemporaryDirectory(
            prefix="tf-guardrails-test-",
            ignore_cleanup_errors=True,
        ) as temp_dir:
            work_dir = Path(temp_dir)
            shutil.copy2(TERRAFORM_DIR / "guardrails.tf", work_dir / "guardrails.tf")
            shutil.copy2(TERRAFORM_DIR / "model-router.tf", work_dir / "model-router.tf")
            shutil.copy2(TERRAFORM_DIR / "variables.tf", work_dir / "variables.tf")
            shutil.copytree(
                TERRAFORM_DIR / "modules" / "model-router",
                work_dir / "modules" / "model-router",
                ignore=shutil.ignore_patterns(".terraform", ".terraform.lock.hcl"),
            )

            (work_dir / "versions.tf").write_text(HARNESS_VERSIONS_TF, encoding="utf-8")
            (work_dir / "main.tf").write_text(
                deployments_locals_block + "\n\n" + HARNESS_STUB_MAIN_TF,
                encoding="utf-8",
            )

            stub_dir = work_dir / "stub-ai-foundry"
            stub_dir.mkdir()
            (stub_dir / "main.tf").write_text(STUB_AI_FOUNDRY_TF, encoding="utf-8")

            tests_dir = work_dir / "tests"
            tests_dir.mkdir()
            (tests_dir / "guardrails.tftest.hcl").write_text(GUARDRAILS_TFTEST_HCL, encoding="utf-8")

            init_args = ["init", "-backend=false", "-input=false", "-no-color"]
            cached_providers = TERRAFORM_DIR / ".terraform" / "providers"
            if cached_providers.is_dir():
                init_args.append(f"-plugin-dir={cached_providers}")

            init_result = _run_terraform(init_args, cwd=work_dir)
            self.assertEqual(
                init_result.returncode,
                0,
                f"terraform init failed:\nSTDOUT:\n{init_result.stdout}\nSTDERR:\n{init_result.stderr}",
            )

            test_result = _run_terraform(["test", "-no-color"], cwd=work_dir)
            self.assertEqual(
                test_result.returncode,
                0,
                f"terraform test failed:\nSTDOUT:\n{test_result.stdout}\nSTDERR:\n{test_result.stderr}",
            )

    def test_root_dependency_graph_orders_policy_before_deployments(self) -> None:
        graph_result = _run_terraform([f"-chdir={TERRAFORM_DIR}", "graph", "-type=plan"])
        self.assertEqual(
            graph_result.returncode,
            0,
            f"terraform graph -type=plan failed (possible cycle or uninitialized root):\n"
            f"STDOUT:\n{graph_result.stdout}\nSTDERR:\n{graph_result.stderr}",
        )

        edges = _parse_graph_edges(graph_result.stdout)
        rai_policy = "[root] azapi_resource.foundry_rai_policy (expand)"
        foundry_account_output = "[root] module.ai_foundry.output.ai_foundry_id (expand)"
        foundry_account = "[root] module.ai_foundry.azapi_resource.ai_foundry (expand)"
        model_deployments = "[root] module.ai_foundry.azapi_resource.ai_model_deployment (expand)"
        model_router = "[root] module.model_router.azapi_resource.model_router (expand)"
        model_router_triage = "[root] module.model_router_triage.azapi_resource.model_router (expand)"

        self.assertIn(rai_policy, edges, "foundry_rai_policy missing from Terraform plan graph.")
        self.assertTrue(
            _depends_on(edges, rai_policy, foundry_account_output),
            "foundry_rai_policy must depend on module.ai_foundry.output.ai_foundry_id.",
        )
        self.assertTrue(
            _depends_on(edges, rai_policy, foundry_account),
            "foundry_rai_policy must depend on module.ai_foundry.azapi_resource.ai_foundry.",
        )
        self.assertTrue(
            _depends_on(edges, model_deployments, rai_policy),
            "Primary and additional model deployments must depend on azapi_resource.foundry_rai_policy.",
        )
        self.assertTrue(
            _depends_on(edges, model_router, rai_policy),
            "Model Router deployment must depend on azapi_resource.foundry_rai_policy.",
        )
        self.assertTrue(
            _depends_on(edges, model_router_triage, rai_policy),
            "Triage Model Router deployment must depend on azapi_resource.foundry_rai_policy.",
        )
        self.assertFalse(
            _depends_on(edges, rai_policy, model_deployments),
            "foundry_rai_policy must not depend on model deployments (cycle risk).",
        )
        self.assertFalse(
            _depends_on(edges, rai_policy, model_router),
            "foundry_rai_policy must not depend on model_router (cycle risk).",
        )
        self.assertFalse(
            _depends_on(edges, rai_policy, model_router_triage),
            "foundry_rai_policy must not depend on model_router_triage (cycle risk).",
        )


if __name__ == "__main__":
    unittest.main()
