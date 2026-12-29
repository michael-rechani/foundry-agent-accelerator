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

run "default_omits_observability_url_env" {
  command = plan

  assert {
    condition = length([for env in azurerm_container_app.this[0].template[0].container[0].env :
      env if env.name == "WORKBENCH_OBSERVABILITY_URL"
    ]) == 0
    error_message = "WORKBENCH_OBSERVABILITY_URL must be omitted when observability_url is null."
  }
}

run "explicit_empty_string_omits_observability_url_env" {
  command = plan

  variables {
    observability_url = ""
  }

  assert {
    condition = length([for env in azurerm_container_app.this[0].template[0].container[0].env :
      env if env.name == "WORKBENCH_OBSERVABILITY_URL"
    ]) == 0
    error_message = "WORKBENCH_OBSERVABILITY_URL must be omitted when observability_url is an empty string."
  }
}

run "valid_https_url_sets_observability_url_env" {
  command = plan

  variables {
    observability_url = "https://grafana.example.azure.com/d/foundry-agents"
  }

  assert {
    condition = one([for env in azurerm_container_app.this[0].template[0].container[0].env :
      env.value if env.name == "WORKBENCH_OBSERVABILITY_URL"
    ]) == "https://grafana.example.azure.com/d/foundry-agents"
    error_message = "A valid https:// observability_url must set WORKBENCH_OBSERVABILITY_URL on the Container App."
  }
}

run "valid_https_url_with_port_query_and_fragment" {
  command = plan

  variables {
    observability_url = "https://grafana.example.azure.com:8443/d/foundry-agents?orgId=1&var-owner=ops@contoso.example#panel-2"
  }

  assert {
    condition = one([for env in azurerm_container_app.this[0].template[0].container[0].env :
      env.value if env.name == "WORKBENCH_OBSERVABILITY_URL"
    ]) == "https://grafana.example.azure.com:8443/d/foundry-agents?orgId=1&var-owner=ops@contoso.example#panel-2"
    error_message = "A valid https:// URL with port, query parameters (including @ outside the authority), and fragment must be accepted."
  }
}

run "reject_http_scheme" {
  command = plan

  variables {
    observability_url = "http://grafana.example.azure.com/d/foundry-agents"
  }

  expect_failures = [var.observability_url]
}

run "reject_javascript_scheme" {
  command = plan

  variables {
    observability_url = "javascript:alert(1)"
  }

  expect_failures = [var.observability_url]
}

run "reject_data_scheme" {
  command = plan

  variables {
    observability_url = "data:text/html,hi"
  }

  expect_failures = [var.observability_url]
}

run "reject_missing_host" {
  command = plan

  variables {
    observability_url = "https://"
  }

  expect_failures = [var.observability_url]
}

run "reject_userinfo_in_authority" {
  command = plan

  variables {
    observability_url = "https://user:pass@host.example/d/x"
  }

  expect_failures = [var.observability_url]
}

run "reject_username_only_in_authority" {
  command = plan

  variables {
    observability_url = "https://user@host.example/d/x"
  }

  expect_failures = [var.observability_url]
}

run "reject_spaces_in_url" {
  command = plan

  variables {
    observability_url = "https://grafana.example.azure.com/bad space"
  }

  expect_failures = [var.observability_url]
}

run "reject_whitespace_only" {
  command = plan

  variables {
    observability_url = "   "
  }

  expect_failures = [var.observability_url]
}

run "reject_control_char_in_url" {
  command = plan

  variables {
    observability_url = "https://grafana.example.azure.com/d/x\nfoo"
  }

  expect_failures = [var.observability_url]
}

run "reject_backslash_in_authority" {
  command = plan

  variables {
    observability_url = "https://grafana.example.azure.com\\evil"
  }

  expect_failures = [var.observability_url]
}

run "reject_backslash_in_path" {
  command = plan

  variables {
    observability_url = "https://grafana.example.azure.com/d/x\\y"
  }

  expect_failures = [var.observability_url]
}

run "reject_invalid_port" {
  command = plan

  variables {
    observability_url = "https://grafana.example.azure.com:65536/d/x"
  }

  expect_failures = [var.observability_url]
}

run "reject_zero_port" {
  command = plan

  variables {
    observability_url = "https://grafana.example.azure.com:0/d/x"
  }

  expect_failures = [var.observability_url]
}

run "reject_overlong_url" {
  command = plan

  variables {
    observability_url = "https://grafana.example.azure.com/${join("", [for i in range(205) : "aaaaaaaaaa"])}"
  }

  expect_failures = [var.observability_url]
}
