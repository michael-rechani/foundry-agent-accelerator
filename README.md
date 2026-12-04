<a id="validate-your-ai-use-case-in-foundry"></a>
<a id="foundry-agent-lab"></a>

<a id="foundry-agent-accelerator"></a>

<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme-header-dark.svg">
    <img src="docs/images/readme-header.svg" alt="Foundry Agent Accelerator. Built on Microsoft Foundry." width="400">
  </picture>
</h1>

[Validation](https://github.com/michael-rechani/foundry-agent-accelerator/actions/workflows/validate.yml) ·
[Latest release](https://github.com/michael-rechani/foundry-agent-accelerator/releases) ·
[MIT license](LICENSE)

Build, deploy, and explore agents on **Microsoft Foundry**. The Lab is a demo
and workshop app backed by reusable code. In it you can:

- describe an agent idea in a clean, free-form **Chat** with live Server-Sent
  Events (SSE) streaming, watch the draft evolve in the
  [Split-Pane Live Agent Canvas](docs/agent-creation.md#split-pane-live-agent-canvas-and-bundle-remix),
  [test the draft on sample cases](docs/agent-creation.md#test-a-draft-before-you-create-it),
  publish it from a template, or export and round-trip import/remix a portable
  `.agent-bundle.zip` package for your own Foundry,
- browse **Agents** (**Library**, **Ready to chat**, and **Made in this Lab**)
  and read how each sample did on its test cases,
- try a ready agent or library preview with sample data and compare its answer
  with the source,
- use streamlined **Auto-Route** direct specialist dispatch for fast
  single-specialist turns or watch prebuilt agents work together in
  **Coordinator** mode.

The Azure deployment runs privately in your subscription. Local preview makes
no model calls. This is a sample, not an official Microsoft product.
An installed app is not automatically a working demo: fresh installations still
need approved agent publication, verified routing and a synthetic end-to-end
acceptance check. Authoring permissions remain a separate verification gate.
See the [fresh-install readiness gates](docs/lab-deployment.md#fresh-install-approval-and-acceptance-gates)
and the opt-in [low-cost input profile](docs/lab-deployment.md#fresh-install-low-cost-profile);
neither authorizes a deployment or changes existing installations.

<a id="take-a-tour"></a>

<a href="docs/images/lab-tour-dark.svg"><img alt="Tour of the Foundry Agent Lab in seven steps: find an agent by describing a job, browse the agent library, read an agent's test results, chat with it, see how to take it to Microsoft Foundry, create an agent from a template, and test a draft first, with the task instructions you accepted while testing carried into the Create agent review step." src="docs/images/lab-tour-dark.svg"></a>

<details>
<summary><strong>What each step of the tour shows</strong></summary>

1. **Find an agent.** Open **Agents** > **Library** and use **Match by job
   description** to describe the job in plain words, such as "check a document
   against a checklist". You get matching ready agents and templates. It's
   plain word matching, not an AI model, and nothing is sent or saved.
2. **Browse agents.** The **Library** lists the featured sample agents: the
   ones built out in depth, plus any a person has signed off. An operator can
   turn on the rest. Open **Guided demos** from the **Agents** header for three
   ready-made examples.
3. **Test results.** See how many answers passed, how long they took, what they
   cost, and whether a person has signed the agent off.
4. **Chat.** **Chat** opens as a clean, free-form conversation with the **Agent
   designer**—no default agent is pre-selected—and streams replies live over
   Server-Sent Events (SSE). As a blueprint takes shape (or when you drag and
   drop or import an exported `.agent-bundle.zip` or `.foundry-agent.json` to
   remix), the
   [Split-Pane Live Agent Canvas](docs/agent-creation.md#split-pane-live-agent-canvas-and-bundle-remix)
   docks beside the chat with revision history (`Imported`, `v1`, `v2`, …),
   field- and line-level **Changes** diffs, draft testing, and one-click export
   to a prompt definition or portable `.agent-bundle.zip` package. Tools and
   document sources still need to be configured and tested in Foundry. For a
   built-in template, **Test this draft first** tries it on sample cases and
   publishes nothing. To publish from the card, you also need the operator key
   (or [presenter mode](docs/agent-creation.md#private-presenter-mode-no-operator-key),
   or an allowed Entra creator account when opt-in sign-in is enabled) and a
   cost confirmation. To chat with a ready agent, library preview, or
   **Auto-Route** direct specialist triage instead, choose one under **Agents**
   or switch from the Chat header. See [the Lab guide](workbench/README.md) for
   details.
5. **Take it to Foundry.** Download the agent definition, test requests, or a
   portable `.agent-bundle.zip` package, then follow the steps to deploy it in
   your own Foundry. There's no one-click move.
6. **Create agent.** Prepare an agent from a library template. It stays off
   until an operator turns it on, because publishing creates Azure resources
   that cost money.
7. **Test a draft.** In **Chat**, **Test this draft first** runs a draft built
   from a template against sample cases and shows which answers passed. The Lab
   only proposes a revision of the task instructions. A person reads it and
   chooses **Accept revision** or **Discard**. Nothing is published while you
   test, though each test and revision call uses the shared model and may cost
   money. **Start from** then opens the Create agent review step, which says the
   text is the one you accepted and lets you switch back to the template's own
   text. See [Agent creation](docs/agent-creation.md#test-a-draft-before-you-create-it).

[Open the full tour](docs/images/lab-tour-dark.svg) ·
[Create agent screenshot](docs/images/screenshots/lab-create-agent-dark.png) ·
[All screenshots](docs/images/README.md#lab-screenshots)

The sidebar keeps primary navigation flat: **Chat**, **Agents** (**Library**,
**Ready to chat**, and **Made in this Lab**, with **Guided demos** and **Create
agent** in its header), and **Shared history** (shown as **Saved history** when
opt-in Entra sign-in is enabled). Turn on **Under the hood** at the bottom of
the sidebar to reveal **Operations** (**Overview**, **Performance**, **Request
log**), **Workspace tools** (**Projects**, **Add-ons**), and Foundry portal
links. **Document reviews** has no sidebar link, so open `/#reviews` or a
saved-review link. See the [Lab guide](docs/lab-pages-and-access.md#pages) for
every page.

</details>

**On this page:**
[Get started](#get-started) · [Three stories](#explore-three-stories) ·
[How it works](#how-it-works) · [Deploy to Azure](#deploy-to-azure) ·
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

Pick what you want to do.

| I want to... | Go to | You need |
| --- | --- | --- |
| Read the demos | [Showcase and presenter guide](docs/showcase.md) | Nothing. No Azure environment. |
| Preview the Lab without installing anything | [Open in GitHub Codespaces](workbench/README.md#github-codespaces) | A GitHub account. Local preview makes no model calls and needs no Azure. |
| Browse agents and test results | [Lab guide](docs/lab-pages-and-access.md#pages) | A deployed Lab. Browsing makes no model calls. Trying an agent does. |
| Demo the prebuilt agents | [Demo guide](docs/demos.md) | A deployed Lab. Reading the walkthroughs needs nothing. |
| Create my own agent | [Create and try a baseline agent](docs/agent-creation.md) | An operator-enabled Lab, model deployments, and cost approval. |
| Check answer quality | [Evaluations](evaluations/README.md) | Offline checks: nothing. Live runs: a test environment and approval. |
| Deploy Foundry and the Lab | [Deploy to Azure](#deploy-to-azure) and the [Terraform guide](terraform/README.md#at-a-glance) | Azure permissions, model quota, private network access, and cost approval. |

Looking for early public-sector and healthcare ideas? See the
[agent drafts](docs/agent-drafts/README.md). They're documentation only, not
implemented or deployed.

---

<a id="find-the-missing-evidence"></a>
<a id="find-whats-missing"></a>
<a id="catch-what-does-not-add-up"></a>
<a id="turn-scattered-notes-into-a-brief"></a>

## Explore three stories

Choose a story in **Guided demos**. Each pairs sample evidence with findings to
look for and a decision that stays with a person.

| Story | What to spot | People decide |
| --- | --- | --- |
| [Find what's missing](docs/showcase.md#find-whats-missing) | A missing budget, a named owner, and conflicting schedules. | Verify the documents and determine the application outcome. |
| [Catch what does not add up](docs/showcase.md#catch-what-does-not-add-up) | Billed quantities and prices that differ from the purchase order. | Resolve damaged items and determine what to pay. |
| [Turn scattered notes into a brief](docs/showcase.md#turn-scattered-notes-into-a-brief) | Supported facts, conflicting dates, and missing evidence. | Verify the authoritative record and determine the next steps. |

The invoice story runs on a **Supplier invoice reviewer** created from its
template, or on that template's library preview. Either way it uses built-in
lookups on sample data, with no finance integration.

[Watch all three stories](docs/images/scenario-tour-dark.svg)

---

<a id="architecture"></a>

## How it works

### What runs in Azure

The core platform runs in one subscription on private networks. Services sign
in with managed identities, not API keys.

Four optional pieces add something public: the Bastion host's static public
IP, the jump box's outbound IP, the Azure API Management gateway, and the
Azure Front Door endpoint. Each is off by default and needs its own `approve_*`
Terraform input. Read the
[Terraform guide](terraform/README.md) before you turn one on.

<img alt="Azure architecture at a glance: one subscription and resource group hold a private workload network, a peered management network, Microsoft Foundry, data services, and shared services. Public access is off except an opt-in Azure Front Door Premium edge with WAF and opt-in Microsoft Entra ID sign-in. Six numbered steps follow one user request from Front Door Premium (1) over Private Link into the internal Azure Container Apps Lab (2), from the Lab over HTTPS and the Responses API with live SSE streaming and managed identity to Microsoft Foundry Agent Service (3), from Foundry's VM-isolated agent sandboxes to Foundry Models using model-router by default (4), from Foundry Agent Service through the delegated agent network to Cosmos DB, Storage, and AI Search via private endpoints (5), and from the Lab to Cosmos DB for its own saved records (6). Separately, GitHub Actions triggers an approved private self-hosted CI runner VM in the management network to run Terraform, push Lab images to private Azure Container Registry, and deploy hosted agents over private endpoints without Bastion. Optional, off-by-default Azure Bastion and a private Jumpbox VM sit in the management network as an admin or presenter fallback." src="docs/images/azure-architecture-dark.svg">

1. A user or presenter connects over HTTPS (with opt-in Microsoft Entra ID
   sign-in via Container Apps EasyAuth) to the opt-in **Azure Front Door
   Premium** edge protected by WAF (IP allowlist or Entra client rate-limit).
   [Setup](docs/ingress-access.md#draft-front-door-limited-to-your-own-ip)
2. Front Door reaches the internal **Azure Container Apps** Lab over
   Front Door-managed Private Link. The Container Apps environment keeps public
   network access disabled and accepts only approved ingress rules.
3. The Lab calls **Microsoft Foundry Agent Service** over HTTPS using the
   Responses API (with live SSE streaming and optional Auto-Route intent
   triage) through the Foundry private endpoint, signing in with its managed
   identity.
4. Foundry runs hosted agents in managed, VM-isolated session sandboxes and
   calls **Foundry Models** for inference, using `model-router` by default
   (with `gpt-4.1` available when routing is disabled).
5. Foundry Agent Service connects hosted agents to the delegated agent network
   in the workload VNet so they reach Cosmos DB, Storage, and AI Search
   privately through their private endpoints.
6. The Lab reads and writes its own records in Cosmos DB through the same
   private endpoint (shared by default, or owner-scoped when opt-in Microsoft
   Entra ID sign-in is enabled).

**Operations and CI deployment (no Bastion required):** GitHub Actions triggers
an approved **private self-hosted CI runner** VM in the peered management VNet
(private IP only, OIDC authentication) to run Terraform against private state,
build and push Lab container images to private Azure Container Registry, and
deploy hosted agents to Foundry across private endpoints. **Azure Bastion** and
the private **Jumpbox VM** in the management VNet remain **optional,
off-by-default** admin/presenter fallbacks rather than part of the primary user
or deployment path.

*A logical view, not a resource inventory. Front Door, Bastion, and the jumpbox
are optional and off by default. The default ingress allow rule does not create
an access machine. API Management isn't shown.*

Wondering how customers or colleagues could reach the Lab? See
[How people reach the Lab](docs/ingress-access.md).

[Full size](docs/images/azure-architecture-dark.svg) ·
[SVG template](docs/images/azure-architecture.template.svg) ·
[Architecture guide](docs/architecture.md) ·
[Agent names](docs/README.md#agent-names)

### Agents working together

The Lab supports two routing modes for review specialists:

- **Streamlined Auto-Route (single-specialist fast path):** Container Apps
  sends a small ~100-token prompt excerpt to a triage model to pick the right
  specialist (or skips triage when an agent is chosen explicitly), then
  dispatches the full prompt and evidence directly to that specialist over
  live SSE—bypassing the coordinator hop, cutting one full LLM round-trip, and
  avoiding re-sending large attachments twice.
- **Coordinator mode (multi-specialist synthesis or explicit handoff):** When a
  single turn needs both specialists, clarification, or fallback, the
  coordinator calls the configured specialists as tools and returns findings
  with a tool record. Specialists don't message each other, and you still check
  every answer against the source because a completed tool call doesn't prove
  it's correct.

<img alt="Two routing modes for review agents in Microsoft Foundry Agent Service: the top band shows streamlined Auto-Route where Container Apps Triage Router classifies a ~100-token excerpt and dispatches full evidence directly to the selected specialist over live SSE, saving one LLM round-trip; the bottom band shows Coordinator mode in four numbered steps where a person asks in the Lab (1), the Coordinator calls one or more specialists as tools such as inspect_application or inspect_case (2), returns findings with a tool record (3), and a person verifies the evidence (4)." src="docs/images/agent-collaboration-dark.svg">

*Auto-Route dispatches directly to one specialist; Coordinator mode calls one
specialist by default, or both when synthesis is requested. Nothing is approved,
denied, or sent externally automatically.*

[Full size](docs/images/agent-collaboration-dark.svg) ·
[SVG template](docs/images/agent-collaboration.template.svg) ·
[Hosted agents](hosted-agents/README.md) ·
[Orchestration pattern](docs/architecture.md#orchestration-pattern)

### Creating your own agent

**Create agent** packages the Lab's reviewed agent code with your instructions
and uploads it with the Foundry SDK. Foundry Agent Service builds it and starts
a hosted agent named `lab-demo-...` on the model that suits the template. When
Foundry reports the version active and its route is confirmed, try it in
**Chat**. See [agent creation](docs/agent-creation.md).

More diagrams are in the [architecture guide](docs/architecture.md).

---

<a id="quick-start"></a>
<a id="prepare-the-environment"></a>
<a id="set-up-azure"></a>

## Deploy to Azure

> [!IMPORTANT]
> **This isn't a low-cost starter.** Azure resources, model calls, and running
> agents cost money. Get approval, and review every Terraform plan before you
> apply it.

**Before you begin, you need:**

- Terraform 1.16.4 and the Azure CLI. See [tool versions](docs/tool-versions.md).
- Permission to deploy resources and assign roles.
- Model quota and approved private network access.

**Staged deployment:** [`./deploy.ps1`](deploy.ps1) orders preflight, state
backend, platform, Lab, and verify stages. Each Terraform stage shows its plan
and applies only after you type `apply`; platform and Lab stages require
explicit approved state-backend inputs. Start with `-Stage preflight` after
input preparation, or review the
[staged Lab deployment runbook](docs/lab-deployment.md#deployment).

Terraform and [Azure Verified Modules](terraform/README.md) deploy Foundry, with
its project, model deployment, and Agent Service setup. The
[infrastructure guide](terraform/README.md#at-a-glance) lists every Terraform
root and its state. The repo uses Terraform rather than Bicep. See
[why](docs/architecture-assessment.md#terraform-first-deployment).

<details>
<summary><strong>Or deploy stage by stage</strong>, in this order</summary>

1. **State backend:** [`terraform/bootstrap/`](terraform/bootstrap/README.md)
   creates the private state storage account. Run it once, first.
2. **Platform (Foundry):** [`terraform/`](terraform/README.md#deploy).
3. **Prebuilt agents:** publish and test them from
   [`hosted-agents/`](hosted-agents/README.md).
4. **The Lab:** [`workbench/`](docs/lab-deployment.md#deployment), which has
   its own Terraform state. After the first deploy, a Lab change merged to
   `main` can roll out the new image automatically through the
   [deploy workflow](docs/lab-deployment.md#deploy-a-new-image-from-github-actions).
5. **Optional:** [Bastion](terraform/bastion/README.md),
   [agent monitoring](terraform/monitoring/README.md),
   a [CI runner](terraform/runner/README.md),
   the [deploy identity](terraform/identity/README.md), or
   [agent creation](docs/agent-creation.md#enable-publication).
6. **Verify:** run one scenario from the [demo guide](docs/demos.md) before you
   present it.

</details>

To deploy from a separate private machine, use the
[private deployment runbook](docs/private-deployment.md).

<a id="engagement-scope"></a>
<a id="beyond-the-demonstration-separately-scoped-production-considerations"></a>
<a id="production-considerations"></a>

## Scope and limitations

- **For demonstrations and technical testing.** This isn't a production
  application or an officially supported Microsoft offering.
- **No business systems.** Agents work only with the text you supply. They
  don't connect to customer systems or Microsoft 365, and every template lookup
  uses sample, read-only data.
- **People decide.** A matching quote shows where text came from, not that it's
  true. Missing evidence is a request for more information, not a rejection.
- **Test results are evidence, not a guarantee.** Each library agent was asked
  five test cases, five times each, with sample data. A case passes only if
  every answer passes. An agent shows **Waiting for a person** until someone
  reads the recorded answers and signs off; the test runner never records one.
  See [agent library scorecards](docs/library-scorecards.md).
- **Access is by network by default, with opt-in Entra sign-in.** By default
  (`entra_auth_enabled = false`), the Lab has no sign-in: only the private
  admin network (such as the jumpbox reached through Azure Bastion) or the
  optional IP-limited Front Door can reach it, and everyone with that access
  shares the same saved records. Opt-in
  [Microsoft Entra sign-in](docs/agent-creation.md#microsoft-entra-sign-in-opt-in)
  adds EasyAuth sign-in, creator allowlists, `created_by` attribution, and
  owner-scoped saved history (verified live in the dev Lab), while created
  agents remain shared. See [How people reach the Lab](docs/ingress-access.md)
  and the
  [production checklist](terraform/README.md#separately-scoped-production-considerations).
- **Controls and gaps are mapped.** The
  [agent governance and risk map](docs/governance.md) lines up the sample's
  controls against the OWASP Top 10 for Agentic Applications and names what's
  missing. Terraform defines the `lab-baseline` Foundry Responsible AI policy
  ([`terraform/guardrails.tf`](terraform/guardrails.tf)) and the Lab surfaces
  content-safety blocks distinctly as `content_filtered` (`HTTP 400`) without
  unguarded fallback; live dev verification confirmed `model-router` binding,
  benign medical phrasing, and direct jailbreak blocking, while indirect
  prompt injection across hosted coordinator and retrieval paths remains
  instruction-resisted rather than automatically filter-blocked.

---

<a id="reusable-technical-foundations"></a>
<a id="repository-layout"></a>
<a id="project-files"></a>

## What's included

| Folder | What it contains |
| --- | --- |
| [`workbench/`](workbench/) | The Lab: React front end, FastAPI backend, browser tests, and its own Terraform |
| [`hosted-agents/`](hosted-agents/) | Coordinator and specialist agents, plus scripts to publish, test, and roll back versions |
| [`terraform/`](terraform/) | Private Foundry platform using Azure Verified Modules, with optional Bastion and monitoring roots |
| [`evaluations/`](evaluations/) | Test cases, offline checks, and optional live Foundry evaluations |
| [`addons/`](addons/) | Optional add-on manifests, their checks, and the data behind the Lab's **Add-ons** tab |
| [`docs/`](docs/) | Demo walkthroughs, sample inputs, architecture, and operations guides |
| [`cost-comparison/`](cost-comparison/) | Azure GPU VM versus Foundry hosted-agent cost calculator |

## Documentation

The [documentation index](docs/README.md) lists every guide, with a glossary.
Good places to start:

- **Present:** the [showcase](docs/showcase.md) and the [demos](docs/demos.md).
- **Deploy and operate:** [infrastructure](terraform/README.md),
  [the Lab](workbench/README.md), and [troubleshooting](docs/troubleshooting.md).
- **Build and extend:** [architecture](docs/architecture.md), the
  [extension guide](docs/architecture-assessment.md), and
  [portable agent bundles](hosted-agents/README.md#portable-agent-bundles).

<a id="validation"></a>

## Automated checks

On every pull request and push to `main`, GitHub Actions tests the Python,
TypeScript, and Terraform code, including desktop browser tests. A docs check
rebuilds every diagram from its template, fails if the committed SVGs differ,
and checks that every relative link, image, and heading anchor in the Markdown
resolves. CodeQL and a weekly [Scorecard](.github/workflows/scorecard.yml) run
cover supply-chain practices. See
[supply-chain checks](docs/governance.md#supply-chain-checks).

Code changes also run an offline Docker smoke build
(`workbench/build.ps1 -SmokeOnly`) with no Azure credentials, registry push, or
publication. The checks use mocked service responses; they don't call live
agents, create Azure resources, push or publish images, or plan against live
resources, so verify a deployment too for Docker and Terraform changes.

<details>
<summary>Dependency updates</summary>

Gitleaks scans every commit (see [`.gitleaks.toml`](.gitleaks.toml)).
[Dependabot](.github/dependabot.yml) opens one grouped update pull request per
ecosystem each month. Merge an update only after its checks pass. Major versions
and the preview agent hosting package are upgraded by hand. See
[tool versions and upgrades](docs/tool-versions.md#upgrade).

</details>

## License and sharing

This repository is public and released under the [MIT License](LICENSE). To
suggest a change, see [Contributing](CONTRIBUTING.md). To report a
vulnerability, see the [security policy](SECURITY.md).

- **What changed:** the [changelog](CHANGELOG.md) and
  [releases](https://github.com/michael-rechani/foundry-agent-accelerator/releases).
- **What's next:** the
  [Foundry Agent Lab roadmap](https://github.com/users/michael-rechani/projects/2)
  and [open issues](https://github.com/michael-rechani/foundry-agent-accelerator/issues).
  Look for [good first issues](https://github.com/michael-rechani/foundry-agent-accelerator/labels/good%20first%20issue).
- **Questions and ideas:** [Discussions](https://github.com/michael-rechani/foundry-agent-accelerator/discussions).
- **Citing this sample:** see [`CITATION.cff`](CITATION.cff).

<a id="references"></a>

## Related content

- [Foundry hosted agents](https://learn.microsoft.com/azure/foundry/agents/concepts/hosted-agents)
- [Create Microsoft Foundry with Terraform](https://learn.microsoft.com/azure/foundry/how-to/create-resource-terraform)
- [AVM pattern module for Foundry (Terraform Registry)](https://registry.terraform.io/modules/Azure/avm-ptn-aiml-ai-foundry/azurerm/latest)
- [Foundry Agent Service pricing](https://azure.microsoft.com/pricing/details/foundry-agent-service/)
