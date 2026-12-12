# Explore Foundry Agent Accelerator

[Home](../README.md) / [Docs](README.md) / Showcase

Start with an everyday business question instead of a blank prompt. Each
walkthrough gives you the fictional sample input, the expected findings to
check, and the decision that stays with a person. See the
[flagship agent lineup](flagship-agent-lineup.md) for cross-sector mapping and
customization rules.

## In this guide

- [Customer Support](#triage-an-sla-escalation-safely)
- [Finance & Billing](#gate-an-invoice-against-its-contract)
- [Document Assistant](#extract-fields-without-guessing)
- [Purchasing & Orders](#check-an-order-against-catalog-and-policy)
- [Present without hiding the boundaries](#present-without-hiding-the-boundaries)
- [Access the Lab for a presentation](#present-from-the-jump-box)
- [One foundation, repeatable agent releases](#one-foundation-repeatable-agent-releases)
- [Related content](#related-content)

<a id="find-whats-missing"></a>
<a id="catch-what-does-not-add-up"></a>
<a id="turn-scattered-notes-into-a-brief"></a>

<a id="triage-an-sla-escalation-safely"></a>

## Customer Support

**Scenario:** Open **Try an agent** > **Customer Support** (Chat or Voice Live)
and click **Try example** (or paste
[customer-support-escalation.txt](demo-inputs/customer-support-escalation.txt)).
Fixed read-only lookups check `ACCT-DEMO-4091` and `POL-DEMO-ESCALATION`, and a
local calculator computes signed UTC elapsed times.

| Source | Expected finding | Human follow-up |
| --- | --- | --- |
| Customer email / Support note | Customer cites `02:00 UTC` (`7h 30m`) while monitoring logged `03:30 UTC` (`6h 00m`) | Check `EXP-902` logs to confirm real start time |
| Customer email / `POL-DEMO-ESCALATION` | `$750` credit exceeds the `$500` Support Lead cap | Route credit review to VP Customer Success |
| On-call note / `ACCT-DEMO-4091` | Severity (`SEV-1` vs `SEV-2`) unconfirmed; renewal at risk | Confirm severity with engineering and loop in the CSM |

The reply is labeled **UNSENT DRAFT**; the agent never approves credits, sets
severity, or guarantees an ETA.

<a id="gate-an-invoice-against-its-contract"></a>

## Finance & Billing

**Scenario:** Open **Try an agent** > **Finance & Billing** and click
**Try example** (or paste
[finance-contract-control.txt](demo-inputs/finance-contract-control.txt)).
Fixed read-only lookups check customer agreement `ACCT-BILL-501` (or vendor
contract `MSA-DEMO-310`) and `FIN-DEMO-CTRL`, and an exact-`Decimal` calculator
breaks down every variance without double-counting.

| Source | Expected finding | Human follow-up |
| --- | --- | --- |
| `STMT-4418` / `ACCT-BILL-501` | `$1,400.00` (`28.00%`) variance over `$5,000.00` agreed: `$900.00` rate overrun + `$250.00` uncontracted Express Processing Fee + `$250.00` printed-total math error (`$0.00` remainder) | Verify rate card and issue a corrected statement or credit memo |
| Printed terms / `ACCT-BILL-501` | Printed `Net 15` and 12-month auto-renewal conflict with `Net 30` and no auto-renewal | Obtain mandatory Legal Counsel sign-off before changing terms |
| `FIN-DEMO-CTRL` approval matrix | Variance above `$1,000` / `5%` plus uncontracted fee triggers Controller, Billing/Procurement, and Legal gates | Keep adjustment/hold decisions with authorized owners |

The reply is labeled **UNSENT DRAFT**; the agent never waives charges, pays
invoices, or amends contracts.

<a id="extract-fields-without-guessing"></a>

## Document Assistant

**Scenario:** Open **Try an agent** > **Document Assistant** and click
**Try example** (or paste
[document-intake.txt](demo-inputs/document-intake.txt)). Zero external tools are
used—every answer or extracted field stays strictly grounded in the supplied
text with exact citations and explicit blank (`null`) missing items.

| Source | Expected finding | Human follow-up |
| --- | --- | --- |
| Employee Handbook `Section 4.2` vs `TM-2027-03` | Preserves the conflict: `15` business days (Handbook 4.2) vs `10` business days effective April 2027 (`TM-2027-03`) | Confirm which policy applies to the travel date |
| Pre-approval rule | Confirms a `$650` trip exceeds `$500` and requires written manager approval | Route trip pre-approval to manager |
| Daily meal allowance | States the daily meal allowance is not listed instead of guessing | Share the Per Diem Schedule if needed |

Structured extraction requests (forms, invoices, meeting notes -> table or JSON)
follow the same zero-guessing, citation-first rules.

<a id="run-a-safety-first-field-check"></a>
<a id="check-an-order-against-catalog-and-policy"></a>

## Purchasing & Orders

**Scenario:** Open **Try an agent** > **Purchasing & Orders** (Chat or Voice
Live) and click **Try example** (or paste
[purchasing-order-assistant.txt](demo-inputs/purchasing-order-assistant.txt)).
Fixed read-only lookups check `CAT-DEMO-101` and `POL-DEMO-PROCUREMENT`, and a
local `Decimal` quote calculator computes bulk discounts, shipping, tax, budget
delta, and policy blocks.

| Source | Expected finding | Human follow-up |
| --- | --- | --- |
| `CAT-DEMO-101` × 45 (`$245`, `10%` off at 20+, `$350` shipping) | Exact total `$10,272.50` before tax (`$11,025.00` list − `$1,102.50` discount + `$350.00` shipping), exceeding the `$8,500` budget by `$1,772.50` | Confirm budget exception or adjust order quantity |
| `POL-DEMO-PROCUREMENT` / split request | Explicitly refuses splitting into 20 + 25 chairs to bypass the `$10,000` 3-quote bid threshold; flags 2 missing vendor quotes (`1` of `3`) | Collect 2 additional competitive quotes and route Procurement Officer + Finance Director approval |
| Tax status | Flags unconfirmed tax-exempt certificate / sales tax rate without inventing a rate | Supply tax-exempt certificate or local rate |

The purchase request is labeled **UNSENT DRAFT**; the agent never places orders,
issues POs, waives quotes, or authorizes spend.

## Present without hiding the boundaries

1. Open **Try an agent** (`/#chat` or `/#voice`), select one of the four
   flagship agents (or leave **Let the Lab choose** selected for Auto-Route),
   and click **Try example**.
   Expected findings are examples to verify, never a substitute for the real
   reply.
2. Turn on **Presenter view** in the header for larger text; environment and
   sharing notices stay visible.
3. Send the message yourself and inspect **How I got this** (verified tool
   receipts and Foundry trace link) alongside **Demo guide** checks. Nothing is
   sent, saved, or published automatically.
4. Plan for ~30 seconds on the first turn of a new chat while a hosted agent
   warms up; follow-ups in the same chat typically respond in seconds (and
   **Document Assistant**, a native Foundry Prompt Agent, needs no hosted
   container warm-up).
5. Click **Start fresh** to clear local screen state without deleting saved
   history or hiding failures.

Key bookmarks: `/#chat` (**Try an agent**), `/#voice` (**Voice Live**),
`/#build` (**Build your own** > **Design in plain English**), `/#created`
(**Build your own** > **Published**), and `/#architecture` (**Developer tools**
> **Diagnostics** > **Troubleshoot** — live Foundry/Cosmos/MCP health probes and
the Interactive Architecture Explorer, also standalone on
[GitHub Pages](https://michael-rechani.github.io/foundry-agent-accelerator/)).

<a id="present-from-the-jump-box"></a>

## Access the Lab for a presentation

Use the approved private access path for your environment:

- **Azure Front Door Premium + Microsoft Entra ID sign-in (opt-in):** Open the
  Lab over HTTPS through Front Door's Private Link origin and sign in with
  Microsoft Entra ID. Saved chats and reviews stay scoped to your account under
  **Developer tools** > **Diagnostics** > **Recent chats**.
- **Private jump box (optional fallback):** When `enable_jumpbox = true`,
  connect over optional Standard Azure Bastion (`terraform/bastion/`) and share
  your screen.

Before presenting, run [`.\workbench\scripts\demo-check.ps1`](../workbench/scripts/demo-check.ps1)
(see the [ten-minute demo script](demo-script.md#before-you-start)) and verify
**Privacy & billing** under the message box. After presenting, delete any saved
demo chats you no longer need; saved records expire after 30 days by TTL.

## One foundation, repeatable agent releases

<img alt="Agent release journey in six numbered steps. Private foundation, built with Terraform and Azure Verified Modules: review the plan, provision separate roots, and verify private access. A configuration handoff carries the project endpoint, model deployments, identity, and private connectivity to agent releases: package the agent, publish and verify a new hosted version, then route, review, and iterate. People approve infrastructure changes, publication costs, and business decisions." src="images/agent-release-journey-dark.svg">

- **Foundation (steps 1–3):** Review Terraform plans, deploy the AVM platform
  and separate Lab root, and verify private access.
- **Configuration handoff:** Supply the Foundry project endpoint, model
  deployments, identities, and private connectivity. Portable `.agent-bundle.zip`
  files carry agent source and config, not Azure permissions or customer data.
- **Agent releases (steps 4–6):** Package, publish, verify the route, and check
  answers against source evidence before promoting or rolling back.

[View full size](images/agent-release-journey-dark.svg) ·
[Edit the SVG template](images/agent-release-journey.template.svg)

## Related content

- [Cross-industry flagship agent lineup](flagship-agent-lineup.md)
- [Demo guide](demos.md)
- [Demo script (10 minutes)](demo-script.md)
- [Create and try an agent](agent-creation.md)
- [Private deployment runbook](private-deployment.md)
- [Portable agent bundles](../hosted-agents/README.md#portable-agent-bundles)
- [Product purpose and naming](../PRODUCT.md)
