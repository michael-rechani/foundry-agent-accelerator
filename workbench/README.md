# The Lab

[Home](../README.md) / The Lab

The Lab is the private browser app in `workbench/`, titled **Foundry Agent
Lab**. Use it to try the prebuilt agents, prepare agents from templates,
publish hosted agents when an operator enables creation, and save document
reviews. It's a React and TypeScript UI on a FastAPI backend, with shared Azure
Cosmos DB storage.

- **Run it on your machine:** see [Local development](#local-development).
- **Run it in Azure:** follow the [deployment runbook](../docs/lab-deployment.md).
- **Need detail?** See the [reference pages](#reference-pages).

## At a glance

| Area | What to know |
| --- | --- |
| Try an agent | **Chat** (`/#chat`) runs four cross-sector specialists (**Customer Support**, **Finance & Billing**, **Document Assistant**, **Purchasing & Orders**) plus **Auto-route** over live Server-Sent Events (`POST /api/reviews`) with JSON fallback. **Voice Live** (`/#voice`) delivers 24 kHz PCM16 speech-to-speech over `WS /api/voice/session` (or simulated calls) for **Customer Support** and **Purchasing & Orders**, with barge-in, verified tool receipts, and `UNSENT DRAFT` handoff cards. |
| Build your own | **Design in plain English** pairs the **Agent designer** with the **Live Agent Canvas** (revisions `Imported`, `v1`, `v2`, …, field/line diffs, draft testing, and drag-and-drop `.agent-bundle.zip` / `.foundry-agent.json` import & remix). **Start from a template** (`/#library`) browses flagship templates, local word matching, 5×5 **Test results** scorecards, and **Guided demos** (`/#demos`). **Published agents** (`/#create`) publishes template-based `lab-demo-...` Foundry agents after operator authorization and cost confirmation. |
| Auto-route | When at least two standalone specialists are visible, **Auto-route** (`agent_id: "auto"`) inspects a short leading excerpt to dispatch straight to the matching specialist without a coordinator hop, falling back to the coordinator for ambiguous or multi-specialist requests. Optional triage deployment via `model_router_triage_deployment` / `WORKBENCH_TRIAGE_MODEL`. |
| Diagnostics & Developer tools | Toggle **Developer tools** in the sidebar for **Overview**, **Architecture** (`/#architecture`, also standalone on [GitHub Pages](https://michael-rechani.github.io/foundry-agent-accelerator/)), **Performance & pricing**, **Request log**, **Projects** (browser-local briefs), and **Add-ons** (preview cards; **Knowledge search** shows **Sample pilot**). |
| Data & access | Use fictional data only; no live customer-system writes. Shared private Lab by default (`entra_auth_enabled = false`); opt-in [Microsoft Entra sign-in](../docs/agent-creation.md#microsoft-entra-sign-in-opt-in) adds EasyAuth, creator allowlists, and owner-scoped saved history (**Recent chats**). |
| Chat limits | Four concurrent turns and 20/min across users, plus per-model-deployment request/token budgets (`WORKBENCH_MODEL_LIMITS` / `model_limits`). See [Model limits](../docs/lab-configuration-and-cost.md#model-limits). |

## Project journey

Open **Projects** (`/#projects`) and enter a name, goal, context and boundaries,
decisions, and deliverable/evidence notes. **Save brief in this browser** is
explicit: editing does not save or send anything. Up to 20 briefs are stored in
this origin's `localStorage`, without sign-in, synchronization or backup. Anyone
using the same browser profile can read them; clearing browser data loses them.
Use fictional data only, not secrets or customer records. Export the saved brief
as JSON to keep a copy; this slice has no import. Local deletion removes only
the selected brief, never shared chats or agents. Failed saves keep edits on the
page and show an error; unreadable storage is not silently overwritten.

Saves and deletes use the browser's Web Locks API and compare the latest stored
list with the version this page loaded. A stale tab cannot replace newer saved
projects: the write is rejected and its unsaved text stays on the page. Copy any
edits you need, then choose **Reload saved projects**; cancelling its discard
confirmation keeps the draft intact. Project switching, including **Back to
project** from Chat, uses the same unsaved-edit confirmation. A busy lock can be
retried; browsers without Web Locks cannot save/delete local projects and show
an error instead of using an unsafe fallback. This coordinates cooperating Lab
tabs on the same origin, not other app versions, browser-data clearing or
arbitrary scripts that write the storage key without the lock. It is not
cross-device synchronization or a transactional server store.

**Load brief in designer** opens a new conversation with the brief as an
unsent, editable message. Existing unsaved-chat confirmation still applies.
Sending is the normal model call in a connected Lab. The resulting spec card
owns **Test this draft first**, case/results downloads, accepted instruction
revisions, and template publication. All existing model-cost confirmations and
operator checks remain. **Back to project** and **Return to current work**
preserve the current conversation and spec-card state while navigating within
the page; leaving a running draft test aborts its browser request, but a sent
model call may still finish and incur cost. The project displays only actual
completed chat turns and a received spec's name, not a test-pass or deployment
claim. This session link and chat/test state do not survive reload or a new chat.
Using a newly created agent from the project's spec/creation flow keeps the
project return link, but starts a fresh chat; explicitly select that agent in
the brief and save if you want to keep its demonstration reference.

For a demonstration, select an available prebuilt or ready created agent and
save a fictional sample prompt. **Open demonstration chat** loads that prompt
without sending it. Send it when ready, inspect the answer, then use Chat's
**Presenter view**. An agent selection is only a reference: it does not apply
the project brief as instructions. A removed or unavailable agent cannot be
launched. The library and add-ons remain discoverable from the project.

Project storage contains only the explicitly entered brief, selected agent ID,
and update time. It does not copy chats, test results, operator keys or agents.
Export chat, spec and test reports from their existing controls and record
reviewed findings in the brief yourself. Shared-history saves and created agents
still use existing server storage and are visible to everyone with Lab access;
the browser-local project is **not an authorization boundary**. Local preview
can save briefs and browse capabilities, but cannot execute the designer,
draft tests or publication.

The brief starts blank and supports any project goal; it does not select a
scenario, customer platform or integration. Actual execution still depends on
the Lab's available templates and agents. There are no new external-system
connections in this slice, and a spec listing a tool does not configure it.
No-template publication remains tracked in
[#506](https://github.com/michael-rechani/foundry-agent-accelerator/issues/506);
opt-in Microsoft Entra sign-in and owner-scoped saved history were verified in
[#278](https://github.com/michael-rechani/foundry-agent-accelerator/issues/278).
The local-first journey is tracked in
[#540](https://github.com/michael-rechani/foundry-agent-accelerator/issues/540).

## Local development

Requires Node 24 and Python 3.14. See the
[tool versions and upgrade expectations](../docs/tool-versions.md).
These disconnected checks need neither Azure sign-in nor `azd`.

```powershell
npm --prefix workbench/frontend ci
npm --prefix workbench/frontend run build
python -m pip install -r workbench/requirements.txt
python -m uvicorn app:create_app --factory --app-dir workbench --host 127.0.0.1 --port 8080 --no-access-log
```

<a id="github-codespaces"></a>

**No installs?** Use
[GitHub Codespaces](https://codespaces.new/michael-rechani/foundry-agent-accelerator).
The [dev container](../.devcontainer/devcontainer.json) installs Node 24,
Python 3.14 and the Lab's dependencies, then builds the frontend. When it
finishes, run the `uvicorn` command above in its terminal. Codespaces forwards
port 8080 privately to you. Like any local run, it needs no Azure sign-in and
makes no model calls. Stop the codespace when you're done, since it bills your
GitHub account.

Vite writes compiled assets to `workbench/static`, which FastAPI serves. The Lab
uses the device's Segoe UI system fonts and downloads none. The browser has no
Content Delivery Network (CDN) dependencies or Azure credentials. The optional
operator key is held in memory only for creation or deletion requests. Markdown
doesn't render raw HTML, external images, or clickable external links.

```powershell
python -m pip install -r workbench/requirements.txt -r workbench/agent_runtime/requirements.txt
python -m unittest discover -s workbench -p 'test_*.py' -v
npm --prefix workbench/frontend run lint
npm --prefix workbench/frontend run format:check
npm --prefix workbench/frontend run build:pages
npm --prefix workbench/frontend exec -- playwright install chromium
npm --prefix workbench/frontend test
python -m unittest scripts/terraform/test_deployment_inputs.py -v
./workbench/test-private-checks.ps1
```

Before presenting, run `./workbench/demo-check.ps1 -BaseUrl <lab address>` from
the network you'll present on. It only reads. Add `-Designer` to send one short
billable message to the Agent designer and check its spec card. The
[demo script](../docs/demo-script.md) explains the output.

Infrastructure initialization and validation are separate deployment steps. The
local application checks don't require access to the remote state backend.

Workbench test classes in `workbench/tests/` that exercise the app mix in
`CapturedLabLogs` from `workbench/log_capture.py`. It collects the Lab's JSON
log lines instead of printing them, so a clean run shows only the test summary. A failing test's
report ends with a `Captured Lab log:` section, and `assertLogs("uvicorn.error")`
still works in a test that checks a log line. Use the mixin in any new test class
that drives the app or the gateway.

## Reference pages

- [Lab pages and access](../docs/lab-pages-and-access.md): what each page does, the demonstration scenarios, and who can reach the Lab.
- [Lab chat, saving, and limits](../docs/lab-conversations.md): the agent catalog, starters, saved conversations, retention, and request limits.
- [Lab configuration, storage, and cost](../docs/lab-configuration-and-cost.md): where each setting comes from, what Cosmos DB holds, and what it costs.
- [Deploy the Lab](../docs/lab-deployment.md): the seven-step Terraform, image build, and verification runbook.
- [Lab diagnostics, alerts, and caching](../docs/lab-diagnostics.md): session reuse, request and dependency logs, [Budget alerts](../docs/lab-diagnostics.md#budget-alerts), and browser caching.

## Related content

- [Documentation index](../docs/README.md)
- [Create and try a baseline Microsoft Foundry agent](../docs/agent-creation.md)
- [Document reviews](../docs/review-workflow.md)
- [Private deployment runbook](../docs/private-deployment.md)
- [Application ingress options](../docs/ingress-access.md)
