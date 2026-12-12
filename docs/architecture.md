# Architecture

[Home](../README.md) / [Docs](README.md) / Architecture

Microsoft Foundry hosts the prebuilt agents, the Lab runs on Azure Container
Apps, Azure Cosmos DB stores application-owned records, and private networking
controls access. This page walks through the default data flows, trust
boundaries, operational paths, optional Azure API Management (APIM) gateway,
jumpbox access through Azure Bastion, and monitoring design. Read it before you
extend or operate the sample.

> [!NOTE]
> The diagrams describe the implemented sample. Optional browser ingress through
> Application Gateway Web Application Firewall (WAF) v2 or Front Door Premium
> with Private Link is documented in the [application ingress guide](ingress-access.md).
> Front Door has optional, off-by-default Terraform in the Lab root and appears in the
> Azure architecture diagram as an optional route. This repository doesn't deploy
> Application Gateway.

## Components at a glance

| Component | What it does | Important boundary |
| --- | --- | --- |
| Foundry project | Holds the model deployments, connections, and prebuilt agent endpoints in `hosted-agents-dev`. Terraform defines the `lab-baseline` Foundry Responsible AI policy ([`guardrails.tf`](../terraform/guardrails.tf)) bound to managed deployments. | A Foundry project isn't an agent. The endpoint route decides which hosted-agent version receives traffic. Live dev verification confirmed `model-router` -> `lab-baseline` direct jailbreak blocking (`content_filtered`, HTTP 400) and benign medical phrasing (`HTTP 200`), while indirect prompt injection in hosted-agent checks remains instruction-resisted rather than filter-blocked ([governance](governance.md)). |
| Flagship & prebuilt agents | The live Lab retired the hosted Coordinator agent in favor of streamlined **Auto-Route** (Container Apps sends a bounded excerpt `<= 400` chars to a triage model and selects `direct` single-specialist dispatch, parallel domain-scoped `multi` coordination across 2–3 specialists with merged verified receipts, or a conversational `clarify` turn with one-tap specialist chips) plus explicit direct calls to the four flagship specialists — three **Hosted Agents** (`customer-support-escalation-agent`, `finance-contract-control-agent`, and MCP-backed `purchasing-order-assistant-agent`) and one zero-container **native Foundry Prompt Agent** (`document-intake-prompt-agent`, `PromptAgentDefinition`). Optional coordinator profiles remain documented as a reusable pattern ([coordinator profiles](agent-profiles.md)). | Specialists receive complete text requests. They don't call each other or write to business systems. |
| The Lab | Provides the browser chat (with live SSE streaming, Auto-Route triage, Voice Live, and **Build your own** Split-Pane Live Agent Canvas + round-trip `.agent-bundle.zip` import/remix), the **private JSON-RPC 2.0 MCP tool plane** (`POST /api/mcp`, `GET /api/mcp/tools`, keyless `search_policy_guidance`), live dependency health probes (`GET /api/health/dependencies?refresh=1` across Foundry per-agent endpoints, Cosmos DB, and MCP), Document reviews workflow, and opt-in publication from `workbench/`. | The Lab accepts only the configured catalog and uses no browser Azure credentials. Records are shared by default (`entra_auth_enabled = false`); opt-in [Microsoft Entra sign-in](agent-creation.md#microsoft-entra-sign-in-opt-in) adds per-user sign-in, creator allowlists, and owner-scoped saved history while keeping created-agent setups shared. |
| Azure Cosmos DB | Stores Lab-owned conversations, review drafts, review results, and created-agent metadata in a dedicated `workbench` database and `conversations` container. | Foundry-owned data is separate. Saved Lab records expire through a 30-day time to live (TTL). |
| Private network | Uses workload and management virtual networks, private endpoints, private DNS, and an approved source subnet. | Managed services are reached through private endpoints. Diagram boxes don't place those services inside a virtual network. |
| Private CI runner | Primary operations and CI deployment path: a private-IP self-hosted GitHub Actions runner VM in the peered management VNet authenticates with OIDC and runs Terraform, private ACR image builds/pushes, and hosted-agent deploys across private endpoints without Bastion. | Runs privately inside the management VNet with no public IP. See the [runner setup](../terraform/runner/README.md). |
| Jumpbox and Bastion (optional fallback) | Optional, off-by-default admin/presenter fallback: a private Windows jumpbox reached through a separately managed Standard Azure Bastion host. | Neither is required for CI deployments or Front Door access. Both are off by default; the jumpbox's outbound IP and admin account, and Bastion's public IP, each need their own `approve_*` input. |
| Optional Front Door | Puts a public, WAF-filtered Front Door Premium endpoint in front of the Lab, limited to your own IP, when `enable_front_door` is set in the Lab root (`workbench/infra/`). Traffic reaches the internal Container Apps environment over Front Door-managed Private Link. | Off by default. The endpoint name is publicly resolvable, so it also needs `approve_public_front_door = true`. See the [application ingress guide](ingress-access.md#draft-front-door-limited-to-your-own-ip). |
| Optional APIM AI Gateway | Publishes a governed `POST /reviews/responses` target (`review_api`, with optional token limits/metrics and streaming) and optional **Foundry AI Gateway** model (`/ai-gateway/openai/v1`) and MCP (`/ai-gateway/mcp`) APIs (`ai_gateway` — Entra JWT allowlists, `azure-openai-token-limit`, `azure-openai-emit-token-metric`, optional `llm-content-safety`, backend circuit breaking + failover pool, and MCP `rate-limit-by-key`). Hosted agent containers and Lab direct model calls (`preview()`, `classify_intent()`) can opt in via `AI_GATEWAY_OPENAI_BASE_URL` while `review()` continues calling Foundry Agent Service directly ([AI Gateway guide](ai-gateway.md)). | APIM is disabled by default (`enable_api_management = false`). Outbound virtual network integration requires Standard v2 or Premium v2 (`api_management_sku_name`; Basic v2 does not support VNet integration) and doesn't make the gateway private, so enabling it also needs `approve_public_api_management = true`. |
| Monitoring | Platform and Lab logs use private Log Analytics paths. The monitoring root can connect a dedicated Application Insights resource for agent traces. | Logs contain request metadata, not prompts or transcripts. The project telemetry connection is opt-in. |

For every Azure service and private endpoint on one page, with numbered
request steps, see
[Azure architecture at a glance](images/azure-architecture-dark.svg). For an
interactive walkthrough of that full topology—including animated traffic flows,
clickable/keyboard component inspection (SKUs, Private Endpoints, Private DNS
zones, Entra RBAC, and Terraform files), the peered Management VNet (**GitHub
Actions → Private CI Runner** plus an interactive **Bastion: Off / On**
admin/presenter fallback toggle), and **Streamlined Auto-Route** vs reference
**Coordinator** comparison across all 7 scenarios—launch the
[Interactive Architecture & Traffic Flow Explorer](https://michael-rechani.github.io/foundry-agent-accelerator/)
on GitHub Pages—or open `/#architecture` (**Developer tools** > **Diagnostics**
> **Troubleshoot**) inside the Lab, which pairs the map with live on-demand
Foundry, Cosmos DB, and MCP health probes
(`GET /api/health/dependencies?refresh=1`) and current-tab fault tracing. Both
render from the same React + TypeScript source module
(`workbench/frontend/src/architecture/`). For how presenters, employees, and
customers can reach the Lab, including the optional Front Door and Application
Gateway paths, see
[How people reach the Lab](images/lab-access-paths-dark.svg).

<a href="https://michael-rechani.github.io/foundry-agent-accelerator/"><img alt="Interactive Azure Private Infrastructure and Live Traffic Flow Explorer inside Foundry Agent Lab showing Streamlined Auto-Route vs Coordinator modes, 7 traffic scenarios including Private CI Deploy, peered Management VNet with optional Bastion toggle, clickable Azure components, Component Inspector, and Live Wire Stream." src="images/screenshots/lab-architecture-flow-dark.png"></a>

## In this guide

- [Implementation overview](#implementation-overview)
- [Default data flows](#default-data-flows)
- [Agent collaboration](#agent-collaboration)
- [Component interactions](#component-interactions)
- [Chat and delegation](#chat-and-delegation)
- [Operations](#operations)
- [Secret ownership](#secret-ownership)
- [Trust boundaries](#trust-boundaries)
- [Review request](#review-request)
- [Delivery is separate from runtime](#delivery-is-separate-from-runtime)
- [Related content](#related-content)

For the native Foundry capability comparison and new-agent onboarding checklist,
see the [extension guide](architecture-assessment.md).

## Implementation overview

<img alt="How the Lab handles a request: a person on an approved private network (or optional IP-limited Front Door) opens the Lab in Container Apps (step 1) for free-form Chat, Agents, or portable bundle export; the Lab calls Foundry Agent Service with its managed identity (step 2); the agents or default model-router deployment return a result (step 3); and the Lab responds to the browser (step 4). Saving records to Azure Cosmos DB is a separate step 5: chats only when requested (shared by default, or owner-scoped with opt-in Entra sign-in), review drafts and results saved by the server, and created-agent records. Optional API Management sits outside the default flow." src="images/foundry-overview-dark.svg">

[View full size](images/foundry-overview-dark.svg) · [Edit the SVG template](images/foundry-overview.template.svg)

The diagram uses [official Microsoft Azure architecture icons](images/README.md)
in logical runtime and operations views. Boxes identify components, not physical
virtual network placement. Foundry and Cosmos DB are managed services reached
through private endpoints. Custom review agents aren't Microsoft products.

The overview shows the default request and data paths. It isn't a live resource
inventory. Steps 1 to 4 follow one request: the browser calls the Lab, the Lab
calls an agent, and the result comes back. Step 5, the dashed green path, is a
separate record save. Chat is saved only when you ask for it, and the server
saves structured review drafts and results. Not every agent response is saved.
APIM sits outside the default flow and stays disabled until you enable it.

The Lab uses its own remote state key. Pick the view that answers your
question:

| View | Use it to understand | Scope |
| --- | --- | --- |
| [Interactive Architecture Explorer](https://michael-rechani.github.io/foundry-agent-accelerator/) (`/#architecture` in Lab) | Animated private traffic flows, Streamlined Auto-Route vs reference Coordinator hops, live dependency probes, SKUs, Private Endpoints, DNS zones, and Terraform paths. | Interactive single-source explorer (GitHub Pages + Lab **Developer tools** > **Diagnostics** > **Troubleshoot**). |
| [Agent creation](agent-creation.md) | How a prepared task setup becomes a named, usable Foundry agent. | Opt-in publication, shared registry, and recovery. No cloud creation in local preview. |
| [Agent collaboration](#agent-collaboration) | How Auto-Route routes across the four flagship specialists (and how the optional coordinator pattern differs), what information is passed, and who checks the result. | Live 4-specialist Auto-Route + optional coordinator reference pattern. |
| [Orchestration pattern](#orchestration-pattern) | Which of Microsoft's agent orchestration patterns Auto-Route and optional coordinator profiles resemble, and how they differ. | Live Auto-Route + optional coordinator pattern. |
| [Component interactions](#component-interactions) | What runs where and which component owns each interaction. | Platform and application components. |
| [Chat and delegation](#chat-and-delegation) | How a browser request reaches one or more specialists over SSE and when chat is saved. | Existing Lab chat path. |
| [Review persistence and recovery](review-workflow.md#execution-and-persistence) | What is saved before execution and how clarification and interruptions behave. | Optional Document reviews workflow. |
| [Operations](#operations) | How builds, monitoring, private access, and state are separated. | Platform configuration. |
| [Terraform deployment](architecture-assessment.md#terraform-first-deployment) | What each stack owns and which Microsoft patterns fit. | Infrastructure and release ownership. |
| [Optional APIM request](#review-request) | What an authorized gateway request would look like. | Target only. The gateway isn't deployed. |

## Default data flows

| Flow | Path | What crosses the boundary |
| --- | --- | --- |
| Chat request (live SSE) | Browser → The Lab → Foundry specialist(s) via explicit selection or **Auto-Route** (`direct`, parallel domain-scoped `multi`, or `clarify`). | `POST /api/reviews` negotiates live SSE (`Accept: text/event-stream`, with JSON fallback) using the selected catalog ID (or `auto` intent triage on a bounded excerpt `<= 400` chars), the new message, and bounded prior turns. The backend sends the request with managed identity and `store=false`, streaming `start`, `status`, `delta`, and `done` events with `X-Accel-Buffering: no`. |
| Parallel multi-specialist coordination | The Lab (**Auto-Route** `multi`) → 2–3 Foundry specialists in parallel → merged response with verified receipts. | Each selected specialist receives the bounded conversation plus a domain-scoped directive telling it to answer only its own domain in parallel; the Lab merges receipts and streams attributed `### <Specialist>` sections without a hosted Coordinator hop. |
| Optional coordinator delegation (reference pattern) | Optional Coordinator → selected specialist → Coordinator (only when an operator configures a custom [coordinator profile](agent-profiles.md) or the optional APIM review API). | A complete text task, supplied evidence, source identifiers, and a tool result with `status`, `agent`, `output`, and the matching `call_id`. Retired in the live Lab in favor of **Auto-Route**. |
| Explicit chat save | Browser → The Lab → Cosmos DB. | Saved transcript data that the client submits. Reopened receipts are marked unverified because the client can submit transcript data. |
| Structured review | Browser → The Lab → Cosmos DB → Foundry. | Server-owned review records, execution snapshots, specialist receipts, JSON results, coverage checks, and citation checks. |
| Operations & live health probes | Container Apps → Foundry (per-agent), Cosmos DB, and MCP (`GET /api/health/dependencies?refresh=1`); diagnostics → Log Analytics. | Live/cached dependency readiness, timings, request metadata, and platform diagnostics. Prompts and transcripts aren't logged, by design. |
| Optional governed API | Authorized client → APIM → Foundry agent/coordinator. | Entra bearer token claims, the bounded review request, gateway policy checks, managed-identity backend call, and correlation IDs. |

## Agent collaboration

The live Lab retired the hosted Coordinator agent and routes directly across
its four flagship specialists (**Customer Support**, **Finance & Billing**,
**Document Assistant**, and **Purchasing & Orders**) using **Streamlined
Auto-Route** (or explicit specialist selection). Created agents published from
the Lab use the [built-in template runtime](agent-creation.md#configuration-ownership)
(or native `PromptAgentDefinition` for prompt-only agents): they have no tools
or only fixed simulated read-only lookups, and never silently delegate to
prebuilt specialists.

- **Streamlined Auto-Route (active in the live Lab):** When **Let the Lab
  choose** (`agent_id: "auto"`) is active, Container Apps sends only a bounded
  leading excerpt (`<= 400` chars) to the configured triage model
  (`WORKBENCH_TRIAGE_MODEL`, opt-in `cost`-mode `model-router-triage`) and
  validates a strict allowlisted JSON decision:
  - **`direct`:** Dispatches the full prompt and evidence directly to one
    matching specialist over Foundry Private Endpoint via live SSE — zero
    Coordinator hops and 1× evidence tokens.
  - **`multi`:** Runs 2–3 matching specialists concurrently with domain-scoped
    directives (instructing each specialist to answer only its own domain in
    parallel), merges verified tool receipts, and returns attributed
    `### <Specialist>` sections.
  - **`clarify`:** Returns a warm, concise conversational reply without invoking
    a specialist, paired with one-tap specialist chips in the UI so the user can
    jump straight into the right specialist.
  - **`fallback`:** Deterministically falls back to the first visible specialist
    on triage timeout, budget refusal, or invalid triage JSON (never silently
    fabricating a response).
- **Optional Coordinator pattern (retired in the live Lab; reference pattern):**
  In the legacy/optional coordinator architecture documented in
  [coordinator profiles](agent-profiles.md) (and available for comparison in the
  Troubleshooting Map and optional APIM review API), a hosted coordinator owns
  the conversation and calls specialists as tools.

<img alt="Routing comparison in Microsoft Foundry Agent Service: top band shows the live Lab's streamlined Auto-Route where Container Apps Triage Router classifies a bounded excerpt and dispatches directly to the selected specialist(s) over live SSE; bottom band shows the optional legacy Coordinator reference pattern where a Coordinator calls focused flagship specialists as tools (1–4) for human verification." src="images/agent-collaboration-dark.svg">

[View full size](images/agent-collaboration-dark.svg) · [Edit the SVG template](images/agent-collaboration.template.svg) · [Request and result example](agent-profiles.md#example-handoff)

In the optional **Coordinator reference pattern** (bottom band of the diagram),
the four numbered steps work as follows:

| Step | Responsibility | What crosses the boundary |
| --- | --- | --- |
| Ask | A person supplies the question and evidence in the Lab or governed API. The backend calls the configured named coordinator by using managed identity. | The new message and bounded conversation context. |
| Delegate | The coordinator selects a configured specialist tool (for example `support_escalation` or `finance_control`). | A text request containing the full task, supplied evidence, and source identifiers. |
| Return | The specialist responds to the coordinator's tool call. The tool wrapper accepts only a completed, nonempty response. | A tool result containing `status`, `agent`, and `output`. The Responses protocol carries the matching `call_id`. |
| Review | The Lab checks the tool record and displays the answer. A person verifies sources and decides what to do next. | Findings, source references, questions, and verification flags. These aren't an approval or a guarantee of truth. |

In the active **Auto-Route** architecture, the triage model picks one
specialist (`direct`), 2–3 specialists in parallel (`multi`), or a
conversational clarification (`clarify`) against the live visible catalog — it
isn't a deterministic workflow engine. A failed or timed-out specialist call is
reported as incomplete, never replaced with an invented review. The sample has
no direct specialist-to-specialist calls, scheduled audit agents,
agent-triggered email, or external business writes. Optional infrastructure
health notifications are separate from agent behavior.

In the diagram, the blue service boundary is logical hosting, not a virtual
network. The specialist boxes represent the four cross-sector flagship
specialists: three Hosted Agents (**Customer Support**, **Finance & Billing**,
and MCP-backed **Purchasing & Orders**) plus one native Foundry Prompt Agent
(**Document Assistant**). If an operator deploys a custom coordinator profile,
read the [profile contract](agent-profiles.md#specialist-contract) before
changing tool names or targets.

This design keeps roles and handoffs clear, but it isn't production-ready.
Tool verification tells you which configured call returned a result. It can't
tell you whether every statement is true. Structured reviews add
[coverage, citation, and saved-result checks](review-workflow.md#execution-and-trust).
Ordinary chat can also return clarification without a specialist receipt.

### Orchestration pattern

Microsoft's [AI agent orchestration patterns](https://learn.microsoft.com/azure/architecture/ai-ml/guide/ai-agent-design-patterns)
guide names five multi-agent patterns. The live Lab's **Auto-Route** combines
lightweight **handoff (routing)** for single-domain prompts (`direct`) with
bounded **concurrent** fan-out for cross-domain prompts (`multi`):

- **Auto-Route (active in the live Lab):** Container Apps runs a lightweight
  triage router on a bounded excerpt (`<= 400` chars) and dispatches the full
  evidence directly to one specialist (`direct`) or concurrently to 2–3
  specialists with domain-scoped directives (`multi`), or responds with a
  conversational `clarify` turn and one-tap specialist chips — eliminating the
  extra Coordinator LLM round-trip and avoiding re-sending large evidence
  payloads twice.
- **Coordinator pattern (optional reference pattern):** Unlike textbook handoff
  where control transfers from agent to agent, specialists are called as
  coordinator tools so every result returns to the coordinator. Retired in the
  live Lab; kept as an optional pattern for custom
  [coordinator profiles](agent-profiles.md) and the optional APIM review API.

<img alt="The Lab's routing architecture compared with Microsoft's five orchestration patterns: sequential, group chat, and magentic are not used; handoff (routing) and bounded concurrent fan-out are the closest matches. Three cards compare textbook Handoff, the optional Coordinator reference pattern, and the live Lab's Auto-Route direct/parallel specialist dispatch. People stay in charge and check each answer." src="images/orchestration-pattern-dark.svg">

[View full size](images/orchestration-pattern-dark.svg) · [Edit the SVG template](images/orchestration-pattern.template.svg)

The Lab doesn't use sequential, group chat, or magentic orchestration. When a
user's prompt spans multiple domains under **Auto-Route**, the Lab fans out
concurrently (`multi`) to 2–3 matching specialists with domain-scoped
directives and merges their attributed replies and receipts. People stay
outside the agent loop: they answer clarifying questions (or tap a specialist
chip) and check each answer, and no agent approves, denies, or acts on the
result.

*Pattern names and descriptions are adapted from the Azure Architecture Center
guide, which Microsoft licenses under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The schematics are
redrawn for this repository, not copied from the guide.*

### Applying the pattern to larger workflows

Keep the useful parts of a multi-agent design: distinct responsibilities,
traceable inputs, and clear outputs. Avoid adding an agent only to move files,
check whether a job ran, or relay another agent's answer.

- Separate analysis from routine processing. Agents can interpret evidence;
  ordinary code should own ingestion, validation, storage, and status tracking.
- Spell out each task. Every handoff needs the task, source identifiers,
  relevant evidence, expected result, and limits on what the agent may do.
  Don't assume another agent can see the same chat or working directory.
- Use workflow controls for multistep jobs. Dependency order, persisted job
  state, retries, and recovery need a deliberate design. The coordinator's tool
  routing and a supervisor agent don't provide those controls by themselves.
- Keep actions separate from findings. Sending email, creating tickets, or
  changing business records requires separately scoped connectors, permissions,
  approval rules, and duplicate-action protection.

These are extension guidelines. None of them are implemented integrations. Use
the [Foundry extension guide](architecture-assessment.md) to choose supported
native capabilities before adding a custom orchestration layer.

## Component interactions

<img alt="Lab components and connections: the browser runs the React web app over same-origin HTTPS and Voice Live WebSockets (with opt-in Entra sign-in) to the Lab's internal Container App, where the FastAPI request boundary validates requests, application routes handle chat, Voice Live (/api/voice/config and WS /api/voice/session), history, reviews, agent creation, MCP tools, live dependency probes, and portable bundles, and FoundryGateway and the Voice bridge call Microsoft Foundry with a managed identity. Auto-Route dispatches directly or in parallel to the four flagship agents (Customer Support, Finance & Billing, Document Assistant as a native Prompt Agent, and MCP-backed Purchasing & Orders), all using the configured model deployment (model-router by default plus Voice Live). The routes read and write application records in Azure Cosmos DB (shared by default, or per-user when Entra sign-in is enabled). Foundry's platform dependencies are Storage, Cosmos DB, Azure AI Search, and Key Vault." src="images/lab-components-dark.svg">

[View full size](images/lab-components-dark.svg) · [Edit the SVG template](images/lab-components.template.svg)

Blue arrows carry application and agent calls. The dashed green arrow is the
Lab's own record reads and writes in Cosmos DB. The gray platform connection is
a dependency, not a per-request retrieval call. The platform's Storage, Cosmos
DB, and Azure AI Search backing services are distinct from the Lab's
application-owned conversation and review records. The Lab uses a dedicated
container in the existing Cosmos DB account. The Lab's history endpoints don't
manage Foundry-owned data.

For a hosted agent, the Lab calls a named endpoint over HTTPS using the
Responses API, its managed identity, and the Foundry private endpoint. Library
previews instead call the model deployment directly. The coordinator invokes
specialists using the same API pattern. Foundry runs these custom Python agents
in managed, VM-isolated session sandboxes, separate from the Lab's Container
App. They call the model deployment for inference; the delegated agent network
provides private data access.

Key Vault holds necessary secrets. It isn't a transcript store, and the browser
never reads it. Azure AI Search is a required platform dependency here.
The reference review workflow has no Search retrieval tool unless you turn on the
optional [policy guidance lookup](knowledge-retrieval.md), which the dev Lab runs
as a small sample pilot.

### Code ownership

| Component | Implementation | Responsibility |
| --- | --- | --- |
| Browser shell and chat | [ChatWorkspace.tsx](../workbench/frontend/src/ChatWorkspace.tsx) | Catalog selection, draft input, chat, manual save/export, and view navigation. |
| Structured review UI | [ReviewWorkspace.tsx](../workbench/frontend/src/ReviewWorkspace.tsx) | Inbox, status polling, evidence, findings, and manual resume. |
| Agent creation | [AgentCreationWorkspace.tsx](../workbench/frontend/src/AgentCreationWorkspace.tsx) and [agent_creation.py](../workbench/agent_creation.py) | Template setup review, operator-confirmed publication, the shared created-agent records, status polling, and deletion. See [configuration ownership](agent-creation.md#configuration-ownership) for templates, runtime, and publisher. |
| HTTP boundary and Foundry client | [app.py](../workbench/app.py) | Origin and host checks, configured catalog, admission, bounded Responses calls, and receipt correlation. |
| Request admission | [request_guard.py](../workbench/request_guard.py) | The shared custom-header, `Sec-Fetch-Site`, and origin check that every state-changing and data API applies. |
| Safety-block classification | [safety_errors.py](../workbench/safety_errors.py) | Classifies Foundry content-safety errors and filtered Responses payloads as `content_filtered` with no automatic retry or unguarded fallback. |
| Review record controller | [review_runs.py](../workbench/review_runs.py) | Server-owned records, conditional starts, input snapshots, local tasks, and effective status. |
| Input and result contract | [reviews.py](../workbench/reviews.py) | Structured schemas, criterion coverage, and exact-quote validation. |
| Cosmos DB adapter and chat history | [history.py](../workbench/history.py) | Shared partition, paging, conditional writes, and clearing client-supplied receipt flags. |
| Hosted agent runtime | [agent_runtime/main.py](../workbench/agent_runtime/main.py) and [hosted_runtime.py](../hosted-agents/hosted_runtime.py) | Deterministic template policies, simulated read-only lookups, and shared Responses runtime helpers. |

## Chat and delegation

<img alt="How a chat request flows with live Server-Sent Events (SSE) streaming and Auto-Route intent triage, in eight numbered steps: the browser posts to /api/reviews with Accept: text/event-stream or JSON fallback (1); after pre-flight admission checks, the live Lab runs an explicit agent or Auto-Route (bounded prompt excerpt sent to a triage model to pick direct specialist dispatch, parallel domain-scoped multi-specialist coordination, or a conversational clarify turn with one-tap specialist chips) with store=false (2–3), while the lower band shows the optional legacy Coordinator reference path (4–5); Container Apps applies X-Accel-Buffering: no, bounds response size, sends 15-second keepalives, and streams SSE start, status, delta, and done events (or JSON fallback) to the browser without saving (6). Later, only if the user saves, the browser posts to /api/conversations (7) and the Lab creates or conditionally updates Cosmos DB history with managed identity (8), shared by default or per-user with opt-in Entra sign-in." src="images/lab-request-flow-dark.svg">

[View full size](images/lab-request-flow-dark.svg) · [Edit the SVG template](images/lab-request-flow.template.svg)

Steps 1 to 6 follow one chat request. Steps 7 and 8 happen later, only if the
user saves the chat. The browser sends the selected catalog ID (or `auto`
routing), new message, bounded prior turns, and a random chat ID to
`POST /api/reviews` with `Accept: text/event-stream` (or falls back cleanly to
non-streaming JSON when `text/event-stream` isn't requested or is declined with
`q=0`). FastAPI runs origin, auth, input, catalog, budget, and admission-slot
checks before streaming begins, returning standard JSON HTTP errors on any
pre-flight rejection.

In the live Lab, requests call Foundry over its Private Endpoint using managed
identity, `store=false`, and no automatic model retry:

- **Active live Lab path — Explicit specialist or Streamlined Auto-Route:**
  When `auto` routing (**Let the Lab choose**) is active, Container Apps sends
  only a bounded leading excerpt (`<= 400` chars) to the configured triage
  model (skipping triage when an explicit specialist is selected) and executes
  one of four strict outcomes:
  - **`direct`:** Dispatches the full prompt and evidence directly to the
    matching specialist over live SSE (zero Coordinator hop, 1× evidence
    tokens).
  - **`multi`:** Runs 2–3 matching specialists concurrently with domain-scoped
    directives, merges verified receipts, and returns attributed
    `### <Specialist>` sections.
  - **`clarify`:** Returns a concise conversational reply without invoking a
    specialist, paired with one-tap specialist chips in Chat.
  - **`fallback`:** Deterministically routes to the first visible specialist if
    triage times out or errors.
- **Optional reference path — Custom Coordinator profile:** The lower band of
  the diagram illustrates the retired/optional Coordinator pattern
  ([coordinator profiles](agent-profiles.md)), where a hosted coordinator owns
  the conversation and delegates to specialists as bounded tools. It is not
  deployed in the live 4-specialist Lab.

Follow-ups in the same chat reuse that chat's Foundry agent session for up to
10 minutes, so later turns on Hosted Agents skip sandbox cold starts (and
**Document Assistant**, a native Foundry Prompt Agent, needs no hosted
container warm-up). In Step 6, Container Apps sets
`Cache-Control: no-cache, no-store, no-transform` and `X-Accel-Buffering: no`,
enforces `MAX_STREAMED_CHARS`, sends `: keepalive` heartbeats every 15 seconds,
and streams `start`, `status`, `delta`, `reset`, `done`, and `error` events
(plus receipt flags, or a single JSON response for non-streaming clients) with
no implicit Cosmos write. If the client disconnects mid-stream, the backend
cancels the worker and idempotently releases its admission slot lease (remote
Foundry work may still finish).

The Lab correlates tool call IDs, configured tool names, and expected target
agents. **Chat reports verification flags. It doesn't require every answer to
have a specialist call.** The structured review workflow adds the stricter
receipt, JSON, coverage, and citation gates described in its lifecycle guide.
Neither path guarantees the factual truth of supplied evidence or model findings.

Saving chat is separate from inference: `POST /api/conversations` creates a
record, and `PUT /api/conversations/{id}` updates it with `If-Match`. Saved and
reopened chat receipts are marked unverified because clients can submit
transcript data. The server writes structured review results, which record the
historical checks made at execution time. Neither record type is an immutable
audit ledger.

### Failure and capacity boundaries

| Operation | Admission or deadline | Failure behavior |
| --- | --- | --- |
| Chat agent request | Four shared agent slots, 20 starts per minute, a per-model-deployment requests and tokens budget, five-second upload, and up to 180-second agent call. | Invalid requests fail before invocation. The Lab checks each direct model call before invocation; a preview tool loop can return busy after earlier calls if another call would exceed the budget. Foundry content-safety blocks return `content_filtered` (HTTP 400) immediately with no automatic retry or unguarded fallback. A deadline returns timeout, not success. |
| Structured review execution | Shares chat's agent slots and start budget; at most four runs per record. | Conditional start prevents competing execution. Foundry content-safety blocks record `content_filtered` on the failed run instead of `agent_unavailable`. There's no automatic retry. |
| Review record API | Four requests, 120 per minute, 35-second operation deadline, and five-second upload. | ETag conflicts return 409. Failed polling can be resumed with **Refresh**. |
| Chat history API | Four requests, 60 per minute, and 35-second operation deadline. | Conditional writes prevent silent overwrite. Uncertain saves require checking history. |
| Specialist tools | Default four slots and 90-second deadline, including slot wait. | Local timeout releases resources. Remote work may still finish. |

All admission controls in the table are process-local. They aren't
subscription-wide quotas or distributed locks. The Lab remains a one-worker,
one-replica sample. Browser request deadlines, server deadlines, and remote
execution are different boundaries, and stopping one doesn't guarantee
cancellation of the others.

## Operations

<img alt="Operate and protect the Lab in three independent lanes. Observe: Lab runtime metadata goes to Azure Monitor Log Analytics, and optional agent trace metadata goes from Foundry hosted agents to Application Insights. Build and publish: a private build runner pushes the image to Azure Container Registry, and the Lab pulls and runs the pinned image by digest. Protect state: Terraform reads and writes state in an existing Azure Blob Storage backend. Azure Key Vault holds only necessary secrets." src="images/foundry-operations-dark.svg">

[View full size](images/foundry-operations-dark.svg) · [Edit the SVG template](images/foundry-operations.template.svg)

Each row is a separate operational path, not a sequence of deployment steps.
Optional agent traces come from the Foundry hosted agents, through Application
Insights connected to the Foundry project. The Lab itself sends only request
metadata to Azure Monitor. The image path includes the approved private runner
and registry, and the Lab uses the resulting image digest. Terraform state uses
an existing protected backend, not a store that this sample bootstraps.
Microsoft Entra authentication can use the approved Azure CLI path or managed
identity. The diagram doesn't require every operator to use managed identity.

Cosmos DB permissions are container-scoped. Saved history is shared, isn't
private per user, and isn't an audit trail. See the
[Lab runbook](../workbench/README.md).

The limits and deadlines in
[Failure and capacity boundaries](#failure-and-capacity-boundaries) are
process-local and require one worker and one replica. Dependency probes
(`GET /api/health/dependencies`, plus live on-demand probing via `?refresh=1`
from **Developer tools** > **Diagnostics** > **Overview** and **Troubleshoot**)
concurrently check Foundry per-agent endpoints over Private Endpoint, Cosmos
DB, and the private MCP tool plane, and stay bounded and separate from process
liveness (`/healthz`). Delivered notifications
need action groups. The Lab can reuse existing groups or
[create an opt-in email group with Terraform](lab-diagnostics.md#terraform-managed-alert-delivery).
No recipients are configured by default.

The Lab's Premium Azure Container Registry (ACR) has a private endpoint and
public access disabled. Private DNS links cover both workload and management
networks. Builds use a Linux Docker engine on an existing authorized
private-network runner, with registry-scoped push and pull access and managed
identity preferred. The helper validates the non-root image, checks the pushed
registry digest against the local build, and verifies a pull by digest. The
helper doesn't provision runners or grant roles. Log Analytics ingestion and
query are private-only through the existing Azure Monitor Private Link Scope
(AMPLS). Registry admin and Log Analytics local key authentication remain
disabled.

## Secret ownership

Managed identity is preferred to storing service keys. Key Vault is the required
home for necessary passwords, API keys, tokens, and certificates. Keep secret
values out of environment files, Terraform variables, source, diagrams, browser
storage, and deployment arguments. A Key Vault reference is non-secret, but
fetching its value into a normal Terraform attribute still persists a copy.

Transcripts belong in access-controlled Cosmos DB, operational metadata in Log
Analytics, and Terraform state in its encrypted and locked backend, not in Key
Vault. These stores can contain sensitive data and require their own access and
retention policies. Network identifiers and managed-identity client IDs are
configuration, not credentials.

Use credential-free Azure Resource Manager (ARM) reads for Cosmos DB, Storage,
and Log Analytics. Private Terraform execution requires authorized connectivity
to the Blob private endpoint. Historical state stays protected, so don't purge
it indiscriminately. See the [credential handling guide](credentials.md).

## Trust boundaries

| Boundary | Current implementation | Publication requirement |
| --- | --- | --- |
| Browser to the Lab | Internal environment, approved source subnet allowlist, and same-origin request checks. | Add Microsoft Entra identity and owner-scoped history authorization before real user data. |
| The Lab to Foundry and Cosmos DB | Managed identity, curated agents, container-scoped Cosmos DB role, and periodic dependency checks. | Approve data and backup retention before real data. |
| Client to APIM (optional) | Not deployed. Configuration is retained. | Redeploy the gateway and validate Entra issuer, audience, and authorized caller claims. |
| APIM to Foundry (optional) | Not deployed. Target uses virtual network integration and managed identity. | Verify private DNS, backend path, managed-identity policy, request limits, and correlation IDs. |
| Coordinator to specialists | Named Foundry endpoints with managed identity. | Profile-based bindings require a new deployment and per-tool target checks. |
| Administration to private data plane | Authorized private connectivity and project-scoped deployment identity. | Inventory before mutation. Serialize deployment per agent. |
| Terraform to Azure | Keyless ARM ownership and distinct remote state keys with Entra authentication and locking. | Preserve private backend connectivity and historical state retention. |

The workload and management networks may be in different regions. If APIM is
redeployed, its integration subnet must be in APIM's region. The management
virtual network and peering remain in use for private access and builds without
APIM. Outbound virtual network integration doesn't make the public gateway
private.

## Review request

This sequence is the **optional APIM** request flow. Enable and verify the
gateway before using it. [Customer profiles](agent-profiles.md) separate
specialist selection from the shared platform.

```mermaid
sequenceDiagram
    autonumber
    actor Client
    participant Gateway as APIM (optional, not deployed)
    participant Coordinator as Review coordinator
    participant Specialist as Application or case specialist
    Client->>Gateway: Review request + Entra bearer token
    alt Caller is not authorized
        Gateway-->>Client: Reject before contacting Foundry
    else Authorized request within limits
        Gateway->>Coordinator: Responses request using gateway managed identity
        Coordinator->>Coordinator: Select tool and acquire concurrency slot
        Coordinator->>Specialist: Full supplied request via managed identity
        alt Completed nonempty specialist response
            Specialist-->>Coordinator: Evidence-grounded findings
            Coordinator->>Coordinator: Emit structured successful tool result
            Coordinator-->>Gateway: Review response
            Gateway-->>Client: Result + correlation ID
        else Deadline or specialist failure
            Coordinator->>Coordinator: Cancel local request and release slot
            Note over Coordinator,Specialist: Remote work may continue after local cancellation
            Coordinator-->>Gateway: Review could not be completed
            Gateway-->>Client: Failure response under published API contract
        end
    end
```

Verify the [APIM request and error contract](apim-review-api.md) with live
gateway acceptance tests before publication. Never present a tool timeout as a
completed review, even if the agent returns explanatory text.
Ambiguous requests can result in a clarifying question without a specialist call.

## Delivery is separate from runtime

Terraform provisions the platform. The primary operations and deployment path
is the approved **private self-hosted GitHub Actions CI runner** VM in the
peered management VNet (private IP only, OIDC authentication, no Bastion
required), which runs Terraform against private state, builds and pushes Lab
images to private ACR, and uploads/routes hosted agents across private
endpoints. Azure Bastion and the Jumpbox VM remain optional, off-by-default
admin fallbacks. Continuous integration (CI) on pull requests uses local tests
and mocked HTTP, without creating Azure resources. The cost calculator is an
analysis tool, not an agent dependency. Redis and semantic caching are
intentionally absent.

See [private deployment](private-deployment.md) for the operational sequence and
[production considerations](../README.md#scope-and-limitations) before using
confidential data or scaling beyond the sample configuration.

## Related content

- [APIM AI Gateway inference and MCP routing](ai-gateway.md)
- [Governed review API](apim-review-api.md)
- [Agent governance and risk map](governance.md)
- [Extension guide](architecture-assessment.md)
- [Private deployment runbook](private-deployment.md)
- [Credential handling guide](credentials.md)
- [Architecture artwork](images/README.md)
