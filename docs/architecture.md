# Architecture

[Home](../README.md) / [Docs](README.md) / Architecture

Microsoft Foundry hosts the prebuilt agents, the Lab runs on Azure Container
Apps, Azure Cosmos DB stores Lab-owned records, and private networking controls
access. [Application ingress options](ingress-access.md) describes the
maintainers' Front Door and Entra setup and the separate Application Gateway
design reference.

## Components at a glance

| Component | What it does | Important boundary |
| --- | --- | --- |
| Foundry project | Holds model deployments, connections, and agent endpoints in `hosted-agents-dev`, with Terraform-managed `lab-baseline` RAI policy ([`guardrails.tf`](../terraform/guardrails.tf)). | A project isn't an agent; endpoint routes pick the active version. Live dev probes confirmed direct jailbreaks were blocked (`content_filtered`, HTTP 400) and benign phrasing passed (`200`). The document shield does not automatically cover every indirect injection path ([governance](governance.md)). |
| Flagship & prebuilt agents | Chat starts with **Auto-Route** when at least two standalone specialists are eligible. Choosing a specific agent bypasses triage. The four flagships are three Hosted Agents and one native Prompt Agent; see the [agent names](README.md#agent-names). | The supplied specialists never call each other or write to customer systems. The [Coordinator](reference/agent-profiles.md) is a reference pattern, not part of the live Lab. |
| The Lab | Browser chat (live SSE streaming, Auto-Route, Voice Live, **Agents** Live Agent Canvas + `.agent-bundle.zip` import/remix), private JSON-RPC 2.0 MCP tool plane (`POST /api/mcp`, `GET /api/mcp/tools`), live dependency probes (`GET /api/health/dependencies?refresh=1`), and opt-in publishing from `workbench/`. | Chat uses the server's enabled catalog, including operator-approved version links, with no Azure credentials in the browser. [Entra sign-in](agent-creation.md#microsoft-entra-sign-in-opt-in) is on by default in Terraform (`entra_auth_enabled = true`). It adds per-user sign-in, creator allowlists, and owner-scoped saved history, while created-agent setups stay shared. With sign-in off, records are shared. |
| Azure Cosmos DB | Stores Lab-owned conversations, created-agent metadata and project-wide Chat availability in database `workbench`, container `conversations`. | Saved chats expire after 30 days. Availability and version links don't expire with them. |
| Private network | Workload and management VNets, private endpoints, private DNS, and an approved source subnet. | Managed services sit behind private endpoints (diagram boxes are logical, not VNet-injected). |
| Private CI runner | Primary operations/CI path: private-IP self-hosted GitHub Actions VM in the peered management VNet authenticating via OIDC to run Terraform, ACR builds, and agent deploys without Bastion. | No public IP ([runner setup](../terraform/runner/README.md)). |
| Jumpbox & Bastion (optional) | Off-by-default admin/presenter fallback: private Windows jumpbox via a separately managed Standard Bastion host. | Not needed for CI or Front Door; each public IP and admin account requires its own `approve_*` input. |
| Front Door | The maintainers' Lab uses Front Door Premium with WAF and Entra sign-in. Front Door reaches internal Container Apps over Private Link and is off by default in Terraform. | The edge is publicly resolvable; enabling it requires `approve_public_front_door = true` ([ingress guide](ingress-access.md#pattern-b-front-door-premium-with-private-link)). |
| Optional APIM AI Gateway | Publishes governed `review_api` (`POST /reviews/responses`) and optional **Foundry AI Gateway** model (`/ai-gateway/openai/v1`) and MCP (`/ai-gateway/mcp`) APIs with Entra JWT allowlists, token limits/metrics, optional `llm-content-safety`, circuit breaking, and failover. Opt-in via `AI_GATEWAY_OPENAI_BASE_URL` while `review()` stays direct to Foundry Agent Service ([AI Gateway guide](ai-gateway.md)). | Off by default (`enable_api_management = false`). Standard v2 / Premium v2 outbound VNet integration does not make APIM private; requires `approve_public_api_management = true`. |
| Monitoring | Private Log Analytics for platform/Lab logs; optional monitoring root links dedicated Application Insights for agent traces. | Request metadata only—no prompts or transcripts logged. |

See [Azure architecture at a glance](images/azure-architecture-dark.svg) for
every Azure service and private endpoint,
[How people reach the Lab](images/lab-access-paths-dark.svg) for access paths,
or launch the
[Interactive Architecture & Traffic Flow Explorer](https://michael-rechani.github.io/foundry-agent-accelerator/architecture/)
(also inside the Lab under **Architecture** and **Troubleshoot**, paired with live
Foundry/Cosmos/MCP probes and fault tracing from shared source
`workbench/frontend/src/architecture/`).

<a href="https://michael-rechani.github.io/foundry-agent-accelerator/architecture/"><img alt="Animated preview of the architecture explorer, showing traffic moving through the private Azure topology." src="images/architecture-explorer-preview-dark.webp"></a>

<a href="https://michael-rechani.github.io/foundry-agent-accelerator/architecture/"><img alt="Live Troubleshooting Map inside Foundry Agent Lab showing live backend health probes, Default Auto-Route runtime path across Edge, Lab App & MCP, Microsoft Foundry, and Private Data & Knowledge, recent request traces, and Component Inspector." src="images/screenshots/lab-architecture-flow-dark.png"></a>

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

For the native Foundry comparison and new-agent checklist, see the
[extension guide](reference/architecture-assessment.md).

## Implementation overview

<img alt="How the Lab handles a request: a person on an approved private network (or optional IP-limited Front Door) opens the Lab in Container Apps (step 1) for free-form Chat, Agents, or portable bundle export; the Lab calls Foundry Agent Service with its managed identity (step 2); the agents or default model-router deployment return a result (step 3); and the Lab responds to the browser (step 4). Saving records to Azure Cosmos DB is a separate step 5: chats only when requested (shared without sign-in, or owner-scoped with Entra sign-in), review drafts and results saved by the server, and created-agent records. Optional API Management sits outside the default flow." src="images/foundry-overview-dark.svg">

[View full size](images/foundry-overview-dark.svg) · [Edit the SVG template](images/foundry-overview.template.svg)

Steps 1–4 trace one request (browser → Lab → Foundry → browser). Step 5 (dashed
green) is a separate save to Cosmos DB: chats save only when requested, while
server-owned review records and created-agent metadata persist separately. APIM
sits outside the default flow and stays disabled unless enabled. The diagram
uses [official Microsoft Azure icons](images/README.md) as logical views, not
physical VNet placement.

| View | Use it to understand | Scope |
| --- | --- | --- |
| [Interactive Architecture Explorer](https://michael-rechani.github.io/foundry-agent-accelerator/architecture/) (`/#architecture`) | Animated flows, Auto-Route vs. Coordinator hops, private endpoints, DNS, RBAC, and Terraform paths. | Static on GitHub Pages. Live dependency probes are available only in a deployed Lab through **Troubleshoot**. |
| [Agent creation](agent-creation.md) | Template preview, opt-in publication, shared registry, and recovery. | No cloud creation in local preview. |
| [Agent collaboration](#agent-collaboration) | Auto-Route across the four flagship specialists vs. optional coordinator delegation. | Active 4-specialist Auto-Route + optional coordinator reference. |
| [Orchestration pattern](#orchestration-pattern) | How Auto-Route and coordinator profiles map to Microsoft's agent patterns. | Design comparison. |
| [Component interactions](#component-interactions) | Runtime boundaries and code ownership across Lab, Foundry, and Cosmos DB. | Platform and app components. |
| [Chat and delegation](#chat-and-delegation) | Live SSE streaming, session reuse, saving, and failure/capacity limits. | Active Lab chat path. |
| [Operations](#operations) | Monitoring, private ACR builds, and protected remote state lanes. | Operational paths. |
| [Terraform deployment](reference/architecture-assessment.md#terraform-first-deployment) | Stack ownership and Microsoft pattern alignment. | Infrastructure ownership. |
| [Optional APIM request](#review-request) | Governed gateway request sequence (not deployed by default). | Optional target flow. |

## Default data flows

| Flow | Path | What crosses the boundary |
| --- | --- | --- |
| Chat request (live SSE) | Browser → Lab → Foundry specialist(s) via explicit selection or **Auto-Route** (`direct`, `multi`, or `clarify`). | `POST /api/reviews` negotiates SSE (`Accept: text/event-stream`, JSON fallback) with catalog ID (or `auto` triage on `<= 400` chars), new message, and bounded history; backend calls Foundry with managed identity and `store=false`, streaming `start`/`status`/`delta`/`done` events (`X-Accel-Buffering: no`). |
| Parallel multi-specialist coordination | Lab (**Auto-Route** `multi`) → 2–3 Foundry specialists in parallel → merged attributed response. | Each specialist receives bounded history + a domain-scoped directive; Lab merges verified receipts and streams `### <Specialist>` sections without a hosted Coordinator hop. |
| Optional coordinator delegation | Optional Coordinator → specialist → Coordinator (custom [coordinator profile](reference/agent-profiles.md) or optional APIM review API only). | Full text task, evidence, source IDs, and tool result (`status`, `agent`, `output`, `call_id`). Retired in the live Lab. |
| Explicit chat save | Browser → Lab → Cosmos DB. | Client-submitted transcript; reopened receipts are marked unverified. |
| Structured review | Browser → Lab → Cosmos DB → Foundry. | Server-owned records, snapshots, specialist receipts, JSON results, coverage and exact-quote checks. |
| Operations & live health probes | Container Apps → Foundry (per-agent), Cosmos DB, MCP (`GET /api/health/dependencies?refresh=1`); diagnostics → Log Analytics. | Dependency readiness, timings, request metadata, and platform diagnostics (never prompts/transcripts). |
| Optional governed API | Authorized client → APIM → Foundry agent/coordinator. | Entra JWT claims, bounded request, gateway policies, managed-identity backend call, correlation IDs. |

## Agent collaboration

The Lab can route to enabled flagship specialists (**Customer Support**,
**Finance & Billing**, **Document Assistant**, **Purchasing & Orders**) via
**Auto-Route** or explicit selection. Created agents use the
[built-in template runtime](agent-creation.md#configuration-ownership) or native
`PromptAgentDefinition` (no tools or fixed read-only sample lookups; never
silently delegating to prebuilt specialists).

An operator can also [link a tested Foundry version](lab-evaluations.md#add-a-tested-version-to-chat)
for direct Chat. Its tools can take real actions the Lab can't verify. A link
needs separate Auto-Route consent before either triage or fallback can use it.

- **Streamlined Auto-Route (active):** With **Auto-Route** selected
  (`agent_id: "auto"`), Container Apps sends up to 400 characters from the latest user message
  to `WORKBENCH_TRIAGE_MODEL` (opt-in `cost`-mode `model-router-triage`, default
  timeout `20s` via `WORKBENCH_TRIAGE_TIMEOUT_SECONDS`). On a Model Router the call
  is pinned to `gpt-4.1-mini` (`WORKBENCH_TRIAGE_ROUTER_MODELS`; empty turns it off)
  so triage is fast. See [Lab configuration and cost](lab-configuration-and-cost.md).
  The model returns a strict allowlisted JSON decision:
  - `direct` — dispatches full prompt/evidence to one specialist over Private Endpoint via live SSE (zero Coordinator hop, 1× evidence tokens).
  - `multi` — invokes 2–3 specialists concurrently with domain-scoped directives, merges verified tool receipts, and returns attributed `### <Specialist>` sections.
  - `clarify` — uses the triage response to greet the user, explain the Lab, or ask for missing details. No specialist is called. The latest reply offers editable examples and import when available.
  - `fallback` — deterministically routes to the first eligible enabled specialist on triage timeout, budget refusal, or invalid JSON.
- **Optional Coordinator pattern (retired in live Lab; reference pattern):** A
  hosted coordinator owns the conversation and invokes specialists as tools
  ([coordinator profiles](reference/agent-profiles.md)).

<img alt="Routing comparison in Microsoft Foundry Agent Service: top band shows the live Lab's streamlined Auto-Route where Container Apps Triage Router classifies a bounded excerpt and dispatches directly to the selected specialist(s) over live SSE; bottom band shows the optional legacy Coordinator reference pattern where a Coordinator calls focused flagship specialists as tools (1–4) for human verification." src="images/agent-collaboration-dark.svg">

[View full size](images/agent-collaboration-dark.svg) · [Edit the SVG template](images/agent-collaboration.template.svg) · [Request and result example](reference/agent-profiles.md#example-handoff)

Optional **Coordinator reference pattern** steps (diagram bottom band):

| Step | Responsibility | What crosses the boundary |
| --- | --- | --- |
| Ask | User supplies question/evidence; backend calls configured coordinator via managed identity. | New message and bounded context. |
| Delegate | Coordinator picks a configured specialist tool (e.g., `support_escalation`, `finance_control`). | Full task, evidence, and source IDs. |
| Return | Specialist returns; wrapper accepts only completed, nonempty output. | Tool result (`status`, `agent`, `output`) with matching `call_id`. |
| Review | Lab verifies tool records; a human checks sources and decides next steps. | Findings, citations, questions, verification flags (not an approval or truth guarantee). |

Auto-Route triage is not a deterministic workflow engine; failed or timed-out
specialists report incomplete rather than fabricating answers. There are no
specialist-to-specialist calls, scheduled audit agents, agent-triggered emails,
or external business writes. Tool verification confirms which configured call
returned—not factual truth—though structured callers can apply
[`reviews.py`](../workbench/reviews.py) schema, coverage, and exact-quote
checks. Before editing a custom coordinator profile, read the
[profile contract](reference/agent-profiles.md#specialist-contract).

### Orchestration pattern

Among Microsoft's
[five AI agent orchestration patterns](https://learn.microsoft.com/azure/architecture/ai-ml/guide/ai-agent-design-patterns),
**Auto-Route** combines lightweight **handoff (routing)** (`direct`) with
bounded **concurrent** fan-out (`multi`), avoiding an extra Coordinator LLM hop
and duplicate evidence tokens. The optional **Coordinator** pattern calls
specialists as tools so control always returns to the coordinator. Sequential,
group chat, and magentic patterns are not used, and humans stay outside the
loop to review every answer.

<img alt="The Lab's routing architecture compared with Microsoft's five orchestration patterns: sequential, group chat, and magentic are not used; handoff (routing) and bounded concurrent fan-out are the closest matches. Three cards compare textbook Handoff, the optional Coordinator reference pattern, and the live Lab's Auto-Route direct/parallel specialist dispatch. People stay in charge and check each answer." src="images/orchestration-pattern-dark.svg">

[View full size](images/orchestration-pattern-dark.svg) · [Edit the SVG template](images/orchestration-pattern.template.svg)

*Pattern names and descriptions are adapted from the Azure Architecture Center
guide ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)). Schematics
are redrawn for this repository.*

### Applying the pattern to larger workflows

Extension guidelines (not implemented integrations; check
[Foundry extension guide](reference/architecture-assessment.md) before building
custom orchestration):

- **Separate analysis from routine processing:** Let agents interpret evidence; keep ingestion, validation, storage, and status tracking in ordinary code.
- **Spell out every handoff:** Pass task, source IDs, relevant evidence, expected schema, and action limits—never assume shared chat or disk state.
- **Use workflow controls for multistep jobs:** Dependency order, persisted job state, retries, and recovery belong in a workflow engine, not LLM routing alone.
- **Separate actions from findings:** Sending email, opening tickets, or mutating business systems needs scoped connectors, approvals, and idempotency.

## Component interactions

<img alt="Lab components and connections: the browser runs the React web app over same-origin HTTPS and Voice Live WebSockets (with Entra sign-in when enabled) to the Lab's internal Container App, where the FastAPI request boundary validates requests, application routes handle chat, Voice Live (/api/voice/config and WS /api/voice/session), history, reviews, agent creation, MCP tools, live dependency probes, and portable bundles, and FoundryGateway and the Voice bridge call Microsoft Foundry with a managed identity. Auto-Route dispatches directly or in parallel to the four flagship agents (Customer Support, Finance & Billing, Document Assistant as a native Prompt Agent, and MCP-backed Purchasing & Orders), all using the configured model deployment (model-router by default plus Voice Live). The routes read and write application records in Azure Cosmos DB (saved conversations are per-user with Entra sign-in, the default, and shared when it is off). Foundry's platform dependencies are Storage, Cosmos DB, Azure AI Search, and Key Vault." src="images/lab-components-dark.svg">

[View full size](images/lab-components-dark.svg) · [Edit the SVG template](images/lab-components.template.svg)

Blue arrows are app/agent calls; dashed green arrows are Lab-owned Cosmos DB
records (dedicated `workbench/conversations` container, separate from
Foundry-owned data); gray links are platform backing services. The Lab calls
hosted agents over HTTPS Responses API via managed identity and Foundry's
private endpoint, while library previews call model deployments directly.
Foundry executes hosted Python agents in VM-isolated sandboxes with delegated
VNet egress. Key Vault stores only necessary secrets (never transcripts or
browser-read). AI Search is a required platform dependency with no retrieval
tool enabled unless the optional [policy guidance lookup](knowledge-retrieval.md)
pilot is turned on.

### Code ownership

| Component | Implementation | Responsibility |
| --- | --- | --- |
| Browser shell & chat | [ChatWorkspace.tsx](../workbench/frontend/src/ChatWorkspace.tsx) | Catalog selection, draft input, chat, manual save/export, view navigation. |
| Agent creation | [AgentCreationWorkspace.tsx](../workbench/frontend/src/AgentCreationWorkspace.tsx), [agent_creation.py](../workbench/agent_creation.py) | Setup review, operator-confirmed publish, shared created-agent records, status polling, deletion ([ownership](agent-creation.md#configuration-ownership)). |
| HTTP boundary & Foundry client | [app.py](../workbench/app.py), [chat_reviews.py](../workbench/chat_reviews.py), [foundry_gateway.py](../workbench/foundry_gateway.py) | Origin/host checks, admission, bounded Responses calls, receipt correlation. |
| Request admission | [request_guard.py](../workbench/request_guard.py) | Custom-header, `Sec-Fetch-Site`, and origin checks on all data/mutating APIs. |
| Safety-block classification | [safety_errors.py](../workbench/safety_errors.py) | Maps Foundry content-safety blocks to `content_filtered` with no retry or unguarded fallback. |
| Input & result contract | [reviews.py](../workbench/reviews.py) | Structured schemas, criterion coverage, and exact-quote validation. |
| Cosmos DB history | [history.py](../workbench/history.py) | Partitioning, paging, conditional writes, stripping client receipt flags. |
| Hosted agent runtime | [agent_runtime/main.py](../workbench/agent_runtime/main.py), [hosted_runtime.py](../hosted-agents/hosted_runtime.py) | Deterministic template policies, built-in read-only sample lookups, shared Responses helpers. |

## Chat and delegation

<img alt="How a chat request flows with live Server-Sent Events (SSE) streaming and Auto-Route intent triage, in eight numbered steps: the browser posts to /api/reviews with Accept: text/event-stream or JSON fallback (1); after pre-flight admission checks, the live Lab runs an explicit agent or Auto-Route (bounded prompt excerpt sent to a triage model to pick direct specialist dispatch, parallel domain-scoped multi-specialist coordination, or a conversational reply without a specialist) with store=false (2–3), while the lower band shows the optional legacy Coordinator reference path (4–5); Container Apps applies X-Accel-Buffering: no, bounds response size, sends 15-second keepalives, and streams SSE start, status, delta, and done events (or JSON fallback) to the browser without saving (6). Later, only if the user saves, the browser posts to /api/conversations (7) and the Lab creates or conditionally updates Cosmos DB history with managed identity (8), shared without sign-in, or per-user with Entra sign-in." src="images/lab-request-flow-dark.svg">

[View full size](images/lab-request-flow-dark.svg) · [Edit the SVG template](images/lab-request-flow.template.svg)

Steps 1–6 handle one chat turn; steps 7–8 run only on explicit save:

1. Browser posts catalog ID (or `auto`), new message, bounded history, and chat ID to `POST /api/reviews` with `Accept: text/event-stream` (JSON fallback when declined). FastAPI runs origin, auth, input, catalog, budget, and admission-slot checks before streaming starts.
2. Backend calls Foundry over Private Endpoint with managed identity, `store=false`, and no automatic retry—either directly to the chosen specialist or via **Auto-Route** (`direct`, parallel `multi`, `clarify`, or deterministic `fallback`). The lower diagram band shows the optional retired Coordinator reference path.
3. Prebuilt hosted agents can reuse a chat session for up to 25 minutes after the last use to skip cold starts ([warm-up notes](lab-conversations.md#limits-and-request-behavior)). Linked hosted agents instead use a fresh, version-pinned session for each turn. The Lab checks the session identity before showing the answer. Linked Prompt agents use a versioned `agent_reference`. Neither path retries against the latest version.
4. Step 6 sets `Cache-Control: no-cache, no-store, no-transform` and `X-Accel-Buffering: no`, enforces `MAX_STREAMED_CHARS`, sends `: keepalive` every 15s, and streams `start`/`status`/`delta`/`reset`/`done`/`error` events without saving to Cosmos DB. Client disconnect cancels the worker and releases the slot lease (remote Foundry work may still finish).
5. Chat reports receipt verification flags without requiring a specialist call on every turn. Explicit saves use `POST /api/conversations` and `PUT /api/conversations/{id}` (`If-Match`); reopened chat receipts are marked unverified because transcripts come from the client.

### Failure and capacity boundaries

| Operation | Admission or deadline | Failure behavior |
| --- | --- | --- |
| Chat agent request | 4 shared agent slots, 20 starts/min, per-deployment request/token budget, 5s upload, 180s agent call. | Invalid requests fail pre-invocation; preview tool loops check budget before each call. Safety blocks return `content_filtered` (HTTP 400) with no retry/fallback; deadlines return timeout. |
| Structured review execution | Shares chat slots/start budget; max 4 runs per record. | Conditional start prevents races; safety blocks record `content_filtered` (no retry). |
| Review record API | 4 slots, 120 req/min, 35s deadline, 5s upload. | ETag conflicts return 409; resume polling via **Refresh**. |
| Chat history API | 4 slots, 60 req/min, 35s deadline. | Conditional writes prevent silent overwrite. |
| Specialist tools | Default 4 slots, 90s deadline (including wait). | Local timeout releases resources; remote work may continue. |

All limits are **process-local** (1 worker, 1 replica)—not subscription quotas
or distributed locks. Canceling a browser or server deadline does not guarantee
remote Foundry cancellation.

## Operations

<img alt="Operate and protect the Lab in three independent lanes. Observe: Lab runtime metadata goes to Azure Monitor Log Analytics, and optional agent trace metadata goes from Foundry hosted agents to Application Insights. Build and publish: a private build runner pushes the image to Azure Container Registry, and the Lab pulls and runs the pinned image by digest. Protect state: Terraform reads and writes state in an existing Azure Blob Storage backend. Azure Key Vault holds only necessary secrets." src="images/foundry-operations-dark.svg">

[View full size](images/foundry-operations-dark.svg) · [Edit the SVG template](images/foundry-operations.template.svg)

Three independent operational lanes:

- **Observe:** Platform/Lab metadata flows privately to Log Analytics via AMPLS (local key auth disabled); optional agent traces go to project-linked Application Insights. Dependency probes (`GET /api/health/dependencies`, `?refresh=1` from **Troubleshoot**, `/#architecture`) concurrently check Foundry per-agent endpoints, Cosmos DB, and MCP separately from `/healthz`. Alert notifications use existing or [opt-in Terraform email action groups](lab-diagnostics.md#terraform-managed-alert-delivery).
- **Build & publish:** Private Premium ACR (public access and admin disabled; DNS linked to both VNets) receives Linux Docker builds from an authorized private runner (managed identity preferred), verified for non-root user, matching pushed digest, and pull-by-digest.
- **Protect state & data:** Terraform reads/writes an external Entra-only private Blob backend; Cosmos DB permissions are container-scoped (shared history unless Entra sign-in is enabled; not an audit ledger; see [Lab runbook](../workbench/README.md)).

## Secret ownership

Prefer managed identity over keys. Store necessary passwords, tokens, and
certificates only in Key Vault—never in env files, tfvars, source, diagrams,
browser storage, CLI args, or plain Terraform attributes. Keep transcripts in
Cosmos DB, operational metadata in Log Analytics, and state in its encrypted,
locked private Blob backend. Use keyless ARM reads and preserve historical state
([credential handling guide](credentials.md)).

## Trust boundaries

| Boundary | Current implementation | Publication requirement |
| --- | --- | --- |
| Browser → Lab | Internal environment, source subnet allowlist, same-origin checks. | Enable Entra sign-in and owner-scoped history before real user data. |
| Lab → Foundry & Cosmos DB | Managed identity, curated catalog, container-scoped Cosmos role, dependency probes. | Approve data and backup retention before real data. |
| Client → APIM (optional) | Not deployed (config retained). | Redeploy and validate Entra issuer, audience, and caller allowlists. |
| APIM → Foundry (optional) | Not deployed (outbound VNet integration + managed identity). | Verify private DNS, backend path, managed-identity policy, limits, correlation IDs. |
| Coordinator → specialists | Named Foundry endpoints with managed identity. | Profile changes need a new deploy and per-tool target checks. |
| Admin → private data plane | Authorized private connectivity, project-scoped deploy identity. | Inventory before mutation; serialize deploys per agent. |
| Terraform → Azure | Keyless ARM ownership, separate Entra-locked remote state keys. | Preserve private backend path and historical state retention. |

Workload and management VNets can span regions (APIM's subnet must match APIM's
region). Outbound VNet integration never makes a public APIM gateway private.

## Review request

Optional **APIM** coordinator sequence (disabled by default; verify the
[APIM contract](reference/apim-review-api.md) with live acceptance tests before
publishing; [customer profiles](reference/agent-profiles.md) separate specialist
selection from the platform):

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

Never present a tool timeout as a completed review; ambiguous requests may
return a clarifying question without a specialist call.

## Delivery is separate from runtime

Terraform provisions the platform. The primary operations and deployment path is
the **private self-hosted GitHub Actions CI runner** VM in the peered management
VNet (private IP, OIDC auth, no Bastion required) running Terraform, private ACR
builds, and hosted-agent deploys. Bastion and jumpbox are optional fallbacks.
Pull-request CI runs locally with stubbed HTTP and touches no Azure resources.
The cost calculator is standalone, and Redis/semantic caching are intentionally
absent. See [private deployment](private-deployment.md) and
[production considerations](../README.md#scope-and-limitations).

## Related content

- [APIM AI Gateway](ai-gateway.md) · [Governed review API](reference/apim-review-api.md) · [Governance and risk map](governance.md)
- [Extension guide](reference/architecture-assessment.md) · [Private deployment](private-deployment.md) · [Credentials](credentials.md) · [Architecture artwork](images/README.md)
