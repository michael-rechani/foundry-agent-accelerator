# Remove the Lab

[Home](../README.md) / [Docs](README.md) / [Day 2](day-2.md) / Remove the Lab

> [!NOTE]
> **Status:** this runbook is written from the code (Terraform, the roots'
> READMEs and the workflows). It has not been exercised on a live environment
> yet. No full teardown has been run, and the repo has no destroy script or
> workflow. Read it as a checklist to plan from. Get owner approval before any
> step that deletes something.

This page lists what a full teardown has to touch, in what order, what
Terraform will refuse to delete, what it leaves behind, and what keeps costing
money if you stop partway.

> [!WARNING]
> Don't delete the platform resource group in the portal as a shortcut. It skips
> Terraform's `prevent_destroy` guards on purpose, leaves stale state behind,
> and still leaves soft-deleted accounts to purge. The repo doesn't document
> that path. If you want it, the owner must decide it explicitly.

## Before you start

- [ ] Owner approval for the teardown, in writing.
- [ ] You exported anything you need to keep: Cosmos DB records
  ([Restore Cosmos DB](restore-cosmos.md) lists what lives there), evidence files,
  and the private copies of `dev.tfvars`, `backend.hcl` and
  `terraform.tfvars.json`.
- [ ] You listed every root you applied. Each root has its own state key (below).
  Roots you never applied have nothing to remove.
- [ ] You know the private host you will run from, and that the GitHub runner is
  the default Terraform state writer. A person writing state from a jumpbox
  needs a documented exception ([state access](../terraform/github-state-access/README.md)).

## Resources Terraform won't delete

`prevent_destroy = true` makes `terraform destroy` and any plan that replaces
the resource fail. There are 23 such blocks in the repo (some are gated by
`count` or `for_each`). Find them with:

```powershell
git grep -n "prevent_destroy" -- "*.tf"
```

| Root | Resource | File |
| --- | --- | --- |
| Platform (`terraform/`) | Log Analytics workspace `azapi_resource.platform_logs` | `keyless-accounts.tf` |
| | Cosmos DB account `azapi_resource.cosmos` | `keyless-accounts.tf` |
| | Agent storage `azapi_resource.agent_storage` and its private endpoint | `keyless-storage.tf` (2 blocks) |
| | Private DNS zones `azurerm_private_dns_zone.this` | `network.tf` |
| | State-backend private endpoint `azurerm_private_endpoint.terraform_state` (only if set) | `state-backend-endpoint.tf` |
| | Jumpbox VM `azapi_resource.jumpbox` and `jumpbox_vm_access` (only if enabled) | `jumpbox.tf` (2 blocks) |
| Lab (`workbench/infra`) | Container App `azurerm_container_app.this` | `main.tf` |
| | Cosmos DB database and container `history` | `history.tf` (2 blocks) |
| | Cosmos DB container `evaluation_runs` (only if durable evaluation storage is on) | `lab-evaluations.tf` |
| | Lab Log Analytics workspace `azapi_resource.logs` | `monitoring.tf` |
| Bastion (`terraform/bastion`) | Subnet, public IP, Bastion host | `main.tf` (3 blocks) |
| Monitoring (`terraform/monitoring`) | Application Insights `azapi_resource.insights` | `main.tf` |
| Runner (`terraform/runner`) | Runner subnet | `main.tf` |
| Runner plan access | Reader role assignments `azurerm_role_assignment.reader` | `main.tf` |
| Bootstrap (`terraform/bootstrap`) | Shared blob DNS zone, state storage account, state container, state private endpoint | `main.tf` (4 blocks) |

That is 8 + 5 + 3 + 1 + 1 + 1 + 4 = 23 blocks.

The roots' READMEs say what to do instead of bypassing a guard: use a
**separately reviewed deletion process**
([Bastion](../terraform/bastion/README.md), [runner](../terraform/runner/README.md#remove-the-runner)).
Don't use `terraform state rm`, targeted state edits or `-target` to get around
a guard.

### Review and apply one destroy plan at a time

1. For the current root only, prepare a reviewed maintenance commit that
   removes `prevent_destroy` from the blocks scheduled for deletion. Name the
   affected addresses and the environment in the review. Keep the resource
   blocks, state addresses and unrelated guards intact. Do not roll the
   unguarded configuration out to other environments.
2. At the reviewed revision, verify the backend subscription and key, preserve
   a protected state snapshot, and run `terraform plan -destroy -out=<protected-plan-path>`
   from that root with its retained deployment inputs (pass `-var-file` for
   inputs not loaded automatically). Use the approved runner
   until the handoff below, then use the named operator on the independent
   private host. For bootstrap's final plan, use the verified local backend.
3. Have the owner review `terraform show <protected-plan-path>` and approve
   the exact plan before running `terraform apply <protected-plan-path>` from
   the same revision, root and approved identity. Stop if the plan would delete
   shared resources, resources out of scope, or any dependency still needed by
   a later root. Refresh approval if the plan or inputs change.
4. Verify the root's resources and state after applying. Do not advance if the
   apply was partial or the next root cannot still use its backend. Keep the
   plans and backups access-restricted; never commit them or upload them to CI.
   Leave guards intact in the normal deployment configuration.

## State and backends

Every root keeps its state in the one private storage account that
`terraform/bootstrap` creates, under the `ai-foundry/` prefix
([Terraform README](../terraform/README.md)):

| Root | State key |
| --- | --- |
| `terraform/bootstrap` | local first, then `ai-foundry/bootstrap.tfstate` |
| `terraform` (platform) | `ai-foundry/dev.tfstate` |
| `workbench/infra` (Lab) | `ai-foundry/workbench-dev.tfstate` |
| `terraform/bastion` | `ai-foundry/bastion-dev.tfstate` |
| `terraform/monitoring` | `ai-foundry/monitoring-dev.tfstate` |
| `terraform/runner` | `ai-foundry/runner-dev.tfstate` |
| `terraform/identity` | `ai-foundry/identity-dev.tfstate` |
| `terraform/github-state-access` | `ai-foundry/state-access-dev.tfstate` |
| `terraform/runner-plan-access` | `ai-foundry/runner-plan-access-dev.tfstate` |

The state account has versioning, 90-day blob soft-delete and 7-day container
soft-delete ([bootstrap](../terraform/bootstrap/README.md)). So even after you
delete it, state can be recovered for a while, and state files hold resource IDs.
Delete the bootstrap root **last**, because every other root needs it to read and
write its state.

## Order

Work from the top down. Each step is a separate reviewed and approved change.
After each one, check the remaining roots' plans still make sense.

1. **Add-ons.**
   - Knowledge search: turn retrieval off first, then save a destroy plan and
     run it through `addons/plan_check.py` ([Tear down](../addons/knowledge-search/DEPLOY.md#tear-down)).
     Its live teardown has not been tested either.
   - Code interpreter: route traffic back first. It creates no Azure resources
     ([Tear down](../addons/code-interpreter/DEPLOY.md#tear-down)).
1. **Agents.** Hosted agents and Lab-created agents run on billable runtimes.
   Route traffic back, confirm nothing references a version, then delete it
   ([Publication, recovery, and deletion](agent-creation.md#publication-recovery-and-deletion),
   [Roll back and recover](../hosted-agents/README.md#roll-back-and-recover)).
   Delete a candidate only after a fresh route read shows nothing uses it.
1. **GitHub access and identity.** `terraform/identity` has no `prevent_destroy`
   block. Plan a destroy for it to remove the apps, federated credentials, custom
   roles and GitHub environments listed below. Only do this once you no longer need
   the Lab image workflow or library recording.
1. **Lab** (`workbench/infra`). The Container App, the `workbench` Cosmos DB
   database and container, the Lab workspace and alerts. Do this while the
   platform state still exists, because the Lab reads the platform's outputs.
1. **Monitoring and Bastion** (`terraform/monitoring`, `terraform/bastion`).
   Bastion bills continuously while it exists, so remove it early if you stop
   partway. Its subnet lives in the platform's network.
1. **Runner access and the runner** (`terraform/runner-plan-access`,
   `terraform/runner`, `terraform/github-state-access`). Complete the state
   handoff below first. The operator can then destroy the runner's plan-reader
   grants and GitHub OIDC state access and follow
   [Remove the runner](../terraform/runner/README.md#remove-the-runner).
   The runner's subnet sits in the platform's management network, so it has to
   go before the platform.
1. **Platform** (`terraform/`). The Foundry account and project, model
   deployments, AI Search, Cosmos DB, storage, networking, private endpoints,
   DNS zones, the jumpbox and diagnostics. The roles in
   [permissions](permissions.md) go with them.
1. **Bootstrap** (`terraform/bootstrap`). The state account, container, private
   endpoint and the shared blob DNS zone. Move bootstrap state to a verified
   local backend before planning deletion of the state store itself. See
   [Shared DNS ownership](../terraform/bootstrap/README.md#shared-dns-ownership)
   before you remove a zone other things might use.

There's no `-Stage` in `deploy.ps1` for destroying anything.

### Hand off state before removing the runner

**Recommended writer:** One named, owner-approved operator takes over from the
private runner using a temporary **Storage Blob Data Contributor** grant scoped
to the state container. Record approval, scope, host, expiry and revocation in
the [maintenance-writer exception](../terraform/github-state-access/README.md#temporary-maintenance-writers).
This policy is not approval for a live teardown.

1. Use a private maintenance host whose path and DNS to the bootstrap blob
   endpoint do not depend on the runner, platform network, jumpbox, or
   platform-owned Private Endpoint or DNS link being deleted. Before touching
   the runner, verify private DNS and HTTPS from that host and prove the
   operator can read the approved keys and write and lease a disposable blob
   in the same container. Check that the same identity has the separately
   approved management permissions for the remaining roots. Keep the existing
   `deployment_principal_id` pinned; switching state writers must not move the
   owner's Foundry User assignment.
2. Stop and drain Terraform jobs with state-write access. With the operator
   verified, retire the runner and remove the managed identity's exact blob
   grant. Inspect the actual assignment scope: bootstrap's
   `state_contributor_object_ids` provisions account-scoped grants, whereas a
   separately configured grant may be container-scoped. If the grant is
   bootstrap-managed, record the approved early revocation as drift in the
   teardown record and proceed to bootstrap destroy, not a normal bootstrap
   apply that would recreate the grant. Do not re-enable the broad bootstrap
   operator grant or remove anything belonging to another workload.
3. Have the operator finish the remaining remote roots. If the handoff fails
   or the grant expires, stop; restore verified private access and get renewed
   owner approval before continuing. If the state account is shared with
   another environment or workload, don't destroy it; verify the handback to
   its approved writer and reconcile any bootstrap-managed grants separately.

### Move bootstrap state off the backend before deleting it

Once all dependent roots are finished, back up their state and bootstrap's
authoritative remote state to protected storage. If bootstrap is already
local, verify and back up that snapshot instead. In the initialized bootstrap
working copy with the correct remote key, archive its ignored backend
declaration outside the root, leaving the cached backend metadata in place.
Run `terraform init -migrate-state` interactively from the bootstrap root with
no remote backend arguments. Confirm only the copy **from Azure to the local
default workspace**. Verify `terraform state pull` now reads from local state
and that its lineage and resource inventory match the remote backup. Stop on
any mismatch; do not delete the backend.

Revoke the operator's temporary blob grant once remote access is no longer
needed. Keep the local working state and backup on protected storage through
the final reviewed bootstrap destroy. Don't destroy the state store while
Terraform is still using it to save state.

## What is left behind

These don't go away with a plain `terraform destroy`, or live outside Terraform's
reach. Check each one.

| Item | Why it stays | What to do |
| --- | --- | --- |
| Soft-deleted Foundry (Cognitive Services) accounts | Azure keeps a deleted account recoverable for 48 hours, and you can't reuse its name until it is purged. This is Azure behavior from [Microsoft Learn](https://learn.microsoft.com/azure/ai-services/recover-purge-resources), not something the repo configures. Learn also says charges for *provisioned* deployments continue until the resource is purged. This repo uses Global Standard deployments, not provisioned ones, so that shouldn't apply. Check your `sku_name` values. | List deleted accounts in the subscription and purge the ones you own, after owner approval. A purge can't be undone. Use the commands on that Learn page. |
| Key Vaults | The repo sets no purge-protection or soft-delete values in its own Terraform. The Foundry agent vault comes from the pinned AVM module, so check the real settings in Azure. | List deleted vaults and purge them if purge protection is off. If it is on, you wait out the retention period. |
| API Management (if you enabled it) | `terraform/providers.tf` sets `purge_soft_delete_on_destroy = false`. Docs say to review APIM soft-delete recovery and not purge it automatically ([optional integrations](optional-integrations.md)). | Decide whether to purge, with the owner. |
| Entra apps and service principals from `terraform/identity` | A destroy removes them only if you ran the identity root. Apps created by hand (the older scripts) are not in state. | `gh-lab-image-deploy` (deploy app, federated credential, the **Lab image deployer** and **Lab runner starter** roles, an AcrPush assignment). `gh-library-recording` if you enabled it. Check [adopt identities](../terraform/identity/README.md#adopt-identities-the-old-scripts-created). |
| State-access identity and role | From `terraform/github-state-access`. | The custom role **Lab Terraform state blob operator**, a blob-only OIDC identity and its role assignment. |
| GitHub environments and variables | They live in the GitHub repository. | `lab-deploy`, `library-recording` and `terraform-state`, with their variables (such as `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `LAB_REGISTRY`). Remove them in repository **Settings > Environments**. |
| The self-hosted runner registration | It lives in GitHub, not Azure. | Remove it in **Settings > Actions > Runners**. |
| Other resource groups | The managed Container Apps environment and the runner VM sit outside the Lab resource group ([cost notes](lab-configuration-and-cost.md#dev-lab-baseline-and-cost-controls)). | Check they are gone. |
| Front Door profile and Lab Entra sign-in (if enabled) | Optional ([Front Door](lab-configuration-and-cost.md#front-door-optional-off-by-default), [ingress access](ingress-access.md)). | Check the profile and the Entra app registration are gone. |
| Local files | `backend.hcl`, `dev.tfvars`, `terraform.tfvars.json`, `image.auto.tfvars` are git-ignored and stay on your machines. | Delete them once the state account is gone. They can hold subscription IDs. |
| Role assignments and DNS records outside Terraform | Anything created by hand during setup ([permissions](permissions.md#grants-made-by-hand)). | Review and remove. |

## Cost that keeps running if you stop halfway

The numbers are from [Lab configuration, storage, and cost](lab-configuration-and-cost.md).
They are estimates from that page, not a bill.

- **Azure AI Search.** The largest fixed cost. About USD 73/month on Basic, and
  the Terraform default (`standard`) is about USD 250–350/month
  ([Terraform README](../terraform/README.md)).
- **Bastion.** Standard Bastion bills continuously while it exists, about USD
  210/month.
- **Front Door Premium** (if enabled). About USD 330/month base fee per profile.
- **Cosmos DB.** The Lab container's 400 RU/s is about USD 23/month, plus
  storage and backup storage.
- **Container App.** The Lab runs one replica all the time.
- **Private ACR, private endpoints, Log Analytics and Application Insights.**
  Small each, but they run until deleted.
- **Hosted agents and the runner/jumpbox VMs.** Billable while they exist.
  The runner deallocates after 30 idle minutes and the jumpbox has a daily
  auto-shutdown, but their disks, and the management NAT gateway and its public
  IP, still bill.
- **Model deployments.** Idle deployments cost no tokens, but they hold quota.
- **Soft-deleted accounts.** Usually no running cost, but they block the name.

The Lab budget alert covers only the Lab resource group, so it won't warn about
a runner or managed-environment group left behind
([Budget alerts](lab-diagnostics.md#budget-alerts)).

## Check that it is gone

- [ ] The resource groups are gone, including the managed Container Apps
  environment and runner groups.
- [ ] No deleted-but-not-purged Foundry accounts or Key Vaults remain, or you
  accepted why they do.
- [ ] No GitHub environments, runners or variables remain.
- [ ] No Entra apps or custom roles from this repo remain.
- [ ] A Cost Management check, run by someone with approval, shows no resource of
  yours still billing.

## Related content

- [Day 2 operations](day-2.md) · [Restore Cosmos DB](restore-cosmos.md) · [Deploy the Lab](lab-deployment.md)
- [Terraform infrastructure](../terraform/README.md) · [Permissions](permissions.md) · [Private deployment](private-deployment.md)
