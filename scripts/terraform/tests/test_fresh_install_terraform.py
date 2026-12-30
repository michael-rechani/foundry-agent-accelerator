"""Offline fresh-install Terraform tests for naming and empty-state BYOR planning.

Native `terraform test` directly on the root `terraform/` module fails in
Terraform 1.16.4 because `mock_provider` does not yet support `ephemeral`
resources (`ephemeral.azurerm_key_vault_secret.jumpbox_admin` and the AVM
storage submodule's `ephemeral.azapi_resource_action.storage_account_keys`).

This suite proves both fresh-install fixes offline against the real root
`terraform/` configuration, real `Azure/naming/azurerm` 0.4.4, and real
`Azure/avm-ptn-aiml-ai-foundry/azurerm` 0.14.0:
1. Full empty-state `terraform test` (`command = plan`) against the entire root
   `terraform/` module with `enable_agent_service = true` (and `false`), stripping
   only the two unsupported `ephemeral` blocks in a temporary copy while leaving
   `main.tf`, `naming.tf`, `keyless-*.tf`, and `ai_foundry/main.byor.tf` untouched.
2. Concrete verification of `local.agent_storage_account_name`, zero naming drift
   on all other resources and explicit overrides, and exact ARM resource ID
   formatting for Cosmos DB and Agent Storage.
3. Unmodified root `terraform graph -type=plan` verification proving zero cycles
   and explicit creation ordering from `azapi_resource.agent_storage` and
   `azapi_resource.cosmos` to `module.ai_foundry`.
"""

from __future__ import annotations

from collections import deque
import json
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

SCRUBBED_PREFIXES = ("TF_VAR_", "TF_CLI_ARGS", "ARM_", "AZURE_")
SCRUBBED_EXACT = {"TF_DATA_DIR", "TF_INPUT", "TF_PLUGIN_CACHE_DIR"}

FRESH_INSTALL_TFTEST_HCL = """\
mock_provider "azurerm" {
  mock_data "azurerm_client_config" {
    defaults = {
      tenant_id       = "22222222-3333-4444-5555-666666666666"
      subscription_id = "11111111-2222-3333-4444-555555555555"
      object_id       = "33333333-4444-5555-5555-666666666666"
    }
  }
}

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
            ]
          }
        }
      }
    }
  }
}

variables {
  subscription_id         = "11111111-2222-3333-4444-555555555555"
  deployment_principal_id = "44444444-5555-6666-7777-888888888888"
}

run "deployer_access_uses_pinned_principal_not_caller" {
  command = plan

  assert {
    condition = (
      data.azurerm_client_config.current.object_id != var.deployment_principal_id &&
      azurerm_role_assignment.deployer_foundry_user.principal_id == var.deployment_principal_id
    )
    error_message = "The deployer grant must keep the pinned operator when Terraform runs as a different caller."
  }
}

run "deployer_access_requires_pinned_principal" {
  command = plan

  variables {
    deployment_principal_id = null
  }

  expect_failures = [azurerm_role_assignment.deployer_foundry_user]
}

# Empty-state fresh plan with unknown resource IDs and unknown random_string:
# before the deterministic ARM ID fix, AVM ai_foundry failed with
# "Invalid for_each argument" in main.byor.tf on storage_account and cosmosdb.
run "fresh_empty_state_plan_agent_service_enabled" {
  command = plan

  variables {
    enable_agent_service = true
  }

  assert {
    condition = (
      var.enable_agent_service == true &&
      azapi_resource.agent_storage.type == "Microsoft.Storage/storageAccounts@2025-01-01" &&
      azapi_resource.cosmos.type == "Microsoft.DocumentDB/databaseAccounts@2024-11-15" &&
      length(keys(module.ai_foundry.cosmos_db_id)) == 1 &&
      length(keys(module.ai_foundry.storage_account_id)) == 1
    )
    error_message = "Expected enable_agent_service = true fresh-install plan to succeed without -target and wire BYOR Cosmos/Storage references."
  }
}

run "fresh_empty_state_plan_agent_service_disabled" {
  command = plan

  variables {
    enable_agent_service = false
  }

  assert {
    condition = (
      var.enable_agent_service == false &&
      length(keys(module.ai_foundry.cosmos_db_id)) == 0 &&
      length(keys(module.ai_foundry.storage_account_id)) == 0
    )
    error_message = "Expected enable_agent_service = false fresh-install plan to succeed with empty BYOR maps."
  }
}

run "evaluation_caller_access_defaults_to_no_grant" {
  command = plan

  assert {
    condition     = length(azurerm_role_assignment.evaluation_caller_foundry_user) == 0
    error_message = "Evaluation callers must not get account access by default."
  }
}

run "evaluation_caller_access_is_account_scoped" {
  command = plan

  variables {
    evaluation_caller_principal_ids = [
      "aaaaaaaa-0000-0000-0000-000000000001",
      "AAAAAAAA-0000-0000-0000-000000000001",
      "bbbbbbbb-0000-0000-0000-000000000002",
    ]
  }

  override_resource {
    target          = module.ai_foundry.azapi_resource.ai_foundry
    override_during = plan
    values = {
      id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-test/providers/Microsoft.CognitiveServices/accounts/foundry-test"
    }
  }

  assert {
    condition = (
      toset(keys(azurerm_role_assignment.evaluation_caller_foundry_user)) == toset([
        "aaaaaaaa-0000-0000-0000-000000000001",
        "bbbbbbbb-0000-0000-0000-000000000002",
      ]) &&
      alltrue([
        for id, assignment in azurerm_role_assignment.evaluation_caller_foundry_user :
        assignment.principal_id == id &&
        assignment.scope == module.ai_foundry.ai_foundry_id &&
        assignment.role_definition_id == "/subscriptions/11111111-2222-3333-4444-555555555555/providers/Microsoft.Authorization/roleDefinitions/53ca6127-db72-4b80-b1b0-d745d6d5456d"
      ])
    )
    error_message = "Only the selected callers should get Foundry User, once each, on the Foundry account."
  }
}

run "evaluation_caller_access_requires_object_guids" {
  command = plan

  variables {
    evaluation_caller_principal_ids = ["not-a-guid"]
  }

  expect_failures = [var.evaluation_caller_principal_ids]
}

# Concrete naming and deterministic ARM resource ID checks with a fixed random suffix.
run "fresh_install_naming_and_arm_ids_default" {
  command = plan

  override_resource {
    target          = module.naming.random_string.first_letter
    override_during = plan
    values = {
      result = "a"
    }
  }

  override_resource {
    target          = module.naming.random_string.main
    override_during = plan
    values = {
      result = "b12c00000000000000000000000000000000000000000000000000000000"
    }
  }

  variables {
    base_name            = "aifnd"
    environment          = "dev"
    enable_agent_service = true
  }

  assert {
    condition = (
      azapi_resource.agent_storage.name == "staifnddevab12c" &&
      can(regex("^[a-z0-9]{3,24}$", azapi_resource.agent_storage.name)) &&
      !strcontains(azapi_resource.agent_storage.name, "-")
    )
    error_message = "Default fresh-install agent storage account name must strip hyphens and match ^[a-z0-9]{3,24}$."
  }

  assert {
    condition = (
      azurerm_resource_group.this.name == "rg-aifnd-dev-ab12c" &&
      azapi_resource.cosmos.name == "cosmos-aifnd-dev-ab12c" &&
      azapi_resource.platform_logs.name == "log-aifnd-dev-ab12c" &&
      azurerm_virtual_network.this.name == "vnet-aifnd-dev-ab12c" &&
      local.foundry_account_name == "foundry-hosted-agents-aifnd-dev-ab12c"
    )
    error_message = "All other module.naming-derived resource names must have zero drift."
  }

  assert {
    condition = (
      local.cosmosdb_account_resource_id == "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-aifnd-dev-ab12c/providers/Microsoft.DocumentDB/databaseAccounts/cosmos-aifnd-dev-ab12c" &&
      local.agent_storage_account_resource_id == "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-aifnd-dev-ab12c/providers/Microsoft.Storage/storageAccounts/staifnddevab12c" &&
      module.ai_foundry.cosmos_db_id["agent"] == local.cosmosdb_account_resource_id &&
      module.ai_foundry.storage_account_id["agent"] == local.agent_storage_account_resource_id
    )
    error_message = "Deterministic ARM resource IDs must match Azure's canonical format and flow cleanly through module.ai_foundry."
  }
}

run "fresh_install_naming_hyphenated_base_name_and_stage" {
  command = plan

  override_resource {
    target          = module.naming.random_string.first_letter
    override_during = plan
    values = {
      result = "z"
    }
  }

  override_resource {
    target          = module.naming.random_string.main
    override_during = plan
    values = {
      result = "9y8x00000000000000000000000000000000000000000000000000000000"
    }
  }

  variables {
    base_name            = "ai-fnd"
    environment          = "stage"
    enable_agent_service = true
  }

  assert {
    condition = (
      azapi_resource.agent_storage.name == "staifndstagez9y8x" &&
      can(regex("^[a-z0-9]{3,24}$", azapi_resource.agent_storage.name)) &&
      length(azapi_resource.agent_storage.name) <= 24
    )
    error_message = "Hyphenated base_name values must still produce a valid ^[a-z0-9]{3,24}$ storage account name."
  }
}

run "fresh_install_naming_max_length_base_name_and_stage" {
  command = plan

  override_resource {
    target          = module.naming.random_string.first_letter
    override_during = plan
    values = {
      result = "q"
    }
  }

  override_resource {
    target          = module.naming.random_string.main
    override_during = plan
    values = {
      result = "9x8y00000000000000000000000000000000000000000000000000000000"
    }
  }

  variables {
    base_name            = "abcdefg"
    environment          = "stage"
    enable_agent_service = true
  }

  assert {
    condition = (
      azapi_resource.agent_storage.name == "stabcdefgstageq9x8y" &&
      can(regex("^[a-z0-9]{3,24}$", azapi_resource.agent_storage.name)) &&
      endswith(azapi_resource.agent_storage.name, "q9x8y")
    )
    error_message = "Max-length base_name and stage environment must preserve the 5-character random suffix within 24 characters."
  }
}

run "explicit_overrides_have_zero_drift" {
  command = plan

  override_resource {
    target          = module.naming.random_string.first_letter
    override_during = plan
    values = {
      result = "a"
    }
  }

  override_resource {
    target          = module.naming.random_string.main
    override_during = plan
    values = {
      result = "b12c00000000000000000000000000000000000000000000000000000000"
    }
  }

  variables {
    agent_storage_account_name = "stexisting01"
    cosmosdb_account_name      = "cosmos-existing-01"
    enable_agent_service       = true
  }

  assert {
    condition = (
      azapi_resource.agent_storage.name == "stexisting01" &&
      azapi_resource.cosmos.name == "cosmos-existing-01" &&
      local.agent_storage_account_resource_id == "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-aifnd-dev-ab12c/providers/Microsoft.Storage/storageAccounts/stexisting01" &&
      local.cosmosdb_account_resource_id == "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-aifnd-dev-ab12c/providers/Microsoft.DocumentDB/databaseAccounts/cosmos-existing-01"
    )
    error_message = "Explicit storage and Cosmos DB overrides must be preserved with zero drift."
  }
}

run "single_region_westus3_defaults" {
  command = plan

  variables {
    enable_agent_service = true
  }

  assert {
    condition = (
      local.default_location == "westus3" &&
      local.deployment_location == "westus3" &&
      var.jumpbox_location == "westus3" &&
      var.api_management_location == "westus3" &&
      local.region_preference.display_name == "West US 3" &&
      local.region_preference.storage_replication_type == "ZRS"
    )
    error_message = "Default platform, management VNet, and API Management regions must align on single-region westus3 with ZRS storage."
  }

  assert {
    condition = (
      azurerm_resource_group.this.location == "westus3" &&
      azurerm_virtual_network.this.location == "westus3" &&
      azurerm_virtual_network.jumpbox[0].location == "westus3" &&
      azapi_resource.agent_storage.location == "westus3" &&
      azapi_resource.agent_storage.body.sku.name == "Standard_ZRS" &&
      azapi_resource.cosmos.location == "westus3" &&
      azapi_resource.cosmos.body.properties.locations[0].locationName == "West US 3"
    )
    error_message = "Default fresh-install resources must deploy into westus3 with Standard_ZRS agent storage."
  }
}

run "single_region_westus3_defaults_with_apim" {
  command = plan

  variables {
    enable_api_management          = true
    approve_public_api_management  = true
    api_management_publisher_email = "owner@example.com"
  }

  assert {
    condition = (
      local.deployment_location == "westus3" &&
      var.jumpbox_location == "westus3" &&
      var.api_management_location == "westus3" &&
      azurerm_virtual_network.jumpbox[0].location == "westus3" &&
      azurerm_network_security_group.api_management[0].location == "westus3"
    )
    error_message = "Enabling API Management with default regions must deploy APIM and the management VNet in westus3."
  }
}

run "explicit_northcentralus_lrs_override" {
  command = plan

  variables {
    location             = "northcentralus"
    enable_agent_service = true
  }

  assert {
    condition = (
      local.default_location == "westus3" &&
      local.deployment_location == "northcentralus" &&
      local.region_preference.storage_replication_type == "LRS" &&
      azurerm_resource_group.this.location == "northcentralus" &&
      azapi_resource.agent_storage.location == "northcentralus" &&
      azapi_resource.agent_storage.body.sku.name == "Standard_LRS"
    )
    error_message = "Explicit location = northcentralus must remain supported as Priority 2 with Standard_LRS agent storage."
  }
}

run "telemetry_disabled_with_agent_service_and_apim" {
  command = plan

  variables {
    enable_agent_service           = true
    enable_api_management          = true
    approve_public_api_management  = true
    api_management_publisher_email = "owner@example.com"
    enable_telemetry               = false
  }

  assert {
    condition = (
      var.enable_telemetry == false &&
      length(keys(module.ai_foundry.cosmos_db_id)) == 1 &&
      length(keys(module.ai_foundry.storage_account_id)) == 1
    )
    error_message = "Disabling AVM telemetry must plan cleanly with both Agent Service and API Management enabled."
  }
}

run "hardening_options_default_to_no_change" {
  command = plan

  variables {
    enable_agent_service = true
  }

  assert {
    condition = (
      azapi_resource.platform_logs.body.properties.workspaceCapping.dailyQuotaGb == -1 &&
      azurerm_subnet.private_endpoints.private_endpoint_network_policies == "Disabled"
    )
    error_message = "Without the hardening options, the Log Analytics cap and the private endpoint subnet policy must stay as deployed today."
  }

  assert {
    condition = (
      module.subnet_nsgs.nsg_count == 0 &&
      module.subnet_nsgs.association_count == 0 &&
      module.platform_alerts.alert_count == 0 &&
      module.platform_alerts.budget_count == 0
    )
    error_message = "Without the hardening options, no network security group, alert, or budget may be planned."
  }
}

run "hardening_options_opt_in" {
  command = plan

  variables {
    enable_agent_service                = true
    log_analytics_daily_quota_gb        = 1
    enable_jumpbox_subnet_nsg           = true
    enable_private_endpoints_subnet_nsg = true
    enable_agent_services_subnet_nsg    = true
    enable_platform_alerts              = true
    alert_email_address                 = "owner@example.com"
    platform_monthly_budget = {
      amount     = 200
      start_date = "2026-06-01T00:00:00Z"
    }
  }

  assert {
    condition = (
      azapi_resource.platform_logs.body.properties.workspaceCapping.dailyQuotaGb == 1 &&
      azurerm_subnet.private_endpoints.private_endpoint_network_policies == "NetworkSecurityGroupEnabled"
    )
    error_message = "The opt-in options must set the Log Analytics cap and let the private endpoint subnet use its network security group."
  }

  assert {
    condition = (
      module.subnet_nsgs.nsg_count == 3 &&
      module.subnet_nsgs.association_count == 3 &&
      module.platform_alerts.alert_count == 2 &&
      module.platform_alerts.budget_count == 1
    )
    error_message = "The opt-in options must plan three network security groups, two alerts, and one budget."
  }
}

run "hardening_alerts_need_an_email" {
  command = plan

  variables {
    enable_agent_service   = true
    enable_platform_alerts = true
  }

  expect_failures = [var.enable_platform_alerts]
}
"""

EXPECTED_RUNS = (
    "fresh_empty_state_plan_agent_service_enabled",
    "fresh_empty_state_plan_agent_service_disabled",
    "evaluation_caller_access_defaults_to_no_grant",
    "evaluation_caller_access_is_account_scoped",
    "evaluation_caller_access_requires_object_guids",
    "fresh_install_naming_and_arm_ids_default",
    "fresh_install_naming_hyphenated_base_name_and_stage",
    "fresh_install_naming_max_length_base_name_and_stage",
    "explicit_overrides_have_zero_drift",
    "single_region_westus3_defaults",
    "single_region_westus3_defaults_with_apim",
    "explicit_northcentralus_lrs_override",
    "telemetry_disabled_with_agent_service_and_apim",
    "hardening_options_default_to_no_change",
    "hardening_options_opt_in",
    "hardening_alerts_need_an_email",
)


def _terraform_bin() -> str:
    return os.environ.get("TERRAFORM_BIN", "terraform")


def _isolated_env() -> dict[str, str]:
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
    if caller_plugin_cache:
        env["TF_PLUGIN_CACHE_DIR"] = caller_plugin_cache
    return env


def _run_terraform(
    args: list[str],
    *,
    cwd: Path,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [_terraform_bin(), *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _remove_balanced_block(hcl_text: str, header_pattern: str) -> str:
    match = re.search(header_pattern, hcl_text, flags=re.MULTILINE)
    if match is None:
        return hcl_text
    brace_start = hcl_text.find("{", match.start())
    if brace_start == -1:
        raise AssertionError(f"Missing opening brace for {header_pattern!r}")
    depth = 0
    for idx in range(brace_start, len(hcl_text)):
        ch = hcl_text[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return hcl_text[: match.start()] + hcl_text[idx + 1 :]
    raise AssertionError(f"Unbalanced braces while removing {header_pattern!r}")


def _strip_mock_unsupported_ephemerals(work_dir: Path) -> None:
    """Remove only the two `ephemeral` blocks unsupported by Terraform 1.16.4 mock_provider."""
    jumpbox_creds = work_dir / "jumpbox-credentials.tf"
    if jumpbox_creds.is_file():
        text = jumpbox_creds.read_text(encoding="utf-8")
        text = _remove_balanced_block(
            text,
            r'^ephemeral\s+"azurerm_key_vault_secret"\s+"jumpbox_admin"\s*\{',
        )
        text = text.replace(
            "ephemeral.azurerm_key_vault_secret.jumpbox_admin[0].value",
            "null",
        )
        jumpbox_creds.write_text(text, encoding="utf-8")

    storage_mod = work_dir / ".terraform" / "modules" / "ai_foundry.storage_account"
    storage_main = storage_mod / "main.tf"
    if storage_main.is_file():
        text = storage_main.read_text(encoding="utf-8")
        text = _remove_balanced_block(
            text,
            r'^ephemeral\s+"azapi_resource_action"\s+"storage_account_keys"\s*\{',
        )
        storage_main.write_text(text, encoding="utf-8")

    storage_outputs = storage_mod / "outputs.tf"
    if storage_outputs.is_file():
        text = storage_outputs.read_text(encoding="utf-8")
        text = re.sub(
            r"ephemeral\.azapi_resource_action\.storage_account_keys(?:\[0\])?\.output\.keys\[[0-9]+\]\.value",
            "null",
            text,
        )
        storage_outputs.write_text(text, encoding="utf-8")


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


class FreshInstallInputTests(unittest.TestCase):
    def test_location_also_places_the_management_network_and_api_management(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            for name in ("scripts", "terraform/bootstrap", "terraform/runner", "terraform/identity", "workbench/infra"):
                (root / name).mkdir(parents=True)
            shutil.copy2(REPO_ROOT / "deploy.ps1", root)
            script = shutil.copy2(REPO_ROOT / "scripts" / "prepare-fresh-install.ps1", root / "scripts")
            subscription = "11111111-2222-3333-4444-555555555555"
            result = subprocess.run(
                [
                    "pwsh", "-NoProfile", "-NonInteractive", "-File", str(script),
                    "-Subscription", subscription,
                    "-StateAccount", "exampletfstate", "-StateContainer", "tfstate",
                    "-StateResourceGroup", "rg-state",
                    "-BlobPrivateDnsZoneId",
                    f"/subscriptions/{subscription}/resourceGroups/rg-state/providers/Microsoft.Network"
                    "/privateDnsZones/privatelink.blob.core.windows.net",
                    "-MonthlyBudget", "50", "-BudgetRecipient", "owner@example.com",
                    "-BudgetStartDate", "2026-06-01T00:00:00Z",
                    "-DeploymentPrincipalId", "22222222-3333-4444-5555-666666666666",
                    "-Location", "northcentralus", "-NoSignIn", "-ConfirmNewInstallation",
                ],
                env=_isolated_env(), capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            inputs = json.loads((root / "terraform" / "terraform.tfvars.json").read_text(encoding="utf-8"))
            for name in ("location", "jumpbox_location", "api_management_location"):
                self.assertEqual(inputs[name], "northcentralus", name)


class FreshInstallTerraformTests(unittest.TestCase):
    def test_fresh_empty_state_root_plan_and_naming_via_terraform_test(self) -> None:
        env = _isolated_env()

        with tempfile.TemporaryDirectory(
            prefix="tf-fresh-install-",
            ignore_cleanup_errors=True,
        ) as temp_dir:
            work_dir = Path(temp_dir) / "terraform"
            work_dir.mkdir()

            for tf_file in TERRAFORM_DIR.glob("*.tf"):
                shutil.copy2(tf_file, work_dir / tf_file.name)

            for subdir in ("modules", "policies"):
                if (TERRAFORM_DIR / subdir).is_dir():
                    shutil.copytree(
                        TERRAFORM_DIR / subdir,
                        work_dir / subdir,
                        ignore=shutil.ignore_patterns(".terraform", ".terraform.lock.hcl"),
                    )

            lock_file = TERRAFORM_DIR / ".terraform.lock.hcl"
            if lock_file.is_file():
                shutil.copy2(lock_file, work_dir / ".terraform.lock.hcl")

            cached_dot_tf = TERRAFORM_DIR / ".terraform"
            if (cached_dot_tf / "modules").is_dir() and (cached_dot_tf / "providers").is_dir():
                shutil.copytree(
                    cached_dot_tf,
                    work_dir / ".terraform",
                    ignore=shutil.ignore_patterns("terraform.tfstate", "terraform.tfstate.*"),
                )
            else:
                init_result = _run_terraform(
                    ["init", "-backend=false", "-input=false", "-no-color"],
                    cwd=work_dir,
                    env=env,
                )
                self.assertEqual(
                    init_result.returncode,
                    0,
                    f"terraform init failed:\nSTDOUT:\n{init_result.stdout}\nSTDERR:\n{init_result.stderr}",
                )

            _strip_mock_unsupported_ephemerals(work_dir)

            tests_dir = work_dir / "tests"
            tests_dir.mkdir()
            (tests_dir / "fresh_install_plan.tftest.hcl").write_text(
                FRESH_INSTALL_TFTEST_HCL,
                encoding="utf-8",
            )

            test_result = _run_terraform(["test", "-no-color"], cwd=work_dir, env=env)
            self.assertEqual(
                test_result.returncode,
                0,
                f"Fresh-install root plan test failed:\nSTDOUT:\n{test_result.stdout}\nSTDERR:\n{test_result.stderr}",
            )

            for run_name in EXPECTED_RUNS:
                self.assertIn(
                    f'run "{run_name}"... pass',
                    test_result.stdout,
                    f"Expected Terraform test run {run_name!r} to pass.",
                )

    def test_root_dependency_graph_orders_byor_accounts_before_ai_foundry(self) -> None:
        graph_result = _run_terraform(
            ["graph", "-type=plan"],
            cwd=TERRAFORM_DIR,
            env=_isolated_env(),
        )
        self.assertEqual(
            graph_result.returncode,
            0,
            f"terraform graph -type=plan failed:\nSTDOUT:\n{graph_result.stdout}\nSTDERR:\n{graph_result.stderr}",
        )

        edges = _parse_graph_edges(graph_result.stdout)
        agent_storage = "[root] azapi_resource.agent_storage (expand)"
        cosmos = "[root] azapi_resource.cosmos (expand)"
        ai_foundry_account = "[root] module.ai_foundry.azapi_resource.ai_foundry (expand)"
        ai_foundry_project = (
            "[root] module.ai_foundry.module.ai_foundry_project.azapi_resource.ai_foundry_project (expand)"
        )

        self.assertIn(agent_storage, edges, "azapi_resource.agent_storage missing from plan graph.")
        self.assertIn(cosmos, edges, "azapi_resource.cosmos missing from plan graph.")
        self.assertTrue(
            _depends_on(edges, ai_foundry_account, agent_storage),
            "module.ai_foundry must depend on azapi_resource.agent_storage.",
        )
        self.assertTrue(
            _depends_on(edges, ai_foundry_account, cosmos),
            "module.ai_foundry must depend on azapi_resource.cosmos.",
        )
        self.assertTrue(
            _depends_on(edges, ai_foundry_project, agent_storage),
            "module.ai_foundry project must wait for azapi_resource.agent_storage.",
        )
        self.assertTrue(
            _depends_on(edges, ai_foundry_project, cosmos),
            "module.ai_foundry project must wait for azapi_resource.cosmos.",
        )
        self.assertFalse(
            _depends_on(edges, agent_storage, ai_foundry_account),
            "azapi_resource.agent_storage must not depend on module.ai_foundry (cycle risk).",
        )
        self.assertFalse(
            _depends_on(edges, cosmos, ai_foundry_account),
            "azapi_resource.cosmos must not depend on module.ai_foundry (cycle risk).",
        )


if __name__ == "__main__":
    unittest.main()
