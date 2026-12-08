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

Design, test, package, and deploy hosted agents on **Microsoft Foundry** in a
private-by-default Azure landing zone. This accelerator pairs an interactive
**Agent Factory Studio** ("the Lab") with reusable Terraform (Azure Verified
Modules), hosted-agent code, and offline/live evaluations—so teams can move
from a free-form prompt idea or imported `.agent-bundle.zip` to a reviewed,
governed Foundry deployment without public runtime endpoints or Bastion-first
deployments.

<a id="interactive-architecture"></a>

## Interactive Azure Architecture & Live Traffic Flow

<a href="https://michael-rechani.github.io/foundry-agent-accelerator/">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/architecture-explorer-preview-dark.webp">
    <img alt="Animated preview of the Interactive Azure Private Infrastructure and Live Traffic Flow Explorer showing live traffic across all 7 scenarios including Streamlined Auto-Route, Private CI Deploy across the peered Management VNet, and the optional Bastion/Jumpbox toggle — click to launch the live interactive explorer on GitHub Pages." src="docs/images/architecture-explorer-preview.webp">
  </picture>
</a>

[**▶ Launch the Live Interactive Explorer (GitHub Pages) ↗**](https://michael-rechani.github.io/foundry-agent-accelerator/)
&nbsp;·&nbsp; Also built into the Lab at `/#architecture` (**Operations** > **Architecture**) — browser only, zero Azure setup or sign-in.

Click the diagram above to open the live interactive explorer: compare
**Streamlined Auto-Route** vs **Coordinator**, step through all **7 traffic
scenarios** (including **6. Private CI Deploy** across the peered Management
VNet), toggle the optional **Bastion: Off / On** admin fallback, and inspect
every Azure service's SKU, Private Endpoint, Private DNS zone, Entra RBAC role,
and Terraform source file.

> [!NOTE]
> **Sample accelerator, not an official Microsoft product.** Local preview makes
> no model calls. An installed Lab is not automatically a live demo: fresh
> installations still require approved agent publication, verified routing,
> synthetic end-to-end acceptance, and separate authoring-permission approval.
> See the
> [fresh-install readiness gates](docs/lab-deployment.md#fresh-install-approval-and-acceptance-gates)
> and the opt-in
> [low-cost input profile](docs/lab-deployment.md#fresh-install-low-cost-profile).

## What makes this accelerator different

| Pillar | What ships today |
| --- | --- |
| **Agent Factory Studio & Split-Pane Live Agent Canvas** | Free-form **Chat** with live Server-Sent Events (SSE) streaming, a calm folded turn-activity drawer, and an always-visible monochrome session meter docks a live blueprint canvas beside the conversation—complete with versioned `Imported` / `v1` / `v2` revisions, field- and line-level **Changes** diffs, sample-case draft testing, and portable `.agent-bundle.zip` round-trip import and remix. |
| **Foundry Voice Live Studio** | Bidirectional 24 kHz PCM16 speech-to-speech over same-origin `WS /api/voice/session` (with zero-credential simulated walkthroughs), voice barge-in, verified live tool-call receipts, and copyable `UNSENT DRAFT — Human confirmation required` handoff cards for **Support escalation triage** and **Field operations & safety copilot**. |
| **Streamlined Auto-Route + Model Router** | Fast ~100-token Container Apps intent triage (with opt-in `cost`-mode `model-router-triage`) dispatches full evidence straight to the right specialist over live SSE—saving a full LLM hop and avoiding double-sending attachments—with deterministic fallback to **Coordinator** mode for multi-specialist synthesis. Uses Foundry `model-router` balanced routing by default. |
| **Private-by-Default Azure Landing Zone** | Single-subscription private VNet topology with Private Link and private endpoints for Foundry, Cosmos DB, Storage, AI Search, and ACR; managed identities everywhere (zero API keys); opt-in **Azure Front Door Premium + WAF** and **Microsoft Entra ID EasyAuth** sign-in with owner-scoped history and creator allowlists. |
| **Bastion-Free Private CI/CD** | An approved private self-hosted Ubuntu CI runner in the peered management VNet authenticates via OIDC to plan and apply Terraform against private state, build and push Lab images to private ACR, and deploy hosted agents over private endpoints. Azure Bastion and Jumpbox stay strictly optional, off-by-default fallbacks. |
| **Built-In Governance & Guardrails** | Controls and known gaps mapped to the **OWASP Top 10 for Agentic Applications**, Terraform-managed `lab-baseline` Foundry Responsible AI policy, distinct `content_filtered` (`HTTP 400`) handling with no unguarded fallback, offline and opt-in live evaluations, plus Gitleaks, CodeQL, and OpenSSF Scorecard in CI. |

<a id="take-a-tour"></a>

<a href="docs/images/lab-tour-dark.svg"><img alt="Tour of the Foundry Agent Lab in eight steps: design and remix in the Split-Pane Live Agent Canvas with revision diffs and .agent-bundle.zip import, use Streamlined Auto-Route with folded turn activity and the session meter in Chat, run spoken walkthroughs in Foundry Voice Live Studio with verified tool receipts and unsent drafts, browse the four flagship agents in the Library, inspect five-by-five test results, test a draft and carry accepted instructions into Create agent, take a portable bundle to Microsoft Foundry, and explore the Interactive Architecture Explorer." src="docs/images/lab-tour-dark.svg"></a>

| Split-Pane Live Agent Canvas & Bundle Remix | Streamlined Auto-Route, Folded Activity & Session Meter |
| :---: | :---: |
| <a href="docs/images/screenshots/lab-live-canvas-dark.png"><img alt="Split-Pane Live Agent Canvas docked beside live SSE Chat showing an imported .agent-bundle.zip package, Imported/v1/v2 revision pills, and the Changes diff view." src="docs/images/screenshots/lab-live-canvas-dark.png"></a> | <a href="docs/images/screenshots/lab-auto-route-dark.png"><img alt="Streamlined Auto-Route in Chat showing direct specialist dispatch on Turn 1, Coordinator handoff on Turn 2, folded turn activity receipts, and the monochrome session meter." src="docs/images/screenshots/lab-auto-route-dark.png"></a> |
| Live SSE blueprint editing, `Imported`→`v2` diffs & `.agent-bundle.zip` remix ([guide](docs/agent-creation.md#split-pane-live-agent-canvas-and-bundle-remix)) | ~100-token direct triage, calm folded activity drawer & monochrome session meter ([architecture](docs/architecture.md#agent-collaboration)) |

### Foundry Voice Live Studio

Open **Voice Live** in the sidebar (`/#voice`) to run bidirectional 24 kHz
PCM16 speech-to-speech calls over `WS /api/voice/session`—or zero-credential
simulated walkthroughs—with **Support escalation triage** and **Field
operations & safety copilot**, live barge-in, verified tool-call receipts, and
copyable `UNSENT DRAFT — Human confirmation required` closeout cards.

<a href="docs/images/screenshots/lab-voice-live-dark.png">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/screenshots/lab-voice-live-dark.png">
    <img alt="Foundry Voice Live Studio showing an active Support escalation triage call with Interrupt (Barge-in) controls, live caller and assistant transcript turns, verified lookup_support_account and calculate_sla_elapsed tool receipts, a copyable UNSENT DRAFT — Human confirmation required handoff card, and the 24 kHz PCM16 session meter." src="docs/images/screenshots/lab-voice-live.png">
  </picture>
</a>

<details>
<summary><strong>What each step of the 8-step tour shows</strong></summary>

1. **Live agent canvas.** **Chat** opens as a clean, free-form conversation
   with the **Agent designer** and streams replies live over Server-Sent Events
   (SSE) with a calm folded turn-activity drawer and monochrome session meter.
   As a blueprint takes shape—or when you drag and drop an exported
   `.agent-bundle.zip` or `.foundry-agent.json` to remix—the
   [Split-Pane Live Agent Canvas](docs/agent-creation.md#split-pane-live-agent-canvas-and-bundle-remix)
   docks beside the chat with versioned revision history (`Imported`, `v1`,
   `v2`, …), field- and line-level **Changes** diffs, draft testing, and
   one-click export to a prompt definition or portable `.agent-bundle.zip`.
2. **Auto-route chat.** Choose **Auto-Route** from the Chat header for fast
   direct specialist dispatch on single-agent turns, with automatic fallback
   handoff whenever a turn needs multi-agent coordination—keeping routing and
   tool receipts folded cleanly behind the turn activity toggle while the
   monochrome session meter tracks tokens and latency.
3. **Voice Live Studio.** Open **Voice Live** (`/#voice`) for bidirectional
   24 kHz PCM16 speech-to-speech or zero-credential simulated calls with
   **Support escalation triage** and **Field operations & safety copilot**,
   complete with live barge-in, verified tool receipts, and copyable
   `UNSENT DRAFT` handoff cards.
4. **Browse agents.** **Agents** > **Library** lists the four cross-industry
   flagship agents (**Library**, **Ready to chat**, and **Made in this Lab**),
   offline **Match by job description** word matching (no AI call, nothing sent
   or saved), and **Guided demos** for four ready-made scenarios.
5. **Test results.** Inspect five-by-five scorecard metrics for each sample
   agent: answers passed, latency, model cost per answer, and human sign-off
   status (**Waiting for a person** until someone reviews the recorded answers).
6. **Test a draft.** **Test this draft first** evaluates a template draft on
   sample cases without publishing, proposes a diffed revision of the task
   instructions for human **Accept revision** or **Discard**, and carries the
   accepted text straight into **Create agent**. See
   [test a draft before you create it](docs/agent-creation.md#test-a-draft-before-you-create-it).
7. **Take it to Foundry.** Download the agent definition, sample test requests,
   or a portable `.agent-bundle.zip` package, then follow the checklist to
   deploy it in your own Microsoft Foundry project. Tools and document sources
   still need to be configured and tested in Foundry.
8. **Architecture explorer.** Open **Architecture** (`/#architecture` or on
   [GitHub Pages](https://michael-rechani.github.io/foundry-agent-accelerator/))
   to step through all 7 live traffic scenarios across the private Azure VNet
   topology and inspect every service's SKU, Private Endpoint, Private DNS
   zone, Entra RBAC role, and Terraform file.

[Open the full tour](docs/images/lab-tour-dark.svg) ·
[Live Agent Canvas](docs/images/screenshots/lab-live-canvas-dark.png) ·
[Auto-Route Chat](docs/images/screenshots/lab-auto-route-dark.png) ·
[Voice Live Studio](docs/images/screenshots/lab-voice-live-dark.png) ·
[Create agent](docs/images/screenshots/lab-create-agent-dark.png) ·
[All screenshots](docs/images/README.md#lab-screenshots)

Primary sidebar navigation stays flat: **Chat**, **Agents** (**Library**,
**Ready to chat**, **Made in this Lab**, plus **Guided demos** and **Create
agent**), **Voice Live**, and **Shared history** (shown as **Saved history**
when opt-in Entra sign-in is enabled). Toggle **Under the hood** at the bottom
of the sidebar to reveal **Operations** (**Overview**, **Architecture**,
**Performance**, **Request log**), **Workspace tools** (**Projects**,
**Add-ons**), and Foundry portal links. **Architecture** also opens directly
via `/#architecture` (or standalone on
[GitHub Pages](https://michael-rechani.github.io/foundry-agent-accelerator/)).
**Document reviews** opens via `/#reviews` or a saved-review link. See the
[Lab guide](docs/lab-pages-and-access.md#pages) for every page.

</details>

**On this page:**
[Get started](#get-started) · [How it works](#how-it-works) ·
[Four flagship stories](#explore-four-flagship-stories) · [Deploy to Azure](#deploy-to-azure) ·
[Scope and limitations](#scope-and-limitations) ·
[What's included](#whats-included) · [Documentation](#documentation) ·
[Automated checks](#automated-checks)

---

<a id="start-here"></a>
<a id="scenarios-and-status"></a>
<a id="what-you-can-try"></a>
<a id="choose-a-demo"></a>
<a id="run-a-demo"></a>
<a id="validate-and-compare"></a>
<a id="check-answer-quality"></a>

## Get started

Choose your path based on what you have available today.

| I want to... | Start here | Prerequisites |
| --- | --- | --- |
| Explore the private Azure architecture & live traffic flow | [Launch Interactive Architecture Explorer](https://michael-rechani.github.io/foundry-agent-accelerator/) (also `/#architecture` in the Lab) | Browser only — zero Azure setup or sign-in. |
| Preview the Lab with zero Azure setup | [Open in GitHub Codespaces](workbench/README.md#github-codespaces) | GitHub account only. Local preview makes no model calls. |
| Present or walk through guided demos | [Showcase and presenter guide](docs/showcase.md) · [Demo guide](docs/demos.md) | Reading needs nothing; live runs need a deployed Lab. |
| Design, remix, or publish a hosted agent | [Create and try a baseline agent](docs/agent-creation.md) | Operator-enabled Lab, model deployments, and cost confirmation. |
| Browse agents, scorecards, and bundles | [Lab guide](docs/lab-pages-and-access.md#pages) · [Portable bundles](hosted-agents/README.md#portable-agent-bundles) | Deployed Lab for browsing (no model calls until you chat). |
| Run offline checks or live evaluations | [Evaluations](evaluations/README.md) | Offline checks: nothing. Live Foundry runs: test environment and approval. |
| Deploy the full private platform to Azure | [Deploy to Azure](#deploy-to-azure) · [`./deploy.ps1`](deploy.ps1) | Azure permissions, model quota, private network access, and cost approval. |

Review the four cross-industry flagship agents, Voice Live channels, and
1-day customization playbook in the
[flagship agent lineup](docs/flagship-agent-lineup.md).

---

<a id="architecture"></a>

## How it works

### What runs in Azure

The entire core platform deploys into one Azure subscription on private
networks using **Terraform** and **Azure Verified Modules**, with managed
identities throughout (zero API keys) and public network access disabled on
runtime and data services.

<a href="https://michael-rechani.github.io/foundry-agent-accelerator/"><img alt="Azure architecture at a glance: one subscription and resource group hold a private workload network, a peered management network, Microsoft Foundry, data services, and shared services. Public access is off except an opt-in Azure Front Door Premium edge with WAF and opt-in Microsoft Entra ID sign-in. Six numbered steps follow one user request from Front Door Premium (1) over Private Link into the internal Azure Container Apps Lab (2), from the Lab over HTTPS and the Responses API with live SSE streaming and managed identity to Microsoft Foundry Agent Service (3), from Foundry's VM-isolated agent sandboxes to Foundry Models using model-router by default (4), from Foundry Agent Service through the delegated agent network to Cosmos DB, Storage, and AI Search via private endpoints (5), and from the Lab to Cosmos DB for its own saved records (6). Separately, GitHub Actions triggers an approved private self-hosted CI runner VM in the management network to run Terraform, push Lab images to private Azure Container Registry, and deploy hosted agents over private endpoints without Bastion. Optional, off-by-default Azure Bastion and a private Jumpbox VM sit in the management network as an admin or presenter fallback. Click to open the interactive explorer." src="docs/images/azure-architecture-dark.svg"></a>

1. **Private-Link edge (opt-in):** Users and presenters connect over HTTPS to
   **Azure Front Door Premium** protected by WAF (IP allowlist or Entra client
   rate-limit), with optional **Microsoft Entra ID** sign-in via Container Apps
   EasyAuth. ([Front Door Premium setup](docs/ingress-access.md#pattern-b-front-door-premium-with-private-link))
2. **Internal Lab app:** Front Door reaches the internal **Azure Container
   Apps** Lab over Front Door-managed Private Link. The Container Apps
   environment keeps public network access disabled and enforces approved
   ingress rules.
3. **Live SSE Responses API & Voice Live WebSocket:** The Lab calls
   **Microsoft Foundry Agent Service** over HTTPS and WebSockets through its
   private endpoint using managed identity, streaming live SSE replies,
   running optional Auto-Route intent triage, and bridging bidirectional
   24 kHz PCM16 Voice Live sessions.
4. **VM-isolated agents & Model Router:** Foundry runs hosted agents inside
   managed, VM-isolated session sandboxes and routes inference through
   **Foundry Models** using `model-router` balanced routing by default (with
   `gpt-4.1` available when routing is disabled).
5. **Private data access:** Foundry connects hosted agents to the delegated
   agent network in the workload VNet so they reach Cosmos DB, Storage, and AI
   Search privately via private endpoints.
6. **Lab records:** The Lab stores saved reviews and history in Cosmos DB over
   the same private endpoint (shared by default, or owner-scoped when opt-in
   Microsoft Entra ID sign-in is enabled).

**Bastion-free private CI/CD:** GitHub Actions triggers an approved **private
self-hosted Ubuntu CI runner** VM in the peered management VNet (private IP
only, OIDC authentication) to run Terraform against private state, build and
push Lab images to private Azure Container Registry, and deploy hosted agents
to Foundry across private endpoints.

| Optional opt-in add-on | Default | Explicit approval flag | Purpose |
| --- | --- | --- | --- |
| **Azure Front Door Premium + WAF** | Off | `approve_public_front_door` | Private Link HTTPS edge for browser presenters without VPN/Bastion ([ingress guide](docs/ingress-access.md#pattern-b-front-door-premium-with-private-link)) |
| **Azure Bastion + Jumpbox VM** | Off | `approve_bastion_public_ip` / `approve_jumpbox_egress_public_ip` | Admin or presenter fallback inside the management VNet ([Bastion root](terraform/bastion/README.md)) |
| **Azure API Management** | Off | `approve_public_api_management` | Optional AI gateway outside the default request flow ([optional integrations](docs/optional-integrations.md)) |

*Logical view, not a resource inventory. Every optional public edge or access
component is off by default and requires explicit Terraform approval. Review the
[Terraform guide](terraform/README.md) and
[How people reach the Lab](docs/ingress-access.md) before enabling one.*

[Interactive Explorer (GitHub Pages)](https://michael-rechani.github.io/foundry-agent-accelerator/) ·
[Full size](docs/images/azure-architecture-dark.svg) ·
[SVG template](docs/images/azure-architecture.template.svg) ·
[Architecture guide](docs/architecture.md) ·
[Agent names](docs/README.md#agent-names)

> [!TIP]
> **Explore this full topology interactively:** Click the static diagram above
> or launch the
> [Interactive Azure Private Infrastructure & Live Traffic Flow Explorer](https://michael-rechani.github.io/foundry-agent-accelerator/)
> (previewed at the [top of this page](#interactive-architecture) and built
> into the Lab at `/#architecture`) to compare **Streamlined Auto-Route** vs
> **Coordinator** across all 7 scenarios, toggle **Bastion: Off / On**, and
> inspect every Azure component's SKU, Private Endpoint, Private DNS zone,
> Entra RBAC role, and Terraform file.

### Agents working together

The Lab supports two routing modes for review specialists:

- **Streamlined Auto-Route (fast direct specialist path):** Container Apps
  sends a compact ~100-token prompt excerpt to a triage model (supporting
  opt-in `cost`-mode `model-router-triage`) to select the right specialist—or
  skips triage when an agent is chosen explicitly—then dispatches the full
  prompt and evidence straight to that specialist over live SSE. That saves an
  entire LLM round-trip and avoids re-sending large attachments twice.
- **Coordinator mode (multi-specialist synthesis or fallback):** When a turn
  needs both specialists, clarification, or fallback, the coordinator calls
  configured specialists as tools and returns grounded findings with tool
  receipts. Specialists never message each other, and people verify every
  answer against the source because a completed tool call is not proof of
  accuracy.

<img alt="Two routing modes for Lab agents in Microsoft Foundry Agent Service: the top band shows streamlined Auto-Route where Container Apps Triage Router classifies a ~100-token excerpt and dispatches full evidence directly to the selected specialist over live SSE, saving one LLM round-trip; the bottom band shows Coordinator mode in four numbered steps where a person asks in the Lab (1), the Coordinator calls one or more flagship specialists as tools such as support_escalation or finance_control (2), returns findings with a tool record (3), and a person verifies the evidence (4)." src="docs/images/agent-collaboration-dark.svg">

*Auto-Route dispatches directly to one specialist; Coordinator mode calls one
specialist by default, or both when synthesis is requested. Nothing is approved,
denied, or sent externally automatically.*

[Full size](docs/images/agent-collaboration-dark.svg) ·
[SVG template](docs/images/agent-collaboration.template.svg) ·
[Hosted agents](hosted-agents/README.md) ·
[Orchestration pattern](docs/architecture.md#orchestration-pattern)

### Creating your own agent

Start in **Chat** to co-design a blueprint in the
[Split-Pane Live Agent Canvas](docs/agent-creation.md#split-pane-live-agent-canvas-and-bundle-remix)
(or import an existing `.agent-bundle.zip` to remix), test the draft against
sample cases without publishing, and export a portable bundle—or use **Create
agent** to package the Lab's reviewed agent code with your instructions and
deploy a hosted `lab-demo-...` agent via the Foundry SDK. Once Foundry reports
the version active and its route is verified, chat with it immediately. See
[agent creation](docs/agent-creation.md) and the
[architecture guide](docs/architecture.md) for more diagrams.

---

<a id="find-the-missing-evidence"></a>
<a id="find-whats-missing"></a>
<a id="catch-what-does-not-add-up"></a>
<a id="turn-scattered-notes-into-a-brief"></a>

## Explore four flagship stories

Open **Guided demos** from **Agents** (or **Voice Live** in the sidebar for
hands-free spoken scenarios) to walk through four cross-industry flagship
stories. Each pairs fictional evidence with findings to check and keeps every
decision with a person.

| Story | What to spot | People decide |
| --- | --- | --- |
| [Triage an SLA escalation safely](docs/showcase.md#triage-an-sla-escalation-safely) | Conflicting UTC timestamps preserved with local elapsed-time math, plus $750 credit authority routing to VP Customer Success. | Confirm incident severity, approve credits, and send the `UNSENT DRAFT` reply. |
| [Gate an invoice against its contract](docs/showcase.md#gate-an-invoice-against-its-contract) | Exact non-overlapping variance math ($2,950.00 / 21.85%) kept separate from Net 15 and auto-renewal conflicts. | Finance controllers, procurement, and legal counsel decide holds and vendor notices. |
| [Extract fields without guessing](docs/showcase.md#extract-fields-without-guessing) | Requested supply fields cited verbatim from `Form 1`, with missing `contact_team` left blank (`null`). | Validate extracted fields and decide whether to update downstream records. |
| [Run a safety-first field check](docs/showcase.md#run-a-safety-first-field-check) | Mandatory LOTO refusal (`LOTO-B4-480V`), `182 F` over the `165 F` limit, and 12-day overdue PM math. | Qualified technicians verify zero energy and site leads authorize shutdown or restart. |

Every flagship runs on its hosted agent definition or library preview using
read-only local fixtures and deterministic local calculators with zero live
enterprise integrations. See the
[flagship agent lineup](docs/flagship-agent-lineup.md) for the multi-industry
adaptation matrix and 1-day customization playbook.

[Watch the 4-scenario flagship tour](docs/images/scenario-tour-dark.svg)

---

<a id="quick-start"></a>
<a id="prepare-the-environment"></a>
<a id="set-up-azure"></a>

## Deploy to Azure

> [!IMPORTANT]
> **This isn't a low-cost starter.** Azure resources, model calls, and running
> hosted agents cost money. Get cost approval first and inspect every
> Terraform plan before applying.

**Prerequisites:**

- Terraform 1.16.4 and the Azure CLI ([tool versions](docs/tool-versions.md)).
- Azure permissions to deploy resources and assign RBAC roles.
- Model quota and approved private network access.

**Staged rollout:** [`./deploy.ps1`](deploy.ps1) orchestrates preflight,
state backend, platform, Lab, and verification in order. Every Terraform stage
prints its plan and applies only after you type `apply`; platform and Lab
stages require explicit approved state-backend inputs. Begin with
`-Stage preflight` after preparing inputs, or follow the
[staged Lab deployment runbook](docs/lab-deployment.md#deployment).

Terraform and [Azure Verified Modules](terraform/README.md) provision Microsoft
Foundry, its project, model deployments, and Agent Service infrastructure. See
the [infrastructure guide](terraform/README.md#at-a-glance) for every root and
state boundary, and
[why Terraform](docs/architecture-assessment.md#terraform-first-deployment).

<details>
<summary><strong>Or deploy stage by stage</strong>, in this order</summary>

1. **State backend:** [`terraform/bootstrap/`](terraform/bootstrap/README.md)
   provisions the private state storage account (run once, first).
2. **Platform (Foundry):** [`terraform/`](terraform/README.md#deploy).
3. **Prebuilt agents:** publish and verify them from
   [`hosted-agents/`](hosted-agents/README.md).
4. **The Lab:** [`workbench/`](docs/lab-deployment.md#deployment) (separate
   Terraform state). After the first deploy, merges to `main` can roll out
   updated Lab images through the
   [deploy workflow](docs/lab-deployment.md#deploy-a-new-image-from-github-actions).
5. **Optional roots:** [private CI runner](terraform/runner/README.md),
   [deploy identity](terraform/identity/README.md),
   [agent monitoring](terraform/monitoring/README.md),
   [agent creation](docs/agent-creation.md#enable-publication), or optional
   [Bastion](terraform/bastion/README.md).
6. **Verify:** run one end-to-end scenario from the
   [demo guide](docs/demos.md) before presenting.

</details>

Deploying from a separate private host? Follow the
[private deployment runbook](docs/private-deployment.md).

---

<a id="engagement-scope"></a>
<a id="beyond-the-demonstration-separately-scoped-production-considerations"></a>
<a id="production-considerations"></a>

## Scope and limitations

- **Built for demonstrations, workshops, and technical validation.** Not a
  production system or an officially supported Microsoft product.
- **No external business systems.** Agents process only the text you supply.
  They never connect to customer systems or Microsoft 365, and all template
  lookups use read-only sample data.
- **Human-in-the-loop decisions.** Quoted matches show where text came from,
  not factual truth. Missing evidence prompts a follow-up request rather than
  an automated rejection.
- **Scorecards are evidence, not guarantees.** Each library agent runs five
  sample cases, five times each; a case passes only if every run passes. Agents
  display **Waiting for a person** until someone reviews the recorded answers
  and signs off. See [agent library scorecards](docs/library-scorecards.md).
- **Private network access by default, with opt-in Entra ID sign-in.** When
  `entra_auth_enabled = false` (default), access is restricted to private
  network paths—such as the opt-in Private Link Front Door Premium edge (WAF
  allowlisted) or the optional management VNet fallback—and users share saved
  records. Enabling opt-in
  [Microsoft Entra sign-in](docs/agent-creation.md#microsoft-entra-sign-in-opt-in)
  adds Container Apps EasyAuth, creator allowlists, `created_by` attribution,
  and owner-scoped saved history (verified live in the dev Lab), while created
  agents remain shared. See [How people reach the Lab](docs/ingress-access.md)
  and the
  [production checklist](terraform/README.md#separately-scoped-production-considerations).
- **Mapped governance & Foundry Responsible AI guardrails.** The
  [agent governance and risk map](docs/governance.md) aligns controls and open
  gaps against the **OWASP Top 10 for Agentic Applications**. Terraform deploys
  the `lab-baseline` Foundry Responsible AI policy
  ([`terraform/guardrails.tf`](terraform/guardrails.tf)), and the Lab surfaces
  content-safety blocks distinctly as `content_filtered` (`HTTP 400`) without
  unguarded fallback. Live dev verification confirmed `model-router` binding,
  benign medical phrasing, and direct jailbreak blocking; indirect prompt
  injection across hosted coordinator and retrieval paths remains
  instruction-resisted rather than automatically filter-blocked.

---

<a id="reusable-technical-foundations"></a>
<a id="repository-layout"></a>
<a id="project-files"></a>

## What's included

| Folder | What it contains |
| --- | --- |
| [`workbench/`](workbench/) | Agent Factory Studio ("the Lab"): React + TypeScript UI, FastAPI SSE & Voice Live WebSocket backend, desktop Playwright suite, and its own Terraform |
| [`hosted-agents/`](hosted-agents/) | Minimal `basic-responses-agent` baseline, hosted-agent runtime/deployment library, portable `.agent-bundle.zip` tooling, and publish/verify/rollback scripts |
| [`terraform/`](terraform/) | Private Microsoft Foundry landing zone (Azure Verified Modules), plus optional CI runner, identity, monitoring, and Bastion roots |
| [`evaluations/`](evaluations/) | Test cases, deterministic offline checks, and optional live Foundry evaluations |
| [`addons/`](addons/) | Optional add-on manifests, validation checks, and data backing the Lab's **Add-ons** tab |
| [`docs/`](docs/) | Presenter guides, sample inputs, architecture diagrams, governance risk map, and operations runbooks |
| [`cost-comparison/`](cost-comparison/) | Azure GPU VM versus Foundry hosted-agent cost calculator |

## Documentation

Browse the full [documentation index](docs/README.md) (including a glossary),
or jump straight to:

- **Present:** [Showcase](docs/showcase.md) · [Demos](docs/demos.md)
- **Deploy & operate:** [Infrastructure](terraform/README.md) ·
  [The Lab](workbench/README.md) · [Ingress access](docs/ingress-access.md) ·
  [Troubleshooting](docs/troubleshooting.md)
- **Build & govern:** [Architecture](docs/architecture.md) ·
  [Interactive Architecture Explorer](https://michael-rechani.github.io/foundry-agent-accelerator/) ·
  [Governance & OWASP map](docs/governance.md) ·
  [Extension guide](docs/architecture-assessment.md) ·
  [Portable agent bundles](hosted-agents/README.md#portable-agent-bundles)

<a id="validation"></a>

## Automated checks

Every pull request and push to `main` validates Python, TypeScript, and
Terraform code plus the desktop Playwright suite. A docs gate rebuilds every
diagram from its `.template.svg`, fails on SVG drift, and verifies every
relative Markdown link, image path, and heading anchor. **CodeQL** and weekly
**OpenSSF Scorecard** ([`scorecard.yml`](.github/workflows/scorecard.yml))
checks cover supply-chain security—see
[supply-chain checks](docs/governance.md#supply-chain-checks).

Code changes also run an offline Docker smoke build
(`workbench/build.ps1 -SmokeOnly`) with no Azure credentials, registry push, or
publication. Because CI uses mocked responses and never mutates live Azure
resources, verify Docker and Terraform changes against an approved test
environment before rolling out.

<details>
<summary>Secret scanning & dependency updates</summary>

Gitleaks scans every commit (see [`.gitleaks.toml`](.gitleaks.toml)).
[Dependabot](.github/dependabot.yml) opens one grouped update PR per ecosystem
each month; merge updates only after checks pass. Major versions and the
preview agent-hosting package are upgraded manually—see
[tool versions and upgrades](docs/tool-versions.md#upgrade).

</details>

## License and sharing

Publicly released under the [MIT License](LICENSE). See
[Contributing](CONTRIBUTING.md) to propose changes and
[SECURITY.md](SECURITY.md) to report vulnerabilities.

- **What changed:** [Changelog](CHANGELOG.md) ·
  [Releases](https://github.com/michael-rechani/foundry-agent-accelerator/releases)
- **What's next:**
  [Foundry Agent Lab roadmap](https://github.com/users/michael-rechani/projects/2) ·
  [Open issues](https://github.com/michael-rechani/foundry-agent-accelerator/issues) ·
  [Good first issues](https://github.com/michael-rechani/foundry-agent-accelerator/labels/good%20first%20issue)
- **Questions & ideas:**
  [Discussions](https://github.com/michael-rechani/foundry-agent-accelerator/discussions) ·
  [Cite this sample](CITATION.cff)

<a id="references"></a>

## Related content

- [Foundry hosted agents](https://learn.microsoft.com/azure/foundry/agents/concepts/hosted-agents)
- [Create Microsoft Foundry with Terraform](https://learn.microsoft.com/azure/foundry/how-to/create-resource-terraform)
- [AVM pattern module for Foundry (Terraform Registry)](https://registry.terraform.io/modules/Azure/avm-ptn-aiml-ai-foundry/azurerm/latest)
- [Foundry Agent Service pricing](https://azure.microsoft.com/pricing/details/foundry-agent-service/)
