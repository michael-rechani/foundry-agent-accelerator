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
  subscription_id                 = "00000000-0000-0000-0000-000000000000"
  resource_group_name             = "rg-test"
  workload_vnet_name              = "workload-test"
  management_vnet_name            = "management-test"
  foundry_account_name            = "foundry-test"
  foundry_project_name            = "project-test"
  cosmos_account_name             = "cosmos-test"
  registry_name                   = "mockregistry123"
  monitor_private_link_scope_name = "ampls-test"
  image_digest                    = "sha256:0000000000000000000000000000000000000000000000000000000000000000"
}

run "defaults_set_the_safe_daily_limits_and_leave_the_lab_running" {
  command = plan

  assert {
    condition = {
      for env in azurerm_container_app.this[0].template[0].container[0].env : env.name => env.value
      if startswith(env.name, "WORKBENCH_DAILY_TURNS_") || env.name == "WORKBENCH_PAUSED"
      } == {
      WORKBENCH_DAILY_TURNS_PER_CALLER = "200"
      WORKBENCH_DAILY_TURNS_PER_LAB    = "1000"
      WORKBENCH_PAUSED                 = "false"
    }
    error_message = "By default the Lab must allow 200 turns per caller and 1000 per Lab each day, and must not be paused."
  }
}

run "explicit_values_reach_the_container_app" {
  command = plan

  variables {
    daily_turns_per_caller = 0
    daily_turns_per_lab    = 50
    lab_paused             = true
  }

  assert {
    condition = {
      for env in azurerm_container_app.this[0].template[0].container[0].env : env.name => env.value
      if startswith(env.name, "WORKBENCH_DAILY_TURNS_") || env.name == "WORKBENCH_PAUSED"
      } == {
      WORKBENCH_DAILY_TURNS_PER_CALLER = "0"
      WORKBENCH_DAILY_TURNS_PER_LAB    = "50"
      WORKBENCH_PAUSED                 = "true"
    }
    error_message = "daily_turns_per_caller, daily_turns_per_lab, and lab_paused must reach the Container App as WORKBENCH_* settings."
  }
}

run "reject_a_negative_caller_limit" {
  command = plan

  variables {
    daily_turns_per_caller = -1
  }

  expect_failures = [var.daily_turns_per_caller]
}

run "reject_a_fractional_lab_limit" {
  command = plan

  variables {
    daily_turns_per_lab = 10.5
  }

  expect_failures = [var.daily_turns_per_lab]
}

run "reject_a_limit_above_the_lab_maximum" {
  command = plan

  variables {
    daily_turns_per_lab = 1000001
  }

  expect_failures = [var.daily_turns_per_lab]
}
