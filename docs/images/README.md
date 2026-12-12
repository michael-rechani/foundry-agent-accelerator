# Architecture artwork

[Home](../../README.md) / [Docs](../README.md) / Architecture artwork

Rebuild steps for the architecture diagrams, Lab screenshots, and README tour
live here. The templates, generated SVGs, and Azure icons belong together, so
update them together and keep the images readable at README width.

## At a glance

| Artwork type | Source of truth | Rebuild command |
| --- | --- | --- |
| Diagrams | `.template.svg` files such as `azure-architecture.template.svg` | `./docs/images/build-architecture.ps1` |
| Azure service icons | Unmodified SVG files in `azure-icons/` | Copied unchanged from the official Azure Architecture Center icon set. |
| README headline | `readme-header.template.svg` | `./docs/images/build-architecture.ps1 -Name readme-header` generates the light and dark banners. |
| Lab screenshots | Playwright tests in `workbench/frontend/tests/` | `npm test -- --project=desktop` in `workbench/frontend/`, then `./docs/images/refresh-screenshots.ps1` from the repo root |
| README and scenario tours | Screenshots in `screenshots/` | `./docs/images/build-tour.ps1`, then `./docs/images/build-tour.ps1 -Tour scenarios` |
| GitHub social preview card (`social-preview.png`, 1280 x 640) | `screenshots/lab-live-canvas-dark.png` | `python docs/images/build-social-preview.py`, then upload it under **Settings > General > Social preview**. GitHub has no API for that upload. |

## Diagrams

Each diagram answers one question, so no single picture has to show every
component:

| Diagram | What it shows | Where it appears | Source |
| --- | --- | --- | --- |
| [Agent release journey](agent-release-journey.svg) | The private foundation and agent releases as two connected workflows, their configuration handoff, and the decisions people approve. | [Showcase](../showcase.md) | [Template](agent-release-journey.template.svg) |
| [Azure architecture](azure-architecture.svg) | One-page network map: primary Front Door Premium (WAF + opt-in Entra ID) → Private Link → internal Container Apps Lab → Foundry Agent Service (`model-router` default) → private data endpoints in six numbered request steps, plus the primary private CI runner deploy path (no Bastion required) and optional, off-by-default Bastion + Jumpbox fallback. | [README](../../README.md#what-runs-in-azure) | [Template](azure-architecture.template.svg) |
| [How people reach the Lab](lab-access-paths.svg) | Three ingress patterns. The management subnet allow rule is configured by default, while Bastion and the jumpbox are optional and off by default. Also shows the internal Application Gateway design and optional Front Door path, noting shared-by-default access and opt-in Microsoft Entra ID sign-in. No addresses. | [Application ingress guide](../ingress-access.md), [architecture guide](../architecture.md#components-at-a-glance) | [Template](lab-access-paths.template.svg) |
| [Agent collaboration](agent-collaboration.svg) | Compares the Lab's two routing modes: streamlined Auto-Route direct specialist dispatch (Container Apps ~100-token triage → direct specialist over SSE) and Coordinator mode (multi-specialist tool delegation, receipts, and human verification). | [README](../../README.md#agents-working-together), [architecture guide](../architecture.md#agent-collaboration) | [Template](agent-collaboration.template.svg) |
| [Orchestration pattern](orchestration-pattern.svg) | Compares both Lab Coordinator mode and streamlined Auto-Route (direct specialist) against the five patterns in Microsoft's agent orchestration guide (handoff is the closest match). | [Architecture guide](../architecture.md#orchestration-pattern) | [Template](orchestration-pattern.template.svg) |
| [How the Lab handles a request](foundry-overview.svg) | The Lab's request path, the records it saves, and optional Azure API Management (APIM) outside the default flow. | [Architecture guide](../architecture.md#implementation-overview) | [Template](foundry-overview.template.svg) |
| [Lab components](lab-components.svg) | What runs in the browser, the Lab's internal container app, Microsoft Foundry, and the data store, and how they connect. | [Architecture guide](../architecture.md#component-interactions) | [Template](lab-components.template.svg) |
| [Chat request flow](lab-request-flow.svg) | One chat request in sequence with live SSE streaming (`POST /api/reviews`, `X-Accel-Buffering: no`, keepalives, JSON fallback), showing Path A (explicit agent / Auto-Route ~100-token intent triage → direct specialist) and Path B (Coordinator mode), plus explicit Cosmos DB history saves. | [Architecture guide](../architecture.md#chat-and-delegation) | [Template](lab-request-flow.template.svg) |
| [Review lifecycle](review-lifecycle.svg) | What a document review saves before it runs, how results are checked, and how clarification resumes. | [Review workflow](../review-workflow.md#execution-and-persistence) | [Template](review-lifecycle.template.svg) |
| [Testing a draft](agent-design-loop.svg) | The test, read, revise and re-run loop on the Agent designer's spec card: which steps call a model, which are your decisions, what a revision can't change, and the measured token costs. | [Agent creation](../agent-creation.md#test-a-draft-before-you-create-it) | [Template](agent-design-loop.template.svg) |
| [Operations](foundry-operations.svg) | Independent telemetry, image-publishing, and state paths, plus secret ownership. | [Architecture guide](../architecture.md#operations) | [Template](foundry-operations.template.svg) |
| [Terraform deployment](foundry-deployment.svg) | Which Terraform root owns what, what must exist first, and the separate release workflows. | [Extension guide](../architecture-assessment.md#terraform-first-deployment) | [Template](foundry-deployment.template.svg) |

Edit a template, then rebuild every diagram, or only the ones you changed:

```powershell
./docs/images/build-architecture.ps1
./docs/images/build-architecture.ps1 -Name agent-collaboration
```

The build picks up every `*.template.svg` file in this folder. It writes a
light `<name>.svg` and a dark `<name>-dark.svg` from each template (see
[Dark variants](#dark-variants)) and inlines each referenced icon as nested
`<svg>` markup, with its shapes and colors unchanged. Each copy gets its own ID
prefix so repeated icons can't share gradients, and icon `<title>` text is
dropped. The generated SVGs are self-contained, with no external asset or
network dependency, so don't edit them by hand. Commit each template with both
of its outputs.

Don't embed icons or other artwork as `data:` images. GitHub serves SVG files
with `Content-Security-Policy: default-src 'none'`, so when a reader clicks a
diagram to open it on its own, the browser blocks every nested image and shows
a broken-image placeholder. Inline shapes aren't affected. Icons in templates
must use `<image href="azure-icons/<name>.svg" x="…" y="…" width="…" height="…"/>`.
The build fails if it can't inline one.

The **docs** check in the Validate workflow reruns the build and fails if any
committed SVG differs from its template's output. It also checks every relative
link, image path, and heading anchor in the repository's Markdown. Run the same
link check locally before you push:

```powershell
python .github/scripts/check_markdown_links.py
```

These are logical diagrams, not a resource inventory. No diagram draws
subnets, and boxes don't place managed services inside virtual networks
unless the diagram says so.

## Diagram style

All twelve diagrams follow the same rules, so the set reads as one family. They
borrow the layered layout of the
[Azure Architecture Center](https://learn.microsoft.com/azure/architecture/browse/)
reference diagrams, simplified for a workshop audience: official icons,
restrained color, generous spacing, and labeled flows.

- **Canvas:** 1600 pixels wide, so every diagram scales by the same amount at
  README width. The height fits the content.
- **Header:** a 34 px title and a 21 px subtitle that states the main idea.
  When a diagram has numbered steps, the subtitle says what they follow.
- **Type:** 20 px semibold names; 18 px details, captions, and arrow labels;
  17 px monospace for paths, endpoints, and tool names; 18 px uppercase labels
  for boundaries. Don't go smaller. Add height or cut words instead.
- **Boundaries and panels:**
  - Dashed outlines group things that share a scope, such as the subscription,
    a phase, or the roots that read platform resources.
  - Blue panels hold Azure services and networks.
  - Green panels hold data.
  - Gray panels hold people, the browser, and tooling.
  - Warm dashed cards mark optional resources.
  - Yellow boxes hold caveats.
- **Cards:** white with a thin border. A 2 px blue border marks the focal item.
  Microsoft services carry their official icon and product name. Custom agents
  and custom code use plain cards, sometimes with a monospace name. Name
  third-party tools such as Terraform and Docker in text; don't use their logos.
- **Arrows:** solid blue for requests, solid green for results, dashed green
  for data reads and writes, and plain gray for connections with no direction,
  such as a private endpoint and its service. Arrows don't cross, and their
  labels sit clear of borders.
- **Numbered badges:** blue circles on requests and green circles on data
  steps, numbered in the order of one story. The steps beside the diagram and
  the SVG description use the same numbers.
- **Legend:** a bottom row repeats, in words, only the cues that diagram uses,
  with one short caveat on the right.
- **Color:** only the colors in the [dark-variant map](#dark-variants). No
  gradients, shadows, transparency, or animation.
- **Accessibility:** the `<title>` names the diagram and the `<desc>` describes
  every box, path, and step in prose. Labels, not color alone, carry meaning.

### Keep each diagram accurate

The Azure architecture view is the one-picture network map. Only what's
deployed into a virtual network sits inside one: the primary **private CI
runner** (plus optional, off-by-default Azure Bastion and Jumpbox fallback) in
the peered management network, and in the workload network the Lab's internal
Container Apps environment, the agent network delegated to Foundry, and one
private endpoint for each service. Foundry, data services, and shared services
sit outside the networks, each linked to its private endpoint. Badges 1 to 6
follow the primary user request path (Front Door Premium WAF + opt-in Entra ID
→ Private Link → Container Apps Lab → Foundry Agent Service Responses API over
HTTPS with managed identity and live SSE → Foundry Models `model-router`
default → delegated agent network to private data endpoints, plus Lab → Cosmos
DB) and match the steps in the root README. Show the primary private CI runner
deploy path (GitHub Actions → private CI runner → Terraform / private ACR /
Foundry deploys across private endpoints, no Bastion required) separately from
the optional, off-by-default Bastion + Jumpbox fallback. Inside Foundry Agent
Service, show the managed agent runtime separately from the model deployment
used for inference. Don't draw what Terraform doesn't create, such as network
security groups or a firewall. Don't add paths the view omits on purpose, such
as Lab logs, which reach Azure Monitor through diagnostic settings rather
than its private endpoint. Model names are examples, and deployments are
configurable. Keep optional API Management out of this view, and don't draw
subnets. Don't print network addresses or CIDR ranges in any diagram or guide.

The collaboration view compares the Lab's two routing modes: the top band shows
streamlined **Direct Specialist / Auto-Route** (Container Apps Triage Router
reading a ~100-token prompt excerpt and dispatching full evidence directly to
the selected specialist over live SSE, cutting one full LLM round-trip), and
the bottom band shows **Coordinator mode** (four numbered steps matching the
root README and architecture guide, where steps 2 and 3 are stages of one
Coordinator agent calling focused flagship specialists such as
`support_escalation` or `finance_control` as tools). Keep generic architectural
labels clean while preserving the specialist contract names, clarification and
failure behavior, and the human-review boundary.

The orchestration-pattern view compares both Lab routing modes against the five
patterns in Microsoft's
[AI agent orchestration patterns](https://learn.microsoft.com/azure/architecture/ai-ml/guide/ai-agent-design-patterns)
guide. Keep its 3-way comparison precise: **Handoff in the guide** transfers
control agent to agent; **Lab Coordinator mode** keeps control with the
coordinator by calling specialists as tools (for multi-specialist synthesis or
explicit handoff); and **Lab Auto-Route (direct specialist)** runs a
Container Apps Triage Router on ~100 tokens to dispatch directly to one
specialist, saving one full LLM round-trip and avoiding re-sending large
attachments. It uses plain shapes rather than icons, because the patterns are
concepts, not products. Gray arrows show generic pattern flow and dashed gray
arrows show routes not taken. The blue request and green result arrows belong
to the Lab's routing modes. Each pattern also has a text status, so color isn't
the only signal. The schematics are redrawn, not copied, so keep the CC BY 4.0
attribution in the diagram, its description, and the architecture guide caption.

The Lab request view separates agent calls from record saves. Chat is saved
only when someone asks; review drafts and results are saved by the server.
Neither is an automatic transcript save. Keep optional APIM outside the default
flow.

The component map and the chat request flow show the Lab's own code as plain
cards: the FastAPI request boundary, its routes, and `FoundryGateway`. The
platform's Storage, Cosmos DB, and Azure AI Search backing services are distinct
from the Lab's application records. In the chat request flow, depict live SSE
streaming on `POST /api/reviews` (`Accept: text/event-stream`,
`X-Accel-Buffering: no`, `start` / `status` / `delta` / `done` events, 15s
keepalives, JSON fallback), both **Path A** (explicit agent / Auto-Route
~100-token triage → direct specialist dispatch) and **Path B** (Coordinator
mode), and the separate explicit user save to Cosmos DB history (shared by
default or per-user with opt-in Entra sign-in), keeping admission limits
aligned with `workbench/app.py`.

The review lifecycle shows that a review is saved before it runs, that results
must pass fail-closed checks before the final write, and how clarification
resumes a run. Keep its endpoints, status codes, and steps aligned with
`workbench/review_runs.py` and the [review workflow](../review-workflow.md).

The operations lanes are independent paths, not sequential tasks or network
boundaries. Optional agent traces come from Foundry, not the Lab. Preserve the
existing-backend requirement and the distinction between Entra authentication
and a specific managed identity.

The deployment view shows ownership, not another runtime flow. The Lab,
Bastion, and agent monitoring roots reference platform resources; none of them
takes ownership of the platform state. Build artifacts and agent versions remain
release-workflow outputs. Keep optional alert delivery distinct from
agent-triggered email, and don't depict an enterprise landing zone or gateway
as deployed by default.

## Azure icons in architecture diagrams

The README headline pairs the official Foundry service icon with the
**Microsoft Foundry** name as its caption. It names the service the sample
builds on. It isn't a logo for the Accelerator, so keep the icon unchanged and
keep the caption. Keep **Foundry Agent Accelerator** on one line in the
400px-wide README banner. Edit `readme-header.template.svg` and rebuild its two
self-contained variants with the command above.

The diagrams use unmodified Microsoft Azure service icons from the
official [Azure Architecture Center icon set](https://learn.microsoft.com/azure/architecture/icons/),
release V24. The selected SVGs in `azure-icons/` are copied unchanged from
[Microsoft's distribution](https://arch-center.azureedge.net/icons/Azure_Public_Service_Icons_V24.zip),
which Microsoft updates in place. They match its July 2026 update. When you add
an icon, copy it from the current download under a short lowercase name, such
as `private-endpoints.svg`, and delete icons that no template references.

Microsoft permits these icons in architectural diagrams, training materials, and
documentation, and reserves other rights. Don't crop, recolor, distort, rotate,
or repurpose product icons to represent custom applications. Product names
accompany their icons. Custom review agents use plain labeled cards inside the
Foundry Agent Service boundary. Don't use the Azure logo as a service icon.

## Dark variants

GitHub shows the `-dark` diagrams to readers who use a dark theme.
Both variants come from the same template, so don't edit either SVG by hand.
Edit the template, rebuild, and commit the template and both outputs together.

The build swaps colors in the template markup before it inlines the icons, so
the icons are identical in both variants. The `<title>` and `<desc>` text
is never changed. `$darkPalette` in `build-architecture.ps1` is the single
light-to-dark color map. The build fails if a template uses a hex color that
the map doesn't cover, so add each new color to the map before you use it.
Colors match as whole tokens, ignoring case. `#fff` and `#ffffff` are separate
entries.

White has two roles. A white rectangle with no border, `stroke="none"`, or a
dashed border is part of the canvas: the background, label masks, and grouping
boundaries such as the Azure subscription. Other white fills are cards, which
use a raised surface so they stand out from the dark canvas.

| Role | Light | Dark |
| --- | --- | --- |
| Canvas, label masks, dashed boundaries | `#fff` | `#0d1117` |
| Cards | `#fff` | `#1f252e` |
| Subtle panels | `#f5f7fa` | `#161b22` |
| Blue-tinted panels | `#f3f8fc` | `#0f2438` |
| Green-tinted panels | `#edf7f4` | `#0e2723` |
| Warm-tinted panels | `#fffaf0` | `#2a2313` |
| Yellow notes | `#fff4ce` | `#3b300d` |
| Primary text | `#242424` | `#e6edf3` |
| Secondary text and bullets | `#4d5b69` | `#a9b4c0` |
| Tool names | `#334e68` | `#b8c9da` |
| Request arrows and accent borders | `#0078d4` | `#4aa8ff` |
| Result arrows and green borders | `#00786a` | `#3cc3ae` |
| Blue panel borders | `#8abce0` | `#4278a6` |
| Card and boundary borders | `#8da6bb` | `#6b7c8e` |
| Panel borders | `#aebdcb` | `#637484` |
| Subtle panel borders | `#cdd9e2` | `#5d6d7e` |
| Warm panel borders | `#b59e59` | `#a08845` |

Keep text at a WCAG contrast ratio of at least 4.5:1, and arrows and borders at
least 3:1, against every background they sit on. Update this table when you
change the map.

Icons stay unmodified in both variants. The current icons remain visible on the
dark surfaces, so the dark variants add no backing tiles. If a new icon becomes
hard to see, add a neutral light rounded tile behind every icon in that dark
diagram through the build, and don't recolor the icon.

Documentation shows the dark variants only. Embed a diagram or screenshot with
a plain `<img>` that points at the `-dark` file. Paths are relative to the
Markdown file. Keep the alt text on the `<img>`, and leave a blank line before
and after the block so the surrounding Markdown still renders:

```html
<img alt="Default agent collaboration: ..." src="docs/images/agent-collaboration-dark.svg">
```

Every diagram and screenshot embed uses this pattern, and the full-size links
point to the dark file too. The light `<name>.svg` diagrams are still generated
and committed from their templates, so a light-theme diagram embed can come back
without rework; committed screenshots keep only the dark variants used in docs
(plus `lab-voice-live.png` for the light-mode `<picture>` fallback in
`README.md`). Only the template link points to the template.

## Lab screenshots

The screenshots in `screenshots/` come from the Lab's browser tests. The tests
replace the backend with mocked API responses that return sample data. The
pictures carry no watermark.

The tests take them in the customer view, with **Developer tools** off, which is
the plain view a customer sees. The `docsScreenshot` helper in
`workbench/frontend/tests/fixtures.ts` turns that switch off for the capture and
puts it back afterwards, so every test still runs with it on.

The same helper switches the page to the **Aurora** look for the capture, so
every screenshot shows the Aurora look while the tests
themselves keep running in the default look. Aurora keeps its contrast in both
light and dark mode. To capture another look, change the `data-look` value in
`docsScreenshot`.

| Screenshot | Shows | Test output | Used in |
| --- | --- | --- | --- |
| [lab-architecture-flow-dark.png](screenshots/lab-architecture-flow-dark.png) | The focused 9-node **Live Troubleshooting Map** (`/#architecture`) in **Developer tools** > **Diagnostics** > **Troubleshoot**: live backend health probe bar (`Front Door`, `Lab Container`, `MCP Tool Plane`, `Foundry & Models`, `History (Cosmos)`) with **Run live check**, 4-zone live runtime path (`Edge`, `Lab App & MCP`, `Microsoft Foundry`, `Private Data & Knowledge`), **Recent requests (this tab)** live trace summary, and **Component inspector** (the standalone GitHub Pages reference explorer retains the full 19-node topology, Management VNet/Bastion toggle, and 7 scripted scenarios) | `architecture-flow-dark.png` | [README tour](#readme-tour), [architecture guide](../architecture.md) |
| [lab-live-canvas-dark.png](screenshots/lab-live-canvas-dark.png) | The **Split-Pane Live Agent Canvas** docked beside **Build your own** > **Design in plain English**: imported `.agent-bundle.zip`, `Imported` / `v1` / `v2` revision history, **Blueprint** / **Changes** field/line diff tabs, and **Download for Foundry** export actions | `live-canvas-dark.png` | [README tour](#readme-tour), [README](../../README.md#take-a-tour) |
| [lab-auto-route-dark.png](screenshots/lab-auto-route-dark.png) | Streamlined **Auto-Route** in **Try an agent** > **Chat** with folded turn activity and the monochrome session meter: direct specialist dispatch on Turn 1 and automatic handoff with follow-up chips on Turn 2 | `auto-route-dark.png` | [README tour](#readme-tour), [README](../../README.md#take-a-tour) |
| [lab-voice-live.png](screenshots/lab-voice-live.png) / [dark](screenshots/lab-voice-live-dark.png) | **Foundry Voice Live Studio** (`/#voice`) in **Try an agent** > **Voice Live**: agent switcher, live speech transcript, **Live checks** verified tool-call receipts, audio/barge-in controls, and copyable `UNSENT DRAFT — Human confirmation required` handoff card | `voice-live.png` / `voice-live-dark.png` | [README tour](#readme-tour), [README](../../README.md#foundry-voice-live-studio) |
| [lab-library-dark.png](screenshots/lab-library-dark.png) | **Try an agent** > **Agent library**: the filter bar, **What can I create?** / **Match by job description** actions, and the four flagship agent cards | `library-browse-dark.png` | [README tour](#readme-tour) |
| [lab-test-results-dark.png](screenshots/lab-test-results-dark.png) | The **Test results** tab of **Document Assistant**: answers passed, recorded test time, model cost per answer, and **Pending sign-off** | `library-test-results-dark.png` | [README tour](#readme-tour) |
| [lab-chat-start-dark.png](screenshots/lab-chat-start-dark.png) | The **Try Microsoft Foundry agents** welcome view in **Try an agent** > **Chat** with a selected agent card, composer, and example prompt chips in dark mode | `demo-starters-dark.png` | [demo guide](../demos.md#a-short-demonstration) |
| [lab-take-to-foundry-dark.png](screenshots/lab-take-to-foundry-dark.png) | The **Take it to Foundry** tab: the agent-definition and test-request downloads, and the steps for setting it up in your own project | `library-take-to-foundry-dark.png` | [README tour](#readme-tour) |
| [lab-addons-dark.png](screenshots/lab-addons-dark.png) | The **Add-ons** tab: the preview-only notice, the rules every add-on follows, and cards grouped by job (such as **Find answers**), each marked **Lets an agent do more** or **Supports the agent** | `library-addons-dark.png` | [Add-on package format](../addon-package-format.md) |
| [lab-create-agent-dark.png](screenshots/lab-create-agent-dark.png) | **Build your own** > **Start from a template** (**Create from a template**) in dark mode with one flagship template selected | `library-create-agent-dark.png` | [README](../../README.md#take-a-tour), [agent creation](../agent-creation.md#what-a-participant-can-do) |
| [lab-document-review-dark.png](screenshots/lab-document-review-dark.png) | A **Document reviews** record with a gap, a supported item, and its quoted source in dark mode | `review-findings-dark.png` | [Review workflow](../review-workflow.md#workflow) |
| [lab-review-privacy-dark.png](screenshots/lab-review-privacy-dark.png) | The new-review form with sample text, scrolled to its shared-data and retention notice before **Create shared review** | `review-privacy-dark.png` | [Review workflow](../review-workflow.md#workflow) |
| [lab-demo-support-escalation-dark.png](screenshots/lab-demo-support-escalation-dark.png) | **Customer Support** story in **Guided demos** | `demo-support-escalation-dark.png` | Scenario tour, [showcase](../showcase.md) |
| [lab-demo-finance-control-dark.png](screenshots/lab-demo-finance-control-dark.png) | **Finance & Billing** story with verified exception findings | `demo-finance-control-dark.png` | Scenario tour, [showcase](../showcase.md) |
| [lab-demo-form-extraction-dark.png](screenshots/lab-demo-form-extraction-dark.png) | **Document Assistant** story covering grounded policy Q&A and structured extraction | `demo-form-extraction-dark.png` | Scenario tour, [showcase](../showcase.md) |
| [lab-demo-purchasing-orders-dark.png](screenshots/lab-demo-purchasing-orders-dark.png) | **Purchasing & Orders** story preserving quote math, split-order blocks, and human decisions | `demo-purchasing-orders-dark.png` | Scenario tour, [showcase](../showcase.md) |
| [lab-design-loop-test-dark.png](screenshots/lab-design-loop-test-dark.png) | The **Test this draft** panel after a run: one case that did not pass, with its answer open, one that did, and **Propose a revision (1 call)** | `design-loop-test-dark.png` | [Agent creation](../agent-creation.md#test-a-draft-before-you-create-it) |
| [lab-design-loop-revision-dark.png](screenshots/lab-design-loop-revision-dark.png) | A proposed revision: its reason, the line diff of the task instructions, and **Accept revision** and **Discard** | `design-loop-revision-dark.png` | [Agent creation](../agent-creation.md#test-a-draft-before-you-create-it) |
| [lab-design-loop-review-dark.png](screenshots/lab-design-loop-review-dark.png) | The **Build your own** > **Start from a template** review step after **Start from**: the task instructions accepted while testing, with the note that says so and **Use the prepared text instead** | `design-loop-review-dark.png` | [README tour](#readme-tour), [Agent creation](../agent-creation.md#test-a-draft-before-you-create-it) |

The three test-loop pictures come from `design-loop-docs.spec.ts`, which uses
fictional text and mocked routes, so no model is called. The behavior itself is
checked in `design-loop.spec.ts`.

To refresh them, run the desktop browser tests, then the asset refresh script:

```powershell
cd workbench/frontend
npm ci
npx playwright install chromium
npm test -- --project=desktop
cd ../..
./docs/images/refresh-screenshots.ps1
```

The tests write 1440 x 1000 PNGs under `test-results/`, which Git ignores.
The refresh script requires exactly one desktop result per selected source and
validates every selected PNG before replacing documentation images. By default
it refreshes all twenty committed images. For a focused UI change, run the relevant
desktop tests and refresh just the affected files:

```powershell
./docs/images/refresh-screenshots.ps1 -Names lab-library-dark.png,lab-test-results-dark.png
```

Use `-TestResultsDirectory` for an isolated test copy. The script rebuilds both
tours from the selected new frames plus unchanged committed frames; unchanged
scenario artwork should stay byte-identical. Don't crop the screenshots or
substitute narrower ones. The review findings images remain separate from
the pre-save form so the walkthrough still shows both stages.

## README tour

The root README opens with [lab-tour-dark.svg](lab-tour-dark.svg). Only the
dark tour is generated and committed.
The tour crossfades between eight Lab screenshots, about 3.5 seconds each,
and loops:

| Step | Dark frame |
| --- | --- |
| 1 · Live agent canvas | `lab-live-canvas-dark.png` |
| 2 · Auto-route chat | `lab-auto-route-dark.png` |
| 3 · Voice Live Studio | `lab-voice-live-dark.png` |
| 4 · Browse agents | `lab-library-dark.png` |
| 5 · Test results | `lab-test-results-dark.png` |
| 6 · Test a draft | `lab-design-loop-review-dark.png` |
| 7 · Take it to Foundry | `lab-take-to-foundry-dark.png` |
| 8 · Architecture explorer | `lab-architecture-flow-dark.png` |

[scenario-tour-dark.svg](scenario-tour-dark.svg)
uses the four cross-industry flagship demo screenshots (Customer Support,
Finance & Billing, Document Assistant, and Purchasing & Orders) as separate
customer stories. The root README links to it
from its story table rather than embedding it, so its opening screen stays a
single tour. Both tours share the same accessible frame and reduced-motion
behavior.

A minimal window bar above the frames names the current step and shows a
progress bar, so nothing covers the screenshots. The SVGs
are generated, so don't edit them by hand. The frames are copies of the
screenshots, so after you refresh any tour frame, rebuild both tours and commit
the screenshots and SVGs together:

```powershell
./docs/images/build-tour.ps1
./docs/images/build-tour.ps1 -Tour scenarios
```

The build embeds each PNG unchanged as base64 data and animates with CSS only.
The SVGs have no scripts or external references, because GitHub shows README
SVGs as images. The build fails if a screenshot is missing or isn't 1440 x 1000
desktop test output, and reruns give byte-identical files. Keep each SVG compact
(currently about 2.5 MB for the 8-frame tour and 1.2 MB for the 4-scenario tour
with lossless 1440 x 1000 PNGs, or smaller after indexed PNG optimization), and
don't recompress the frames as JPEG, which blurs UI text.

For readers who turn on reduced motion in their operating system, the SVGs'
`prefers-reduced-motion: reduce` rules stop every animation and show only the
first frame, **Live agent canvas** (or the **Customer Support** story
in the scenario tour), with its step label. The README alt text describes the
full sequence.

## Visual review checklist

- Check each image at README width.
- Check every diagram in both GitHub themes. Render the light and `-dark` SVGs
  and confirm that text, arrows, notes, icons, and card edges stay visible in
  each.
- Confirm that each diagram follows the [diagram style](#diagram-style): gaps
  wide enough for arrow labels, no crossings, labels clear of borders, and
  numbered badges that match the steps in the surrounding page.
- Refresh affected `-dark` screenshots (plus `lab-voice-live.png` when Voice Live
  changes) via `./docs/images/refresh-screenshots.ps1`.
- After you refresh any tour screenshot, rebuild the tour with
  `./docs/images/build-tour.ps1`, then check a paused frame, a mid-fade state,
  and the reduced-motion first frame.
- Keep labels short and avoid crossing text with connectors.
- Don't reduce type to fit more detail.
- Use labels and callouts, not color alone, to explain requests, results,
  persistence paths, optional paths, and execution boundaries.

## Related content

- [Architecture](../architecture.md)
- [Docs](../README.md)
- [Home](../../README.md)
