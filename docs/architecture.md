# Architecture

[Home](../README.md) / [Docs](README.md) / Architecture

Microsoft Foundry hosts the prebuilt agents behind a `model-router` default
first model hop (with pinned `gpt-4.1` alongside for benchmarks and fallback),
the Lab runs on Azure Container Apps, Azure Cosmos DB stores application-owned
records, and private networking controls access. This page walks through the
default data flows, trust boundaries, operational paths (led by the private
GitHub Actions runner and keyless GitHub OIDC), optional Microsoft Entra ID
EasyAuth, optional Azure Front Door and Azure API Management (APIM) gateways,
optional jumpbox access through Azure Bastion, and monitoring design. Read it
before you extend or operate the sample.

> [!NOTE]
> The diagrams describe the implemented sample. Optional browser ingress through
> Application Gateway Web Application Firewall (WAF) v2 or Front Door Premium
> with Private Link is documented in the [application ingress guide](ingress-access.md).
> Front Door (`enable_front_door = false`) and Microsoft Entra ID EasyAuth
> (`entra_auth_enabled = false`) have optional, off-by-default Terraform in the
> Lab root and appear in the Azure architecture diagram as optional features.
> This repository doesn't deploy Application Gateway.

## Components at a glance

| Component | What it does | Important boundary |
| --- | --- | --- |
| Foundry project and models | Holds the model deployments, connections, and prebuilt agent endpoints in `hosted-agents-dev`. **`model-router`** (`2025-11-18`, `GlobalStandard`, `balanced` mode across **22 cost-capped models**, `$0` idle cost) is the default first model hop ([`model-router.tf`](../terraform/model-router.tf)), with pinned **`gpt-4.1`** (`2025-04-14`) deployed alongside as the explicit benchmark and fallback model. Terraform binds the `lab-baseline` Foundry Responsible AI policy ([`guardrails.tf`](../terraform/guardrails.tf)) to `model-router`, `gpt-4.1`, and additional managed deployments. | A Foundry project isn't an agent. The endpoint route decides which hosted-agent version receives traffic; live rollout and safety verification of the 22-model router subset and `lab-baseline` policy remain separately approval-gated ([governance](governance.md)). |
| Prebuilt agents | The coordinator calls one specialist, such as `application-review-agent` or `case-review-agent`, and returns findings. | Specialists receive complete text requests. They don't call each other or write to business systems. |
| The Lab | Provides the browser chat, Document reviews workflow, and optional **Create agent** page from `workbench/`. | The Lab accepts only the configured catalog and uses no browser Azure credentials. By default it serves shared fictional data without end-user sign-in; enabling opt-in Entra EasyAuth adds user sign-in and per-owner history. |
| Azure Cosmos DB | Stores Lab-owned conversations, review drafts, review results, and created-agent metadata in a dedicated `workbench` database and `conversations` container. | Foundry-owned data is separate. Records use the shared partition (`shared`) by default and switch to per-owner partitions (`owner:<oid>`) when Entra EasyAuth is enabled. Saved Lab records expire through a 30-day time to live (TTL). |
| Private network | Uses workload and management virtual networks, private endpoints, private DNS, and an approved source subnet. | Managed services are reached through private endpoints. Diagram boxes don't place those services inside a virtual network. |
| Private runner and OIDC | [`terraform/runner/`](../terraform/runner/README.md), [`terraform/identity/`](../terraform/identity/README.md), and [`terraform/github-state-access/`](../terraform/github-state-access/README.md) run the private Linux GitHub Actions runner and keyless GitHub OIDC identities as the primary private IaC, state-access, and Lab image deploy path. | No public IP, all inbound traffic denied, explicit private-endpoint-only outbound rules, idle self-deallocation after 30 minutes, and ABAC-scoped `ai-foundry/` Terraform state access. Pull request CI runs offline on GitHub-hosted runners. |
| Optional Entra EasyAuth | Enables Azure Container Apps built-in Microsoft Entra ID sign-in ([`entra-auth.tf`](../workbench/infra/entra-auth.tf)), fail-closed header validation ([`entra_auth.py`](../workbench/entra_auth.py)), creator allowlists, and per-owner Cosmos DB history isolation (`owner:<oid>`). | Off by default (`entra_auth_enabled = false`) and restricted to private deployments. Retires the shared creation key unless break-glass is explicitly enabled. Live Entra rollout remains approval-gated. |
| Optional jumpbox and Bastion | Provides an optional Windows jumpbox (`enable_jumpbox = false`) reached through the separately managed Standard Azure Bastion host (`terraform/bastion/`). | Both are optional and off by default. They are an interactive admin/demo path rather than the primary Terraform runner. The jumpbox's outbound public IP and administrator account, and Bastion's public IP, each need their own `approve_*` input. |
| Optional Front Door | Puts a public, WAF-filtered Front Door Premium endpoint in front of the Lab, limited to your own IP, when `enable_front_door` is set in the Lab root (`workbench/infra/`). Traffic reaches the internal Container Apps environment over Front Door-managed Private Link. | Off by default. The endpoint name is publicly resolvable, so it also needs `approve_public_front_door = true`. See the [application ingress guide](ingress-access.md#draft-front-door-limited-to-your-own-ip). |
| Optional APIM gateway | Publishes a governed `POST /reviews/responses` target when `enable_api_management` and `review_api` are configured. | APIM is disabled by default. Outbound virtual network integration doesn't make the gateway private, so enabling it also needs `approve_public_api_management = true`. |
| Monitoring | Platform and Lab logs use private Log Analytics paths. The monitoring root can connect a dedicated Application Insights resource for agent traces. | Logs contain request metadata, not prompts or transcripts. The project telemetry connection is opt-in. |

For every Azure service and private endpoint on one page, with numbered
request steps, see
[Azure architecture at a glance](images/azure-architecture-dark.svg). For how
presenters, employees, and customers can reach the Lab, including the optional
Front Door and Application Gateway paths, see
[How people reach the Lab](images/lab-access-paths-dark.svg).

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

<img alt="How the Lab handles a request: a person on an approved private network (with optional Bastion VM, Front Door, and Entra EasyAuth off by default) sends a request over HTTPS to the Lab in Container Apps (step 1), the Lab calls Foundry Agent Service with its managed identity (step 2), the coordinator and specialists run on model-router (22 models) by default with pinned gpt-4.1 under the lab-baseline RAI policy and return a result (step 3), and the Lab responds to the browser (step 4). Saving records to Azure Cosmos DB is a separate step 5: chats only when requested, review drafts and results saved by the server, and created-agent records. Default mode uses shared fictional records; opt-in Entra EasyAuth enables per-owner Cosmos history. Optional API Management sits outside the default flow." src="images/foundry-overview-dark.svg">

[View full size](images/foundry-overview-dark.svg) · [Edit the SVG template](images/foundry-overview.template.svg)

The diagram uses [official Microsoft Azure architecture icons](images/README.md)
in logical runtime and operations views. Boxes identify components, not physical
virtual network placement. Foundry and Cosmos DB are managed services reached
through private endpoints. Custom review agents aren't Microsoft products.

The overview shows the default request and data paths. It isn't a live resource
inventory. Steps 1 to 4 follow one request: the browser calls the Lab, the Lab
calls an agent (routed through `model-router` by default under `lab-baseline`
RAI, with pinned `gpt-4.1` available for benchmarks and fallback), and the
result comes back. Step 5, the dashed green path, is a separate record save.
Chat is saved only when you ask for it, and the server saves structured review
drafts and results. Not every agent response is saved. Default mode stores
shared records without end-user sign-in; enabling opt-in Entra EasyAuth adds
user sign-in and per-owner Cosmos DB history. APIM sits outside the default
flow and stays disabled until you enable it.

The Lab uses its own remote state key. Pick the view that answers your
question:

| View | Use it to understand | Scope |
| --- | --- | --- |
| [Agent creation](agent-creation.md) | How a prepared task setup becomes a named, usable Foundry agent. | Opt-in publication, shared registry, and recovery. No cloud creation in local preview. |
| [Agent collaboration](#agent-collaboration) | Who asks whom, what information is passed, and who checks the result. | Default coordinator and review specialists. |
| [Orchestration pattern](#orchestration-pattern) | Which of Microsoft's agent orchestration patterns the coordinator resembles, and how it differs. | Default coordinator. |
| [Component interactions](#component-interactions) | What runs where and which component owns each interaction. | Platform and application components. |
| [Chat and delegation](#chat-and-delegation) | How a browser request reaches a specialist and when chat is saved. | Existing Lab chat path. |
| [Review persistence and recovery](review-workflow.md#execution-and-persistence) | What is saved before execution and how clarification and interruptions behave. | Optional Document reviews workflow. |
| [Operations](#operations) | How builds, monitoring, private access, and state are separated. | Platform configuration. |
| [Terraform deployment](architecture-assessment.md#terraform-first-deployment) | What each stack owns and which Microsoft patterns fit. | Infrastructure and release ownership. |
| [Optional APIM request](#review-request) | What an authorized gateway request would look like. | Target only. The gateway isn't deployed. |

## Default data flows

| Flow | Path | What crosses the boundary |
| --- | --- | --- |
| Chat request | Browser → The Lab → Foundry named agent endpoint → `model-router` (default) or pinned `gpt-4.1`. | The selected catalog ID, the new message, and bounded prior turns. The backend sends the request with managed identity and `store=false`. Inference runs under the `lab-baseline` RAI policy, using `model-router` (22 cost-capped models, `balanced`, `$0` idle cost) as the default first model hop and pinned `gpt-4.1` for explicit benchmark or fallback calls. |
| Specialist delegation | Coordinator → selected specialist → coordinator. | A complete text task, supplied evidence, source identifiers, and a tool result with `status`, `agent`, `output`, and the matching `call_id`. |
| Explicit chat save | Browser → The Lab → Cosmos DB. | Saved transcript data that the client submits, stored in the `shared` partition by default or in `owner:<oid>` when opt-in Entra EasyAuth is enabled. Reopened receipts are marked unverified because the client can submit transcript data. |
| Structured review | Browser → The Lab → Cosmos DB → Foundry. | Server-owned review records (scoped to `shared` by default or `owner:<oid>` under Entra EasyAuth), execution snapshots, specialist receipts, JSON results, coverage checks, and citation checks. |
| Operations | Container Apps and Foundry diagnostics → Log Analytics. | Request metadata, dependency status, timings, and platform diagnostics. Prompts and transcripts aren't logged, by design. |
| Optional governed API | Authorized client → APIM → Foundry coordinator. | Entra bearer token claims, the bounded review request, gateway policy checks, managed-identity backend call, and correlation IDs. |

## Agent collaboration

The diagrams in this section describe the existing coordinator. Created agents
published from the Lab use the [built-in template runtime](agent-creation.md#configuration-ownership):
four supplied-text jobs have no tools, and the workflow job has only two
simulated read-only lookups. They don't silently delegate to these review
specialists.

The default review pattern has one coordinator and two specialist tools, not a
network of agents freely messaging each other. The coordinator owns the
conversation. Specialists receive a complete request and return their findings
to that same coordinator.

<img alt="Default agent collaboration in four numbered steps: you ask in the Lab with supplied evidence; in Foundry Agent Service (private endpoint, using model-router across 22 models under lab-baseline RAI as the default hop with pinned gpt-4.1 alongside), the Checklist and case helper calls one specialist, the Checklist reviewer or the Case notes summarizer; the coordinator returns findings with a tool record; and a person checks the answer against the evidence" src="images/agent-collaboration-dark.svg">

[View full size](images/agent-collaboration-dark.svg) · [Edit the SVG template](images/agent-collaboration.template.svg) · [Request and result example](agent-profiles.md#example-handoff)

| Step | Responsibility | What crosses the boundary |
| --- | --- | --- |
| Ask | A person supplies the question and evidence in the Lab. The backend calls the configured named agent by using managed identity. | The new message and bounded conversation context. |
| Delegate | The coordinator selects a specialist tool: `inspect_application` or `inspect_case` in the default setup. Its instructions allow both only when the user directly asks for both review types. | A text request containing the full task, supplied evidence, and source identifiers. |
| Return | The specialist responds to the coordinator's tool call. The tool wrapper accepts only a completed, nonempty response. | A tool result containing `status`, `agent`, and `output`. The Responses protocol carries the matching `call_id`. |
| Review | The Lab checks the tool record and displays the answer. A person verifies sources and decides what to do next. | Findings, source references, questions, and verification flags. These aren't an approval or a guarantee of truth. |

The model picks the route from the configured tools. This isn't a deterministic
workflow engine. An unclear request should produce one clarifying question
before any specialist call. A failed or timed-out call must be reported as
incomplete, never replaced with an invented review. The sample has no direct
specialist-to-specialist calls, scheduled audit agents, agent-triggered email,
or external business writes. Optional infrastructure health notifications are
separate from agent behavior.

Steps 2 and 3 in the diagram are the request and response stages of the
**same agent**. The blue service boundary is logical hosting, not a virtual
network. The specialist boxes represent custom code. The diagram shows the Lab's default **Checklist and case helper**,
which uses the example profile's `inspect_application` and `inspect_case`
tools. **Checklist and case helper (base setup)** uses `review_application`
and `review_case` with the same specialist targets. Both are configurations of
the same review capabilities, not separate planning and review features.
Profiles can change tool names and targets, so read the
[profile contract](agent-profiles.md#specialist-contract) before changing them.

This design keeps roles and handoffs clear, but it isn't production-ready.
Tool verification tells you which configured call returned a result. It can't
tell you whether every statement is true. Structured reviews add
[coverage, citation, and saved-result checks](review-workflow.md#execution-and-trust).
Ordinary chat can also return clarification without a specialist receipt.

### Orchestration pattern

Microsoft's [AI agent orchestration patterns](https://learn.microsoft.com/azure/architecture/ai-ml/guide/ai-agent-design-patterns)
guide names five multi-agent patterns. The default coordinator is closest to
**handoff**, which the guide also calls routing: the coordinator's model picks
the specialist for each request. It differs in one important way: control never
transfers. Specialists are called as tools, each result returns to the
coordinator, and the coordinator writes the answer.

<img alt="The Lab's coordinator compared with Microsoft's five orchestration patterns: sequential, group chat, and magentic are not used, concurrent is not the default, and handoff (routing) is the closest match. In the guide's handoff, control moves from agent to agent; in the Lab, specialists work as the coordinator's tools, every result comes back to it, and control stays with it. A person checks each answer." src="images/orchestration-pattern-dark.svg">

[View full size](images/orchestration-pattern-dark.svg) · [Edit the SVG template](images/orchestration-pattern.template.svg)

The Lab doesn't use sequential, group chat, or magentic orchestration. When a
user directly asks for both review types, the coordinator can call both
specialists on the same request, which is the nearest the Lab gets to
concurrent orchestration. People stay outside the agent loop: they answer
clarifying questions and check each answer, and no agent approves, denies, or
acts on the result.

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

<img alt="Lab components and connections: the browser runs the React web app over same-origin HTTPS (shared fictional data by default, or opt-in Entra EasyAuth) to the Lab's internal Container App, where the FastAPI request boundary validates requests, application routes handle chat, history, reviews, and agent creation, and FoundryGateway calls the Checklist and case helper in Microsoft Foundry with a managed identity. The coordinator calls the Checklist reviewer or Case notes summarizer, and inference runs through Foundry Models under the lab-baseline RAI policy: model-router (22 models, balanced) by default, with pinned gpt-4.1 as fallback and benchmark at zero idle cost. The routes read and write shared or per-owner application records in Azure Cosmos DB. Foundry's platform dependencies are Storage, Cosmos DB, Azure AI Search, and Key Vault." src="images/lab-components-dark.svg">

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
previews and default agent-creation calls target **`model-router`**
(`2025-11-18`, `GlobalStandard`, `balanced` mode across **22 cost-capped
models**, `$0` idle cost) as the default first model hop, with pinned
**`gpt-4.1`** (`2025-04-14`) deployed alongside for explicit benchmarks and
fallback. Both deployments carry the `lab-baseline` Responsible AI policy. The
coordinator invokes specialists using the same Responses API pattern. Foundry
runs these custom Python agents in managed, VM-isolated session sandboxes,
separate from the Lab's Container App. They call the configured model
deployment for inference; the delegated agent network provides private data
access.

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
| Optional Entra EasyAuth | [entra_auth.py](../workbench/entra_auth.py) | Fail-closed Container Apps EasyAuth principal parsing, group-overage handling, creator allowlists, and signed-in owner resolution when `WORKBENCH_ENTRA_AUTH_ENABLED=true`. |
| Safety-block classification | [safety_errors.py](../workbench/safety_errors.py) | Classifies Foundry content-safety errors and filtered Responses payloads as `content_filtered` with no automatic retry or unguarded fallback. |
| Review record controller | [review_runs.py](../workbench/review_runs.py) | Server-owned records, conditional starts, input snapshots, local tasks, and effective status. |
| Input and result contract | [reviews.py](../workbench/reviews.py) | Structured schemas, criterion coverage, and exact-quote validation. |
| Cosmos DB adapter and chat history | [history.py](../workbench/history.py) | Shared partition (`shared`) by default or per-owner partition (`owner:<oid>`) under Entra EasyAuth, paging, conditional writes, and clearing client-supplied receipt flags. |
| Coordinator tools | [coordinator main.py](../hosted-agents/review-coordinator-agent/main.py) | Profile-defined target selection, specialist timeout and concurrency, and structured tool results. |

## Chat and delegation

<img alt="How a chat request flows, in eight numbered steps: the browser posts the message and bounded history to /api/reviews (1); after admission checks, FastAPI calls the Foundry coordinator (using model-router by default under the lab-baseline RAI policy) with its managed identity and store=false (2); if a specialist is selected, the coordinator sends it the full request (3) and receives a completed result (4); the coordinator returns the final answer and tool outputs (5); and the Lab returns the answer with receipt status, without saving it (6). Later, only if the user saves, the browser posts to /api/conversations (7) and the Lab creates or conditionally updates the shared or per-owner Cosmos DB record (8)." src="images/lab-request-flow-dark.svg">

[View full size](images/lab-request-flow-dark.svg) · [Edit the SVG template](images/lab-request-flow.template.svg)

Steps 1 to 6 follow one chat request. Steps 7 and 8 happen later, only if the
user saves the chat. The browser sends the selected catalog ID, new message,
bounded prior turns, and a random chat ID to `POST /api/reviews`. FastAPI
rejects disallowed origins, unknown agents, and invalid or oversized input
before invoking Foundry. The backend uses managed identity with a named agent
Responses client, `store=false`, and no automatic model retry. Follow-ups in the
same chat reuse that chat's Foundry agent session for up to 10 minutes, and the
coordinator likewise reuses each specialist's session, so later turns skip
sandbox cold starts. The coordinator may select a configured specialist or ask
for clarification without invoking one. Each specialist call is separately
bounded and returns a named success result only after a completed, nonempty
response.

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

<img alt="Operate and protect the Lab in three independent lanes. Observe: Lab runtime metadata goes to Azure Monitor Log Analytics, and optional agent trace metadata goes from Foundry hosted agents to Application Insights. Build and publish: the private GitHub Actions runner in terraform/runner/ uses keyless GitHub OIDC over private endpoints to push the image to Azure Container Registry, and the Lab pulls and runs the pinned image by digest. Protect state: Terraform runs primarily from the private runner with keyless GitHub OIDC and ABAC-scoped Entra access (jumpbox and Bastion are optional and off by default), reading and writing state in a private Azure Blob Storage backend provisioned via terraform/bootstrap/ or an existing private backend. Azure Key Vault holds only necessary secrets." src="images/foundry-operations-dark.svg">

[View full size](images/foundry-operations-dark.svg) · [Edit the SVG template](images/foundry-operations.template.svg)

Each row is a separate operational path, not a sequence of deployment steps.
Optional agent traces come from the Foundry hosted agents, through Application
Insights connected to the Foundry project. The Lab itself sends only request
metadata to Azure Monitor. The primary private build, deployment, and Terraform
path uses the private Linux GitHub Actions runner
([`terraform/runner/`](../terraform/runner/README.md)) paired with keyless
GitHub OIDC identities
([`terraform/identity/`](../terraform/identity/README.md) and
[`terraform/github-state-access/`](../terraform/github-state-access/README.md)):
no inbound ports, explicit private-endpoint-only outbound rules, and automatic
idle deallocation after 30 minutes. The Windows jumpbox (`enable_jumpbox =
false`) and Azure Bastion (`terraform/bastion/`) are optional and off by
default. Terraform state uses a private Azure Blob Storage backend with public
access and shared keys disabled, provisioned via
[`terraform/bootstrap/`](../terraform/bootstrap/README.md) or an existing
protected private backend, with ABAC-scoped Entra state access (`ai-foundry/`
prefix).

Cosmos DB permissions are container-scoped. By default saved history is shared
(`workspace = "shared"`), isn't private per user, and isn't an audit trail;
enabling opt-in Entra EasyAuth isolates saved conversations and document
reviews per signed-in owner (`workspace = "owner:<oid>"`). See the
[Lab runbook](../workbench/README.md).

The limits and deadlines in
[Failure and capacity boundaries](#failure-and-capacity-boundaries) are
process-local and require one worker and one replica. Dependency probes are
cached, bounded, and separate from process liveness. Delivered notifications
need action groups. The Lab can reuse existing groups or
[create an opt-in email group with Terraform](lab-diagnostics.md#terraform-managed-alert-delivery).
No recipients are configured by default.

The Lab's Premium Azure Container Registry (ACR) has a private endpoint and
public access disabled. Private DNS links cover both workload and management
networks. Image builds run with Linux Docker on the private GitHub Actions
runner (`terraform/runner/`) using keyless GitHub OIDC (`gh-lab-image-deploy`)
with registry-scoped push and pull access. The helper validates the non-root
image, checks the pushed registry digest against the local build, and verifies
a pull by digest. Log Analytics ingestion and query are private-only through
the existing Azure Monitor Private Link Scope (AMPLS). Registry admin and Log
Analytics local key authentication remain disabled.

## Secret ownership

Managed identity and keyless GitHub OIDC are preferred to storing service keys.
Key Vault is the required home for necessary passwords, API keys, tokens,
optional Entra EasyAuth client secrets, and certificates. Keep secret values
out of environment files, Terraform variables, source, diagrams, browser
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
| Browser to the Lab | Internal environment, approved source subnet allowlist, same-origin request checks, and shared fictional records by default (`entra_auth_enabled = false`). Optional Entra EasyAuth (`entra_auth_enabled = true`) adds interactive sign-in, creator allowlists, and per-owner Cosmos DB history (`owner:<oid>`). | Enable and verify Entra EasyAuth and owner-scoped history authorization before real user data. |
| The Lab to Foundry and Cosmos DB | Managed identity, curated agents, `model-router` default with `lab-baseline` RAI policy, container-scoped Cosmos DB role, and periodic dependency checks. | Complete live `lab-baseline` / 22-model router rollout verification and approve data and backup retention before real data. |
| Client to APIM (optional) | Not deployed. Configuration is retained. | Redeploy the gateway and validate Entra issuer, audience, and authorized caller claims. |
| APIM to Foundry (optional) | Not deployed. Target uses virtual network integration and managed identity. | Verify private DNS, backend path, managed-identity policy, request limits, and correlation IDs. |
| Coordinator to specialists | Named Foundry endpoints with managed identity. | Profile-based bindings require a new deployment and per-tool target checks. |
| Administration to private data plane | Private GitHub Actions runner (`terraform/runner/`) with keyless GitHub OIDC (`terraform/identity/`) over private endpoints. Optional jumpbox and Bastion stay off by default. | Inventory before mutation. Serialize deployment per agent. |
| Terraform to Azure | Keyless GitHub OIDC and Entra ARM/state ownership from the private runner, distinct remote state keys, ABAC `ai-foundry/` prefix scoping, and private Blob state locking (`terraform/bootstrap/` or existing backend). | Preserve private backend connectivity and historical state retention. |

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

Terraform provisions the platform and Lab roots. The private GitHub Actions
runner (`terraform/runner/`) paired with keyless GitHub OIDC
(`terraform/identity/` and `terraform/github-state-access/`) is the primary
private IaC, state-access, Lab image build, and hosted-agent publishing path,
while the Windows jumpbox and Azure Bastion remain optional and off by default.
Pull request continuous integration (CI) runs offline on GitHub-hosted runners
using local tests and mocked HTTP, without creating Azure resources. The cost
calculator is an analysis tool, not an agent dependency. Redis and semantic
caching are intentionally absent.

See [private deployment](private-deployment.md) for the operational sequence and
[production considerations](../README.md#scope-and-limitations) before using
confidential data or scaling beyond the sample configuration.

## Related content

- [Agent governance and risk map](governance.md)
- [Extension guide](architecture-assessment.md)
- [Private deployment runbook](private-deployment.md)
- [Credential handling guide](credentials.md)
- [Architecture artwork](images/README.md)
