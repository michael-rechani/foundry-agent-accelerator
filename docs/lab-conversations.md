# Lab chat, saving, and limits

[Home](../README.md) / [Docs](README.md) / [The Lab](../workbench/README.md) / Chat, saving, and limits

This page is part of the [Lab guide](../workbench/README.md). It covers how
Chat, the agent catalog, starters, saved conversations, retention, request
limits, and configuration loading behave.

## In this guide

- [Navigation and views](#navigation-and-views)
- [Prebuilt and created agents](#prebuilt-and-created-agents)
- [Choose which agents can answer in Chat](#choose-which-agents-can-answer-in-chat)
- [Starters and guidance](#starters-and-guidance)
- [Saving, retention, and receipts](#saving-retention-and-receipts)
- [Limits and request behavior](#limits-and-request-behavior)
- [Continue in a new chat](#continue-in-a-new-chat)
- [Configuration loading](#configuration-loading)

## Conversations

The Lab opens on **Chat** (`/#chat`) at a bare URL or empty hash. Build with
`VITE_LAB_LANDING=benchmarks` to open on **Benchmarks** instead.
Explicit `/#evaluate` and legacy `/#start` links open **Benchmarks**.
Bookmark `/#benchmarks/results` for **Benchmarks** > **Results**,
`/#benchmarks/pricing` for **Troubleshoot** > **Performance & pricing**,
`/#library` for **Browse agents**, `/#chat` for **Chat**, `/#voice` for **Voice
Live** (both also reached from actions on **Browse agents**), `/#build` for
**Agents** > **Design**, `/#create` for **Agents** > **Quick start**,
`/#created` for **Agents** > **Published**,
`/#operations` for **Operations**, `/#architecture` (or `/#troubleshoot`) for
**Troubleshoot** > **Live map**, `/#logs` for **Request log**, and `/#history`
for **Recent chats** / **Shared history**. Older `/#experiments` and `/#performance` links
keep working. Unknown bookmarks (`/#agents`, `/#demos`, `/#reviews`,
`/#projects`, `/#addons`, and `/#review-...`) fall back gracefully to **Chat**.
Entering a view never publishes anything or invokes a model.

When at least two standalone specialists are eligible for routing, Chat starts on
**Auto-Route**. Say hello, ask how routing works, or describe a task. You
don't have to pick an agent. To talk to one directly, choose it in the
header. To see a sample or bring your own agent, use the
[shortcuts below the message box](#starters-and-guidance).

**Agents > Design** opens a separate conversation. Move between **Chat** and
**Design** in this tab without losing unsent text, attachments, or the design
canvas. **Resume design** returns to that work from the Chat start screen.
**New chat** resets only Chat; **New design** resets only Design. Save completed
messages explicitly when history is enabled. Unsent drafts and test results
don't survive a reload.

### Navigation and views

| UI label | What it does | Important limits |
| --- | --- | --- |
| **Benchmarks** (`/#benchmarks/run`, **Results**, **Compare**, **Trends**) | Set up an evaluation, read scorecards, compare saved runs, and see history. In the sidebar's **Benchmarks** section; unfolding it doesn't leave your page. | When running is disabled, an early notice links to the read-only reference reports in [Experiments](experiments.md). Starting a run is separately gated and cost-capped. |
| **Agents > Browse** (`/#library`) | Lists built-in agents, Lab publications and linked Foundry versions, with **Auto-Route** when eligible. Choose **Chat** to talk to an agent or **Customize** for an editable copy of a built-in. **More actions** holds examples, **Voice**, and **Evaluate** where supported. Operators control Chat availability and routing for linked versions. | Catalog availability isn't measured runtime health. Expected findings are examples to verify, not live model results. The Lab never sends a sample automatically. |
| **Chat** (`/#chat`) and **Voice Live** (`/#voice`) | **Chat** is a sidebar group with **Conversation** and **Voice Live**. When history is on, the three latest saved chats appear in it. **Chat** and **Voice Live** can also be opened from the library's **Chat** and **Voice** actions, and show a **Chat** \| **Voice Live** switch. | Same limits as the library: samples are never sent automatically. |
| **Auto-Route** | Selected for new chats when available. It can reply in chat (`clarify`), route to one specialist (`direct`), or coordinate 2–3 in parallel with separate answers and combined receipts (`multi`). | The triage model sees up to 400 characters from your latest message, not the full conversation. Include the task and key details in that message. Triage timeouts or errors fall back to an enabled specialist. |
| **Agents > Design** (`/#build`) | Describe a task and refine it through conversation. The [Live Agent Canvas](agent-creation.md#split-pane-live-agent-canvas-and-bundle-remix) shows revisions, draft testing, bundle import/export, and **Review & publish** when available. | In a connected Lab, messages and tests may incur model costs. **Test draft** runs cases for matched templates; **Try a message** tests prompt-only instructions. Neither publishes. Publication requires authorization and separate cost confirmation. |
| **Agents > Quick start** (`/#create`) | Describe the task or pick a template. Select **Prepare draft**, edit the setup, then test it when previews are enabled. | Preparing a draft makes no model call and creates no resource. Publication requires operator/Entra authorization and cost confirmation. |
| **Agents > Published agents** (`/#created`) | Lists real `lab-demo-...` Foundry agents published from this Lab, showing publication stage, owner attribution (`created_by` when Entra sign-in is on), status refresh, resume, Chat launch, and deletion. | Ready agents also appear in **Browse agents**. Publication and deletion require operator authorization and explicit confirmation. |
| **New chat** | Starts a fresh conversation on **Auto-Route** when available and focuses the message box. Reopening a saved chat restores its own selection instead. | The Lab asks before clearing unsaved messages, attachments, or text you typed. An unedited example is replaced without asking. Saved history isn't deleted. |
| **Agent switcher** | Select the name in the Chat header. Before your first turn, switching between **Auto-Route** and a deployed agent keeps your text and attachment. | Other switches start a new chat and ask before discarding unsaved work. Library previews are separate. Templates marked **Not yet reviewed** pass offline tests but aren't signed off live. |
| **Library preview & template APIs** | Runs a built-in template definition directly on the Lab's model deployment (used by **Design** and **Test draft**). Backend catalog and scorecard contracts remain available at `GET /api/agent-templates` and `GET /api/agent-scorecards` (see [library scorecards](reference/library-scorecards.md)). | Private mode only, and only when `WORKBENCH_LIBRARY_PREVIEW_ENABLED` isn't `false` and a creation model is configured. Uses built-in read-only sample lookups with bounded tool loops. Template previews can't be saved to history, while Agent designer conversations can be explicitly saved. Each message calls the model and may incur cost. |
| **Recent chats / Shared history** (`/#history`) | Under **Chat**. Lists, reopens, and deletes saved conversations. Saved designs reopen in **Design**. Labeled **Recent chats** when Entra sign-in is on, or **Shared history** when it's off. | With sign-in off (`entra_auth_enabled = false`), everyone with workspace access can read, modify, and delete saved conversations. With Entra sign-in (the Terraform default), saved chats are scoped to the signed-in account. |
| **Operations** (`/#operations`) | Under **Developer tools**. Shows live and cached readiness for the Lab, **Foundry** (per-agent probes over Private Endpoint), **Cosmos DB**, and the **MCP tool plane**, with **Run live check** (`GET /api/health/dependencies?refresh=1`), agent counts, and this tab's latest requests and tokens. | Reads cached `GET /api/health/dependencies` status (refreshed every minute) or runs an on-demand live probe via `?refresh=1` (5-second cooldown), making no model calls. Request and token numbers cover this browser tab only and clear on refresh. |
| **Troubleshoot** (`/#architecture` / `/#troubleshoot`) | Unfold **Troubleshoot** in the sidebar (your page stays put), then select **Live map**. Opens the **Live Troubleshooting Map**: live service health chips with **Run live check** (`GET /api/health/dependencies?refresh=1`), current-tab fault tracing from recent requests, and the Interactive Architecture & Traffic Flow Explorer. | Live probes run server-side with zero model calls. Recent-request fault traces come from this browser tab only and clear on refresh. **Watch this request** on a reply opens that exact request here. Its packet animation is illustrative; **Recorded stages** plays the server-recorded triage and specialist times at their recorded durations, with **Pause** and replay. |
| **Performance & pricing** (`/#benchmarks/pricing`) | Under **Troubleshoot**, always visible. Shows browser-session request counts, average and 90th-percentile latency, recent requests, and reported token totals with an optional estimate from rates you enter. | Excludes local preview calls, clears on refresh, and isn't a fleet-wide metric or model-quality score. Replies without complete token counts are excluded from totals; if none have complete counts, the estimate is unavailable, not zero. Positive estimates below 0.0001 display as `<0.0001`, in the currency of your rates. Failed, stopped, and timed-out requests are excluded from the estimate even though they may incur charges. Rates stay in this browser. The same rates are applied to all models, even when their prices differ or Router selects different models. The estimate prices cached input at the full rate and isn't invoiced spend. |
| **Token counts and models** | Expand **Reply details** for activity and timing. **Developer tools** exposes technical metadata, including reported token counts and model details where available. | A reported model name may be an alias and doesn't by itself prove which model served a request. Missing or invalid names are labeled, not guessed. Hosted-agent counts come from the answering agent's response; the Lab doesn't claim model-by-model attribution for them. Saved designer details are stored values, not reverified when reopened. |
| **Request log** (`/#logs`) | Under **Developer tools**. Lists this tab's live requests with outcome, elapsed time, and the server `request_id` reference. | Doesn't store message text, excludes local preview calls, and clears on refresh. It isn't the server log. |

### Prebuilt and created agents

| Agent or entry | Runtime &amp; availability | Behavior |
| --- | --- | --- |
| **Customer Support** (`customer-support-escalation`) | Hosted Agent (`customer-support-escalation-agent`), default visible flagship. | Chat + **Voice Live** escalation triage with local UTC elapsed-time math, credit-cap routing, and `UNSENT DRAFT` replies. |
| **Finance & Billing** (`finance-contract-control`) | Hosted Agent (`finance-contract-control-agent`), visible flagship. | Customer billing disputes (`ACCT-BILL-501`) and vendor invoice checks (`MSA-DEMO-310`) with deterministic `Decimal` variance math and term-conflict separation. |
| **Document Assistant** (`document-intake`) | Native Foundry Prompt Agent (`document-intake-prompt-agent`, `PromptAgentDefinition`, no container), visible flagship. | Grounded policy/document Q&A and verbatim field extraction with exact citations, explicit blank (`null`) missing values, and zero external tools. |
| **Purchasing & Orders** (`purchasing-order-assistant`) | Hosted Agent, MCP-backed (`purchasing-order-assistant-agent`), visible flagship. | Chat + **Voice Live** purchasing & order checks with local/MCP catalog, quote, and budget math, anti-split-order blocks, 3-quote bid checks, and `UNSENT DRAFT` purchase requests. |
| Ready created agents | Listed under **Agents** > **Published agents** (`/#created`) and in **Browse agents**. | An operator can enable the ready Hosted or native Foundry Prompt Agent for **Chat**. |
| Linked Foundry versions | A released Prompt or hosted version from the connected project, listed by name and version in **Browse agents**. | [Add a tested version to Chat](lab-evaluations.md#add-a-tested-version-to-chat) without publishing. **Evaluate** selects that exact version. |

Prebuilt flagship agents and Lab-published agents are distinguished in the
catalog and under **Developer setup details**, which shows unchanged catalog
IDs, runtime names, expected tool bindings, and configuration sources (including
optional coordinator profiles if an operator configures one). Linking an
existing version requires Chat management permission, not agent creation.

#### Choose which agents can answer in Chat

1. Open **Browse agents** and choose **Enable for Chat** on a built-in agent or
   a ready agent published in the Lab. A private Lab starts with both disabled
   until an operator enables them. A publication becoming ready doesn't enable
   it automatically.
2. For a linked version, **Direct Chat only** is the default. Choose
   **Include in Auto-Route** only if the version may receive messages even
   when a user doesn't select it. **Remove from Auto-Route** keeps direct Chat
   available. Neither routing nor its fallback uses a direct-only link.
3. With at least two eligible standalone agents, new chats start on
   **Auto-Route**. Otherwise, Chat uses the configured default if enabled,
   then the first enabled agent. If none are enabled, Chat explains how to
   get started. An untouched chat follows availability changes; choosing an
   agent or starting a draft keeps that selection. Agents with their own
   tools qualify, but coordinators that delegate to other agents don't.
4. Choose **Disable** to remove an agent from the chooser, routing and
   fallback for new turns. Previously admitted turns may finish. Saved
   conversations remain readable. Disabling a link clears its routing
   consent; **Enable** checks the version again and restores direct Chat
   only. Neither operation changes the Foundry deployment.

The Lab stores the shared settings in the existing Cosmos DB container, scoped
to its Foundry project, without the 30-day conversation expiry. The existing
agent management policy controls who may change them: an allowed Entra creator,
the operator key where configured, or explicit private presenter mode. With
no storage or no saved choice the private Lab does not enable agents by default.
Local preview continues to show recorded examples without model calls.

Terraform `visible_agents` (or `WORKBENCH_VISIBLE_AGENTS`) controls the
built-in catalog, not the Chat allowlist. The availability controls don't
change Voice, draft previews, Evaluate settings, or Foundry resources. They
control which agent the Lab starts, not tools or delegation configured inside
an agent's Foundry deployment.

**Developer setup details** shows unchanged catalog IDs, runtime names, expected
tool bindings, and configuration sources. These describe configured
capabilities, not observed execution. Each answer has a collapsed **How I got
this** panel inside the folded turn activity drawer. Its steps come only from
the answer's receipts, in plain words such as **Asked Customer Support**
or **Looked up the contract or billing agreement**, followed by **Wrote the answer**. Each step is **Confirmed**, **Not confirmed**,
or **Saved earlier** (reopened from shared history and not checked again). A
step asks another agent only when the receipt targets a different agent. A
created agent's lookups against its own runtime name read as lookups. Answers
without receipts say no lookups or other agents were recorded. When an answer
coordinated multiple specialists (via Auto-Route `multi` or an optional
coordinator profile), its heading also shows a short **Asked ...** or
**Coordinated: ...** line naming them; the full list is in **Details**. With
**Developer tools** on, each step also shows its tool and target, and the last
step shows the time and reported token usage. A confirmed step only shows that
the expected target was called. It doesn't prove the findings are correct. Check
response execution details and receipts, because stored receipts aren't
reverified. **Linked Foundry agents** keep their own tools, which can take
real actions. The Lab can't verify those calls, even in a combined reply
with receipts from other specialists. No Lab receipts doesn't mean no tools ran.

### Starters and guidance

| UI label | What it does |
| --- | --- |
| **Try Auto-Route** | Loads an editable routing example. With two supported built-ins, it combines two tasks so you can see which specialists answer. |
| **Built-in examples** | Shows an example for each eligible built-in agent. Choosing one fills the message box and keeps **Auto-Route** selected. |
| **Import an agent** | **From a file** opens [an instructions-only draft](agent-creation.md#split-pane-live-agent-canvas-and-bundle-remix) in Design. **Already in Foundry** opens [Quick Check](lab-evaluations.md#add-a-tested-version-to-chat) in a private Lab with evaluations enabled. Only available sources appear. Neither choice publishes or sends a message. |
| **Choose agent** | On the single-agent start screen, opens **Browse agents**. You can also open **Agents > Browse** from the sidebar. |
| **Load example prompt** | Under **More actions** in Browse, opens a new chat and fills the composer with that agent's sample input without submitting. |
| **Help me get started** | Asks what to supply and what the selected agent will do. It doesn't explain how to create an agent. |
| **About this agent** | In the Chat header, opens an on-demand popover explaining what to give the agent, what it returns, how it works, what it won't do, and the reply limit—keeping full width for the conversation. |

Auto-Route examples and suggested follow-ups keep text you've already typed.
Edit the message, then press Enter or select **Send**. In local preview,
**Copy prompt** replaces **Send**. You can inspect an imported draft there,
but live replies and testing require a connected Lab.

While a reply is pending, the message box stays editable so you can write the next message. **Stop waiting** replaces **Send**, and pressing Enter doesn't send until the reply arrives. A failed send restores the message only when the box is empty, so it never overwrites something you typed meanwhile. First answers on the hosted agents typically take 15 to 20 seconds, and up to about 30 when the hosted agent is cold (the Foundry sandbox is still starting). **Document Assistant** (a native Foundry Prompt Agent) needs no container warm-up and answers in about 5 seconds. The maintainers' Lab measured median first answers of about 14 to 19 seconds for the three hosted agents and about 9 to 14 seconds for follow-ups (Dec 2026, in [`latency-expectations.ts`](../workbench/frontend/src/latency-expectations.ts)). Your times vary with model load and region, so treat these as expectations, not guarantees. The Lab shows a wait hint after 7 seconds. See [agent session warm-up](#limits-and-request-behavior) for what shortens the first wait.

Wide tables in a reply keep whole words in each cell and scroll sideways inside the reply instead of squeezing the columns. The reminder to check an answer appears on each reply except the one to **Help me get started**, which only describes what the agent can do.

An empty chat shows the input/output guidance once, in the main column with the
example tasks; the side column leaves it out until the first reply. Ordinary checklist replies
lead with a short takeaway and one matrix row per supplied criterion, using
**Met**, **Not demonstrated**, or **Unclear**. Missing evidence isn't automatic
noncompliance. Case replies keep source references beside the claims they
support. Both ask questions only when needed and leave the decision to a person. Structured document-review schemas are unchanged.

Auto-Route replies (and any optional coordinator-profile replies) display each
specialist's catalog label (for example **Customer Support**, **Finance &
Billing**, **Document Assistant**, or **Purchasing & Orders**). Multi-specialist
Auto-Route turns combine attributed `### <Specialist>` sections with merged
receipts. A conversational reply shows **No specialist called** and offers
the same shortcuts as the start screen. It still uses the triage model.
Runtime names, tool bindings, and receipt verification remain
inspectable under **How I got this** and **Execution details**. Agent
instruction and output-integrity changes take effect only after you publish a
new agent version. Rebuilding the Lab alone doesn't change deployed agents.

### Saving, retention, and receipts

**Save to shared history** keeps completed designer or ready-agent exchanges for
everyone with Lab access. Choose it again after adding replies. **Export
conversation** instead downloads the full completed dialogue, including any
spec text and the current unsent draft, as a local JSON file; it shares nothing
and makes no model call. **Download agent spec**, under **More options** on the
spec card, downloads only the proposed
agent definition, not the conversation. It is a draft with a model placeholder
and an empty tools list; any listed lookup needs and document sources are
descriptive only and must be configured separately in Foundry. Review and test
the result there before relying on it. For a spec without a matching template,
**Review prompt-only agent** may be available in the Lab. It uses separate
cost confirmations for an optional try and for [publishing in the shared
Lab](agent-creation.md#what-a-participant-can-do), and attaches no tools or
sources. **Download ready-to-deploy agent** instead builds
a file you can deploy to your own Foundry project, even when the spec matches no
template. The Lab builds it itself, so it makes no model call and costs
nothing, and nothing is sent to Foundry. The agent follows the spec's
instructions like a plain chat assistant. It can't look anything up or read
documents, and it doesn't have the Lab's built-in safety rules. Check it over,
then use `hosted-agents/bundle.py inspect` to confirm the file and
`bundle.py deploy` to put it in a project you control (see
[portable agent bundles](../hosted-agents/README.md#portable-agent-bundles)). It
needs library previews on, like the Agent designer.
Visiting another Lab page preserves the current chat in this browser tab;
refreshing or closing the tab loses anything not saved or exported.

| Item | Saved? | How long | Notes |
| --- | --- | --- | --- |
| Unsaved draft | No. | Browser memory only. | Browser navigation warns about unsaved work where supported. It can't prevent data loss from a browser crash or forced close. |
| Saved conversation | Yes, after the user selects the Save icon. | Expires 30 days after its last update. | Nothing saves automatically. Answer ratings (**Helpful** or **Not helpful** and an optional reason of up to 200 characters) are saved with it; earlier answers kept by **Try again** are not. |
| Export | Download only. | User-controlled. | Export includes completed exchanges and the current draft. |
| Saved/read receipt flags | Yes, with verification flags cleared. | Same as the conversation. | Reopened receipts display `Stored / not reverified`, and their **How I got this** steps display **Saved earlier**. Live response receipts are checked separately against correlated tool calls and expected targets. |

Deletion and time to live (TTL) remove active documents. The account's backup
retention is separate and isn't immediate secure erasure. Foundry requests use
`store=false`, and the Save command alone controls Cosmos persistence. Stored
transcripts and receipts are editable workspace data, not an immutable audit
trail.

### Limits and request behavior

| Limit | Value | Behavior |
| --- | --- | --- |
| Saved conversation size | Up to 11 completed exchanges and a 512 KiB save-request limit. | Optimistic ETag checks reject conflicting updates. The shared partition is for a small prototype, not a multi-tenant design. |
| Model request context | Up to 10 prior exchanges plus the new question. | The request is bounded by 60,000 characters and a 64 KiB JSON request. Saving a transcript doesn't increase the model-context limit. |
| Truncation | None. | The Lab doesn't silently truncate or summarize input. |
| Composer height | Up to 240 pixels or 25% of viewport height. | **Conversation limits** shows Unicode characters, UTF-8 JSON bytes, and completed replies. Warnings identify the exhausted limit. |
| History wait | Browser waits up to 45 seconds. | A timed-out history request doesn't clear local work. An interrupted save may have completed remotely; check **Shared history** before repeating it. |
| Stop waiting | Browser wait only. | Cancellation doesn't guarantee remote agent execution stopped. The Lab doesn't retry a stopped request. |
| Agent session reuse | Up to 25 minutes after the last use, per chat and agent. | Follow-ups in the same chat reuse that chat's Foundry agent session, which skips the cold start of a new sandbox. Each completed turn extends the window. The browser sends a random chat ID, and the Foundry session ID stays in server memory until the window ends or the Lab restarts. A new, reopened, or continued chat starts a new session, and a failed request discards its session and deletes it in Foundry. If the reused session fails before any output appears, the Lab tries the message once more on a new session. Reuse doesn't carry history. The browser still sends the bounded conversation each turn. A reused session stays on the agent version that created it, so a newly deployed version applies to new chats or after the chat has been idle for the window. Locally, set `WORKBENCH_SESSION_REUSE_SECONDS` from 0 to 3600 (default 1500); `0` turns reuse off. Keep it under the session idle timeout the agents are published with (30 minutes). |
| Agent session warm-up | One background call per chat and agent, up to 10 a minute. | When a chat opens on a Lab hosted agent, or you pick one, the browser asks the Lab to start that chat's Foundry session early. This makes no model call, so it costs no tokens. The first message then skips most of the cold start (about 4 to 5 seconds in our measurements) and uses the ready session. If the session is still starting, the first message waits up to 6 seconds for it. A failed warm-up changes nothing: the first message starts its own session as before. Prompt agents, previews and the Agent Designer are not warmed. Auto-route warms only its fallback agent (the first coordinator, else the first specialist), because the router picks the real agent per question. Each page opens at most 6 warm-ups in 25 minutes. A warm session that you never use expires in Foundry. Warm-up needs private mode and `WORKBENCH_SESSION_REUSE_SECONDS` above 0. Set `WORKBENCH_SESSION_WARM_ENABLED=false` to turn it off. |

**Linked versions never use warm or reused sessions.** Each turn, including
an Auto-Route turn, checks the released version again. Prompt agents use a
versioned reference. Hosted agents need an exclusive route and a fresh pinned
session; the Lab waits for the response to identify that session before
displaying text. If verification fails, the Lab doesn't retry on another
version. The conversation still supplies its bounded history on each turn.

For other hosted agents, if Foundry rejects a follow-up's structured history before any output
appears, the Lab retries once on a fresh session with the same conversation
as plain text. It doesn't start a third attempt if the retry also fails.

Save state and expandable **Conversation limits** appear after the first reply, or
earlier when a draft reaches half of a limit. They don't add status rows to an
empty chat.

### Continue in a new chat

**Continue in a new chat** previews an editable draft from the last exchange and
any unsent follow-up. Earlier exchanges aren't carried over. The Lab labels
previous output as unverified context, not a verified receipt.

Confirming starts an empty conversation with that draft. It doesn't submit the
draft or alter saved history. Cancel keeps the original conversation. Save
or export unsaved source messages first.

With the keyboard, Cancel and Escape put focus back on the **Continue in new
chat** button. Starting the new chat puts it in the message box, ready for the
draft.

### Configuration loading

Configuration loads with a 15-second bootstrap deadline and a **Retry** action.
Invalid configuration disables execution. Retrying keeps any draft you typed.
A failed request says what happened and what to do next, shows the HTTP status and
the `x-azure-ref` or request reference when there is one, and offers **Copy details**
for support. When the Lab is busy, **Retry** counts down the wait the service
asked for. Replies that take longer than usual show a hint. Long questions collapse
to a few lines with **Show more**.
A review deadline expiring and you canceling each get their own message and
performance outcome. Neither retries a model request automatically.

## Related content

- [The Lab](../workbench/README.md)
- [Lab pages and access](lab-pages-and-access.md)
- [Lab diagnostics and troubleshooting](lab-diagnostics.md)
- [Documentation index](README.md)
