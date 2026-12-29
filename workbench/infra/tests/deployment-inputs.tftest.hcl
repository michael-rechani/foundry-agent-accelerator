mock_provider "azapi" {
  override_during = plan

  mock_resource "azapi_resource" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.OperationalInsights/workspaces/log-test"
    }
  }
}

mock_provider "azurerm" {
  override_during = plan

  mock_data "azurerm_virtual_network" {
    defaults = {
      id       = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Network/virtualNetworks/vnet-test"
      location = "eastus"
    }
  }

  mock_data "azurerm_subnet" {
    defaults = {
      id               = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Network/virtualNetworks/vnet-test/subnets/subnet-test"
      address_prefixes = ["10.42.0.0/24"]
    }
  }

  mock_resource "azurerm_container_app_environment" {
    defaults = {
      id                = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.App/managedEnvironments/environment-test"
      default_domain    = "test.internal"
      static_ip_address = "10.42.0.4"
      location          = "eastus"
    }
  }

  mock_resource "azurerm_container_app" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.App/containerApps/foundry-workbench"
    }
  }

  mock_resource "azurerm_container_registry" {
    defaults = {
      id           = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.ContainerRegistry/registries/mockregistry123"
      login_server = "mockregistry123.azurecr.io"
    }
  }

  mock_resource "azurerm_user_assigned_identity" {
    defaults = {
      id           = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.ManagedIdentity/userAssignedIdentities/identity-test"
      client_id    = "00000000-0000-0000-0000-000000000001"
      principal_id = "00000000-0000-0000-0000-000000000002"
    }
  }

  mock_resource "azurerm_subnet" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Network/virtualNetworks/vnet-test/subnets/app-test"
    }
  }

  mock_resource "azurerm_private_dns_zone" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Network/privateDnsZones/test.internal"
    }
  }
}

variables {
  entra_auth_enabled              = false
  subscription_id                 = "00000000-0000-0000-0000-000000000000"
  resource_group_name             = "rg-test"
  workload_vnet_name              = "workload-test"
  management_vnet_name            = "management-test"
  foundry_account_name            = "foundry-test"
  foundry_project_name            = "project-test"
  cosmos_account_name             = "cosmos-test"
  registry_name                   = "mockregistry123"
  monitor_private_link_scope_name = "ampls-test"
}

run "missing_deployment_image_rejected" {
  command = plan

  expect_failures = [var.image_digest]
}

run "explicit_bootstrap_allowed" {
  command = plan

  variables {
    bootstrap_only = true
  }

  assert {
    condition     = length(azurerm_container_app.this) == 0 && output.private_url == null
    error_message = "Explicit bootstrap_only must skip the Container App without requiring image_digest."
  }
}

run "mutable_tag_rejected" {
  command = plan

  variables {
    image_digest = "latest"
  }

  expect_failures = [var.image_digest]
}

run "immutable_image_accepted" {
  command = plan

  variables {
    image_digest = "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
  }

  assert {
    condition = (
      length(azurerm_container_app.this) == 1 &&
      azurerm_container_app.this[0].template[0].container[0].image == "mockregistry123.azurecr.io/workbench@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    )
    error_message = "An immutable SHA-256 image digest must be accepted and wired into the Container App."
  }
}

run "default_links_only_workload_and_management" {
  command = plan

  variables {
    bootstrap_only = true
  }

  assert {
    condition = (
      keys(azurerm_private_dns_zone_virtual_network_link.registry) == ["management", "workload"] &&
      keys(azurerm_private_dns_zone_virtual_network_link.this) == ["management", "workload"]
    )
    error_message = "Without private host VNets, the registry and Container Apps zones must keep only their existing workload and management links."
  }
}

run "private_host_vnets_get_registry_and_lab_zone_links" {
  command = plan

  variables {
    bootstrap_only = true
    private_host_virtual_network_ids = {
      host = "/subscriptions/11111111-1111-1111-1111-111111111111/resourceGroups/rg-host/providers/Microsoft.Network/virtualNetworks/vnet-host"
    }
  }

  assert {
    condition = (
      azurerm_private_dns_zone_virtual_network_link.registry["host-host"].name == "registry-host-host" &&
      azurerm_private_dns_zone_virtual_network_link.registry["host-host"].virtual_network_id == var.private_host_virtual_network_ids.host &&
      azurerm_private_dns_zone_virtual_network_link.this["host-host"].virtual_network_id == var.private_host_virtual_network_ids.host &&
      length(azurerm_private_dns_zone_virtual_network_link.this) == 3
    )
    error_message = "A private host VNet must be linked to both the registry and the Container Apps private DNS zones."
  }
}

run "private_host_vnet_ids_must_be_vnets" {
  command = plan

  variables {
    bootstrap_only = true
    private_host_virtual_network_ids = {
      host = "/subscriptions/11111111-1111-1111-1111-111111111111/resourceGroups/rg-host"
    }
  }

  expect_failures = [var.private_host_virtual_network_ids]
}
