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
  image_digest                    = "sha256:0000000000000000000000000000000000000000000000000000000000000000"
}

run "defaults_leave_ai_gateway_unset" {
  command = plan

  assert {
    condition = length([for env in azurerm_container_app.this[0].template[0].container[0].env :
      env if contains(["AI_GATEWAY_OPENAI_BASE_URL", "AI_GATEWAY_TOKEN_SCOPE"], env.name)
    ]) == 0
    error_message = "AI Gateway env vars must remain omitted by default for zero drift."
  }
}

run "injects_ai_gateway_base_url_and_trims_trailing_slash" {
  command = plan

  variables {
    ai_gateway_openai_base_url = "https://apim-demo.azure-api.net/ai-gateway/openai/v1/"
  }

  assert {
    condition = (
      one([for env in azurerm_container_app.this[0].template[0].container[0].env :
        env.value if env.name == "AI_GATEWAY_OPENAI_BASE_URL"
      ]) == "https://apim-demo.azure-api.net/ai-gateway/openai/v1" &&
      length([for env in azurerm_container_app.this[0].template[0].container[0].env :
        env if env.name == "AI_GATEWAY_TOKEN_SCOPE"
      ]) == 0
    )
    error_message = "AI_GATEWAY_OPENAI_BASE_URL must be injected normalized without AI_GATEWAY_TOKEN_SCOPE when scope is null."
  }
}

run "injects_ai_gateway_base_url_and_custom_scope" {
  command = plan

  variables {
    ai_gateway_openai_base_url = "https://apim-demo.azure-api.net/ai-gateway/openai/v1"
    ai_gateway_token_scope     = "api://00000000-0000-0000-0000-000000000001/.default"
  }

  assert {
    condition = (
      one([for env in azurerm_container_app.this[0].template[0].container[0].env :
        env.value if env.name == "AI_GATEWAY_OPENAI_BASE_URL"
      ]) == "https://apim-demo.azure-api.net/ai-gateway/openai/v1" &&
      one([for env in azurerm_container_app.this[0].template[0].container[0].env :
        env.value if env.name == "AI_GATEWAY_TOKEN_SCOPE"
      ]) == "api://00000000-0000-0000-0000-000000000001/.default"
    )
    error_message = "Both AI_GATEWAY_OPENAI_BASE_URL and AI_GATEWAY_TOKEN_SCOPE must be injected when configured."
  }
}

run "reject_http_ai_gateway_url" {
  command = plan

  variables {
    ai_gateway_openai_base_url = "http://apim-demo.azure-api.net/ai-gateway/openai/v1"
  }

  expect_failures = [var.ai_gateway_openai_base_url]
}

run "reject_responses_suffix" {
  command = plan

  variables {
    ai_gateway_openai_base_url = "https://apim-demo.azure-api.net/ai-gateway/openai/v1/responses"
  }

  expect_failures = [var.ai_gateway_openai_base_url]
}

run "reject_empty_path_url" {
  command = plan

  variables {
    ai_gateway_openai_base_url = "https://apim-demo.azure-api.net/"
  }

  expect_failures = [var.ai_gateway_openai_base_url]
}

run "reject_dot_segment_url" {
  command = plan

  variables {
    ai_gateway_openai_base_url = "https://apim-demo.azure-api.net/ai-gateway/../openai/v1"
  }

  expect_failures = [var.ai_gateway_openai_base_url]
}

run "reject_scope_without_url" {
  command = plan

  variables {
    ai_gateway_token_scope = "api://00000000-0000-0000-0000-000000000001/.default"
  }

  expect_failures = [var.ai_gateway_token_scope]
}

run "reject_scope_missing_default_suffix" {
  command = plan

  variables {
    ai_gateway_openai_base_url = "https://apim-demo.azure-api.net/ai-gateway/openai/v1"
    ai_gateway_token_scope     = "https://cognitiveservices.azure.com"
  }

  expect_failures = [var.ai_gateway_token_scope]
}
