# Deploy the Lab

[Home](../README.md) / [Docs](README.md) / [The Lab](../workbench/README.md) / Deploy

This page is part of the [Lab guide](../workbench/README.md). It's the runbook
for deploying the Lab with the Terraform root in `workbench/infra`. To run the
Lab on your own machine without Azure, use
[Local development](../workbench/README.md#local-development) instead. For the
whole path from an empty subscription to a first reply, start with
[Zero to first reply](zero-to-first-reply.md). After the Lab is running, see
[Day 2 operations](day-2.md).

## In this guide

- [1. Confirm prerequisites and state ownership](#1-confirm-prerequisites-and-state-ownership)
- [2. Configure and initialize](#2-configure-and-initialize)
- [3. Bootstrap only a new Lab](#3-bootstrap-only-a-new-lab)
- [4. Build and select an immutable image](#4-build-and-select-an-immutable-image)
- [5. Plan and review the image rollout](#5-plan-and-review-the-image-rollout)
- [6. Apply the approved plan and clean up](#6-apply-the-approved-plan-and-clean-up)
- [7. Verify the deployed application](#7-verify-the-deployed-application)
- [Prepare a Model Router rollback](#prepare-a-model-router-rollback)
- [Deploy a new image from GitHub Actions](#deploy-a-new-image-from-github-actions)
  - [Which path to use](#which-path-to-use)
  - [Check the workflow with a dry run](#check-the-workflow-with-a-dry-run)
- [Redeploy the Lab image fast from the private runner](#redeploy-the-lab-image-fast-from-the-private-runner)
  - [Before you start](#before-you-start)
  - [1. Record the running image](#1-record-the-running-image)
  - [2. Build and push on the runner](#2-build-and-push-on-the-runner)
  - [3. Roll the Container App to the new image](#3-roll-the-container-app-to-the-new-image)
  - [4. Check the new revision](#4-check-the-new-revision)
  - [Roll back](#roll-back)
  - [What causes Terraform drift](#what-causes-terraform-drift)
- [Recover after a subscription suspension](#recover-after-a-subscription-suspension)

## Deployment

`deploy.ps1` orchestrates preflight checks, state backend, platform, Lab
foundation, private image build, Lab rollout, and verification. With no
`-Stage`, it runs `preflight`, `platform`, `lab-foundation`, `image`, `lab` and
`verify`. `bootstrap`, `runner`, `identity` and `agents` run only when you name
them. Each Terraform
stage prints its plan and applies only after you type `apply`; `-PlanOnly`
stops at the first stage with changes and skips image builds, runtime checks,
and agent publication. Because the state account is private, run all stages
after bootstrap from an authorized private-network host. Check the
[Before you start](../README.md#before-you-start) table first.

### Stage order on a fresh clone

Don't start with `-Stage preflight`. Preflight needs
`terraform/terraform.tfvars.json`, which is ignored by Git and only
[`scripts/prepare-fresh-install.ps1`](../scripts/prepare-fresh-install.ps1)
writes. That script needs the blob Private DNS zone ID that bootstrap creates.
Once the prepared JSON inputs exist, `deploy.ps1` refuses `-Stage bootstrap`.
So the order is:

1. In a **retained working copy**, run `-Stage bootstrap` (no preflight).
   Record bootstrap's `blob_private_dns_zone_id` output.
2. In a **clean checkout**, run `scripts/prepare-fresh-install.ps1` with that
   zone ID (see [Fresh install: reduced-size profile](#fresh-install-reduced-size-profile)).
3. In that clean checkout, run `-Stage preflight`, then the later stages. If no
   host can reach the private state backend yet, run `-Stage platform -LocalState`
   first, as in [bootstrap's private-access sequence](../terraform/bootstrap/README.md#fresh-subscription-staged-private-access).

For a fresh subscription without a private host, follow
[bootstrap's private-access sequence](../terraform/bootstrap/README.md#fresh-subscription-staged-private-access):
bootstrap locally, establish the approved private host and state ownership,
then continue from that host. Using `-LocalState` for an initial platform apply
and migrating later is a separate reviewed maintenance exception (`deploy.ps1`
never migrates local state). The GitHub runner is the default state writer;
document any non-runner exception, and never use a public backend fallback. For
existing platforms, see
[Adopt an existing platform](../terraform/bootstrap/README.md#adopt-an-existing-platform).

```powershell
# 1. Retained working copy: bootstrap only (no preflight).
./deploy.ps1 -Subscription '<subscription-id>' -StateAccount '<approved-account>' `
  -StateContainer '<approved-container>' -Stage bootstrap
# 2. Clean checkout: write the inputs with scripts/prepare-fresh-install.ps1 (below).
# 3. Clean checkout: preflight, then the rest after separate state and private-host approvals.
./deploy.ps1 -Subscription '<subscription-id>' -Stage preflight
./deploy.ps1 -Subscription '<subscription-id>' -StateAccount '<approved-account>' `
  -StateContainer '<approved-container>' -StateResourceGroup '<approved-group>' `
  -ApproveBackendInitialization -Stage platform -PlanOnly
```

`-StateResourceGroup` defaults to `rg-tfstate`, the resource group that
`terraform/bootstrap` creates. Pass it only if you changed `resource_group_name`
there. The stages that use the state backend also need `-StateAccount` and
`-StateContainer`.

The helper creates missing ignored input files (`backend.hcl`, `terraform.tfvars`,
`dev.tfvars`) without overwriting existing ones. New non-`dev` registry names
include a subscription+environment hash (`dev` preserves its original name).
Before initializing, the helper verifies via ARM that the state account disables
public and shared-key access, the container exists with anonymous access off,
private DNS is in place, and no conflicting `backend.hcl` or local state exists.
Confirm unused state keys separately; `-ApproveBackendInitialization` only
acknowledges state access.

Three more stages are opt-in, like `bootstrap`:

```powershell
# Runner needs explicit backend flags plus reviewed NAT and RFC1918 endpoint allowlists.
./deploy.ps1 -Subscription '<subscription-id>' -Stage runner -ApproveSharedEgress `
  -RunnerNatGatewayName '<existing-approved-nat>' `
  -RegistryPrivateEndpointIps '<registry-ip>', '<registry-data-ip>' `
  -FoundryPrivateEndpointIps '<foundry-ip>' `
  -StateBackendPrivateEndpointIps '<backend-ip>'
./deploy.ps1 -Subscription '<subscription-id>' -Stage identity             # Entra apps, roles, GitHub env
./deploy.ps1 -Subscription '<subscription-id>' -Stage agents -Agent <name> # billable
```

`runner` requires `-RunnerSshPublicKeyPath` (public key only). `identity` needs
Entra app/RBAC rights and `GITHUB_TOKEN` or signed-in `gh` repo admin. `verify`
skips billable model calls unless `-IncludeAgentCall` is passed.

### Fresh install: reduced-size profile

This profile picks smaller sizes where the code allows it. It is not a
low-cost option: the private Container Registry and the platform services still
have fixed monthly costs ([cost guide](lab-configuration-and-cost.md)).
[`prepare-fresh-install.ps1`](../scripts/prepare-fresh-install.ps1) is an
offline input writer for verified **new** installations only. It refuses
existing local inputs, backend files, or initialized roots, and requires a
reviewed bootstrap-owned blob Private DNS zone ID:

1. If no approved backend/zone exists, run bootstrap in a **retained bootstrap
   working copy** and preserve its state/inputs there.
2. Record the approved `blob` Private DNS zone ID from bootstrap outputs.
3. Run the generator from a **separate clean checkout** of the reviewed source:

```powershell
./scripts/prepare-fresh-install.ps1 -ConfirmNewInstallation `
  -Subscription '<subscription-id>' -StateAccount '<approved-account>' `
  -StateContainer '<approved-container>' -StateResourceGroup '<approved-group>' `
  -BlobPrivateDnsZoneId '<reviewed-bootstrap-owned-zone-resource-id>' `
  -MonthlyBudget <operator-amount-in-billing-currency> `
  -BudgetRecipient '<operator-email>' -BudgetStartDate '<YYYY-MM-01T00:00:00Z>'
```

4. In that checkout, run `-Stage preflight` (it needs the
   `terraform/terraform.tfvars.json` this script wrote), then the later stages
   explicitly. The default stage set doesn't include `bootstrap`. Never name
   `-Stage bootstrap` in this checkout: `deploy.ps1` refuses it whenever the
   prepared JSON inputs exist.

By default, `terraform/terraform.tfvars.json` selects single-region `westus3`,
Basic Search (1 replica, the `ai_search_sku = "basic"` override), `model_deployment = null`,
and leaves `model_router_deployment` unset, so Terraform's default cost-capped
Model Router applies (`model-router`, non-Preview, `GlobalStandard`, `$0` idle;
see `model_router_deployment` in [`terraform/variables.tf`](../terraform/variables.tf)
for the model list and the default capacity of `250`). `workbench/infra/dev.tfvars.json` inherits
`model-router` (`agent_creation_model = null`), keeps authoring off, and sets
the resource-group `lab_budget` alert (delayed notification, not a spend cap;
does not cover separate backend/runner groups). Pass `-DisableModelRouter` (and
optionally `-ModelCapacity`) to pin `gpt-4.1-mini` (`2025-04-14`,
`GlobalStandard`) instead. Never copy this profile onto an existing deployment
(Basic Search SKU changes replace the service and drop indexes). Private ACR
and platform services still incur fixed costs.

Quota preflight evaluates effective JSON inputs (`terraform/terraform.tfvars.json`,
including default `model-router` and any `model_router_triage_deployment`) and
fails closed on missing/insufficient quota, HCL/env overrides (`TF_VAR_*`,
`TF_CLI_ARGS*`), or unresolved Router capacity.

### Fresh-install approval and acceptance gates

Preparing inputs does not authorize live Azure changes. Authorize subscription,
backend ownership, networking, plans, image push, identity setup, agent
publication, and billable checks separately.

Platform defaults omit the jumpbox (no `nat-jumpbox`). The `runner` stage
requires an already-provisioned NAT gateway (verified via ARM), shared-egress
approval, and nonempty RFC1918 endpoint allowlists (outbound HTTPS only; no
data access). For zero-jumpbox fresh installs where `runner` runs before
`lab-foundation`, apply `lab-foundation` first to collect the Lab ACR `registry`
and `data` private endpoint IPs, update `registry_private_endpoint_ips` in
`terraform/runner/dev.tfvars`, and re-apply `runner` before `-Stage image`.

Track readiness across distinct gates:

| Status | Required evidence |
| --- | --- |
| Inputs prepared | Reviewed source and ignored inputs only. |
| Infrastructure installed | Approved private resources, immutable image, and healthy `/healthz`. |
| Agent-ready | Explicitly published flagship agents and verified routes (billable approval). |
| Authoring-ready | Operator key or Entra creator allowlist configured, project-scoped **Foundry User** verified (confirmed sufficient without Foundry Project Manager in [permissions](permissions.md#test-whether-the-lab-needs-foundry-project-manager)), and live create/invoke/delete passed. |
| Demo-ready | Approved synthetic end-to-end scenario passes with retained evidence. |

Hosted CI runs `workbench/scripts/build.ps1 -SmokeOnly` (allowlisted context,
non-root imports without Docker networking, static frontend checks; no Azure
push). On a fresh install, publish the four flagship agents before `verify` so
`/api/health/dependencies` reports `foundry: ready` (defaults to Model Router,
or pass `-AgentModel '<deployment>'`):

```powershell
./deploy.ps1 -Subscription '<subscription-id>' -StateAccount '<state-account>' -StateContainer '<state-container>' -Stage agents -Agent flagship
```

The manual steps below match `deploy.ps1` and serve as the detailed runbook.

### 1. Confirm prerequisites and state ownership

The Foundry project comes from the platform stage, so you don't need one before
you start. Agents are published later with `-Stage agents` (billable) and aren't
needed to deploy the Lab. You do need the items in the
[Before you start](../README.md#before-you-start) table: authenticated Azure
access, Terraform 1.16.4, and an approved private-network path to the private
state backend and workload. `winget install Hashicorp.Terraform` now installs
1.17.x, which fails the pin; see
[install Terraform 1.16](tool-versions.md#install-terraform-116).

- **Telemetry deployments:** When `enable_front_door = true` and
  `enable_telemetry = true` (the Lab default), `Azure/avm-res-cdn-profile/azurerm`
  creates an empty subscription-scope telemetry deployment. Platform AVM
  telemetry is off by default. Set `enable_telemetry = false` when running
  with a resource-group-scoped identity
  ([Not assigned by this repository](permissions.md#not-assigned-by-this-repository)).
- **Managed identity token cache:** Grant temporary roles before starting a
  runner VM. IMDS caches tokens up to 24 hours; after a late grant, deallocate
  and start the VM before retrying, and remove temporary grants afterward.
- **State isolation and locking:** Lab infrastructure uses its own state key
  (`ai-foundry/workbench-<env>.tfstate`), separate from platform state
  (`ai-foundry/<env>.tfstate`), where `<env>` is your environment (`dev` by
  default), with Entra auth, blob-lease locking, versioning,
  soft-delete, and disabled public/shared-key access. Note that locked AzureRM
  plans update state-blob lock metadata and ETags (creating retained blob
  versions); verify state contents and post-lock metadata rather than expecting
  an unchanged ETag.
- **State safety:** For deliberate local-to-remote migrations, verify the target
  key is unused, use `init -migrate-state -backend-config=backend.hcl`, compare
  lineage and resource IDs, and keep local backups. Stop if any plan tries to
  recreate existing resources. Keep secrets in Azure Key Vault; runtime access
  is keyless managed identity.

### 2. Configure and initialize

Create or review local `workbench/infra/dev.tfvars` and `backend.hcl` from
their `.example` templates (never commit them, or a local `backend_override.tf`).

- **Platform state wiring:** Set `platform_state` in `dev.tfvars` (or `{}` for
  the `terraform/bootstrap` defaults) so the Lab reads resource group, VNet,
  Foundry, Cosmos DB, and AMPLS names from platform outputs via Entra ID.
  Explicit overrides in `dev.tfvars` take precedence. If neither an override
  nor the platform state supplies `monitor_private_link_scope_name`, the Lab
  warns and falls back to `ampls-aifnd-dev`. That fallback is only correct for
  `base_name` `aifnd` and environment `dev`; for any other name, set
  `monitor_private_link_scope_name`. The default state resource group is
  `rg-tfstate` (`platform_state.resource_group_name`).
- **Canonical inputs (operator only):** If you keep one canonical
  `<env>.tfvars` (everything except `image_digest`) alongside the private state
  blob, download it before planning so stale local files never drop agent
  creation, secrets, or alerts. Skip this if you don't keep such a copy; the
  blob name below is your own convention:

```powershell
az storage blob download --auth-mode login --subscription '<state-subscription-id>' --account-name '<state-account>' --container-name '<state-container>' --name '<state-key-prefix>/workbench-<env>.tfvars' --file workbench/infra/dev.tfvars
terraform -chdir=workbench/infra init -backend-config=backend.hcl
terraform -chdir=workbench/infra validate
```

Upload the updated file after reviewed input changes.

### 3. Bootstrap only a new Lab

Skip if the Lab registry already exists. Never run `bootstrap_only=true`
against an existing app (`prevent_destroy` guards the Container App, and
`deploy.ps1` inspects `terraform show -json` before allowing foundation mode):

```powershell
$plan = Join-Path $env:TEMP ("ai-foundry-lab-bootstrap-" + [guid]::NewGuid().ToString("N") + ".tfplan")
terraform -chdir=workbench/infra plan -var-file=dev.tfvars -var=bootstrap_only=true "-out=$plan"
terraform -chdir=workbench/infra show "$plan"
```

Review and apply with step 6, then continue to step 4.

### 4. Build and select an immutable image

`workbench/scripts/build.ps1 -Private` stages only `.dockerignore`-allowed
files: every top-level `*.py` module (except tests and `verify_private.py`),
`agent_runtime/`, `agent_templates/agents/*.json`, and vendored
`basic_agent_source/` (verified against `hosted-agents/basic-responses-agent/`
by `test_image_context.py`). New package directories need matching Dockerfile,
`.dockerignore`, and `build.ps1` entries. Both Docker stages and CI containers
pin base-image digests (refresh deliberately for security patches).

Run from an authorized private-network host with Linux Docker (or Podman as
`docker`), Azure CLI, registry push/pull RBAC, and private DNS to ACR. The
helper validates imports as non-root, verifies digest parity (or config digest
on Podman), and pulls back by immutable digest:

```powershell
./workbench/scripts/test-build.ps1  # offline mocked check
./workbench/scripts/build.ps1 -Private -Subscription '<workload-subscription-id>' -Registry '<registry-name>' -Tag '<unique-release-tag>'
```

Record the returned digest and prior recovery image. Terraform reads
`image_digest` only on initial creation (via local
`workbench/infra/image.auto.tfvars` from
[`image.auto.tfvars.example`](../workbench/infra/image.auto.tfvars.example);
mutable tags are rejected). For subsequent image updates on an existing Lab,
use [Deploy a new image from GitHub Actions](#deploy-a-new-image-from-github-actions).

**Fallback without a private Docker engine (requires explicit public-resource approval):**
Build in a temporary authenticated Basic ACR (admin user & anonymous pull off)
via `build.ps1` without `-Private`, validate as non-root with `az acr run`
(`entryPoint: python`, `workingDirectory: /app`), import into the private ACR
by digest (`az acr import --name '<registry>' --registry '<temp-id>' --source 'workbench@<digest>' --image 'workbench:<tag>'`),
verify from the private host, and delete the temporary registry.

**Optional: SBOM and provenance.** Add `-Attest` to the `-Private` command to
push the image with an SBOM and build provenance
(`docker buildx build --sbom=true --provenance=mode=max`). The script pulls the
image back, re-runs the import check on it, and fails unless both attestations
are on the pushed digest. It then prints `IMAGE_SBOM_AND_PROVENANCE_VERIFIED=True`.

- It's off by default. `deploy.ps1` and the GitHub Actions deploy don't use it.
- It needs Docker with `buildx` and either a `docker-container` builder or the
  containerd image store. Podman and the classic builder can't write
  attestations. The runner installs only `docker.io`, so it has no `buildx`.
- The pushed digest is an image index, so it differs from a plain build of the
  same source. Try it in a test registry before you roll it to the Lab.
- The SBOM covers the final image stage only.

Read the attestations from the registry with:

```powershell
docker buildx imagetools inspect '<registry>.azurecr.io/workbench@sha256:<digest>' --format '{{ json .SBOM.SPDX }}'
docker buildx imagetools inspect '<registry>.azurecr.io/workbench@sha256:<digest>' --format '{{ json .Provenance.SLSA }}'
```

### 5. Plan and review the image rollout

```powershell
$plan = Join-Path $env:TEMP ("ai-foundry-lab-" + [guid]::NewGuid().ToString("N") + ".tfplan")
terraform -chdir=workbench/infra plan -var-file=dev.tfvars "-out=$plan"
terraform -chdir=workbench/infra show "$plan"
```

Verify the exact digest and confirm no unintended resource recreation.

### 6. Apply the approved plan and clean up

Applying a saved plan has no prompt — run only after reviewing step 3 or 5:

```powershell
try {
	terraform -chdir=workbench/infra apply "$plan"
	if ($LASTEXITCODE -ne 0) { throw "Apply failed; inspect state before replanning" }
} finally {
	Remove-Item -LiteralPath $plan -Force -ErrorAction SilentlyContinue
}
```

Always delete saved `.tfplan` files (even failed/abandoned ones) because they
can contain sensitive values.

### 7. Verify the deployed application

Retrieve `private_url` through an authorized private path and open it from an
approved source subnet (see [Access](lab-pages-and-access.md#access)). By
default (`entra_auth_enabled = false`), the Lab has shared history and no
sign-in; use fictional inputs only.

```powershell
terraform -chdir=workbench/infra output -raw private_url
./workbench/scripts/test-private.ps1 -BaseUrl '<verified-private-url>'   # billable sample + Cosmos CRUD; add -SkipAgentCall to skip model call
python workbench/verify_private.py --base-url '<verified-private-url>'   # read-only config & cached dependency check
```

When `entra_auth_enabled = true`, EasyAuth redirects unauthenticated calls
(except `/healthz`), so verify via a signed-in browser on the approved ingress
path or run `verify_private.py --loopback` inside the container via approved
console access (remove the temporary helper afterward; loopback does not verify
browser ingress). Successful private HTTPS, agent execution (with specialist
receipts when configured), and Cosmos CRUD are all required; mocked browser
tests do not replace live verification.

Terraform owns runtime environment settings (`WORKBENCH_*`, allowlists,
endpoints, managed identity) and Cosmos data-plane resources; the runtime never
creates them.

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
| A normal Lab release of a `main` commit that passed `Validate`. | The workflow. It signs in without secrets, uses only the narrow **Lab image deployer** role, and restores the previous image if the new one fails. |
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
  This does not happen if the job is cancelled or times out after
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

`.github/scripts/test_lab_image_release.py` pins the same four strings in
`test_manual_main_only_and_no_hosted_vm_start` (lines 273-276). Change them in
the same pull request, or `Validate` fails.

`start-private-runner.yml` also only accepts one run number and attempt (the
`RUN_NUMBER` / `RUN_ATTEMPT` check in its first step). In this repository that
run is already used, and a fork has its own run numbers. Reset the guard with a
reviewed change and update `.github/scripts/test_start_private_runner.py` to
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
  for up to 24 hours; see [step 1](#1-confirm-prerequisites-and-state-ownership)),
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
   healthy replica at 100% traffic, then run [step 7](#7-verify-the-deployed-application).
4. If Front Door is enabled, check its endpoint state
   ([Operate and recover the draft Front Door](ingress-access.md#operate-and-recover-the-draft-front-door)).

Keep private backups of ignored files (`dev.tfvars`, `backend.hcl`,
`image.auto.tfvars`, allowed IPs, and Terraform state).

## Related content

- [The Lab](../workbench/README.md)
- [Zero to first reply](zero-to-first-reply.md) · [Day 2 operations](day-2.md) · [Tool versions](tool-versions.md)
- [Lab configuration, storage, and cost](lab-configuration-and-cost.md)
- [Lab diagnostics, alerts, and caching](lab-diagnostics.md)
- [Private deployment runbook](private-deployment.md)
- [Permissions reference](permissions.md)
- [Documentation index](README.md)
