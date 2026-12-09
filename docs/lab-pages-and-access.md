# Lab pages and access

[Home](../README.md) / [Docs](README.md) / [The Lab](../workbench/README.md) / Pages and access

This page is part of the [Lab guide](../workbench/README.md). It walks through
each page of the Lab and the demonstration scenarios you can start from. It also
says who can reach the Lab and what they share.

## In this guide

- [Pages](#pages)
- [Choose one demonstration](#choose-one-demonstration)
- [Access](#access)

## Pages

Workspace navigation updates the URL, so reloading, copying a page link, and
browser Back/Forward follow the page you selected. Page links include `/#chat`
(**Try an agent**), `/#voice` (**Voice Live**), `/#library` (**Start from a
template**), `/#create` (**Published agents**), `/#demos` (**Guided demos**),
`/#history` (**Recent chats** / **Saved history**), and `/#architecture`
(**Interactive Architecture Explorer**, directly reachable even when **Developer
tools** is off). Legacy bookmarks (`/#start`, `/#agents`, `/#created`) redirect
to their matching views, and saved document reviews keep their `/#review-...`
links.

The sidebar keeps primary navigation to two destinations:

- **Try an agent:** **Chat** (four cross-sector specialists + **Auto-route**)
  and **Voice Live** (**Customer Support** and **Purchasing & Orders**).
- **Build your own:** **Design in plain English** (Agent designer + Split-Pane
  Live Agent Canvas), **Start from a template** (Agent library + **Match by job
  description**), and **Published agents** (when creation is on).

When history is enabled, **Recent chats** appears below those destinations.
Toggle **Developer tools** at the bottom of the sidebar to show models, token
counts, execution details, setup commands, **Diagnostics** (**Overview**,
**Architecture**, **Performance & pricing**, **Request log**), **Workspace
tools** (**Projects**, **Add-ons**), and **Open project in Foundry** links
(requires `WORKBENCH_FOUNDRY_PROJECT_ID`). The Lab remembers your toggle choice
in this browser.

| Section | Page | What you do there |
| --- | --- | --- |
| Try an agent | **Chat** (`/#chat`) | Chat with any of the four flagship specialists (**Customer Support**, **Finance & Billing**, **Document Assistant**, **Purchasing & Orders**), ready created agents, or **Auto-route** (lightweight intent triage dispatching directly to the matching specialist over live SSE, with Coordinator fallback for multi-specialist turns). Click **Try example** to fill the composer without sending, inspect **How I got this** (verified tool receipts and direct Foundry trace links), rate answers with thumbs, or explicitly **Save** / **Export**. |
| Try an agent | **Voice Live** (`/#voice`) | Bidirectional 24 kHz PCM16 speech-to-speech over `WS /api/voice/session`—or zero-credential simulated calls—with **Customer Support** and **Purchasing & Orders**, live barge-in, verified tool receipts, and copyable `UNSENT DRAFT — Human confirmation required` handoff cards. |
| Build your own | **Design in plain English** | Free-form **Agent designer** studio (**What do you want to build?**) paired with the [Split-Pane Live Agent Canvas](agent-creation.md#split-pane-live-agent-canvas-and-bundle-remix). Draft blueprints or drag-and-drop / **Import** an exported `.agent-bundle.zip` or `.foundry-agent.json` to inspect revisions (`Imported`, `v1`, `v2`, …), view field/line diffs, test drafts on sample cases, publish from a matching template, or re-export. |
| Build your own | **Start from a template** (`/#library`) | Browse flagship templates by sector/industry, task, readiness, and tools; run local word matching (**Match by job description**, zero model calls); inspect **Test results** scorecards (`5 × 5` runs) and **Take it to Foundry** downloads; or open **Guided demos** (`/#demos`). |
| Build your own | **Published agents** (`/#create`) | Prepare a setup from a template, edit name and task instructions, confirm costs and operator authorization to publish a new `lab-demo-...` Foundry agent, track provisioning progress, open ready agents in Chat, or delete them. |
| Recent chats | **Recent chats / Saved history** (`/#history`) | Reopen or delete saved chats (30-day TTL). Shared across Lab users by default (`entra_auth_enabled = false`); scoped per signed-in user when opt-in Microsoft Entra sign-in is enabled. |
| Direct URL | **Document reviews** (`/#reviews`) | Check pasted documents against a checklist and save quoted per-item results (uses the Lab's default agent independently of Chat). |
| Diagnostics (Developer tools) | **Overview** | Health status (**Services**: Lab, Foundry, Cosmos DB), agent counts, current-tab request/token counters, and a jump card to `/#architecture`. |
| Diagnostics (Developer tools) | **Architecture** (`/#architecture`) | Unified interactive private Azure topology & live traffic flow explorer comparing **Streamlined Auto-Route** vs **Coordinator** across 7 scenarios (including **6. Private CI Deploy**), with interactive **Bastion: Off / On** toggle, Component Inspector, and Live Wire Stream. Also standalone on [GitHub Pages](https://michael-rechani.github.io/foundry-agent-accelerator/). |
| Diagnostics (Developer tools) | **Performance & pricing** | Browser-session latency (avg / p90), request counts, reported token totals, and optional per-1M-token cost estimates (rates stay in this browser). |
| Diagnostics (Developer tools) | **Request log** | Live requests from this browser tab with outcome, elapsed time, reported tokens, and copyable server `request_id` references. |
| Workspace tools (Developer tools) | **Projects** & **Add-ons** (`/#projects`, `/#addons`) | Browser-local project briefs (`localStorage`) and preview cards for nine planned add-ons (**Knowledge search** shows the **Sample pilot** badge; the other eight are preview-only and turn nothing on). |

**Chat** can't change an agent's instructions, tools, or model. That's a
[developer or operator task](lab-configuration-and-cost.md#workspace-configuration). **Document reviews**
always uses the Lab's default agent, whichever agent you select in **Chat**.
Neither page copies work into the other.

Preparing a setup in **Create agent** doesn't call a model or create Azure
resources. Publishing is opt-in, costs money, and needs the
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
steps are listed, as an example and not a live result, on **Guided demos**.
Environment notices stay available, and resetting local messages never deletes
shared records. See the [showcase guide](showcase.md).

**What gets saved:** **Chat** saves completed messages to the shared Azure
Cosmos DB database only when you choose to save. Creating a document review
saves its checklist and document text. Running a review also saves the results
and a copy of that run's input. Each created agent's setup is saved as a shared
record.

## Choose one demonstration

Start with the [demo guide](demos.md) and record findings in the
[demo handoff](demo-handoff.md). Pick one bounded scenario instead of demonstrating
them all.

| Scenario | Status | What it means |
| --- | --- | --- |
| [Customer Support](demos.md#support-escalation-triage) | **Available** | `customer-support-escalation` (Chat & **Voice Live** at `/#voice`): conflicting UTC timestamps, local elapsed-time math, credit-authority routing, and `UNSENT DRAFT` customer reply. |
| [Finance & Billing](demos.md#finance-and-contract-control) | **Available** | `finance-contract-control` (Chat): customer billing disputes (`ACCT-BILL-501`) and vendor invoices (`MSA-DEMO-310`), non-overlapping local variance math, separate term-conflict flags, multi-role approval gates, and `UNSENT DRAFT` reply. |
| [Document Assistant](demos.md#form-field-extraction) | **Available** | `document-intake` (Chat): grounded policy/handbook Q&A and verbatim field extraction with exact citations, explicit blank (`null`) missing values, and zero external tools. |
| [Purchasing & Orders](demos.md#purchasing-and-orders) | **Available** | `purchasing-order-assistant` (Chat & **Voice Live** at `/#voice`): catalog pricing, bulk discounts, budget overruns, anti-split-order refusal, 3-quote bid checks, and `UNSENT DRAFT` purchase request. |

For hands-free spoken demonstrations (or zero-credential simulated calls), open
**Try an agent** > **Voice Live** (`/#voice`) with **Customer Support** or
**Purchasing & Orders**. To walk through private Azure networking and traffic
flows with zero model calls, open **Interactive Architecture Explorer**
(`/#architecture`).

All four flagship templates sit in the **Cross-sector** (`cross-sector`) group
and carry `"availability": "focus"` (**Featured agent**): **Customer Support**
(`customer-support-escalation`), **Finance & Billing**
(`finance-contract-control`), **Document Assistant** (`document-intake`), and
**Purchasing & Orders** (`purchasing-order-assistant`). Three (**Customer
Support**, **Finance & Billing**, and **Purchasing & Orders**) pair two
**simulated read-only** lookups with a deterministic local calculator;
**Document Assistant** uses supplied text only with zero external tools. None
connects to live business systems or performs writes. See
[Create and try a baseline Microsoft Foundry agent](agent-creation.md).

> [!IMPORTANT]
> Use supplied sample inputs only. People verify evidence and make decisions.
> Model output isn't an approval, award, eligibility, or permit decision.

Live model execution still incurs charges. See [Storage and cost](lab-configuration-and-cost.md#storage-and-cost).

The frontend uses React 19, TypeScript, Vite, Lucide icons, and custom
Fluent-inspired CSS, not the Fluent UI component library. Neutral surfaces and
blue actions are shared across creation, **Chat**, **Document reviews**,
history, **Agent library**, performance, and the request log. Playwright covers desktop
workflows. The Python backend uses FastAPI, Pydantic validation, and async Azure
SDKs for Foundry and Cosmos DB. To build or test the UI, see the
[frontend guide](../workbench/frontend/README.md).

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

By default (`WORKBENCH_ENTRA_AUTH_ENABLED=false`), the private Lab doesn't
require end-user Microsoft Entra ID sign-in and isn't a user-isolated
application. Azure resource access still uses managed identities. Restrict a
default deployment to trusted operators and sample inputs.

**Private mode (default).** `WORKBENCH_MODE=private` without Entra sign-in is a
shared demo, not an authenticated team mode. No end-user app registration or
Entra sign-in is required. The Lab header and origin checks prevent cross-site
browser requests, but they don't identify a user. The operator key protects
publication and deletion by default, not access to shared records. An
explicitly enabled
[private presenter mode](agent-creation.md#private-presenter-mode-no-operator-key)
removes the key requirement, so everyone with Lab access can create, resume and
delete shared agents. Cost confirmation and existing request checks remain.

**Opt-in Microsoft Entra sign-in (`WORKBENCH_ENTRA_AUTH_ENABLED=true`).**
Operators can opt in to Container Apps EasyAuth with Microsoft Entra sign-in
([agent creation](agent-creation.md#microsoft-entra-sign-in-opt-in), verified
live in the `westus3` dev Lab under
[#278](https://github.com/michael-rechani/foundry-agent-accelerator/issues/278)).
When enabled, signed-in users see their account badge, saved chats and document
reviews are scoped strictly to the signed-in user's Entra object ID
(`owner:<oid>`), allowed creators can create, resume, and delete shared agents
without an operator key, and each created agent records `created_by`.
Created-agent setups remain shared across the Lab. Don't expose the sample to
untrusted participants or use sensitive data on the assumption that private
networking alone provides user isolation.

In the private Lab, a short note below the message box covers sample data,
model costs, and whether saved chats are shared (default) or belong to your
signed-in account (when Entra sign-in is enabled). The collapsed
**Privacy & sharing** details summarize access. The full boundaries are:

| Item | Default (`WORKBENCH_ENTRA_AUTH_ENABLED=false`) | Opt-in Entra sign-in (`WORKBENCH_ENTRA_AUTH_ENABLED=true`) |
| --- | --- | --- |
| Saved chats | Everyone with workspace access can read, modify, and delete them. | Scoped strictly to the signed-in user (`owner:<oid>`); cross-user and legacy shared IDs return `404`. |
| Reviews | Everyone with workspace access can read reviews and add requested information (no deletion control). | Scoped strictly to the signed-in user (`owner:<oid>`); cross-user and legacy shared IDs return `404`. |
| Created-agent setups | Everyone with workspace access can read the setups. Publication and deletion require the shared operator key by default (or keyless presenter mode). | Everyone with Lab access can read setups and chat with ready agents. Publication, resume, and deletion are restricted to allowed Entra users/groups (`created_by` recorded; operator key retired unless break-glass is enabled). |

The Lab has no permanent warning banner. The **Privacy & sharing** details
are available in Chat on desktop, but they're informational only. They don't
control access, and they don't check that submitted data is sample data.

In browsers that support speech recognition, the message box also has a
**Dictate message** microphone. Dictation only fills the draft, which stays
editable until you press Send. The browser, not the Lab, handles the audio: it
asks for microphone access and may send the audio to the browser's speech
service provider. The Lab never receives the audio, only the text you send, and
the **Privacy & sharing** details say so. The microphone doesn't appear in
browsers without speech recognition, and typing always works.

### How the Lab checks where a request came from

Every API call that reads or changes Lab data (chat, saved chats, reviews, and
created agents) goes through one shared check,
[`request_allowed`](../workbench/request_guard.py). It passes only when all of
these hold:

- The request carries `X-Workbench-Request: 1`. A page on another site can't add
  a custom header without a CORS preflight, and the Lab never grants one. This
  header is what stops cross-site browser requests.
- `Sec-Fetch-Site` isn't `cross-site`.
- If the request has an `Origin` header, it matches `WORKBENCH_ORIGINS`.

A request with no `Origin` header is accepted when it passes the first two
checks. **Decision (#168): keep that.** Requiring `Origin` wouldn't add
protection, and it would cost something:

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
`workbench/tests/test_app.py` and `test_reads_and_deletes_without_origin_need_the_lab_header`
in `workbench/tests/test_history.py` fail if the guard changes.

## Related content

- [The Lab](../workbench/README.md)
- [Lab chat, saving, and limits](lab-conversations.md)
- [Create and try a baseline Microsoft Foundry agent](agent-creation.md)
- [Application ingress options](ingress-access.md)
- [Documentation index](README.md)
