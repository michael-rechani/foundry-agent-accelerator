# Changelog

[Home](README.md) / Changelog

Notable changes to the Foundry Agent Accelerator. Each release is a snapshot of
`main`. Only the latest commit on `main` receives fixes (see
[SECURITY.md](SECURITY.md)), so redeploy from `main` rather than an old tag.
The version number marks milestones, not a compatibility promise.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Pull request numbers link to the full discussion.

## [Unreleased]

## [0.3.0] - 2026-12-12

### Added

- **Live Troubleshooting Map and Foundry Observatory integration.** Decluttered
  the Lab **Troubleshoot** view (`/#architecture` / `/#troubleshoot`) into a
  live runtime diagnostic map with real-time Foundry, Cosmos DB, and MCP probes,
  slowness detection, and per-stage turn timings, wired optional
  `WORKBENCH_OBSERVABILITY_URL` deep-links and Observatory Terraform outputs/RBAC
  in `workbench/infra/`, and added an opt-in metadata-only OpenTelemetry GenAI
  emitter for the Lab backend
  ([#659](https://github.com/michael-rechani/foundry-agent-accelerator/pull/659),
  [#660](https://github.com/michael-rechani/foundry-agent-accelerator/pull/660),
  [#662](https://github.com/michael-rechani/foundry-agent-accelerator/pull/662),
  [#663](https://github.com/michael-rechani/foundry-agent-accelerator/pull/663)).
- **Model routing badge and flagship Customize remix loop.** Added explicit
  `model-router -> <model>` attribution badges on chat replies and a one-click
  **Customize** remix entry from flagship agents directly into the Live Agent
  Canvas
  ([#664](https://github.com/michael-rechani/foundry-agent-accelerator/pull/664)).
- **Opt-in APIM AI Gateway inference loop and flagship publishing flags.**
  Wired optional Azure API Management AI Gateway inference routing and
  configurable flagship publishing options
  ([#665](https://github.com/michael-rechani/foundry-agent-accelerator/pull/665)).
- **Entra sign-out, expired-session diagnostics, and community hygiene.** Added
  an in-app Microsoft Entra **Sign out** control (`/.auth/logout`), distinct
  expired-session detection (`redirect: 'manual'` / `401`) in dependency health
  and Live Troubleshooting so expired EasyAuth sessions no longer appear as
  backend outages, `X-Robots-Tag: noindex, nofollow` in private mode, `HEAD /healthz`,
  Open Graph metadata on GitHub Pages, and Contributor Covenant v2.1
  `CODE_OF_CONDUCT.md`.

### Changed

- **Refreshed Lab visuals, `docs/reference/` reorganization, and docs hygiene.**
  Updated desktop screenshots, README tours, and social preview card, organized
  deep technical reference guides under `docs/reference/`, tightened `README.md`,
  `PRODUCT.md`, `workbench/README.md`, `docs/lab-pages-and-access.md`, and
  architecture SVG diagrams, and generalized internal dev resource identifiers
  across public documentation
  ([#661](https://github.com/michael-rechani/foundry-agent-accelerator/pull/661),
  [#668](https://github.com/michael-rechani/foundry-agent-accelerator/pull/668)).

### Removed

- **Retired frontend views and orphaned `/api/review-runs` workflow.** Pruned
  retired views (`/#library`, `/#demos`, `/#projects`, `/#addons`), stub add-on
  boilerplate, CI forensics prose, and the orphaned `/api/review-runs` document
  review endpoints and helper scripts
  ([#666](https://github.com/michael-rechani/foundry-agent-accelerator/pull/666),
  [#667](https://github.com/michael-rechani/foundry-agent-accelerator/pull/667)).

## [0.2.1] - 2026-12-08

### Changed

- **Voice Live Studio GA upgrade (`gpt-realtime-2.1`, API `2026-07-15`, `mai-transcribe-2`).**
  Upgraded `workbench/voice_live.py` and the Voice Live frontend fallback and
  mocks from preview defaults to GA `gpt-realtime-2.1` on API `2026-07-15` with
  model/API-aware input transcription (`mai-transcribe-2` on `>= 2026-07-15`),
  hardened `2026-07-15` realtime event bridging, and expanded unit and
  Playwright regression coverage
  ([#641](https://github.com/michael-rechani/foundry-agent-accelerator/pull/641)).
- **Terraform AVM module upgrades and `modtm` cleanup.** Upgraded
  `Azure/avm-ptn-aiml-ai-foundry/azurerm` (`0.11.3` -> `0.14.0`),
  `Azure/avm-res-apimanagement-service/azurerm` (`0.9.0` -> `0.10.0`), and
  `Azure/avm-res-cdn-profile/azurerm` (`0.1.9` -> `0.3.0`), added
  `enable_telemetry` opt-out (`default = true`) across platform and Lab roots,
  fixed Front Door subscription-scope telemetry location, removed obsolete
  `azure/modtm` and `hashicorp/random` providers from `workbench/infra/`, and
  removed the orphaned `monitoring-dependencies.tf.tftpl` fixture
  ([#640](https://github.com/michael-rechani/foundry-agent-accelerator/pull/640)).
- **Permissions and identity reconciliation (`#128`, `#390`).** Verified live in
  the clean `westus3` dev Lab (`rg-aifnd-dev-lammb`) that `Foundry User` alone
  at project scope is sufficient for Lab agent creation, invocation, and
  deletion without `Foundry Project Manager`, verified zero-drift
  `terraform/identity` state synced to private remote storage, and updated
  [docs/permissions.md](docs/permissions.md),
  [docs/agent-creation.md](docs/agent-creation.md), and
  [docs/lab-deployment.md](docs/lab-deployment.md)
  ([#128](https://github.com/michael-rechani/foundry-agent-accelerator/issues/128),
  [#390](https://github.com/michael-rechani/foundry-agent-accelerator/issues/390)).

## [0.2.0] - 2026-12-07

### Added

- **Draft `code-interpreter` add-on package and flagship-aligned `knowledge-search` add-on.**
  Added the off-by-default `addons/code-interpreter/` draft package
  (`DEPLOY.md`, `bootstrap.md`, `acceptance.json`, manifest updates, and
  `addons/test_code_interpreter_addon.py`), refreshed `addons/knowledge-search/`
  for the 4 flagship agents, and regenerated
  `workbench/frontend/src/add-on-catalog.json`
  ([#638](https://github.com/michael-rechani/foundry-agent-accelerator/pull/638),
  [#54](https://github.com/michael-rechani/foundry-agent-accelerator/issues/54)).
- **Deterministic `fast-check` parser fuzzing.** Added property-based fuzz tests
  (`workbench/frontend/unit/parsers.fuzz.test.ts`) covering untrusted-input
  parsers (`bundle-import`, `agent-spec`, `sse`, `auto-route`, and `spec-diff`)
  for OpenSSF Scorecard Fuzzing compliance
  ([#629](https://github.com/michael-rechani/foundry-agent-accelerator/pull/629)).
- **Foundry Voice Live Studio (`WS /api/voice/session`).** Added the Microsoft
  Foundry Voice Live realtime WebSocket backend (`GET /api/voice/config`,
  `WS /api/voice/session` in `workbench/voice_live.py`) with bidirectional
  24 kHz PCM16 speech-to-speech streaming, deterministic simulated walkthroughs,
  verified live read-only tool execution, pinned `websockets` dependency locks,
  and opt-in Terraform `Cognitive Services User` RBAC for the Lab Container App
  ([#616](https://github.com/michael-rechani/foundry-agent-accelerator/pull/616)).
  Paired it with the strict-CSP Voice Live Studio frontend workspace
  (`workbench/frontend/src/voice/`) featuring 24 kHz PCM16 capture and playback,
  live transcript streaming, barge-in cancellation, verified live tool receipts,
  copyable `UNSENT DRAFT` handoffs, session meter, and light/dark desktop
  screenshots
  ([#617](https://github.com/michael-rechani/foundry-agent-accelerator/pull/617),
  [#626](https://github.com/michael-rechani/foundry-agent-accelerator/pull/626)).
- **Four cross-industry flagship agents and adaptation blueprint.** Added
  cross-sector focus templates **Support escalation triage**
  (`customer-support-escalation`, Guided Demo `support-escalation`) and
  **Finance and contract control** (`finance-contract-control`, Guided Demo
  `finance-control`) with read-only sample lookups and deterministic local
  calculators (`calculate_sla_elapsed`, `calculate_control_math`)
  ([#614](https://github.com/michael-rechani/foundry-agent-accelerator/pull/614)),
  plus **Field operations & safety copilot** (`field-ops-copilot`, Guided Demo
  `field-ops` with LOTO/PPE safety boundaries and `calculate_inspection_window`),
  the `form-extraction` Guided Demo for **Form field extractor**
  (`document-intake` document & form extraction), synced downloadable demo
  inputs under `docs/demo-inputs/`, and the cross-industry customization
  blueprint in [docs/flagship-agent-lineup.md](docs/flagship-agent-lineup.md)
  ([#615](https://github.com/michael-rechani/foundry-agent-accelerator/pull/615)).
- **Calm folded turn activity and always-visible monochrome session meter.**
  Unified waiting, streaming, and completed turn activity into one calm folded
  monochrome strip above each assistant answer with continuous elapsed timing,
  and added an always-visible monochrome session meter beneath the composer with
  context disclosure, compact token and cache-hit telemetry, optional cached
  input pricing, and last-turn latency
  ([#624](https://github.com/michael-rechani/foundry-agent-accelerator/pull/624)).
- **Unified full-topology Interactive Architecture Explorer (Management VNet, Private CI Deploy & optional Bastion toggle).**
  Folded the peered **Management VNet** slice from `azure-architecture-dark.svg`
  (`GitHub Actions (OIDC) → Private CI Runner` over VNet peering plus optional
  off-by-default `Azure Bastion → Jumpbox VM` fallback) into the existing
  single-source Interactive Architecture Explorer (`workbench/frontend/src/architecture/`,
  served at `/#architecture` in the Lab and standalone on GitHub Pages with no
  duplicate route or app config). Added Scenario **6. Private CI Deploy**, an
  interactive **Bastion: Off / On** toolbar toggle with SVG `OFF`/`ON` state
  badges, Lab-to-Cosmos private write and Entra RBAC inspection details,
  automated SVG icon XML well-formedness checks, updated unit/Playwright tests,
  refreshed light/dark screenshots, and direct click-through from
  `azure-architecture-dark.svg` in `README.md`
  ([#610](https://github.com/michael-rechani/foundry-agent-accelerator/pull/610)).
- **Interactive Azure Private Infrastructure & Live Traffic Flow Explorer (Lab + GitHub Pages).**
  Added a strict-CSP single-source React + TypeScript architecture explorer
  (`workbench/frontend/src/architecture/`) wired into both the Lab web app
  (`/#architecture` under **Operations**) and a standalone automated GitHub
  Pages deployment (`.github/workflows/deploy-pages.yml` ->
  `https://michael-rechani.github.io/foundry-agent-accelerator/`), complete
  with dual routing modes (**Streamlined: App Router → Direct** vs.
  **Coordinator → Specialists**), 6 traffic filters, component inspector, live
  wire telemetry, unit/Playwright E2E tests, light/dark screenshots, and links
  across `README.md` and `docs/`
  ([#608](https://github.com/michael-rechani/foundry-agent-accelerator/pull/608)).
- **Streamlined `Auto-route` intent router and opt-in `cost`-mode `model-router-triage`.**
  Added single-pass bounded intent triage (`workbench/intent_router.py`,
  `workbench/app.py`, `workbench/frontend/src/auto-route.ts`) that dispatches
  directly to an allowlisted visible specialist with deterministic fallback,
  live SSE routing status, per-turn routing pills, and saved history routing
  validation, backed by an opt-in `cost`-mode `model-router-triage` Terraform
  deployment wired to Container Apps via `WORKBENCH_TRIAGE_MODEL`
  ([#605](https://github.com/michael-rechani/foundry-agent-accelerator/pull/605)).
- **Split-Pane Live Agent Canvas and round-trip `.agent-bundle.zip` import/remix.**
  Added a pure-TypeScript bounded ZIP/JSON importer (`bundle-import.ts`) for
  exported `.agent-bundle.zip` and `.foundry-agent.json` specs, a field- and
  line-level blueprint diff engine (`spec-diff.ts`), and a collapsible
  side-by-side `AgentCanvasPane` beside Chat with revision pills (`Imported`,
  `v1`, `v2`, ...), **Blueprint** / **Changes** tabs, drag-and-drop and
  composer/library **Import** entry points, and remix starter chips
  ([#602](https://github.com/michael-rechani/foundry-agent-accelerator/pull/602)).
- **Live Server-Sent Events (SSE) streaming in Lab Chat.**
  Added `text/event-stream` negotiation on `POST /api/reviews` (with transparent
  JSON fallback, keepalive heartbeats, anti-buffering headers, size caps, and
  safe slot release and worker cancellation on disconnect) paired with a
  pure-TypeScript W3C SSE parser, `requestAnimationFrame`-batched Markdown
  rendering, live tool activity indicators, and flicker-free Agent Designer spec
  suppression during streaming
  ([#601](https://github.com/michael-rechani/foundry-agent-accelerator/pull/601)).
- **Self-contained `.agent-bundle.zip` export and tightened Agent Factory studio.**
  Packaged a deterministic standalone `README.md` inside `.agent-bundle.zip`
  (covering Foundry Portal import, `bundle.py` CLI inspect/deploy, and local/SDK
  run steps) in both `workbench/agent_bundle.py` and `hosted-agents/bundle.py`
  while keeping backwards compatibility with legacy two-file bundles, and aligned
  the Agent Factory designer instructions with current UI labels (**Agents**,
  **Saved history** / **Shared history**, **Download ready-to-deploy agent**)
  ([#599](https://github.com/michael-rechani/foundry-agent-accelerator/pull/599)).
- **Secretless Microsoft Entra ID OIDC sign-in, Entra-gated Front Door WAF, and live dev Lab verification.**
  Made `entra_auth_client_secret_id` optional so Container Apps EasyAuth supports
  secretless OIDC ID-token sign-in, added the `RateLimitEntraClients` Front Door
  WAF rule when `front_door_allowed_cidrs = []` and `entra_auth_enabled = true`
  ([#593](https://github.com/michael-rechani/foundry-agent-accelerator/pull/593)),
  and recorded live `westus3` dev Lab verification for Microsoft Entra ID sign-in
  ([#278](https://github.com/michael-rechani/foundry-agent-accelerator/issues/278))
  and Foundry `lab-baseline` RAI guardrails
  ([#482](https://github.com/michael-rechani/foundry-agent-accelerator/issues/482))
  ([#597](https://github.com/michael-rechani/foundry-agent-accelerator/pull/597)).
- **Opt-in Microsoft Entra ID sign-in, owner-scoped history, preview benchmarking, and native Terraform tests.**
  Added opt-in Microsoft Entra ID sign-in for Lab agent management
  ([#566](https://github.com/michael-rechani/foundry-agent-accelerator/pull/566)),
  owner-scoped **Saved history** when Entra sign-in is enabled
  ([#573](https://github.com/michael-rechani/foundry-agent-accelerator/pull/573)),
  direct library preview model benchmarking and routing performance breakdown
  ([#581](https://github.com/michael-rechani/foundry-agent-accelerator/pull/581),
  [#583](https://github.com/michael-rechani/foundry-agent-accelerator/pull/583)),
  offline browser voice authoring spec-diff UX
  ([#574](https://github.com/michael-rechani/foundry-agent-accelerator/pull/574)),
  and native `terraform test` / Python `unittest` suites across standalone
  Terraform roots
  ([#565](https://github.com/michael-rechani/foundry-agent-accelerator/pull/565),
  [#570](https://github.com/michael-rechani/foundry-agent-accelerator/pull/570),
  [#571](https://github.com/michael-rechani/foundry-agent-accelerator/pull/571)).
- **Foundry `lab-baseline` RAI policy and safety-block visibility.**
  `terraform/guardrails.tf` defines the repository-managed Foundry Responsible
  AI (RAI) policy `lab-baseline` via AzAPI (`Microsoft.DefaultV2` in `Blocking`
  mode with `Medium` thresholds on `Hate`, `Sexual`, `Selfharm`, and `Violence`
  for prompts and completions, plus binary `Jailbreak` prompt blocking) and
  binds it to Terraform-managed primary, additional, and Model Router
  deployments. The Lab surfaces Foundry content-safety blocks distinctly as
  `content_filtered` (HTTP 400 in chat, library previews, and draft testing;
  `content_filtered` on failed structured reviews) with no automatic retry or
  unguarded fallback, backed by offline Python and native Terraform tests. Live
  Azure policy inventory, shared deployment rollout, and billable live safety
  evaluation remain separately approval-gated
  ([#562](https://github.com/michael-rechani/foundry-agent-accelerator/pull/562),
  [#482](https://github.com/michael-rechani/foundry-agent-accelerator/issues/482)).
- **Fresh-install low-cost input profile and offline Lab image smoke check.**
  Added `scripts/prepare-fresh-install.ps1` as an offline input writer for new
  installations (explicit backend, DNS zone, budget, and fixed-model inputs,
  with Model Router disabled until proven), staged fresh-install readiness
  gates in `docs/lab-deployment.md`, and an offline Docker smoke build
  (`workbench/build.ps1 -SmokeOnly`, no Azure credentials, push, or
  publication) in GitHub-hosted Validate. Preparing source or inputs does not
  authorize live deployment or change existing installations
  ([#560](https://github.com/michael-rechani/foundry-agent-accelerator/pull/560)).
- **Local showcase arithmetic safeguards.** Benefits uses exact, signed
  calendar-day differences with echoed dates; acceptance checks require the
  verified result for each expected date pair. Medical calculations reject
  omitted patient-share fields while preserving explicit unknowns and partial
  totals. Draft tests now use the same template-specific arithmetic policy as
  previews and hosted agents. The separately approved revised-source recording
  verifies all 35 required date-pair results, but answer acceptance is still
  incomplete: Benefits passes 33/35 screens and medical 21/40. Real failures
  remain in current, unsigned scorecards. Conditional on-file verification is
  accepted without allowing unsupported on-file claims; human review and any
  further recordings or deployment remain separate gates (#362, #363, #410).
- **Benefits conversation acceptance.** The recording harness can run follow-up
  prompts against each run's own earlier answers, screen every turn and count
  the whole conversation's tokens and time. The Benefits showcase now covers
  ID-only intake, supplied documents, an unsent note, an eligibility challenge,
  and urgency. The approved November 4 recording is retained with its failures
  for review; Benefits and medical remain samples, not signed-off demos
  (#362, #363). A correct six-day window offset is accepted, but a claimed
  34-day document age is rejected because the actual age is 36 days.
- **A Benefits-led presenter path.** The ten-minute script starts with the
  renewal conversation, with medical billing as a separately reviewed
  alternative. Chat links to the script before typing. The read-only preflight
  rejects unreadable configuration, empty libraries and degraded dependencies,
  with offline regression checks (#410).
- **Next steps in Chat.** The Benefits renewal helper offers one-click buttons
  under its latest answer: the checklist, the draft note and questions for the
  caseworker.
- **A tour step for testing a draft.** The README tour now has a seventh step,
  **Test a draft**. It shows the Create agent review step after a person accepts
  a revision while testing: the note that says the text is the one they accepted,
  and **Use the prepared text instead**. The tour text says the Lab only proposes
  a revision and a person decides. The new pictures also appear in the agent
  creation guide. They use fictional text and mocked routes, so taking them
  calls no model.
  ([#470](https://github.com/michael-rechani/foundry-agent-accelerator/issues/470))
- **A diagram of the test loop.** The "Test a draft before you create it" section
  of the agent creation guide now includes a diagram of the whole loop: write
  cases, run them, read the answers, propose a revision, accept or discard it,
  and run again. It marks which steps call a model and which are your decisions, lists
  what a revision can't change, and shows the measured token cost of each call.
  It has light and dark versions like the other diagrams.
- **Screenshots of the test panel.** The same section now shows two pictures of
  the real panel, each in light and dark: a run with one case that did not pass,
  and the proposed revision as a line diff with **Accept revision** and
  **Discard**. They use fictional text and mocked routes, so taking them calls
  no model.
- **Test a draft before you create it.** When the Agent designer's spec points to
  a built-in template, the spec card offers **Test this draft first**. One model
  call writes sample test cases, and the Lab keeps only those that pass its
  rules. You run them against the draft's setup text, and the Lab screens each
  answer with its fixed checks. If cases fail, **Propose a revision** asks a
  model to rewrite the task instructions only, shows the reasons and a line
  diff, and changes nothing until you accept. The line holding your own task is
  never the model's to change; the Lab puts it back if a revision drops it. Every
  model call needs the cost confirmation, and nothing is published or written to
  the Lab's own test cases.
  ([#457](https://github.com/michael-rechani/foundry-agent-accelerator/issues/457),
  [#458](https://github.com/michael-rechani/foundry-agent-accelerator/issues/458),
  [#459](https://github.com/michael-rechani/foundry-agent-accelerator/issues/459),
  [#460](https://github.com/michael-rechani/foundry-agent-accelerator/issues/460))
- **Carry accepted text into Create agent.** **Start from** on the spec card now
  passes the instructions you accepted while testing. The review step shows them
  with a note and a button to switch to the template's own text. They apply only
  while the template and the goal are unchanged.
  ([#465](https://github.com/michael-rechani/foundry-agent-accelerator/issues/465))
- **Build an agent from the chat.** When the Agent designer's spec points to a
  built-in template and creation is on, the spec card offers **Create this agent
  here**. It shows the cost notes, asks for the operator key and a cost
  confirmation, publishes through the same steps as Create agent, and offers
  **Chat with it** when ready. It is still template-based; nothing is created
  without the key and confirmation.
  ([#406](https://github.com/michael-rechani/foundry-agent-accelerator/issues/406))
- **Demo script and pre-demo check.** A ten-minute demo script with exact clicks
  and sample prompts, and `workbench/demo-check.ps1`, which confirms the Lab,
  library and Foundry are healthy before you present. It only reads unless you
  add `-Designer`, which sends one short billable message to the Agent designer
  and checks its spec card.
  ([#410](https://github.com/michael-rechani/foundry-agent-accelerator/issues/410))
- **Agent designer spec.** When an idea is clear, the Agent designer can end its
  reply with an agent spec card: a Foundry prompt agent definition to download,
  and a button to start from the closest pre-built agent in Create agent, with
  the spec's description filled in as the task. No extra model call, and
  nothing is created until you confirm in Create agent.
  ([#404](https://github.com/michael-rechani/foundry-agent-accelerator/issues/404))

### Changed

- **Lab default visible agents, Voice Live fallback and prompt cleanup, and scoped Copilot instructions.**
  Aligned `workbench/app.py` default `visible_agents` to all 4 flagship agents
  (enabling Auto-Route out of the box), fixed Voice Live `model-router` fallback
  (`gpt-4.1`) and stripped text-chat table/layout contradictions from Voice Live
  prompts (−17% prompt size), deduplicated `demo_policy()`, and added 3
  path-scoped `.github/instructions/*.instructions.md` files
  ([#637](https://github.com/michael-rechani/foundry-agent-accelerator/pull/637)).
- **Slimmed main `README.md` while preserving all anchors and visuals.**
  Tightened `README.md` from 516 to 245 lines (−52.5%) for faster scanning while
  preserving all 28 `<a id="...">` compatibility anchors, light/dark visuals,
  and technical accuracy
  ([#636](https://github.com/michael-rechani/foundry-agent-accelerator/pull/636)).
- **Aligned README, CHANGELOG, and guides with the current 4-flagship repo state.**
  Updated `README.md`, `CHANGELOG.md`, and core guides under `docs/` for the
  4 cross-industry flagship agents (20 acceptance cases), 6 active workflows,
  `workbench/tests/`, strict `style-src 'self'` CSP, and Front Door
  `Microsoft_DefaultRuleSet` `2.1` managed WAF rules while preserving
  compatibility anchors and historical run records
  ([#634](https://github.com/michael-rechani/foundry-agent-accelerator/pull/634)).
- **Documentation, Node pin, and media optimization pass.** Aligned the Node.js
  image build pin in `docs/tool-versions.md` (`24.23.0`) with
  `workbench/Dockerfile`, removed 20 unused or duplicate screenshots, optimized
  the remaining screenshots, animated WebP previews, `social-preview.png`,
  `lab-tour-dark.svg`, and `scenario-tour-dark.svg`, and aligned template, tool,
  and handoff references in `docs/agent-creation.md` and `docs/demo-handoff.md`
  ([#633](https://github.com/michael-rechani/foundry-agent-accelerator/pull/633)).
- **Consolidated backend tests under `workbench/tests/` and strict `style-src 'self'` CSP.**
  Moved all 27 Python test modules from `workbench/test_*.py` into
  `workbench/tests/` (excluded from `.dockerignore`) and removed the final
  inline JSX `style` attributes in `LibraryList.tsx` and
  `VoiceLiveWorkspace.tsx` so the frontend complies strictly with
  `style-src 'self'`
  ([#632](https://github.com/michael-rechani/foundry-agent-accelerator/pull/632)).
- **Humanized Lab copy, flagship tone, and refreshed desktop visuals.** Refined
  Agent Designer and flagship agent instructions (preserving
  `document-intake`'s scorecard digest), tightened Lab chat microcopy,
  follow-up chips, JobFinder example, Voice Live simulated calls, and
  Auto-Route / Live Agent Canvas showcase chats, and refreshed desktop
  screenshots, `lab-tour-dark.svg`, and `social-preview.png`
  ([#630](https://github.com/michael-rechani/foundry-agent-accelerator/pull/630)).
- **README, static SVG diagrams, 40-screenshot suite, and docs polish.**
  Updated `README.md` for Foundry Voice Live Studio, folded turn activity, the
  monochrome session meter, and the 8-step Lab and 4-scenario flagship tours;
  rebuilt light/dark `agent-collaboration`, `lab-components`, and
  `azure-architecture` SVG diagrams; refreshed all 40 desktop screenshots, both
  animated dark tours, and `social-preview.png` via
  `docs/images/refresh-screenshots.ps1` and `docs/images/build-tour.ps1`; and
  scrubbed stale legacy references across `docs/` and `workbench/README.md`
  ([#626](https://github.com/michael-rechani/foundry-agent-accelerator/pull/626)).
- **Interactive Architecture Explorer planar zero-crossing overhaul and animated hero previews.**
  Overhauled the Interactive Architecture Explorer for planar zero-crossing
  layout (zero node-interior or edge-to-edge crossings with Bastion off), clean
  outer-gutter portrait routing, CSP-compliant directional SVG arrowheads,
  constant-pixel-velocity packets with fixed-pixel comet tails, explicit causal
  hop-wave propagation, active Private Endpoint row highlights, updated
  GitHub/Voice Live metadata, geometric and wave unit tests, calm default 1.0x
  flow pace, diagram-first 24-bit animated WebP hero previews on `README.md`,
  and refreshed light/dark screenshots
  ([#611](https://github.com/michael-rechani/foundry-agent-accelerator/pull/611),
  [#612](https://github.com/michael-rechani/foundry-agent-accelerator/pull/612),
  [#613](https://github.com/michael-rechani/foundry-agent-accelerator/pull/613),
  [#625](https://github.com/michael-rechani/foundry-agent-accelerator/pull/625)).
- **Hardened CI checkout credentials and expanded real-Terraform test coverage.**
  Added `persist-credentials: false` across remaining `actions/checkout` steps
  in `.github/workflows/validate.yml`, enabled offline `terraform test` for
  `terraform/monitoring` and `addons/knowledge-search/terraform`, ran
  real-Terraform CI script suites inside the `terraform` job, and aligned
  Terraform `required_version` pins across add-ons and modules
  ([#607](https://github.com/michael-rechani/foundry-agent-accelerator/pull/607),
  [#609](https://github.com/michael-rechani/foundry-agent-accelerator/pull/609)).
- **Overhauled README front page, refreshed architecture SVGs, and regenerated Lab visual assets.**
  Overhauled `README.md` to showcase the Split-Pane Live Agent Canvas,
  Streamlined Auto-Route, private-by-default Azure landing zone, Bastion-free
  private CI/CD, and OWASP/RAI guardrails, refreshed the core architecture
  diagram templates (`azure-architecture`, `lab-request-flow`,
  `agent-collaboration`, `orchestration-pattern`, `foundry-overview`,
  `lab-access-paths`, `lab-components`, `agent-design-loop`), rebuilt all
  light/dark SVGs, regenerated desktop screenshots and `social-preview.png`, and
  synced core docs
  ([#600](https://github.com/michael-rechani/foundry-agent-accelerator/pull/600),
  [#604](https://github.com/michael-rechani/foundry-agent-accelerator/pull/604),
  [#606](https://github.com/michael-rechani/foundry-agent-accelerator/pull/606)).
- **CI offline `terraform test` coverage and synced cost, deploy, and Terraform docs.**
  Enabled offline `terraform test` for `terraform/` and `terraform/bastion/` in
  `.github/workflows/validate.yml`, aligned `deploy.ps1` Model Router quota
  preflight (`OpenAI.GlobalStandard.ModelRouter`) and
  `cost-comparison/scenario.example.json` for single-region `westus3`, and
  reconciled Terraform, cost, demo, and showcase documentation
  ([#603](https://github.com/michael-rechani/foundry-agent-accelerator/pull/603)).
- **Streamlined workspace and Chat-first Agent Factory studio.** Simplified the
  sidebar to flat navigation (**Chat**, **Agents**, and **Shared history** /
  **Saved history**), unified the **Agents** hub with an on-demand job matcher
  and an **About this agent** popover, and redesigned **Chat** as a clean
  free-form Agent Factory studio
  ([#598](https://github.com/michael-rechani/foundry-agent-accelerator/pull/598)).
- **Single-region `westus3` default deployment.** Switched the default
  deployment region across Terraform, `deploy.ps1`, and
  `scripts/prepare-fresh-install.ps1` to single-region `westus3` (with
  `Standard_ZRS` agent storage; `northcentralus` remains supported as an
  explicit override)
  ([#592](https://github.com/michael-rechani/foundry-agent-accelerator/pull/592)).
- **Model Router (`balanced`) default across platform, Workbench, and hosted agents, plus parameterized state role.**
  Defaulted `terraform/` to deploy `model-router` (`2025-11-18`, `balanced`
  routing across 21 cost-controlled models, `model_deployment = null`)
  exclusively, aligned Workbench (`model_limits = {}`, `agent_creation_model`
  inheriting `model-router`), `hosted-agents/`, and
  `scripts/prepare-fresh-install.ps1` to match, and parameterized
  `role_definition_name` in `terraform/github-state-access`
  ([#591](https://github.com/michael-rechani/foundry-agent-accelerator/pull/591)).
- **Hash-pinned Python and npm dependencies (Scorecard alerts).** Pinned pip
  dependencies by SHA256 hash (`--require-hashes`, `-c` constraints, and
  `.github/scripts/pip_locks.py`) across `workbench/Dockerfile`,
  `validate.yml`, and `record-library-answers.yml`, and switched Playwright CI
  to invoke the pinned local binary directly to resolve OpenSSF Scorecard
  `PinnedDependenciesID` alerts
  ([#589](https://github.com/michael-rechani/foundry-agent-accelerator/pull/589)).
- **Decoupled management NAT gateway, GA evaluator migration, and `azurerm` 4.x constraints.**
  Decoupled management NAT gateway egress from the optional Windows jumpbox
  ([#588](https://github.com/michael-rechani/foundry-agent-accelerator/pull/588)),
  upgraded `azure-ai-projects` to `2.11.0` with GA evaluator creation and
  refreshed evaluation/architecture docs
  ([#584](https://github.com/michael-rechani/foundry-agent-accelerator/pull/584),
  [#586](https://github.com/michael-rechani/foundry-agent-accelerator/pull/586)),
  aligned cost docs with the 2026-11-04 Cost Management baseline
  ([#569](https://github.com/michael-rechani/foundry-agent-accelerator/pull/569)),
  and standardized `azurerm` 4.x constraints
  ([#580](https://github.com/michael-rechani/foundry-agent-accelerator/pull/580)).
- **Hardened fresh private Lab deployment preparation.** `deploy.ps1` now
  requires explicit approved state-backend inputs and
  `-ApproveBackendInitialization` instead of selecting the first storage
  account, validates effective JSON fixed-model quota while stopping on
  unresolved Model Router capacity or conflicting overlays, requires an
  explicit provisioned NAT gateway and RFC1918 endpoint lists for the optional
  runner stage, and checks `terraform show -json` before permitting Lab
  foundation mode. Fresh authoring permissions remain separately gated under
  [#128](https://github.com/michael-rechani/foundry-agent-accelerator/issues/128)
  ([#560](https://github.com/michael-rechani/foundry-agent-accelerator/pull/560)).
- **Foundry SDK, container base, frontend, and Search SDK pin checks.** Updated
  `agent-framework-foundry` to `1.16.2` and `openai` to `3.60.0` across hosted
  agents, the Lab runtime, and evaluations
  ([#559](https://github.com/michael-rechani/foundry-agent-accelerator/pull/559)),
  refreshed Lab Docker base image digests
  ([#554](https://github.com/michael-rechani/foundry-agent-accelerator/pull/554))
  and frontend dependencies
  ([#557](https://github.com/michael-rechani/foundry-agent-accelerator/pull/557)),
  and updated the knowledge-retrieval packaging test to read the
  `azure-search-documents` pin from `requirements-knowledge.txt`
  ([#563](https://github.com/michael-rechani/foundry-agent-accelerator/pull/563)).
- **A tighter main README.** The page says each thing once: access to the Lab is
  explained in one place and linked, the tour steps and sidebar summary are
  shorter, and the Documentation and Automated checks sections point to the
  full guides instead of repeating them. `./deploy.ps1` now leads the deploy
  steps, with the by-hand order folded away. The intro now mentions testing a
  draft before you publish it. Every heading is unchanged, so existing links to
  the page still work.
- **A plainer review lifecycle.** The document review diagram and its steps in
  the review workflow guide now say what happens in everyday words: you add a
  checklist, start the review, add what's missing, or recover an interrupted
  one. The routes, ETags and status names moved into a short table for
  developers.
- **One place to find an agent.** The separate **Find an agent** page is gone.
  Its "What are you trying to do?" box now sits at the top of **All agents**,
  above the guided demos and the agent cards, so the sidebar has one agents
  entry instead of two. `/#start` still works and opens the library. The
  "Common questions" answers on that page repeated **What can I create?** in
  Chat, so only the Chat version remains.
  ([#410](https://github.com/michael-rechani/foundry-agent-accelerator/issues/410))
- **Plainer waiting message, and a multi-agent demo.** While an answer loads, the
  Lab now says "You'll get" and "What's happening: it reads your request, hands
  it to a specialist agent that does the detailed check, then returns that
  answer to you", instead of "Expect" and "passing your task to specialist
  agents". The demo script's step 3 now centres on the coordinator and
  specialist hand-off and shows the **Details** proof.
  ([#410](https://github.com/michael-rechani/foundry-agent-accelerator/issues/410))
- **Create agent leaves the sidebar.** The Agent designer, **Find an agent** and
  the library templates are the ways in now, so the sidebar is shorter. `/#create`
  still works. A spec that matches no built-in template now says so on its card
  and points to downloading the spec.
  ([#404](https://github.com/michael-rechani/foundry-agent-accelerator/issues/404),
  [#408](https://github.com/michael-rechani/foundry-agent-accelerator/issues/408))
- **Docs match the Chat-first Lab.** The README tour, the Create agent guide,
  the frontend README and the screenshot index now say the Lab opens on Chat,
  and describe building an agent from the spec card.
- **The Lab opens on Chat.** It used to open on **Find an agent**. Chat is the
  start of the path (ideate with the Agent designer, try, export), and **Find an
  agent** is still in the sidebar and at `/#start`. Other bookmarks are
  unchanged.
  ([#408](https://github.com/michael-rechani/foundry-agent-accelerator/issues/408))
- **Simpler Agent library navigation.** The library has three tabs, **Browse**,
  **My agents** and **Add-ons**, instead of five. **Ready to chat** and **Made
  in this Lab** now sit together under **My agents**, and **Guided demos** opens
  from **Try a guided demo** on **Browse**. The `#agents` and `#demos`
  bookmarks still work.
  ([#408](https://github.com/michael-rechani/foundry-agent-accelerator/issues/408))
- The Agent designer now knows where export lives (Find an agent > Take it to
  Foundry) and says the Lab has no import.
  ([#403](https://github.com/michael-rechani/foundry-agent-accelerator/pull/403))

### Fixed

- **Voice Live Studio handoff card overflow at desktop width.** Fixed a flexbox
  overflow where the **Handoff & Closeout Draft** card overlapped the Voice Live
  session meter at `1440×1000`
  ([#626](https://github.com/michael-rechani/foundry-agent-accelerator/pull/626)).
- **WAF Terraform test fixture and `deploy-lab.yml` env var typo.** Declared
  `entra_auth_enabled` in `test_reconcile_lab_waf_allowlist.py`'s real-Terraform
  fixture to match
  [#593](https://github.com/michael-rechani/foundry-agent-accelerator/pull/593)
  and removed the unused misspelled `CONFIRM_ROLOUT` variable from
  `.github/workflows/deploy-lab.yml`
  ([#607](https://github.com/michael-rechani/foundry-agent-accelerator/pull/607)).
- **Container Apps EasyAuth header compatibility and CSRF `Referrer-Policy`.**
  Updated Workbench EasyAuth principal parsing to accept Container Apps
  `http-auth` Entra headers (`auth_typ`, `aad` IDP, and `tid`) with non-PII
  `workbench_easyauth_rejected` diagnostics
  ([#594](https://github.com/michael-rechani/foundry-agent-accelerator/pull/594),
  [#595](https://github.com/michael-rechani/foundry-agent-accelerator/pull/595)),
  and changed `Referrer-Policy` to `same-origin` to fix EasyAuth HTTP 403.60
  CSRF rejections on sign-in
  ([#596](https://github.com/michael-rechani/foundry-agent-accelerator/pull/596)).
- **Fresh-subscription Terraform bootstrap and Model Router preflight quota validation.**
  Fixed fresh-subscription bootstrap SKU, storage naming, and bring-your-own-resource
  plan issues
  ([#590](https://github.com/michael-rechani/foundry-agent-accelerator/pull/590))
  and added Model Router preflight quota validation in `deploy.ps1`
  ([#587](https://github.com/michael-rechani/foundry-agent-accelerator/pull/587)).
- **Duplicate replies from created prompt-only Lab agents.** Added
  non-repetition guidance to the fixed prompt-only runtime policy and a backend
  guard (`collapse_duplicate_prompt_reply`) that collapses exact concatenated
  duplicates of substantial bulleted replies into one copy while logging
  metadata-only `workbench_prompt_reply_duplicate_collapsed` without answer
  text
  ([#550](https://github.com/michael-rechani/foundry-agent-accelerator/pull/550)).

### Removed

- **Completed one-off private rollout workflows and helper scripts.** Retired
  12 completed November 2026 private-rollout and Model-Router diagnostic or
  reconciliation workflows, the disabled approval-probe template, 30 exclusive
  `.github/scripts/` helpers and tests, and unlinked
  `docs/foundry-prerequisite-check.md`—preserving the 6 core workflows
  (`validate.yml`, `deploy-pages.yml`, `deploy-lab.yml`, `scorecard.yml`,
  `record-library-answers.yml`, `start-private-runner.yml`), inlining the HTTPS
  JSON helper in `check_lab_image_release.py`, and cleaning workflow references
  in docs
  ([#631](https://github.com/michael-rechani/foundry-agent-accelerator/pull/631)).
- **Legacy vertical agent templates, prebuilt hosted agents, and orphaned demo assets.**
  Retired the 17 legacy library templates (including `benefits-renewal-helper`,
  `medical-bill-reviewer`, and `insurance-pre-approval-helper`), legacy prebuilt
  hosted agents (`case-review-agent`, `application-review-agent`,
  `review-coordinator-agent`, `knowledge-sample`), `bill_math.py`, legacy demo
  inputs and drafts, 6 orphaned legacy demo PNGs, and stale evaluation, CI,
  frontend, Terraform, and documentation references while retaining the four
  cross-industry flagship agents, Foundry Voice Live,
  `hosted-agents/basic-responses-agent`, and the private-VNet platform
  ([#618](https://github.com/michael-rechani/foundry-agent-accelerator/pull/618),
  [#626](https://github.com/michael-rechani/foundry-agent-accelerator/pull/626)).
- **Unused pre-streamlining frontend CSS.** Removed ~390 lines of unused
  pre-streamlining CSS selectors across `workbench/frontend/src/library.css`,
  `workbench/frontend/src/look-aurora.css`, and
  `workbench/frontend/src/look-console.css`
  ([#600](https://github.com/michael-rechani/foundry-agent-accelerator/pull/600)).
- **Legacy `simple-chat.ts` frontend module.** Removed dead
  `workbench/frontend/src/simple-chat.ts` and dropped its Playwright
  `storageState` entry during post-redesign cleanup
  ([#599](https://github.com/michael-rechani/foundry-agent-accelerator/pull/599)).
- **Consumed dated one-shot private runner workflows.** Retired
  `start-private-runner-once-20261107.yml`,
  `start-private-runner-once-20261119.yml`,
  `start-private-runner-once-20261119-reissued.yml`, and
  `start-private-runner-once-20261119-api-ready.yml` after each consumed run
  #1, attempt 1. Actions run history is preserved, permanent
  `.github/workflows/start-private-runner.yml` remains intact, and
  `.github/scripts/check_lab_runner_queue.py` now defaults to the permanent
  workflow while explicitly rejecting the four retired paths. Retiring these
  source files does not reset any first-run guard or authorize starting the
  runner
  ([#561](https://github.com/michael-rechani/foundry-agent-accelerator/pull/561),
  [#553](https://github.com/michael-rechani/foundry-agent-accelerator/issues/553)).

### Security

- **Hosted-agents deployment validation, bounded ZIP security, and runtime startup hardening.**
  Hardened `hosted-agents/deployment.py` pre-auth endpoint/name validation and
  polling/smoke checks, enforced bounded ZIP decompression in
  `hosted-agents/bundle.py`, tightened `hosted-agents/hosted_runtime.py` startup
  checks, and aligned `hosted-agents/` READMEs to the 4 flagship agents
  ([#639](https://github.com/michael-rechani/foundry-agent-accelerator/pull/639)).
- **Voice Live WebSocket and Front Door WAF hardening.** Hardened
  `workbench/voice_live.py` (binary WebSocket frame safety, semaphore TOCTOU
  fix, client/upstream frame size caps, odd-byte PCM16 validation, safe error
  reflection, and per-session draft, audio, turn, frame-rate, duration, and
  live `ModelBudgets` caps with regression tests), set explicit
  `https_redirect_enabled = true` on the Front Door Lab route, and enabled
  `Microsoft_DefaultRuleSet` `2.1` (`Block`) managed WAF rules automatically
  when `entra_auth_enabled = true` and `front_door_allowed_cidrs = []`
  ([#632](https://github.com/michael-rechani/foundry-agent-accelerator/pull/632)).
- **Untrusted-input parser hardening.** Hardened `bundle-import.ts` (ZIP
  traversal, header, size, prototype, and backtick guards), `agent-spec.ts`
  (unclosed fence, own-property, and bounded extraction guards), `auto-route.ts`
  (non-object and ≥2 distinct target validation), `spec-diff.ts` (>1,000-line
  reflexivity), and `workbench/intent_router.py` (linear-time fence stripping
  replacing an O(n³) regex plus non-positive `max_chars` guard)
  ([#629](https://github.com/michael-rechani/foundry-agent-accelerator/pull/629)).

## [0.1.0] - 2026-10-19

First tagged release. The repository went public on 2026-10-15
([#302](https://github.com/michael-rechani/foundry-agent-accelerator/pull/302)).

### Added

- **The Lab.** A private browser app for trying, testing and creating agents,
  with guided demos, a presenter mode, shared history and Document reviews
  ([#24](https://github.com/michael-rechani/foundry-agent-accelerator/pull/24),
  [#67](https://github.com/michael-rechani/foundry-agent-accelerator/pull/67)).
- **Agent library.** 18 sample agents, one JSON file each, with test results,
  sign-off status, sector and task filters, and a **Take it to Foundry** export
  ([#86](https://github.com/michael-rechani/foundry-agent-accelerator/pull/86),
  [#89](https://github.com/michael-rechani/foundry-agent-accelerator/pull/89),
  [#224](https://github.com/michael-rechani/foundry-agent-accelerator/pull/224)).
- **Clean Chat and Agent designer.** Chat opens as a plain conversation, with a
  designer for talking through an agent you want to build, per-answer ratings
  and **Try again** ([#375](https://github.com/michael-rechani/foundry-agent-accelerator/pull/375),
  [#377](https://github.com/michael-rechani/foundry-agent-accelerator/pull/377),
  [#357](https://github.com/michael-rechani/foundry-agent-accelerator/pull/357),
  [#361](https://github.com/michael-rechani/foundry-agent-accelerator/pull/361)).
- **Find an agent.** Describe a job and get a ready agent or template
  ([#314](https://github.com/michael-rechani/foundry-agent-accelerator/pull/314)).
- **Create agent.** Prepare an agent from a template, with operator-protected
  publishing ([#280](https://github.com/michael-rechani/foundry-agent-accelerator/pull/280)).
- **Add-ons.** A preview catalog, a manifest format and validator, and a drafted
  knowledge search package ([#99](https://github.com/michael-rechani/foundry-agent-accelerator/pull/99),
  [#233](https://github.com/michael-rechani/foundry-agent-accelerator/pull/233),
  [#234](https://github.com/michael-rechani/foundry-agent-accelerator/pull/234)).
- **Hosted agents.** Four prebuilt review agents and a coordinator, plus
  evaluation tooling for answer quality
  ([#38](https://github.com/michael-rechani/foundry-agent-accelerator/pull/38),
  [#44](https://github.com/michael-rechani/foundry-agent-accelerator/pull/44)).
- **Terraform.** A private-network foundation built on Azure Verified Modules,
  with optional Bastion, monitoring, Front Door and a self-hosted runner, all
  tested offline ([#1](https://github.com/michael-rechani/foundry-agent-accelerator/pull/1),
  [#196](https://github.com/michael-rechani/foundry-agent-accelerator/pull/196)).
- **CI and deploy.** The **Validate** workflow (Python, TypeScript, Terraform,
  docs, secret scan), Dependabot, and an automatic Lab deploy when a Lab change
  merges to `main` ([#262](https://github.com/michael-rechani/foundry-agent-accelerator/pull/262),
  [#368](https://github.com/michael-rechani/foundry-agent-accelerator/pull/368)).
- **Community files.** MIT license, security policy, contributing guide, issue
  and pull request templates
  ([#26](https://github.com/michael-rechani/foundry-agent-accelerator/pull/26),
  [#302](https://github.com/michael-rechani/foundry-agent-accelerator/pull/302),
  [#305](https://github.com/michael-rechani/foundry-agent-accelerator/pull/305)).
- **Dark-mode diagrams and screenshots** rebuilt from templates
  ([#273](https://github.com/michael-rechani/foundry-agent-accelerator/pull/273)).

### Changed

- Moved to Python 3.14 and the latest tool versions
  ([#27](https://github.com/michael-rechani/foundry-agent-accelerator/pull/27)).
- Library copy and agent instructions rewritten in plain language
  ([#328](https://github.com/michael-rechani/foundry-agent-accelerator/pull/328),
  [#344](https://github.com/michael-rechani/foundry-agent-accelerator/pull/344)).
- Unfinished library agents are hidden by default
  ([#371](https://github.com/michael-rechani/foundry-agent-accelerator/pull/371)).

### Removed

- Mobile and phone-width support. The Lab is a desktop web app
  ([#335](https://github.com/michael-rechani/foundry-agent-accelerator/pull/335)).

[Unreleased]: https://github.com/michael-rechani/foundry-agent-accelerator/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/michael-rechani/foundry-agent-accelerator/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/michael-rechani/foundry-agent-accelerator/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/michael-rechani/foundry-agent-accelerator/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/michael-rechani/foundry-agent-accelerator/releases/tag/v0.1.0
