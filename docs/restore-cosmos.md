# Restore Cosmos DB data

[Home](../README.md) / [Docs](README.md) / [Day 2](day-2.md) / Restore Cosmos DB data

> [!NOTE]
> **Status:** this runbook is written from the code (Terraform and the Lab
> source) and from Microsoft Learn. It has not been exercised on a live
> environment yet. Rehearse on an approved private test account first and
> check each flag with `az cosmosdb restore --help`. The live rehearsal is
> tracked in [#723](https://github.com/michael-rechani/foundry-agent-accelerator/issues/723).

The deployment has one Cosmos DB account with 30-day continuous backup. A restore
always creates a **new** account. It doesn't roll the existing account back. This
page tells you how to get the data you need out of the new account and what the
restore doesn't cover.

## What exists

| Item | Where it comes from |
| --- | --- |
| One Cosmos DB account (`azapi_resource.cosmos`) | [`terraform/keyless-accounts.tf`](../terraform/keyless-accounts.tf). The name is the `cosmos_account_name` output ([`outputs.tf`](../terraform/outputs.tf)). |
| Backup: `Continuous` mode, tier `Continuous30Days` | Same resource. You can restore to any time in the last 30 days. |
| Hardening: local keys off, public network access off, `prevent_destroy` | Same resource. |
| Private endpoint `pe-<account>` (subresource `Sql`) and DNS zone `privatelink.documents.azure.com` | [`terraform/main.tf`](../terraform/main.tf), [`terraform/network.tf`](../terraform/network.tf). |

This account holds:

| Consumer | Data | Notes |
| --- | --- | --- |
| The Lab | Database `workbench`, container `conversations` ([`workbench/infra/history.tf`](../workbench/infra/history.tf)) | Conversations and review records expire after 30 days. **Lab-created agent records don't expire.** They hold the runtime and setup hashes the Lab uses to reconcile a publication. The container has its own 400 RU/s, so you can restore it alone. The Lab identity's Data Contributor assignment for history is scoped to this container. |
| The Lab (optional durable evaluation storage) | Database `workbench`, container `<lab-name>-evaluation-runs` ([`workbench/infra/lab-evaluations.tf`](../workbench/infra/lab-evaluations.tf)) | Run and comparison checkpoints and reports use `/partition`; the container default TTL is 30 days. If saved suites are enabled, approved questions and suite versions live here too, with their configured TTL. Suite version counters do not expire. The Lab identity has a separate Data Contributor assignment scoped to this container. |
| Foundry Agent Service | Database `enterprise_memory` (containers `agent-definitions-v1`, `run-state-v1`) | Created by the platform on the first agent deploy ([permissions](permissions.md)). The Foundry project connection and its roles point at this account by resource ID. |

The Lab's `WORKBENCH_COSMOS_ENDPOINT` is `https://<cosmos_account_name>.documents.azure.com:443/`.
Saved history is how the Lab shows past conversations ([Lab conversations](lab-conversations.md)).

## Decide what you need

| Situation | Approach |
| --- | --- |
| A few records or a short time window are wrong or gone | Restore into a new account, then copy the records you need back into the live container ([Recover data into the live account](#recover-data-into-the-live-account)). |
| The Lab container or database was deleted, but the account is intact | Same restore. The Learn page on restoring deleted containers and databases may let you do this inside the account. Check it before you restore. |
| The whole account was deleted or is unusable | Stop and plan with the owner. See [Replace the account](#replace-the-account-last-resort). |
| Foundry `enterprise_memory` data is damaged | Stop. The repo has no procedure for it. Raise it with Microsoft support. Don't copy those containers by hand. |

Restores can't go back past 30 days, and conversations older than their 30-day
expiry aren't recoverable. Backup retention is separate from that expiry and is
not an immediate secure erase ([Lab conversations](lab-conversations.md)).

## Before you restore

- [ ] Write down the UTC time you want. Pick a time before the damage and after the
  data you need was written.
- [ ] Get the account name: `terraform output -raw cosmos_account_name` in
  `terraform/`.
- [ ] You can create resources in the platform resource group, and read restorable
  accounts. In the portal that's `Microsoft.DocumentDB/locations/restorableDatabaseAccounts/*/read`.
- [ ] You have owner approval. A restore is a billable one-time charge and the new
  account bills until you delete it.
- [ ] You are on a private host (jumpbox or runner). You will read the restored
  data from there.

List what Azure can restore (replace the placeholders):

```powershell
az cosmosdb restorable-database-account list --account-name <cosmos_account_name>
az cosmosdb sql restorable-database list --instance-id <instance-id> --location <region>
az cosmosdb sql restorable-container list --instance-id <instance-id> --database-rid <database-rid> --location <region>
```

## Restore into a new account

Use a new, unique account name. The example restores conversations. For
evaluations, replace `conversations` with the actual `<lab-name>-evaluation-runs`
container name from the restorable inventory. To restore both, list both
container names separated by a comma after `collections=`.

```powershell
az cosmosdb restore `
  --account-name <cosmos_account_name> `
  --target-database-account-name <new-account-name> `
  --resource-group <platform-resource-group> `
  --location <region> `
  --restore-timestamp <UTC time, for example 2026-12-20T10:15:00+0000> `
  --databases-to-restore name=workbench collections=conversations `
  --public-network-access Disabled `
  --disable-ttl True
```

> [!WARNING]
> Always pass `--public-network-access Disabled`. Without it, Microsoft Learn says
> the restored account is reachable from the internet. This repo doesn't allow
> that. Pass `--disable-ttl True` too, so documents that were past their expiry in
> the backup aren't deleted from the restored copy before you read them.

Then check it. While it restores, the account state is `Creating`. When it's
`Online`, check that it's a restore:

```powershell
az cosmosdb show --name <new-account-name> --resource-group <platform-resource-group> `
  --query "{state:provisioningState, createMode:createMode, restore:restoreParameters}"
```

Don't delete the source account while a restore is running. Learn says that can
fail the restore.

## Recover data into the live account

The restore copies data only. It doesn't carry over the firewall, virtual network,
private endpoints, role assignments, stored procedures, triggers or extra regions
([Learn](https://learn.microsoft.com/azure/cosmos-db/continuous-backup-restore-introduction)).
So the restored account has no private access and no role assignments. Give
yourself read access privately:

1. Add a private endpoint for the restored account in `snet-private-endpoints`,
   with a DNS zone group on `privatelink.documents.azure.com`. Copy the shape of
   `azurerm_private_endpoint.cosmosdb` in [`terraform/main.tf`](../terraform/main.tf).
   Don't use a public network setting as a shortcut.
1. Grant your own identity data-plane read access:

   ```powershell
   az cosmosdb sql role assignment create --account-name <new-account-name> `
     --resource-group <platform-resource-group> `
     --role-definition-id 00000000-0000-0000-0000-000000000001 `
     --principal-id <your-object-id> --scope "/"
   ```

   `…0001` is the built-in Data Reader role. `…0002` is Data Contributor.
1. From the private host, read the documents you need from the restored
   container and copy them back to the corresponding live container only after
   checking for conflicts and approving the writes. Preserve `id`, the
   partition key, and any document-level `ttl`; don't copy Cosmos-managed
   metadata such as `_etag` or `_ts`.
   - In `conversations`, preserve `/workspace`. Created-agent records have
     `kind: created-agent` and `ttl: -1`; conversations use `ttl: 2592000`.
   - In `<lab-name>-evaluation-runs`, preserve `/partition`. Recover related
     run or comparison records together, including the saved reports and any
     suite versions they reference. Reconcile suite version counters with the
     live versions before copying them back; never roll back a live counter.
     Don't restore the `evaluation-admission` record into a running Lab or
     treat an old checkpoint as a resumable job.

> [!IMPORTANT]
> **The repo has no copy-back script.** `hosted-agents/bundle.py export-created`
> exports a saved agent's runtime only. It is not a data export. Until a tool
> exists, copying is an operator-written, one-off job. Test it on a few documents
> first. Cosmos DB measures TTL from the last write (`_ts`), so writing a
> record back can extend how long it is retained. Review expiry before copying
> and don't bring back data beyond its approved retention.

When you're done, delete the restored account and its private endpoint so they
stop billing.

## Replace the account (last resort)

Making the Lab, the Foundry project and Terraform use a restored account instead
isn't covered by anything in the repo and isn't tested. The Foundry project
connection, its roles and the pinned AVM module all reference the original
account. The Lab picks its account from the platform state or from the Lab
variable `cosmos_account_name`. Terraform also owns the database, container and
role assignment under that account, and they have `prevent_destroy`.

Don't start this without the owner. Before any change, decide how the platform
and Lab Terraform will adopt the new account (the platform
`cosmosdb_account_name` variable exists), whether the old name can be reused
after deletion (not checked here), and who re-links the Foundry project.

## Verify after a restore

- [ ] The restored account shows the item counts and kinds you expect.
- [ ] The documents you copied back show in the Lab with the right agent and time.
- [ ] Lab-created agent records still carry `runtime_hash` and `setup_hash`.
- [ ] If evaluation data was restored, the intended runs open in Results or
  Compare, suite versions and fingerprints match, and owner-only actions still
  require the original owner. Verify this without starting a new model run.
- [ ] **Run live check** in the Troubleshoot view (`/api/health/dependencies`) is
  healthy ([Lab diagnostics](lab-diagnostics.md#request-and-dependency-diagnostics)).
- [ ] `terraform plan` for the platform and Lab roots shows no changes.
- [ ] The restored account and its private endpoint are deleted, or you wrote down
  when you will delete them.

## What this doesn't cover

- Data older than 30 days, and anything that already expired by TTL.
- Opt-in kept question and answer text from individual evaluation attempts:
  it lives only in the Lab worker's memory and is never in Cosmos DB.
  Saved suite questions are separate, persisted test data.
- Quality evaluation data kept by Foundry; this runbook covers only Lab
  artifacts stored in Cosmos DB.
- Foundry agent definitions, hosted-agent versions and routes. Those aren't in
  this account's Lab data. See [Upgrade](upgrading.md#7-roll-back) and
  [Roll back and recover](../hosted-agents/README.md#roll-back-and-recover).
- Terraform state, which has its own backend ([Remove the Lab](remove-the-lab.md#state-and-backends)).
- Network, DNS and role settings. Terraform owns them.
- Another region. The development deployment has one region and no secondary.

## Related content

- [Day 2 operations](day-2.md) · [Lab conversations](lab-conversations.md) · [Storage and cost](lab-configuration-and-cost.md#storage-and-cost)
- Microsoft Learn: [Restore an account with continuous backup](https://learn.microsoft.com/azure/cosmos-db/restore-account-continuous-backup), [How continuous backup and restore work](https://learn.microsoft.com/azure/cosmos-db/continuous-backup-restore-introduction)
