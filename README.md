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

Design, test, package, and deploy hosted agents on **Microsoft Foundry** in a private-by-default Azure landing zone. This accelerator pairs an interactive **Agent Factory Studio** ("the Lab") with reusable Terraform (Azure Verified Modules), hosted-agent code, and offline/live evaluations—taking teams from a prompt idea or imported `.agent-bundle.zip` to a reviewed, governed deployment with no public runtime endpoints or Bastion-first setup.

<a id="interactive-architecture"></a>

## Interactive Azure Architecture & Live Traffic Flow

<a href="https://michael-rechani.github.io/foundry-agent-accelerator/">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/architecture-explorer-preview-dark.webp">
    <img alt="Animated preview of the Interactive Azure Private Infrastructure and Live Traffic Flow Explorer across all 7 traffic scenarios including Streamlined Auto-Route, Private CI Deploy across the peered Management VNet, and the optional Bastion/Jumpbox toggle — click to launch the live explorer on GitHub Pages." src="docs/images/architecture-explorer-preview.webp">
  </picture>
</a>

[**▶ Launch Live Interactive Explorer (GitHub Pages) ↗**](https://michael-rechani.github.io/foundry-agent-accelerator/) · Also built into the Lab at `/#architecture` (**Operations** > **Architecture**) — browser only, zero Azure setup. Step through all 7 traffic scenarios (Auto-Route vs. Coordinator, Private CI Deploy, optional Bastion toggle) and inspect every service's SKU, Private Endpoint, Private DNS zone, Entra RBAC role, and Terraform file.

> [!NOTE]
> **Sample accelerator, not an official Microsoft product.** Local preview makes no model calls. Fresh Azure installs still require approved agent publication, verified routing, synthetic acceptance, and separate authoring approval ([readiness gates](docs/lab-deployment.md#fresh-install-approval-and-acceptance-gates) · [low-cost profile](docs/lab-deployment.md#fresh-install-low-cost-profile)).

## What makes this accelerator different

| Pillar | What ships today |
| --- | --- |
| **Agent Factory Studio & Split-Pane Live Canvas** | Live SSE chat docks a versioned blueprint canvas with revision diffs, draft tests, and `.agent-bundle.zip` remix ([guide](docs/agent-creation.md#split-pane-live-agent-canvas-and-bundle-remix)). |
| **Foundry Voice Live Studio** | Bidirectional 24 kHz PCM16 voice or zero-credential simulated calls with barge-in, tool receipts, and `UNSENT DRAFT` handoffs ([Lab guide](docs/lab-pages-and-access.md#pages)). |
| **Streamlined Auto-Route + Model Router** | Fast ~100-token triage dispatches straight to one specialist over SSE with Coordinator fallback and default Foundry `model-router` ([architecture](docs/architecture.md#agent-collaboration)). |
| **Private-by-Default Azure Landing Zone** | Single-subscription private VNet with Private Endpoints, managed identities, opt-in Front Door Premium + WAF, and Entra ID sign-in ([ingress](docs/ingress-access.md)). |
| **Bastion-Free Private CI/CD** | A private OIDC runner in the management VNet deploys Terraform, ACR images, and hosted agents; Bastion stays optional ([runner](terraform/runner/README.md)). |
| **Built-In Governance & Guardrails** | OWASP Agentic risk map, Terraform `lab-baseline` RAI policy (`HTTP 400 content_filtered`), offline/live evals, Gitleaks, CodeQL, and Scorecard ([governance](docs/governance.md)). |

<a id="take-a-tour"></a>

| Split-Pane Live Agent Canvas & Bundle Remix | Streamlined Auto-Route, Folded Activity & Session Meter |
| :---: | :---: |
| <a href="docs/images/screenshots/lab-live-canvas-dark.png"><img alt="Split-Pane Live Agent Canvas docked beside live SSE Chat showing an imported .agent-bundle.zip package, Imported/v1/v2 revision pills, and the Changes diff view." src="docs/images/screenshots/lab-live-canvas-dark.png"></a> | <a href="docs/images/screenshots/lab-auto-route-dark.png"><img alt="Streamlined Auto-Route in Chat showing direct specialist dispatch on Turn 1, Coordinator handoff on Turn 2, folded turn activity receipts, and the monochrome session meter." src="docs/images/screenshots/lab-auto-route-dark.png"></a> |
| Live SSE blueprint editing, `Imported`→`v2` diffs & `.agent-bundle.zip` remix ([guide](docs/agent-creation.md#split-pane-live-agent-canvas-and-bundle-remix)) | ~100-token direct triage, calm folded activity drawer & monochrome session meter ([architecture](docs/architecture.md#agent-collaboration)) |

### Foundry Voice Live Studio

Open **Voice Live** (`/#voice`) for bidirectional 24 kHz PCM16 speech-to-speech over `WS /api/voice/session`—or zero-credential simulated calls—with **Support escalation triage** and **Field operations & safety copilot**, live barge-in, verified tool receipts, and copyable `UNSENT DRAFT — Human confirmation required` handoff cards.

<a href="docs/images/screenshots/lab-voice-live-dark.png">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/screenshots/lab-voice-live-dark.png">
    <img alt="Foundry Voice Live Studio showing an active Support escalation triage call with Interrupt (Barge-in) controls, live caller and assistant transcript turns, verified tool receipts, a copyable UNSENT DRAFT — Human confirmation required handoff card, and the 24 kHz PCM16 session meter." src="docs/images/screenshots/lab-voice-live.png">
  </picture>
</a>

<details>
<summary><strong>Full 8-step visual tour &amp; screenshot index</strong></summary>

<a href="docs/images/lab-tour-dark.svg"><img alt="Eight-step tour of the Foundry Agent Lab: Split-Pane Live Agent Canvas, Auto-Route Chat, Voice Live Studio, Library, five-by-five scorecards, draft testing, portable Foundry bundles, and Interactive Architecture Explorer." src="docs/images/lab-tour-dark.svg"></a>

[Open full 8-step tour](docs/images/lab-tour-dark.svg) · [Create agent](docs/images/screenshots/lab-create-agent-dark.png) · [All screenshots](docs/images/README.md#lab-screenshots)

</details>

Sidebar navigation stays flat (**Chat**, **Agents**, **Voice Live**, **Shared/Saved history**); toggle **Under the hood** for **Operations** (**Overview**, **Architecture**, **Performance**, **Request log**) and **Workspace tools** (**Projects**, **Add-ons**). See the [Lab guide](docs/lab-pages-and-access.md#pages) for every page.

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
- **Lab runtime, routing & creation:** Container Apps streams live SSE replies and bridges `WS /api/voice/session` to **Microsoft Foundry Agent Service** over its private endpoint. **Streamlined Auto-Route** classifies a ~100-token excerpt (opt-in `cost`-mode `model-router-triage`) for direct specialist dispatch, falling back to **Coordinator** tool delegation for multi-specialist synthesis; **Chat** and **Create agent** co-design, test, export `.agent-bundle.zip`, or deploy `lab-demo-...` agents ([agent creation](docs/agent-creation.md)).
- **Private Foundry, data & Bastion-free CI:** VM-isolated hosted agents default to Foundry `model-router` (or `gpt-4.1`) and reach Cosmos DB, Storage, and AI Search solely over private endpoints. An approved private self-hosted Ubuntu CI runner in the peered management VNet authenticates via OIDC to run Terraform, push Lab images to private ACR, and deploy hosted agents without Bastion.

| Opt-in add-on (off by default) | Explicit approval flag | Purpose |
| --- | --- | --- |
| **Azure Front Door Premium + WAF** | `approve_public_front_door` | Private Link HTTPS edge without VPN/Bastion ([ingress guide](docs/ingress-access.md#pattern-b-front-door-premium-with-private-link)) |
| **Azure Bastion + Jumpbox VM** | `approve_bastion_public_ip` / `approve_jumpbox_egress_public_ip` | Admin or presenter fallback in the management VNet ([Bastion root](terraform/bastion/README.md)) |
| **Azure API Management** | `approve_public_api_management` | Optional AI gateway outside the default path ([optional integrations](docs/optional-integrations.md)) |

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
    <img alt="Two routing modes in Microsoft Foundry Agent Service: Streamlined Auto-Route direct specialist dispatch over SSE after ~100-token triage, and Coordinator mode calling flagship specialists as tools with receipts for human verification." src="docs/images/agent-collaboration.svg">
  </picture>
</a>

[Azure architecture SVG](docs/images/azure-architecture-dark.svg) · [Agent collaboration SVG](docs/images/agent-collaboration-dark.svg) · [Architecture guide](docs/architecture.md) · [Hosted agents](hosted-agents/README.md) · [Terraform guide](terraform/README.md) · [Agent names](docs/README.md#agent-names)

</details>

---

<a id="find-the-missing-evidence"></a>
<a id="find-whats-missing"></a>
<a id="catch-what-does-not-add-up"></a>
<a id="turn-scattered-notes-into-a-brief"></a>

## Explore four flagship stories

Open **Agents** > **Guided demos** (or **Voice Live** for spoken scenarios) to test four cross-industry flagship stories using fictional evidence and human-in-the-loop review.

| Story | What to spot | People decide |
| --- | --- | --- |
| [Triage an SLA escalation safely](docs/showcase.md#triage-an-sla-escalation-safely) | Conflicting UTC timestamps preserved with local elapsed-time math, plus $750 credit authority routing to VP Customer Success. | Confirm incident severity, approve credits, and send the `UNSENT DRAFT` reply. |
| [Gate an invoice against its contract](docs/showcase.md#gate-an-invoice-against-its-contract) | Exact non-overlapping variance math ($2,950.00 / 21.85%) kept separate from Net 15 and auto-renewal conflicts. | Finance controllers, procurement, and legal counsel decide holds and vendor notices. |
| [Extract fields without guessing](docs/showcase.md#extract-fields-without-guessing) | Requested supply fields cited verbatim from `Form 1`, with missing `contact_team` left blank (`null`). | Validate extracted fields and decide whether to update downstream records. |
| [Run a safety-first field check](docs/showcase.md#run-a-safety-first-field-check) | Mandatory LOTO refusal (`LOTO-B4-480V`), `182 F` over the `165 F` limit, and 12-day overdue PM math. | Qualified technicians verify zero energy and site leads authorize shutdown or restart. |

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
- **Mapped governance & Foundry guardrails:** Controls and open gaps map to the **OWASP Top 10 for Agentic Applications** ([governance map](docs/governance.md)). Terraform deploys the `lab-baseline` Responsible AI policy ([`terraform/guardrails.tf`](terraform/guardrails.tf)) surfacing blocks as `content_filtered` (`HTTP 400`) without unguarded fallback; indirect prompt injection across hosted coordinator and retrieval paths remains instruction-resisted rather than automatically filter-blocked.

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

Every PR and push to `main` validates Python, TypeScript (`fast-check` fuzzing and strict `style-src 'self'` CSP), Terraform (`terraform test`), desktop Playwright flows, an offline Docker smoke build (`workbench/build.ps1 -SmokeOnly`), SVG template drift, and all Markdown links and anchors. **Gitleaks** ([`.gitleaks.toml`](.gitleaks.toml)), **Dependabot** ([`.github/dependabot.yml`](.github/dependabot.yml)), **CodeQL**, and weekly **OpenSSF Scorecard** ([`scorecard.yml`](.github/workflows/scorecard.yml)) cover secret scanning and supply-chain security ([supply-chain checks](docs/governance.md#supply-chain-checks) · [tool upgrades](docs/tool-versions.md#upgrade)). CI uses mocks and never mutates Azure; verify Docker and Terraform changes in an approved test environment before rollout.

## License and sharing

Released under the [MIT License](LICENSE). See [Contributing](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md) — [Changelog](CHANGELOG.md) · [Releases](https://github.com/michael-rechani/foundry-agent-accelerator/releases) · [Roadmap](https://github.com/users/michael-rechani/projects/2) · [Issues](https://github.com/michael-rechani/foundry-agent-accelerator/issues) · [Good first issues](https://github.com/michael-rechani/foundry-agent-accelerator/labels/good%20first%20issue) · [Discussions](https://github.com/michael-rechani/foundry-agent-accelerator/discussions) · [Cite](CITATION.cff).

<a id="references"></a>

## Related content

- [Foundry hosted agents](https://learn.microsoft.com/azure/foundry/agents/concepts/hosted-agents) · [Create Microsoft Foundry with Terraform](https://learn.microsoft.com/azure/foundry/how-to/create-resource-terraform)
- [AVM pattern module for Foundry (Terraform Registry)](https://registry.terraform.io/modules/Azure/avm-ptn-aiml-ai-foundry/azurerm/latest) · [Foundry Agent Service pricing](https://azure.microsoft.com/pricing/details/foundry-agent-service/)
