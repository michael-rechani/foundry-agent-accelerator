# Threat model

[Home](../README.md) / [Docs](README.md) / Threat model

This page lists what the Lab protects, where trust changes hands, and the main
threats to it. Each threat says what exists today (with file and line), the
known gap, and the control a customer should add. It extends the
[governance risk map](governance.md), which maps controls to the
[OWASP Top 10 for Agentic Applications 2026](https://genai.owasp.org/resource/owasp-top-10-for-agentic-applications-for-2026/)
(ASI01 to ASI10), and uses the same status words. It doesn't replace that page
or contradict it.

This is a self-assessment of a sample. It isn't a penetration test, an audit, or
a production-readiness claim. File and line references were checked against the
repository when this page was written; if a line has moved, search for the
name.

## In this guide

- [Assets](#assets)
- [Trust boundaries](#trust-boundaries)
- [Threats](#threats)
- [Turn on more Foundry content filters](#turn-on-more-foundry-content-filters)
- [Other gaps](#other-gaps)
- [Before real data](#before-real-data)

| Status | Meaning |
| --- | --- |
| **Covered** | An enforced control exists and a test or check protects it. |
| **Partly covered** | A control exists, but it's model-level, process-local, or untested live. |
| **Gap** | No control today. |

## Assets

| Asset | Where it lives | Why it matters |
| --- | --- | --- |
| Model and agent spend | Foundry model deployments and hosted-agent runtimes, shared by everyone who can reach the Lab. | Anyone who can chat spends the owner's money. |
| Saved chats and created-agent setups | Cosmos DB container `conversations`, 30-day TTL (`workbench/infra/history.tf:35`). | User text, and with Entra sign-in a name, UPN, and object ID (`created_by`). |
| Lab managed identity | One identity with Foundry User on the project and a container-scoped Cosmos role ([permissions](permissions.md)). | Every request the Lab makes to Foundry runs as it. |
| Foundry project identity | Search, Storage, and Cosmos data roles for the Agent Service ([permissions](permissions.md)). | Shared by every agent in the project. |
| Deploy and recording identities | Entra apps trusted by GitHub OIDC (`terraform/identity/`). | They can change the Lab or call Foundry. |
| Self-hosted runner | One Linux VM that runs the deploy and recording jobs (`terraform/runner/`). | It holds a sign-in token for a few minutes per job and reaches private endpoints. |
| Terraform state | Private blob backend ([lab deployment](lab-deployment.md)). | State describes every resource and can contain sensitive values. |
| Source, images, dependencies | This repository, the Lab image, hosted-agent packages. | What gets built is what runs with the identities above. |

## Trust boundaries

The [architecture page](architecture.md#trust-boundaries) lists the
publication requirement for each boundary. This table adds the view of someone
attacking it.

| Boundary | What crosses it | What enforces it today |
| --- | --- | --- |
| Network → Lab | Browser requests from the approved source subnet. | Internal Container Apps environment (`workbench/infra/main.tf:548`), one `jumpbox-only` allow rule, HTTPS only (`workbench/infra/main.tf:704-713`). |
| Lab user → Lab | Chats, uploads, create and delete calls. | Request-origin checks. Entra sign-in, the Terraform default, can be turned off ([access](lab-pages-and-access.md#who-can-open-the-lab-and-what-do-they-share)). |
| Document or tool output → model | Uploaded text, retrieved passages, tool results. **Untrusted.** | Instructions that call it untrusted data, read-only tools, thin Foundry guardrails. |
| Lab → Foundry, Cosmos | Model calls, saved records. | Managed identity, no keys, private endpoints. |
| Lab → customer endpoint (opt-in) | Quick Check questions, an endpoint-scoped token or a Key Vault secret, replies. | Admin allow-list of endpoints and hosts, HTTPS only, no redirects, local and platform addresses refused, no Foundry token ([customer endpoints](customer-endpoints.md#threats-and-how-the-adapter-handles-them)). |
| GitHub → runner → Azure | Workflow code, images, a short-lived OIDC token. | Dispatch from `main` only, SHA and image-digest checks, environment branch policy. |
| Operator → Terraform state | State reads and writes. | Entra-locked private backend ([permissions](permissions.md)). |

When Entra sign-in is on, the Lab trusts the `X-MS-CLIENT-PRINCIPAL` headers
that Container Apps adds (`workbench/entra_auth.py:273-330`). That is safe only
because ingress is restricted to the approved subnet, so a caller can't reach
the app and set those headers itself. Don't widen ingress without revisiting
this.

The Experiments page adds two read-only routes, `GET /api/experiments` and
`GET /api/experiments/{id}` (`workbench/experiments_api.py:370-409`). They serve
report files bundled in the image and call no Azure service. They use the same
request-origin check and a rate limit like the Lab's other read routes, so they
add no unauthenticated surface. The files are treated as untrusted input: a
size cap, a field-by-field check that drops unknown fields, and an id that must
match a strict pattern and is only looked up among files already listed, never
used as a path (`workbench/experiments_api.py:37`, `:301-361`). Symlinks and
non-`.json` files are skipped. The page shows every value as text. Anyone who
can change the image can change the reports, so they carry made-up or
reviewed data only.

The Compare step adds two more read-only routes, `GET /api/comparisons/runs`
and `GET /api/comparisons` (`workbench/experiments_api.py`,
`workbench/experiment_compare.py`). They read only reports that already passed
the same check, with the same origin check and rate limit. The `ids` are
matched against the strict id pattern and only looked up among reports already
listed, and at most 4 are accepted. They call no model and no Azure service.

## Threats

| Threat | OWASP | Status |
| --- | --- | --- |
| [Prompt injection, direct and indirect](#1-prompt-injection-direct-and-indirect) | ASI01, ASI02, ASI06 | Partly covered |
| [Data exposure between Lab users](#2-data-exposure-between-lab-users) | ASI03, ASI06 | Partly covered |
| [Denial of wallet](#3-denial-of-wallet) | ASI08 | Partly covered |
| [Supply chain](#4-supply-chain) | ASI04 | Partly covered |
| [Over-broad identities](#5-over-broad-identities) | ASI03 | Partly covered |
| [The self-hosted runner](#6-the-self-hosted-runner) | ASI03, ASI04 | Partly covered |

### 1. Prompt injection, direct and indirect

Direct: a user types instructions meant to override the agent. Indirect (also
called XPIA): the instructions sit in an uploaded document, a retrieved
passage, or a tool result, and the user never sees them.

**Today**

- Instructions tell the model to treat evidence as untrusted data, not as
  instructions (`workbench/reviews.py:74`,
  `workbench/agent_runtime/mcp_client.py:771`, `workbench/intent_router.py:321`).
- The Foundry policy `lab-baseline` blocks `Hate`, `Sexual`, `Selfharm`, and
  `Violence` at `Medium` on prompts and completions, blocks direct and supported
  document attacks on prompts, and blocks protected text while annotating
  protected code in completions ([policy](../terraform/guardrails.tf)). It is bound to every
  Terraform-managed deployment, including Model Router (`terraform/main.tf:58`,
  `terraform/main.tf:73`, `terraform/model-router.tf:8`).
- **Foundry's PII filter is not configured.** The optional API
  Management AI Gateway can call a separate Azure AI Content Safety resource
  (`terraform/variables.tf:404-406`, `terraform/ai-gateway.tf:134-146`). It's
  off unless an operator sets `ai_gateway`, and the Lab's chat path doesn't go
  through it.
- The tools are the real limit on damage. Every tool is read-only and returns
  example records (`workbench/mcp_tools.py:9`, `workbench/mcp_tools.py:84`).
  No agent has a shell or free internet access. The Search endpoint must be an
  HTTPS `*.search.windows.net` URL and redirects are refused
  (`workbench/agent_runtime/mcp_client.py:243-262`,
  `workbench/agent_runtime/mcp_client.py:517-529`).
- Live probing before the document shield was configured found that the deployment filters did not block an
  attachment-footnote injection. The agent's instructions resisted it
  ([governance](governance.md#risk-map), `terraform/README.md#foundry-safety-guardrails`).
- A person makes every decision. No agent approves, denies, or acts.

**Gap**

- The document shield requires supported document formatting and doesn't cover
  every untrusted input. Instructions still matter; OWASP says there's no
  foolproof prevention.
- There is no per-call policy that allows, denies, or asks for approval on a
  tool call.
- Per-agent web search is an egress path if an operator enables it
  (`workbench/agent_publisher.py:76-78`, default off). Search results are
  untrusted content that the model then reads.
- Automated live adversarial tests aren't part of CI.

**Recommended control**

- Before real documents, turn on the indirect-attack filter, and measure it
  ([steps](#turn-on-more-foundry-content-filters)).
- Keep tools read-only. If an agent gains a tool that changes anything, add an
  approval step bound to that action and a per-call policy first.
- Leave per-agent web search off unless the use case needs it, and list the
  allowed domains when it's on.
- Run the live injection probes after every model, region, or policy change.

### 2. Data exposure between Lab users

**Today**

- With sign-in off (`entra_auth_enabled = false`), saved chats go in one shared partition, so
  everyone who can open the Lab can read, change, and delete them
  (`workbench/entra_auth.py:17`, `workbench/history.py:185`,
  `workbench/history.py:415`).
- With Entra sign-in on, saved chats move to a partition per user
  (`owner:<oid>`, `workbench/entra_auth.py:244`). Another user's or an old
  shared record returns `404` (`workbench/history.py:323-324`). Records expire
  after 30 days (`workbench/history.py:419`).
- Nothing is saved unless the user presses Save. Foundry calls use `store=false`
  ([conversations](lab-conversations.md)).
- Logs hold metadata only, not prompt or answer text
  (`workbench/telemetry.py:27-28`).

**Gap**

- **Created-agent setups are shared in every mode.** They're read from the
  `shared` partition even with Entra on (`workbench/history.py:207-211`).
- All users share one Lab identity, the same agent endpoints, and the same rate
  and model limits (`workbench/history.py:248`, `workbench/model_budget.py:76`).
- Terraform turns Entra sign-in on by default. When it's on, any user in the tenant who can
  get a token for the app can sign in unless the enterprise application requires
  user assignment ([how to set it](lab-pages-and-access.md#turn-on-entra-sign-in)).
  Creator allowlists limit who can create, resume, and delete, not who can chat.
- A live test with a separate non-creator Entra account hasn't been done
  ([governance](governance.md#risk-map)).
- `created_by` stores a display name, UPN, and object ID in Cosmos for 30 days.
  That is personal data.
- The voice WebSocket is allowed by origin only, so a voice session isn't
  attributed to a user (`workbench/voice_live_service.py:158-163`).

**Recommended control**

- Treat the default Lab as a shared demo for trusted people and sample data.
- For anyone else, turn on Entra sign-in with user assignment required, and run
  the non-creator test.
- Decide on retention, and whether `created_by` is acceptable, before real data.
- Keep one customer or team per Lab deployment until created-agent setups are
  scoped per user.

### 3. Denial of wallet

Anyone with a way into the Lab can spend model money. The Lab now caps model
turns per day and has a pause switch. The caps are in memory, so they're a
safety net, not a hard billing limit.

**Today**

- Daily turn budgets: 200 per caller and 1,000 for the whole Lab, counted per
  UTC day (`workbench/usage_limits.py`, `workbench/chat_reviews.py`). A turn that
  hits a limit gets 429 with `Retry-After` and no model call. A busy answer
  gives the turn back. Unset means these defaults, and `0` means unlimited
  ([settings](lab-configuration-and-cost.md#daily-limits-and-the-pause-switch)).
- Caller: the Entra object ID when sign-in is on, otherwise one shared
  `anonymous` bucket. Client headers are never used to pick the bucket
  (`workbench/usage_limits.py:42`).
- Pause switch: `lab_paused = true` (`WORKBENCH_PAUSED`) makes the Lab answer
  503 "The Lab is paused by its owner" to model turns, test runs and voice
  sessions. Pages, configuration and saved chats still work
  (`workbench/chat_reviews.py`, `workbench/lab_evaluations.py`, `workbench/routes_voice.py`).
- Size caps: chat requests over 64 KiB are refused (`workbench/request_guard.py:14`),
  and a reply over 100,000 characters is replaced with a "too large" error
  (`workbench/chat_reviews.py`).
- Rate gates: model calls `RateGate(20, 4)` (`workbench/app.py`), document
  extraction `RateGate(per_minute=30, concurrent=4)` (`workbench/routes_documents.py`), MCP tools
  `RateGate(120, 16)` (`workbench/mcp_tools.py:453`), saved chats `RateGate(60, 4)`
  (`workbench/history.py:248`).
- Per-model request and token budgets apply to deployments that have limits
  configured (`workbench/model_budget.py:63`, [model limits](lab-configuration-and-cost.md)).
- One replica (`workbench/infra/main.tf:739-740`) and bounded deadlines.
- An optional subscription budget raises alerts (`workbench/infra/budget.tf`).

**Gap**

- Without sign-in, every caller shares the `anonymous` bucket, so the
  per-caller cap is really a second Lab-wide cap. One user can use the whole
  allowance.
- Counters live in memory in each replica. With more replicas the cap is
  replicas times the limit. A restart or a new revision resets them to zero.
- A turn count isn't a cost. A long turn costs more than a short one. Token
  counts in budgets are estimates, and deployments without limits aren't
  checked.
- Voice sessions and agent creation aren't counted in the daily budget, and the
  pause switch doesn't stop agent creation. Use `agent_creation_enabled = false`
  and `voice_live_enabled = false` for those.
- `lab_budget` is optional and defaults to unset. A budget alert doesn't stop
  spending.
- The Log Analytics daily cap is opt-in. It defaults to no cap, so existing
  deployments have none (`log_analytics_daily_quota_gb`,
  `terraform/keyless-accounts.tf:11`).
- Hosted-agent runtime and build costs continue after a browser closes or
  creation is turned off ([agent creation](agent-creation.md)).
- There's no automatic shutdown. The pause switch is manual.

**Recommended control**

- Turn on Entra sign-in so each person gets their own daily budget.
- Keep the default turn limits, or lower them for a customer Lab. Don't set
  `0` (unlimited) outside a trusted demo.
- Expect the real cap to be replicas times the limit. Today the Lab runs one
  replica.
- Set `lab_budget` with contacts, and set `model_limits` on every deployment.
- Set a Foundry token-per-minute quota on each deployment as a hard cap that
  doesn't depend on the Lab.
- Set `log_analytics_daily_quota_gb` on existing deployments.
- Know the [stop-everything steps](governance.md#stop-everything-fast) before
  the first customer session, starting with the pause switch.

### 4. Supply chain

**Today**

- Workflow actions are pinned by commit SHA, the Lab image base is pinned by
  digest, and the Lab image installs from a hash-locked file
  (`workbench/Dockerfile:1`, `workbench/Dockerfile:9`, `workbench/Dockerfile:13`).
  It runs as a non-root user.
- `workbench/scripts/build.ps1 -Private -Attest` can push the image with an SBOM
  and SLSA provenance, and fails unless both are on the pushed digest. It's off
  by default and the deploy workflow doesn't use it (see the gap below).
- Gitleaks, `pip-audit`, CodeQL, Dependabot, and Scorecard run
  ([governance](governance.md#supply-chain-checks)).
- Deploys require a reviewed commit SHA that equals the dispatched commit and a
  passing Validate run for it (`.github/workflows/deploy-lab.yml:45-75`). The
  release check (`.github/workflows/deploy-lab.yml:117`) then confirms that SHA
  is still the tip of `main` and that the live image is the expected digest
  (`.github/scripts/check_lab_image_release.py:76-98`).
- Provider lock files are committed for every Terraform root
  (`.terraform.lock.hcl`, with hashes for `linux_amd64`, `windows_amd64`,
  `darwin_arm64`, and `linux_arm64`), so provider versions and hashes are pinned
  by the repository.

**Gap**

- Hosted-agent requirements are direct pins without hashes
  (`hosted-agents/basic-responses-agent/requirements.txt`,
  `workbench/agent_runtime/requirements.txt`), and some are release candidates
  (`agent-framework-foundry-hosting==1.0.0rc1`). Foundry installs them at
  publish time with `remote_build` (`workbench/agent_publisher.py:303`). Its
  docs describe pinned versions but not `--require-hashes`, so hashes weren't
  added: an unsupported hash lock could break publishing, and the Lab
  publisher caps each runtime file at 64 KiB (`workbench/agent_package.py:23`),
  which a full lock would likely exceed. Any change to these files also forces
  a republish.
- The deployed image has no SBOM or provenance. The deploy workflow builds with
  the classic `docker build` (`.github/workflows/deploy-lab.yml:155`) and the
  runner installs only `docker.io` (`terraform/runner/scripts/provision.sh:15`),
  so it has no `buildx`. `-Attest` is untried against a live registry. Images
  aren't signed.
- The repository setting that requires actions to be pinned is off
  (`gh api repos/<owner>/<repo>/actions/permissions`, `sha_pinning_required`).
- Agent templates and add-ons are checked by manifest, not signed.
- The DOCX reader uses the standard-library XML parser and rejects `DOCTYPE`
  and `ENTITY` before parsing (`workbench/document_extract.py:262`) instead of
  using a hardened parser.

**Recommended control**

- For the hosted agents, try `bundled` dependency resolution (prebuilt Linux
  wheels installed with `pip install --require-hashes`) in a test project. It
  needs a republish, so it's an owner decision.
- Add `buildx` to the runner, build the deploy image with attestations, then
  sign it and verify the signature at deploy.
- Turn on the pinned-actions setting.
- Move to a stable release of the hosting package when one ships.

### 5. Over-broad identities

**Today**

- No keys. Managed identities are used throughout, and local key sign-in is
  turned off ([permissions](permissions.md)).
- The Lab identity has Foundry User on the project and Cosmos Data Contributor
  on one container only (`workbench/infra/main.tf:461`,
  [permissions](permissions.md)).
- The deploy identity's access to the runner VM is limited to read and start
  (`terraform/identity/roles.tf:49-71`).

**Gap**

- The Foundry project identity holds write-capable Search, Storage, and Cosmos
  roles that every agent in the project shares (see the Foundry project identity
  table in [permissions](permissions.md)).
  Per-agent identities are future work.
- The recording identity has Foundry User on the whole Foundry account, not only
  the project (`terraform/identity/roles.tf:73-77`).
- Terraform state is writable by the operator who ran the bootstrap and by any
  object IDs listed in `state_contributor_object_ids`
  (`terraform/bootstrap/main.tf:26-29`). The documented rule is that only the
  GitHub runner writes state unless an exception is written down. The new
  `grant_bootstrap_operator_state_access` variable can remove the operator's
  grant, but it defaults to `true` so existing deployments don't change; it is
  not applied yet.
- Subnet network security groups are now available but off by default, so an
  existing deployment still has none on `snet-jumpbox`
  (`terraform/management-network.tf:15-21`), `snet-private-endpoints`
  (`terraform/network.tf:36`), and `snet-agent-services`
  (`terraform/network.tf:46`). They are created only with
  `enable_jumpbox_subnet_nsg`, `enable_private_endpoints_subnet_nsg`, and
  `enable_agent_services_subnet_nsg` (`terraform/hardening.tf`,
  `terraform/modules/subnet-nsgs`); fresh installs turn them on. The delegated
  agent subnet gets only an internet-inbound deny, because its outbound
  dependencies aren't safe to restrict. The Lab's own Container Apps subnet
  (`workbench/infra/main.tf:425`) still has no group. The other groups in the
  Terraform are for the runner and, when API Management is on, its subnet
  (`terraform/runner/main.tf:69`, `terraform/apim.tf:1`).
- Outbound traffic from the agent and Lab subnets reaches the whole internet
  unless the optional egress firewall is on (`egress_firewall_mode`,
  `terraform/egress-firewall.tf`, `terraform/modules/egress-firewall`). It is off
  by default for cost; see [Production security for agents](agent-security.md).
- The optional API Management gateway is public when enabled
  (`terraform/apim.tf:69-72`) and has no per-deployment allowlist
  (`terraform/ai-gateway.tf:225-228`). It isn't deployed by default.

**Recommended control**

- Scope the recording identity to the project.
- Remove standing state-contributor access after bootstrap (set
  `grant_bootstrap_operator_state_access = false` once the runner path is
  verified), or record it as an exception.
- Turn on the subnet network security groups on existing deployments after
  reviewing the plan, and add one to the Lab's Container Apps subnet.
- Give each agent its own identity with only the roles it needs.
- Before enabling the API Management gateway, get explicit approval for the
  public endpoint and add a deployment allowlist.

### 6. The self-hosted runner

One runner VM runs both the deploy job and the library-recording job, and the
deploy job signs in as an identity that can change the Lab.

**Today**

- Both workflows are started by hand (`workflow_dispatch`) and run only from
  `main` (`.github/workflows/deploy-lab.yml:80-89`,
  `.github/workflows/record-library-answers.yml:89-91`). Neither uses
  `pull_request_target`.
- The deploy job checks the repository, the workflow ref, and the actor ID
  (`.github/workflows/deploy-lab.yml:80-88`). Before it changes anything, the
  release check confirms the reviewed SHA is still current `main`
  (`.github/workflows/deploy-lab.yml:117`,
  `.github/scripts/check_lab_image_release.py:76-98`). The comment on line 79
  says this is a single-operator release, not an independent review.
- Azure access is a short-lived OIDC token. Nothing is stored.
- The runner's network security group denies all inbound traffic, and denies
  outbound traffic that no named allow rule matches
  (`terraform/runner/main.tf:69`, `terraform/runner/main.tf:151-185`).
- The recording environment needs a named reviewer
  (`terraform/identity/github.tf:36-50`).

**Gap**

- The runner is not ephemeral. It registers with `--replace` and no
  `--ephemeral` flag, so one VM keeps state between jobs
  (`terraform/runner/scripts/register-runner.sh:37`,
  `terraform/runner/scripts/add-runner.sh:53`).
- The runner user is in the `docker` group (`terraform/runner/scripts/provision.sh:24`),
  which is root-equivalent on the VM.
- Outbound ports 80 and 443 to the internet are open (`terraform/runner/main.tf:87-96`).
- The `lab-deploy` environment has a branch policy but no required reviewer
  (`terraform/identity/github.tf:1-8`), so the only gate is the actor check. Check
  the live setting with `gh api repos/<owner>/<repo>/environments`.
- The `start-runner` job in `.github/workflows/record-library-answers.yml` also
  runs in `lab-deploy`. It signs in as the deploy identity and starts the runner
  VM. A script (`.github/scripts/wait_for_approval.py`) makes it wait for the
  `library-recording` reviewer first. That wait is inside the job, so the
  `lab-deploy` environment itself doesn't hold it back.
- `main` requires the six validation checks but not a pull-request review
  (`gh api repos/<owner>/<repo>/branches/main/protection`). Anyone who can merge
  to `main` can change what the runner runs.
- Deploy and recording jobs share one VM, so a compromised recording job could
  leave something behind for a later deploy.

**Recommended control**

- Run each job on a fresh VM or a container-per-job runner (`--ephemeral`), and
  keep Docker out of the runner user's group.
- Add a required reviewer to `lab-deploy`, and require a pull-request review on
  `main`, so one account can't both merge and deploy.
- Restrict outbound traffic to a named list of hosts.
- Use separate runners for deploy and for recording.

## Turn on more Foundry content filters

The `lab-baseline` policy includes these settings in addition to the harm
categories and direct jailbreak blocking. Compare with the
[Foundry content filter page](https://learn.microsoft.com/azure/foundry-classic/openai/how-to/content-filters):

| Filter | Applies to | Foundry default | In this repository |
| --- | --- | --- | --- |
| Prompt Shields for indirect attacks | Prompt | Off | Blocks on supported document inputs. |
| Protected Material (text and code) | Completion | On | Blocks text; annotates code without blocking. |
| Personally identifiable information | Completion | Off (preview) | Not configured. |

To change or add filters:

1. Get approval first. Changing the policy changes a shared Foundry account, and
   testing it sends billable calls. Nothing in this repository changes without
   it.
2. In the Foundry portal, create a content filter on the Lab's Foundry account
   with the filters you want. Choose **Annotate only** first, so you can see what
   would have been blocked before you block anything.
3. Read the exact `name` values back from the portal or from the policy
   resource, and add matching entries to `local.foundry_rai_content_filters` in
   [`terraform/guardrails.tf`](../terraform/guardrails.tf). Each entry has
   `name`, `enabled`, `blocking`, and `source` (`Prompt` or `Completion`). Don't
   guess the names. Foundry also documents that the indirect-attack filter needs
   documents to be marked up as documents in the prompt, so check that the Lab's
   prompt format meets that.
4. Apply the platform Terraform root
   ([terraform README](../terraform/README.md#foundry-safety-guardrails)). Every
   Terraform-managed deployment, including Model Router, already uses
   `lab-baseline`.
5. Test with the attachment-footnote injection that the earlier probe used, and
   with ordinary inputs to look for false blocks. Check that a Foundry block still
   shows as `content_filtered` (HTTP 400) in the Lab.
6. Switch the filters from annotate to block once the results are acceptable. To
   roll back, remove the entries and apply again.

Foundry filters reduce the risk. They don't replace read-only tools, human
approval, or least-privilege roles.

## Other gaps

Smaller items that don't fit a threat above:

- No tamper-evident audit record, and no end-user identity by default
  ([traceability](governance.md#traceability)).
- No kill switch built into the Lab. The
  [stop-everything steps](governance.md#stop-everything-fast) use Azure
  commands.
- Open Scorecard alerts in the repository's Security tab.

## Before real data

The sample isn't ready for confidential or customer data until, at least:

1. Entra sign-in is on, with user assignment required, and a non-creator account
   has been tested live.
2. The indirect-attack filter is on and measured, and the injection probes are
   repeated.
3. Budget alerts and usage limits are configured and monitored. `lab_budget`
   alerts but doesn't stop Azure spending. `model_limits`, deployment quotas,
   the Lab's daily turn limits and the pause switch limit usage, not the bill.
4. The runner is ephemeral and `lab-deploy` has a required reviewer.
5. Retention, `created_by`, and tamper-evident audit are decided.

Report a vulnerability through [SECURITY](../SECURITY.md#report-a-vulnerability).
