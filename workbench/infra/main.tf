terraform {
  required_version = "~> 1.16.4"
  required_providers {
    azapi = {
      source  = "Azure/azapi"
      version = "~> 2.12.0"
    }
    azurerm = {
      source  = "hashicorp/azurerm"
      version = ">= 4.81.0, < 5.0.0"
    }
  }
}

provider "azapi" {
  subscription_id = var.subscription_id
}

provider "azurerm" {
  features {}
  subscription_id = var.subscription_id
}

variable "subscription_id" {
  type        = string
  description = "ID of the Azure subscription that holds the platform resources and receives the Lab."
}
variable "resource_group_name" {
  type        = string
  default     = null
  description = "Existing resource group that holds the Lab resources. Null reads it from the platform state (platform_state)."
}
variable "workload_vnet_name" {
  type        = string
  default     = null
  description = "Existing workload virtual network. The Lab subnet and the registry private endpoint go here. Null reads it from the platform state."
}
variable "management_vnet_name" {
  type        = string
  default     = null
  description = "Existing management virtual network, linked to the registry private DNS zone so the jumpbox can reach the registry. Null reads it from the platform state."
}
variable "private_host_virtual_network_ids" {
  type        = map(string)
  default     = null
  description = "Existing private host VNets (short name => resource ID) to link to the registry and Container Apps private DNS zones, so a Path A host resolves them. Null reads the platform's private_host_virtual_network_ids output (empty when the platform state is unset or older). Network reachability comes from the platform's private_host_virtual_networks peering."
  validation {
    condition = var.private_host_virtual_network_ids == null || alltrue([
      for key, id in var.private_host_virtual_network_ids :
      can(regex("^[a-z0-9][a-z0-9-]{0,29}$", key)) &&
      can(regex("(?i)^/subscriptions/[0-9a-f-]{36}/resourceGroups/[^/]+/providers/Microsoft\\.Network/virtualNetworks/[^/]+$", id))
    ])
    error_message = "Each private_host_virtual_network_ids key must be 1 to 30 lowercase letters, digits or hyphens, and each value a virtual network resource ID."
  }
}
variable "foundry_account_name" {
  type        = string
  default     = null
  description = "Name of the existing Foundry account. The Lab calls its project endpoint. Null reads it from the platform state."
}
variable "foundry_project_name" {
  type        = string
  default     = null
  description = "Name of the existing Foundry project. The Lab identity gets Foundry User on it. Null reads it from the platform state."
}
variable "registry_name" {
  type        = string
  description = "Name of the container registry to create. It must be globally unique."
}
variable "private_registry_enabled" {
  type        = bool
  default     = true
  description = "Reaches the registry through a private endpoint and private DNS zone, which needs the Premium tier. The default is true. When false, the registry is Basic with no private endpoint."
}
variable "registry_public_network_access_enabled" {
  type        = bool
  default     = false
  description = "Whether the registry accepts connections from public networks. The default is false: only the private endpoint can reach it. Setting it to true exposes the registry's public endpoint to the internet. Sign-in is still required and the admin user stays off. Don't set it to true without the environment owner's approval."
}
variable "visible_agents" {
  type        = list(string)
  default     = ["customer-support-escalation", "finance-contract-control", "document-intake", "purchasing-order-assistant"]
  description = "IDs of the agents from agents.json that the Lab shows to visitors."
  validation {
    condition     = length(var.visible_agents) > 0 && alltrue([for agent in var.visible_agents : contains([for configured in jsondecode(file("${path.module}/../agents.json")) : configured.id], agent)])
    error_message = "Select at least one configured workbench agent ID."
  }
}
variable "default_agent" {
  type        = string
  default     = null
  description = "Visible agent ID to prefer when Auto-Route is unavailable. Null selects the first entry in visible_agents. Chat skips disabled agents."
  validation {
    condition     = var.default_agent == null ? true : contains(var.visible_agents, var.default_agent)
    error_message = "The default agent must be visible in the workbench."
  }
}
variable "workspace_title" {
  type        = string
  default     = "Foundry Agent Lab"
  description = "Title the Lab shows for itself. One to 80 printable characters."
  validation {
    condition     = length(trimspace(var.workspace_title)) > 0 && length(var.workspace_title) <= 80 && !can(regex("[[:cntrl:]]", var.workspace_title))
    error_message = "Use a workspace title of one to 80 printable characters."
  }
}
variable "agent_creation_enabled" {
  type        = bool
  default     = false
  description = "Opt in to operator-confirmed Foundry hosted-agent publication from built-in templates."
}
variable "private_presenter_mode" {
  type        = bool
  default     = false
  description = "Explicitly allow anyone with private Lab access to create, resume and delete shared agents without an operator key. Cost confirmation and limits still apply. Not end-user authentication."
}
variable "unfinished_agents_enabled" {
  type        = bool
  default     = false
  description = "Offer library agents that are not yet featured or signed off. Off by default so first-time users only see agents that work well."
}
variable "agent_creation_model" {
  type        = string
  default     = null
  description = "Optional model override for newly created agents without an entry in agent_creation_models. Null uses the platform Model Router output when platform_state is configured, or assumes model-router. An empty string leaves the model unconfigured and requires agent_creation_enabled = false. Set a fixed model when Router is explicitly disabled and platform_state is unavailable."
  validation {
    condition     = var.agent_creation_model == null ? true : var.agent_creation_model == "" || can(regex("^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$", var.agent_creation_model))
    error_message = "Use an existing model deployment name, an empty string, or null."
  }
}
variable "triage_model" {
  type        = string
  default     = null
  description = "Optional model deployment used by the Lab's Auto-route intent classifier. Null uses the platform model_router_triage_deployment_name output when available; leaving both unset falls back to agent_creation_model at runtime. An empty string explicitly omits WORKBENCH_TRIAGE_MODEL."
  validation {
    condition     = var.triage_model == null ? true : var.triage_model == "" || can(regex("^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$", var.triage_model))
    error_message = "Use an existing model deployment name, an empty string, or null."
  }
}
variable "agent_creation_models" {
  type        = map(string)
  default     = {}
  description = "Optional existing model deployment for each kind of work a template does: reasoning, extraction, or tool_calling. The Lab picks one from the template; unlisted kinds use agent_creation_model."
  validation {
    condition = alltrue([
      for profile, deployment in var.agent_creation_models :
      contains(["reasoning", "extraction", "tool_calling"], profile) && can(regex("^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$", deployment))
    ])
    error_message = "Use only the reasoning, extraction, and tool_calling keys, each set to an existing model deployment name."
  }
}
variable "preview_encrypted_reasoning" {
  type        = map(bool)
  default     = {}
  nullable    = false
  description = "Optional per-deployment override for requesting encrypted reasoning in stateless library previews. Values override known platform capabilities; configure custom models and Router subsets only after verifying their support."
  validation {
    condition = alltrue([
      for deployment, enabled in var.preview_encrypted_reasoning :
      can(regex("^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$", deployment)) && enabled != null
    ])
    error_message = "Key preview_encrypted_reasoning by valid deployment name and use true or false for each value."
  }
}
variable "hosted_agent_encrypted_reasoning" {
  type        = map(bool)
  default     = {}
  nullable    = false
  description = "Explicit per-deployment opt-in for encrypted reasoning in newly published, tool-enabled hosted agents. Defaults to false for unlisted deployments; verify support for the deployment and its routed models before enabling it."
  validation {
    condition = alltrue([
      for deployment, enabled in var.hosted_agent_encrypted_reasoning :
      can(regex("^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$", deployment)) && enabled != null
    ])
    error_message = "Key hosted_agent_encrypted_reasoning by valid deployment name and use true or false for each value."
  }
}
variable "prebuilt_agent_models" {
  type        = map(string)
  default     = {}
  description = "Actual model deployment used by each named prebuilt Lab agent, for admission budgeting only. Set an entry only after that hosted agent's routed version has been republished and verified. Unlisted agents use their agents.json model."
  validation {
    condition = alltrue([
      for agent, deployment in var.prebuilt_agent_models :
      contains([for configured in jsondecode(file("${path.module}/../agents.json")) : configured.id], agent) &&
      can(regex("^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$", deployment))
    ])
    error_message = "Key prebuilt_agent_models by configured Lab agent ID, with each value set to an existing model deployment name."
  }
}
variable "agent_creation_key_secret_id" {
  type        = string
  default     = null
  description = "Existing Key Vault secret URI containing the lowercase SHA-256 operator-key verifier, never the raw key. Its access must be provisioned separately unless agent_creation_key_secret_resource_id is set."
  validation {
    condition     = var.agent_creation_key_secret_id == null ? true : can(regex("^https://[A-Za-z0-9-]+\\.vault\\.azure\\.net/secrets/[A-Za-z0-9-]+(/[A-Za-z0-9]+)?$", var.agent_creation_key_secret_id))
    error_message = "Use an existing Key Vault secret URI."
  }
}
variable "agent_creation_key_secret_resource_id" {
  type        = string
  default     = null
  description = "Optional Azure resource ID of the Key Vault secret that agent_creation_key_secret_id points to. When set, Terraform gives the Lab identity Key Vault Secrets User on only that secret. Leave it null if the environment owner provisions that access separately."
  validation {
    condition     = var.agent_creation_key_secret_resource_id == null ? true : can(regex("^/subscriptions/[0-9a-fA-F-]{36}/resourceGroups/[A-Za-z0-9._()-]+/providers/Microsoft\\.KeyVault/vaults/[A-Za-z0-9-]+/secrets/[A-Za-z0-9-]+$", var.agent_creation_key_secret_resource_id))
    error_message = "Use the Azure resource ID of an existing Key Vault secret."
  }
}
variable "model_limits" {
  type = map(object({
    requests_per_minute = number
    tokens_per_minute   = number
  }))
  default     = {}
  description = "Optional published requests-per-minute and tokens-per-minute limit of each fixed model deployment the Lab's chat can reach, keyed by deployment name. These per-deployment limits cannot account for Model Router's internal model selection; Router-backed calls are limited by the Lab's global caps unless a Router deployment limit is explicitly configured. Deployments not listed here are limited only by the Lab's global caps. This sets no Foundry quota."
  validation {
    condition = alltrue([
      for deployment, limit in var.model_limits :
      can(regex("^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$", deployment)) &&
      alltrue([for value in [limit.requests_per_minute, limit.tokens_per_minute] : value == floor(value) && value >= 1 && value <= 10000000])
    ])
    error_message = "Key each limit by an existing model deployment name, and give requests_per_minute and tokens_per_minute as whole numbers from 1 to 10000000."
  }
}
variable "name" {
  type        = string
  default     = "foundry-workbench"
  description = "Name of the Lab Container App. It also prefixes the names of the Lab's identity, environment, subnet, workspace, and alerts."
}
variable "subnet_prefix" {
  type        = string
  default     = "10.42.2.0/24"
  description = "Address range of the delegated Container Apps subnet in the workload virtual network. It must not overlap another subnet."
}
variable "voice_live_enabled" {
  type        = bool
  default     = false
  nullable    = false
  description = "Opt in to Microsoft Foundry Voice Live realtime sessions from the Lab Container App. Grants Cognitive Services User on the Foundry account to the Lab managed identity and enables live Voice Studio sessions."
}
variable "voice_live_model" {
  type        = string
  default     = null
  description = "Optional existing model deployment name for Microsoft Foundry Voice Live realtime sessions. When omitted, the Lab falls back to its creation model."
  validation {
    condition     = var.voice_live_model == null ? true : can(regex("^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$", var.voice_live_model))
    error_message = "Set voice_live_model to an existing model deployment name."
  }
}
variable "knowledge_search_index" {
  type        = string
  default     = null
  description = "Optional Azure AI Search index name queried keylessly by the Lab's unified MCP tool plane (search_policy_guidance) and Voice/Preview flows. Requires knowledge_search_endpoint or platform_state ai_search_endpoint."
  validation {
    condition     = var.knowledge_search_index == null ? true : can(regex("^[a-z0-9][a-z0-9-]{0,127}$", var.knowledge_search_index))
    error_message = "Set knowledge_search_index to a lowercase Azure AI Search index name."
  }
}
variable "knowledge_search_restricted_index" {
  type        = string
  default     = ""
  description = "Optional Tier 2 Restricted Azure AI Search index name (e.g. finance-restricted) queried ONLY by finance-contract-control. Requires knowledge_search_index and knowledge_search_endpoint (or platform_state ai_search_endpoint)."
  validation {
    condition     = var.knowledge_search_restricted_index == null || var.knowledge_search_restricted_index == "" ? true : can(regex("^[a-z0-9]([a-z0-9-]{0,126}[a-z0-9])?$", var.knowledge_search_restricted_index))
    error_message = "Set knowledge_search_restricted_index to empty string or a valid lowercase Azure AI Search index name."
  }
}
variable "knowledge_search_endpoint" {
  type        = string
  default     = null
  description = "Optional private Azure AI Search HTTPS endpoint (https://<service>.search.windows.net). When omitted and knowledge_search_index is set, inherited from platform_state ai_search_endpoint if present."
  validation {
    condition     = var.knowledge_search_endpoint == null ? true : can(regex("^https://[a-z0-9][a-z0-9-]{1,58}[a-z0-9]\\.search\\.windows\\.net$", var.knowledge_search_endpoint))
    error_message = "Set knowledge_search_endpoint to an https://<service>.search.windows.net URL without a trailing slash or path."
  }
}
variable "knowledge_search_service_id" {
  type        = string
  default     = null
  description = "Optional Azure AI Search service resource ID. When set (or inherited from platform_state ai_search_id) alongside knowledge_search_index, Terraform grants the Lab managed identity Search Index Data Reader scoped strictly to that single index."
  validation {
    condition     = var.knowledge_search_service_id == null ? true : can(regex("^/subscriptions/[0-9a-fA-F-]{36}/resourceGroups/[A-Za-z0-9._()-]+/providers/Microsoft\\.Search/searchServices/[a-z0-9][a-z0-9-]{1,58}[a-z0-9]$", var.knowledge_search_service_id))
    error_message = "Set knowledge_search_service_id to the Azure resource ID of an existing Search service."
  }
}
variable "mcp_token_secret_id" {
  type        = string
  default     = null
  description = "Optional Key Vault secret URI holding the lowercase SHA-256 bearer verifier for the private MCP tool plane (/api/mcp). Leave null to keep /api/mcp gated on normal Lab auth."
  validation {
    condition     = var.mcp_token_secret_id == null ? true : can(regex("^https://[A-Za-z0-9-]+\\.vault\\.azure\\.net/secrets/[A-Za-z0-9-]+(/[A-Za-z0-9]+)?$", var.mcp_token_secret_id))
    error_message = "Use an existing Key Vault secret URI."
  }
}
variable "mcp_token_secret_resource_id" {
  type        = string
  default     = null
  description = "Optional Azure resource ID of the Key Vault secret that mcp_token_secret_id points to. When set, Terraform gives the Lab identity Key Vault Secrets User on only that secret."
  validation {
    condition     = var.mcp_token_secret_resource_id == null ? true : can(regex("^/subscriptions/[0-9a-fA-F-]{36}/resourceGroups/[A-Za-z0-9._()-]+/providers/Microsoft\\.KeyVault/vaults/[A-Za-z0-9-]+/secrets/[A-Za-z0-9-]+$", var.mcp_token_secret_resource_id))
    error_message = "Use the Azure resource ID of an existing Key Vault secret."
  }
}
variable "mcp_gateway_subnet_prefix" {
  type        = string
  default     = null
  description = "Optional private CIDR prefix (for example the API Management VNet integration subnet) permitted to reach the Lab Container App ingress alongside snet-jumpbox for governed AI Gateway MCP forwarding."
  validation {
    condition     = var.mcp_gateway_subnet_prefix == null ? true : can(cidrhost(var.mcp_gateway_subnet_prefix, 0))
    error_message = "Set mcp_gateway_subnet_prefix to a valid CIDR block (for example 10.43.1.0/24)."
  }
}
variable "observability_url" {
  type        = string
  default     = null
  description = "Optional https:// dashboard URL (for example an Azure Managed Grafana dashboard from azure-ai-observability) that enables the Open Observatory deep-link in the Lab's Troubleshoot view (WORKBENCH_OBSERVABILITY_URL). Leave null or empty to omit the environment variable and keep the link hidden."
  validation {
    condition = var.observability_url == null ? true : (
      var.observability_url == "" || (
        length(var.observability_url) <= 2048 &&
        !can(regex("[[:space:][:cntrl:]\\p{Z}]", var.observability_url)) &&
        !strcontains(var.observability_url, "\\") &&
        can(regex(
          "(?i)^https://(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*|\\[[0-9A-Fa-f:.]*:[0-9A-Fa-f:.]*:[0-9A-Fa-f:.]*\\])(?::(?:[1-9][0-9]{0,3}|[1-5][0-9]{4}|6[0-4][0-9]{3}|65[0-4][0-9]{2}|655[0-2][0-9]|6553[0-5]))?(?:[/?#].*)?$",
          var.observability_url,
        ))
      )
    )
    error_message = "Set observability_url to null, an empty string, or a valid https:// URL up to 2048 characters with a host and no userinfo, whitespace, control characters, or backslashes."
  }
}
variable "application_insights_id" {
  type        = string
  default     = null
  description = "Optional ARM resource ID of the private, Entra-only Application Insights component provisioned by terraform/monitoring. When set, Terraform grants the Lab managed identity Monitoring Metrics Publisher scoped strictly to that component, reads its connection string into a Container App secret, and injects metadata-only Entra OpenTelemetry environment variables. Null omits all telemetry resources and environment variables (zero drift)."
  validation {
    condition     = var.application_insights_id == null ? true : can(regex("(?i)^/subscriptions/${var.subscription_id}/resourceGroups/[A-Za-z0-9._()-]+/providers/Microsoft\\.Insights/components/[A-Za-z0-9._()-]+$", var.application_insights_id))
    error_message = "Set application_insights_id to an Application Insights ARM resource ID in subscription_id, or null."
  }
}
variable "telemetry_skip_hosted_agent_spans" {
  type        = bool
  default     = false
  nullable    = false
  description = "When application_insights_id is set and hosted agents also emit their own server-side invoke_agent spans directly (via terraform/monitoring's agent_principal_ids), set true to set WORKBENCH_TELEMETRY_SKIP_HOSTED_AGENT_SPANS=true so the Lab skips duplicate hosted-agent invoke_agent spans while still emitting Prompt Agent, Auto-Route triage, Preview, and MCP execute_tool spans."
}
variable "ai_gateway_openai_base_url" {
  type        = string
  default     = null
  description = "Optional HTTPS APIM AI Gateway OpenAI v1 base URL (for example https://<apim>.azure-api.net/ai-gateway/openai/v1) for routing Lab direct model calls (Preview and Auto-Route intent triage) through the AI Gateway via Entra bearer authentication. Leave null to call Microsoft Foundry directly with zero drift."
  validation {
    condition = var.ai_gateway_openai_base_url == null ? true : (
      length(var.ai_gateway_openai_base_url) <= 2048 &&
      !can(regex("[[:space:][:cntrl:]\\p{Z}]", var.ai_gateway_openai_base_url)) &&
      !strcontains(var.ai_gateway_openai_base_url, "\\") &&
      !can(regex("[?#;@]", var.ai_gateway_openai_base_url)) &&
      can(regex(
        "^https://[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*(?::(?:[1-9][0-9]{0,3}|[1-5][0-9]{4}|6[0-4][0-9]{3}|65[0-4][0-9]{2}|655[0-2][0-9]|6553[0-5]))?(?:/[A-Za-z0-9._~%-]+)+/?$",
        var.ai_gateway_openai_base_url,
      )) &&
      length(regex("^https://([^:/]+)", var.ai_gateway_openai_base_url)[0]) <= 253 &&
      !can(regex("/\\.{1,2}(?:/|$)", var.ai_gateway_openai_base_url)) &&
      !can(regex("(?i)/responses/?$", var.ai_gateway_openai_base_url))
    )
    error_message = "Set ai_gateway_openai_base_url to null or a clean https:// base URL with a non-empty path (for example https://<apim>.azure-api.net/ai-gateway/openai/v1) without /responses, credentials, queries, fragments, whitespace, or backslashes."
  }
}
variable "ai_gateway_token_scope" {
  type        = string
  default     = null
  description = "Optional Entra v2 .default token scope (for example api://<app-id>/.default) requested by the Lab managed identity when calling ai_gateway_openai_base_url. Requires ai_gateway_openai_base_url; defaults in the app to https://cognitiveservices.azure.com/.default when omitted."
  validation {
    condition     = var.ai_gateway_token_scope == null || var.ai_gateway_openai_base_url != null
    error_message = "ai_gateway_token_scope requires ai_gateway_openai_base_url to be set."
  }
  validation {
    condition = var.ai_gateway_token_scope == null ? true : (
      length(var.ai_gateway_token_scope) <= 512 &&
      !can(regex("[[:space:][:cntrl:]\\p{Z}]", var.ai_gateway_token_scope)) &&
      !strcontains(var.ai_gateway_token_scope, "\\") &&
      !can(regex("[?#;@]", var.ai_gateway_token_scope)) &&
      can(regex(
        "^(?:https|api)://[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*(?::(?:[1-9][0-9]{0,3}|[1-5][0-9]{4}|6[0-4][0-9]{3}|65[0-4][0-9]{2}|655[0-2][0-9]|6553[0-5]))?(?:/[A-Za-z0-9._~-]+)*/\\.default$",
        var.ai_gateway_token_scope,
      )) &&
      length(regex("^(?:https|api)://([^:/]+)", var.ai_gateway_token_scope)[0]) <= 253 &&
      !can(regex("/\\.{1,2}(?:/|$)", var.ai_gateway_token_scope))
    )
    error_message = "Set ai_gateway_token_scope to null or a valid Entra v2 .default scope (https://<host>/.../.default or api://<app-id>/.default)."
  }
}
data "azurerm_virtual_network" "workload" {
  name                = local.workload_vnet_name
  resource_group_name = local.resource_group_name
}
data "azurerm_virtual_network" "management" {
  name                = local.management_vnet_name
  resource_group_name = local.resource_group_name
}
data "azurerm_subnet" "management" {
  name                 = "snet-jumpbox"
  virtual_network_name = local.management_vnet_name
  resource_group_name  = local.resource_group_name
}
data "azapi_resource" "application_insights" {
  count       = var.application_insights_id == null ? 0 : 1
  type        = "Microsoft.Insights/components@2020-02-02"
  resource_id = var.application_insights_id
  response_export_values = [
    "properties.ConnectionString",
    "properties.DisableLocalAuth",
    "properties.publicNetworkAccessForIngestion",
    "properties.publicNetworkAccessForQuery",
    "properties.WorkspaceResourceId",
  ]

  lifecycle {
    postcondition {
      condition = try(
        self.output.properties.DisableLocalAuth == true &&
        self.output.properties.publicNetworkAccessForIngestion == "Disabled" &&
        self.output.properties.publicNetworkAccessForQuery == "Disabled" &&
        can(regex("(?i)^/subscriptions/[^/]+/resourceGroups/[^/]+/providers/Microsoft\\.OperationalInsights/workspaces/[^/]+$", self.output.properties.WorkspaceResourceId)),
        false,
      )
      error_message = "The Application Insights component must use a Log Analytics workspace and disable public ingestion, public query, and local authentication."
    }
    postcondition {
      condition = var.trends_log_analytics_workspace_resource_id == null ? true : try(
        lower(self.output.properties.WorkspaceResourceId) == lower(var.trends_log_analytics_workspace_resource_id), false,
      )
      error_message = "Application Insights must send to the same workspace selected by trends_log_analytics_workspace_resource_id."
    }
  }
}

locals {
  foundry_account_id = "/subscriptions/${var.subscription_id}/resourceGroups/${local.resource_group_name}/providers/Microsoft.CognitiveServices/accounts/${local.foundry_account_name}"
  project_id         = "${local.foundry_account_id}/projects/${local.foundry_project_name}"
  hostname           = "${var.name}.${azurerm_container_app_environment.this.default_domain}"
  tags               = { workload = "foundry-workbench", managed-by = "terraform" }
  agent_creation_model = var.agent_creation_model != null ? var.agent_creation_model : coalesce(
    try(local.platform_outputs.model_router_deployment_name, null),
    try(local.platform_outputs.model_deployment_name, null),
    "model-router",
  )
  triage_model                         = var.triage_model != null ? var.triage_model : try(local.platform_outputs.model_router_triage_deployment_name, null)
  platform_preview_encrypted_reasoning = try(local.platform_outputs.model_preview_encrypted_reasoning, {})
  # The models each router deployment may route to, which bound a routed call's cost in the Lab (#992).
  router_models = var.router_models != null ? var.router_models : try(tomap(local.platform_outputs.model_router_models), {})
  preview_encrypted_reasoning = merge(
    { for deployment in try(keys(local.platform_preview_encrypted_reasoning), []) :
      deployment => local.platform_preview_encrypted_reasoning[deployment]
    },
    var.preview_encrypted_reasoning,
  )
  knowledge_search_restricted_index   = var.knowledge_search_restricted_index == null ? "" : trimspace(var.knowledge_search_restricted_index)
  knowledge_search_requested          = var.knowledge_search_index != null || local.knowledge_search_restricted_index != ""
  knowledge_search_endpoint           = var.knowledge_search_endpoint != null ? var.knowledge_search_endpoint : (!local.knowledge_search_requested ? null : try(local.platform_outputs.ai_search_endpoint, null))
  knowledge_search_service_id         = var.knowledge_search_service_id != null ? var.knowledge_search_service_id : (!local.knowledge_search_requested ? null : try(local.platform_outputs.ai_search_id, null))
  knowledge_search_enabled            = var.knowledge_search_index != null && local.knowledge_search_endpoint != null && local.knowledge_search_endpoint != ""
  knowledge_search_restricted_enabled = local.knowledge_search_enabled && local.knowledge_search_restricted_index != ""
}

resource "azurerm_subnet" "this" {
  name                 = "snet-${var.name}"
  address_prefixes     = [var.subnet_prefix]
  virtual_network_name = data.azurerm_virtual_network.workload.name
  resource_group_name  = local.resource_group_name
  delegation {
    name = "container-apps"
    service_delegation {
      name    = "Microsoft.App/environments"
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
    }
  }
}

resource "azurerm_container_registry" "this" {
  name                          = var.registry_name
  location                      = data.azurerm_virtual_network.workload.location
  resource_group_name           = local.resource_group_name
  sku                           = var.private_registry_enabled ? "Premium" : "Basic"
  public_network_access_enabled = var.registry_public_network_access_enabled
  admin_enabled                 = false
  tags                          = local.tags
}

resource "azurerm_user_assigned_identity" "this" {
  name                = "id-${var.name}"
  location            = data.azurerm_virtual_network.workload.location
  resource_group_name = local.resource_group_name
  tags                = local.tags
}

resource "azurerm_role_assignment" "pull" {
  scope                = azurerm_container_registry.this.id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_user_assigned_identity.this.principal_id
}
# Foundry User: Lab calls and opt-in publication, scoped to the configured project.
resource "azurerm_role_assignment" "foundry" {
  scope              = local.project_id
  role_definition_id = "/subscriptions/${var.subscription_id}/providers/Microsoft.Authorization/roleDefinitions/53ca6127-db72-4b80-b1b0-d745d6d5456d"
  principal_id       = azurerm_user_assigned_identity.this.principal_id
}
# Cognitive Services User: opt-in access for Microsoft Foundry Voice Live realtime
# WebSocket sessions, scoped to the configured Foundry account.
resource "azurerm_role_assignment" "foundry_voice_live" {
  count              = var.voice_live_enabled ? 1 : 0
  scope              = local.foundry_account_id
  role_definition_id = "/subscriptions/${var.subscription_id}/providers/Microsoft.Authorization/roleDefinitions/a97b65f3-24c7-4388-baec-2e87135dc908"
  principal_id       = azurerm_user_assigned_identity.this.principal_id
  description        = "Foundry Lab Voice Live realtime sessions"
}
# Key Vault Secrets User: lets the Container App resolve its Key Vault reference
# to the operator-key verifier. It covers that one secret only. The variable is
# optional so an environment owner can still provision this access separately.
resource "azurerm_role_assignment" "creation_key_verifier" {
  count              = var.agent_creation_key_secret_resource_id == null || (var.entra_auth_enabled && !var.enable_creation_key_break_glass) ? 0 : 1
  scope              = var.agent_creation_key_secret_resource_id
  role_definition_id = "/subscriptions/${var.subscription_id}/providers/Microsoft.Authorization/roleDefinitions/4633458b-17de-408a-b874-0445c86b69e6"
  principal_id       = azurerm_user_assigned_identity.this.principal_id
  description        = "Foundry Lab agent creation"
  lifecycle {
    precondition {
      condition = try(
        [for part in regex("^https://([A-Za-z0-9-]+)\\.vault\\.azure\\.net/secrets/([A-Za-z0-9-]+)", var.agent_creation_key_secret_id) : lower(part)] ==
        [for part in regex("/vaults/([A-Za-z0-9-]+)/secrets/([A-Za-z0-9-]+)$", var.agent_creation_key_secret_resource_id) : lower(part)],
        false,
      )
      error_message = "Set agent_creation_key_secret_id, and make agent_creation_key_secret_resource_id the resource ID of that same vault and secret."
    }
  }
}
# Search Index Data Reader on one index: lets the Lab's unified MCP tool plane
# (search_policy_guidance) query curated guidance keylessly without write or key access.
resource "azurerm_role_assignment" "knowledge_search_reader" {
  count              = var.knowledge_search_index != null && local.knowledge_search_service_id != null && local.knowledge_search_service_id != "" ? 1 : 0
  scope              = "${local.knowledge_search_service_id}/indexes/${var.knowledge_search_index}"
  role_definition_id = "/subscriptions/${var.subscription_id}/providers/Microsoft.Authorization/roleDefinitions/1407120a-92aa-4202-b7e9-c0e197c71c8f"
  principal_id       = azurerm_user_assigned_identity.this.principal_id
  description        = "Foundry Lab MCP knowledge search reader"
}
# Index-scoped Search Index Data Reader on the optional Tier 2 Restricted finance index.
# Template-level isolation in MCPToolPlane restricts reads strictly to finance-contract-control.
resource "azurerm_role_assignment" "knowledge_search_restricted_reader" {
  count              = local.knowledge_search_restricted_index != "" && local.knowledge_search_service_id != null && local.knowledge_search_service_id != "" ? 1 : 0
  scope              = "${local.knowledge_search_service_id}/indexes/${local.knowledge_search_restricted_index}"
  role_definition_id = "/subscriptions/${var.subscription_id}/providers/Microsoft.Authorization/roleDefinitions/1407120a-92aa-4202-b7e9-c0e197c71c8f"
  principal_id       = azurerm_user_assigned_identity.this.principal_id
  description        = "Foundry Lab MCP restricted knowledge search reader"
}
# Key Vault Secrets User: lets the Container App resolve its Key Vault reference
# to the private MCP bearer verifier secret only.
resource "azurerm_role_assignment" "mcp_token_verifier" {
  count              = var.mcp_token_secret_resource_id == null ? 0 : 1
  scope              = var.mcp_token_secret_resource_id
  role_definition_id = "/subscriptions/${var.subscription_id}/providers/Microsoft.Authorization/roleDefinitions/4633458b-17de-408a-b874-0445c86b69e6"
  principal_id       = azurerm_user_assigned_identity.this.principal_id
  description        = "Foundry Lab private MCP token verifier"
  lifecycle {
    precondition {
      condition = try(
        [for part in regex("^https://([A-Za-z0-9-]+)\\.vault\\.azure\\.net/secrets/([A-Za-z0-9-]+)", var.mcp_token_secret_id) : lower(part)] ==
        [for part in regex("/vaults/([A-Za-z0-9-]+)/secrets/([A-Za-z0-9-]+)$", var.mcp_token_secret_resource_id) : lower(part)],
        false,
      )
      error_message = "Set mcp_token_secret_id, and make mcp_token_secret_resource_id the resource ID of that same vault and secret."
    }
  }
}
# Monitoring Metrics Publisher: lets the Lab's opt-in metadata-only OTel exporter
# send GenAI spans keylessly over private link, scoped strictly to this component.
resource "azurerm_role_assignment" "application_insights_publisher" {
  count              = var.application_insights_id == null ? 0 : 1
  scope              = var.application_insights_id
  role_definition_id = "/subscriptions/${var.subscription_id}/providers/Microsoft.Authorization/roleDefinitions/3913510d-42f4-4e42-8a64-420c390055eb"
  principal_id       = azurerm_user_assigned_identity.this.principal_id
  description        = "Foundry Lab metadata-only OpenTelemetry publisher"
}

resource "azurerm_container_app_environment" "this" {
  name                           = "cae-${var.name}"
  location                       = data.azurerm_virtual_network.workload.location
  resource_group_name            = local.resource_group_name
  infrastructure_subnet_id       = azurerm_subnet.this.id
  internal_load_balancer_enabled = true
  public_network_access          = "Disabled"
  logs_destination               = "azure-monitor"
  workload_profile {
    name                  = "Consumption"
    workload_profile_type = "Consumption"
  }
  tags = local.tags
}

resource "azurerm_private_dns_zone" "this" {
  name                = azurerm_container_app_environment.this.default_domain
  resource_group_name = local.resource_group_name
  tags                = local.tags
}
resource "azurerm_private_dns_a_record" "this" {
  for_each            = toset(["*", "@"])
  name                = each.value
  zone_name           = azurerm_private_dns_zone.this.name
  resource_group_name = local.resource_group_name
  ttl                 = 60
  records             = [azurerm_container_app_environment.this.static_ip_address]
}
resource "azurerm_private_dns_zone_virtual_network_link" "this" {
  for_each              = local.lab_dns_linked_networks
  name                  = "${var.name}-${each.key}"
  private_dns_zone_name = azurerm_private_dns_zone.this.name
  resource_group_name   = local.resource_group_name
  virtual_network_id    = each.value
}

resource "azurerm_container_app" "this" {
  count                        = var.bootstrap_only ? 0 : 1
  name                         = var.name
  resource_group_name          = local.resource_group_name
  container_app_environment_id = azurerm_container_app_environment.this.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  tags                         = local.tags
  lifecycle {
    prevent_destroy = true
    # The "Deploy Lab image" workflow owns the running image after the first apply, so
    # a later apply can't roll the app back to an older digest.
    ignore_changes = [template[0].container[0].image]
    precondition {
      condition = (
        var.agent_creation_model != null || var.platform_state == null ||
        try(trimspace(local.platform_outputs.model_router_deployment_name) != "", false) ||
        try(trimspace(local.platform_outputs.model_deployment_name) != "", false)
      )
      error_message = "The platform state has neither a Model Router nor a primary model deployment output. Refresh the platform outputs or set agent_creation_model explicitly."
    }
    precondition {
      condition = (
        var.agent_creation_model != null || var.platform_state == null ||
        try(local.platform_outputs.model_router_deployment_name == null, true) ||
        try(trimspace(local.platform_outputs.model_router_deployment_name) != "", false)
      )
      error_message = "The platform Model Router output is empty. Refresh the platform outputs or set agent_creation_model explicitly."
    }
    precondition {
      condition     = local.agent_creation_model == "" || can(regex("^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$", local.agent_creation_model))
      error_message = "The selected agent creation model must be a valid model deployment name."
    }
    precondition {
      condition = (
        var.triage_model != null || var.platform_state == null ||
        try(local.platform_outputs.model_router_triage_deployment_name == null, true) ||
        try(trimspace(local.platform_outputs.model_router_triage_deployment_name) != "", false)
      )
      error_message = "The platform triage Model Router output is empty. Refresh the platform outputs or set triage_model explicitly."
    }
    precondition {
      condition     = local.triage_model == null || local.triage_model == "" || can(regex("^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$", local.triage_model))
      error_message = "The selected triage model must be a valid model deployment name."
    }
    precondition {
      condition = can(keys(local.platform_preview_encrypted_reasoning)) && try(alltrue([
        for deployment, enabled in local.platform_preview_encrypted_reasoning :
        can(regex("^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$", deployment)) &&
        contains(["true", "false"], jsonencode(enabled))
      ]), false)
      error_message = "The platform preview encrypted-reasoning output must map valid deployment names to booleans."
    }
    precondition {
      condition     = !var.agent_creation_enabled || (local.agent_creation_model != "" && (var.private_presenter_mode || var.entra_auth_enabled || var.agent_creation_key_secret_id != null))
      error_message = "Agent creation requires an existing model deployment and an operator-key verifier secret, Microsoft Entra sign-in, or explicit private presenter mode."
    }
    precondition {
      condition     = !var.entra_auth_enabled || (var.entra_auth_tenant_id != null && var.entra_auth_client_id != null)
      error_message = "Microsoft Entra sign-in is on by default and needs entra_auth_tenant_id and entra_auth_client_id. Create the app registration (docs/lab-deployment.md#create-the-sign-in-app-registration), or set entra_auth_enabled = false to run the Lab without sign-in, where everyone who can reach it shares saved chats."
    }
    precondition {
      condition     = !(var.entra_auth_enabled && var.private_presenter_mode)
      error_message = "Microsoft Entra sign-in cannot be combined with private_presenter_mode."
    }
    precondition {
      condition     = !(var.entra_auth_enabled && var.agent_creation_enabled) || (length(var.allowed_creator_group_ids) + length(var.allowed_creator_principal_ids) > 0 || var.enable_creation_key_break_glass)
      error_message = "Agent creation with Microsoft Entra sign-in requires at least one allowed creator group or principal ID, or explicit break-glass key opt-in."
    }
    precondition {
      condition     = !var.enable_creation_key_break_glass || (var.entra_auth_enabled && var.agent_creation_key_secret_id != null)
      error_message = "enable_creation_key_break_glass requires entra_auth_enabled = true and agent_creation_key_secret_id."
    }
    precondition {
      condition     = var.knowledge_search_index == null || (local.knowledge_search_endpoint != null && can(regex("^https://[a-z0-9][a-z0-9-]{1,58}[a-z0-9]\\.search\\.windows\\.net$", local.knowledge_search_endpoint)))
      error_message = "knowledge_search_index requires knowledge_search_endpoint or a valid platform_state ai_search_endpoint output."
    }
    precondition {
      condition     = local.knowledge_search_restricted_index == "" || (local.knowledge_search_enabled && local.knowledge_search_restricted_index != var.knowledge_search_index)
      error_message = "knowledge_search_restricted_index requires knowledge_search_index, a valid Search endpoint, and a distinct index name."
    }
    precondition {
      condition     = !var.telemetry_skip_hosted_agent_spans || var.application_insights_id != null
      error_message = "telemetry_skip_hosted_agent_spans requires application_insights_id to be set."
    }
    precondition {
      condition     = length(var.private_host_ingress_cidrs) == 0 || var.approve_private_host_ingress
      error_message = "Set approve_private_host_ingress to true to approve the specified private Path A allow rules."
    }
    precondition {
      condition     = length(setsubtract(keys(var.private_host_ingress_cidrs), keys(local.private_host_virtual_network_ids))) == 0
      error_message = "Each private_host_ingress_cidrs key must match an existing key in private_host_virtual_network_ids."
    }
  }
  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.this.id]
  }
  registry {
    server   = azurerm_container_registry.this.login_server
    identity = azurerm_user_assigned_identity.this.id
  }
  dynamic "secret" {
    for_each = local.creation_key_verifier_enabled ? [var.agent_creation_key_secret_id] : []
    content {
      name                = "agent-creation-key-verifier"
      identity            = azurerm_user_assigned_identity.this.id
      key_vault_secret_id = secret.value
    }
  }
  dynamic "secret" {
    for_each = var.entra_auth_enabled && var.entra_auth_client_secret_id != null ? [var.entra_auth_client_secret_id] : []
    content {
      name                = local.entra_auth_secret_name
      identity            = azurerm_user_assigned_identity.this.id
      key_vault_secret_id = secret.value
    }
  }
  dynamic "secret" {
    for_each = var.mcp_token_secret_id != null ? [var.mcp_token_secret_id] : []
    content {
      name                = "mcp-token-verifier"
      identity            = azurerm_user_assigned_identity.this.id
      key_vault_secret_id = secret.value
    }
  }
  dynamic "secret" {
    for_each = var.application_insights_id != null ? [true] : []
    content {
      name  = "appinsights-connection-string"
      value = sensitive(data.azapi_resource.application_insights[0].output.properties.ConnectionString)
    }
  }
  ingress {
    external_enabled           = true
    allow_insecure_connections = false
    target_port                = 8080
    transport                  = "http"
    ip_security_restriction {
      name             = "jumpbox-only"
      action           = "Allow"
      ip_address_range = data.azurerm_subnet.management.address_prefixes[0]
    }
    dynamic "ip_security_restriction" {
      for_each = var.mcp_gateway_subnet_prefix != null ? [var.mcp_gateway_subnet_prefix] : []
      content {
        name             = "ai-gateway-mcp"
        action           = "Allow"
        ip_address_range = ip_security_restriction.value
      }
    }
    # Path A clients and Front Door origins still reach only the internal environment.
    dynamic "ip_security_restriction" {
      for_each = merge(local.front_door_ingress_rules, local.private_host_ingress_rules)
      content {
        name             = ip_security_restriction.key
        action           = "Allow"
        ip_address_range = ip_security_restriction.value
      }
    }
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }
  template {
    # Admission limits, publication tasks, and review runs are process-local; see
    # docs/lab-configuration-and-cost.md (Storage and cost) before raising replicas.
    min_replicas = 1
    max_replicas = 1
    container {
      name   = "workbench"
      image  = "${azurerm_container_registry.this.login_server}/workbench@${var.image_digest}"
      cpu    = 0.5
      memory = "1Gi"
      dynamic "env" {
        for_each = merge(
          {
            WORKBENCH_MODE                      = "private"
            WORKBENCH_TITLE                     = var.workspace_title
            WORKBENCH_COSMOS_ENDPOINT           = local.cosmos_endpoint
            WORKBENCH_VISIBLE_AGENTS            = join(",", var.visible_agents)
            WORKBENCH_DEFAULT_AGENT             = coalesce(var.default_agent, var.visible_agents[0])
            WORKBENCH_AGENT_CREATION_ENABLED    = tostring(var.agent_creation_enabled)
            WORKBENCH_PRIVATE_PRESENTER_MODE    = tostring(var.private_presenter_mode)
            WORKBENCH_AGENT_CREATION_MODEL      = local.agent_creation_model
            WORKBENCH_UNFINISHED_AGENTS_ENABLED = tostring(var.unfinished_agents_enabled)
            WORKBENCH_ALLOWED_HOSTS             = local.hostname
            WORKBENCH_ORIGINS                   = join(",", compact(["https://${local.hostname}", local.front_door_endpoint_host == null ? "" : "https://${local.front_door_endpoint_host}"]))
            FOUNDRY_PROJECT_ENDPOINT            = "https://${local.foundry_account_name}.services.ai.azure.com/api/projects/${local.foundry_project_name}"
            WORKBENCH_FOUNDRY_PROJECT_ID        = local.project_id
            AZURE_CLIENT_ID                     = azurerm_user_assigned_identity.this.client_id
          },
          var.lab_evaluations_enabled ? {
            WORKBENCH_LAB_EVALUATIONS_ENABLED = "true"
            WORKBENCH_LAB_EVALUATION_CAP_USD  = tostring(var.lab_evaluation_cap_usd)
          } : {},
          var.lab_evaluation_durable_storage_enabled ? {
            WORKBENCH_LAB_EVALUATION_RUNS_COSMOS_CONTAINER = azurerm_cosmosdb_sql_container.evaluation_runs[0].name
          } : {},
          var.benchmark_suites_enabled ? {
            WORKBENCH_BENCHMARK_SUITES_ENABLED = "true"
            WORKBENCH_BENCHMARK_SUITE_TTL_DAYS = tostring(var.benchmark_suite_ttl_days)
          } : {},
          var.lab_evaluation_text_retention_enabled ? {
            WORKBENCH_LAB_EVALUATION_TEXT_RETENTION_ENABLED = "true"
            WORKBENCH_LAB_EVALUATION_TEXT_TTL_HOURS         = tostring(var.lab_evaluation_text_ttl_hours)
          } : {},
          var.lab_evaluation_quality_scores_enabled ? {
            WORKBENCH_LAB_EVALUATION_QUALITY_ENABLED = "true"
          } : {},
          var.lab_evaluation_judge_deployment != "" ? {
            WORKBENCH_LAB_EVALUATION_JUDGE_DEPLOYMENT = var.lab_evaluation_judge_deployment
          } : {},
          var.benchmark_drafting_enabled ? {
            WORKBENCH_BENCHMARK_DRAFTING_ENABLED = "true"
          } : {},
          length(var.customer_endpoints) == 0 ? {} : {
            WORKBENCH_CUSTOMER_ENDPOINTS              = jsonencode(local.customer_endpoints)
            WORKBENCH_CUSTOMER_ENDPOINT_ALLOWED_HOSTS = join(",", var.customer_endpoint_allowed_hosts)
          },
          var.trends_log_analytics_workspace_resource_id != null ? {
            WORKBENCH_TRENDS_LOG_ANALYTICS_WORKSPACE_ID = data.azapi_resource.trends_workspace[0].output.properties.customerId
          } : {},
          length(var.agent_creation_models) == 0 ? {} : {
            WORKBENCH_AGENT_CREATION_MODELS = jsonencode(var.agent_creation_models)
          },
          local.triage_model == null || local.triage_model == "" ? {} : {
            WORKBENCH_TRIAGE_MODEL = local.triage_model
          },
          length(local.router_models) == 0 ? {} : {
            WORKBENCH_ROUTER_MODELS = jsonencode(local.router_models)
          },
          length(local.preview_encrypted_reasoning) == 0 ? {} : {
            WORKBENCH_PREVIEW_ENCRYPTED_REASONING = jsonencode(local.preview_encrypted_reasoning)
          },
          length(var.hosted_agent_encrypted_reasoning) == 0 ? {} : {
            WORKBENCH_HOSTED_ENCRYPTED_REASONING = jsonencode(var.hosted_agent_encrypted_reasoning)
          },
          length(var.prebuilt_agent_models) == 0 ? {} : {
            WORKBENCH_PREBUILT_AGENT_MODELS = jsonencode(var.prebuilt_agent_models)
          },
          length(var.model_limits) == 0 ? {} : {
            WORKBENCH_MODEL_LIMITS = jsonencode(var.model_limits)
          },
          local.usage_limit_env,
          var.lab_budget == null ? {} : {
            WORKBENCH_BUDGET_ALERTS_ENABLED = "true"
          },
          !var.entra_auth_enabled ? {} : {
            WORKBENCH_ENTRA_AUTH_ENABLED       = "true"
            WORKBENCH_CREATION_KEY_BREAK_GLASS = tostring(var.enable_creation_key_break_glass)
          },
          !(var.entra_auth_enabled && length(var.allowed_creator_group_ids) > 0) ? {} : {
            WORKBENCH_ALLOWED_CREATOR_GROUP_IDS = join(",", var.allowed_creator_group_ids)
          },
          !(var.entra_auth_enabled && length(var.allowed_creator_principal_ids) > 0) ? {} : {
            WORKBENCH_ALLOWED_CREATOR_PRINCIPAL_IDS = join(",", var.allowed_creator_principal_ids)
          },
          !var.voice_live_enabled ? {} : merge(
            {
              WORKBENCH_VOICE_LIVE_ENABLED = "true"
            },
            var.voice_live_model == null ? {} : {
              WORKBENCH_VOICE_LIVE_MODEL = var.voice_live_model
            },
          ),
          !local.knowledge_search_enabled ? {} : merge(
            {
              KNOWLEDGE_SEARCH_ENDPOINT = local.knowledge_search_endpoint
              KNOWLEDGE_SEARCH_INDEX    = var.knowledge_search_index
            },
            !local.knowledge_search_restricted_enabled ? {} : {
              KNOWLEDGE_SEARCH_RESTRICTED_INDEX = local.knowledge_search_restricted_index
            },
          ),
          var.observability_url == null ? {} : trimspace(var.observability_url) == "" ? {} : {
            WORKBENCH_OBSERVABILITY_URL = trimspace(var.observability_url)
          },
          var.application_insights_id == null ? {} : merge(
            {
              APPLICATIONINSIGHTS_AUTH_MODE                      = "entra"
              APPLICATIONINSIGHTS_STATSBEAT_DISABLED_ALL         = "true"
              OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT = "false"
              AZURE_TRACING_GEN_AI_CONTENT_RECORDING_ENABLED     = "false"
              ENABLE_SENSITIVE_DATA                              = "false"
            },
            var.trends_log_analytics_workspace_resource_id != null ? {
              WORKBENCH_TRENDS_APPLICATION_INSIGHTS_RESOURCE_ID = var.application_insights_id
            } : {},
            var.telemetry_skip_hosted_agent_spans ? {
              WORKBENCH_TELEMETRY_SKIP_HOSTED_AGENT_SPANS = "true"
            } : {},
          ),
          var.ai_gateway_openai_base_url == null ? {} : merge(
            {
              AI_GATEWAY_OPENAI_BASE_URL = trimsuffix(var.ai_gateway_openai_base_url, "/")
            },
            var.ai_gateway_token_scope == null ? {} : {
              AI_GATEWAY_TOKEN_SCOPE = var.ai_gateway_token_scope
            },
          ),
        )
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = var.agent_creation_key_secret_id != null && (!var.entra_auth_enabled || var.enable_creation_key_break_glass) ? [true] : []
        content {
          name        = "WORKBENCH_CREATION_KEY_SHA256"
          secret_name = "agent-creation-key-verifier"
        }
      }
      dynamic "env" {
        for_each = var.mcp_token_secret_id != null ? [true] : []
        content {
          name        = "WORKBENCH_MCP_TOKEN_SHA256"
          secret_name = "mcp-token-verifier"
        }
      }
      dynamic "env" {
        for_each = var.application_insights_id != null ? [true] : []
        content {
          name        = "APPLICATIONINSIGHTS_CONNECTION_STRING"
          secret_name = "appinsights-connection-string"
        }
      }
      readiness_probe {
        transport = "HTTP"
        port      = 8080
        path      = "/healthz"
        header {
          name  = "Host"
          value = local.hostname
        }
      }
      liveness_probe {
        transport = "HTTP"
        port      = 8080
        path      = "/healthz"
        header {
          name  = "Host"
          value = local.hostname
        }
      }
    }
  }
  depends_on = [
    azurerm_role_assignment.pull, azurerm_role_assignment.foundry, azurerm_role_assignment.foundry_voice_live,
    azurerm_role_assignment.creation_key_verifier, azurerm_role_assignment.entra_auth_client_secret,
    azurerm_role_assignment.knowledge_search_reader, azurerm_role_assignment.knowledge_search_restricted_reader,
    azurerm_role_assignment.mcp_token_verifier, azurerm_role_assignment.application_insights_publisher,
    azurerm_cosmosdb_sql_role_assignment.history, data.azapi_resource.private_ingress_host,
    azurerm_role_assignment.trends_workspace_reader, azurerm_cosmosdb_sql_role_assignment.evaluation_runs,
  ]
}

output "registry_name" { value = azurerm_container_registry.this.name }
output "resource_group_name" { value = local.resource_group_name }
output "container_app_name" { value = var.name }
output "managed_identity_name" { value = azurerm_user_assigned_identity.this.name }
output "managed_identity_principal_id" { value = azurerm_user_assigned_identity.this.principal_id }
output "private_url" { value = var.bootstrap_only ? null : "https://${local.hostname}" }
output "entra_sign_in_enabled" {
  description = "True when the Lab requires Microsoft Entra sign-in. deploy.ps1 -Stage verify then checks only that signed-out API calls go to sign-in."
  value       = var.entra_auth_enabled && !var.bootstrap_only
}
output "internal_ip" { value = azurerm_container_app_environment.this.static_ip_address }