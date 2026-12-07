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

mock_provider "modtm" {
  override_during = plan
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

run "voice_live_disabled_by_default" {
  command = plan

  assert {
    condition     = length(azurerm_role_assignment.foundry_voice_live) == 0
    error_message = "Voice Live must not grant Cognitive Services User when voice_live_enabled is false."
  }

  assert {
    condition = length([for env in azurerm_container_app.this[0].template[0].container[0].env :
      env if env.name == "WORKBENCH_VOICE_LIVE_ENABLED" || env.name == "WORKBENCH_VOICE_LIVE_MODEL"
    ]) == 0
    error_message = "Voice Live environment variables must be omitted when voice_live_enabled is false."
  }
}

run "voice_live_enabled_grants_role_and_env" {
  command = plan

  variables {
    voice_live_enabled = true
  }

  assert {
    condition = (
      length(azurerm_role_assignment.foundry_voice_live) == 1 &&
      azurerm_role_assignment.foundry_voice_live[0].scope == "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.CognitiveServices/accounts/foundry-test" &&
      azurerm_role_assignment.foundry_voice_live[0].role_definition_id == "/subscriptions/00000000-0000-0000-0000-000000000000/providers/Microsoft.Authorization/roleDefinitions/a97b65f3-24c7-4388-baec-2e87135dc908" &&
      azurerm_role_assignment.foundry_voice_live[0].principal_id == "00000000-0000-0000-0000-000000000002"
    )
    error_message = "Enabling Voice Live must grant Cognitive Services User on the Foundry account to the Lab managed identity."
  }

  assert {
    condition = one([for env in azurerm_container_app.this[0].template[0].container[0].env :
      env.value if env.name == "WORKBENCH_VOICE_LIVE_ENABLED"
    ]) == "true"
    error_message = "Enabling Voice Live must set WORKBENCH_VOICE_LIVE_ENABLED=true on the Container App."
  }

  assert {
    condition = length([for env in azurerm_container_app.this[0].template[0].container[0].env :
      env if env.name == "WORKBENCH_VOICE_LIVE_MODEL"
    ]) == 0
    error_message = "WORKBENCH_VOICE_LIVE_MODEL must be omitted when voice_live_model is null."
  }
}

run "voice_live_enabled_with_explicit_model" {
  command = plan

  variables {
    voice_live_enabled = true
    voice_live_model   = "gpt-realtime"
  }

  assert {
    condition = (
      one([for env in azurerm_container_app.this[0].template[0].container[0].env :
        env.value if env.name == "WORKBENCH_VOICE_LIVE_ENABLED"
      ]) == "true" &&
      one([for env in azurerm_container_app.this[0].template[0].container[0].env :
        env.value if env.name == "WORKBENCH_VOICE_LIVE_MODEL"
      ]) == "gpt-realtime"
    )
    error_message = "Setting voice_live_model with voice_live_enabled=true must set WORKBENCH_VOICE_LIVE_MODEL."
  }
}

run "reject_invalid_voice_live_model" {
  command = plan

  variables {
    voice_live_enabled = true
    voice_live_model   = "invalid model/name"
  }

  expect_failures = [var.voice_live_model]
}

run "reject_empty_voice_live_model" {
  command = plan

  variables {
    voice_live_enabled = true
    voice_live_model   = ""
  }

  expect_failures = [var.voice_live_model]
}
