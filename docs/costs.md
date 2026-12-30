# What the Lab costs

[Home](../README.md) / [Docs](README.md) / Costs

Read this before you deploy the Foundry Agent Lab in your own Azure
subscription. It tells you what to expect each month, what each run costs,
and which settings change the bill.

**Where the numbers come from.** We measured our own dev Lab in West US 3
with a read-only Azure Cost Management query (`ActualCost`, December 2026),
grouped by service and resource group. It covers the last 30 full days
(30 November to 29 December) for the Lab's four resource groups: the Lab
itself, the runner, Terraform state and the Container Apps managed group.
That Lab was rebuilt on 18 December, so we turned its steady daily cost
(20 to 28 December) into monthly figures at 30.4 days a month. Prices are
pay-as-you-go list prices in US dollars, before tax, with no discounts,
reservations or credits. Your region, usage and Azure agreement change the
result. This isn't a quote; check the
[Azure pricing calculator](https://azure.microsoft.com/pricing/calculator/)
for your region.

## In this guide

- [Typical monthly cost](#typical-monthly-cost)
- [Optional add-ons](#optional-add-ons)
- [What a run costs](#what-a-run-costs)
- [Ways to save](#ways-to-save)
- [Keep an eye on it](#keep-an-eye-on-it)

## Typical monthly cost

A default install comes to about **$345 to $430 a month**: about $320 to
$365 of always-on services plus light model use. Most of it is fixed. It
bills whether or not anyone uses the Lab.

**Always on (fixed)**

| Service | What drives it | Per month |
| --- | --- | ---: |
| Container Apps | The Lab app: one 0.5-vCPU, 1-GiB replica that never scales to zero, plus any hosted agents you publish. | $73–85 |
| Azure AI Search | One Basic unit (`ai_search_sku = "basic"`, written by the install script). | $74 |
| Cosmos DB | Provisioned throughput: one Lab container at 400 RU/s and six Foundry agent-state containers on autoscale. Our dev Lab measured $67–91 with a second 400 RU/s container for saved runs ([add-ons](#optional-add-ons)). | $44–68 |
| Virtual Network | Private endpoints at about $7.30 each: seven in the Lab group (hosted agents, Cosmos DB, Search, storage, Key Vault, the registry and monitoring) and one for Terraform state storage, created by [`terraform/bootstrap/`](../terraform/bootstrap/README.md). | $58 |
| Container Registry | Premium, because a private endpoint needs it (`private_registry_enabled = true`). | $51 |
| Load Balancer | Created by Azure for the Lab's internal Container Apps environment, in its managed resource group. | $18 |
| Monitoring, DNS, logs, storage | Azure Monitor, private DNS zones, Log Analytics and the storage accounts. Storage was under $1 a month at our usage. | $5–10 |

**Usage-based**

| Service | What drives it | Light dev use per month |
| --- | --- | ---: |
| Foundry Models | Tokens for chat, runs and scoring. The default `model-router` deployment has no idle fee. | $10–50 |
| Foundry Tools | Foundry evaluation and tool calls. | about $12 |
| Log Analytics ingestion | Logs you collect. Fresh installs cap the platform workspace at 1 GB a day; the Lab's own workspace is fixed at 0.1 GB a day. | small |

**Not created by this repo, but likely on your bill.** Microsoft Defender
for Cloud plans are set per subscription. With the plans our subscription
has on, they added **$46 to $67 a month** for the Lab's resources, about
half of it on the Lab resource group.

**Our dev Lab for comparison.** It also runs Front Door Premium, the private
runner with its NAT gateway, and Defender, so it runs at about **$850 a
month**. Front Door alone is about $324 of that. Over the 30-day window its
four resource groups and subscription-level Defender cost $316, because the
rebuilt Lab ran for only 12 of those days.

| Resource group | What's in it | Per month |
| --- | --- | ---: |
| Lab | Most services above, plus Front Door, the NAT gateway and Defender for these resources | about $762 |
| Runner | Runner VM, its disk and Defender | about $48 |
| Terraform state | State storage, its private endpoint and Defender | about $22 |
| Container Apps managed group | Load balancer | about $18 |
| None (subscription level) | Defender | about $5 |

## Optional add-ons

Each is off by default and needs its own Terraform switch, and usually an
approval variable.

| Add-on | Switch | Per month |
| --- | --- | ---: |
| Egress Azure Firewall, Standard | `egress_firewall_mode = "create"` ([agent security](agent-security.md#1-network-egress-with-azure-firewall)) | about $913, plus $0.016 per GB processed |
| Egress Azure Firewall, Basic | `egress_firewall_sku_tier = "Basic"` | about $296 with its two public IPs, plus $0.065 per GB |
| Front Door Premium (public sign-in URL) | `enable_front_door` and `approve_public_front_door` | about $330, plus requests and data |
| Private runner VM | [`terraform/runner/`](../terraform/runner/README.md), `Standard_D4s_v5` | $0.192 for each hour it runs, plus about $7 for its disk; $16 of VM time over our 30-day window, about $35 a month at late-December use |
| NAT gateway for the runner | `enable_management_nat_gateway` and `approve_management_egress_public_ip`; billed in the Lab group | about $33, plus $0.045 per GB and about $4 for its public IP |
| Quality scores | `lab_evaluation_quality_scores_enabled` | at most about $0.031 per answer with a `gpt-5-mini` judge ([below](#what-a-run-costs)) |
| Saved evaluation runs | `lab_evaluation_durable_storage_enabled` | about $23 for one more 400 RU/s Cosmos DB container, plus storage |

You need the runner and its NAT gateway (or another approved private host)
to deploy from a private network, because the Lab's services have no public
endpoints. The runner deallocates itself after 30 idle minutes, so you pay
mostly while it runs jobs. Its disk bills all month.

Front Door must be Premium in this design: the Lab sits behind a private
endpoint, and only Premium can reach a Private Link origin. There's no
cheaper Front Door tier for it.

## What a run costs

Runs bill model tokens for the agent and, with quality scores on, for the
judge. Tools an agent calls on its own (such as search or code) can bill
separately and aren't in these figures. These are measured list-price costs
from our dev Lab.

| Run | Measured cost |
| --- | ---: |
| Quick Check, 6 questions | $0.004–0.008 |
| Standard Benchmark, 6 questions × 3 repeats | about $0.04 |
| Safety checks, per agent | $0.003–0.05 |
| Compare 2 versions × 5 questions × 3 repeats | about $0.012 |
| Quality scores on 6 answers (judge `gpt-5-mini`) | about $0.08 |

- **Quality scores** use four evaluators. With a `gpt-5-mini` judge that's
  about $0.0078 per call, so at most about $0.031 per answer
  ([#905](https://github.com/michael-rechani/foundry-agent-accelerator/issues/905)).
  By default the Lab picks the cheapest priced chat deployment as the judge;
  a pricier judge costs more.
- **Agent model cost** depends on which model Model Router picks for each
  question, so the same run can cost a bit more or less next time.
- **Per-run cap.** Each run has a cost cap, `lab_evaluation_cap_usd`.
  The Terraform default is **$1**; our dev Lab uses $2. The Lab checks its
  own list-price estimate of model and judge spend against the cap: a run
  whose worst case is over the cap can't start, and a running one stops
  before a question that could pass it. It isn't an Azure billing limit and
  doesn't cover separately billed agent tools ([cost cap](lab-evaluations.md)).
- **Drafting allowance.** When question drafting is on, each signed-in
  person can spend up to the per-run cap each UTC day on drafted questions.
- **Daily turn budget.** Each person gets 200 model turns a day and the
  whole Lab 1,000 ([daily limits](lab-configuration-and-cost.md#daily-limits-and-the-pause-switch)).

## Ways to save

| Lever | Saves per month | Tradeoff |
| --- | ---: | --- |
| Keep Front Door off (`enable_front_door = false`, the default) | about $330 | People reach the Lab over your private network (VPN, ExpressRoute or a jump box) instead of a public URL. |
| Use Search Basic, not Standard (`ai_search_sku = "basic"`) | about $170 | Fewer indexes and less storage. Azure can't change the tier in place: switching later replaces the service and its indexes, so choose before the first apply. The Terraform default is `standard`; the install script writes `basic`. |
| Remove the runner and NAT gateway when you aren't deploying | about $37 for the NAT gateway and its IP, plus the runner's disk (about $7) and run time | You need a private host again before your next deploy. |
| Turn off Defender for Cloud plans in a dev subscription | up to $46–67 at our plan mix | You lose threat detection on those resources. Keep them in production. |
| Cap the platform Log Analytics workspace (`log_analytics_daily_quota_gb = 1`, written by the install script) | protects against spikes | Most logs stop for the rest of the day once the cap is hit. |
| Public Basic registry (`private_registry_enabled = false` and `registry_public_network_access_enabled = true`) | about $46 | The registry becomes reachable from the internet. Needs explicit approval; not recommended. |

Settings that **won't** save much here:

- **Log retention.** Both workspaces already keep logs 30 days, inside the
  31 days Log Analytics includes at no extra charge.
- **Cosmos DB serverless.** Terraform has no setting for it. It would need a
  new Cosmos DB account, and we haven't tested it with the Lab.
- **Scaling the Lab to zero.** The Lab app keeps one replica so it answers
  quickly; there's no variable for this.

See [Lab configuration, storage, and cost](lab-configuration-and-cost.md#what-a-fresh-install-costs)
for the line-by-line list-price estimate.

## Keep an eye on it

- **Budget alert.** The install script requires a monthly budget and writes
  it as `lab_budget`. Terraform creates a Cost Management budget named
  `foundry-workbench-monthly` on the Lab resource group (our dev Lab uses
  $300). It alerts at 50%, 80% and 100% of actual spend and at 100% of
  forecast, to the alert action group and the email you gave. It's an
  alert, not a spending cap. Set it to your expected run
  rate from the tables above.
- **What the budget leaves out.** It covers only the Lab resource group.
  The runner's resource group, the state-storage group, the Container Apps
  managed group (its load balancer) and subscription-level Defender charges
  aren't included. In our dev Lab that's about $93 of the $855 a month (see
  the [resource group table](#typical-monthly-cost)).
- **See your costs.** In the Azure portal, open **Cost Management** >
  **Cost analysis**, pick your subscription, and group by **Service name**
  or **Resource group**. Use **Actual cost** for what you've been billed.
- **Data lags.** Usage shows up in Cost Management 8 to 24 hours after it
  happens, so a run's cost won't appear right away. The Lab shows each run's
  list-price estimate as soon as it finishes.

## Related content

- [Lab configuration, storage, and cost](lab-configuration-and-cost.md)
- [Zero to your first agent reply](zero-to-first-reply.md)
- [Production security for agents](agent-security.md)
- [Lab evaluations](lab-evaluations.md)
