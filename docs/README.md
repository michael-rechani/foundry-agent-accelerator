# Documentation

[Home](../README.md) / Docs

## Choose your path

| I want to… | Start here |
| --- | --- |
| **See it in 5 minutes** | Try the [recorded tour](https://michael-rechani.github.io/foundry-agent-accelerator/lab-tour/), open the [architecture explorer](https://michael-rechani.github.io/foundry-agent-accelerator/architecture/), or browse the [four sample agents](use-case-library.md). |
| **Compare agents before you ship** | Deploy, then [run your first comparison](zero-to-first-reply.md#8-run-your-first-comparison). |
| **Present a demo** | Use the [demo checklist and scripts](demos.md). |
| **Build an agent** | [Start from a template](build-an-agent.md). |
| **Evaluate your own agent** | [Test an existing Foundry agent](experiments-own-agents.md). |
| **Compare models or routers** | [Start with one comparison](experiments.md#start-with-one-comparison). |
| **Deploy privately in Azure** | Follow [zero to your first agent reply](zero-to-first-reply.md). |

**Names used in these guides:** the repository is **Foundry Agent Accelerator**.
Its browser app is the **Foundry Agent Lab** ("the Lab"). The app's code is in
the [`workbench/`](../workbench/) folder.

## Find a guide

### Try the samples

Start with the [offline preview](../workbench/README.md#local-development) if
you don't have access to a deployed Lab. The live demo needs approved access
and makes billable model calls. Both use example data.

| Guide | Use it to |
| --- | --- |
| [Demos, script, and handoff](demos.md) | Run the pre-demo check, 5- or 10-minute live script, example scenarios with expected findings, presenter guide, and post-demo handoff. |
| [Flagship agent lineup](flagship-agent-lineup.md) | Review the four flagship agents, multi-industry adaptation matrix, and 1-day customization playbook. |
| [Use-case library](use-case-library.md) | Browse what the four flagship agents do and where to Try it, Test it, or Make your own. |
| [Create and try a baseline agent](agent-creation.md) | Build, preview, export/remix, and (when operator-enabled) publish a custom agent from a template. |
| [Lab pages and access](lab-pages-and-access.md) | See what each Lab page does and who can reach the Lab. |
| [Lab chat, saving, and limits](lab-conversations.md) | Understand the agent catalog, saved history, 30-day retention, and request limits. |

<a id="deploy-and-operate"></a>

### Deploy

| Guide | Use it to |
| --- | --- |
| [Infrastructure](../terraform/README.md) | Deploy platform Terraform, configure Model Router/guardrails, and manage remote state. |
| [Operator scripts](../scripts/README.md) | Find tool setup, input preparation, state migration and retirement checks. |
| [The Lab](../workbench/README.md) | Run the Lab locally and find Lab reference docs. |
| [Deploy the Lab](lab-deployment.md) | Follow the staged fresh install, from Terraform and the first image build to a verified reply. |
| [Zero to your first agent reply](zero-to-first-reply.md) | Follow the short, staged checklist from a fresh subscription to a first reply and a first comparison; each step links to the runbook. |
| [Hosted agents](../hosted-agents/README.md) | Publish, test, and roll back prebuilt hosted agents. |
| [Private deployment runbook](private-deployment.md) | Publish agent updates from a private-network machine. |
| [Application ingress options](ingress-access.md) | Plan Application Gateway WAF v2 or Front Door Premium + Private Link ingress. |
| [Bastion](../terraform/bastion/README.md) | Manage the optional Standard Azure Bastion stack. |
| [CI runner](../terraform/runner/README.md) | Manage the private self-hosted runner for approved `main`-only workflows. |

### Run day to day

| Guide | Use it to |
| --- | --- |
| [Day 2 operations](day-2.md) | Run a live Lab: [upgrade a release](upgrading.md), [restore Cosmos DB](restore-cosmos.md), [remove the Lab](remove-the-lab.md), and [handle a model retirement or quota change](model-retirement-and-quota.md). |
| [Lab releases and rollback](lab-release-and-rollback.md) | Roll out a new image, roll it back, or recover after a subscription suspension. |
| [Lab configuration, storage, and cost](lab-configuration-and-cost.md) | Check what a deployment costs, then inspect Lab settings, Cosmos DB storage and model limits. |
| [What the Lab costs](costs.md) | See typical monthly cost, what each run costs, optional add-ons and ways to save, from a real deployment. |
| [Lab diagnostics, troubleshooting, and alerts](lab-diagnostics.md) | Use the symptom-to-fix table, live `/#architecture` map, logs, budget alerts, and cache checks. |
| [Tool versions and upgrades](tool-versions.md) | Verify required Terraform, Python, and Node.js versions and upgrade safely. |

### Secure and observe

| Guide | Use it to |
| --- | --- |
| [Threat model](threat-model.md) | See what the Lab protects, the main threats, the gaps that exist today, and the controls to add. |
| [Production security for agents](agent-security.md) | Lock down agents for production: egress firewall, identity, prompt protections, monitoring and adversarial testing. |
| [Credentials and protected state](credentials.md) | Keep secrets in Key Vault, scan commits, and protect Terraform state. |
| [Permissions reference](permissions.md) | Review every Azure role Terraform assigns and every prerequisite role you grant. |
| [Security policy](../SECURITY.md) | Report suspected vulnerabilities and handle exposed credentials. |
| [Agent monitoring](../terraform/monitoring/README.md) | Connect metadata-only agent traces to private Application Insights. |
| [Observability integration](observability-integration.md) | Connect Foundry and Lab GenAI telemetry to Azure AI Observatory (Managed Grafana). |
| [Lab telemetry metrics](lab-telemetry.md) | Send opt-in, metadata-only OpenTelemetry metrics to any OTLP endpoint or Collector for Prometheus and Grafana. |
| [Open standards](open-standards.md) | Export traces and datasets in open formats, and score experiments with your own evaluator. |
| [APIM AI Gateway](ai-gateway.md) | Route opt-in direct model and MCP calls through APIM Standard/Premium v2. |

### Build and customize

For developers extending agents, running evaluations, or customizing the platform.

| Guide | Use it to |
| --- | --- |
| [Interactive Architecture Explorer](https://michael-rechani.github.io/foundry-agent-accelerator/architecture/) | Explore the 15-node private Azure topology, Auto-Route vs. Coordinator flows, Private Endpoints, DNS, RBAC, and Terraform paths (also in the Lab under **Architecture** and **Troubleshoot**, with live probes). |
| [Architecture](architecture.md) | Review components, data flows, routing, operations, and trust boundaries. |
| [Agent governance and risk map](governance.md) | Map controls (`lab-baseline` RAI policy, `content_filtered`) and gaps to OWASP Agentic Top 10. |
| [Evaluations overview](../evaluations/README.md) | Run offline answer-quality tests and check scorecards. |
| [Evaluations: test cases, live runs, and tracing](evaluations.md) | Review acceptance test cases, staging/cost/retention for live runs, SDK contract, comparison rules, and tracing. |
| [Lab evaluations](lab-evaluations.md) | Compare saved reports and understand the separate opt-ins for live runs and durable storage. |
| [Agent Optimizer](agent-optimizer.md) | Improve hosted-agent instructions and model selection behind a review gate. |
| [Experiments](experiments.md) | Compare quality, speed, cost, and safety against a baseline. Reports without paired case evidence give a descriptive comparison only. |
| [Private experiment runbook](experiments-private-runs.md) | Run approved live batches on the private runner, plan around shutdowns, and resume interrupted runs. |
| [Experiments on your own agent](experiments-own-agents.md) | Compare versions of a deployed agent, or two versions of its instructions. |
| [Evaluate a customer endpoint](customer-endpoints.md) | Run Quick Check against an authorized customer-hosted HTTPS API through the opt-in endpoint adapter. |
| [Benchmarking roadmap](roadmap-benchmarking.md) | See the planned path to a self-service benchmarking platform: gaps, slices, order and UX direction. Planned, not shipped. |
| [Cost comparison](../cost-comparison/README.md) | Compare Azure GPU VM costs with Foundry hosted-agent costs. |
| [Optional integrations](optional-integrations.md) | Review integration paths outside the core demo. |
| [Add-ons](../addons/README.md) | Browse the optional packages and run their offline checks. |
| [Add-on package format](addon-package-format.md) | Write a package manifest and review its plan checks and approval boundaries. |
| [Knowledge retrieval design](knowledge-retrieval.md) | Review the flag-gated, read-only Azure AI Search lookup pattern (off by default). |
| [Lab frontend](../workbench/frontend/README.md) | Run, test, and build the React app and catalog snapshot. |
| [Architecture artwork](images/README.md) | Edit and rebuild the SVG/PNG diagrams. |

### Deep reference & history

Design rationale, optional/retired patterns, scorecards, and verification records under [`docs/reference/`](reference/).

| Guide | Use it to |
| --- | --- |
| [Extension guide](reference/architecture-assessment.md) | Add new agent examples and compare native Foundry capabilities. |
| [Shared plumbing design](reference/shared-plumbing-design.md) | Find shared runtime helpers, metadata sources, and migration history. |
| [Coordinator profiles](reference/agent-profiles.md) | Configure an optional hosted coordinator agent (reference pattern; retired in live Lab). |
| [Agent library scorecards](reference/library-scorecards.md) | Inspect offline acceptance cases, template scorecards (`GET /api/agent-scorecards`), and human sign-off. These are samples, not proof of production quality. |
| [Governed review API](reference/apim-review-api.md) | Publish the optional coordinator review API through APIM with Entra allowlists. |
| [Platform plan verification](reference/platform-plan-verification.md) | Review the platform Terraform plan-verification baseline. |

## What's in the repository

| Folder | What's in it |
| --- | --- |
| [`workbench/`](../workbench/) | The Lab: React app, FastAPI backend, and its Terraform. |
| [`hosted-agents/`](../hosted-agents/) | Prebuilt agents and how to publish them. |
| [`terraform/`](../terraform/) | Private platform infrastructure. |
| [`evaluations/`](../evaluations/) | Offline tests, scorecards, and comparison tooling. |
| [`addons/`](../addons/) | Optional add-on packages. |
| [`scripts/`](../scripts/) | Tool setup, input preparation, and deploy scripts. |
| [`cost-comparison/`](../cost-comparison/) | GPU VM and hosted-agent cost comparison. |
| [`docs/`](.) | These guides. |

## Terms used in these guides

| Term | Meaning |
| --- | --- |
| **Microsoft Foundry** | Azure service hosting models and agents (shortened to **Foundry**). |
| **Foundry project** | Workspace (`hosted-agents-<environment>`) holding agents, deployments, and connections; not an agent itself. |
| **Hosted agent** | Custom agent code packaged and run by Foundry Agent Service; each publish creates an immutable **version** selected by an **endpoint route**. |
| **The Lab** | The **Foundry Agent Lab**: the browser app in [`workbench/`](../workbench/). The repository as a whole is **Foundry Agent Accelerator**. |
| **Prebuilt agents** | Flagship/baseline agents published from [`hosted-agents/`](../hosted-agents/) (see [agent names](#agent-names)). |
| **Created agents** | Custom agents published from **Agents** > **Design** (`/#build`) or **Quick start** (`/#create`), listed under **Published** (`/#created`). |
| **Linked versions** | Existing Foundry versions an operator [adds to shared Chat after a Quick Check](lab-evaluations.md#add-a-tested-version-to-chat). Each version needs separate approval. |
| **Auto-Route** | Optional routing: dispatches actionable work to one specialist (`direct`) or distinct tasks to 2–3 specialists (`multi`); asks a clarifying question with chips (`clarify`) when needed. |
| **Coordinator** | Optional multi-agent reference pattern where a hosted coordinator calls specialists as tools ([coordinator profiles](reference/agent-profiles.md)); retired in the live Lab. |
| **Specialist** | An agent that can answer directly without delegating. Linked versions also need explicit permission to receive **Auto-Route** messages. |
| **Platform infrastructure** | Shared Azure resources in [`terraform/`](../terraform/); Lab, Bastion, monitoring, runner, and identity use separate roots and state. |
| **Operator / Developer / User** | **Operator** deploys Azure/Lab and approves publication; **Developer** edits and publishes prebuilt agents; **User/reviewer** tests with example data and makes all decisions. |
| **Private network** | Approved VNet access only (private runner, VPN/ExpressRoute, or optional Bastion + jumpbox). |
| **Available / Preview / Planned** | **Available** = code + walkthrough included (not pre-deployed); **Preview** = adapted agent needing extra testing; **Planned** = not implemented. |

## Agent names

| Lab display name | Lab catalog ID | Foundry agent name | Runtime | Source |
| --- | --- | --- | --- | --- |
| **Customer Support** | `customer-support-escalation` | `customer-support-escalation-agent` | Hosted Agent | [`customer-support-escalation.json`](../workbench/agent_templates/agents/customer-support-escalation.json) |
| **Finance & Billing** | `finance-contract-control` | `finance-contract-control-agent` | Hosted Agent | [`finance-contract-control.json`](../workbench/agent_templates/agents/finance-contract-control.json) |
| **Document Assistant** | `document-intake` | `document-intake-prompt-agent` | Native Foundry Prompt Agent (`PromptAgentDefinition`, no container) | [`document-intake.json`](../workbench/agent_templates/agents/document-intake.json) |
| **Purchasing & Orders** | `purchasing-order-assistant` | `purchasing-order-assistant-agent` | Hosted Agent (MCP-backed) | [`purchasing-order-assistant.json`](../workbench/agent_templates/agents/purchasing-order-assistant.json) |
| Not listed in Lab | N/A | `basic-responses-agent` | Hosted Agent baseline | [`basic-responses-agent/`](../hosted-agents/basic-responses-agent/) |

All four flagships appear in the default **Browse agents** catalog. In the
private Lab, [enable agents for Chat](lab-conversations.md#choose-which-agents-can-answer-in-chat)
before using them. **Auto-Route** appears with at
least two eligible specialists.

## Related content

- [Home](../README.md) · [Demos](demos.md) · [Architecture](architecture.md) · [Hosted agents](../hosted-agents/README.md)
