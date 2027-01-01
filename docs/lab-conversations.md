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

The Lab opens on **Benchmarks**, including a bare URL or empty hash. A build
with `VITE_LAB_LANDING=chat` opens on **Chat** (`/#chat`) instead.
Explicit `/#evaluate` and legacy `/#start` links open **Benchmarks**.
Bookmark `/#benchmarks/results` for **Benchmarks** > **Results**,
`/#benchmarks/pricing` for **Troubleshoot** > **Performance & pricing**,
`/#library` for **Browse agents**, `/#chat` for **Chat**, `/#voice` for **Voice
Live** (both also reached from actions on **Browse agents**), `/#build` for
**Agents** > **Design in plain English**, `/#create` for **Agents** > **Start
from a template**, `/#created` for **Agents** > **Published agents**,
`/#operations` for **Operations**, `/#architecture` (or `/#troubleshoot`) for
**Troubleshoot** > **Live map**, `/#logs` for **Request log**, and `/#history`
for **Recent chats** / **Shared history**. Older `/#experiments` and `/#performance` links
keep working. Unknown bookmarks (`/#agents`, `/#demos`, `/#reviews`,
`/#projects`, `/#addons`, and `/#review-...`) fall back gracefully to **Chat**.
Entering a view never publishes anything or invokes a model.

### Navigation and views

| UI label | What it does | Important limits |
| --- | --- | --- |
| **Benchmarks** (`/#benchmarks/run`, **Results**, **Compare**, **Trends**) | Set up an evaluation, read scorecards, compare saved runs, and see history. In the sidebar's **Benchmarks** section; unfolding it doesn't leave your page. | When running is disabled, an early notice links to the read-only reference reports in [Experiments](experiments.md). Starting a run is separately gated and cost-capped. |
| **Browse agents** (`/#library`) | Lists the flagship and Lab-published agents, with **Let the Lab choose** (**Auto-Route**) when eligible. Operators can enable or disable Chat for each deployed agent. Enabled rows offer **Try example** when a bundled example exists, otherwise **Chat**. **More actions** discloses **Voice** (supported samples only), **Evaluate**, and **Customize** when available. **New agent** opens **Design in plain English**. | Catalog availability isn't measured runtime health. Expected findings are examples to verify, not live model results. The Lab never sends a sample automatically. |
| **Chat** (`/#chat`) and **Voice Live** (`/#voice`) | **Chat** is a sidebar group with **Conversation** and **Voice Live**. When history is on, the three latest saved chats appear in it. **Chat** and **Voice Live** can also be opened from the library's **Chat** and **Voice** actions, and show a **Chat** \| **Voice Live** switch. | Same limits as the library: samples are never sent automatically. |
| **Auto-Route (`Let the Lab choose`)** | Optional routing mode in the **Chat** agent switcher when at least two standalone specialists are enabled for Chat. Chat still opens on a single agent. Classifies a bounded excerpt (`<= 400` chars) via the configured triage model. | Returns `direct` single-specialist dispatch over live SSE, parallel domain-scoped `multi` coordination across 2–3 specialists (with merged verified receipts and attributed `### <Specialist>` sections), or a conversational `clarify` turn with one-tap specialist chips. Triage timeouts or errors fall back to an enabled specialist. |
| **Agents > Design in plain English** (`/#build`) | Free-form **Agent designer** studio (**What do you want to build?**) paired with the [Split-Pane Live Agent Canvas](agent-creation.md#split-pane-live-agent-canvas-and-bundle-remix), draft testing, `.agent-bundle.zip` import/export, and inline publication. | Chat never edits an existing agent's tools, instructions, or runtime configuration. After the first reply, **Save** (when history is enabled) and **Export** appear in the header. Nothing saves automatically. Each message calls the model and may incur cost. When an idea is clear enough, the designer emits an **agent spec** card in the canvas with **Create this agent here** / **Review prompt-only agent** (when creation is on; publishes Hosted Agents for tool-using templates or zero-container native Foundry Prompt Agents for prompt-only setups after operator/Entra and cost confirmation) and **Test this draft first** (for template-matched specs when library previews are on). **More options** holds **Download agent spec**, **Download ready-to-deploy agent** (`.agent-bundle.zip`) and **Dictate edit**. |
| **Agents > Start from a template** (`/#create`) | Choose one of the flagship templates, describe a task, review the prepared setup and model selection, and publish after operator and cost confirmation. | Preparing a setup calls no Azure API and creates no resource. Publication requires operator/Entra authorization and cost confirmation. |
| **Agents > Published agents** (`/#created`) | Lists real `lab-demo-...` Foundry agents published from this Lab, showing publication stage, owner attribution (`created_by` when Entra sign-in is on), status refresh, resume, Chat launch, and deletion. | Ready agents also appear in **Browse agents**. Publication and deletion require operator authorization and explicit confirmation. |
| **New chat** | Starts a new Chat draft for the selected agent or Auto-Route. Available from every page, takes you to Chat, and puts the cursor in the message box. | Doesn't create an agent or submit a starter prompt. When you have unsaved messages or a draft you typed, the Lab asks before clearing them. An unedited example is replaced without asking. Saved history isn't deleted. |
| **Agent switcher** | Opens from the **Agent** button in the Chat header (hover text **Change agent**). Switch between **Auto-Route**, enabled deployed agents, and **Agent designer** without leaving Chat. | Switching agents starts a new chat. When you have unsaved messages or a draft you typed, the Lab names the target and asks first. Saved history isn't deleted. Templates marked **Not yet reviewed** pass offline tests but aren't signed off live. |
| **Library preview & template APIs** | Runs a built-in template definition directly on the Lab's model deployment (used by **Design in plain English** and **Test this draft first**). Backend catalog and scorecard contracts remain available at `GET /api/agent-templates` and `GET /api/agent-scorecards` (see [library scorecards](reference/library-scorecards.md)). | Private mode only, and only when `WORKBENCH_LIBRARY_PREVIEW_ENABLED` isn't `false` and a creation model is configured. Uses built-in read-only sample lookups with bounded tool loops. Template previews can't be saved to history, while Agent designer conversations can be explicitly saved. Each message calls the model and may incur cost. |
| **Recent chats / Shared history** (`/#history`) | Under **Developer tools**. Lists, reopens, and deletes saved conversations. Labeled **Recent chats** when Entra sign-in is on, or **Shared history** when it's off. | With sign-in off (`entra_auth_enabled = false`), everyone with workspace access can read, modify, and delete saved conversations. With Entra sign-in (the Terraform default), saved chats are scoped to the signed-in account. |
| **Operations** (`/#operations`) | Under **Developer tools**. Shows live and cached readiness for the Lab, **Foundry** (per-agent probes over Private Endpoint), **Cosmos DB**, and the **MCP tool plane**, with **Run live check** (`GET /api/health/dependencies?refresh=1`), agent counts, and this tab's latest requests and tokens. | Reads cached `GET /api/health/dependencies` status (refreshed every minute) or runs an on-demand live probe via `?refresh=1` (5-second cooldown), making no model calls. Request and token numbers cover this browser tab only and clear on refresh. |
| **Troubleshoot** (`/#architecture` / `/#troubleshoot`) | Unfold **Troubleshoot** in the sidebar (your page stays put), then select **Live map**. Opens the **Live Troubleshooting Map**: live service health chips with **Run live check** (`GET /api/health/dependencies?refresh=1`), current-tab fault tracing from recent requests, and the Interactive Architecture & Traffic Flow Explorer. | Live probes run server-side with zero model calls. Recent-request fault traces come from this browser tab only and clear on refresh. **Watch this request** on a reply opens that exact request here. Its packet animation is illustrative; **Recorded stages** plays the server-recorded triage and specialist times at their recorded durations, with **Pause** and replay. |
| **Performance & pricing** (`/#benchmarks/pricing`) | Under **Troubleshoot**, always visible. Shows browser-session request counts, average and 90th-percentile latency, recent requests, and reported token totals with an optional estimate from rates you enter. | Excludes local preview calls, clears on refresh, and isn't a fleet-wide metric or model-quality score. Replies without complete token counts are excluded from totals; if none have complete counts, the estimate is unavailable, not zero. Positive estimates below 0.0001 display as `<0.0001`, in the currency of your rates. Failed, stopped, and timed-out requests are excluded from the estimate even though they may incur charges. Rates stay in this browser. The same rates are applied to all models, even when their prices differ or Router selects different models. The estimate prices cached input at the full rate and isn't invoiced spend. |
| **Token counts and models** | Non-designer replies show reported tokens next to elapsed time, with input, cached, output, and reasoning counts under **Execution details**. Previews and **Design in plain English** show the requested deployment and each call's reported model and token counts. | A reported model name may be an alias and doesn't by itself prove which model served a request. Missing or invalid names are labeled, not guessed. Hosted-agent counts come from the answering agent's response; the Lab doesn't claim model-by-model attribution for them. Saved designer details are stored values, not reverified when reopened. |
| **Request log** (`/#logs`) | Under **Developer tools**. Lists this tab's live requests with outcome, elapsed time, and the server `request_id` reference. | Doesn't store message text, excludes local preview calls, and clears on refresh. It isn't the server log. |

### Prebuilt and created agents

| Agent or entry | Runtime &amp; availability | Behavior |
| --- | --- | --- |
| **Customer Support** (`customer-support-escalation`) | Hosted Agent (`customer-support-escalation-agent`), default visible flagship. | Chat + **Voice Live** escalation triage with local UTC elapsed-time math, credit-cap routing, and `UNSENT DRAFT` replies. |
| **Finance & Billing** (`finance-contract-control`) | Hosted Agent (`finance-contract-control-agent`), visible flagship. | Customer billing disputes (`ACCT-BILL-501`) and vendor invoice checks (`MSA-DEMO-310`) with deterministic `Decimal` variance math and term-conflict separation. |
| **Document Assistant** (`document-intake`) | Native Foundry Prompt Agent (`document-intake-prompt-agent`, `PromptAgentDefinition`, no container), visible flagship. | Grounded policy/document Q&A and verbatim field extraction with exact citations, explicit blank (`null`) missing values, and zero external tools. |
| **Purchasing & Orders** (`purchasing-order-assistant`) | Hosted Agent, MCP-backed (`purchasing-order-assistant-agent`), visible flagship. | Chat + **Voice Live** purchasing & order checks with local/MCP catalog, quote, and budget math, anti-split-order blocks, 3-quote bid checks, and `UNSENT DRAFT` purchase requests. |
| Ready created agents | Listed under **Agents** > **Published agents** (`/#created`) and in **Browse agents**. | An operator can enable the ready Hosted or native Foundry Prompt Agent for **Chat**. |

Prebuilt flagship agents and Lab-published agents are distinguished in the
catalog and under **Developer setup details**, which shows unchanged catalog
IDs, runtime names, expected tool bindings, and configuration sources (including
optional coordinator profiles if an operator configures one). If agent creation
isn't turned on, the Lab offers only the existing prebuilt agents.

#### Choose which agents can answer in Chat

1. Open **Browse agents** and choose **Enable for Chat** on a built-in agent or
   a ready agent published in the Lab. A private Lab starts with both disabled
   until an operator enables them. A publication becoming ready doesn't enable
   it automatically.
2. Chat opens directly on one enabled agent: the configured default agent if
   it's enabled, otherwise the first enabled one. Enable at least two
   standalone agents to add **Let the Lab choose** (Auto-Route) to the agent
   switcher. Enabling more agents doesn't switch an open chat. An agent
   can use its own tools and still qualify; a coordinator that delegates to
   other agents is not an Auto-Route target or fallback.
3. Choose **Disable for Chat** to remove an agent from the chooser, routing,
   and fallback for new turns. Previously admitted turns may finish. Saved
   conversations and the underlying Foundry deployment are unchanged.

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
reverified.

### Starters and guidance

| UI label | What it does |
| --- | --- |
| **Try a sample agent** | On the empty Chat start screen, opens **Browse agents**. Each ready-made agent there shows the actions it supports, such as **Chat**, **Try example**, **Voice**, **Evaluate** and **Customize**. |
| **Import an agent** | On the empty Chat start screen (when the designer is on), opens the file chooser for an exported `.agent-bundle.zip` or `.foundry-agent.json` and loads it into the **Live Agent Canvas** to review and remix. Nothing is published and nothing in the file runs. |
| **Try example** | On **Browse agents**, opens a new chat and fills the composer with that agent's sample input without submitting. |
| **Help me get started** | Asks what to supply and what the selected agent will do. It doesn't explain how to create an agent. |
| **About this agent** | In the Chat header, opens an on-demand popover explaining what to give the agent, what it returns, how it works, what it won't do, and the reply limit—keeping full width for the conversation. |

Starter prompts fill the composer without submitting. You choose **Send**. In local preview there is no **Send**, because no model is called; **Copy prompt** copies the message so you can use it in a connected Lab.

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
receipts, while `clarify` turns pair a short conversational prompt with one-tap
specialist chips. Runtime names, tool bindings, and receipt verification remain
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

If Foundry rejects a hosted follow-up's structured history before any output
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
