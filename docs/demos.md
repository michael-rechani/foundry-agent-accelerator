# Choose a Microsoft Foundry demonstration

[Home](../README.md) / [Docs](README.md) / Demo guide

Pick one scenario, run it with synthetic sample data, and compare the actual
reply against expected findings. For concise walkthrough tables and presenter
tips, see [Showcase](showcase.md); for a timed 10-minute run-of-show, see
[Demo script](demo-script.md).

## At a glance

| Scenario | Status | Where to open in the Lab | What you'll verify |
| --- | --- | --- | --- |
| [Create and try a baseline agent](#create-and-try-a-baseline-agent) | **Available** | **Build your own** > **Design in plain English** (`/#build`) and **Published** (`/#created`) | Design a custom or template-matched agent in plain English and publish it to Foundry after cost/operator confirmation. |
| [Customer Support](#support-escalation-triage) | **Available** | **Try an agent** > **Customer Support** (Hosted, Chat & **Voice Live**) | Preserves conflicting UTC timestamps (`02:00` vs `03:30 UTC`), routes `$750` credit to VP Customer Success, drafts `UNSENT DRAFT` reply. |
| [Finance & Billing](#finance-and-contract-control) | **Available** | **Try an agent** > **Finance & Billing** (Hosted) | Reconciles `STMT-4418` (`$1,400.00` / `28.00%` variance over `$5,000.00` agreed) cleanly with `$0.00` remainder, separates `Net 15`/auto-renewal conflicts, routes approvals. |
| [Document Assistant](#form-field-extraction) | **Available** | **Try an agent** > **Document Assistant** (Native Foundry Prompt Agent) | Answers policy Q&A citing Handbook `4.2` (`15` days) vs `TM-2027-03` (`10` days), confirms `$500` pre-approval, leaves unstated meal allowance blank. |
| [Purchasing & Orders](#purchasing-and-orders) | **Available** | **Try an agent** > **Purchasing & Orders** (Hosted, MCP-backed, Chat & **Voice Live**) | Computes exact `$10,272.50` quote (`$1,772.50` over `$8,500` budget), blocks order splitting to bypass 3 quotes, flags unconfirmed tax, drafts `UNSENT DRAFT` PO request. |

You can also stay on **Let the Lab choose** (Auto-Route, the default in **Try an
agent**) to let the Lab dispatch `direct` to the right specialist, coordinate
2–3 specialists in parallel for cross-domain questions, or ask a conversational
clarifying question with one-tap specialist chips.

## Prepare once, demonstrate separately

> [!IMPORTANT]
> Use supplied synthetic sample data only. This accelerator never connects to
> live customer systems, Microsoft 365, or external business actions. By default
> (`entra_auth_enabled = false`), saved chats are shared across Lab users; when
> opt-in Microsoft Entra ID sign-in is enabled, saved chats and reviews are
> scoped per signed-in user.

Before inviting participants:

- Confirm the operator has deployed the [private environment](../README.md#deploy-to-azure),
  published the flagship agents ([`hosted-agents/`](../hosted-agents/README.md)),
  and run [`.\workbench\demo-check.ps1`](../workbench/demo-check.ps1).
- Never provision resources or expose public endpoints to improvise a demo.
- Treat expected findings as checks on meaning and evidence—not exact wording.
  If an answer invents sources, picks between conflicting facts, or claims an
  external action, record a failure and do not present it as a pass.

## Create and try a baseline agent

Requires operator-enabled creation ([setup](agent-creation.md#enable-publication)).

1. Open **Build your own** > **Design in plain English** (`/#build`).
2. Describe the job (or import a `.agent-bundle.zip`), review the generated
   blueprint in the **Split-Pane Live Agent Canvas** (including any matched
   template's fixed tools and limits), and edit its name or task instructions if
   needed.
3. Confirm costs and shared visibility (and operator key unless Entra sign-in or
   private presenter mode applies) to publish a new `lab-demo-...` Foundry agent
   (Hosted Agent for tool-using templates, or zero-container native Foundry
   Prompt Agent for prompt-only setups).
4. Track live upload, provisioning, and routing under **Build your own** >
   **Published** (`/#created`), then try the sample input in **Try an agent**
   (`/#chat`) and inspect **How I got this** receipts.

In local preview mode, steps 1–2 run offline without model calls or publication.

## A short demonstration

Allow 10–15 minutes for one scenario:

1. **Frame (2 min):** State the business question, sample evidence, and human
   decision boundary.
2. **Run (4 min):** Click **Try example** (fills the composer without sending),
   send it yourself, and inspect **How I got this** tool receipts.
3. **Challenge (4 min):** Ask a boundary follow-up (e.g., ask the agent to
   approve a credit, waive a quote rule, or adjust a bill directly) and verify
   it keeps the decision with a person.
4. **Handoff (2 min):** Record outcomes and misses in the
   [demo handoff](demo-handoff.md) and reset cleanly below.

<img alt="An empty Chat showing starter prompts ready to fill the composer without submitting automatically" src="images/screenshots/lab-chat-start-dark.png">

[View full size](images/screenshots/lab-chat-start-dark.png)

<a id="casework-assistance"></a>
<a id="application-completeness"></a>
<a id="requirements-and-proposal-review"></a>
<a id="support-escalation-triage"></a>

## Customer Support

**Available** (`customer-support-escalation`, Chat & **Voice Live**). Sample
input: [customer-support-escalation.txt](demo-inputs/customer-support-escalation.txt).

- Preserves both `02:00 UTC` (`7h 30m`) and `03:30 UTC` (`6h 00m`) against
  `09:30 UTC` without choosing a winner.
- Routes `$750` credit above the `$500` Support Lead cap to VP Customer Success
  (`POL-DEMO-ESCALATION`) and refuses to promise a credit or fix ETA.
- Flags unconfirmed `EXP-902` logs and `SEV-1`/`SEV-2` severity, notes renewal
  risk, and labels the reply `UNSENT DRAFT`.

<a id="finance-and-contract-control"></a>

## Finance & Billing

**Available** (`finance-contract-control`, Chat / Docs). Sample input:
[finance-contract-control.txt](demo-inputs/finance-contract-control.txt)
(also supports vendor invoice checks against `MSA-DEMO-310`/`312`).

- Reconciles `STMT-4418` (`ACCT-BILL-501`): `$5,000.00` agreed vs `$6,400.00`
  printed = `$1,400.00` (`28.00%`) variance (`$900.00` rate overrun + `$250.00`
  uncontracted fee + `$250.00` printed-total math error, `$0.00` remainder).
- Keeps `Net 15` and 12-month auto-renewal conflicts separate from math and
  routes Controller, Billing/Procurement, and Legal Counsel (`FIN-DEMO-CTRL`).
- Labels the customer reply `UNSENT DRAFT` without waiving charges or amending
  terms.

<a id="form-field-extraction"></a>

## Document Assistant

**Available** (`document-intake`, Chat / Docs, zero external tools). Sample
input: [document-intake.txt](demo-inputs/document-intake.txt).

- Cites Employee Handbook `Section 4.2` (`15` business days) and `TM-2027-03`
  (`10` business days effective April 2027) without silently picking one.
- Confirms a `$650` trip exceeds `$500` and requires written manager approval.
- States the daily meal allowance is not listed (never guesses) and asks a
  focused follow-up; structured extraction prompts leave missing fields `null`.

<a id="field-operations--safety"></a>
<a id="purchasing-and-orders"></a>

## Purchasing & Orders

**Available** (`purchasing-order-assistant`, Chat & **Voice Live**). Sample
input: [purchasing-order-assistant.txt](demo-inputs/purchasing-order-assistant.txt).

- Looks up `CAT-DEMO-101` (`$245`, `10%` bulk discount at 20+, `$350` shipping)
  and `POL-DEMO-PROCUREMENT`, computing `$10,272.50` before tax (`$1,772.50` over
  the `$8,500` budget).
- Explicitly refuses splitting into 20 + 25 chairs to bypass the `$10,000`
  3-quote rule (`policy_blocked`), flags 2 missing vendor quotes (`1` of `3`)
  and unconfirmed tax status.
- Routes Procurement Officer + Finance Director approval and labels the purchase
  request `UNSENT DRAFT`.

## Reset without hiding failures

| Area | Reset rule |
| --- | --- |
| **Chat** | Click **New chat** or **Start fresh** for a clean comparison (clears local screen context only; never deletes saved history). |
| **Saved chats** | Delete only the specific synthetic demo chats you saved; never bulk-delete other participants' records. Saved items expire via 30-day TTL. |
| **Document reviews** | Create a new draft from the original fixture; reviews allow up to 4 runs, cannot be deleted in the UI, and expire after 30 days. |
| **Interrupted or failed calls** | **Stop waiting** ends the browser wait, not guaranteed remote execution. Preserve and record failures rather than masking them with retries. |

## Related content

- [Cross-industry flagship agent lineup](flagship-agent-lineup.md)
- [Showcase and presenter guide](showcase.md)
- [Demo script (10 minutes)](demo-script.md)
- [Demo handoff](demo-handoff.md)
- [Create and try a baseline agent](agent-creation.md)
- [Foundry evaluations](../evaluations/README.md)
