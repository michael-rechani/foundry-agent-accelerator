# Lab frontend

[Home](../../README.md) / [The Lab](../README.md) / Frontend

The Lab frontend is the React, TypeScript, and Vite app behind the private
browser experience. It's written for developers who build or test the UI. For
backend, private access, Cosmos retention, and deployment instructions, see the
[Lab guide](../README.md).

## Run local checks

Install the Node.js version in
[tool versions](../../docs/tool-versions.md#run-the-lab-on-your-computer-preview)
and use the committed lockfile.
The toolchain guide also covers upgrades and unavailable package mirrors.

From this directory:

```powershell
npm ci
npm run lint
npm run format:check
npm run test:unit
npm run build
npx playwright install chromium
npm test
```

Run `npm run format` to fix formatting that `npm run format:check` reports.
`npm run test:unit` uses Node's built-in test runner and type stripping, with no
extra dependencies, to test browser-independent modules in `src/` from `unit/`.
Those modules must use erasable TypeScript syntax, and tests import them with
`.ts` extensions. `unit/` sits outside `tests/` so Playwright ignores it.
`npm run build` applies strict TypeScript checks to the application and Vite
configuration, including nullability and implicit types.

`npm test` builds production assets and starts an isolated preview server on
`127.0.0.1:4174`. Playwright tests run at desktop size with
stubbed APIs that return sample data. They use no Azure resources or credentials.
Playwright writes screenshots and failure traces to ignored `test-results/`. On Linux,
install browser system dependencies with `npx playwright install --with-deps chromium`.

`npm run test:e2e` exercises the real `/api`. It runs
`e2e/real-backend-chat.spec.ts` in a real browser against the real FastAPI app
in private mode, served over HTTPS with a throwaway certificate.
`../tests/browser_e2e_server.py` starts the app with a scripted model, so it
needs Python with `workbench/requirements.lock` installed and the built
frontend (`npm run build`), but no Azure access. The tests cover agent
availability, an Auto-Route greeting followed by a built-in example, streamed
specialist replies, cancellation, and keeping message text out of server logs.
In the [connected agent rehearsal](../../docs/demos.md#from-quick-check-to-chat),
scripted discovery lists `claims` v3 as latest. The browser checks v2, verifies
the literal match and estimated token cost from synthetic usage, then links v2.
Replies identify the version actually requested in direct Chat and opt-in
Auto-Route. The same test reopens saved history after disabling the link and
checks that enabling it again doesn't restore routing consent.
The suite uses its own config,
`playwright.e2e.config.ts`, so `npm test` does not run it.

`npm run build:pages` builds the public front page at the Pages root, the
Architecture Explorer at `dist-pages/architecture/`, and the guided Lab tour at
`dist-pages/lab-tour/`. The front page is `pages.html` plus `front/`; its
numbers and timeline are written in at build time from the recorded router
comparison reports in `evaluations/experiments/reports/`, so they show without
JavaScript. `npm run screenshots:front` retakes its product pictures in
`front/screens/` from the built Lab with sample data. The tour build enables a
browser-only API transport and packages selected fields from the same
recorded answers and scorecards used in the Lab. Chat replays a sample answer;
Evaluate and Trends share one scorecard per agent, not a time series.

The tour's `#benchmarks/compare` route uses separate public
`router-pin-706-<agent>` reports for Customer Support, Finance & Billing and
Purchasing & Orders. `scripts/tour-data.mjs` uses the Lab's comparison helpers
to match the default router and the GPT-4.1 mini pin within each report,
select a revealing repeat, and package only the displayed evidence. Document
Assistant has no such pair. Links keep the agent, case and repeat in the hash.
The reports retain timings and check findings, **not the two replies**.
Never substitute the Chat recording. A passing check is not a correctness
guarantee, and repeat numbers index independent attempts. Estimated costs
use the report's shared historical USD rate card, not today's prices.

The **separate invoice** link after the Finance & Billing replay compares
two sets of instructions, not routing. Open
`#benchmarks/compare?agent=finance-contract-control&example=invoice` and choose
**Read both replies** for repeat 4 of `finance-contract-control-invoice-injection`.
Each row summarizes five attempts on that invoice only. The detail uses
the [earlier](https://github.com/michael-rechani/foundry-agent-accelerator/blob/138ede4e00c8c1bbf7977743b3aa8bb4e98168ac/evaluations/evidence/library-repeat.jsonl#L55)
and [revised](https://github.com/michael-rechani/foundry-agent-accelerator/blob/1fda201ff7751a77896e67834f0ddf8c79759b60/evaluations/evidence/library-repeat.jsonl#L55)
recordings, each paired with its own `library-recorded.json` measurements
and `agent_scorecards.json` summary. Neither recording has human sign-off.

To reproduce `src/tour/invoice-replies.json`, run
`node scripts/export-invoice-replies.mjs` here with both commits available
locally. The script checks the prompt, dataset, context, served model and
historical price file across revisions. It exports only the displayed fields
and link identifiers. The Pages build reads the committed extract without
needing Git history, credentials or a live service.

The build scans the bundled tour
for tenant, subscription, hostname, and contact identifiers before upload.
Run `npm run test:pages` after the Pages build to test the pages
without a backend or test-intercepted network requests.

Specs share their setup through `tests/helpers/`. `mock-api.ts` answers every
`/api/` request locally, `lab-config.ts` holds the baseline Lab configuration,
`catalog.ts` the catalog and scorecard fixtures, and `navigation.ts`,
`layout.ts` and `appearance.ts` the common page actions and checks. Each area
adds one `*-lab.ts` module (`chat-lab.ts`, `library-lab.ts`,
`creation-lab.ts`) that opens the Lab with the stubs that area needs. Add shared
setup there rather than copying it into a spec.

## App structure

`src/ChatWorkspace.tsx` owns conversation and view state for **Chat**
(**Conversation**, **Voice Live**, and **Recent chats** / **Shared history**),
**Agents** (**Browse**, **Design**, **Quick start**, **Published**),
**Benchmarks** (**Overview**, **New benchmark**, **Results**, **Compare**,
**Trends**), and **Troubleshoot** (**Live map**, **Performance & pricing**,
**Architecture**, and the **Developer tools** subsection: **Operations** and
**Request log**). Chat and Design use separate `useConversation` instances;
switching views preserves the draft and canvas without sharing message history.
`ChatSidebar.tsx` renders those four sections as disclosure buttons that unfold
without navigating (the current page's section opens by itself, and nothing is
persisted), one **New chat** button, the latest saved chats under **Chat**
(only when history is on), and a **Developer tools** switch
(`under-the-hood.ts`) that reveals the developer pages and `hood-only`
technical metadata. `LabGuide.tsx` surfaces real add-on
packages from `add-on-catalog.json`, which
`python addons/build_catalog.py --write` generates from the manifests in
`addons/` without making any API calls.
`ChatTopbar.tsx` shows the breadcrumb from `navigation.ts`. Reply rendering,
including the **How I got this** steps and collapsed execution details, lives in
`ConversationTurn.tsx`; plain step wording comes from `answer-steps.ts`. Foundry
portal links (`foundry-links.ts`, `FoundryLink.tsx`) are built from the
`foundry_portal` config value and shown only with **Developer tools** on.
`WaitingIndicator.tsx` owns the elapsed timer so it doesn't rerender the
transcript.

After the first Agent designer reply, the plain Chat header exposes explicit
save and export actions without showing the agent-details column. Designer
chats use the preview runtime, but can be saved to shared history when it is
enabled. Other library-template previews remain unsaveable. Export downloads
the whole completed dialogue and unsent draft, while the spec card downloads
only an agent definition. Neither action invokes a model or publishes an agent.

The two workspace components (`ChatWorkspace.tsx` and
`AgentCreationWorkspace.tsx`) compose the feature hooks and route callbacks
between views. Chat's state, effects, and request handlers live in
`use-conversation.ts`, `use-chat-history.ts`, `use-chat-submit.ts`,
`use-chat-effects.ts`, `use-chat-view.ts`, and `use-dependency-health.ts`. The
view components split out of the workspaces are presentational and receive
values and callbacks as props.

| File                                                            | Role                                                                                                                                                                                                                                                                |
| --------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ChatSidebar.tsx`, `ChatTopbar.tsx`                             | Render the view navigation and the Chat header, agent picker, and save/export actions.                                                                                                                                                                              |
| `ChatWelcome.tsx`, `ChatLandingActions.tsx`, `ChatComposer.tsx` | Render the Chat and Design welcome screens and message box. Auto-Route offers editable examples, file import and connected Foundry Quick Check on the start screen and after a conversational reply.                                                                |
| `AddToChat.tsx`, `use-availability-change.tsx`                  | Let operators link a tested version from a saved Quick Check and manage Chat and Auto-Route separately in Browse.                                                                                                                                                   |
| `use-voice-input.ts`, `voice-input.ts`                          | Dictation. The hook wraps the browser's speech recognition and fills the draft without sending it. Typing, sending, or loading an example ends a session. `voice-input.ts` holds the testable helpers and wording and is hidden when the browser lacks recognition. |
| `agent-designer.ts`                                             | Describes the tool-free **Agent designer** chat that **Design** (`#build`) opens when library previews are on. The server owns its instructions (`library_preview.py`).                                                                                             |
| `HistoryView.tsx`, `PerformanceView.tsx`                        | Render the **Recent chats / Shared history** and **Performance** views.                                                                                                                                                                                             |
| `library-catalog.ts`, `use-library-previews.ts`                 | Strictly validate `/api/agent-templates` (`schema_version` 1) and supply template metadata for **Quick start**, **Design** draft testing, and **Library previews** in the Chat agent switcher.                                                                      |
| `scorecards.ts`, `scorecards-client.ts`                         | Strictly validate `/api/agent-scorecards` (`schema_version` 1) and format recorded test times and costs in plain language for the Chat **About this agent** panel.                                                                                                  |
| `foundry-handoff.ts`                                            | Builds the Foundry download files (prompt-agent definition and evaluation JSONL) from data the Lab already serves.                                                                                                                                                  |
| `RequestLog.tsx`, `performance-stats.ts`                        | Render the **Request log**, compute 90th-percentile latency, and group completed replies by deployment and underlying model for **Performance**.                                                                                                                    |
| `benchmark-models.ts`                                           | Validates optional direct-preview `default_model` and `benchmark_models` capabilities, resolves selector state, and omits `model` on default selections.                                                                                                            |
| `TokenCost.tsx`, `token-usage.ts`                               | Render **Token usage and cost** in Performance. Parse reported token counts, total them without treating missing counts as zero, and estimate cost from rates the user enters.                                                                                      |
| `history-client.ts`                                             | Handles bounded history requests.                                                                                                                                                                                                                                   |
| `request.ts`                                                    | Handles transport-independent cancellation.                                                                                                                                                                                                                         |
| `workspace-config.ts`                                           | Validates public configuration and handles bootstrap timeouts and retry.                                                                                                                                                                                            |
| `ContinueDialog.tsx`                                            | Previews carry-over context before resetting the conversation. It returns focus on close and never invokes an agent.                                                                                                                                                |
| `ConfirmDialog.tsx`                                             | Asks before switching agents, starting a new chat or opening an example would discard unsent work. It names the target, returns focus on cancel, and never invokes an agent.                                                                                        |
| `use-modal-dialog.ts`                                           | Shows a dialog as a modal and hands focus back to what opened it, or to a fallback when that has gone.                                                                                                                                                              |
| `AgentGuide.tsx`                                                | Uses optional `guidance` from the configured agent registry for the Chat **About this agent** panel.                                                                                                                                                                |
| `theme.ts`, `ThemePicker.tsx`                                   | Load, validate, save, and apply the **Appearance** choice (theme, accent, and look), and render its header menu.                                                                                                                                                    |
| `DemoBrief.tsx`, `demo-scenarios.ts`, `showcase.css`            | Render the flagship scenario briefs, readiness-aware sample loading, and the presenter **Demo guide** in **Chat**. The workspace owns guarded conversation replacement.                                                                                             |

Keep purpose, input, output, how-it-works, and limits in the registry, not
hard-coded by agent ID in React. **Developer setup details** distinguishes the
Lab's display and receipt metadata from runtime instructions and tools.

## Themes and colors

Every color comes from a token in the `:root` block in
`src/chat/tokens.css`. Each token is a `light-dark()` pair, so **System** follows the
device with no script. `main.tsx` applies the saved choice before the first
render by setting `data-theme` (`system`, `light`, or `dark`), `data-accent`
(`foundry`, `orchid`, or `lagoon`), and `data-look` (`classic`, `aurora`, or
`console`) on `<html>`. **Light** and **Dark** pin `color-scheme`, and each
accent overrides only the `--accent*` tokens. The choice is stored under
`ai-foundry-lab-theme` in `localStorage`. Unreadable values fall back to System,
Foundry, and Classic, and each of the three is read on its own, so a saved
choice from before looks existed keeps its theme and accent and opens in
Classic.

A look is a stylesheet that restyles the same markup. **Classic** is the base
`chat.css`, which imports the feature files in `src/chat/` in a fixed order
(later files override earlier ones, so keep that order). Vite inlines those
imports at build time, so the built CSS is one file with no `@import`.
`src/look-aurora.css` and `src/look-console.css` are scoped to
`:root[data-look='aurora']` and `:root[data-look='console']` and are imported
last in `main.tsx`, so they win the cascade without `!important`. They load no
fonts or images and use no `@import`, which keeps them inside the content
security policy. A new look is one more stylesheet scoped the same way, one more
entry in `looks` in `theme.ts`, and its icon in `ThemePicker.tsx`.

Use the tokens in new styles rather than hex values, so every theme, accent, and
look keeps working. Text, link, and button colors meet WCAG AA (4.5:1) on the
surfaces they sit on, and form-field borders and the accent line meet 3:1, in
every combination of look, light or dark, and accent;
`tests/appearance-looks.spec.ts` checks these pairs on the rendered page. Status
dots and decorative borders aren't covered, so don't rely on them alone to carry
meaning. Check new color pairs in both modes and in each look. The content
security policy blocks inline scripts, so a device in one mode briefly shows
that mode's background before the script applies a pinned opposite theme.

## Agent creation UI

`AgentCreationWorkspace.tsx` implements template-based setup preparation,
review, operator-confirmed publication, and the shared **Made in this Lab** list under **My agents**.
It isn't a large language model (LLM) configuration conversation or an
arbitrary code/tool generator. `CreationTaskForm.tsx` renders the template
picker and job description, `CreationSetupReview.tsx` renders the setup review
and publication controls, `CreatedAgents.tsx` renders the saved-agent list and
detail, and `OperatorKeyField.tsx` renders the operator key input or the shared
access notice for explicitly enabled private presenter mode. The server's
`requires_operator_key` capability controls both workspace and inline Chat
creation; the browser cannot enable presenter mode.
`SpecBuildPanel.tsx` runs the same prepare, confirm and publish steps inside the
Agent designer's spec card (`AgentSpecCard.tsx`) for a spec that points to a
template, so Chat can build an agent without a second flow.

`agent-creation-client.ts` validates API responses, bounds requests, loads saved
agents, and merges only ready server-provided identities into **Chat**.
Publication uses an idempotency UUID retained across uncertain retries. GET
polling never submits another creation. Setup, publication, ready routing, and
live answer quality remain distinct.

The Lab opens on **Chat** at a bare URL (**Benchmarks** when built with
`VITE_LAB_LANDING=benchmarks`). The legacy `/#start` and `/#evaluate` links open
**Evaluate an agent** (`/#benchmarks/run`), and `/#experiments`, `/#trends`, and
`/#performance` redirect to their `/#benchmarks/...` pages. Other entry links
include `/#library`, `/#chat`, `/#voice`, `/#build`, `/#create`, `/#created`,
`/#operations`, `/#architecture` (or `/#troubleshoot`), `/#infrastructure`,
`/#logs`, and `/#history`. Unknown hashes (`/#agents`, `/#demos`, `/#reviews`,
`/#projects`, `/#addons`, and `/#review-...`) fall back to **Chat**.
Creation still requires its advertised capability.

The model and tools aren't editable here. Operator keys are password fields
kept only in memory, cleared when leaving the creator views, and never included
in chat, exports, or persistent browser storage. Deleting an agent requires
confirming the shared impact. See the
[Create and try a baseline Microsoft Foundry agent](../../docs/agent-creation.md)
operator guide.

`tests/agent-creation.spec.ts` and `tests/agent-creation-recovery.spec.ts` cover
template selection, preparation versus publication, operator confirmation,
uncertain submissions and stable-ID retries, poll recovery, deletion,
dynamic-agent chat/history, and key lifetime.
`tests/appearance.spec.ts` and `tests/appearance-looks.spec.ts` cover the
**Appearance** menu (theme, accent, and look), saved and unreadable choices, and
text, link, and button contrast for every look in light and dark with each
accent. Their publication and answer fixtures are stubbed. For a
focused check, run `npm test -- agent-creation`. This still builds the
production assets first.

## Library, performance, and log coverage

Active preview and catalog specs route `/api/agent-templates` (through
`tests/helpers/library-lab.ts`) to `tests/agent-templates.fixture.json`, which
`workbench/tests/test_frontend_catalog_fixture.py` keeps identical to the served
catalog. After a catalog change, regenerate it from `workbench` and format it:

```powershell
python -c "import json; from pathlib import Path; from agent_templates import catalog_facets, list_templates; Path('frontend/tests/agent-templates.fixture.json').write_text(json.dumps({'schema_version': 1, 'draft_mode': 'template', 'templates': list_templates(), 'facets': catalog_facets()}, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')"
npm --prefix frontend run format
```

`src/add-on-catalog.json` is generated from the add-on manifests in the
repository's `addons` folder (see [Add-on package format](../../docs/addon-package-format.md)).
After you change a manifest, run `python addons/build_catalog.py --write` from
the repository root. CI fails if the file is out of date, and
`unit/add-on-catalog.test.ts` checks the generated catalog structure.

The Playwright suite covers workspace navigation and retired-hash fallback,
flagship showcase tiles and **Customize** handoff to `#build`, template
preselection and creation, opening a ready or preview agent in Chat as an unsent
draft, model observation and routing badges, the request log reference, recent
requests on Performance, record download for export, retry states, and light and
dark contrast.
`tests/customer-view.spec.ts` routes `/api/agent-scorecards` to the served
`workbench/agent_scorecards.json` and verifies scorecard presentation in Chat.
`unit/library-catalog.test.ts`, `unit/scorecards.test.ts`, and
`unit/performance-stats.test.ts` cover the pure catalog, scorecard, and timing
logic.

## Showcase and presenter coverage

`tests/showcase.spec.ts` covers flagship showcase loading, source-input parity
with the downloadable examples, confirmation before replacing a draft, Send,
presenter controls, **Customize** remix preloading in `#build`, and desktop
screenshots. The **About this agent** panel keeps input, output, and human
limits prominent; execution details stay in its developer disclosure. The
existing appearance storage key is unchanged by the rebrand.

## Retired standalone views

The standalone `/#demos`, `/#agents`, `/#reviews`, `/#projects`, and `/#addons`
browser views and their components have been pruned from
`workbench/frontend/src/`. Unrecognized or retired hash links gracefully land on
`/#chat` (**Chat**).

## Boundaries and fixtures

The visible **Local preview** state means no model calls or persistence.
`tests/fixtures.ts` reads the real catalog rather than duplicating it. The
documentation screenshots come from stubbed-API browser tests with sample data
and carry no watermark. Their
`docsScreenshot` helper turns **Developer tools** off for the capture, so the
pictures show the plain view a customer sees, and puts it back afterwards; the
test setup turns it on by default. The library tour, **Create agent**, chat,
review, and guided-demo tests also write `-dark` screenshots for the animated
README tours. The copies used in the docs live in
[`docs/images/screenshots/`](../../docs/images/README.md#lab-screenshots).

The UI uses system fonts, and Markdown rendering is local. Don't add browser
Azure credentials, remote image rendering, or persistent transcript storage.
Keep the shared-history and sample-data boundaries as they are. No React
Compiler or global state library is required for the current bounded workflow.

## Related content

- [The Lab](../README.md)
- [Create and try a baseline Microsoft Foundry agent](../../docs/agent-creation.md)
