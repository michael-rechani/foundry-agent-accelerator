# Microsoft Entra ID sign-in via Azure Container Apps built-in authentication (EasyAuth).
# On by default: a deployment must supply an existing app registration, or set
# entra_auth_enabled = false to run the Lab without sign-in. A deployment that does neither
# fails at plan time instead of changing silently. Nothing here creates an Entra app
# registration or opens public network access.

variable "entra_auth_enabled" {
  type        = bool
  default     = true
  nullable    = false
  description = "Microsoft Entra ID sign-in on the Lab Container App, using an existing app registration (entra_auth_tenant_id and entra_auth_client_id). On by default. Set it to false only for a Lab without sign-in, where everyone who can reach it shares saved chats."
}

variable "entra_auth_tenant_id" {
  type        = string
  default     = null
  description = "Microsoft Entra tenant ID (GUID) that issues sign-in tokens for the Lab app registration. Required when entra_auth_enabled is true."
  validation {
    condition     = var.entra_auth_tenant_id == null ? true : can(regex("^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$", var.entra_auth_tenant_id)) && var.entra_auth_tenant_id != "00000000-0000-0000-0000-000000000000"
    error_message = "Use a valid Microsoft Entra tenant GUID (not the all-zero placeholder), or null when Entra sign-in is disabled."
  }
}

variable "entra_auth_client_id" {
  type        = string
  default     = null
  description = "Application (client) ID (GUID) of an existing Microsoft Entra app registration for the Lab. Required when entra_auth_enabled is true."
  validation {
    condition     = var.entra_auth_client_id == null ? true : can(regex("^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$", var.entra_auth_client_id)) && var.entra_auth_client_id != "00000000-0000-0000-0000-000000000000"
    error_message = "Use a valid Microsoft Entra application (client) GUID (not the all-zero placeholder), or null when Entra sign-in is disabled."
  }
}

variable "entra_auth_client_secret_id" {
  type        = string
  default     = null
  description = "Optional existing Key Vault secret URI holding the Entra app registration client secret, never the raw secret. Omit (null) for secretless OIDC ID-token sign-in when the Lab does not request downstream user tokens."
  validation {
    condition     = var.entra_auth_client_secret_id == null ? true : can(regex("^https://[A-Za-z0-9-]+\\.vault\\.azure\\.net/secrets/[A-Za-z0-9-]+(/[A-Za-z0-9]+)?$", var.entra_auth_client_secret_id))
    error_message = "Use an existing Key Vault secret URI, or null for secretless OIDC sign-in or when Entra sign-in is disabled."
  }
}

variable "entra_auth_client_secret_resource_id" {
  type        = string
  default     = null
  description = "Optional Azure resource ID of the Key Vault secret that entra_auth_client_secret_id points to. When set with entra_auth_enabled = true, Terraform grants the Lab identity Key Vault Secrets User on only that secret."
  validation {
    condition     = var.entra_auth_client_secret_resource_id == null ? true : can(regex("^/subscriptions/[0-9a-fA-F-]{36}/resourceGroups/[A-Za-z0-9._()-]+/providers/Microsoft\\.KeyVault/vaults/[A-Za-z0-9-]+/secrets/[A-Za-z0-9-]+$", var.entra_auth_client_secret_resource_id))
    error_message = "Use the Azure resource ID of an existing Key Vault secret."
  }
}

variable "allowed_creator_group_ids" {
  type        = list(string)
  default     = []
  nullable    = false
  description = "Microsoft Entra security group object IDs (GUIDs) whose members may create, resume, and delete shared agents in the Lab when entra_auth_enabled is true."
  validation {
    condition = length(var.allowed_creator_group_ids) <= 50 && alltrue([
      for id in var.allowed_creator_group_ids :
      can(regex("^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$", id))
    ])
    error_message = "List up to 50 valid Microsoft Entra group object ID GUIDs."
  }
}

variable "allowed_creator_principal_ids" {
  type        = list(string)
  default     = []
  nullable    = false
  description = "Microsoft Entra user object IDs (oid GUIDs) explicitly allowed to create, resume, and delete shared agents in the Lab when entra_auth_enabled is true."
  validation {
    condition = length(var.allowed_creator_principal_ids) <= 50 && alltrue([
      for id in var.allowed_creator_principal_ids :
      can(regex("^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$", id))
    ])
    error_message = "List up to 50 valid Microsoft Entra principal object ID GUIDs."
  }
}

variable "enable_creation_key_break_glass" {
  type        = bool
  default     = false
  nullable    = false
  description = "Explicit break-glass opt-in to retain the shared X-Workbench-Creation-Key operator verifier alongside Microsoft Entra sign-in. Defaults to false so the shared operator key is retired automatically once entra_auth_enabled is true."
}

locals {
  entra_auth_secret_name        = "microsoft-provider-authentication-secret"
  creation_key_verifier_enabled = var.agent_creation_key_secret_id != null && (!var.entra_auth_enabled || var.enable_creation_key_break_glass)
}

# Key Vault Secrets User on only the Entra client secret, matching creation_key_verifier.
resource "azurerm_role_assignment" "entra_auth_client_secret" {
  count              = var.entra_auth_enabled && var.entra_auth_client_secret_resource_id != null ? 1 : 0
  scope              = var.entra_auth_client_secret_resource_id
  role_definition_id = "/subscriptions/${var.subscription_id}/providers/Microsoft.Authorization/roleDefinitions/4633458b-17de-408a-b874-0445c86b69e6"
  principal_id       = azurerm_user_assigned_identity.this.principal_id
  description        = "Foundry Lab Entra sign-in client secret"
  lifecycle {
    precondition {
      condition = try(
        [for part in regex("^https://([A-Za-z0-9-]+)\\.vault\\.azure\\.net/secrets/([A-Za-z0-9-]+)", var.entra_auth_client_secret_id) : lower(part)] ==
        [for part in regex("/vaults/([A-Za-z0-9-]+)/secrets/([A-Za-z0-9-]+)$", var.entra_auth_client_secret_resource_id) : lower(part)],
        false,
      )
      error_message = "Set entra_auth_client_secret_id, and make entra_auth_client_secret_resource_id the resource ID of that same vault and secret."
    }
  }
}

# Built-in Container Apps authentication (EasyAuth). Keeps /healthz excluded so Front Door
# origin probes and Container App readiness/liveness probes continue to succeed without login.
# Does not change ingress restrictions, internal load balancing, or Front Door IP allow-lists.
resource "azapi_resource" "entra_auth" {
  count     = var.entra_auth_enabled && !var.bootstrap_only ? 1 : 0
  type      = "Microsoft.App/containerApps/authConfigs@2025-01-01"
  name      = "current"
  parent_id = azurerm_container_app.this[0].id

  body = {
    properties = {
      platform = {
        enabled = true
      }
      globalValidation = {
        unauthenticatedClientAction = "RedirectToLoginPage"
        redirectToProvider          = "azureActiveDirectory"
        excludedPaths               = ["/healthz"]
      }
      httpSettings = {
        requireHttps = true
        forwardProxy = {
          convention = var.enable_front_door ? "Standard" : "NoProxy"
        }
      }
      identityProviders = {
        azureActiveDirectory = {
          enabled = true
          registration = merge(
            {
              clientId     = var.entra_auth_client_id
              openIdIssuer = "https://login.microsoftonline.com/${var.entra_auth_tenant_id}/v2.0"
            },
            var.entra_auth_client_secret_id != null ? {
              clientSecretSettingName = local.entra_auth_secret_name
            } : {},
          )
          validation = {
            allowedAudiences = [var.entra_auth_client_id]
          }
        }
      }
      login = {
        # The Lab's routes are URL fragments, so a shared link must survive sign-in.
        preserveUrlFragmentsForLogins = true
        tokenStore = {
          enabled = false
        }
      }
    }
  }
}
