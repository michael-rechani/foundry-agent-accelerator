# Cross-Industry Flagship Agent Lineup

[Home](../README.md) / [Docs](README.md) / Flagship agent lineup

This blueprint defines the four core cross-industry flagship agents in the
Foundry Agent Lab, how each maps across major enterprise verticals, how to
tailor a customer demo in one day without touching safety controls or math,
and how the lineup runs across **Text**, **Docs**, and **Foundry Voice Live**.

## In this guide

- [The four core flagship agents](#the-four-core-flagship-agents)
- [Optional voice-native variant: Inbound Intake & Verification Concierge](#optional-voice-native-variant-inbound-intake--verification-concierge)
- [Multi-industry adaptation matrix](#multi-industry-adaptation-matrix)
- [1-day-before-a-call customization playbook](#1-day-before-a-call-customization-playbook)
- [Rollout status: Phases 1–4 complete](#rollout-status-phases-14-complete)
- [Related content](#related-content)

## The four core flagship agents

Every flagship agent is cross-sector (`sector: "cross-sector"`), marked as a
focused showcase option (`availability: "focus"`), backed by a **Guided Demo**
and synced downloadable input in `docs/demo-inputs/`, and governed by explicit
human-decision boundaries so nothing is approved, waived, paid, dispatched, or
sent automatically.

| # | Flagship agent (template ID) | Guided Demo & sample input | Target channels | Simulated read-only tools & local calculators | Safety & human-decision boundary |
| --- | --- | --- | --- | --- | --- |
| 1 | **Support escalation triage** (`customer-support-escalation`) | `support-escalation` ([sample input](demo-inputs/customer-support-escalation.txt)) | **Text + Voice Live** | `lookup_support_account`, `lookup_escalation_policy`, `calculate_sla_elapsed` (signed UTC elapsed time; flags timestamp conflicts without taking `abs()`) | Support leads, engineering, and CSMs confirm severity, approve credits above policy caps, and send replies (`UNSENT DRAFT`). |
| 2 | **Finance and contract control** (`finance-contract-control`) | `finance-control` ([sample input](demo-inputs/finance-contract-control.txt)) | **Text / Docs** | `lookup_vendor_contract`, `lookup_approval_matrix`, `calculate_control_math` (exact `Decimal` non-overlapping variance math; preserves term conflicts) | Finance controllers, procurement leads, and legal counsel decide payment holds, exceptions, contract amendments, and vendor notices (`UNSENT DRAFT`). |
| 3 | **Form field extractor** (`document-intake`) | `form-extraction` ([sample input](demo-inputs/document-intake.txt)) | **Text / Docs** | Zero external tools — grounded structured extraction with exact source citations, explicit blank (`null`) missing fields, and focused clarification prompts | Reviewers validate extracted fields, supply missing details, and decide whether to update downstream records; never approves or submits. |
| 4 | **Field operations & safety copilot** (`field-ops-copilot`) | `field-ops` ([sample input](demo-inputs/field-ops-copilot.txt)) | **Voice Live + Text** | `lookup_field_asset`, `lookup_safety_checklist`, `calculate_inspection_window` (signed calendar-day PM interval math; flags date conflicts without taking `abs()`) | Leads with mandatory lockout/tagout (LOTO) and PPE verification; refuses any request to waive LOTO, diagnose root cause, or clear return to service; labels closeout/dispatch notes `UNSENT DRAFT`. |

All three tool-calling flagships run their lookup fixtures and deterministic
calculators inside the packaged hosted runtime (`workbench/agent_runtime/demo_tools.py`)
with zero external network calls or mutations.

## Optional voice-native variant: Inbound Intake & Verification Concierge

When a customer asks for a front-office voice intake workflow (contact-center
pre-triage, benefits intake, claims FNOL, or appointment verification), you do
not need to create a fifth core archetype. Combine two existing flagships:

- **Voice triage & policy gating from #1 (`customer-support-escalation`):**
  concise spoken turns, policy/authority lookup, one clarification question at a
  time, and strict refusal to promise approvals, credits, or outcomes.
- **Structured field capture & blank-preserving citations from #3 (`document-intake`):**
  explicit schema extraction with `null` for unconfirmed fields, exact turn/source
  attribution, and a structured handoff summary (`UNSENT DRAFT`) for a human agent.

## Multi-industry adaptation matrix

The same four archetypes cover core workflows across every major industry
vertical by changing only the domain terminology, sample lookup records, and
sample input text.

| Flagship archetype | FinServ & Insurance | Manufacturing, Energy & Logistics | Retail, Telco & SaaS | Public Sector & Healthcare |
| --- | --- | --- | --- | --- |
| **1. Support escalation triage** (`customer-support-escalation`) | High-value wire/claim escalation triage, regulatory SLA clock checks, fee-waiver authority routing | Carrier delay or plant-outage escalation, contract penalty window verification, account-owner brief | Tier-1 / enterprise outage escalation, SLA credit-cap gating, renewal-risk CSM handoff | Constituent or patient service escalation, statutory response-time tracking, supervisor routing |
| **2. Finance & contract control** (`finance-contract-control`) | Reinsurance/broker fee reconciliation, advisory MSA cap checks, legal auto-renewal hold | Subcontractor/freight invoice control against master supply terms, uncontracted surcharge hold | Cloud/telco carrier billing audit, SaaS true-up variance vs signed order form, renewal-clause gate | Grant/vendor invoice control against public procurement terms, disallowed-cost and legal sign-off gate |
| **3. Form field extractor** (`document-intake`) | Claims FNOL, KYB/KYC packet, or loan-application field extraction with explicit missing-doc gaps | Bill of lading, customs manifest, or quality-certificate extraction with source citations | Returns/RMA intake, store-ops incident forms, or B2B onboarding packet field extraction | Eligibility application, prior-authorization, or referral packet extraction with blank-preserving gaps |
| **4. Field operations & safety copilot** (`field-ops-copilot`) | Branch/vault physical-security & generator inspection walkthrough with mandatory dual-control gates | Plant pump/substation LOTO pre-inspection, fleet DOT walkaround, overdue PM window & site-lead escalation | Store/cell-tower equipment safety check, cold-chain refrigeration inspection, dispatch closeout draft | Hospital biomed equipment safety check, municipal water/utility LOTO walkthrough, public-works dispatch |

## 1-day-before-a-call customization playbook

Use this checklist when tailoring one of the four flagships for a specific
customer conversation in under a day without introducing regressions or
weakening safeguards.

### What to swap (domain layer only)

1. **Sample lookup fixtures:** Replace the fictional account, contract, asset,
   or policy fixture values (names, IDs, thresholds, OEM limits, site leads)
   with customer-relevant **synthetic** equivalents. Never put real customer
   PII, production credentials, or live records in fixtures or prompts.
2. **Sample input & Guided Demo framing:** Update the pasted scenario text
   (`sample_input`, `docs/demo-inputs/<id>.txt`, and the scenario card's
   `problem` / `findings` copy) so the customer immediately recognizes their
   own terminology and roles.
3. **Instruction terminology (light touch):** Adjust domain nouns in the agent
   prompt (for example, "chilled-water pump" to "distribution transformer" or
   "freight invoice" to "subcontractor draw") while keeping instruction length
   concise (`< 3,500` characters for voice-ready agents).

### What to keep untouched (invariants)

- **Deterministic local calculators:** Keep `calculate_sla_elapsed`,
  `calculate_control_math`, and `calculate_inspection_window` unchanged. Do
  not weaken date/timestamp validation, remove `date_conflict` / negative-delta
  preservation, or replace exact `Decimal` math with floats.
- **Safety, authority, and draft gates:** Preserve mandatory LOTO/PPE refusal
  language, approval-matrix thresholds, missing-field `null` handling, and
  `UNSENT DRAFT` labels on every outbound reply or dispatch note.
- **Frontend UI & runtime packaging:** Keep the shared Guided Demos shell,
  hosted-runtime packaging (`RUNTIME_FILES`), and existing template JSON
  fingerprints untouched (`document-intake.json` and scored templates).
- **Network & access posture:** Never expose public endpoints, public ingress,
  or anonymous access to speed up a customer demo. Follow the approved private
  access path in [Access the Lab for a presentation](showcase.md#present-from-the-jump-box).

### Pre-call verification checklist

- [ ] Confirm all customized fixtures and prompts use synthetic data only.
- [ ] Keep `workbench/agent_runtime/demo_tools.py` within the 65,536-byte
      hosted-runtime ceiling and run `cd workbench && python -m agent_templates.runtime_ids --check`.
- [ ] Run backend, scorecard, and frontend unit checks (`workbench`, `evaluations`,
      and `workbench/frontend`) to confirm fixtures and demo inputs stay synced.
- [ ] Complete the [pre-demo check](demo-script.md#before-you-start) and verify
      the first-turn warm-up timing (~30 seconds) before participants join.

<a id="roadmap-voice-live-phase-3-and-legacy-cleanup-phase-4"></a>

## Rollout status: Phases 1–4 complete

All four rollout phases have landed behind deterministic offline tests,
Playwright end-to-end checks, and explicit human-decision boundaries:

1. **Phase 1 & Phase 2 (complete):** Shipped all four core cross-industry
   flagships (`customer-support-escalation`, `finance-contract-control`,
   `document-intake`, `field-ops-copilot`), deterministic local calculators,
   Guided Demos, synced downloadable inputs, and this blueprint.
2. **Phase 3 — Foundry Voice Live channel integration (complete):** Shipped
   bidirectional **Foundry Voice Live** (`workbench/voice_live.py`,
   `workbench/frontend/src/voice/*`, and `workbench/infra/tests/voice-live.tftest.hcl`)
   wired to the voice-ready flagships (`field-ops-copilot` for hands-free
   field/safety walkthroughs and `customer-support-escalation` for live
   escalation triage, plus the optional **Inbound Intake & Verification
   Concierge** combination) with local simulation fallback and barge-in.
3. **Phase 4 — Legacy template and prebuilt agent retirement (complete):**
   Removed all 17 overlapping non-flagship library templates, `bill_math.py`,
   legacy prebuilt hosted agents (`case-review-agent`,
   `application-review-agent`, `review-coordinator-agent`, `knowledge-sample`),
   and stale drafts/demo inputs—leaving the 4 cross-industry flagships,
   Foundry Voice Live, the `basic-responses-agent` baseline, and the private
   VNet platform cleanly validated end to end.

## Related content

- [Showcase and presenter guide](showcase.md)
- [Demo guide and failure cases](demos.md)
- [Create and try a baseline agent](agent-creation.md)
- [Agent library scorecards](library-scorecards.md)
- [Architecture](architecture.md)
