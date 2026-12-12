<a id="validate-your-ai-use-case-in-foundry"></a>
<a id="foundry-agent-lab"></a>
<a id="foundry-agent-accelerator"></a>

<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme-header-dark.svg">
    <img src="docs/images/readme-header.svg" alt="Foundry Agent Accelerator. Built on Microsoft Foundry." width="400">
  </picture>
</h1>

[![Validation](https://github.com/michael-rechani/foundry-agent-accelerator/actions/workflows/validate.yml/badge.svg)](https://github.com/michael-rechani/foundry-agent-accelerator/actions/workflows/validate.yml)
&nbsp;·&nbsp;
[**▶ Launch Interactive Architecture Explorer ↗**](https://michael-rechani.github.io/foundry-agent-accelerator/)
&nbsp;·&nbsp;
[Latest release](https://github.com/michael-rechani/foundry-agent-accelerator/releases)
&nbsp;·&nbsp;
[Changelog](CHANGELOG.md)
&nbsp;·&nbsp;
[MIT license](LICENSE)

Design, test, package, and deploy hosted agents on **Microsoft Foundry** in a private-by-default Azure landing zone. This accelerator pairs a thin interactive showcase (**Foundry Agent Lab**) with reusable Terraform (Azure Verified Modules), hosted-agent code, and offline/live evaluations—taking teams from a plain-English idea or imported `.agent-bundle.zip` to a reviewed, governed deployment with no public runtime endpoints or Bastion-first setup.

> [!NOTE]
> **Sample accelerator, not an official Microsoft product.** Local preview makes no model calls; all built-in tools use sample fictional records. Fresh Azure installs still require approved agent publication, verified routing, synthetic acceptance, and separate authoring approval ([readiness gates](docs/lab-deployment.md#fresh-install-approval-and-acceptance-gates) · [low-cost profile](docs/lab-deployment.md#fresh-install-low-cost-profile)).

## Why Microsoft Foundry

**Foundry Agent Lab** is a thin showcase — **Microsoft Foundry** is the production platform doing the work behind it.

### See real Foundry proof in 2 minutes (Finance & Billing)

Open **Try an agent** → **Finance & Billing** → **Try example** (or paste your own fictional billing statement or vendor invoice):

1. **Grounded agreement & policy lookups:** The hosted Foundry agent (`finance-contract-control-agent`) checks sample customer billing agreements (`ACCT-BILL-501`) or vendor contracts (`MSA-DEMO-310`) and the finance/legal approval matrix in read-only mode.
2. **Deterministic math with zero double-counting:** A local calculator breaks down rate overcharges, uncontracted fees, and printed-total math errors down to a `$0.00` remainder while separating changed terms (`Net 15` vs. `Net 30`, auto-renewal).
3. **Human-in-the-loop boundary & direct Foundry traces:** Every reply ends with a clearly labeled `UNSENT DRAFT` reply and shows **How I got this** with the exact hosted Foundry agent and a direct **See this agent's traces in Foundry** link—no Developer tools required.

| Why customers build on Microsoft Foundry | How this accelerator proves it |
| --- | --- |
| **Smart routing & lower cost** | **Model Router** (`model-router`) automatically matches each request to the right model tier for quality and cost, paired with **Auto-Route** (`direct` single-specialist dispatch, parallel domain-scoped `multi`-specialist coordination, or a conversational `clarify` turn with one-tap specialist chips — replacing the retired hosted Coordinator agent) and zero-container **native Foundry Prompt Agents** (`PromptAgentDefinition`) for prompt-only specialists. |
| **Verified quality & safety guardrails** | Every agent ships with Terraform-managed content safety (`lab-baseline` RAI policy), deterministic math/policy checks, `UNSENT DRAFT` human-in-the-loop boundaries, and template test scorecards (`5 sample cases × 5 runs`) you can inspect before going live. |
| **Unified MCP tools, Chat & Voice Live** | Run **four cross-sector specialists** (**Customer Support**, **Finance & Billing**, **Document Assistant** as a native Foundry Prompt Agent, and MCP-backed **Purchasing & Orders**) alongside **two live 24 kHz Voice Live scenarios** and a shared **private JSON-RPC 2.0 MCP tool plane** (`POST /api/mcp`, keyless Azure AI Search `search_policy_guidance`) in one governed Foundry project. |
| **Private-by-default enterprise security** | Deploy into your own Azure subscription with zero API keys (Entra ID + Managed Identity everywhere), Private Endpoints for Foundry, Cosmos DB, Storage, and AI Search, opt-in Front Door Premium + WAF, and an opt-in **Foundry AI Gateway** in APIM (token limits, token metrics, optional Content Safety, backend circuit breaking, and MCP rate limiting). |
| **From plain-English idea to real deployment** | Design, remix, and test an agent in plain English with live split-pane revision diffs and `.agent-bundle.zip` export in **Build your own**, then publish it to Microsoft Foundry with explicit cost and operator approval gates backed by Terraform and private OIDC CI/CD. |

<a id="interactive-architecture"></a>

## Interactive Azure Architecture & Live Traffic Flow

<a href="https://michael-rechani.github.io/foundry-agent-accelerator/">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/architecture-explorer-preview-dark.webp">
    <img alt="Animated preview of the Interactive Azure Private Infrastructure and Live Traffic Flow Explorer across all 7 traffic scenarios including Streamlined Auto-Route, Private CI Deploy across the peered Management VNet, and the optional Bastion/Jumpbox toggle — click to launch the live explorer on GitHub Pages." src="docs/images/architecture-explorer-preview.webp">
  </picture>
</a>

[**▶ Launch Live Interactive Explorer (GitHub Pages) ↗**](https://michael-rechani.github.io/foundry-agent-accelerator/) · Also built into the Lab at `/#architecture` (**Developer tools** > **Diagnostics** > **Troubleshoot**) with live on-demand health probes (`GET /api/health/dependencies?refresh=1`) across Foundry (per-agent over Private Endpoint), Cosmos DB, and the MCP tool plane — plus the browser-only standalone explorer with zero Azure setup. Step through all 7 traffic scenarios (Streamlined Auto-Route vs. reference Coordinator, Private CI Deploy, optional Bastion toggle) and inspect every service's SKU, Private Endpoint, Private DNS zone, Entra RBAC role, and Terraform file.

<a id="take-a-tour"></a>

| Split-Pane Live Agent Canvas & Bundle Remix | Streamlined Auto-Route, Folded Activity & Session Meter |
| :---: | :---: |
| <a href="docs/images/screenshots/lab-live-canvas-dark.png"><img alt="Split-Pane Live Agent Canvas docked beside live SSE Chat showing an imported .agent-bundle.zip package, Imported/v1/v2 revision pills, and the Changes diff view." src="docs/images/screenshots/lab-live-canvas-dark.png"></a> | <a href="docs/images/screenshots/lab-auto-route-dark.png"><img alt="Streamlined Auto-Route in Chat showing direct specialist dispatch, multi-specialist routing, folded turn activity receipts, and the monochrome session meter." src="docs/images/screenshots/lab-auto-route-dark.png"></a> |
| Live SSE blueprint editing, `Imported`→`v2` diffs & `.agent-bundle.zip` remix ([guide](docs/agent-creation.md#split-pane-live-agent-canvas-and-bundle-remix)) | ~100-token direct triage, calm folded activity drawer & monochrome session meter ([architecture](docs/architecture.md#agent-collaboration)) |

### Foundry Voice Live Studio

Open **Try an agent** > **Voice Live** (`/#voice`) for bidirectional 24 kHz PCM16 speech-to-speech over `WS /api/voice/session`—or zero-credential simulated calls—with **Customer Support** and **Purchasing & Orders**, live barge-in, verified tool receipts, and copyable `UNSENT DRAFT — Human confirmation required` handoff cards.

<a href="docs/images/screenshots/lab-voice-live-dark.png">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/screenshots/lab-voice-live-dark.png">
    <img alt="Foundry Voice Live Studio showing an active Customer Support call with Interrupt (Barge-in) controls, live caller and assistant transcript turns, verified tool receipts, a copyable UNSENT DRAFT — Human confirmation required handoff card, and the 24 kHz PCM16 session meter." src="docs/images/screenshots/lab-voice-live.png">
  </picture>
</a>

<details>
<summary><strong>Full 8-step visual tour &amp; screenshot index</strong></summary>

<a href="docs/images/lab-tour-dark.svg"><img alt="Eight-step tour of the Foundry Agent Lab: Split-Pane Live Agent Canvas, Auto-Route Chat, Voice Live Studio, Library, five-by-five scorecards, draft testing, portable Foundry bundles, and Interactive Architecture Explorer." src="docs/images/lab-tour-dark.svg"></a>

[Open full 8-step tour](docs/images/lab-tour-dark.svg) · [Publish to Foundry](docs/images/screenshots/lab-create-agent-dark.png) · [All screenshots](docs/images/README.md#lab-screenshots)

</details>

The showcase keeps navigation to two clear destinations: **Try an agent** (Chat across four cross-sector flagship specialists + **Let the Lab choose** Auto-Route, and Voice Live for **Customer Support** and **Purchasing & Orders**) and **Build your own** (**Design in plain English** at `/#build` and **Published** at `/#created`). Toggle **Developer tools** at the bottom of the sidebar for live **Diagnostics** (**Overview**, **Troubleshoot**, **Performance &amp; pricing**, **Request log**, and **Recent chats** / **Shared history** when history is enabled). See the [Lab guide](docs/lab-pages-and-access.md#pages) for details.

**On this page:** [Get started](#get-started) · [How it works](#how-it-works) · [Four flagship stories](#explore-four-flagship-stories) · [Deploy to Azure](#deploy-to-azure) · [Scope and limitations](#scope-and-limitations) · [What's included](#whats-included) · [Documentation](#documentation) · [Automated checks](#automated-checks)

---

<a id="start-here"></a>
<a id="scenarios-and-status"></a>
<a id="what-you-can-try"></a>
<a id="choose-a-demo"></a>
<a id="run-a-demo"></a>
<a id="validate-and-compare"></a>
<a id="check-answer-quality"></a>

## Get started

| I want to... | Start here | Prerequisites |
| --- | --- | --- |
| Explore the private Azure architecture & live traffic | [Interactive Architecture Explorer](https://michael-rechani.github.io/foundry-agent-accelerator/) (or `/#architecture`) | Browser only — zero Azure setup. |
| Preview the Lab with zero Azure setup | [GitHub Codespaces](workbench/README.md#github-codespaces) | GitHub account only; no model calls. |
| Present or walk through guided demos | [Showcase](docs/showcase.md) · [Demo guide](docs/demos.md) | Reading: none; live runs: deployed Lab. |
| Design, remix, or publish a hosted agent | [Agent creation](docs/agent-creation.md) · [Portable bundles](hosted-agents/README.md#portable-agent-bundles) | Operator-enabled Lab, quota, and cost approval. |
| Run offline checks or live evaluations | [Evaluations](evaluations/README.md) | Offline: none; live: test environment and approval. |
| Deploy the full private platform to Azure | [Deploy to Azure](#deploy-to-azure) · [`./deploy.ps1`](deploy.ps1) | Azure RBAC, quota, private network, and cost approval. |

---

<a id="architecture"></a>
<a id="what-runs-in-azure"></a>
<a id="agents-working-together"></a>

## How it works

The core platform deploys into one Azure subscription on private networks with **Terraform** and **Azure Verified Modules**, using managed identities everywhere (zero API keys) and public network access disabled on runtime and data services.

- **Edge & Private Link (opt-in):** **Azure Front Door Premium + WAF** (IP allowlist, or Entra client rate-limit plus `Microsoft_DefaultRuleSet` `2.1`) terminates HTTPS and connects over Front Door-managed Private Link into the internal **Azure Container Apps** Lab, with optional **Microsoft Entra ID** EasyAuth sign-in ([ingress guide](docs/ingress-access.md#pattern-b-front-door-premium-with-private-link)).
- **Lab runtime, routing, MCP & creation:** Container Apps streams live SSE replies, serves the private JSON-RPC 2.0 **MCP tool plane** (`POST /api/mcp`, `GET /api/mcp/tools`, including keyless Azure AI Search `search_policy_guidance`), runs live health probes (`GET /api/health/dependencies?refresh=1`) across Foundry per-agent endpoints, Cosmos DB, and MCP, and bridges `WS /api/voice/session` to **Microsoft Foundry Agent Service** over its private endpoint. The live Lab retired the hosted Coordinator agent in favor of **Streamlined Auto-Route**, which classifies a bounded excerpt (`<= 400` chars; opt-in `cost`-mode `model-router-triage`) to dispatch `direct` to one specialist, run bounded parallel domain-scoped `multi`-specialist coordination (2–3 specialists answering their own domains concurrently with merged verified receipts), or return a conversational `clarify` turn with one-tap specialist chips. **Build your own** (**Design in plain English** and **Published**) lets operators co-design, test, export/import `.agent-bundle.zip`, or publish toolless agents as zero-container **native Foundry Prompt Agents** (`PromptAgentDefinition`) and tool-using agents as **Hosted Agents** ([agent creation](docs/agent-creation.md)).
- **Private Foundry, data & Bastion-free CI:** Hosted Agent sandboxes and native Prompt Agents default to Foundry `model-router` (or `gpt-4.1`) and reach Cosmos DB, Storage, and AI Search solely over private endpoints. An approved private self-hosted Ubuntu CI runner in the peered management VNet authenticates via OIDC to run Terraform, push Lab images to private ACR, and publish agents without Bastion.

| Opt-in add-on (off by default) | Explicit approval flag | Purpose |
| --- | --- | --- |
| **Azure Front Door Premium + WAF** | `approve_public_front_door` | Private Link HTTPS edge without VPN/Bastion ([ingress guide](docs/ingress-access.md#pattern-b-front-door-premium-with-private-link)) |
| **Azure Bastion + Jumpbox VM** | `approve_bastion_public_ip` / `approve_jumpbox_egress_public_ip` | Admin or presenter fallback in the management VNet ([Bastion root](terraform/bastion/README.md)) |
| **Azure API Management (Foundry AI Gateway)** | `approve_public_api_management` | Optional AI Gateway (`ai_gateway` + `review_api`) enforcing Entra JWT allowlists, token limits/metrics, backend circuit breaking, optional Content Safety, and MCP rate limits ([Terraform guide](terraform/README.md#api-management-gateway)) |

<details>
<summary><strong>Architecture &amp; agent-routing diagrams</strong> (click to expand)</summary>

<a href="docs/images/azure-architecture-dark.svg">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/azure-architecture-dark.svg">
    <img alt="Azure architecture at a glance: single subscription with private workload VNet, peered management VNet, opt-in Front Door Premium with Private Link to Container Apps Lab, Foundry Agent Service with model-router, private Cosmos DB, Storage, and AI Search endpoints, private OIDC CI runner, and optional Bastion/Jumpbox." src="docs/images/azure-architecture.svg">
  </picture>
</a>

<a href="docs/images/agent-collaboration-dark.svg">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/agent-collaboration-dark.svg">
    <img alt="Routing architecture in Microsoft Foundry Agent Service: Streamlined Auto-Route direct specialist dispatch and parallel multi-specialist coordination over SSE after bounded triage, contrasted with the optional legacy Coordinator reference pattern." src="docs/images/agent-collaboration.svg">
  </picture>
</a>

[Azure architecture SVG](docs/images/azure-architecture-dark.svg) · [Agent collaboration SVG](docs/images/agent-collaboration-dark.svg) · [Architecture guide](docs/architecture.md) · [Hosted agents](hosted-agents/README.md) · [Terraform guide](terraform/README.md) · [Agent names](docs/README.md#agent-names)

</details>

---

<a id="explore-four-flagship-stories"></a>
<a id="find-the-missing-evidence"></a>
<a id="find-whats-missing"></a>
<a id="catch-what-does-not-add-up"></a>
<a id="turn-scattered-notes-into-a-brief"></a>

## Try four everyday business agents

Open **Try an agent** (`/#chat` or `/#voice`) to ask any everyday question or click **Try example** on any of the four agents to run a guided walkthrough with human-in-the-loop checks.

| Agent | Everyday work &amp; guided example | People decide |
| --- | --- | --- |
| **Customer Support** ([walkthrough](docs/showcase.md#triage-an-sla-escalation-safely)) | Drafts calm replies, checks account/refund rules, tracks response times, and catches conflicting timestamps (Chat &amp; Voice Live). | Confirm incident severity, approve credits, and send the `UNSENT DRAFT` reply. |
| **Finance &amp; Billing** ([walkthrough](docs/showcase.md#gate-an-invoice-against-its-contract)) | Reviews customer billing disputes (`ACCT-BILL-501`) and vendor invoices (`MSA-DEMO-310`) against signed agreements, calculates exact variances, and flags changed terms. | Billing managers, finance controllers, and legal counsel decide credits, holds, and notices. |
| **Document Assistant** ([walkthrough](docs/showcase.md#extract-fields-without-guessing)) | Answers grounded questions from pasted policies, handbooks, or memos and pulls structured fields into clean tables or JSON—citing exact sections without guessing. | Confirm which policy applies, supply missing details, and decide downstream record updates. |
| **Purchasing &amp; Orders** ([walkthrough](docs/showcase.md#check-an-order-against-catalog-and-policy)) | Checks catalog pricing, bulk discounts, budgets, quote rules, and split-order blocks for public and private teams (Chat &amp; Voice Live). | Procurement officers, department leads, and finance approve orders, issue POs, and waive quotes. |

Every flagship runs on read-only local fixtures and deterministic calculators with zero live external integrations — see the [flagship agent lineup](docs/flagship-agent-lineup.md) and [4-scenario tour](docs/images/scenario-tour-dark.svg).

---

<a id="quick-start"></a>
<a id="prepare-the-environment"></a>
<a id="set-up-azure"></a>

## Deploy to Azure

> [!IMPORTANT]
> **This isn't a low-cost starter.** Azure resources, model calls, and hosted agents incur charges. Get cost approval first and inspect every Terraform plan before applying.

**Prerequisites:** Terraform 1.16.4 + Azure CLI ([tool versions](docs/tool-versions.md)), Azure deploy/RBAC permissions, model quota, and approved private network access.

Run [`./deploy.ps1`](deploy.ps1) (start with `-Stage preflight`) to step through preflight, state backend, platform, Lab, and verification; every Terraform stage prints its plan and applies only after you type `apply`. See the [staged Lab deployment runbook](docs/lab-deployment.md#deployment), [Terraform roots](terraform/README.md#at-a-glance), [why Terraform](docs/architecture-assessment.md#terraform-first-deployment), or the [private deployment runbook](docs/private-deployment.md).

<details>
<summary><strong>Or deploy stage by stage</strong>, in this order</summary>

1. **State backend:** [`terraform/bootstrap/`](terraform/bootstrap/README.md) provisions private state storage (run once, first).
2. **Platform (Foundry):** [`terraform/`](terraform/README.md#deploy) deploys Foundry, models, and Agent Service via Azure Verified Modules.
3. **Prebuilt agents:** Publish and verify from [`hosted-agents/`](hosted-agents/README.md).
4. **The Lab:** Deploy [`workbench/`](docs/lab-deployment.md#deployment) (separate state); later merges can roll out images via [GitHub Actions](docs/lab-deployment.md#deploy-a-new-image-from-github-actions).
5. **Optional roots:** [private CI runner](terraform/runner/README.md), [deploy identity](terraform/identity/README.md), [monitoring](terraform/monitoring/README.md), [agent creation](docs/agent-creation.md#enable-publication), or [Bastion](terraform/bastion/README.md).
6. **Verify:** Run one end-to-end scenario from the [demo guide](docs/demos.md) before presenting.

</details>

---

<a id="engagement-scope"></a>
<a id="beyond-the-demonstration-separately-scoped-production-considerations"></a>
<a id="production-considerations"></a>

## Scope and limitations

- **Sample accelerator, not a production or official Microsoft product:** Built for demonstrations, workshops, and technical validation. Agents process only supplied text using read-only sample data and never connect to live customer systems or Microsoft 365.
- **Human-in-the-loop decisions & scorecards:** Quoted matches show source location, not factual truth, and missing evidence triggers follow-up requests rather than automated rejections. Library agents run five cases five times each and remain **Waiting for a person** until human sign-off ([library scorecards](docs/library-scorecards.md)).
- **Private network access & opt-in Entra ID sign-in:** By default (`entra_auth_enabled = false`), access stays on private paths with shared saved records. Opt-in [Microsoft Entra sign-in](docs/agent-creation.md#microsoft-entra-sign-in-opt-in) adds EasyAuth, creator allowlists, `created_by` attribution, and owner-scoped saved history while keeping created agents shared ([ingress access](docs/ingress-access.md) · [production checklist](terraform/README.md#separately-scoped-production-considerations)).
- **Mapped governance & Foundry guardrails:** Controls and open gaps map to the **OWASP Top 10 for Agentic Applications** ([governance map](docs/governance.md)). Terraform deploys the `lab-baseline` Responsible AI policy ([`terraform/guardrails.tf`](terraform/guardrails.tf)) surfacing blocks as `content_filtered` (`HTTP 400`) without unguarded fallback; indirect prompt injection in hosted agent and retrieval paths remains instruction-resisted rather than automatically filter-blocked.

---

<a id="reusable-technical-foundations"></a>
<a id="repository-layout"></a>
<a id="project-files"></a>

## What's included

| Folder | What it contains |
| --- | --- |
| [`workbench/`](workbench/) | Agent Factory Studio ("the Lab"): React + TypeScript UI, FastAPI SSE & Voice Live backend, Playwright suite, and Lab Terraform |
| [`hosted-agents/`](hosted-agents/) | `basic-responses-agent` baseline, hosted runtime/deploy library, `.agent-bundle.zip` tooling, and publish/verify/rollback scripts |
| [`terraform/`](terraform/) | Private Microsoft Foundry landing zone (Azure Verified Modules) plus optional CI runner, identity, monitoring, and Bastion roots |
| [`evaluations/`](evaluations/) | Test cases, deterministic offline checks, and optional live Foundry evaluations |
| [`addons/`](addons/) | Optional add-on manifests, validation checks, and Lab **Add-ons** catalog data |
| [`docs/`](docs/) | Presenter guides, sample inputs, architecture diagrams, governance risk map, and runbooks |
| [`cost-comparison/`](cost-comparison/) | Azure GPU VM versus Foundry hosted-agent cost calculator |

## Documentation

Browse the [documentation index](docs/README.md) (with glossary), or jump directly to:

- **Present:** [Showcase](docs/showcase.md) · [Demos](docs/demos.md) · [Flagship lineup](docs/flagship-agent-lineup.md)
- **Deploy & operate:** [Infrastructure](terraform/README.md) · [The Lab](workbench/README.md) · [Ingress access](docs/ingress-access.md) · [Troubleshooting](docs/troubleshooting.md)
- **Build & govern:** [Architecture](docs/architecture.md) · [Interactive Explorer](https://michael-rechani.github.io/foundry-agent-accelerator/) · [Governance & OWASP map](docs/governance.md) · [Extension guide](docs/architecture-assessment.md) · [Portable bundles](hosted-agents/README.md#portable-agent-bundles)

<a id="validation"></a>

## Automated checks

Every PR and push to `main` validates Python, TypeScript (`fast-check` fuzzing and strict `style-src 'self'` CSP), Terraform (`terraform test`), desktop Playwright flows, an offline Docker smoke build (`workbench/scripts/build.ps1 -SmokeOnly`), SVG template drift, and all Markdown links and anchors. **Gitleaks** ([`.gitleaks.toml`](.gitleaks.toml)), **Dependabot** ([`.github/dependabot.yml`](.github/dependabot.yml)), **CodeQL**, and weekly **OpenSSF Scorecard** ([`scorecard.yml`](.github/workflows/scorecard.yml)) cover secret scanning and supply-chain security ([supply-chain checks](docs/governance.md#supply-chain-checks) · [tool upgrades](docs/tool-versions.md#upgrade)). CI uses mocks and never mutates Azure; verify Docker and Terraform changes in an approved test environment before rollout.

## License and sharing

Released under the [MIT License](LICENSE). See [Contributing](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md) — [Changelog](CHANGELOG.md) · [Releases](https://github.com/michael-rechani/foundry-agent-accelerator/releases) · [Roadmap](https://github.com/users/michael-rechani/projects/2) · [Issues](https://github.com/michael-rechani/foundry-agent-accelerator/issues) · [Good first issues](https://github.com/michael-rechani/foundry-agent-accelerator/labels/good%20first%20issue) · [Discussions](https://github.com/michael-rechani/foundry-agent-accelerator/discussions) · [Cite](CITATION.cff).

<a id="references"></a>

## Related content

- [Foundry hosted agents](https://learn.microsoft.com/azure/foundry/agents/concepts/hosted-agents) · [Create Microsoft Foundry with Terraform](https://learn.microsoft.com/azure/foundry/how-to/create-resource-terraform)
- [AVM pattern module for Foundry (Terraform Registry)](https://registry.terraform.io/modules/Azure/avm-ptn-aiml-ai-foundry/azurerm/latest) · [Foundry Agent Service pricing](https://azure.microsoft.com/pricing/details/foundry-agent-service/)
