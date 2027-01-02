# Lab releases and rollback

[Home](../README.md) / [Docs](README.md) / [Deploy the Lab](lab-deployment.md) / Releases and rollback

Use this guide to update a running Lab, roll back an image or Model Router
change, or recover after a subscription suspension. For a new Lab, follow the
[fresh-install runbook](lab-deployment.md). For the full upgrade checklist,
see [Upgrade the Lab](upgrading.md).

## In this guide

- [Release a change that also needs Terraform](#release-a-change-that-also-needs-terraform)
- [Prepare a Model Router rollback](#prepare-a-model-router-rollback)
- [Deploy a new image from GitHub Actions](#deploy-a-new-image-from-github-actions)
  - [Which path to use](#which-path-to-use)
  - [Check the workflow with a dry run](#check-the-workflow-with-a-dry-run)
  - [Using your own fork or tenant](#using-your-own-fork-or-tenant)
  - [One-time setup for a new subscription](#one-time-setup-for-a-new-subscription)
- [Redeploy the Lab image fast from the private runner](#redeploy-the-lab-image-fast-from-the-private-runner)
  - [Before you start](#before-you-start)
  - [1. Record the running image](#1-record-the-running-image)
  - [2. Build and push on the runner](#2-build-and-push-on-the-runner)
  - [3. Roll the Container App to the new image](#3-roll-the-container-app-to-the-new-image)
  - [4. Check the new revision](#4-check-the-new-revision)
  - [Roll back](#roll-back)
  - [What causes Terraform drift](#what-causes-terraform-drift)
- [Recover after a subscription suspension](#recover-after-a-subscription-suspension)

## Release a change that also needs Terraform

Use these gates for an existing private Lab when an image depends on new
platform outputs or Lab settings. A successful **Validate** run and a published
Pages tour prove neither that the private configuration changed nor that the
new image serves traffic. The image workflow does **not** run these plans.

### Record the starting point

Keep one private record per environment. Start each field as **pending**.
Keep plan contents, state, input files, sign-in URLs and environment values
out of GitHub issues and public logs.

| Record | Required evidence |
| --- | --- |
| Target | Environment, confirmed subscription and backend keys, reviewed `main` SHA and successful Validate run for that SHA |
| Before | Sole active, ready revision serving traffic, exact running digest from [step 1](#1-record-the-running-image), current cap and recovery owner |
| Platform and Lab, separately | Input revision, full refresh result, intended changes vs. drift, reviewer, approval scope/time and resulting state or no-change confirmation |
| Image | Approved source, expected current digest, candidate digest from the private build, actual deployed digest and serving revision |
| Acceptance | Router and cap checks, sign-in round trip, reviewer and time, or explicit blocker and last known good revision |

Use a clean checkout on the approved private host. Confirm that the existing
backend configuration, platform inputs, Lab inputs and `image.auto.tfvars`
belong to this environment. Stop if any are missing or ambiguous: `deploy.ps1`
can create defaults on a new install. Check for unreviewed Terraform CLI or
variable overrides. Confirm private DNS, state read/lock rights and resource
refresh access before planning. Do not grant roles or change networking to
make a plan pass. See [#1009](https://github.com/michael-rechani/foundry-agent-accelerator/issues/1009)
for the separate policy-only plan and telemetry drift investigation.

### Review one root at a time

Use the existing approved backend arguments below, including any non-default
resource group, naming and region arguments for that installation. Backend
initialization requires its own approval. These are separate operator steps,
not an unattended script.

```powershell
$target = @{
  Subscription = '<subscription-id>'
  Environment = '<environment>'
  StateResourceGroup = '<state-resource-group>'
  StateAccount = '<account>'
  StateContainer = '<container>'
  ApproveBackendInitialization = $true
}
.\deploy.ps1 @target -Stage platform -PlanOnly
```

1. **Platform.** Require a successful full refresh. A summary followed by an
   access error is a failed plan. Stop on unexpected or unrelated changes,
   replacements or deletes. Do not target resources, disable refresh, or
   reuse a policy-only approval for a new output. For changes, obtain explicit
   approval for this environment and stage. Re-run that stage without
   `-PlanOnly` only under that approval. The helper creates a **new** plan:
   inspect it before typing `apply`. If anything differs, decline and seek
   fresh review. Confirm the resulting outputs in the correct remote state.
2. **Lab.** Only now run `.\deploy.ps1 @target -Stage lab -PlanOnly`.
   Check the Lab consumes that platform state. For a Router rollout compare
   the deployment keys and complete model sets in `model_router_models` with
   the proposed `WORKBENCH_ROUTER_MODELS`. Check for `router_models`
   overrides and confirm the evaluation cap is unchanged. An empty fallback
   is not evidence that the narrower bounds are active. Apply the same stop
   and reapproval rules with **separate Lab approval**. If platform outputs
   change, discard the Lab review and plan again.
3. **Image.** Re-read the running digest and revision after the configuration
   change. An environment update can create a revision without changing the
   image. Require a healthy starting point and separate rollout approval,
   then use [Deploy Lab image](#deploy-a-new-image-from-github-actions).
   Recheck `main`, Validate and the current digest before dispatch. If the
   source, environment or digest changed, stop and review again. Record the
   actual pushed digest; a previous dry run is not a pin for a later build.
4. **Acceptance.** Verify the intended digest on the sole healthy, ready
   revision serving traffic. Privately compare its Router map with the
   approved sets and `WORKBENCH_LAB_EVALUATION_CAP_USD` with the prior cap.
   With an existing non-sensitive comparison, copy a link to a specific
   baseline, candidate, case and repeat. Open it in a fresh signed-out browser
   profile and sign in. Confirm all four selections and the view survive.
   In a tab whose session has expired, request a comparison. An empty HTTP 401
   or a redirect should ask you to sign in again, not report an invalid
   configuration or a missing comparison. Reopen the copied link to recover
   the same selection after sign-in ([#1031](https://github.com/michael-rechani/foundry-agent-accelerator/issues/1031)).
   If this cannot be exercised, record **pending**, not passed. No model
   call is necessary.

If acceptance fails, stop promotion. Follow [image rollback](#roll-back) for
an image regression. That does **not** restore Terraform settings: review a
corrective plan for configuration drift, checking compatibility with the
previous image before switching back. Never undo unrelated changes.

### Rehearse the gates offline

Walk through this example without dispatching anything. The workflow's
**Dry run** below is different: it builds and pushes to a private registry.

| Simulated input | Required decision |
| --- | --- |
| Pages is green, private revision still serves the previous digest | Record the old revision; release is pending. |
| Platform shows three changes, then refresh fails | Reject the partial plan. No Lab plan, apply or rollout. |
| Platform output was approved but the new plan includes unrelated telemetry | Decline the prompt. Investigate separately and re-plan. |
| Approved platform output changes after Lab review | Invalidate the Lab plan and review against the new state. |
| Both roots verified, but the current digest no longer matches | Stop before dispatch and establish a new rollback point. |
| New image healthy, but Router set differs or sign-in loses the case | Keep acceptance open. Diagnose configuration or routing before promotion. |

## Prepare a Model Router rollback

`terraform/modules/model-router` configures Model Router via deployment PUT and
enforces fresh management-plane readback before treating a deployment as
verified. If a deployment fails mid-way, inspect the resource and Terraform
state privately rather than running targeted state edits.

To roll back from Model Router to a fixed model (`model_deployment` set,
`model_router_deployment = null`):

**Before any rollout or model change:**
1. Verify fixed-model quota and record active routes, versions, and models for
   all hosted and Lab-created agents; retain recovery versions.
2. Record `agent_creation_model`, per-profile overrides, reasoning settings,
   `prebuilt_agent_models`, and the running Lab image digest privately.
3. Define quality, latency, throttling, and cost rollback triggers.

**During approved recovery (private path only):**
1. Restore recorded hosted-agent routes (specialists before coordinators) or
   publish fixed-model versions, and update already-published Lab-created agents
   individually.
2. Restore `agent_creation_model`, `agent_creation_models`, and reasoning
   settings in Lab Terraform, and sync `prebuilt_agent_models` to active
   versions (budget accounting only).
3. If the Lab image needs recovery, run the image workflow with the recorded
   digest (Terraform ignores image updates after creation).
4. Keep Router deployed until all consumers have moved, then remove it via a
   reviewed platform plan and re-verify live routes and browser responses.

Note: `hosted-agents/deployment.py` automatically checks prior active versions
and restores the captured route on failed promotion/smoke checks (retaining the
candidate if restoration cannot be confirmed), but this is not an atomic lock
or a remedy for post-deploy regressions.

## Deploy a new image from GitHub Actions

`.github/workflows/deploy-lab.yml` (**Deploy Lab image**) performs a
single-operator, owner-authorized release on `main` after `Validate` succeeds
for the exact commit SHA. The manual dispatch requires the reviewed source SHA,
recorded current immutable image digest, and confirmation checkbox. An optional
**Dry run** checkbox stops before the Lab is changed (see
[Check the workflow with a dry run](#check-the-workflow-with-a-dry-run)).

### Which path to use

| Situation | Use |
| --- | --- |
| Platform outputs or Lab settings also change. | [Review both roots first](#release-a-change-that-also-needs-terraform). Neither image path substitutes for a plan. |
| An image-only Lab release of a `main` commit that passed `Validate`. | The workflow. It signs in without secrets, uses only the narrow **Lab image deployer** role, and restores the previous image if the new one fails. |
| You moved to a new tenant or subscription, or want to check the workflow works. | The workflow with **Dry run** ticked. |
| The workflow can't run: the `lab-deploy` variables are stale, `terraform/identity` isn't applied, the runner can't be started, or the change isn't on `main` yet. | The [manual runbook](#redeploy-the-lab-image-fast-from-the-private-runner). |

The workflow signs in as the `lab-deploy` deploy app, not as the runner's
managed identity. So the runner's identity needs no registry or Container Apps
role for the workflow. Only the manual runbook needs those temporary roles.

### Check the workflow with a dry run

Run a dry run after `terraform/identity` is applied in a tenant, and before the
first real release there. It signs in, confirms the running Lab image matches
`expected_current_image`, builds and checks the image on the runner, pushes it
to the private registry, and stops at the rollout step. It never runs
`az containerapp update`, so the Lab keeps its current image and revision. The
run summary shows the image that a real run would deploy.

1. Start the runner VM and wait for the `lab-runner` runner to show as online:

   ```powershell
   az vm start -g <runner-rg> -n <runner-vm>
   gh api repos/<owner>/<repo>/actions/runners --jq '.runners[] | {name, status, labels: [.labels[].name]}'
   ```

1. Record the running image ([step 1 of the manual runbook](#1-record-the-running-image))
   and pick the latest `main` commit that passed `Validate`.
1. Dispatch from `main` with **Dry run** ticked:

   ```powershell
   gh workflow run deploy-lab.yml --ref main `
     -f reviewed_source_sha=<main-commit-sha> `
     -f expected_current_image=<registry>.azurecr.io/workbench@sha256:<running-digest> `
     -f confirm_rollout=true -f dry_run=true
   ```

1. When the run finishes, check that the **Roll the Container App to the new image**
   step printed `Dry run: the Lab would roll from ...`, and that the Lab still
   runs the digest you recorded.

The dry run leaves one extra image tag in the registry. It is harmless; delete it
if you want a tidy registry.

**Private runner wake:** `deploy-lab.yml` does not start the runner VM. Waking
the runner is a separate owner-authorized operation using main-only `lab-deploy`
OIDC through `.github/workflows/start-private-runner.yml`. That workflow runs
only for one pinned run number and attempt, and that run has been used, so it
now refuses every dispatch. Another wake needs a reviewed change to the
workflow guard (and its test). Retiring older one-shot workflow files does not
reset the guard. The library-recording workflow is the one exception. Its
`start-runner` job starts the VM as the `lab-deploy` identity, but only after
the `library-recording` reviewer approves (see
[Permissions](permissions.md#grants-made-by-hand)). As an alternative, the operator can start the runner VM with
`az vm start` after privately reviewing its ARM ID fingerprint.

When the runner is online, `deploy-lab.yml`:
- Verifies current `main` matches the reviewed SHA and exactly one active,
  running, ready revision serves the recorded immutable digest (re-checked
  before ACR push and Container App update).
- Builds, validates, and pushes on the private runner, updates the Container
  App to the new digest, and polls until the new revision is the sole active,
  running, ready revision serving the exact pushed digest. The previous revision
  can remain active briefly while it deactivates; this is logged without marking
  the step as failed. If multiple revisions remain active when polling ends,
  the deployment fails and automatic recovery is blocked.
- Restores the recorded prior digest automatically if forward verification fails
  while the attempted revision is still identifiable, and verifies the restored
  revision (post-update recovery checks do not depend on GitHub availability).
  This does not happen if the job is canceled or times out after
  `az containerapp update`; then roll back by hand
  ([Roll back](#roll-back)).
- Serializes runs via the `deploy-lab` concurrency group (cancellation off;
  external Azure writes are not serialized).

The runner auto-deallocates after 30 idle minutes (~$0.15 compute per deploy on
`Standard_D4s_v5`).

**Terraform owns infrastructure; the workflow owns the running image.**
`workbench/infra` applies `ignore_changes` to the container image after initial
creation, so later Terraform applies never roll back the Lab image.

### Using your own fork or tenant

The release workflow is pinned to the original repository and operator. In a
fork, the `deploy` job in `.github/workflows/deploy-lab.yml` is skipped until
you change its `if:` conditions to match your repository:

- `github.repository == '<owner>/<repo>'`
- `github.repository_owner == '<owner>'`
- `github.actor_id == '<your-numeric-github-user-id>'`
- `github.workflow_ref == '<owner>/<repo>/.github/workflows/deploy-lab.yml@refs/heads/main'`

`.github/scripts/tests/test_lab_image_release.py` pins the same four strings in
`test_manual_main_only_and_no_hosted_vm_start` (lines 273-276). Change them in
the same pull request, or `Validate` fails.

`start-private-runner.yml` also only accepts one run number and attempt (the
`RUN_NUMBER` / `RUN_ATTEMPT` check in its first step). In this repository that
run is already used, and a fork has its own run numbers. Reset the guard with a
reviewed change and update `.github/scripts/tests/test_start_private_runner.py` to
match, or start the runner with `az vm start` after a reviewed fingerprint
check. Set the `lab-deploy` environment variables to your own tenant and
subscription by running [`terraform/identity`](../terraform/identity/README.md).

### One-time setup for a new subscription

Run [`terraform/identity`](../terraform/identity/README.md) (or
`./deploy.ps1 -Stage identity`) once after the Lab and runner roots. It creates
the Entra app registration with a `lab-deploy` OIDC federated credential for
`main`, least-privilege custom roles (`AcrPush`, single-app update/import,
single-VM read/start), and the `lab-deploy` GitHub environment with non-secret
variables (`AZURE_*`, `LAB_REGISTRY`, `LAB_CONTAINER_APP`, `LAB_RUNNER_*`).
Existing script-created identities can be adopted via import
([Adopt identities](../terraform/identity/README.md#adopt-identities-the-old-scripts-created)).
Keep `registry_private_endpoint_ips` in `terraform/runner` restricted to the
ACR registry/data endpoints on TCP 443, and never run pull-request workflows on
the self-hosted runner.

## Redeploy the Lab image fast from the private runner

Use this when you need new Lab code running quickly and the
[GitHub Actions workflow](#deploy-a-new-image-from-github-actions) can't run (see
[Which path to use](#which-path-to-use)). The
workflow needs the `lab-deploy` GitHub environment (variables such as
`AZURE_SUBSCRIPTION_ID` and `LAB_REGISTRY`) to point at this subscription. If it
still points at an old one, re-run [`terraform/identity`](../terraform/identity/README.md)
first, or use this page. The result is the same: a new image digest on the
running Container App. About 10 minutes, and it writes no Terraform state.

The registry is private, so `az acr build` (ACR Tasks) does not work. Build on
the runner, which reaches the registry over its private endpoint. The Lab
accepts calls only from the `snet-jumpbox` subnet of the management VNet
(rule `jumpbox-only`), so check the result from a host in that subnet, not from
the runner (it is in `snet-runner`) or your laptop. The jumpbox VM is **off by
default**, so a fresh install has no such host. Either place an approved VM in
`snet-jumpbox`, or enable the jumpbox (and optionally Bastion) in the platform
root with its explicit approval flags; see
[Optional application ingress](ingress-access.md) and
[Bastion](../terraform/bastion/README.md). Don't enable either without that
approval.

### Before you start

- Build only a commit whose `Validate` run passed:
  `gh run list --workflow Validate --commit <sha> --json status,conclusion`.
- The runner needs its repo checkout on `main` (at `<runner-checkout-path>`),
  Docker, PowerShell, and Azure CLI signed in as its managed
  identity. See [Private runner](../terraform/runner/README.md).
- The runner's identity can only read and deallocate itself. Grant these
  temporary roles **before you start the runner** (the identity caches tokens
  for up to 24 hours; see [step 1](lab-deployment.md#1-confirm-prerequisites-and-state-ownership)),
  and remove them when you finish:

  | Role | Scope | Why |
  | --- | --- | --- |
  | `AcrPush` | The Lab registry | Push and verify the image. |
  | `Contributor` | The Lab resource group | Update the Container App. The custom **Lab image deployer** role from `terraform/identity` is the narrower choice once that stage is applied. |

- The runner deallocates itself after 30 idle minutes. Run the steps back to back.

### 1. Record the running image

This is your rollback point. Run it from any machine with Azure access:

```powershell
az containerapp show -g <lab-rg> -n <lab-app> --query "{image:properties.template.containers[0].image, revision:properties.latestReadyRevisionName}" -o json
```

Save the full `...workbench@sha256:<digest>` value. Don't delete that digest from
the registry.

### 2. Build and push on the runner

Run this on the runner (for example with
`az vm run-command invoke -g <runner-rg> -n <runner-vm> --command-id RunShellScript --scripts "@build-lab.sh"`):

```bash
cd <runner-checkout-path>   # the runner's checkout of this repository
git fetch -q origin main && git checkout -q -f main && git reset -q --hard origin/main
sha=$(git rev-parse --short=12 HEAD)
pwsh -NoProfile -File workbench/scripts/build.ps1 -Private \
  -Subscription <subscription-id> -Registry <registry> -Tag "deploy-$sha-$(date -u +%Y%m%d%H%M)"
```

Putting the commit in the tag means the next person can tell which code an image
holds. The script builds, checks the imports as a non-root user, pushes, and
pulls the image back by digest. Copy the last lines:
`<registry>.azurecr.io/workbench@sha256:<new-digest>` and
`PRIVATE_BUILD_PUSH_AND_PULL_VERIFIED=True`. If the second line is missing,
stop.

### 3. Roll the Container App to the new image

Run this on the runner or any machine with the roles above. Use the digest, never a tag:

```powershell
az containerapp update -g <lab-rg> -n <lab-app> `
  --image <registry>.azurecr.io/workbench@sha256:<new-digest> `
  --query properties.latestRevisionName -o tsv
```

The app runs one revision at a time. Azure starts the new revision, waits for its
`/healthz` probe, then moves traffic and retires the old one. Nothing else
changes.

### 4. Check the new revision

Wait until the new revision is ready (usually 1 to 2 minutes):

```powershell
az containerapp revision list -g <lab-rg> -n <lab-app> --query "[].{name:name, active:properties.active, health:properties.healthState, running:properties.runningState, image:properties.template.containers[0].image}" -o table
az containerapp show -g <lab-rg> -n <lab-app> --query "{latestReady:properties.latestReadyRevisionName, latest:properties.latestRevisionName}" -o json
```

You want `latestReady` equal to the new revision name, `health` `Healthy`,
`running` `Running` (or `RunningAtMaxScale` when min and max replicas are both 1),
and the image ending in `<new-digest>`.

Then check the Lab itself from a host in `snet-jumpbox` (see above). [`demo-check.ps1`](../workbench/scripts/demo-check.ps1)
only reads: it makes no model calls and costs nothing. It checks `/healthz`, the
agent list, the agent library, and `/api/health/dependencies`:

```powershell
$fqdn = az containerapp show -g <lab-rg> -n <lab-app> --query properties.configuration.ingress.fqdn -o tsv
az vm run-command invoke -g <jumpbox-rg> -n <jumpbox-vm> --command-id RunPowerShellScript `
  --scripts "@workbench/scripts/demo-check.ps1" --parameters "BaseUrl=https://$fqdn" `
  --query "value[0].message" -o tsv
```

Read the output top to bottom: no line should say `FAIL`, and it ends with
`Ready to present.` Run only one
run-command at a time per VM; on a `Conflict` error wait 30 seconds and retry.
To also see how fast it answers, run
[Check Lab speed from the jumpbox](lab-diagnostics.md#check-lab-speed-from-the-jumpbox).
When you are done, remove the temporary roles from the runner identity.

### Roll back

Point the app back at the digest you saved in [step 1](#1-record-the-running-image),
then repeat [step 4](#4-check-the-new-revision):

```powershell
az containerapp update -g <lab-rg> -n <lab-app> `
  --image <registry>.azurecr.io/workbench@sha256:<previous-digest> `
  --query properties.latestRevisionName -o tsv
```

This is the same call the GitHub workflow uses to restore the previous image, and
it needs only the `Contributor` role (no build). Rolling back doesn't undo
anything in Cosmos DB or in the agents.

### What causes Terraform drift

`az containerapp update --image` does **not** cause drift. In
`workbench/infra/main.tf` the Container App ignores changes to its image
(`lifecycle.ignore_changes`) and reads `image_digest` only when it first creates
the app. So a later `terraform apply` never rolls the image back or forward, and
`./deploy.ps1 -Stage lab` doesn't change the running image.

Drift appears when you change anything else Terraform sets on the app, from the
CLI or the portal:

- Environment variables (`--set-env-vars`, `--replace-env-vars`) and secrets.
- CPU, memory, and the minimum and maximum replica count.
- Ingress, the IP allow-list, and health probes.
- Tags, registry settings, and the managed identity.

The next `terraform plan` shows these as changes, and `apply` puts them back. Make
those edits in `workbench/infra` and apply them with Terraform instead.
`./deploy.ps1 -Stage image` rewrites the local `image.auto.tfvars`; that is
harmless because Terraform ignores it after creation.

## Recover after a subscription suspension

If Azure suspends Container Apps compute (app/environment reports `Failed` and
`ManagedClusterSuspended` with zero replicas while cached `az account show`
still says `Enabled`), do **not** taint or destroy the app:

1. Confirm live subscription state is `Enabled` via ARM:

   ```powershell
   az rest --method get --url "https://management.azure.com/subscriptions/<subscription_id>?api-version=2022-12-01" --query state
   ```

2. Trigger re-evaluation on the environment, then the app, preserving
   `local.tags` from `workbench/infra/main.tf` to avoid drift (repeat the
   environment PATCH once if it stays `Failed`):

   ```powershell
   az rest --method patch --url "https://management.azure.com/subscriptions/<subscription_id>/resourceGroups/<resource_group>/providers/Microsoft.App/managedEnvironments/<environment>?api-version=2024-03-01" --body '{"tags":{"workload":"foundry-workbench","managed-by":"terraform"}}'
   az rest --method patch --url "https://management.azure.com/subscriptions/<subscription_id>/resourceGroups/<resource_group>/providers/Microsoft.App/containerApps/<app>?api-version=2024-03-01" --body '{"tags":{"workload":"foundry-workbench","managed-by":"terraform"}}'
   ```

3. Verify `provisioningState == Succeeded`, `runningStatus == Running`, and 1
   healthy replica at 100% traffic, then run [step 7](lab-deployment.md#7-verify-the-deployed-application).
4. If Front Door is enabled, check its endpoint state
   ([Operate and recover the draft Front Door](ingress-access.md#operate-and-recover-the-draft-front-door)).

Keep private backups of ignored files (`dev.tfvars`, `backend.hcl`,
`image.auto.tfvars`, allowed IPs, and Terraform state).

## Related content

- [Deploy the Lab: fresh install](lab-deployment.md)
- [Day 2 operations](day-2.md) · [Upgrade the Lab](upgrading.md)
- [Lab diagnostics, alerts, and caching](lab-diagnostics.md)
- [Model retirement and quota](model-retirement-and-quota.md)
