# Reference-environment budget and rates

[Home](../README.md) / [Cost comparison](README.md) / Platform rates

Here are the saved rate assumptions behind
`scenario.deployed.json`, for operators and architects who need to copy the
reference budget, refresh prices, or reconcile it with an approved scope.

> [!IMPORTANT]
> These are saved assumptions and operational notes for one reference
> environment, not a live inventory or requirements for every deployment. They
> don't establish current prices or actual spend. Verify quantities, rates, and
> resource usage before using this budget.

## In this guide

- [Snapshot scope](#snapshot-scope)
- [Recorded retail rates](#recorded-retail-rates)
- [Reproduce the selection](#reproduce-the-selection)
- [Deployed budget](#deployed-budget)
- [Actual cost reconciliation](#actual-cost-reconciliation)
- [Cleanup candidates](#cleanup-candidates)
- [Related content](#related-content)

## Snapshot scope

The filename [scenario.deployed.json](scenario.deployed.json) and its recorded
assumptions are retained for compatibility. Its retail unit rates were last
reviewed on `2026-09-05`, and its topology and reconciliation notes were updated
offline against the verified `2026-11-04` Cost Management baseline in
[#76](https://github.com/michael-rechani/foundry-agent-accelerator/issues/76).
Copy it and verify quantities, prices, topology, and cost applicability for the
environment being evaluated.

## Recorded retail rates

The saved rates came from the [Azure Retail Prices API](https://prices.azure.com/api/retail/prices),
using USD consumption prices and the resource's region or Global meter region.
They're planning assumptions, not current quotes or a measured bill. Refresh
them for your agreement and region before making a cost decision.

| Resource | Exact product / meter | Rate | Assumed quantity | Estimated month |
| --- | --- | ---: | ---: | ---: |
| One APIM Standard v2 unit | API Management / Standard v2 Unit | $0.9589/hour | 730 hours | $700.00 |
| Azure Front Door Premium profile | Azure Front Door / Premium Base Fee (standard zones) | $330.00/month | 1 profile | $330.00 |

Azure API Management (APIM) capacity in the original example is
**$700.00/month**. That figure leaves out operational compute, disk, network
address translation (NAT), public IP, private endpoints/DNS, transfer, project
dependencies, hosted runtime, model tokens, tools, monitoring, operations labor,
and applicable additional API calls. It's a partial planning baseline, not a
minimum invoice or total platform cost.

Azure Front Door **Premium** is off by default (`enable_front_door = false` in
[`workbench/infra/front-door.tf`](../workbench/infra/front-door.tf); enabling it
also requires `approve_public_front_door = true`). Its list base fee is
**$330.00/month** per profile in standard zones, excluding requests, data
transfer, WAF custom-rule evaluation, and Private Link usage. Per the
`2026-10-12` decision in
[#76](https://github.com/michael-rechani/foundry-agent-accelerator/issues/76) and
[#240](https://github.com/michael-rechani/foundry-agent-accelerator/issues/240),
the dev Lab keeps Front Door Premium enabled with no scheduled teardown, so
[scenario.deployed.json](scenario.deployed.json) includes the $330.00 base fee.

The reference environment's separately deployed Lab adds 400 RU/s of
dedicated Cosmos container throughput. The North Central US public retail
`100 RU/s` meter uses the saved assumption of USD 0.008/hour:
`4 * 0.008 * 730 = USD 23.36/month`.
The original comparison example includes this amount and unpriced Lab storage,
backup, Container Apps, registry/build, and optional Front Door/Bastion entries.
Its known platform subtotal is USD 765.41/month under these assumptions. That
subtotal is still incomplete and isn't an invoice.
The Foundry Cosmos entry excludes this Lab allocation to avoid double counting.

The [reference scenario](scenario.deployed.json) adds itemized coverage for the
recorded private-platform assumptions. It accepts quantities and rates, calculates
their products, and prints its assumptions. Metadata doesn't perform live price
lookups. Use actual calendar hours when evaluating a specific billing month.
Operational allowances remain in the calculator for accounting completeness, not
as required architecture components.

## Reproduce the selection

Query the retail API with these OData filters, following `NextPageLink` if present:

```text
serviceName eq 'API Management' and armRegionName eq 'westus' and priceType eq 'Consumption'

serviceName eq 'Virtual Machines' and armRegionName eq 'westus' and armSkuName eq 'Standard_B2s' and priceType eq 'Consumption'
```

Select the exact products/meters in the table. Don't substitute APIM secondary
units, workspace packs, self-hosted gateways, Linux virtual machines (VMs),
Spot, or Low Priority rates. APIM call meters have tiers, so estimate their
charges separately from capacity, using the applicable included allowance and
billing rules.

## Deployed budget

This reference budget reflects the dev Lab's current steady-state topology
reconciled offline against the verified `2026-11-04` baseline
([#76](https://github.com/michael-rechani/foundry-agent-accelerator/issues/76)):

- **APIM disabled** (`enable_api_management = false`): zero capacity hours (`$0.00`).
- **Azure Bastion deleted** (`2026-11-04`): zero capacity (`$0.00`).
  Restoring Bastion via [`terraform/bastion/`](../terraform/bastion/README.md)
  requires `approve_bastion_public_ip = true` and adds about `$7/day` (`~$210/month`).
- **Azure Front Door Premium kept** (`2026-10-12` decision, [#240](https://github.com/michael-rechani/foundry-agent-accelerator/issues/240) for the design):
  `$330.00/month` list base fee; set `enable_front_door = false` to remove it.
- **Azure AI Search on Basic** (switched from Standard on `2026-09-29`):
  budgeted at the verified 31-day Cost Management actual of `$73.12` (`$2.42/day`,
  down from `$351.79` for 30 days on Standard). `terraform/variables.tf` still
  defaults `ai_search_sku` to `standard` (one replica).
- **Foundry `lab-baseline` RAI guardrails policy**
  ([`terraform/guardrails.tf`](../terraform/guardrails.tf)): standard deployment
  content filters bound at no separate fixed fee (`$0.00`).
- **Jump box auto-shutdown**: `jumpbox_auto_shutdown` in `terraform/variables.tf`
  defaults to `03:00 UTC` daily. The budget keeps the 20-hour compute estimate
  and the saved September 2026 S10 HDD placeholder (`$5.888/month`); new
  Terraform jumpboxes default to `StandardSSD_LRS`, and the dev Lab disk-tier
  decision is paused in [#485](https://github.com/michael-rechani/foundry-agent-accelerator/issues/485) (reconcile the platform jump box disk inputs).

Under these assumptions, the hosted-agent budget total in
[scenario.deployed.json](scenario.deployed.json) is **$1,497.32/month**
(`$1,051.62` platform + `$410.00` illustrative AI consumption + `$35.70`
illustrative hosted runtime/session assumptions). The original comparison
example retains APIM assumptions for comparison. Neither file automatically
follows live deployment changes.

| Item | Recorded unit rate / basis | Budget quantity |
| --- | ---: | --- |
| APIM Standard v2 capacity (disabled) | $0.9589/instance-hour | 0 hours ($0.00) |
| Azure Bastion Standard (deleted 2026-11-04) | Opt-in via `terraform/bastion/` | 0 ($0.00; ~$210/month if enabled) |
| Azure Front Door Premium base fee | $330.00/month list price | 1 profile (dev Lab opt-in; off by default) |
| Jumpbox Windows B2s compute | $0.0576/instance-hour | 20 hours (daily auto-shutdown 03:00 UTC) |
| Standard HDD S10 (disk placeholder) | $5.888/month | One 127-GiB disk (`StandardSSD_LRS` default; [#485](https://github.com/michael-rechani/foundry-agent-accelerator/issues/485) paused) |
| NAT gateway, Global | $0.045/hour plus $0.045/GB | 730 hours, 100 GB |
| Standard IPv4 public IP | $0.005/hour | 730 hours |
| Private endpoints, Global | $0.01/hour plus $0.01/GB first tier | Eight endpoints, 100 GB total processed |
| Private DNS | $0.50/zone-month plus $0.40/million queries | Thirteen zones, one million queries |
| Azure AI Search Basic | $73.12 (verified 31-day ActualCost, $2.42/day) | One replica, one partition (dev Lab; Terraform default is `standard`) |
| Cosmos autoscale AP1 100 RUs | $0.012/100-RU/s-hour | Six containers at 100 RU/s minimum |
| Lab Cosmos dedicated 400 RU/s | $0.008/100-RU/s-hour | One container, 730 hours ($23.36/month) |
| Cosmos data and continuous 30-day backup | $0.25 and $0.20/GB | 10 GB each |
| Container Apps active CPU | $0.000024/vCPU-second | 0.5 vCPU for 730 hours |
| Container Apps memory | $0.000003/GiB-second | 1 GiB for 730 hours |
| Container Apps requests | $0.40/million | One million. No shared free grant assumed |
| Premium ACR | $1.6666/day | 730 / 24 days |
| Key Vault operations | $0.03/10,000 | 10,000 operations |
| Log Analytics ingestion | $2.76/billable GB | 10 GB beyond shared free allowance |
| Foundry `lab-baseline` RAI guardrails | Standard content filters | $0.00 (no separate fixed fee) |

Cosmos sustained maximum throughput on all six autoscale containers adds
$473.04/month. Cosmos storage and monitoring are each counted once across the
platform and Lab. The separate hosted monitoring field is zero.

Allowances cover private build VM time and excess registry storage ($5),
Storage/disk operations including shared state ($10), cross-region peering ($3),
and alerts/Defender/optional metered features ($30). These are planning
allowances, not measured usage or sourced unit-price calculations. Labor is two
hours at $100/hour ($200/month), not an Azure charge.

A separate $87.60 contingency covers a possible Container Apps environment
feature meter at $0.12/hour. Applicability is unverified, so this isn't a
confirmed charge. Model tokens, hosted runtime and tools ($410.00 + $35.70)
remain illustrative workload inputs. Those non-Azure or illustrative items
($410.00 AI + $200.00 labor + $87.60 contingency + $35.70 hosted runtime) explain
most of the gap between the $1,497.32 planning budget and the ~$730/month
post-Bastion Azure steady-state run rate below. No measured review count,
invoice total, or equivalent-IaaS savings is claimed.

The dev Lab also configures the optional `foundry-workbench-monthly` budget
([`workbench/infra/budget.tf`](../workbench/infra/budget.tf)) at
**$1,250/month** on the project resource group only (alerting at 50%, 80%, and
100% actual and 100% forecasted). Budget alerts are delayed notifications, not
hard spending caps, and do not include separate resource groups such as the
managed Container Apps environment or self-hosted CI runner VM.

```powershell
python cost-comparison/calculator.py cost-comparison/scenario.deployed.json
```

## Actual cost reconciliation

This section is one measurement from the maintainers' dev Lab. It shows where the
money went in that window, not what a clean install will cost: your quantities,
region and agreement will differ.

An earlier MonthToDate Cost Management query returned HTTP 429. On **2026-11-04**,
an approved read-only Cost Management `ActualCost` query succeeded for the dev
Lab resource group covering **2026-10-05 to 2026-11-04**
(31 days, last day partial, USD; tracked in
[#76](https://github.com/michael-rechani/foundry-agent-accelerator/issues/76)):

| Service / line (dev Lab resource group) | 31-day ActualCost (USD) | Notes |
| --- | ---: | --- |
| Azure Front Door Premium (`afd-foundry-workbench`) | $298.96 | $10.65/day since 6 Oct; kept per 2026-10-12 decision (`enable_front_door = false` to remove) |
| Azure Bastion | $100.81 | Billed 5–18 Oct and 2–4 Nov; **deleted 2026-11-04** ($0 afterward) |
| Container Apps | $78.32 | ~$2.80/day (Lab and hosted agent) |
| Jump box VM | $75.47 | Billed across 11 active days (~$2.70/active day); daily auto-shutdown at 03:00 UTC |
| Cosmos DB | $75.19 | Foundry agent state + Lab 400 RU/s container |
| Azure AI Search (Basic) | $73.12 | $2.42/day; moved from Standard on 2026-09-29 (down from $351.79 for 30 days) |
| Virtual Network (including private endpoints) | $63.32 | Private endpoints and networking |
| Container Registry (Premium) | $50.14 | Required for private endpoints (`private_registry_enabled = true`) |
| NAT gateway | $33.54 | Outbound private-subnet connectivity |
| Defender for Cloud | $28.30 | Subscription-wide plans; pending owner decision |
| Model tokens (Foundry Models and Tools) | $9.55 | ~1% of total |
| Storage, Monitor, DNS, Log Analytics, other | $13.20 | Remaining platform meters |
| **Lab resource group total** | **$899.91** | Includes $100.81 from now-deleted Bastion |

Two separate resource groups also incurred costs for running the dev Lab in the
same 31-day window and are **outside** the dev Lab resource group total and its
`$1,250` monthly budget:

- **Managed Container Apps environment RG:** **$18.13**
- **Self-hosted CI runner VM (`terraform/runner/`):**
  **$37.71** (deallocated unless a deploy or recording starts it, ~$0.19/hour)

**Post-Bastion steady-state run rate:** During the steady `2026-10-22` to
`2026-11-01` period (Bastion absent, jump box off), the dev Lab resource group ran at
about **$24.4/day (~$730/month)**, adding about **$2.70/day** on days the jump
box runs.

**Pending / approval-gated live checks in [#76](https://github.com/michael-rechani/foundry-agent-accelerator/issues/76):**

- **Subscription-wide Defender for Cloud decision:** Whether to keep or change
  subscription-wide Storage and Cosmos DB Defender plans (`$28.30` in the
  `2026-11-04` read) awaits explicit owner approval.
- **Next 30-day post-Bastion Cost Management baseline check:** Pending after
  **2026-12-04** via an approved read-only Cost Management query (no post-2026-12-04
  figures exist yet).
- **Optional hosted-agent hourly cost measurement
  ([#279](https://github.com/michael-rechani/foundry-agent-accelerator/issues/279),
  consolidated into [#76](https://github.com/michael-rechani/foundry-agent-accelerator/issues/76)):** Measuring actual running hosted-agent hourly cost
  from Cost Management requires separate approval for billable runtime windows.

## Cleanup candidates

These are retained operator notes, not a cleanup instruction or a current
resource inventory. Get a fresh inventory and specific approval before acting.

- **APIM (`enable_api_management = false`)** is disabled. Enable it only for a
  scoped gateway requirement after reviewing networking and current pricing.
- **Azure Bastion** was deleted on `2026-11-04`. Deploy
  [`terraform/bastion/`](../terraform/bastion/README.md) with
  `approve_bastion_public_ip = true` only for an approved session, and destroy it
  when done.
- **Azure Front Door Premium** is the largest remaining fixed cost (`$298.96` in
  the `2026-11-04` read; `$330/month` list). The owner decided on `2026-10-12` to
  keep it; set `enable_front_door = false` to remove it if that changes.
- **Defender for Cloud** (`$28.30`) and the dev Lab **jump box OS disk tier**
  ([#485](https://github.com/michael-rechani/foundry-agent-accelerator/issues/485)) await explicit owner decisions; do not alter subscription-wide plans
  or live disks without approval.
- Inventory retained agent versions and the separate profile coordinator before
  deciding what to retire. Preserve recovery targets. This documentation edit
  deleted no resources or versions.
- Preserve private networking required for administration and builds. Removing
  an optional gateway doesn't establish that shared networking is unused.

## Related content

- [Cost comparison](README.md)
- [Reference scenario](scenario.deployed.json)
- [Lab configuration, storage, and cost](../docs/lab-configuration-and-cost.md)
- [Optional Bastion module](../terraform/bastion/README.md)
