# Changelog

[Home](README.md) / Changelog

Notable changes to the Foundry Agent Accelerator. Each release is a snapshot of
`main`. Only the latest commit on `main` receives fixes (see
[SECURITY.md](SECURITY.md)), so redeploy from `main` rather than an old tag.
The version number marks milestones, not a compatibility promise.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Pull request numbers link to the full discussion.

## [Unreleased]

### Changed

- **Consolidated and tightened repository documentation and changelog.** Merged
  overlapping demo guides into [docs/demos.md](docs/demos.md), folded
  troubleshooting into [docs/lab-diagnostics.md](docs/lab-diagnostics.md),
  unified evaluation docs into [docs/evaluations.md](docs/evaluations.md),
  trimmed verbose operational guides and historical changelog prose while
  preserving anchors, tables, commands, and zero broken Markdown links.

## [0.3.0] - 2026-12-12

### Added

- **Live Troubleshooting Map and Foundry Observatory integration.** Turned
  **Troubleshoot** (`/#architecture`) into a live diagnostic map with real-time
  Foundry, Cosmos DB, and MCP probes, slowness detection, and per-stage turn
  timings; wired `WORKBENCH_OBSERVABILITY_URL` deep-links, Observatory Terraform
  outputs/RBAC, and an opt-in metadata-only OpenTelemetry GenAI emitter
  ([#659](https://github.com/michael-rechani/foundry-agent-accelerator/pull/659),
  [#660](https://github.com/michael-rechani/foundry-agent-accelerator/pull/660),
  [#662](https://github.com/michael-rechani/foundry-agent-accelerator/pull/662),
  [#663](https://github.com/michael-rechani/foundry-agent-accelerator/pull/663)).
- **Model routing badge and flagship Customize remix loop.** Added
  `model-router -> <model>` attribution badges on chat replies and one-click
  **Customize** remixing from flagship agents into the Live Agent Canvas
  ([#664](https://github.com/michael-rechani/foundry-agent-accelerator/pull/664)).
- **Opt-in APIM AI Gateway inference loop and flagship publishing flags.**
  Wired optional Azure API Management AI Gateway inference routing and
  configurable flagship publishing options
  ([#665](https://github.com/michael-rechani/foundry-agent-accelerator/pull/665)).
- **Entra sign-out, expired-session diagnostics, and community hygiene.** Added
  in-app Entra **Sign out** (`/.auth/logout`), distinct expired-session
  detection (`401` / manual redirect) in dependency health and Live
  Troubleshooting, `X-Robots-Tag: noindex, nofollow`, `HEAD /healthz`, GitHub
  Pages Open Graph metadata, and `CODE_OF_CONDUCT.md`.

### Changed

- **Refreshed Lab visuals, `docs/reference/` reorganization, and docs hygiene.**
  Updated desktop screenshots, tours, and social preview; moved deep technical
  reference guides under `docs/reference/`; tightened core guides and SVGs; and
  generalized internal dev resource identifiers
  ([#661](https://github.com/michael-rechani/foundry-agent-accelerator/pull/661),
  [#668](https://github.com/michael-rechani/foundry-agent-accelerator/pull/668)).

### Removed

- **Retired frontend views and orphaned `/api/review-runs` workflow.** Pruned
  `/#library`, `/#demos`, `/#projects`, `/#addons`, stub add-on boilerplate, CI
  forensics prose, and `/api/review-runs` endpoints/helpers
  ([#666](https://github.com/michael-rechani/foundry-agent-accelerator/pull/666),
  [#667](https://github.com/michael-rechani/foundry-agent-accelerator/pull/667)).

## [0.2.1] - 2026-12-08

### Changed

- **Voice Live Studio GA upgrade (`gpt-realtime-2.1`, API `2026-07-15`, `mai-transcribe-2`).**
  Upgraded `workbench/voice_live.py`, frontend defaults, and mocks from preview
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

[Unreleased]: https://github.com/michael-rechani/foundry-agent-accelerator/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/michael-rechani/foundry-agent-accelerator/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/michael-rechani/foundry-agent-accelerator/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/michael-rechani/foundry-agent-accelerator/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/michael-rechani/foundry-agent-accelerator/releases/tag/v0.1.0
