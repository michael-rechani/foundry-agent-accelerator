# Changelog

[Home](README.md) / Changelog

Notable changes to the Foundry Agent Accelerator. Each release is a snapshot of
`main`. Only the latest commit on `main` receives fixes (see
[SECURITY.md](SECURITY.md)), so redeploy from `main` rather than an old tag.
The version number marks milestones, not a compatibility promise.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Pull request numbers link to the full discussion.

## [Unreleased]

### Added

- `experiments.py score` runs your own evaluator, a Python function that
  returns a key, score and comment, on a finished experiment's saved answers.
  Its scores appear as their own column, labeled with their source, and never
  change a pass rate or verdict. Lab spans now set `gen_ai.provider.name`, and
  `error.type` on failure, to follow the OpenTelemetry GenAI conventions. See
  [Open standards](docs/open-standards.md)
  ([#934](https://github.com/michael-rechani/foundry-agent-accelerator/issues/934)).
- Customer endpoints appear in Evaluate, in their own group, with what a check
  can measure and the endpoint's limits. Terraform can now set them up with
  `customer_endpoints`, `customer_endpoint_allowed_hosts` and an optional role
  on single Key Vault secrets. All are empty by default
  ([guide](docs/customer-endpoints.md),
  [#922](https://github.com/michael-rechani/foundry-agent-accelerator/issues/922)).
- Each headline number on a scorecard says whether it was measured, estimated,
  unavailable or not assessed. Hover over the label, or select it, to see why
  ([#900](https://github.com/michael-rechani/foundry-agent-accelerator/issues/900)).
- Compare's Table has a **Columns** control to hide or show each run's result,
  reply time and cost, and **Copy link** opens the same runs, view, filters,
  sort, open test and columns for anyone with access to those runs
  ([#1021](https://github.com/michael-rechani/foundry-agent-accelerator/issues/1021)).
- `scripts/check-subscription.ps1` checks, read-only, whether a subscription
  can host the Lab before any inputs exist: tools, Azure roles, Entra
  app-registration rights, region, providers, service availability and Model
  Router quota. `workbench/infra/minimal.tfvars.example` shows the smallest
  set of Lab inputs, and the deploy docs gain a prerequisites table, a
  sign-in registration section and a "first 30 minutes" path.
- `deploy.ps1` refuses any Terraform plan that deletes or replaces a resource,
  and lists the addresses, with `-PlanOnly` too. Typing `apply` doesn't override
  it. To accept a reviewed deletion, run that one stage again with
  `-ApproveDelete` and each exact address
  ([details](docs/upgrading.md#plans-that-delete-or-replace-resources)).

### Changed

- New chats start on **Auto-Route** when at least two standalone specialists
  are enabled. Say hello, edit a routing or built-in example, or import a
  supported agent draft into **Design** to test before publishing. Choosing
  a specialist in the header before sending keeps your draft and attachment.
  See [Lab chat](docs/lab-conversations.md#starters-and-guidance).
- Terraform now refuses to delete the Lab's optional `evaluation_runs` Cosmos DB
  container. Turning `lab_evaluation_durable_storage_enabled` off makes the plan
  fail instead of deleting saved runs and suites
  ([#1014](https://github.com/michael-rechani/foundry-agent-accelerator/issues/1014)).
- The platform inputs `deploy.ps1` writes for a new install now put the
  management network and API Management in the region you choose. They used to
  stay in `westus3`
  ([#1013](https://github.com/michael-rechani/foundry-agent-accelerator/issues/1013)).
- The sidebar is calmer. It has four sections (Benchmarks, Agents, Chat,
  Troubleshoot) that fold and unfold without leaving your page, and the section
  you're in opens by itself. Architecture and Developer tools now sit under
  Troubleshoot.
- The public front page uses the Lab's agent names, Customer Support and
  Finance & Billing, and its screenshots show the current Lab
- Demo screens read more plainly: Compare lists test sets you can compare first
  and folds away those with one run, safety runs say how many attacks were
  resisted, typed questions show as "Question 1", a report counts answers rather
  than runs, and a run stopped before anything finished says so once
  ([#1030](https://github.com/michael-rechani/foundry-agent-accelerator/issues/1030)).
  Case IDs, fingerprints and saved results don't change.
- Each sample agent has one name everywhere you see it (Customer Support,
  Finance & Billing, Document Assistant, Purchasing & Orders). Where the Lab
  copy and the Foundry copy are both listed, a tag says "Runs in the Lab" or
  "In your Foundry". IDs and Foundry agent names don't change.
- Compared runs that share a name keep the readable agent name next to their
  date and time, and Results shows "Agent library", "Hosted agents" and
  "Support triage" instead of internal IDs.
- An open comparison shows its verdict first, with the run picker behind
  **Change runs** and **Track regressions** below. An inconclusive result says so
  once, with the next step.
- Results show the headline numbers first, the per-case table below them,
  folded away, and reply times in seconds.
- Presenter and export wording is shorter: the verdict is said once, Compare
  words replace "compared setup" and "reference setup", and exports leave out
  an evidence row that states nothing.
- When your sign-in has expired, Compare and benchmark runs say "Your sign-in
  expired. Refresh the page to sign in again." instead of a generic error.
- Lab navigation is simpler. The sidebar has one group per job and one **New benchmark**
  button, numbered steps appear only while you set one up, the infrastructure
  map has its own page, and each page has one name ("Agent library" is now
  **Browse agents**, "Analyze" and "Experiments" are now **Results**). Old
  links and bookmarks keep working.
  ([#1025](https://github.com/michael-rechani/foundry-agent-accelerator/pull/1025))
- Presenter view opens a comparison with its verdict under a plain headline,
  and shows every compared run instead of only the first one. Exports list
  timeouts and other errors apart from failed cases, and redaction covers short
  names and custom version labels
  ([#1016](https://github.com/michael-rechani/foundry-agent-accelerator/issues/1016),
  [#1018](https://github.com/michael-rechani/foundry-agent-accelerator/issues/1018),
  [#1029](https://github.com/michael-rechani/foundry-agent-accelerator/issues/1029),
  [#1027](https://github.com/michael-rechani/foundry-agent-accelerator/pull/1027)).
- **Upgrade note:** Microsoft Entra sign-in for the Lab is now on by default
  (`entra_auth_enabled = true`). A Lab plan fails until you set
  `entra_auth_tenant_id` and `entra_auth_client_id`, or set
  `entra_auth_enabled = false` to keep a Lab without sign-in. The fresh-install
  input writer takes `-EntraTenantId` and `-EntraClientId`, or `-NoSignIn`.
  `deploy.ps1 -Stage verify` checks a Lab with sign-in without signing in and
  refuses `-IncludeAgentCall` for it.
- `scripts/prepare-fresh-install.ps1 -Location` now also sets
  `jumpbox_location` and `api_management_location`, so the management network and
  API Management land in the region you chose. Before, both stayed in `westus3`.
  Don't change these values on an existing install: that replaces the resources.
- The upgrade guide no longer says Foundry and all private endpoints have
  `prevent_destroy`. It now lists what Terraform guards and what it doesn't.
- The Front Door web firewall no longer inspects the free text in saved
  benchmark suites and imports, Quick Check custom questions, imported agent
  instructions, and saved chat sources and routing labels. A test now fails when
  a write route accepts free text without an exclusion. When the firewall does
  block a request, the Lab says so instead of asking to try again.
- The sample Finance agent is told not to share one customer's or vendor's
  terms, rates or records with another, and the Finance, Support and Document
  Assistant samples are told to politely decline requests outside their role.
  These are instructions, not access control. Published agents keep their old
  instructions until you publish them again.
- The Workbench Voice Live backend is split into `voice_live_*` modules by
  responsibility, with `voice_live.py` kept as a compatibility module. Routes,
  the WebSocket protocol, limits and behavior are unchanged ([#867](https://github.com/michael-rechani/foundry-agent-accelerator/issues/867)).

## [0.4.0] - 2026-12-27

### Added

- A browser-only Lab tour on GitHub Pages with recorded replies, so visitors
  can click through Chat, Evaluate and Trends without installing anything
  ([#865](https://github.com/michael-rechani/foundry-agent-accelerator/pull/865), [open the tour](https://michael-rechani.github.io/foundry-agent-accelerator/lab-tour/)).
- One-command local preview and a Codespaces setup that opens straight into
  the Lab, plus README badges and an Open in Codespaces button ([#863](https://github.com/michael-rechani/foundry-agent-accelerator/pull/863)).
- Lab Trends reads private Observatory telemetry ([#854](https://github.com/michael-rechani/foundry-agent-accelerator/pull/854)).
- Terraform protects the `AppGenAIContent` table so Foundry trace content is
  readable only with Privileged Monitoring Data Reader (preview, [#860](https://github.com/michael-rechani/foundry-agent-accelerator/pull/860)).
- Experiment tooling keeps paid runs when a report fails and keeps
  pinned-router reports valid ([#853](https://github.com/michael-rechani/foundry-agent-accelerator/pull/853)).

- Opt-in private Path A ingress for approved host ranges, and separate Lab
  Terraform opt-ins for live evaluation runs and durable Cosmos DB reports
  ([#844](https://github.com/michael-rechani/foundry-agent-accelerator/pull/844),
  [Lab evaluations](docs/lab-evaluations.md)).

- A reviewed procedure and operator script for migrating fresh-install platform
  state to the private backend ([#840](https://github.com/michael-rechani/foundry-agent-accelerator/pull/840),
  [migration runbook](terraform/README.md#migrate-fresh-install-platform-state)).

- The hosted Lab agent runtime reseeds its random-number state after a memory
  snapshot restore, so sessions restored from one snapshot no longer repeat
  OpenTelemetry trace IDs. Snapshots stay off unless you publish with
  `--memory-snapshot`; the docs now cover turning them on, off and refreshing
  them ([memory snapshots](hosted-agents/README.md#faster-first-reply-with-memory-snapshots-preview-off-by-default)).

- Opt-in weekly Foundry model retirement alerts for private repositories.
  A dedicated account-scoped Reader identity checks active models without
  model calls; GitHub Actions opens or updates a retirement issue
  ([setup](terraform/identity/README.md#model-retirement-monitoring)).

- Opt-in Terraform access for approved Foundry judge callers, scoped to the
  Foundry account. No grants or judge deployments are added by default
  ([setup and import](terraform/README.md#evaluation-caller-access)).
- `scripts/terraform/check_model_retirements.py`, a free, read-only check that
  lists every model version the Foundry deployments use (including each model in
  a Model Router's list) with Azure's retirement date, and warns when one retires
  within 90 days ([docs](docs/model-retirement-and-quota.md#check-for-retirements)).
- `router_version` in `model_router_deployment` and
  `model_router_triage_deployment` sets the Model Router's own version. It
  defaults to `2025-11-18`, so plans don't change (#768).
- Lab chat request logs now name the answering agent (`agent`, `agent_kind`),
  and the evaluations guide has a free Log Analytics query for per-agent health
  of the hosted Lab agents, which continuous evaluation can't watch. It also
  records that Lab chat can't feed a continuous evaluation rule (#742).

- Opt-in Chat availability for built-in and Lab-published agents, persisted
  across restarts. Auto-Route uses only enabled standalone agents.
- Opt-in OpenTelemetry metrics for Lab chat (turns, reply time, tokens, list-price
  cost, errors) and more evaluation run metrics, plus OTLP export through the
  standard `OTEL_EXPORTER_OTLP_*` variables for an OpenTelemetry Collector
  feeding Prometheus and Grafana. Off by default; metadata only
  ([docs](docs/lab-telemetry.md)).
- Grounded document workflows: two-tier Azure AI Search retrieval (Internal and
  Restricted corpora), optional Foundry Web Search for Document Assistant,
  bounded document extraction in Chat, and a Sources drawer. The Lab's one
  managed identity can read both indexes, so don't connect sensitive data
  without a separately enforced boundary
  ([#678](https://github.com/michael-rechani/foundry-agent-accelerator/pull/678)).
- Warm-up of a hosted agent's Foundry session when a chat opens
  (`POST /api/warm`; turn off with `WORKBENCH_SESSION_WARM_ENABLED=false`)
  ([#693](https://github.com/michael-rechani/foundry-agent-accelerator/pull/693)).
- Log line `router_turn` that records which model the Foundry router chose for
  each hosted-agent model call, without prompt or reply text
  ([#709](https://github.com/michael-rechani/foundry-agent-accelerator/pull/709)).
- Optional `--memory-snapshot` flag when publishing hosted agents (Foundry
  preview, off by default)
  ([#707](https://github.com/michael-rechani/foundry-agent-accelerator/pull/707)).
- `evaluations/foundry_evaluators.py`, an on-demand runner for Foundry's
  built-in agent evaluators. It needs `--yes`, is advisory, and is not a release
  gate
  ([#711](https://github.com/michael-rechani/foundry-agent-accelerator/pull/711)).
- **Dry run** option on the Deploy Lab image workflow: it builds and pushes the
  image, then stops before the rollout
  ([#712](https://github.com/michael-rechani/foundry-agent-accelerator/pull/712)).
- Opt-in Terraform hardening, all off by default so an existing deployment
  doesn't change: a Log Analytics daily cap, network security groups on three
  subnets, model latency and 429 alerts with an optional monthly budget, and a
  bootstrap option to drop the operator's broad state-account role. Fresh
  installs turn on the cap and the NSGs. Provider lock files are now committed
  for every Terraform root
  ([#743](https://github.com/michael-rechani/foundry-agent-accelerator/pull/743)).
- Lab redeploy runbook and `workbench/scripts/measure-lab-speed.ps1`, a speed
  check to run from the jumpbox
  ([#690](https://github.com/michael-rechani/foundry-agent-accelerator/pull/690)).

### Changed

- Split the Lab's `app.py` into route modules and moved Python tests into a
  consistent `tests/` layout; behavior is unchanged ([#868](https://github.com/michael-rechani/foundry-agent-accelerator/pull/868)).
- Clearer Lab states and copy: startup failure, Evaluate load errors, Trends
  empty states and run-history naming ([#858](https://github.com/michael-rechani/foundry-agent-accelerator/pull/858)).
- Updated Lab text and docs to label built-in examples as samples or practice
  mode ([#861](https://github.com/michael-rechani/foundry-agent-accelerator/pull/861)).

- Platform AVM telemetry (`enable_telemetry`) is now off by default, so platform
  applies need only resource-group scope. An install that had it on plans a
  one-time destroy of its empty telemetry deployment records (#838).
- `deploy.ps1 -Stage platform` stops when the plan would create a resource group
  that already exists, which means Terraform is using empty or wrong state (#838).
- `scripts/prepare-fresh-install.ps1 -DeploymentPrincipalId` pins the human
  operator's Foundry User grant, so later runner-identity applies keep it (#838).

- Removed `gpt-5` and `gpt-5-nano` from the default Model Router subsets ahead
  of their February 9, 2027 retirement. The standard Router remains balanced
  across 17 models rather than pinned to one.

- Chat opens on a single enabled agent. Auto-Route is an explicit choice in
  the agent switcher once two or more agents are enabled.
- **A simpler agent setup.** An agent spec card now shows the name, summary and
  instructions with one main action, **Create this agent here**, beside **Test
  this draft first**. Dictation, starting from the template and downloads moved
  under **More options**, which starts open when creation is off. The template
  review step starts with the name and folds how it works, tools, model and
  example input. No feature, cost confirmation or access check changed.
- **A calmer Chat start screen.** The empty Chat page is now a message box for
  basic questions plus two quiet entries: **Try a sample agent**, which opens
  the Agent library, and **Import an agent**, which opens the existing
  blueprint file chooser (local remix; nothing is published or run). The agent
  cards, workflow examples and Auto-Route starter chips are gone from the start
  screen. **Try example** and **Customize** moved to the Agent library rows,
  next to **Chat**, **Voice** and **Evaluate**.
- **Agent runtime dependencies.** Moved the hosted-agent runtime to
  `agent-framework-core` 1.28.0, `agent-framework-foundry` 2.1.0 and the
  `agent-framework-foundry-hosting` 1.0.0rc1 release candidate. The Responses
  host now lives in the new `agent-framework-foundry-hosting-responses` package
  and is imported from `agent_framework.foundry`. The shared CI lock is
  regenerated (`mcp` 2.x, `azure-ai-agentserver-*` stable) and Dependabot keeps
  ignoring both hosting packages
  ([#681](https://github.com/michael-rechani/foundry-agent-accelerator/pull/681)).
- **Simpler streaming middleware in the shared runtime.** Removed the
  duplicate-snapshot workaround, which the new host handles itself. The
  tool-round spacing middleware now keeps the host's replace snapshots in step
  with the spaced text; without that, every tool-calling reply fails on the new
  host. Optional settings are read through one helper
  ([#681](https://github.com/michael-rechani/foundry-agent-accelerator/pull/681)).
- **Tests use the public host.** The streaming test now runs a real agent
  through `ResponsesHostServer` instead of importing a private module, and a new
  test covers the `main()` startup path
  ([#681](https://github.com/michael-rechani/foundry-agent-accelerator/pull/681)).
- Hosted agents are faster: on `model-router` deployments the runtime asks the
  router to keep a conversation on one model, and tool agents can make
  independent lookups in one model step
  ([#688](https://github.com/michael-rechani/foundry-agent-accelerator/pull/688)).
- Auto-route triage is pinned to `gpt-4.1-mini` on router deployments, and
  `WORKBENCH_TRIAGE_ROUTER_MODELS` changes or turns off the pin. If Foundry
  rejects the pin, the Lab retries once without it
  ([#691](https://github.com/michael-rechani/foundry-agent-accelerator/pull/691)).
- Hosted agent versions are published with a 30-minute idle timeout (the service
  default is 15); `--idle-timeout-minutes` changes it
  ([#701](https://github.com/michael-rechani/foundry-agent-accelerator/pull/701)).
- The Lab's hosted session reuse window now slides from the end of each turn
  and defaults to 25 minutes (was 10)
  ([#703](https://github.com/michael-rechani/foundry-agent-accelerator/pull/703)).
- Customer Support, Finance & Billing and Purchasing & Orders now answer more
  compactly, and their tool descriptions are shorter. Their test answers were
  recorded again on 2026-12-19. The four scorecards now show 98 of 100 runs and
  18 of 20 cases passing the automated checks (Purchasing & Orders: 23 of 25
  runs, 3 of 5 cases). No person has signed any of them off
  ([#702](https://github.com/michael-rechani/foundry-agent-accelerator/pull/702)).
- Hardened the scorecard sign-off gate: a review date can't be in the future or
  before the answers were recorded, and a sign-off now covers every run, the
  tool receipts and the checks and rubric
  ([#698](https://github.com/michael-rechani/foundry-agent-accelerator/pull/698)).
- Hardened the record, validate and deploy workflows: the record workflow takes
  a full commit SHA, the Validate `python` check can't pass when the scope
  lookup fails, and the recorder image and Azure CLI extension are pinned
  ([#697](https://github.com/michael-rechani/foundry-agent-accelerator/pull/697)).
- Quieter Lab visuals: less glow, no decorative grid, simpler showcase cards
  ([#679](https://github.com/michael-rechani/foundry-agent-accelerator/pull/679)).
- Authorized one more private runner wake, for run number 2 only
  ([#680](https://github.com/michael-rechani/foundry-agent-accelerator/pull/680)).

### Fixed

- The evaluation-runs Cosmos DB container no longer explicitly includes the
  system ID path in its indexing policy, which Azure rejected
  ([#846](https://github.com/michael-rechani/foundry-agent-accelerator/pull/846)).
- Private Path A hosts on approved peered networks can resolve the platform's
  non-blob private DNS zones
  ([#842](https://github.com/michael-rechani/foundry-agent-accelerator/pull/842)).
- The agent storage account's Defender for Storage `storageDataScanner` access
  rule now matches Azure's casing, so plans stop removing it (#838).
- Cloud red-team runs and schedules now verify the configured Foundry project's
  Azure region before creating anything and skip unsupported regions, including
  the Lab's West US 3 ([#741](https://github.com/michael-rechani/foundry-agent-accelerator/issues/741)).
- Tool input errors now go back to the model instead of the generic "Function
  failed", which stopped the Purchasing & Orders tool loop after three repeated
  mistakes
  ([#689](https://github.com/michael-rechani/foundry-agent-accelerator/pull/689)).
- Lab app fixes: hosted sessions are deleted when they leak, rejected requests
  no longer use the rate budget, bearer tokens aren't re-sent on redirects, one
  credential is reused instead of one per call, a cancelled specialist branch no
  longer crashes a multi-specialist reply, the microphone stream is released if
  setup fails, and a blank chat title is rejected
  ([#695](https://github.com/michael-rechani/foundry-agent-accelerator/pull/695)).
- Signed-in users could be locked out of the Lab with "The request is blocked".
  The Front Door firewall no longer checks the value of the
  `AppServiceAuthSession` sign-in cookie, which can look like an attack by
  chance. All other cookies are still checked
  ([#815](https://github.com/michael-rechani/foundry-agent-accelerator/pull/815)).
- A chat message no longer fails straight away when its reused Foundry session
  returns an error. If nothing has been shown yet, the Lab tries once more on a
  new session. Logs for streamed replies now include the error type and Foundry's
  status code
  ([#818](https://github.com/michael-rechani/foundry-agent-accelerator/pull/818)).
- When Foundry rejects a hosted chat follow-up with `invalid_value`, the Lab
  retries once with the conversation as plain text instead of resending the
  same rejected history format. It won't attempt a third call.
- The Lab's evaluation cost cap now holds when a cost is unknown. A model with no
  list price is refused with `no_list_price`, and a question with no known cost
  counts towards the cap at its worst-case estimate. Unknown cost is shown as
  unknown, never as $0
  ([#816](https://github.com/michael-rechani/foundry-agent-accelerator/pull/816)).

### Removed

- `azure-ai-agentserver-optimization` is no longer installed as a side effect of
  the hosting package. `load_optimization_config()` already returns `None` when
  it is absent, so deployed agents behave the same. Add the package to an
  agent's requirements if you want the Agent Optimizer overlay
  ([#681](https://github.com/michael-rechani/foundry-agent-accelerator/pull/681)).

### Docs

- A choose-your-path docs index, the deployment guide split into fresh-install
  and release/rollback pages, jump lists on long guides and lighter screenshots
  ([#862](https://github.com/michael-rechani/foundry-agent-accelerator/pull/862), [#864](https://github.com/michael-rechani/foundry-agent-accelerator/pull/864)).

- Onboarding fixes: the real stage order for a fresh clone, a **Before you
  start** table, and notes for forks and other tenants
  ([#694](https://github.com/michael-rechani/foundry-agent-accelerator/pull/694)).
- Lab identity setup: new-tenant steps for existing GitHub variables, a
  Terraform 1.16 note, and two helper scripts under `scripts/terraform/`
  ([#696](https://github.com/michael-rechani/foundry-agent-accelerator/pull/696)).
- Hosted-agents README now describes the 25-minute reuse window
  ([#704](https://github.com/michael-rechani/foundry-agent-accelerator/pull/704)).
- How to add the optional `gpt-5-mini` judge deployment that Foundry evaluators
  need, and what it costs
  ([#713](https://github.com/michael-rechani/foundry-agent-accelerator/pull/713)).

### Dependencies

- Docker group in `workbench`: `node` 24.24.0 and a newer `python` image digest
  ([#682](https://github.com/michael-rechani/foundry-agent-accelerator/pull/682)).
- `azure/avm-res-cdn-profile/azurerm` 0.3.0 to 0.3.1
  ([#683](https://github.com/michael-rechani/foundry-agent-accelerator/pull/683)).
- `github/codeql-action/upload-sarif` 4.39.5 to 4.39.7
  ([#684](https://github.com/michael-rechani/foundry-agent-accelerator/pull/684)).
- Frontend group, 7 updates
  ([#685](https://github.com/michael-rechani/foundry-agent-accelerator/pull/685)).

## [0.3.0] - 2026-12-15

> **Correction, 2026-12-19.** The first v0.3.0 notes said the four flagship
> agents had `100/100` live scorecards. That was wrong. Each agent has 5 cases
> run 5 times, so 100 recorded runs in all. At this release 98 of the 100 runs
> and 19 of the 20 cases passed the automated checks. Purchasing & Orders passed
> 23 of its 25 runs (4 of 5 cases); the other three agents passed all 25. No
> person has signed off any of the four scorecards. The answers come from the
> Lab's Chat preview path (the agent's instructions and sample tools on the
> model deployment), not from the deployed hosted agents. See
> [library scorecards](docs/reference/library-scorecards.md).

### Added

- **Private MCP tool plane, native Prompt Agents, and Auto-Route multi-specialist orchestration.**
  Added the private MCP tool plane (`Purchasing & Orders` replacing Field Ops
  across a 4-business-agent flagship lineup, each with a recorded scorecard),
  zero-container native Prompt Agents (`Document Assistant` with follow-ups),
  Auto-Route clarify/multi-specialist routing with starter pills, configurable
  `WORKBENCH_TRIAGE_TIMEOUT_SECONDS` (`20s` default), and distinct fallback
  badges, plus an opt-in APIM AI Gateway inference loop and flagship publishing
  flags
  ([#645](https://github.com/michael-rechani/foundry-agent-accelerator/pull/645),
  [#648](https://github.com/michael-rechani/foundry-agent-accelerator/pull/648),
  [#649](https://github.com/michael-rechani/foundry-agent-accelerator/pull/649),
  [#651](https://github.com/michael-rechani/foundry-agent-accelerator/pull/651),
  [#653](https://github.com/michael-rechani/foundry-agent-accelerator/pull/653),
  [#658](https://github.com/michael-rechani/foundry-agent-accelerator/pull/658),
  [#665](https://github.com/michael-rechani/foundry-agent-accelerator/pull/665),
  [#670](https://github.com/michael-rechani/foundry-agent-accelerator/pull/670),
  [#676](https://github.com/michael-rechani/foundry-agent-accelerator/pull/676)).
- **Live Troubleshooting Map and Foundry Observatory integration.** Promoted
  **Troubleshoot** (`/#architecture`) to primary navigation as a live diagnostic
  map with real-time Foundry, Cosmos DB, and MCP probes, slowness detection,
  per-stage turn timings, interactive fault walkthroughs, tightened
  landscape/portrait SVG (`-21.5%` / `-15.6%`) and 2-surface chrome (`-43.7%`),
  and decomposed architecture modules; wired `WORKBENCH_OBSERVABILITY_URL`
  deep-links, Observatory Terraform outputs/RBAC, and an opt-in metadata-only
  OpenTelemetry GenAI emitter
  ([#652](https://github.com/michael-rechani/foundry-agent-accelerator/pull/652),
  [#654](https://github.com/michael-rechani/foundry-agent-accelerator/pull/654),
  [#656](https://github.com/michael-rechani/foundry-agent-accelerator/pull/656),
  [#659](https://github.com/michael-rechani/foundry-agent-accelerator/pull/659),
  [#660](https://github.com/michael-rechani/foundry-agent-accelerator/pull/660),
  [#662](https://github.com/michael-rechani/foundry-agent-accelerator/pull/662),
  [#663](https://github.com/michael-rechani/foundry-agent-accelerator/pull/663),
  [#672](https://github.com/michael-rechani/foundry-agent-accelerator/pull/672),
  [#673](https://github.com/michael-rechani/foundry-agent-accelerator/pull/673),
  [#674](https://github.com/michael-rechani/foundry-agent-accelerator/pull/674),
  [#676](https://github.com/michael-rechani/foundry-agent-accelerator/pull/676)).
- **Model routing badge, flagship Customize remix loop, and trace hooks.** Added
  `model-router -> <model>` attribution badges on chat replies, one-click
  **Customize** remixing from flagship agents into the Live Agent Canvas, and
  showcase trace inspection hooks
  ([#664](https://github.com/michael-rechani/foundry-agent-accelerator/pull/664),
  [#671](https://github.com/michael-rechani/foundry-agent-accelerator/pull/671)).
- **Entra sign-out, expired-session diagnostics, and community hygiene.** Added
  in-app Entra **Sign out** (`/.auth/logout`), distinct expired-session
  detection (`401` / manual redirect) in dependency health and Live
  Troubleshooting, `X-Robots-Tag: noindex, nofollow`, `HEAD /healthz`, GitHub
  Pages Open Graph metadata, and `CODE_OF_CONDUCT.md`
  ([#669](https://github.com/michael-rechani/foundry-agent-accelerator/pull/669)).

### Changed

- **GA model audit, deployment fixes, and Lab UX hardening.** Audited `westus3`
  GA models and expanded pricing coverage; fixed `deploy.ps1` preflight drift,
  WAF 403 false positives, duplicate hosted replies, compact empty-chat scroll
  clipping, and truthful clipboard-failure error toasts
  ([#643](https://github.com/michael-rechani/foundry-agent-accelerator/pull/643),
  [#644](https://github.com/michael-rechani/foundry-agent-accelerator/pull/644),
  [#646](https://github.com/michael-rechani/foundry-agent-accelerator/pull/646),
  [#647](https://github.com/michael-rechani/foundry-agent-accelerator/pull/647),
  [#650](https://github.com/michael-rechani/foundry-agent-accelerator/pull/650),
  [#676](https://github.com/michael-rechani/foundry-agent-accelerator/pull/676)).
- **Consolidated documentation, refreshed visuals, and `docs/reference/` reorganization.**
  Merged overlapping demo guides into [docs/demos.md](docs/demos.md), folded
  troubleshooting into [docs/lab-diagnostics.md](docs/lab-diagnostics.md),
  unified evaluations into [docs/evaluations.md](docs/evaluations.md), moved
  deep technical references under `docs/reference/`, updated desktop
  screenshots/tours/social preview, generalized internal dev identifiers, and
  tightened operational guides and changelog prose with zero broken links
  ([#657](https://github.com/michael-rechani/foundry-agent-accelerator/pull/657),
  [#661](https://github.com/michael-rechani/foundry-agent-accelerator/pull/661),
  [#668](https://github.com/michael-rechani/foundry-agent-accelerator/pull/668),
  [#669](https://github.com/michael-rechani/foundry-agent-accelerator/pull/669),
  [#673](https://github.com/michael-rechani/foundry-agent-accelerator/pull/673),
  [#675](https://github.com/michael-rechani/foundry-agent-accelerator/pull/675)).

### Removed

- **Retired frontend views and orphaned `/api/review-runs` workflow.** Pruned
  `/#library`, `/#demos`, `/#projects`, `/#addons`, stub add-on boilerplate, CI
  forensics prose, and `/api/review-runs` endpoints/helpers
  ([#666](https://github.com/michael-rechani/foundry-agent-accelerator/pull/666),
  [#667](https://github.com/michael-rechani/foundry-agent-accelerator/pull/667)).

## [0.2.1] - 2026-12-08

### Changed

- **Voice Live Studio GA upgrade (`gpt-realtime-2.1`, API `2026-07-15`, `mai-transcribe-2`).**
  Upgraded `workbench/voice_live.py`, frontend defaults, and stubs from preview
  to GA realtime APIs with hardened event bridging and expanded test coverage
  ([#641](https://github.com/michael-rechani/foundry-agent-accelerator/pull/641)).
- **Terraform AVM module upgrades and `modtm` cleanup.** Upgraded
  `avm-ptn-aiml-ai-foundry` (`0.14.0`), `avm-res-apimanagement-service`
  (`0.10.0`), and `avm-res-cdn-profile` (`0.3.0`), added `enable_telemetry`
  opt-out across roots, and removed obsolete `modtm`/`random` providers from
  `workbench/infra/`
  ([#640](https://github.com/michael-rechani/foundry-agent-accelerator/pull/640)).
- **Permissions and identity reconciliation.** Live-verified in `westus3` that
  `Foundry User` alone at project scope suffices for Lab agent creation,
  invocation, and deletion without `Foundry Project Manager`, synced zero-drift
  `terraform/identity` state, and updated [docs/permissions.md](docs/permissions.md),
  [docs/agent-creation.md](docs/agent-creation.md), and
  [docs/lab-deployment.md](docs/lab-deployment.md)
  ([#128](https://github.com/michael-rechani/foundry-agent-accelerator/issues/128),
  [#390](https://github.com/michael-rechani/foundry-agent-accelerator/issues/390)).

## [0.2.0] - 2026-12-07

### Added

- **Four cross-industry flagship agents and Voice Live Studio.** Introduced
  cross-sector flagship templates and guided demos
  ([docs/flagship-agent-lineup.md](docs/flagship-agent-lineup.md);
  [#614](https://github.com/michael-rechani/foundry-agent-accelerator/pull/614),
  [#615](https://github.com/michael-rechani/foundry-agent-accelerator/pull/615))
  plus Microsoft Foundry Voice Live Studio (`WS /api/voice/session`, 24 kHz
  PCM16 streaming, barge-in, verified tool receipts, and opt-in `Cognitive
  Services User` RBAC;
  [#616](https://github.com/michael-rechani/foundry-agent-accelerator/pull/616),
  [#617](https://github.com/michael-rechani/foundry-agent-accelerator/pull/617),
  [#626](https://github.com/michael-rechani/foundry-agent-accelerator/pull/626)).
- **Streamlined Auto-Route, Live SSE streaming, and session telemetry.** Added
  bounded single-pass intent triage (`workbench/intent_router.py`, opt-in
  `model-router-triage`), live `text/event-stream` chat with JSON fallback and
  disconnect cancellation, folded turn activity, and an always-visible session
  meter
  ([#601](https://github.com/michael-rechani/foundry-agent-accelerator/pull/601),
  [#605](https://github.com/michael-rechani/foundry-agent-accelerator/pull/605),
  [#624](https://github.com/michael-rechani/foundry-agent-accelerator/pull/624)).
- **Split-Pane Live Agent Canvas, draft testing, and `.agent-bundle.zip` export/import.**
  Added in-chat draft test/revision diffs, self-contained `.agent-bundle.zip`
  packaging, bounded ZIP/JSON import, blueprint diffs, and side-by-side canvas
  remixing
  ([#404](https://github.com/michael-rechani/foundry-agent-accelerator/issues/404),
  [#457](https://github.com/michael-rechani/foundry-agent-accelerator/issues/457),
  [#599](https://github.com/michael-rechani/foundry-agent-accelerator/pull/599),
  [#602](https://github.com/michael-rechani/foundry-agent-accelerator/pull/602)).
- **Interactive Architecture Explorer (Lab + GitHub Pages).** Added a
  single-source React + TypeScript private-topology and animated traffic
  explorer at `/#architecture` and GitHub Pages, covering Management VNet CI
  deploy, optional Bastion toggle, and Auto-Route vs. Coordinator views
  ([#608](https://github.com/michael-rechani/foundry-agent-accelerator/pull/608),
  [#610](https://github.com/michael-rechani/foundry-agent-accelerator/pull/610),
  [#611](https://github.com/michael-rechani/foundry-agent-accelerator/pull/611)).
- **Secretless Entra ID sign-in, owner-scoped history, and `lab-baseline` RAI guardrails.**
  Added opt-in Entra ID EasyAuth with owner-scoped saved history and Entra-gated
  Front Door WAF rate limiting, deployed the Foundry `lab-baseline` RAI policy
  with `content_filtered` HTTP 400 handling (live-verified in `westus3`), and
  added preview benchmarking, offline voice authoring, draft `code-interpreter`
  add-on, fresh-install low-cost profile (`prepare-fresh-install.ps1`), native
  `terraform test` suites, and `fast-check` parser fuzzing
  ([#560](https://github.com/michael-rechani/foundry-agent-accelerator/pull/560),
  [#562](https://github.com/michael-rechani/foundry-agent-accelerator/pull/562),
  [#566](https://github.com/michael-rechani/foundry-agent-accelerator/pull/566),
  [#573](https://github.com/michael-rechani/foundry-agent-accelerator/pull/573),
  [#593](https://github.com/michael-rechani/foundry-agent-accelerator/pull/593),
  [#597](https://github.com/michael-rechani/foundry-agent-accelerator/pull/597),
  [#629](https://github.com/michael-rechani/foundry-agent-accelerator/pull/629),
  [#638](https://github.com/michael-rechani/foundry-agent-accelerator/pull/638)).

### Changed

- **Single-region `westus3` and Model Router (`balanced`) defaults.** Switched
  platform, Lab, hosted agents, and fresh-install defaults to single-region
  `westus3` (`Standard_ZRS`) and `model-router` (`2025-11-18`, 21 cost-controlled
  models), decoupled management NAT gateway from the optional Windows jumpbox,
  and aligned `azurerm` 4.x constraints and GA evaluator SDK (`azure-ai-projects`
  `2.11.0`, `agent-framework-foundry` `1.16.2`, `openai` `3.60.0`)
  ([#559](https://github.com/michael-rechani/foundry-agent-accelerator/pull/559),
  [#584](https://github.com/michael-rechani/foundry-agent-accelerator/pull/584),
  [#588](https://github.com/michael-rechani/foundry-agent-accelerator/pull/588),
  [#591](https://github.com/michael-rechani/foundry-agent-accelerator/pull/591),
  [#592](https://github.com/michael-rechani/foundry-agent-accelerator/pull/592)).
- **Chat-first Lab redesign, refreshed visuals, and test/CSP hygiene.** Moved
  to flat Chat-first navigation, defaulted `visible_agents` to all four
  flagships, consolidated 27 Python test modules under `workbench/tests/`,
  enforced strict `style-src 'self'` CSP, hash-pinned Python/npm CI
  dependencies (`pip_locks.py`), hardened CI checkouts, and refreshed README,
  SVG diagrams, tours, and desktop screenshots
  ([#589](https://github.com/michael-rechani/foundry-agent-accelerator/pull/589),
  [#598](https://github.com/michael-rechani/foundry-agent-accelerator/pull/598),
  [#600](https://github.com/michael-rechani/foundry-agent-accelerator/pull/600),
  [#626](https://github.com/michael-rechani/foundry-agent-accelerator/pull/626),
  [#632](https://github.com/michael-rechani/foundry-agent-accelerator/pull/632),
  [#636](https://github.com/michael-rechani/foundry-agent-accelerator/pull/636),
  [#637](https://github.com/michael-rechani/foundry-agent-accelerator/pull/637)).

### Fixed

- Fixed Container Apps EasyAuth principal parsing and `Referrer-Policy:
  same-origin` CSRF rejections, fresh-subscription bootstrap/quota preflight,
  duplicate prompt-only agent replies (`collapse_duplicate_prompt_reply`), WAF
  test fixtures, and desktop Voice Live handoff card overflow
  ([#550](https://github.com/michael-rechani/foundry-agent-accelerator/pull/550),
  [#587](https://github.com/michael-rechani/foundry-agent-accelerator/pull/587),
  [#590](https://github.com/michael-rechani/foundry-agent-accelerator/pull/590),
  [#594](https://github.com/michael-rechani/foundry-agent-accelerator/pull/594),
  [#596](https://github.com/michael-rechani/foundry-agent-accelerator/pull/596),
  [#607](https://github.com/michael-rechani/foundry-agent-accelerator/pull/607),
  [#626](https://github.com/michael-rechani/foundry-agent-accelerator/pull/626)).

### Removed

- Retired 17 legacy vertical templates, legacy prebuilt hosted agents, orphaned
  demo assets, dead CSS/`simple-chat.ts`, and 16 completed one-off rollout/runner
  workflows and exclusive helper scripts—retaining the 4 flagship agents, Voice
  Live, `basic-responses-agent`, and the 6 core workflows
  ([#561](https://github.com/michael-rechani/foundry-agent-accelerator/pull/561),
  [#600](https://github.com/michael-rechani/foundry-agent-accelerator/pull/600),
  [#618](https://github.com/michael-rechani/foundry-agent-accelerator/pull/618),
  [#631](https://github.com/michael-rechani/foundry-agent-accelerator/pull/631)).

### Security

- Hardened hosted-agent deploy validation and bounded ZIP decompression
  ([#639](https://github.com/michael-rechani/foundry-agent-accelerator/pull/639)),
  Voice Live WebSocket frame/rate/budget caps and Front Door HTTPS redirect +
  `Microsoft_DefaultRuleSet` `2.1` managed WAF rules
  ([#632](https://github.com/michael-rechani/foundry-agent-accelerator/pull/632)),
  and untrusted-input parsers across frontend and `intent_router.py`
  ([#629](https://github.com/michael-rechani/foundry-agent-accelerator/pull/629)).

## [0.1.0] - 2026-10-19

First tagged release (repository went public 2026-10-15,
[#302](https://github.com/michael-rechani/foundry-agent-accelerator/pull/302)).

### Added

- **The Lab & agent library.** Private browser app with Chat, Agent designer,
  sample library templates, operator-gated agent creation, shared history, and
  export ([#24](https://github.com/michael-rechani/foundry-agent-accelerator/pull/24),
  [#86](https://github.com/michael-rechani/foundry-agent-accelerator/pull/86),
  [#280](https://github.com/michael-rechani/foundry-agent-accelerator/pull/280),
  [#375](https://github.com/michael-rechani/foundry-agent-accelerator/pull/375)).
- **Platform, hosted agents, add-ons, and CI.** AVM private-network Terraform
  foundation (optional Bastion, monitoring, Front Door, self-hosted runner),
  prebuilt hosted agents and evaluation tooling, add-on manifest format, dark
  diagrams, **Validate** / auto-deploy workflows, and community files
  ([#1](https://github.com/michael-rechani/foundry-agent-accelerator/pull/1),
  [#38](https://github.com/michael-rechani/foundry-agent-accelerator/pull/38),
  [#99](https://github.com/michael-rechani/foundry-agent-accelerator/pull/99),
  [#262](https://github.com/michael-rechani/foundry-agent-accelerator/pull/262),
  [#273](https://github.com/michael-rechani/foundry-agent-accelerator/pull/273),
  [#368](https://github.com/michael-rechani/foundry-agent-accelerator/pull/368)).

### Changed

- Upgraded to Python 3.14, plain-language instructions, and hid unfinished
  library templates by default
  ([#27](https://github.com/michael-rechani/foundry-agent-accelerator/pull/27),
  [#328](https://github.com/michael-rechani/foundry-agent-accelerator/pull/328),
  [#371](https://github.com/michael-rechani/foundry-agent-accelerator/pull/371)).

### Removed

- Mobile and phone-width support; the Lab is a desktop web app
  ([#335](https://github.com/michael-rechani/foundry-agent-accelerator/pull/335)).

[Unreleased]: https://github.com/michael-rechani/foundry-agent-accelerator/compare/v0.4.0...HEAD
[0.4.0]: https://github.com/michael-rechani/foundry-agent-accelerator/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/michael-rechani/foundry-agent-accelerator/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/michael-rechani/foundry-agent-accelerator/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/michael-rechani/foundry-agent-accelerator/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/michael-rechani/foundry-agent-accelerator/releases/tag/v0.1.0
