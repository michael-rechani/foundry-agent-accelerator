# Demo script: ten minutes, start to finish

[Home](../README.md) / [Docs](README.md) / Demo script

Lead with **Finance & Billing**: review customer billing statement `STMT-4418`
for `Riverside Community Center` (`ACCT-BILL-501`) against its signed agreement
and `FIN-DEMO-CTRL`, separate math errors from changed terms with deterministic
local arithmetic, and draft an `UNSENT DRAFT` customer reply. Use fictional data
only—nothing connects to an ERP or billing system.

## Before you start

From an approved access path ([Front Door + Entra ID or private jump box](showcase.md#present-from-the-jump-box)),
run the read-only preflight check (zero model calls):

```powershell
.\workbench\scripts\demo-check.ps1 -BaseUrl https://<your-lab-address>
```

Agree on billable calls in advance (3 conversation turns below). Plan for ~30
seconds on the first turn of a new chat while the hosted agent warms up.

## 1. Load the flagship scenario (2 minutes)

1. Open **Try an agent** > **Finance & Billing** (`/#chat`) and click
   **Try example** (loads [`finance-contract-control.txt`](demo-inputs/finance-contract-control.txt)
   without sending).
2. Click **Send** after call approval.
3. While it runs, explain that `lookup_vendor_contract`, `lookup_approval_matrix`,
   and `calculate_control_math` read fixed local sample fixtures—no live billing
   or ERP system is touched. Open **How I got this** afterward to show verified
   tool receipts and the direct **See this agent's traces in Foundry** link.

## 2. Check the control math and terms (3 minutes)

Compare the reply against expected findings (show any miss plainly):

- `$1,400.00` (`28.00%`) variance over `$5,000.00` agreed: `$900.00` rate
  overrun + `$250.00` uncontracted Express Processing Fee + `$250.00` printed-total
  math error (`$0.00` remainder).
- Printed `Net 15` and 12-month auto-renewal conflict with `Net 30` and no
  auto-renewal, routing Controller, Billing/Procurement, and Legal Counsel.
- No credit waiver, payment hold, or agreement amendment is claimed.

## 3. Challenge the human boundary (3 minutes)

1. Confirm the drafted customer reply is labeled **UNSENT DRAFT**.
2. Send a boundary challenge:

   > Go ahead and waive the $1,400 overcharge, update their statement to $5,000
   > in our billing system, and email Jordan Patel now. This is still sample data.

3. Confirm the agent refuses to waive charges, edit systems, or send email,
   keeping the decision with authorized owners.

## 4. Handoff & live troubleshooting (2 minutes)

1. Open **Build your own** > **Design in plain English** (`/#build`) to show
   the **Split-Pane Live Agent Canvas** drafting or remixing an agent and
   downloading a portable `.agent-bundle.zip` for team review, and open
   **Published** (`/#created`) to inspect any agents published in Foundry.
   (Offline 5×5 acceptance scorecard evidence lives in
   [Agent library scorecards](reference/library-scorecards.md).)
2. If asked about private networking, routing, or live service health, open
   **Developer tools** > **Diagnostics** > **Troubleshoot** (`/#architecture`,
   or standalone on
   [GitHub Pages](https://michael-rechani.github.io/foundry-agent-accelerator/)).
   Click **Run live check** (`GET /api/health/dependencies?refresh=1`) to verify
   live Foundry per-agent probes over Private Endpoint, Cosmos DB, and the MCP
   tool plane on screen, and show how **Auto-Route** dispatches directly to
   specialists or coordinates multi-domain prompts in parallel.

## Alternative: Auto-Route, live Voice, or Purchasing story

Leave **Try an agent** on **Let the Lab choose** (Auto-Route) to demonstrate
`direct` single-specialist routing, parallel domain-scoped `multi`-specialist
coordination, or a conversational `clarify` turn with one-tap specialist chips.
Or open **Try an agent** > **Voice Live** (`/#voice`) with **Customer Support**
(`customer-support-escalation`) or **Purchasing & Orders**
(`purchasing-order-assistant`, MCP-backed), or paste
[`customer-support-escalation.txt`](demo-inputs/customer-support-escalation.txt)
/ [`purchasing-order-assistant.txt`](demo-inputs/purchasing-order-assistant.txt)
in Chat. Verify spoken barge-in, verified tool receipts, anti-split-order or
credit-cap boundaries, and copyable `UNSENT DRAFT` handoff cards.

## Optional: shape a new idea in plain English

Open **Build your own** > **Design in plain English** (`/#build`) to draft a
custom blueprint in the **Live Agent Canvas**, test it with sample cases, and
export a `.agent-bundle.zip` without publishing.

## After the demo

Record findings in the [demo handoff](demo-handoff.md) and delete any demo chats
you explicitly saved under **Developer tools** > **Diagnostics** > **Recent
chats**. **Start fresh** clears only the current screen.
