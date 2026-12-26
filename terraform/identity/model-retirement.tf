locals {
  retirement_environment = "model-retirement-read"
  retirement_check_enabled = (
    var.enable_model_retirement_check &&
    data.github_repository.this.visibility == "private" &&
    local.foundry_resource_group_name != null &&
    local.foundry_account_name != null
  )
}

resource "azuread_application" "retirement" {
  count = local.retirement_check_enabled ? 1 : 0

  display_name            = "gh-model-retirement-read"
  prevent_duplicate_names = true
  owners                  = [data.azuread_client_config.current.object_id]
}

resource "azuread_service_principal" "retirement" {
  count = local.retirement_check_enabled ? 1 : 0

  client_id = azuread_application.retirement[0].client_id
  owners    = [data.azuread_client_config.current.object_id]
}

resource "azuread_application_federated_identity_credential" "retirement" {
  count = local.retirement_check_enabled ? 1 : 0

  application_id = azuread_application.retirement[0].id
  display_name   = "github-${local.retirement_environment}"
  issuer         = "https://token.actions.githubusercontent.com"
  subject        = "${local.subject_prefix}:${local.retirement_environment}"
  audiences      = ["api://AzureADTokenExchange"]
}

resource "azurerm_role_assignment" "retirement" {
  count = local.retirement_check_enabled ? 1 : 0

  scope              = data.azurerm_cognitive_account.foundry[0].id
  role_definition_id = "/subscriptions/${var.subscription_id}/providers/Microsoft.Authorization/roleDefinitions/acdd72a7-3385-48ef-bd42-f606fba81ae7"
  principal_id       = azuread_service_principal.retirement[0].object_id
  principal_type     = "ServicePrincipal"
}

resource "github_repository_environment" "retirement" {
  count = local.retirement_check_enabled ? 1 : 0

  repository  = local.github_name
  environment = local.retirement_environment

  deployment_branch_policy {
    protected_branches     = false
    custom_branch_policies = true
  }
}

resource "github_repository_environment_deployment_policy" "retirement" {
  count = local.retirement_check_enabled ? 1 : 0

  repository     = local.github_name
  environment    = github_repository_environment.retirement[0].environment
  branch_pattern = "main"
}

resource "github_actions_environment_variable" "retirement" {
  for_each = local.retirement_check_enabled ? {
    AZURE_CLIENT_ID       = azuread_application.retirement[0].client_id
    AZURE_TENANT_ID       = data.azuread_client_config.current.tenant_id
    AZURE_SUBSCRIPTION_ID = var.subscription_id
    AZURE_RESOURCE_GROUP  = local.foundry_resource_group_name
    FOUNDRY_ACCOUNT       = local.foundry_account_name
  } : {}

  repository    = local.github_name
  environment   = github_repository_environment.retirement[0].environment
  variable_name = each.key
  value         = each.value
}

resource "github_actions_variable" "retirement" {
  count = local.retirement_check_enabled ? 1 : 0

  repository    = local.github_name
  variable_name = "ENABLE_MODEL_RETIREMENT_CHECK"
  value         = "true"

  depends_on = [
    azuread_application_federated_identity_credential.retirement,
    azurerm_role_assignment.retirement,
    github_actions_environment_variable.retirement,
    github_repository_environment_deployment_policy.retirement,
  ]
}
