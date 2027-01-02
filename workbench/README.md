# The Lab

[Home](../README.md) / The Lab

The Lab is the private desktop web app in `workbench/`, titled **Foundry Agent
Lab**. Use it to try the prebuilt agents, prepare agents from templates, and
publish hosted or native Foundry Prompt agents when an operator enables
creation. It's a React and TypeScript UI on a FastAPI backend, with shared Azure
Cosmos DB storage.

- **Run it on your machine:** see [Local development](#local-development).
- **Run it in Azure:** follow the [deployment runbook](../docs/lab-deployment.md).
- **Need detail?** See the [reference pages](#reference-pages).

## At a glance

| Area | What to know |
| --- | --- |
| Chat | **Conversation** (`/#chat`) starts on **Auto-Route** when available. Say hello, describe a task or try an editable example. **Import an agent** opens a file in **Design** or takes you to a [Quick Check of an existing Foundry version](../docs/lab-evaluations.md#add-a-tested-version-to-chat). Choose a specific agent in the header to bypass routing. **Recent chats / Shared history** (`/#history`) is under Chat when enabled. |
| Benchmarks | **New benchmark** or **Evaluate an agent** (`/#benchmarks/run`, also the legacy `/#evaluate` and `/#start`) offers explicitly gated, cost-capped runs. **Results** (`/#benchmarks/results`, also the legacy `/#experiments`) reads saved reports, **Compare** puts 2 to 4 runs side by side, and **Trends** shows runs over time. **Performance & pricing** is under **Troubleshoot**. Disabled running is explained before setup, with a link to reference reports. |
| Agents | **Browse agents** (`/#library`) lists flagship specialists, published agents and linked Foundry versions. Operators can add a passing version to shared Chat without publishing. **Voice Live** (`/#voice`) supports Customer Support and Purchasing & Orders, with a practice mode and an `UNSENT DRAFT` handoff. |
| Design and publish | **Design** (`/#build`) pairs conversation with the **Live Agent Canvas** for revisions, diffs, and `.agent-bundle.zip` / `.foundry-agent.json` import and remix. **Quick start** (`/#create`) prepares a draft from a task or template. Test before publishing when previews are enabled. **Review & publish** keeps authorization and cost confirmation separate from testing. **Published** (`/#created`) tracks status, resumes interrupted setups, opens Chat for enabled agents, or deletes agents after confirmation. |
| Auto-Route | With at least two [eligible specialists](../docs/lab-conversations.md#choose-which-agents-can-answer-in-chat), **Auto-Route** (`agent_id: "auto"`) reads a short excerpt to reply in chat, choose one specialist, or coordinate 2–3 in parallel. Linked versions require separate opt-in. Otherwise Chat uses the configured default if enabled, then the first enabled agent. Optional triage deployment via `model_router_triage_deployment` / `WORKBENCH_TRIAGE_MODEL`. On a Model Router, triage is pinned to `gpt-4.1-mini` (`WORKBENCH_TRIAGE_ROUTER_MODELS`; empty turns it off). |
| Diagnostics & Developer tools | Unfold **Troubleshoot** in the sidebar, then select the **Live map** (`/#architecture` / `/#troubleshoot`, also standalone on [GitHub Pages](https://michael-rechani.github.io/foundry-agent-accelerator/architecture/)). Turn **Developer tools** on for **Operations** (`/#operations`) and **Request log** (`/#logs`). |
| Data & access | Use example data only. The maintainers' Lab uses Front Door and Entra sign-in. A fresh deployment is private and [requires Entra sign-in by default](../docs/lab-deployment.md#create-the-sign-in-app-registration). Saved chats are shared only if you turn off sign-in. |
| Chat limits | Four concurrent turns and 20/min across users, plus per-model-deployment request/token budgets (`WORKBENCH_MODEL_LIMITS` / `model_limits`). See [Model limits](../docs/lab-configuration-and-cost.md#model-limits). |

## Backend layout

[`app.py`](app.py) wires the services, middleware, and lifespan into the
`app:create_app` factory. The [`routes_chat.py`](routes_chat.py),
[`routes_documents.py`](routes_documents.py), [`routes_health.py`](routes_health.py),
and [`routes_voice.py`](routes_voice.py) modules register the core API routes.
Other features own their routers, including [agent creation](agent_creation.py),
[Library design](design_loop.py), [evaluations and trends](lab_evaluations.py),
and [experiment reports](experiments_api.py).

[`lab_settings.py`](lab_settings.py) loads environment settings and the built-in
catalog; [`chat_reviews.py`](chat_reviews.py) runs chat turns through the
[`foundry_gateway.py`](foundry_gateway.py) transport. Backend tests live in `tests/`.

Voice Live is split by responsibility. [`voice_live.py`](voice_live.py) re-exports the
public names. [`voice_live_service.py`](voice_live_service.py) owns the session lifecycle,
admission controls and client frames. [`voice_live_relay.py`](voice_live_relay.py) bridges
live sessions to Foundry, and [`voice_live_simulated.py`](voice_live_simulated.py) runs
practice walkthroughs. They use [`voice_live_config.py`](voice_live_config.py) (defaults and
limits), [`voice_live_protocol.py`](voice_live_protocol.py) (Realtime URL, payloads and frame
checks), [`voice_live_agents.py`](voice_live_agents.py) (profiles, safety policy and runtime),
[`voice_live_tools.py`](voice_live_tools.py) (tool specs and receipts), and
[`voice_live_drafts.py`](voice_live_drafts.py) (unsent handoff drafts).

## Local development

Install the tools in [Tool versions](../docs/tool-versions.md#run-the-lab-on-your-computer-preview)
first. From the repository root, run:

```sh
python scripts/start_local_preview.py
```

The script installs the Lab dependencies in `workbench/.venv`, builds the
frontend, and opens [the local Lab](http://127.0.0.1:8080) when it's ready.
Press Ctrl+C to stop it. You don't need Azure sign-in or `azd`.

<a id="github-codespaces"></a>

**No installs?** Use
[GitHub Codespaces](https://codespaces.new/michael-rechani/foundry-agent-accelerator).
The [dev container](../.devcontainer/devcontainer.json) uses a digest-pinned
image with the Node.js and Python versions that CI uses
([tool versions](../docs/tool-versions.md)), installs Python dependencies from
the same hash-locked file as CI, builds the frontend, and starts the Lab when the editor
connects. Codespaces opens the Lab in a browser tab on private port 8080. If it
doesn't open, use **Open in Browser** for port 8080 in the **Ports** tab. Startup
logs are in `.venv/lab-preview.log`.
Like any local run, it needs no Azure sign-in and makes no model calls. In
**Try example**, the preview shows a real answer
recorded from an earlier live run, labelled as recorded
([how it is built](../docs/reference/library-scorecards.md#recorded-answers-for-the-local-preview)).
Stop the codespace when you're done, since it bills your
GitHub account.

Vite writes compiled assets to `workbench/static`, which FastAPI serves. The Lab
uses the device's Segoe UI system fonts and downloads none. The browser has no
Content Delivery Network (CDN) dependencies or Azure credentials. The optional
operator key is held in memory only for publishing, deletion and Chat
availability requests. Markdown
doesn't render raw HTML, external images, or clickable external links.

To run the checks, use a fresh Python 3.14 virtual environment and install the
same hash-locked SDK versions CI uses, as the first two commands below do.
An older local `azure-ai-projects` or `agent-framework-*` can fail tests that
pass in CI. [CONTRIBUTING](../CONTRIBUTING.md#held-sdk-versions) explains which
versions are held on purpose.

```powershell
python -m pip install --require-hashes -r .github/locks/pip.lock
python -m pip install --require-hashes -c hosted-agents/basic-responses-agent/requirements-deploy.txt -c hosted-agents/basic-responses-agent/requirements.txt -c workbench/agent_runtime/requirements.txt -c workbench/requirements.txt -r .github/locks/ci-python.lock
python -m unittest discover -s workbench -p 'test_*.py' -v
npm --prefix workbench/frontend run lint
npm --prefix workbench/frontend run format:check
npm --prefix workbench/frontend run build:pages
npm --prefix workbench/frontend exec -- playwright install chromium
npm --prefix workbench/frontend test
python -m unittest discover -s scripts/terraform/tests -t scripts/terraform -p test_deployment_inputs.py -v
./workbench/scripts/test-private-checks.ps1
```

Before presenting, run `./workbench/scripts/demo-check.ps1 -BaseUrl <lab address>` from
the network you'll present on. It only reads. Add `-Designer` to send one short
billable message to the Agent designer and check its spec card. The
[demo guide](../docs/demos.md#pre-demo-check-and-access) explains the output.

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
- [Private deployment runbook](../docs/private-deployment.md)
- [Application ingress options](../docs/ingress-access.md)
