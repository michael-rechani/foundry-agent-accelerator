# APIM AI Gateway inference and MCP routing

[Home](../README.md) / [Docs](README.md) / APIM AI Gateway inference and MCP routing

This guide describes the optional enterprise **Microsoft Foundry + Azure API Management (APIM) AI Gateway** pattern implemented in this repository. It is **opt-in and off by default**: leaving `AI_GATEWAY_OPENAI_BASE_URL` unset keeps every Lab and hosted-agent call on direct Microsoft Foundry endpoints with zero infrastructure or runtime drift.

> [!IMPORTANT]
> Enabling APIM (`enable_api_management = true`) deploys a publicly reachable gateway and management plane (`External` VNet integration mode) and incurs hourly APIM capacity charges. Explicit approval (`approve_public_api_management = true`) is required before Terraform will plan it.

## In this guide

- [Optimal Foundry + APIM AI Gateway architecture](#optimal-foundry--apim-ai-gateway-architecture)
- [Why Standard v2 is the minimum APIM tier](#why-standard-v2-is-the-minimum-apim-tier)
- [Authentication and Entra token scopes](#authentication-and-entra-token-scopes)
- [End-to-end configuration](#end-to-end-configuration)
  - [1. Platform Terraform (`terraform/`)](#1-platform-terraform-terraform)
  - [2. Lab Terraform (`workbench/infra/`)](#2-lab-terraform-workbenchinfra)
  - [3. Publish flagship agents with Search, MCP, and AI Gateway](#3-publish-flagship-agents-with-search-mcp-and-ai-gateway)
- [Environment variable reference](#environment-variable-reference)
- [Verification and opt-out](#verification-and-opt-out)
- [Related content](#related-content)

## Optimal Foundry + APIM AI Gateway architecture

In an enterprise Microsoft Foundry deployment, **agent orchestration** and **governed model/tool traffic** play distinct roles:

1. **Lab → Microsoft Foundry Agent Service (always direct):** `FoundryGateway.review()` in [`workbench/foundry_gateway.py`](../workbench/foundry_gateway.py) continues calling the Foundry project directly via `AIProjectClient.get_openai_client(agent_name=...)`. This preserves Foundry-managed `agent_session_id` reuse, hosted agent container orchestration, native `PromptAgentDefinition` execution (`document-intake-prompt-agent`), and Foundry Portal telemetry.
2. **Hosted Agent containers → APIM AI Gateway → Microsoft Foundry (opt-in):** When `AI_GATEWAY_OPENAI_BASE_URL` is configured, [`workbench/agent_runtime/main.py`](../workbench/agent_runtime/main.py) and [`hosted-agents/hosted_runtime.py`](../hosted-agents/hosted_runtime.py) switch model inference from direct `FoundryChatClient` to `OpenAIChatClient` targeting `POST /ai-gateway/openai/v1/responses` with Microsoft Entra ID bearer authentication.
3. **Lab direct model calls → APIM AI Gateway → Microsoft Foundry (opt-in):** When `AI_GATEWAY_OPENAI_BASE_URL` is configured on the Lab Container App, `FoundryGateway.preview()` (Library stateless previews) and `FoundryGateway.classify_intent()` (Auto-Route triage) call `POST /ai-gateway/openai/v1/responses` via `AsyncOpenAI` using the Lab's managed identity. The triage call also sends the `Foundry-Features` header and a `routing_config` body field when it pins the Model Router, so the gateway must pass both through unchanged. If it drops them, triage still works, only slower.
4. **Hosted Agent MCP tool calls → APIM AI Gateway → Lab MCP Tool Plane (opt-in):** When `WORKBENCH_MCP_SERVER_URL` points to `https://<apim>.azure-api.net/ai-gateway/mcp`, APIM enforces Entra JWT caller validation, per-caller MCP rate limits, and backend circuit breaking before forwarding privately to the Lab's internal `/api/mcp` endpoint.

```mermaid
flowchart LR
    User[Reviewer on private network] --> Lab[Foundry Agent Lab<br/>Internal Container App]

    %% Direct agent orchestration path
    Lab -->|"review() — direct AIProjectClient<br/>(managed sessions & agent orchestration)"| FoundryAgent[Microsoft Foundry<br/>Agent Service & Prompt Agents]

    %% Opt-in APIM AI Gateway inference loop
    Lab -->|"preview() & classify_intent()<br/>POST /ai-gateway/openai/v1/responses<br/>(Entra Bearer)"| APIM[Azure APIM AI Gateway<br/>Standard v2 / Premium v2<br/>Outbound VNet Integration]
    FoundryAgent --> Hosted[Hosted Agent Containers<br/>agent_runtime / hosted_runtime]
    Hosted -->|"Model inference (opt-in)<br/>POST /ai-gateway/openai/v1/responses<br/>(Entra Bearer)"| APIM
    Hosted -->|"MCP tool calls (opt-in)<br/>POST /ai-gateway/mcp<br/>(Entra Bearer)"| APIM

    %% Private VNet backends from APIM
    APIM -->|"Private Endpoint + APIM Managed Identity<br/>TPM/RPM, Content Safety, Circuit Breaker"| FoundryModels[Microsoft Foundry Models<br/>model-router + optional failover pool]
    APIM -->|"Private VNet + Key Vault token<br/>/api/mcp"| Lab
    Hosted -->|"Private Endpoint (Entra RBAC)<br/>read-only policy search"| Search[Azure AI Search]
```

APIM policy controls applied by [`terraform/policies/ai-gateway-models.xml.tftpl`](../terraform/policies/ai-gateway-models.xml.tftpl) on every governed inference request:

- Microsoft Entra ID JWT validation (`tenant_id`, `audience`, `allowed_client_app_ids`, and `oid` caller allowlist).
- Per-caller request rate limiting (`rate-limit-by-key`) and token quota enforcement (`azure-openai-token-limit`).
- Request JSON validation (64 KiB cap) and forced `"store": false` to prevent unintended response persistence.
- Optional Azure AI Content Safety prompt shielding and category filtering (`llm-content-safety`).
- Token consumption telemetry (`azure-openai-emit-token-metric`) and keyless managed-identity authentication to Foundry (`<authentication-managed-identity resource="https://cognitiveservices.azure.com" />`).
- Backend circuit breaking (`429` and `5xx`) and priority failover pool across primary and optional secondary Foundry/OpenAI endpoints.

## Why Standard v2 is the minimum APIM tier

[`terraform/apim.tf`](../terraform/apim.tf) attaches the APIM service to `azurerm_subnet.api_management[0].id` (`virtual_network_subnet_id`, delegated to `Microsoft.Web/serverFarms`) inside the peered management virtual network so APIM can privately reach:

- Microsoft Foundry (`publicNetworkAccess = Disabled`, resolved via Private DNS to its Private Endpoint).
- The internal Lab Container App MCP backend (`/api/mcp`) over VNet peering.

**Azure API Management Basic v2 (`BasicV2_*`) does not support outbound virtual network integration.** Azure Resource Manager rejects any deployment that supplies `virtual_network_subnet_id` on a `BasicV2` SKU. Only **Standard v2 (`StandardV2_1`..`StandardV2_10`)** and **Premium v2 (`PremiumV2_1`..`PremiumV2_10`)** support outbound VNet integration to private-endpoint backends.

To prevent invalid deployments at plan time, `api_management_sku_name` in [`terraform/variables.tf`](../terraform/variables.tf) defaults to `"StandardV2_1"` and enforces the regex `^(StandardV2|PremiumV2)_([1-9]|10)$`.

## Authentication and Entra token scopes

Two distinct Entra tokens are involved on each request through [`terraform/ai-gateway.tf`](../terraform/ai-gateway.tf):

1. **Caller → APIM (inbound):** The Lab Container App (`ManagedIdentityCredential` / `DefaultAzureCredential`) and hosted agent containers (`DefaultAzureCredential`) request a bearer token for `AI_GATEWAY_TOKEN_SCOPE` and send `Authorization: Bearer <token>`.
   - Because `terraform/variables.tf` validates `ai_gateway.audience` as a dedicated Entra API GUID or `api://<GUID>`, set `AI_GATEWAY_TOKEN_SCOPE` to `api://<audience-guid>/.default` so the token `aud` claim matches `ai_gateway.audience`.
   - Add the **service principal object IDs (`oid`)** and **application/client IDs (`azp`/`appid`)** of both the Lab Container App's user-assigned managed identity and the Foundry project's managed identity (used by hosted agent containers) to `ai_gateway.allowed_caller_object_ids` and `ai_gateway.allowed_client_app_ids`.
   - When `AI_GATEWAY_TOKEN_SCOPE` is omitted, the runtime defaults to `https://cognitiveservices.azure.com/.default` (for custom APIM policies that accept the Cognitive Services audience).
2. **APIM → Foundry (outbound):** APIM strips any client API-key headers and authenticates to Foundry privately with its own system-assigned managed identity (granted **Cognitive Services User** on the Foundry account by `azurerm_role_assignment.api_management_foundry_openai_user`).

## End-to-end configuration

### 1. Platform Terraform (`terraform/`)

In your reviewed local Terraform inputs (never commit real IDs or emails to source control), enable APIM with a VNet-capable SKU and configure `ai_gateway`:

```hcl
enable_api_management          = true
approve_public_api_management  = true
api_management_sku_name        = "StandardV2_1" # StandardV2_1..10 or PremiumV2_1..10 only
api_management_publisher_email = "<approved-publisher-email>"

ai_gateway = {
  audience = "api://<dedicated-ai-gateway-app-id>"
  allowed_caller_object_ids = [
    "<lab-managed-identity-principal-object-id>",
    "<foundry-project-identity-principal-object-id>",
  ]
  allowed_client_app_ids = [
    "<lab-managed-identity-client-id>",
    "<foundry-project-identity-client-id>",
  ]
  requests_per_minute = 60
  tokens_per_minute   = 60000
  enable_streaming    = true
  # Optional: also govern hosted-agent MCP tool calls through APIM
  mcp_backend_url             = "https://<lab-internal-fqdn>/api/mcp"
  mcp_backend_token_secret_id = "https://<vault-name>.vault.azure.net/secrets/<mcp-token-secret>"
}
```

After applying from the approved private runner, capture the outputs:

```powershell
$aiGatewayBaseUrl = terraform -chdir=terraform output -raw ai_gateway_openai_base_url
$aiGatewayMcpUrl  = terraform -chdir=terraform output -raw ai_gateway_mcp_url
$searchEndpoint   = terraform -chdir=terraform output -raw ai_search_endpoint
$apimSubnetPrefix = terraform -chdir=terraform output -raw api_management_subnet_prefix
```

`ai_gateway_openai_base_url` returns `https://<apim>.azure-api.net/ai-gateway/openai/v1` (without a trailing `/responses` suffix, because `AsyncOpenAI(base_url=...)` automatically appends `/responses`).

### 2. Lab Terraform (`workbench/infra/`)

Wire the Lab's direct model calls (`preview()` and Auto-Route `classify_intent()`) — and optionally MCP ingress and knowledge search — in your reviewed local `workbench/infra` `.tfvars`:

```hcl
ai_gateway_openai_base_url = "https://<apim>.azure-api.net/ai-gateway/openai/v1"
ai_gateway_token_scope     = "api://<dedicated-ai-gateway-app-id>/.default"

# Optional: allow APIM's VNet subnet to reach the Lab's private /api/mcp endpoint
mcp_gateway_subnet_prefix    = "10.43.1.0/24"
mcp_token_secret_id          = "https://<vault-name>.vault.azure.net/secrets/<mcp-verifier-sha256>"
mcp_token_secret_resource_id = "/subscriptions/<sub-id>/resourceGroups/<rg>/providers/Microsoft.KeyVault/vaults/<vault-name>/secrets/<mcp-verifier-sha256>"

# Optional: inherit platform Azure AI Search endpoint for the policy-guidance index
knowledge_search_index = "policy-guidance"
```

### 3. Publish flagship agents with Search, MCP, and AI Gateway

Use [`hosted-agents/publish_flagship.py`](../hosted-agents/publish_flagship.py) from the private network to inject Azure AI Search, MCP Tool Plane, and APIM AI Gateway settings into every **hosted** flagship agent while leaving the native Foundry Prompt Agent (`document-intake-prompt-agent`) untouched:

```powershell
python hosted-agents/publish_flagship.py `
  --endpoint "https://<foundry-account>.services.ai.azure.com/api/projects/<project>" `
  --model "model-router" `
  --all `
  --knowledge-search-endpoint $searchEndpoint `
  --knowledge-search-index "policy-guidance" `
  --mcp-server-url $aiGatewayMcpUrl `
  --mcp-token-scope "api://<dedicated-ai-gateway-app-id>/.default" `
  --ai-gateway-openai-url $aiGatewayBaseUrl `
  --ai-gateway-token-scope "api://<dedicated-ai-gateway-app-id>/.default"
```

Each flag also accepts its corresponding environment variable fallback (`KNOWLEDGE_SEARCH_ENDPOINT`, `KNOWLEDGE_SEARCH_INDEX`, `WORKBENCH_MCP_SERVER_URL`, `WORKBENCH_MCP_TOKEN_SCOPE`, `AI_GATEWAY_OPENAI_BASE_URL`, `AI_GATEWAY_TOKEN_SCOPE`). All supplied values are validated strictly before any Foundry API call is made.

## Environment variable reference

| Environment variable | Applied to | Expected format and validation |
| --- | --- | --- |
| `AI_GATEWAY_OPENAI_BASE_URL` | Lab Container App, Hosted Agent runtimes | Clean `https://` base URL with a non-empty path (for example `https://<apim>.azure-api.net/ai-gateway/openai/v1`). Trailing `/` is normalized away; `/responses` suffixes, credentials, query strings, fragments, dot segments, backslashes, and whitespace are rejected. |
| `AI_GATEWAY_TOKEN_SCOPE` | Lab Container App, Hosted Agent runtimes | Optional Entra v2 `.default` scope (`api://<app-id>/.default` or `https://<host>/.../.default`). Requires `AI_GATEWAY_OPENAI_BASE_URL`. Defaults to `https://cognitiveservices.azure.com/.default` when omitted. |
| `WORKBENCH_MCP_SERVER_URL` | Hosted Agent runtimes | Private HTTPS Streamable-HTTP MCP URL ending in `/api/mcp`, `/mcp`, or `/ai-gateway/mcp` on an Azure Container Apps, APIM, or Front Door host. |
| `WORKBENCH_MCP_TOKEN_SCOPE` | Hosted Agent runtimes | Optional Entra v2 `.default` scope for MCP bearer auth. Requires `WORKBENCH_MCP_SERVER_URL` when supplied via `publish_flagship.py`. |
| `KNOWLEDGE_SEARCH_ENDPOINT` | Lab Container App, Hosted Agent runtimes | HTTPS Azure AI Search service base URL (`https://<service>.search.windows.net`). |
| `KNOWLEDGE_SEARCH_INDEX` | Lab Container App, Hosted Agent runtimes | Lowercase Azure AI Search index name (defaults to `policy-guidance` when `KNOWLEDGE_SEARCH_ENDPOINT` is set). |

## Verification and opt-out

- **Non-secret config probe:** `GET /api/config` returns `"ai_gateway_enabled": true` when `AI_GATEWAY_OPENAI_BASE_URL` is configured on the Lab Container App (`false` otherwise), without exposing the gateway URL or token scope to the browser.
- **Hosted runtime capability marker:** Packaged runtimes advertise `"ai_gateway_v1"` in `HOSTED_RUNTIME_CAPABILITIES` (`workbench/agent_runtime/main.py`).
- **Zero-drift opt-out:** Leave `ai_gateway_openai_base_url = null` in `workbench/infra` and omit `--ai-gateway-openai-url` when running `publish_flagship.py`. Both the Lab and hosted agents fall back directly to `AIProjectClient` / `FoundryChatClient`.

## Related content

- [Architecture](architecture.md)
- [Governed review API](reference/apim-review-api.md)
- [Lab configuration, storage, and cost](lab-configuration-and-cost.md)
- [Knowledge retrieval design](knowledge-retrieval.md)
- [Hosted agents](../hosted-agents/README.md)
- [Infrastructure](../terraform/README.md)
