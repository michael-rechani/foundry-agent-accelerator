# Observability integration (Azure AI Observatory)

[Home](../README.md) / [Docs](README.md) / Observability integration

This guide shows how to connect **Foundry Agent Accelerator** end-to-end with
the companion
[Azure AI Observatory (`michael-rechani/azure-ai-observability`)](https://github.com/michael-rechani/azure-ai-observability)
repository for cross-user agent latency (P50/P95/P99), per-tool performance and
failure rates, model token analytics, and Azure Monitor alerts—without
duplicating dashboards, alert rules, or telemetry storage in this repository.

## In this guide

- [Overview and architecture](#overview-and-architecture)
- [Telemetry contract and privacy](#telemetry-contract-and-privacy)
- [Step-by-step setup](#step-by-step-setup)
- [Private networking: verified and still to test](#private-networking-verified-and-still-to-test)
- [KQL and dashboards to check](#kql-and-dashboards-to-check)
- [Cost and security notes](#cost-and-security-notes)
- [Related content](#related-content)

## Overview and architecture

The Lab Container App (`workbench`) stays intentionally lean (0.5 vCPU,
single-tab diagnostics, live dependency probes, and per-turn stage timings).
Longer-horizon fleet dashboards, KQL workbooks, and alert packs live in
[`michael-rechani/azure-ai-observability`](https://github.com/michael-rechani/azure-ai-observability).

Both repositories meet at the existing private Log Analytics workspace (`log-*`)
through a fully private, keyless telemetry path:

```text
Lab Container App (workbench) + Foundry Agents
  -> Private, Entra-only Application Insights (appi-*)
     (DisableLocalAuth = true, publicNetworkAccessForIngestion/Query = Disabled)
  -> Azure Monitor Private Link Scope (ampls-*)
  -> Existing Log Analytics workspace (log-*)
  <- Azure Managed Grafana via outbound AMPLS managed private endpoint (ampls-mpe)
  <- Lab Troubleshoot view ("Open Observatory" deep-link via WORKBENCH_OBSERVABILITY_URL)
```

- **Zero duplicate telemetry:** `azure-ai-observability` queries the existing
  workspace (`log-*`) rather than provisioning a second workspace or copying
  logs.
- **Zero default drift:** Leaving `application_insights_id`,
  `telemetry_skip_hosted_agent_spans`, and `observability_url` unset in
  `workbench/infra` creates zero extra Azure resources and injects zero
  telemetry environment variables.

## Telemetry contract and privacy

When `application_insights_id` is configured in `workbench/infra`, Terraform
grants the Lab user-assigned managed identity **Monitoring Metrics Publisher**
scoped strictly to that Application Insights component, stores its connection
string as a Container App secret (`appinsights-connection-string` ->
`APPLICATIONINSIGHTS_CONNECTION_STRING`), and sets five Entra/privacy variables:

```text
APPLICATIONINSIGHTS_AUTH_MODE=entra
APPLICATIONINSIGHTS_STATSBEAT_DISABLED_ALL=true
OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false
AZURE_TRACING_GEN_AI_CONTENT_RECORDING_ENABLED=false
ENABLE_SENSITIVE_DATA=false
```

### Emitted GenAI semantic-convention spans

With `application_insights_id` wired and the OpenTelemetry-instrumented Lab
image deployed, the Lab emits metadata-only OpenTelemetry GenAI spans into
`AppDependencies` / `AppRequests` aligned with `azure-ai-observability`'s KQL
queries (`agent-latency.kql`, `tool-performance.kql`, `agent-failure-rate.kql`,
`agent-runs.kql`, `model-tokens.kql`, and `telemetry-coverage.kql`):

| Span (`gen_ai.operation.name`) | Sources | Key attributes |
| --- | --- | --- |
| `invoke_agent` | Hosted Agents, native Prompt Agent (`document-intake-prompt-agent`), Auto-Route triage (`auto-route-triage`), and Library Previews | `gen_ai.agent.name`, real provider `gen_ai.response.model`, real provider `gen_ai.usage.input_tokens` and `gen_ai.usage.output_tokens`, status, latency |
| `execute_tool` | Lab MCP tool plane calls (`/api/mcp`) | `gen_ai.tool.name`, status, latency |

Only real provider-reported `gen_ai.response.model`,
`gen_ai.usage.input_tokens`, and `gen_ai.usage.output_tokens` values are
recorded—never client-side estimates or fabricated counts.

The Lab also records low-cardinality metrics (chat turns, reply time, tokens,
list-price cost, errors, and evaluation runs) and can send them to any OTLP
endpoint. See [Lab telemetry metrics](lab-telemetry.md).

### Strict metadata-only enforcement

- No prompts, replies, system instructions, document text, or tool call
  arguments/results are exported.
- In validation (`telemetry-coverage.kql` and direct workspace checks),
  `AppGenAIContent` must remain `0` rows (or, if tool schemas ever appear from
  a Foundry runtime update, `InputMessages`, `OutputMessages`,
  `SystemInstructions`, `ToolCallArguments`, and `ToolCallResult` must all be
  empty—see [Monitoring verification](../terraform/monitoring/README.md#verification-and-portal-use)).
- Disabling statsbeat (`APPLICATIONINSIGHTS_STATSBEAT_DISABLED_ALL=true`) keeps
  Azure Monitor SDK self-telemetry and VM metadata probes off in Container Apps
  and hosted-agent containers.

### Avoiding duplicate hosted-agent spans

If you also grant hosted agents direct publishing permissions via
`terraform/monitoring`'s `agent_principal_ids` so hosted agents emit their own
server-side `invoke_agent` spans, set:

```hcl
telemetry_skip_hosted_agent_spans = true
```

in `workbench/infra`. This injects
`WORKBENCH_TELEMETRY_SKIP_HOSTED_AGENT_SPANS=true` so the Lab skips duplicate
client-side `invoke_agent` spans for hosted agents while continuing to emit
native Prompt Agent (`document-intake-prompt-agent`), Auto-Route triage
(`auto-route-triage`), Library Preview, and MCP `execute_tool` spans.

Setting `telemetry_skip_hosted_agent_spans = true` without
`application_insights_id` is rejected at Terraform plan time.

## Step-by-step setup

### Step 1: Deploy `terraform/monitoring` and capture outputs

1. Confirm every runnable hosted-agent version disables content recording
   ([Metadata-only prerequisite](../terraform/monitoring/README.md#metadata-only-prerequisite)).
2. Deploy [`terraform/monitoring/`](../terraform/monitoring/README.md) with
   `enable_project_connection = false` first, verify the private link and
   publisher grants, then apply `enable_project_connection = true`.
3. Capture the platform and monitoring outputs from your approved private
   runner:

```powershell
# From terraform/ (platform root)
terraform -chdir=terraform output -json | ConvertFrom-Json | Select-Object `
  log_analytics_workspace_id, `
  monitor_private_link_scope_id, `
  foundry_account_id, `
  private_endpoint_subnet_id

# From terraform/monitoring/
terraform -chdir=terraform/monitoring output observability_inputs
terraform -chdir=terraform/monitoring output -raw application_insights_id
```

`observability_inputs` is non-sensitive and already maps directly to
`azure-ai-observability/terraform/azure`:

```hcl
{
  create_monitoring_workspace      = false
  existing_monitoring_workspace_id = "<log_analytics_workspace_id>"
  monitor_private_link_scope_id    = "<monitor_private_link_scope_id>"
  foundry_account_id               = "<foundry_account_id>"
  application_insights_id          = "<application_insights_id>"
}
```

### Step 2: Deploy `azure-ai-observability/terraform/azure`

In your checkout of
[`michael-rechani/azure-ai-observability`](https://github.com/michael-rechani/azure-ai-observability),
configure `terraform/azure` to reuse the existing private workspace and AMPLS
instead of creating new ones:

```hcl
create_monitoring_workspace        = false
existing_monitoring_workspace_id   = "<observability_inputs.existing_monitoring_workspace_id>"
existing_telemetry_workspace_ids   = ["<observability_inputs.existing_monitoring_workspace_id>"]
agent_alerts_workspace_resource_id = "<observability_inputs.existing_monitoring_workspace_id>"
monitor_private_link_scope_id      = "<observability_inputs.monitor_private_link_scope_id>"

# Optional: keep Grafana inbound access private (recommended; requires private DNS / VNet access).
# Never enable public network access without explicit environment-owner approval.
grafana_public_network_access_enabled = false
grafana_private_endpoint_subnet_id    = "<terraform output private_endpoint_subnet_id>"
```

Because `log-*` and `appi-*` enforce `publicNetworkAccessForQuery = "Disabled"`,
`monitor_private_link_scope_id` provisions an outbound **AMPLS managed private
endpoint** (`ampls-mpe`) for Azure Managed Grafana so Grafana can query
Log Analytics privately.

After `terraform apply` finishes, approve the pending private endpoint
connection on the AMPLS and refresh Grafana's managed private endpoints:

```powershell
# 1. List pending connections on the AMPLS to copy the connection name
az monitor private-link-scope private-endpoint-connection list `
  --resource-group "<resource-group-name>" `
  --scope-name "<monitor-private-link-scope-name>" `
  --query "[?properties.privateLinkServiceConnectionState.status=='Pending'].{name:name, id:id}"

# 2. Approve the Grafana managed private endpoint connection
az monitor private-link-scope private-endpoint-connection approve `
  --resource-group "<resource-group-name>" `
  --scope-name "<monitor-private-link-scope-name>" `
  --name "<pending-connection-name>" `
  --description "Approve Azure Managed Grafana AMPLS managed private endpoint"

# 3. Refresh Grafana managed private endpoints until provisioning/connection state is Approved
az grafana mpe refresh `
  --resource-group "<grafana-resource-group-name>" `
  --name "<grafana-name>"
```

> [!NOTE]
> Azure Managed Grafana managed private endpoints and AMPLS query routing depend
> on subscription region support, private DNS, and AMPLS access mode. Verify
> `azure-ai-observability`'s AMPLS and inbound private-endpoint path in your
> target subscription during rollout before relying on it for production
> monitoring.

### Step 3: Deploy `azure-ai-observability/terraform/grafana`

Point `terraform/grafana` at the same Log Analytics workspace
(`dashboard_defaults.telemetry_workspace_resource_id = "<existing_monitoring_workspace_id>"`),
apply the dashboards, and read the Foundry Agents dashboard URL:

```powershell
terraform -chdir=terraform/grafana output -json dashboard_urls
# Read dashboard_urls["foundry_agents"]
```

### Step 4: Wire `application_insights_id` and `observability_url` in `workbench/infra`

In your ignored `workbench/infra` tfvars file, add the Application Insights ARM
ID and the Grafana dashboard URL:

```hcl
application_insights_id = "<terraform/monitoring output application_insights_id>"
observability_url       = "<azure-ai-observability dashboard_urls[\"foundry_agents\"]>"

# Optional: set true only if hosted agents also publish server-side invoke_agent
# spans directly via terraform/monitoring's agent_principal_ids.
# telemetry_skip_hosted_agent_spans = true
```

Review a saved plan and apply from the approved private runner:

```powershell
terraform -chdir=workbench/infra plan "-var-file=dev.tfvars" "-out=$plan"
terraform -chdir=workbench/infra apply $plan
```

If the running Lab Container App image predates the OpenTelemetry
instrumentation, build and deploy an updated immutable image digest through the
normal Lab deployment runbook ([Deploy the Lab](lab-deployment.md)) so the
Container App starts exporting spans.

### Step 5: Verify coverage and privacy

1. Run a few synthetic turns with fictional data in the Lab:
   - Auto-Route (`direct`, `multi`, and `clarify`)
   - Native Prompt Agent (`document-intake-prompt-agent`)
   - An MCP-backed tool turn (`purchasing-order-assistant` or preview with MCP)
2. Wait several minutes for Azure Monitor ingestion, then run
   `telemetry-coverage.kql` from `azure-ai-observability` (from inside the
   private network or through Grafana) and confirm:
   - `invoke_agent` spans appear with expected `gen_ai.agent.name` values
     (including `auto-route-triage` and `document-intake-prompt-agent`).
   - `execute_tool` spans appear with expected `gen_ai.tool.name` values.
   - `model-tokens` panels populate with real provider `gen_ai.response.model`,
     `gen_ai.usage.input_tokens`, and `gen_ai.usage.output_tokens`.
   - `AppGenAIContent` count is `0` (and zero synthetic prompt/reply markers
     appear anywhere in `AppRequests`, `AppDependencies`, or `AppTraces`).
3. Open primary sidebar **Troubleshoot** (`/#architecture`)
   in the Lab and verify the **Open Observatory** button opens your Grafana
   `foundry_agents` dashboard.

## Private networking: verified and still to test

Grafana's managed identity must read Log Analytics while the workspace and
Application Insights block public query. This is the part that is not proven
end to end yet.

| Item | Status | Evidence |
| --- | --- | --- |
| `terraform/monitoring` creates a private, Entra-only Application Insights component attached to the existing AMPLS. | Verified offline | `terraform/monitoring/tests/monitoring.tftest.hcl` (`terraform test`). |
| `observability_inputs` carries the workspace ID, AMPLS ID, Foundry account ID, and Application Insights ID, and has no secrets. | Verified offline | Output definition and `terraform test`. |
| `observability_url` and the Application Insights variables add nothing to a plan when unset. | Verified offline | `workbench/infra/tests` (`terraform test`). |
| The dev workspace and component already sit behind the AMPLS with public ingestion and query disabled. | Read-only audit, recorded in #655 | Not re-checked in this change. |
| Grafana's managed private endpoint to the AMPLS can be created and approved. | **Not tested** | Needs an approved `azure-ai-observability` apply and a manual approval of the pending connection. |
| Grafana can run a KQL query against the workspace through that endpoint, with **Log Analytics Reader** only. | **Not tested** | Needs a live check after the endpoint shows **Approved**. |
| The AMPLS access mode (`Open` or `PrivateOnly`) and private DNS zones allow Grafana's queries without opening public query. | **Not tested** | Check the AMPLS query access mode and DNS in the target subscription. |
| Hosted-agent and Prompt Agent turns land in `AppRequests` and `AppDependencies` with the `gen_ai.*` attributes the queries expect. | **Not tested** | Needs synthetic turns and the queries below. |

Do not turn public query access on to get around a failure here. If the
private path does not work, stop and ask the environment owner.

## KQL and dashboards to check

After the live deployment, confirm these in
[`azure-ai-observability`](https://github.com/michael-rechani/azure-ai-observability).

- **Dashboard:** `foundry-agents` (the `foundry_agents` key in the
  `dashboard_urls` output). This is the URL for `observability_url`.
  `foundry-overview` is the fleet-level view.
- **Queries to run first:**
  - `telemetry-coverage.kql`: spans and attributes are present, and
    `AppGenAIContent` has no content.
  - `telemetry-freshness.kql`: new turns arrive within a few minutes.
  - `agent-latency.kql`, `tool-performance.kql`, `agent-failure-rate.kql`,
    `agent-runs.kql`, and `model-tokens.kql`: the panels show the synthetic
    turns, with real token counts.
- **Attributes the queries use:** `gen_ai.operation.name` (`invoke_agent`,
  `execute_tool`), `gen_ai.agent.name`, `gen_ai.tool.name`,
  `gen_ai.response.model`, `gen_ai.usage.input_tokens`, and
  `gen_ai.usage.output_tokens`.

## Cost and security notes

- **Cost:** Deploying `azure-ai-observability` provisions **Azure Managed
  Grafana (Standard SKU)** plus an optional inbound private endpoint and
  outbound managed private endpoint, which add ongoing Azure charges outside
  this repository's baseline budget. Reusing `log-*` avoids duplicate Log
  Analytics ingestion and retention charges, though new GenAI span volume still
  incurs standard Azure Monitor ingestion and retention fees. Confirm current
  regional rates and obtain owner approval before deploying Grafana or
  increasing telemetry volume.
- **Security and privacy:**
  - Application Insights uses Entra-only authentication
    (`DisableLocalAuth = true`, `APPLICATIONINSIGHTS_AUTH_MODE=entra`) with
    public ingestion and query access disabled.
  - `workbench/infra` grants **Monitoring Metrics Publisher**
    (`3913510d-42f4-4e42-8a64-420c390055eb`) to the Lab managed identity scoped
    strictly to the single Application Insights component—never at resource
    group or subscription scope.
  - The Application Insights connection string is routing metadata only (keys
    are disabled on the component) and is still stored as a Container App secret
    (`appinsights-connection-string`), never in a plain `env.value`.
  - Keep `grafana_public_network_access_enabled = false` unless the environment
    owner explicitly approves public access.
- **Zero default footprint:** Until an operator explicitly opts in to
  `terraform/monitoring`, `azure-ai-observability`, and the opt-in variables in
  `workbench/infra`, `foundry-agent-accelerator` creates zero Application
  Insights, Grafana, or OTel telemetry resources.

## Related content

- [Agent monitoring (`terraform/monitoring`)](../terraform/monitoring/README.md)
- [Lab diagnostics, troubleshooting, and alerts](lab-diagnostics.md)
- [Lab configuration, storage, and cost](lab-configuration-and-cost.md)
- [Monitoring troubleshooting](lab-diagnostics.md#monitoring)
- [Permissions reference](permissions.md#assigned-by-this-repository)
- [Documentation index](README.md)
