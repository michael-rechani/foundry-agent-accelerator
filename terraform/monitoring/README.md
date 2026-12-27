# Microsoft Foundry agent monitoring

[Home](../../README.md) / [Infrastructure](../README.md) / Agent monitoring

This independent Terraform root connects an existing Microsoft Foundry project
to private agent tracing. It creates a workspace-based
Application Insights resource and reuses the platform's private Log Analytics
workspace and Azure Monitor Private Link Scope (AMPLS). It doesn't take
ownership of those existing resources or change their network access.

## At a glance

| Area | Value |
| --- | --- |
| Terraform root | `terraform/monitoring/` |
| State example | `ai-foundry/monitoring-dev.tfstate` |
| Trace destination | Workspace-based Application Insights |
| Workspace and network | Existing private Log Analytics workspace and AMPLS |
| Trace content | Agent and Lab spans are metadata only. Foundry server-side spans record message content once the project connection is on ([#856](https://github.com/michael-rechani/foundry-agent-accelerator/issues/856)). That content goes to the protected `AppGenAIContent` table. |
| Project connection | Controlled by `enable_project_connection`. Disabled by default; keep it off for private data. |
| Portal path | **hosted-agents-dev > Agents > Traces** |

Application Insights ingestion and queries remain private, and local/key
authentication is disabled. The project and the agent identities listed in
`agent_principal_ids` receive **Monitoring Metrics Publisher** on this component
only. No agent can read other agents' traces. Portal users need appropriate
reader permissions and private-network access, such as the browser inside the
jumpbox. Project-managed-identity trace ingestion is currently documented as
preview.

## In this guide

- [Metadata-only prerequisite](#metadata-only-prerequisite)
- [Protected trace content (preview)](#protected-trace-content-preview)
- [Deployment](#deployment)
- [Outputs](#outputs)
- [Verification and portal use](#verification-and-portal-use)
- [Offline validation](#offline-validation)
- [Related content](#related-content)

## Metadata-only prerequisite

> [!WARNING]
> The project connection turns on Foundry server-side tracing. Its Responses API
> spans (`AppRoleName` `responsesapi`) record prompts, system instructions,
> replies and tool calls in `gen_ai.*` attributes, whatever the agent settings
> below say. Microsoft documents no setting that stops this capture. Keep
> `enable_project_connection = false` for private data unless the owner approves
> [protected trace content](#protected-trace-content-preview). See
> [#856](https://github.com/michael-rechani/foundry-agent-accelerator/issues/856)
> and [Restrict access to sensitive content in Foundry traces](https://learn.microsoft.com/azure/foundry/observability/how-to/traces-sensitive-content).

> [!IMPORTANT]
> Agent settings still matter for the spans that agent code emits. Turn off
> sensitive content recording in every runnable hosted agent version before you
> grant agents publishing rights.

The hosting software development kit (SDK) can enable sensitive content recording
by default. Both repository publication paths now set these values:

```text
OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false
ENABLE_SENSITIVE_DATA=false
AZURE_TRACING_GEN_AI_CONTENT_RECORDING_ENABLED=false
APPLICATIONINSIGHTS_AUTH_MODE=entra
APPLICATIONINSIGHTS_STATSBEAT_DISABLED_ALL=true
```

These settings disable SDK recording of prompts, responses, and sensitive tool
data in the agent container's own spans while retaining operation metadata. They
don't reach Foundry's server-side spans. Disabling statsbeat stops the exporter's
own usage telemetry, including a virtual machine metadata probe that otherwise
fails in the hosted container and appears as `requests.exceptions.ConnectionError`
rows in `AppExceptions`. Versions published before this setting keep emitting
those harmless rows until you republish them.

These settings don't sanitize arbitrary application log messages, so keep those
metadata-only too. `AGENT_STORE_RESPONSES=false` controls response persistence
separately and doesn't replace these tracing flags.

Existing agent versions are immutable. Publish equivalent versions with these
settings, preserve instructions, source code, tools, protocol authorization, and
agent names, then verify and route the new versions. Retire older versions only
with approval, since an unrouted version may still be directly callable. Deploy the updated
Lab publisher before enabling its optional agent-creation feature.

For each subsequently created agent, add its runtime
`instance_identity.principal_id` to `agent_principal_ids` and apply the scoped
publisher assignment. A project identity grant alone doesn't authorize a new
hosted agent's SDK exporter.

## Protected trace content (preview)

Microsoft's supported control for server-side content limits who can read it. It
doesn't stop Foundry from collecting or storing it
([Protect generative AI content](https://learn.microsoft.com/azure/azure-monitor/app/protect-sensitive-content)).
It has three parts. Only the table setting is in Terraform.

| Part | Owner | How |
| --- | --- | --- |
| Route the seven `gen_ai.*` content attributes to `AppGenAIContent` only. Other tables get a pointer. | Subscription, CLI only, preview | `az feature register --namespace Microsoft.Insights --name protectGenAISensitiveData`, wait for `Registered`, then `az provider register -n Microsoft.Insights`. Leave `optOutProtectGenAISensitiveData` unregistered. |
| Set `AppGenAIContent` to **Protected** so standard readers get zero rows. | This root, `azapi_update_resource.genai_content_protection` (tables API `2026-03-01`; `2025-02-01` rejects the property) | Applied with every plan. Destroying the root leaves the table protected. |
| Grant **Privileged Monitoring Data Reader** to the people who may read content. | Owner, CLI or portal | Use a PIM *eligible* assignment on the workspace and on the Application Insights component, because Foundry reads through the component. Don't grant it to runtime identities. |

Limits:

- Routing affects new data only. Content ingested before routing stays readable
  in `AppDependencies`, `AppTraces` and `AppEvents` until retention ends.
- Control-plane roles such as Owner or Reader may still read logs unless the
  workspace uses `DataActionsOnly` mode. This root doesn't change that mode.
- Microsoft tested routing with Agent Framework, prompt agents and LangChain.
  Check hosted agents with fictional data before sending private data.

## Deployment

Use `dev.tfvars.example` and `backend.hcl.example` to create ignored environment
inputs. Use a separate protected state key, such as
`ai-foundry/monitoring-dev.tfstate`, and never reuse the platform, Lab, or Bastion
state. Authenticate from the authorized private-network runner.

The deployment identity needs monitoring resource and project-connection
permissions, plus `Microsoft.OperationalInsights/workspaces/tables/protectionLevel/write`
on the workspace (Log Analytics Contributor has it). Creating the publisher role assignments also requires scoped
role-based access control (RBAC) administration. Alternatively, an authorized
administrator can create those assignments and import them into their declared
Terraform addresses before the full apply. Don't grant broad permanent
administration to a runtime identity.

Start with `enable_project_connection = false`. This provisions the monitoring
destination, private link association, and scoped publishing permissions without
turning on project-wide tracing.

```powershell
terraform init "-backend-config=backend.hcl"
$plan = Join-Path $env:TEMP ("monitoring-" + [guid]::NewGuid() + ".tfplan")
terraform plan "-var-file=dev.tfvars" "-out=$plan"
```

Review the plan, then apply the saved plan and delete it. Leave
`enable_project_connection = false` unless the owner approves turning it on with
[protected trace content](#protected-trace-content-preview) in place. Turning it
on records message content even after the metadata-only agent rollout. Then
review a new plan and apply it. The connection uses the project identity, not
key-based authentication. Foundry still requires the component connection string
as routing metadata. Terraform marks the string sensitive, and the protected
state contains it. Setting this flag back to false removes only the connection
and stops new project-connected tracing. It doesn't erase already retained
telemetry.

## Outputs

| Output | Sensitive | Purpose |
| --- | --- | --- |
| `application_insights_id` | No | ARM resource ID of the private, Entra-only Application Insights component. Pass this to `workbench/infra` (`application_insights_id`) to enable opt-in Lab OpenTelemetry spans. |
| `project_monitoring_connected` | No | Whether the Foundry project telemetry connection (`agent-monitoring`) is enabled. |
| `workspace_resource_id` | No | ARM resource ID of the existing private Log Analytics workspace backing Application Insights. |
| `private_link_scope_id` | No | ARM resource ID of the existing Azure Monitor Private Link Scope (AMPLS). |
| `foundry_account_id` | No | ARM resource ID of the existing Microsoft Foundry account. |
| `application_insights_connection_string` | Yes | Application Insights connection string used as routing metadata for Entra-only ingestion (`DisableLocalAuth = true`). |
| `observability_inputs` | No | Structured map (`create_monitoring_workspace`, `existing_monitoring_workspace_id`, `monitor_private_link_scope_id`, `foundry_account_id`, `application_insights_id`) aligned with [`azure-ai-observability`](https://github.com/michael-rechani/azure-ai-observability)'s `terraform/azure` inputs. |

See [Observability integration (Azure AI Observatory)](../../docs/observability-integration.md) for the end-to-end wiring from these outputs into `azure-ai-observability` and `workbench/infra`.

## Verification and portal use

1. Confirm the component is attached to the existing AMPLS and resolves through
   private Domain Name System (DNS). Don't reopen ingestion, query endpoints, or
   the state backend.
2. Confirm the project connection is `AppInsights` with
   `ProjectManagedIdentity` authentication.
3. Send a synthetic request with a unique non-sensitive marker. After ingestion,
   query the trace by response/operation ID. Confirm spans, timings, status, and
   token counts are present, and that prompt, response, and tool-content fields
   and the marker are absent from telemetry. Exercise delegation too, so tool
   argument/result exclusion is checked. Include `AppGenAIContent` when present.
   It can contain tool schemas even with message capture disabled. Check that
   `InputMessages`, `OutputMessages`, `SystemInstructions`, `ToolCallArguments`,
   and `ToolCallResult` are empty. Don't assume that any row means a leak or
   that a protected table means content exclusion. With the project connection
   on, expect `responsesapi` rows to contain the marker; that is the #856
   behavior, so use fictional data only. With
   [protected trace content](#protected-trace-content-preview), the marker
   should appear only in `AppGenAIContent`. A standard Log Analytics Reader
   should get zero rows from that table, and a privileged reader should see the
   content.
4. Open **hosted-agents-dev > Agents > Traces** in Foundry. Allow several
   minutes for new traces to arrive. The Application Insights **Performance**
   and **Transaction search** views expose the underlying telemetry too.
5. Run a full Terraform plan and require no differences. Remove temporary
   deployment permissions after completing the rollout.

> [!NOTE]
> Telemetry starts with new activity. Monitoring doesn't reconstruct past agent
> runs. Storage and retention incur Azure Monitor charges. The component requests
> 30-day retention, but the existing workspace's retention, caps, and policies
> still apply.

Read [tracing setup](https://learn.microsoft.com/azure/foundry/observability/how-to/trace-agent-setup)
and [Microsoft Entra ID ingestion](https://learn.microsoft.com/azure/foundry/observability/how-to/trace-ingestion-entra-authentication).

## Troubleshooting

| Symptom | Likely cause | What to do |
| --- | --- | --- |
| No traces appear in Foundry. | The project connection is still disabled, ingestion hasn't completed, or the private path is unavailable. | Confirm `enable_project_connection = true`, wait several minutes, and verify private DNS and AMPLS association. |
| `AppExceptions` contains `requests.exceptions.ConnectionError`. | Older versions still emit statsbeat metadata-probe failures. | Republish the agent version with `APPLICATIONINSIGHTS_STATSBEAT_DISABLED_ALL=true`. |
| `AppGenAIContent` has rows. | Tool schemas can appear even when message capture is disabled. | Check `InputMessages`, `OutputMessages`, `SystemInstructions`, `ToolCallArguments`, and `ToolCallResult` for empty values. |
| A created agent emits no traces. | Its runtime principal isn't listed in `agent_principal_ids`. | Add the agent's `instance_identity.principal_id` and apply the scoped publisher assignment. |

## Offline validation

```powershell
terraform init -backend=false
terraform fmt -check -recursive
terraform validate
terraform test
```

Native HCL tests in `tests/monitoring.tftest.hcl` verify private access,
Microsoft Entra ID authentication, AMPLS association, scoped publishers,
opt-in project connection creation, and input validation offline.
Also verify live telemetry and content exclusion after an approved deployment.

## Related content

- [Observability integration (Azure AI Observatory)](../../docs/observability-integration.md)
- [Infrastructure deployment](../README.md)
- [Hosted agents](../../hosted-agents/README.md)
- [Private deployment runbook](../../docs/private-deployment.md)
- [Credentials and protected state](../../docs/credentials.md)
