<a id="validate-your-ai-use-case-in-foundry"></a>
<a id="foundry-agent-lab"></a>
<a id="foundry-agent-accelerator"></a>

<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme-header-dark.svg">
    <img src="docs/images/readme-header.svg" alt="Foundry Agent Accelerator. Built on Microsoft Foundry." width="400">
  </picture>
</h1>

**Foundry Agent Accelerator** is a sample for building, testing and deploying AI agents on Microsoft Foundry inside a private Azure network. Its browser app is the **Foundry Agent Lab** ("the Lab"), and the app's code is in the [`workbench/`](workbench/) folder.

- **In 5 minutes, with no Azure:** open the [Architecture Explorer](https://michael-rechani.github.io/foundry-agent-accelerator/), a static GitHub Pages site that shows the private network, the request flows and the Terraform file behind each service. Or run the Lab on your machine or in [GitHub Codespaces](workbench/README.md#github-codespaces); the first install takes several minutes. The local preview makes **no model calls**: **Try example** fills in a sample input and shows a real answer recorded from an earlier live run, labelled as recorded, plus what a good reply should cover. It is not a live answer.
- **A real deployment:** Terraform puts the Lab, a Foundry project with models and agents, Cosmos DB, AI Search and private networking into your Azure subscription. **It is not a low-cost starter.** The resources and the model calls are billed while they run, so get cost approval first. See [Lab configuration, storage, and cost](docs/lab-configuration-and-cost.md).
- **Who it is for:** architects and engineers who want to show or assess Foundry agents, operators who deploy the Azure resources, and developers who extend the sample agents.
- **What the agents are:** samples. They use fictional data, they aren't production software, and no person has signed them off (their scorecards say **Waiting for a person**). This isn't an official Microsoft product.

[![Validation](https://github.com/michael-rechani/foundry-agent-accelerator/actions/workflows/validate.yml/badge.svg)](https://github.com/michael-rechani/foundry-agent-accelerator/actions/workflows/validate.yml)
&nbsp;·&nbsp;
[**▶ Architecture Explorer ↗**](https://michael-rechani.github.io/foundry-agent-accelerator/)
&nbsp;·&nbsp;
[Latest release](https://github.com/michael-rechani/foundry-agent-accelerator/releases)
&nbsp;·&nbsp;
[Changelog](CHANGELOG.md)
&nbsp;·&nbsp;
[MIT license](LICENSE)

**On this page:** [Get started](#get-started) · [How it works](#how-it-works) · [Why Microsoft Foundry](#why-microsoft-foundry-for-agent-evaluation) · [Sample agents](#explore-four-flagship-stories) · [Deploy to Azure](#deploy-to-azure) · [Scope and limitations](#scope-and-limitations) · [What's included](#whats-included) · [Automated checks](#automated-checks)

---

<a id="start-here"></a>
<a id="what-you-can-try"></a>
<a id="interactive-architecture"></a>

## Get started

**Inspect an existing comparison report offline.** From the repository root,
render the [model-router comparison](evaluations/experiments/reports/support-router-vs-gpt-4-1.json)
to Markdown. This reads a committed report from a real run; it does not run a
benchmark or make model calls.

```powershell
python evaluations/experiments.py render evaluations/experiments/reports/support-router-vs-gpt-4-1.json
```

It compares the support agent on the model router with the same agent pinned to
gpt-4.1: quality, speed and cost side by side, with a verdict. It's a small
sample (5 cases, 3 repeats). To compare your own models or agents, see
[Experiments](docs/experiments.md).

| | Explorer (GitHub Pages) | Local preview | Deployed Lab |
| --- | --- | --- | --- |
| Needs Azure | No | No | Yes |
| Model calls | None | **None** | Yes, billable |
| What you see | Architecture, request flows, Terraform per service | The Lab's pages. **Try example** shows a sample input, a labelled recorded real answer and what a good reply should cover. Publishing, agent calls and Cosmos DB are disabled ([access](docs/lab-pages-and-access.md#access)). | Real agent replies, the served model, trace links, saved chats, Voice Live and, if enabled, publishing. |

| I want to... | Start here |
| --- | --- |
| See the architecture and traffic flows | [Architecture Explorer](https://michael-rechani.github.io/foundry-agent-accelerator/) (also in the Lab at `/#architecture`) |
| Look at the Lab without Azure | [Local development or Codespaces](workbench/README.md#local-development), with the [required tool versions](docs/tool-versions.md) |
| Present a guided demo with real replies | [Demos and live script](docs/demos.md) (needs a deployed Lab and billable turns) |
| Design, remix or publish an agent | [Agent creation](docs/agent-creation.md) · [Portable bundles](hosted-agents/README.md#portable-agent-bundles) |
| Compare models, routing and settings, or run evaluations | [Experiments](docs/experiments.md) · [Evaluations](evaluations/README.md) |
| Deploy the platform to Azure | [Deploy to Azure](#deploy-to-azure) |
| Get to a first reply on Azure | [Zero to first reply](docs/zero-to-first-reply.md) |
| Upgrade, restore or remove a deployed Lab | [Day 2 operations](docs/day-2.md) · [Upgrade](docs/upgrading.md) |
| See the threats and gaps | [Threat model](docs/threat-model.md) |

**A real reply, on a deployed Lab:** on the empty Chat page click **Try a sample agent**, find **Finance & Billing** in the **Agent library** and click **Try example**. A first reply typically takes 15 to 20 seconds, up to about 30 when the hosted agent is cold ([timings](docs/lab-conversations.md#limits-and-request-behavior)). It checks a sample billing agreement, does the arithmetic with a local calculator and ends with an `UNSENT DRAFT` for a person to approve.

<a href="https://michael-rechani.github.io/foundry-agent-accelerator/">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/architecture-explorer-preview-dark.webp">
    <img alt="Animated preview of the Architecture Explorer stepping through the private Azure topology and its traffic scenarios. Click to open it on GitHub Pages." src="docs/images/architecture-explorer-preview.webp">
  </picture>
</a>

<a href="docs/images/screenshots/lab-chat-start-dark.png"><img alt="Chat starts with a message box and two buttons below it: Try a sample agent and Import an agent." src="docs/images/screenshots/lab-chat-start-dark.png"></a>

<a id="take-a-tour"></a>
<a id="foundry-voice-live-studio"></a>

<details>
<summary><strong>More Lab screenshots</strong> (from browser tests with mocked responses, not live output)</summary>

| Model routing in a reply | Auto-Route and the session meter |
| :---: | :---: |
| <a href="docs/images/screenshots/lab-model-routing-dark.png"><img alt="A Customer Support reply with the served model shown in the heading, an UNSENT DRAFT and follow-up chips." src="docs/images/screenshots/lab-model-routing-dark.png"></a> | <a href="docs/images/screenshots/lab-auto-route-dark.png"><img alt="Auto-Route dispatching to a specialist, with folded turn activity and the session meter." src="docs/images/screenshots/lab-auto-route-dark.png"></a> |
| **Live Agent Canvas** | **Voice Live** |
| <a href="docs/images/screenshots/lab-live-canvas-dark.png"><img alt="The split-pane Live Agent Canvas beside chat, showing an imported agent bundle and its revision diff." src="docs/images/screenshots/lab-live-canvas-dark.png"></a> | <a href="docs/images/screenshots/lab-voice-live-dark.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/screenshots/lab-voice-live-dark.png"><img alt="A Voice Live call with a live transcript, tool receipts and an UNSENT DRAFT handoff card." src="docs/images/screenshots/lab-voice-live.png"></picture></a> |

More: [Start from a template](docs/images/screenshots/lab-create-agent-dark.png) · [Troubleshooting map](docs/images/screenshots/lab-architecture-flow-dark.png) · [all screenshots and how they're made](docs/images/README.md#lab-screenshots).

</details>

What each Lab page does: [Lab guide](docs/lab-pages-and-access.md).

---

<a id="architecture"></a>
<a id="what-runs-in-azure"></a>
<a id="agents-working-together"></a>

## How it works

Terraform and **Azure Verified Modules** deploy everything into one Azure subscription on private networks, with managed identities (no API keys) and public network access disabled on the runtime and data services.

- **Lab runtime:** internal **Azure Container Apps** stream replies, bridge Voice Live and serve a private MCP tool plane. **Auto-Route** sends a question to one specialist, runs 2–3 in parallel, or asks a clarifying question ([architecture](docs/architecture.md)).
- **Foundry and data:** hosted agents and native Foundry Prompt Agents default to `model-router` (or `gpt-4.1`) and reach Cosmos DB, Storage and AI Search only over Private Endpoints. A private runner with OIDC runs Terraform and publishes agents, so Bastion isn't required.

| Opt-in add-on (off by default) | Approval flag | Purpose |
| --- | --- | --- |
| **Azure Front Door Premium + WAF** | `approve_public_front_door` | Private Link HTTPS edge ([ingress guide](docs/ingress-access.md#pattern-b-front-door-premium-with-private-link)) |
| **Azure Bastion + jump box VM** | `approve_bastion_public_ip` / `approve_jumpbox_egress_public_ip` | Admin or presenter fallback ([Bastion root](terraform/bastion/README.md)) |
| **Azure API Management (AI Gateway)** | `approve_public_api_management` | Entra allowlists, token limits and MCP rate limits ([AI gateway](docs/ai-gateway.md)) |

<details>
<summary><strong>Architecture and agent-routing diagrams</strong> (click to expand)</summary>

<a href="docs/images/azure-architecture-dark.svg">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/azure-architecture-dark.svg">
    <img alt="Azure architecture at a glance: private workload network, peered management network, optional Front Door, Container Apps Lab, Foundry Agent Service, private data endpoints and the private CI runner." src="docs/images/azure-architecture.svg">
  </picture>
</a>

<a href="docs/images/agent-collaboration-dark.svg">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/agent-collaboration-dark.svg">
    <img alt="Routing in Foundry Agent Service: Auto-Route direct and parallel specialist dispatch, compared with the optional Coordinator reference pattern." src="docs/images/agent-collaboration.svg">
  </picture>
</a>

[Architecture guide](docs/architecture.md) · [Hosted agents](hosted-agents/README.md) · [Terraform guide](terraform/README.md) · [Agent names](docs/README.md#agent-names)

</details>

---

## Why Microsoft Foundry for agent evaluation

The demo makes Foundry capabilities visible in the benchmark workflow, without
claiming that one run proves production readiness:

- **Governance:** Foundry agents run with managed identity and private
  networking; the [governance map](docs/governance.md) describes controls and
  remaining gaps.
- **Evaluation:** the [evaluation workflow](evaluations/README.md) uses
  Foundry's native evaluation service and agent evaluators, with a versioned
  dataset and an inspectable report.
- **Safety:** the sample applies a Foundry safety policy and checks human
  decision boundaries. Direct prompt filtering does not by itself stop
  indirect prompt injection; see the [threat model](docs/threat-model.md).
- **Observability:** the Lab links agent activity to
  [Foundry tracing and Application Insights](docs/observability-integration.md).
- **Model choice:** [experiments](docs/experiments.md) compare routed and
  pinned model configurations against a baseline and report measured tradeoffs.

Results are evidence to inspect under their recorded conditions, not a
universal model ranking or a production safety certification.

---

<a id="explore-four-flagship-stories"></a>

## Sample agents

Four sample agents run on read-only local fixtures and deterministic calculators, with no live external integrations. A person decides every outcome, and each reply ends with an `UNSENT DRAFT`.

- **Customer Support:** drafts calm replies and checks account and refund rules ([walkthrough](docs/demos.md#support-escalation-triage)).
- **Finance & Billing:** checks billing disputes and vendor invoices against signed agreements ([walkthrough](docs/demos.md#finance-and-contract-control)).
- **Document Assistant:** answers grounded questions from pasted policies and extracts fields ([walkthrough](docs/demos.md#form-field-extraction)).
- **Purchasing & Orders:** checks pricing, budgets and quote rules ([walkthrough](docs/demos.md#purchasing-and-orders)).

See the [flagship agent lineup](docs/flagship-agent-lineup.md) for who decides what.

---

<a id="quick-start"></a>

## Deploy to Azure

> [!IMPORTANT]
> **This isn't a low-cost starter.** Azure resources, model calls and hosted agents incur charges. Get cost approval first ([cost guide](docs/lab-configuration-and-cost.md)) and inspect every Terraform plan before applying.

### Before you start

| You need | Details |
| --- | --- |
| PowerShell 7 | Run `deploy.ps1` with `pwsh`. Windows PowerShell 5.1 isn't supported. |
| Azure sign-in | `az login` to the target tenant, then `az account set --subscription <subscription-id>` to the same subscription you pass as `-Subscription`. |
| Azure roles | Contributor and User Access Administrator on the subscription. See [permissions](docs/permissions.md). |
| Resource providers | Preflight checks that `Microsoft.App`, `Authorization`, `CognitiveServices`, `Compute`, `ContainerRegistry`, `DocumentDB`, `Insights`, `KeyVault`, `ManagedIdentity`, `Network`, `OperationalInsights`, `Search` and `Storage` are registered. Register a missing one with `az provider register --subscription <subscription-id> --namespace <namespace>`. |
| Model quota | Preflight checks quota for the models in your inputs. |
| Docker | Only for the `image` stage. |
| GitHub access | Only for the `identity` stage: `gh auth login` (or `GITHUB_TOKEN`) with admin rights on the repository. |
| Tool versions | See [tool versions](docs/tool-versions.md) for what to install and how to check it. |
| A private host | Every stage after `bootstrap` must run from a host on the private network. |

The stage order matters. On a fresh clone, don't start with `-Stage preflight`: it needs `terraform/terraform.tfvars.json`, which only [`scripts/prepare-fresh-install.ps1`](scripts/prepare-fresh-install.ps1) writes. Every Terraform stage of [`./deploy.ps1`](deploy.ps1) prints its plan and applies only after you type `apply`. A fresh install also needs approved agent publication, verified routing, synthetic acceptance and a separate authoring approval; the [deployment runbook](docs/lab-deployment.md) lists these gates and the exact order. More: [Terraform roots](terraform/README.md#at-a-glance) · [why Terraform](docs/reference/architecture-assessment.md#terraform-first-deployment) · [private deployment runbook](docs/private-deployment.md).

<details>
<summary><strong>Or deploy stage by stage</strong>, in this order</summary>

1. **State backend:** [`terraform/bootstrap/`](terraform/bootstrap/README.md) provisions private state storage (run once, first).
2. **Platform (Foundry):** [`terraform/`](terraform/README.md) deploys Foundry, models and Agent Service.
3. **Prebuilt agents:** publish and verify from [`hosted-agents/`](hosted-agents/README.md).
4. **The Lab:** deploy [`workbench/`](docs/lab-deployment.md) (separate state). Later merges can roll out images with GitHub Actions.
5. **Optional roots:** [private CI runner](terraform/runner/README.md), [deploy identity](terraform/identity/README.md), [monitoring](terraform/monitoring/README.md), [agent creation](docs/agent-creation.md#enable-publication) or [Bastion](terraform/bastion/README.md).
6. **Verify:** run one end-to-end scenario from the [demo guide](docs/demos.md) before presenting.

</details>

---

<a id="engagement-scope"></a>
<a id="production-considerations"></a>

## Scope and limitations

- **Sample, not production or an official Microsoft product.** Built for demonstrations, workshops and technical validation. Agents process only supplied text with sample data and never connect to live customer systems or Microsoft 365.
- **People decide, and scorecards are samples.** Quoted matches show where text came from, not that it's true. Each prebuilt template stays **Waiting for a person** until someone records sign-off. Results are in [`workbench/agent_scorecards.json`](workbench/agent_scorecards.json) and explained in the [library scorecards](docs/reference/library-scorecards.md). Treat them as a sample check, not proof of production quality.
- **Private network, opt-in sign-in.** By default (`entra_auth_enabled = false`) access stays on private paths and saved records are shared. [Microsoft Entra sign-in](docs/agent-creation.md#microsoft-entra-sign-in-opt-in) is opt-in ([ingress access](docs/ingress-access.md) · [production checklist](terraform/README.md#separately-scoped-production-considerations)).
- **Governance and guardrails.** Controls and open gaps are mapped to the **OWASP Top 10 for Agentic Applications** in the [governance map](docs/governance.md). Content-safety blocks from the `lab-baseline` Responsible AI policy ([`terraform/guardrails.tf`](terraform/guardrails.tf)) surface as `content_filtered` (`HTTP 400`). Indirect prompt injection in hosted-agent and retrieval paths is resisted by instructions, not blocked by a filter.

---

<a id="repository-layout"></a>

## What's included

The repository is **Foundry Agent Accelerator**. The app in `workbench/` is the **Foundry Agent Lab**.

| Folder | What it contains |
| --- | --- |
| [`workbench/`](workbench/) | The Lab: React and TypeScript UI, FastAPI backend, Playwright suite and Lab Terraform |
| [`hosted-agents/`](hosted-agents/) | Baseline agent, hosted runtime and deploy library, `.agent-bundle.zip` tooling, publish and rollback scripts |
| [`terraform/`](terraform/) | Private Foundry landing zone (Azure Verified Modules) plus optional runner, identity, monitoring and Bastion roots |
| [`evaluations/`](evaluations/) | Test cases, offline checks and optional live Foundry evaluations |
| [`addons/`](addons/) | Optional add-on packages (`knowledge-search`, `code-interpreter`) |
| [`docs/`](docs/) | Guides, sample inputs, diagrams, governance map, runbooks and [`docs/reference/`](docs/reference/) |
| [`cost-comparison/`](cost-comparison/) | Azure GPU VM versus Foundry hosted-agent cost calculator |

Start with the [documentation index](docs/README.md), which also has a glossary. For problems, see [diagnostics and troubleshooting](docs/lab-diagnostics.md). To add your own agents, see the [extension guide](docs/reference/architecture-assessment.md).

<a id="validation"></a>

## Automated checks

Every PR and push to `main` validates Python, TypeScript (`fast-check` fuzzing and a strict `style-src 'self'` CSP), Terraform (`terraform test`), desktop Playwright flows, a browser test against the real backend with a fake model, an offline Docker smoke build (`workbench/scripts/build.ps1 -SmokeOnly`), SVG template drift and all Markdown links and anchors. **Gitleaks** ([`.gitleaks.toml`](.gitleaks.toml)), **Dependabot** ([`.github/dependabot.yml`](.github/dependabot.yml)), **CodeQL** and a weekly **OpenSSF Scorecard** ([`scorecard.yml`](.github/workflows/scorecard.yml)) cover secrets and supply chain ([governance](docs/governance.md), [tool versions](docs/tool-versions.md)). CI uses mocks and never changes Azure, so verify Docker and Terraform changes in an approved test environment first.

## License and sharing

Released under the [MIT License](LICENSE). See [Contributing](CONTRIBUTING.md), [Code of Conduct](CODE_OF_CONDUCT.md) and [SECURITY.md](SECURITY.md) · [Changelog](CHANGELOG.md) · [Releases](https://github.com/michael-rechani/foundry-agent-accelerator/releases) · [Issues](https://github.com/michael-rechani/foundry-agent-accelerator/issues) · [Good first issues](https://github.com/michael-rechani/foundry-agent-accelerator/labels/good%20first%20issue) · [Discussions](https://github.com/michael-rechani/foundry-agent-accelerator/discussions) · [Cite](CITATION.cff).

<a id="references"></a>
