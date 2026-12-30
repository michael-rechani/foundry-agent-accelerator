variable "subscription_id" {
  type        = string
  description = "Azure subscription ID in which to deploy resources. Set this explicitly to avoid targeting the wrong subscription."

  validation {
    condition     = can(regex("^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$", var.subscription_id))
    error_message = "subscription_id must be a valid Azure subscription GUID."
  }
}

variable "blob_private_dns_zone_id" {
  type        = string
  default     = null
  description = "Bootstrap-owned blob private DNS zone ID in the platform subscription. Null preserves the existing platform-owned zone; adopting a shared zone requires the migration in terraform/bootstrap/README.md."

  validation {
    condition     = var.blob_private_dns_zone_id == null || can(regex("(?i)^/subscriptions/[0-9a-f-]{36}/resourceGroups/[^/]+/providers/Microsoft.Network/privateDnsZones/privatelink\\.blob\\.core\\.windows\\.net$", var.blob_private_dns_zone_id))
    error_message = "blob_private_dns_zone_id must be the full resource ID of privatelink.blob.core.windows.net, or null."
  }

  validation {
    condition     = var.blob_private_dns_zone_id == null || startswith(lower(coalesce(var.blob_private_dns_zone_id, "unset")), "/subscriptions/${lower(var.subscription_id)}/")
    error_message = "The shared blob DNS zone must be in subscription_id; cross-subscription DNS links require a separately configured provider."
  }
}

variable "deployment_principal_id" {
  type        = string
  default     = null
  description = "Required Entra object ID of the deployment operator who gets Foundry User on the project (and the opt-in Key Vault Secrets Officer grant). Pin the existing grantee when changing Terraform callers."

  validation {
    condition     = var.deployment_principal_id == null || (can(regex("^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$", var.deployment_principal_id)) && var.deployment_principal_id != "00000000-0000-0000-0000-000000000000")
    error_message = "deployment_principal_id must be an Entra object ID (GUID), not the all-zero placeholder, when set."
  }
}

variable "evaluation_caller_principal_ids" {
  type        = set(string)
  default     = []
  nullable    = false
  description = "Approved Entra principal object IDs for callers of Foundry judge evaluations. Each gets Foundry User on this Foundry account. Empty grants no caller access."

  validation {
    condition = alltrue([
      for id in var.evaluation_caller_principal_ids :
      can(regex("(?i)^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", id))
    ])
    error_message = "evaluation_caller_principal_ids must contain only Entra principal object GUIDs."
  }
}

variable "deployer_key_vault_secrets_officer" {
  type        = bool
  default     = false
  description = "Grants the deployment principal Key Vault Secrets Officer on the Agent Service Key Vault, so it can create and rotate secrets there, such as the Lab's operator-key verifier. Nothing in this configuration reads or writes that vault, so this is off by default."
}

variable "base_name" {
  type        = string
  description = "Short lowercase name used as a resource-name suffix."
  default     = "aifnd"

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9-]{1,5}[a-z0-9]$", var.base_name))
    error_message = "base_name must be 3-7 lowercase letters, numbers, or hyphens and must start and end with an alphanumeric character."
  }
}

variable "environment" {
  type        = string
  description = "Deployment environment included in names and tags."
  default     = "dev"

  validation {
    condition     = contains(["dev", "test", "stage", "prod"], var.environment)
    error_message = "environment must be one of dev, test, stage, or prod."
  }
}

variable "location" {
  type        = string
  description = "Optional Azure region override. When null, the priority-1 entry in region_preferences (westus3) is used."
  default     = null
  nullable    = true

  validation {
    condition     = var.location == null || contains(["westus3", "northcentralus", "southcentralus", "westus"], var.location)
    error_message = "location must be null or one of the configured regions in region-preferences.tf."
  }
}

variable "cosmosdb_account_name" {
  type        = string
  description = "Optional Cosmos DB account name override for adopting an existing deployment."
  default     = null
  nullable    = true

  validation {
    condition     = var.cosmosdb_account_name == null || can(regex("^[a-z0-9][a-z0-9-]{1,42}[a-z0-9]$", var.cosmosdb_account_name))
    error_message = "cosmosdb_account_name must be null or a 3-44 character lowercase alphanumeric and hyphen name."
  }
}

variable "agent_storage_account_name" {
  type        = string
  description = "Optional storage account name override for preserving an existing deployment."
  default     = null

  validation {
    condition     = var.agent_storage_account_name == null || can(regex("^[a-z0-9]{3,24}$", var.agent_storage_account_name))
    error_message = "agent_storage_account_name must be null or 3-24 lowercase letters and numbers."
  }
}

variable "virtual_network_address_space" {
  type        = list(string)
  description = "Address space for the workload virtual network."
  default     = ["10.42.0.0/16"]
}

variable "private_endpoint_subnet_address_prefixes" {
  type        = list(string)
  description = "Address prefixes for the subnet containing workload private endpoints."
  default     = ["10.42.0.0/24"]
}

variable "agent_subnet_address_prefixes" {
  type        = list(string)
  description = "Address prefixes for the delegated hosted Agent Service subnet."
  default     = ["10.42.1.0/24"]
}

variable "private_host_virtual_networks" {
  type = map(object({
    id             = string
    create_peering = optional(bool, true)
  }))
  description = "Existing private host VNets (short name => settings), such as a Path A host in docs/zero-to-first-reply.md. Each gets a link to every platform-owned private DNS zone and, unless create_peering = false (for a VNet already routed to the workload VNet, for example through a hub), two-way peering with the workload VNet. Address spaces must not overlap the workload VNet. Empty by default, so nothing changes. The Lab root reads the output to link its registry and Container Apps zones too."
  default     = {}
  nullable    = false

  validation {
    condition     = alltrue([for key in keys(var.private_host_virtual_networks) : can(regex("^[a-z0-9][a-z0-9-]{0,29}$", key))])
    error_message = "Each private_host_virtual_networks key must be 1 to 30 lowercase letters, digits or hyphens, starting with a letter or digit."
  }

  validation {
    condition = alltrue([
      for network in values(var.private_host_virtual_networks) :
      can(regex("(?i)^/subscriptions/[0-9a-f-]{36}/resourceGroups/[^/]+/providers/Microsoft\\.Network/virtualNetworks/[^/]+$", network.id))
    ])
    error_message = "Each private_host_virtual_networks id must be a virtual network resource ID (/subscriptions/<id>/resourceGroups/<rg>/providers/Microsoft.Network/virtualNetworks/<name>)."
  }
}

variable "enable_management_network" {
  type        = bool
  description = "Creates the shared private management network used by the Lab, even when the optional VM and APIM are disabled."
  default     = true
}

variable "enable_management_nat_gateway" {
  type        = bool
  description = "Creates the shared management NAT gateway and static outbound public IP without creating the optional Windows jumpbox VM or local administrator account. Intended for private workloads in the management VNet such as terraform/runner/. Requires the management network and explicit egress approval via approve_management_egress_public_ip = true (or approve_jumpbox_egress_public_ip = true)."
  default     = false

  validation {
    condition     = !var.enable_management_nat_gateway || var.enable_management_network || var.enable_jumpbox || var.enable_api_management
    error_message = "enable_management_nat_gateway requires the management virtual network to be enabled (enable_management_network = true, enable_jumpbox = true, or enable_api_management = true)."
  }
}

variable "approve_management_egress_public_ip" {
  type        = bool
  description = "Explicit approval for the static public IP address that provides outbound internet access through the shared management NAT gateway. No inbound public address is created. Required when enable_management_nat_gateway is true unless approve_jumpbox_egress_public_ip is already true."
  default     = false

  validation {
    condition     = !var.enable_management_nat_gateway || var.approve_management_egress_public_ip || var.approve_jumpbox_egress_public_ip
    error_message = "enable_management_nat_gateway creates a static public IP for outbound NAT egress. Set approve_management_egress_public_ip = true only after approving it."
  }
}

variable "enable_jumpbox" {
  type        = bool
  description = "Creates a private Windows jumpbox for administering private Foundry resources. It adds a static public IP for outbound access and a local administrator account, so approve_jumpbox_egress_public_ip = true and approve_jumpbox_admin_account = true are also required."
  default     = false

  validation {
    condition     = !var.enable_jumpbox || var.jumpbox_existing_os_disk != null || var.jumpbox_admin_secret != null
    error_message = "A new jumpbox requires a pinned jumpbox_admin_secret. Supply jumpbox_existing_os_disk only when adopting an existing VM."
  }
}

variable "approve_jumpbox_egress_public_ip" {
  type        = bool
  description = "Explicit approval for the static public IP address that gives the jumpbox outbound internet access through a NAT gateway. The VM has no inbound public address. Required when enable_jumpbox is true."
  default     = false

  validation {
    condition     = var.approve_jumpbox_egress_public_ip || !var.enable_jumpbox
    error_message = "enable_jumpbox creates a static public IP for outbound access. Set approve_jumpbox_egress_public_ip = true only after approving it."
  }
}

variable "approve_jumpbox_admin_account" {
  type        = bool
  description = "Explicit approval for the local Windows administrator account on the jumpbox. Required when enable_jumpbox is true."
  default     = false

  validation {
    condition     = var.approve_jumpbox_admin_account || !var.enable_jumpbox
    error_message = "enable_jumpbox creates a local administrator account on the VM. Set approve_jumpbox_admin_account = true only after approving it."
  }
}

variable "jumpbox_existing_os_disk" {
  type = object({
    id                   = string
    name                 = string
    storage_account_type = string
    size_gb              = optional(number, 127)
    create_option        = optional(string, "FromImage")
  })
  description = "Existing managed OS disk settings to preserve when adopting an existing VM; null for a new VM."
  default     = null

  validation {
    condition = var.jumpbox_existing_os_disk == null ? true : (
      can(regex("(?i)^/subscriptions/[^/]+/resourceGroups/[^/]+/providers/Microsoft.Compute/disks/[^/]+$", var.jumpbox_existing_os_disk.id)) &&
      endswith(lower(var.jumpbox_existing_os_disk.id), "/${lower(var.jumpbox_existing_os_disk.name)}") &&
      contains(["Standard_LRS", "StandardSSD_LRS", "Premium_LRS", "StandardSSD_ZRS", "Premium_ZRS"], var.jumpbox_existing_os_disk.storage_account_type) &&
      contains(["FromImage", "Attach"], var.jumpbox_existing_os_disk.create_option) &&
      var.jumpbox_existing_os_disk.size_gb > 0
    )
    error_message = "jumpbox_existing_os_disk must specify a managed disk ID matching its name, a supported storage type, and a positive size."
  }
}

variable "jumpbox_admin_secret" {
  type = object({
    key_vault_id = string
    name         = string
    version      = string
  })
  description = "Pre-provisioned Key Vault password reference with a pinned version. Required for a new VM; null preserves an adopted VM's credentials. No secret values belong here."
  default     = null

  validation {
    condition = var.jumpbox_admin_secret == null ? true : (
      can(regex("(?i)^/subscriptions/[^/]+/resourceGroups/[^/]+/providers/Microsoft.KeyVault/vaults/[^/]+$", var.jumpbox_admin_secret.key_vault_id)) &&
      can(regex("^[A-Za-z0-9-]{1,127}$", var.jumpbox_admin_secret.name)) &&
      can(regex("^[a-fA-F0-9]{32}$", var.jumpbox_admin_secret.version))
    )
    error_message = "jumpbox_admin_secret requires a vault resource ID, valid secret name, and pinned 32-character version."
  }
}

variable "jumpbox_subnet_address_prefixes" {
  type        = list(string)
  description = "Address prefixes for the private jumpbox subnet."
  default     = ["10.43.0.0/24"]
}

variable "jumpbox_location" {
  type        = string
  description = "Azure region for the shared management VNet (including optional jumpbox, management NAT gateway, and runner subnet). Defaults to westus3 for single-region deployments, and can differ from the workload region when VM capacity is unavailable."
  default     = "westus3"

  validation {
    condition     = contains(["westus3", "northcentralus", "southcentralus", "westus"], var.jumpbox_location)
    error_message = "jumpbox_location must be one of the configured management regions."
  }
}

variable "jumpbox_virtual_network_address_space" {
  type        = list(string)
  description = "Address space for the jumpbox management virtual network."
  default     = ["10.43.0.0/16"]
}

variable "jumpbox_admin_username" {
  type        = string
  description = "Local administrator username for the Windows jumpbox."
  default     = "azureadmin"

  validation {
    condition     = can(regex("^[A-Za-z][A-Za-z0-9._-]{0,19}$", var.jumpbox_admin_username))
    error_message = "jumpbox_admin_username must start with a letter and contain at most 20 letters, numbers, periods, underscores, or hyphens."
  }
}

variable "jumpbox_vm_size" {
  type        = string
  description = "Azure VM size for the Windows jumpbox."
  default     = "Standard_B2s"
}

variable "jumpbox_image_version" {
  type        = string
  description = "Version of the Windows Server 2025 Datacenter Azure Edition image for a jumpbox built FromImage: latest, or an exact version such as 26100.2894.250113. The default keeps today's behavior. To pin, set it to the VM's current exactVersion (az vm show --query storageProfile.imageReference.exactVersion) and review a plan first, because Azure can reject or replace a VM whose image reference changes. Ignored when jumpbox_existing_os_disk.create_option is Attach, which omits the image."
  default     = "latest"

  validation {
    condition     = var.jumpbox_image_version == "latest" || can(regex("^[0-9]+\\.[0-9]+\\.[0-9]+$", var.jumpbox_image_version))
    error_message = "jumpbox_image_version must be latest or an exact version such as 26100.2894.250113."
  }
}

variable "jumpbox_auto_shutdown" {
  type = object({
    time     = optional(string, "0300")
    timezone = optional(string, "UTC")
  })
  description = "Daily shutdown that deallocates a forgotten jumpbox to stop compute charges. time is 24-hour HHmm in the Windows time zone ID given by timezone. The default is 03:00 UTC, which is late evening across the United States. Set to null to disable."
  default     = {}

  validation {
    condition     = var.jumpbox_auto_shutdown == null ? true : can(regex("^([01][0-9]|2[0-3])[0-5][0-9]$", var.jumpbox_auto_shutdown.time)) && length(trimspace(var.jumpbox_auto_shutdown.timezone)) > 0
    error_message = "jumpbox_auto_shutdown.time must be 24-hour HHmm, such as 0300, and timezone must be a Windows time zone ID, such as UTC or Pacific Standard Time."
  }
}

variable "enable_api_management" {
  type        = bool
  description = "Creates a Standard v2 API Management gateway for governed client access to agent APIs. The gateway and its management plane are publicly reachable, so approve_public_api_management = true is also required."
  default     = false
}

variable "approve_public_api_management" {
  type        = bool
  description = "Explicit approval for a publicly reachable API Management gateway (External network mode, public management plane). Required when enable_api_management is true."
  default     = false

  validation {
    condition     = var.approve_public_api_management || !var.enable_api_management
    error_message = "enable_api_management creates a publicly reachable gateway. Set approve_public_api_management = true only after approving public exposure."
  }
}

variable "api_management_location" {
  type        = string
  description = "Azure region for API Management and its virtual network integration subnet. Defaults to westus3 for single-region deployments and must equal jumpbox_location when API Management is enabled."
  default     = "westus3"

  validation {
    condition     = contains(["westus3", "northcentralus", "southcentralus", "westus"], var.api_management_location)
    error_message = "api_management_location must be one of the configured management regions."
  }
}

variable "api_management_subnet_address_prefixes" {
  type        = list(string)
  description = "Address prefixes for the dedicated API Management virtual network integration subnet."
  default     = ["10.43.1.0/24"]
}

variable "api_management_publisher_email" {
  type        = string
  description = "Publisher email, required only when API Management is enabled."
  default     = null

  validation {
    condition     = var.api_management_publisher_email == null ? !var.enable_api_management : can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", var.api_management_publisher_email))
    error_message = "api_management_publisher_email must be a valid email address when supplied and is required when API Management is enabled."
  }
}

variable "api_management_publisher_name" {
  type        = string
  description = "Name shown as the API Management service publisher."
  default     = "Foundry Agent Accelerator"
}

variable "api_management_sku_name" {
  type        = string
  description = "API Management v2 SKU name and capacity unit (StandardV2_1..StandardV2_10 or PremiumV2_1..PremiumV2_10). Standard v2 is the minimum tier because outbound VNet integration to private-endpoint Foundry requires Standard v2 or Premium v2 (Basic v2 does not support VNet integration)."
  default     = "StandardV2_1"
  nullable    = false

  validation {
    condition     = can(regex("^(StandardV2|PremiumV2)_([1-9]|10)$", var.api_management_sku_name))
    error_message = "api_management_sku_name must be a VNet-capable API Management v2 SKU matching ^(StandardV2|PremiumV2)_([1-9]|10)$ (for example StandardV2_1 or PremiumV2_1). BasicV2 does not support outbound VNet integration."
  }
}

check "api_management_management_network" {
  assert {
    condition     = !var.enable_api_management || var.api_management_location == var.jumpbox_location
    error_message = "api_management_location must equal jumpbox_location, which selects the shared management VNet region. The admin VM can remain disabled."
  }
}

variable "review_api" {
  type = object({
    audience                  = string
    allowed_caller_object_ids = set(string)
    allowed_client_app_ids    = set(string)
    agent_name                = optional(string, "customer-support-escalation-agent")
    tokens_per_minute         = optional(number, null)
    emit_token_metrics        = optional(bool, true)
    enable_streaming          = optional(bool, false)
  })
  description = "Opt-in agent API authorization and AI Gateway token governance. Use a dedicated Entra API audience and explicit principal and client application allowlists. Null leaves the API unpublished."
  default     = null

  validation {
    condition     = var.review_api == null ? true : var.enable_api_management
    error_message = "review_api requires enable_api_management = true."
  }

  validation {
    condition     = var.review_api == null ? true : can(regex("^[A-Za-z_][A-Za-z0-9_-]{0,63}$", var.review_api.agent_name))
    error_message = "review_api requires a valid named agent, not a URL or path."
  }

  validation {
    condition = var.review_api == null ? true : (
      can(regex("^(api://)?[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$", var.review_api.audience)) &&
      length(var.review_api.allowed_caller_object_ids) > 0 &&
      length(var.review_api.allowed_client_app_ids) > 0 &&
      alltrue([for id in setunion(var.review_api.allowed_caller_object_ids, var.review_api.allowed_client_app_ids) : can(regex("^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$", id))])
    )
    error_message = "review_api requires a GUID or api://GUID audience and nonempty GUID-only caller object ID and client application ID allowlists."
  }

  validation {
    condition = var.review_api == null || var.review_api.tokens_per_minute == null ? true : (
      var.review_api.tokens_per_minute >= 1000 &&
      var.review_api.tokens_per_minute <= 10000000 &&
      floor(var.review_api.tokens_per_minute) == var.review_api.tokens_per_minute
    )
    error_message = "review_api.tokens_per_minute must be null or a whole number between 1000 and 10000000."
  }
}

variable "ai_gateway" {
  type = object({
    audience                      = string
    allowed_caller_object_ids     = set(string)
    allowed_client_app_ids        = set(string)
    tokens_per_minute             = optional(number, 60000)
    requests_per_minute           = optional(number, 30)
    mcp_calls_per_minute          = optional(number, 60)
    secondary_openai_endpoints    = optional(list(string), [])
    content_safety_endpoint       = optional(string, null)
    content_safety_resource_id    = optional(string, null)
    content_safety_threshold      = optional(number, 4)
    mcp_backend_url               = optional(string, null)
    mcp_backend_token_secret_id   = optional(string, null)
    enable_streaming              = optional(bool, false)
    circuit_breaker_failure_count = optional(number, 3)
    circuit_breaker_trip_duration = optional(string, "PT1M")
  })
  description = "Opt-in Azure API Management AI Gateway governance for Foundry model endpoints and the private MCP tool plane. Enforces Entra JWT allowlists, token limits, token metrics, backend circuit breaking with optional failover pool, optional Azure AI Content Safety, and MCP rate limiting. Null leaves AI Gateway APIs unpublished."
  default     = null

  validation {
    condition     = var.ai_gateway == null ? true : var.enable_api_management
    error_message = "ai_gateway requires enable_api_management = true."
  }

  validation {
    condition = var.ai_gateway == null ? true : (
      can(regex("^(api://)?[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$", var.ai_gateway.audience)) &&
      length(var.ai_gateway.allowed_caller_object_ids) > 0 &&
      length(var.ai_gateway.allowed_client_app_ids) > 0 &&
      alltrue([for id in setunion(var.ai_gateway.allowed_caller_object_ids, var.ai_gateway.allowed_client_app_ids) : can(regex("^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$", id))])
    )
    error_message = "ai_gateway requires a GUID or api://GUID audience and nonempty GUID-only caller object ID and client application ID allowlists."
  }

  validation {
    condition = var.ai_gateway == null ? true : (
      var.ai_gateway.tokens_per_minute >= 1000 &&
      var.ai_gateway.tokens_per_minute <= 10000000 &&
      floor(var.ai_gateway.tokens_per_minute) == var.ai_gateway.tokens_per_minute &&
      var.ai_gateway.requests_per_minute >= 1 &&
      var.ai_gateway.requests_per_minute <= 10000 &&
      floor(var.ai_gateway.requests_per_minute) == var.ai_gateway.requests_per_minute &&
      var.ai_gateway.mcp_calls_per_minute >= 1 &&
      var.ai_gateway.mcp_calls_per_minute <= 10000 &&
      floor(var.ai_gateway.mcp_calls_per_minute) == var.ai_gateway.mcp_calls_per_minute
    )
    error_message = "ai_gateway rate limits must be whole numbers (tokens_per_minute 1000..10000000, requests_per_minute and mcp_calls_per_minute 1..10000)."
  }

  validation {
    condition = var.ai_gateway == null ? true : (
      length(var.ai_gateway.secondary_openai_endpoints) <= 4 &&
      alltrue([for url in var.ai_gateway.secondary_openai_endpoints : can(regex("^https://[A-Za-z0-9][A-Za-z0-9-]{1,62}\\.(services\\.ai|openai|cognitiveservices)\\.azure\\.com/openai$", url))])
    )
    error_message = "ai_gateway.secondary_openai_endpoints supports up to 4 HTTPS Azure Foundry/OpenAI /openai base URLs."
  }

  validation {
    condition = var.ai_gateway == null ? true : (
      (var.ai_gateway.content_safety_endpoint == null) == (var.ai_gateway.content_safety_resource_id == null) &&
      (var.ai_gateway.content_safety_endpoint == null || can(regex("^https://[A-Za-z0-9][A-Za-z0-9-]{1,62}\\.cognitiveservices\\.azure\\.com$", var.ai_gateway.content_safety_endpoint))) &&
      (var.ai_gateway.content_safety_resource_id == null || can(regex("^/subscriptions/[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}/resourceGroups/[A-Za-z0-9._()-]+/providers/Microsoft\\.CognitiveServices/accounts/[A-Za-z0-9][A-Za-z0-9-]{1,62}$", var.ai_gateway.content_safety_resource_id))) &&
      var.ai_gateway.content_safety_threshold >= 0 &&
      var.ai_gateway.content_safety_threshold <= 6 &&
      floor(var.ai_gateway.content_safety_threshold) == var.ai_gateway.content_safety_threshold
    )
    error_message = "ai_gateway.content_safety_endpoint and content_safety_resource_id must both be null or both be valid Azure AI Content Safety values, and content_safety_threshold must be an integer 0..6."
  }

  validation {
    condition = var.ai_gateway == null ? true : (
      (var.ai_gateway.mcp_backend_url == null || can(regex("^https://[A-Za-z0-9][A-Za-z0-9.-]{1,252}/api/mcp$", var.ai_gateway.mcp_backend_url))) &&
      (var.ai_gateway.mcp_backend_token_secret_id == null || (
        var.ai_gateway.mcp_backend_url != null &&
        can(regex("^https://[A-Za-z0-9-]{3,24}\\.vault\\.azure\\.net/secrets/[A-Za-z0-9-]+(/[A-Za-z0-9]+)?$", var.ai_gateway.mcp_backend_token_secret_id))
      ))
    )
    error_message = "ai_gateway.mcp_backend_url must be null or an HTTPS /api/mcp endpoint URL, and mcp_backend_token_secret_id (when set) requires mcp_backend_url and must be an Azure Key Vault secret URL."
  }

  validation {
    condition = var.ai_gateway == null ? true : (
      var.ai_gateway.circuit_breaker_failure_count >= 1 &&
      var.ai_gateway.circuit_breaker_failure_count <= 20 &&
      floor(var.ai_gateway.circuit_breaker_failure_count) == var.ai_gateway.circuit_breaker_failure_count &&
      can(regex("^PT([1-9]|[1-5][0-9])(S|M)$", var.ai_gateway.circuit_breaker_trip_duration))
    )
    error_message = "ai_gateway circuit breaker requires failure_count 1..20 and trip_duration matching PT<1-59><S|M> (for example PT1M)."
  }
}

variable "coordinator_agent_access" {
  type = object({
    principal_id      = string
    specialist_agents = optional(set(string), ["finance-contract-control-agent", "document-intake-prompt-agent"])
  })
  description = "Opt-in Foundry Agent Consumer grants that let an orchestrator call listed downstream hosted or prompt agents. Set principal_id to the calling agent's instance_identity.principal_id, which the hosted-agent deployer prints. Null creates no grants."
  default     = null

  validation {
    condition     = var.coordinator_agent_access == null ? true : can(regex("^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$", var.coordinator_agent_access.principal_id))
    error_message = "coordinator_agent_access.principal_id must be a principal GUID, not an application or client ID."
  }

  validation {
    condition = var.coordinator_agent_access == null ? true : (
      length(var.coordinator_agent_access.specialist_agents) > 0 &&
      alltrue([for name in var.coordinator_agent_access.specialist_agents : can(regex("^[A-Za-z_][A-Za-z0-9_-]{0,63}$", name))])
    )
    error_message = "coordinator_agent_access.specialist_agents must list at least one valid agent name, not a URL or path."
  }
}

variable "knowledge_search_access" {
  type = object({
    principal_id = string
    index_name   = optional(string, "lab-sample-policy-guidance")
  })
  description = "Opt-in Search Index Data Reader grant for the knowledge-search pilot (#143). Set principal_id to the hosted agent's instance_identity.principal_id, which the hosted-agent deployer prints. The grant covers the one index named by index_name on the Agent Service Search service, not the service. Null creates no grant. The index itself isn't managed here; create it before applying this grant."
  default     = null

  validation {
    condition     = var.knowledge_search_access == null ? true : can(regex("^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$", var.knowledge_search_access.principal_id))
    error_message = "knowledge_search_access.principal_id must be a principal GUID, not an application or client ID."
  }

  validation {
    condition     = var.knowledge_search_access == null ? true : can(regex("^[a-z0-9][a-z0-9-]{0,127}$", var.knowledge_search_access.index_name))
    error_message = "knowledge_search_access.index_name must be a Search index name: lowercase letters, digits and dashes, starting with a letter or digit."
  }

  validation {
    condition     = var.knowledge_search_access == null ? true : var.enable_agent_service
    error_message = "knowledge_search_access needs enable_agent_service = true, because the Search service it scopes to comes with the Agent Service."
  }
}

variable "model_deployment" {
  type = object({
    deployment_name = string
    format          = string
    name            = string
    version         = string
    sku_name        = string
    capacity        = number
  })
  description = "Optional fixed primary Foundry model deployment. Null by default so the platform deploys Model Router only; set only when intentionally pinning a standalone model deployment."
  default     = null

  validation {
    condition     = var.model_deployment == null ? true : var.model_deployment.capacity > 0
    error_message = "Model capacity must be greater than zero."
  }
}

variable "additional_model_deployments" {
  type = map(object({
    format   = optional(string, "OpenAI")
    name     = string
    version  = string
    sku_name = optional(string, "GlobalStandard")
    capacity = number
  }))
  description = "Extra Foundry model deployments, keyed by deployment name. Agents created in the Lab can use a different one for each kind of work. Confirm regional availability and quota before applying."
  default     = {}

  validation {
    condition = alltrue([
      for name, deployment in var.additional_model_deployments :
      can(regex("^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$", name)) && (var.model_deployment == null || name != var.model_deployment.deployment_name) && deployment.capacity > 0
    ])
    error_message = "Key each extra deployment by a unique deployment name other than the primary one, and give it capacity greater than zero."
  }
}

variable "model_router_deployment" {
  type = object({
    deployment_name = optional(string, "model-router")
    sku_name        = optional(string, "GlobalStandard")
    capacity        = optional(number, 250)
    routing_mode    = optional(string, "balanced")
    router_version  = optional(string, "2025-11-18")
    models = list(object({
      format  = string
      name    = string
      version = string
    }))
  })
  description = "Model Router deployment used by default (non-Preview GA/supported models within <= $2 input / <= $10 output per 1M tokens in westus3). Set null only to disable it; Azure must return the requested settings before the deployment is considered verified."
  default = {
    deployment_name = "model-router"
    sku_name        = "GlobalStandard"
    capacity        = 250
    routing_mode    = "balanced"
    models = [
      { format = "OpenAI", name = "gpt-4o-mini", version = "2024-07-18" },
      { format = "OpenAI", name = "gpt-4.1-nano", version = "2025-04-14" },
      { format = "OpenAI", name = "gpt-4.1-mini", version = "2025-04-14" },
      { format = "OpenAI", name = "gpt-4.1", version = "2025-04-14" },
      { format = "OpenAI", name = "gpt-5-mini", version = "2025-08-07" },
      { format = "OpenAI", name = "gpt-5.1", version = "2025-11-13" },
      { format = "OpenAI", name = "gpt-5.4-nano", version = "2026-03-17" },
      { format = "OpenAI", name = "gpt-5.4-mini", version = "2026-03-17" },
      { format = "OpenAI", name = "gpt-5.6-luna", version = "2026-07-09" },
      { format = "OpenAI", name = "gpt-6-luna", version = "2026-09-22" },
      { format = "OpenAI", name = "gpt-6-sol", version = "2026-09-22" },
      { format = "OpenAI", name = "gpt-6.1-sol", version = "2026-09-29" },
      { format = "OpenAI", name = "gpt-6.1-terra", version = "2026-10-26" },
      { format = "OpenAI-OSS", name = "gpt-oss-120b", version = "1" },
      { format = "Meta", name = "Llama-4-Maverick-17B-128E-Instruct-FP8", version = "1" },
      { format = "DeepSeek", name = "DeepSeek-V3.2", version = "1" },
      { format = "xAI", name = "grok-4-1-fast-reasoning", version = "1" },
    ]
  }

  validation {
    condition     = var.model_router_deployment != null || var.model_deployment != null || length(var.additional_model_deployments) > 0
    error_message = "Configure model_router_deployment, model_deployment, or additional_model_deployments so at least one Foundry model deployment exists."
  }
}

variable "model_router_triage_deployment" {
  type = object({
    deployment_name = optional(string, "model-router-triage")
    sku_name        = optional(string, "GlobalStandard")
    capacity        = optional(number, 10)
    routing_mode    = optional(string, "cost")
    router_version  = optional(string, "2025-11-18")
    models = optional(list(object({
      format  = string
      name    = string
      version = string
      })), [
      { format = "OpenAI", name = "gpt-4.1-nano", version = "2025-04-14" },
      { format = "OpenAI", name = "gpt-5-mini", version = "2025-08-07" },
      { format = "OpenAI", name = "gpt-5.4-nano", version = "2026-03-17" },
      { format = "OpenAI", name = "gpt-5.4-mini", version = "2026-03-17" },
      { format = "OpenAI", name = "gpt-5.6-luna", version = "2026-07-09" },
      { format = "OpenAI", name = "gpt-6-luna", version = "2026-09-22" },
    ])
  })
  description = "Optional opt-in cost-mode Model Router deployment dedicated to fast intent triage in the Lab. Null by default so existing environments remain unchanged until explicitly enabled."
  default     = null

  validation {
    condition = var.model_router_triage_deployment == null ? true : (
      (var.model_deployment == null || lower(var.model_router_triage_deployment.deployment_name) != lower(var.model_deployment.deployment_name)) &&
      (var.model_router_deployment == null || lower(var.model_router_triage_deployment.deployment_name) != lower(var.model_router_deployment.deployment_name)) &&
      !contains([for name in keys(var.additional_model_deployments) : lower(name)], lower(var.model_router_triage_deployment.deployment_name))
    )
    error_message = "model_router_triage_deployment.deployment_name must be case-insensitively distinct from model_deployment, additional_model_deployments, and model_router_deployment."
  }
}

variable "enable_agent_service" {
  type        = bool
  description = "Creates the Agent Service capability host and its development supporting resources."
  default     = true
}

variable "ai_search_sku" {
  type        = string
  description = "Tier for the Agent Service AI Search service: basic or standard. Azure can't change the tier of an existing service in place, so changing this replaces the service and any search indexes in it."
  default     = "standard"

  validation {
    condition     = contains(["basic", "standard"], var.ai_search_sku)
    error_message = "Use basic or standard for the AI Search tier."
  }
}

variable "ai_search_replica_count" {
  type        = number
  description = "Replicas for the Agent Service AI Search service. Each replica is billed as a full search unit. One replica has no availability SLA; use two for a read SLA or three for a read-write SLA. The basic tier allows up to 3 replicas."
  default     = 1

  validation {
    condition     = var.ai_search_replica_count >= 1 && var.ai_search_replica_count <= (var.ai_search_sku == "basic" ? 3 : 12) && floor(var.ai_search_replica_count) == var.ai_search_replica_count
    error_message = "Use a whole number of AI Search replicas from 1 to 12, or from 1 to 3 on the basic tier."
  }
}

variable "log_analytics_daily_quota_gb" {
  type        = number
  description = "Daily ingestion cap for the platform Log Analytics workspace, in GB per day. -1 means no cap and keeps an existing deployment unchanged. Fresh installs written by scripts/prepare-fresh-install.ps1 use 1. When the cap is reached, Azure stops ingesting most log tables until the next daily reset, so diagnostics go dark for the rest of that day. Azure's smallest cap is 0.023 GB."
  default     = -1
  nullable    = false

  validation {
    condition     = var.log_analytics_daily_quota_gb == -1 || var.log_analytics_daily_quota_gb >= 0.023
    error_message = "Use -1 for no cap, or a daily cap of at least 0.023 GB."
  }
}

variable "enable_jumpbox_subnet_nsg" {
  type        = bool
  description = "Creates a network security group for snet-jumpbox and attaches it. Allows RDP only from the management VNet and the Azure platform address that Azure Bastion Developer uses, and denies inbound from the internet and other sources on the remote-management ports. Default false keeps an existing deployment unchanged; fresh installs written by scripts/prepare-fresh-install.ps1 use true. Needs the management network."
  default     = false
  nullable    = false
}

variable "enable_private_endpoints_subnet_nsg" {
  type        = bool
  description = "Creates a network security group for snet-private-endpoints, attaches it, and turns on network security group rules for private endpoints in that subnet. Allows TCP from the virtual networks only and denies everything else inbound. Default false keeps an existing deployment unchanged; fresh installs written by scripts/prepare-fresh-install.ps1 use true."
  default     = false
  nullable    = false
}

variable "enable_agent_services_subnet_nsg" {
  type        = bool
  description = "Creates a network security group for the delegated snet-agent-services subnet and attaches it. It only adds an explicit deny for inbound from the internet; outbound stays at the Azure defaults because Foundry Agent Service needs outbound dependencies that are not safe to restrict here. Default false keeps an existing deployment unchanged; fresh installs written by scripts/prepare-fresh-install.ps1 use true."
  default     = false
  nullable    = false
}

variable "egress_firewall_mode" {
  type        = string
  description = "Outbound (egress) control for the agent subnet and, through the egress_route_table_id output, the Lab subnet. none (default) keeps Azure's default internet access. create builds an Azure Firewall with a deny-by-default policy in the workload virtual network and routes 0.0.0.0/0 through it; it needs approve_egress_firewall_public_ip = true. existing routes 0.0.0.0/0 to a firewall you already run, set in egress_firewall_private_ip. See docs/agent-security.md."
  default     = "none"
  nullable    = false

  validation {
    condition     = contains(["none", "create", "existing"], var.egress_firewall_mode)
    error_message = "egress_firewall_mode must be none, create or existing."
  }
}

variable "egress_firewall_sku_tier" {
  type        = string
  description = "Azure Firewall tier for egress_firewall_mode = create: Standard (default, about $913 a month plus data), Basic (about $296 a month plus data, for dev and small setups) or Premium. Standard and Premium switch in place; moving to or from Basic rebuilds the firewall with 10 to 20 minutes of outbound outage, so pick Basic at install time."
  default     = "Standard"
  nullable    = false

  validation {
    condition     = contains(["Basic", "Standard", "Premium"], var.egress_firewall_sku_tier)
    error_message = "egress_firewall_sku_tier must be Basic, Standard or Premium."
  }
}

variable "approve_egress_firewall_public_ip" {
  type        = bool
  description = "Explicit approval for the static public IP addresses Azure Firewall uses for outbound traffic (one for Standard and Premium, two for Basic). No inbound rule is created. Required when egress_firewall_mode = create."
  default     = false
  nullable    = false

  validation {
    condition     = var.egress_firewall_mode != "create" || var.approve_egress_firewall_public_ip
    error_message = "egress_firewall_mode = create adds Azure Firewall public IP addresses for outbound traffic. Set approve_egress_firewall_public_ip = true only after approving them."
  }
}

variable "egress_firewall_subnet_address_prefixes" {
  type        = list(string)
  description = "Address prefix for AzureFirewallSubnet (/26 or larger) inside virtual_network_address_space."
  default     = ["10.42.3.0/26"]
}

variable "egress_firewall_management_subnet_address_prefixes" {
  type        = list(string)
  description = "Address prefix for AzureFirewallManagementSubnet (/26 or larger), used only by the Basic tier."
  default     = ["10.42.3.64/26"]
}

variable "egress_firewall_private_ip" {
  type        = string
  description = "Private IP address of your own firewall, such as a hub firewall, for egress_firewall_mode = existing. Allow the egress_firewall_required_fqdns output on that firewall."
  default     = null

  validation {
    condition     = var.egress_firewall_mode != "existing" || var.egress_firewall_private_ip != null
    error_message = "Set egress_firewall_private_ip when egress_firewall_mode = existing."
  }
}

variable "egress_firewall_allowed_fqdns" {
  type        = list(string)
  description = "Extra HTTPS destinations agents or the Lab may reach through the firewall, such as your own APIs or MCP servers that aren't behind a private endpoint. Wildcards like *.contoso.com are allowed. Everything else is denied and logged."
  default     = []
  nullable    = false
}

variable "enable_platform_alerts" {
  type        = bool
  description = "Creates an action group and Azure Monitor metric alerts on the Foundry account for high model latency and for 429 (rate limited) responses. Needs alert_email_address. Default false keeps an existing deployment unchanged. Not enabled by the fresh-install tooling because it needs a real email address."
  default     = false
  nullable    = false

  validation {
    condition     = !var.enable_platform_alerts || var.alert_email_address != null
    error_message = "Set alert_email_address when enable_platform_alerts is true."
  }
}

variable "alert_email_address" {
  type        = string
  description = "Email address that receives the platform alerts. No default. Keep the real address in an ignored tfvars file, not in the repository."
  default     = null

  validation {
    condition     = var.alert_email_address == null || can(regex("^[^\\s@]+@[^\\s@]+\\.[^\\s@]+$", var.alert_email_address))
    error_message = "alert_email_address must be null or an email address without whitespace."
  }
}

variable "model_latency_alert_threshold_ms" {
  type        = number
  description = "Average time to last byte, in milliseconds, over 15 minutes that raises the model latency alert. The metric grows with answer length, so the default is generous. Tune it after you see your normal values in Metrics explorer."
  default     = 30000

  validation {
    condition     = var.model_latency_alert_threshold_ms > 0
    error_message = "model_latency_alert_threshold_ms must be greater than zero."
  }
}

variable "model_throttling_alert_threshold" {
  type        = number
  description = "Number of 429 (rate limited) model responses in 5 minutes that raises the throttling alert."
  default     = 5

  validation {
    condition     = var.model_throttling_alert_threshold >= 1 && floor(var.model_throttling_alert_threshold) == var.model_throttling_alert_threshold
    error_message = "model_throttling_alert_threshold must be a whole number of at least 1."
  }
}

variable "platform_monthly_budget" {
  type = object({
    amount     = number
    start_date = string
  })
  description = "Optional monthly Cost Management budget on the platform resource group. Null creates no budget. Needs enable_platform_alerts, because it notifies the alert action group. The amount is in the billing currency, and start_date is the first day of a month such as 2026-06-01T00:00:00Z. Azure budgets are monthly, quarterly, or yearly, not daily. The Lab has its own lab_budget on the same resource group, so set only one of the two."
  default     = null

  validation {
    condition     = var.platform_monthly_budget == null || try(var.platform_monthly_budget.amount > 0 && var.platform_monthly_budget.amount <= 1000000, false)
    error_message = "Set a budget amount greater than zero and no more than 1,000,000."
  }

  validation {
    condition     = var.platform_monthly_budget == null || can(regex("^[0-9]{4}-(0[1-9]|1[0-2])-01T00:00:00Z$", var.platform_monthly_budget.start_date))
    error_message = "Start the budget on the first day of a month, for example 2026-06-01T00:00:00Z."
  }

  validation {
    condition     = var.platform_monthly_budget == null || var.enable_platform_alerts
    error_message = "platform_monthly_budget needs enable_platform_alerts = true."
  }
}

variable "enable_telemetry" {
  type        = bool
  description = "Enables Azure Verified Modules (AVM) telemetry. Upstream AVM modules emit telemetry via subscription-scope Microsoft.Resources/deployments resources, which require subscription-scope deployment write and delete permissions when true. Off by default so applies, including from the runner identity, need only resource-group scope. Turning it off on an install that had it on plans a one-time destroy of the old telemetry deployment records."
  default     = false
  nullable    = false
}

variable "tags" {
  type        = map(string)
  description = "Additional tags to merge with the required workload tags."
  default     = {}
}
