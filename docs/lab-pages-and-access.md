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
browser Back/Forward follow the page you selected. Page links include
`/#library` (Library), `/#agents` (Ready to chat), `/#created` (Made in this Lab),
`/#voice` (Voice Live Studio),
`/#history` (Shared history), `/#create` (Create agent), and `/#architecture`
(Interactive Architecture & Traffic Flow Explorer, directly reachable even when
**Under the hood** is off). Creation links
fall back to Library when the Lab does not advertise creation. Saved document
reviews retain their own `/#review-...` links. These links select a page, not
a particular chat, library filter, or unsaved setup.

The sidebar keeps primary navigation flat with four destinations: **Chat**,
**Agents**, **Voice Live**, and **Shared history** (below **New chat**). The Lab
opens on **Chat** (`/#chat`). Every agent lives under **Agents**, which offers
three main tabs—**Library**, **Ready to chat**, and (when creation is on)
**Made in this Lab**—plus **Guided demos** and **Create agent** actions in its
header strip. On **Library**, click **Match by job description** to open an
on-demand drawer that asks "What are you trying to do?". Type a job, or choose
one of the suggestions taken from the ready agents, and the Lab lists matching
ready agents with **Use this agent** and, when agent creation is on, matching
library templates with **Start from this**. The match is plain word matching
over the agent list and the library, so it uses no AI model, sends nothing, and
saves nothing. The old `/#start` link opens **Library** with this drawer ready.
A small count beside **Agents** and **Shared history** says how many entries
there are. **Library** can show the agents as **Cards** or as a **List**, and
the Lab remembers your choice in this browser. By default the library lists only
**featured** agents (marked **Featured agent**, or signed off as reviewed). The
operator setting `WORKBENCH_UNFINISHED_AGENTS_ENABLED` shows the other
**Preview** agents too (see [agent creation](agent-creation.md#configuration-ownership)).
An agent's page labels its own tabs **More about** the agent so they aren't
mistaken for the **Agents** hub tabs.

The Lab opens in a plain customer view. Turn on **Under the hood** at the bottom
of the sidebar to show models, token counts, execution details, setup commands,
**Operations** (**Overview**, **Architecture**, **Performance**, **Request log**),
and **Workspace tools** (**Projects**, **Add-ons**). The Lab saves the choice in
this browser. A breadcrumb in the top bar shows the current section and page.

With **Under the hood** on, the Lab also links into Microsoft Foundry: **Open project in Foundry** in the sidebar, **Open in Foundry** next to each agent and specialist in **Developer setup details** and **How I got this**, and a project link on **Overview**, **Performance**, and **Request log** for traces and monitoring across every session. The links need `WORKBENCH_FOUNDRY_PROJECT_ID`, the project's Azure resource ID. `workbench/infra` sets it from `foundry_account_name` and `foundry_project_name`. The Lab builds the portal address the same way the Azure Developer CLI does (`https://ai.azure.com/nextgen/r/...`). To open a link, you need a Foundry sign-in with access to the project. Library previews run on the model directly, so they have no Foundry agent to link to. Without the setting, or in local preview mode, no Foundry links appear.

| Section | Page | What you do there |
| --- | --- | --- |
| Workspace | **Chat** | Opens as a clean, free-form Agent Factory studio (**What do you want to build?**) with a centered prompt and no pre-selected agent, streaming replies live over Server-Sent Events (SSE) with transparent JSON fallback. As the **Agent designer** drafts or updates a blueprint—or when you drag and drop or click **Import** in the composer to load a previously exported `.agent-bundle.zip` or `.foundry-agent.json` for remixing—the [Split-Pane Live Agent Canvas](agent-creation.md#split-pane-live-agent-canvas-and-bundle-remix) docks beside the chat (leaving empty chats and plain conversations centered). The canvas tracks revisions (`Imported`, `v1`, `v2`, …), compares **Blueprint** and **Changes** field- and line-level instruction diffs (`vs previous` and `vs Imported`), lets you test template drafts on sample cases, publish from a matching template, or re-export as a prompt definition or portable `.agent-bundle.zip`, and can be collapsed or reopened from the Chat header. The designer has no tools of its own and runs on the library preview path, so it needs previews on and each message calls the model. After the first reply, **Save** and **Export** appear in the header; saving is explicit, never automatic, and requires history to be enabled. When library previews are off, Chat opens on the default agent instead. To talk with a prebuilt or created agent, run a library template preview, or use **Auto-Route** (Container Apps ~100-token intent triage dispatching directly to the matching specialist over SSE, with Coordinator fallback for multi-specialist turns), pick one under **Agents** or switch from the Chat header. An example task only fills in your message, and you choose when to send it. In a preview, **Create this agent** opens **Create agent** with that template chosen. Click **About this agent** in the Chat header at any time to open a popover with the agent's guidance, limits, and reply count—leaving full width for the conversation. Under each answer, **Helpful** and **Not helpful** thumbs record how it went, with an optional short reason. Ratings are included in **Export** and saved with the conversation when you choose **Save**. **Try again**, next to the thumbs on the latest answer, asks the same question again as a new call (it counts toward your usage). The new answer replaces the old one, starts unrated, and the earlier answers stay in an **Earlier answer** disclosure for comparison. Earlier answers stay in this tab, go into **Export**, and are never saved to history. |
| Workspace | **Voice Live** | Opens Foundry Voice Live Studio (`/#voice`) for bidirectional 24 kHz PCM16 speech-to-speech over `WS /api/voice/session` or zero-credential simulated walkthroughs with **Support escalation triage** and **Field operations & safety copilot**, live barge-in, verified tool receipts, and copyable `UNSENT DRAFT — Human confirmation required` handoff cards. |
| Workspace | **Document reviews** | Check pasted documents against a checklist and get one saved, quoted result for each item. It isn't in the sidebar or Chat, so open a saved-review link or `/#reviews`. |
| Workspace | **Shared history** | Reopen saved chats (kept for 30 days). Shared across everyone with Lab access by default; when opt-in Microsoft Entra sign-in is enabled, this appears as **Saved history** and is scoped to your signed-in account. |
| Agents | **Library** | Filter the [agent library](agent-creation.md#what-a-participant-can-do) by sector or industry, task, readiness, and tools, open **Match by job description** to match plain words against ready agents and templates (no AI model, nothing sent or saved), click **Import bundle** to load an exported `.agent-bundle.zip` or `.foundry-agent.json` into the Split-Pane Live Agent Canvas for remixing, or open **What can I create?** to see built-in capabilities and planned add-ons. Sector and industry are one list: choose a sector to see its industries, then choose one to narrow further. Each entry shows what to give it, what it returns, what it won't do, who decides, an example with sample data, and the expected behavior. From an entry you can create the agent, open a ready one in **Chat** with the example as an unsent draft, or download its saved record for export. |
| Agents | **Ready to chat** | Browse the prebuilt and ready created agents you can chat with, search them, expand **Usage guide & limits**, and start a chat. |
| Agents | **Made in this Lab** | Follow publication progress, open a ready agent in **Chat**, or delete an agent. Shown when creation is on. |
| Agents | **Create agent** | Opened from the **Agents** header button, the Chat spec card, a template's **Start from this**, the job matcher's **Create an agent**, or `/#create`. Describe a job, pick a library template, edit the name and instructions, and publish a new Foundry hosted agent on the [model that suits the job](agent-creation.md#how-the-lab-picks-a-model). Available only when the server advertises creation. Actual publication needs operator enablement. |
| Agents | **Guided demos** | Opened from the **Agents** header strip. Start with any of the four cross-industry flagship stories: support escalation triage, finance and contract control, form field extraction, or field operations safety. Read an example walkthrough, copy its sample input, or load it into an enabled matching agent, or into its library preview when previews are on. |
| Operations (Under the hood) | **Add-ons** | Shown under **Operations** when **Under the hood** is on (or via `/#addons`). See which optional tools and skills an agent could use later, what each would cost and need, and how it stays safe. A preview only. **Knowledge search** shows as a **Sample pilot** documenting the ten-passage Azure AI Search pilot, and every other add-on shows as **Not available yet**. |
| Operations (Under the hood) | **Overview** | See at a glance whether the Lab is healthy (**Services**: the Lab, its Foundry connection, and its history store), how many agents there are, the latest requests and tokens from this browser tab, and a direct **Open interactive architecture & traffic flow** card jumping to `/#architecture`. **Refresh** checks again. The Lab re-checks itself every minute, so the status can be up to a minute behind. **Go deeper in Foundry** lists what Foundry shows for every user and session. |
| Operations (Under the hood) | **Architecture** | Opened from **Operations** > **Architecture**, the **Overview** jump card, or directly at `/#architecture` (even with **Under the hood** off). Unified interactive private Azure topology & live traffic flow explorer with **Streamlined: App Router → Direct** vs **Current: Coordinator → Specialists** comparison, an indicator badge showing whether Auto-Route is active in this Lab instance, all 7 traffic scenarios (including **6. Private CI Deploy** across the peered Management VNet), an interactive **Bastion: Off / On** fallback toggle, Play/Pause/Step/Speed/Burst controls, clickable and keyboard-accessible **Component Inspector** (SKUs, Private Endpoints, DNS, RBAC, Terraform files), and **Live Wire Stream**. Also published standalone on [GitHub Pages](https://michael-rechani.github.io/foundry-agent-accelerator/) from the same single-source React module. |
| Operations (Under the hood) | **Performance** | See completed and unsuccessful requests, average and 90th-percentile response time, recent requests, and **Token usage and cost** for this browser session. To compare agents, use each agent's **Test results** in the library. Enter your own per-1M-token rates for an estimate, because the Lab ships no prices. |
| Operations (Under the hood) | **Request log** | See each live request from this browser tab with its time, agent, outcome, elapsed time, reported tokens, and a copyable reference that matches the server's `request_id` log entry. |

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
| [Support escalation triage](demos.md#support-escalation-triage) | **Available** | Guided demo **Support escalation** (`customer-support-escalation`, also available in **Voice Live** at `/#voice`): conflicting UTC timestamps, local elapsed-time math, credit-authority routing, and `UNSENT DRAFT` customer reply. |
| [Finance and contract control](demos.md#finance-and-contract-control) | **Available** | Guided demo **Finance & contract control** (`finance-contract-control`): non-overlapping local variance math, separate contract-term conflict flags, multi-role approval gates, and `UNSENT DRAFT` vendor notice. |
| [Form field extraction](demos.md#form-field-extraction) | **Available** | Guided demo **Form extraction** (`document-intake`, shown in Chat as **Document & form extraction**): verbatim field extraction with source labels, `null`/blank missing fields, and no record updates. |
| [Field operations & safety](demos.md#field-operations--safety) | **Available** | Guided demo **Field ops & safety** (`field-ops-copilot`, also available in **Voice Live** at `/#voice`): mandatory LOTO/PPE refusal, local overdue-PM math, OEM limit check, and `UNSENT DRAFT` closeout note. |

For hands-free spoken demonstrations with zero Azure credentials required in
simulated mode, open **Voice Live Studio** (`/#voice`) to run **Support
escalation triage** or **Field operations & safety copilot**. To walk through
the private Azure topology and live traffic flows without calling any model,
open the **Interactive Architecture Explorer** (`/#architecture`).

All four built-in creation templates sit in the **Works in any sector**
(`cross-sector`) group and carry `"availability": "focus"` (**Featured agent**):
**Support escalation triage** (`customer-support-escalation`), **Finance and
contract control** (`finance-contract-control`), **Field operations & safety
copilot** (`field-ops-copilot`), and **Form field extractor**
(`document-intake`, listed in Chat as **Document & form extraction**). Every
template is marked **Not yet reviewed** until a person signs off its recorded
test answers; all four pass offline contract and acceptance tests
([`evaluations/library-cases.json`](../evaluations/library-cases.json)) and
aren't yet signed off from live recordings. Three templates (**Support
escalation triage**, **Finance and contract control**, and **Field operations &
safety copilot**) each pair two **simulated read-only** lookups with a
deterministic local calculator; **Form field extractor** uses supplied text
only. None connects to customer systems or performs business writes. When
additional **Preview** templates (without `"availability": "focus"`) exist in
the library, setting `WORKBENCH_UNFINISHED_AGENTS_ENABLED` to `true` shows them
alongside featured templates. See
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
