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

run "default_lab_opt_ins_add_no_rules_settings_or_storage" {
  command = plan

  assert {
    condition = toset([for rule in azurerm_container_app.this[0].ingress[0].ip_security_restriction : rule.name]) == toset(["jumpbox-only"]) && alltrue([
      for env in azurerm_container_app.this[0].template[0].container[0].env :
      !startswith(env.name, "WORKBENCH_LAB_EVALUATION") && !startswith(env.name, "WORKBENCH_BENCHMARK_SUITE") &&
      env.name != "WORKBENCH_TRENDS_LOG_ANALYTICS_WORKSPACE_ID"
    ])
    error_message = "Opting out must preserve the existing ingress and omit the new app settings."
  }

  assert {
    condition = (
      length(azurerm_role_assignment.trends_workspace_reader) == 0 &&
      length(azurerm_cosmosdb_sql_container.evaluation_runs) == 0 &&
      length(azurerm_cosmosdb_sql_role_assignment.evaluation_runs) == 0
    )
    error_message = "Opting out must not provision storage or grant extra roles."
  }
}

run "approved_opt_ins_stay_private_and_scope_identity_roles" {
  command = plan

  variables {
    approve_private_host_ingress = true
    private_host_ingress_cidrs   = { host = ["10.52.0.0/24", "192.168.2.10/32"] }
    private_host_virtual_network_ids = {
      host = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-host/providers/Microsoft.Network/virtualNetworks/vnet-host"
    }
    lab_evaluations_enabled                    = true
    lab_evaluation_cap_usd                     = 2.5
    lab_evaluation_durable_storage_enabled     = true
    trends_log_analytics_workspace_resource_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.OperationalInsights/workspaces/log-platform"
  }

  override_data {
    target = data.azapi_resource.private_ingress_host["host"]
    values = {
      output = { properties = { addressSpace = { addressPrefixes = ["10.52.0.0/16", "192.168.2.0/24"] } } }
    }
  }

  override_data {
    target = data.azapi_resource.trends_workspace[0]
    values = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.OperationalInsights/workspaces/log-platform"
      output = { properties = {
        customerId                  = "00000000-0000-0000-0000-000000000012"
        publicNetworkAccessForQuery = "Disabled"
      } }
    }
  }

  override_data {
    target = data.azapi_resource.evaluation_cosmos_account[0]
    values = {
      output = { properties = { publicNetworkAccess = "Disabled", disableLocalAuth = true } }
    }
  }

  assert {
    condition = (
      azurerm_container_app_environment.this.internal_load_balancer_enabled &&
      azurerm_container_app_environment.this.public_network_access == "Disabled" &&
      toset([for rule in azurerm_container_app.this[0].ingress[0].ip_security_restriction : rule.ip_address_range if rule.action == "Allow"])
      == toset(["10.42.0.0/24", "10.52.0.0/24", "192.168.2.10/32"])
    )
    error_message = "Path A must add only the approved ranges and retain the private environment."
  }

  assert {
    condition = {
      for env in azurerm_container_app.this[0].template[0].container[0].env : env.name => env.value
      if startswith(env.name, "WORKBENCH_LAB_EVALUATION") || startswith(env.name, "WORKBENCH_BENCHMARK_SUITE") ||
      env.name == "WORKBENCH_TRENDS_LOG_ANALYTICS_WORKSPACE_ID"
      } == {
      WORKBENCH_LAB_EVALUATIONS_ENABLED              = "true"
      WORKBENCH_LAB_EVALUATION_CAP_USD               = "2.5"
      WORKBENCH_LAB_EVALUATION_RUNS_COSMOS_CONTAINER = "foundry-workbench-evaluation-runs"
      WORKBENCH_TRENDS_LOG_ANALYTICS_WORKSPACE_ID    = "00000000-0000-0000-0000-000000000012"
    }
    error_message = "The opt-ins must wire the correct cap, private Cosmos container, and workspace GUID into the app."
  }

  assert {
    condition = (
      azurerm_role_assignment.trends_workspace_reader[0].scope == var.trends_log_analytics_workspace_resource_id &&
      azurerm_role_assignment.trends_workspace_reader[0].role_definition_name == "Log Analytics Reader" &&
      azurerm_role_assignment.trends_workspace_reader[0].principal_id == azurerm_user_assigned_identity.this.principal_id &&
      azurerm_cosmosdb_sql_role_assignment.evaluation_runs[0].principal_id == azurerm_user_assigned_identity.this.principal_id &&
      endswith(azurerm_cosmosdb_sql_role_assignment.evaluation_runs[0].scope, "/dbs/workbench/colls/foundry-workbench-evaluation-runs") &&
      azurerm_cosmosdb_sql_container.evaluation_runs[0].default_ttl == 2592000
    )
    error_message = "The Lab identity must receive roles only on the selected workspace and evaluation container, with storage expiry."
  }
}

run "signed_in_lab_wires_saved_suites" {
  command = plan

  variables {
    lab_evaluations_enabled                = true
    lab_evaluation_durable_storage_enabled = true
    benchmark_suites_enabled               = true
    benchmark_suite_ttl_days               = 14
    entra_auth_enabled                     = true
    entra_auth_tenant_id                   = "11111111-1111-1111-1111-111111111111"
    entra_auth_client_id                   = "22222222-2222-2222-2222-222222222222"
    entra_auth_client_secret_id            = "https://kv-lab.vault.azure.net/secrets/entra-client-secret"
    entra_auth_client_secret_resource_id   = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.KeyVault/vaults/kv-lab/secrets/entra-client-secret"
  }

  override_data {
    target = data.azapi_resource.evaluation_cosmos_account[0]
    values = {
      output = { properties = { publicNetworkAccess = "Disabled", disableLocalAuth = true } }
    }
  }

  assert {
    condition = {
      for env in azurerm_container_app.this[0].template[0].container[0].env : env.name => env.value
      if startswith(env.name, "WORKBENCH_BENCHMARK_SUITE")
      } == {
      WORKBENCH_BENCHMARK_SUITES_ENABLED = "true"
      WORKBENCH_BENCHMARK_SUITE_TTL_DAYS = "14"
    }
    error_message = "Saved suites must be wired into the app only with Entra sign-in and the private Cosmos container."
  }
}

run "signed_in_lab_wires_question_drafting" {
  command = plan

  variables {
    lab_evaluations_enabled                = true
    lab_evaluation_durable_storage_enabled = true
    benchmark_suites_enabled               = true
    benchmark_drafting_enabled             = true
    entra_auth_enabled                     = true
    entra_auth_tenant_id                   = "11111111-1111-1111-1111-111111111111"
    entra_auth_client_id                   = "22222222-2222-2222-2222-222222222222"
    entra_auth_client_secret_id            = "https://kv-lab.vault.azure.net/secrets/entra-client-secret"
    entra_auth_client_secret_resource_id   = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.KeyVault/vaults/kv-lab/secrets/entra-client-secret"
  }

  override_data {
    target = data.azapi_resource.evaluation_cosmos_account[0]
    values = {
      output = { properties = { publicNetworkAccess = "Disabled", disableLocalAuth = true } }
    }
  }

  assert {
    condition = contains([
      for env in azurerm_container_app.this[0].template[0].container[0].env : env.value
      if env.name == "WORKBENCH_BENCHMARK_DRAFTING_ENABLED"
    ], "true")
    error_message = "Question drafting must be wired into the app when it is turned on."
  }
}

run "reject_drafting_without_saved_suites" {
  command = plan

  variables {
    lab_evaluations_enabled    = true
    benchmark_drafting_enabled = true
  }

  expect_failures = [var.benchmark_drafting_enabled]
}

run "reject_suites_without_durable_storage_and_out_of_bounds_ttl" {
  command = plan

  variables {
    benchmark_suites_enabled = true
    benchmark_suite_ttl_days = 0
  }

  expect_failures = [var.benchmark_suites_enabled, var.benchmark_suite_ttl_days]
}

run "reject_suites_without_entra_sign_in" {
  command = plan

  variables {
    lab_evaluation_durable_storage_enabled = true
    benchmark_suites_enabled               = true
  }

  override_data {
    target = data.azapi_resource.evaluation_cosmos_account[0]
    values = {
      output = { properties = { publicNetworkAccess = "Disabled", disableLocalAuth = true } }
    }
  }

  expect_failures = [var.benchmark_suites_enabled]
}

run "signed_in_lab_wires_owner_only_text_retention" {
  command = plan

  variables {
    lab_evaluations_enabled               = true
    lab_evaluation_text_retention_enabled = true
    lab_evaluation_text_ttl_hours         = 6
    entra_auth_enabled                    = true
    entra_auth_tenant_id                  = "11111111-1111-1111-1111-111111111111"
    entra_auth_client_id                  = "22222222-2222-2222-2222-222222222222"
    entra_auth_client_secret_id           = "https://kv-lab.vault.azure.net/secrets/entra-client-secret"
    entra_auth_client_secret_resource_id  = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.KeyVault/vaults/kv-lab/secrets/entra-client-secret"
  }

  assert {
    condition = {
      for env in azurerm_container_app.this[0].template[0].container[0].env : env.name => env.value
      if startswith(env.name, "WORKBENCH_LAB_EVALUATION_TEXT")
      } == {
      WORKBENCH_LAB_EVALUATION_TEXT_RETENTION_ENABLED = "true"
      WORKBENCH_LAB_EVALUATION_TEXT_TTL_HOURS         = "6"
    }
    error_message = "Kept text must be wired into the app only with Entra sign-in."
  }

  assert {
    condition     = length(azurerm_cosmosdb_sql_container.evaluation_runs) == 0
    error_message = "Kept text lives in memory and must not provision storage."
  }
}

run "reject_text_retention_without_entra_sign_in_or_lab_runs" {
  command = plan

  variables {
    lab_evaluation_text_retention_enabled = true
  }

  expect_failures = [var.lab_evaluation_text_retention_enabled]
}

run "quality_scores_wire_the_toggle_and_judge_only_when_enabled" {
  command = plan

  variables {
    lab_evaluations_enabled               = true
    lab_evaluation_quality_scores_enabled = true
    lab_evaluation_judge_deployment       = "gpt-4.1-nano"
  }

  assert {
    condition = {
      for env in azurerm_container_app.this[0].template[0].container[0].env : env.name => env.value
      if startswith(env.name, "WORKBENCH_LAB_EVALUATION_QUALITY") || startswith(env.name, "WORKBENCH_LAB_EVALUATION_JUDGE")
      } == {
      WORKBENCH_LAB_EVALUATION_QUALITY_ENABLED  = "true"
      WORKBENCH_LAB_EVALUATION_JUDGE_DEPLOYMENT = "gpt-4.1-nano"
    }
    error_message = "Quality scores must reach the app with the chosen judge deployment."
  }
}

run "quality_scores_are_off_by_default" {
  command = plan

  variables {
    lab_evaluations_enabled = true
  }

  assert {
    condition = length([
      for env in azurerm_container_app.this[0].template[0].container[0].env : env.name
      if startswith(env.name, "WORKBENCH_LAB_EVALUATION_QUALITY") || startswith(env.name, "WORKBENCH_LAB_EVALUATION_JUDGE")
    ]) == 0
    error_message = "Quality scores must stay off unless lab_evaluation_quality_scores_enabled is set."
  }
}

run "reject_quality_scores_without_lab_runs" {
  command = plan

  variables {
    lab_evaluation_quality_scores_enabled = true
  }

  expect_failures = [var.lab_evaluation_quality_scores_enabled]
}

run "reject_text_retention_ttl_over_a_day" {
  command = plan

  variables {
    lab_evaluation_text_ttl_hours = 25
  }

  expect_failures = [var.lab_evaluation_text_ttl_hours]
}

run "private_ingress_requires_approval" {
  command = plan

  variables {
    private_host_ingress_cidrs = { host = ["10.52.0.0/24"] }
    private_host_virtual_network_ids = {
      host = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-host/providers/Microsoft.Network/virtualNetworks/vnet-host"
    }
  }

  expect_failures = [azurerm_container_app.this]
}

run "reject_ingress_broader_than_rfc1918_and_out_of_bounds_cap" {
  command = plan

  variables {
    approve_private_host_ingress = true
    private_host_ingress_cidrs   = { host = ["10.0.0.0/7"] }
    lab_evaluation_cap_usd       = 101
  }

  expect_failures = [var.private_host_ingress_cidrs, var.lab_evaluation_cap_usd]
}

run "reject_ingress_outside_the_selected_vnet" {
  command = plan

  variables {
    approve_private_host_ingress = true
    private_host_ingress_cidrs   = { host = ["10.53.0.0/24"] }
    private_host_virtual_network_ids = {
      host = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-host/providers/Microsoft.Network/virtualNetworks/vnet-host"
    }
  }

  override_data {
    target = data.azapi_resource.private_ingress_host["host"]
    values = {
      output = { properties = { addressSpace = { addressPrefixes = ["10.52.0.0/16"] } } }
    }
  }

  expect_failures = [data.azapi_resource.private_ingress_host]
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

run "customer_endpoints_are_off_by_default" {
  command = plan

  variables {
    lab_evaluations_enabled = true
  }

  assert {
    condition = length(azurerm_role_assignment.customer_endpoint_secret) == 0 && length([
      for env in azurerm_container_app.this[0].template[0].container[0].env : env.name
      if startswith(env.name, "WORKBENCH_CUSTOMER_ENDPOINT")
    ]) == 0
    error_message = "With no customer endpoints the Lab must get no endpoint settings and no secret access."
  }
}

run "customer_endpoints_reach_the_app_with_one_secret_role" {
  command = plan

  variables {
    lab_evaluations_enabled         = true
    customer_endpoint_allowed_hosts = ["agent.contoso.internal"]
    customer_endpoints = [
      {
        id          = "contoso-support"
        label       = "Contoso support API"
        url         = "https://agent.contoso.internal/v1/responses"
        protocol    = "responses"
        auth        = { type = "managed-identity", scope = "api://contoso-agent-api/.default" }
        price_model = "gpt-4.1-mini"
      },
      {
        id                = "contoso-orders"
        label             = "Contoso orders API"
        url               = "https://agent.contoso.internal:8443/chat"
        protocol          = "chat-completions"
        auth              = { type = "key-vault", secret_uri = "https://kv-contoso.vault.azure.net/secrets/orders-key", header = "api-key" }
        price_model       = "gpt-4.1-mini"
        max_calls_per_day = 5
      },
    ]
    customer_endpoint_secret_resource_ids = ["/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.KeyVault/vaults/kv-contoso/secrets/orders-key"]
  }

  assert {
    condition = jsondecode(one([
      for env in azurerm_container_app.this[0].template[0].container[0].env : env.value if env.name == "WORKBENCH_CUSTOMER_ENDPOINTS"
      ])) == [
      {
        id          = "contoso-support"
        label       = "Contoso support API"
        url         = "https://agent.contoso.internal/v1/responses"
        protocol    = "responses"
        auth        = { type = "managed-identity", scope = "api://contoso-agent-api/.default" }
        price_model = "gpt-4.1-mini"
      },
      {
        id                = "contoso-orders"
        label             = "Contoso orders API"
        url               = "https://agent.contoso.internal:8443/chat"
        protocol          = "chat-completions"
        auth              = { type = "key-vault", secret_uri = "https://kv-contoso.vault.azure.net/secrets/orders-key", header = "api-key" }
        price_model       = "gpt-4.1-mini"
        max_calls_per_day = 5
      },
    ]
    error_message = "The app must get each endpoint exactly as set, with unset options left out."
  }

  assert {
    condition = one([
      for env in azurerm_container_app.this[0].template[0].container[0].env : env.value if env.name == "WORKBENCH_CUSTOMER_ENDPOINT_ALLOWED_HOSTS"
    ]) == "agent.contoso.internal"
    error_message = "The app must get the separate host allow-list."
  }

  assert {
    condition     = [for role in azurerm_role_assignment.customer_endpoint_secret : role.scope] == ["/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.KeyVault/vaults/kv-contoso/secrets/orders-key"]
    error_message = "The Lab identity must read only the one endpoint secret."
  }
}

run "reject_a_customer_endpoint_host_outside_the_allow_list" {
  command = plan

  variables {
    lab_evaluations_enabled         = true
    customer_endpoint_allowed_hosts = ["agent.contoso.internal"]
    customer_endpoints = [{
      id          = "contoso-support"
      label       = "Contoso support API"
      url         = "https://agent.contoso.internal@elsewhere.example/v1/responses"
      protocol    = "responses"
      auth        = { type = "managed-identity", scope = "api://contoso-agent-api/.default" }
      price_model = "gpt-4.1-mini"
    }]
  }

  expect_failures = [var.customer_endpoints]
}

run "reject_a_customer_endpoint_scope_for_another_service" {
  command = plan

  variables {
    lab_evaluations_enabled         = true
    customer_endpoint_allowed_hosts = ["agent.contoso.internal"]
    customer_endpoints = [{
      id          = "contoso-support"
      label       = "Contoso support API"
      url         = "https://agent.contoso.internal/v1/responses"
      protocol    = "responses"
      auth        = { type = "managed-identity", scope = "https://management.azure.com/.default" }
      price_model = "gpt-4.1-mini"
    }]
  }

  expect_failures = [var.customer_endpoints]
}

run "reject_an_ip_address_in_the_customer_endpoint_allow_list" {
  command = plan

  variables {
    customer_endpoint_allowed_hosts = ["10.1.2.3"]
  }

  expect_failures = [var.customer_endpoint_allowed_hosts]
}

run "reject_access_to_a_secret_no_customer_endpoint_uses" {
  command = plan

  variables {
    customer_endpoint_secret_resource_ids = ["/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-test/providers/Microsoft.KeyVault/vaults/kv-contoso/secrets/unrelated"]
  }

  expect_failures = [var.customer_endpoint_secret_resource_ids]
}
