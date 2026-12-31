# Lab pages and access

[Home](../README.md) / [Docs](README.md) / [The Lab](../workbench/README.md) / Pages and access

This page is part of the [Lab guide](../workbench/README.md). It walks through
each page of the Lab and the demonstration scenarios you can start from. It also
says who can reach the Lab and what they share.

## In this guide

- [Pages](#pages)
- [Screenshots](#screenshots)
- [Choose one demonstration](#choose-one-demonstration)
- [Access](#access)
- [Who can open the Lab and what do they share](#who-can-open-the-lab-and-what-do-they-share)
- [Turn on Entra sign-in](#turn-on-entra-sign-in)

## Pages

Workspace navigation updates the URL, so reloading, copying a page link, and
browser Back/Forward follow the page you selected. The Lab opens on
**Benchmarks** (`/#benchmarks`) at a bare URL or empty hash. Set
`VITE_LAB_LANDING=chat` in the frontend build environment for a Chat-first
installation. Explicit links always take precedence. `/#evaluate` and
`/#start` redirect to `/#benchmarks/run`; `/#experiments`, `/#trends`, and
`/#performance` redirect to `/#benchmarks/results`, `/#benchmarks/history`,
and `/#benchmarks/pricing` respectively. Other page links include
`/#library` (**Agents** > **Browse agents**),
`/#chat` (**Chat** > **Conversation**), `/#voice` (**Chat** > **Voice Live**),
`/#build` (**Agents** > **Design in plain English**),
`/#create` (**Agents** > **Start from a template**), `/#created`
(**Agents** > **Published agents**), `/#architecture` or `/#troubleshoot`
(**Troubleshoot** > **Live map**, directly reachable even when **Developer
tools** is off), `/#infrastructure` (**Troubleshoot** > **Architecture**), `/#operations`
(**Operations**), `/#logs` (**Request log**), and `/#history`
(**Recent chats** / **Shared history**). Older bookmarks keep working. Unknown
bookmarks (`/#agents`, `/#demos`, `/#reviews`, `/#projects`, `/#addons`, and
`/#review-...`) fall back gracefully to **Chat**.

The sidebar has four sections. Click a section to unfold or fold its pages;
this doesn't leave the page you're on. Then select a page. The section that
holds the current page opens by itself, and the Lab doesn't remember which
sections you unfolded.

| Section | What's in it |
| --- | --- |
| **Benchmarks** | **Overview**, **Results**, **Compare**, and **Trends**. The **New benchmark** button sits above the sections, and **Improve** opens from **Results** or **Compare**. |
| **Agents** | **Browse agents**, **Design in plain English**, **Start from a template**, and **Published agents**. |
| **Chat** | **Conversation**, **Voice Live**, and your latest saved chats. |
| **Troubleshoot** | **Live map**, **Performance & pricing**, **Architecture** (the infrastructure map), and, with **Developer tools** on, a **Developer tools** subsection for diagnostics. |

See the
[Benchmarks overview screenshot](images/screenshots/lab-benchmarks-overview-dark.png).

- **Benchmarks:** Start a new benchmark or a Quick Check, or inspect existing
  results. Until a
  first Quick Check finishes, the overview shows a **Get started** checklist
  built from what the Lab reports right now: whether running is turned on,
  whether Foundry agents were found, whether you've picked an agent and
  version, and whether a run has finished with results. A step is marked done
  only when the Lab's data shows it. While the data is loading, or the Lab
  reports a problem, the step says so instead of guessing. A blocked step shows
  the Lab's own reason and who can fix it. For example, the Lab's managed
  identity needs the **Foundry User** role on the project. Where it helps, the
  step also offers a reload, a Foundry link, or a Lab agent to test instead.
  After the first finished run, the checklist becomes **What to do next**:
  open the latest result, run a fuller check, compare in Trends, or export.
  A new benchmark goes through these steps: connect, configure, run, then read
  the results. Connecting discovers agents and released versions in the configured Foundry
  project using the existing read-only discovery API. It suggests the latest
  version Quick Check can run, and explains why a version can't run. Configuring
  keeps that target while you choose cases, enter any words the answer must
  contain, and review the cost. For a first run against a Foundry agent,
  **Use starter questions** adds three general questions. They only check that
  the agent answers, not whether it's right. Run shows a short summary of what
  Configure set up (the targets, the questions or suite, how many times each is
  asked) with the cost estimate and cap, and starts only after confirmation.
  **Edit configuration** goes back to change it. **Results** opens that actual
  run; recorded scorecards remain
  separately reachable. Target, cases, and literal match phrases stay in memory
  across steps, not in browser storage; reloading discards unsent configuration.
  [Compare](lab-evaluations.md#compare) puts 2 to 4 saved runs of the same test
  set side by side against a baseline. **Improve** opens from **Results** or
  **Compare** to help you revise an agent and test it again. The overview shows
  the latest saved run for
  up to six agent/version targets with checked pass rate, P50 latency, and
  estimated cost per task, or an honest empty/loading/error state.
- **Chat:** the calm prompt-first start screen (**Conversation**), with a
  **Voice Live** tab.
- **Agents:** the four flagship specialists, **Let the Lab choose**
  (Auto-Route), and any published agents, each with its purpose, kind (Hosted or
  Prompt). **Try example** is primary when available, otherwise **Chat**;
  **More actions** discloses **Voice**, **Evaluate**, and **Customize** where
  supported. **New agent** opens **Design in
  plain English**. From **Browse agents** you can also design in plain English
  (`/#build`, Agent designer + Split-Pane Live Agent Canvas), start from a
  template (`/#create`, when creation is on), and see published agents
  (`/#created`, when creation is on).
- **Troubleshoot:** the live map, **Performance & pricing**, and
  **Architecture**.

Toggle **Developer tools** at the bottom of the sidebar to show models, token
counts, execution details, setup commands, the diagnostics pages (**Operations**,
**Request log**, and **Recent chats** / **Shared history** when history is
enabled) in a **Developer tools** subsection under **Troubleshoot**, and
**Open project in Foundry** links (requires
`WORKBENCH_FOUNDRY_PROJECT_ID`). **Benchmarks**, **Agents**, **Chat**, and
**Troubleshoot** stay available even when **Developer tools** is off. A direct
link to a diagnostics page shows the subsection either way. The Lab remembers
your toggle choice in this browser.

| Section | Page | What you do there |
| --- | --- | --- |
| Benchmarks | **New benchmark** (`/#benchmarks/run`) | Choose an agent and tests, inspect the estimate, and explicitly start a gated, capped evaluation. When running is disabled, the heading notice links to reference reports instead. |
| Benchmarks | **Results** (`/#benchmarks/results`) | Inspect existing scorecards for earlier test runs. Read-only. See [Experiments](experiments.md). |
| Benchmarks | **Compare** | Judge 2 to 4 saved runs of the same test set against a baseline. See [Compare](lab-evaluations.md#compare). |
| Benchmarks | **Trends** (`/#benchmarks/history`) | Inspect saved run history and open individual runs. History does not control for differences between runs. |
| Troubleshoot | **Performance & pricing** (`/#benchmarks/pricing`) | Browser-session latency (avg / p90), request counts, reported token totals, and optional per-1M-token cost estimates (rates stay in this browser). |
| Agents | **Browse agents** (`/#library`) | One list of the four flagship specialists, **Let the Lab choose** (Auto-Route), and published agents. **Available to try** means catalog availability, not measured runtime health. Use **Try example** or **Chat**, and expand **More actions** for other supported actions. **New agent** opens **Design in plain English**. |
| Chat | **Conversation** (`/#chat`) | Chat with an [enabled flagship or Lab-published agent](lab-conversations.md#choose-which-agents-can-answer-in-chat), or use **Let the Lab choose** (**Auto-Route**) when at least two standalone specialists are enabled. Auto-Route uses lightweight intent triage over a bounded excerpt (`<= 400` chars): `direct` single-specialist dispatch over live SSE, parallel domain-scoped `multi` coordination across 2–3 specialists with merged receipts, or a conversational `clarify` reply with one-tap specialist chips. Click **Try example** on **Browse agents** to fill the composer without sending, inspect **How I got this** (verified tool receipts and direct Foundry trace links), rate answers with thumbs, or explicitly **Save** / **Export**. |
| Chat | **Voice Live** (`/#voice`) | [Practice or live voice calls](#voice-practice-and-live-calls) with **Customer Support** or **Purchasing & Orders**. Practice uses example data and no microphone. Opening the page starts no microphone or session. |
| Agents | **Design in plain English** (`/#build`) | Free-form **Agent designer** studio (**What do you want to build?**) paired with the [Split-Pane Live Agent Canvas](agent-creation.md#split-pane-live-agent-canvas-and-bundle-remix). Draft blueprints or drag-and-drop / **Import** an exported `.agent-bundle.zip` or `.foundry-agent.json` to inspect revisions (`Imported`, `v1`, `v2`, …), view field/line diffs, test template-matched drafts on sample cases, publish directly to Foundry (Hosted Agent or zero-container native Foundry Prompt Agent), or re-export. |
| Agents | **Start from a template** (`/#create`) | Choose one of the flagship templates, describe a task, review the prepared setup and model selection, and publish after operator and cost confirmation. |
| Agents | **Published agents** (`/#created`) | Inspect real `lab-demo-...` Foundry agents published from this Lab, track live upload/provisioning/routing status, resume interrupted setups, open ready agents in **Chat**, or delete them after confirmation. |
| Developer tools | **Operations** (`/#operations`) | Live and cached service health (**Foundry** per-agent probes over Private Endpoint, **Cosmos DB**, and the **MCP tool plane**) with **Run live check** (`GET /api/health/dependencies?refresh=1`), agent counts, current-tab request/token counters, and a jump card to **Troubleshoot** (`/#architecture`). |
| Troubleshoot | **Live map** (`/#architecture` or `/#troubleshoot`) | **Live Troubleshooting Map** combining live service health chips and **Run live check** (`GET /api/health/dependencies?refresh=1`), current-tab recent-request fault tracing, and the focused 9-node live runtime path. The standalone [GitHub Pages Explorer](https://michael-rechani.github.io/foundry-agent-accelerator/architecture/) adds the 15-node runtime and platform topology with **Default Auto-Route** vs reference **Coordinator** comparison across 6 scenarios, Component Inspector, and Live Wire Stream. |
| Developer tools | **Request log** (`/#logs`) | Live requests from this browser tab with outcome, elapsed time, reported tokens, and copyable server `request_id` references. |
| Developer tools | **Recent chats / Shared history** (`/#history`) | Reopen or delete saved chats (30-day TTL). Scoped per signed-in user when Microsoft Entra sign-in is on, the Terraform default (labeled **Recent chats**); shared across Lab users when `entra_auth_enabled = false` (labeled **Shared history**). |

**Chat** can't change an agent's instructions, tools, or model. That's a
[developer or operator task](lab-configuration-and-cost.md#workspace-configuration).

The public [recorded tour](https://michael-rechani.github.io/foundry-agent-accelerator/lab-tour/)
uses sample data and recorded replies. It doesn't run live checks.

Preparing a setup under **Agents** doesn't create Azure resources.
Publishing is opt-in, costs money, and needs the
[operator setup](agent-creation.md#enable-publication).

**Appearance:** the palette button at the right of the header sets the theme to
**System** (follows your device, the default), **Light**, or **Dark**, with a
**Foundry**, **Orchid**, or **Lagoon** accent, and a **Look**: **Classic** (the
default), **Aurora** (glass panels over a soft glow) or **Console** (flat
panels and monospace labels, near-black in dark mode). The choices apply at
once. The Lab saves them in this browser only, so they aren't shared with other
users or saved with chats.

**Presenter view:** the presentation button in the header enlarges story and
Chat text for this browser session. A loaded scenario has a compact **Demo
guide** with a test path: two or three steps, each with the checks a good reply
should meet. **Load this prompt** only fills the message box; you choose when to
send. Tick each check the real reply meets and the guide shows "N of M checks
passed". The marks stay in this browser tab, are added to **Export
conversation**, and are cleared by the guarded **Start fresh with this example**
action. They are never sent to the server or saved to shared history. The same
steps are listed, as examples to verify and not live results, in the
[demo guide](demos.md).
Environment notices stay available, and resetting local messages never deletes
shared records. See the [demo guide](demos.md).

**What gets saved:** **Chat** saves completed messages to the shared Azure
Cosmos DB database only when you choose to save. Each created agent's setup is
saved as a shared record.

## Screenshots

<a id="take-a-tour"></a>
<a id="foundry-voice-live-studio"></a>

These come from browser tests with sample responses, not live output.

| Model routing across replies | Auto-Route and the session meter |
| :---: | :---: |
| <a href="images/screenshots/lab-model-routing-dark.png"><img alt="The Chat header's Model routing popover lists the reported models for two Customer Support replies." src="images/screenshots/lab-model-routing-dark.png"></a> | <a href="images/screenshots/lab-auto-route-dark.png"><img alt="Auto-Route dispatching to a specialist, with folded turn activity and the session meter." src="images/screenshots/lab-auto-route-dark.png"></a> |
| **Live Agent Canvas** | **Voice Live** |
| <a href="images/screenshots/lab-live-canvas-dark.png"><img alt="The split-pane Live Agent Canvas beside chat, showing an imported agent bundle and its revision diff." src="images/screenshots/lab-live-canvas-dark.png"></a> | <a href="images/screenshots/lab-voice-live-dark.png"><picture><source media="(prefers-color-scheme: dark)" srcset="images/screenshots/lab-voice-live-dark.png"><img alt="A Voice Live call with a live transcript, tool receipts and an UNSENT DRAFT handoff card." src="images/screenshots/lab-voice-live.png"></picture></a> |

More: [Chat start screen](images/screenshots/lab-chat-start-dark.png),
[start from a template](images/screenshots/lab-create-agent-dark.png),
[troubleshooting map](images/screenshots/lab-architecture-flow-dark.png), and
[how the screenshots are made](images/README.md#lab-screenshots).

## Choose one demonstration

Start with the [demo guide](demos.md) and record findings in its
[post-demo handoff](demos.md#post-demo-handoff). Pick one bounded scenario
instead of demonstrating them all.

| Scenario | Status | What it means |
| --- | --- | --- |
| [Customer Support](demos.md#support-escalation-triage) | **Available** | `customer-support-escalation` (Hosted Agent, Chat & **Voice Live** at `/#voice`): conflicting UTC timestamps, local elapsed-time math, credit-authority routing, and `UNSENT DRAFT` customer reply. |
| [Finance & Billing](demos.md#finance-and-contract-control) | **Available** | `finance-contract-control` (Hosted Agent, Chat): customer billing disputes (`ACCT-BILL-501`) and vendor invoices (`MSA-DEMO-310`), non-overlapping local variance math, separate term-conflict flags, multi-role approval gates, and `UNSENT DRAFT` reply. |
| [Document Assistant](demos.md#form-field-extraction) | **Available** | `document-intake` (Native Foundry Prompt Agent, Chat): grounded policy/handbook Q&A and verbatim field extraction with exact citations, explicit blank (`null`) missing values, and zero external tools. |
| [Purchasing & Orders](demos.md#purchasing-and-orders) | **Available** | `purchasing-order-assistant` (Hosted Agent, MCP-backed, Chat & **Voice Live** at `/#voice`): catalog pricing, bulk discounts, budget overruns, anti-split-order refusal, 3-quote bid checks, and `UNSENT DRAFT` purchase request. |

All four flagship templates sit in the **Cross-sector** (`cross-sector`) group
and carry `"availability": "focus"` (**Featured agent**): **Customer Support**
(`customer-support-escalation`), **Finance & Billing**
(`finance-contract-control`), **Document Assistant** (`document-intake`), and
**Purchasing & Orders** (`purchasing-order-assistant`). Three (**Customer
Support**, **Finance & Billing**, and MCP-backed **Purchasing & Orders**) run
as Hosted Agents pairing two **built-in read-only sample** lookups with a
deterministic local calculator; **Document Assistant** runs as a zero-container
native Foundry Prompt Agent (`PromptAgentDefinition`) using supplied text only
with zero external tools. None connects to live business systems or performs
writes. See [Create and try a baseline Microsoft Foundry agent](agent-creation.md).

> [!IMPORTANT]
> Use supplied sample inputs only. People verify evidence and make decisions.
> Model output isn't an approval, award, eligibility, or permit decision.

Live model execution still incurs charges. See [Storage and cost](lab-configuration-and-cost.md#storage-and-cost).

The frontend uses React 19, TypeScript, Vite, Lucide icons, and custom
Fluent-inspired CSS, not the Fluent UI component library. Neutral surfaces and
blue actions are shared across **Benchmarks**, **Agents**,
**Operations**, **Troubleshoot**, history, and the request log.
Playwright covers desktop workflows. The Python backend uses FastAPI,
Pydantic validation, and async Azure SDKs for Foundry and Cosmos DB. To build or
test the UI, see the [frontend guide](../workbench/frontend/README.md).

## Voice practice and live calls

Open **Chat** > **Voice Live**, or choose **Voice** in the library for
**Customer Support** or **Purchasing & Orders**. Voice uses a separate demo
catalog and runtime, so a Voice demo can be available even when its deployed
agent is disabled for Chat.

When live voice is unavailable, the page opens as **Voice Call Practice**.
Choose **Play sample call** to read an example, turn on **Read replies aloud**
to hear the agent, or type a turn without using your microphone. The first
**Try saying** suggestion is the sample
caller's opening line. Practice results are marked **Practice**, not timed.
Customer Support's elapsed-time checks name the start time used in each check.
Drafts are for review only; the Lab does not send them.

Local preview is practice-only. For a deployed Lab, an admin can opt in by
setting `voice_live_enabled = true` in the Lab's
[Terraform configuration](../workbench/infra/main.tf). It defaults to `false`.
Live calls can incur model charges; opening the page alone does not start one.

## Access

Use the `private_url` Terraform output from an authorized private-network
browser. For local development, use `http://127.0.0.1:8080` after starting the
server. Local disconnected mode allows template preparation, but disables
publication, agent calls, and Cosmos access.

The Azure Container Apps environment has an internal load balancer and public
network access disabled. App-level external ingress means access from outside
the environment, within the private network. Ingress is further restricted to an
approved source subnet. Azure API Management (APIM) isn't involved, and this
application exposes no public gateway API. Opt-in creation publishes named
agents inside the configured private Foundry project.

For broader internal access or a controlled internet-facing entry point, see the
[Application ingress options](ingress-access.md) guide. It covers
private origins, Domain Name System (DNS), Transport Layer Security (TLS),
authentication prerequisites, host/origin configuration, and agent-request
behavior. Neither gateway is enabled by default (Front Door Premium is an
opt-in, off-by-default Terraform option).

The Lab's Terraform turns on Microsoft Entra sign-in by default
(`entra_auth_enabled = true`, which sets `WORKBENCH_ENTRA_AUTH_ENABLED=true`)
and needs an app registration to plan. With `entra_auth_enabled = false`, the
private Lab doesn't require end-user sign-in and isn't a user-isolated
application. Azure resource access still uses managed identities. Restrict a
Lab without sign-in to trusted operators and sample inputs.

**Private mode without sign-in.** `WORKBENCH_MODE=private` without Entra sign-in is a
shared demo, not an authenticated team mode. No end-user app registration or
Entra sign-in is required. The Lab header and origin checks prevent cross-site
browser requests, but they don't identify a user. The operator key protects
publication and deletion by default, not access to shared records. An
explicitly enabled
[private presenter mode](agent-creation.md#private-presenter-mode-no-operator-key)
removes the key requirement, so everyone with Lab access can create, resume and
delete shared agents. Cost confirmation and existing request checks remain.

**Microsoft Entra sign-in (`WORKBENCH_ENTRA_AUTH_ENABLED=true`).**
The Lab uses Container Apps EasyAuth with Microsoft Entra sign-in
([agent creation](agent-creation.md#microsoft-entra-sign-in-opt-in), verified
live in the `westus3` dev Lab during the
[Entra sign-in rollout](https://github.com/michael-rechani/foundry-agent-accelerator/issues/278)).
When enabled, signed-in users see their account badge, saved chats are scoped
strictly to the signed-in user's Entra object ID (`owner:<oid>`), allowed
creators can create, resume, and delete shared agents without an operator key,
and each created agent records `created_by`.
Created-agent setups remain shared across the Lab. Don't expose the sample to
untrusted participants or use sensitive data on the assumption that private
networking alone provides user isolation.

In the private Lab, a short note below the message box covers sample data,
model costs, and whether saved chats belong to your signed-in account (when
Entra sign-in is on, the default) or are shared (without sign-in). The collapsed
**Privacy & billing** details summarize access. The full boundaries are:

| Item | Without sign-in (`WORKBENCH_ENTRA_AUTH_ENABLED=false`) | Entra sign-in (`WORKBENCH_ENTRA_AUTH_ENABLED=true`, the Terraform default) |
| --- | --- | --- |
| Saved chats | Everyone with workspace access can read, modify, and delete them. | Scoped strictly to the signed-in user (`owner:<oid>`); cross-user and legacy shared IDs return `404`. |
| Created-agent setups | Everyone with workspace access can read the setups. Publication and deletion require the shared operator key by default (or keyless presenter mode). | Everyone with Lab access can read setups and chat with ready agents. Publication, resume, and deletion are restricted to allowed Entra users/groups (`created_by` recorded; operator key retired unless break-glass is enabled). |

The Lab has no permanent warning banner. The **Privacy & billing** details
are available in Chat on desktop, but they're informational only. They don't
control access, and they don't check that submitted data is sample data.

In browsers that support speech recognition, the message box also has a
**Dictate message** microphone. Dictation only fills the draft, which stays
editable until you press Send. The browser, not the Lab, handles the audio: it
asks for microphone access and may send the audio to the browser's speech
service provider. The Lab never receives the audio, only the text you send, and
the **Privacy & billing** details say so. The microphone doesn't appear in
browsers without speech recognition, and typing always works.

### How the Lab checks where a request came from

Every API call that reads or changes Lab data (chat, saved chats, and created
agents) goes through one shared check,
[`request_allowed`](../workbench/request_guard.py). It passes only when all of
these hold:

- The request carries `X-Workbench-Request: 1`. A page on another site can't add
  a custom header without a CORS preflight, and the Lab never grants one. This
  header is what stops cross-site browser requests.
- `Sec-Fetch-Site` isn't `cross-site`.
- If the request has an `Origin` header, it matches `WORKBENCH_ORIGINS`.

A request with no `Origin` header is accepted when it passes the first two
checks. The Lab keeps that rule, and it was a deliberate decision (see the
[Origin requirement discussion](https://github.com/michael-rechani/foundry-agent-accelerator/issues/168)).
Requiring `Origin` wouldn't add protection, and it would cost something:

- Browsers omit `Origin` on same-origin reads, so requiring it would break the
  page's own `GET` calls. Requiring `Sec-Fetch-Site: same-origin` instead would
  turn away any browser or script that doesn't send it.
- Neither header identifies a person. A script on the private network can send
  any `Origin` it likes, so requiring one adds nothing against it. Such a caller
  must already be inside the approved source subnet, which today means the jump
  box.

Preview mode (`WORKBENCH_MODE=preview`) only accepts `localhost` and `127.0.0.1`
as hosts and can't call Azure. It answers `preview_only`. Its origins must be
well-formed and listed (the default is `http://127.0.0.1:8080` and
`http://localhost:8080`), but they aren't limited to localhost. That's
deliberate, because the host restriction and the missing Azure access already
keep the preview server local.

Revisit this if customers get to the Lab by another path (see
[Application ingress options](ingress-access.md)) or if sign-in is added. The
tests `test_missing_origin_is_accepted_only_with_the_lab_header` in
`workbench/tests/test_routes_chat.py` and `test_reads_and_deletes_without_origin_need_the_lab_header`
in `workbench/tests/test_history.py` fail if the guard changes.

## Who can open the Lab and what do they share

Without sign-in (`entra_auth_enabled = false`), anyone who can send traffic
from the approved network can open the Lab, and everyone sees the same saved
chats and created-agent setups. Microsoft Entra sign-in, the Terraform
default, changes some of that, not all of it. This table is the short version. The sections above and the
[threat model](threat-model.md) have the detail.

| Question | Without sign-in (`entra_auth_enabled = false`) | Entra sign-in on (the default) |
| --- | --- | --- |
| Who can open the Lab | Any host in the allowed source subnet. That's the management (jump box) subnet, plus the AI Gateway MCP subnet and private Front Door ranges only if you enabled them (`workbench/infra/main.tf:704-735`). There's no public access. | The same network rule, plus a Microsoft sign-in. Which users get past it depends on **Assignment required?**; see [Turn on Entra sign-in](#turn-on-entra-sign-in). |
| Who the Lab knows you are | Nobody. The Lab doesn't identify a person. | Your name, sign-in name, and object ID, read from the sign-in headers (`workbench/entra_auth.py:273`). |
| Saved chats | One shared partition. Everyone can read, change, and delete them (`workbench/history.py:185`, `workbench/history.py:415`). They expire 30 days after the last update (`workbench/infra/history.tf:35`). | Owner only. Another user's chat returns `404` (`workbench/history.py:323-324`). They still expire after 30 days. |
| Created-agent setups | Shared. | Still shared. Everyone with Lab access can list and read every setup, whoever created it (`workbench/history.py:207-211`). Each records `created_by`. |
| Create, resume, and delete agents | Needs the operator key, or nothing if presenter mode is on. | Only users and groups in `allowed_creator_group_ids` or `allowed_creator_principal_ids`. |
| Chat with ready agents | Everyone. | Everyone who can sign in, creators or not. The creator lists don't limit chat. |
| Model spend | One shared budget and process-local rate limits for everyone. There are no per-user quotas. | The same. A non-creator can still spend the shared model budget by chatting. |
| Who Foundry sees | The Lab's managed identity. | The same. Foundry and the agent endpoints see the Lab, not the person. |
| Voice Live | The WebSocket checks the origin only (`workbench/voice_live_service.py:158-163`). | The same. |

What this means:

- With no sign-in, treat everyone on that network as the same user. Use sample
  data only.
- With sign-in, chat history is private to each user. Created-agent setups,
  model spend, and the Lab's access to Foundry are still shared. Don't use
  sensitive data on the assumption that sign-in isolates people from each other.
- The Lab trusts the sign-in headers that Container Apps adds, which is safe
  only while ingress stays limited to the approved subnet. Don't widen ingress
  without reading [Application ingress options](ingress-access.md) first.

### Turn on Entra sign-in

Sign-in is on by default in the Lab's Terraform, and a plan fails until you
set the tenant and client IDs or set `entra_auth_enabled = false`. For a fresh
install, [create the sign-in app registration](lab-deployment.md#create-the-sign-in-app-registration)
with the Azure CLI. The rollout summary is in
[agent creation](agent-creation.md#microsoft-entra-sign-in-opt-in). These steps
add the variable names and the one setting that file doesn't mention.

1. **Register an app in your tenant.** Use the tenant you'll set as
   `entra_auth_tenant_id`. Add the redirect URI
   `https://<lab-host>/.auth/login/aad/callback`, where `<lab-host>` is the host
   in the `private_url` Terraform output. For a secretless setup, enable ID
   tokens on the registration. To use a client secret instead, store it in Key
   Vault and set `entra_auth_client_secret_id` and
   `entra_auth_client_secret_resource_id`.
2. **Require user assignment on the enterprise application.** In the Microsoft
   Entra admin center, go to **Enterprise apps**, open the application, select
   **Properties**, set **Assignment required?** to **Yes** (older portals say
   **User assignment required?**), and select **Save**. Then open **Users and
   groups**, select **Add user/group**, and assign the people who should open
   the Lab.
   - **Why:** the Lab's sign-in configuration checks the tenant and the app's
     audience, and nothing else (`workbench/infra/entra-auth.tf:115-155`). It has
     no allowed-user list. By Microsoft's design, an app without this setting is
     open to every user in the tenant who can sign in. The creator lists only
     decide who can create, resume, and delete agents, so they don't keep anyone
     out.
   - **Consent:** when assignment is required, users can't consent for
     themselves, so an administrator must
     [grant tenant-wide admin consent](https://learn.microsoft.com/entra/identity/enterprise-apps/grant-admin-consent).
   - **Exception:** Microsoft documents that Global Administrators aren't
     subject to the requirement. See
     [Restrict a Microsoft Entra app to a set of users](https://learn.microsoft.com/entra/identity-platform/howto-restrict-your-app-to-a-set-of-users).
3. **Set the Terraform variables** in your Lab `tfvars` (`workbench/infra`,
   defined in `workbench/infra/entra-auth.tf`):

   ```hcl
   entra_auth_enabled              = true
   entra_auth_tenant_id            = "<tenant-id>"
   entra_auth_client_id            = "<app-client-id>"
   allowed_creator_group_ids       = ["<group-object-id>"]
   enable_creation_key_break_glass = false
   ```

   - Use `allowed_creator_principal_ids` for individual users. Each list takes
     up to 50 entries.
   - If `agent_creation_enabled` is on, set at least one creator entry or
     `enable_creation_key_break_glass = true`. Terraform refuses the plan
     otherwise (`workbench/infra/main.tf:645`).
   - Don't combine sign-in with `private_presenter_mode`. Terraform refuses that
     too (`workbench/infra/main.tf:641`).
   - With sign-in on, the shared operator key is retired unless you set
     `enable_creation_key_break_glass = true`.
4. **Plan, review, and apply** the Lab Terraform the usual way. See
   [Lab deployment](lab-deployment.md#deployment). The apply changes the
   container app's sign-in configuration, so review the plan first.
5. **Test with three accounts before anyone else uses it:**
   - An assigned creator can create and delete an agent.
   - An assigned non-creator sees **Read & chat** and gets `403`
     (`entra_creator_required`) when creating.
   - A user who isn't assigned can't sign in.
   - A chat saved by one account isn't visible to another.

   Unit tests cover the `403` and `404` behavior
   (`workbench/tests/test_entra_auth.py`). They don't test your tenant, so run
   the live check yourself.

## Related content

- [The Lab](../workbench/README.md)
- [Lab chat, saving, and limits](lab-conversations.md)
- [Create and try a baseline Microsoft Foundry agent](agent-creation.md)
- [Application ingress options](ingress-access.md)
- [Threat model](threat-model.md)
- [Documentation index](README.md)
