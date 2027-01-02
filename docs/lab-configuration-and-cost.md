# Lab configuration, storage, and cost

[Home](../README.md) / [Docs](README.md) / [The Lab](../workbench/README.md) / Configuration, storage, and cost

This page is part of the [Lab guide](../workbench/README.md). Start here to find
out where each Lab setting comes from and how a change takes effect. It also
covers what the Lab stores, the limits it enforces, and what it costs to run.

## In this guide

- [Workspace configuration](#workspace-configuration)
- [Storage and cost](#storage-and-cost)
- [Daily limits and the pause switch](#daily-limits-and-the-pause-switch)
- [Model limits](#model-limits)
- [Related content](#related-content)

## Workspace configuration

`GET /api/config` supplies the visible title, default agent, Auto-Route
availability, per-agent starters, request limits, and client deadlines. The
browser uses these values and can't raise server limits. The endpoint doesn't return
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
| Built-in Foundry endpoint name and expected specialist receipts | `agent` and `tools` in [`agents.json`](../workbench/agents.json) | Rebuild and redeploy the Lab to point at a separately published, tested configuration. |
| Linked Foundry versions | The operator's [Quick Check and Chat approval](lab-evaluations.md#add-a-tested-version-to-chat) in this project | No catalog edit or redeployment. The link pins one version. Auto-Route requires separate consent. |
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
| `visible_agents` | Controls which configured built-ins appear in the Lab's catalog. A Lab operator must [enable them for Chat](lab-conversations.md#choose-which-agents-can-answer-in-chat) separately. |
| `default_agent` | Must be in `visible_agents`; defaults to its first entry. New chats prefer **Auto-Route** when [available](lab-conversations.md#choose-which-agents-can-answer-in-chat). Otherwise they use this agent if enabled, then the first enabled agent. Don't set this to `auto`. Locally, use `WORKBENCH_DEFAULT_AGENT`. |
| `workspace_title` | Defaults to `Foundry Agent Lab`, with one to 80 printable characters. Locally, use `WORKBENCH_TITLE`. It updates the visible name and browser title without renaming Azure resources. |
| Optional `observability_url` (`WORKBENCH_OBSERVABILITY_URL`) | Optional `https://`-only dashboard URL (for example an Azure Managed Grafana dashboard from `azure-ai-observability`) that surfaces an **Open Observatory** link in the Lab's **Troubleshoot** view. Must include a valid host and no embedded credentials (`@` in the authority), whitespace, control characters, or backslashes. Leaving it unset (`null` or `""`) omits `WORKBENCH_OBSERVABILITY_URL`, keeps the link hidden, and creates zero extra Azure resources. See [Observability integration](observability-integration.md). |
| Optional `application_insights_id` and `telemetry_skip_hosted_agent_spans` | Optional ARM ID of the private, Entra-only Application Insights component from `terraform/monitoring`. When set, Terraform grants **Monitoring Metrics Publisher** on that component, mounts its connection string via a Container App secret (`APPLICATIONINSIGHTS_CONNECTION_STRING`), and sets metadata-only Entra OpenTelemetry environment variables. Set `telemetry_skip_hosted_agent_spans = true` when hosted agents also publish server-side `invoke_agent` spans directly via `agent_principal_ids`. Leaving `application_insights_id = null` omits all telemetry resources and variables with zero drift. See [Observability integration](observability-integration.md). |
| Optional `ai_gateway_openai_base_url` and `ai_gateway_token_scope` | Optional HTTPS APIM AI Gateway OpenAI v1 base URL (`https://<apim>.azure-api.net/ai-gateway/openai/v1`, injected as `AI_GATEWAY_OPENAI_BASE_URL`) and optional Entra v2 `.default` scope (`AI_GATEWAY_TOKEN_SCOPE`). When set, Lab direct model calls (`preview()` and Auto-Route `classify_intent()`) route through APIM using the Lab managed identity while `review()` stays directly on Microsoft Foundry Agent Service. `GET /api/config` exposes only `"ai_gateway_enabled": true\|false`. Leaving `ai_gateway_openai_base_url = null` omits both env vars with zero drift. See [APIM AI Gateway inference and MCP routing](ai-gateway.md). |
| `daily_turns_per_caller` (`WORKBENCH_DAILY_TURNS_PER_CALLER`) and `daily_turns_per_lab` (`WORKBENCH_DAILY_TURNS_PER_LAB`) | The most model turns one caller, and the whole Lab, can use in a UTC day. Unset uses the default: 200 per caller and 1,000 per Lab. `0` means unlimited. Use a whole number from 0 to 1,000,000. Terraform always sets both, so its defaults are the same. See [Daily limits and the pause switch](#daily-limits-and-the-pause-switch). |
| `lab_paused` (`WORKBENCH_PAUSED`) | `true` pauses the Lab: it refuses new model turns and voice sessions and still serves its pages and saved chats. Unset or `false` leaves the Lab running. Any other value stops the Lab from starting. See [Daily limits and the pause switch](#daily-limits-and-the-pause-switch). |

Rebuild the image after changes to `agents.json`. Terraform title, default, and
visibility changes update the container environment settings through the
reviewed rollout. Operators can change [Chat availability](lab-conversations.md#choose-which-agents-can-answer-in-chat) in **Browse agents**.

## Storage and cost

The Lab keeps its data in a dedicated `workbench/conversations` container. That
container lives in the platform's existing provisioned-throughput Cosmos DB
account, named by `cosmos_account_name`. Foundry's `enterprise_memory` database
is unchanged. The Lab identity has Cosmos Data Contributor on this container
only. It uses the existing private Cosmos endpoint and no account keys.

| Storage area | Configuration |
| --- | --- |
| Cosmos DB container | 400 RU/s dedicated throughput and default 30-day TTL. |
| Indexing | Review support adds a record-type index alongside agent ID and update time. Apply this additive index before deploying the review-enabled image. Transcript and evidence bodies aren't indexed. Listing created agents filters on the project, which isn't indexed yet, so Cosmos DB reads every created-agent record to answer it and its request-unit cost grows with total usage. Set `index_project_path = true` in the Lab's variables to index `/project/?`. It's off by default because it changes a shared container: Cosmos DB reindexes online with no downtime, and the one-time reindex uses some of the 400 RU/s ([index issue](https://github.com/michael-rechani/foundry-agent-accelerator/issues/188)). The dev Lab turned it on in October 2026: the plan was 0 to add, 1 to change, 0 to destroy, it only added `/project/?`, and the next plan showed no changes. Measured there on 3 Oct 2026 with 52 test records, all removed afterward: the created-agent query cost 3.12 RU with 0, 5, 20 and 50 other-project records, while the same query filtered on an unindexed field grew from 2.95 to 4.92 RU. |
| Lists and reads | Chat and review lists are paged in batches of 20. Point reads load a selected record. |
| Chat availability | One shared record per project keeps enabled IDs and version links, including the tested deployment, run ID and routing choices. It contains no prompts, instructions or tool credentials and has no expiry. Disabling a link retains its identity for saved chats and clears its routing consent. |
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
and the [Front Door Premium issue](https://github.com/michael-rechani/foundry-agent-accelerator/issues/240).

**Measured on the author's reference Lab (profile created 6 Oct 2026).** Azure Cost Management
billed the Front Door service at about USD 10.65 a day from 8 to 11 Oct, which is
`330 / 31` and matches the list price. The total from 6 to 12 Oct was USD 60.32,
with the first and last days partial. Request and data-transfer charges were too
small to show at this traffic. Front Door added about 55 ms to a chat call. The
route took about 20 minutes to start answering, and origin health reached 100%
within three minutes of allowing Front Door's shared Private Link range. The profile stays billed until
`enable_front_door = false` is applied.

**Decision (12 Oct 2026).** The author's reference Lab keeps Front Door up with no
end date and accepts roughly USD 10.65 a day (about USD 320 a month). In a 31-day
Cost Management read that ended on 2026-11-04, Front Door Premium came to
**USD 298.96**, the largest single line of that Lab. That is the author's choice
for one environment. Your install has Front Door off. If you turn it on and later
don't want it, set `enable_front_door = false` and apply through your approved
private runner or private host.

| Runtime area | Limit |
| --- | --- |
| Container Apps runtime | One warm 0.5-vCPU/1-GiB replica for responsiveness. Uvicorn limits connection/task concurrency to 32. |
| Agent execution | At most four concurrent requests and 20 requests/minute, including rejected input. Admission happens before the Lab reads bodies or calls dependencies. Agent execution keeps its 180-second deadline. |
| Per-model chat budget | Before a chat turn calls its model, the Lab checks that deployment's own limit. It answers 429 `busy` if the run would pass it. The Lab counts requests and estimated tokens over a sliding minute. Each deployment has its own count, so a busy `gpt-5.4` doesn't block `gpt-4.1`. A prebuilt agent joins in when `agents.json` declares its `model`. The limits come from the `model_limits` Terraform variable ([Model limits](#model-limits)). |
| Daily turn budget | Each caller gets 200 model turns a UTC day and the whole Lab gets 1,000. A turn over its limit gets 429 `daily_limit_caller` or `daily_limit_lab`, with a `Retry-After` for the next midnight UTC, and no model call. See [Daily limits and the pause switch](#daily-limits-and-the-pause-switch). |
| History operations | Four concurrent requests and 60 requests/minute. History operations, including uploads and SDK retries, have a 35-second server deadline. Uploads also have a five-second deadline. The browser waits up to 45 seconds. |
| Created-agent APIs | Four concurrent requests and 120 requests/minute. New publication and deletion run one at a time. |
| Created-agent count | At most five nondeleted hosted agents by default, including unconfirmed or failed attempts. Each uses 0.5 CPU / 1 GiB and can incur hosted runtime/build costs as well as model charges. |
| Uploads and rejections | Every JSON-reading endpoint uses one streamed body reader with a five-second upload deadline. The size limits are 32 KiB for agent setups, 64 KiB for chat turns, and 512 KiB for saved conversations. The reader counts actual bytes, including chunked uploads, before adding each chunk to its buffer or parsing JSON. Oversized uploads return HTTP 413, and slow uploads return HTTP 408. Rate-limit rejections return HTTP 429 with `Retry-After: 60`. A chat request also returns 429 `busy` when the Lab's per-model budget refuses it or the model itself rejects it as over its limit. That response carries a `Retry-After` hint kept between 1 and 60 seconds. Responses are size-bounded. |

### What a fresh install costs

These are **estimates, last checked 2026-12-19**. They are list prices in USD for
West US 3 (the region [`scripts/prepare-fresh-install.ps1`](../scripts/prepare-fresh-install.ps1)
writes), for 730 hours a month, before tax, discounts, reservations and Azure
credits. They aren't a quote or a bill. Rates come from the public
[Azure Retail Prices API](https://prices.azure.com/api/retail/prices) unless the
last column says otherwise. Check your own region in the
[Azure pricing calculator](https://azure.microsoft.com/pricing/calculator/) before
you budget.

**Created by a default install**

| Item | What the defaults create | Estimate (USD/month) | Source and confidence |
| --- | --- | ---: | --- |
| [Azure AI Search](https://azure.microsoft.com/pricing/details/search/) | One replica. `prepare-fresh-install.ps1` writes `ai_search_sku = "basic"`. The Terraform default in `terraform/variables.tf` is `standard`. | Basic about 74; Standard (S1) about 245 | Retail API: USD 0.101 and 0.336 per hour. See [Search tier](#search-tier). |
| [Container Registry](https://azure.microsoft.com/pricing/details/container-registry/) | Premium, because `private_registry_enabled` defaults to true and a private endpoint needs it. | about 50 | Retail API: USD 1.6666 a day, plus USD 0.10/GB-month of images. |
| [Container Apps](https://azure.microsoft.com/pricing/details/container-apps/) (the Lab) | One replica of 0.5 vCPU and 1 GiB, always on (`min_replicas = 1`). | about 12 idle to about 39 always busy | Retail API per-second rates for the Consumption plan. Any monthly free grant isn't subtracted. The Lab is mostly idle. |
| [Cosmos DB](https://azure.microsoft.com/pricing/details/cosmos-db/autoscale-provisioned/), Lab container | 400 RU/s provisioned. | about 23 | Retail API: USD 0.008 per 100 RU/s-hour. Storage and backup are extra but small. |
| Cosmos DB, Foundry agent state | Containers that Foundry's agent service creates in the same account. | about 52 | The repo's cost model assumes six containers at 100 RU/s autoscale at USD 0.012 per 100 RU/s-hour ([platform rates](../cost-comparison/platform-rates.md)). The container count and the rate weren't re-checked. |
| [Private endpoints](https://azure.microsoft.com/pricing/details/private-link/) | About eight, for Foundry, Cosmos DB, storage, Search, the registry and monitoring. | about 58, plus USD 0.01 per GB processed | Retail API: USD 0.01 an hour each. The count is the repo's cost-model assumption. |
| [Load Balancer](https://azure.microsoft.com/pricing/details/load-balancer/) | Azure creates it for the Lab's internal Container Apps environment. | about 18 | Measured in our dev Lab ([What the Lab costs](costs.md#typical-monthly-cost)), not calculated from rates. |
| Storage, Log Analytics, private DNS zones, other small meters | State and agent storage, a Log Analytics workspace, private DNS zones. | about 13 | Measured in the reference month below, not calculated from rates. |
| Foundry account, project and `model-router` deployment | Pay-as-you-go (`GlobalStandard`) deployment. | 0 when idle | Billed on tokens only. See [Model tokens](#model-tokens). |

**Budget with the figure in [What the Lab costs](costs.md#typical-monthly-cost):
USD 345 to 430 a month** with Search on Basic, made of USD 320 to 365 of
always-on services plus light model use. It comes from what our dev Lab
measured. The list-price lines above are a cross-check: they come to about USD
300 to 325 before model tokens, lower mainly because they assume a mostly idle
Lab and don't price hosted agent runtime. With Search on Standard, add about USD
170. The reference month below had matching lines (excluding tokens) of about
USD 353, and its Container Apps line also included a hosted agent.

**Off by default.** Each one needs an explicit Terraform switch, and most need an
explicit approval variable as well.

| Item | Switch | Estimate (USD/month) | Source and confidence |
| --- | --- | ---: | --- |
| [Windows jump box](https://azure.microsoft.com/pricing/details/virtual-machines/windows/) | `enable_jumpbox`, size `Standard_B2s`, shuts down at 03:00 UTC daily | up to about 36 if it ran all month, less with auto-shutdown; disk and network card extra | Retail API: USD 0.0496 an hour. |
| [NAT gateway](https://azure.microsoft.com/pricing/details/azure-nat-gateway/) and static public IP | `enable_management_nat_gateway`; the runner requires it | about 33 plus USD 0.045 per GB processed, and about 4 for the IP | NAT rate from the repo's saved assumptions (not re-checked). IP: Retail API, USD 0.005 an hour. |
| [Azure Bastion](https://azure.microsoft.com/pricing/details/azure-bastion/) Standard | [`terraform/bastion/`](../terraform/bastion/README.md), `approve_bastion_public_ip = true` | about 212, plus about 4 for the IP | Retail API: USD 0.29 an hour. |
| [Runner VM](https://azure.microsoft.com/pricing/details/virtual-machines/linux/) | [`terraform/runner/`](../terraform/runner/README.md), `Standard_D4s_v5` Linux with a 128 GB disk; it deallocates itself when idle | about 140 if it ran all month; USD 0.192 for each hour it runs | Retail API. Disk is extra. |
| Front Door Premium | `enable_front_door` and `approve_public_front_door` | about 330 | See [Front Door](#front-door-optional-off-by-default). |
| [API Management](https://azure.microsoft.com/pricing/details/api-management/) Standard v2 | `enable_api_management` and `approve_public_api_management` | about 700 | Retail API: USD 0.9589 an hour for one unit. |
| Hosted agent runtime | Publishing agents from the Lab | Not priced here | Billed while running. No rate was measured. |

#### Search tier

Azure can't change an existing Search service's tier in place, so switching
`ai_search_sku` later replaces the service and any indexes in it. Pick the tier
before the first apply.

- **Basic** is the cheaper tier. It allows up to three replicas and costs about
  USD 74 a month at one replica.
- **Standard** costs about USD 170 a month more at one replica and allows up to
  12 replicas. The [Search pricing page](https://azure.microsoft.com/pricing/details/search/)
  lists each tier's storage and index limits. Choose Standard when you expect to
  index more than Basic allows.
- One replica has no availability SLA on either tier. More replicas multiply the
  cost, because each one bills as a full search unit.

This repo hasn't decided on a default. `prepare-fresh-install.ps1` writes `basic`.
If you run Terraform without that script, the variable defaults to `standard`, so
set `ai_search_sku` yourself. The author's reference environment measured USD 351.79
for 30 days on Standard, more than the one-unit list price above, and USD 73.12
on Basic. The cause of the gap wasn't investigated, so use the pricing page rather
than either number.

#### Model tokens

The default deployment is `model-router` with `GlobalStandard`. It has no fixed
fee while idle. Model Router bills a routing charge on input tokens and then the
token rates of whichever model it picks, so the cost depends on what you ask. No
retail-API meter for the router was found here, so there is no estimate. See the
[Foundry Models pricing page](https://azure.microsoft.com/pricing/details/ai-foundry-models/microsoft/).
For scale, the reference month below spent USD 9.55 on tokens during light
testing.

#### One real month for reference

This is one author-owned environment, not a typical customer. A read-only Cost
Management `ActualCost` query covered 2026-10-05 to 2026-11-04 (31 days) for the
Lab's resource group. It totaled **USD 899.91**, made of:

| Line | USD |
| --- | ---: |
| Front Door Premium (off by default in a fresh install) | 298.96 |
| Azure Bastion (removed from the core stack on 2026-11-04; now optional) | 100.81 |
| Container Apps (the Lab and one hosted agent) | 78.32 |
| Jump box VM (on 11 days) | 75.47 |
| Cosmos DB | 75.19 |
| AI Search (Basic) | 73.12 |
| Virtual network, including private endpoints | 63.32 |
| Container Registry (Premium) | 50.14 |
| NAT gateway | 33.54 |
| Defender for Cloud (subscription-wide plans) | 28.30 |
| Model tokens | 9.55 |
| Storage, Monitor, DNS, Log Analytics and other | 13.20 |

The self-hosted runner VM and the managed Container Apps environment sit in other
resource groups and added USD 37.71 and USD 18.13 over the same period. The full
table and the planning budget are in
[Reference-environment budget and rates](../cost-comparison/platform-rates.md) and
[`scenario.deployed.json`](../cost-comparison/scenario.deployed.json).

### Dev Lab baseline and cost controls

The reference month above is the dev Lab baseline. The managed Container Apps
environment and the runner VM sit outside the Lab resource group, so the Lab
group's budget and cost views don't include them. These controls apply to any
install.

- **Budget alert.** `prepare-fresh-install.ps1` requires `-MonthlyBudget`,
  `-BudgetRecipient` and `-BudgetStartDate` and writes them as the Lab's
  `lab_budget` ([`workbench/infra/budget.tf`](../workbench/infra/budget.tf)). It
  alerts at 50%, 80% and 100% of actual spend and at 100% of forecast. Alerts are
  delayed notifications, not spending caps, and cover the Lab resource group only.
  They exclude the managed Container Apps environment and the runner VM's
  resource group (see [Budget alerts](lab-diagnostics.md#budget-alerts)).
- **Jump box auto-shutdown.** `jumpbox_auto_shutdown` in `terraform/variables.tf`
  defaults to `03:00 UTC`. New jump boxes use `StandardSSD_LRS` disks.
- **Runner idle shutdown.** The runner VM deallocates itself after
  `idle_shutdown_minutes` with no job (default 30 in
  [`terraform/runner/variables.tf`](../terraform/runner/variables.tf)).
- **Log Analytics daily cap.** `dailyQuotaGb` comes from the
  `log_analytics_daily_quota_gb` variable. It defaults to `-1` (no cap) so an
  existing deployment doesn't change, and fresh installs set `1`. With no cap, a
  noisy workload can raise the bill, so watch the workspace's ingestion in Cost
  Management. A cap stops most log ingestion until the next daily reset
  ([Hardening options](../terraform/README.md#hardening-options)).
- **Guardrails.** [`terraform/guardrails.tf`](../terraform/guardrails.tf) binds the
  standard content filters (`Microsoft.DefaultV2`, Blocking mode) to the Foundry
  model deployments at no separate fixed fee.
- **Subscription-wide Defender for Cloud plans** aren't managed by this repo.
  They were USD 28.30 in the reference month. Decide on them separately.

## Daily limits and the pause switch

Without sign-in, anyone who can open the Lab spends the owner's model money. The
Lab has two protections for that: a daily turn budget and a pause switch. Both
live in the Lab process. They're a safety net, not a billing cap.

**Daily turn budget.** Each model turn counts once, after the Lab has checked the
request. Auto-Route counts as one turn. The agent test, test-run, revision and
prompt-agent try calls count too, because they call a model. Voice sessions and
document text extraction don't count. A turn that gets a `busy` answer (the
Lab's own, or the model's) is given back.

| Setting | Terraform variable | Environment setting | Default |
| --- | --- | --- | --- |
| Turns per caller per day | `daily_turns_per_caller` | `WORKBENCH_DAILY_TURNS_PER_CALLER` | 200 |
| Turns for the whole Lab per day | `daily_turns_per_lab` | `WORKBENCH_DAILY_TURNS_PER_LAB` | 1,000 |
| Pause the Lab | `lab_paused` | `WORKBENCH_PAUSED` | `false` |

- **Unset** uses the default above. **`0`** means unlimited, so use it only for a
  trusted demo. Use a whole number from 0 to 1,000,000. Anything else (a negative
  number, text, or a larger number) stops the Lab from starting, so a typo can't
  quietly remove the limit.
- The defaults fit a presenter-led demo: 200 turns is far more than one person
  uses in a day, and 1,000 stops a runaway script. Raise them for a workshop and
  lower them for a customer Lab.
- **Who is a caller.** With Entra sign-in on, the caller is the signed-in user's
  object ID. With sign-in off, the Lab can't tell people apart, and it doesn't
  trust any header the browser sends, so every caller shares one `anonymous`
  bucket. Then the per-caller limit acts as a second Lab-wide limit. Turn on
  [Entra sign-in](lab-pages-and-access.md#turn-on-entra-sign-in) to give each
  person their own budget.
- **When it resets.** The count starts over at 00:00 UTC. A refused turn gets
  429 with `daily_limit_caller` or `daily_limit_lab`, and a `Retry-After` for the
  seconds until then. The browser shows a plain message and no retry countdown.

**Counters are in memory, per replica.** Each replica counts on its own, so with
more than one replica the real cap is **replicas times the limit**. Today
`max_replicas` is 1, so you get one times the limit (200 per caller and 1,000
for the Lab). Restarting the Lab, or making a new revision (including changing a
setting here), resets the counts to zero. The Lab doesn't keep them in Cosmos DB,
so there's no shared counter to fail open or closed.

**Pause switch.** When `WORKBENCH_PAUSED` is `true`, the Lab answers new model
turns with 503 "The Lab is paused by its owner" and closes new voice sessions.
It still serves its pages, `/api/config` and saved chats, and the warm-up call
quietly does nothing. It doesn't stop agent creation or agents that already
exist. For those, see [Stop everything fast](governance.md#stop-everything-fast).

You can flip it without a rebuild, but not instantly. In Azure Container Apps an
environment variable change makes a new revision, which takes about a minute to
start:

```powershell
az containerapp update -g <lab-rg> -n <lab-app> --set-env-vars WORKBENCH_PAUSED=true
```

Set it back to `false` to resume. Terraform owns this setting, so the next apply
puts back whatever `lab_paused` says. To make a pause last, set
`lab_paused = true` in your tfvars and apply `workbench/infra`.

The pause switch also refuses new runs from [Evaluate an agent from the Lab](lab-evaluations.md), and each question
of such a run counts as one turn in these daily limits.

## Model limits

By default, the platform deploys **Model Router** (`model-router` `2025-11-18`,
`balanced` routing across 17 cost-controlled non-Preview models) exclusively
(`model_deployment = null`), and the Lab's `model_limits` Terraform variable
defaults to `{}` (so `WORKBENCH_MODEL_LIMITS` is omitted and only the Lab's
global caps apply). Per-deployment limits cannot account for Model Router's
internal routed-model choice, so calls to `model-router` stay bounded only by
the Lab's global caps unless you add an explicit `"model-router"` entry to
`model_limits` for the Router deployment itself.

Hosted agents on `model-router` send the
`Foundry-Features: ModelRouterControls=V1Preview` header (router deployments only)
so the router's adaptive session affinity keeps a conversation on one model while its
prompt cache is warm. Affinity is a preview feature and best-effort. On a router, tool
agents ask for one tool call per model step (`parallel_tool_calls` off): when the router
returns several tool calls at once, it names neither the model nor its routing trace for
that step, so the Lab can't price it exactly (#985). Agents on any other deployment allow
several independent tool calls in one step.

"On a router" means the deployment's model, not its name. The Lab and the hosted-agent
publishers read the deployment and set `FOUNDRY_MODEL_IS_ROUTER` to `true` when its model is
`model-router`, so a renamed router deployment (say `production-balanced`) is still a router
and a pinned `gpt-4.1-router-fallback` is not. The header, the routing middleware and the
one-tool-call rule all follow that flag. Agents published before the flag existed fall back to
the deployment name starting with `model-router`, the same rule the Lab's pricing uses.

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
- A linked version uses the deployment recorded by its Quick Check for the
  per-model budget. The Lab checks that deployment again before each turn.
  Tool fees, container compute and unreported model calls aren't included.
- A document-review run is budgeted the same way when it starts or resumes. It uses the
  largest token estimate of any template, because a review isn't tied to one. A run the
  budget refuses answers `busy` before any model call and counts toward nothing.
- Per-deployment `model_limits` cannot account for **Model Router**'s internal model
  selection (`model_router_deployment` in `terraform/variables.tf`). By default,
  Model Router (`2025-11-18`) is deployed exclusively (`model_deployment = null`)
  using `balanced` routing across 17 cost-controlled non-Preview models that require
  zero extra deployments (USD 0 idle cost) and stay at or below the `gpt-4.1` cost tier
  (`<= $2.00` input and `<= $10.00` output per 1M tokens), excluding
  Preview models (including `DeepSeek-V4.1-Flash`, whose listed retirement date,
  `2026-12-15`, has passed, and
  `grok-4.6`), higher-cost/superseded, Anthropic Claude, Fireworks, unentitled,
  and retired or retiring models by default. The optional six-model OpenAI triage subset
  (`model_router_triage_deployment`) routes GA `gpt-5.6-luna` and `gpt-6-luna`
  alongside `gpt-5.4-nano`, `gpt-5.4-mini`, `gpt-5-mini`, and
  `gpt-4.1-nano`. [`scripts/prepare-fresh-install.ps1`](../scripts/prepare-fresh-install.ps1)
  also deploys this default 17-model `model-router` exclusively (leaving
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
  skips the pin for 5 minutes. Auto-route keeps working. The optional six-model
  `model-router-triage` subset has no `gpt-4.1-mini`, so on that deployment set
  `WORKBENCH_TRIAGE_ROUTER_MODELS` to one of its models, or to empty. The
  specialist call that follows is not affected.
- **Azure reference list prices and Model Router routing fee:** Model Router
  adds a `$0.14 / 1M` input-token routing fee (`Model Routers GL 1M Tokens` in
  Azure Retail Prices) on top of the underlying routed model's token rates.
  Saved Global Standard list rates for `westus3` (retrieved `2026-12-08`) live
  in [`workbench/benchmark_core/data/model-prices-2026-12.json`](../workbench/benchmark_core/data/model-prices-2026-12.json)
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
