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

The private Azure deployment supports model calls and shared saved records.
Local preview supports exploration without model execution or server
persistence. Project briefs can be explicitly saved in browser-local storage;
they are not synchronized, backed up, or isolated by sign-in.

An operator presents the Lab over an approved access path: the private jump box
or an explicitly approved Front Door endpoint with a Private Link origin. Front
Door is optional and off by default; the dev Lab's approved exception is
recorded in the
[configuration and cost guide](docs/lab-configuration-and-cost.md#front-door-optional-off-by-default).
By default (`entra_auth_enabled = false`), the Lab has no end-user sign-in or
per-user ownership of saved records, so network access alone does not provide
customer isolation. Opt-in
[Microsoft Entra sign-in](docs/agent-creation.md#microsoft-entra-sign-in-opt-in)
adds EasyAuth user sign-in, creator allowlists, and owner-scoped saved chats
and reviews while keeping created-agent setups shared.

## Capabilities and Constraints

- Create agents from built-in templates or reviewed prompt-only specs only after
  the operator and cost confirmations. Preparing or trying a setup isn't publication.
- Chat with configured agents (streaming replies and tool activity live over
  Server-Sent Events with JSON fallback), let **Auto-route** dispatch directly
  to an allowlisted visible specialist (optionally backed by `cost`-mode
  `model-router-triage` with deterministic fallback), and review supplied
  documents against criteria.
- Inspect live Agent Designer blueprints in the collapsible Split-Pane Live
  Agent Canvas across revisions (`Imported`, `v1`, `v2`, ...) with field- and
  line-level diffs, and export or round-trip import/remix `.agent-bundle.zip`
  and `.foundry-agent.json` specs locally without publishing.
- Enforce repository-managed Foundry `lab-baseline` RAI content-safety policies
  and surface safety blocks explicitly (`content_filtered`) with no automatic
  retry or unguarded fallback.
- Keep a browser-local project brief and use it to enter the existing designer,
  draft-test and agent-demonstration flows. Briefs do not store conversations,
  tests or agent runtimes; a project is not a security or ownership boundary.
- Keep fictional inputs, expected findings, and actual model responses distinct.
- Never imply customer-system connectivity. Template lookups are simulated
  and read-only. People make business, clinical, payment, and eligibility decisions.
- In default mode (`entra_auth_enabled = false`), saved records are shared with
  no per-user authorization boundary; private networking doesn't make records
  private to a participant. Enabling opt-in Entra sign-in scopes saved chats and
  document reviews per signed-in user while leaving created agents shared.
- Preserve resource names, catalog IDs, routes, Terraform state, and operator
  configuration when changing display branding.

## Brand Commitments

Use **Foundry Agent Accelerator** for the repository, **Foundry Agent Lab** for
the browser experience, and **Microsoft Foundry** for the underlying service.
Retain the existing light/dark themes, optional accents, framed walkthroughs,
and evidence-led voice. Show practical work. Don't invent benchmarks, customer
endorsements, or production claims.

## Evidence on Hand

The repository includes fictional scenarios in `docs/demo-inputs/`, built-in
templates in `workbench/agent_templates/`, simulated lookup records in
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
fictional inputs, inspects or remixes revisions in the Live Agent Canvas, and
exports a versioned `.agent-bundle.zip` package for deployment in the customer's
environment. Keep reusable skills separate from deployed agents. A catalog entry
or prepared setup isn't a running service.

Use a distinctive, rich desktop interface: searchable sector and task collections,
outcome-focused cards, detailed input/output examples, a guided configuration
workspace, and side-by-side source evidence and results. Show actual readiness,
required integrations, simulated versus connected tools, execution cost and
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
