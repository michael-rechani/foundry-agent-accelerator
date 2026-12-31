variable "customer_endpoints" {
  type = list(object({
    id       = string
    label    = string
    url      = string
    protocol = string
    auth = object({
      type       = string
      scope      = optional(string)
      secret_uri = optional(string)
      header     = optional(string)
    })
    price_model       = string
    model             = optional(string)
    timeout_seconds   = optional(number)
    max_output_tokens = optional(number)
    max_calls_per_day = optional(number)
  }))
  default     = []
  nullable    = false
  description = "Authorized customer-owned HTTPS endpoints that Quick Check can call. Starting a check sends its questions to that system, which may bill for them. This creates no network path: the Lab must already reach the endpoint privately. Never put a key here; use a managed identity scope or a Key Vault secret URI. Requires lab_evaluations_enabled. The Lab also checks each entry at startup, including that price_model is in its price list, and won't start if one is invalid. See docs/customer-endpoints.md."
  validation {
    condition     = length(var.customer_endpoints) == 0 || (var.lab_evaluations_enabled && !var.bootstrap_only)
    error_message = "customer_endpoints requires lab_evaluations_enabled and a full (not bootstrap_only) deployment."
  }
  validation {
    condition     = length(var.customer_endpoints) <= 10 && length(var.customer_endpoints) == length(distinct(var.customer_endpoints[*].id))
    error_message = "customer_endpoints takes at most 10 endpoints, each with its own id."
  }
  validation {
    condition = alltrue([
      for endpoint in var.customer_endpoints :
      can(regex("^[a-z0-9][a-z0-9-]{0,39}$", endpoint.id)) && can(regex("^[^[:cntrl:]]{1,80}$", trimspace(endpoint.label))) && contains(["responses", "chat-completions"], endpoint.protocol)
    ])
    error_message = "Each customer endpoint needs an id of 1-40 lowercase letters, digits or hyphens, a label of 1-80 characters, and protocol \"responses\" or \"chat-completions\"."
  }
  validation {
    condition = alltrue([
      for endpoint in var.customer_endpoints :
      try(contains([for host in var.customer_endpoint_allowed_hosts : lower(host)], lower(regex("^https://([A-Za-z0-9.-]+)(?::[0-9]{1,5})?(?:[/?][^\\s#]*)?$", endpoint.url)[0])), false)
      && !can(regex("(?i)[?&](key|api[-_]?key|code|sig|token|access_token|subscription-key|password|secret)=", endpoint.url))
    ])
    error_message = "Each customer endpoint url must be HTTPS, with its host in customer_endpoint_allowed_hosts and no user name, password, fragment or key."
  }
  validation {
    condition = alltrue([
      for endpoint in var.customer_endpoints :
      endpoint.auth.type == "managed-identity" ? (
        endpoint.auth.secret_uri == null && endpoint.auth.header == null && try(
          can(regex("^api://[0-9A-Za-z._-]{1,128}(/[0-9A-Za-z._-]{1,128})?/\\.default$", endpoint.auth.scope)) ||
          endpoint.auth.scope == "https://${lower(regex("^https://([A-Za-z0-9.-]+)", endpoint.url)[0])}/.default",
          false,
        )
        ) : endpoint.auth.type == "key-vault" ? (
        endpoint.auth.scope == null
        && can(regex("^https://[A-Za-z0-9-]+\\.vault\\.azure\\.net/secrets/[A-Za-z0-9-]{1,127}(/[0-9a-f]{32})?$", endpoint.auth.secret_uri))
        && (endpoint.auth.header == null ? true : contains(["bearer", "api-key", "x-api-key"], endpoint.auth.header))
      ) : false
    ])
    error_message = "auth is { type = \"managed-identity\", scope = \"api://<app>/.default\" } (or https://<endpoint host>/.default), or { type = \"key-vault\", secret_uri = \"https://<vault>.vault.azure.net/secrets/<name>\", header = \"bearer\", \"api-key\" or \"x-api-key\" }."
  }
  validation {
    condition = alltrue([
      for endpoint in var.customer_endpoints :
      can(regex("^[^[:cntrl:]]{1,80}$", trimspace(endpoint.price_model))) && !startswith(lower(trimspace(endpoint.price_model)), "model-router")
      && (endpoint.model == null ? true : can(regex("^[^[:cntrl:]]{0,120}$", endpoint.model)))
      && (endpoint.timeout_seconds == null ? true : endpoint.timeout_seconds >= 1 && endpoint.timeout_seconds <= 120)
      && (endpoint.max_output_tokens == null ? true : endpoint.max_output_tokens >= 16 && endpoint.max_output_tokens <= 4096 && floor(endpoint.max_output_tokens) == endpoint.max_output_tokens)
      && (endpoint.max_calls_per_day == null ? true : endpoint.max_calls_per_day >= 1 && endpoint.max_calls_per_day <= 1000 && floor(endpoint.max_calls_per_day) == endpoint.max_calls_per_day)
    ])
    error_message = "price_model must name a priced model (not a model router), model is at most 120 characters, timeout_seconds is 1-120, max_output_tokens is a whole number from 16 to 4096, and max_calls_per_day is a whole number from 1 to 1000."
  }
}

variable "customer_endpoint_allowed_hosts" {
  type        = set(string)
  default     = []
  nullable    = false
  description = "Host names customer_endpoints may use, for example [\"agent.contoso.internal\"]. Kept apart from the endpoints so a changed URL alone can't send questions to a new host. IP addresses are not accepted."
  validation {
    condition = alltrue([
      for host in var.customer_endpoint_allowed_hosts :
      length(host) <= 253 && can(regex("^(?i)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$", host)) && !can(regex("(^|\\.)[0-9]+$", host))
    ])
    error_message = "customer_endpoint_allowed_hosts takes host names only: no scheme, port, path, wildcard or IP address."
  }
}

variable "customer_endpoint_secret_resource_ids" {
  type        = set(string)
  default     = []
  nullable    = false
  description = "Resource IDs of the Key Vault secrets that customer_endpoints use. The Lab identity gets Key Vault Secrets User on each of these secrets and nothing else in the vault. Leave empty to grant that role yourself."
  validation {
    condition = alltrue([
      for id in var.customer_endpoint_secret_resource_ids :
      can(regex("^/subscriptions/[0-9a-fA-F-]{36}/resourceGroups/[A-Za-z0-9._()-]+/providers/Microsoft\\.KeyVault/vaults/[A-Za-z0-9-]+/secrets/[A-Za-z0-9-]+$", id))
    ])
    error_message = "Each value must be the resource ID of one Key Vault secret, without a version."
  }
  validation {
    condition = alltrue([
      for id in var.customer_endpoint_secret_resource_ids : contains(
        [for endpoint in var.customer_endpoints : try(join("/", regex("^https://([a-z0-9-]+)\\.vault\\.azure\\.net/secrets/([a-z0-9-]+)", lower(endpoint.auth.secret_uri))), "")],
        try(join("/", regex("/vaults/([a-z0-9-]+)/secrets/([a-z0-9-]+)$", lower(id))), "none"),
      )
    ])
    error_message = "Each secret must be the auth.secret_uri of one of the customer_endpoints, so the Lab can't be given access to an unrelated secret."
  }
}

locals {
  # The Lab rejects null and unknown settings, so leave out whatever wasn't set.
  customer_endpoints = [
    for endpoint in var.customer_endpoints : merge(
      { for name, value in endpoint : name => value if name != "auth" && value != null },
      { auth = { for name, value in endpoint.auth : name => value if value != null } },
    )
  ]
}

# Key Vault Secrets User on single endpoint secrets, never on a whole vault.
resource "azurerm_role_assignment" "customer_endpoint_secret" {
  for_each           = var.customer_endpoint_secret_resource_ids
  scope              = each.value
  role_definition_id = "/subscriptions/${var.subscription_id}/providers/Microsoft.Authorization/roleDefinitions/4633458b-17de-408a-b874-0445c86b69e6"
  principal_id       = azurerm_user_assigned_identity.this.principal_id
  description        = "Foundry Lab customer endpoint secret"
}
