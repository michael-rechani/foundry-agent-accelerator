# Lab diagnostics, troubleshooting, and alerts

[Home](../README.md) / [Docs](README.md) / [The Lab](../workbench/README.md) / Diagnostics, troubleshooting, and alerts

Start in the Lab's primary sidebar **Troubleshoot** view (`/#architecture` or
`/#troubleshoot`) — directly reachable even when **Developer tools** is off.
Click **Run live check** (`GET /api/health/dependencies?refresh=1`, zero model
calls) to probe **Foundry** per-agent endpoints over Private Endpoint, **Cosmos
DB**, and the **MCP tool plane**, and inspect current-tab request traces before
digging into logs.

## In this guide

- [Symptom-to-fix index](#symptom-to-fix-index)
- [Diagnostics and caching](#diagnostics-and-caching)
  - [Agent session reuse](#agent-session-reuse)
  - [Request and dependency diagnostics](#request-and-dependency-diagnostics)
  - [Browser caching](#browser-caching)
- [Check Lab speed from the jumpbox](#check-lab-speed-from-the-jumpbox)
  - [What the numbers mean](#what-the-numbers-mean)
  - [Baseline](#baseline)
- [Terraform-managed alert delivery](#terraform-managed-alert-delivery)
- [Budget alerts](#budget-alerts)

## Symptom-to-fix index

Find your symptom by stage and follow the linked guide. Guides describe
expected sample behavior, not live deployment results.

### Tools and dependencies

Check the [toolchain baseline](tool-versions.md) before changing config or credentials.

| Symptom | Check | Safe next step |
| --- | --- | --- |
| `Unsupported Terraform Core version` | `terraform version` and `required_version` | Use Terraform 1.16.4 (or a later 1.16 patch). `winget` installs 1.17.x, so [install 1.16 yourself](tool-versions.md#install-terraform-116). Set `TERRAFORM_BIN` or pass `-TerraformCommand`; don't relax the constraint. |
| Python imports or SDK attributes differ from CI | `python --version`, `pip --version`, task requirements | Use Python 3.14 with pinned requirements (keep evaluation deps isolated) and run `python -m pip check`. |
| Vite or Node unit runner fails before tests start | `node --version` and frontend lockfile | Use Node 24 (CI: 24.21.0), then run `npm ci`. Don't regenerate the lockfile for an older runtime. |
| `npm ci` reports tarball 404, TLS failure, or integrity error | Approved registry/mirror and exact URL/version | Fix or wait for the approved source; never disable TLS/integrity checks or substitute packages. |
| PowerShell helper fails on syntax | `$PSVersionTable.PSVersion` | Use PowerShell 7 (`pwsh`), not Windows PowerShell 5.1. |
| Generic Foundry tool asks for `azd` during local checks | Which repository command you are running | Local Python, frontend, offline Terraform test, and artwork checks need neither `azd` nor Azure setup. |

### Deploy the platform

| Symptom | Likely area | Where to look |
| --- | --- | --- |
| Plan wants to recreate or delete an existing service | Terraform state ownership | [Credentials](credentials.md#troubleshooting), [existing deployments](../terraform/README.md#existing-deployments) |
| Terraform can't reach the state backend | Private network path to state | [Credentials](credentials.md#troubleshooting), [State](../terraform/README.md#state) |
| Model, Agent Service, or Search capacity error during apply | Region choice and quota | [Region preference](../terraform/README.md#region-preference) |
| Editor or `terraform validate` shows module deprecation notices | Downloaded upstream modules | [Downloaded-module deprecation notices](../terraform/README.md#downloaded-module-deprecation-notices) |
| Jumpbox password rotation half-applies | VM credential update | [Credentials](credentials.md#troubleshooting) |

### Publish agents

| Symptom | Likely area | Where to look |
| --- | --- | --- |
| Deployer can't authenticate or targets wrong subscription | Azure CLI session | [Hosted-agent troubleshooting](../hosted-agents/README.md#troubleshooting) |
| Project endpoint or model deployment isn't found | Stale Terraform outputs | [Hosted-agent troubleshooting](../hosted-agents/README.md#troubleshooting) |
| Remote build, version provisioning, or smoke test fails | Agent package, region, or runtime | [Hosted-agent troubleshooting](../hosted-agents/README.md#troubleshooting) |
| Azure CLI works, but Foundry calls from runner fail | Private DNS and routing | [Private deployment troubleshooting](private-deployment.md#troubleshooting) |
| Coordinator deploy stops on missing specialist, disconnect, or promotion | Private runner procedure | [Private deployment troubleshooting](private-deployment.md#troubleshooting) |
| Need to return to the previous agent version | Endpoint routing | [Roll back and recover](../hosted-agents/README.md#roll-back-and-recover) |

### Deploy the Lab

| Symptom | Likely area | Where to look |
| --- | --- | --- |
| `AuthorizationFailed` persists on VM runner after role grant | Cached managed identity token | [Lab prerequisites](lab-deployment.md#1-confirm-prerequisites-and-state-ownership) |
| Lab plan wants to recreate existing resources | Lab state key and ownership | [Lab prerequisites](lab-deployment.md#1-confirm-prerequisites-and-state-ownership) |
| `deploy.ps1` or `prepare-fresh-install.ps1` stops on backend, quota/Router, or NAT prerequisites | Fresh-install gates and explicit inputs | [Reduced-size profile](lab-deployment.md#fresh-install-reduced-size-profile), [approval & acceptance gates](lab-deployment.md#fresh-install-approval-and-acceptance-gates) |
| Image build, push, or pull by digest fails | Private ACR access from runner | [Build and select an immutable image](lab-deployment.md#4-build-and-select-an-immutable-image) |
| Apply succeeds, but private verification fails | Agent, Cosmos, or HTTPS path | [Verify the deployed application](lab-deployment.md#7-verify-the-deployed-application) |
| Lab app shows `Failed` or `ManagedClusterSuspended`, or `az account show` disagrees with Azure | Subscription suspension or warning | [Recover after a subscription suspension](lab-release-and-rollback.md#recover-after-a-subscription-suspension) |

### Create an agent

| Symptom | Likely area | Where to look |
| --- | --- | --- |
| **Create agent** shows an error code (`model_unavailable`, `runtime_failed`, etc.) | Named publication step | [Agent creation troubleshooting](agent-creation.md#troubleshooting) |
| Outcome is unconfirmed after timeout or restart | Publication recovery | [Agent creation troubleshooting](agent-creation.md#troubleshooting), [Publication, recovery, and deletion](agent-creation.md#publication-recovery-and-deletion) |
| Need failure details from Lab log | Log Analytics query | [Agent creation troubleshooting](agent-creation.md#troubleshooting) |
| **Create agent** isn't available | Opt-in configuration | [Enable publication](agent-creation.md#enable-publication) |

### Chat

| Symptom | Likely area | Where to look |
| --- | --- | --- |
| Lab won't load configuration | Bootstrap deadline and settings | [Configuration loading](lab-conversations.md#configuration-loading) |
| Chat stops waiting, times out, or save is rejected | Request limits and ETag checks | [Limits and request behavior](lab-conversations.md#limits-and-request-behavior), [failure boundaries](architecture.md#failure-and-capacity-boundaries) |
| Chat, preview, or draft test fails with `content_filtered` (HTTP 400) | Foundry `lab-baseline` / deployment RAI policy (no auto-retry or unguarded fallback) | [Foundry safety guardrails](../terraform/README.md#foundry-safety-guardrails), [Known limitations](governance.md#known-limitations) |
| Requests return HTTP 429 | Process-local admission limits or model TPM limit | [Storage and cost](lab-configuration-and-cost.md#storage-and-cost), [Budget alerts](#budget-alerts) |
| Follow-up starts cold after restart, delay, or overlap | Process-local session lease/cache | [Agent session reuse](#agent-session-reuse) |
| Replies feel slow, or you want to compare before and after a change | Cold session, slow Auto-route triage, or slow tool calls | [Check Lab speed from the jumpbox](#check-lab-speed-from-the-jumpbox) |
| `/api/health/dependencies` returns 503 | Foundry, Cosmos DB, or MCP tool plane — click **Run live check** in **Troubleshoot** (`/#architecture`) | [Request and dependency diagnostics](#request-and-dependency-diagnostics) |

### Monitoring

| Symptom | Likely area | Where to look |
| --- | --- | --- |
| No traces appear in Foundry | Project connection, ingestion delay, or private path | [Monitoring troubleshooting](../terraform/monitoring/README.md#troubleshooting) |
| Created agent emits no traces | Publisher grant for that agent | [Monitoring troubleshooting](../terraform/monitoring/README.md#troubleshooting), [permissions](permissions.md#assigned-by-this-repository) |
| Unexpected rows in `AppExceptions` or `AppGenAIContent` | Older agent versions or tool schemas | [Monitoring troubleshooting](../terraform/monitoring/README.md#troubleshooting) |
| Need to confirm traces carry no prompt/response content | Metadata-only verification | [Verification and portal use](../terraform/monitoring/README.md#verification-and-portal-use) |
| **Open Observatory** doesn't appear in **Troubleshoot** (`/#architecture`) | `observability_url` (`WORKBENCH_OBSERVABILITY_URL`) unset or not valid `https://` | [Workspace configuration](lab-configuration-and-cost.md#workspace-configuration), [Observability integration](observability-integration.md) |
| Lab `invoke_agent` / `execute_tool` spans missing or hosted spans double-counted | Opt-in `application_insights_id` unset, Grafana AMPLS MPE pending, or `telemetry_skip_hosted_agent_spans = true` needed | [Observability integration](observability-integration.md) |

### Access, Bastion, and ingress

| Symptom | Likely area | Where to look |
| --- | --- | --- |
| Lab URL doesn't open from your browser | Private network access | [Access](lab-pages-and-access.md#access) |
| Bastion plan wants to recreate host or duplicate subnet/IP | Bastion import and state | [Bastion troubleshooting](../terraform/bastion/README.md#troubleshooting) |
| Bastion works, but VM can't reach Foundry | VM DNS and routing | [Bastion troubleshooting](../terraform/bastion/README.md#troubleshooting) |
| Gateway returns `502`/`504`, chat fails, or sign-in loops | App Gateway or Front Door setup | [Ingress troubleshooting](ingress-access.md#troubleshooting) |
| Front Door returns `404` on all paths or `403` from your machine | Disabled endpoint or client IP mismatch | [Operate and recover Front Door](ingress-access.md#operate-and-recover-the-draft-front-door) |
| Governed review API rejects calls | APIM authorization and backend | [Acceptance gates](reference/apim-review-api.md#acceptance-gates) |

### Permissions

| Symptom | Likely area | Where to look |
| --- | --- | --- |
| Lab, APIM, jumpbox, or project identity gets 401/403/`AuthorizationFailed` | Role assigned by this repository | [Assigned by this repository](permissions.md#assigned-by-this-repository) |
| Created-agent publication fails with `operator_permissions_required` | Lab identity's Foundry role | [Foundry User vs Project Manager](permissions.md#foundry-user-and-foundry-project-manager), [agent creation](agent-creation.md#troubleshooting) |
| Publishing a hosted agent fails with authorization error | Publisher's Foundry role | [Foundry User vs Project Manager](permissions.md#foundry-user-and-foundry-project-manager), [Not assigned here](permissions.md#not-assigned-by-this-repository) |
| Terraform can't create roles, read state, or refresh Container App | Operator prerequisites | [Not assigned by this repository](permissions.md#not-assigned-by-this-repository) |
| Optional custom coordinator gets 401/403 calling a specialist | `coordinator_agent_access` grant | [Coordinator agent access](permissions.md#coordinator-agent-access) |
| Portal user sees agent metrics but not traces | Monitoring Reader on Application Insights | [Not assigned by this repository](permissions.md#not-assigned-by-this-repository) |
| Agent Service backing resource denies project identity | AVM module role assignments | [Assigned by pinned AVM module](permissions.md#assigned-by-the-pinned-avm-module) |
| Unclear why a role exists | Source gaps | [Unconfirmed items](permissions.md#unconfirmed-items) |

## Diagnostics and caching

### Agent session reuse

The process-local cache holds up to 512 idle chat/agent sessions. Each one is
kept for 25 minutes (`WORKBENCH_SESSION_REUSE_SECONDS`, default 1500) after its
last completed turn, so every follow-up extends the window. The default sits 5
minutes under the 30-minute session idle timeout the agents are published with,
so the Lab doesn't hand out a session Foundry already reclaimed. Capacity
eviction drops the oldest idle entry. Checking out a session removes it until
completion so overlapping requests for the same chat run separate sessions. A
failed, cancelled or incomplete turn doesn't return its session to the cache,
and the Lab deletes it in Foundry on a best-effort basis. Expired, evicted and
replaced sessions are deleted the same way.

If a call on a reused or warmed session fails before any text or tool activity
reaches the page, the Lab tries once more on a new session.
For a hosted follow-up rejected with HTTP 400 `invalid_value`, the retry
repacks the bounded history as plain text instead of replaying the same list.
This also works when no session was cached, such as after a Lab restart.
An incomplete retry can't trigger another attempt.
Sign-in and permission errors, rate limits, timeouts, connection errors and
content filter blocks aren't retried this way.

Restart, expiry, or eviction triggers a cold start without losing context
because every turn sends bounded history with `store=false`. Reuse is a latency
optimization, never persistence or an authorization boundary.

`workbench_session` logs checkout category (`hit`, `miss`, `expired`,
`disabled`) and post-checkout `cached_sessions`; `workbench_session_eviction`
logs expired and capacity-evicted counts. Neither logs chat IDs, Foundry
session IDs, agent names, or prompt text. Correlate outcomes via
`workbench_request`.

`workbench_session_retry` logs the agent name and `error_type`, plus
`upstream_status` and `upstream_code` when Foundry sent them, each time a failed
call is retried without a session ID. `retry_input: "flattened_history"` marks
the history format change; no history text is logged.

### Request and dependency diagnostics

The backend emits JSON request metadata via Uvicorn (`request_id` /
`X-Correlation-ID`, route template, method, outcome, HTTP status, elapsed ms,
plus `dependency`, `error_type` and, when known, `upstream_status` and
`upstream_code` on caught Foundry/Cosmos failures; unexpected errors return
generic HTTP 500). A streamed reply logs these on `workbench_review_stream`. It never logs prompts, transcripts, bodies,
raw URLs, headers, credentials, exception messages, or tracebacks. Container
Apps logs flow over Azure Monitor Private Link (managed identity, public access
disabled) to a dedicated Log Analytics workspace (30-day retention, 0.1-GB/day
soft cap).

At startup, every minute in the background, and on demand via
`GET /api/health/dependencies?refresh=1` (5-second live cooldown; triggered by
**Run live check** in primary sidebar **Troubleshoot** `/#architecture` and
**Developer tools** > **Overview** `/#operations`), the backend concurrently
probes three dependencies with zero model calls:

- **Foundry (Private Endpoint):** managed-identity token acquisition + per-agent
  endpoint read (`foundry_detail`: `elapsed_ms`, `token_ms`, `read_ms`,
  `error_type`, and per-agent `agents` status/latency).
- **Cosmos DB (Private Endpoint):** empty-result query (`cosmos_detail`:
  `elapsed_ms`, `error_type`).
- **MCP tool plane:** private `/api/mcp` catalog + configured knowledge mode
  (`curated` or `azure_ai_search`) (`mcp_detail`: `elapsed_ms`, `tool_count`,
  `knowledge_mode`, `search_status`, `search_ms`, `error_type`).

`GET /api/health/dependencies` returns cached state (`probed_live: true` on
`?refresh=1`) and HTTP 503 when Foundry or Cosmos is unavailable without
leaking raw errors. Failed probes emit `workbench_dependency_failed` (Foundry
failures include `stage`: `token` vs `read`, `token_ms`, `read_ms`); passing
heartbeats emit `workbench_dependencies` with `foundry_ms`, `foundry_token_ms`,
`foundry_read_ms`, and `cosmos_ms`. Content-safety blocks return HTTP 400 with
`outcome: "content_filtered"` and no unguarded retry; duplicate concatenated
prompt-only replies collapse with `workbench_prompt_reply_duplicate_collapsed`.
`/healthz` stays process-only to avoid restart loops.

> [!NOTE]
> Foundry probes have occasionally stalled for 3–45 minutes while Foundry held
> reads ~35 s before returning HTTP 408 ([#126](https://github.com/michael-rechani/foundry-agent-accelerator/issues/126)). The 5-second probe read
> timeout is deliberate so stalls surface immediately.

Azure Monitor raises alerts for 5 failures/throttles in 5 min, 3 degraded
dependency samples in 5 min, and no heartbeat in 15 min (also covers stalled
ingestion or cap exhaustion). Attach recipients via `alert_action_group_ids` or
`managed_alert_email_receivers`. For cross-user GenAI span dashboards in Azure
Managed Grafana, configure opt-in `application_insights_id`,
`telemetry_skip_hosted_agent_spans`, and `observability_url` per
[Observability integration](observability-integration.md).

#### Check Foundry and Cosmos DB timings (KQL)

Run read-only queries against the Lab Log Analytics workspace from inside the
private network (public query access is disabled). Use `contains`, not `has`
(underscore tokens don't split under `has`). Replace `<lab-container-app-name>`:

```kusto
ContainerAppConsoleLogs
| where TimeGenerated > ago(8d)
| where ContainerAppName == "<lab-container-app-name>"
| where Log contains "workbench_dependenc"
| extend p = parse_json(extract(@"(\{.*\})", 1, Log))
| extend ev = tostring(p.event)
| summarize failed = countif(ev == "workbench_dependency_failed"), heartbeats = countif(ev == "workbench_dependencies"), p50 = percentile(todouble(p.foundry_ms), 50), p95 = percentile(todouble(p.foundry_ms), 95), maxms = max(todouble(p.foundry_ms)) by day = bin(TimeGenerated, 1d)
| order by day asc
```

Swap the `summarize` / `order` lines to list slow probes (`> 5000 ms`) or failed
probes (`stage`, `token_ms`, `read_ms` populate only for Foundry):

```kusto
| where todouble(p.foundry_ms) > 5000
| project TimeGenerated, foundry_ms = todouble(p.foundry_ms), foundry_token_ms = todouble(p.foundry_token_ms), foundry_read_ms = todouble(p.foundry_read_ms)
| order by TimeGenerated asc
```

```kusto
| where ev == "workbench_dependency_failed"
| project TimeGenerated, dependency = tostring(p.dependency), error_type = tostring(p.error_type), stage = tostring(p.stage), token_ms = todouble(p.token_ms), read_ms = todouble(p.read_ms), elapsed_ms = todouble(p.elapsed_ms)
| order by TimeGenerated asc
```

### Browser caching

API responses use `no-store`; HTML revalidates; fingerprinted assets use
immutable caching; responses over 1 KB gzip-compress. No transcript data is
written to browser persistent storage.

An open tab can still request a reply formatter from a previous deploy after
that asset is gone. The Lab shows wrapped plain text and offers **Reload Lab**
to fetch the current build. Wait for the active reply, then save the conversation
or copy unsaved work before reloading.

## Check Lab speed from the jumpbox

Use this to see how long the Lab takes to answer, and to compare before and after
a change. The Lab only accepts calls from the jumpbox subnet, so run the check
there. [`measure-lab-speed.ps1`](../workbench/scripts/measure-lab-speed.ps1) sends
the four demo prompts and the Auto-route agent to the Lab the same way the chat
page does, then prints one table. It only talks to the Lab and changes nothing.

**It costs a little.** Every row is a real model call (cents). The default run is
five calls and takes about 1.5 minutes.

```powershell
$fqdn = az containerapp show -g <lab-rg> -n <lab-app> --query properties.configuration.ingress.fqdn -o tsv
az vm run-command invoke -g <jumpbox-rg> -n <jumpbox-vm> --command-id RunPowerShellScript `
  --scripts "@workbench/scripts/measure-lab-speed.ps1" --parameters "Fqdn=$fqdn" `
  --query "value[0].message" -o tsv
```

Add parameters to change what it does (each is `Name=value`):

| Parameter | Default | What it does |
| --- | --- | --- |
| `Agents` | all five | Comma-separated agent IDs: `document-intake`, `customer-support-escalation`, `finance-contract-control`, `purchasing-order-assistant`, `auto`. |
| `Runs` | `1` | Repeats each agent. With more than one run it also prints the median total. Use `Runs=3` to compare before and after, because one run varies. |
| `Turns` | `1` | `2` asks the same question again on the same chat thread to show warm-session timing. |

Example: `--parameters "Fqdn=$fqdn" "Agents=document-intake,auto" "Runs=3" "Turns=2"`.
Only one run-command can run on a VM at a time (on `Conflict`, wait 30 seconds and
retry). Keep one run under about 4 minutes by choosing fewer agents or runs.

### What the numbers mean

All times are seconds, measured from the jumpbox.

| Column | Meaning |
| --- | --- |
| First tool | How long until the agent started its first lookup. A cold agent session adds to this. `-` means it made no lookup. |
| First text | How long until the first words of the answer appeared. This is the wait a person feels. |
| Total | How long until the answer was complete. It includes the network, so it runs slightly above the Lab's own `elapsed_ms`. |
| Tokens | Total tokens the model reported. More tokens usually means a slower and costlier answer. |
| Triage | Auto-route only: time spent choosing the specialist. |
| Specialist | Auto-route only: time the chosen specialist took. Total is about Triage plus Specialist. |
| Note | `routed to <agent>` for Auto-route, or the failure (`HTTP 429` means the model is busy; try again later). |

With `Turns=2`, turn 1 starts a new agent session and turn 2 reuses it. Turn 2
should be faster, mainly in First tool. If it isn't, the session wasn't reused;
see [Agent session reuse](#agent-session-reuse).

### Baseline

Measured from the jumpbox, one run per agent, before the faster Auto-route
triage and session pre-warming work:

| Agent | Total |
| --- | --- |
| `document-intake` | 5.6 s |
| `customer-support-escalation` | 15.6 s |
| `finance-contract-control` | 23.2 s |
| `purchasing-order-assistant` | 20.6 s |
| `auto` (purchasing prompt) | 26.4 s: 5.5 s triage + about 21 s specialist |

Auto-route is slower than calling the specialist directly by about the triage
time, so the triage step is the first place to look when it feels slow.

Times move from run to run with model load. Use `Runs=3` and compare the
medians, not a single run. Check the Note column too: Auto-route can pick a
different specialist for the same prompt, which changes the specialist time.

## Terraform-managed alert delivery

Set `managed_alert_email_receivers` in ignored Lab deployment inputs to create
one common-schema action group attached to all three operational alerts
(output: `managed_alert_action_group_id`), optionally combined with external
`alert_action_group_ids`:

```hcl
managed_alert_email_receivers = {
  operations = "operations@example.invalid"
}
```

Names and addresses must be nonempty and unique (case-insensitive). Removing
all managed receivers plans deletion of the Lab-owned group; existing external
groups stay outside this state. Protect Terraform plans and state because they
store recipient addresses. Alert emails leave the private path and carry
resource IDs/log metadata — approve recipients and verify delivery in Azure
(these are infrastructure health alerts, never agent email tools).

## Budget alerts

Azure Monitor alerts cover health, not spend. Set `lab_budget` in ignored Lab
deployment inputs to create a monthly Cost Management budget on the Lab
resource group:

```hcl
lab_budget = {
  amount     = 150                    # Billing currency, per calendar month.
  start_date = "2026-06-01T00:00:00Z" # First day of the current or a later month.
  # contact_emails = ["finance@example.invalid"]
}
```

Alerts fire at 50%, 80%, and 100% actual spend plus 100% forecasted spend,
notifying operational action groups plus any `contact_emails` (planning fails
without a recipient) and setting `WORKBENCH_BUDGET_ALERTS_ENABLED=true` so the
Lab's **Performance & pricing** tab on **Evaluate** shows budget status. Budgets are free,
warn only (never stop resources or calls), lag spend by 8–24 hours, and cover
only the Lab resource group — Foundry, Cosmos DB, and network resource groups
need separate budgets. Leave `lab_budget` unset (default) to create no budget.

Model deployment capacity (`terraform/`, 1 unit = 1,000 TPM on Standard / Global
Standard) also caps spend. The Lab checks each chat turn against
[Model limits](lab-configuration-and-cost.md#model-limits) and returns HTTP 429
(`busy`, `Retry-After` 1–60 s) before calling an overloaded deployment — or
maps upstream model 429s the same way — logging metadata-only
`workbench_model_busy` (deployment, template, wait; no prompt text).

## Related content

- [The Lab](../workbench/README.md) · [Deploy the Lab](lab-deployment.md) · [Configuration & cost](lab-configuration-and-cost.md)
- [Observability integration (Azure AI Observatory)](observability-integration.md) · [Permissions](permissions.md) · [Credentials](credentials.md)
- [Platform plan verification](reference/platform-plan-verification.md) · [Documentation index](README.md)
