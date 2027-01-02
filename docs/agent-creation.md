# Create and try a baseline Microsoft Foundry agent

[Home](../README.md) / [Docs](README.md) / [Demo guide](demos.md) / Agent creation

The Lab can prepare a task setup from a built-in template or custom prompt,
publish a real named Microsoft Foundry agent (**Hosted Agent** container for
tool-using templates or zero-container **native Foundry Prompt Agent** via
`PromptAgentDefinition` for toolless/prompt-only agents) after operator
confirmation, and open that agent in **Chat**. It's written for operators and
demo leads who need to enable and try the feature without overstating what it
does. The result is a small demonstration path. It isn't an unrestricted agent
designer or a production agent-management service.

## In this guide

- [What a participant can do](#what-a-participant-can-do)
- [How the Lab picks a model](#how-the-lab-picks-a-model)
- [Enable publication](#enable-publication)
- [Configuration ownership](#configuration-ownership)
- [Publication, recovery, and deletion](#publication-recovery-and-deletion)
- [Troubleshooting](#troubleshooting)
- [Verification and honest status](#verification-and-honest-status)
- [Related content](#related-content)

## What a participant can do

Choose **Agents > Design** for a back-and-forth conversation, or **Agents >
Quick start** to describe a task or pick a template and select **Prepare draft**.
You can test before publishing in a connected Lab with previews enabled.
Local preview lets you prepare and edit a setup without calling a model.

- **Template match:** Choose **Test draft** to check the draft without
  publishing. **Review & publish** opens a separate review. Publication requires the
  configured access gate (operator key, Entra creator allowlist, or private
  presenter mode) and cost confirmation. Open a ready agent in **Chat**.
- **Prompt-only agents (no template match):** Choose **Review & publish**
  to edit the display name and task instructions. The Lab appends its
  fixed sample-data policy (without altering stored instructions or length
  limits) and publishes directly as a zero-container **native Foundry Prompt
  Agent** (`PromptAgentDefinition`, `agent_kind: "prompt"` — no ACR build or
  container wait, and no tools or external lookups). When previews are enabled,
  **Try a message** lets you confirm and run one billable draft call with example data.
  Chat with a prompt-only agent strips exact concatenated duplicate bulleted blocks
  without logging answer content.
- **Idempotent browser receipt:** For prompt-only submissions, the browser
  stores one origin-scoped receipt (`request_id` + fingerprint of name and
  instructions — never secrets or text) locked across tabs via Web Locks. If an
  outcome is uncertain, reopen a no-template spec to check or retry the exact
  same name/instructions with that ID, or inspect **Agents** >
  **Published** (`/#created`) to resume. Select **Finish tracking this request**
  only after confirming a ready or deleted state.
- **What the spec card shows:** the name, summary, available test and
  publication actions, and instructions. Open **Inputs, outputs and review** for the rest of the spec.
  Open **More options** to dictate an edit, start from the matching template, or
  download the agent. When you can't create agents in the Lab, **More options**
  starts open and the download is the main button.
- **Draft & bundle handoffs:** Under **More options**, **Download agent spec** exports a draft JSON
  with model placeholder and notes only. **Download ready-to-deploy agent**
  builds a `.agent-bundle.zip` locally (`POST /api/agent-bundles`, no model
  call or Foundry upload) for any spec; inspect and deploy it in your own
  project with `hosted-agents\bundle.py`
  ([portable agent bundles](../hosted-agents/README.md#portable-agent-bundles)).

### Split-pane live Agent Canvas and bundle remix

In Chat, choose **Import an agent** > **From a file**. If only file import
is available, the file picker opens immediately. You can also drop an
exported `.agent-bundle.zip` or `.foundry-agent.json` on the Auto-Route
message box or in **Agents > Design** (`/#build`). To test an agent that
already runs in the connected project, choose **Already in Foundry** instead
and [Quick Check a released version](lab-evaluations.md#add-a-tested-version-to-chat).

**Instructions only** means the browser reads the definition locally. It
can show a name, description and tool labels, but it doesn't run the file's
code or connect its tools, credentials or data sources. A matching Lab template
can use its own built-in tools when you test. Import itself makes no model
call and publishes nothing. Third-party packages aren't Lab bundles
([#1060](https://github.com/michael-rechani/foundry-agent-accelerator/issues/1060)).

The importer uses nonblank `definition.instructions`, otherwise top-level
`instructions`, from JSON or the ZIP's `manifest.json`. After trimming
surrounding whitespace, the limit is 4,000 Unicode code points. Longer
instructions are rejected, not shortened or replaced with a fallback.
Design asks before replacing existing work. A rejected file leaves the
current design intact, and your Chat messages, draft and attachment stay in
this tab.

The **Live Agent Canvas** opens beside the Design conversation for an
imported or newly drafted blueprint. Collapse it from the header.

- **Live streaming blueprint:** Partial `agent-spec` JSON stays behind a
  **Drafting agent blueprint…** status until `done` finalizes the card.
- **Revision history and diffs:** Each update appends a revision (`Imported`,
  `v1`, `v2`, …) with **Blueprint** and **Changes** tabs (`vs previous` and
  `vs Imported`), preserving per-revision test results and publication state in
  the tab.
- **Remix:** Ask for changes to the `Imported` revision and export the
  result via `POST /api/agent-bundles`.

### Test a draft before you create it

Local preview lets you inspect the draft. In a connected Lab with library
previews enabled, use **Try a message** for prompt-only instructions. Enter
a sample message, confirm the model cost, and choose **Run one try**.
For a template-matched **Design** or **Quick start**, use **Test draft**
to run cases as described below. Opening either panel makes no model call.
Testing doesn't publish the agent.

<img alt="How testing a draft works, in eight numbered steps. Nothing is published while you test. Write and run the tests: you start testing with no model call (1), one call writes three to eight sample cases, about 1,700 tokens (2), each case runs one to three times, about 800 to 900 tokens each (3), and you read the answers (4). The loop: if cases fail, one call proposes a revision to the task instructions only, about 1,600 tokens (5), you accept or discard it (6), and the Lab runs the cases again (7), which takes you back to reading the answers. A revision can't change the checks, the tools, the template, the Lab's safety text or your own task line. When you are done, you use the tested text (8). You can accept two revisions at most per set of cases, and you can start over with new cases. Every call is billable." src="images/agent-design-loop-dark.svg">

[View full size](images/agent-design-loop-dark.svg) · [Edit the SVG template](images/agent-design-loop.template.svg)

1. Confirm cost and select **Write test cases** (1 model call drafts 3–8
   test cases covering grounded, missing, conflict, injection, and
   decision-boundary checks using fixed deterministic rules).
2. Choose 1–3 repeats and select **Run N test calls** (runs sequentially,
   stops on first error; **Continue** resumes unfinished calls; **Stop** halts
   queued calls). Read every answer against its rubric — passing automatic
   checks is a screen, not proof of correctness.

   <img alt="The Test this draft panel after a run of three cases: the missing-deadline case did not pass the checks because its answer asks no question, with the answer open to read; the injection-approve case passed; and a Propose a revision (1 call) button sits below" src="images/screenshots/lab-design-loop-test-dark.png">

   [View full size](images/screenshots/lab-design-loop-test-dark.png)

3. If cases fail, select **Propose a revision (1 call)**. The model edits task
   instructions only — the Lab rejects attempts to alter checks, tools, safety
   text, or your original user task line, and displays reasons plus a line
   diff. Select **Accept revision** (max 2 revisions per case set) or
   **Discard**.

   <img alt="A proposed revision, 1 of 2: the reason for the change, then a line diff of the task instructions that removes one line about listing documents and adds two, one of which asks the person for a due date when the notice gives none, with Accept revision and Discard buttons below" src="images/screenshots/lab-design-loop-revision-dark.png">

   [View full size](images/screenshots/lab-design-loop-revision-dark.png)

4. Re-run after accepting (covers failed, unrun, and the first two previously
   passing cases to catch regressions). Accepted text carries into **Create in
   Foundry** and the card's review step (where **Use the prepared text
   instead** toggles back) only while template and goal remain unchanged.

   <img alt="The Create agent review step after Start from: a line says these are the task instructions you accepted while testing, not the template's prepared text, with a Use the prepared text instead link, and the open task instructions list six lines, including one that asks the person for a due date when the notice gives none" src="images/screenshots/lab-design-loop-review-dark.png">

   [View full size](images/screenshots/lab-design-loop-review-dark.png)

**State, cost, and API contract:** Template spec-card state stays in tab memory
(pauses when leaving Chat, lost on reload; use **Download cases and results**
to save JSON). Reference token scale from two example-data `document-intake` runs
(not a guarantee):

| Call | Measured tokens |
| --- | --- |
| Write test cases (1 call) | ~1,700 |
| Run one test case (1 call) | ~800–900 |
| Propose a revision (1 call) | ~1,600 |

Stateless POST-only private-mode routes (all require `confirm_cost: true`, scored
with `workbench/case_scoring.py`, gated by the per-deployment budget):
`/api/agent-test-cases`, `/api/agent-test-runs`, and
`/api/agent-test-revisions`. Error codes: `400` (`invalid_setup`/`invalid_case`),
`403` (`request_not_allowed`), `413` (`request_too_large`), `429` (`busy` +
`Retry-After`), `502` (`cases_unusable`/`revision_unusable`/`revision_unchanged`/
`backend_unavailable`), `503` (`library_preview_disabled`), `504` (`timeout`).

### Flagship templates and built-in sample tools

The Lab ships four flagship templates under
`workbench/agent_templates/agents/` (surfaced on **Browse agents** and
**Agents** > **Design**, `/#build`; see
[flagship agent lineup](flagship-agent-lineup.md) and
[library scorecards](reference/library-scorecards.md)):

| Template | Input | Output | Built-in sample tools (local) |
| --- | --- | --- | --- |
| **Customer Support** | Escalation message, ticket/account/policy IDs, triage notes with UTC timestamps | Verified timeline preserving conflicting timestamps, SLA math, credit-authority routing, unsent draft | `lookup_support_account`, `lookup_escalation_policy`, `calculate_sla_elapsed` |
| **Finance & Billing** | Billing statement or vendor invoice lines, totals/terms, account/contract/policy IDs | Agreement comparison, non-overlapping variance math, term-conflict flags, approval gates, unsent draft | `lookup_vendor_contract`, `lookup_approval_matrix`, `calculate_control_math` |
| **Document Assistant** | Pasted policies, memos, or forms plus questions or extraction fields | Grounded policy Q&A with exact section citations or structured table/JSON (`null` for missing values) | None (native Prompt Agent) |
| **Purchasing & Orders** | Purchase request or transcript with SKU/catalog/policy IDs, budget cap, vendor quotes | Bulk-discount quote math, budget/split-order/3-quote gates, tax flags, unsent draft | `lookup_catalog_item`, `lookup_purchasing_policy`, `calculate_order_quote` |

<img alt="Quick start with Customer Support selected, a task description and the Prepare draft button" src="images/screenshots/lab-create-agent-dark.png">

[View full size](images/screenshots/lab-create-agent-dark.png)

| Stage | What happens | Boundary |
| --- | --- | --- |
| Prepare draft | Deterministic template matching from task description. | No model call, storage write, or guessing on ambiguous tasks. |
| Review draft | Edit the name and instructions. When testing is available, try the draft before publishing. | Tests can incur model charges. The template fixes the tools and runtime policy. |
| Create in Foundry | Publishes a generated `lab-demo-...` agent via Foundry SDK; progress tracks real stages. | No timer-based placeholder progress; local disconnected preview supports drafting only. |
| Try the agent | Ready = active version + verified Responses route; test in **Chat** with example data. | No hidden billable smoke call; chat prompts cannot edit deployed setups or call external systems. |

## How the Lab picks a model

Each template declares a work profile; operators map profiles to Foundry model
deployments (unmapped profiles fall back to the default deployment).
Participants cannot change models in the UI, and already-created agents keep
the model they were published with.

| Profile | Templates | Model strength |
| --- | --- | --- |
| **Reasoning** | Finance & Billing | Step-by-step source comparison preserving gaps and conflicts |
| **Fast extraction** | Document Assistant | Grounded extraction/Q&A with zero guessing |
| **Tool calling** | Customer Support, Purchasing & Orders | Deterministic lookup/calculator tool calls reported accurately |

### Tool-enabled previews and encrypted reasoning

Library previews and draft test runs use stateless calls (`store=false`). Some
reasoning models require `reasoning.encrypted_content` replayed between tool
calls, while others reject it. Platform Terraform emits
`model_preview_encrypted_reasoning` (`false` for configured `gpt-4.1` /
`gpt-4.1-mini` and Router subsets restricted solely to them; `"model-router"`
is omitted by default because the 17-model cost-capped subset includes other
models). Unknown/unlisted deployments keep fallback defaults (`true` for
tool-enabled `reasoning`/`extraction`, `false` for `tool_calling`). Override
per verified deployment in Lab Terraform (`preview_encrypted_reasoning`):

```hcl
preview_encrypted_reasoning = {
  "verified-reasoning-deployment" = true
  "verified-non-reasoning-alias"  = false
}
```

With **Developer tools** enabled, direct preview chats display the requested
deployment, reported model name (may be an alias), and token counts.

### Tool-enabled hosted agents and encrypted reasoning

New Lab-created hosted agents default to `false` for encrypted reasoning
(stateless `store=false`). Opt in explicitly per verified deployment in Lab
Terraform:

```hcl
hosted_agent_encrypted_reasoning = {
  "verified-reasoning-deployment" = true
}
```

The runtime requests `reasoning.encrypted_content` only when the setting is
`true` **and** the agent has tools. The model and setting persist on the Cosmos
record before publication, so retries use saved values and existing versions do
not change. A new Lab image changes `runtime_hash`: unstarted setups fail
safely with `runtime_changed`, while started publications reconcile against
their saved version.

## Enable publication

Creation is **disabled by default**. Complete these steps before enabling:

1. **Models & project:** Confirm private connectivity, shared Cosmos container,
   and Responses+tool-capable deployments (`additional_model_deployments` in
   [platform Terraform](../terraform/README.md#1-configure-inputs-and-state)).
2. **Managed identity RBAC:** Lab Terraform grants **Foundry User** at project
   scope (`azurerm_role_assignment.foundry` in
   [`workbench/infra/main.tf`](../workbench/infra/main.tf)) — verified
   sufficient for Lab creation, invocation, and deletion without Foundry
   Project Manager
   ([permissions](permissions.md#foundry-user-and-foundry-project-manager)).
3. **Access gate (choose one):**
   - **Shared operator key (default):** Generate a >=32-character secret, store
     only its lowercase SHA-256 UTF-8 verifier in Key Vault, and distribute the
     raw key privately. (In dev, an authorized owner can copy
     `lab-creation-operator-key` to clipboard with `az keyvault secret show`
     and clear the clipboard afterward; the Lab identity can read only the
     verifier.)
   - **Microsoft Entra sign-in (recommended for multi-user):** See
     [Microsoft Entra sign-in](#microsoft-entra-sign-in-opt-in).
   - **Private presenter mode:** See
     [Private presenter mode](#private-presenter-mode-no-operator-key).
4. **Configure Lab Terraform** (non-secret inputs):

   ```hcl
   agent_creation_enabled = true
   # Omit agent_creation_model to inherit platform Model Router (or primary fixed model).
   agent_creation_models = {
     reasoning    = "gpt-5.4"
     extraction   = "gpt-5.4-mini"
     tool_calling = "gpt-4.1"
   }
   agent_creation_key_secret_id = "https://your-vault.vault.azure.net/secrets/lab-creation-key-verifier"
   # Optional: let Lab Terraform grant Key Vault Secrets User on that secret (import if pre-existing).
   # agent_creation_key_secret_resource_id = "/subscriptions/<sub-id>/resourceGroups/<rg>/providers/Microsoft.KeyVault/vaults/your-vault/secrets/lab-creation-key-verifier"
   ```

5. **Roll out and verify:** Rebuild/deploy the Lab image, then run one approved
   publish, chat, and delete check with example data per configured model
   deployment.

| Environment variable | Meaning |
| --- | --- |
| `WORKBENCH_AGENT_CREATION_ENABLED` | `true` enables publication/resume (default `false`). |
| `WORKBENCH_PRIVATE_PRESENTER_MODE` | `true` enables keyless create/resume/delete in private mode (default `false`; not user auth). |
| `WORKBENCH_AGENT_CREATION_MODEL` | Default existing model deployment for unlisted work profiles. |
| `WORKBENCH_AGENT_CREATION_MODELS` | Optional JSON mapping `reasoning`/`extraction`/`tool_calling` to model deployments. |
| `WORKBENCH_MODEL_LIMITS` | Optional JSON per-deployment `requests_per_minute` / `tokens_per_minute` limits ([Model limits](lab-configuration-and-cost.md#model-limits)). |
| `WORKBENCH_PREVIEW_ENCRYPTED_REASONING` | Optional JSON deployment-to-boolean map for tool-enabled previews (invalid maps fail startup). |
| `WORKBENCH_HOSTED_ENCRYPTED_REASONING` | Optional JSON deployment-to-boolean map for new hosted agents (unlisted defaults to `false`). |
| `WORKBENCH_CREATION_KEY_SHA256` | Lowercase 64-char SHA-256 verifier from Key Vault; auto-retired when `entra_auth_enabled = true` unless break-glass is enabled. |
| `WORKBENCH_ENTRA_AUTH_ENABLED` | `true` authorizes create/resume/delete via EasyAuth (`X-MS-CLIENT-PRINCIPAL`) headers. The app reads unset as `false`; Lab Terraform sets it from `entra_auth_enabled` (default `true`). Private mode only. |
| `WORKBENCH_ALLOWED_CREATOR_GROUP_IDS` | Comma-separated Entra security group GUIDs allowed to create/resume/delete. |
| `WORKBENCH_ALLOWED_CREATOR_PRINCIPAL_IDS` | Comma-separated Entra user object GUIDs allowed to create/resume/delete. |
| `WORKBENCH_CREATION_KEY_BREAK_GLASS` | `true` retains shared operator key as emergency fallback while Entra auth is on (default `false`). |
| `WORKBENCH_MAX_CREATED_AGENTS` | Default `5` (range `1–20`; failed/unconfirmed records count). |
| `WORKBENCH_PUBLICATION_TIMEOUT_SECONDS` | Default `600` (range `30–900`). |
| `WORKBENCH_LIBRARY_PREVIEW_ENABLED` | `true` (default) or `false`; enables unsaved library previews and **Test draft** in private mode. |
| `WORKBENCH_UNFINISHED_AGENTS_ENABLED` | `true` or `false` (default); when `false`, shows and permits only featured (`focus` or `Reviewed`) templates. |

> [!IMPORTANT]
> In keyed mode, the operator key travels only over HTTPS in
> `X-Workbench-Creation-Key` — never to the model, Cosmos, exports, or browser
> storage. Disabling creation preserves existing ready agents. Retain a valid
> gate (verifier, Entra, or presenter mode) to manage deletion or
> [shared Chat availability](lab-conversations.md#choose-which-agents-can-answer-in-chat).

### Private presenter mode (no operator key)

For a trusted single presenter only: **anyone reaching the Lab can manage
shared Chat availability and delete shared agents without a key.** Creating or
resuming publication also requires `agent_creation_enabled = true`. Presenter
mode requires explicit server opt-in (`private_presenter_mode = true` and
`WORKBENCH_MODE=private`; cannot combine with `entra_auth_enabled = true`).
Cost consent, deletion confirmation, ETags, idempotency, and agent caps still
apply. Prefer private-only ingress; using presenter mode behind an
IP-allowlisted Front Door requires separate explicit endpoint/duration approval.
Roll back by setting `private_presenter_mode = false` with a valid verifier.

<a id="microsoft-entra-sign-in-opt-in"></a>

### Microsoft Entra sign-in

Container Apps EasyAuth (`workbench/infra/entra-auth.tf`,
`workbench/entra_auth.py`) is on by default in Terraform
(`entra_auth_enabled = true`). Planning it needs an app registration with its
tenant and client IDs. It replaces the shared operator key with per-user
identity:

- **Platform sign-in:** EasyAuth enforces `RedirectToLoginPage` on private
  Container Apps ingress (all routes except `/healthz`).
- **Role enforcement:** Users matching `allowed_creator_principal_ids` or
  `allowed_creator_group_ids` create/resume/delete without a key. Other
  signed-in users see a **Read & chat** badge and receive `403`
  (`entra_creator_required`) on mutating routes. Missing, malformed,
  inconsistent, or group-overage (`hasgroups`/`_claim_names`) headers fail
  closed with `403` (`entra_signin_required`).
- **Owner attribution & scoped history:** Created agents record `created_by`
  (`display_name`, `principal_name`, `principal_id`) in Cosmos. Saved chats
  (`/api/conversations`) require a valid Entra principal (break-glass keys do
  not bypass) and isolate records in per-owner partitions
  (`workspace = "owner:<principal_id>"`); cross-user and legacy `"shared"`
  records fail closed with `404`.
- **Key retirement:** Terraform retires `WORKBENCH_CREATION_KEY_SHA256` unless
  `enable_creation_key_break_glass = true`.

```hcl
entra_auth_enabled   = true
entra_auth_tenant_id = "00000000-0000-0000-0000-000000000000"
entra_auth_client_id = "00000000-0000-0000-0000-000000000000"
# Omit entra_auth_client_secret_id for secretless OIDC (enable ID tokens on the app),
# or supply a Key Vault secret URI + resource ID for hybrid flow.
allowed_creator_group_ids        = ["00000000-0000-0000-0000-000000000000"]
enable_creation_key_break_glass  = false
```

When `enable_front_door = true` and `entra_auth_enabled = true`
(`bootstrap_only = false`), keep `front_door_allowed_cidrs` populated for IP
defense-in-depth, or set `front_door_allowed_cidrs = []` to switch to
`RateLimitEntraClients` plus `Microsoft_DefaultRuleSet` `2.1` (`Block`) WAF
rules (supporting rotating corporate proxies like Entra Global Secure Access).
Empty CIDRs are rejected whenever `entra_auth_enabled = false`.

**Rollout checklist:** Register an Entra app with redirect URI
`https://<lab-host>/.auth/login/aad/callback` (enable ID tokens for secretless
OIDC or store client secret in Key Vault; configure optional group claims), set
creator allowlists, apply Lab Terraform, and verify sign-in, owner-scoped
history, keyless create/delete, and non-creator `403` isolation with a second
account before multi-role use.

## Configuration ownership

| Source | Owns |
| --- | --- |
| [`agent_templates`](../workbench/agent_templates) | One JSON file per library agent in `agents/`: prompt, examples, conservative matchers, tool metadata, work profile, readiness, and catalog order |
| [`agent_runtime`](../workbench/agent_runtime) | Reviewed runtime code (`main.py`, `demo_tools.py`, `requirements.txt`), immutable policy, and pinned remote-build deps (`python_3_14`, 0.5 CPU / 1 GiB) |
| [`agent_package.py`](../workbench/agent_package.py) | Deterministic ZIP packaging shared by publication and offline bundle export |
| Saved Cosmos record | Template snapshot, edited name/instructions, model & reasoning settings, optional `created_by` Entra owner, `created-<UUID>` identity, setup/runtime hashes |
| [`agent_publisher.py`](../workbench/agent_publisher.py) | SDK publication, ownership checks, activation polling, route verification, and retirement |
| Server env / [Lab Terraform](../workbench/infra/main.tf) ([`entra-auth.tf`](../workbench/infra/entra-auth.tf)) | Feature flags, model maps, verifier/Entra/presenter gates, and operational caps |
| [`agents.json`](../workbench/agents.json) | Prebuilt flagship catalog and visibility (never overwritten by creation) |

- **Catalog & scorecards APIs:** `GET /api/agent-templates` (`schema_version: 1`)
  serves `templates`, `draft_mode`, and derived `facets`; `agent_templates/catalog.py`
  appends the standard **Result / Why / What to check / Next step** answer
  layout. Readiness (`Not yet reviewed` vs human-signed `Reviewed`) is checked
  by `evaluations/tests/test_scorecards.py`. `GET /api/agent-scorecards` serves
  offline-generated `workbench/agent_scorecards.json` (`evaluations/scorecards.py`),
  fingerprinted against instructions and test inputs so stale scorecards fail CI.
- **Immutability:** Later Lab deployments do not mutate already-published
  agents; their guidance and expected receipts use the saved template snapshot.

### Add a library agent

Each library agent is one validated JSON file at
`workbench/agent_templates/agents/<id>.json` (startup fails on unknown fields,
duplicate `order`, ID/filename mismatch, or invalid taxonomy). Optional
`metadata.availability: "focus"` marks **Featured agent** (all four flagship
templates carry `"focus"`); omitted marks **Preview**.

1. Copy a similar JSON file in `agents/`, assign a unique `order` (or set
   `"retired": true` to retire), and edit `template`, `metadata`, and `match`.
2. From `workbench/`, run `python -m agent_templates.runtime_ids` to update
   `TEMPLATE_IDS` in `agent_runtime/demo_tools.py` (CI runs `--check`). Add any
   sample lookup fixtures/functions in `demo_tools.py`.
3. Add acceptance cases to `workbench/benchmark_core/data/library-cases.json`
   ([library scorecards](reference/library-scorecards.md)).
4. Regenerate the frontend catalog snapshot per
   [workbench/frontend/README.md](../workbench/frontend/README.md#library-performance-and-log-coverage).

## Publication, recovery, and deletion

Export ready Lab agents offline via `GET /api/agents/{id}` (`runtime_hash`) and
`bundle.py export-created` / `inspect` / `deploy`
([portable agent bundles](../hosted-agents/README.md#portable-agent-bundles)),
or export directly from the designer canvas (`POST /api/agent-bundles`).
Redeployed bundles are independent agents with no Lab ownership or history.

The API writes a typed Cosmos record **before** calling Foundry, verifies the
model deployment exists, uploads the deterministic ZIP, polls activation, sets
a 100% Responses route, and reads it back before marking `ready`.

| Situation | Required behavior |
| --- | --- |
| Repeated request | Client UUID scopes idempotency; repeating identical inputs returns the same record, changing them returns conflict. Never auto-retry with a new UUID. |
| Resume after uncertainty | Once submission may have started, **Resume** reconciles the named resource and never uploads a duplicate version on 404. |
| Timeout or restart | Refresh checks status without republishing; a failed poll does not cancel Foundry work. |
| Concurrency | Single-process serialization + Cosmos ETag optimistic concurrency (do not run multiple Lab replicas/workers). |
| Ownership checks | Versions must carry matching ownership/setup/runtime metadata; foreign versions or unexpected routes stop automatic promotion/deletion. |
| Deletion | Requires configured gate, shared-impact confirmation, and current ETag; retires only owned resources and leaves a nonexpiring ID/hash/status tombstone (clearing name/instructions). Interrupted deletes must be retried as delete, never resumed (`409 agent_not_resumable`). |

Saved chats retain a 30-day TTL (shared when `entra_auth_enabled = false`,
owner-scoped when `true`); export needed conversations **before** deleting
their created agent.

> [!WARNING]
> There is no automatic idle shutdown. Hosted runtime/build costs can continue
> after a browser closes or creation is disabled. Confirm cleanup before ending
> a demo.

## Troubleshooting

The Lab logs structured failure events (`agent_id`, `operation`, `error`,
`service_error` — never prompts or raw Foundry error bodies) in Log Analytics:

```kusto
ContainerAppConsoleLogs
| where ContainerAppName == "<lab-container-app-name>"
| extend payload = parse_json(extract(@"(\{.*\})", 1, Log))
| where payload.event == "agent_publication_failed"
| project TimeGenerated, payload.agent_id, payload.operation, payload.error, payload.service_error
```

| Code | Meaning | Fix |
| --- | --- | --- |
| `model_unavailable` | Configured model deployment missing in Foundry (nothing uploaded). | Deploy the model or update `agent_creation_models`, delete the failed record, and retry. |
| `operator_permissions_required` | Foundry returned 401/403 to Lab managed identity. | Confirm project-scoped **Foundry User** has propagated ([permissions](permissions.md#test-whether-the-lab-needs-foundry-project-manager)). |
| `runtime_failed` | Hosted version built but failed to activate. | Check `service_error` and Foundry portal (`CodeError` indicates ZIP/package rejection); delete record and recreate. |
| `publication_timeout` / `publication_unconfirmed` | Outcome not yet confirmed; Foundry work may still run. | Select **Refresh status**, then **Resume setup** on the same record. |
| `resource_changed` | Agent/versions/route changed outside the Lab. | Inspect manually in Foundry; automatic updates stop. |
| `runtime_changed` | Lab runtime bundle hash changed before publication started. | Delete unused record and prepare a new setup. |
| `invalid_runtime_settings` | Saved hosted-runtime setting is invalid. | Inspect the Cosmos record with an operator. |
| `deletion_unconfirmed` | Removal not yet confirmed (`409 agent_operation_running` if still building). | Wait a few minutes and select **Delete created agent** again. |
| `entra_creator_required` | Signed-in Entra user is outside allowed creator groups/IDs. | Read & chat still works; add user to an allowed Entra creator group if needed. |
| `entra_signin_required` | Missing, malformed, or group-overage EasyAuth header. | Refresh/re-sign-in; emit filtered security group claims or add via `allowed_creator_principal_ids`. |

## Verification and honest status

Offline CI covers drafts, model routing, operator/Entra/EasyAuth fail-closed
checks, owner-scoped saved chats, idempotency, restart recovery, SDK/ZIP
contracts, Terraform plans, and desktop Playwright flows. Offline checks do not
prove live Azure RBAC, Entra token claims, remote-build availability, or model
quality — verify those in staging and record observed results in the
[post-demo handoff](demos.md#post-demo-handoff). Live creation, sample tool
verification, and clean teardown have been verified privately via
`workbench/scripts/live-check-creation.ps1 -Execute` and end-to-end dev Lab
checks across `gpt-5.4`, `gpt-5.4-mini`, and `gpt-4.1`.

## Related content

- [Terms used in these guides](README.md#terms-used-in-these-guides)
- [Agent names](README.md#agent-names)
- [The Lab](../workbench/README.md)
