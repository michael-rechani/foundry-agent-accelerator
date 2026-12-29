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

run "defaults_leave_knowledge_and_mcp_verifier_unset" {
  command = plan

  assert {
    condition = length([for env in azurerm_container_app.this[0].template[0].container[0].env :
      env if contains(["KNOWLEDGE_SEARCH_ENDPOINT", "KNOWLEDGE_SEARCH_INDEX", "KNOWLEDGE_SEARCH_RESTRICTED_INDEX", "WORKBENCH_MCP_TOKEN_SHA256"], env.name)
    ]) == 0
    error_message = "Knowledge search and MCP verifier env vars must remain unset by default."
  }

  assert {
    condition     = length(azurerm_role_assignment.knowledge_search_reader) == 0 && length(azurerm_role_assignment.knowledge_search_restricted_reader) == 0 && length(azurerm_role_assignment.mcp_token_verifier) == 0
    error_message = "Optional knowledge search and MCP Key Vault role assignments must not be created by default."
  }
}

run "inherits_platform_ai_search_when_index_set" {
  command = plan

  variables {
    platform_state         = {}
    knowledge_search_index = "contoso-policies"
  }

  override_data {
    target = data.terraform_remote_state.platform[0]
    values = {
      outputs = {
        model_router_deployment_name = "model-router"
        ai_search_endpoint           = "https://srch-platform-test.search.windows.net"
        ai_search_id                 = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Search/searchServices/srch-platform-test"
      }
    }
  }

  assert {
    condition = (
      one([for env in azurerm_container_app.this[0].template[0].container[0].env :
        env.value if env.name == "KNOWLEDGE_SEARCH_ENDPOINT"
      ]) == "https://srch-platform-test.search.windows.net" &&
      one([for env in azurerm_container_app.this[0].template[0].container[0].env :
        env.value if env.name == "KNOWLEDGE_SEARCH_INDEX"
      ]) == "contoso-policies"
    )
    error_message = "Knowledge search env vars must inherit the platform AI Search endpoint when knowledge_search_index is configured."
  }

  assert {
    condition = (
      length(azurerm_role_assignment.knowledge_search_reader) == 1 &&
      azurerm_role_assignment.knowledge_search_reader[0].scope == "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Search/searchServices/srch-platform-test/indexes/contoso-policies"
    )
    error_message = "Search Index Data Reader must be scoped strictly to the configured index."
  }
}

run "explicit_mcp_secret_and_gateway_ingress" {
  command = plan

  variables {
    mcp_token_secret_id          = "https://kv-test.vault.azure.net/secrets/mcp-verifier"
    mcp_token_secret_resource_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.KeyVault/vaults/kv-test/secrets/mcp-verifier"
    mcp_gateway_subnet_prefix    = "10.43.1.0/24"
  }

  assert {
    condition = (
      one([for env in azurerm_container_app.this[0].template[0].container[0].env :
        env.secret_name if env.name == "WORKBENCH_MCP_TOKEN_SHA256"
      ]) == "mcp-token-verifier" &&
      length(azurerm_role_assignment.mcp_token_verifier) == 1
    )
    error_message = "WORKBENCH_MCP_TOKEN_SHA256 must reference the Key Vault secret with least-privilege RBAC."
  }

  assert {
    condition = length([for rule in azurerm_container_app.this[0].ingress[0].ip_security_restriction :
      rule if rule.name == "ai-gateway-mcp" && rule.ip_address_range == "10.43.1.0/24"
    ]) == 1
    error_message = "mcp_gateway_subnet_prefix must add a private ingress allow rule for AI Gateway MCP forwarding."
  }
}

run "reject_index_without_endpoint" {
  command = plan

  variables {
    knowledge_search_index = "contoso-policies"
  }

  expect_failures = [azurerm_container_app.this]
}

run "reject_invalid_knowledge_index_name" {
  command = plan

  variables {
    knowledge_search_index = "Bad_Index_Name"
  }

  expect_failures = [var.knowledge_search_index]
}

run "reject_mismatched_mcp_secret_resource" {
  command = plan

  variables {
    mcp_token_secret_id          = "https://kv-test.vault.azure.net/secrets/mcp-verifier"
    mcp_token_secret_resource_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.KeyVault/vaults/kv-other/secrets/mcp-verifier"
  }

  expect_failures = [azurerm_role_assignment.mcp_token_verifier]
}

run "configures_two_tier_restricted_knowledge_index_with_scoped_rbac" {
  command = plan

  variables {
    platform_state                    = {}
    knowledge_search_index            = "policy-guidance"
    knowledge_search_restricted_index = "finance-restricted"
  }

  override_data {
    target = data.terraform_remote_state.platform[0]
    values = {
      outputs = {
        model_router_deployment_name = "model-router"
        ai_search_endpoint           = "https://srch-platform-test.search.windows.net"
        ai_search_id                 = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Search/searchServices/srch-platform-test"
      }
    }
  }

  assert {
    condition = (
      one([for env in azurerm_container_app.this[0].template[0].container[0].env :
        env.value if env.name == "KNOWLEDGE_SEARCH_INDEX"
      ]) == "policy-guidance" &&
      one([for env in azurerm_container_app.this[0].template[0].container[0].env :
        env.value if env.name == "KNOWLEDGE_SEARCH_RESTRICTED_INDEX"
      ]) == "finance-restricted"
    )
    error_message = "Container App must receive both general and restricted index env vars when configured."
  }

  assert {
    condition = (
      length(azurerm_role_assignment.knowledge_search_reader) == 1 &&
      length(azurerm_role_assignment.knowledge_search_restricted_reader) == 1 &&
      azurerm_role_assignment.knowledge_search_restricted_reader[0].scope == "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Search/searchServices/srch-platform-test/indexes/finance-restricted"
    )
    error_message = "Restricted index Search Index Data Reader must be scoped strictly to the restricted index."
  }
}

run "reject_restricted_index_without_general_index" {
  command = plan

  variables {
    knowledge_search_endpoint         = "https://srch-platform-test.search.windows.net"
    knowledge_search_restricted_index = "finance-restricted"
  }

  expect_failures = [azurerm_container_app.this]
}

run "reject_identical_general_and_restricted_indexes" {
  command = plan

  variables {
    knowledge_search_endpoint         = "https://srch-platform-test.search.windows.net"
    knowledge_search_index            = "policy-guidance"
    knowledge_search_restricted_index = "policy-guidance"
  }

  expect_failures = [azurerm_container_app.this]
}

run "reject_invalid_restricted_knowledge_index_name" {
  command = plan

  variables {
    knowledge_search_restricted_index = "Bad_Restricted_Index"
  }

  expect_failures = [var.knowledge_search_restricted_index]
}
