"""Offline Terraform contract tests for shared blob private DNS and backend endpoint adoption.

Combines:
1. Source-level assertions verifying opt-in import syntax, subnet placement, and
   `prevent_destroy` guards across the platform and bootstrap roots.
2. Native `terraform test` (with `mock_provider "azurerm"` and `mock_provider "azapi"`)
   over the real DNS locals, zones, links, private endpoints, and state-endpoint adoption
   blocks extracted from `terraform/` in an isolated fixture.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
TERRAFORM_DIR = REPO_ROOT / "terraform"

SCRUBBED_PREFIXES = ("TF_VAR_", "TF_CLI_ARGS", "ARM_", "AZURE_")
SCRUBBED_EXACT = {"TF_DATA_DIR", "TF_INPUT", "TF_PLUGIN_CACHE_DIR"}

FIXTURE_MAIN_TF = """\
terraform {
  required_providers {
    azapi = {
      source  = "Azure/azapi"
      version = "~> 2.12.0"
    }
    azurerm = {
      source  = "hashicorp/azurerm"
      version = ">= 4.81.0, < 5.0.0"
    }
  }
}

provider "azurerm" {
  features {}
}

provider "azapi" {
  subscription_id = var.subscription_id
}

locals {
  tags                       = {}
  management_network_enabled = var.enable_management_network
  deployment_location        = "northcentralus"
  name_suffix                = "unit-test"
  agent_storage_account_name = "stfixture"
}

variable "enable_management_network" {
  default = true
}

variable "subscription_id" {
  default = "11111111-2222-3333-4444-555555555555"
}

resource "azurerm_resource_group" "this" {
  name     = "rg-platform"
  location = "northcentralus"
}

resource "azurerm_virtual_network" "this" {
  name                = "vnet-workload"
  resource_group_name = azurerm_resource_group.this.name
  location            = azurerm_resource_group.this.location
  address_space       = ["10.42.0.0/16"]
}

resource "azurerm_virtual_network" "jumpbox" {
  count               = local.management_network_enabled ? 1 : 0
  name                = "vnet-management"
  resource_group_name = azurerm_resource_group.this.name
  location            = azurerm_resource_group.this.location
  address_space       = ["10.43.0.0/16"]
}

resource "azurerm_subnet" "private_endpoints" {
  name                 = "snet-private-endpoints"
  resource_group_name  = azurerm_resource_group.this.name
  virtual_network_name = azurerm_virtual_network.this.name
  address_prefixes     = ["10.42.0.0/24"]
}

resource "azapi_resource" "agent_storage" {
  type      = "Microsoft.Storage/storageAccounts@2025-01-01"
  name      = local.agent_storage_account_name
  parent_id = "/subscriptions/${var.subscription_id}/resourceGroups/rg-platform"
  location  = local.deployment_location
  body = {
    kind = "StorageV2"
    sku  = { name = "Standard_LRS" }
    properties = {
      publicNetworkAccess   = "Disabled"
      allowSharedKeyAccess  = false
      allowBlobPublicAccess = false
    }
  }
}
"""

DNS_TFTEST_HCL = """\
mock_provider "azurerm" {}
mock_provider "azapi" {}

run "legacy_ownership_unchanged" {
  command = plan

  assert {
    condition = (
      contains(keys(azurerm_private_dns_zone.this), "storage_blob") &&
      azurerm_private_dns_zone_virtual_network_link.this["storage_blob"].resource_group_name == "rg-platform" &&
      contains(keys(azurerm_private_dns_zone_virtual_network_link.jumpbox), "storage_blob") &&
      length(azurerm_private_endpoint.terraform_state) == 0
    )
    error_message = "Null must preserve the existing platform zone and both links."
  }
}

run "bootstrap_owns_shared_zone_and_management_link" {
  command = plan

  variables {
    blob_private_dns_zone_id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-state/providers/Microsoft.Network/privateDnsZones/privatelink.blob.core.windows.net"
  }

  assert {
    condition = (
      !contains(keys(azurerm_private_dns_zone.this), "storage_blob") &&
      !contains(keys(azurerm_private_dns_zone_virtual_network_link.jumpbox), "storage_blob") &&
      azurerm_private_dns_zone_virtual_network_link.this["storage_blob"].resource_group_name == "rg-state" &&
      azurerm_private_dns_zone_virtual_network_link.this["storage_blob"].private_dns_zone_name == "privatelink.blob.core.windows.net" &&
      local.blob_private_dns_zone_id == var.blob_private_dns_zone_id &&
      contains(azurerm_private_endpoint.agent_storage.private_dns_zone_group[0].private_dns_zone_ids, var.blob_private_dns_zone_id) &&
      contains(azurerm_private_endpoint.azure_monitor.private_dns_zone_group[0].private_dns_zone_ids, var.blob_private_dns_zone_id) &&
      length(azurerm_private_dns_zone.this) == length(local.private_dns_zone_names) - 1 &&
      length(azurerm_private_dns_zone_virtual_network_link.jumpbox) == length(azurerm_private_dns_zone.this) &&
      length(azurerm_private_dns_zone_virtual_network_link.this) == length(local.private_dns_zone_names)
    )
    error_message = "Shared mode must not create another blob namespace or management link; workload still links to the shared zone."
  }
}

run "shared_zone_without_management" {
  command = plan

  variables {
    enable_management_network = false
    blob_private_dns_zone_id  = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-state/providers/Microsoft.Network/privateDnsZones/privatelink.blob.core.windows.net"
  }

  assert {
    condition     = length(azurerm_private_dns_zone_virtual_network_link.jumpbox) == 0 && contains(keys(azurerm_private_dns_zone_virtual_network_link.this), "storage_blob")
    error_message = "A workload without management still needs its shared-zone link."
  }
}

run "reject_wrong_namespace" {
  command = plan

  variables {
    blob_private_dns_zone_id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-state/providers/Microsoft.Network/privateDnsZones/privatelink.file.core.windows.net"
  }

  expect_failures = [var.blob_private_dns_zone_id]
}

run "reject_incomplete_id" {
  command = plan

  variables {
    blob_private_dns_zone_id = "privatelink.blob.core.windows.net"
  }

  expect_failures = [var.blob_private_dns_zone_id]
}

run "reject_cross_subscription_zone" {
  command = plan

  variables {
    blob_private_dns_zone_id = "/subscriptions/99999999-2222-3333-4444-555555555555/resourceGroups/rg-state/providers/Microsoft.Network/privateDnsZones/privatelink.blob.core.windows.net"
  }

  expect_failures = [var.blob_private_dns_zone_id]
}

run "adopt_backend_endpoint_without_taking_storage_ownership" {
  command = plan

  variables {
    blob_private_dns_zone_id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-state/providers/Microsoft.Network/privateDnsZones/privatelink.blob.core.windows.net"
    terraform_state_private_endpoint = {
      id                 = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-platform/providers/Microsoft.Network/privateEndpoints/pe-existing-state"
      storage_account_id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-external/providers/Microsoft.Storage/storageAccounts/stsharedstate"
    }
  }

  assert {
    condition = (
      length(azurerm_private_endpoint.terraform_state) == 1 &&
      azurerm_private_endpoint.terraform_state[0].name == "pe-existing-state" &&
      length(azurerm_private_endpoint.terraform_state[0].tags) == 0 &&
      azurerm_private_endpoint.terraform_state[0].private_service_connection[0].name == "tfstate-blob" &&
      !azurerm_private_endpoint.terraform_state[0].private_service_connection[0].is_manual_connection
    )
    error_message = "The adopted endpoint must retain its existing name, automatic connection and empty tags."
  }

  assert {
    condition = (
      azurerm_private_endpoint.terraform_state[0].private_service_connection[0].private_connection_resource_id == var.terraform_state_private_endpoint.storage_account_id &&
      toset(azurerm_private_endpoint.terraform_state[0].private_service_connection[0].subresource_names) == toset(["blob"]) &&
      azurerm_private_endpoint.terraform_state[0].private_dns_zone_group[0].name == "blob" &&
      contains(azurerm_private_endpoint.terraform_state[0].private_dns_zone_group[0].private_dns_zone_ids, var.blob_private_dns_zone_id)
    )
    error_message = "The backend endpoint must reference the external storage account and effective blob zone without creating either."
  }
}

run "reject_backend_endpoint_in_another_platform" {
  command = plan

  variables {
    terraform_state_private_endpoint = {
      id                 = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-other/providers/Microsoft.Network/privateEndpoints/pe-existing-state"
      storage_account_id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-external/providers/Microsoft.Storage/storageAccounts/stsharedstate"
    }
  }

  expect_failures = [azurerm_private_endpoint.terraform_state[0]]
}

run "adopt_backend_endpoint_with_platform_owned_zone" {
  command = plan

  variables {
    terraform_state_private_endpoint = {
      id                 = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-platform/providers/Microsoft.Network/privateEndpoints/pe-existing-state"
      storage_account_id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-external/providers/Microsoft.Storage/storageAccounts/stsharedstate"
      tags               = { existing = "preserved" }
    }
  }

  assert {
    condition = (
      contains(keys(azurerm_private_dns_zone.this), "storage_blob") &&
      azurerm_private_endpoint.terraform_state[0].tags["existing"] == "preserved" &&
      azurerm_private_endpoint.terraform_state[0].location == "northcentralus" &&
      azurerm_private_endpoint.terraform_state[0].resource_group_name == "rg-platform"
    )
    error_message = "Adoption must support existing platform-owned DNS without modifying endpoint tags or placement."
  }
}

run "reject_backend_endpoint_in_another_subscription" {
  command = plan

  variables {
    terraform_state_private_endpoint = {
      id                 = "/subscriptions/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee/resourceGroups/rg-platform/providers/Microsoft.Network/privateEndpoints/pe-existing-state"
      storage_account_id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-external/providers/Microsoft.Storage/storageAccounts/stsharedstate"
    }
  }

  expect_failures = [azurerm_private_endpoint.terraform_state[0]]
}

run "reject_invalid_backend_endpoint_id" {
  command = plan

  variables {
    terraform_state_private_endpoint = {
      id                 = "pe-existing-state"
      storage_account_id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-external/providers/Microsoft.Storage/storageAccounts/stsharedstate"
    }
  }

  expect_failures = [var.terraform_state_private_endpoint]
}

run "reject_invalid_backend_storage_id" {
  command = plan

  variables {
    terraform_state_private_endpoint = {
      id                 = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-platform/providers/Microsoft.Network/privateEndpoints/pe-existing-state"
      storage_account_id = "stsharedstate"
    }
  }

  expect_failures = [var.terraform_state_private_endpoint]
}
"""

EXPECTED_RUNS = (
    "legacy_ownership_unchanged",
    "bootstrap_owns_shared_zone_and_management_link",
    "shared_zone_without_management",
    "reject_wrong_namespace",
    "reject_incomplete_id",
    "reject_cross_subscription_zone",
    "adopt_backend_endpoint_without_taking_storage_ownership",
    "reject_backend_endpoint_in_another_platform",
    "adopt_backend_endpoint_with_platform_owned_zone",
    "reject_backend_endpoint_in_another_subscription",
    "reject_invalid_backend_endpoint_id",
    "reject_invalid_backend_storage_id",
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

    cached_providers = TERRAFORM_DIR / ".terraform" / "providers"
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


class StateDnsOwnershipTests(unittest.TestCase):
    def test_backend_endpoint_import_and_prevent_destroy_contracts(self) -> None:
        network = (TERRAFORM_DIR / "network.tf").read_text(encoding="utf-8")
        bootstrap = (TERRAFORM_DIR / "bootstrap" / "main.tf").read_text(encoding="utf-8")
        backend_endpoint = (TERRAFORM_DIR / "state-backend-endpoint.tf").read_text(encoding="utf-8")

        self.assertRegex(
            backend_endpoint,
            r"to\s*=\s*azurerm_private_endpoint\.terraform_state\[0\]",
            "The backend endpoint import must target azurerm_private_endpoint.terraform_state[0].",
        )
        self.assertRegex(
            backend_endpoint,
            r"for_each\s*=\s*var\.terraform_state_private_endpoint == null \? \{\} : \{ existing = var\.terraform_state_private_endpoint \}",
            "The backend endpoint import must be explicitly opted in.",
        )
        self.assertRegex(
            backend_endpoint,
            r"(?m)^\s*id\s*=\s*each\.value\.id\s*$",
            "The backend endpoint import must use the exact supplied existing resource ID.",
        )
        self.assertRegex(
            backend_endpoint,
            r"lifecycle\s*\{\s*prevent_destroy\s*=\s*true",
            "The backend endpoint must be protected from destruction.",
        )
        self.assertRegex(
            backend_endpoint,
            r"subnet_id\s*=\s*azurerm_subnet\.private_endpoints\.id",
            "The backend endpoint must use the existing private subnet.",
        )

        platform_zone = _extract_block(network, 'resource "azurerm_private_dns_zone" "this"')
        bootstrap_zone = _extract_block(bootstrap, 'resource "azapi_resource" "dns_zone"')
        for label, block in (("platform", platform_zone), ("bootstrap", bootstrap_zone)):
            self.assertRegex(
                block,
                r"lifecycle\s*\{\s*prevent_destroy\s*=\s*true\s*\}",
                f"Both roots must protect their DNS zones from unreviewed destruction ({label}).",
            )

    def test_shared_blob_dns_and_backend_endpoint_via_terraform_test(self) -> None:
        network = (TERRAFORM_DIR / "network.tf").read_text(encoding="utf-8")
        management = (TERRAFORM_DIR / "management-network.tf").read_text(encoding="utf-8")
        storage = (TERRAFORM_DIR / "keyless-storage.tf").read_text(encoding="utf-8")
        variables = (TERRAFORM_DIR / "variables.tf").read_text(encoding="utf-8")
        backend_endpoint = (TERRAFORM_DIR / "state-backend-endpoint.tf").read_text(encoding="utf-8")

        blocks = [
            _extract_block(network, "locals"),
            _extract_block(variables, 'variable "blob_private_dns_zone_id"'),
            _extract_block(network, 'resource "azurerm_private_dns_zone" "this"'),
            _extract_block(network, 'resource "azurerm_private_dns_zone_virtual_network_link" "this"'),
            _extract_block(management, 'resource "azurerm_private_dns_zone_virtual_network_link" "jumpbox"'),
            _extract_block(network, 'resource "azurerm_monitor_private_link_scope" "this"'),
            _extract_block(network, 'resource "azurerm_private_endpoint" "azure_monitor"'),
            _extract_block(storage, 'resource "azurerm_private_endpoint" "agent_storage"'),
            _extract_block(backend_endpoint, 'variable "terraform_state_private_endpoint"'),
            _extract_block(backend_endpoint, 'resource "azurerm_private_endpoint" "terraform_state"'),
        ]

        env, plugin_dir = _isolated_env()

        with tempfile.TemporaryDirectory(
            prefix="tf-state-dns-",
            ignore_cleanup_errors=True,
        ) as temp_dir:
            work_dir = Path(temp_dir)
            (work_dir / "main.tf").write_text(
                FIXTURE_MAIN_TF + "\n" + "\n\n".join(blocks) + "\n",
                encoding="utf-8",
            )
            tests_dir = work_dir / "tests"
            tests_dir.mkdir()
            (tests_dir / "dns.tftest.hcl").write_text(DNS_TFTEST_HCL, encoding="utf-8")

            init_args = ["init", "-backend=false", "-input=false", "-no-color"]
            if plugin_dir is not None:
                init_args.append(f"-plugin-dir={plugin_dir}")

            init_result = _run_terraform(init_args, cwd=work_dir, env=env)
            self.assertEqual(
                init_result.returncode,
                0,
                f"Isolated DNS initialization failed:\nSTDOUT:\n{init_result.stdout}\nSTDERR:\n{init_result.stderr}",
            )

            test_result = _run_terraform(["test", "-no-color"], cwd=work_dir, env=env)
            self.assertEqual(
                test_result.returncode,
                0,
                f"Shared DNS ownership tests failed:\nSTDOUT:\n{test_result.stdout}\nSTDERR:\n{test_result.stderr}",
            )

            for run_name in EXPECTED_RUNS:
                self.assertIn(
                    f'run "{run_name}"... pass',
                    test_result.stdout,
                    f"Expected Terraform test run {run_name!r} to pass.",
                )


if __name__ == "__main__":
    unittest.main()
