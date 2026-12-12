# Lab diagnostics, alerts, and caching

[Home](../README.md) / [Docs](README.md) / [The Lab](../workbench/README.md) / Diagnostics, alerts, and caching

This page is part of the [Lab guide](../workbench/README.md). Read it when you
need to understand agent session reuse, trace a failed request, wire up alert
delivery or budget alerts, or see how the browser caches responses.

## In this guide

- [Agent session reuse](#agent-session-reuse)
- [Request and dependency diagnostics](#request-and-dependency-diagnostics)
- [Terraform-managed alert delivery](#terraform-managed-alert-delivery)
- [Budget alerts](#budget-alerts)
- [Browser caching](#browser-caching)

## Diagnostics and caching

### Agent session reuse

The cache holds at most 512 idle chat/agent sessions per process. Its default
10-minute window is absolute, measured from the call that created the session.
Successful follow-ups don't extend it. Capacity eviction removes the oldest
idle entry in cache insertion order, not the oldest saved conversation.

Taking a session removes it from the cache until that request completes. Two
overlapping requests for the same chat therefore can't lease the same session.
The second starts a separate session, and the last successful completion may
supply the next reusable session. Failure or cancellation discards the leased
session, not another request's successful lease. Restart, expiry, or eviction
means a cold start, not missing context, because every request still sends its
full bounded history with `store=false`. Reuse is a latency optimization, not
persistence, identity, or an authorization boundary.

`workbench_session` logs the checkout category (`hit`, `miss`, `expired`, or
`disabled`) and `cached_sessions`, the idle count **after** checkout.
`disabled` also covers requests without a chat thread, including document
reviews. A `miss` can mean a new chat, restart, eviction, or an overlapping
request, and the log can't tell you which. `workbench_session_eviction`
reports expired and capacity-evicted counts after a successful cache insertion.
These events contain no chat IDs, Foundry session IDs, agent names, or input.
They are process-local cache observations, not proof of model success or
measured cold-start savings. Use `workbench_request` for correlated outcomes.

### Request and dependency diagnostics

The backend emits JSON request metadata through the Uvicorn console logger:
server-generated correlation ID, route template, HTTP method, outcome, HTTP
status, and elapsed milliseconds. Caught Foundry/Cosmos failures include the
dependency name and exception class (`error_type`). Unexpected API failures
use `application` and return a generic HTTP 500. HTTP 5xx request events use
error severity. These are diagnostic categories, not proof of the root cause.
Elapsed time covers the whole request, not just the dependency call.
The backend doesn't log prompts, transcripts, bodies, raw URLs, headers,
credentials, exception messages, or tracebacks. API responses carry the
correlation ID, including history failures. Azure Container Apps (ACA)
console/system logs go to a dedicated Log Analytics workspace with 30-day
retention and a 0.1-GB daily ingestion cap. Workspace ingestion/query uses Azure
Monitor Private Link with public access disabled. Diagnostics use Azure
identity, not workspace shared keys. The cap can delay stopping ingestion and
isn't a hard billing limit. Retained logs and scheduled-query alerts incur Azure
charges.

At startup, every minute in the background, and on demand via
`GET /api/health/dependencies?refresh=1` (subject to a 5-second live-probe
cooldown, invoked by **Run live check** in **Developer tools** >
**Diagnostics** > **Overview** and **Troubleshoot**), the backend concurrently
probes three dependencies without generating model responses:

- **Foundry** (over Private Endpoint): acquires a managed-identity token and
  probes each configured agent endpoint, returning overall `foundry` readiness
  plus `foundry_detail` (`elapsed_ms`, `token_ms`, `read_ms`, `error_type`, and
  per-agent `agents` status, latency, and `error_type`).
- **Cosmos DB** (over Private Endpoint): executes an empty-result query,
  returning `cosmos` readiness plus `cosmos_detail` (`elapsed_ms`,
  `error_type`).
- **MCP tool plane**: checks the private `/api/mcp` tool catalog and configured
  knowledge mode (`curated` or `azure_ai_search`), returning `mcp` readiness
  plus `mcp_detail` (`elapsed_ms`, `tool_count`, `knowledge_mode`,
  `search_status`, `search_ms`, `error_type`).

The response caches results for `GET /api/health/dependencies` (returning
`probed_live: true` when `?refresh=1` ran a fresh probe) and returns HTTP 503
when Foundry or Cosmos is unavailable without exposing raw exception messages or
stack traces. Failed probes emit `workbench_dependency_failed` with the
dependency, exception class, and probe duration (`elapsed_ms`). A failed Foundry
probe also says which step it was in (`stage`: `token` for the managed-identity
sign-in, `read` for reading the agents) and how long each step ran (`token_ms`,
`read_ms`), so a stall can be placed before or after sign-in. Each successful
`workbench_dependencies` heartbeat logs the same timings as `foundry_ms`,
`foundry_token_ms`, `foundry_read_ms`, and `cosmos_ms`, so slow-but-passing
checks are visible too. Probes have no request ID because they run
outside a browser request. Every error body from the chat, history, agent, and
review APIs carries the same `request_id` as the `X-Correlation-ID` header. Use it to find a
failed API request's `workbench_request` event, and never collect submitted text
or operator keys to diagnose it. Foundry content-safety blocks return HTTP 400
with `outcome` set to `content_filtered` in `workbench_request`, with no
automatic retry or unguarded fallback and without logging prompts or responses.
When a created prompt-only agent returns two identical substantial bulleted
copies concatenated without a separator, the backend collapses the duplicate
copy and logs metadata-only `workbench_prompt_reply_duplicate_collapsed` without
answer text. A review that ends `agent_unavailable` or `content_filtered` also logs
`review_execution_error` with the exception class (`error_type`), so a code bug
is distinguishable from an outage or safety block. The Lab logs `review_execution` only after the
final save succeeds. Otherwise it logs `review_persistence_failed` instead.
`/healthz` remains process-only, so dependency outages don't cause restart
loops. These checks verify access, not model-generation quality or full Cosmos
CRUD.

Foundry probes have been seen failing in bursts of about 3 to 45 minutes.
Foundry's own request log showed those reads held about 35 seconds and then
answered with HTTP 408, so the stall was inside Foundry rather than in this
app's connection or sign-in. The probe's 5-second read limit is deliberate, because
it reports a stall as soon as it starts. See issue #126 for the evidence.

Azure Monitor raises alerts for five failures/throttles in five minutes, three
degraded dependency samples in five minutes, and no heartbeat in 15 minutes.
Alerts are visible in Azure Monitor. Set `alert_action_group_ids` to existing
action groups to deliver notifications, or let Terraform create an email action
group as shown below. No group or recipient is added by default.
Missing-heartbeat alerts also cover stalled ingestion or quota exhaustion, but
they can't tell these apart from an application outage.

For cross-user GenAI span analytics (P50/P95/P99 agent latency, MCP tool
performance, and provider token dashboards in Azure Managed Grafana), wire the
opt-in `application_insights_id`, `telemetry_skip_hosted_agent_spans`, and
`observability_url` inputs following
[Observability integration (Azure AI Observatory)](observability-integration.md).

#### Check the Foundry and Cosmos DB timings

To see how the dependency checks behaved, query the Lab's Log Analytics
workspace. The query is read-only and makes no model calls. The workspace is
reachable only through Private Link and has public query access disabled, so run
it from inside the private network, such as the jump box, signed in with Azure
identity. Replace `<lab-container-app-name>` with the Lab container app's name.

This query shows, per day, the failed checks (`workbench_dependency_failed`),
the heartbeats (`workbench_dependencies`), and the p50, p95, and maximum
Foundry check time in milliseconds (`foundry_ms`):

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

Use `contains`, not `has`, for these event names. `has` doesn't split on
underscores, so it silently returns no rows. The `p50`, `p95`, and `maxms`
columns are empty for days before revision 0000038, because `foundry_ms` and the
other timing fields exist only from that revision on.

To list single checks instead, keep the query down to the `extend ev` line and
replace the `summarize` and `order` lines. For checks over 5000 ms:

```kusto
| where todouble(p.foundry_ms) > 5000
| project TimeGenerated, foundry_ms = todouble(p.foundry_ms), foundry_token_ms = todouble(p.foundry_token_ms), foundry_read_ms = todouble(p.foundry_read_ms)
| order by TimeGenerated asc
```

For failed checks with their step and timings:

```kusto
| where ev == "workbench_dependency_failed"
| project TimeGenerated, dependency = tostring(p.dependency), error_type = tostring(p.error_type), stage = tostring(p.stage), token_ms = todouble(p.token_ms), read_ms = todouble(p.read_ms), elapsed_ms = todouble(p.elapsed_ms)
| order by TimeGenerated asc
```

Only failed Foundry checks have `stage`, `token_ms`, and `read_ms`. Those columns
are empty for Cosmos DB failures.

### Terraform-managed alert delivery

Set `managed_alert_email_receivers` in your ignored Lab deployment inputs to
create one action group and attach it to all three operational alerts:

```hcl
managed_alert_email_receivers = {
  operations = "operations@example.invalid"
}
```

Replace the example address with an approved recipient before planning. Receiver
names and addresses must be nonempty and unique, ignoring letter case. The group
uses the Azure Monitor common alert schema and inherits the Lab's resource group
and tags. `managed_alert_action_group_id` returns its ID after apply.

You can also supply `alert_action_group_ids` for centrally managed groups. The
configuration combines both sets without duplicate group IDs. Existing groups
remain owned outside this state. Don't configure the same group for creation
here unless you deliberately transfer its Terraform ownership. Removing all
managed receivers plans deletion of the Lab-owned group, so review that change
before applying.

Terraform plans and state store the recipient addresses, so protect those as
well as the local inputs. Alert messages can include resource identifiers and
operational log metadata, and they're delivered outside the private application
path. Approve recipients, delivery costs, and the rollout before enabling them,
and verify delivery from the approved Azure environment. Terraform validation
doesn't prove that mail reaches an inbox. These are infrastructure health
alerts, not agent tools for sending email or performing business actions.

Run `terraform -chdir=workbench/infra validate` after backend-free provider
initialization to check configuration validity. CI runs the same validation.
Native HCL monitoring tests aren't included; review the plan for action-group
and opt-out settings, then verify delivery only in an approved Azure environment.

### Budget alerts

Azure Monitor alerts cover health, not spend. To get told about spend, set
`lab_budget` in your ignored Lab deployment inputs. Terraform then creates a
monthly Cost Management budget on the Lab resource group:

```hcl
lab_budget = {
  amount     = 150                    # Billing currency, per calendar month.
  start_date = "2026-06-01T00:00:00Z" # First day of the current or a later month.
  # contact_emails = ["finance@example.invalid"]
}
```

The budget alerts at 50%, 80% and 100% of actual spend and when spend is
forecast to reach 100%. It notifies the operational action groups described
above, plus any `contact_emails`; planning fails if it has no recipient. It
also sets `WORKBENCH_BUDGET_ALERTS_ENABLED=true`, so the Lab's **Performance**
page says a budget is configured. Budgets are free, but they only warn you. They
don't stop resources or model calls. Cost data can arrive 8 to 24 hours after
the spend. The budget covers only the Lab resource group. Foundry, Cosmos DB or
network resources in other resource groups need their own budgets. The amount
and recipients are the owner's decision, and an apply changes infrastructure,
so get approval for both. Leave `lab_budget` unset (the default) to create no
budget.

The model deployment's capacity also limits spend. On Standard and Global
Standard deployments, each capacity unit is 1,000 tokens per minute, and the
Foundry configuration in `terraform/` sets it. Requests over the limit return
HTTP 429 instead of running. For example, capacity 10 limits a deployment to
10,000 tokens per minute. The Lab tries to answer first. It checks each chat turn
against that deployment's configured limit
([Model limits](lab-configuration-and-cost.md#model-limits)) and, when the turn
would pass it, answers `busy` before calling the model. If the model rejects a
request anyway, the Lab answers `busy` too. Either way it's HTTP 429
with a `Retry-After` of 1 to 60 seconds, and it asks the visitor to wait a
minute. It doesn't report a connection problem. A Lab-side refusal logs a
`workbench_model_busy` event with the deployment, template and wait, and no
prompt text. Look for it in the Lab logs to see which deployment is the busy one.
The Lab's Performance page lists which Lab actions are billable.

### Browser caching

API responses remain `no-store`. HTML revalidates, and fingerprinted static
assets use immutable caching. Responses over 1 KB are gzip-compressed when the
browser accepts it. No transcript data is written to browser persistent
storage. The elapsed timer renders independently of the conversation
transcript.

Before real user data, add validated user identity, owner-scoped authorization
on every history operation, appropriate retention and backup policies, and
operational monitoring. Network restriction alone isn't user authentication.

## Related content

- [The Lab](../workbench/README.md)
- [Deploy the Lab](lab-deployment.md)
- [Lab configuration, storage, and cost](lab-configuration-and-cost.md)
- [Observability integration (Azure AI Observatory)](observability-integration.md)
- [Platform plan verification](platform-plan-verification.md)
- [Troubleshooting](troubleshooting.md)
- [Documentation index](README.md)
