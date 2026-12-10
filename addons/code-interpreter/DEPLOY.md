# Deploy code interpreter

> [!IMPORTANT]
> **This is an off-by-default draft package, and nothing in it has been enabled
> or run against Azure.** Code interpreter is a built-in Foundry Agent Service
> tool (`kind: "built-in-tool"`), so it creates **no new Azure resources, no
> Terraform changes, no public endpoints, no API keys, and no new RBAC role
> assignments**. Turning it on introduces **OWASP ASI05 (Unexpected code
> execution)** risk and per-session Foundry charges, so a person must review
> [Agent governance](../../docs/governance.md#risk-map) and approve the change
> before enabling it on any hosted agent.

This package defines the opt-in enablement, safety posture, cost disclosure,
acceptance checks, and rollback path for attaching Foundry's built-in
`code_interpreter` tool to a single hosted flagship agent.

**A person approves the saved plan and runs the enablement. An agent never
enables a tool or applies a plan.** An agent can draft the configuration, run
the offline tests, and prepare the change plan below. It can't approve or
deploy.

Fixed guardrails (matching
[Fixed guardrails](../../docs/addon-package-format.md#fixed-guardrails)):

- **Off by default:** `CODE_INTERPRETER_ENABLED` is unset or `false`. When off,
  the hosted agent publishes with zero code-execution tools and opens zero
  sandbox sessions.
- **Private network only (`public_network_access: disabled`, `public_ip: none`):**
  The hosted agent calls Foundry exclusively over the existing private endpoint
  and private DNS. No public endpoint, public IP, or firewall rule is added.
- **Managed identity only (`local_auth: disabled`):** Both deployment and
  runtime authenticate with Microsoft Entra ID (`DefaultAzureCredential`). No
  API keys, shared keys, or admin users are used.
- **Sandboxed execution with no external data egress:** Code runs inside a
  Foundry-managed, network-isolated container with no outbound internet access
  and sees only the input text or synthetic files explicitly supplied in the
  request.

You need:

- The private Foundry project endpoint (`FOUNDRY_PROJECT_ENDPOINT`) and model
  deployment (`FOUNDRY_MODEL_NAME`), reachable only from the private network.
- A target hosted flagship agent prepared with [`bootstrap.md`](bootstrap.md)
  (for example, `finance-contract-control` or `document-intake`).
- Written approval for OWASP ASI05 review, billable Foundry sessions, and
  synthetic data handling.

## Plan

Because `code-interpreter` is a Foundry built-in tool, **no Terraform module is
required and zero Azure infrastructure resources are created or modified**. If
you run a read-only platform `terraform plan` to confirm zero infrastructure
drift before enablement, it must report `No changes`.

Instead of an infrastructure diff, prepare and save the **agent version change
plan** for the single target flagship agent:

1. Confirm `CODE_INTERPRETER_ENABLED` defaults to `false` (unset) in the
   baseline configuration and that invalid values fail closed before contacting
   Azure.
2. Review the exact runtime diff that activates when
   `CODE_INTERPRETER_ENABLED=true`:
   - Attaches only the built-in Foundry `code_interpreter` tool to the target
     agent version.
   - Appends the read-only calculation addendum from
     [`bootstrap.md`](bootstrap.md) without weakening local deterministic
     calculators or human-decision boundaries.
3. Run the offline verification suite without Azure access:

   ```powershell
   python addons/check_addons.py
   python -m unittest discover -s addons -p "test_*.py" -v
   ```

4. Save the reviewed change plan (target agent ID, git commit SHA, diff,
   governance checklist, and cost estimate) for human sign-off. A person reads
   and approves the saved plan before any live enablement runs. Never commit
   saved plans, credentials, or live run transcripts containing real data.

## Cost and diff

Code interpreter adds **no new fixed or idle Azure infrastructure cost**
(`$0/month` when off or unused). When enabled and invoked on a turn, two
variable cost drivers apply on top of the
[deployed budget](../../cost-comparison/scenario.deployed.json):

| Cost driver | When it applies | Notes |
| --- | --- | --- |
| Foundry Code Interpreter sessions | Each sandboxed session an agent opens | Billed per session by Foundry Agent Service. Verify the current unit rate for your Azure region before approving; do not rely on unverified estimates. |
| Additional model tokens | Every turn that invokes `code_interpreter` | Generated Python code, stdout/stderr, tabular outputs, and model retries add prompt and completion tokens. |
| Idle Azure infrastructure | Never (`$0/month`) | Uses the existing private Foundry Agent Service project and hosted agent managed identity; no extra compute, search, or storage SKU is provisioned. |

Summary of what changes when enabled versus off by default:

| Area | Off by default (`CODE_INTERPRETER_ENABLED` unset/`false`) | Opt-in enabled (`CODE_INTERPRETER_ENABLED=true`) |
| --- | --- | --- |
| Azure resources (Terraform) | None (`0` changes) | None (`0` changes) |
| RBAC role assignments | Existing hosted agent identity only | Existing hosted agent identity only (`0` new roles) |
| Network & auth | Private endpoint, `DefaultAzureCredential`, no keys | Private endpoint, `DefaultAzureCredential`, no keys, no outbound internet egress from sandbox |
| Agent tools | Baseline template tools only (no code execution) | Baseline tools plus built-in Foundry `code_interpreter` tool |
| Human decision boundary | `UNSENT DRAFT`, no autonomous approvals or waivers | Unchanged: read-only calculations and table transforms only |

## Approval

A person approves the saved plan. Before you approve, confirm that:

- **ASI05 governance review (`data-handling`):** You reviewed **ASI05
  Unexpected code execution** in
  [Agent governance](../../docs/governance.md#risk-map) and confirmed the target
  agent keeps deterministic local calculators, prompt-injection defenses, and
  human-decision boundaries intact.
- **Cost approval (`billable-calls`):** You checked current Foundry Code
  Interpreter per-session pricing in your target region and approved both
  session charges and extra model tokens for the scoped live verification.
- **Synthetic data only:** All live validation inputs are synthetic sample
  packets (no customer, personal, or health information), and Foundry calls
  keep `store=false` with no external data egress.
- **Rollback readiness:** The prior off-by-default immutable agent version
  stays published so traffic can be routed back immediately.

Record who approved, when, the target flagship agent ID, and the SHA-256 of the
saved change plan on
[#54](https://github.com/michael-rechani/foundry-agent-accelerator/issues/54)
(or the dedicated enablement issue).

## Apply

From the private network only, authenticated with Microsoft Entra ID
(`DefaultAzureCredential`, no keys), after written approval:

1. Follow the
   [hosted-agent deployment walkthrough](../../hosted-agents/README.md#deployment-walkthrough)
   for the single approved flagship agent in a quiet window.
2. Set `CODE_INTERPRETER_ENABLED=true` only for that target deployment session
   (keep it unset everywhere else).
3. Publish a new immutable hosted-agent version while retaining the previous
   off-by-default version for instant rollback.

Do not enable Code Interpreter globally across all agents, and do not add
public network access or key authentication to test it.

## Verify

1. Confirm offline checks pass with zero Azure calls:
   `python addons/check_addons.py` and
   `python -m unittest discover -s addons -p "test_*.py" -v`.
2. Verify disabled-by-default gating: confirm a build with
   `CODE_INTERPRETER_ENABLED` unset or `false` attaches no `code_interpreter`
   tool and opens zero sandbox sessions.
3. With written approval for billable calls, run the live synthetic cases in
   [`acceptance.json`](acceptance.json) against the new version from the
   private network.
4. Inspect metadata-only logs to confirm HTTP 200 completions, no prompt or
   data leakage, and no unexpected external egress attempts.

## Wire the agent

Enabling Code Interpreter is per-agent, flag-gated, and off by default. Follow
[`bootstrap.md`](bootstrap.md) for the exact instruction addendum and flagship
mapping across the
[four core flagship agents](../../docs/flagship-agent-lineup.md#the-four-core-flagship-agents):

- **`finance-contract-control`**: Primary opt-in candidate for multi-line
  invoice/schedule variance verification and tabular reconciliation alongside
  the exact `Decimal` local calculator (`calculate_control_math`).
- **`document-intake`**: Primary opt-in candidate for structured CSV/Markdown
  table transforms and completeness checks that preserve explicit blank
  (`null`) missing fields and source citations.
- **`customer-support-escalation`**: Keep off by default; keep signed UTC SLA
  math on `calculate_sla_elapsed` unless an approved batch-summary workflow
  explicitly requires tabular rollups.
- **`purchasing-order-assistant`**: Keep off by default so Voice Live and
  order-quote checks stay low-latency and `calculate_order_quote` plus
  anti-splitting and competitive-quote rules remain strictly deterministic.

In every case, preserve all
[flagship invariants](../../docs/flagship-agent-lineup.md#what-to-keep-untouched-invariants):
the sandbox never replaces local deterministic calculators, never modifies
external records, never waives quote/anti-splitting rules or approval
thresholds, and keeps every outbound notice labeled `UNSENT DRAFT`.

## Tear down

1. Disable the tool immediately by routing 100% of traffic back to the prior
   immutable agent version (where `CODE_INTERPRETER_ENABLED` is unset/`false`),
   or by publishing a new version with `CODE_INTERPRETER_ENABLED=false`.
2. Confirm 0% of traffic routes to the Code Interpreter version before deleting
   it, following
   [Roll back and recover](../../hosted-agents/README.md#roll-back-and-recover).
3. Verify zero active Code Interpreter sessions remain and remove any temporary
   synthetic test files from Foundry project storage if file inputs were used.
4. No Terraform destroy is needed because this add-on provisions zero Azure
   resources and zero RBAC role assignments. Confirm `terraform plan` shows no
   changes if verifying platform state.
