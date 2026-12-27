locals {
  resource_group_id     = "/subscriptions/${var.subscription_id}/resourceGroups/${var.resource_group_name}"
  foundry_account_id    = "${local.resource_group_id}/providers/Microsoft.CognitiveServices/accounts/${var.foundry_account_name}"
  project_id            = "${local.foundry_account_id}/projects/${var.project_name}"
  private_link_scope_id = "${local.resource_group_id}/providers/Microsoft.Insights/privateLinkScopes/${var.private_link_scope_name}"
  publisher_role_id     = "/subscriptions/${var.subscription_id}/providers/Microsoft.Authorization/roleDefinitions/3913510d-42f4-4e42-8a64-420c390055eb"
  publishers            = merge(var.agent_principal_ids, { project = data.azapi_resource.project.output.identity.principalId })
}

data "azapi_resource" "project" {
  type                   = "Microsoft.CognitiveServices/accounts/projects@2025-06-01"
  resource_id            = local.project_id
  response_export_values = ["identity.principalId"]
}

data "azapi_resource" "workspace" {
  type                   = "Microsoft.OperationalInsights/workspaces@2023-09-01"
  name                   = var.workspace_name
  parent_id              = local.resource_group_id
  response_export_values = ["properties.publicNetworkAccessForIngestion", "properties.publicNetworkAccessForQuery"]

  lifecycle {
    postcondition {
      condition = try(
        self.output.properties.publicNetworkAccessForIngestion == "Disabled" &&
        self.output.properties.publicNetworkAccessForQuery == "Disabled",
        false,
      )
      error_message = "The existing Log Analytics workspace must disable public ingestion and query."
    }
  }
}

resource "azapi_resource" "insights" {
  type      = "Microsoft.Insights/components@2020-02-02"
  name      = var.application_insights_name
  parent_id = local.resource_group_id
  location  = data.azapi_resource.workspace.location
  body = {
    kind = "web"
    properties = {
      Application_Type                = "web"
      WorkspaceResourceId             = data.azapi_resource.workspace.id
      IngestionMode                   = "LogAnalytics"
      RetentionInDays                 = 30
      DisableLocalAuth                = true
      publicNetworkAccessForIngestion = "Disabled"
      publicNetworkAccessForQuery     = "Disabled"
    }
  }
  response_export_values = ["properties.AppId", "properties.ConnectionString"]
  lifecycle {
    prevent_destroy = true
  }
}

# Foundry server-side spans record message content (#856). Protecting this table
# hides that content from standard readers. It doesn't stop collection. Preview;
# also needs the subscription feature flag in README.md. Removing this resource
# leaves the table protected.
resource "azapi_update_resource" "genai_content_protection" {
  type      = "Microsoft.OperationalInsights/workspaces/tables@2026-03-01"
  name      = "AppGenAIContent"
  parent_id = data.azapi_resource.workspace.id
  body = {
    properties = { protectionLevel = "Protected" }
  }
  response_export_values = []
}

resource "azapi_resource" "private_link" {
  type      = "Microsoft.Insights/privateLinkScopes/scopedResources@2021-07-01-preview"
  name      = var.application_insights_name
  parent_id = local.private_link_scope_id
  body = {
    properties = { linkedResourceId = lower(azapi_resource.insights.id) }
  }
  response_export_values = []
}

resource "azapi_resource" "publisher" {
  for_each  = local.publishers
  type      = "Microsoft.Authorization/roleAssignments@2022-04-01"
  name      = uuidv5("url", "${azapi_resource.insights.id}/${each.value}/Monitoring Metrics Publisher")
  parent_id = azapi_resource.insights.id
  body = {
    properties = {
      roleDefinitionId = local.publisher_role_id
      principalId      = each.value
      principalType    = "ServicePrincipal"
      # Match imported grants without requiring an RBAC write to normalize nulls.
      condition                          = null
      conditionVersion                   = null
      delegatedManagedIdentityResourceId = null
      description                        = null
    }
  }
}

resource "azapi_resource" "connection" {
  count     = var.enable_project_connection ? 1 : 0
  type      = "Microsoft.CognitiveServices/accounts/projects/connections@2025-06-01"
  name      = "agent-monitoring"
  parent_id = local.project_id
  # The published schema omits AppInsights and its ProjectManagedIdentity auth type.
  schema_validation_enabled = false
  body = {
    properties = {
      category = "AppInsights"
      target   = azapi_resource.insights.id
      authType = "ProjectManagedIdentity"
      metadata = {
        ApiType                             = "Azure"
        ResourceId                          = azapi_resource.insights.id
        location                            = data.azapi_resource.workspace.location
        ApplicationInsightsConnectionString = sensitive(azapi_resource.insights.output.properties.ConnectionString)
      }
    }
  }
  response_export_values = []
  depends_on             = [azapi_resource.private_link, azapi_resource.publisher, azapi_update_resource.genai_content_protection]
}

output "application_insights_id" {
  description = "Application Insights resource used by Foundry traces."
  value       = azapi_resource.insights.id
}

output "project_monitoring_connected" {
  description = "Whether the project telemetry connection is managed and enabled."
  value       = var.enable_project_connection
}

output "workspace_resource_id" {
  description = "ARM resource ID of the existing private Log Analytics workspace backing Application Insights."
  value       = data.azapi_resource.workspace.id
}

output "private_link_scope_id" {
  description = "ARM resource ID of the existing Azure Monitor Private Link Scope (AMPLS) linked to Application Insights."
  value       = local.private_link_scope_id
}

output "foundry_account_id" {
  description = "ARM resource ID of the existing Microsoft Foundry account."
  value       = local.foundry_account_id
}

output "application_insights_connection_string" {
  description = "Sensitive Application Insights connection string used as routing metadata for Entra-only ingestion."
  sensitive   = true
  value       = azapi_resource.insights.output.properties.ConnectionString
}

output "observability_inputs" {
  description = "Non-sensitive variable bundle mapping directly to michael-rechani/azure-ai-observability terraform/azure inputs."
  value = {
    create_monitoring_workspace      = false
    existing_monitoring_workspace_id = data.azapi_resource.workspace.id
    monitor_private_link_scope_id    = local.private_link_scope_id
    foundry_account_id               = local.foundry_account_id
    application_insights_id          = azapi_resource.insights.id
  }
}
