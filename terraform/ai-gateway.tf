locals {
  ai_gateway_enabled          = var.ai_gateway != null
  ai_gateway_secondary_urls   = local.ai_gateway_enabled ? var.ai_gateway.secondary_openai_endpoints : []
  ai_gateway_use_pool         = length(local.ai_gateway_secondary_urls) > 0
  ai_gateway_models_backend   = local.ai_gateway_use_pool ? "foundry-openai-pool" : "foundry-openai-primary"
  ai_gateway_content_safety   = local.ai_gateway_enabled && var.ai_gateway.content_safety_endpoint != null
  ai_gateway_mcp_enabled      = local.ai_gateway_enabled && var.ai_gateway.mcp_backend_url != null
  ai_gateway_mcp_token_nv     = local.ai_gateway_mcp_enabled && var.ai_gateway.mcp_backend_token_secret_id != null
  ai_gateway_caller_values    = local.ai_gateway_enabled ? join("", [for id in sort(tolist(var.ai_gateway.allowed_caller_object_ids)) : "<value>${id}</value>"]) : ""
  ai_gateway_client_app_ids   = local.ai_gateway_enabled ? sort(tolist(var.ai_gateway.allowed_client_app_ids)) : []
  ai_gateway_primary_endpoint = "https://${module.ai_foundry.ai_foundry_name}.services.ai.azure.com/openai"
}

# Cognitive Services User: lets the optional AI Gateway invoke Foundry OpenAI/Responses
# endpoints through APIM's system-assigned managed identity without API keys.
resource "azurerm_role_assignment" "api_management_foundry_openai_user" {
  count = local.ai_gateway_enabled ? 1 : 0

  principal_id       = module.api_management[0].resource.identity[0].principal_id
  role_definition_id = "/subscriptions/${var.subscription_id}/providers/Microsoft.Authorization/roleDefinitions/a97b65f3-24c7-4388-baec-2e87135dc908"
  scope              = module.ai_foundry.ai_foundry_id
  description        = "Foundry AI Gateway keyless model routing"
}

resource "azapi_resource" "ai_gateway_openai_primary" {
  count = local.ai_gateway_enabled ? 1 : 0

  type      = "Microsoft.ApiManagement/service/backends@2024-05-01"
  name      = "foundry-openai-primary"
  parent_id = module.api_management[0].resource_id
  body = {
    properties = {
      description = "Primary Microsoft Foundry OpenAI/Responses backend with circuit breaker."
      protocol    = "http"
      type        = "Single"
      url         = local.ai_gateway_primary_endpoint
      circuitBreaker = {
        rules = [
          {
            name = "foundry-rate-and-server-errors"
            failureCondition = {
              count    = var.ai_gateway.circuit_breaker_failure_count
              interval = "PT1M"
              statusCodeRanges = [
                { min = 429, max = 429 },
                { min = 500, max = 599 },
              ]
            }
            tripDuration     = var.ai_gateway.circuit_breaker_trip_duration
            acceptRetryAfter = true
          }
        ]
      }
    }
  }
}

resource "azapi_resource" "ai_gateway_openai_secondary" {
  count = length(local.ai_gateway_secondary_urls)

  type      = "Microsoft.ApiManagement/service/backends@2024-05-01"
  name      = "foundry-openai-secondary-${count.index + 1}"
  parent_id = module.api_management[0].resource_id
  body = {
    properties = {
      description = "Secondary failover Foundry/OpenAI backend ${count.index + 1} with circuit breaker."
      protocol    = "http"
      type        = "Single"
      url         = local.ai_gateway_secondary_urls[count.index]
      circuitBreaker = {
        rules = [
          {
            name = "foundry-rate-and-server-errors"
            failureCondition = {
              count    = var.ai_gateway.circuit_breaker_failure_count
              interval = "PT1M"
              statusCodeRanges = [
                { min = 429, max = 429 },
                { min = 500, max = 599 },
              ]
            }
            tripDuration     = var.ai_gateway.circuit_breaker_trip_duration
            acceptRetryAfter = true
          }
        ]
      }
    }
  }
}

resource "azapi_resource" "ai_gateway_openai_pool" {
  count = local.ai_gateway_use_pool ? 1 : 0

  type      = "Microsoft.ApiManagement/service/backends@2024-05-01"
  name      = "foundry-openai-pool"
  parent_id = module.api_management[0].resource_id
  body = {
    properties = {
      description = "Priority failover pool across primary Foundry account and secondary endpoints."
      type        = "Pool"
      pool = {
        services = concat(
          [
            {
              id       = azapi_resource.ai_gateway_openai_primary[0].id
              priority = 1
              weight   = 100
            }
          ],
          [
            for idx in range(length(local.ai_gateway_secondary_urls)) : {
              id       = azapi_resource.ai_gateway_openai_secondary[idx].id
              priority = 2
              weight   = 100
            }
          ],
        )
      }
    }
  }
}

# Cognitive Services User: required by APIM's llm-content-safety policy so the
# backend authenticates to Azure AI Content Safety with APIM's managed identity.
resource "azurerm_role_assignment" "api_management_content_safety_user" {
  count = local.ai_gateway_content_safety ? 1 : 0

  principal_id       = module.api_management[0].resource.identity[0].principal_id
  role_definition_id = "/subscriptions/${var.subscription_id}/providers/Microsoft.Authorization/roleDefinitions/a97b65f3-24c7-4388-baec-2e87135dc908"
  scope              = var.ai_gateway.content_safety_resource_id
  description        = "Foundry AI Gateway keyless Azure AI Content Safety access"
}

resource "azapi_resource" "ai_gateway_content_safety" {
  count = local.ai_gateway_content_safety ? 1 : 0

  type                      = "Microsoft.ApiManagement/service/backends@2024-06-01-preview"
  name                      = "foundry-content-safety"
  parent_id                 = module.api_management[0].resource_id
  schema_validation_enabled = false
  body = {
    properties = {
      description = "Azure AI Content Safety backend for AI Gateway prompt shielding and category filtering (uses APIM managed identity)."
      protocol    = "http"
      type        = "Single"
      url         = var.ai_gateway.content_safety_endpoint
      credentials = {
        managedIdentity = {
          resource = "https://cognitiveservices.azure.com"
        }
      }
    }
  }
}

resource "azurerm_api_management_api" "ai_gateway_models" {
  count = local.ai_gateway_enabled ? 1 : 0

  name                  = "ai-gateway-models"
  resource_group_name   = azurerm_resource_group.this.name
  api_management_name   = module.api_management[0].name
  revision              = "1"
  display_name          = "Foundry AI Gateway — Models"
  path                  = "ai-gateway/openai"
  protocols             = ["https"]
  subscription_required = false
}

resource "azurerm_api_management_api_policy" "ai_gateway_models" {
  count = local.ai_gateway_enabled ? 1 : 0

  api_name            = azurerm_api_management_api.ai_gateway_models[0].name
  api_management_name = module.api_management[0].name
  resource_group_name = azurerm_resource_group.this.name
  xml_content = templatefile("${path.module}/policies/ai-gateway-models.xml.tftpl", {
    tenant_id                 = data.azurerm_client_config.current.tenant_id
    audience                  = var.ai_gateway.audience
    allowed_client_app_ids    = local.ai_gateway_client_app_ids
    caller_values             = local.ai_gateway_caller_values
    requests_per_minute       = var.ai_gateway.requests_per_minute
    tokens_per_minute         = var.ai_gateway.tokens_per_minute
    content_safety_backend_id = local.ai_gateway_content_safety ? azapi_resource.ai_gateway_content_safety[0].name : null
    content_safety_threshold  = var.ai_gateway.content_safety_threshold
    backend_id                = local.ai_gateway_models_backend
    enable_streaming          = var.ai_gateway.enable_streaming
  })

  depends_on = [
    azurerm_role_assignment.api_management_foundry_openai_user,
    azurerm_role_assignment.api_management_content_safety_user,
    azapi_resource.ai_gateway_openai_primary,
    azapi_resource.ai_gateway_openai_pool,
    azapi_resource.ai_gateway_content_safety,
  ]
}

resource "azurerm_api_management_api_operation" "ai_gateway_responses" {
  count = local.ai_gateway_enabled ? 1 : 0

  operation_id        = "create-model-response"
  api_name            = azurerm_api_management_api.ai_gateway_models[0].name
  api_management_name = module.api_management[0].name
  resource_group_name = azurerm_resource_group.this.name
  display_name        = "Create model response (Responses API)"
  method              = "POST"
  url_template        = "/v1/responses"

  response {
    status_code = 200
    description = "Governed Foundry Responses API payload or SSE stream."
  }

  depends_on = [azurerm_api_management_api_policy.ai_gateway_models]
}

resource "azurerm_api_management_api_operation" "ai_gateway_chat_completions" {
  count = local.ai_gateway_enabled ? 1 : 0

  operation_id        = "create-chat-completion"
  api_name            = azurerm_api_management_api.ai_gateway_models[0].name
  api_management_name = module.api_management[0].name
  resource_group_name = azurerm_resource_group.this.name
  display_name        = "Create chat completion"
  method              = "POST"
  url_template        = "/deployments/{deployment-id}/chat/completions"

  template_parameter {
    name     = "deployment-id"
    required = true
    type     = "string"
  }

  response {
    status_code = 200
    description = "Governed Azure OpenAI chat completion payload or SSE stream."
  }

  depends_on = [azurerm_api_management_api_policy.ai_gateway_models]
}

resource "azapi_resource" "ai_gateway_mcp_backend" {
  count = local.ai_gateway_mcp_enabled ? 1 : 0

  type      = "Microsoft.ApiManagement/service/backends@2024-05-01"
  name      = "workbench-mcp"
  parent_id = module.api_management[0].resource_id
  body = {
    properties = {
      description = "Private Foundry Lab MCP tool plane backend with circuit breaker."
      protocol    = "http"
      type        = "Single"
      url         = var.ai_gateway.mcp_backend_url
      circuitBreaker = {
        rules = [
          {
            name = "mcp-server-errors"
            failureCondition = {
              count    = var.ai_gateway.circuit_breaker_failure_count
              interval = "PT1M"
              statusCodeRanges = [
                { min = 500, max = 599 },
              ]
            }
            tripDuration     = var.ai_gateway.circuit_breaker_trip_duration
            acceptRetryAfter = true
          }
        ]
      }
    }
  }
}

resource "azurerm_api_management_api" "ai_gateway_mcp" {
  count = local.ai_gateway_mcp_enabled ? 1 : 0

  name                  = "ai-gateway-mcp"
  resource_group_name   = azurerm_resource_group.this.name
  api_management_name   = module.api_management[0].name
  revision              = "1"
  display_name          = "Foundry AI Gateway — MCP Tool Plane"
  path                  = "ai-gateway/mcp"
  protocols             = ["https"]
  subscription_required = false
}

resource "azurerm_api_management_named_value" "ai_gateway_mcp_backend_token" {
  count = local.ai_gateway_mcp_token_nv ? 1 : 0

  name                = "ai-gateway-mcp-backend-token"
  resource_group_name = azurerm_resource_group.this.name
  api_management_name = module.api_management[0].name
  display_name        = "ai-gateway-mcp-backend-token"
  secret              = true

  value_from_key_vault {
    secret_id = var.ai_gateway.mcp_backend_token_secret_id
  }
}

resource "azurerm_api_management_api_policy" "ai_gateway_mcp" {
  count = local.ai_gateway_mcp_enabled ? 1 : 0

  api_name            = azurerm_api_management_api.ai_gateway_mcp[0].name
  api_management_name = module.api_management[0].name
  resource_group_name = azurerm_resource_group.this.name
  xml_content = templatefile("${path.module}/policies/ai-gateway-mcp.xml.tftpl", {
    tenant_id                     = data.azurerm_client_config.current.tenant_id
    audience                      = var.ai_gateway.audience
    allowed_client_app_ids        = local.ai_gateway_client_app_ids
    caller_values                 = local.ai_gateway_caller_values
    mcp_calls_per_minute          = var.ai_gateway.mcp_calls_per_minute
    backend_id                    = azapi_resource.ai_gateway_mcp_backend[0].name
    mcp_backend_token_named_value = local.ai_gateway_mcp_token_nv ? azurerm_api_management_named_value.ai_gateway_mcp_backend_token[0].name : null
  })

  depends_on = [
    azapi_resource.ai_gateway_mcp_backend,
    azurerm_api_management_named_value.ai_gateway_mcp_backend_token,
  ]
}

resource "azurerm_api_management_api_operation" "ai_gateway_mcp_rpc" {
  count = local.ai_gateway_mcp_enabled ? 1 : 0

  operation_id        = "invoke-mcp-jsonrpc"
  api_name            = azurerm_api_management_api.ai_gateway_mcp[0].name
  api_management_name = module.api_management[0].name
  resource_group_name = azurerm_resource_group.this.name
  display_name        = "Invoke private MCP JSON-RPC 2.0 tool plane"
  method              = "POST"
  url_template        = "/"

  response {
    status_code = 200
    description = "JSON-RPC 2.0 MCP response envelope."
  }

  depends_on = [azurerm_api_management_api_policy.ai_gateway_mcp]
}

resource "azurerm_api_management_api_operation" "ai_gateway_mcp_tools" {
  count = local.ai_gateway_mcp_enabled ? 1 : 0

  operation_id        = "list-mcp-tools"
  api_name            = azurerm_api_management_api.ai_gateway_mcp[0].name
  api_management_name = module.api_management[0].name
  resource_group_name = azurerm_resource_group.this.name
  display_name        = "List published MCP tools"
  method              = "GET"
  url_template        = "/tools"

  response {
    status_code = 200
    description = "Catalog of MCP tools exposed by the private tool plane."
  }

  depends_on = [azurerm_api_management_api_policy.ai_gateway_mcp]
}
