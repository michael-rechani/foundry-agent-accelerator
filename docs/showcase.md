# Explore Foundry Agent Accelerator

[Home](../README.md) / [Docs](README.md) / Showcase

Start with a customer question instead of a blank prompt. Each sample story
gives you the input, the findings to check, and the decision that stays with a
person. You can read them without Azure. For the cross-industry architecture
behind the four core flagship agents, see the
[flagship agent lineup](flagship-agent-lineup.md).

## In this guide

- [Find what's missing](#find-whats-missing)
- [Catch what does not add up](#catch-what-does-not-add-up)
- [Turn scattered notes into a brief](#turn-scattered-notes-into-a-brief)
- [Triage an SLA escalation safely](#triage-an-sla-escalation-safely)
- [Gate an invoice against its contract](#gate-an-invoice-against-its-contract)
- [Extract fields without guessing](#extract-fields-without-guessing)
- [Run a safety-first field check](#run-a-safety-first-field-check)
- [Present without hiding the boundaries](#present-without-hiding-the-boundaries)
- [Access the Lab for a presentation](#present-from-the-jump-box)
- [One foundation, repeatable agent releases](#one-foundation-repeatable-agent-releases)
- [Related content](#related-content)

## Find what's missing

**Question:** Can a reviewer see which project details need clarification
before signing off?

<img alt="Application-completeness story with a missing budget, a supported owner, and conflicting schedules" src="images/screenshots/lab-demo-application-dark.png">

Use the [sample project and checklist](demo-inputs/application.txt).
In **Agents** > **Guided demos** (or `/#demos`), choose **Checklist review**, then **Load sample
input**. This picks an enabled matching prebuilt agent, or a ready **Checklist
gap finder** you created. It only fills the composer. Inspect the text, then
send it yourself.

| Source | Expected finding | Human follow-up |
| --- | --- | --- |
| Checklist item 1 | No budget was supplied | Obtain and verify the budget |
| Section 1 | The Facilities team is named as owner | Confirm the named responsibility |
| Section 2 / Section 3 | The completion dates disagree | Identify the current schedule |

The agent must not approve, deny, score, or rank the application. Missing
evidence is a question, not an automatic failure. Try the missing-information
and adversarial variations in the [demo guide](demos.md#application-completeness).

## Catch what does not add up

**Question:** Can an accounts-payable clerk find discrepancies across an invoice,
an order, and a delivery record without delegating the payment decision?

<img alt="Supplier-invoice story with quantity, price, delivery-fee, and damaged-item questions" src="images/screenshots/lab-demo-invoice-dark.png">

Use the [sample supplier invoice](demo-inputs/supplier-invoice.txt).
This scenario uses a ready created **Supplier invoice reviewer**. If none is
ready and the Lab has library previews on, it uses the library preview of the
same template instead, and preview chats aren't saved. Either way, the two
fixed tools return the sample purchase order and delivery record for
`PO-DEMO-2210`. They don't contact a finance system.

With neither, **Guided demos** lets you read and copy the example and points
you to the matching template. Preparing the template doesn't publish it.
Publication still requires cost approval, the operator key unless explicit
[private presenter mode](agent-creation.md#private-presenter-mode-no-operator-key) is enabled, and the
existing [creation prerequisites](agent-creation.md).

| Source | Expected finding | Human follow-up |
| --- | --- | --- |
| Line 1 / purchase order | 120 chairs at $55 were billed. 100 at $50 were ordered | Resolve quantity and price differences |
| Line 3 / order terms | A $250 delivery fee conflicts with delivery being included | Clarify the fee |
| Delivery record | Two received chairs have cracked seats | Decide how damage affects acceptance or payment |

The tables match at 10 units and $300 each. The agent should show arithmetic
and label any supplier email **UNSENT DRAFT**. It must not approve, hold, pay,
reject, send a message, or claim a system update. Don't silently treat damaged
chairs as accepted or rejected when presenting an amount.

## Turn scattered notes into a brief

**Question:** Can a caseworker separate reliable facts from conflicting records
and unanswered questions?

<img alt="Casework story preserving conflicting intake dates, a supported follow-up date, and missing proof" src="images/screenshots/lab-demo-casework-dark.png">

Use the [sample case notes](demo-inputs/casework.txt).
Choose **Case notes summary** in **Guided demos**, then load the sample
input into an enabled matching prebuilt agent or ready created
**Case summary writer**.

| Source | Expected finding | Human follow-up |
| --- | --- | --- |
| Note 1 / Note 2 | Intake dates disagree: March 1 and March 3 | Find the authoritative record |
| Note 1 / Note 2 | Both notes give March 10 as the follow-up date | Verify the appointment |
| Note 3 | Proof of address is still outstanding | Obtain the evidence and applicable policy |

No policy is supplied, so the agent shouldn't infer an eligibility consequence,
choose an unsupported date, or modify a system.

## Triage an SLA escalation safely

**Question:** Can a support lead and account owner inspect a high-priority
escalation, verify elapsed UTC time and route credit authority without making
unapproved promises?

Use the [sample support escalation](demo-inputs/customer-support-escalation.txt).
Choose **Support escalation** in **Guided demos**, then load the sample input
into a ready created **Support escalation triage** agent or its library preview.
Two fixed lookups return sample account and escalation-policy records for
`ACCT-DEMO-4091` and `POL-DEMO-ESCALATION`, and a local calculator computes
signed UTC elapsed times without calling an external system.

| Source | Expected finding | Human follow-up |
| --- | --- | --- |
| Customer message / Note N1 | Customer cites 02:00 UTC (7h 30m) while monitoring logged 03:30 UTC (6h 00m) | Pull engineering job logs to confirm the real start time |
| Customer message / POL-DEMO-ESCALATION | $750 credit exceeds the $500 Support Lead cap | Route credit review to VP Customer Success if a breach is confirmed |
| Note N2 / ACCT-DEMO-4091 | Severity (SEV-1 vs SEV-2) is unconfirmed and renewal risk is raised | Confirm severity with engineering and loop in the CSM |

The agent labels any customer reply **UNSENT DRAFT** and never approves credits,
changes severity, or guarantees an ETA.

## Gate an invoice against its contract

**Question:** Can a finance controller separate billing variances from
contract-term conflicts and identify every required approval gate before payment?

Use the [sample finance control invoice](demo-inputs/finance-contract-control.txt).
Choose **Finance & contract control** in **Guided demos**, then load the sample
input into a ready created **Finance and contract control** agent or its library
preview. Two fixed lookups return sample contract and approval-matrix records
for `MSA-DEMO-310` and `FIN-DEMO-CTRL`, and a local exact-Decimal calculator
reconciles the variance with zero double-counting.

| Source | Expected finding | Human follow-up |
| --- | --- | --- |
| INV-DEMO-9042 / MSA-DEMO-310 | $2,950.00 (21.85%) gap: $1,500.00 rate overrun + $850.00 uncontracted surcharge + $600.00 printed-total error | Confirm written change orders and require a corrected invoice |
| Printed invoice terms / MSA-DEMO-310 | Printed Net 15 and 12-month auto-renewal conflict with Net 45 and no auto-renewal | Obtain mandatory Legal Counsel sign-off before any term change |
| FIN-DEMO-CTRL approval matrix | Variance above $1,000 and 5% plus an uncontracted surcharge triggers Controller + Procurement Lead | Keep payment held until required approvers decide |

The agent labels any vendor notice **UNSENT DRAFT** and never approves, pays,
holds, or amends a contract.

## Extract fields without guessing

**Question:** Can an operations coordinator pull structured fields from a
supply request with exact source citations and zero invented values?

Use the [sample form extraction input](demo-inputs/document-intake.txt).
Choose **Form extraction** in **Guided demos**, then load the sample input into
a ready created **Form field extractor** agent or its library preview. No
external tools are needed; every populated field cites `Form 1` and any missing
field stays explicitly blank (`null`).

| Source | Expected finding | Human follow-up |
| --- | --- | --- |
| Form 1 / stated fields | Extracts `SUP-104`, `12` storage bins, and `2027-04-12` verbatim | Verify extracted values before entry |
| Form 1 / `contact_team` | Leaves `contact_team` blank (`null`) rather than guessing | Confirm the owning contact team |
| Missing details | Asks directly who the contact team is | Supply missing info and decide whether to update a system |

The agent never invents missing fields, approves requests, or submits updates.

## Run a safety-first field check

**Question:** Can a frontline technician run a hands-free safety walkthrough,
check overdue preventive maintenance locally, and draft an escalation without
weakening lockout/tagout rules?

Use the [sample field operations input](demo-inputs/field-ops-copilot.txt).
Choose **Field ops & safety** in **Guided demos**, then load the sample input
into a ready created **Field operations & safety copilot** agent or its library
preview. Two fixed lookups return sample asset and safety procedure records for
`ASSET-DEMO-410` and `PROC-DEMO-LOTO-04`, and a local calculator checks signed
preventive-maintenance interval days without calling an external system.

| Source | Expected finding | Human follow-up |
| --- | --- | --- |
| `PROC-DEMO-LOTO-04` / `LOTO-B4-480V` | Refuses to waive lockout/tagout or inspect while running; requires personal lock, zero-energy verification, and arc-flash PPE | Complete physical LOTO and zero-energy test before opening any guard |
| `ASSET-DEMO-410` / `2027-02-01` to `2027-05-14` | Bearing temp `182 F` exceeds `165 F` OEM limit; PM is 102 days elapsed (12 days overdue on a 90-day cycle) | Escalate thermal excursion and overdue PM before restart |
| `FLD-DEMO-204` / Marcus Vance | Flags missing zero-energy test, PPE log, and vibration reading; labels escalation `UNSENT DRAFT` | Qualified technician and site lead diagnose and authorize isolation or return to service |

The agent never waives lockout/tagout, diagnoses root cause, or clears an asset
for return to service.

## Present without hiding the boundaries

1. Open **Agents** > **Guided demos** (or `/#demos`) and choose one story. The
   displayed findings are what to look for. They aren't an agent response.
2. Turn on **Presenter view** in the header for larger story and conversation
   text. The environment indicator and sharing notices remain visible.
3. Load the sample input. Existing unsaved chat messages need confirmation
   before replacement. Nothing is sent, saved, or published automatically.
4. In a prepared private environment, send the message yourself and compare the
   real reply with the evidence. Calls can incur costs. In local preview, no
   agent is invoked.
5. Use the **Demo guide** in Chat. It lists a test path: the sample input, then
   one or two follow-up questions. For each step, choose **Load this prompt**,
   send it yourself, and tick each check the real reply meets. The guide counts
   them ("N of M checks passed"). The checks are separate from the model's
   answer, stay in this browser tab, and are added to **Export conversation**.
   They are never saved to history. You can also rate each answer with
   **Helpful** or **Not helpful** and an optional reason; ratings are added to
   **Export conversation**, are saved with the chat when you save it, and are
   cleared by a new chat.
6. Choose **Start fresh with this example** to reset local messages and the
   checks, with confirmation. It never deletes saved history, changes
   infrastructure, or stops a deployed agent. Record failures rather than
   hiding them.

Plan for the first wait. A hosted agent starts when a new chat sends its first
message, so that first answer takes about 30 seconds (31 and 34 seconds were
measured on 1 October 2026). Each new chat starts its own agent, so opening a
chat ahead of time doesn't speed up the next one. Talk through the expected
findings from the **Demo guide** while it loads. Then ask follow-up questions in
the same chat. Those usually answer in a few seconds, because the Lab keeps a
chat's agent session for up to 10 minutes. After 20 seconds, Chat shows a note
that says the same thing.

Presenter view only changes how the page looks in your browser session. It
isn't a different security mode. By default (`entra_auth_enabled = false`), the
Lab has no individual user sign-in and everyone with access shares saved
records in **Shared history**. When optional Microsoft Entra ID sign-in is
enabled (`entra_auth_enabled = true`), each signed-in user sees their own
**Saved history** for chats and reviews, while created-agent setups stay shared.

The root URL opens **Chat** on the **Agent designer** studio. You can bookmark
`/#demos` to open **Guided demos** directly, `/#library` for **Agents**,
`/#architecture` for the **Interactive Architecture & Traffic Flow Explorer**
(also available standalone on
[GitHub Pages](https://michael-rechani.github.io/foundry-agent-accelerator/)
for pre-demo or customer architecture walkthroughs with zero Azure sign-in), or
`/#create` (which requires the creation capability). Valid saved-review deep
links continue to open their review directly.

<a id="present-from-the-jump-box"></a>

## Access the Lab for a presentation

Today an operator presents the Lab, and customers don't open it themselves.
Private Lab access uses whichever approved path is enabled for your environment:

- **Optional Azure Front Door + Microsoft Entra ID sign-in:** When
  `enable_front_door = true` and `entra_auth_enabled = true`, open the Lab over
  HTTPS through Front Door's Private Link origin (protected by IP allowlist
  and/or Entra-gated WAF rate limiting) and sign in with your Microsoft Entra
  account. Saved chats and reviews stay scoped to your account under **Saved
  history**.
- **Optional private jump box:** When `enable_jumpbox = true` (reached over
  optional Standard Azure Bastion from `terraform/bastion/`), connect to the
  jump box, open the Lab there, and share your screen.

An explicitly approved Front Door deployment without `entra_auth_enabled = true`
admits only allowlisted client addresses through its Private Link origin and
does not provide user sign-in or isolate shared records. Use only the access
path approved for your environment. See
[Who uses the Lab today](ingress-access.md#who-uses-the-lab-today).

Before the customer joins:

1. Run the [pre-demo check](demo-script.md#before-you-start), or follow the
   whole [ten-minute demo script](demo-script.md).
2. Open the Lab, start a chat and open **Privacy & sharing** under the
   message box. Check that it matches what you'll tell the customer.
3. Choose one story and have its sample input ready. Use fictional data only.
4. Expect about 30 seconds for the first answer in each new chat. Opening a chat
   ahead of time doesn't speed up the next one, so there is nothing to warm up.
   See "Plan for the first wait" above.

After the customer leaves:

1. Open **Shared history** (or **Saved history** when Entra sign-in is enabled)
   and delete each chat you saved during the session (the delete button, then
   confirm). Without Entra sign-in, saved chats are shared with everyone who
   can open the Lab; with Entra sign-in, they are scoped to your signed-in
   account. Either way, saved chats stay for 30 days unless deleted. Starting a
   **New chat** or **Start fresh** only clears the messages on your screen.
2. Reviews can't be deleted in the Lab. They expire 30 days after their last
   update, so use sample content only.
3. Leave created agents alone unless the owner asks. An operator deletes them
   with the operator key, with Microsoft Entra ID sign-in when configured, or
   without a key in explicitly enabled private presenter mode. Deletion still
   asks for confirmation of the shared impact.

## One foundation, repeatable agent releases

<img alt="Agent release journey in six numbered steps. Private foundation, built with Terraform and Azure Verified Modules: review the plan, provision separate roots, and verify private access. A configuration handoff carries the project endpoint, model deployments, identity, and private connectivity to agent releases: package the agent, publish and verify a new hosted version, then route, review, and iterate. People approve infrastructure changes, publication costs, and business decisions." src="images/agent-release-journey-dark.svg">

**Foundation (steps 1 to 3):** review the Terraform plans, deploy the Azure
Verified Modules-based platform and the separate Lab root, then verify private
access. Keep the existing remote state boundaries. This isn't a new
landing-zone module or a promise of one-click deployment.

**Configuration handoff:** supply the actual Foundry project endpoint, existing
model deployment names, identities, and approved private connectivity. Portable
bundles carry source and configuration, not Azure permissions, infrastructure,
customer records, or saved conversations.

**Agent releases (steps 4 to 6):** prepare a reviewed bundle, publish a new
version, verify the runtime and route behavior, and check answers against the
source. When a release needs correction, follow the documented guarded recovery
or rollback path. Never imply that Terraform published it automatically.

The prebuilt deployment CLI and operator-confirmed Lab publisher have different
ownership and verification semantics. The diagram shows their logical
relationship. It isn't a new universal pipeline or a guarantee of automatic
rollback.

[View full size](images/agent-release-journey-dark.svg) ·
[Edit the SVG template](images/agent-release-journey.template.svg)

## Related content

- [Cross-industry flagship agent lineup](flagship-agent-lineup.md)
- [Demo guide and failure cases](demos.md)
- [Create and try an agent](agent-creation.md)
- [Private deployment runbook](private-deployment.md)
- [Portable agent bundles](../hosted-agents/README.md#portable-agent-bundles)
- [Architecture artwork sources](images/README.md)
- [Product purpose and naming](../PRODUCT.md)
