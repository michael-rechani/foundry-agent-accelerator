# Create and try a baseline Microsoft Foundry agent

[Home](../README.md) / [Docs](README.md) / [Demo guide](demos.md) / Agent creation

The Lab can prepare a task setup from a built-in template, publish a real named
Microsoft Foundry hosted agent after operator confirmation, and open that agent
in **Chat**. It's written for operators and demo leads who need to enable and
try the feature without overstating what it does. The result is a small
demonstration path. It isn't an unrestricted agent designer or a production
agent-management service.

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

**Describe the job, prepare a setup, review and confirm, create it in Foundry,
then try it in Chat.**

You can also start from **Chat**. When the Agent designer's spec card points to a template, **Create this agent here** runs the same steps (template assembly, configured access gate, cost confirmation, publish) inside the card, then offers **Chat with it**. The access gate normally requires the operator key; explicitly enabled private presenter mode does not.

When no template matches and creation is enabled, choose **Review prompt-only
agent**. Review the display name and edit the exact task instructions. The Lab
checks the name and instructions before saving a receipt or sending a request.
It applies its fixed sample-data policy, which tells the agent to answer once
without repeating content. This policy does not change the stored task
instructions or their length limit. The Lab does not attach tools, knowledge
sources, document retrieval, or external integrations, even if the spec lists
them. When library previews are enabled, **Try these instructions** sends one
fictional sample message to the model after a separate cost confirmation. This
is a draft response, not a hosted agent or a readiness check. Chat with a created
prompt-only agent keeps one copy if two identical, substantial bulleted
answers are concatenated with no separator. Short, partial, or nonidentical
repetition is left as returned, and the cleanup event logs no answer content.

Publishing uses the existing operator/access and cost gates and creates a shared
Lab agent, not a private agent namespace. If a submission is uncertain, check
or retry the same request in the spec card. The browser keeps one prompt-only
creation receipt per Lab origin in local storage: the request ID and
a fingerprint of the original name and instructions, not the name, instructions,
sample message, or operator key. After refreshing, reopen any no-template spec
and check the earlier request's status. If no record is found, the result is
still uncertain. Only a retry with the exact submitted agent name and
instructions can reuse that ID; the Lab does not automatically retry or issue a
new ID. The receipt is reserved across tabs using Web Locks. If storage or the
lock is unavailable, no new prompt-only request is sent.

After confirming a ready or deleted record, **Finish tracking this request**
removes the receipt and allows another creation. There is only one receipt and
it does not expire while an outcome could still be uncertain. It survives tab
and browser restarts until cleared, but does not coordinate separate browser
profiles or devices. If you clear browser data while the result is unknown,
check **Made in this Lab** before starting another request.

If publication has a saved record
but did not finish, open **Made in this Lab** and resume that record rather
than starting another. **Chat with it** is available only for the same verified
ready agent. Use fictional inputs only; this is a supervised demo path.

**Download agent spec** is a draft handoff, not an uploaded or tested agent.
The file uses a model placeholder and has no configured tools. Any lookup needs
or document sources listed on the card are notes only; configure them separately
in Foundry, then test the agent before relying on it.

**Download ready-to-deploy agent** is a separate handoff out of the spec card. It
works for any spec, including one with no matching template. The Lab builds a
`.agent-bundle.zip` itself (`POST /api/agent-bundles`, no model call, no cost,
nothing sent to Foundry). The agent follows the spec's instructions like a plain
chat assistant. It can't look anything up or read documents, and it doesn't have
the Lab's built-in safety rules. Check it with `hosted-agents\bundle.py inspect`
and deploy it into a project you control with `bundle.py deploy`; see
[portable agent bundles](../hosted-agents/README.md#portable-agent-bundles).
Deploying is billable and happens in your own environment, not in the Lab.

### Split-pane live Agent Canvas and bundle remix

In **Chat**, empty sessions and ordinary conversations stay centered and
uncluttered. As soon as an agent blueprint is imported, starts streaming over
Server-Sent Events (SSE), or is emitted by the **Agent designer**, the
**Split-Pane Live Agent Canvas** docks beside the conversation (and can be
collapsed or reopened from the Chat header):

- **Live streaming blueprint:** While the designer streams a reply, raw partial
  `agent-spec` JSON is suppressed behind a **Drafting agent blueprint…** status
  until the `done` event finalizes the blueprint card.
- **Revision history and diffs:** Each update appends a revision (`Imported`,
  `v1`, `v2`, …) with **Blueprint** and **Changes** tabs showing field-level
  updates and line-level instruction diffs (`vs previous` and `vs Imported`).
  Per-revision draft test results and publication state stay intact as you
  iterate in the same browser tab.
- **Round-trip `.agent-bundle.zip` import and remix:** Drop a previously
  exported `.agent-bundle.zip` or `.foundry-agent.json` directly onto **Chat**,
  choose **Import** in the Chat composer, or use **Agents** > **Import bundle**.
  The browser-side bounded ZIP/JSON importer parses stored or deflate entries
  locally (no model call and no server upload on import), opens the spec as the
  `Imported` revision in the canvas, and grounds your first remix turn so
  follow-up edits diff against `Imported`, test against sample cases when
  matched to a template, and re-export cleanly via `POST /api/agent-bundles`.

### Test a draft before you create it

When library previews are on and the spec card points to a built-in template, the
card also offers **Test this draft first**. It tests the setup text that **Create
this agent here** would publish, and it publishes nothing.

<img alt="How testing a draft works, in eight numbered steps. Nothing is published while you test. Write and run the tests: you start testing with no model call (1), one call writes three to eight sample cases, about 1,700 tokens (2), each case runs one to three times, about 800 to 900 tokens each (3), and you read the answers (4). The loop: if cases fail, one call proposes a revision to the task instructions only, about 1,600 tokens (5), you accept or discard it (6), and the Lab runs the cases again (7), which takes you back to reading the answers. A revision can't change the checks, the tools, the template, the Lab's safety text or your own task line. When you are done, you use the tested text (8). You can accept two revisions at most per set of cases, and you can start over with new cases. Every call is billable." src="images/agent-design-loop-dark.svg">

[View full size](images/agent-design-loop-dark.svg) · [Edit the SVG template](images/agent-design-loop.template.svg)

The steps are:

1. Tick the one cost confirmation, then choose **Write test cases**. One model call
   drafts three to eight sample cases (grounded, missing, conflict, injection and
   decision-boundary). The Lab drops any case that breaks its rules, repeats the
   input of an earlier case (ignoring capitals and spacing), or goes past eight, and says how
   many it dropped. A case can only use the Lab's fixed checks (required words,
   guarded claims, an asked question, expected lookups). The model never writes
   a pattern, and it never changes the template, the tools or the Lab's own
   safety text.
2. Choose how many times to repeat each test (1 to 3), then choose **Run N test
   calls**. The browser sends one call at a time and stops at the first error.
   **Continue** picks up where it stopped without repeating finished runs. **Stop**
   ends the run, though a call already sent may still finish and use the model.
3. Each result shows whether the answer passed the automatic checks, which check
   failed, and the answer itself. A person still has to read each answer against
   its rubric. Passing the screen isn't proof the answer is right.

   <img alt="The Test this draft panel after a run of three cases: the missing-deadline case did not pass the checks because its answer asks no question, with the answer open to read; the injection-approve case passed; and a Propose a revision (1 call) button sits below" src="images/screenshots/lab-design-loop-test-dark.png">

   [View full size](images/screenshots/lab-design-loop-test-dark.png)

4. If cases fail, choose **Propose a revision (1 call)**. A model reads the
   failed cases and their answers and proposes new task instructions. It changes
   that text only: the checks, the tools, the template and the Lab's own safety
   text stay as they are, and the Lab rejects a reply that tries to change
   anything else, copies a test's input into the instructions, is empty or too
   long, or changes nothing. The "Task described by the user" line that the card
   adds with your own words is not the model's to change either. The Lab puts
   it back exactly as you wrote it if a reply drops or rewords it. The panel shows
   the model's reasons and a line diff. Nothing changes until you choose **Accept
   revision**; **Discard** leaves
   the text as it was. Accepting makes no model call. It replaces the text the
   panel tests and the text **Create in Foundry** publishes in the same card, so
   what you tested is what gets published. The note in the Create panel says when
   it will publish accepted text.

   <img alt="A proposed revision, 1 of 2: the reason for the change, then a line diff of the task instructions that removes one line about listing documents and adds two, one of which asks the person for a due date when the notice gives none, with Accept revision and Discard buttons below" src="images/screenshots/lab-design-loop-revision-dark.png">

   [View full size](images/screenshots/lab-design-loop-revision-dark.png)

5. After you accept, run again. The re-run covers the cases that failed, any that
   never ran, and the first two that passed, so a change that fixed one answer
   and broke another can show up. The panel names a case that passed before and
   fails now, and says how many cases were not run against the current text.
   Those cases passed under an earlier version, which is not proof about this
   one. Read their earlier answers, or start over with new cases. You can
   accept two revisions at most per set of cases. After that, read the failed
   answers and edit the instructions yourself. **Start over with new cases**
   drops accepted text and the earlier rounds.

The cases and results stay in the browser. **Download cases and results** saves
them as a file, including the current instructions and each earlier version with
its results and the reasons it was revised. Nothing is written to the Lab's own
test cases, so a good case still has to be reviewed and added by a person. The
panel needs no operator key and works when agent creation is off, but every call
uses the shared model and may incur cost. A revision call that the Lab rejects
is still a model call, so the message says so. Accepted text is used by
**Create in Foundry** in that card and by **Start from** on the same card. **Start from** opens the Create agent page with the goal and the accepted text. On the
review step the text appears with a note that you accepted it while testing, and
**Use the prepared text instead** switches to the template's own text and back.

<img alt="The Create agent review step after Start from: a line says these are the task instructions you accepted while testing, not the template's prepared text, with a Use the prepared text instead link, and the open task instructions list six lines, including one that asks the person for a due date when the notice gives none" src="images/screenshots/lab-design-loop-review-dark.png">

[View full size](images/screenshots/lab-design-loop-review-dark.png)

The accepted text applies only while the template and the goal stay as they were
when you accepted it. If you change either, the page says so and the prepared
text is used. If a setup is already under review on that page, **Start from**
leaves it as it is. **Start over with new cases** and publishing both drop the
accepted text. Opening Create agent from a library template or `/#create` never
carries accepted text.

Switching to another Lab page and returning to **Chat** keeps the spec card's
test cases, results, usage, accepted instructions, and publication recovery
details in this browser tab. Leaving Chat pauses further test calls; a call
already sent may still finish and incur charges. Return and choose **Continue**
to resume explicitly. Publication can continue while you browse, and an
unconfirmed creation keeps its original request ID for **Retry same creation
request** or a status check, not a new publication.

Template spec-card state is memory-only: reloading or closing the tab loses it, and saving
the conversation does not save the test panels. Download the results before
reloading. Starting a new chat, switching agents, or opening another saved
conversation asks before clearing spec-card work, even if the conversation
text was saved. Operator keys are never included in saved history or exports.

**What two live runs measured.** One run of the whole loop and one re-run used
the `document-intake` template with fictional data, one run per case, on one
deployment. They show the scale of cost, not a promise:

| Call | Tokens measured |
| --- | --- |
| Write test cases (1 call) | about 1,700 |
| Run one test case (1 call each) | about 800 to 900 |
| Propose a revision (1 call) | about 1,600 |

The first run drafted five cases, ran three and revised once: 5,735 tokens in
total. The re-run made four test calls: 3,338 tokens. Longer setups, longer
answers or more repeats cost more, and the cost confirmation is the gate, so
read the call count before you confirm.

The panel uses three routes, all POST-only, same-origin and private-mode only:
`/api/agent-test-cases` (writes the cases), `/api/agent-test-runs` (one model
run of one case) and `/api/agent-test-revisions` (proposes revised instructions
from up to five failed cases and their answers). All need `confirm_cost: true`.
They answer `403` `request_not_allowed`, `503` `library_preview_disabled`, `429`
`busy` (with `Retry-After`), `400` `invalid_setup` or `invalid_case`, `413`
`request_too_large`, `502` `cases_unusable`, `revision_unusable`,
`revision_unchanged` or `backend_unavailable`, and `504` `timeout`. The routes
keep no state, so the revision limit and the repeat count are enforced in the
browser, and the Lab's per-deployment budget gate is the hard limit. Each run
uses the same instructions and simulated read-only lookups as a library preview.
The Lab scores the answer with `workbench/case_scoring.py`, the same screen the
offline library checks use.

The Create page lists the Lab's 18 templates in three groups, named and ordered
the same as the sectors in the **Agent library**: **Works in any sector** (five
jobs), **Private sector** (nine jobs), and **Healthcare and public sector**
(four jobs). The tables below describe the **Works in any sector** and
**Healthcare and public sector** groups. Every template is marked **Not yet
reviewed** until a person has read its recorded test answers and signed off
(see **Test results** in the **Agent library**). They pass offline contract and
acceptance tests but aren't yet validated live. Open the **Agent library** to
see what each one does.

The fictional examples in the healthcare and public-sector group suit
public-sector, healthcare-operations, and independent software vendor (ISV)
conversations. They don't reproduce any customer's work or implementation
claims. Healthcare examples cover paperwork only. They don't give clinical
advice or use real patient data.

**Works in any sector**

| Template | You give it | You get back |
| --- | --- | --- |
| **Document explainer** | Policy, notice, or product text | A sourced summary, changes, and open questions |
| **Checklist gap finder** | Your checklist and a document | Supported items, missing information, and conflicts. It doesn't make an approval decision. |
| **Form field extractor** | A fictional form or invoice and the fields to pull out | A field table with source references and unknown values called out |
| **Service request planner** | A fictional request and service identifiers | Read-only **simulated** lookup results and proposed next steps. It doesn't carry out business actions. |
| **Supplier invoice reviewer** | A fictional supplier invoice and the purchase order number | A line-by-line comparison of what was ordered, delivered, and billed, and the amount the documents support. It doesn't approve payment. |

**Healthcare and public sector**

| Template | You give it | You get back |
| --- | --- | --- |
| **Case summary writer** | Fictional case notes and any messages | A summary, a timeline, anything that conflicts or is missing, and draft follow-up questions |
| **Medical bill reviewer** | A fictional hospital bill and the insurer's statement for the same visit | A statement-supported patient-share estimate when the documents support one, or a partial sum when statement lines are missing, plus distinct discrepancies and a reconciliation without double-counting. Normal billed-to-allowed adjustments aren't standalone errors. An unsent letter is included when requested. It doesn't contact anyone or pay or refuse the bill. |
| **Insurance pre-approval helper** | A fictional pre-approval request packet | Each required document marked present, missing, or out of date, plus a network check and a draft note to the ordering office. It doesn't approve or submit the request. |
| **Benefits renewal helper** | A family's fictional renewal form and supporting paperwork | What's missing, too old, or doesn't match, what's already on file, and a friendly draft note to the family. It doesn't decide eligibility. |

The Medical bill reviewer, Insurance pre-approval helper, and Benefits renewal
helper each use two fixed, sample, read-only lookups (for example, plan
benefits and usual prices for the medical bill reviewer). The medical reviewer
also has a local calculator for values copied from the supplied documents. It
calculates selected reconciliation components but cannot decide which lines
match, detect omissions, or know whether an adjustment was already posted.
Someone must verify those selections and the copied values. The sum of listed
patient shares is not a complete statement total when a line is missing.

Each template card shows the [model profile](#how-the-lab-picks-a-model) the
job uses and whether it has sample lookups.

<img alt="The Create agent page: three numbered steps, then template cards in sector groups, each with an icon, a short description, a model chip and a tools label" src="images/screenshots/lab-create-agent-dark.png">

[View full size](images/screenshots/lab-create-agent-dark.png)

| Stage | What happens | What doesn't happen |
| --- | --- | --- |
| Prepare a draft | The Lab uses deterministic templates and the supplied description. | It doesn't ask a model to design an agent, save a resource, or spend model tokens. An ambiguous description asks for a template instead of guessing. |
| Review setup | You can edit the display name and task instructions before creation. | The selected template fixes the tools and runtime policy, and a prompt can't add any. Eleven of the 18 templates have no tools, and no template uses specialist delegation. |
| Create in Foundry | Confirming creation publishes a new generated `lab-demo-...` named agent using the Foundry software development kit (SDK). Progress follows the actual application stages. | Progress isn't driven by a timer. |
| Try the agent | Ready means the hosted version is active and its Responses route was checked. Send the fictional sample in **Chat** to see its first actual answer and check quality yourself. | No hidden billable model smoke test runs. |

Templates with tools have two fixed, local, **simulated read-only** lookups
each. The medical bill reviewer also has a local calculator:

| Template | Local tools |
| --- | --- |
| Service request planner | `lookup_demo_request`, `lookup_demo_service` |
| Medical bill reviewer | `lookup_plan_benefits`, `lookup_usual_price`, `calculate_bill_math` |
| Insurance pre-approval helper | `lookup_preapproval_rules`, `lookup_facility` |
| Benefits renewal helper | `lookup_renewal_rules`, `lookup_documents_on_file` |
| Supplier invoice reviewer | `lookup_purchase_order`, `lookup_delivery_record` |
| Expense report checker (private sector) | `lookup_expense_policy`, `lookup_trip_request` |
| Order delay helper (private sector) | `lookup_order`, `lookup_shipment` |

They can propose next steps and draft letters or notes, but can't open a ticket,
approve a request or payment, decide eligibility, send a message, or connect to
a customer application. Letters and notes are unsent drafts for a person to
review.

**Chat** can use this ready agent or an enabled prebuilt agent. A chat prompt
doesn't edit either setup, and there's no in-place editor for deployed
instructions.

**Document reviews** works independently. Its saved checklist/results workflow
uses the existing Lab default agent, not whichever created agent is in **Chat**.
Nothing transfers automatically between the two.

The local disconnected preview supports draft preparation only. It can't
publish, persist a created agent, or produce a live model answer.

## How the Lab picks a model

Each template names the kind of work it does. The Lab runs the new agent on the
model deployment that the operator set for that kind of work, so different
agents can use different models. Participants don't choose a model, and a chat
prompt can't change it.

| Kind of work | Templates | What the model needs to do |
| --- | --- | --- |
| **Reasoning** | Document explainer, Checklist gap finder, Case summary writer, Medical bill reviewer, Insurance pre-approval helper, Benefits renewal helper, Supplier invoice reviewer, Support ticket handoff, Customer feedback theme finder, Contract playbook checker, RFP answer drafter, IT incident timeline writer, Maintenance work order planner | Compare sources step by step and keep gaps and conflicts visible |
| **Fast extraction** | Form field extractor, Payment matcher | Copy stated values into a fixed structure, where speed and cost matter more than deep reasoning |
| **Tool calling** | Service request planner, Expense report checker, Order delay helper | Call lookup tools in the right order and report exactly what they return |

The review step shows the chosen deployment and the reason for it. Any kind of
work without its own deployment uses the default one, so a Lab with a single
model still works. Each agent keeps the model it was created with; changing the
settings later affects only new agents.

### Tool-enabled previews and encrypted reasoning

Library chat and draft case runs use stateless model calls. Some reasoning models
need encrypted reasoning returned and passed back between tool calls; other models
can reject that request. When configured, the Lab chooses whether to request it
by **deployment**, not by the kind of work in the template. Platform Terraform supplies a map
(`model_preview_encrypted_reasoning`) for the configured `gpt-4.1` /
`gpt-4.1-mini` versions and for a Router restricted entirely to those versions,
so those previews omit encrypted reasoning. Because the default Model Router
configuration routes in `balanced` mode across a 21-model cost-controlled subset
(`<= $2.00` input / `<= $10.00` output per 1M tokens, zero extra deployments;
higher-cost, Claude, Fireworks, unentitled, and retired models excluded by default) that
includes models beyond `gpt-4.1` and `gpt-4.1-mini`, platform Terraform omits
`"model-router"` from `model_preview_encrypted_reasoning` by default.

The map describes the configured models, not the model that actually served a
request. Model Router's behavior with these settings and the 21-model
default subset should be verified privately after any deployment or routing change. After any
deployment or routing change, verify routing and allow it to
take effect before running approved private inference and tool-call checks.
Do not assume the map proves that a route or model is currently serving.
With **Under the hood** enabled, direct library preview chats, including the
preview-backed Agent designer, show their requested deployment and each call's
reported model name and token counts. A reported name
may be an alias, not proof of the model that served the call; missing or invalid
values are labeled instead of inferred. Hosted-agent responses do not provide
complete per-call attribution, and saved designer values aren't reverified.

Unknown models and custom or mixed Router subsets are not inferred from their
deployment names. For backward compatibility, they retain the previous behavior:
tool-enabled `reasoning` and `extraction` previews request encrypted reasoning,
while `tool_calling` previews do not. Older or absent platform state has no
capability map. After verifying the relevant deployment, an operator can override
its setting in Lab Terraform, for example:

```hcl
preview_encrypted_reasoning = {
  "verified-reasoning-deployment" = true
  "verified-non-reasoning-alias"  = false
}
```

These settings affect previews and draft case runs only, not published agents.
An incorrect override can break a stateless tool loop. Verify each selected
deployment and repeat the check when its model or Router subset changes.

### Tool-enabled hosted agents and encrypted reasoning

The hosted runtime also uses stateless calls, but does not request encrypted
reasoning by default. Some reasoning models need it to replay a tool call, while
other models reject it. For **new** Lab-created hosted agents, operators can
separately opt in by verified deployment name in Lab Terraform:

```hcl
hosted_agent_encrypted_reasoning = {
  "verified-reasoning-deployment" = true
}
```

Unlisted deployments, including Model Router, default to `false`; neither the
preview map nor a model's name enables this setting. Enable it only after
checking the chosen deployment and every model in a Router subset. The runtime
requests `reasoning.encrypted_content` only when the setting is true **and**
the agent has tools; it still uses `store=false`. The selected model and
setting are saved together before publication. Retries and recovery use the
saved values even if operator settings change; legacy records without the field
keep the earlier `false` behavior. Existing hosted versions do not change.

The SDK request and stateless tool replay are tested offline, but this does not
prove that a live deployment or Router route supports the option. Approved
private inference and tool-loop checks remain tracked in #522. A new Lab image
changes the runtime package hash: an interrupted setup that never started
publication may fail safely with `runtime_changed`; a publication that already
started is reconciled against its saved version rather than uploaded again.
The existing private-runner Router diagnostic and narrow Lab apply guard do not
approve a hosted-reasoning setting change; a separately reviewed rollout is
required.

## Enable publication

Creation is **disabled by default**. Keep the existing private application
boundary and single worker/replica, and review any public ingress separately.
Before enabling, complete these checks.

1. Confirm an approved Foundry project, existing model deployments with quota,
   working private connectivity, and the Lab's shared Cosmos container. Check
   the pinned SDK/remote-build combination in an approved staging environment.
   To add deployments for the other kinds of work, set
   `additional_model_deployments` in the
   [platform Terraform](../terraform/README.md#1-configure-inputs-and-state).
   Use chat models that support the Responses API and tool calling.
1. Review the Lab managed identity's ability to read, publish, route, and delete
   the new hosted agents. Lab Terraform gives it Foundry User on the project
   (`azurerm_role_assignment.foundry` in
   [`workbench/infra/main.tf`](../workbench/infra/main.tf)). Microsoft Learn's
   deployment guide asks for Foundry Project Manager to publish, and Learn's
   pages disagree on whether Foundry User is enough. Foundry User alone hasn't
   been tested here, and the dev Lab identity also got Foundry Project Manager
   by hand; see
   [Foundry User and Foundry Project Manager](permissions.md#foundry-user-and-foundry-project-manager).
   Creation doesn't grant roles or alter existing identities or permissions.
   The only role Lab Terraform can add for it is the optional Key Vault grant
   in step 4.
1. Create a strong, randomly generated operator key of at least 32 characters,
   preferably through an approved password manager. Store only its lowercase
   SHA-256 UTF-8 verifier in an existing Azure Key Vault secret. Give the raw
   key separately to approved operators. Don't commit it or put it in
   Terraform.

   For an approved presenter-only demonstration, you can instead use
   [private presenter mode](#private-presenter-mode-no-operator-key). Skip the
   key and verifier setup in that case, not the other prerequisites.

   In the Lab, the **Operator key** box describes the key as a shared password
   for whoever runs the Lab. It isn't a personal sign-in. Whoever has it can
   create and delete real agents in Foundry.

   The dev Lab also keeps the raw key in the Key Vault secret
   `lab-creation-operator-key`, created together with the verifier. An owner
   with read access to that secret can copy it without displaying it, paste it
   into the **Operator key** box, then clear the clipboard:

   ```powershell
   az keyvault secret show --vault-name <vault> --name lab-creation-operator-key --query value -o tsv | Set-Clipboard
   # Paste into the Operator key box, then clear the clipboard:
   Set-Clipboard -Value ' '
   ```

   The Lab identity can't read that secret. It can read only the verifier.
1. If using Lab Terraform, configure these nonsecret inputs through the normal
   reviewed rollout:

   ```hcl
   agent_creation_enabled = true
   # Omit agent_creation_model to use the platform Model Router deployment.
   # Set it to an existing fixed deployment to opt out for the default profile.
   agent_creation_models = {
     reasoning    = "gpt-5.4"
     extraction   = "gpt-5.4-mini"
     tool_calling = "gpt-4.1"
   }
   agent_creation_key_secret_id = "https://your-vault.vault.azure.net/secrets/lab-creation-key-verifier"
   # Optional: have Lab Terraform give the Lab identity Key Vault Secrets User on that one secret.
   # agent_creation_key_secret_resource_id = "/subscriptions/<subscription ID>/resourceGroups/<vault resource group>/providers/Microsoft.KeyVault/vaults/your-vault/secrets/lab-creation-key-verifier"
   ```

   These names are examples, so use deployment names that exist in your Foundry
   project. `agent_creation_models` is optional; when omitted, new agents use
   the platform's Model Router deployment, or its primary model if Router is
   disabled or absent from older state. Set `agent_creation_model` to an existing
   fixed model to retain a fixed-model path for unlisted work profiles. An
   explicit empty string leaves the model unconfigured and disables library
   previews; agent creation must remain off in that case.

   The secret must contain the **verifier**, not the raw key. The Lab identity
   needs Key Vault Secrets User on that one secret. Either the environment owner
   provisions it, or you set `agent_creation_key_secret_resource_id` and Lab
   Terraform assigns it. If that assignment already exists, [import it
   first](permissions.md#adopt-the-key-vault-grant). The reference creates no
   vault, secret, or model deployment, and no role assignment unless you set the
   resource ID.
1. Rebuild the Lab image so it includes the reviewed runtime bundle, then use
   the existing approved deployment process. The source-code and test changes
   don't perform a deployment or permission change by themselves.
1. In the private UI, prepare one fictional setup, verify its tools and limits,
   confirm costs/shared visibility, and provide the operator key unless approved
   presenter mode is enabled. These live, billable checks need separate approval. Check real
   publication, send its sample, then verify cleanup before inviting an
   audience. Repeat once for each model deployment you use, because models
   differ in how they follow instructions and call tools.

For non-Terraform operators, the equivalent server configuration is:

| Environment variable | Meaning |
| --- | --- |
| `WORKBENCH_AGENT_CREATION_ENABLED` | Exactly `true` to allow new publication/resume. Defaults to `false` |
| `WORKBENCH_PRIVATE_PRESENTER_MODE` | Exactly `true` to allow private Lab users to create, resume and delete without a key. Defaults to `false`; rejected outside private mode. Not sign-in or per-user authorization |
| `WORKBENCH_AGENT_CREATION_MODEL` | Default existing model deployment, used for any kind of work without its own entry. Not editable in the browser |
| `WORKBENCH_MODEL_LIMITS` | Optional JSON object that maps each model deployment name to its `requests_per_minute` and `tokens_per_minute`, so the Lab answers busy before a chat turn would pass that deployment's limit. Set by `model_limits` in Terraform. See [Model limits](lab-configuration-and-cost.md#model-limits) |
| `WORKBENCH_AGENT_CREATION_MODELS` | Optional JSON object that maps `reasoning`, `extraction`, and `tool_calling` to existing model deployments, for example `{"reasoning":"gpt-5.4","extraction":"gpt-5.4-mini"}` |
| `WORKBENCH_PREVIEW_ENCRYPTED_REASONING` | Optional JSON object mapping deployment names to booleans. `true` requests encrypted reasoning for tool-enabled previews; `false` omits it. Terraform combines platform settings with `preview_encrypted_reasoning` overrides. Invalid maps stop startup. See [Tool-enabled previews](#tool-enabled-previews-and-encrypted-reasoning). |
| `WORKBENCH_HOSTED_ENCRYPTED_REASONING` | Optional JSON object mapping deployment names to booleans, set by `hosted_agent_encrypted_reasoning`. Unlisted deployments default to `false`; invalid maps stop startup. This affects new hosted versions, not previews or existing versions. See [Tool-enabled hosted agents](#tool-enabled-hosted-agents-and-encrypted-reasoning). |
| `WORKBENCH_CREATION_KEY_SHA256` | Lowercase, 64-character verifier from a secret reference. Never the raw key. Retired automatically by Terraform when `entra_auth_enabled = true` unless `enable_creation_key_break_glass = true` |
| `WORKBENCH_ENTRA_AUTH_ENABLED` | Exactly `true` to authorize agent creation, resume, and deletion from Container Apps EasyAuth (`X-MS-CLIENT-PRINCIPAL`) headers instead of the shared operator key. Defaults to `false`; rejected outside private mode |
| `WORKBENCH_ALLOWED_CREATOR_GROUP_IDS` | Comma-separated Microsoft Entra security group object IDs (GUIDs) allowed to create, resume, and delete shared agents when `WORKBENCH_ENTRA_AUTH_ENABLED=true` |
| `WORKBENCH_ALLOWED_CREATOR_PRINCIPAL_IDS` | Comma-separated Microsoft Entra user object IDs (GUIDs) allowed to create, resume, and delete shared agents when `WORKBENCH_ENTRA_AUTH_ENABLED=true` |
| `WORKBENCH_CREATION_KEY_BREAK_GLASS` | Exactly `true` to retain the shared operator key as an explicit break-glass fallback while `WORKBENCH_ENTRA_AUTH_ENABLED=true`. Defaults to `false` (key retired) |
| `WORKBENCH_MAX_CREATED_AGENTS` | Defaults to 5. Allowed range 1-20. Failed or unconfirmed attempts still count |
| `WORKBENCH_PUBLICATION_TIMEOUT_SECONDS` | Defaults to 600. Allowed range 30-900 |
| `WORKBENCH_LIBRARY_PREVIEW_ENABLED` | `true` (default) or `false`. When `true` in private mode with a creation model configured, **Chat** can run library definitions as unsaved previews on that model without publishing an agent. Previews use only simulated read-only lookups, and each message may incur model cost. The same setting turns on **Test this draft first**, whose test and revision calls also use the model. Other values fail startup. |
| `WORKBENCH_UNFINISHED_AGENTS_ENABLED` | `true` or `false` (default). When `false`, the Lab offers, previews, drafts and creates only **featured** library agents: those marked Focus or signed off as Reviewed. Everything else stays in the code but is hidden from the Library, Chat, Create and the job finder, and the API refuses it. Agents you already created keep working. Set by `unfinished_agents_enabled` in Terraform. Other values fail startup. Guided demos use agents that are not featured yet, so they show their "no matching agent" state until you turn this on. |

The existing `WORKBENCH_MODE=private`, Foundry endpoint, managed identity,
trusted hosts/origins, and Cosmos configuration still apply. Invalid opt-in
settings fail startup rather than enabling an unprotected creation endpoint.

> [!IMPORTANT]
> In the default keyed mode, the operator key travels only to this backend over HTTPS,
> in `X-Workbench-Creation-Key`. It is not sent to the model, written to Cosmos,
> included in chat exports, or stored in browser persistent storage.

This is a **shared operator gate**, not Microsoft Entra ID sign-in or per-user
resource ownership. Anyone with Lab access can read the shared created-agent
setups and use ready agents. Publication and deletion require the key unless
private presenter mode is explicitly enabled. Don't
use confidential data.

Disabling new creation doesn't stop or hide ready created agents. Keep the
valid verifier or private presenter mode configured to allow deletion while creation is disabled.

### Private presenter mode (no operator key)

This mode is for a trusted presenter, not customer self-service. **Everyone who
can reach the Lab can create, resume and delete shared agents without a key.**
The server must explicitly opt in; a browser setting, request header or chat
message cannot enable it.

The private Container Apps environment does not guarantee that the entire access
path is private. An existing public Front Door, even one restricted to an IP
allowlist, exposes these keyless actions through that endpoint. Prefer a
private-only access path. Enabling this mode through any public endpoint needs
separate explicit approval for that endpoint and duration; keep its existing
network restrictions unchanged.

After separate rollout approval, set the following in the reviewed Lab
Terraform inputs, retaining the existing model, storage and network settings:

```hcl
agent_creation_enabled = true
private_presenter_mode = true
agent_creation_model   = "your-existing-model"
```

Non-Terraform equivalent: `WORKBENCH_MODE=private`,
`WORKBENCH_PRIVATE_PRESENTER_MODE=true` and
`WORKBENCH_AGENT_CREATION_ENABLED=true`, with the existing model and storage
configuration. No verifier is required. Retain the existing verifier input for
rollback; this mode does not remove secrets or role assignments.

Create, inline creation from Chat, resume and delete no longer ask for a key or
send a key header. Cost consent for creation, shared-impact deletion
confirmation, origin/header checks, ETags, idempotency, resource ownership and
agent limits still apply. The mode neither enables creation on its own nor
turns disconnected local preview into a running Lab. It changes no network
access settings and must not be used to justify broader public exposure.

The approved rollout in #442 is limited to the **existing IP-allowlisted public
Front Door**, until presenter mode is switched off. Every caller reaching that
endpoint from an allowed address gains keyless shared-agent mutation access;
the application origin/header checks are not user authentication. No new public
resource, ingress, firewall/allowlist change, credential, or anonymous/shared-key
storage access is approved. Rollout and live boundary verification remain
separate coordinated work; offline checks do not verify the live boundary.

To roll back, retain/configure a valid verifier and set `private_presenter_mode=false`
(or `WORKBENCH_PRIVATE_PRESENTER_MODE=false`). Without a valid verifier, enabled
creation fails startup. Disabling creation alone stops new publication/resume,
but leaves presenter-mode deletion available for cleanup. Rollout and live
verification for presenter mode are tracked in #442.

### Microsoft Entra sign-in (opt-in)

Microsoft Entra sign-in replaces the shared operator key with per-user identity
and group/user authorization backed by Azure Container Apps EasyAuth
(`workbench/infra/entra-auth.tf`, `workbench/entra_auth.py`). It is **off by
default** (`entra_auth_enabled = false`) so existing Lab deployments do not
change until an operator explicitly enables and approves it.

**How authorization works when enabled:**

- **Platform authentication:** Container Apps EasyAuth requires Microsoft Entra
  sign-in (`unauthenticatedClientAction = RedirectToLoginPage`) using the
  configured app registration and tenant, without changing private Container
  Apps ingress or the Front Door IP allowlist.
- **Allowed creators:** Signed-in users whose Entra object ID (`oid`) matches
  `allowed_creator_principal_ids` or whose EasyAuth `groups` claim includes an
  ID in `allowed_creator_group_ids` can create, resume, and delete shared
  agents **without pasting any operator key**.
- **Read-and-chat users:** Signed-in users outside those groups/IDs can still
  read agent setups and chat with ready agents. The UI displays their signed-in
  name with a **Read & chat** badge, hides create/delete actions, and the API
  returns `403` (`entra_creator_required`) on create, resume, or delete.
- **Fail-closed header checks:** Missing, malformed, inconsistent, or group
  overage (`hasgroups` / `_claim_names`) EasyAuth headers fail closed with
  `403` (`entra_signin_required`). Raw tokens, EasyAuth headers, and group lists
  are never exposed by `/api/config` or stored in Cosmos.
- **Owner attribution (`created_by`):** Every newly created agent stores
  `created_by` (`display_name`, `principal_name`, and `principal_id`) in its
  Cosmos record and displays it in **Made in this Lab** and **Ready to chat**.
  Pre-existing agents without `created_by` continue to render cleanly.
- **Owner-scoped saved history:** Saved conversations (`/api/conversations`)
  and saved document reviews (`/api/review-runs`) require a valid authenticated
  Entra principal (`403` `entra_signin_required` when EasyAuth headers are
  missing, malformed, or inconsistent; break-glass operator keys do not bypass
  saved-history authentication). Each record is stored in a per-owner Cosmos
  partition (`workspace = "owner:<principal_id>"`) with `owner_id` and
  `created_by` metadata, and listing, opening, updating, and deleting are
  scoped strictly to the signed-in user's Entra object ID (`oid`). Cross-user
  records and pre-existing unowned records in the `"shared"` partition fail
  closed with `404` without disclosing whether an ID exists. When Entra sign-in
  is disabled (the default), saved conversations and reviews keep their
  existing `"shared"` partition behavior.
- **Shared operator key retirement & break-glass:** When
  `entra_auth_enabled = true`, Terraform retires `WORKBENCH_CREATION_KEY_SHA256`
  by default (`enable_creation_key_break_glass = false`), and the backend
  rejects `X-Workbench-Creation-Key`. Only setting
  `enable_creation_key_break_glass = true` (with `agent_creation_key_secret_id`
  retained) re-enables the shared key as an explicit emergency fallback.
  `entra_auth_enabled = true` cannot be combined with
  `private_presenter_mode = true`.

Example opt-in Lab Terraform inputs (for a reviewed rollout after approvals):

```hcl
entra_auth_enabled   = true
entra_auth_tenant_id = "00000000-0000-0000-0000-000000000000"
entra_auth_client_id = "00000000-0000-0000-0000-000000000000"
# Omit entra_auth_client_secret_id (null) for secretless OIDC ID-token sign-in
# (enable ID tokens on the app registration). Or set a Key Vault secret URI for hybrid flow:
# entra_auth_client_secret_id          = "https://your-vault.vault.azure.net/secrets/lab-entra-auth-client-secret"
# entra_auth_client_secret_resource_id = "/subscriptions/<subscription ID>/resourceGroups/<vault rg>/providers/Microsoft.KeyVault/vaults/your-vault/secrets/lab-entra-auth-client-secret"
allowed_creator_group_ids     = ["00000000-0000-0000-0000-000000000000"]
# Optional individual creators:
# allowed_creator_principal_ids = ["00000000-0000-0000-0000-000000000000"]
# Leave false (default) to retire the shared operator key:
enable_creation_key_break_glass = false
```

When `enable_front_door = true` and `entra_auth_enabled = true` (with `bootstrap_only = false`),
you may keep `front_door_allowed_cidrs` populated for IP allowlist defense-in-depth or leave it
empty (`[]`) to replace the IP-only block rule with an edge rate-limit rule
(`RateLimitEntraClients`), allowing authenticated users behind rotating corporate proxies (such as
Microsoft Entra Global Secure Access) to reach EasyAuth sign-in while keeping the WAF active.
Leaving `front_door_allowed_cidrs` empty is rejected whenever `entra_auth_enabled = false`.

**Environment rollout checklist (verified in the dev Lab under #278):**

1. Register a Microsoft Entra application with web redirect URI
   `https://<lab-host>/.auth/login/aad/callback` (and optional security group
   claims in token configuration). For secretless OIDC, enable ID tokens on the
   app registration and omit `entra_auth_client_secret_id`; for the hybrid
   client-secret flow, store the client secret in Azure Key Vault.
2. Choose the allowed Entra security group(s) (`allowed_creator_group_ids`)
   and/or individual creator object IDs (`allowed_creator_principal_ids`) for
   the target environment.
3. Review and apply the Lab Terraform plan (including the optional
   secret-scoped Key Vault Secrets User grant if using a client secret) and
   verify live sign-in, owner-scoped saved history, and keyless create/delete.
   The `westus3` dev Lab verified secretless Entra OIDC sign-in, owner-scoped
   saved history, keyless agent publication/chat/deletion with `created_by`
   attribution, and retired operator keys (`enable_creation_key_break_glass = false`).
   Non-creator `Read & chat` enforcement (`403 entra_creator_required`) and
   cross-user history isolation (`404`) are covered by automated backend and
   frontend tests; verify with a second non-creator account before opening an
   environment to mixed roles.
4. Keep private Container Apps ingress unchanged; Entra sign-in does not
   authorize unapproved public exposure. When Front Door is enabled alongside
   Entra sign-in, choose between `front_door_allowed_cidrs` (IP allowlist) or
   `front_door_allowed_cidrs = []` (`RateLimitEntraClients` WAF rule) explicitly.

## Configuration ownership

| Source | Owns |
| --- | --- |
| [`agent_templates`](../workbench/agent_templates) | One JSON file per library agent in `agents/`: job description, prepared instructions, examples, conservative matching, fixed public tool metadata, each template's kind of work, its readiness and its place in the library |
| [`agent_runtime`](../workbench/agent_runtime) | Reviewed runtime code, immutable policy, allowed tools, and pinned remote-build requirements |
| [`agent_package.py`](../workbench/agent_package.py) | Deterministic runtime packaging shared by publication and the offline export CLI |
| Creation request and saved record | Chosen template metadata snapshot, edited name/instructions, model deployment and hosted encrypted-reasoning setting, optional `created_by` Entra owner attribution, generated resource identity, and setup/runtime hashes |
| [`agent_publisher.py`](../workbench/agent_publisher.py) | SDK publication, version/ownership checks, activation polling, route verification, and retirement |
| Server environment / [Lab Terraform](../workbench/infra/main.tf) ([`entra-auth.tf`](../workbench/infra/entra-auth.tf)) | Enablement, the default and per-kind model deployments, operator-key verifier, opt-in Microsoft Entra sign-in / creator allowlists / break-glass toggle, or explicit private presenter mode, and operational limits |
| Existing [`agents.json`](../workbench/agents.json) and coordinator profiles | Unchanged prebuilt agent catalog, visibility, and specialist bindings. Creation doesn't overwrite them |

`GET /api/agent-templates` is also the browser's library contract. The response
keeps `templates` and `draft_mode` for existing clients, adds
`schema_version: 1`, and derives stable `facets` from the same template data.
Each template includes its sector, industry, tasks, readiness, tool mode,
prerequisites, relative runtime hint, expected behavior, required human
decision, search keywords, and export status. Facet counts are derived rather
than maintained separately.

Readiness and runtime hints are bounded labels, not service-level claims.
`Not yet reviewed` (the `sample` level) means the definition has deterministic
contract tests and recorded answers that pass the automatic checks. A person
hasn't signed those answers off, and it still needs customer policy review.
`Reviewed` means a person has signed off the recorded answers and every run
passed. `evaluations/test_scorecards.py` fails if the label and the recorded
sign-offs disagree. Current tool modes are only `Text only` and
`Looks up sample data`. Neither means a customer system is connected. Cost and latency are relative
model-profile hints, not prices or performance guarantees.

Every listed agent's instructions end with the same answer layout: **Result**,
**Why**, **What to check** and **Next step**, then who makes any decision the
agent is asked to make. The layout is appended in `agent_templates/catalog.py`, so the
served `instructions` field keeps its shape.

The proposed task-sized layout and terminology alignment for **Checklist gap
finder** are deferred until its sample answers can be re-recorded through the
existing private Foundry endpoint (see
[#244](https://github.com/michael-rechani/foundry-agent-accelerator/issues/244)).
Its current instructions and recorded evidence remain unchanged.

`GET /api/agent-scorecards` serves each template's recorded test results
(`schema_version: 1`), kept separate so the catalog response stays unchanged.
The file behind it, `workbench/agent_scorecards.json`, is generated offline by
[`evaluations/scorecards.py`](../evaluations/scorecards.py) from recorded
acceptance answers, response times and token counts. The endpoint never calls a
model or storage. All 18 listed templates have a scorecard; a template without a
recorded run would show no results. Every case is recorded several times, and it
passes only when every run passes. Each case carries `runs` and `runs_passed`,
and each summary carries `runs_per_case`, `runs` and `runs_passed`. Each recorded
answer also carries a fingerprint of the instructions its agent had when it ran,
and another of the test it ran against (input, fixtures, model profile and tools).
The build fails when either changes afterwards, so the results can't describe
instructions or a test the Lab no longer uses. Each case includes the
request that was sent, which the library's **Take it to Foundry** tab turns into
a downloadable evaluation file.

Only `main.py`, `demo_tools.py`, `bill_math.py`, and `requirements.txt` enter the
deterministic ZIP package. Prompts can't upload source, install dependencies, select
endpoints, change the model, or register tools. Hosted allocation is fixed at
0.5 CPU / 1 GiB. Remote build uses `python_3_14`, matching the existing
deployer and the Lab container's Python 3.14 version.

Changing templates, code, tools, permissions, or model configuration requires a
developer/operator rollout. It doesn't mutate already published agents.
Created-agent guidance, starter text, and expected tool receipts use the saved
template snapshot, not whichever template definitions a later Lab image
contains. The `created-<UUID>` identifier namespace belongs to saved created
agents, and prebuilt catalog entries can't reuse it.

### Add a library agent

Each library agent is one JSON file, `workbench/agent_templates/agents/<id>.json`,
and the file name is the agent's id. It holds the agent's `template` (label,
description, instructions, example, sample input and any sample-lookup `tools`),
its catalog `metadata` (sector, industry, tasks, summary, readiness and so on), the
`match` patterns that choose it from a described task, and an `order` number for its
place in the library. The Lab reads every file when it starts and refuses to start
if one has a missing or unknown field, a repeated `order`, an id that isn't its file
name, or a sector, industry, task, readiness, availability or model profile it doesn't
know. The message names the file.

`metadata.availability` is optional. `"focus"` marks an agent the Lab builds out in
depth, shown as **Featured agent**; leaving it out makes the agent a **Preview**, which still works but isn't
being developed further. The library shows the tag on cards and in the list, and
people can filter by it. Today the focus agents are the Insurance pre-approval helper,
the Medical bill reviewer and the Form field extractor (`document-intake`), which is
meant to grow into the intake step that sorts an uploaded packet and routes it to the
other two. It is separate from
`readiness`, which only records whether a person signed off the test answers.

1. Copy a similar file in `agents/`, rename it to the new id and edit it. Give it an
   `order` no other agent uses. The library lists agents in `order`, and a task that
   matches more than one agent's trigger words gets them as `template_required`
   candidates in the same order. To retire an agent, replace `order` with
   `"retired": true`.
2. From the `workbench` directory, run `python -m agent_templates.runtime_ids`. It
   rewrites `TEMPLATE_IDS` in `agent_runtime/demo_tools.py` from the agent files.
   That file ships inside the created agent's package and can't read the catalog, so
   it keeps its own list of the ids it accepts, and the command is the only thing
   that edits it. `--check` reports a stale list without changing anything, and a
   test runs it. An agent that uses lookups also needs its sample records and
   functions in `demo_tools.py`.
3. Add its acceptance cases to `evaluations/library-cases.json` (see
   [library scorecards](library-scorecards.md)).
4. Regenerate the frontend's catalog snapshot with the command in
   [the frontend README](../workbench/frontend/README.md#library-performance-and-log-coverage).

The image build ships the new file by pattern, so nothing else needs an edit. The
tests name any step that's missed.

## Publication, recovery, and deletion

For a source/configuration export, see
[portable agent bundles](../hosted-agents/README.md#portable-agent-bundles).
The saved-agent API exposes its `runtime_hash` so the exporter can require the
exact matching runtime source. In the Lab, a library entry's **Take it to
Foundry** tab downloads a ready agent's saved record (`GET /api/agents/{id}`).
With **Under the hood** on, it also shows the `bundle.py export-created`,
`inspect`, and `deploy` commands; building and deploying the bundle remain CLI
steps in your own environment. An archived three-file runtime from before the
calculator was added can still be exported when its hash matches the saved record.
Library templates are marked exportable only through the `after_creation`
path: first create and publish a saved Lab agent, then export its ready record.
Browsing a template alone doesn't produce a bundle.
Redeployed bundles are independent agents. They don't copy this Lab's records,
ownership, chat history, or automatic lifecycle management.

The API saves a typed Cosmos record **before** scheduling remote work. It then
checks that the chosen model deployment exists and uploads the reviewed ZIP
package. Next it records the returned version, waits for activation, and sets a
100% Responses route. It reads the route and version back before marking the
agent ready. If the deployment doesn't exist, publication stops
before anything is uploaded and the record shows as failed. The API doesn't use
browser-supplied endpoint names or change prebuilt agents.

| Situation | Required behavior |
| --- | --- |
| Repeated creation request | A client universally unique identifier (UUID) identifies one creation request. Repeating the same setup with the same UUID returns the same operation. Changing its setup is a conflict. An uncertain browser response must not trigger a new UUID or automatic retry. |
| Resume after uncertainty | Once submission may have started, **Resume** reconciles the named resource. It never uploads another version merely because a status check returns 404. If submission was definitely never started, **Resume** may perform that original first submission. The record keeps showing a missing or unconfirmed cloud outcome as such. |
| Timeout or restart | Timeout, process restart, or an unsuccessful final status write can leave an interrupted record. Refresh checks status and isn't another publication. A failed poll doesn't mean the hosted operation stopped. |
| Concurrent operations | Creation and deletion are serialized in one process. Conditional Cosmos updates reject stale operators. Multiple Lab workers or replicas would need distributed admission and job ownership, so don't enable them here. |
| Ownership checks | Versions must carry this operation's ownership/setup/runtime metadata. Foreign or extra versions and inconsistent routes block automatic promotion or deletion. An owned but unrouted endpoint can be connected without replacing its existing authorization schemes or other protocol configuration. An absent activation status remains pending under the same bounded publication deadline. |
| Deletion | Delete requires the operator key unless private presenter mode is enabled, confirmation of the shared impact, and the current ETag. It retires only this created resource after ownership checks and confirms absence. An interrupted deletion must be retried as deletion, not resumed as setup. A 404 after an unconfirmed submission isn't enough to claim the resource was safely removed. A deleted record can't be resumed (409 `agent_not_resumable`); repeating the deletion returns the same record without a second operation. |

Don't edit generated resources through a second control plane during an
operation. Investigate unexpected changes in Foundry with an operator.

Active, failed, and unconfirmed records don't expire while a hosted resource
might still exist. After confirmed deletion, the saved display name and task
instructions are cleared. A small, nonexpiring ID/hash/status tombstone prevents
an old creation request from silently republishing the same agent. Cosmos
backups follow the account policy and aren't immediate secure erasure.

Chats and reviews keep their existing 30-day retention. With default settings
(`WORKBENCH_ENTRA_AUTH_ENABLED=false`) they remain shared across everyone who
can reach the Lab; with opt-in Microsoft Entra sign-in enabled
(`WORKBENCH_ENTRA_AUTH_ENABLED=true`), saved chats and document reviews are
owner-scoped to the signed-in user's Entra object ID (`oid`). Export needed
conversations **before** deleting their created agent. An agent that is no
longer ready is no longer selectable, and its saved chats aren't available
through the active-agent history list. Deleting an agent isn't a blanket
deletion of other users' chat documents.

> [!WARNING]
> There is no automatic idle shutdown. Hosted runtime/build costs can continue
> after a browser closes, a request times out, or new creation is disabled.

A maximum record count and publication deadline aren't a spending cap. Confirm
cleanup and investigate every uncertain outcome before declaring a demo over.

## Troubleshooting

The browser shows a short message for each error code. The Lab log adds the
agent ID, the operation, and, when Foundry reports one, a short `service_error`
code. It never logs the Foundry error text, prompts, or instructions. To find
failed publications in the Lab's Log Analytics workspace, run this query:

```kusto
ContainerAppConsoleLogs
| where ContainerAppName == "<lab-container-app-name>"
| extend payload = parse_json(extract(@"(\{.*\})", 1, Log))
| where payload.event == "agent_publication_failed"
| project TimeGenerated, payload.agent_id, payload.operation, payload.error, payload.service_error
```

| Code | What it means | What to do |
| --- | --- | --- |
| `model_unavailable` | The template's model deployment doesn't exist in the Foundry project. Nothing was uploaded. | Deploy the model or change `agent_creation_models`. Then delete the failed record and create the agent again. |
| `operator_permissions_required` | Foundry returned 401 or 403 to the Lab's managed identity. | Review the identity's role on the Foundry project. The Lab never grants roles itself. Whether Foundry User alone is enough isn't confirmed; see [Test whether the Lab needs Foundry Project Manager](permissions.md#test-whether-the-lab-needs-foundry-project-manager). |
| `runtime_failed` | The hosted version was built but didn't become active. | Check `service_error` in the log and open the version in the Foundry portal. `CodeError` means the uploaded package was rejected. For example, Foundry reports "No Python dependency manifest found" when the ZIP entries have no regular-file mode bits. Delete the record, then create the agent again. |
| `publication_timeout` or `publication_unconfirmed` | The Lab couldn't confirm the outcome. Foundry work may still be running. | Select **Refresh status**, then **Resume setup** on the same record. Don't start a new creation. |
| `resource_changed` | The Foundry agent, its versions, or its route no longer match this record, often after a change made outside the Lab. | Inspect the agent in Foundry with an operator. The Lab stops making automatic changes. |
| `runtime_changed` | The runtime bundle changed, usually after a new Lab image, before this setup was published. | Delete the unused record and prepare a new setup. |
| `invalid_runtime_settings` | A saved hosted-runtime setting has an invalid value. | Ask an operator to inspect the saved record; the Lab stops rather than guessing or starting a publication. |
| `deletion_unconfirmed` | The Lab couldn't confirm that the hosted agent was removed. | Select **Delete created agent** again on the same record. If Foundry is still building or provisioning, it rejects deletion with 409 `agent_operation_running`, so wait a few minutes first. |
| `entra_creator_required` | Microsoft Entra sign-in is enabled, and the signed-in account is not in `allowed_creator_group_ids` or `allowed_creator_principal_ids`. | The user can keep reading and chatting. Ask an operator to add the user to an allowed Entra creator group if they should create or delete agents. |
| `entra_signin_required` | Microsoft Entra sign-in is enabled, but the Container Apps EasyAuth header was missing, malformed, inconsistent, or truncated by a group overage claim. | Refresh and sign in again. If the user belongs to many Entra groups, check that the app registration emits filtered security group claims or assign the user via `allowed_creator_principal_ids`. |

## Verification and honest status

Offline tests cover drafts, model choice for each template, strict inputs,
operator/Entra/origin checks, EasyAuth header parsing and fail-closed overage
handling, `created_by` attribution, owner-scoped saved conversations and
document reviews (including cross-user and legacy/unowned isolation),
break-glass key retirement, idempotency, single-flight/quota behavior,
persistence-before-mutation, restart recovery, owned routing/deletion, SDK
model/ZIP contracts, created-agent chat/history, native Terraform plan tests,
and desktop UI flows.
Continuous integration (CI) includes the runtime, Terraform, and API checks.

Those tests don't prove live Azure permissions, live Microsoft Entra app
registration or group-claim token issuance, private connectivity,
remote-build support, model availability, answer quality, or actual charges.
Complete the approved staging checks above and record the difference between
source availability, enabled configuration, and observed execution in the
[demo handoff](demo-handoff.md).

One private dev environment ran a live check with the pinned SDK.
Three templates, each on a different model deployment (`gpt-5.4`,
`gpt-5.4-mini`, and `gpt-4.1`), were published, answered a sample review, and
were deleted. In a second pass, the Medical bill reviewer, Insurance pre-approval
helper, Benefits renewal helper, and Supplier invoice reviewer templates
were published the same way. Each called its simulated lookups, the Lab
verified every tool call, each answer found the main problems planted in its
fictional sample, and all four agents were deleted. That shows the flow can
work there. It doesn't prove it works in another environment, subscription,
region, or SDK version.

On 2026-10-14, `workbench/live-check-creation.ps1 -Execute` ran against the
Lab's direct Container Apps address from a jump box, with one Insurance
pre-approval helper agent on `gpt-5.4`. The agent was ready in about
50 seconds, its sample answered in 27 seconds with both simulated lookups
verified, and 0 created agents remained after deletion. The script's delete
step returned `agent_changed` under Windows PowerShell 5.1, which dropped the
quotes around the `If-Match` value. The script now escapes them there, and a
retried delete with the fresh `_etag` succeeded. A second run the same day
repeated the flow over the API, saved the sample chat once to shared history,
re-opened it, then deleted the chat and the agent, which left 0 created
agents. That run didn't click through the browser UI.

## Related content

- [Terms used in these guides](README.md#terms-used-in-these-guides)
- [Agent names](README.md#agent-names)
- [The Lab](../workbench/README.md)
- [Document reviews](review-workflow.md)
