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
| Start here | The Lab opens on **Chat**, clean, as a plain conversation with the **Agent designer**, or with a ready agent or library preview you choose. Replies stream live over Server-Sent Events (`POST /api/reviews`) as tokens and tool status arrive, with a JSON fallback for non-streaming callers. |
| Projects | Save a fictional project brief in this browser, load it into the designer, return to its spec and draft tests, then choose an available agent and load a demonstration prompt into Chat. Loading never sends a message or creates an agent. |
| Agent library | Browse agent definitions by sector or industry (one list), task, readiness, and tool mode. A plain-word job finder at the top sends and saves nothing. By default only featured agents show. Compare a sample example with expected behavior. Create, test, and export. |
| Guided demos | Four cross-industry flagship stories (support escalation triage, finance and contract control, form field extraction, and field operations safety) with expected findings and human decisions. Loading a sample never automatically sends, saves, or publishes anything. |
| Voice Live Studio | Open **Voice Live** (`/#voice`) for bidirectional 24 kHz PCM16 speech-to-speech over `WS /api/voice/session` (configured via `GET /api/voice/config`) or zero-credential simulated walkthroughs for **Support escalation triage** and **Field operations & safety copilot**, with voice barge-in, verified tool-call receipts, and copyable `UNSENT DRAFT — Human confirmation required` handoff cards. |
| Add-ons | A preview of optional tools and skills an agent could connect to later, such as knowledge search or a calculator. It shows what each would do, what it would cost, and what it needs. The page turns nothing on. Knowledge search carries a **Sample pilot** badge documenting the ten-passage Azure AI Search pilot. |
| Agent creation | **Create agent** prepares instructions from built-in templates. When the Agent designer produces a blueprint in Chat, the **Live Agent Canvas** docks beside the conversation with revision history (`Imported`, `v1`, `v2`, …), field + line-level instruction diffs, draft testing, bundle export, and template publication after operator authorization and cost confirmation. Chat does not freely configure tools or agent runtime. |
| Bundle import & remix | Drag-and-drop an exported `.agent-bundle.zip` or `.foundry-agent.json` onto Chat, or pick it via the Chat composer **Import** button or **Agent library → Import bundle**, to inspect the blueprint in the Live Agent Canvas, remix it in Chat with revision diffs against `Imported`, and re-export. Parsing runs entirely in the browser with bounded ZIP/JSON guards. |
| Prebuilt agents | The four cross-industry flagship agents (**Support escalation triage**, **Finance & contract control**, **Form field extractor**, and **Field operations & safety copilot**) are ready to chat and backed by offline acceptance cases. |
| Auto-route | When at least two standalone specialists are visible, **Auto-route** (`agent_id: "auto"`) inspects only a short leading excerpt of your message (never pasted documents) to dispatch straight to the best specialist without an extra coordinator hop, falling back safely to the coordinator on ambiguous or multi-specialist requests. Configure an opt-in cost-mode triage router via `model_router_triage_deployment` / `WORKBENCH_TRIAGE_MODEL`; explicit specialist picks remain direct with zero triage overhead. |
| Architecture explorer | **Operations** > **Architecture** (or directly at `/#architecture`, even when **Under the hood** is off) renders the unified interactive Azure Private Infrastructure & Live Traffic Flow Explorer with Streamlined Auto-Route vs Coordinator comparison, 7 animated scenarios (including **6. Private CI Deploy** across the peered Management VNet), an interactive **Bastion: Off / On** toggle for the optional admin/presenter fallback, clickable/keyboard Component Inspector, and Live Wire Stream under strict CSP (`workbench/frontend/src/architecture/`). Built from the same single source of truth as the standalone [GitHub Pages explorer](https://michael-rechani.github.io/foundry-agent-accelerator/) via `npm --prefix workbench/frontend run build:pages`. |
| Document reviews | **Document reviews** saves one structured check per checklist item and keeps the original text beside the result. |
| Data boundary | Use sample data only. The Lab doesn't connect to customer systems or perform business writes. |
| Access model | Shared private Lab by default (`entra_auth_enabled = false`). Opt-in [Microsoft Entra sign-in](../docs/agent-creation.md#microsoft-entra-sign-in-opt-in) (`entra_auth_enabled = true`) adds EasyAuth sign-in, creator allowlists, `created_by` attribution, and owner-scoped saved history while keeping created agents shared. |
| Chat limits | Four chat turns at once and 20 a minute across all users, plus a per-model-deployment requests and tokens budget (`WORKBENCH_MODEL_LIMITS`, set by the `model_limits` Terraform variable) that answers busy before the model's own limit does. See [Model limits](../docs/lab-configuration-and-cost.md#model-limits). |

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
