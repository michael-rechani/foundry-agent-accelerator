# Lab configuration, storage, and cost

[Home](../README.md) / [Docs](README.md) / [The Lab](../workbench/README.md) / Configuration, storage, and cost

This page is part of the [Lab guide](../workbench/README.md). Start here to find
out where each Lab setting comes from and how a change takes effect. It also
covers what the Lab stores, the limits it enforces, and what it costs to run.

## In this guide

- [Workspace configuration](#workspace-configuration)
- [Storage and cost](#storage-and-cost)
- [Model limits](#model-limits)

## Workspace configuration

`GET /api/config` supplies the visible title, selected default agent, per-agent
starter prompts, request limits, and client deadlines. The browser uses these
values, and it can't raise server limits. The endpoint doesn't return
credentials or private connection settings. The 15-second bootstrap deadline
lives in the browser, because the configuration isn't available yet at that
point.

The creation flow has a fixed shape. You select a prepared template, describe
the job, and review and edit its name and task instructions. Then you confirm
publication yourself. Preparation is deterministic template assembly, not a
model-generated agent or a conversation that edits deployed agents. There is no
arbitrary code/tool installer, live connector wizard, or in-place editor for
existing deployments.

| Setting | Authoritative source | How a change takes effect |
| --- | --- | --- |
| Job templates, draft defaults, example inputs, and fixed tool descriptions | [`agent_templates/`](../workbench/agent_templates) | Rebuild and redeploy the Lab. Existing created agents don't change. |
| Created-agent name and task instructions | Reviewed creation request saved in Cosmos DB | When an operator confirms publication, the instructions are captured in a new named hosted agent. Later chat prompts don't edit it. |
| Created-agent runtime policy and allowed tools | [`agent_runtime`](../workbench/agent_runtime), packaged by [`agent_publisher.py`](../workbench/agent_publisher.py) | Reviewed source change and Lab rollout. Existing published versions stay as they are. |
| Source inside a spec-card ready-to-deploy agent file | [`basic_agent_source`](../workbench/basic_agent_source), a vendored copy of [`basic-responses-agent`](../hosted-agents/basic-responses-agent), packaged by [`agent_bundle.py`](../workbench/agent_bundle.py) | Reviewed source change and Lab rollout. Files already downloaded don't change. The download makes no model call and sends nothing to Foundry. |
| Creation enablement, model, and operator-key verifier | Optional Lab Terraform inputs or server environment | Operator-managed rollout. You can't edit these in the browser. |
| Display name, description, getting-started guide, and starters | [`agents.json`](../workbench/agents.json) | Rebuild and redeploy the Lab. No agent publication is needed. |
| Foundry endpoint name and expected specialist receipts | `agent` and `tools` in [`agents.json`](../workbench/agents.json) | Rebuild and redeploy the Lab to point at a separately published, tested configuration. |
| Optional custom coordinator instructions and real tools | Selected [coordinator profile](reference/agent-profiles.md), when an operator deploys a custom coordinator instead of the live Lab's **Auto-Route** | Publish and test a new coordinator version. Editing the Lab catalog doesn't change runtime tools. |
| Specialist instructions | Flagship template JSON under [`workbench/agent_templates/agents/`](../workbench/agent_templates/agents) or [`basic-responses-agent/instructions.md`](../hosted-agents/basic-responses-agent/instructions.md), plus deployment configuration | Publish and test a new agent version. |
| Visible entries, default agent, and title | Lab Terraform inputs below. Local equivalents are `WORKBENCH_*` environment settings | Reviewed Lab rollout, or restart the local server. |

Deployed agent versions capture instructions and environment settings.
`AGENT_INSTRUCTIONS` overrides the runtime's default instruction file.
`SPECIALIST_CONFIG` overrides the coordinator's legacy specialist-name settings.
The Lab doesn't inspect or edit these live settings. Keep its endpoint/receipt
map aligned with the deployed profile. It isn't a second runtime tool registry.

| Configuration item | Limit or behavior |
| --- | --- |
| Optional `guidance` in `agents.json` | Contains `input`, `output`, `limits`, `delegation`, and `configuration`. Each value must be a nonempty string up to 1,200 trimmed characters. These are presentation text only. Older catalogs without guidance still load, with a message that the getting-started guide is unavailable. |
| Optional `model` in `agents.json` and `prebuilt_agent_models` overrides | The model deployment name each agent's hosted runtime actually uses. Keep it aligned with the active version, including during a staged rollout. The Lab only uses it to pick the per-model budget ([Model limits](#model-limits)); it doesn't change the hosted agent, and the browser never sees it. |
| Optional `prompts` arrays | Accept up to six entries. Each entry has `label` up to 80 characters and `text` up to 4,000 characters. Starters use sample inputs, and selecting one never submits it. |
| `visible_agents` | Controls direct access. Terraform validates IDs against `agents.json`, and the backend independently validates the deployed registry. |
| `default_agent` | Must be visible. When omitted, the first `visible_agents` entry is selected. Locally, use `WORKBENCH_DEFAULT_AGENT`. |
| `workspace_title` | Defaults to `Foundry Agent Lab`, with one to 80 printable characters. Locally, use `WORKBENCH_TITLE`. It updates the visible name and browser title without renaming Azure resources. |
| Optional `observability_url` (`WORKBENCH_OBSERVABILITY_URL`) | Optional `https://`-only dashboard URL (for example an Azure Managed Grafana dashboard from `azure-ai-observability`) that surfaces an **Open Observatory** link in the Lab's **Troubleshoot** view. Must include a valid host and no embedded credentials (`@` in the authority), whitespace, control characters, or backslashes. Leaving it unset (`null` or `""`) omits `WORKBENCH_OBSERVABILITY_URL`, keeps the link hidden, and creates zero extra Azure resources. See [Observability integration](observability-integration.md). |
| Optional `application_insights_id` and `telemetry_skip_hosted_agent_spans` | Optional ARM ID of the private, Entra-only Application Insights component from `terraform/monitoring`. When set, Terraform grants **Monitoring Metrics Publisher** on that component, mounts its connection string via a Container App secret (`APPLICATIONINSIGHTS_CONNECTION_STRING`), and sets metadata-only Entra OpenTelemetry environment variables. Set `telemetry_skip_hosted_agent_spans = true` when hosted agents also publish server-side `invoke_agent` spans directly via `agent_principal_ids`. Leaving `application_insights_id = null` omits all telemetry resources and variables with zero drift. See [Observability integration](observability-integration.md). |
| Optional `ai_gateway_openai_base_url` and `ai_gateway_token_scope` | Optional HTTPS APIM AI Gateway OpenAI v1 base URL (`https://<apim>.azure-api.net/ai-gateway/openai/v1`, injected as `AI_GATEWAY_OPENAI_BASE_URL`) and optional Entra v2 `.default` scope (`AI_GATEWAY_TOKEN_SCOPE`). When set, Lab direct model calls (`preview()` and Auto-Route `classify_intent()`) route through APIM using the Lab managed identity while `review()` stays directly on Microsoft Foundry Agent Service. `GET /api/config` exposes only `"ai_gateway_enabled": true\|false`. Leaving `ai_gateway_openai_base_url = null` omits both env vars with zero drift. See [APIM AI Gateway inference and MCP routing](ai-gateway.md). |

Rebuild the image after registry changes. Terraform title, default, and
visibility changes update the container environment settings through the
reviewed rollout. The UI has no administrative editor.

## Storage and cost

The Lab keeps its data in a dedicated `workbench/conversations` container. That
container lives in the platform's existing provisioned-throughput Cosmos DB
account, named by `cosmos_account_name`. Foundry's `enterprise_memory` database
is unchanged. The Lab identity has Cosmos Data Contributor on this container
only. It uses the existing private Cosmos endpoint and no account keys.

| Storage area | Configuration |
| --- | --- |
| Cosmos DB container | 400 RU/s dedicated throughput and default 30-day TTL. |
| Indexing | Review support adds a record-type index alongside agent ID and update time. Apply this additive index before deploying the review-enabled image. Transcript and evidence bodies aren't indexed. Listing created agents filters on the project, which isn't indexed yet, so Cosmos DB reads every created-agent record to answer it and its request-unit cost grows with total usage. Set `index_project_path = true` in the Lab's variables to index `/project/?`. It's off by default because it changes a shared container: Cosmos DB reindexes online with no downtime, and the one-time reindex uses some of the 400 RU/s ([#188](https://github.com/michael-rechani/foundry-agent-accelerator/issues/188)). The dev Lab turned it on in October 2026: the plan was 0 to add, 1 to change, 0 to destroy, it only added `/project/?`, and the next plan showed no changes. Measured there on 3 Oct 2026 with 52 fictional records, all removed afterward: the created-agent query cost 3.12 RU with 0, 5, 20 and 50 other-project records, while the same query filtered on an unindexed field grew from 2.95 to 4.92 RU. |
| Lists and reads | Chat and review lists are paged in batches of 20. Point reads load a selected record. |
| Created-agent records | They use the existing record-type index and override TTL, because a billable runtime must not lose its registry entry by expiry. Confirmed deletion removes the saved name and instructions and keeps a minimal idempotency tombstone. See [Publication, recovery, and deletion](agent-creation.md#publication-recovery-and-deletion). |

> [!WARNING]
> Live Foundry, hosted runtime, build, storage, monitoring, and model-token usage
> can incur Azure charges. A timeout, closed browser tab, or disabled creation
> setting doesn't stop an accepted remote mutation or hosted runtime.

The saved North Central US retail-rate assumption from the
[Azure Retail Prices API](https://prices.azure.com/api/retail/prices) is
USD 0.008/hour per `100 RU/s`. At 730 hours,
`4 * 0.008 * 730 = USD 23.36/month` for this container's throughput alone.
Confirm the applicable rate before budgeting, because this isn't a current
quote. The estimate covers provisioned capacity, not usage-based serverless
pricing. It leaves out storage, backups, discounts, taxes, model tokens,
Container Apps, registry/builds, and existing network resources.

### Front Door (optional, off by default)

Setting `enable_front_door = true` together with `approve_public_front_door = true`
([`workbench/infra/front-door.tf`](../workbench/infra/front-door.tf)) adds an
Azure Front Door **Premium** profile, which Private Link origins require. The
[Azure Retail Prices API](https://prices.azure.com/api/retail/prices) lists the
Premium base fee at USD 330/month per profile in the standard zones, so the profile
costs about `330 * 12 = USD 3,960/year` whether or not anyone uses it. Requests,
data transfer, WAF custom-rule evaluation and the Private Link connection are
billed on top. That is more than the Lab's other fixed costs, so turn it on only
for an approved test window and set `enable_front_door = false` afterward. The
figure is a list price, not a current quote. See
[Draft: Front Door limited to your own IP](ingress-access.md#draft-front-door-limited-to-your-own-ip)
and [#240](https://github.com/michael-rechani/foundry-agent-accelerator/issues/240).

**Measured on the dev Lab (profile created 6 Oct 2026).** Azure Cost Management
billed the Front Door service at about USD 10.65 a day from 8 to 11 Oct, which is
`330 / 31` and matches the list price. The total from 6 to 12 Oct was USD 60.32,
with the first and last days partial. Request and data-transfer charges were too
small to show at this traffic. Front Door added about 55 ms to a chat call. The
route took about 20 minutes to start answering, and origin health reached 100%
within three minutes of allowing Front Door's shared Private Link range. The profile stays billed until
`enable_front_door = false` is applied.

**Decision (12 Oct 2026).** Front Door stays up on the dev Lab with no end date, so
the roughly USD 10.65 a day (about USD 320 a month) is accepted. There is no
scheduled teardown. In the 2026-11-04 31-day Cost Management baseline
([#76](https://github.com/michael-rechani/foundry-agent-accelerator/issues/76)),
Front Door Premium (`afd-foundry-workbench`) totaled **USD 298.96**, making it
the Lab's largest single line item. If that decision changes, set
`enable_front_door = false` and apply through the approved private CI runner
workflow (or from an approved private host such as the optional jump box).

| Runtime area | Limit |
| --- | --- |
| Container Apps runtime | One warm 0.5-vCPU/1-GiB replica for responsiveness. Uvicorn limits connection/task concurrency to 32. |
| Agent execution | At most four concurrent requests and 20 requests/minute, including rejected input. Admission happens before the Lab reads bodies or calls dependencies. Agent execution keeps its 180-second deadline. |
| Per-model chat budget | Before a chat turn calls its model, the Lab checks that deployment's own limit. It answers 429 `busy` if the run would pass it. The Lab counts requests and estimated tokens over a sliding minute. Each deployment has its own count, so a busy `gpt-5.4` doesn't block `gpt-4.1`. A prebuilt agent joins in when `agents.json` declares its `model`. The limits come from the `model_limits` Terraform variable ([Model limits](#model-limits)). |
| History operations | Four concurrent requests and 60 requests/minute. History operations, including uploads and SDK retries, have a 35-second server deadline. Uploads also have a five-second deadline. The browser waits up to 45 seconds. |
| Created-agent APIs | Four concurrent requests and 120 requests/minute. New publication and deletion run one at a time. |
| Created-agent count | At most five nondeleted hosted agents by default, including unconfirmed or failed attempts. Each uses 0.5 CPU / 1 GiB and can incur hosted runtime/build costs as well as model charges. |
| Uploads and rejections | Every JSON-reading endpoint uses one streamed body reader with a five-second upload deadline. The size limits are 32 KiB for agent setups, 64 KiB for chat turns, and 512 KiB for saved conversations. The reader counts actual bytes, including chunked uploads, before adding each chunk to its buffer or parsing JSON. Oversized uploads return HTTP 413, and slow uploads return HTTP 408. Rate-limit rejections return HTTP 429 with `Retry-After: 60`. A chat request also returns 429 `busy` when the Lab's per-model budget refuses it or the model itself rejects it as over its limit. That response carries a `Retry-After` hint kept between 1 and 60 seconds. Responses are size-bounded. |

### Dev Lab baseline and cost controls

An approved read-only Cost Management `ActualCost` check on **2026-11-04**
([#76](https://github.com/michael-rechani/foundry-agent-accelerator/issues/76),
covering 2026-10-05 to 2026-11-04, 31 days with the final day partial) measured
the dev Lab resource group (`<dev-resource-group>`) at **USD 899.91**, of which
**USD 100.81** was Standard Azure Bastion (deleted `2026-11-04`). During the
steady post-Bastion window (`2026-10-22` to `2026-11-01`, with the jump box off),
`<dev-resource-group>` ran at roughly **USD 24.4/day (~USD 730/month)**, adding
about **USD 2.70/day** on days the jump box runs. Model tokens accounted for
**USD 9.55** (~1% of the resource group total). Two separate resource groups
outside `<dev-resource-group>` added **USD 18.13** (managed Container Apps
environment) and **USD 37.71** (self-hosted CI runner VM `<ci-runner-vm>`,
deallocated when idle, ~USD 0.19/hour) over the same period.

Current Terraform controls and dev Lab settings:

- **Azure Bastion (opt-in):** Removed from the core stack on `2026-11-04`
  (`#446`). Deploy [`terraform/bastion/`](../terraform/bastion/README.md) with
  `approve_bastion_public_ip = true` only when needed (~USD 7/day or ~USD
  210/month when running).
- **Azure AI Search:** The dev Lab runs on **Basic** (~USD 73/month, measured at
  USD 73.12 / USD 2.42 a day in `#76`, down from USD 351.79 for 30 days on
  Standard). `terraform/variables.tf` still defaults `ai_search_sku` to
  `standard` (one replica).
- **Jump box auto-shutdown:** Daily auto-shutdown defaults to `03:00 UTC`
  (`jumpbox_auto_shutdown` in `terraform/variables.tf`). New Terraform jumpboxes
  default to `StandardSSD_LRS`; the dev Lab disk-tier decision is paused in
  `#485`.
- **Monthly budget alert:** The optional `lab_budget` module
  ([`workbench/infra/budget.tf`](../workbench/infra/budget.tf), `#74`) is set on
  the dev Lab to **USD 1,250/month** (`foundry-workbench-monthly`, alerting at
  50%/80%/100% actual and 100% forecasted). Budget alerts are delayed
  notifications, not hard spending caps, and cover `<dev-resource-group>` only —
  excluding the managed Container Apps environment and runner VM resource groups
  (see [Budget alerts](lab-diagnostics.md#budget-alerts)).
- **Foundry `lab-baseline` RAI guardrails:**
  [`terraform/guardrails.tf`](../terraform/guardrails.tf) binds standard
  deployment content filters (`Microsoft.DefaultV2`, Blocking mode) to the
  Foundry model deployments at no separate fixed fee.

**Pending / approval-gated items in [#76](https://github.com/michael-rechani/foundry-agent-accelerator/issues/76):**

- Subscription-wide **Defender for Cloud** plan choice for Storage and Cosmos DB
  (USD 28.30 in the 2026-11-04 read; requires owner decision).
- Next 30-day post-Bastion **Cost Management baseline check** after
  **2026-12-04**.
- Optional **hosted-agent hourly cost measurement**
  ([#279](https://github.com/michael-rechani/foundry-agent-accelerator/issues/279),
  consolidated into `#76`), which requires separate billable approval.

See [Reference-environment budget and rates](../cost-comparison/platform-rates.md)
and [`scenario.deployed.json`](../cost-comparison/scenario.deployed.json) for the
full line-by-line baseline table and planning budget.

## Model limits

By default, the platform deploys **Model Router** (`model-router` `2025-11-18`,
`balanced` routing across 19 cost-controlled non-Preview models) exclusively
(`model_deployment = null`), and the Lab's `model_limits` Terraform variable
defaults to `{}` (so `WORKBENCH_MODEL_LIMITS` is omitted and only the Lab's
global caps apply). Per-deployment limits cannot account for Model Router's
internal routed-model choice, so calls to `model-router` stay bounded only by
the Lab's global caps unless you add an explicit `"model-router"` entry to
`model_limits` for the Router deployment itself.

Hosted agents on `model-router` send the
`Foundry-Features: ModelRouterControls=V1Preview` header (router deployments only)
so the router's adaptive session affinity keeps a conversation on one model while its
prompt cache is warm, and tool agents allow several independent tool calls in one
model step (`parallel_tool_calls`). Affinity is a preview feature and best-effort.

When a demo tool rejects its input (for example a wrong type or an unknown ID), the agent
returns the reason to the model as `{"status": "failed", "error": "..."}` so it can fix the
input on the next try. Without this, the framework shows only "Error: Function failed." and
stops the tool loop after three failures in a row.

When you deploy optional fixed models (`model_deployment` or
`additional_model_deployments`), each deployment has its own requests-per-minute
and tokens-per-minute limit, and the tokens limit is usually the one that runs
out first. The Lab's global cap of 20 chat turns a minute doesn't know which
model a turn uses. It can say busy too late for a small deployment and too early
for a large one. The per-model budget fixes that by checking the deployment the
turn will use, before any model call.

Set optional per-deployment limits with the `model_limits` Terraform variable,
which the Lab reads from `WORKBENCH_MODEL_LIMITS`. For example, if you deploy
fixed models, replace these example published limits (from the earlier fixed-model
dev tenant) with your own deployments' real limits and leave some headroom:

| Example fixed deployment | Requests per minute | Tokens per minute |
| --- | --- | --- |
| `gpt-5.4` | 100 | 10,000 |
| `gpt-4.1` | 50 | 50,000 |
| `gpt-5.4-mini` | 10 | 10,000 |

Leave `model_limits = {}` (the default) when relying on `model-router` and global
caps alone, or add entries only for deployments you actually configure (such as
`"model-router"` or opt-in fixed deployments). Terraform only passes the numbers
along. It doesn't request or change any Foundry quota.

The optional [evaluation judge deployment](../terraform/README.md#evaluation-judge-deployment)
(`gpt-5-mini`) is not used by the Lab or by any agent, so it needs no
`model_limits` entry. It is off by default, costs nothing while idle, and bills
only the tokens an evaluation run sends to it.

How the Lab counts a model request:

- A request is admitted when the deployment has fewer requests than its limit in the last
  minute and the estimated tokens of recent requests plus this one fit its tokens limit.
  A refused request counts toward nothing, and the answer tells the browser to try again
  after the oldest recent request leaves the minute.
- The token estimate is per template. It's the largest tokens (input plus output) for
  one case in that template's [scorecard](reference/library-scorecards.md), plus an estimate of
  the submitted prompt or conversation history (one token per three UTF-8 bytes).
  A template without a scorecard uses the largest recorded estimate. Preview tool
  loops admit each Responses API call separately, with the current accumulated
  instructions, tools and conversation history.
- A lone request that is bigger than the tokens limit still runs when the deployment
  is idle, so one large answer is never blocked forever. If a preview needs another
  model call after a lower requests-per-minute limit is reached, it returns `busy`
  with a retry hint instead of making that call.
- The deployment is the one the template's work type maps to (`agent_creation_models`)
  for a library preview, the model saved with the record for a created agent, and the
  optional `model` key on a prebuilt agent in `workbench/agents.json`, unless its
  Lab agent ID has an entry in `prebuilt_agent_models`. For example,
  `"model": "gpt-4.1"` charges that agent's chat turns and document-review runs to
  `gpt-4.1`. The Lab doesn't send `model` to the browser, and it must be a deployment
  name. A prebuilt agent with no `model` key has no known deployment here, so only the
  global caps apply to it. Set an override only after verifying that agent's active
  hosted version uses that deployment; it doesn't change the hosted version. The
  server equivalent is the JSON object `WORKBENCH_PREBUILT_AGENT_MODELS`.
- A document-review run is budgeted the same way when it starts or resumes. It uses the
  largest token estimate of any template, because a review isn't tied to one. A run the
  budget refuses answers `busy` before any model call and counts toward nothing.
- Per-deployment `model_limits` cannot account for **Model Router**'s internal model
  selection (`model_router_deployment` in `terraform/variables.tf`). By default,
  Model Router (`2025-11-18`) is deployed exclusively (`model_deployment = null`)
  using `balanced` routing across 19 cost-controlled non-Preview models that require
  zero extra deployments (USD 0 idle cost) and stay at or below the `gpt-4.1` cost tier
  (`<= $2.00` input and `<= $10.00` output per 1M tokens), excluding
  Preview models (including `DeepSeek-V4.1-Flash`, retiring `2026-12-15`, and
  `grok-4.6`), higher-cost/superseded, Anthropic Claude, Fireworks, unentitled,
  and retired models by default. The optional 7-model OpenAI triage subset
  (`model_router_triage_deployment`) routes GA `gpt-5.6-luna` and `gpt-6-luna`
  alongside `gpt-5.4-nano`, `gpt-5.4-mini`, `gpt-5-nano`, `gpt-5-mini`, and
  `gpt-4.1-nano`. [`scripts/prepare-fresh-install.ps1`](../scripts/prepare-fresh-install.ps1)
  also deploys this default 19-model `model-router` exclusively (leaving
  `model_deployment = null` and `agent_creation_model = null` so the Lab inherits
  `model-router` from `platform_state`); pass `-DisableModelRouter` only when you
  strictly want a single fixed model without Model Router. Because the default
  subset includes models beyond `gpt-4.1` and `gpt-4.1-mini`,
  `model_preview_encrypted_reasoning` omits `"model-router"` by default. Calls
  routed through Model Router are bounded only by the Lab's global caps unless a
  limit is explicitly configured for the Router deployment itself.
- **Auto-route triage speed:** The triage call is one short classification. When
  its deployment is a Model Router (the name contains `router`), the Lab pins the
  router to `gpt-4.1-mini` for that call only. It sends the header
  `Foundry-Features: ModelRouterControls=V1Preview` and a per-request
  `routing_config` (`mode: cost`, `models: ["gpt-4.1-mini"]`, no session
  affinity). Without the pin the router often picked a reasoning model, and triage
  took about 5.5 s (4.7 s to 38 s). With the pin it takes about 1.5 s. Set
  `WORKBENCH_TRIAGE_ROUTER_MODELS` to a comma-separated list of model names (up to
  8, names only, no versions) to change the pin. Set it to an empty value to turn
  the pin off. A plain model deployment never gets the header or `routing_config`.
  The pinned models must be in the router deployment's model subset. If Foundry
  rejects the pin with HTTP 400 (for example, the model is not available), the Lab
  logs `workbench_triage_router_pin_rejected`, retries once without the pin, and
  skips the pin for 5 minutes. Auto-route keeps working. The optional 7-model
  `model-router-triage` subset has no `gpt-4.1-mini`, so on that deployment set
  `WORKBENCH_TRIAGE_ROUTER_MODELS` to one of its models, or to empty. The
  specialist call that follows is not affected.- **Azure reference list prices and Model Router routing fee:** Model Router
  adds a `$0.14 / 1M` input-token routing fee (`Model Routers GL 1M Tokens` in
  Azure Retail Prices) on top of the underlying routed model's token rates.
  Saved Global Standard list rates for `westus3` (retrieved `2026-12-08`) live
  in [`evaluations/evidence/model-prices-2026-12.json`](../evaluations/evidence/model-prices-2026-12.json)
  and are surfaced opt-in under **Performance -> Token usage and cost -> Azure
  reference list prices**. Manual rates still never auto-apply; the collapsible
  reference panel provides one-click preset fill, per-model routed reference
  estimates (including the `$0.14 / 1M` routing fee and explicit callouts for
  unpriced models), and Voice Live GA list rates (`gpt-realtime-2.1` default,
  opt-in lower-cost `gpt-realtime-2.1-mini`, and `mai-transcribe-2` at
  `$0.54 / hour`). Newer standalone GA models in `westus3` not yet inside
  `model-router` `2025-11-18` (`gpt-6.2-sol`, `gpt-6.2-astra`,
  `DeepSeek-V4-Flash`, `DeepSeek-V4-Pro`, `grok-4.7`) are also listed in the
  pricing snapshot for fixed-deployment opt-in or future router upgrades once
  gated by live regression testing.
- Direct library previews support side-by-side model benchmarking against an
  operator-configured allowlist. `GET /api/config` exposes
  `library_preview.default_model` and `library_preview.benchmark_models` built in
  order from `agent_creation_model`, `agent_creation_models`, `model_limits` keys,
  and optional comma-separated `WORKBENCH_BENCHMARK_MODELS` (validated as
  deployment names). `POST /api/reviews` accepts an optional `"model"` string on
  direct preview requests only; unlisted deployments, invalid values, or overrides
  on non-preview agents are rejected with HTTP 400 (`invalid_request`). Valid
  overrides charge the selected deployment's budget, use its encrypted-reasoning
  setting, and record the selected deployment in logs and `model_observation`.
- The counts are in memory, like every other admission limit here.

Browsers show the same friendly try-again message for a Lab `busy` as for a model's
own. The Lab's `workbench_model_busy` log event records the deployment, template and
wait, never the prompt. How many people can use the Lab at the same time hasn't been
decided, so these limits aren't tuned to a head count. They protect each model's limit.

These admission limits are process-local, so don't increase workers or replicas
without distributed controls. Reused agent sessions are also process-local. With
more replicas, a follow-up that reaches another replica starts a new session.
Closing the tab, disabling new creation, or stopping the browser wait doesn't
stop an existing hosted runtime. To stop one, retire it.

## Related content

- [The Lab](../workbench/README.md)
- [Deploy the Lab](lab-deployment.md)
- [Lab diagnostics, alerts, and caching](lab-diagnostics.md)
- [Observability integration (Azure AI Observatory)](observability-integration.md)
- [APIM AI Gateway inference and MCP routing](ai-gateway.md)
- [Coordinator profiles](reference/agent-profiles.md)
- [Cost comparison](../cost-comparison/README.md)
- [Reference-environment budget and rates](../cost-comparison/platform-rates.md)
- [Documentation index](README.md)
