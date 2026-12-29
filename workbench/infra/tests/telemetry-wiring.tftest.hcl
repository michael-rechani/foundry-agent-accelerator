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

override_data {
  target = data.azapi_resource.application_insights[0]
  values = {
    output = {
      properties = {
        ConnectionString                = "fixture-appinsights-connection-string"
        DisableLocalAuth                = true
        publicNetworkAccessForIngestion = "Disabled"
        publicNetworkAccessForQuery     = "Disabled"
        WorkspaceResourceId             = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.OperationalInsights/workspaces/log-test"
      }
    }
  }
}

override_data {
  target = data.azapi_resource.trends_workspace[0]
  values = {
    id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.OperationalInsights/workspaces/log-test"
    output = {
      properties = {
        customerId                  = "00000000-0000-0000-0000-000000000003"
        publicNetworkAccessForQuery = "Disabled"
      }
    }
  }
}

run "default_omits_telemetry_resources_and_env" {
  command = plan

  assert {
    condition = (
      length(data.azapi_resource.application_insights) == 0 &&
      length(azurerm_role_assignment.application_insights_publisher) == 0 &&
      output.managed_identity_principal_id == "00000000-0000-0000-0000-000000000002"
    )
    error_message = "Default configuration must omit Application Insights data/RBAC resources and expose managed_identity_principal_id."
  }

  assert {
    condition = length([for s in azurerm_container_app.this[0].secret :
      s if s.name == "appinsights-connection-string"
    ]) == 0
    error_message = "Container App must not create an appinsights-connection-string secret when application_insights_id is null."
  }

  assert {
    condition = length([for env in azurerm_container_app.this[0].template[0].container[0].env :
      env if(
        startswith(env.name, "APPLICATIONINSIGHTS_") ||
        startswith(env.name, "OTEL_") ||
        startswith(env.name, "AZURE_TRACING_GEN_AI_") ||
        env.name == "ENABLE_SENSITIVE_DATA" ||
        startswith(env.name, "WORKBENCH_TELEMETRY_") ||
        startswith(env.name, "WORKBENCH_TRENDS_")
      )
    ]) == 0
    error_message = "Default configuration must omit all Application Insights, OTel, sensitive-data, and workbench telemetry environment variables."
  }
}

run "valid_application_insights_id_wires_rbac_secret_and_privacy_env" {
  command = plan

  variables {
    application_insights_id                    = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Insights/components/appi-test"
    trends_log_analytics_workspace_resource_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/microsoft.operationalinsights/workspaces/log-test"
  }

  assert {
    condition = (
      length(data.azapi_resource.application_insights) == 1 &&
      data.azapi_resource.application_insights[0].type == "Microsoft.Insights/components@2020-02-02" &&
      data.azapi_resource.application_insights[0].resource_id == var.application_insights_id
    )
    error_message = "Setting application_insights_id must read from the target component."
  }

  assert {
    condition = alltrue([
      for name, value in {
        WORKBENCH_TRENDS_LOG_ANALYTICS_WORKSPACE_ID       = "00000000-0000-0000-0000-000000000003"
        WORKBENCH_TRENDS_APPLICATION_INSIGHTS_RESOURCE_ID = var.application_insights_id
      } : one([for env in azurerm_container_app.this[0].template[0].container[0].env : env.value if env.name == name]) == value
    ])
    error_message = "Trends must query the workspace by GUID and scope results to the selected publisher component."
  }

  assert {
    condition = (
      length(azurerm_role_assignment.application_insights_publisher) == 1 &&
      azurerm_role_assignment.application_insights_publisher[0].scope == "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Insights/components/appi-test" &&
      azurerm_role_assignment.application_insights_publisher[0].role_definition_id == "/subscriptions/00000000-0000-0000-0000-000000000000/providers/Microsoft.Authorization/roleDefinitions/3913510d-42f4-4e42-8a64-420c390055eb" &&
      azurerm_role_assignment.application_insights_publisher[0].principal_id == "00000000-0000-0000-0000-000000000002" &&
      azurerm_role_assignment.application_insights_publisher[0].description == "Foundry Lab metadata-only OpenTelemetry publisher"
    )
    error_message = "Setting application_insights_id must grant Monitoring Metrics Publisher to the Lab managed identity scoped strictly to that component."
  }

  assert {
    condition = (
      length([for s in azurerm_container_app.this[0].secret : s if s.name == "appinsights-connection-string"]) == 1 &&
      issensitive(one([for s in azurerm_container_app.this[0].secret : s.value if s.name == "appinsights-connection-string"])) &&
      nonsensitive(one([for s in azurerm_container_app.this[0].secret : s.value if s.name == "appinsights-connection-string"])) == "fixture-appinsights-connection-string" &&
      one([for env in azurerm_container_app.this[0].template[0].container[0].env :
        env.secret_name if env.name == "APPLICATIONINSIGHTS_CONNECTION_STRING"
      ]) == "appinsights-connection-string" &&
      one([for env in azurerm_container_app.this[0].template[0].container[0].env :
        env.value if env.name == "APPLICATIONINSIGHTS_CONNECTION_STRING"
      ]) == null
    )
    error_message = "APPLICATIONINSIGHTS_CONNECTION_STRING must be injected via the sensitive appinsights-connection-string Container App secret, never as a plain env value."
  }

  assert {
    condition = (
      one([for env in azurerm_container_app.this[0].template[0].container[0].env :
        env.value if env.name == "APPLICATIONINSIGHTS_AUTH_MODE"
      ]) == "entra" &&
      one([for env in azurerm_container_app.this[0].template[0].container[0].env :
        env.value if env.name == "APPLICATIONINSIGHTS_STATSBEAT_DISABLED_ALL"
      ]) == "true" &&
      one([for env in azurerm_container_app.this[0].template[0].container[0].env :
        env.value if env.name == "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT"
      ]) == "false" &&
      one([for env in azurerm_container_app.this[0].template[0].container[0].env :
        env.value if env.name == "AZURE_TRACING_GEN_AI_CONTENT_RECORDING_ENABLED"
      ]) == "false" &&
      one([for env in azurerm_container_app.this[0].template[0].container[0].env :
        env.value if env.name == "ENABLE_SENSITIVE_DATA"
      ]) == "false" &&
      length([for env in azurerm_container_app.this[0].template[0].container[0].env :
        env if env.name == "WORKBENCH_TELEMETRY_SKIP_HOSTED_AGENT_SPANS"
      ]) == 0
    )
    error_message = "Setting application_insights_id must inject all five Entra/privacy environment variables and omit WORKBENCH_TELEMETRY_SKIP_HOSTED_AGENT_SPANS by default."
  }
}

run "skip_hosted_agent_spans_sets_dedup_env" {
  command = plan

  variables {
    application_insights_id           = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Insights/components/appi-test"
    telemetry_skip_hosted_agent_spans = true
  }

  assert {
    condition = one([for env in azurerm_container_app.this[0].template[0].container[0].env :
      env.value if env.name == "WORKBENCH_TELEMETRY_SKIP_HOSTED_AGENT_SPANS"
    ]) == "true"
    error_message = "telemetry_skip_hosted_agent_spans = true with application_insights_id must set WORKBENCH_TELEMETRY_SKIP_HOSTED_AGENT_SPANS = true."
  }
}

run "reject_a_component_using_another_workspace" {
  command = plan

  variables {
    application_insights_id                    = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Insights/components/appi-test"
    trends_log_analytics_workspace_resource_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.OperationalInsights/workspaces/log-other"
  }

  expect_failures = [data.azapi_resource.application_insights]
}

run "reject_a_component_with_public_ingestion" {
  command = plan

  variables {
    application_insights_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.Insights/components/appi-test"
  }

  override_data {
    target = data.azapi_resource.application_insights[0]
    values = {
      output = {
        properties = {
          ConnectionString                = "fixture-appinsights-connection-string"
          DisableLocalAuth                = true
          publicNetworkAccessForIngestion = "Enabled"
          publicNetworkAccessForQuery     = "Disabled"
          WorkspaceResourceId             = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.OperationalInsights/workspaces/log-test"
        }
      }
    }
  }

  expect_failures = [data.azapi_resource.application_insights]
}

run "reject_skip_hosted_agent_spans_without_application_insights_id" {
  command = plan

  variables {
    telemetry_skip_hosted_agent_spans = true
  }

  expect_failures = [azurerm_container_app.this]
}

run "reject_wrong_resource_type" {
  command = plan

  variables {
    application_insights_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.OperationalInsights/workspaces/log-test"
  }

  expect_failures = [var.application_insights_id]
}

run "reject_url_instead_of_arm_id" {
  command = plan

  variables {
    application_insights_id = "https://eastus.in.applicationinsights.azure.com/"
  }

  expect_failures = [var.application_insights_id]
}

run "reject_empty_application_insights_id" {
  command = plan

  variables {
    application_insights_id = ""
  }

  expect_failures = [var.application_insights_id]
}

run "reject_malformed_subscription_id" {
  command = plan

  variables {
    application_insights_id = "/subscriptions/not-a-guid/resourceGroups/rg-test/providers/Microsoft.Insights/components/appi-test"
  }

  expect_failures = [var.application_insights_id]
}
