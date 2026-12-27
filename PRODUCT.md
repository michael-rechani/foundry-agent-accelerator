# Foundry Agent Accelerator

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Customer demo leads and workshop participants come first. Developers and
operators reuse the agent code, private infrastructure, and release tooling.

## Product Purpose

Help a participant explore one practical agent task, inspect its evidence,
understand its limitations, and see what a person still has to decide.

## Positioning

A customer-facing demonstration experience backed by reusable Microsoft
Foundry hosted agents and Terraform/Azure Verified Modules infrastructure.
This repository is a sample, not an official Microsoft product or a
production-ready business application.

## Operating Context

The private Azure deployment supports model calls, hosted and native Foundry
Prompt agents, Voice Live sessions, and saved conversations. Local preview
supports exploration without model execution or server persistence.

An operator presents the Lab over an approved access path: the private jump box
or an explicitly approved Front Door endpoint with a Private Link origin. Front
Door is optional and off by default; the dev Lab's approved exception is
recorded in the
[configuration and cost guide](docs/lab-configuration-and-cost.md#front-door-optional-off-by-default).
An opt-in [APIM AI Gateway](docs/ai-gateway.md) can additionally govern direct
model inference and MCP tool calls with token limits, metrics, optional Content
Safety, and circuit breaking while keeping Foundry Agent Service orchestration
direct.

By default (`entra_auth_enabled = false`), the Lab has no end-user sign-in or
per-user ownership of saved chats, so network access alone does not provide
customer isolation. Opt-in
[Microsoft Entra sign-in](docs/agent-creation.md#microsoft-entra-sign-in-opt-in)
adds EasyAuth user sign-in, creator allowlists, `created_by` attribution, and
owner-scoped saved chats while keeping published agent setups shared.

## Capabilities and Constraints

- Chat with enabled flagship or Lab-published specialists. Operators opt in
  agents from the **Agent library**; with two or more enabled standalone
  specialists users can **Let the Lab choose** (**Auto-Route**)
  in `#chat`, streaming replies and folded tool activity live over Server-Sent
  Events (with JSON fallback). Auto-Route triages a bounded excerpt (`<= 400`
  chars, optionally backed by `cost`-mode `model-router-triage`) to dispatch
  `direct`, parallel domain-scoped `multi` coordination, or a `clarify` turn
  with one-tap specialist chips. Every reply displays a default-visible
  `model-router → <actual served model>` badge when routing is reported, and
  each flagship card offers a **Customize** action to open and remix the agent
  in the Live Agent Canvas.
- Run bidirectional 24 kHz PCM16 voice sessions (or zero-credential practice
  calls) in **Voice Live Studio** (`#voice`) over `WS /api/voice/session` with
  live barge-in, verified tool receipts, and copyable `UNSENT DRAFT` handoff
  cards.
- Co-design, remix, and test agents from the **Agent library** (`#build`) with the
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
- In default mode (`entra_auth_enabled = false`), saved chats are shared with
  no per-user authorization boundary; private networking doesn't make records
  private to a participant. Enabling opt-in Entra sign-in scopes saved chats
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
