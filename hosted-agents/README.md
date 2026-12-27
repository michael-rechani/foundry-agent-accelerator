# Hosted agents

[Home](../README.md) / Hosted agents

**Where are the four sample agents?** Their definitions are in
[`workbench/agent_templates/agents/`](../workbench/agent_templates/agents/).

Core packaging, deployment, portable bundling, and baseline hosted-agent source
for Microsoft Foundry. Use this folder to publish the minimal
[`basic-responses-agent/`](basic-responses-agent/) baseline or export and deploy
flagship agents created in the Lab. Start with the
[deployment walkthrough](#deployment-walkthrough) if you have a prepared
Foundry project, or [test locally](#test-and-validate) without publishing.

This is for demonstration and technical validation. Customer-system
integration and production deployment need separate scoping and agreement.

## At a glance

| Item | Details |
| --- | --- |
| What you publish | [`basic-responses-agent/`](basic-responses-agent/) and Lab-created flagship agents as immutable hosted-agent versions. |
| Where they run | Foundry Agent Service, in per-session VM-isolated sandboxes. |
| Foundry project | `hosted-agents-dev` is a Foundry project name, not an agent name. |
| Primary roles | Developers change agent code and publish versions. Operators confirm Azure resources, permissions, and private access. |
| Main dependencies | `FOUNDRY_PROJECT_ENDPOINT`, `FOUNDRY_MODEL_NAME`, `DefaultAzureCredential`, and a routed model deployment. |

Foundry manages the endpoint, agent identity, scaling, session storage,
observability, and version lifecycle.

## In this guide

- [At a glance](#at-a-glance)
- [Included samples and Lab flagships](#included-samples-and-lab-flagships)
- [Scope and safety boundaries](#scope-and-safety-boundaries)
- [Deployment walkthrough](#deployment-walkthrough)
- [What publication does](#what-publication-does)
- [Portable agent bundles](#portable-agent-bundles)
- [Test and validate](#test-and-validate)
- [Roll back and recover](#roll-back-and-recover)
- [Troubleshooting](#troubleshooting)
- [Scenario selection and optional extensions](#scenario-selection-and-optional-extensions)
- [Operational checklist](#operational-checklist)
- [Related content](#related-content)

## Included samples and Lab flagships

| Source | Purpose | Decision boundary |
| --- | --- | --- |
| [`basic-responses-agent/`](basic-responses-agent/) | Minimal Microsoft Agent Framework and Responses protocol baseline. | General-purpose demonstration only. |
| Lab flagship agents ([lineup](../docs/flagship-agent-lineup.md)) | **Customer Support** (`customer-support-escalation`), **Finance & Billing** (`finance-contract-control`), **Document Assistant** (`document-intake`), and **Purchasing & Orders** (`purchasing-order-assistant`), published from the Lab's shared runtime (`workbench/agent_runtime/`). | Built-in sample tools and example inputs only; no live customer-system writes or autonomous decisions. |

Core reusable packaging and deployment modules live directly in `hosted-agents/`:

- [`deployment.py`](deployment.py): Deterministic ZIP packaging, preflight checks, version creation, route promotion, smoke testing, and safe rollback recovery.
- [`publish_flagship.py`](publish_flagship.py): Packages and publishes one or all four Lab flagship agents from `workbench/agents.json` and `workbench/agent_templates/agents/` using `deployment.py` (also wired into `deploy.ps1 -Stage agents -Agent flagship`).
- [`bundle.py`](bundle.py): Offline `.agent-bundle.zip` export, inspection, and explicit-destination deployment for `basic-responses-agent` and Lab-created agents.
- [`hosted_runtime.py`](hosted_runtime.py): Reusable Microsoft Agent Framework start-up and Agent Optimizer candidate overlay helpers.

## Scope and safety boundaries

All hosted agents use `DefaultAzureCredential`. No credentials are embedded in
the image or passed as environment variables. The primary demo uses example
data only, with no customer-system, Microsoft 365/Copilot/SharePoint
connections or external business actions.

Optional integrations require separate review and agreement. For any additional
Azure service the generated agent identity must reach, grant it a named
least-privilege role-based access control (RBAC) role.

The generated agent identity can invoke project models and use session storage
by default.

The deploying identity needs **Foundry User** at project scope to create
versions and update endpoint routing (live-verified on 2026-12-08 for
standalone CLI deployment in [#393](https://github.com/michael-rechani/foundry-agent-accelerator/issues/393),
and for the Lab in [#128](https://github.com/michael-rechani/foundry-agent-accelerator/issues/128)
and [#390](https://github.com/michael-rechani/foundry-agent-accelerator/issues/390)). Microsoft Learn's
[deployment guide](https://learn.microsoft.com/azure/foundry/agents/how-to/deploy-hosted-agent#required-permissions)
mentions Foundry Project Manager for cases that also create role assignments
for the generated agent identity, which this repository's publishers never do.
See
[Foundry User and Foundry Project Manager](../docs/permissions.md#foundry-user-and-foundry-project-manager).

## Deployment walkthrough

Terraform creates the baseline. The procedures below publish agent code through
the Python deployer. Run each step from the repository root on an authorized
private-network execution environment, and stop on any error.

If you're staging source onto a separate runner, use the
[private deployment runbook](../docs/private-deployment.md) instead. It gives
the working directory for the staged layout.

### 1. Confirm prerequisites

1. Confirm the baseline Terraform apply succeeded.
2. Confirm a working Python is on your `PATH`
   ([tool versions](../docs/tool-versions.md#deploy-to-azure)).
3. Sign in with an Azure identity that has **Foundry User** at project scope.
   See [Scope and safety boundaries](#scope-and-safety-boundaries).
4. Confirm private Domain Name System (DNS) and routing to the project.
5. Confirm the tenant and subscription before mutation.
6. Confirm no other deployment of the same agent is active.

### 2. Set verified deployment inputs

From a private backend-connected administrative environment, read:

```powershell
terraform -chdir=terraform output -raw foundry_project_endpoint
terraform -chdir=terraform output -raw model_router_deployment_name
```

Set these non-secret output values in the deployment session. The deployment
runner doesn't need a copy of Terraform state:

```powershell
$env:FOUNDRY_PROJECT_ENDPOINT = '<verified-project-endpoint>'
$env:FOUNDRY_MODEL_NAME = '<verified-model-router-deployment-name>'
```

The platform deploys Model Router by default; use `model_deployment_name`
instead only when deliberately publishing against the fixed primary model.

### 3. Prepare the baseline sample

Don't reuse another environment's installed dependencies:

```powershell
$sample = 'hosted-agents/basic-responses-agent'
python -m venv "$sample/.venv"
$python = Join-Path $PWD "$sample/.venv/Scripts/python.exe"
& $python -m pip install -r "$sample/requirements-deploy.txt"
```

Stop if environment creation or dependency installation fails. Use `$python` for
the next command rather than relying on shell activation or PATH.

### 4. Inventory and review before deployment

1. Use the
   [inventory procedure](../docs/private-deployment.md#4-inventory-before-mutation)
   with the chosen agent name.
2. Record the routed version and recovery target.
3. Review source, instructions, dependency pins, and deployment options.

### 5. Deploy explicitly

Publish the minimal baseline sample:

```powershell
& $python "$sample/deploy.py"
if ($LASTEXITCODE -ne 0) { throw 'Agent deployment or smoke verification failed' }
```

Or publish all four Lab flagship agents from `workbench/agents.json` (pass
`--agent <id>` for a single flagship, or `--skip-smoke-test` when deferring
billable smoke prompts to `workbench/scripts/test-private.ps1`):

```powershell
& $python hosted-agents/publish_flagship.py --all
if ($LASTEXITCODE -ne 0) { throw 'Flagship agent deployment failed' }
```

Or run `deploy.ps1 -Stage agents -Agent flagship` from the repository root.

These commands create billable versions and change routing. They aren't
Terraform plans or dry runs. Require successful activation and smoke checks.

### 6. Verify the route and handle failures

1. Repeat inventory after deployment.
2. Confirm the intended version receives endpoint traffic.
3. On failure, inspect the actual route before retrying.
4. Retain recovery versions.
5. Follow the
   [failure procedure](../docs/private-deployment.md#7-handle-failure-and-cleanup)
   before you attempt another deployment.

## What publication does

Before opening Azure credentials, the deployer validates that the endpoint is
an HTTPS Microsoft Foundry project URL, confirms the model, agent, and runtime
names and supported CPU/memory pairing, and packages `main.py`,
`requirements.txt`, and the sample's reviewed instructions and
`configuration.py` when present into a deterministic ZIP with portable
regular-file permissions (refusing symlinked or >256 KiB source files).

Before upload, the deployer checks the model and specialists and snapshots the
existing route. Existing routes must use specific versions, have valid traffic
percentages totaling 100, and send traffic only to active, non-draft versions.
A symbolic `@latest` route or an unrouted existing agent needs operator
reconciliation before another version is created. The recovery versions are
checked again before promotion.

It then uploads an immutable hosted-agent version with a source hash and waits
for activation. Next it checks that the previous endpoint hasn't changed,
preserves its authorization and other protocol settings, and promotes the
Responses route. It reads the active version and exact 100% route back both
before and after the sample-specific smoke checks. Clients can reach the
candidate during those checks, so this isn't a pre-promotion canary.

If provisioning or a smoke test fails after promotion was attempted, the
deployer reads the endpoint before restoring the captured route. It restores
only when the endpoint still matches its attempted promotion; an endpoint
already matching the captured route needs no update. If it observes any other
route or endpoint configuration, it leaves it unchanged and retains the
candidate. After restoration, it requires the full endpoint to match the
captured snapshot before deleting the candidate. It checks the recovery
versions' status before and after restoring. If the first check fails, it
doesn't overwrite the current endpoint; if either check fails, it retains the
candidate. An unconfirmed, unknown or symbolic route, or a first deployment
without a previous route, also retains the candidate for inspection. Before
deleting any failed version, it checks that a fresh route doesn't reference it.

Serialize all deployments and route edits for the same agent. The read and
restore aren't an atomic conditional update, and the cleanup flow doesn't
provide a distributed lock. An active status doesn't prove that a version can
serve a healthy response; verify that separately.

The Foundry client allows 30 seconds to connect and 60 seconds for each response,
with no automatic retries, so a stalled call fails in about 90 seconds instead
of waiting for SDK defaults. A failed call after the version is created runs the
rollback above. Inspect the route before you rerun the deployment.

Run `python deploy.py --help` to override the agent name, supported runtime
allocation, instructions, smoke-test prompt, or polling timeout.

### Faster first reply with memory snapshots (preview, off by default)

Add `--memory-snapshot` to `deploy.py` or `publish_flagship.py` to ask Foundry
to keep a snapshot of the started agent. New sessions then restore from that
snapshot instead of starting the container from scratch. In a test with the
customer-support-escalation agent (8 fresh sessions per variant), the first
reply began after a median of 1.3 s instead of 4.6 s and the first tool call
after 4.1 s instead of 7.7 s. The whole first answer took 10.5 s instead of
14.1 s, because the model and tool time is unchanged. Later turns in the
session took the same time, and the tool calls and answers matched.

The snapshot is taken once per published version, after the agent starts and
before any user talks to it. It holds the loaded code and settings, not
conversations, so it never needs a periodic reset.

**Turn it on** for the three hosted Lab agents (one at a time, so each can be
checked and rolled back on its own):

```powershell
& $python hosted-agents/publish_flagship.py --agent customer-support-escalation --memory-snapshot
& $python hosted-agents/publish_flagship.py --agent finance-contract-control --memory-snapshot
& $python hosted-agents/publish_flagship.py --agent purchasing-order-assistant --memory-snapshot
```

`--all --memory-snapshot` also works. The prompt-only Document Assistant has no
container, so the flag doesn't apply to it.

**Turn it off** by publishing again without the flag, for example
`publish_flagship.py --agent customer-support-escalation`. That creates a new
version that starts normally and moves all traffic to it. For an immediate
rollback without a new version, point the agent's route back at the previous
version (list versions and the route as in
[step 6](#6-verify-the-route-and-handle-failures)). Every publish
without the flag, including `deploy.ps1 -Stage agents`, turns snapshots off
for that agent, so pass the flag each time you want to keep them.

**Refresh** the snapshot by publishing again with the flag. Any code, setting,
or instruction change already needs a new version, and each new version takes
its own snapshot. Foundry deletes a version's snapshot when you delete the
version.

**Check the faster first reply**: start a few new chats with the agent in the
Lab and compare the time to the first streamed word with the previous version.
Expect roughly 1 to 2 s instead of 4 to 5 s. Later turns don't change.

Before you turn it on, know the limits:

- It only affects sessions started after the new version is active. Existing
  sessions and other versions are unchanged. The flag needs a new version, so
  turning it on means a republish.
- Foundry takes the snapshot in the background. If it fails, the version fails
  to activate, the route isn't moved, and the previous version keeps serving.
  There's no quiet fallback to a cold start.
- Sessions don't keep `$HOME`, local files, or process memory while idle. The
  Lab agents keep no local state, so this is safe for them. Check this for any
  agent you add.
- Every restored session starts from the same copy of memory, including the
  random-number state. The Lab runtime (`workbench/agent_runtime/main.py`)
  registers an after-restore step that reseeds Python's `random` module (used
  for OpenTelemetry trace and span IDs) and both OpenSSL copies, so restored
  sessions don't repeat trace IDs or random values. Session IDs come from each
  session's own settings after restore. The minimal `basic-responses-agent`
  sample doesn't have this step; add it before you use snapshots with it or
  with your own agent.
- It's a preview without an SLA, and Microsoft doesn't publish a snapshot
  price yet. Check the hosted-agent pricing page before you turn it on for
  anything beyond the Lab.

See [Enable memory snapshots for hosted agents](https://learn.microsoft.com/azure/foundry/agents/how-to/use-hosted-agent-memory-snapshots).

Hosted-agent code deployment currently uses the documented `python_3_14`
remote-build runtime. This is independent of the local Python version used to
run the deployment client. The hosting package is still a beta dependency, so
versions are pinned and should be upgraded only after local and remote smoke
tests pass.

## Portable agent bundles

`bundle.py` exports source plus a versioned configuration manifest. **Export and
inspect are offline** and require only Python. Only `deploy` uses the Azure SDK
and creates billable resources. Run commands from the repository root.

Each `.agent-bundle.zip` contains `manifest.json`, `agent.zip`, and a
standalone `README.md` with Foundry Portal, CLI, and local-run instructions
(older bundles without `README.md` remain accepted by `inspect` and `deploy`).
The manifest records instructions, allocation, runtime, approved
template/specialist settings, smoke prompts, and hashes of the runtime archive
and every source/dependency file. Source model names are informational. You must
supply the destination project, model deployment, and agent name every time.

### Export a bundle from the Lab's Agent designer

The Lab's spec card has a **Download ready-to-deploy agent** button. It calls
`POST /api/agent-bundles`, which needs library previews on and builds the file
with no model call. The bundle holds the standard
[`basic-responses-agent`](basic-responses-agent/) with the spec's instructions
and nothing else, so it works for a spec that matches no library template. The
Lab keeps its own copy of that source in `workbench/basic_agent_source/`, and a
test fails if the two copies drift apart. Check the download with `inspect`,
review the instructions, then deploy it as below. Nothing is sent to Foundry from
the Lab.

### Export the baseline sample

```powershell
New-Item -ItemType Directory -Path agent-exports -Force | Out-Null
python hosted-agents\bundle.py export --sample basic-responses-agent --output agent-exports\basic.agent-bundle.zip
python hosted-agents\bundle.py inspect agent-exports\basic.agent-bundle.zip
```

Use `--instructions-file <reviewed-instructions.txt>` to preserve an instruction
override. `--model`, `--cpu`, and `--memory` record source configuration. CPU
and memory default to `0.5` / `1Gi`.

This exports **the reviewed checkout**, not a snapshot of live Azure overrides.
Confirm that the checkout and instructions match the version you want to move. The CLI never overwrites output files. It prints a SHA-256 for
transfer verification. `inspect` verifies integrity without executing bundled
Python or printing prompt text.

Individual runtime files are limited to 256 KiB. The embedded runtime ZIP can
exceed that per-file limit, but each archive and its expanded entries must fit
within 2 MiB. Export checks the completed bundle against the same limits as
inspect and deploy before writing it.

### Export an agent created in the Lab

The Lab library's `export.availability` value is `after_creation`. Catalog
definitions aren't standalone checked-in bundle samples. Prepare and publish
the selected definition through the existing creation lifecycle, then export
the resulting ready record. This keeps the browser from presenting discovery as
deployment or implying one-click movement between environments.

Save the JSON response for `GET /api/agents/<created-ID>` from your approved
private Lab. The updated API includes the saved `runtime_hash`. If an older
response omits it, deploy the updated Lab and refresh the record. An
operator's saved Cosmos document with the same fields also works.

```powershell
$lab = 'https://<verified-private-lab-host>'
$id = 'created-<agent-UUID>'
Invoke-RestMethod "$lab/api/agents/$id" |
    ConvertTo-Json -Depth 30 |
    Set-Content agent-exports\created-record.json -Encoding utf8
python hosted-agents\bundle.py export-created --record agent-exports\created-record.json --output agent-exports\created.agent-bundle.zip
python hosted-agents\bundle.py inspect agent-exports\created.agent-bundle.zip
```

The record must be ready. The CLI takes its instructions, template ID, model,
runtime name, and (when present) its saved encrypted-reasoning setting. It
doesn't export project IDs, operator keys, events, chat
records, or resource ownership metadata. It requires the shared runtime ZIP
hash to match the saved hash. If the Lab runtime changed since publication,
use `--runtime-directory <original-agent_runtime-folder>` from the matching
source revision. A mismatched or missing hash is an error, not permission to
substitute today's code.
`inspect` shows the saved source setting and whether the archived runtime
declares support for it. Old records and runtimes remain exportable; the CLI
does not claim that an older runtime supports a setting it cannot honor.

### Deploy into a prepared destination

On an approved private-network runner, prepare the deployment environment from
the earlier walkthrough. Transfer the reviewed bundle and use this repository's
`hosted-agents\bundle.py` and `deployment.py` as the deployment tooling:

```powershell
& $python hosted-agents\bundle.py deploy agent-exports\basic.agent-bundle.zip `
    --endpoint '<verified-destination-project-endpoint>' `
    --model '<existing-destination-model-deployment>' `
    --agent-name 'destination-basic-agent'
if ($LASTEXITCODE -ne 0) { throw 'Bundle deployment failed; inspect routing before retrying' }
```

The destination name matters. Using an existing name updates its route.
When moving a multi-agent coordinator bundle, deploy specialists first and
repeat `--specialist OLD=NEW` for renamed specialists. The CLI remaps both
runtime bindings and delegation checks. Missing or inactive dependencies and
self-delegation fail before upload. Unmapped specialists keep their names.

Lab-created bundles deploy as **independently managed Foundry agents**, not as
new Lab creation records. Use a new destination name rather than taking over a
Lab-managed resource. They keep the Lab's no-hidden-model-smoke-call behavior,
so an active runtime and confirmed routing don't prove answer quality. After
deployment, test their example prompts yourself. Adding an independent agent
to a destination Lab catalog is a separate operator change.

For a Lab-created bundle whose source setting was `true`, choose explicitly
between `--no-encrypted-reasoning` and `--encrypted-reasoning` when deploying:
the source project's capability does not establish support in the destination,
even if deployment names match. Other Lab-created bundles default to off. Use
`--encrypted-reasoning` only after verifying the destination model and all
possible Router submodels support it. The CLI rejects it for an older runtime
without the capability marker, and rejects `--no-encrypted-reasoning` there as
well because an older runtime cannot honor that override. Neither option
applies to prebuilt bundles.

### Transfer boundaries

- Review source, instructions, dependencies, and the bundle before deployment.
  Hashes detect corruption, not malicious code or a forged manifest. Deployment
  executes the source in Foundry and installs its dependencies.
- Keep exports in protected storage. `agent-exports/` and `*.agent-bundle.zip`
  are ignored by Git, but instructions and saved records can still contain data
  that needs access controls. Never include credentials in prompts.
- Bundles don't include infrastructure, model weights, permissions, identities,
  conversations, evaluation results, or the Lab's citation/schema validators.
  Recreate those prerequisites separately. Nothing in the destination is
  provisioned for you.
- Direct dependency files travel unchanged, but transitive dependency resolution
  still happens during the remote build. A bundle isn't a frozen container
  image or a byte-for-byte runtime backup.

## Test and validate

Run the local regression suites from the repository root:

```powershell
python -m pip install -r .github\requirements-validation.txt
python -m ruff check cost-comparison hosted-agents workbench evaluations .github/scripts addons scripts/terraform
python -m pip check
python -m unittest discover -s hosted-agents -p "test_*.py" -v
```

Deployment SDK contract tests need `requirements-deploy.txt`. Unavailable SDK
contracts are skipped. They use an in-memory HTTP transport and don't call
Azure.

For answer quality beyond smoke checks, use the
[example evaluation runner](../evaluations/README.md). It evaluates an
already routed staging version without publishing or promoting agents. Its SDK
dependencies are isolated from these runtime and deployment environments.
Passing offline contract tests doesn't show that the live agent passed
evaluation.

To test `basic-responses-agent` locally before deployment, install
`requirements.txt` in a separate virtual environment, set the same two
environment variables, run `python main.py`, and send a Responses request to
`http://localhost:8088/responses`.

## Roll back and recover

1. Stop retrying if provisioning, activation, routing, or smoke verification
   fails.
2. Read the current endpoint route with the inventory procedure.
3. Compare the route with the recovery target recorded before deployment.
4. Restore the prior route only through the reviewed failure procedure.
5. Keep the failed candidate when restoration is unknown, the route is unknown,
   or no previous route exists.
6. Inspect retained candidates manually before deleting them.

> [!CAUTION]
> A failed deployment can leave billable versions behind for inspection. Don't
> delete a candidate until a fresh route read confirms that no endpoint traffic
> references it.

## Troubleshooting

| Symptom | Likely cause | What to do |
| --- | --- | --- |
| Authentication failure | The local Azure session is missing or points to the wrong tenant or subscription. | Run `az login`, then verify tenant and subscription with `az account show`. |
| Project or deployment not found | The endpoint or model deployment name is stale or from another environment. | Re-read both values with `terraform output -raw`. The model value is the deployment name, not merely a catalog model name. |
| Remote build fails | Required source files or pinned packages are unavailable. | Confirm `main.py` and `requirements.txt` are present and that the pinned packages remain available. |
| Version provisioning fails | The selected region can't provision the hosted-agent version or model. | Review the reported version details and confirm hosted-agent and model availability in the selected region. |
| Smoke test fails | The candidate route, specialist call, or runtime behavior failed verification. | From the private network, open **Agents > Traces** in the Foundry project, or query `AppDependencies` and `AppExceptions` by response ID in the linked Application Insights resource ([runbook](../terraform/monitoring/README.md#verification-and-portal-use)). Traces are metadata-only, so check status, timings and exception types rather than prompts. Also check endpoint routing. Candidates are retained when cleanup can't confirm they are unrouted. |

## Scenario selection and optional extensions

Start with the [flagship agent lineup](../docs/flagship-agent-lineup.md) and
the [guided demo guide](../docs/demos.md#at-a-glance), then deploy flagship
agents directly from [Create agent](../docs/agent-creation.md).

The [extension guide](../docs/reference/architecture-assessment.md) and
[optional integrations](../docs/optional-integrations.md) preserve the technical
paths for separately scoped work. They aren't part of the primary demo or a
commitment to connect organizational data.

Responses remains the Lab contract. Invocations for webhooks, batch payloads, or
custom streaming would need a separately justified adapter and validation, not a
change to every existing chat or flagship agent.

For metadata-only operational traces in the Foundry portal, see the
[private monitoring runbook](../terraform/monitoring/README.md). The publisher
disables prompt, response, and sensitive tool-content recording in the agent's
own spans and uses Microsoft Entra authentication for Application Insights.
Foundry's server-side tracing still records message content once the project
connection is on, so that connection stays off for private data (#856). Existing
versions need
a deliberate rollout, because changing publisher defaults doesn't update running
agents.

These samples intentionally avoid incident investigation, telemetry correlation,
root-cause analysis, mitigation, scheduled health checks, and operational
compliance sweeps. [Azure SRE Agent](https://learn.microsoft.com/azure/sre-agent/overview)
covers those scenarios.

## Operational checklist

- Use immutable agent versions, and promote a tested version on purpose.
- Choose the smallest sandbox, 0.5 vCPU/1 GiB initially, and right-size from
  Application Insights data.
- Pick the idle timeout on purpose. Every call without an `agent_session_id`
  starts a new session and sandbox, and reusing a session avoids that cold
  start. The publisher sets a 30-minute idle timeout on each new version (the
  service default is 15). Use `--idle-timeout-minutes` to change it, from 2 to
  240. A longer idle window means fewer cold starts, but an unused sandbox
  stays allocated, and billed, for that much longer. The value is stored on the
  version, so changing it needs a new version: republish existing agents to
  apply it. A client that drops a session before the timeout gets no benefit
  from a longer one. The Lab keeps a session for 25 minutes after its last use
  (`WORKBENCH_SESSION_REUSE_SECONDS`, 1500 s), just under the 30-minute timeout.
- Keep secrets in managed connections or Key Vault, never in source, images, or
  version environment variables.
- Apply Responsible AI mitigations (see the repository-managed `lab-baseline`
  policy in
  [Foundry safety guardrails](../terraform/README.md#foundry-safety-guardrails)
  and [agent governance](../docs/governance.md); live rollout and live safety
  evaluation remain separately approval-gated) and validate all tool inputs and
  outputs.
- Review third-party tool data boundaries before enabling them.

## Related content

- [Flagship agent lineup](../docs/flagship-agent-lineup.md)
- [Agent governance and risk map](../docs/governance.md)
- [Private deployment runbook](../docs/private-deployment.md)
- [Example evaluations](../evaluations/README.md)
- [Agent Optimizer](../docs/agent-optimizer.md)
- [Agent monitoring](../terraform/monitoring/README.md)
