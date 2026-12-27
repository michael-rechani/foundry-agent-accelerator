mock_provider "azapi" {}

override_data {
  target = data.azapi_resource.project
  values = {
    id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-fixture/providers/Microsoft.CognitiveServices/accounts/foundry-fixture/projects/hosted-agents-dev"
    output = {
      identity = {
        principalId = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
      }
    }
  }
}

override_data {
  target = data.azapi_resource.workspace
  values = {
    id       = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-fixture/providers/Microsoft.OperationalInsights/workspaces/log-fixture"
    location = "northcentralus"
    output = {
      properties = {
        publicNetworkAccessForIngestion = "Disabled"
        publicNetworkAccessForQuery     = "Disabled"
      }
    }
  }
}

override_resource {
  target          = azapi_resource.insights
  override_during = plan
  values = {
    id = "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-Fixture/providers/Microsoft.Insights/components/appi-Fixture"
    output = {
      properties = {
        AppId            = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
        ConnectionString = "fixture-connection-string-placeholder"
      }
    }
  }
}

variables {
  subscription_id           = "11111111-2222-3333-4444-555555555555"
  resource_group_name       = "rg-fixture"
  foundry_account_name      = "foundry-fixture"
  project_name              = "hosted-agents-dev"
  workspace_name            = "log-fixture"
  private_link_scope_name   = "ampls-fixture"
  application_insights_name = "appi-fixture"
}

run "reject_a_workspace_with_public_ingestion" {
  command = plan

  override_data {
    target = data.azapi_resource.workspace
    values = {
      location = "northcentralus"
      output = {
        properties = {
          publicNetworkAccessForIngestion = "Enabled"
          publicNetworkAccessForQuery     = "Disabled"
        }
      }
    }
  }

  expect_failures = [data.azapi_resource.workspace]
}

run "private_monitoring_defaults_keep_project_connection_disabled" {
  command = plan

  assert {
    condition = (
      data.azapi_resource.project.type == "Microsoft.CognitiveServices/accounts/projects@2025-06-01" &&
      data.azapi_resource.project.resource_id == "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-fixture/providers/Microsoft.CognitiveServices/accounts/foundry-fixture/projects/hosted-agents-dev" &&
      tolist(data.azapi_resource.project.response_export_values) == tolist(["identity.principalId"]) &&
      data.azapi_resource.workspace.type == "Microsoft.OperationalInsights/workspaces@2023-09-01" &&
      data.azapi_resource.workspace.name == "log-fixture" &&
      data.azapi_resource.workspace.parent_id == "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-fixture"
    )
    error_message = "Monitoring must read the existing Foundry project and Log Analytics workspace without taking ownership of them."
  }

  assert {
    condition = (
      azapi_resource.insights.type == "Microsoft.Insights/components@2020-02-02" &&
      azapi_resource.insights.name == "appi-fixture" &&
      azapi_resource.insights.parent_id == "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-fixture" &&
      azapi_resource.insights.location == "northcentralus" &&
      azapi_resource.insights.body.kind == "web" &&
      azapi_resource.insights.body.properties.Application_Type == "web" &&
      azapi_resource.insights.body.properties.WorkspaceResourceId == data.azapi_resource.workspace.id &&
      azapi_resource.insights.body.properties.IngestionMode == "LogAnalytics" &&
      azapi_resource.insights.body.properties.RetentionInDays == 30 &&
      azapi_resource.insights.body.properties.DisableLocalAuth == true &&
      azapi_resource.insights.body.properties.publicNetworkAccessForIngestion == "Disabled" &&
      azapi_resource.insights.body.properties.publicNetworkAccessForQuery == "Disabled" &&
      tolist(azapi_resource.insights.response_export_values) == tolist(["properties.AppId", "properties.ConnectionString"])
    )
    error_message = "Application Insights must be workspace-based, private for ingestion and query, and keyless (DisableLocalAuth = true)."
  }

  assert {
    condition = (
      azapi_resource.private_link.type == "Microsoft.Insights/privateLinkScopes/scopedResources@2021-07-01-preview" &&
      azapi_resource.private_link.name == "appi-fixture" &&
      azapi_resource.private_link.parent_id == "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-fixture/providers/Microsoft.Insights/privateLinkScopes/ampls-fixture" &&
      azapi_resource.private_link.body.properties.linkedResourceId == lower(azapi_resource.insights.id) &&
      azapi_resource.private_link.body.properties.linkedResourceId != azapi_resource.insights.id &&
      length(azapi_resource.private_link.response_export_values) == 0
    )
    error_message = "Application Insights must attach to the existing AMPLS using its lowercased ARM resource ID."
  }

  assert {
    condition = (
      keys(azapi_resource.publisher) == ["project"] &&
      azapi_resource.publisher["project"].type == "Microsoft.Authorization/roleAssignments@2022-04-01" &&
      azapi_resource.publisher["project"].parent_id == azapi_resource.insights.id &&
      azapi_resource.publisher["project"].name == uuidv5("url", "${azapi_resource.insights.id}/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa/Monitoring Metrics Publisher") &&
      azapi_resource.publisher["project"].body.properties.roleDefinitionId == "/subscriptions/11111111-2222-3333-4444-555555555555/providers/Microsoft.Authorization/roleDefinitions/3913510d-42f4-4e42-8a64-420c390055eb" &&
      azapi_resource.publisher["project"].body.properties.principalId == "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa" &&
      azapi_resource.publisher["project"].body.properties.principalType == "ServicePrincipal" &&
      azapi_resource.publisher["project"].body.properties.condition == null &&
      azapi_resource.publisher["project"].body.properties.conditionVersion == null &&
      azapi_resource.publisher["project"].body.properties.delegatedManagedIdentityResourceId == null &&
      azapi_resource.publisher["project"].body.properties.description == null
    )
    error_message = "By default, only the Foundry project identity receives Monitoring Metrics Publisher scoped strictly to the Application Insights component."
  }

  assert {
    condition = (
      azapi_update_resource.genai_content_protection.type == "Microsoft.OperationalInsights/workspaces/tables@2026-03-01" &&
      azapi_update_resource.genai_content_protection.name == "AppGenAIContent" &&
      azapi_update_resource.genai_content_protection.parent_id == data.azapi_resource.workspace.id &&
      azapi_update_resource.genai_content_protection.body.properties.protectionLevel == "Protected"
    )
    error_message = "The AppGenAIContent table must be protected even while the project connection is off."
  }

  assert {
    condition = (
      length(azapi_resource.connection) == 0 &&
      output.application_insights_id == azapi_resource.insights.id &&
      output.project_monitoring_connected == false
    )
    error_message = "Project telemetry connection must remain disabled by default until explicitly opted in."
  }

  assert {
    condition = (
      output.workspace_resource_id == data.azapi_resource.workspace.id &&
      output.private_link_scope_id == "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-fixture/providers/Microsoft.Insights/privateLinkScopes/ampls-fixture" &&
      output.foundry_account_id == "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-fixture/providers/Microsoft.CognitiveServices/accounts/foundry-fixture" &&
      issensitive(output.application_insights_connection_string) &&
      nonsensitive(output.application_insights_connection_string) == "fixture-connection-string-placeholder" &&
      !issensitive(output.observability_inputs) &&
      toset(keys(output.observability_inputs)) == toset([
        "create_monitoring_workspace",
        "existing_monitoring_workspace_id",
        "monitor_private_link_scope_id",
        "foundry_account_id",
        "application_insights_id",
      ]) &&
      output.observability_inputs.create_monitoring_workspace == false &&
      output.observability_inputs.existing_monitoring_workspace_id == data.azapi_resource.workspace.id &&
      output.observability_inputs.monitor_private_link_scope_id == output.private_link_scope_id &&
      output.observability_inputs.foundry_account_id == output.foundry_account_id &&
      output.observability_inputs.application_insights_id == azapi_resource.insights.id
    )
    error_message = "Monitoring outputs must export workspace, AMPLS, Foundry account, sensitive connection string, and non-sensitive observability_inputs for azure-ai-observability."
  }
}

run "agent_publishers_scoped_to_insights_component" {
  command = plan

  variables {
    agent_principal_ids = {
      "customer-support-escalation" = "22222222-2222-2222-2222-222222222222"
      "finance-contract-control"    = "33333333-3333-3333-3333-333333333333"
    }
  }

  assert {
    condition = (
      length(azapi_resource.publisher) == 3 &&
      toset(keys(azapi_resource.publisher)) == toset(["project", "customer-support-escalation", "finance-contract-control"]) &&
      length(azapi_resource.connection) == 0 &&
      alltrue([
        for key, assignment in azapi_resource.publisher : (
          assignment.parent_id == azapi_resource.insights.id &&
          assignment.body.properties.roleDefinitionId == "/subscriptions/11111111-2222-3333-4444-555555555555/providers/Microsoft.Authorization/roleDefinitions/3913510d-42f4-4e42-8a64-420c390055eb" &&
          assignment.body.properties.principalType == "ServicePrincipal" &&
          assignment.name == uuidv5("url", "${azapi_resource.insights.id}/${assignment.body.properties.principalId}/Monitoring Metrics Publisher")
        )
      ]) &&
      azapi_resource.publisher["customer-support-escalation"].body.properties.principalId == "22222222-2222-2222-2222-222222222222" &&
      azapi_resource.publisher["finance-contract-control"].body.properties.principalId == "33333333-3333-3333-3333-333333333333"
    )
    error_message = "Each hosted agent principal must receive Monitoring Metrics Publisher scoped only to the Application Insights component with a deterministic UUIDv5 name."
  }
}

run "project_identity_cannot_be_overridden_by_agent_map" {
  command = plan

  variables {
    agent_principal_ids = {
      "project"     = "99999999-9999-9999-9999-999999999999"
      "extra-agent" = "22222222-2222-2222-2222-222222222222"
    }
  }

  assert {
    condition = (
      length(azapi_resource.publisher) == 2 &&
      azapi_resource.publisher["project"].body.properties.principalId == "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa" &&
      azapi_resource.publisher["extra-agent"].body.properties.principalId == "22222222-2222-2222-2222-222222222222"
    )
    error_message = "A caller-supplied 'project' entry in agent_principal_ids must not replace the real Foundry project identity grant."
  }
}

run "project_connection_uses_project_managed_identity_when_enabled" {
  command = plan

  variables {
    enable_project_connection = true
  }

  assert {
    condition = (
      length(azapi_resource.connection) == 1 &&
      azapi_resource.connection[0].type == "Microsoft.CognitiveServices/accounts/projects/connections@2025-06-01" &&
      azapi_resource.connection[0].name == "agent-monitoring" &&
      azapi_resource.connection[0].parent_id == "/subscriptions/11111111-2222-3333-4444-555555555555/resourceGroups/rg-fixture/providers/Microsoft.CognitiveServices/accounts/foundry-fixture/projects/hosted-agents-dev" &&
      azapi_resource.connection[0].schema_validation_enabled == false &&
      length(azapi_resource.connection[0].response_export_values) == 0 &&
      azapi_resource.connection[0].body.properties.category == "AppInsights" &&
      azapi_resource.connection[0].body.properties.target == azapi_resource.insights.id &&
      azapi_resource.connection[0].body.properties.authType == "ProjectManagedIdentity" &&
      azapi_resource.connection[0].body.properties.metadata.ApiType == "Azure" &&
      azapi_resource.connection[0].body.properties.metadata.ResourceId == azapi_resource.insights.id &&
      azapi_resource.connection[0].body.properties.metadata.location == "northcentralus" &&
      issensitive(azapi_resource.connection[0].body.properties.metadata.ApplicationInsightsConnectionString) &&
      nonsensitive(azapi_resource.connection[0].body.properties.metadata.ApplicationInsightsConnectionString) == "fixture-connection-string-placeholder" &&
      output.project_monitoring_connected == true
    )
    error_message = "Enabling project monitoring must create an AppInsights connection using ProjectManagedIdentity with a sensitive connection string."
  }
}

run "accept_uppercase_guids" {
  command = plan

  variables {
    subscription_id = "AABBCCDD-1111-2222-3333-444455556666"
    agent_principal_ids = {
      "uppercase-agent" = "FFEEDDCC-4444-5555-6666-777788889999"
    }
  }

  assert {
    condition = (
      azapi_resource.insights.parent_id == "/subscriptions/AABBCCDD-1111-2222-3333-444455556666/resourceGroups/rg-fixture" &&
      azapi_resource.publisher["uppercase-agent"].body.properties.principalId == "FFEEDDCC-4444-5555-6666-777788889999" &&
      azapi_resource.publisher["uppercase-agent"].body.properties.roleDefinitionId == "/subscriptions/AABBCCDD-1111-2222-3333-444455556666/providers/Microsoft.Authorization/roleDefinitions/3913510d-42f4-4e42-8a64-420c390055eb" &&
      output.private_link_scope_id == "/subscriptions/AABBCCDD-1111-2222-3333-444455556666/resourceGroups/rg-fixture/providers/Microsoft.Insights/privateLinkScopes/ampls-fixture" &&
      output.foundry_account_id == "/subscriptions/AABBCCDD-1111-2222-3333-444455556666/resourceGroups/rg-fixture/providers/Microsoft.CognitiveServices/accounts/foundry-fixture" &&
      output.observability_inputs.monitor_private_link_scope_id == output.private_link_scope_id &&
      output.observability_inputs.foundry_account_id == output.foundry_account_id
    )
    error_message = "Uppercase GUIDs must be accepted for subscription_id and agent_principal_ids."
  }
}

run "reject_invalid_subscription_id" {
  command = plan

  variables {
    subscription_id = "not-a-subscription-guid"
  }

  expect_failures = [var.subscription_id]
}

run "reject_invalid_agent_principal_id" {
  command = plan

  variables {
    agent_principal_ids = {
      "bad-agent" = "not-a-principal-guid"
    }
  }

  expect_failures = [var.agent_principal_ids]
}

run "reject_mixed_valid_and_short_agent_principal_ids" {
  command = plan

  variables {
    agent_principal_ids = {
      "good-agent"  = "22222222-2222-2222-2222-222222222222"
      "short-agent" = "33333333-3333-3333-3333-33333333333"
    }
  }

  expect_failures = [var.agent_principal_ids]
}
