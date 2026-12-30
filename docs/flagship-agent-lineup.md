# Flagship agent lineup

<a id="cross-industry-flagship-agent-lineup"></a>

[Home](../README.md) / [Docs](README.md) / Flagship agent lineup

This blueprint defines the four cross-sector flagship agents in **Foundry Agent
Lab**, how they map across public and private sectors, and how to tailor a demo
in one day without weakening math or safety boundaries.

## In this guide

- [The four core flagship agents](#the-four-core-flagship-agents)
- [Multi-industry adaptation matrix](#multi-industry-adaptation-matrix)
- [1-day-before-a-call customization playbook](#1-day-before-a-call-customization-playbook)
- [Related content](#related-content)

## The four core flagship agents

Every flagship agent is cross-sector (`sector: "cross-sector"`), marked as a
featured template (`availability: "focus"`), backed by a synced sample input in
`docs/demo-inputs/`, and governed by explicit human-decision boundaries so
nothing is approved, waived, paid, ordered, or sent automatically.

| # | Flagship agent (`template_id`) | Runtime &amp; Foundry agent | Sample input | Channels | Read-only local tools &amp; calculators | Human-decision boundary |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | **Customer Support** (`customer-support-escalation`) | Hosted Agent (`customer-support-escalation-agent`) | [customer-support-escalation.txt](demo-inputs/customer-support-escalation.txt) | **Chat + Voice Live** | `lookup_support_account`, `lookup_escalation_policy`, `calculate_sla_elapsed` (signed UTC elapsed time; preserves timestamp conflicts) | Support leads, engineering, and CSMs confirm severity, approve credits above caps, and send `UNSENT DRAFT` replies. |
| 2 | **Finance & Billing** (`finance-contract-control`) | Hosted Agent (`finance-contract-control-agent`) | [finance-contract-control.txt](demo-inputs/finance-contract-control.txt) | **Chat / Docs** | `lookup_vendor_contract` (customer billing accounts + vendor contracts), `lookup_approval_matrix`, `calculate_control_math` (exact `Decimal` non-overlapping variance math) | Billing managers, finance controllers, procurement, and legal counsel decide credits, holds, amendments, and `UNSENT DRAFT` notices. |
| 3 | **Document Assistant** (`document-intake`) | Native Foundry Prompt Agent (`document-intake-prompt-agent`, `PromptAgentDefinition`, no container) | [document-intake.txt](demo-inputs/document-intake.txt) | **Chat / Docs** | Zero external tools — grounded policy/document Q&A and structured extraction with exact citations and explicit blank (`null`) missing fields | Reviewers confirm superseding policies, supply missing values, and decide downstream updates; never guesses or submits. |
| 4 | **Purchasing & Orders** (`purchasing-order-assistant`) | Hosted Agent, MCP-backed (`purchasing-order-assistant-agent`) | [purchasing-order-assistant.txt](demo-inputs/purchasing-order-assistant.txt) | **Chat + Voice Live** | `lookup_catalog_item`, `lookup_purchasing_policy`, `calculate_order_quote` (exact `Decimal` discount, tax-before-shipping, budget, and split-order check) via private MCP / packaged runtime | Procurement officers, department leads, and finance approve orders, issue POs, and waive quotes; refuses split-order circumvention and labels requests `UNSENT DRAFT`. |

On the **Browse agents** page, the four flagship specialists are paired with **Let the
Lab choose** (**Auto-Route**), which replaced the retired hosted Coordinator
agent. Auto-Route dispatches `direct` to the matching specialist, fans out in
parallel with domain-scoped `multi` directives across 2–3 specialists when a
prompt spans domains, or replies with a conversational `clarify` turn and
one-tap specialist chips when a prompt is broad or ambiguous.

All tool-calling flagships run fixed lookup fixtures and deterministic
calculators inside the packaged hosted runtime (`workbench/agent_runtime/demo_tools.py`)
and private MCP tool plane (`POST /api/mcp`) with zero external customer-system
calls or mutations; **Document Assistant** runs as a zero-container native
Foundry Prompt Agent (`PromptAgentDefinition`) directly on the configured model
deployment.

## Multi-industry adaptation matrix

The same four archetypes cover everyday public- and private-sector workflows by
swapping only domain nouns, example lookup fixtures, and sample inputs.

| Flagship archetype | Public Sector & Healthcare | Retail, E-Commerce & SaaS | FinServ & Insurance | Manufacturing, Energy & Logistics |
| --- | --- | --- | --- | --- |
| **1. Customer Support** (`customer-support-escalation`) | Constituent or patient service escalation, statutory SLA clock tracking, supervisor routing | Tier-1 / enterprise outage escalation, SLA credit-cap gating, renewal-risk CSM handoff | Claim or wire escalation triage, regulatory response clocks, fee-waiver routing | Carrier delay or plant-outage escalation, contract penalty window verification |
| **2. Finance & Billing** (`finance-contract-control`) | Municipal/agency customer billing disputes (`ACCT-BILL-501`) and grant/vendor invoice controls | Account renewal quotes (`ACCT-BILL-502`), SaaS true-up reconciliation, carrier billing audits | Fee reconciliation, advisory MSA cap checks (`MSA-DEMO-310`), legal auto-renewal hold | Subcontractor/freight invoice control against master supply terms, surcharge holds |
| **3. Document Assistant** (`document-intake`) | Policy & handbook Q&A, eligibility packet or prior-authorization extraction with blank-preserving gaps | Returns/RMA forms, store-ops incident reports, SOP Q&A, B2B onboarding extraction | Policy lookup, claims FNOL, KYB/KYC packet, or loan-application extraction | Bill of lading, customs manifest, or quality-certificate Q&A and extraction |
| **4. Purchasing & Orders** (`purchasing-order-assistant`) | Public agency equipment requisitions, 3-quote competitive bid rules, tax-exempt checks, anti-split enforcement | Store/branch hardware restocks (`CAT-DEMO-102`), bulk discounts, local tax math, budget checks | Branch IT/workspace procurement, vendor-quote thresholds, director/VP approval gates | Plant MRO/parts requisitions, tiered catalog pricing, shipping & budget overrun alerts |

## 1-day-before-a-call customization playbook

Tailor any flagship for a customer call in under a day without weakening safety
controls or deterministic math:

- **Swap only the domain layer:** Replace example lookup fixtures in
  `workbench/agent_runtime/demo_tools.py`, sample prompts (`sample_input` and
  `docs/demo-inputs/<id>.txt`), and domain nouns in instructions (keep voice
  instructions `< 3,500` chars). Never use real customer PII, credentials, or
  production data.
<a id="what-to-keep-untouched-invariants"></a>
- **Keep invariants untouched:** Preserve `calculate_sla_elapsed`,
  `calculate_control_math`, and `calculate_order_quote` (`Decimal` arithmetic,
  signed-delta conflict preservation, split-order policy block); keep `UNSENT DRAFT`
  labels, approval gates, and private-network posture unchanged.
- **Verify before presenting:**
  - Confirm `workbench/agent_runtime/demo_tools.py` stays within the 65,536-byte
    hosted-runtime ceiling and run `cd workbench && python -m agent_templates.runtime_ids --check`.
  - Run `workbench`, `evaluations`, and `workbench/frontend` unit checks to
    confirm templates, fixtures, and demo inputs stay in sync.
  - Run [`.\workbench\scripts\demo-check.ps1`](../workbench/scripts/demo-check.ps1) and plan
    for the first-turn warm-up (typically 15 to 20 seconds, up to about 30 when
    the hosted agent is cold) before participants join. See the
    [warm-up notes](lab-conversations.md#limits-and-request-behavior).

<a id="roadmap-voice-live-phase-3-and-legacy-cleanup-phase-4"></a>

## Related content

- [Demos, live script, and handoff](demos.md)
- [Create and try a baseline agent](agent-creation.md)
- [Agent library scorecards](reference/library-scorecards.md)
- [Architecture](architecture.md)
