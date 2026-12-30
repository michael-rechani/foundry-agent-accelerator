<a id="validate-your-ai-use-case-in-foundry"></a>
<a id="foundry-agent-lab"></a>
<a id="foundry-agent-accelerator"></a>

<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme-header-dark.svg">
    <img src="docs/images/readme-header.svg" alt="Foundry Agent Accelerator. Built on Microsoft Foundry." width="400">
  </picture>
</h1>

**Foundry Agent Accelerator** helps you build, test, and deploy AI agents on
Microsoft Foundry. Bring your own agent or start from an example. This is not
an official Microsoft product or production software.

## Start here: pick your path

| I want to… | Start here |
| --- | --- |
| Build an agent | [Start from a template](docs/build-an-agent.md) |
| Evaluate an agent I already have | [Test your own agent](docs/experiments-own-agents.md) |
| Compare models or routers | [Compare your options](docs/experiments.md#start-with-one-comparison) |
| Run this privately in my Azure tenant | [Follow the private setup checklist](docs/zero-to-first-reply.md) |

**Start without Azure:** open the public [Architecture Explorer](https://michael-rechani.github.io/foundry-agent-accelerator/)
or try the Lab preview locally or in Codespaces. Neither makes model calls.

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/michael-rechani/foundry-agent-accelerator)

[Try the Lab in your browser](https://michael-rechani.github.io/foundry-agent-accelerator/lab-tour/)

[![Validate](https://github.com/michael-rechani/foundry-agent-accelerator/actions/workflows/validate.yml/badge.svg)](https://github.com/michael-rechani/foundry-agent-accelerator/actions/workflows/validate.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/michael-rechani/foundry-agent-accelerator/badge)](https://scorecard.dev/viewer/?uri=github.com/michael-rechani/foundry-agent-accelerator)
[![Latest release](https://img.shields.io/github/v/release/michael-rechani/foundry-agent-accelerator)](https://github.com/michael-rechani/foundry-agent-accelerator/releases/latest)
[![MIT license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![GitHub Codespaces](https://img.shields.io/badge/preview-Codespaces-24292f?logo=github)](https://codespaces.new/michael-rechani/foundry-agent-accelerator)
&nbsp;·&nbsp;
[Documentation](docs/README.md)
&nbsp;·&nbsp;
[Changelog](CHANGELOG.md)

**On this page:** [Get started](#get-started) · [How it works](#how-it-works) · [Why Microsoft Foundry](#why-microsoft-foundry-for-agent-evaluation) · [Sample agents](#explore-four-flagship-stories) · [Deploy to Azure](#deploy-to-azure) · [Scope and limitations](#scope-and-limitations) · [What's included](#whats-included) · [Automated checks](#automated-checks)

---

<a id="start-here"></a>
<a id="what-you-can-try"></a>
<a id="interactive-architecture"></a>

## Get started

| Start here | What you can do |
| --- | --- |
| [Architecture Explorer](https://michael-rechani.github.io/foundry-agent-accelerator/) | Walk through the Azure topology and traffic flows. This is a static GitHub Pages site, not a live Lab. |
| [Local preview](workbench/README.md#local-development) or [Codespaces](workbench/README.md#github-codespaces) | Open Chat, choose **Try a sample agent**, then **Try example**. The preview shows a labelled recorded answer, not a new one. Publishing and cloud storage are disabled. |
| [Deployed Lab](#deploy-to-azure) | With approved access, try **Finance & Billing**: it checks a sample agreement, does the arithmetic and leaves an `UNSENT DRAFT`. Live turns are billable. Follow the [demo script](docs/demos.md) for more. |

To run the local preview, install [Python and Node.js](docs/tool-versions.md#run-the-lab-on-your-computer-preview)
and run this from the repository root:

```sh
python scripts/start_local_preview.py
```

<a href="docs/images/screenshots/lab-chat-start-dark.png"><img alt="Chat starts with a message box and two buttons below it: Try a sample agent and Import an agent." src="docs/images/screenshots/lab-chat-start-dark.png"></a>

*The Lab's desktop Chat page, captured with sample responses.*

**Inspect real evaluation evidence without making a model call.** From the
repository root, render the [recorded support-agent comparison](evaluations/experiments/reports/support-router-vs-gpt-4-1.json):

```powershell
python evaluations/experiments.py render evaluations/experiments/reports/support-router-vs-gpt-4-1.json
```

It compares Model Router with a `gpt-4.1` pin on five cases, with three repeats
per case. See [Experiments](docs/experiments.md) to compare your own settings.

<a id="take-a-tour"></a>
<a id="foundry-voice-live-studio"></a>

<details>
<summary><strong>More Lab screenshots</strong> (from browser tests with sample responses, not live output)</summary>

| Model routing across replies | Auto-Route and the session meter |
| :---: | :---: |
| <a href="docs/images/screenshots/lab-model-routing-dark.png"><img alt="The Chat header's Model routing popover lists the reported models for two Customer Support replies." src="docs/images/screenshots/lab-model-routing-dark.png"></a> | <a href="docs/images/screenshots/lab-auto-route-dark.png"><img alt="Auto-Route dispatching to a specialist, with folded turn activity and the session meter." src="docs/images/screenshots/lab-auto-route-dark.png"></a> |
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

Terraform and **Azure Verified Modules** deploy the platform and the Lab into
your Azure subscription. The Lab uses managed identities to call Foundry and
reach private data services. Front Door is a publicly resolvable edge with a
private origin, not public ingress on the Container App.

<a href="docs/images/azure-architecture-dark.svg">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/azure-architecture-dark.svg">
    <img alt="Azure architecture at a glance: private workload network, peered management network, optional Front Door, Container Apps Lab, Foundry Agent Service, private data endpoints and the private CI runner." src="docs/images/azure-architecture.svg">
  </picture>
</a>

The maintainers' live Lab is a separate, access-controlled deployment: Microsoft
Entra sign-in at the Lab, with Azure Front Door Premium reaching private
Container Apps over Private Link.

- **Basic Chat is the default:** one selected agent answers, and the Lab streams
  the reply. **Auto-Route** sends actionable requests to an enabled specialist,
  runs distinct tasks across two or three specialists in parallel, or asks a
  clarifying question before dispatch.
- **Foundry runs the agents:** three Hosted Agents and one native Prompt Agent.
  The live Lab uses Model Router without an agent-level pin. The
  [default router configuration](terraform/variables.tf) lists 17 models;
  [fixed deployments](docs/model-retirement-and-quota.md#what-the-deployment-uses)
  are opt-in. Auto-Route's triage model is [configured separately](docs/lab-configuration-and-cost.md#model-limits).

| Deployment options (off by default) | Approval flag | Purpose |
| --- | --- | --- |
| **Azure Front Door Premium + WAF** | `approve_public_front_door` | Private Link HTTPS edge ([ingress guide](docs/ingress-access.md#pattern-b-front-door-premium-with-private-link)) |
| **Azure Bastion + jump box VM** | `approve_bastion_public_ip` / `approve_jumpbox_egress_public_ip` | Admin or presenter fallback ([Bastion root](terraform/bastion/README.md)) |
| **Azure API Management (AI Gateway)** | `approve_public_api_management` | Entra allowlists, token limits and MCP rate limits ([AI gateway](docs/ai-gateway.md)) |

<details>
<summary><strong>Animated topology walkthrough and agent-routing diagram</strong> (click to expand)</summary>

<a href="https://michael-rechani.github.io/foundry-agent-accelerator/">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/architecture-explorer-preview-dark.webp">
    <img alt="Animated preview of the Architecture Explorer stepping through the private Azure topology and its traffic scenarios." src="docs/images/architecture-explorer-preview.webp">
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

The accelerator builds on Foundry capabilities to evaluate agents on the
cases you choose:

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
  pinned models against a baseline using automated checks, measured reply
  times and list-price cost estimates, plus streaming time to first token (TTFT)
  for each conversation's first model call.

Use [Foundry Benchmarks (preview)](https://techcommunity.microsoft.com/blog/azure-ai-foundry-blog/benchmarks-in-microsoft-foundry-preview-standardized-model-and-agent-quality-che/4523711)
for standardized checks and [model leaderboards](https://learn.microsoft.com/azure/foundry/concepts/model-benchmarks)
to shortlist models. Then test the shortlist on your own questions. Microsoft's
[`ai-agent-evals`](https://github.com/microsoft/ai-agent-evals) GitHub Action is an
option for your own CI workflow; it isn't enabled by this repository.

Results are evidence to inspect under their recorded conditions, not a
universal model ranking or a production safety certification.

---

<a id="explore-four-flagship-stories"></a>

## Sample agents

The four sample agents use example inputs. Their tools use read-only fixtures,
calculators or, for Purchasing & Orders, the Lab's private MCP endpoint serving
example records. They don't write to customer systems. A person decides every
outcome.

- **Customer Support:** drafts calm replies and checks account and refund rules ([walkthrough](docs/demos.md#support-escalation-triage)).
- **Finance & Billing:** checks billing disputes and vendor invoices against signed agreements ([walkthrough](docs/demos.md#finance-and-contract-control)).
- **Document Assistant:** answers grounded questions from pasted policies and extracts fields ([walkthrough](docs/demos.md#form-field-extraction)).
- **Purchasing & Orders:** checks pricing, budgets and quote rules ([walkthrough](docs/demos.md#purchasing-and-orders)).

See the [flagship agent lineup](docs/flagship-agent-lineup.md) for who decides what.

---

<a id="quick-start"></a>

## Deploy to Azure

> [!IMPORTANT]
> **This isn't a low-cost starter.** Azure resources, model calls and hosted agents incur charges. Get cost approval first ([what the Lab costs](docs/costs.md), [line-by-line estimate](docs/lab-configuration-and-cost.md)) and inspect every Terraform plan before applying.

### Before you start

| You need | Details |
| --- | --- |
| PowerShell 7 | Run `deploy.ps1` with `pwsh`. Windows PowerShell 5.1 isn't supported. |
| Azure sign-in | `az login` to the target tenant, then `az account set --subscription <subscription-id>` to the same subscription you pass as `-Subscription`. |
| Subscription check | `./scripts/check-subscription.ps1 -Subscription '<subscription-id>' -Location westus3` reports roles, app-registration rights, provider registration, regional service availability, and default Model Router quota. It's read-only. |
| Azure roles | Owner, or Contributor plus User Access Administrator or Role Based Access Control Administrator, on the subscription. The private state backend and registry also need data access. See the [prerequisite checks](docs/lab-deployment.md#fresh-install-prerequisites). |
| Model quota | The default Model Router needs 250 free `GlobalStandard` capacity units in the chosen region. Preflight checks the actual model inputs after bootstrap. |
| Docker | The `image` stage needs a Linux `amd64` build and access to the private registry. |
| GitHub access | Only for the `identity` stage: `gh auth login` (or `GITHUB_TOKEN`) with admin rights on the repository. |
| Tool versions | See [tool versions](docs/tool-versions.md) for what to install and how to check it. |
| A private host | Required for remote-state plans and applies, private image pushes, and Lab access. The runbook covers the reviewed local-state exception for the initial platform apply when no host exists yet. |

The stage order matters. Start with [Zero to first reply](docs/zero-to-first-reply.md),
which links each step to the [deployment runbook](docs/lab-deployment.md).
Bootstrap and input preparation come before preflight. The runbook lists the
separate approvals for plans, agent publication, test-reply verification, and
authoring. More: [Terraform roots](terraform/README.md#at-a-glance) ·
[why Terraform](docs/reference/architecture-assessment.md#terraform-first-deployment) ·
[private agent deployment](docs/private-deployment.md).

<details>
<summary><strong>Where each deployment component lives</strong></summary>

1. **State backend:** [`terraform/bootstrap/`](terraform/bootstrap/README.md) provisions private state storage (run once, first).
2. **Platform (Foundry):** [`terraform/`](terraform/README.md) deploys Foundry, models and Agent Service.
3. **The Lab:** deploy [`workbench/`](docs/lab-deployment.md) (separate state). Use the private-host path for your first install. The maintainers' image workflow is manual and [does not run as-is in a fork](docs/lab-release-and-rollback.md#using-your-own-fork-or-tenant).
4. **Prebuilt agents:** publish and verify from [`hosted-agents/`](hosted-agents/README.md).
5. **Optional roots:** [private CI runner](terraform/runner/README.md), [deploy identity](terraform/identity/README.md), [monitoring](terraform/monitoring/README.md), [agent creation](docs/agent-creation.md#enable-publication) or [Bastion](terraform/bastion/README.md).
6. **Verify:** run one end-to-end scenario from the [demo guide](docs/demos.md) before presenting.

</details>

---

<a id="engagement-scope"></a>
<a id="production-considerations"></a>

## Scope and limitations

- **Sample, not production or an official Microsoft product.** Built for demonstrations, workshops and technical validation. Agents process only supplied text with sample data and never connect to live customer systems or Microsoft 365.
- **People decide, and scorecards are samples.** Quoted matches show where text came from, not that it's true. Each prebuilt template stays **Waiting for a person** until someone records sign-off. Results are in [`workbench/agent_scorecards.json`](workbench/agent_scorecards.json) and explained in the [library scorecards](docs/reference/library-scorecards.md). Treat them as a sample check, not proof of production quality.
- **Live and opt-in are different.** The maintainers' Lab uses Front Door and Entra sign-in. A fresh Terraform deployment turns on Entra sign-in by default and needs an app registration; Front Door stays off. With sign-in turned off, saved records are shared. Agent publishing, live evaluation runs, and [preview memory snapshots](hosted-agents/README.md#faster-first-reply-with-memory-snapshots-preview-off-by-default) each have their own opt-in. See [ingress access](docs/ingress-access.md) and [Lab evaluations](docs/lab-evaluations.md).
- **Governance and guardrails.** Controls and open gaps are mapped to the **OWASP Top 10 for Agentic Applications** in the [governance map](docs/governance.md). The `lab-baseline` Responsible AI policy blocks direct and supported document-based prompt attacks and protected text, and annotates protected code. Foundry blocks surface as `content_filtered` (`HTTP 400`). The document shield does not automatically cover all hosted-agent or retrieval paths.

---

<a id="repository-layout"></a>

## What's included

The repository is **Foundry Agent Accelerator**. The app in `workbench/` is the **Foundry Agent Lab**.

| Folder | What it contains |
| --- | --- |
| [`workbench/`](workbench/) | The Lab: React and TypeScript UI, FastAPI backend, Playwright suite and Lab Terraform |
| [`hosted-agents/`](hosted-agents/) | Baseline agent, hosted runtime and deploy library, `.agent-bundle.zip` tooling, publish and rollback scripts. The four sample agent definitions live in [`workbench/agent_templates/agents/`](workbench/agent_templates/agents/). |
| [`terraform/`](terraform/) | Private Foundry landing zone (Azure Verified Modules) plus optional runner, identity, monitoring and Bastion roots |
| [`evaluations/`](evaluations/) | Test cases, offline checks and optional live Foundry evaluations |
| [Add-ons](addons/README.md) | Optional add-on packages (`knowledge-search`, `code-interpreter`) |
| [Scripts](scripts/README.md) | Tool installation, local deployment inputs, state migration and operator checks |
| [`docs/`](docs/) | Guides, sample inputs, diagrams, governance map, runbooks and [`docs/reference/`](docs/reference/) |
| [`cost-comparison/`](cost-comparison/) | Azure GPU VM versus Foundry hosted-agent cost calculator |

Start with the [documentation index](docs/README.md), which also has a glossary. For problems, see [diagnostics and troubleshooting](docs/lab-diagnostics.md). To add your own agents, see the [extension guide](docs/reference/architecture-assessment.md).

<a id="validation"></a>

## Automated checks

The [Validate workflow](.github/workflows/validate.yml) checks Markdown links and
anchors and verifies generated diagrams. It also runs Python, TypeScript,
Terraform, desktop Playwright and offline Docker smoke checks on code changes
and pushes to `main`; qualifying docs-only PRs skip the slower jobs. Validation
doesn't deploy to Azure or make live model calls. See [Contributing](CONTRIBUTING.md)
for local commands and [Governance](docs/governance.md) for supply-chain checks.

## License and sharing

Released under the [MIT License](LICENSE). See [Contributing](CONTRIBUTING.md), [Code of Conduct](CODE_OF_CONDUCT.md) and [SECURITY.md](SECURITY.md) · [Changelog](CHANGELOG.md) · [Releases](https://github.com/michael-rechani/foundry-agent-accelerator/releases) · [Issues](https://github.com/michael-rechani/foundry-agent-accelerator/issues) · [Good first issues](https://github.com/michael-rechani/foundry-agent-accelerator/labels/good%20first%20issue) · [Discussions](https://github.com/michael-rechani/foundry-agent-accelerator/discussions) · [Cite](CITATION.cff).

<a id="references"></a>
