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
3. **Visible model routing, human-in-the-loop boundary & direct Foundry traces:** Every reply shows the served model right in the answer heading (`model-router → <actual served model>` — no Developer tools required), ends with an `UNSENT DRAFT` boundary, and includes **How I got this** with a direct **See this agent's traces in Foundry** link. Click **Customize** on any flagship card to open and remix it directly in the Split-Pane Live Agent Canvas.

| Why customers build on Microsoft Foundry | How this accelerator proves it |
| --- | --- |
| **Model-agnostic routing & lower cost** | **Model Router** (`model-router`) selects the right model tier per request and surfaces the exact served model (`model-router → <actual served model>`) by default in Customer View, paired with **Auto-Route** (`direct`, parallel `multi`, or `clarify`) and zero-container **native Foundry Prompt Agents** (`PromptAgentDefinition`). |
| **Verified quality & safety guardrails** | Ships with Terraform-managed content safety (`lab-baseline` RAI policy), deterministic math/policy checks, `UNSENT DRAFT` human-in-the-loop boundaries, and `5 × 5` template scorecards you can verify before going live. |
| **Unified MCP tools, Chat & Voice Live** | Run **four cross-sector specialists** (**Customer Support**, **Finance & Billing**, **Document Assistant**, and MCP-backed **Purchasing & Orders**), **two live 24 kHz Voice Live scenarios**, and shared private MCP tools in one governed Foundry project. |
| **Private-by-default enterprise security** | Zero API keys (Entra ID + Managed Identity), Private Endpoints on Foundry and data services, opt-in Front Door Premium + WAF, and opt-in **Foundry AI Gateway** governance in APIM. |
| **Plain-English idea (or flagship remix) to deployment** | Start from a plain-English prompt, click **Customize** on any flagship agent, or import an `.agent-bundle.zip` in **Build your own** (`/#build`) to iterate with live split-pane diffs before publishing under operator and cost approval gates. |

<a id="interactive-architecture"></a>

## Interactive Azure Architecture & Live Traffic Flow

<a href="https://michael-rechani.github.io/foundry-agent-accelerator/">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/architecture-explorer-preview-dark.webp">
    <img alt="Animated preview of the Interactive Azure Private Infrastructure and Live Traffic Flow Explorer across all 7 traffic scenarios including Streamlined Auto-Route, Private CI Deploy across the peered Management VNet, and the optional Bastion/Jumpbox toggle — click to launch the live explorer on GitHub Pages." src="docs/images/architecture-explorer-preview.webp">
  </picture>
</a>

[**▶ Launch Live Interactive Explorer (GitHub Pages) ↗**](https://michael-rechani.github.io/foundry-agent-accelerator/) · Also built into the Lab at `/#architecture` (primary sidebar **Troubleshoot**, [Live Troubleshooting Map](docs/images/screenshots/lab-architecture-flow-dark.png)) with live on-demand health probes (`GET /api/health/dependencies?refresh=1`) across Foundry (per-agent over Private Endpoint), Cosmos DB, and the MCP tool plane — plus the browser-only standalone explorer with zero Azure setup. Step through all 6 runtime and platform scenarios (Default Auto-Route vs. reference Coordinator) and inspect every service's SKU, Private Endpoint, Private DNS zone, Entra RBAC role, and Terraform file.

<a id="take-a-tour"></a>

| Try an agent &amp; flagship Customize | Model-Agnostic Routing (`model-router → <actual model>`) |
| :---: | :---: |
| <a href="docs/images/screenshots/lab-chat-start-dark.png"><img alt="Foundry Agent Lab Try an agent welcome view showing the two-section sidebar (Try an agent and Build your own) and all four flagship specialist cards with Customize actions." src="docs/images/screenshots/lab-chat-start-dark.png"></a> | <a href="docs/images/screenshots/lab-model-routing-dark.png"><img alt="Customer Support reply in Customer View with Developer tools off showing the visible model-router to gpt-5-mini routing badge in the assistant heading, an UNSENT DRAFT reply, and follow-up chips." src="docs/images/screenshots/lab-model-routing-dark.png"></a> |
| Two-section nav (`Try an agent` + `Build your own`) and one-click flagship **Customize** ([demo guide](docs/demos.md)) | Default-visible `model-router → <actual served model>` badge in Customer View ([diagnostics](docs/lab-diagnostics.md)) |

| Split-Pane Live Agent Canvas &amp; Bundle Remix | Streamlined Auto-Route, Folded Activity &amp; Session Meter |
| :---: | :---: |
| <a href="docs/images/screenshots/lab-live-canvas-dark.png"><img alt="Split-Pane Live Agent Canvas docked beside live SSE Chat showing an imported .agent-bundle.zip package, Imported/v1/v2 revision pills, and the Changes diff view." src="docs/images/screenshots/lab-live-canvas-dark.png"></a> | <a href="docs/images/screenshots/lab-auto-route-dark.png"><img alt="Streamlined Auto-Route in Chat showing direct specialist dispatch, multi-specialist routing, folded turn activity receipts, and the monochrome session meter." src="docs/images/screenshots/lab-auto-route-dark.png"></a> |
| Live SSE blueprint editing, `Imported`→`v2` diffs &amp; `.agent-bundle.zip` remix ([guide](docs/agent-creation.md#split-pane-live-agent-canvas-and-bundle-remix)) | ~100-token direct triage, calm folded activity drawer &amp; monochrome session meter ([architecture](docs/architecture.md#agent-collaboration)) |

### Foundry Voice Live Studio

Open **Try an agent** > **Voice Live** (`/#voice`) for bidirectional 24 kHz PCM16 speech-to-speech over `WS /api/voice/session`—or zero-credential simulated calls—with **Customer Support** and **Purchasing & Orders**, live barge-in, verified tool receipts, and copyable `UNSENT DRAFT — Human confirmation required` handoff cards.

<a href="docs/images/screenshots/lab-voice-live-dark.png">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/screenshots/lab-voice-live-dark.png">
    <img alt="Foundry Voice Live Studio showing an active Customer Support call with Interrupt (Barge-in) controls, live caller and assistant transcript turns, verified tool receipts, a copyable UNSENT DRAFT — Human confirmation required handoff card, and the 24 kHz PCM16 session meter." src="docs/images/screenshots/lab-voice-live.png">
  </picture>
</a>

[Start from a template (`/#create`)](docs/images/screenshots/lab-create-agent-dark.png) · [Live Troubleshooting Map (`/#architecture`)](docs/images/screenshots/lab-architecture-flow-dark.png) · [All screenshots](docs/images/README.md#lab-screenshots)

The showcase keeps navigation focused on **Try an agent** (Chat across four cross-sector flagship specialists + **Let the Lab choose** Auto-Route, and Voice Live for **Customer Support** and **Purchasing & Orders**), **Build your own** (**Design in plain English** at `/#build`, **Start from a template** at `/#create`, and **Published** at `/#created`), and **Troubleshoot** (`/#architecture`). Toggle **Developer tools** at the bottom of the sidebar for **Overview**, **Performance &amp; pricing**, **Request log**, and **Recent chats** / **Shared history**. See the [Lab guide](docs/lab-pages-and-access.md#pages) for details.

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
| Present or walk through guided demos | [Demos &amp; live script](docs/demos.md) | Reading: none; live runs: deployed Lab. |
| Design, remix, or publish a hosted agent | [Agent creation](docs/agent-creation.md) · [Portable bundles](hosted-agents/README.md#portable-agent-bundles) | Operator-enabled Lab, quota, and cost approval. |
| Run offline checks or live evaluations | [Evaluations](evaluations/README.md) | Offline: none; live: test environment and approval. |
| Deploy the full private platform to Azure | [Deploy to Azure](#deploy-to-azure) · [`./deploy.ps1`](deploy.ps1) | Azure RBAC, quota, private network, and cost approval. See [Before you start](#before-you-start). |

---

<a id="architecture"></a>
<a id="what-runs-in-azure"></a>
<a id="agents-working-together"></a>

## How it works

Terraform and **Azure Verified Modules** deploy the platform into one Azure subscription on private networks, using managed identities everywhere (zero API keys) and public network access disabled on runtime and data services.

- **Edge & Private Link (opt-in):** **Azure Front Door Premium + WAF** (IP allowlist, or Entra client rate-limit plus `Microsoft_DefaultRuleSet` `2.1`) terminates HTTPS and connects over Front Door-managed Private Link into the internal **Azure Container Apps** Lab, with optional **Microsoft Entra ID** EasyAuth sign-in ([ingress guide](docs/ingress-access.md#pattern-b-front-door-premium-with-private-link)).
- **Lab runtime, Auto-Route, MCP & opt-in APIM AI Gateway:** Internal Container Apps streams SSE replies, bridges `WS /api/voice/session`, serves the private JSON-RPC 2.0 **MCP tool plane** (`POST /api/mcp`, `GET /api/mcp/tools`, keyless Azure AI Search `search_policy_guidance`), and probes Foundry, Cosmos DB, and MCP (`GET /api/health/dependencies?refresh=1`). **Streamlined Auto-Route** classifies a bounded excerpt (`<= 400` chars; opt-in `cost`-mode `model-router-triage`) to dispatch `direct`, parallel `multi` (2–3 specialists with merged receipts), or `clarify`, replacing the retired hosted Coordinator agent. Optional **APIM AI Gateway** routing ([AI gateway guide](docs/ai-gateway.md)) enforces token limits, metrics, circuit breaking, and MCP rate limits on direct inference and MCP calls while keeping Foundry Agent Service orchestration direct. Publication targets zero-container **native Foundry Prompt Agents** (`PromptAgentDefinition`) for prompt-only specs and **Hosted Agents** when tools are attached ([agent creation](docs/agent-creation.md)).
- **Private Foundry, data & Bastion-free OIDC CI:** Hosted Agent sandboxes and Prompt Agents default to Foundry `model-router` (or `gpt-4.1`) and reach Cosmos DB, Storage, and AI Search solely over Private Endpoints. A private self-hosted Ubuntu CI runner in the peered management VNet authenticates via OIDC to run Terraform, push Lab images to private ACR, and publish agents without Bastion.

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
| **Customer Support** ([walkthrough](docs/demos.md#support-escalation-triage)) | Drafts calm replies, checks account/refund rules, tracks response times, and catches conflicting timestamps (Chat &amp; Voice Live). | Confirm incident severity, approve credits, and send the `UNSENT DRAFT` reply. |
| **Finance &amp; Billing** ([walkthrough](docs/demos.md#finance-and-contract-control)) | Reviews customer billing disputes (`ACCT-BILL-501`) and vendor invoices (`MSA-DEMO-310`) against signed agreements, calculates exact variances, and flags changed terms. | Billing managers, finance controllers, and legal counsel decide credits, holds, and notices. |
| **Document Assistant** ([walkthrough](docs/demos.md#form-field-extraction)) | Answers grounded questions from pasted policies, handbooks, or memos and pulls structured fields into clean tables or JSON—citing exact sections without guessing. | Confirm which policy applies, supply missing details, and decide downstream record updates. |
| **Purchasing &amp; Orders** ([walkthrough](docs/demos.md#purchasing-and-orders)) | Checks catalog pricing, bulk discounts, budgets, quote rules, and split-order blocks for public and private teams (Chat &amp; Voice Live). | Procurement officers, department leads, and finance approve orders, issue POs, and waive quotes. |

Every flagship runs on read-only local fixtures and deterministic calculators with zero live external integrations — see the [flagship agent lineup](docs/flagship-agent-lineup.md) and [all screenshots](docs/images/README.md#lab-screenshots).

---

<a id="quick-start"></a>
<a id="prepare-the-environment"></a>
<a id="set-up-azure"></a>

## Deploy to Azure

> [!IMPORTANT]
> **This isn't a low-cost starter.** Azure resources, model calls, and hosted agents incur charges. Get cost approval first and inspect every Terraform plan before applying.

### Before you start

| You need | Details |
| --- | --- |
| PowerShell 7 | Run `deploy.ps1` with `pwsh`. Windows PowerShell 5.1 isn't supported. |
| Azure sign-in | `az login` to the target tenant, then `az account set --subscription <subscription-id>` to the same subscription you pass as `-Subscription`. |
| Azure roles | Contributor and User Access Administrator on the subscription. See [permissions](docs/permissions.md#not-assigned-by-this-repository). |
| Resource providers | Preflight checks that `Microsoft.App`, `Authorization`, `CognitiveServices`, `Compute`, `ContainerRegistry`, `DocumentDB`, `Insights`, `KeyVault`, `ManagedIdentity`, `Network`, `OperationalInsights`, `Search` and `Storage` are registered. Register a missing one with `az provider register --subscription <subscription-id> --namespace <namespace>`. |
| Model quota | Preflight checks quota for the models in your inputs. |
| Docker | Only for the `image` stage. |
| GitHub access | Only for the `identity` stage: `gh auth login` (or `GITHUB_TOKEN`) with admin rights on the repository. |
| Tool versions | Terraform 1.16.4 or a later 1.16 patch, Python 3.14, and the other tools in [tool versions](docs/tool-versions.md). |
| A private host | Every stage after `bootstrap` must run from a host on the private network. |

Start with the [stage order](docs/lab-deployment.md#deployment). It matters: `-Stage preflight` needs `terraform/terraform.tfvars.json`, which a fresh clone doesn't have. Run `-Stage bootstrap` first (no preflight) in the working copy that keeps its state, run [`scripts/prepare-fresh-install.ps1`](scripts/prepare-fresh-install.ps1) in a clean checkout to write that file, then run [`./deploy.ps1`](deploy.ps1) `-Stage preflight` there. Every Terraform stage prints its plan and applies only after you type `apply`. See the [staged Lab deployment runbook](docs/lab-deployment.md#deployment), [Terraform roots](terraform/README.md#at-a-glance), [why Terraform](docs/reference/architecture-assessment.md#terraform-first-deployment), or the [private deployment runbook](docs/private-deployment.md).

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
- **Human-in-the-loop decisions & scorecards:** Quoted matches show source location, not factual truth, and missing evidence triggers follow-up requests rather than automated rejections. Prebuilt agent templates run five sample cases five times each and remain **Waiting for a person** until human sign-off ([library scorecards](docs/reference/library-scorecards.md)).
- **Private network access & opt-in Entra ID sign-in:** By default (`entra_auth_enabled = false`), access stays on private paths with shared saved records. Opt-in [Microsoft Entra sign-in](docs/agent-creation.md#microsoft-entra-sign-in-opt-in) adds EasyAuth, creator allowlists, `created_by` attribution, and owner-scoped saved history while keeping created agents shared ([ingress access](docs/ingress-access.md) · [production checklist](terraform/README.md#separately-scoped-production-considerations)).
- **Mapped governance & Foundry guardrails:** Controls and open gaps map to the **OWASP Top 10 for Agentic Applications** ([governance map](docs/governance.md)). Terraform deploys the `lab-baseline` Responsible AI policy ([`terraform/guardrails.tf`](terraform/guardrails.tf)) surfacing blocks as `content_filtered` (`HTTP 400`) without unguarded fallback; indirect prompt injection in hosted agent and retrieval paths remains instruction-resisted rather than automatically filter-blocked.

---

<a id="reusable-technical-foundations"></a>
<a id="repository-layout"></a>
<a id="project-files"></a>

## What's included

| Folder | What it contains |
| --- | --- |
| [`workbench/`](workbench/) | Foundry Agent Lab ("the Lab"): React + TypeScript UI, FastAPI SSE & Voice Live backend, Playwright suite, and Lab Terraform |
| [`hosted-agents/`](hosted-agents/) | `basic-responses-agent` baseline, hosted runtime/deploy library, `.agent-bundle.zip` tooling, and publish/verify/rollback scripts |
| [`terraform/`](terraform/) | Private Microsoft Foundry landing zone (Azure Verified Modules) plus optional CI runner, identity, monitoring, and Bastion roots |
| [`evaluations/`](evaluations/) | Test cases, deterministic offline checks, and optional live Foundry evaluations |
| [`addons/`](addons/) | Optional add-on packages (`knowledge-search`, `code-interpreter`), manifest validation, and Terraform plan checks |
| [`docs/`](docs/) | Presenter guides, sample inputs, architecture diagrams, governance risk map, runbooks, and [`docs/reference/`](docs/reference/) |
| [`cost-comparison/`](cost-comparison/) | Azure GPU VM versus Foundry hosted-agent cost calculator |

## Documentation

Browse the [documentation index](docs/README.md) (with glossary), or jump directly to:

- **Present:** [Demos &amp; live script](docs/demos.md) · [Flagship lineup](docs/flagship-agent-lineup.md)
- **Deploy & operate:** [Infrastructure](terraform/README.md) · [The Lab](workbench/README.md) · [Ingress access](docs/ingress-access.md) · [Diagnostics &amp; troubleshooting](docs/lab-diagnostics.md)
- **Build & govern:** [Architecture](docs/architecture.md) · [Interactive Explorer](https://michael-rechani.github.io/foundry-agent-accelerator/) · [Governance & OWASP map](docs/governance.md) · [Extension guide](docs/reference/architecture-assessment.md) · [Portable bundles](hosted-agents/README.md#portable-agent-bundles)

<a id="validation"></a>

## Automated checks

Every PR and push to `main` validates Python, TypeScript (`fast-check` fuzzing and strict `style-src 'self'` CSP), Terraform (`terraform test`), desktop Playwright flows, an offline Docker smoke build (`workbench/scripts/build.ps1 -SmokeOnly`), SVG template drift, and all Markdown links and anchors. **Gitleaks** ([`.gitleaks.toml`](.gitleaks.toml)), **Dependabot** ([`.github/dependabot.yml`](.github/dependabot.yml)), **CodeQL**, and weekly **OpenSSF Scorecard** ([`scorecard.yml`](.github/workflows/scorecard.yml)) cover secret scanning and supply-chain security ([supply-chain checks](docs/governance.md#supply-chain-checks) · [tool upgrades](docs/tool-versions.md#upgrade)). CI uses mocks and never mutates Azure; verify Docker and Terraform changes in an approved test environment before rollout.

## License and sharing

Released under the [MIT License](LICENSE). See [Contributing](CONTRIBUTING.md), [Code of Conduct](CODE_OF_CONDUCT.md), and [SECURITY.md](SECURITY.md) — [Changelog](CHANGELOG.md) · [Releases](https://github.com/michael-rechani/foundry-agent-accelerator/releases) · [Issues](https://github.com/michael-rechani/foundry-agent-accelerator/issues) · [Good first issues](https://github.com/michael-rechani/foundry-agent-accelerator/labels/good%20first%20issue) · [Discussions](https://github.com/michael-rechani/foundry-agent-accelerator/discussions) · [Cite](CITATION.cff).

<a id="references"></a>

## Related content

- [Foundry hosted agents](https://learn.microsoft.com/azure/foundry/agents/concepts/hosted-agents) · [Create Microsoft Foundry with Terraform](https://learn.microsoft.com/azure/foundry/how-to/create-resource-terraform)
- [AVM pattern module for Foundry (Terraform Registry)](https://registry.terraform.io/modules/Azure/avm-ptn-aiml-ai-foundry/azurerm/latest) · [Foundry Agent Service pricing](https://azure.microsoft.com/pricing/details/foundry-agent-service/)
