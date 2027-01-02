# Foundry Agent Accelerator

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

People who have to decide which AI agent or model setup to ship, and the people
who help them: customer teams, demo leads, and workshop participants. Developers
and operators reuse the agent code, private infrastructure, and release tooling.

## Product Purpose

Know which AI agent to ship, and why. The Lab runs in your own Azure
subscription. You connect agents, run the same tests on each, compare results,
cost, and time, see why something got worse, improve it, and test again. A
person still makes the decision.

## Positioning

A customer-facing sample for comparing agent setups, backed by reusable
Microsoft Foundry hosted agents and Terraform/Azure Verified Modules
infrastructure. It is not an official Microsoft product or a business
application qualified for production use.

## Operating Context

The private Azure deployment supports model calls, hosted and native Foundry
Prompt agents, Voice Live sessions, and saved conversations. Local preview
supports exploration without model execution or server persistence.

An operator presents the Lab over an approved access path: the private jump box
or an explicitly approved Front Door endpoint with a Private Link origin. Front
Door is optional and off by default; the dev Lab's approved exception is
recorded in the
[configuration and cost guide](lab-configuration-and-cost.md#front-door-optional-off-by-default).
An opt-in [APIM AI Gateway](ai-gateway.md) can additionally govern direct
model inference and MCP tool calls with token limits, metrics, optional Content
Safety, and circuit breaking while keeping Foundry Agent Service orchestration
direct.

Terraform turns Microsoft Entra sign-in on by default
(`entra_auth_enabled = true`).
[Sign-in](agent-creation.md#microsoft-entra-sign-in-opt-in) adds EasyAuth user
sign-in, creator allowlists, `created_by` attribution, and owner-scoped saved
chats while keeping published agent setups shared. With sign-in off, the Lab has
no per-user ownership of saved chats, so network access alone does not provide
customer isolation.

## Capabilities and Constraints

- Benchmark agents and model setups on the same test set, then compare 2 to 4
  saved runs for checked results, latency, and estimated cost. Saved
  runs expire after 30 days. See [Lab evaluations](lab-evaluations.md).
- Chat opens on **Auto-Route** with at least two eligible standalone
  specialists. Start a conversation, try an editable example, import a draft
  into Design or [Quick Check a Foundry version](lab-evaluations.md#add-a-tested-version-to-chat).
  Operators can link a passing version to shared Chat without publishing.
  Routing to it needs separate consent. The header still lets you choose
  an enabled agent directly. Chat streams replies
  over Server-Sent Events (with JSON fallback). Auto-Route reads up to 400
  characters of the latest message (optionally using `cost`-mode
  `model-router-triage`). It can call one agent (`direct`), coordinate several
  in parallel (`multi`), or reply without a specialist (`clarify`). Replies show a
  `model-router → <actual served model>` badge when routing is reported, and
  each flagship card offers a **Customize** action to open and remix the agent
  in the Live Agent Canvas.
- Run bidirectional 24 kHz PCM16 voice sessions (or zero-credential practice
  calls) in **Voice Live Studio** (`#voice`) over `WS /api/voice/session` with
  live barge-in, verified tool receipts, and copyable `UNSENT DRAFT` handoff
  cards.
- Co-design, remix, and test agents from **Agents** (`#build`) with the
  collapsible Split-Pane Live Agent Canvas across revisions (`Imported`, `v1`,
  `v2`, ...) with field- and line-level diffs, plus local `.agent-bundle.zip`
  and `.foundry-agent.json` import, remix, and export without publishing.
- Publish reviewed agents from `#create` / `#build` into **Published agents**
  (`#created`) as zero-container native Foundry Prompt Agents
  (`PromptAgentDefinition`) or tool-backed Hosted Agents only after explicit
  operator authorization and cost confirmation. Preparing or testing a draft
  isn't publication.
- Enforce repository-managed Foundry `lab-baseline` RAI content-safety policies
  and surface safety blocks explicitly (`content_filtered`) with no automatic
  retry or unguarded fallback.
- Keep example inputs, expected findings, and actual model responses distinct.
- Never imply customer-system connectivity. Template lookups return built-in
  example records and are read-only. People make business, clinical, payment,
  and eligibility decisions.
- With sign-in off (`entra_auth_enabled = false`), saved chats are shared with
  no per-user authorization boundary; private networking doesn't make records
  private to a participant. Entra sign-in scopes saved chats
  per signed-in user while leaving published agents shared.
- Preserve resource names, catalog IDs, routes, Terraform state, and operator
  configuration when changing display branding.

## Brand Commitments

Use **Foundry Agent Accelerator** for the repository, **Foundry Agent Lab** for
the browser experience, and **Microsoft Foundry** for the underlying service.
Retain the existing light/dark themes, optional accents, framed walkthroughs,
and evidence-led voice. Show practical work. Don't invent benchmarks, customer
endorsements, or production claims.

## Evidence on Hand

The repository includes example scenarios in `docs/demo-inputs/`, built-in
templates in `workbench/agent_templates/`, built-in sample lookup records in
`workbench/agent_runtime/demo_tools.py`, and editable architecture artwork in
`docs/images/`. Expected findings are examples to check, not measured outcomes.

## Product Principles

- Start with a recognizable customer task instead of infrastructure terminology.
- Make evidence, uncertainty, and the human decision visible.
- Keep exploration separate from resource creation and paid execution.
- Reuse one foundation while releasing and verifying agents independently.

## Next Product Direction

Grow into a customer-ready library of public-sector and private-sector agent
templates. A user discovers a practical job, configures its boundaries, tries
example inputs, inspects or remixes revisions in the Live Agent Canvas, and
exports a versioned `.agent-bundle.zip` package for deployment in the customer's
environment. Keep reusable skills separate from deployed agents. A catalog entry
or prepared setup isn't a running service.

Use a distinctive, rich desktop interface: searchable sector and task collections,
outcome-focused cards, detailed input/output examples, a guided configuration
workspace, and side-by-side source evidence and results. Show actual readiness,
required integrations, built-in sample versus connected tools, execution cost and
deployment prerequisites instead of decorative capability claims. Preserve
keyboard access, desktop responsive layouts, accessible contrast and reduced motion.

LifeOS Skills is an inspiration for discoverability, not a design or content
template. Create original visual language, agent definitions and workflows.
Build on the existing templates, creation lifecycle and portable
bundles rather than introducing a parallel catalog or deployment system.

This is a direction. Customer isolation, arbitrary agent composition, and
one-click cross-environment deployment don't exist yet. Private customer data
needs a real authorization boundary. Keep browsing and local configuration
separate from paid calls, shared saves and deployment approvals. Never silently
enable public access or external business actions.
